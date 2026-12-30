"""Published GitHub index, transport boundaries, and old channels (no network)."""
import io
import json
import copy
from hashlib import sha256
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from test_community_update import api, read, write

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publisher", ROOT/'scripts/prepare_github_draft.py')
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def release(tmp_path, n=43):
    target = f'0.8.{n}'
    versions = {}
    for i in range(n, n-13, -1):
        versions[f'0.8.{i}']=dict(
            source_sha256=sha256(f'file-{i}'.encode()).hexdigest(),
            source_manifest_sha256=sha256(f'manifest-{i}'.encode()).hexdigest())
    write(tmp_path/'release/baselines.json',dict(versions=versions,window_size=12))
    files = [dict(name=f'maauma-community-{target}-windows-x64.zip',state='uploaded',
                  size=4000,digest='sha256:'+versions[target]['source_sha256'])]
    for v in list(versions)[1:]:
        for suffix in ('','-stable'):
            name=f'maauma-community-{v}-to-{target}{suffix}.zip'
            files.append(dict(name=name,state='uploaded',size=1000,
                              digest='sha256:'+sha256(name.encode()).hexdigest()))
    return dict(draft=False,prerelease=False,tag_name='v'+target,body='# MaaUma\n- 测试发行\n',
                published_at='2027-01-31T07:21:13Z', assets=files)


def test_generated_feeds_compatible_with_old_worker_and_manual_review(tmp_path,api):
    from desktop import maauma_file_patches as patches
    from desktop.maauma_components_parts import archives
    r=release(tmp_path)
    assert publisher.sync_public_catalogs(tmp_path,r)['changed']
    assert not publisher.sync_public_catalogs(tmp_path,r)['changed']
    for ch in ('stable','preview'):
        feed=read(tmp_path/f'release/github-{ch}.json')
        assert feed['cos_transition']==dict(first_version='0.8.43',published_at=r['published_at'],
            review_after='2027-02-14T07:21:13+00:00',policy='keep_until_manual_review')
        cfg=dict(base_url=api.s.COMMUNITY_ORIGIN,download_source='auto',channel=ch)
        assert len(feed['patches'])==12
        for version, descriptor in feed['patches'].items():
            patches.descriptor(descriptor,feed['base'],kind='base',source=version,channel=ch)
            for row in (descriptor,feed['base']):
                cos=api.c._public_download_url(row,'umaa-public')
                assert cos.startswith(api.s.COMMUNITY_COS+'/public/0.8.43/')
                github=archives._github_release_url(cfg,row,cos)
                assert github.endswith('/v0.8.43/'+cos.rsplit('/',1)[1])
                assert row['url'].startswith(api.s.COMMUNITY_ORIGIN+'/v1/public/')
    r2=release(tmp_path,44)
    r2['published_at']='2027-03-01T09:00:00Z'
    publisher.sync_public_catalogs(tmp_path,r2)
    for ch in ('stable','preview'):
        current=read(tmp_path/f'release/github-{ch}.json')
        assert current['base']['version']=='0.8.44'
        assert current['cos_transition']==feed['cos_transition']
        assert current['base']['public_download_url'].startswith(api.s.COMMUNITY_COS)
        assert all('public_download_url' in p for p in current['patches'].values())


@pytest.mark.parametrize('mode', ['draft','prerelease','missing','old','digest','duplicate','empty','size'])
def test_incomplete_release_never_replaces_either_feed(tmp_path,mode):
    r=release(tmp_path)
    publisher.sync_public_catalogs(tmp_path,r)
    paths=[tmp_path/f'release/github-{ch}.json' for ch in ('stable','preview')]
    saved=[p.read_bytes() for p in paths]
    r=release(tmp_path,44)
    if mode in ('draft','prerelease'):
        r[mode]=True
    elif mode=='old':
        r['tag_name']='v0.8.42'
    elif mode=='missing':
        r['tag_name']='v0.8.45'
    elif mode=='digest':
        r['assets'][0]['digest']='sha256:'+'0'*64
    elif mode=='duplicate':
        r['assets'].append(r['assets'][1])
    elif mode=='empty':
        r['assets'].pop()
    elif mode=='size':
        r['assets'][-1]['size']=-12
    if mode in ('draft','prerelease','old','missing'):
        assert not publisher.sync_public_catalogs(tmp_path,r)['changed']
    else:
        with pytest.raises(ValueError):
            publisher.sync_public_catalogs(tmp_path,r)
    assert saved==[p.read_bytes() for p in paths]


@pytest.mark.parametrize('channel',['stable','preview'])
@pytest.mark.parametrize('code',[None,403,404,429,503,'timeout','dns'])
def test_catalog_precedence_and_legacy_fallback(api,monkeypatch,channel,code):
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,channel,'auto','cn')
    path='/v1/public/catalog?channel='+channel
    feed=(ROOT/f'release/github-{channel}.json').read_bytes()
    seen=[]
    def open_url(r,timeout):
        assert r.get_method()=='GET' and not r.data
        assert {k.lower() for k,_ in r.header_items()}=={'user-agent','accept'}
        seen.append(r.full_url)
        if len(seen)==1:
            assert timeout<=8 and r.full_url==api.s.GITHUB_CATALOGS[path]
            if code=='timeout':raise TimeoutError()
            if code=='dns':
                import socket
                raise socket.gaierror()
            if code:raise HTTPError(r.full_url,code,'',{},io.BytesIO(b''))
        return io.BytesIO(feed)
    monkeypatch.setattr(api.s,'build_opener',lambda *a: SimpleNamespace(open=open_url))
    assert api.s.public_catalog(api.root)['channel']==channel
    assert seen==[api.s.GITHUB_CATALOGS[path]]+([api.s.COMMUNITY_CATALOGS[path]] if code else [])


@pytest.mark.parametrize('mode',['wrong-channel','unexpected-product','wrong-shape','wrong-schema'])
def test_no_use_of_unbound_metadata(api,monkeypatch,mode):
    doc=read(ROOT/'release/github-preview.json')
    if mode=='wrong-channel':doc['channel']='stable'
    if mode=='wrong-shape':doc['patches']=[]
    if mode=='unexpected-product':doc['base']['product_id']='unknown'
    if mode=='wrong-schema':doc['schema_version']='other'
    get=Mock(return_value=io.BytesIO(json.dumps(doc).encode()))
    monkeypatch.setattr(api.s,'build_opener',lambda *a:SimpleNamespace(open=get))
    with pytest.raises(api.s.ServiceError,match='service_mismatch'):
        api.s.public_catalog(api.root)
    assert get.call_count==1


def test_network_diagnostics_no_credential_and_no_zip_body(api,monkeypatch):
    import urllib.request
    from desktop.maauma_components_parts import archives
    feed=read(ROOT/'release/github-preview.json')
    def fake(r,timeout):
        if r.get_method()=='GET':
            assert r.full_url==api.s.GITHUB_CATALOGS['/v1/public/catalog?channel=preview']
            return io.BytesIO(json.dumps(feed).encode())
        assert r.get_method()=='HEAD' and r.full_url==feed['base']['public_download_url']
        response=io.BytesIO();response.status=200
        return response
    head=Mock(return_value=(200,feed['base']['size_bytes']))
    monkeypatch.setattr(archives,'_github_head',head)
    monkeypatch.setattr(urllib.request,'build_opener',lambda *a:SimpleNamespace(open=fake))
    result=api.s.dispatch(api.root,dict(action='check_update_connectivity'))
    assert len(result['checks'])==6 and all(row['ok'] for row in result['checks'])
    assert head.call_count==2 and result['downloaded_payload_bytes']==0
    assert {c.kwargs['direct'] for c in head.call_args_list}=={True,False}