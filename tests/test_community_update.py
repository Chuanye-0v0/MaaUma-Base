"""Offline 0.8 community update and opt-in preferences migration tests."""
from hashlib import sha256
import io
import json
from pathlib import Path
import socket
import ssl
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler
from zipfile import ZipFile

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def manifest(version='0.8.0', edition='community'):
    return {'schema_version':'umaa.public_package.v1', 'product_id':'umaa-public',
            'version':version, 'edition':edition, 'files':['app.exe','maauma-suite.json'],
            'entrypoint':'app.exe','publication_ready':True, 'release_holds':[]}


def create_root(root, *, edition='community'):
    write(root/'public-package-manifest.json', manifest(edition=edition))
    write(root/'maauma-suite.json', dict(edition=edition,base_product_id='umaa-public'))
    write(root/'config/public-update.json', dict(base_url='https://api.maauma.top',
                                               channel='preview', download_source='auto', api_transport='cn'))
    (root/'app.exe').write_bytes(b'old-version')
    return root


@pytest.fixture
def api(monkeypatch,tmp_path):
    monkeypatch.delenv('MAAUMA_SESSION_CATALOG',raising=False)
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'empty'))
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT',str(tmp_path/'empty'))
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_service as svc, maauma_components as components, product_updates as updates
        from desktop.maauma_components_parts import archives, installation, maintenance
        from desktop import community_migration as migration
        monkeypatch.setattr(installation,'_terminate_installation_pacer_processes',Mock(return_value=[]))
        monkeypatch.setattr(maintenance,'_live_suite_helpers',Mock(return_value=set()))
        monkeypatch.setattr(svc,'identity_helper',Mock(side_effect=AssertionError('device helper')))
        monkeypatch.setattr(svc.transport,'snapshot',Mock(side_effect=AssertionError('legacy auth snapshot')))
        monkeypatch.setattr(svc,'_wire_origin',Mock(side_effect=AssertionError('signed request')))
        monkeypatch.setattr(svc, 'build_opener', Mock(side_effect=AssertionError('network')))
        monkeypatch.setattr(archives,'build_opener',Mock(side_effect=AssertionError('network')))
        yield SimpleNamespace(s=svc,c=components,u=updates,m=migration,root=create_root(tmp_path/'new'))


def fake_package(version='0.8.1', edition='community'):
    output=io.BytesIO()
    with ZipFile(output,'w') as package:
        package.writestr('public-package-manifest.json',json.dumps(manifest(version,edition)))
        package.writestr('app.exe',b'new-version')
        package.writestr('maauma-suite.json',json.dumps(dict(edition=edition,base_product_id='umaa-public')))
    return output.getvalue()


def route(api, monkeypatch, *, version='0.8.1', edition='community', broken=False):
    body=fake_package(version,edition)
    requests=[]
    entry=dict(version=version,product_id='umaa-public',sha256=sha256(body).hexdigest(),
               size_bytes=len(body),url='/v1/public/downloads/999')
    def get(root, base, path, **kwargs):
        requests.append(path)
        if path.startswith('/v1/public/catalog?'):
            return dict(ok=True,schema_version='maauma.public_catalog.v1',components=[],base=entry)
        if path.startswith('/v1/public/patches?'):
            return dict(ok=True,schema_version='maauma.patch_catalog.v1',patch=None)
        if path==entry['url']:
            return io.BytesIO((body[:-1]+b'x') if broken else body)
        raise AssertionError(path)
    monkeypatch.setattr(api.s,'_public_wire_origin',get)
    return requests


def stale_component(api):
    root=api.root
    owned='pacer/strategy_pack/old/pack.py'
    (root/owned).parent.mkdir(parents=True)
    (root/owned).write_text('raise AssertionError()',encoding='utf8')
    write(root/'pacer/distribution-receipt.json',{'legacy':True})
    write(root/'config/maauma-modules.json',{'schema_version':'maauma.modules.v1',
          'components':{'pacer':{'managed_files':[owned],'receipt_targets':['pacer/distribution-receipt.json']}},
          'managed_files':[owned]})
    write(root/api.s.AUTH,{'unusable':True})
    return root/owned


def test_community_info_ignores_stale_auth_and_stays_offline(api):
    stale_component(api)
    for configured in (True,False):
        if not configured:
            (api.root/api.s.PUBLIC_CONFIG).unlink()
        value=api.s.dispatch(api.root,{'action':'info'})
        assert value['configured'] is configured and value['edition']=='community'
        assert value['modules']=={'components':{}}
        assert value['prepared_ticket'] is value['prepared_version'] is None
        assert not value.get('activated') and not value.get('trace_id')
        api.s.build_opener.assert_not_called()


@pytest.mark.parametrize('migrated', [False, True])
def test_bundled_pacer_maintenance_uses_public_inventory_and_keeps_watch(api, migrated):
    # Exercise the real standalone entrypoint. Substitute only the leaf that
    # would inspect and clean the installed user's runs.
    storage = 'pacer/backend/core/auto_trainer/pacer_storage.py'
    retention = 'pacer/backend/core/auto_trainer/pacer_run_retention.py'
    target = api.root / storage
    target.parent.mkdir(parents=True)
    target.write_bytes((ROOT / storage).read_bytes())
    (api.root / retention).write_text(
        'def maintain(workspace, **kw):\n'
        '    assert kw["shared_backend"] == workspace.parent.parent / "backend"\n'
        '    return dict(watch_enabled=True, interval=kw["min_interval"])\n', encoding='utf8')
    if migrated:
        write(api.root / 'config/maauma-modules.json', dict(schema_version='maauma.modules.v1', components={}))
    base = manifest()
    base['files'].extend([storage, retention])
    write(api.root / 'public-package-manifest.json', base)
    for forced, interval in [(True, 0), (False, 3600)]:
        response = api.s.dispatch(api.root, dict(action='info', maintenance=forced))
        assert response['pacer_cleanup']['run_retention'] == dict(watch_enabled=True, interval=interval)
        assert response['modules'] == {'components':{}}


def test_unlisted_pacer_residue_does_not_enable_maintenance(api):
    stale_component(api)
    target = api.root / 'pacer/backend/core/auto_trainer/pacer_storage.py'
    target.parent.mkdir(parents=True)
    target.write_text('raise AssertionError("unlisted module")', encoding='utf8')
    assert api.s.dispatch(api.root, dict(action='info',maintenance=True))['pacer_cleanup']['skipped'] == 'not_installed'


@pytest.mark.parametrize('action',['activate','license','prepare_pacer','migrate_service_transport','rollback_service_transport'])
def test_community_rejects_legacy_actions_locally(api,action):
    with pytest.raises(api.s.ServiceError,match='community_feature_unavailable'):
        api.s.dispatch(api.root,dict(action=action))
    api.s._wire_origin.assert_not_called()


def test_configure_preserves_old_data(api):
    stale_component(api)
    result=api.s.dispatch(api.root,dict(action='configure',base_url='https://api.maauma.top',channel='stable'))
    assert result['channel']=='stable'
    assert read(api.root/api.s.AUTH)=={'unusable':True}
    assert api.s.config(api.root)['channel']=='stable'
    assert not (api.root/api.s.CONFIG).exists()


def test_fresh_public_wire_has_no_identity_headers(api,monkeypatch):
    response=io.BytesIO(json.dumps({'ok':True,'schema_version':'maauma.public_catalog.v1',
                                   'components':[],'base':None}).encode())
    opener=Mock()
    opener.open.return_value=response
    monkeypatch.setattr(api.s, 'build_opener', Mock(return_value=opener))
    assert api.s.dispatch(api.root,dict(action='catalog'))['base'] is None
    req=opener.open.call_args.args[0]
    assert req.full_url==api.s.COMMUNITY_COS+'/public/community/preview/catalog.json'
    assert api.s.config(api.root)['base_url']==api.s.COMMUNITY_ORIGIN
    assert set(k.lower() for k in req.headers)=={'user-agent','accept'}


def test_component_residue_cannot_trigger_private_download_or_rollback_loss(api,monkeypatch):
    owned=stale_component(api)
    write(api.root/'config/personal.json',{'data':'keep'})
    calls=route(api,monkeypatch)
    result=api.s.dispatch(api.root,dict(action='prepare_update'))
    assert result['status']=='prepared' and result['components']==[] and result['public_base']
    assert len(calls)==3 and all(path.startswith('/v1/public/') for path in calls)
    ticket=result['ticket']
    assert [x['kind']for x in read(Path(ticket))['entries']]==['base']
    applied=api.c.apply_prepared(api.root,ticket)
    assert applied['ok'] and applied['components']==[]
    assert (api.root/'app.exe').read_bytes()==b'new-version'
    assert not owned.exists() and not (api.root/'pacer/distribution-receipt.json').exists()
    assert read(api.root/'config/maauma-modules.json')['components']=={}
    assert read(api.root/'config/personal.json')=={'data':'keep'}
    assert api.c.rollback(api.root,ticket)['ok']
    assert (api.root/'app.exe').read_bytes()==b'old-version'
    assert owned.exists() and (api.root/'pacer/distribution-receipt.json').exists()
    assert api.c.retryable_ticket(api.root)==ticket
    assert read(api.root/api.s.AUTH)=={'unusable':True}


def test_older_legacy_release_does_not_fetch_or_install_a_component(api,monkeypatch):
    stale_component(api)
    calls=route(api,monkeypatch,version='0.7.17',edition='enhanced')
    result=api.c.prepare(api.root)
    assert result['status']=='current'
    assert calls==['/v1/public/catalog?channel=preview']


def test_rejects_legacy_payload_and_corrupt_public_download(api,monkeypatch):
    route(api,monkeypatch,edition='enhanced')
    with pytest.raises(api.u.UpdateError,match='community_package_required'):
        api.c.prepare(api.root)
    route(api,monkeypatch,broken=True)
    with pytest.raises(api.u.UpdateError,match='package_integrity_failed'):
        api.c.prepare(api.root)
    assert (api.root/'app.exe').read_bytes()==b'old-version'


def test_legacy_component_ticket_rejected_before_install(api):
    t=api.root/'updates/suite-staged'/('1'*32)/'ticket.json'
    write(t,dict(schema_version='maauma.prepared_suite.v1',entries=[dict(kind='pacer')]))
    for fn in (api.c.apply_prepared,api.c.launch_install):
        with pytest.raises(api.u.UpdateError,match='community_package_required'):
            fn(api.root,t)


def test_legacy_edition_keeps_its_component_guard(api,monkeypatch,tmp_path):
    root=create_root(tmp_path/'legacy',edition='enhanced')
    creds=Mock(side_effect=api.s.ServiceError('activation_required'))
    monkeypatch.setattr(api.s,'credentials',creds)
    with pytest.raises(api.s.ServiceError,match='activation_required'):
        api.c.prepare(root,mode='pacer')
    assert creds.call_count==1


def test_session_catalog_cannot_mutate_shared_installation(api,monkeypatch):
    monkeypatch.setenv('MAAUMA_SESSION_CATALOG','session-catalog')
    for fn,args in ((api.c.prepare,()),(api.c.launch_install,('none',)),(api.c.apply_prepared,('none',)),
                    (api.c.rollback,('none',)),(api.m.migrate,('missing',))):
        with pytest.raises(api.u.UpdateError,match='update_from_main_installation'):
            fn(api.root,*args)


def test_pacer_subdirectory_does_not_request_a_second_update(api):
    pacer=api.root/'pacer'
    pacer.mkdir()
    with backend_imports(ROOT/'pacer/backend'):
        from desktop import product_updates
        with pytest.raises(product_updates.UpdateError,match='update_from_main_installation'):
            product_updates.load_feed(pacer,{})


@pytest.mark.parametrize('channel', ['stable', 'preview'])
def test_pacer_update_requires_a_released_package_on_each_channel(tmp_path, channel):
    with backend_imports(ROOT/'pacer/backend'):
        from desktop import product_updates as updates
        expected = dict(product_id='uma-cut', version='0.8.13', channel=channel)
        package = tmp_path/'candidate.zip'
        assert updates.manifest_channel({'distribution': channel}) is None
        assert updates.manifest_channel({'release_channel': channel}) == channel
        for ready, holds in [(False, []), (True, ['pending']), (True, [])]:
            data = dict(schema_version='uma.product_package.v1', product_id=expected['product_id'],
                        version=expected['version'], release_channel=channel, entrypoint='app.exe',
                        files=['app.exe'], publication_ready=ready, release_holds=holds)
            with ZipFile(package, 'w') as archive:
                archive.writestr('product-package-manifest.json', json.dumps(data))
                archive.writestr('app.exe', b'test')
            if ready and not holds:
                assert updates.inspect_archive(package, expected)[1] == data
            else:
                with pytest.raises(updates.UpdateError, match='candidate_not_released'):
                    updates.inspect_archive(package, expected)


def test_legacy_migration_skips_unsafe_and_never_overwrites(api,tmp_path):
    old=create_root(tmp_path/'legacy',edition='enhanced')
    req=dict(action='migrate_local_settings', source=str(old))
    m=api.m
    write(old/m.STORAGE,dict(schema_version='maauma.pacer_storage_policy.v1',retention_minutes=30))
    write(old/api.s.AUTH,dict(invalid=True))
    write(old/'config/public-connection.json',dict(endpoint='ignored'))
    write(old/'backend/runs/mfa-accounts.json',dict(unrelated=True))
    write(api.root/'backend/data/harvest/catalog.json',dict(version=1,skills=[],factors=[]))
    write(old/m.HARVEST,dict(version=1,skills=[],factors=[],
          selection=dict(skill_list_id='',factor_profile_id='',rerolls=2,tp_budget=4,jewel_budget=300)))
    good=dict(id='ordinary',name='通用方案',recipe=dict(
              setup={'character_id':'101001','character_name':'示例','support_deck':1,'borrow_min_level':'50'},
              targets={'speed':'1500','stamina':'900','power':'1200','guts':'750','wisdom':'1000'},running_style='middle',
              larc_policy=dict(variant='baseline',revision='2.3')),
              mode_settings=dict(ace_career_cycle=dict(cycle_budget=dict(max_tp_items=20,max_carrots=60))))
    custom=dict(id='other',name='自定义',recipe=dict(setup={},larc_policy=dict(variant='baseline',revision='2.3',
                attribute_weights={'speed':99})))
    extension=dict(id='extension',name='扩展',recipe=dict(larc_policy=dict(variant='baseline',revision='99.99')))
    write(old/m.WORKFLOWS,dict(schema_version=m.SCHEMA, builds=[good,custom,extension],selected_build_id='extension'))
    preview=api.s.dispatch(api.root,req)
    assert preview['status']=='migration_preview' and len(preview['files'])==3
    assert not (api.root/m.WORKFLOWS).exists()
    result=api.s.dispatch(api.root,dict(req,dry_run=False))
    assert result['imported']==3 and result['restart_required']
    assert len(result['skipped'])==1
    assert not (api.root/api.s.AUTH).exists() and not (api.root/'config/public-connection.json').exists()
    assert not (api.root/'backend/runs/mfa-accounts.json').exists()
    harvest=read(api.root/m.HARVEST)
    assert harvest['selection']['tp_budget']==harvest['selection']['jewel_budget']==0
    data=read(api.root/m.WORKFLOWS)
    assert [b['id'] for b in data['builds']]==['ordinary']
    assert data['builds'][0]['mode_settings']['ace_career_cycle']['cycle_budget']['max_tp_items']==0
    assert data['selected_build_id']=='ordinary'
    assert data['builds'][0]['recipe']['running_style']=='middle'
    assert data['builds'][0]['recipe']['targets']['speed']==1500
    assert data['builds'][0]['recipe']['setup']['borrow_min_level']==50
    assert 'max_tp_items' not in data['builds'][0]['recipe']
    assert len(read(old/m.WORKFLOWS)['builds'])==3
    again=api.s.dispatch(api.root,dict(req,dry_run=False))
    assert again['imported']==0 and not again['restart_required']
    assert len(again['skipped'])==3
    with backend_imports(ROOT/'pacer/backend'):
        from core.career_workflow_library_v2 import normalize_library_v2
        assert normalize_library_v2(data)['selected_build_id']=='ordinary'


def release_pair(root):
    """Use the actual patch reader with one replacement and one unchanged member."""
    original=(root/'public-package-manifest.json').read_bytes()
    updated=json.dumps(manifest('0.8.1')).encode()
    app=b'patch-version'
    suite=(root/'maauma-suite.json').read_bytes()
    inventory={'public-package-manifest.json':updated,'app.exe':app,'maauma-suite.json':suite}
    digest=lambda data:sha256(data).hexdigest()
    full=io.BytesIO()
    with ZipFile(full,'w') as z:
        for name,content in inventory.items():
            z.writestr(name,content)
        z.comment=b'*' * 3000  # Keep the full release larger than the patch.
    body=full.getvalue()
    patch_id='fp_'+'9'*32
    identity=dict(component_id='base',product_id='umaa-public',from_version='0.8.0',version='0.8.1',
                  base_version='0.8.1',channel='preview',target_archive_sha256=digest(body),
                  from_manifest_sha256=digest(original),target_manifest_sha256=digest(updated),patch_id=patch_id)
    meta=dict(**identity,schema_version='maauma.file_patch_manifest.v1',
              target_manifest_member='target-manifest.json',target_manifest_name='public-package-manifest.json',
              target_files={k:dict(sha256=digest(v),size_bytes=len(v)) for k,v in inventory.items()},
              operations=[dict(mode='file',member='payload/app.exe',path='app.exe')],deleted=[])
    output=io.BytesIO()
    with ZipFile(output,'w') as z:
        z.writestr('maauma-file-patch.json',json.dumps(meta))
        z.writestr('target-manifest.json',updated)
        z.writestr('payload/app.exe',app)
    patch=output.getvalue()
    entry=dict(product_id='umaa-public',version='0.8.1',size_bytes=len(body),sha256=digest(body),
               url='/v1/public/downloads/999')
    descriptor=dict(**identity,schema_version='maauma.file_patch.v1',transfer='file_patch',
                    url='/v1/public/patches/'+patch_id+'/download',size_bytes=len(patch),sha256=digest(patch))
    return entry,body,descriptor,patch


def test_anonymous_file_patch_preserves_settings_and_rolls_back(api,monkeypatch):
    root=api.root
    write(root/'config/my_settings.json', {'my_pref': 'kept'})
    original=(root/'public-package-manifest.json').read_bytes()
    entry,_,descriptor,patch=release_pair(root)
    received=[]
    def route(root_arg,base,path,**kwargs):
        received.append(path)
        if path.startswith('/v1/public/catalog?'):
            return dict(schema_version='maauma.public_catalog.v1',components=[],base=entry)
        if path.startswith('/v1/public/patches?'):
            return dict(schema_version='maauma.patch_catalog.v1',patch=descriptor)
        if path==descriptor['url']:
            return io.BytesIO(patch)
        raise AssertionError(path)
    monkeypatch.setattr(api.s,'_public_wire_origin',route)
    ticket=Path(api.c.prepare(root)['ticket'])
    assert read(ticket)['entries'][0]['delivery']=='file_patch'
    assert len(received)==3 and not any('/suite/' in url for url in received)
    assert api.c.apply_prepared(root,ticket)['ok']
    assert (root/'app.exe').read_bytes()==b'patch-version'
    assert read(root/'config/my_settings.json')=={'my_pref':'kept'}
    assert api.c.rollback(root,ticket)['ok']
    assert (root/'public-package-manifest.json').read_bytes()==original
    assert (root/'app.exe').read_bytes()==b'old-version'


@pytest.fixture
def domestic(api,monkeypatch):
    from desktop.maauma_components_parts import archives
    full,body,descriptor,patch=release_pair(api.root)
    cos=api.s.COMMUNITY_COS+'/public/0.8.1/'
    full['public_download_url']=cos+'full.zip'
    descriptor['public_download_url']=cos+'patch.zip'
    catalog=dict(ok=True,schema_version='maauma.public_catalog.v1',components=[],base=full,
                 patches={'0.8.0':descriptor})
    files={full['public_download_url']:body,descriptor['public_download_url']:patch}
    lookup=api.s.COMMUNITY_ORIGIN+'/v1/public/patches?from_version=0.8.0&to_version=0.8.1&channel=preview'
    state=SimpleNamespace(catalog=catalog,full=full['public_download_url'],patch=descriptor['public_download_url'],
                          files=files,lookup=lookup,reply=None,seen=[])
    def opener(*handlers):
        def get(request,timeout):
            url=request.full_url
            state.seen.append(url)
            assert set(k.lower() for k in request.headers)=={'user-agent','accept'}
            if url==lookup:
                assert timeout<=8 and state.reply is not None
                if isinstance(state.reply,Exception):
                    raise state.reply
                return io.BytesIO(state.reply)
            assert any(isinstance(h,ProxyHandler) and h.proxies=={} for h in handlers)
            if url==api.s.COMMUNITY_PREVIEW_CATALOG:
                return io.BytesIO(json.dumps(catalog).encode())
            assert url in files, url
            return io.BytesIO(files[url])
        return SimpleNamespace(open=get)
    monkeypatch.setattr(api.s,'build_opener',opener)
    monkeypatch.setattr(archives,'build_opener',opener)
    return state


@pytest.mark.parametrize('has_patch',[True,False])
def test_prepared_info_restores_only_the_last_verified_download(api,domestic,has_patch,monkeypatch):
    if not has_patch:
        domestic.catalog['patches']={}
    prepared=api.c.prepare(api.root)
    assert api.s.dispatch(api.root,{'action':'info'})['prepared_ticket']==prepared['ticket']
    from desktop.maauma_components_parts import tickets
    monkeypatch.setattr(tickets, '_digest', Mock(side_effect=AssertionError('rehashing the archive')))
    monkeypatch.setattr(Path, 'iterdir', Mock(side_effect=AssertionError('scanning staged folders')))
    calls=list(domestic.seen)
    for _ in range(2):
        info=api.s.info(api.root)
        assert info['prepared_ticket']==prepared['ticket']
        assert info['prepared_version']==prepared['version']=='0.8.1'
    assert domestic.seen==calls


def test_prepared_info_does_not_pick_an_older_or_copied_download(api,monkeypatch):
    from shutil import copytree
    route(api,monkeypatch)
    first=api.c.prepare(api.root)
    route(api,monkeypatch,version='0.8.2')
    latest=api.c.prepare(api.root)
    assert first['ticket']!=latest['ticket']
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN)
    assert api.s.info(api.root)['prepared_ticket']==latest['ticket']
    copied=copytree(api.root,api.root.parent/'copied')
    assert api.s.info(copied)['prepared_ticket'] is None
    Path(latest['ticket']).unlink()
    assert api.s.info(api.root)['prepared_ticket'] is None
    assert Path(first['ticket']).is_file()


@pytest.mark.parametrize('change', ['missing', 'corrupt', 'ticket', 'manifest', 'applied', 'rollback',
                                    'transaction', 'channel', 'session', 'new_check', 'failed_check'])
def test_prepared_info_does_not_revive_an_invalid_or_superseded_stage(api,monkeypatch,change):
    root=api.root
    route(api,monkeypatch)
    ticket=Path(api.c.prepare(root)['ticket'])
    assert api.s.info(root)['prepared_ticket']==str(ticket)
    package=ticket.parent/'base.zip'
    if change=='missing':
        package.unlink()
    elif change=='corrupt':
        package.write_bytes(b'x'*package.stat().st_size)
    elif change=='ticket':
        write(ticket,{**read(ticket),'base_version':'0.8.2'})
    elif change=='manifest':
        write(root/'public-package-manifest.json',manifest('0.8.2'))
    elif change in ('applied','rollback'):
        phase='installed' if change=='applied' else 'rolled_back'
        write(ticket.parent/'journal.json',dict(phase=phase))
        write(root/api.c.TRANSACTION,dict(ticket=str(ticket),phase=phase))
    elif change=='transaction':
        write(root/api.c.TRANSACTION,dict(ticket=str(ticket),phase='applying'))
    elif change=='channel':
        api.s.configure(root,api.s.COMMUNITY_ORIGIN,channel='stable')
        api.s.configure(root,api.s.COMMUNITY_ORIGIN,channel='preview')
    elif change=='session':
        monkeypatch.setenv('MAAUMA_SESSION_CATALOG','test-session')
    elif change=='new_check':
        route(api,monkeypatch,version='0.8.0')
        assert api.c.prepare(root)['status']=='current'
    else:
        route(api,monkeypatch,version='0.8.2',broken=True)
        with pytest.raises(api.u.UpdateError):
            api.c.prepare(root)
    info=api.s.info(root)
    assert info['prepared_ticket'] is info['prepared_version'] is None
    assert ticket.is_file()
    if change=='rollback':
        assert info['retryable_ticket']==str(ticket)


@pytest.mark.parametrize('has_patch', [True, False])
def test_identical_offer_rechecks_archive_without_new_stage_or_network_bytes(api, domestic, has_patch):
    from desktop.update_progress import ProgressReporter
    if not has_patch:
        domestic.catalog['patches'] = {}
    first = api.c.prepare(api.root)
    original = Path(first['ticket']).read_bytes()
    events = []
    second = api.c.prepare(api.root, progress=ProgressReporter(events.append))
    assert second['reused'] and second['ticket'] == first['ticket']
    assert Path(first['ticket']).read_bytes() == original
    assert api.s.info(api.root)['prepared_ticket'] == first['ticket']
    assert domestic.seen == [api.s.COMMUNITY_PREVIEW_CATALOG,
                             domestic.patch if has_patch else domestic.full, api.s.COMMUNITY_PREVIEW_CATALOG]
    assert list((api.root / 'updates/suite-staged').iterdir()) == [Path(first['ticket']).parent]
    assert events[-1]['completed_items'] == 1 and events[-1]['overall_received_bytes'] == 0
    assert any(e['verification_step'] == 'archive_integrity' for e in events)
    assert api.c.apply_prepared(api.root, second['ticket'])['ok']
    assert (api.root / 'app.exe').read_bytes() == b'patch-version'


def test_failed_catalog_recheck_clears_previously_prepared_selection(api, domestic, monkeypatch):
    first = api.c.prepare(api.root)
    monkeypatch.setattr(api.s, 'public_catalog', Mock(side_effect=api.s.ServiceError('service_unavailable')))
    with pytest.raises(api.s.ServiceError, match='service_unavailable'):
        api.c.prepare(api.root)
    assert api.s.info(api.root)['prepared_ticket'] is None
    assert Path(first['ticket']).is_file()


@pytest.mark.parametrize('change', ['source', 'entry', 'patch', 'no_patch', 'corrupt', 'local_changed'])
def test_recheck_requires_same_source_descriptors_and_usable_local_files(api, domestic, change):
    first = api.c.prepare(api.root)
    if change == 'source':
        api.s.configure(api.root, api.s.COMMUNITY_ORIGIN, download_source='cos')
    elif change == 'entry':
        domestic.catalog['base']['url'] = '/v1/public/downloads/another'
    elif change == 'patch':
        domestic.catalog['patches']['0.8.0']['url'] = '/v1/public/patches/another/download'
    elif change == 'no_patch':
        domestic.catalog['patches'] = {}
    elif change == 'corrupt':
        archive = Path(first['ticket']).with_name('base-patch.zip')
        archive.write_bytes(b'x' * archive.stat().st_size)
    else:
        # The manifest is unchanged but one file reused by this patch no longer matches.
        (api.root / 'maauma-suite.json').write_bytes(b'{}')
    second = api.c.prepare(api.root)
    assert second['ticket'] != first['ticket'] and not second.get('reused')
    assert domestic.seen[-1] == (domestic.full if change in ('no_patch','local_changed') else domestic.patch)
    assert api.s.info(api.root)['prepared_ticket'] == second['ticket']


def test_prepared_helper_rebuilt_only_when_abandoned(api,monkeypatch):
    # launch_install only stages files and returns the GUI command. Never execute it.
    route(api,monkeypatch)
    ticket=Path(api.c.prepare(api.root)['ticket'])
    (api.root/'runtime').mkdir()
    (api.root/'runtime/python.exe').write_bytes(b'placeholder')
    def stage():
        return api.c.launch_install(api.root,ticket,parent_pid=42)
    assert stage()['status']=='installer_ready'
    request=ticket.parent/'helper/request.json'
    original=request.read_bytes()
    for live in (None,{ticket.parent.name}):
        monkeypatch.setattr(api.c,'_live_suite_helpers',lambda _:live)
        with pytest.raises(api.u.UpdateError,match='installer_already_prepared'):
            stage()
        assert request.read_bytes()==original
    monkeypatch.setattr(api.c,'_live_suite_helpers',lambda _:set())
    assert stage()['status']=='installer_ready'
    monkeypatch.setattr(api.c,'_download_owner_exited',lambda pid:False)
    with pytest.raises(api.u.UpdateError,match='installer_already_prepared'):
        api.c.launch_install(api.root,ticket,parent_pid=43)
    monkeypatch.setattr(api.c,'_download_owner_exited',lambda pid:pid==42)
    assert api.c.launch_install(api.root,ticket,parent_pid=43)['status']=='installer_ready'
    assert read(request)['parent_pid']==43
    original=request.read_bytes()
    write(ticket.parent/'journal.json',{'phase':'applying'})
    with pytest.raises(api.u.UpdateError,match='installer_already_prepared'):
        stage()
    assert request.read_bytes()==original


@pytest.mark.parametrize('base',['override','fallback','local'])
def test_prepared_idle_guard_checks_the_same_lock_folders_as_gui(api,monkeypatch,base):
    override=api.root/'test-override'
    local=api.root/'test-local'
    monkeypatch.setenv('LOCALAPPDATA',str(local))
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT',str(override) if base!='local' else '')
    directory={'override':override,'fallback':api.root/'temp','local':local}[base]/'UmaSuite/device-locks'
    directory.mkdir(parents=True)
    lock=directory/'synthetic.lock'
    lock.write_bytes(b'0')
    original=Path.open
    def busy(path,*args,**kwargs):
        if path==lock:
            raise PermissionError()
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',busy)
    with pytest.raises(api.u.UpdateError,match='device_busy'):
        api.c._assert_idle(api.root)
    lock.unlink()
    api.c._assert_idle(api.root)


@pytest.mark.parametrize('has_patch',[True,False])
def test_direct_cos_catalog_and_archive_without_worker(api,domestic,has_patch):
    if not has_patch:
        domestic.catalog['patches']={}
    stale_component(api)
    ticket=Path(api.c.prepare(api.root)['ticket'])
    assert domestic.seen==[api.s.COMMUNITY_PREVIEW_CATALOG, domestic.patch if has_patch else domestic.full]
    row,=read(ticket)['entries']
    assert row['kind']=='base' and (row.get('delivery')=='file_patch')==has_patch
    assert api.c.apply_prepared(api.root,ticket)['ok']
    assert (api.root/'app.exe').read_bytes()==b'patch-version'
    assert api.c.rollback(api.root,ticket)['ok']
    assert (api.root/'app.exe').read_bytes()==b'old-version'


@pytest.mark.parametrize('preference',['cn','overseas'])
def test_connectivity_probes_preferred_catalog_and_head_only(api,domestic,monkeypatch,preference):
    import urllib.request
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,api_transport=preference)
    url=(api.s.COMMUNITY_PREVIEW_CATALOG if preference=='cn'
         else api.s.COMMUNITY_ORIGIN+'/v1/public/catalog?channel=preview')
    def probe(request,timeout):
        domestic.seen.append((request.method,request.full_url))
        if request.method=='GET':
            return io.BytesIO(json.dumps(domestic.catalog).encode())
        response=io.BytesIO()
        response.status=200
        return response
    monkeypatch.setattr(urllib.request,'build_opener',lambda *handlers: SimpleNamespace(open=probe))
    monkeypatch.setattr(urllib.request,'getproxies',lambda:{})
    result=api.s.dispatch(api.root,dict(action='check_update_connectivity'))
    assert result['downloaded_payload_bytes']==0 and all(row['ok'] for row in result['checks'])
    assert sorted(domestic.seen)==sorted([('GET',url),('HEAD',domestic.full)]*2)


@pytest.mark.parametrize('cause',[TimeoutError(),socket.gaierror(),ConnectionRefusedError()])
def test_old_catalog_unreachable_lookup_falls_back_to_verified_cos_package(api,domestic,cause):
    del domestic.catalog['patches']
    from desktop.update_progress import ProgressReporter
    domestic.reply=URLError(cause)
    events=[]
    ticket=Path(api.c.prepare(api.root,progress=ProgressReporter(events.append))['ticket'])
    assert any(e.get('transfer_kind')=='full' and e.get('fallback_reason')=='patch_lookup_unavailable'
               for e in events)
    assert domestic.seen==[api.s.COMMUNITY_PREVIEW_CATALOG,domestic.lookup,domestic.full]
    row,=read(ticket)['entries']
    assert row['file']=='base.zip' and 'patch_entry' not in row
    assert api.c.apply_prepared(api.root,ticket)['ok']
    assert (api.root/'app.exe').read_bytes()==b'patch-version'


def test_lookup_timeout_cannot_bypass_full_archive_hash(api,domestic):
    del domestic.catalog['patches']
    domestic.reply=TimeoutError()
    domestic.files[domestic.full]+=b'bad'
    with pytest.raises(api.u.UpdateError,match='package_integrity_failed'):
        api.c.prepare(api.root)
    assert (api.root/'app.exe').read_bytes()==b'old-version'


@pytest.mark.parametrize('reply',[403,503,b'not JSON',b'{"ok":false}',b'{"ok":true}',
                                  URLError(ssl.SSLCertVerificationError())])
def test_old_catalog_failed_response_is_not_no_patch(api,domestic,reply):
    del domestic.catalog['patches']
    domestic.reply=HTTPError(domestic.lookup,reply,'error',{},io.BytesIO(b'{}')) if isinstance(reply,int) else reply
    with pytest.raises(api.s.ServiceError):
        api.c.prepare(api.root)
    assert domestic.seen==[api.s.COMMUNITY_PREVIEW_CATALOG,domestic.lookup]


@pytest.mark.parametrize('case',['bad_map','wrong_target','damaged_patch'])
def test_bad_inline_patch_cannot_silently_switch_delivery(api,domestic,case):
    if case=='bad_map':
        domestic.catalog['patches']=[]
    elif case=='wrong_target':
        domestic.catalog['patches']['0.8.0']['target_archive_sha256']='0'*64
    else:
        domestic.files[domestic.patch]+=b'bad'
    with pytest.raises((api.s.ServiceError,api.u.UpdateError),match='service_mismatch|patch_descriptor_invalid|patch_integrity_failed'):
        api.c.prepare(api.root)
    assert domestic.full not in domestic.seen
    assert (api.root/'app.exe').read_bytes()==b'old-version'


@pytest.mark.parametrize('kind,public',[('base',True),('base',False),('pacer',False)])
def test_legacy_lookup_errors_do_not_select_full_archive(api,monkeypatch,tmp_path,kind,public):
    from desktop import maauma_file_patches as patches
    root=create_root(tmp_path/'legacy',edition='enhanced')
    failure=api.s.transport.mark(api.s.ServiceError('service_unavailable'),TimeoutError())
    monkeypatch.setattr(api.s,'patch_catalog',Mock(side_effect=failure))
    monkeypatch.setattr(api.c,'download',Mock(side_effect=AssertionError('unexpected fallback')))
    with pytest.raises(api.s.ServiceError,match='service_unavailable'):
        patches.prepare_transfer(root,tmp_path,kind=kind,public=public,source_version='0.8.0',
                                 full={'version':'0.8.1'},trace_id=None)


def test_install_checks_device_occupancy_before_touching_files(api,monkeypatch):
    route(api,monkeypatch)
    ticket=Path(api.c.prepare(api.root)['ticket'])
    blocked=Mock(side_effect=api.u.UpdateError('device_busy'))
    from desktop.maauma_components_parts import installation
    monkeypatch.setattr(installation,'_assert_idle',blocked)
    with pytest.raises(api.u.UpdateError,match='device_busy'):
        api.c.apply_prepared(api.root,ticket)
    assert blocked.call_count==1 and (api.root/'app.exe').read_bytes()==b'old-version'


def test_community_archive_and_patch_never_use_old_service(api, monkeypatch):
    wire=Mock()
    monkeypatch.setattr(api.s,'_public_wire_origin',wire)
    api.s.public_wire(api.root,'/v1/public/downloads/42',binary=True)
    api.s.public_wire(api.root,'/v1/public/patches?from_version=0.8.0&to_version=0.8.1&channel=preview')
    assert [call.args[1] for call in wire.call_args_list]==[api.s.COMMUNITY_ORIGIN]*2


def test_community_catalog_transport_fallback(api, monkeypatch):
    error=api.s.ServiceError('service_unavailable')
    error.maauma_transport_retryable=True
    wire=Mock(side_effect=[error,{'ok':True}])
    monkeypatch.setattr(api.s,'_public_wire_origin',wire)
    api.s.public_wire(api.root,'/v1/public/catalog?channel=preview')
    assert [call.args[1] for call in wire.call_args_list]==[api.s.COMMUNITY_COS,api.s.COMMUNITY_ORIGIN]

def test_upgrade_without_public_settings_uses_community_defaults(api,monkeypatch):
    stale_component(api)
    (api.root/api.s.PUBLIC_CONFIG).unlink()
    write(api.root/'config/update-source.json',{'private_service':True,'channel':'preview'})
    write(api.root/api.s.CONFIG,{'base_url':'https://old.invalid','channel':'stable'})
    assert api.s.config(api.root)==dict(base_url=api.s.COMMUNITY_ORIGIN,channel='preview',
                                       download_source='auto',api_transport='cn')
    active=api.s.info(api.root)
    assert not active['configured'] and active['base_url']==api.s.COMMUNITY_ORIGIN
    opener=Mock()
    opener.open.return_value=io.BytesIO(json.dumps(dict(ok=True,schema_version='maauma.public_catalog.v1',
                                                     components=[],base=None)).encode())
    monkeypatch.setattr(api.s,'build_opener',Mock(return_value=opener))
    assert api.s.public_catalog(api.root)['base'] is None
    request=opener.open.call_args.args[0]
    assert request.full_url==api.s.COMMUNITY_COS+'/public/community/preview/catalog.json'
    assert not request.has_header('Authorization')
    assert not (api.root/api.s.PUBLIC_CONFIG).exists()
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,'stable','auto','cn')
    opener.open.return_value=io.BytesIO(json.dumps(dict(ok=True,schema_version='maauma.public_catalog.v1',
                                                       components=[],base=None)).encode())
    assert api.s.public_catalog(api.root)['base'] is None
    assert opener.open.call_args.args[0].full_url==api.s.COMMUNITY_COS+'/public/community/stable/catalog.json'
    api.s.configure(api.root,api.s.COMMUNITY_ORIGIN,'preview','origin','overseas')
    assert api.s.config(api.root)['download_source']=='origin'
    assert read(api.root/api.s.CONFIG)['base_url']=='https://old.invalid'
    assert read(api.root/api.s.AUTH)=={'unusable':True}
    api.s._wire_origin.assert_not_called()
