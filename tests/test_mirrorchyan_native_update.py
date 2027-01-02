"""Exercise opt-in native deltas through the real public update and rollback route."""
import importlib.util
from hashlib import sha256
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import pytest

from test_community_update import api, read
from test_mirrorchyan_delta import package, write_delta

ROOT = Path(__file__).resolve().parents[1]
CDK = 'offline-not-a-subscription'
URL = 'https://cdn.mirrorchyan.com/only-a-fixture.zip?signature=private-url'


class Response(io.BytesIO):
    status = 200

    def __init__(self, data):
        super().__init__(data)
        self.headers = {'Content-Length': str(len(data))}


@pytest.fixture
def native(api, tmp_path, monkeypatch):
    from desktop import mirrorchyan as mc, maauma_file_patches as fp
    from desktop.maauma_components_parts import archives
    name = 'native_release'
    spec = importlib.util.spec_from_file_location(name, ROOT/'scripts/build_release_patches.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    sample = package(SimpleNamespace(builder=builder, mc=api.c, fp=fp), tmp_path)
    write_delta(sample)
    root = sample.root
    conf = root/api.s.PUBLIC_CONFIG
    conf.write_text(json.dumps(dict(base_url=api.s.COMMUNITY_ORIGIN, channel='preview',
                                    download_source='auto', api_transport='cn')), encoding='utf8')
    user_config = root/'appsettings.json'
    user_config.write_bytes(b'private preferences')
    events = []
    delta = sample.native.read_bytes()
    full = sample.full.read_bytes()
    entry = dict(version=sample.target, channel='preview', platform='windows-x64',
                 product_id='umaa-public', sha256=sha256(full).hexdigest(), size_bytes=len(full),
                 url=api.s.COMMUNITY_ORIGIN+'/v1/public/downloads/100')
    sample.entry['url'] = api.s.COMMUNITY_ORIGIN+sample.entry['url']
    feed = dict(schema_version='maauma.public_catalog.v1', ok=True, components=[], channel='preview',
                base=entry, patches={sample.source:sample.entry})
    state = SimpleNamespace(case=sample, events=events, root=root, feed=feed, mode='incremental')
    def get(req, timeout):
        url = req.full_url
        assert not req.has_header('Authorization') and not req.has_header('Cookie')
        if url == api.s.GITHUB_CATALOGS['/v1/public/catalog?channel=preview']:
            events.append('catalog')
            return Response(json.dumps(feed).encode())
        if url.startswith(f'https://github.com/Chuanye-0v0/MaaUma/releases/download/v{sample.target}/'):
            assert CDK not in url
            events.append('github')
            return Response(full if 'windows-x64' in url else sample.expected)
        if url == URL:
            events.append('mirror-bytes')
            if state.mode=='corrupted':
                return Response(delta[:-1]+b'x')
            return Response(full if state.mode=='full' else delta)
        assert urlsplit(url).hostname=='mirrorchyan.com'
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        assert query['current_version']==['' if state.mode=='force_full' else 'v'+sample.source]
        assert query['channel']==['beta']
        data = dict(version_name='v'+sample.target)
        if query.get('cdk', [''])[0]:
            assert query['cdk']==[CDK]
            events.append('signed')
            body = full if state.mode=='full' else delta
            data.update(url=URL,update_type='full' if state.mode=='full' else 'incremental',
                        filesize=len(body),sha256=sha256(body).hexdigest())
            if state.mode=='wrong_basis':
                data['from_version']='v0.0.1'
            if state.mode=='malformed':
                data['filesize']=True
        else:
            events.append('anonymous')
            if state.mode=='lag':
                data['version_name']='v1.0.0'
        return Response(json.dumps(dict(code=0,data=data)).encode())
    for mod in (mc,archives,api.s):
        monkeypatch.setattr(mod,'build_opener',lambda *a:SimpleNamespace(open=get))
    return state


def prepare(api, n, **kw):
    request = dict(action='prepare_update', mirrorchyan_cdk=CDK, mirrorchyan_prefer_incremental=True)
    request.update(kw)
    return api.s.dispatch(n.root,request)


@pytest.mark.parametrize('kind',['incremental','full'])
def test_install_and_rollback_native_or_provider_full(api, native, kind):
    native.mode=kind
    result=prepare(api,native)
    assert result['mirrorchyan_status']=='used' and result['mirrorchyan_update_type']==kind
    assert native.events==['catalog','anonymous','signed','mirror-bytes']
    ticket=Path(result['ticket'])
    item,=read(ticket)['entries']
    if kind=='incremental':
        assert item['delivery']=='file_patch'
        assert (ticket.parent/item['file']).read_bytes()==native.case.expected
        assert prepare(api,native)['reused'] and native.events[-1]=='catalog'
        assert native.events.count('signed')==1
    assert CDK not in str(result) and URL not in str(result)
    for p in ticket.parent.rglob('*.json'):
        assert CDK.encode() not in p.read_bytes() and URL.encode() not in p.read_bytes()
    assert api.c.apply_prepared(native.root, str(ticket))['ok']
    assert (native.root/'new/place.txt').read_bytes()==b'target'
    assert not (native.root/'retired/old').exists()
    assert (native.root/'appsettings.json').read_bytes()==b'private preferences'
    assert api.c.rollback(native.root,str(ticket))['ok']
    assert (native.root/'retired/old').read_bytes()==b'obsolete'
    assert not (native.root/'new/place.txt').exists()
    assert (native.root/'appsettings.json').read_bytes()==b'private preferences'


@pytest.mark.parametrize('kind',['lag','malformed','wrong_basis','corrupted','force_full','bad_content'])
def test_one_free_fallback_without_reusing_cdk(api,native,kind,monkeypatch):
    native.mode=kind
    if kind=='bad_content':
        from desktop import mirrorchyan_delta
        monkeypatch.setattr(mirrorchyan_delta,'convert',Mock(side_effect=api.u.UpdateError('invalid')))
    result=prepare(api,native,mirrorchyan_prefer_full=kind=='force_full',
                   mirrorchyan_prefer_incremental=kind!='force_full')
    assert result['mirrorchyan_status']=='fallback'
    assert 'mirrorchyan_update_type' not in result
    assert native.events.count('signed')==(0 if kind=='lag' else 1)
    assert native.events[-1]=='github'
    assert read(Path(result['ticket']))['entries'][0]['delivery']=='file_patch'
    assert (native.root/'lib/run.py').read_bytes()==b'old'


@pytest.mark.parametrize('cdk,flag', [('',True), (CDK,False), (CDK,'true')])
def test_free_preference_and_saved_cdk_do_not_charge(api,native,cdk,flag):
    result=prepare(api,native,mirrorchyan_cdk=cdk,mirrorchyan_prefer_incremental=flag)
    assert result['status']=='prepared' and native.events==['catalog','github']


def test_conflicting_modes_rejected_before_network(api,native):
    with pytest.raises(api.s.ServiceError,match='invalid_download_source'):
        prepare(api,native,mirrorchyan_prefer_full=True)
    assert native.events==[]
