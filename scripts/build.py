"""Build the public sources, optionally assembling with an explicit runtime base.

No private generators, saved user settings, device operations or publication.
The source checkout stays clean: restore/build output lives in a fresh --work.
"""
from __future__ import annotations
import argparse
import ast
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / 'maauma-suite.json').read_text(encoding='utf-8-sig'))['base_version']
PROJECTS = {
    'gui': 'gui/MFAAvalonia.Desktop/MFAAvalonia.Desktop.csproj',
    'entry': 'gui/MaaUma.Entry/MaaUma.Entry.csproj',
    'identity': 'tools/MaaUmaIdentity/MaaUmaIdentity.csproj',
    'check': 'tools/UmaPublicCheck/UmaPublicCheck.csproj',
}
SKIP = {'bin', 'obj', '.git', '.vs', '__pycache__', '.build'}
PERSONAL = {'private-service-auth.json', 'distribution-receipt.json', 'accounts.json',
    'mfa-accounts.json', 'credentials.json', 'device-key-v1.bin', 'control_token.json'}
NORMALIZED_DT = (2026, 1, 1, 0, 0, 0)
RUNTIME_META_MEMBER = 'runtime-base-meta.json'
FORBIDDEN_RELEASE_MEMBERS = (
    'pacer/backend/core/career_access.py',
    'pacer/backend/core/career_extension_crypto.py',
    'pacer/backend/core/career_extension_files.py',
    'pacer/backend/scripts/cut_farming.py',
    'pacer/backend/core/auto_trainer/cut_restart_route.py',
    'pacer/backend/core/auto_trainer/cut_farming.py',
    'pacer/backend/core/auto_trainer/ace_graduation.py',
    'pacer/backend/core/auto_trainer/cut_training_failure.py',
    'pacer/backend/core/auto_trainer/cut_condition_probe.py',
    'pacer/backend/core/auto_trainer/cut_tp_refill.py',
    'pacer/backend/core/auto_trainer/cut_support_selection.py',
    'pacer/backend/core/auto_trainer/cut_stop_diagnostic.py',
    'pacer/backend/core/auto_trainer/cut_setup_observation.py',
    'pacer/backend/core/auto_trainer/cut_friend_support.py',
    'pacer/backend/core/auto_trainer/cut_pause_resume.py',
    'pacer/backend/core/auto_trainer/cut_training_freeze_recovery.py',
    'pacer/backend/core/auto_trainer/cut_training_transition_recovery.py',
    'pacer/backend/core/auto_trainer/cut_runtime_license.py',
    'pacer/backend/core/cut_panel_presets.py',
    'pacer/backend/core/cut_portable_runtime.py',
    'pacer/backend/core/cut_portable_lease.py',
    'pacer/backend/desktop/cut_package_profile.py',
    'pacer/backend/desktop/cut_support_client.py',
    'pacer/backend/scripts/cut_support_client.py',
    'pacer/backend/scripts/larc_umaa_cut.py',
    'pacer/backend/scripts/larc_cut_standalone_host.py',
    'backend/desktop/mfa_batch.py',
    'backend/desktop/mfa_accounts.py',
    'pacer/backend/desktop/mfa_batch.py',
    'pacer/backend/desktop/mfa_accounts.py',
    'MaaUmaIdentity.exe',
    'MaaUmaIdentity.dll',
)
TOKEN_RE = re.compile(
    r'\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16})\b'
    r'|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'
)
LOCAL_PATH_PATTERNS = (
    b'e:\\uma-release',
    b'e:/uma-release',
    b'c:\\users\\administrator',
    b'c:/users/administrator',
)
FIRST_PARTY_LOCALES = ('en-US', 'ja-JP', 'zh-Hant')
OVERLAY_CORE_FILES = (
    'libs/MFAAvalonia.Core.deps.json',
    'libs/MFAAvalonia.Core.dll',
    'libs/en-US/MFAAvalonia.Core.resources.dll',
    'libs/ja-JP/MFAAvalonia.Core.resources.dll',
    'libs/zh-Hant/MFAAvalonia.Core.resources.dll',
    'libs/locales/en-US/MFAAvalonia.Core.resources.dll',
    'libs/locales/ja-JP/MFAAvalonia.Core.resources.dll',
    'libs/locales/zh-Hant/MFAAvalonia.Core.resources.dll',
)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def member(root, name):
    """Resolve a release member without accepting traversal or linked files."""
    relative = PurePosixPath(name)
    if not name or '\\' in name or ':' in name or relative.is_absolute() or '..' in relative.parts:
        raise ValueError('unsafe_release_member')
    target = root / Path(*relative.parts)
    if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
        raise ValueError('linked_release_member')
    return target


def check():
    references = 0
    for relative in PROJECTS.values():
        if not (ROOT / relative).is_file():
            raise ValueError('project_missing:' + relative)
    for folder in ('gui', 'tools'):
        source = ROOT / folder
        for project in source.rglob('*.csproj'):
            if set(project.relative_to(source).parts) & SKIP:
                continue
            for node in ET.parse(project).getroot().iter():
                tag = node.tag.rsplit('}', 1)[-1]
                if tag == 'ProjectReference':
                    value = node.get('Include', '').replace('\\', '/')
                    target = (project.parent / value).resolve()
                    if re.match(r'[A-Za-z]:|/', value) or not target.is_relative_to(source.resolve()) or not target.is_file():
                        raise ValueError('project_reference_not_self_contained:' + str(project))
                    references += 1
                if tag == 'HintPath' and node.text:
                    value = node.text.replace('\\', '/')
                    if re.match(r'[A-Za-z]:|/', value) or '../nuget/' in value:
                        raise ValueError('developer_hint_path:' + str(project))
    count = 0
    for path in (ROOT / 'backend').rglob('*.py'):
        ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path)); count += 1
    return {'ok': True, 'version': VERSION, 'projects': PROJECTS,
        'project_references': references, 'backend_python_files': count, 'device_actions': 0}


def mark_rgba(size):
    """Original M geometry, matching gui/MFAAvalonia/Assets/maauma-mark.svg."""
    points = [(26,96),(26,32),(40,32),(64,62),(88,32),(102,32),
              (102,96),(86,96),(86,58),(64,84),(42,58),(42,96)]
    pixels = bytearray()
    for y in range(size):
        for x in range(size):
            px, py = (x + .5) * 128 / size, (y + .5) * 128 / size
            dx, dy = max(28-px, 0, px-100), max(28-py, 0, py-100)
            if dx*dx + dy*dy > 24*24:
                pixels.extend((0,0,0,0)); continue
            inside = False
            for index, (ax, ay) in enumerate(points):
                bx, by = points[index-1]
                if (ay > py) != (by > py) and px < (bx-ax)*(py-ay)/(by-ay)+ax:
                    inside = not inside
            pixels.extend((255,255,255,255) if inside else (37,99,235,255))
    return pixels


def icon_bytes():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    sizes = (16,20,24,32,40,48,64,128,256)
    frames = []
    for size in sizes:
        rgba = mark_rgba(size)
        rows = b''.join(b'\0' + rgba[y*size*4:(y+1)*size*4] for y in range(size))
        frames.append(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size,size,8,6,0,0,0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))
    entries = []; offset = 6 + 16*len(sizes)
    for size, frame in zip(sizes, frames):
        entries.append(struct.pack('<BBBBHHII', size % 256,size % 256,0,0,1,32,len(frame),offset))
        offset += len(frame)
    return struct.pack('<HHH', 0,1,len(sizes)) + b''.join(entries) + b''.join(frames)


def run(command, log, env):
    result = subprocess.run(list(map(str, command)), cwd=ROOT, env=env,
        capture_output=True, text=True, encoding='utf8', errors='replace',
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    log_text = result.stdout + result.stderr
    log.write_text(log_text, encoding='utf8')
    if result.returncode:
        tail = '\n'.join(log_text.splitlines()[-60:])
        if tail:
            sys.stderr.write(f'--- {log.name} (tail) ---\n{tail}\n--- end {log.name} ---\n')
            sys.stderr.flush()
        raise RuntimeError('build_failed:' + str(log))


def _missing_cn_skill(rows, *, desktop):
    """The legacy icon bundle predates 抢占先机. Keep it distinct from 抢先."""
    ref = 'cn-db:202801'
    id_field = 'i' if desktop else 'id'
    index = {row[id_field]: row for row in rows}
    if ref in index or 'cn-db:202802' not in index:
        return None
    master = read(ROOT / 'backend/data/skills/cn-20260916/cn_skill_master.json')['skills']
    skill = next(x for x in master if x['skill_id'] == ref)
    if (skill['name_zh_cn'] != '抢占先机' or skill['relations']['lower'] != ['cn-db:202802']
            or str(skill['icon_id']) != '20012' or skill['rarity'] != 'gold'):
        raise ValueError('cn_skill_202801_catalog_mismatch')
    name = skill['name_zh_cn']
    distance, style = skill['conditions']['distance'], skill['conditions']['style']
    if desktop:
        return dict(i=ref, n=name, g=True, t=skill['type'], p=skill['base_cost'], d=distance,
                    s=style, db=skill['db_id'], desc=skill['description'].replace('\n',''),
                    a=[name], l=skill['relations']['lower'], icon=str(skill['icon_id']))
    return dict(id=ref, name=name, db_id=skill['db_id'], description=skill['description'],
                rarity=skill['rarity'], distances=distance, styles=style, supported=True,
                factor_key=index['cn-db:202802']['factor_key'])


def _update_harvest_skills(backend):
    path = backend / 'data/harvest/catalog.json'
    if not path.is_file():
        return
    data = read(path)
    extra = _missing_cn_skill(data['skills'], desktop=False)
    if extra:
        planner = read(backend / 'data/skills/cn-20260916/cn_skill_planner_catalog.json')
        row = next((x for x in planner['skills'] if x['skill_id']==extra['id']), None)
        if not row or row.get('requires_manual_verification') is not False or row.get('name_zh_cn')!=extra['name']:
            raise ValueError('cn_skill_202801_planner_mismatch')
        data['skills'].append(extra)
        write(path, data)


def stage_gui_inputs(source, skill_assets=None, extract_dir=None):
    """Keep external artwork out of the public source, even when building offline."""
    for name in ('pacer/backend/core/auto_trainer/larc_open/catalog.json',
                 'knowledge-tools/engine/vendor/kachi-uma-tools/uma-skill-tools/data/course_data.json'):
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(member(ROOT, name), target)
    folder = Path('gui/MFAAvalonia/Assets/SkillLibrary')
    assets = (skill_assets or ROOT / folder).resolve()
    if assets.is_file() and assets.suffix.lower() == '.zip':
        if extract_dir is None:
            raise ValueError('extract_dir_required_for_skill_zip')
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(assets, 'r') as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                target = member(extract_dir, info.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))
        assets = extract_dir
    catalog = member(assets, 'catalog.json')
    if not catalog.is_file():
        raise ValueError('missing_skill_catalog: supply --skill-assets with catalog.json and its PNGs')
    rows = read(catalog)
    if not isinstance(rows, list) or not rows:
        raise ValueError('empty_skill_catalog')
    extra = _missing_cn_skill(rows, desktop=True)
    if extra:
        rows.append(extra)
    icons = {row.get('icon') for row in rows if row.get('icon') is not None}
    if not all(isinstance(icon, str) and re.fullmatch('[0-9]+', icon) for icon in icons):
        raise ValueError('invalid_skill_icon_id')
    destination = source / folder
    destination.mkdir(parents=True, exist_ok=True)
    for file in ['catalog.json', *(icon + '.png' for icon in sorted(icons))]:
        shutil.copy2(member(assets, file), destination / file)
    if extra:
        write(destination / 'catalog.json', rows)


def stage_race_titles(source, archive, expected):
    """Keep third-party artwork in the compiled GUI only, like the skill icons."""
    if (archive.stat().st_size != expected['size_bytes']
            or hashlib.sha256(archive.read_bytes()).hexdigest() != expected['sha256']):
        raise ValueError('race_title_archive_hash_mismatch')
    gui = source / 'gui/MFAAvalonia/Assets'
    calendar = read(gui / 'cn_larc_custom_races_v1.json')
    names = {row['apk_code'] + '.png' for row in calendar['races'] + calendar['uaf_preop_races']}
    if not all(re.fullmatch(r'[0-9]{4}\.png', n) for n in names):
        raise ValueError('invalid_race_title_id')
    with zipfile.ZipFile(archive) as bundle:
        if sorted(bundle.namelist()) != sorted(names) or len(names) != expected['members']:
            raise ValueError('race_title_catalog_mismatch')
        folder = gui / 'RaceTitles'
        folder.mkdir(exist_ok=True)
        for name in sorted(names):
            data = bundle.read(name)
            if not data.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('invalid_race_title_png')
            (folder / name).write_bytes(data)


def build(work, dotnet, offline=False, skill_assets=None, race_titles=None):
    check()
    work = work.resolve()
    if work.exists():
        raise ValueError('fresh_work_directory_required')
    dotnet = Path(shutil.which(str(dotnet)) or dotnet).resolve()
    if not dotnet.is_file():
        raise ValueError('dotnet_sdk_not_found')
    work.mkdir(parents=True)
    source = work / 'source'; source.mkdir()
    for name in ('gui', 'tools'):
        shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns(*SKIP))
    stage_gui_inputs(source, skill_assets, extract_dir=work / 'skill-assets')
    # fetch_release_inputs stages the two pinned GUI archives together.
    # A checkout with just a skill directory still supports text-only builds.
    pins = read(ROOT / 'release/runtime-inputs.json')
    if not race_titles and skill_assets and skill_assets.name == pins['skill_assets']['filename']:
        race_titles = skill_assets.with_name(pins['race_titles']['filename'])
    if race_titles:
        stage_race_titles(source, race_titles, pins['race_titles'])
    shutil.copy2(ROOT / 'global.json', source / 'global.json')
    shutil.copy2(ROOT / 'NuGet.Config', source / 'NuGet.Config')
    icon = source / 'gui/MFAAvalonia/Assets/logo.ico'
    icon.write_bytes(icon_bytes())
    for name in ('temp', 'dotnet-home', 'empty-feed', 'logs', 'publish'):
        (work / name).mkdir()
    env = dict(os.environ, TEMP=str(work/'temp'), TMP=str(work/'temp'),
        DOTNET_CLI_HOME=str(work/'dotnet-home'), DOTNET_CLI_TELEMETRY_OPTOUT='1',
        DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1', DOTNET_GENERATE_ASPNET_CERTIFICATE='false',
        DOTNET_NOLOGO='1', DOTNET_CLI_UI_LANGUAGE='en', MSBUILDDISABLENODEREUSE='1',
        AVALONIA_TELEMETRY_OPTOUT='1', DOTNET_CLI_USE_MSBUILD_SERVER='0',
        NUGET_PACKAGES=os.environ.get('NUGET_PACKAGES', str(Path.home()/'.nuget/packages')))
    outputs = {}
    for name, relative in PROJECTS.items():
        project = source / relative
        restore = [dotnet, 'restore', project, '-r', 'win-x64', '--disable-parallel',
            '-p:NuGetAudit=false', '-p:SelfContained=false', '-p:Configuration=Release',
            '-p:EnableRuntimePackDownload=false', '-p:EnableAppHostPackDownload=false']
        if offline:
            restore += ['--source', work/'empty-feed', '--ignore-failed-sources']
        else:
            restore += ['--configfile', source/'NuGet.Config']
        run(restore, work/'logs'/(name+'-restore.log'), env)
        run([dotnet, 'publish', project, '-c', 'Release', '-r', 'win-x64', '--no-restore',
            '--no-self-contained', '-p:CopyLocalLockFileAssemblies=true', '-p:NuGetAudit=false',
            '-p:EnableRuntimePackDownload=false', '-p:EnableAppHostPackDownload=false',
            '-v', 'minimal', '-o', work/'publish'/name], work/'logs'/(name+'-build.log'), env)
        outputs[name] = str(work/'publish'/name)
    result = {'ok': True, 'version': VERSION, 'work': str(work), 'outputs': outputs,
        'offline_restore': offline, 'dotnet': str(dotnet), 'device_actions': 0,
        'source_checkout_build_outputs_created': False, 'bit_identical_release_claimed': False}
    write(work/'build-result.json', result)
    return result


def runtime_manifest(base):
    manifest = read(base/'public-package-manifest.json')
    if manifest.get('product_id') != 'umaa-public' or manifest.get('version') != VERSION or (base/'pacer').exists():
        raise ValueError('same_version_public_runtime_base_required')
    for name in manifest['files']:
        path = member(base, name)
        if PurePosixPath(name).parts[0] in {'pacer', 'runs', 'updates', 'logs', 'temp'} or path.name.casefold() in PERSONAL:
            raise ValueError('non_generic_runtime_base')
        if not path.is_file():
            raise ValueError('runtime_base_member_missing:' + name)
    return manifest


def _ensure_libloader_in_deps(deps_path: Path):
    """Preserve NetBeauty's libloader startup hook entry when republishing MFAAvalonia.deps.json."""
    deps = read(deps_path)
    for tval in deps.get('targets', {}).values():
        if isinstance(tval, dict) and tval:
            tval.setdefault('libloader', {'runtime': {'libloader.dll': {}}})
    deps.setdefault('libraries', {}).setdefault('libloader', {
        'type': 'project',
        'serviceable': False,
        'sha512': '',
    })
    write(deps_path, deps)


def assemble(work, base, output):
    work, base, output = work.resolve(), base.resolve(), output.resolve()
    build_result = read(work/'build-result.json')
    if not build_result.get('ok') or build_result.get('version') != VERSION:
        raise ValueError('build_required')
    manifest = runtime_manifest(base)
    if output.exists():
        raise ValueError('fresh_output_directory_required')
    output.mkdir(parents=True)
    for name in manifest['files']:
        if name.startswith(('source/', 'backend/core/account_login/', 'backend/core/account_inventory/')):
            # Current source is supplied by this repository; personal login
            # templates are neither a build input nor part of rebuilt output.
            continue
        target = member(output, name); target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(member(base, name), target)
    for folder in ('backend', 'agent', 'config', 'resource'):
        if (ROOT/folder).is_dir():
            shutil.copytree(ROOT/folder, output/folder, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(*SKIP, '*.pyc'))
    for name in ('interface.json', 'appsettings.json', 'maauma-suite.json'):
        if (ROOT/name).is_file(): shutil.copy2(ROOT/name, output/name)
    for name in ('LICENSE', 'NOTICE.md', 'DISCLAIMER.md', 'SOURCE-ORIGIN.json'):
        if (ROOT/name).is_file(): shutil.copy2(ROOT/name, output/name)
    if (ROOT/'licenses').is_dir():
        shutil.copytree(ROOT/'licenses', output/'licenses', dirs_exist_ok=True)
    for name in PROJECTS:
        publish = work/'publish'/name
        shutil.copytree(publish, output, dirs_exist_ok=True)
    if (output/'libloader.dll').is_file() and (output/'MFAAvalonia.deps.json').is_file():
        _ensure_libloader_in_deps(output/'MFAAvalonia.deps.json')
    # The public checker also supports the historical libs/ convention.
    (output/'libs').mkdir(exist_ok=True)
    for path in (work/'publish/gui').glob('*.dll'):
        if path.name != 'MFAAvalonia.dll': shutil.copy2(path, output/'libs'/path.name)
    holds = list(dict.fromkeys([*manifest.get('release_holds', []),
        *manifest.get('release_decision', {}).get('accepted_holds', [])]))
    manifest.update(publication_ready=False, local_review_candidate=True,
        release_stage='local_review', real_device_acceptance=False,
        release_holds=holds,
        release_decision={'schema_version':'maauma.release_decision.v1',
            'decision':'local_source_rebuild','publication_authorized':False,
            'version':VERSION, 'rights_independently_verified':False,
            'accepted_holds':[], 'remaining_holds':holds})
    manifest['release_preparation'] = {'gui_source_supplied':False,
        'source_repository_required':True, 'gui_refresh_pending':False}
    edition = read(output/'maauma-edition.json')
    edition.update(publication_ready=False, local_review_candidate=True,
        release_stage='local_review', real_device_acceptance=False)
    write(output/'maauma-edition.json', edition)
    manifest.setdefault('source_origins', {})['gui'] = 'Built from the ordinary public source checkout.'
    manifest['files'] = sorted(p.relative_to(output).as_posix() for p in output.rglob('*')
        if p.is_file() and p.name != 'public-package-manifest.json')
    write(output/'public-package-manifest.json', manifest)
    result = {'ok':True, 'version':VERSION, 'output':str(output), 'runtime_base':str(base),
        'publication_ready':False, 'device_actions':0, 'runtime_resources_are_external_inputs':True}
    write(work/'assembly-result.json', result)
    return result


def _git_output(*args):
    try:
        r = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=15)
        if r.returncode == 0:
            return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _encode_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _copy_raw_zip_member(src_zip, dst_zip, name):
    entry = copy.copy(src_zip.getinfo(name))
    if entry.flag_bits & 9 or entry.compress_size >= 0xFFFFFFFF:
        dst_zip.writestr(zipfile.ZipInfo(name, NORMALIZED_DT), src_zip.read(name),
                         compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)
        return
    src_zip.fp.seek(entry.header_offset)
    hdr = src_zip.fp.read(30)
    if hdr[:4] != b'PK\x03\x04':
        raise ValueError(f'bad_local_header:{name}')
    total = entry.compress_size + int.from_bytes(hdr[26:28], 'little') + int.from_bytes(hdr[28:30], 'little')
    entry.header_offset = dst_zip.fp.tell()
    dst_zip.fp.write(hdr)
    remaining = total
    while remaining:
        chunk = src_zip.fp.read(min(remaining, 4 * 1024 * 1024))
        if not chunk:
            raise ValueError(f'truncated_zip_member:{name}')
        dst_zip.fp.write(chunk)
        remaining -= len(chunk)
    dst_zip.filelist.append(entry)
    dst_zip.NameToInfo[name] = entry
    dst_zip.start_dir = dst_zip.fp.tell()
    dst_zip._didModify = True


def _overlay_tree(src_dir, dst_dir, *, exclude_dirs=()):
    if not src_dir.is_dir():
        return
    for directory, folders, names in os.walk(src_dir, followlinks=False):
        rel_dir = Path(directory).relative_to(src_dir)
        folders[:] = [
            f for f in folders
            if f not in SKIP and not (rel_dir / f).as_posix() in exclude_dirs
            and not (Path(directory) / f).is_symlink()
        ]
        for fname in names:
            if fname.endswith('.pyc') or fname.endswith('.pyo'):
                continue
            src_file = Path(directory) / fname
            if src_file.is_symlink() or not src_file.is_file():
                continue
            target = dst_dir / rel_dir / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, target)


def _scan_release_hygiene(output):
    for rel in FORBIDDEN_RELEASE_MEMBERS:
        if (output / rel).exists():
            raise ValueError(f'forbidden_release_member:{rel}')
    for path in output.rglob('*'):
        if not path.is_file():
            continue
        rel = path.relative_to(output).as_posix()
        if path.suffix.lower() not in {'.py', '.json', '.md', '.cmd', '.txt'}:
            continue
        if rel.startswith(('runtime/', 'pacer/runtime/')):
            continue
        raw = path.read_bytes()
        lower = raw.lower()
        for pat in LOCAL_PATH_PATTERNS:
            if pat in lower:
                raise ValueError(f'local_path_leak:{rel}')
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError:
            continue
        if TOKEN_RE.search(text):
            raise ValueError(f'credential_signature_leak:{rel}')


def _write_source_zip(source_zip_output):
    sc_path = ROOT / 'SOURCE-CONTENTS.json'
    files = read(sc_path)['files']
    source_zip_output.parent.mkdir(parents=True, exist_ok=True)
    tmp = source_zip_output.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=5) as dst:
        for name in files:
            target = member(ROOT, name)
            dst.writestr(zipfile.ZipInfo(name, NORMALIZED_DT), target.read_bytes(),
                         compress_type=zipfile.ZIP_DEFLATED, compresslevel=5)
    with zipfile.ZipFile(tmp, 'r') as zf:
        if zf.testzip() is not None or sorted(zf.namelist()) != sorted(files):
            raise ValueError('source_zip_verification_failed')
    os.replace(tmp, source_zip_output)
    return {'file': source_zip_output.name, 'sha256': digest(source_zip_output),
            'size_bytes': source_zip_output.stat().st_size, 'files': len(files)}


def uaf_release_metadata():
    """List the same scenario defaults and selectable IDs as the desktop."""
    source = ROOT / 'gui/MFAAvalonia/Helper/UafRunOptions.cs'
    body = source.read_text(encoding='utf-8-sig').split('StrategyChoices(bool parent) => parent', 1)[1]
    choices = re.split(r':\s*new\s*\[', body.split(';', 1)[0])
    ids = {mode: re.findall(r'"(uaf\.[a-z0-9_.]+)"', section)
           for mode, section in zip(('parent', 'regular'), choices)}
    w2 = read(ROOT / 'pacer/backend/data/uaf/strategies.json')['strategies']
    registry = {row['id']: mode for mode, row in w2.items()}
    versions = {}
    assets = ROOT / 'pacer/backend/core/uaf_cn/assets.py'
    for node in ast.parse(assets.read_text(encoding='utf-8-sig')).body:
        if (isinstance(node, ast.Assign) and
                re.fullmatch(r'LOCAL_R\d+_STRATEGIES', getattr(node.targets[0], 'id', ''))):
            for key, entry in ast.literal_eval(node.value).items():
                registry[key] = entry['mode']
                if 'version' in entry:
                    versions[key] = entry['version']
    # Retired IDs remain loadable for existing plans but are not new-plan options.
    legacy = body.split('LegacyParentStrategies =', 1)[1].split(';', 1)[0]
    compat = re.findall(r'"(uaf\.[a-z0-9_.]+)"', legacy)
    all_ids = {**ids, 'parent': ids.get('parent', []) + compat}
    if (len(ids) != 2 or not all(ids.values()) or not compat
            or sum(map(len, all_ids.values())) != len(registry)
            or {key: mode for mode, keys in all_ids.items() for key in keys} != registry):
        raise ValueError('uaf_strategy_inventory_mismatch')
    return dict(uaf_strategy_ids={mode: keys[0] for mode, keys in ids.items()},
                uaf_strategy_options=ids, uaf_strategy_compatibility={'parent': compat},
                uaf_strategy_versions=versions)


# Only the *assembled* package changes. Both Python entrypoints, their private
# backend directories and the hash-pinned runtime input remain independently verifiable.
_SITE = 'runtime/Lib/site-packages/'
_PACER_SITE = 'pacer/' + _SITE
_NATIVE = 'runtimes/win-x64/native/'
_ART = 'backend/runs/support-card-library/'
_BRIDGE = 'pacer/backend/bridges/skills/'
_CV2 = {
    'cv2.pyd': '3d45cec35e10e9889fe19fbe3ecf4459ea663009ed7bc998a9705322cc5db017',
    'opencv_videoio_ffmpeg4100_64.dll': '3de83b84588b3ee8bacdbea85a8f92d4855a32a1108183963315a7db06ad5744',
    'opencv_videoio_ffmpeg4130_64.dll': 'fcc614672159094a35815b7ea2819a648cbf86c30d90c57e8c6ba1432f594548',
}


def runtime_layout(files, stage):
    """Return input -> output names. An omitted path must have a verified twin."""
    if stage not in ('original', 'shared-python', 'shared-native'):
        raise ValueError('invalid_runtime_layout')
    paths = {name: name for name in files}
    if stage == 'original':
        return paths

    def dedup(name, keep):
        if (name not in files or keep not in files or files[name]['size_bytes'] != files[keep]['size_bytes']
                or files[name]['sha256'] != files[keep]['sha256']):
            raise ValueError(f'runtime_twins_mismatch:{name}')
        paths.pop(name)

    if _ART+'catalog.json' not in files or _BRIDGE+_ART+'catalog.json' not in files:
        raise ValueError('support_catalog_missing')
    # The bridge must use the same relative paths, even for new art.
    for name in files:
        if name.startswith(_BRIDGE+_ART):
            dedup(name, name[len(_BRIDGE):])
        elif name.startswith(_ART) and _BRIDGE+name not in files:
            raise ValueError('support_catalog_pair_missing:'+name)

    # Keep Pacer-only packages (including requests) local. No merging of
    # partially different package trees other than the known cv2 wheel below.
    deferred = {'cv2', 'maa', 'onnxruntime', 'rapidocr_onnxruntime'}
    common = {name[len(_SITE):].split('/')[0] for name in files if name.startswith(_SITE)}
    for name in files:
        if not name.startswith(_PACER_SITE):
            continue
        suffix = name[len(_PACER_SITE):]
        pkg = suffix.split('/')[0]
        if pkg not in common or (stage == 'shared-python' and pkg in deferred):
            continue
        target = _SITE + suffix
        if pkg == 'cv2' and target not in files:
            paths[name] = target
        else:
            dedup(name, target)
    for name in files:
        if name.startswith(_SITE) and 'pacer/'+name not in files:
            raise ValueError('runtime_package_missing_peer:'+name)
    if stage == 'shared-python':
        return paths

    # Both shipped cv2 binaries report 4.10; its FFmpeg plugin is the one
    # formerly found only in Pacer. Never infer this from dist-info names.
    for file, expected in _CV2.items():
        if files.get(_PACER_SITE+'cv2/'+file, {}).get('sha256') != expected:
            raise ValueError('opencv_requires_abi_review:'+file)
    paths.pop(_SITE+'cv2/opencv_videoio_ffmpeg4130_64.dll')
    for name in files:
        if name.startswith(_SITE+'maa/bin/'):
            suffix = name[len(_SITE+'maa/bin/'):]
            if suffix.startswith('plugins/') and _NATIVE+suffix not in files:
                paths[name] = _NATIVE+suffix
            else:
                dedup(name, _NATIVE+suffix)
    if (_NATIVE+'MaaFramework.dll' not in files or _NATIVE+'DirectML.dll' not in files
            or _SITE+'onnxruntime/capi/onnxruntime.dll' not in files):
        raise ValueError('incomplete_shared_native_runtime')
    if len(set(paths.values())) != len(paths):
        raise ValueError('runtime_layout_collision')
    return paths


def wire_shared_runtime(output, stage):
    if stage == 'original':
        return
    # _pth is authoritative for the embedded distribution, including -I.
    path = member(output, 'pacer/runtime/python311._pth')
    original = path.read_text(encoding='utf-8-sig').splitlines()
    if original != ['python311.zip', '.', 'Lib/site-packages', '../backend', 'import site']:
        raise ValueError('unknown_pacer_search_path')
    original.insert(3, '../../runtime/Lib/site-packages')
    path.write_bytes(('\r\n'.join(original)+'\r\n').encode())
    if stage != 'shared-native':
        return
    for name, levels in (('runtime/sitecustomize.py', 1), ('pacer/runtime/sitecustomize.py', 2)):
        path = member(output, name)
        # Keep the original Unicode-path and isolated skill-worker startup code.
        original = path.read_bytes() if path.is_file() else b''
        bootstrap = (
            'import os\nfrom pathlib import Path\n'
            f'_maa_native = Path(__file__).resolve().parents[{levels}] / "runtimes/win-x64/native"\n'
            'if (_maa_native / "MaaFramework.dll").is_file():\n'
            '    os.environ["MAAFW_BINARY_PATH"] = str(_maa_native)\n'
            'del _maa_native\n'
        ).encode()
        compile(bootstrap + original, name, 'exec')
        path.write_bytes(bootstrap + original)


def assemble_release(
    work,
    runtime_base,
    output,
    *,
    runtime_inputs=None,
    zip_output=None,
    source_zip_output=None,
    release_stage=None,
    notes_file=None,
    source_tag=None,
    source_commit=None,
    parent_commit=None,
    layout='shared-native',
):
    work = work.resolve()
    runtime_base = runtime_base.resolve()
    output = output.resolve()
    build_result = read(work / 'build-result.json')
    if not build_result.get('ok') or build_result.get('version') != VERSION:
        raise ValueError('build_required')
    if output.exists():
        raise ValueError('fresh_output_directory_required')

    is_zip = runtime_base.is_file() and runtime_base.suffix.lower() == '.zip'
    if is_zip and runtime_inputs and Path(runtime_inputs).is_file():
        ri = read(runtime_inputs)
        expected_rb = ri.get('runtime_base', {})
        if expected_rb.get('sha256') and digest(runtime_base) != expected_rb['sha256']:
            raise ValueError('runtime_base_sha256_mismatch')
        if expected_rb.get('size_bytes') and runtime_base.stat().st_size != expected_rb['size_bytes']:
            raise ValueError('runtime_base_size_mismatch')

    output.mkdir(parents=True)
    rb_files_meta = {}
    if is_zip:
        with zipfile.ZipFile(runtime_base, 'r') as rz:
            meta = json.loads(rz.read(RUNTIME_META_MEMBER))
            if meta.get('schema_version') != 'maauma.runtime_base.v1':
                raise ValueError('invalid_runtime_base_schema')
            rb_files_meta = meta['files']
            templates = meta['templates']
            paths = runtime_layout(rb_files_meta, layout)
            for name, info in rb_files_meta.items():
                if name.startswith(('backend/', 'pacer/backend/', 'agent/', 'knowledge-tools/')) and name.endswith('.py'):
                    raise ValueError(f'repo_python_in_runtime_base:{name}')
                target = member(output, paths.get(name, name))
                data = rz.read(name)
                if len(data) != info['size_bytes'] or hashlib.sha256(data).hexdigest() != info['sha256']:
                    raise ValueError(f'runtime_base_member_hash_mismatch:{name}')
                if name in paths:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
    else:
        meta = read(runtime_base / RUNTIME_META_MEMBER)
        if meta.get('schema_version') != 'maauma.runtime_base.v1':
            raise ValueError('invalid_runtime_base_schema')
        rb_files_meta = meta['files']
        templates = meta['templates']
        paths = runtime_layout(rb_files_meta, layout)
        for name, info in rb_files_meta.items():
            if name.startswith(('backend/', 'pacer/backend/', 'agent/', 'knowledge-tools/')) and name.endswith('.py'):
                raise ValueError(f'repo_python_in_runtime_base:{name}')
            src_file = member(runtime_base, name)
            if src_file.stat().st_size != info['size_bytes'] or digest(src_file) != info['sha256']:
                raise ValueError(f'runtime_base_member_hash_mismatch:{name}')
            if name in paths:
                target = member(output, paths[name])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, target)

    wire_shared_runtime(output, layout)
    # Layer public git source trees over runtime-base static assets.
    _overlay_tree(ROOT / 'agent', output / 'agent', exclude_dirs=('tests',))
    _overlay_tree(ROOT / 'backend', output / 'backend', exclude_dirs=('tests',))
    _overlay_tree(ROOT / 'pacer/backend', output / 'pacer/backend', exclude_dirs=('tests',))
    _overlay_tree(ROOT / 'knowledge-tools', output / 'knowledge-tools', exclude_dirs=('tests',))
    for folder in ('backend', 'pacer/backend/bridges/skills/backend'):
        _update_harvest_skills(output / folder)
    _overlay_tree(ROOT / 'resource', output / 'resource')
    _overlay_tree(ROOT / 'licenses', output / 'licenses')
    for rel in (
        'config/public-defaults.json',
        'docs/MIRRORCHYAN.md',
        'docs/PARENT-PLANNING-DATA-SOURCES.md',
        'LICENSE',
        'NOTICE.md',
        'DISCLAIMER.md',
        'README.md',
        'appsettings.json',
        'interface.json',
        'maauma-suite.json',
    ):
        src_file = ROOT / rel
        if src_file.is_file():
            target = output / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, target)

    # Overlay freshly compiled C# executables and managed libraries (excluding MaaUmaIdentity).
    pub_gui = work / 'publish/gui'
    pub_entry = work / 'publish/entry'
    pub_check = work / 'publish/check'
    for fname in ('MFAAvalonia.exe', 'MFAAvalonia.dll', 'MFAAvalonia.deps.json'):
        shutil.copy2(pub_gui / fname, output / fname)
    if (output / 'libloader.dll').is_file():
        _ensure_libloader_in_deps(output / 'MFAAvalonia.deps.json')
    write(output / 'MFAAvalonia.runtimeconfig.json', templates['mfa_runtimeconfig_template'])
    shutil.copy2(pub_entry / 'MaaUma.Entry.exe', output / 'MaaUma.exe')
    for fname in ('MaaUma.Entry.dll', 'MaaUma.Entry.deps.json', 'MaaUma.Entry.runtimeconfig.json'):
        shutil.copy2(pub_entry / fname, output / fname)
    for fname in ('UmaPublicCheck.exe', 'UmaPublicCheck.dll', 'UmaPublicCheck.deps.json', 'UmaPublicCheck.runtimeconfig.json'):
        shutil.copy2(pub_check / fname, output / fname)

    libs_dir = output / 'libs'
    libs_dir.mkdir(exist_ok=True)
    for path in pub_gui.glob('*.dll'):
        if path.name in {'MFAAvalonia.dll', 'Newtonsoft.Json.dll', 'libloader.dll'}:
            continue
        shutil.copy2(path, libs_dir / path.name)
    core_deps_candidates = (
        pub_gui / 'MFAAvalonia.Core.deps.json',
        work / 'source/gui/MFAAvalonia/bin/Release/net10.0/win-x64/MFAAvalonia.Core.deps.json',
    )
    for deps_src in core_deps_candidates:
        if deps_src.is_file():
            shutil.copy2(deps_src, libs_dir / 'MFAAvalonia.Core.deps.json')
            break
    for loc in FIRST_PARTY_LOCALES:
        res_src = pub_gui / loc / 'MFAAvalonia.Core.resources.dll'
        if res_src.is_file():
            for dst_dir in (libs_dir / loc, libs_dir / 'locales' / loc):
                dst_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(res_src, dst_dir / 'MFAAvalonia.Core.resources.dll')

    # Synthesize release metadata manifests.
    stage = release_stage or ('preview' if '-beta.' in VERSION else 'stable')
    tag = source_tag or ('v' + VERSION)
    commit = source_commit or _git_output('rev-parse', 'HEAD') or 'unknown'
    parent = parent_commit or _git_output('rev-parse', 'HEAD^') or commit

    notes_path = Path(notes_file) if notes_file else (ROOT / 'release/release-notes.json')
    notes_doc = read(notes_path)
    if notes_doc.get('version') != VERSION or not isinstance(notes_doc.get('notes'), list) or not notes_doc['notes']:
        raise ValueError(f'release_notes_mismatch_or_empty:{notes_path}')
    notes = notes_doc['notes']

    ed = copy.deepcopy(templates['maauma_edition_template'])
    ed.update(
        version=VERSION,
        base_version=VERSION,
        release_stage=stage,
        local_review_candidate=False,
        local_preparation_only=False,
        published=True,
        publication_authorized=True,
        publication_ready=True,
        publication_ready_semantics='approved public ' + stage,
        technical_install_ready=True,
        real_device_acceptance=False,
        release_notes={'version': VERSION, 'base_version': VERSION, 'community': notes},
    )
    write(output / 'maauma-edition.json', ed)

    origin = {
        'parent_source_commit': parent,
        'source_tag': tag,
        'source_commit': commit,
        'local_preparation_only': False,
        'runtime_base_origin_version': meta.get('origin_version'),
        'runtime_base_origin_sha256': meta.get('origin_archive_sha256'),
    }
    write(output / 'source/OPEN-SOURCE-REF.json', {'version': VERSION, **origin})
    (output / 'source/OPEN-SOURCE-REF.md').write_text(
        f'# MaaUma {VERSION} 社区版源码\n\n'
        f'https://github.com/Chuanye-0v0/MaaUma-Base/tree/{tag}\n\n'
        f'源码提交 {commit}。许可和第三方声明随包保留。\n',
        encoding='utf-8',
        newline='\n',
    )
    (output / 'pacer/Pacer组件说明.md').write_text(
        f'# 育成中心\n\nMaaUma {VERSION} 随主程序更新。在「育成配置」选择剧本与方案，'
        '设置连续局数、学技、监控及种马因子。恢复育成时沿用本轮保存的设置。\n',
        encoding='utf-8',
        newline='\n',
    )

    pacer_info = copy.deepcopy(templates['pacer_package_info_template'])
    pacer_info.update(
        version=VERSION,
        display_version='MaaUma v' + VERSION,
        build=VERSION,
        parent_source_commit=parent,
        source_commit=None,
        payload_source_commit=commit,
        code_files=sum(1 for p in (output / 'pacer/backend').rglob('*.py') if p.is_file()),
    )
    write(output / 'pacer/package-info.json', pacer_info)

    pacer_files = sorted(
        p.relative_to(output / 'pacer').as_posix()
        for p in (output / 'pacer').rglob('*')
        if p.is_file() and p.relative_to(output / 'pacer').as_posix() != 'product-package-manifest.json'
    )
    pacer_pkg = copy.deepcopy(templates['pacer_product_manifest_template'])
    pacer_pkg.update(
        version=VERSION,
        display_version='MaaUma v' + VERSION,
        edition='community',
        embedded_edition='community',
        distribution='open-source',
        release_channel=stage,
        publication_ready=True,
        suite_component_version=VERSION,
        compatible_base_version=VERSION,
        reviewed_payload_version=VERSION,
        files=pacer_files,
    )
    write(output / 'pacer/product-package-manifest.json', pacer_pkg)

    gui_overlay = {}
    for rel in OVERLAY_CORE_FILES:
        fp = output / rel
        if not fp.is_file():
            raise ValueError(f'missing_gui_overlay_file:{rel}')
        gui_overlay[rel] = {'size_bytes': fp.stat().st_size, 'sha256': digest(fp)}

    all_files = sorted(
        p.relative_to(output).as_posix()
        for p in output.rglob('*')
        if p.is_file() and p.relative_to(output).as_posix() != 'public-package-manifest.json'
    )
    pub = copy.deepcopy(templates['public_package_manifest_template'])
    pub.update(
        version=VERSION,
        base_version=VERSION,
        release_stage=stage,
        local_review_candidate=False,
        local_preparation_only=False,
        published=True,
        publication_authorized=True,
        publication_ready=True,
        publication_ready_semantics='approved public ' + stage,
        technical_install_ready=True,
        real_device_acceptance=False,
        release_holds=[],
        release_preparation={'release_version': VERSION, 'source_tag': tag},
        release_decision={'decision': 'public_' + stage, 'publication_authorized': True},
        release_gui_overlay={'files': gui_overlay},
        files=all_files,
    )
    pub.setdefault('source_origins', {}).update(origin)
    pub.update(uaf_release_metadata())
    # The official patch descriptor pins the manifest digest. Native deltas
    # can reuse this inventory instead of reading user settings or hashing
    # the installation twice. The manifest itself is outside its own file list.
    pub['mirror_file_inventory'] = {
        name: {'sha256': digest(output / name), 'size_bytes': (output / name).stat().st_size}
        for name in all_files
    }
    write(output / 'public-package-manifest.json', pub)

    _scan_release_hygiene(output)

    result = {
        'ok': True,
        'version': VERSION,
        'release_stage': stage,
        'output': str(output),
        'members': len(all_files) + 1,
        'runtime_layout': layout,
        'source_commit': commit,
        'device_actions': 0,
    }

    if zip_output:
        zip_output = Path(zip_output).resolve()
        zip_output.parent.mkdir(parents=True, exist_ok=True)
        tmp = zip_output.with_suffix('.zip.building')
        members_all = sorted(all_files + ['public-package-manifest.json'])
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=4) as dst:
            if is_zip:
                with zipfile.ZipFile(runtime_base, 'r') as rz:
                    for name in members_all:
                        fp = output / name
                        rb_info = rb_files_meta.get(name)
                        if (rb_info and fp.stat().st_size == rb_info['size_bytes']
                                and digest(fp) == rb_info['sha256']):
                            _copy_raw_zip_member(rz, dst, name)
                        else:
                            dst.writestr(zipfile.ZipInfo(name, NORMALIZED_DT), fp.read_bytes(),
                                         compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)
            else:
                for name in members_all:
                    dst.writestr(zipfile.ZipInfo(name, NORMALIZED_DT), (output / name).read_bytes(),
                                 compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)
        with zipfile.ZipFile(tmp, 'r') as zf:
            if zf.testzip() is not None:
                raise ValueError('assembled_zip_corrupt')
            if set(zf.namelist()) != set(members_all):
                raise ValueError('assembled_zip_manifest_mismatch')
        os.replace(tmp, zip_output)
        result['zip'] = {
            'file': zip_output.name,
            'path': str(zip_output),
            'sha256': digest(zip_output),
            'size_bytes': zip_output.stat().st_size,
        }

    if source_zip_output:
        result['source_zip'] = _write_source_zip(Path(source_zip_output).resolve())

    write(work / 'assembly-result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('check')
    compiler = sub.add_parser('build')
    compiler.add_argument('--dotnet', default='dotnet')
    compiler.add_argument('--skill-assets', type=Path, help='Directory or zip with catalog.json and referenced skill icons.')
    compiler.add_argument('--race-titles', type=Path, help='Pinned race title PNG archive next to the skill archive.')
    compiler.add_argument('--work', type=Path, default=ROOT/'.build')
    compiler.add_argument('--offline', action='store_true', help='Use only the existing NuGet cache.')
    app = sub.add_parser('assemble')
    app.add_argument('--work', type=Path, default=ROOT/'.build')
    app.add_argument('--runtime-base', type=Path, required=True)
    app.add_argument('--output', type=Path, required=True)
    rel = sub.add_parser('assemble-release')
    rel.add_argument('--work', type=Path, default=ROOT/'.build')
    rel.add_argument('--runtime-base', type=Path, required=True)
    rel.add_argument('--layout', choices=('original', 'shared-python', 'shared-native'), default='shared-native')
    rel.add_argument('--runtime-inputs', type=Path, default=ROOT/'release/runtime-inputs.json')
    rel.add_argument('--output', type=Path, required=True)
    rel.add_argument('--zip-output', type=Path, default=None)
    rel.add_argument('--source-zip-output', type=Path, default=None)
    rel.add_argument('--release-stage', choices=('stable', 'preview'), default=None)
    rel.add_argument('--notes-file', type=Path, default=ROOT/'release/release-notes.json')
    rel.add_argument('--source-tag', default=None)
    rel.add_argument('--source-commit', default=None)
    rel.add_argument('--parent-commit', default=None)
    args = parser.parse_args()
    if args.action == 'check':
        result = check()
    elif args.action == 'build':
        result = build(args.work, args.dotnet, args.offline, args.skill_assets, args.race_titles)
    elif args.action == 'assemble':
        result = assemble(args.work, args.runtime_base, args.output)
    else:
        result = assemble_release(
            args.work,
            args.runtime_base,
            args.output,
            runtime_inputs=args.runtime_inputs,
            layout=args.layout,
            zip_output=args.zip_output,
            source_zip_output=args.source_zip_output,
            release_stage=args.release_stage,
            notes_file=args.notes_file,
            source_tag=args.source_tag,
            source_commit=args.source_commit,
            parent_commit=args.parent_commit,
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
