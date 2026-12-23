"""Offline transport checks against the normal community updater and its ZIPs."""
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from test_community_update import api, domestic, read, write

KEY = 'offline+value/&=42'
URL = 'https://cdn.example.invalid/delivery?token=temporary-test-signature'


class Response(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body)
        self.status = status
        self.headers = {'Content-Length': str(len(body))}


@pytest.fixture
def provider(api, domestic, monkeypatch):
    from desktop import mirrorchyan as mc
    assert mc.ROUTES['preview'].rid == 'MaaUma-Base'
    route = mc.Route('Fixture', 'beta', ('cdn.example.invalid',), 'windows', 'amd64')
    monkeypatch.setattr(mc, 'ROUTES', {'preview':route})
    body = domestic.files[domestic.full]
    data = dict(version_name='v0.8.1', os='windows', arch='amd64', channel='beta',
                update_type='full', sha256=domestic.catalog['base']['sha256'],
                filesize=len(body), url=URL)
    state = SimpleNamespace(module=mc, seen=[], queries=[], advertised='v0.8.1', data=data, body=body,
                            reply=dict(code=0, data=data), status=200, failed=False)
    def request(req, timeout):
        assert not req.has_header('Authorization') and not req.has_header('Range')
        parsed = urlsplit(req.full_url)
        assert parsed.scheme == 'https'
        if parsed.hostname == 'mirrorchyan.com':
            assert parsed.path == '/api/resources/Fixture/latest'
            query = parse_qs(parsed.query, keep_blank_values=True)
            if 'cdk' not in query:
                assert query == dict(current_version=[''], os=['windows'], arch=['amd64'],
                                     channel=['beta'], user_agent=['maauma_desktop'])
                state.queries.append('anonymous')
                return Response(json.dumps({'code':0,'data':{'version_name':state.advertised}}).encode())
            state.seen.append('lookup')
            assert parse_qs(parsed.query, keep_blank_values=True) == dict(
                current_version=[''], cdk=[KEY], os=['windows'], arch=['amd64'],
                channel=['beta'], user_agent=['maauma_desktop'])
            if isinstance(state.reply, Exception):
                raise state.reply
            payload = state.reply if isinstance(state.reply, bytes) else json.dumps(state.reply).encode()
            if state.status != 200:
                raise HTTPError(req.full_url, state.status, 'offline', {}, Response(payload))
            return Response(payload)
        assert req.full_url == URL
        state.seen.append('download')
        if state.failed:
            raise TimeoutError(URL)
        return Response(state.body)
    def opener(handler):
        assert isinstance(handler, api.s.NoRedirect)
        return SimpleNamespace(open=request)
    monkeypatch.setattr(mc, 'build_opener', opener)
    return state


def prepare(api, key=KEY, progress=None):
    return api.s.dispatch(api.root, dict(action='prepare_update', mirrorchyan_cdk=key), progress=progress)


def check_public(root, *values):
    blobs = [json.dumps(values, ensure_ascii=False).encode()]
    blobs.extend(p.read_bytes() for p in root.rglob('*') if p.is_file())
    for data in blobs:
        for marker in (KEY, 'offline%2Bvalue', 'temporary-test-signature', 'cdn.example.invalid'):
            assert marker.encode() not in data


def test_project_routes_and_download_redirects(api):
    from desktop import mirrorchyan as mc
    from urllib.request import Request
    hosts = ('gateway.example.invalid', 'cdn.example.invalid')
    assert not mc._community_routes(())
    routes = mc._community_routes(hosts)
    assert routes['preview'] == mc.Route('MaaUma-Base', 'beta', hosts, 'windows', 'amd64')
    assert routes['stable'].channel == 'stable'
    redirect = mc._DownloadRedirects(hosts)
    initial = Request('https://gateway.example.invalid/file?ticket=old',
                      headers={'Authorization': KEY, 'Cookie': KEY, 'Referer': KEY})
    final = redirect.redirect_request(initial, None, 302, '', {}, URL)
    assert final.full_url == URL and final.get_method() == 'GET'
    assert KEY not in str(final.header_items()) and 'ticket=old' not in final.full_url
    for unsafe in ['http://cdn.example.invalid/file', 'https://elsewhere.invalid/file',
                   'https://foo@cdn.example.invalid/file', 'https://cdn.example.invalid:123/path',
                   'https://cdn.example.invalid.bad.invalid/', 'https://cdn.example.invalid/#fragment']:
        with pytest.raises(mc._Unavailable):
            redirect.redirect_request(final, None, 302, '', {}, unsafe)


def test_dormant_with_no_official_mapping(api, domestic, monkeypatch):
    from desktop import mirrorchyan as mc
    monkeypatch.setattr(mc, 'ROUTES', {})
    blocked = Mock(side_effect=AssertionError('CDK must not leave this process'))
    monkeypatch.setattr(mc, 'build_opener', blocked)
    settings = api.root/api.s.PUBLIC_CONFIG
    write(settings, dict(read(settings), mirrorchyan_rid='untrusted', mirrorchyan_available=True))
    domestic.catalog['patches'] = {}
    assert not api.s.info(api.root)['mirrorchyan_available']
    result = prepare(api)
    assert result['ok'] and 'mirrorchyan_status' not in result
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG, domestic.full]
    blocked.assert_not_called()
    check_public(api.root, result)


def test_helpers_without_transport_keep_the_free_updater(api, domestic, monkeypatch):
    monkeypatch.setitem(sys.modules, 'desktop.mirrorchyan', None)
    assert not api.s.info(api.root)['mirrorchyan_available']
    domestic.catalog['patches'] = {}
    result = prepare(api)
    assert result['status'] == 'prepared' and 'mirrorchyan_status' not in result
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG, domestic.full]
    check_public(api.root, result)


def test_only_a_matched_mirror_receives_code(api, domestic, provider):
    provider.advertised='v0.8.0'
    result=api.s.dispatch(api.root, dict(action='prepare_update', mirrorchyan_cdk=KEY, mirrorchyan_prefer_full=True))
    assert provider.queries == ['anonymous'] and not provider.seen
    assert result['mirrorchyan_status']=='fallback' and domestic.seen[-1]==domestic.patch
    check_public(api.root,result)


@pytest.mark.parametrize('choice,cdk,expected', [(True,KEY,True),('true',KEY,False),(True,' ',False)])
def test_one_time_full_download_choice(api,domestic,provider,choice,cdk,expected):
    result=api.s.dispatch(api.root,dict(action='prepare_update',mirrorchyan_cdk=cdk,
                                        mirrorchyan_prefer_full=choice))
    if expected:
        assert result['mirrorchyan_status']=='used' and provider.seen==['lookup','download']
        assert domestic.seen==[api.s.COMMUNITY_PREVIEW_CATALOG]
        assert read(Path(result['ticket']))['entries'][0].get('delivery')!='file_patch'
    else:
        assert not provider.seen and not provider.queries and domestic.seen[-1]==domestic.patch
    check_public(api.root,result)


def test_official_host_boundary(api):
    from desktop import mirrorchyan as mc
    hosts=mc.ROUTES['preview'].download_hosts
    for host in ['mirrorchyan.com','cdn.mirrorchyan.com']:
        assert mc._checked_download_url('https://'+host+'/file',hosts)
    for host in ['mirrorchyan.com.bad.invalid','evilmirrorchyan.com','foo..mirrorchyan.com',
                 'example.invalid@cdn.mirrorchyan.com','cdn.mirrorchyan.com:8443']:
        with pytest.raises(mc._Unavailable):
            mc._checked_download_url('https://'+host+'/file',hosts)


def test_once_only_then_use_cached_ticket_and_rollback(api, domestic, provider, caplog):
    from desktop.update_progress import ProgressReporter
    domestic.catalog['patches'] = {}
    cfg = api.root/api.s.PUBLIC_CONFIG
    original = cfg.read_bytes()
    events = []
    assert api.s.info(api.root)['mirrorchyan_available'] and not provider.seen
    result = prepare(api, progress=ProgressReporter(events.append))
    assert result['mirrorchyan_status'] == 'used'
    ticket = Path(result['ticket'])
    assert read(ticket)['entries'][0]['entry'] == domestic.catalog['base']
    assert (ticket.parent/'base.zip').read_bytes() == provider.body
    again = prepare(api)
    assert again['reused'] and again['mirrorchyan_status'] == 'not_needed'
    assert provider.seen == ['lookup', 'download']
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG] * 2
    assert api.c.apply_prepared(api.root, ticket)['ok']
    assert (api.root/'app.exe').read_bytes() == b'patch-version'
    assert api.c.rollback(api.root, ticket)['ok']
    assert (api.root/'app.exe').read_bytes() == b'old-version'
    assert cfg.read_bytes() == original
    check_public(api.root, events, result, again, caplog.text)


@pytest.mark.parametrize('mode', ['incremental', 'current', 'empty', 'explicit_cos'])
def test_free_routes_do_not_spend_quota(api, domestic, provider, mode):
    if mode == 'current':
        domestic.catalog['base'] = None
    if mode in ('empty', 'explicit_cos'):
        domestic.catalog['patches'] = {}
    if mode == 'explicit_cos':
        api.s.configure(api.root, api.s.COMMUNITY_ORIGIN, download_source='cos')
        assert not api.s.info(api.root)['mirrorchyan_available']
    result = prepare(api, '   ' if mode == 'empty' else KEY)
    assert not provider.seen
    if mode == 'current':
        assert result['status'] == 'current'
    else:
        assert result['status'] == 'prepared'
        assert domestic.seen[-1] == (domestic.patch if mode == 'incremental' else domestic.full)
    check_public(api.root, result)


@pytest.mark.parametrize('case,reason', [
    ('expired', 'credential'), ('limit', 'limit'), ('bad_http', 'unavailable'),
    ('timeout', 'unavailable'), ('malformed', 'unavailable'), ('missing', 'unavailable'),
    ('wrong_version', 'mismatch'), ('incremental', 'mismatch'), ('arch', 'mismatch'),
    ('channel', 'mismatch'), ('hash', 'mismatch'), ('size', 'mismatch'),
    ('wrong_host', 'mismatch'), ('http', 'mismatch'), ('userinfo', 'mismatch'),
    ('corrupt', 'mismatch'), ('short', 'mismatch'), ('connection', 'unavailable'),
])
def test_one_fallback_uses_original_catalog_and_no_secrets(api, domestic, provider, case, reason, caplog):
    from desktop.update_progress import ProgressReporter
    domestic.catalog['patches'] = {}
    if case == 'expired':
        provider.reply = dict(code=7001, msg=KEY)
        provider.status = 403
    elif case == 'limit':
        provider.reply = dict(code=7003)
    elif case == 'bad_http':
        provider.status = 503
    elif case == 'timeout':
        provider.reply = TimeoutError(KEY)
    elif case == 'malformed':
        provider.reply = b'not JSON'
    elif case == 'missing':
        provider.data.pop('url')
    elif case == 'corrupt':
        provider.body = provider.body[:-1] + b'!'
    elif case == 'short':
        provider.body = provider.body[:-1]
    elif case == 'connection':
        provider.failed = True
    else:
        provider.data.update({
            'wrong_version': dict(version_name='v0.8.2'), 'incremental': dict(update_type='incremental'),
            'arch': dict(arch='arm64'), 'channel': dict(channel='stable'), 'size': dict(filesize=1),
            'hash': dict(sha256='0'*64), 'http': dict(url=URL.replace('https:', 'http:')),
            'wrong_host': dict(url='https://cdn.example.invalid.example.com/'),
            'userinfo': dict(url='https://user@cdn.example.invalid/')
        }[case])
    events = []
    result = prepare(api, progress=ProgressReporter(events.append))
    assert result['mirrorchyan_status'] == 'fallback' and result['mirrorchyan_reason'] == reason
    assert provider.seen == (['lookup', 'download'] if case in ('corrupt','short','connection') else ['lookup'])
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG, domestic.full]
    stage = Path(result['ticket']).parent
    assert (stage/'base.zip').read_bytes() == domestic.files[domestic.full]
    assert not list(stage.glob('tmp*'))
    assert events[-1]['overall_received_bytes'] == len(domestic.files[domestic.full])
    check_public(api.root, result, events, caplog.text)


def test_no_trust_on_bad_catalog_or_bad_both_sources(api, domestic, provider):
    domestic.catalog['patches']['0.8.0']['target_archive_sha256'] = 'a'*64
    with pytest.raises((api.u.UpdateError,api.s.ServiceError,ValueError)):
        prepare(api)
    assert not provider.seen
    domestic.catalog['patches'] = {}
    provider.body = domestic.files[domestic.full] = b'not the expected package'
    with pytest.raises(api.u.UpdateError, match='package_integrity_failed'):
        prepare(api)
    assert api.s.info(api.root)['prepared_ticket'] is None
    assert (api.root/'app.exe').read_bytes() == b'old-version'
    check_public(api.root)


def test_no_session_or_undeclared_channel(api, provider, monkeypatch):
    cfg = api.s.config(api.root)
    assert provider.module.route_for(cfg) is not None
    assert provider.module.route_for(dict(cfg,channel='stable')) is None
    assert provider.module.route_for(dict(cfg,base_url='https://other.example.invalid')) is None
    monkeypatch.setenv('MAAUMA_SESSION_CATALOG', 'offline')
    assert not api.s.info(api.root)['mirrorchyan_available']
    with pytest.raises(api.u.UpdateError, match='update_from_main_installation'):
        prepare(api)
    assert not provider.seen


def test_missing_local_reuse_triggers_a_single_full_download(api, domestic, provider):
    # A local manifest change invalidates the patch before downloading it.
    path = api.root/'public-package-manifest.json'
    path.write_bytes(path.read_bytes() + b'\n')
    result = prepare(api)
    assert result['mirrorchyan_status'] == 'used'
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG]
    assert provider.seen == ['lookup','download']
    assert (api.root/'app.exe').read_bytes() == b'old-version'


def test_bad_source_never_queries_mirror(api, domestic, provider):
    domestic.catalog['patches'] = {}
    domestic.catalog['base']['public_download_url'] = 'https://other.example.invalid/update.zip'
    with pytest.raises(api.u.UpdateError, match='invalid_public_download_url'):
        prepare(api)
    assert not provider.seen


def test_redirect_cannot_forward_cdk_or_reuse_the_offer(api, domestic, provider, monkeypatch):
    class Redirect:
        def __init__(self, handler):
            self.handler = handler
        def open(self, req, timeout):
            provider.seen.append('redirect')
            return self.handler.redirect_request(req, None, 302, '', {}, URL)
    monkeypatch.setattr(provider.module, 'build_opener', Redirect)
    domestic.catalog['patches'] = {}
    result = prepare(api)
    assert result['mirrorchyan_status'] == 'fallback'
    assert provider.seen == ['redirect'] and domestic.seen[-1] == domestic.full
    check_public(api.root, result)
