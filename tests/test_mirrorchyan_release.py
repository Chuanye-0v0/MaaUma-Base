"""Synthetic, offline checks for the single release input accepted by the mirror."""
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys
from zipfile import ZipFile, ZipInfo

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_mirrorchyan_release.py'
spec = importlib.util.spec_from_file_location('check_mirrorchyan_release', SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
V = '0.8.14'
NAME = f'maauma-community-{V}-windows-x64.zip'


def fixture():
    release = dict(product_id='umaa-public', version=V, base_version=V, edition='community',
                   publication_ready=True, published=True, publication_authorized=True,
                   release_stage='stable', release_holds=[], local_preparation_only=False,
                   local_review_candidate=False)
    data = {
        'MFAAvalonia.exe': b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\x00\x00\x64\x86',
        'maauma-edition.json': dict(release, user_library_included=False),
        'maauma-suite.json': dict(base_product_id='umaa-public', edition='community', base_version=V),
        'interface.json': {'version': V},
        'pacer/test.txt': b'example',
        checker.PACER: dict(product_id='uma-cut', version=V, compatible_base_version=V,
                          edition='community', embedded_edition='community', release_channel='stable',
                          distribution='open-source', publication_ready=True, files=['test.txt']),
        'backend/runs/support-card-library/art/1.png': b'fixture',
        'config/public-defaults.json': {'connection': None},
        'config/public-update.json': {'base_url': 'https://example.invalid'},
        'config/update-source.json': {'feed_url': 'https://example.invalid/catalog?channel=preview'},
    }
    data.update({name:b'# fixture' for name in checker.UPDATE_MODULES})
    data[checker.BASE] = dict(release, schema_version='umaa.public_package.v1',
                              entrypoint='MFAAvalonia.exe', files=sorted(data))
    return data


def package(folder, data):
    with ZipFile(folder / NAME, 'w') as z:
        for name, obj in data.items():
            z.writestr(name, obj if isinstance(obj, bytes) else json.dumps(obj))
    digest = hashlib.sha256((folder / NAME).read_bytes()).hexdigest()
    (folder / 'SHA256SUMS.txt').write_text(f'{digest}  {NAME}\n', encoding='utf8')
    return digest


def cli(folder, version=V):
    return subprocess.run([sys.executable, '-IB', str(SCRIPT), '--archives', str(folder),
                           '--version', version], capture_output=True, text=True, timeout=12)


def release_event(checked):
    full = dict(name=NAME, state='uploaded', size=checked['size_bytes'],
                digest='sha256:' + checked['sha256'])
    return dict(action='published', repository=dict(full_name='Chuanye-0v0/MaaUma-Base'),
                release=dict(tag_name='v'+V, draft=False, published_at='2026-12-23T00:00:00Z',
                             prerelease=False, assets=[full, dict(name='source.zip')]))


def test_plain_version_requires_a_stable_release(tmp_path):
    package(tmp_path, fixture())
    checked = checker.check(tmp_path, V)
    event = release_event(checked)
    path = tmp_path/'github-event.json'
    path.write_text(json.dumps(event), encoding='utf8')
    result = subprocess.run([sys.executable, '-IB', str(SCRIPT), '--archives', str(tmp_path),
                             '--version', V, '--github-event', str(path)], capture_output=True, check=True)
    assert json.loads(result.stdout) == dict(checked, tag='v'+V, channel='stable', operation='upload')
    event.update(action='edited')
    assert checker.check_event(event, V, checked)['operation'] == 'notes_only'
    event['release']['prerelease'] = True
    with pytest.raises(checker.Rejected, match='release_channel_mismatch'):
        checker.check_event(event, V, checked)
    with pytest.raises(checker.Rejected, match='release_channel_mismatch'):
        checker.check_event(event, V, dict(checked, release_stage='preview'))


@pytest.mark.parametrize('bad', ['draft','repo','tag','duplicate','digest','size','state','action'])
def test_github_event_must_match_verified_asset(tmp_path, bad):
    package(tmp_path, fixture())
    checked = checker.check(tmp_path, V)
    event = release_event(checked)
    release = event['release']
    if bad == 'repo':
        event['repository']['full_name'] = 'fork/MaaUma-Base'
    elif bad == 'action':
        event['action'] = 'created'
    elif bad == 'tag':
        release['tag_name'] = 'v0.8.13'
    elif bad == 'draft':
        release['draft'] = True
    elif bad == 'duplicate':
        release['assets'].append(dict(name='extra-windows-x64.zip'))
    else:
        release['assets'][0][bad] = 'invalid'
    with pytest.raises(checker.Rejected):
        checker.check_event(event, V, checked)



@pytest.mark.parametrize('bad', ['0.8.14-beta.0', '0.8.14-beta.01', '0.8.14-rc.1',
                                  '0.8.14-beta', '0.8.14-beta.2+local', '0.8.14-beta.２',
                                  '0.8.13-beta.9', '0.8.14-beta.1/other'])
def test_reject_ambiguous_tag(bad):
    with pytest.raises(checker.Rejected, match='invalid_or_old_version'):
        checker.release_plan(bad)


@pytest.mark.parametrize('version,channel', [(V, 'stable'), (V+'-beta.10', 'beta')])
def test_tag_source_and_archive_agree(tmp_path, version, channel):
    stage = 'stable' if channel == 'stable' else 'preview'
    data = fixture()
    data['interface.json'].update(version=version, rid='umaa-public')
    data['maauma-suite.json']['base_version'] = version
    for name in ['maauma-edition.json', checker.BASE]:
        data[name].update(version=version, base_version=version, release_stage=stage)
    data[checker.PACER].update(version=version, compatible_base_version=version, release_channel=stage)
    for name in ['interface.json','maauma-suite.json']:
        (tmp_path/name).write_text(json.dumps(data[name]), encoding='utf8')
    plan = checker.source_plan(tmp_path, 'v'+version)
    assert plan['channel'] == channel and plan['prerelease'] == (stage == 'preview')
    digest = package(tmp_path, data)
    if plan['filename'] != NAME:
        (tmp_path/NAME).rename(tmp_path/plan['filename'])
        (tmp_path/'SHA256SUMS.txt').write_text(f"{digest}  {plan['filename']}\n", encoding='utf8')
    checked = checker.check(tmp_path, version)
    event = release_event(checked)
    event['release'].update(prerelease=plan['prerelease'], tag_name=plan['tag'])
    event['release']['assets'][0]['name'] = plan['filename']
    assert checker.check_event(event, version, checked)['channel'] == channel
    with pytest.raises(checker.Rejected, match='source_tag_mismatch'):
        checker.source_plan(tmp_path,'v0.8.15')
    with pytest.raises(checker.Rejected, match='invalid_tag'):
        checker.source_plan(tmp_path,version)


def test_existing_client_version_order():
    order = ['0.8.13', '0.8.14-beta.1', '0.8.14-beta.2', '0.8.14-beta.10', '0.8.14']
    for old, new in zip(order, order[1:]):
        assert checker.updates.newer(new, old)
        assert not checker.updates.newer(old, new)


def test_one_public_asset_with_siblings_and_no_writes(tmp_path):
    digest = package(tmp_path, fixture())
    for extra in ['maauma-community-0.8.13-to-0.8.14.zip', 'maauma-community-0.8.14-source.zip']:
        (tmp_path / extra).write_bytes(b'not for upload')
        with (tmp_path / 'SHA256SUMS.txt').open('a') as f:
            f.write(f'{"0"*64}  {extra}\n')
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    result = cli(tmp_path)
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout) == dict(filename=NAME, sha256=digest, version=V,
                                            size_bytes=len(before[NAME]), release_stage='stable')
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize('version', ['0.8.12', '0.8.13', 'v0.8.14', '0.8.*', '../0.8.14', '0.8.014'])
def test_version_must_be_explicit_and_new(tmp_path, version):
    with pytest.raises(checker.Rejected, match='invalid_or_old_version'):
        checker.check(tmp_path, version)


@pytest.mark.parametrize('file, change', [
    (checker.BASE, {'version': '0.8.13'}), (checker.BASE, {'product_id': 'uma-cut'}),
    (checker.BASE, {'local_preparation_only': True}), (checker.BASE, {'release_holds': ['pending']}),
    ('maauma-edition.json', {'publication_authorized': False}),
    ('maauma-edition.json', {'published': False}),
    ('maauma-edition.json', {'publication_ready': False}),
    ('maauma-edition.json', {'user_library_included': True}),
    ('maauma-suite.json', {'edition': 'other'}), ('interface.json', {'version': '0.8.13'}),
    (checker.PACER, {'release_channel': 'preview'}), (checker.PACER, {'files': []}),
])
def test_disagreeing_or_unapproved_manifests(tmp_path, file, change):
    data = fixture()
    data[file].update(change)
    package(tmp_path, data)
    with pytest.raises((checker.Rejected, checker.updates.UpdateError)):
        checker.check(tmp_path, V)


@pytest.mark.parametrize('name', ['../other', '/absolute', 'C:/name', 'a\\b', 'config/local.json',
                                  'pacer/updates/x', 'backend/runs/session/state.json',
                                  'device-key.dpapi', 'changes.json', 'maauma-file-patch.json',
                                  'INTERFACE.json', 'CON', 'logs/output.txt'])
def test_reject_even_if_listed(tmp_path, name):
    data = fixture()
    data[checker.BASE]['files'].append(name)
    data[name] = b'unexpected'
    package(tmp_path, data)
    with pytest.raises((checker.Rejected, checker.updates.UpdateError)):
        checker.check(tmp_path, V)


@pytest.mark.parametrize('name,change', [
    ('config/public-update.json', {'cdk': 'fixture'}),
    ('config/public-defaults.json', {'connection': {'cdk': 'fixture'}}),
    ('config/update-source.json', {'MirrorChyanUploadToken': 'fixture'}),
    ('config/update-source.json', {'feed_url': 'https://example.invalid/?cdk=fixture'}),
    ('config/public-update.json', {'base_url': 'https://user:fixture@example.invalid/'}),
])
def test_public_config_cannot_carry_credentials(tmp_path, name, change):
    data = fixture()
    data[name].update(change)
    package(tmp_path, data)
    with pytest.raises(checker.Rejected):
        checker.check(tmp_path, V)


def test_missing_transport_is_not_a_mirror_release(tmp_path):
    data = fixture()
    name = 'backend/desktop/mirrorchyan.py'
    del data[name]
    data[checker.BASE]['files'].remove(name)
    package(tmp_path, data)
    with pytest.raises(checker.Rejected, match='update_module_missing'):
        checker.check(tmp_path, V)


def test_link_in_archive(tmp_path):
    link = ZipInfo('link')
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    data = fixture()
    data[checker.BASE]['files'].append('link')
    data[link] = b'interface.json'
    package(tmp_path, data)
    with pytest.raises(checker.Rejected, match='unsafe_member'):
        checker.check(tmp_path, V)


@pytest.mark.parametrize('problem', ['wrong_digest', 'duplicate_sum', 'second_full', 'missing',
                                      'wrong_arch', 'unlisted', 'invalid_json'])
def test_cli_declines_without_printing_paths_or_contents(tmp_path, problem):
    data = fixture()
    if problem == 'wrong_arch':
        data['MFAAvalonia.exe'] = b'not a PE'
    if problem == 'unlisted':
        data['extra.txt'] = b'not listed'
    if problem == 'invalid_json':
        data['interface.json'] = b'EXAMPLE_DONT_PRINT'
    package(tmp_path, data)
    sums = tmp_path / 'SHA256SUMS.txt'
    if problem == 'duplicate_sum':
        sums.write_bytes(sums.read_bytes() * 2)
    if problem == 'wrong_digest':
        sums.write_text(f'{"0"*64}  {NAME}\n')
    if problem == 'second_full':
        (tmp_path / 'another-windows-x64.zip').write_bytes(b'')
    if problem == 'missing':
        (tmp_path / NAME).rename(tmp_path / 'source.zip')
    result = cli(tmp_path)
    assert result.returncode != 0 and not result.stdout
    assert str(tmp_path) not in result.stderr and 'EXAMPLE_DONT_PRINT' not in result.stderr
    assert 'Traceback' not in result.stderr
