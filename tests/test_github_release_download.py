"""Offline tests for the public release download transport, including real patch parsing."""
from hashlib import sha256
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from test_community_update import api, create_root, read, release_pair


RELEASE = 'https://github.com/Chuanye-0v0/MaaUma-Base/releases/download/v0.8.1/'
CDN = 'https://release-assets.githubusercontent.com/github-production-release-asset/1234/file?signature=temporary'


class Reply(BytesIO):
    def __init__(self, body):
        super().__init__(body)
        self.status = 200
        self.headers = {'Content-Length': str(len(body))}


@pytest.fixture
def package(api, monkeypatch, tmp_path):
    from desktop.maauma_components_parts import archives
    full, body, patch, delta = release_pair(api.root)
    full.update(url=api.s.COMMUNITY_ORIGIN+full['url'], platform='windows-x64', channel='preview')
    patch.update(url=api.s.COMMUNITY_ORIGIN+patch['url'])
    names = ['maauma-community-0.8.1-windows-x64.zip','maauma-community-0.8.0-to-0.8.1.zip']
    for item, name in zip((full, patch), names):
        item['public_download_url'] = api.s.COMMUNITY_COS+'/public/0.8.1/'+name
    target = tmp_path/'destination'/'package.zip'
    target.parent.mkdir()
    calls = []
    def fetch(*handlers):
        def get(request, timeout):
            calls.append(request.full_url)
            assert request.get_method()=='GET' and request.data is None
            assert {k.lower() for k,_ in request.header_items()} == {'user-agent','accept'}
            if request.full_url.startswith(RELEASE):
                assert timeout<=12
            return case.reply(request,handlers)
        return SimpleNamespace(open=get)
    monkeypatch.setattr(archives,'build_opener',fetch)
    monkeypatch.setattr(api.s,'public_wire',Mock(side_effect=AssertionError('unexpected service request')))
    def receive(entry=None):
        api.c.download(api.root,full if entry is None else entry,target,product='umaa-public',public=True)
    case=SimpleNamespace(full=full,body=body,patch=patch,delta=delta,names=names,calls=calls,
                         target=target,run=receive,archives=archives)
    return case


@pytest.mark.parametrize('patch', [False,True])
@pytest.mark.parametrize('channel', ['preview','stable'])
@pytest.mark.parametrize('with_cos', [False,True])
def test_fixed_version_and_channel_in_both_routes(api, package, patch, channel, with_cos):
    p=package
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,channel=channel)
    entry=dict(p.patch if patch else p.full,channel=channel)
    payload=p.delta if patch else p.body
    filename=p.names[int(patch)]
    if patch and channel=='stable':
        filename=filename[:-4]+'-stable.zip'
        entry['public_download_url']=api.s.COMMUNITY_COS+'/public/0.8.1/'+filename
    if not with_cos:
        entry.pop('public_download_url')
    def serve(req, handlers):
        req.add_header('Authorization','not-forwarded')
        req.add_header('Cookie','not-forwarded')
        req.add_header('X-MaaUma-Download-Source','not-forwarded')
        redirect=next(h for h in handlers if isinstance(h,api.s.NoRedirect))
        dest=redirect.redirect_request(req,None,302,'',{},CDN)
        assert dest.full_url==CDN and dest.get_method()=='GET'
        assert {k.lower() for k,_ in dest.header_items()}=={'user-agent','accept'}
        return Reply(payload)
    p.reply=serve
    p.run(entry)
    assert p.calls==[RELEASE+filename] and p.target.read_bytes()==payload
    assert list(p.target.parent.iterdir())==[p.target]


@pytest.mark.parametrize('location', [
    'http://release-assets.githubusercontent.com/file','https://example.org/file',
    'https://release-assets.githubusercontent.com.example.org/file','https://github.com/other/repo',
    'https://user@release-assets.githubusercontent.com/file','https://release-assets.githubusercontent.com:444/file',
    'https://release-assets.githubusercontent.com/file#other','https://release-assets.githubusercontent.com/\\other',
    'https://release-assets.githubusercontent.com/\r\ninvalid','file:///C:/temp/x',
])
def test_redirect_never_accepts_an_untrusted_origin(api, package, location):
    def serve(req, handlers):
        handlers[0].redirect_request(req,None,302,'',{},location)
        pytest.fail('redirect followed')
    package.reply=serve
    with pytest.raises(api.u.UpdateError,match='service_redirect_rejected'):
        package.run()
    assert package.calls==[RELEASE+package.names[0]] and not package.target.exists()


@pytest.mark.parametrize('repeat',[False,True])
def test_real_urllib_redirect_chain_is_anonymous_and_limited(api,package,monkeypatch,repeat):
    from email.message import Message
    from urllib.request import HTTPSHandler,ProxyHandler,build_opener
    from urllib.response import addinfourl
    seen=[]
    class Offline(HTTPSHandler):
        def https_open(self, req):
            seen.append(req.full_url)
            assert req.data is None and req.get_method()=='GET'
            assert {k.lower() for k,_ in req.header_items()}=={'user-agent','accept','host'}
            h=Message()
            redirect=len(seen)==1 or repeat
            if redirect:
                h['Location']=CDN
            result=addinfourl(BytesIO(b'' if redirect else package.body),h,req.full_url,302 if redirect else 200)
            result.msg='redirect' if redirect else 'ok'
            return result
    monkeypatch.setattr(package.archives,'build_opener',
                        lambda *handlers:build_opener(ProxyHandler({}),Offline(),*handlers))
    if repeat:
        with pytest.raises(api.u.UpdateError,match='service_redirect_rejected'):
            package.run()
        assert not package.target.exists()
    else:
        package.run()
        assert package.target.read_bytes()==package.body
    assert seen==[RELEASE+package.names[0],CDN]


@pytest.mark.parametrize('direct',[False,True])
@pytest.mark.parametrize('patch',[False,True])
def test_head_probe_never_reads_a_body_or_turns_into_get(api,package,monkeypatch,direct,patch):
    from email.message import Message
    from urllib.request import HTTPSHandler,ProxyHandler,build_opener
    from urllib.response import addinfourl
    seen=[]
    class HeadOnly(HTTPSHandler):
        def https_open(self, req):
            assert req.get_method()=='HEAD' and req.data is None
            assert {k.lower() for k,_ in req.header_items()}=={'user-agent','accept','host'}
            seen.append(req.full_url)
            h=Message()
            if len(seen)==1:
                h['Location']=CDN
            h['Content-Length']='12345'
            response=addinfourl(BytesIO(),h,req.full_url,302 if len(seen)==1 else 200)
            response.msg='redirect' if len(seen)==1 else 'ok'
            if len(seen)>1:
                response.read=Mock(side_effect=AssertionError('unexpected payload read'))
            return response
    def opener(*handlers):
        assert any(isinstance(h,ProxyHandler) and h.proxies=={} for h in handlers)==direct
        return build_opener(HeadOnly(),*handlers,*(() if direct else (ProxyHandler({}),)))
    monkeypatch.setattr(package.archives,'build_opener',opener)
    url=RELEASE+package.names[int(patch)]
    assert package.archives._github_head(url,direct=direct)==(200,12345)
    assert seen==[url,CDN]


@pytest.mark.parametrize('url', [
    CDN, 'https://github.com/some/repo/releases/download/v0.8.1/maauma-community-0.8.1-windows-x64.zip',
    RELEASE+'maauma-community-0.8.2-windows-x64.zip', RELEASE+'maauma-community-0.8.1-windows-x64.zip?key=a',
    RELEASE+'maauma-community-0.8.1-source.zip', RELEASE+'maauma-community-0.8.2-to-0.8.1-stable.zip',
])
def test_head_rejects_undeclared_routes_before_connecting(api,package,url):
    with pytest.raises(api.u.UpdateError,match='invalid_public_download_url'):
        package.archives._github_head(url)
    assert package.calls==[]


@pytest.mark.parametrize('cos', [False,True])
def test_network_failure_uses_only_remaining_sources_in_order(api, package, cos):
    p=package
    entry=dict(p.full)
    if not cos:
        entry.pop('public_download_url')
    def missing(req, handlers):
        if req.full_url.startswith(RELEASE):
            raise HTTPError(req.full_url,404,'not ready',{},BytesIO())
        raise URLError('unavailable')
    p.reply=missing
    api.s.public_wire.side_effect=None
    api.s.public_wire.return_value=Reply(p.body)
    p.run(entry)
    assert p.calls==[RELEASE+p.names[0]]+([p.full['public_download_url']] if cos else [])
    assert api.s.public_wire.call_args.args[1]=='/v1/public/downloads/999'
    assert api.s.public_wire.call_args.kwargs['download_source']=='origin'
    assert p.target.read_bytes()==p.body


def test_large_transfer_timeout_removes_partial_before_fallback(api, package):
    p=package
    class TimedOut(Reply):
        def read1(self,size):
            if self.tell()>=65536:
                raise TimeoutError()
            return super().read1(size)
    payload=b'Z'*(2**20)
    def serve(req, handlers):
        if req.full_url.startswith(RELEASE):
            return TimedOut(payload)
        assert not list(p.target.parent.iterdir())
        return Reply(payload)
    p.reply=serve
    p.run(dict(p.full,size_bytes=len(payload),sha256=sha256(payload).hexdigest()))
    assert p.calls==[RELEASE+p.names[0],p.full['public_download_url']]
    assert list(p.target.parent.iterdir())==[p.target] and p.target.read_bytes()==payload


def test_every_origin_failing_cleans_unfinished_archive(api, package):
    p=package
    expected=466213678
    class Slow(Reply):
        def read1(self, size):
            if self.tell():
                raise TimeoutError()
            return super().read1(size)
    def interrupted(*_):
        assert not list(p.target.parent.iterdir())
        stream=Slow(b'x'*65536)
        stream.headers['Content-Length']=str(expected)
        return stream
    p.reply=interrupted
    api.s.public_wire.side_effect=lambda *a,**kw:interrupted()
    with pytest.raises(api.s.ServiceError,match='service_unavailable'):
        p.run(dict(p.full,size_bytes=expected))
    assert p.calls==[RELEASE+p.names[0],p.full['public_download_url']]
    api.s.public_wire.assert_called_once()
    assert not list(p.target.parent.iterdir())


def test_integrity_failure_on_cos_fallback_must_not_try_worker(api, package):
    def serve(req, handlers):
        if req.full_url.startswith(RELEASE):
            raise TimeoutError()
        return Reply(bytes([package.body[0]^1])+package.body[1:])
    package.reply=serve
    with pytest.raises(api.u.UpdateError,match='package_integrity_failed'):
        package.run()
    assert not list(package.target.parent.iterdir())
    api.s.public_wire.assert_not_called()


@pytest.mark.parametrize('fault',['length','eof','incomplete','overflow','digest'])
@pytest.mark.parametrize('patch',[False,True])
def test_bad_integrity_never_retries_or_leaves_payload(api, package, fault, patch):
    p=package
    entry,payload=(p.patch,p.delta) if patch else (p.full,p.body)
    data=Reply(payload)
    if fault=='length':
        data.headers['Content-Length']='1'
    elif fault=='eof':
        data.truncate(len(payload)-1)
    elif fault=='incomplete':
        data.read1=Mock(side_effect=IncompleteRead(b'',1))
    elif fault=='overflow':
        data=Reply(payload+b'+')
        data.headers={}
    else:
        data=Reply(bytes([payload[0]^1])+payload[1:])
    p.reply=lambda *_: data
    p.target.write_bytes(b'existing')
    with pytest.raises(api.u.UpdateError,match='patch_integrity_failed' if patch else 'package_integrity_failed'):
        p.run(entry)
    assert p.calls==[RELEASE+p.names[int(patch)]]
    assert list(p.target.parent.iterdir())==[p.target] and p.target.read_bytes()==b'existing'


@pytest.mark.parametrize('source',['cos','origin'])
def test_explicit_source_keeps_its_route(api, package, source):
    p=package
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,download_source=source)
    api.s.public_wire.side_effect=None
    api.s.public_wire.return_value=Reply(p.body)
    p.reply=lambda *_: Reply(p.body)
    p.run()
    assert p.calls==([p.full['public_download_url']] if source=='cos' else [])
    assert api.s.public_wire.call_count==int(source=='origin')
    assert p.target.read_bytes()==p.body


def test_only_official_release_can_use_github(api,package,monkeypatch,tmp_path):
    p=package
    cfg=api.s.config(api.root)
    get=p.archives._github_release_url
    assert get(cfg,p.full,None)==RELEASE+p.names[0]
    for change in (dict(channel='stable'),dict(base_url='https://other.invalid'),dict(download_source='origin')):
        assert get(dict(cfg,**change),p.full,None) is None
    for change in (dict(version='0.8.1-beta.2'),dict(version='0.8.1/other'),dict(url='/v1/public/downloads/999'),
                   dict(product_id='uma-cut'),dict(platform='other'),dict(url='https://untrusted.example/s.zip')):
        assert get(cfg,dict(p.full,**change),None) is None
    for change in (dict(from_version='../path'),dict(from_version='0.8.1'),dict(channel='other'),
                   dict(base_version='0.8.2'),dict(patch_id='fp_bad')):
        assert get(cfg,dict(p.patch,**change),None) is None
    with pytest.raises(api.u.UpdateError,match='invalid_public_download_url'):
        p.run(dict(p.full,public_download_url=p.patch['public_download_url']))
    for damage in (dict(size_bytes=True),dict(sha256=''),dict(size_bytes=-1)):
        with pytest.raises(api.u.UpdateError,match='package_integrity_failed'):
            p.run(dict(p.full,**damage))
    monkeypatch.setenv('MAAUMA_SESSION_CATALOG','synthetic')
    assert get(cfg,p.full,None) is None
    monkeypatch.delenv('MAAUMA_SESSION_CATALOG')
    legacy=create_root(tmp_path/'enhanced',edition='enhanced')
    monkeypatch.setattr(api.s,'config',lambda _:cfg)
    p.reply=lambda *_: Reply(p.body)
    api.c.download(legacy,p.full,p.target,product='umaa-public',public=True)
    api.c.download(api.root,p.full,p.target,product='umaa-public',public=False)
    assert p.calls==[p.full['public_download_url']]*2


@pytest.mark.parametrize('has_patch',[True,False])
def test_actual_patch_or_full_readback_with_github_transport(api,package,monkeypatch,has_patch):
    p=package
    monkeypatch.setattr(api.s,'public_catalog',lambda _:dict(base=p.full,patches={'0.8.0':p.patch} if has_patch else {}))
    p.reply=lambda *_: Reply(p.delta if has_patch else p.body)
    ticket=Path(api.c.prepare(api.root)['ticket'])
    row=read(ticket)['entries'][0]
    assert row.get('delivery','full')==('file_patch' if has_patch else 'full')
    assert row['file']==('base-patch.zip' if has_patch else 'base.zip')
    assert p.calls==[RELEASE+p.names[int(has_patch)]]
    assert api.c.apply_prepared(api.root,ticket)['ok']
    assert (api.root/'app.exe').read_bytes()==b'patch-version'
    assert api.c.rollback(api.root,ticket)['ok']

@pytest.mark.parametrize('version,repo', [
    ('0.8.57', 'MaaUma-Base'), ('0.9.0', 'MaaUma'), ('1.0.0', 'MaaUma')])
@pytest.mark.parametrize('patch', [True, False])
@pytest.mark.parametrize('channel', ['preview', 'stable'])
def test_transition_uses_destination_repository(api, package, version, repo, patch, channel):
    a = package.archives
    config = dict(base_url=api.s.COMMUNITY_ORIGIN, channel=channel, download_source='auto')
    entry = dict(package.patch if patch else package.full, channel=channel, version=version)
    if patch:
        previous = '0.8.56' if version == '0.8.57' else '0.8.57'
        entry.update(from_version=previous, base_version=version)
        suffix = '-stable' if channel == 'stable' else ''
        name = f'maauma-community-{previous}-to-{version}{suffix}.zip'
    else:
        name = f'maauma-community-{version}-windows-x64.zip'
    github = f'https://github.com/Chuanye-0v0/{repo}/releases/download/v{version}/{name}'
    cos = f'{api.s.COMMUNITY_COS}/public/{version}/{name}'
    assert a._github_release_url(config, entry, cos) == github
    assert a._github_release_url(config, entry) == github
    assert '/Chuanye-0v0/MaaUma/main/' in api.s.GITHUB_CATALOGS[f'/v1/public/catalog?channel={channel}']
    package.reply = lambda *_: Reply(b'offline')
    a._open_github_download(github)
    assert package.calls == [github]
    other = 'MaaUma' if repo == 'MaaUma-Base' else 'MaaUma-Base'
    with pytest.raises(Exception, match='invalid_public_download_url'):
        a._open_github_download(github.replace(f'/{repo}/', f'/{other}/'))
    assert package.calls == [github]
