"""Offline check for a single published MaaUma Windows release. Never uploads files."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import stat
import sys
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}(?:-beta\.[1-9][0-9]*)?'
BASE = 'public-package-manifest.json'
PACER = 'pacer/product-package-manifest.json'
PUBLIC_CONFIG = {
    'config/public-defaults.json': {'product_id', 'automatic_start', 'automatic_update',
                                    'current_account_only', 'connection'},
    'config/public-update.json': {'base_url', 'channel', 'download_source', 'api_transport'},
    'config/update-source.json': {'product_id', 'channel', 'private_service', 'feed_url'},
}
UPDATE_MODULES = {
    'backend/desktop/maauma_service.py', 'backend/desktop/maauma_components.py',
    'backend/desktop/maauma_file_patches.py', 'backend/desktop/mirrorchyan.py',
}


def _load(path):
    # Use the checkout's validators, never an input ZIP or an installed backend.
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


updates = _load('backend/desktop/product_updates.py')
DENIED = _load('scripts/check_source.py').FORBIDDEN_NAMES | {
    'changes.json', 'maauma-file-patch.json', 'accounts.json', 'maauma-modules.json',
}


class Rejected(ValueError):
    """Only constant error codes may be exposed in build output."""


def require(value, code):
    if not value:
        raise Rejected(code)


def release_plan(version):
    require(isinstance(version, str) and len(version) <= 40 and re.fullmatch(VERSION, version)
            and updates.newer(version, '0.8.13'), 'invalid_or_old_version')
    beta = '-beta.' in version
    return dict(tag='v'+version, version=version, prerelease=beta,
                release_stage='preview' if beta else 'stable', channel='beta' if beta else 'stable',
                filename=f'maauma-community-{version}-windows-x64.zip')


def source_plan(root, tag):
    """Check a pushed tag against its source checkout without changing its version."""
    require(isinstance(tag, str) and tag.startswith('v'), 'invalid_tag')
    plan = release_plan(tag[1:])
    interface = json.loads((root / 'interface.json').read_text(encoding='utf-8-sig'))
    suite = json.loads((root / 'maauma-suite.json').read_text(encoding='utf-8-sig'))
    require(interface.get('version') == suite.get('base_version') == plan['version']
            and interface.get('rid') == suite.get('base_product_id') == 'umaa-public'
            and suite.get('edition') == 'community', 'source_tag_mismatch')
    return plan


def _inputs(folder, version):
    name = release_plan(version)['filename']
    require(not folder.drive.startswith('\\\\') and not set('*?[]').intersection(str(folder))
            and '..' not in folder.parts,
            'invalid_archives_directory')
    archive, sums = folder / name, folder / 'SHA256SUMS.txt'
    for path in (*folder.absolute().parents, folder, archive, sums):
        info = path.lstat()
        require(not (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024),
                'linked_input')
    require(archive.is_file() and sums.is_file() and 0 < archive.stat().st_size <= updates.MAX_ARCHIVE
            and 0 < sums.stat().st_size <= 1024**2, 'invalid_input_size')
    packages = [p.name for p in folder.iterdir() if p.name.casefold().endswith('-windows-x64.zip')]
    require(packages == [name], 'ambiguous_full_archive')
    matches = []
    for line in sums.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        row = re.fullmatch(r'([0-9a-fA-F]{64})[ \t]+\*?([a-zA-Z0-9._-]+)', line)
        require(row, 'malformed_checksum_list')
        if row[2].casefold().endswith('-windows-x64.zip'):
            matches.append((row[2], row[1].lower()))
    require(len(matches) == 1 and matches[0][0] == name, 'ambiguous_or_missing_checksum')
    return archive, matches[0][1]


def _inventory(z):
    rows = z.infolist()
    require(len(rows) <= updates.MAX_FILES and sum(r.file_size for r in rows) <= updates.MAX_UNPACKED,
            'archive_too_large')
    for row in rows:
        name = row.filename.casefold()
        parts = name.split('/')
        require(not row.is_dir() and row.orig_filename == row.filename and not row.flag_bits & 1
                and not row.external_attr & 1024 and not stat.S_ISLNK(row.external_attr >> 16)
                and not re.search(r'[\x00-\x1f<>?"*|]', name), 'unsafe_member')
        require(parts[-1] not in DENIED and not parts[-1].startswith('.env')
                and (parts[0] != 'config' or name in PUBLIC_CONFIG)
                and not name.endswith(('.dpapi', '.pfx', '.key', '.uafmodel', '.maacareer'))
                and not name.startswith(('pacer/config/', 'pacer/updates/', 'pacer/logs/', 'logs/', 'exports/'))
                and ('runs' not in parts or name.startswith(('backend/runs/support-card-library/',
                    'pacer/backend/bridges/skills/backend/runs/support-card-library/'))), 'unexpected_content')
    require(len({r.filename.casefold() for r in rows}) == len(rows), 'duplicate_member')


def _check_metadata(z, version):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), 'duplicate_metadata_key')
        return result

    def read(name):
        require(z.getinfo(name).file_size <= 4 * 1024**2, 'metadata_too_large')
        obj = json.loads(z.read(name).decode('utf-8-sig'), object_pairs_hook=unique)
        require(isinstance(obj, dict), 'invalid_metadata')
        return obj

    base = updates.validate_manifest(read(BASE))
    updates.require_community_target(base)
    if updates.newer(version, '0.8.42'):
        adapter = 'backend/desktop/mirrorchyan_delta.py'
        require(adapter in base['files'] and z.getinfo(adapter).file_size > 0, 'update_module_missing')
        index = base.get('mirror_file_inventory')
        require(isinstance(index, dict) and set(index) == set(base['files']), 'missing_mirror_inventory')
        for path, row in index.items():
            require(isinstance(row, dict) and set(row) == {'sha256', 'size_bytes'}
                    and type(row['size_bytes']) is int and row['size_bytes'] == z.getinfo(path).file_size
                    and isinstance(row['sha256'], str) and re.fullmatch('[a-f0-9]{64}', row['sha256']),
                    'invalid_mirror_inventory')
    require(UPDATE_MODULES.issubset(base['files'])
            and all(z.getinfo(n).file_size > 0 for n in UPDATE_MODULES), 'update_module_missing')
    for name, fields in PUBLIC_CONFIG.items():
        config = read(name)
        require(set(config) <= fields and config.get('connection') is None
                and not any(isinstance(x, (list, dict)) for x in config.values()), 'unexpected_config')
        for key in ('base_url', 'feed_url'):
            if key in config:
                url = urlsplit(config[key])
                require(url.scheme == 'https' and url.hostname and url.username is None
                        and not url.fragment and url.query in ('', 'channel=preview', 'channel=stable'),
                        'unexpected_update_url')
    require(base['schema_version'] == 'umaa.public_package.v1' and base['entrypoint'] == 'MFAAvalonia.exe'
            and set(z.namelist()) == set(base['files']) | {BASE}, 'invalid_full_archive')
    with z.open(base['entrypoint']) as exe:
        header = exe.read(4096)
        offset = int.from_bytes(header[60:64], 'little')
        require(header.startswith(b'MZ') and header[offset:offset+6] == b'PE\x00\x00\x64\x86',
                'not_windows_x64')
    edition, suite, pacer = read('maauma-edition.json'), read('maauma-suite.json'), read(PACER)
    stage = base.get('release_stage')
    require(stage in ('preview', 'stable'), 'invalid_release_stage')
    for obj in (base, edition):
        require(obj.get('version') == obj.get('base_version') == version
                and obj.get('product_id') == 'umaa-public' and obj.get('edition') == 'community'
                and obj.get('release_stage') == stage, 'identity_mismatch')
        require(obj.get('publication_ready') is True and obj.get('publication_authorized') is True
                and obj.get('published') is True and obj.get('release_holds') == []
                and obj.get('local_preparation_only') is False and obj.get('local_review_candidate') is False,
                'not_published')
    require(edition.get('user_library_included') is False and suite.get('edition') == 'community'
            and suite.get('base_version') == version and suite.get('base_product_id') == 'umaa-public',
            'invalid_suite')
    require(pacer.get('product_id') == 'uma-cut' and pacer.get('publication_ready') is True
            and pacer.get('edition') == pacer.get('embedded_edition') == 'community'
            and pacer.get('version') == pacer.get('compatible_base_version') == version
            and pacer.get('distribution') == 'open-source' and pacer.get('release_channel') == stage,
            'invalid_embedded_component')
    nested = {n[6:] for n in base['files'] if n.startswith('pacer/') and n != PACER}
    require(nested and isinstance(pacer.get('files'), list)
            and sorted(pacer['files']) == sorted(nested), 'component_inventory_mismatch')
    require(read('interface.json').get('version') == version, 'interface_version_mismatch')
    return stage


def check_event(event, version, verified):
    """Map a verified, published GitHub release to one mirror operation."""
    require(isinstance(event, dict) and event.get('action') in ('published', 'edited'),
            'invalid_release_event')
    repo, release = event.get('repository'), event.get('release')
    require(isinstance(repo, dict) and repo.get('full_name') == 'Chuanye-0v0/MaaUma-Base'
            and isinstance(release, dict) and release.get('draft') is False
            and release.get('published_at') and type(release.get('prerelease')) is bool,
            'wrong_repository_or_unpublished')
    tag = 'v' + version
    require(release.get('tag_name') == tag, 'release_tag_mismatch')
    plan = release_plan(version)
    require(release['prerelease'] == plan['prerelease']
            and verified['release_stage'] == plan['release_stage'], 'release_channel_mismatch')
    assets = release.get('assets')
    require(isinstance(assets, list) and all(isinstance(a, dict)
            and isinstance(a.get('name'), str) for a in assets), 'invalid_release_assets')
    full = [a for a in assets if a['name'].casefold().endswith('-windows-x64.zip')]
    require(len(full) == 1 and full[0]['name'] == verified['filename']
            and full[0].get('state') == 'uploaded'
            and full[0].get('size') == verified['size_bytes']
            and full[0].get('digest') == 'sha256:' + verified['sha256'],
            'release_asset_mismatch')
    return {'tag': tag, 'channel': plan['channel'],
            'operation': 'upload' if event['action'] == 'published' else 'notes_only'}


def check(folder, version):
    archive, expected = _inputs(Path(folder), version)
    with archive.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == expected, 'checksum_mismatch')
        f.seek(0)
        with ZipFile(f) as z:
            _inventory(z)
            stage = _check_metadata(z, version)
            require(stage == release_plan(version)['release_stage'], 'release_channel_mismatch')
            require(z.testzip() is None, 'invalid_crc')
    return dict(filename=archive.name, version=version, release_stage=stage,
                size_bytes=archive.stat().st_size, sha256=expected)


class _Arguments(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'expected --source-tag TAG or --archives DIRECTORY --version VERSION\n')


def main():
    parser = _Arguments(description=__doc__, allow_abbrev=False)
    parser.add_argument('--source-tag', help='Check the source version and print the release plan')
    parser.add_argument('--archives', type=Path)
    parser.add_argument('--version')
    parser.add_argument('--github-event', type=Path,
                        help='Also check a GitHub release event against the verified ZIP')
    args = parser.parse_args()
    try:
        if args.source_tag is not None:
            if any(v is not None for v in (args.archives, args.version, args.github_event)):
                parser.error('mixed inputs')
            print(json.dumps(source_plan(ROOT, args.source_tag), sort_keys=True))
            return 0
        if args.archives is None or args.version is None:
            parser.error('missing archives or version')
        result = check(args.archives, args.version)
        if args.github_event is not None:
            event = json.loads(args.github_event.read_text(encoding='utf-8-sig'))
            result.update(check_event(event, args.version, result))
    except Rejected as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception:
        # Never include local paths or untrusted archive contents in CI logs.
        print('invalid_release_inputs', file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
