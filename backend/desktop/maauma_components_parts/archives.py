"""Inspect component archives and download authenticated update packages."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
from http.client import HTTPException, IncompleteRead
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler
from zipfile import BadZipFile, ZipFile
from desktop import maauma_service as service
from desktop import product_updates as updates
from desktop.update_connectivity import observed_phase, transport_failure
from .files import MANIFEST, MAX_ARCHIVE, MUTABLE, PUBLIC_DOWNLOAD_HOST, STATE, _error


def state(root):
    path=updates.contained(root,STATE)
    value=updates.read_json(path) if path.is_file() else {'schema_version':'maauma.modules.v1','components':{}}
    if value.get('schema_version')!='maauma.modules.v1' or not isinstance(value.get('components'),dict):_error('module_state_invalid')
    return value


def preserved(path):
    if updates.preserved(path):return True
    folded=path.casefold();parts=folded.split('/')
    if folded=='local_backend.json':return True
    if len(parts)>1 and parts[0]=='pacer':
        return parts[1] in {'config','runs','logs','exports','review_exports','temp','updates'} or (
            len(parts)>2 and parts[1:3]==['backend','runs'] and not folded.startswith('pacer/backend/runs/support-card-library/'))
    return False


def _archive_inventory(archive):
    rows=archive.infolist()
    if len(rows)>updates.MAX_FILES or sum(row.file_size for row in rows)>updates.MAX_UNPACKED:_error('package_too_large')
    files={};folded=set()
    for row in rows:
        if row.is_dir():continue
        name=updates.relative_path(row.filename)
        if name.casefold() in folded or stat.S_ISLNK(row.external_attr>>16) or row.flag_bits&1:_error('duplicate_or_linked_archive_path')
        folded.add(name.casefold());files[name]=row
    if any('/'.join(name.split('/')[:i]).casefold() in folded for name in files for i in range(1,len(name.split('/')))):
        _error('file_directory_collision')
    return files


def _metadata(row):
    return (row.filename,row.header_offset,row.CRC,row.file_size,row.compress_size,row.compress_type,
            row.flag_bits,row.external_attr,row.create_system,row.extra,row.comment)


def inspect_component(archive_path,entry,*,trace_id,verify,progress=None):
    try:return _inspect_component(archive_path,entry,trace_id=trace_id,verify=verify,progress=progress)
    except BadZipFile:raise updates.UpdateError('invalid_component_archive') from None


def _inspect_component(archive_path,entry,*,trace_id,verify,progress=None):
    """Validate immutable base ZIP prefix, personalized directory and receipt.

    Signature verification is an authenticated service operation. Format checks
    and the local MU comparison do not substitute for verification.
    """
    if entry.get('component_id')!='pacer' or entry.get('product_id')!='uma-cut':_error('wrong_product')
    updates.version_parts(entry.get('version'));updates.version_parts(entry.get('base_version'))
    if not re.fullmatch('[0-9a-f]{64}',str(entry.get('sha256',''))):_error('invalid_package_digest')
    archive_path=Path(archive_path)
    prefix_size=entry.get('base_size_bytes',entry.get('size_bytes'))
    if type(prefix_size) is not int or not 0<prefix_size<=MAX_ARCHIVE:_error('invalid_package_size')
    if entry.get('integrity_scope')!='base_archive_prefix':_error('unsupported_component_integrity')
    if not prefix_size<archive_path.stat().st_size<=MAX_ARCHIVE:_error('package_integrity_failed')
    prefix=archive_path.with_name(archive_path.stem+'-base.zip')
    digest=hashlib.sha256();remaining=prefix_size
    if progress is not None:progress.verification('archive_integrity',0,prefix_size)
    with archive_path.open('rb') as source,prefix.open('wb') as output:
        while remaining:
            block=source.read(min(1024**2,remaining))
            if not block:_error('package_integrity_failed')
            digest.update(block);output.write(block);remaining-=len(block)
            if progress is not None:progress.verification('archive_integrity',prefix_size-remaining,prefix_size)
    if digest.hexdigest()!=entry['sha256']:_error('package_integrity_failed')
    with ZipFile(prefix) as base,ZipFile(archive_path) as final:
        original=_archive_inventory(base);personal=_archive_inventory(final)
        if set(personal)!=set(original)|{'distribution-receipt.json'}:_error('component_personalization_invalid')
        for name,row in original.items():
            if _metadata(row)!=_metadata(personal[name]):_error('component_payload_replaced')
        receipt_row=personal['distribution-receipt.json']
        if receipt_row.header_offset<prefix_size or receipt_row.file_size>16384:_error('component_personalization_invalid')
        if MANIFEST not in original:_error('component_manifest_missing')
        manifest=json.loads(base.read(MANIFEST).decode('utf-8-sig'))
        if (manifest.get('schema_version')!='maauma.component.v1'
                or any(manifest.get(key)!=entry.get(key) for key in ('component_id','product_id','version','base_version'))):
            _error('component_manifest_mismatch')
        files=manifest.get('files');hashes=manifest.get('file_hashes')
        if not isinstance(files,list) or not files or not isinstance(hashes,dict):_error('invalid_file_inventory')
        if len({updates.relative_path(name).casefold() for name in files})!=len(files):_error('duplicate_package_path')
        if set(files)|{MANIFEST}!=set(original) or set(hashes)!=set(files):_error('package_inventory_mismatch')
        if manifest.get('receipt_targets',[]) not in ([],['pacer/distribution-receipt.json']):_error('invalid_receipt_target')
        mutable=manifest.get('mutable_files',[])
        if (not isinstance(mutable,list) or len(set(mutable))!=len(mutable)
                or not set(mutable)<=MUTABLE or not set(mutable)<=set(files)):_error('invalid_mutable_file')
        verification_total=sum(original[name].file_size for name in files);verified=0
        if progress is not None:progress.verification('file_integrity',0,verification_total)
        for name in files:
            if name.casefold() in {n.casefold() for n in updates.MANIFESTS}|{STATE.casefold()} or name.casefold().startswith('updates/'):
                _error('reserved_component_path')
            if not re.fullmatch('[0-9a-f]{64}',str(hashes[name])):_error('invalid_package_digest')
            with base.open(name) as stream:
                if progress is None:file_hash=hashlib.file_digest(stream,'sha256').hexdigest()
                else:
                    file_digest=hashlib.sha256()
                    while block:=stream.read(1024**2):
                        file_digest.update(block);verified+=len(block)
                        progress.verification('file_integrity',verified,verification_total)
                    file_hash=file_digest.hexdigest()
                if file_hash!=hashes[name]:_error('package_integrity_failed')
        receipt=service.validate_receipt(json.loads(final.read('distribution-receipt.json').decode('utf8')),product='uma-cut',kind='package')
        if receipt['trace_id']!=trace_id or receipt['version']!=entry['version'] or receipt['base_sha256']!=entry['sha256']:
            _error('distribution_receipt_mismatch')
        if progress is not None:progress.verification('receipt',0,None)
        if verify(receipt) is not True:_error('distribution_receipt_unverified')
    return manifest,receipt


def _entry_url(root,entry):
    base=service.config(root)['base_url'];url=str(entry.get('url',''))
    if hasattr(service,'api_path'):return service.api_path(root,url)
    if url.startswith('/v1/'):return url
    if not url.startswith(base+'/v1/'):_error('service_origin_mismatch')
    return url[len(base):]


def _public_download_url(entry,product):
    if 'public_download_url' not in entry:return None
    if (product!='umaa-public' or entry.get('product_id')!='umaa-public'
            or entry.get('component_id') not in (None,'base')):_error('wrong_product')
    url=entry['public_download_url']
    if not isinstance(url,str):_error('invalid_public_download_url')
    # A literal origin and plain object path prevent credentials, ports, escaped
    # separators and query strings from changing the selected destination.
    prefix='https://'+PUBLIC_DOWNLOAD_HOST
    match=re.fullmatch(re.escape(prefix)+r'/public/([0-9A-Za-z.-]+)/([A-Za-z0-9][A-Za-z0-9._-]*\.zip)',url)
    if not match or match[1]!=entry.get('version'):_error('invalid_public_download_url')
    try:updates.version_parts(match[1])
    except updates.UpdateError:_error('invalid_public_download_url')
    return url


def _anonymous_download(url):
    return _open_cos_download(url)


_RELEASE = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}')
_GITHUB = 'https://github.com/Chuanye-0v0/MaaUma/releases/download'
_PREVIOUS_GITHUB = 'https://github.com/Chuanye-0v0/MaaUma-Base/releases/download'


def _release_origin(version):
    # The destination version owns both its full archive and incoming patches.
    return _PREVIOUS_GITHUB if tuple(map(int, version.split('.'))) < (0, 9, 0) else _GITHUB


def _github_release_url(cfg, entry, public_url=None):
    """Only the published community feed can opt into the fixed release layout."""
    channel, version = cfg.get('channel'), entry.get('version')
    if (cfg.get('base_url') != service.COMMUNITY_ORIGIN or cfg.get('download_source') != 'auto'
            or os.environ.get('MAAUMA_SESSION_CATALOG', '').strip()
            or channel not in ('stable', 'preview') or entry.get('channel') != channel
            or entry.get('product_id') != 'umaa-public' or entry.get('component_id') not in (None, 'base')
            or not isinstance(version, str) or not _RELEASE.fullmatch(version)):
        return None
    url = entry.get('url')
    prefix = service.COMMUNITY_ORIGIN + '/v1/public/'
    if not isinstance(url, str) or not url.startswith(prefix):
        return None
    if entry.get('transfer') == 'file_patch':
        old, patch_id = entry.get('from_version'), entry.get('patch_id')
        if (entry.get('schema_version') != 'maauma.file_patch.v1' or entry.get('component_id') != 'base'
                or entry.get('base_version') != version or not isinstance(old, str) or not _RELEASE.fullmatch(old)
                or not updates.newer(version, old) or not isinstance(patch_id, str)
                or not re.fullmatch('fp_[a-f0-9]{32}', patch_id) or url != prefix+'patches/'+patch_id+'/download'):
            return None
        suffix = '-stable' if channel == 'stable' else ''
        name = f'maauma-community-{old}-to-{version}{suffix}.zip'
    elif (not entry.get('transfer') and entry.get('platform') == 'windows-x64'
          and re.fullmatch(r'downloads/[1-9][0-9]{0,19}', url[len(prefix):])):
        name = f'maauma-community-{version}-windows-x64.zip'
    else:
        return None
    if public_url is not None and public_url != f'https://{PUBLIC_DOWNLOAD_HOST}/public/{version}/{name}':
        _error('invalid_public_download_url')
    if (type(entry.get('size_bytes')) is not int or not 0 < entry['size_bytes'] <= MAX_ARCHIVE
            or not isinstance(entry.get('sha256'), str) or not re.fullmatch('[0-9a-f]{64}', entry['sha256'])):
        _error('package_integrity_failed')
    return f'{_release_origin(version)}/v{version}/{name}'


def _open_github_download(url, *, method='GET', direct=False):
    # Probe callers receive a URL. Check the exact tag, asset name and both
    # version components here too, before the first outbound request.
    match = re.fullmatch(
        r'(?P<origin>' + re.escape(_GITHUB) + '|' + re.escape(_PREVIOUS_GITHUB) + r')/v(?P<version>[0-9.]+)/maauma-community-'
        r'(?:(?P=version)-windows-x64|(?P<old>[0-9.]+)-to-(?P=version)(?:-stable)?)\.zip',
        url if isinstance(url, str) else '')
    if (method not in ('GET','HEAD') or not match or not _RELEASE.fullmatch(match['version'])
            or match['origin'] != _release_origin(match['version'])
            or match['old'] and (not _RELEASE.fullmatch(match['old'])
                                 or not updates.newer(match['version'], match['old']))):
        _error('invalid_public_download_url')
    # A release redirects once to its signed CDN URL. Do not inherit any
    # request headers or expose the signed destination in diagnostics.
    def request(location):
        return Request(location, method=method, headers={'Accept':'application/octet-stream','User-Agent':'MaaUma-Suite/1'})

    class AssetRedirect(service.NoRedirect):
        max_redirections = 1

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if (req.full_url != url or not isinstance(newurl, str) or not newurl.isascii()
                    or not re.fullmatch(r'https://release-assets\.githubusercontent\.com/[^\\#\x00-\x20\x7f]+', newurl)):
                if fp is not None:
                    fp.close()
                _error('service_redirect_rejected')
            return request(newurl)

    try:
        handlers = (AssetRedirect(), ProxyHandler({})) if direct else (AssetRedirect(),)
        return build_opener(*handlers).open(request(url), timeout=6 if method=='HEAD' else 10)
    except (HTTPException, OSError, ValueError) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
            if 300 <= exc.code < 400:
                raise updates.UpdateError('service_redirect_rejected') from None
        raise transport_failure(service.ServiceError('service_unavailable'),exc,phase='package_download') from None


def _github_head(url, *, direct=False):
    """Anonymous connectivity probe. The caller checks status and the expected size."""
    from desktop.update_progress import content_length
    with _open_github_download(url, method='HEAD', direct=direct) as response:
        return response.status, content_length(response) or 0


@contextmanager
def _download_output(target, verify):
    if not verify:
        with Path(target).open('wb') as output:
            yield output
        return
    # Each source starts from zero; a timeout, cancellation or failed digest
    # must not expose or retain a partially written large package.
    with tempfile.TemporaryDirectory(dir=Path(target).parent, prefix='.transfer-') as folder:
        path = Path(folder)/'payload'
        with path.open('wb') as output:
            yield output
        path.replace(target)


@observed_phase('public_cos_download')
def _open_cos_download(url,*handlers):
    # Deliberately independent of service configuration, device identity and
    # authorization. No service header or grant crosses to the public bucket.
    request=Request(url,headers={'Accept':'application/octet-stream','User-Agent':'MaaUma-Suite/1'},method='GET')
    try:return build_opener(service.NoRedirect(),*handlers).open(request,timeout=90)
    except (HTTPError,OSError,ValueError) as error:raise transport_failure(service.ServiceError('service_unavailable'),error) from None


def download(root,entry,target,*,product,public=False,progress=None,item_id=None):
    from desktop.update_progress import content_length,read_chunk
    if public and product!='umaa-public':_error('wrong_product')
    cfg=service.config(root)
    source=cfg['download_source']
    if not public and product=='uma-cut' and source!='origin' and entry.get('direct_delivery_url'):
        from desktop import maauma_direct_delivery
        return maauma_direct_delivery.download(root,entry,target,progress=progress,item_id=item_id)
    public_url=_public_download_url(entry,product) if source!='origin' else None
    community = public and updates.community_installation(root)
    direct_cos = public_url is not None and community and cfg.get('api_transport','cn')=='cn'
    github = _github_release_url(cfg,entry,public_url) if community else None
    if source=='cos' and product=='umaa-public' and public_url is None:
        raise service.ServiceError('source_unavailable')
    # Only canonical community entries have a GitHub route. Keep explicit
    # source selections, local fixtures and authorized delivery isolated.
    attempts=[]
    if github:attempts.append(('github',github))
    if public_url:attempts.append(('cos',public_url))
    if not attempts or source=='auto':
        attempts.append(('origin' if attempts else source,None))
    mismatch = 'patch_integrity_failed' if entry.get('transfer')=='file_patch' else 'package_integrity_failed'
    for index,(selected,url) in enumerate(attempts):
        if progress is not None:progress.start_item(item_id)
        size=0
        hasher=hashlib.sha256() if github else None
        try:
            if selected=='github':
                response=_open_github_download(url)
            elif url is not None:
                response=_open_cos_download(url,ProxyHandler({})) if direct_cos else _anonymous_download(url)
            else:
                path=_entry_url(root,entry)
                response=(service.public_wire(root,path,binary=True,timeout=90,download_source=selected) if public else
                          service.wire(root,path,product=product,binary=True,timeout=90,download_source=selected))
            with response,_download_output(target,github is not None) as output:
                expected=content_length(response)
                if github:
                    if (getattr(response,'status',200)!=200 or
                            (getattr(response,'headers',{}).get('Content-Length') is not None
                             and expected!=entry['size_bytes'])):
                        _error(mismatch)
                    expected=entry['size_bytes']
                if progress is not None:progress.connected(expected)
                while True:
                    try:block=read_chunk(response)
                    except IncompleteRead:
                        if github:_error(mismatch)
                        raise
                    except (OSError,HTTPException) as error:raise transport_failure(service.ServiceError('service_unavailable'),error,phase='package_download') from None
                    if not block:break
                    size+=len(block)
                    if size>MAX_ARCHIVE:_error('package_too_large')
                    if hasher is not None:
                        if size>expected:_error(mismatch)
                        hasher.update(block)
                    output.write(block)
                    if progress is not None:progress.received(len(block))
                if hasher is not None and (size!=expected or hasher.hexdigest()!=entry['sha256']):
                    _error(mismatch)
                if expected is not None and size!=expected:raise IncompleteRead(b'',max(0,expected-size))
        except (service.ServiceError,IncompleteRead) as error:
            if index+1<len(attempts):continue
            if isinstance(error,IncompleteRead):raise updates.UpdateError('package_download_incomplete') from None
            raise
        if not size:_error('package_integrity_failed')
        if progress is not None:progress.transferred()
        return


def _select_component(catalog,base_version):
    choices=[row for row in catalog.get('components',[]) if row.get('component_id')=='pacer'
             and row.get('product_id')=='uma-cut' and row.get('base_version')==base_version]
    if not choices:_error('compatible_pacer_required')
    chosen=choices[0]
    for row in choices[1:]:
        if updates.newer(row['version'],chosen['version']):chosen=row
    return chosen


def _base_entry(catalog):
    # The service may omit a base entry when the installed version is current.
    value=catalog.get('base_update') or catalog.get('base')
    if value is None:return None
    if value.get('product_id')!='umaa-public':_error('wrong_product')
    return {**value,**value.get('package',{})}
