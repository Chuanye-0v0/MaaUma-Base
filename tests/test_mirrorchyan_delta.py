"""Build offline Mirror archives and compare against the real release writer."""
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'public-package-manifest.json'


@pytest.fixture(scope='module')
def api():
    spec = importlib.util.spec_from_file_location('release_writer',ROOT/'scripts/build_release_patches.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    with backend_imports(ROOT/'backend'):
        from desktop import mirrorchyan_delta as delta, maauma_components as mc, maauma_file_patches as fp
        from desktop.product_updates import UpdateError
        yield SimpleNamespace(**locals())


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode('utf8')


def meta(raw):
    return dict(size_bytes=len(raw), sha256=sha256(raw).hexdigest())


def write_delta(case):
    with ZipFile(case.native,'w',compression=ZIP_DEFLATED,compresslevel=1) as archive:
        archive.writestr('changes.json',case.raw_changes or encode(case.changes))
        for name, value in reversed(list(case.payload.items())):
            archive.writestr(name,value)


def package(api,tmp_path,*,channel='preview',pinned=True,alter_index=None):
    root = tmp_path/'program'
    work = root/'updates/suite-staged/isolated'
    work.mkdir(parents=True)
    source, target = '1.1.3', '2.1.0'
    before = {'app.exe':b'unchanged'*5000,'lib/长期.bin':b'same','lib/run.py':b'old',
              'retired/old':b'obsolete','config/public-defaults.json':b'old defaults',
              'appsettings.json':b'original','local_backend.json':b'defaults',
              'pacer/portable_config.json':b'not local preferences'}
    after = {**before,'lib/run.py':b'new', 'new/place.txt':b'target'}
    del after['retired/old']
    def keep(p):
        return p in api.mc.MUTABLE or api.mc.preserved(p)
    if pinned:
        after['config/public-defaults.json']=b'updated defaults'
    for names,version in ((before,source),(after,target)):
        manifest = dict(schema_version='umaa.public_package.v1',product_id='umaa-public',
                        edition='community',version=version,base_version=version,publication_ready=True,
                        release_holds=[],entrypoint='app.exe',files=sorted(names,reverse=True))
        if version==target and pinned:
            index = {p:meta(names[p]) for p in names}
            if alter_index:
                alter_index(index)
            manifest['mirror_file_inventory']=index
        names[MANIFEST]=encode(manifest)
    for path,data in before.items():
        location=root/path
        location.parent.mkdir(parents=True,exist_ok=True)
        location.write_bytes(data)
    full=tmp_path/'target.zip'
    with ZipFile(full,'w') as archive:
        for name,data in sorted(after.items()):
            archive.writestr(name,data)
    with ZipFile(full) as archive:
        if alter_index:
            # Both gates must reject a malformed index. Rebuild the actual
            # file digests independently to exercise the client as well.
            with pytest.raises(ValueError, match='^mirror_file_inventory_mismatch$'):
                api.builder.archive_inventory(archive,api.mc)
            entries={name:meta(raw) for name,raw in after.items()}
        else:
            entries=api.builder.archive_inventory(archive,api.mc)
    payload={path:after[path] for path in after if after[path]!=before.get(path)}
    changed=sorted(path for path in payload if not keep(path))
    deleted=sorted(before.keys()-after.keys())
    release=api.builder._make_delta(full, channel,
        {'sha256':sha256(full.read_bytes()).hexdigest(),'bytes':full.stat().st_size},entries,
        changed,deleted,source,target,sha256(before[MANIFEST]).hexdigest(),tmp_path,api.fp)
    entry=release['entry']
    expected=(tmp_path/release['file']).read_bytes()
    native=work/'transport.zip'
    output=work/'base-patch.zip'
    changes=dict(added=sorted(after.keys()-before.keys()),
                 modified=sorted(payload.keys()&before.keys()),deleted=deleted,
                 added_dir=['new/'],deleted_dir=['retired'])
    raw_changes=None
    return SimpleNamespace(**locals())


def attempt(api,case):
    write_delta(case)
    return api.delta.convert(case.root,case.native,case.output,case.entry)


def reject(api,case):
    with pytest.raises(api.UpdateError,match='^mirror_delta_invalid$'):
        attempt(api,case)
    assert not case.output.exists()
    assert not list(case.work.glob('*.tmp'))


@pytest.mark.parametrize('channel',['stable','preview'])
@pytest.mark.parametrize('pinned',[False,True])
def test_exact_public_zip_both_channels(api,tmp_path,channel,pinned):
    case=package(api,tmp_path,pinned=pinned,channel=channel)
    if pinned:
        for path in case.before:
            if case.keep(path):
                (case.root/path).write_bytes(b'private preferences')
    case.payload['new/']=b''
    assert attempt(api,case)==case.output
    assert case.output.read_bytes()==case.expected
    plan=api.fp.inspect(case.output,case.entry)
    assert [op['path'] for op in plan['operations']]==case.changed
    with ZipFile(case.output) as archive:
        assert json.loads(archive.read(api.fp.MANIFEST))['deleted']==['retired/old']
    assert (case.root/'retired/old').read_bytes()==b'obsolete'
    assert not (case.root/'new').exists()
    assert (case.root/'appsettings.json').read_bytes()==(b'private preferences' if pinned else b'original')
    assert b'private preferences' not in case.output.read_bytes()


def test_missing_optional_lists_and_protected_source_absent(api,tmp_path):
    case=package(api,tmp_path)
    del case.changes['added_dir'],case.changes['deleted_dir']
    (case.root/'appsettings.json').unlink()
    assert attempt(api,case).read_bytes()==case.expected


@pytest.mark.parametrize('name',['../bad','./x','d:/file','/abs','a//file',r'a\file','a/../file',
                                 'abc.','nul.txt','ab:cd','t ','a/b|c','x*','new','NEW/fake','a\x00b'])
def test_reject_unsafe_members_and_aliases(api,tmp_path,name):
    case=package(api,tmp_path)
    case.changes['added'].append(name)
    case.payload[name]=b'not a target'
    reject(api,case)
    assert not (tmp_path/'bad').exists()


@pytest.mark.parametrize('case_name',['link','linked-dir','device','reparse','alias','extra','missing',
    'delete-other','delete-config','directory-overreach','cross-list','duplicate','unknown-key','duplicate-json',
    'bad-array','missing-target','source-hash','target-hash','patch-hash','patch-size','payload-hash',
    'default-content','local-changed','foreign-channel','wrong-source','nonpublic','protected-mutable',
    'old-default-absent','oversize','too-many','metadata-limit','source-link'])
def test_reject_untrusted_instructions_and_mismatches(api,tmp_path,monkeypatch,case_name):
    c=package(api,tmp_path,pinned=case_name not in ('old-default-absent','local-changed'))
    if case_name in ('link','linked-dir','device','reparse'):
        name='new/' if case_name=='linked-dir' else 'lib/run.py'
        item=ZipInfo(name)
        item.create_system=3
        item.external_attr={'link':0o120777<<16,'linked-dir':0o120777<<16,
                           'device':0o060644<<16,'reparse':0x400}[case_name]
        c.payload[item]=c.payload.pop(name,b'')
    elif case_name=='alias':c.payload['LIB/RUN.py']=b'alias'
    elif case_name=='extra':c.payload['unknown']=b'extra'
    elif case_name=='missing':del c.payload['new/place.txt']
    elif case_name=='delete-other':c.changes['deleted'].append('local-only')
    elif case_name=='delete-config':c.changes['deleted'].append('config/public-defaults.json')
    elif case_name=='directory-overreach':c.changes['deleted_dir'].append('config')
    elif case_name=='cross-list':c.changes['modified'].append('new/place.txt')
    elif case_name=='duplicate':c.changes['added']*=2
    elif case_name=='unknown-key':c.changes['execute']='noop'
    elif case_name=='duplicate-json':c.raw_changes=b'{"added":[],'+encode(c.changes)[1:]
    elif case_name=='bad-array':c.changes['added']='new/place.txt'
    elif case_name=='missing-target':del c.payload[MANIFEST]
    elif case_name=='source-hash':(c.root/MANIFEST).write_bytes(c.before[MANIFEST]+b' ')
    elif case_name=='target-hash':c.payload[MANIFEST]+=b' '
    elif case_name=='patch-hash':c.entry['sha256']='c'*64
    elif case_name=='patch-size':c.entry['size_bytes']+=1
    elif case_name=='payload-hash':c.payload['lib/run.py']=b'wrong content'
    elif case_name=='default-content':c.payload['config/public-defaults.json']=b'tampered'
    elif case_name=='local-changed':(c.root/'lib/长期.bin').write_bytes(b'different')
    elif case_name=='foreign-channel':c.entry['channel']='private'
    elif case_name=='wrong-source':c.entry['from_version']='1.0.1'
    elif case_name=='nonpublic':c.entry['component_id']='pacer'
    elif case_name=='protected-mutable':
        c.changes['modified'].append('pacer/portable_config.json')
        c.payload['pacer/portable_config.json']=b'tampered'
    elif case_name=='old-default-absent':(c.root/'appsettings.json').unlink()
    elif case_name=='oversize':monkeypatch.setattr(api.delta.updates,'MAX_UNPACKED',1000)
    elif case_name=='too-many':monkeypatch.setattr(api.delta.updates,'MAX_FILES',3)
    elif case_name=='metadata-limit':c.raw_changes=b' '* (4*1024**2)+encode(c.changes)
    elif case_name=='source-link':os.link(c.root/'lib/run.py',tmp_path/'alias')
    reject(api,c)


def test_do_not_overwrite_an_existing_output(api,tmp_path):
    c=package(api,tmp_path)
    c.output.write_bytes(b'existing')
    with pytest.raises(api.UpdateError):attempt(api,c)
    assert c.output.read_bytes()==b'existing'


def test_never_stage_over_program_files(api,tmp_path):
    c=package(api,tmp_path)
    c.output=c.root/'replace-program.zip'
    reject(api,c)


@pytest.mark.parametrize('removed', ['appsettings.json','config/options.json','local_backend.json',
                                     'pacer/portable_config.json','pacer/config/options.json','runs/record'])
def test_protected_deletion_cannot_be_requested_even_if_omitted_by_target(api,removed):
    files={MANIFEST,'app.exe'}
    changes={'deleted':[removed],'modified':[MANIFEST]}
    with pytest.raises(api.UpdateError):
        api.delta._check_changes(changes, files|{removed},files,{MANIFEST,'changes.json'},set())


def test_directory_symlink_in_source_is_not_traversed(api,tmp_path):
    c=package(api,tmp_path)
    link=c.root/'new'
    try:
        link.symlink_to(tmp_path,target_is_directory=True)
    except OSError:
        pytest.skip('Directory symlinks are not available for this filesystem')
    reject(api,c)
    assert not (tmp_path/'place.txt').exists()


def test_invalid_zip_and_partial_write_never_publish(api,tmp_path,monkeypatch):
    c=package(api,tmp_path)
    c.native.write_bytes(b'not a zip')
    with pytest.raises(api.UpdateError):
        api.delta.convert(c.root,c.native,c.output,c.entry)
    def broken(*args,**kw):
        raise OSError('write failed to a private location')
    monkeypatch.setattr(api.delta,'_stream',broken)
    reject(api,c)


@pytest.mark.parametrize('bad', [
    lambda idx: idx.pop('app.exe'),
    lambda idx: idx.pop('appsettings.json'),
    lambda idx: idx.update({MANIFEST:meta(b'')}),
    lambda idx: idx.update({'../other':meta(b'')}),
    lambda idx: idx['lib/run.py'].update(sha256='a'*64),
    lambda idx: idx['lib/run.py'].update(size_bytes=9),
    lambda idx: idx['app.exe'].update(sha256='not-hex'),
    lambda idx: idx['app.exe'].update(sha256='a'*64),
    lambda idx: idx['app.exe'].update(size_bytes=True),
    lambda idx: idx['app.exe'].update(size_bytes=-1),
    lambda idx: idx['app.exe'].update(size_bytes=10**12),
    lambda idx: idx['app.exe'].update(url='untrusted'),
    lambda idx: idx['app.exe'].pop('sha256'),
])
def test_index_invalid_even_when_member_manifest_digest_matches(api,tmp_path,bad):
    reject(api,package(api,tmp_path,alter_index=bad))


def test_index_skips_local_file_reads_and_original_installer_checks_reuse(api,tmp_path,monkeypatch):
    c=package(api,tmp_path)
    (c.root/'app.exe').write_bytes(b'damaged')
    opened=[]
    original=Path.open
    def record(path,*a,**kw):
        if path.is_relative_to(c.root) and not path.is_relative_to(c.work):
            opened.append(path)
        return original(path,*a,**kw)
    with monkeypatch.context() as guarded:
        guarded.setattr(Path,'open',record)
        assert attempt(api,c).read_bytes()==c.expected
    assert opened==[c.root/MANIFEST]
    plan=api.fp.patch_plan(c.root,c.work,dict(kind='base',file=c.output.name,patch_entry=c.entry),verify=None)
    try:
        with pytest.raises(api.fp.LocalMismatch):
            api.fp.validate_reuse(c.root,plan['sources'])
        (c.root/'app.exe').write_bytes(c.before['app.exe'])
        api.fp.validate_reuse(c.root,plan['sources'])
    finally:
        api.fp.close([plan])
