"""Optional single-use transport for a catalog-bound full ZIP or native delta.

The MaaUma catalog alone chooses the release. Never persist an API response,
CDK, signed URL or transport exception in settings, logs, or update tickets.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, Request

from desktop import product_updates
from desktop.maauma_service import COMMUNITY_ORIGIN, NoRedirect, ServiceError
from desktop.update_progress import read_chunk


@dataclass(frozen=True)
class Route:
    rid: str
    channel: str
    download_hosts: tuple[str, ...]
    os_name: str = ''
    arch: str = ''
    version_prefix: str = 'v'


# The provider canonicalizes win/x64 to windows/amd64. Only release-owned
# constants can enable a download. Never accept host lists from a local CDK,
# interface.json, the catalog or a network response.
def _community_routes(hosts: tuple[str, ...]) -> dict[str, Route]:
    if not hosts:
        return {}
    return {stage: Route('MaaUma-Base', channel, hosts, 'windows', 'amd64')
            for stage, channel in (('preview', 'beta'), ('stable', 'stable'))}


# Do not accept unrelated CDN domains via application configuration.
ROUTES = _community_routes(('mirrorchyan.com',))
_API = 'https://mirrorchyan.com/api/resources/{}/latest'
_MAX_RESPONSE = 256 * 1024
_NETWORK_ERRORS = (OSError, HTTPException, ServiceError, ValueError, RecursionError)


def route_for(config):
    if (config.get('base_url') != COMMUNITY_ORIGIN
            or os.environ.get('MAAUMA_SESSION_CATALOG', '').strip()
            or config.get('download_source', 'auto') != 'auto'):
        return None
    channel = config.get('channel')
    route = ROUTES.get(channel)
    if not route:
        return None
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', route.rid)
            or route.channel not in {'stable', 'beta'}
            or (channel == 'stable' and route.channel != 'stable')
            or route.version_prefix not in ('', 'v') or not route.download_hosts):
        return None
    return route


class _Unavailable(Exception):
    """Only a fixed, non-sensitive reason is returned to the UI."""


def _checked_download_url(url, hosts):
    if (not isinstance(url, str) or not url.isascii() or '\\' in url
            or any(ord(c) <= 32 or ord(c) == 127 for c in url)):
        raise _Unavailable('mismatch')
    parsed = urlsplit(url)
    name = parsed.hostname or ''
    trusted = name in hosts or ('mirrorchyan.com' in hosts and name.endswith('.mirrorchyan.com')
        and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in name.split('.')))
    if (parsed.scheme != 'https' or not trusted
            or parsed.hostname != parsed.netloc.lower() or parsed.fragment):
        raise _Unavailable('mismatch')
    return url


class _DownloadRedirects(NoRedirect):
    max_redirections = 3
    max_repeats = 1

    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Construct a fresh GET for the exact approved location. No inherited
        # query string, cookies, Authorization or Referer headers.
        return Request(_checked_download_url(newurl, self.hosts), headers={
            'User-Agent': 'MaaUma-Suite/1', 'Accept': 'application/octet-stream'})


def _request(url, *, api, hosts=()):
    # The API request carries a CDK and must never redirect.
    headers = {'User-Agent': 'MaaUma-Suite/1',
               'Accept': 'application/json' if api else 'application/octet-stream'}
    try:
        handler = NoRedirect() if api else _DownloadRedirects(hosts)
        return build_opener(handler).open(Request(url, headers=headers), timeout=8 if api else 30)
    except HTTPError as error:
        # A failed API call may still contain a useful business code.
        if api:
            return error
        error.close()
        raise _Unavailable('unavailable') from None


def _metadata(route, cdk, entry, current_version=''):
    query = dict(current_version=current_version, channel=route.channel, user_agent='maauma_desktop')
    if cdk: query['cdk'] = cdk
    platform = {k: v for k, v in (('os', route.os_name), ('arch', route.arch)) if v}
    query.update(platform)
    with _request(_API.format(route.rid) + '?' + urlencode(query), api=True) as response:
        status = response.status
        raw = response.read(_MAX_RESPONSE + 1)
    if len(raw) > _MAX_RESPONSE:
        raise _Unavailable('unavailable')
    reply = json.loads(raw)
    code = reply.get('code') if isinstance(reply, dict) else None
    if type(code) is not int or code != 0 or status != 200:
        if type(code) is int and code == 7003:
            raise _Unavailable('limit')
        if type(code) is int and code in (7001, 7002, 7004, 7005, 8009):
            raise _Unavailable('credential')
        raise _Unavailable('unavailable')
    data = reply.get('data')
    if not isinstance(data, dict):
        raise _Unavailable('unavailable')
    if (data.get('version_name') != route.version_prefix + entry['version']
            or any(data.get(key, expected) != expected
                   for key, expected in dict(platform, channel=route.channel).items())):
        raise _Unavailable('mismatch')
    return data


def _offer(route, cdk, entry, current_version=''):
    # A release may already be on GitHub/COS while the mirror still carries
    # the previous version. Query public metadata before sending any code.
    _metadata(route, None, entry, current_version)
    data = _metadata(route, cdk, entry, current_version)
    if not data.get('url'):
        raise _Unavailable('unavailable')
    sha = data.get('sha256')
    size = data.get('filesize', entry['size_bytes'])
    kind = data.get('update_type')
    if not isinstance(sha, str) or not re.fullmatch('[a-fA-F0-9]{64}', sha):
        raise _Unavailable('mismatch')
    if kind == 'incremental' and current_version:
        # Only the provider knows the compressed delta size and digest.
        # Its contents must ALSO reconstruct the catalog's exact file patch.
        size = data.get('filesize')
        if (type(size) is not int or not 0 < size < entry['size_bytes']
                or data.get('from_version', current_version) != current_version):
            raise _Unavailable('mismatch')
    elif (kind != 'full' or type(size) is not int or size != entry['size_bytes']
          or sha.lower() != entry['sha256']):
        raise _Unavailable('mismatch')
    return (_checked_download_url(data['url'], route.download_hosts), kind,
            {'size_bytes': size, 'sha256': sha.lower()})


def _stream(response, output, entry, progress):
    size = entry['size_bytes']
    declared = response.headers.get('Content-Length')
    if response.status != 200 or (declared is not None and declared != str(size)):
        raise _Unavailable('mismatch')
    if progress is not None:
        progress.connected(size)
    digest = hashlib.sha256()
    received = 0
    while True:
        try:
            chunk = read_chunk(response)
        except _NETWORK_ERRORS:
            raise _Unavailable('unavailable') from None
        if not chunk:
            break
        received += len(chunk)
        if received > size:
            raise _Unavailable('mismatch')
        output.write(chunk)
        digest.update(chunk)
        if progress is not None:
            progress.received(len(chunk))
    if received != size or digest.hexdigest() != entry['sha256']:
        raise _Unavailable('mismatch')


class FullDownload:
    """Single attempt scoped to one explicit prepare action, never an installer."""

    def __init__(self, route, cdk, *, prefer_full=False, prefer_incremental=False):
        self.route = route
        self.prefer_full = prefer_full is True
        self.prefer_incremental = prefer_incremental is True and not self.prefer_full
        self.update_type = None
        self._cdk = cdk
        self.status = 'not_needed'
        self.reason = None

    def try_download(self, entry, target, progress, *, basis=None):
        # basis is provided only after validating the installed version, local
        # manifest digest, channel and the official source -> target descriptor.
        if self.status != 'not_needed':
            return False
        cdk, self._cdk = self._cdk, None
        self.status = 'fallback'
        if (not isinstance(cdk, str) or not 1 <= len(cdk) <= 256
                or not cdk.isascii() or not cdk.isprintable() or any(c.isspace() for c in cdk)):
            self.reason = 'credential'
            return False
        if (entry.get('product_id') != 'umaa-public' or entry.get('component_id') not in (None, 'base')
                or type(entry.get('size_bytes')) is not int
                or not 0 < entry['size_bytes'] <= product_updates.MAX_ARCHIVE
                or not isinstance(entry.get('version'), str)
                or not re.fullmatch('[0-9a-f]{64}', str(entry.get('sha256', '')))):
            self.reason = 'mismatch'
            return False
        current_version = ''
        if basis is not None:
            root, patch_entry, patch_target = basis
            source = patch_entry.get('from_version')
            if (not self.prefer_incremental or not isinstance(source, str)
                    or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?', source)
                    or not product_updates.newer(entry['version'], source)
                    or patch_entry.get('version') != entry['version']
                    or patch_entry.get('target_archive_sha256') != entry['sha256']
                    or patch_entry.get('product_id') != 'umaa-public'):
                self.reason = 'mismatch'
                return False
            current_version = self.route.version_prefix + source
        try:
            try:
                url, kind, expected = _offer(self.route, cdk, entry, current_version)
                if progress is not None:
                    if basis is not None:
                        progress.transfer('base','file_patch' if kind=='incremental' else 'full',
                                          expected['size_bytes'])
                    progress.start_item('base')
                response = _request(url, api=False, hosts=self.route.download_hosts)
            except _NETWORK_ERRORS:
                raise _Unavailable('unavailable') from None
            part = None
            try:
                with response, NamedTemporaryFile(dir=Path(target).parent, delete=False) as temp:
                    part = Path(temp.name)
                    _stream(response, temp, expected, progress)
                if kind == 'incremental':
                    from desktop import mirrorchyan_delta
                    try:
                        mirrorchyan_delta.convert(root, part, patch_target, patch_entry)
                    except product_updates.UpdateError:
                        raise _Unavailable('mismatch') from None
                else:
                    part.replace(target)
            finally:
                if part is not None:
                    part.unlink(missing_ok=True)
        except _Unavailable as error:
            self.reason = str(error)
            return False
        if progress is not None:
            progress.transferred()
        self.status = 'used'
        self.update_type = kind
        return True
