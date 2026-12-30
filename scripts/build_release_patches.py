"""Build 12-version dual-channel file patches and run offline upgrade/rollback gates.

Uses compact deduplicated baseline inventories (release/baselines.json) to compute
all delta patch zips without downloading 12 historical full archives. Only the
immediately preceding full archive (N-1) is required to rehearse the real
zipimport updater (prepare -> apply -> preserve user data -> rollback) plus the
out-of-window full-package fallback gate.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'public-package-manifest.json'
CHANNELS = ('preview', 'stable')
LIMIT = 4 * 1024 ** 2
NORMALIZED_DT = (2026, 1, 1, 0, 0, 0)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    os.replace(tmp, path)


def _load_backend_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_updater_helpers():
    # Ensure backend/ is importable without mutating permanent sys.path.
    backend = str(ROOT / 'backend')
    added = False
    if backend not in sys.path:
        sys.path.insert(0, backend)
        added = True
    try:
        from desktop import maauma_components as mc, maauma_file_patches as fp, product_updates as upd
        return mc, fp, upd
    finally:
        if added and backend in sys.path:
            sys.path.remove(backend)


def patch_id(channel: str, source: str, target: str) -> str:
    return 'fp_' + _sha256_bytes(f'base:{source}:{target}:{target}:{channel}'.encode())[:32]


def _version_key(ver: str) -> tuple:
    base, _, pre = ver.partition('-')
    nums = tuple(int(p) for p in base.split('.'))
    if not pre:
        return (nums, 1, 0)
    pre_num = int(pre.split('.')[-1]) if pre.split('.')[-1].isdigit() else 0
    return (nums, 0, pre_num)


def encode_baselines(version_inventories: dict[str, dict], meta_map: dict[str, dict], window_size: int = 12) -> dict:
    path_to_idx: dict[str, int] = {}
    blob_to_idx: dict[tuple[str, int], int] = {}
    paths: list[str] = []
    blobs: list[list] = []
    versions: dict[str, dict] = {}

    for ver in sorted(version_inventories, key=_version_key, reverse=True):
        inv = version_inventories[ver]
        entries: list[list[int]] = []
        for name in sorted(inv):
            row = inv[name]
            p_idx = path_to_idx.get(name)
            if p_idx is None:
                p_idx = len(paths)
                path_to_idx[name] = p_idx
                paths.append(name)
            b_key = (row['sha256'], int(row['size_bytes']))
            b_idx = blob_to_idx.get(b_key)
            if b_idx is None:
                b_idx = len(blobs)
                blob_to_idx[b_key] = b_idx
                blobs.append([b_key[0], b_key[1]])
            entries.append([p_idx, b_idx])
        m = meta_map[ver]
        versions[ver] = {
            'source_sha256': m['source_sha256'],
            'source_manifest_sha256': m['source_manifest_sha256'],
            'members': len(inv),
            'entries': entries,
        }
    return {
        'schema_version': 'maauma.release_baselines.v1',
        'window_size': window_size,
        'paths': paths,
        'blobs': blobs,
        'versions': versions,
    }


def decode_baseline(store: dict, version: str) -> dict[str, dict]:
    if store.get('schema_version') != 'maauma.release_baselines.v1':
        raise ValueError('invalid_baselines_schema')
    paths = store['paths']
    blobs = store['blobs']
    vmeta = store['versions'][version]
    out: dict[str, dict] = {}
    for p_idx, b_idx in vmeta['entries']:
        sha, size_bytes = blobs[b_idx]
        out[paths[p_idx]] = {'sha256': sha, 'size_bytes': int(size_bytes)}
    if len(out) != vmeta['members'] or out[MANIFEST]['sha256'] != vmeta['source_manifest_sha256']:
        raise ValueError(f'baseline_integrity_mismatch:{version}')
    return out


def select_window(store: dict, target_version: str, window_size: int) -> list[str]:
    older = [v for v in store['versions'] if _version_key(v) < _version_key(target_version)]
    older.sort(key=_version_key, reverse=True)
    return older[:window_size]


def archive_inventory(zf: ZipFile, mc) -> dict[str, dict]:
    infos = mc._archive_inventory(zf)
    if len(infos) != len(zf.infolist()):
        raise ValueError('duplicate_archive_entries')
    entries: dict[str, dict] = {}
    for name, info in infos.items():
        with zf.open(info) as fd:
            entries[name] = {
                'sha256': hashlib.file_digest(fd, 'sha256').hexdigest(),
                'size_bytes': info.file_size,
            }
    manifest = json.loads(zf.read(MANIFEST))
    manifest_files = set(manifest['files']) | {MANIFEST}
    if 'mirror_file_inventory' in manifest:
        if manifest['mirror_file_inventory'] != {name: row for name, row in entries.items() if name != MANIFEST}:
            raise ValueError('mirror_file_inventory_mismatch')
    if set(entries) != manifest_files:
        raise ValueError('archive_manifest_file_set_mismatch')
    return entries


def cmd_import_legacy(args) -> dict:
    upgrade_dir = args.legacy_upgrade_dir.resolve()
    legacy_meta = _read_json(upgrade_dir / 'baselines.json')
    target_meta = _read_json(upgrade_dir / 'target.json')
    target_files = _read_json(upgrade_dir / 'target-files.json')

    all_legacy = [v for v in legacy_meta if v != 'clean']
    all_legacy.sort(key=_version_key, reverse=True)
    keep_count = args.keep_count
    selected_legacy = all_legacy[:keep_count - 1]

    inventories: dict[str, dict] = {
        target_meta['version']: target_files,
    }
    meta_map: dict[str, dict] = {
        target_meta['version']: {
            'source_sha256': target_meta['sha256'],
            'source_manifest_sha256': target_meta['manifest_sha256'],
        },
    }
    for ver in selected_legacy:
        inv_path = upgrade_dir / 'baselines' / f'{ver}.json'
        if _sha256_file(inv_path) != legacy_meta[ver]['inventory_sha256']:
            raise ValueError(f'legacy_inventory_sha_mismatch:{ver}')
        inventories[ver] = _read_json(inv_path)
        meta_map[ver] = {
            'source_sha256': legacy_meta[ver]['source_sha256'],
            'source_manifest_sha256': legacy_meta[ver]['source_manifest_sha256'],
        }

    store = encode_baselines(inventories, meta_map, window_size=args.window)
    for ver, original in inventories.items():
        if decode_baseline(store, ver) != original:
            raise ValueError(f'roundtrip_mismatch:{ver}')

    _write_json(args.out, store)
    return {
        'ok': True,
        'out': str(args.out),
        'size_bytes': args.out.stat().st_size,
        'versions': sorted(store['versions'], key=_version_key, reverse=True),
        'window_size': args.window,
        'unique_paths': len(store['paths']),
        'unique_blobs': len(store['blobs']),
    }


def cmd_check(args) -> dict:
    store = _read_json(args.baselines)
    versions = sorted(store['versions'], key=_version_key, reverse=True)
    for ver in versions:
        decode_baseline(store, ver)
        if patch_id('preview', ver, '9.9.9') == patch_id('stable', ver, '9.9.9'):
            raise ValueError(f'patch_id_collision:{ver}')
    return {'ok': True, 'versions': versions, 'window_size': store.get('window_size')}


def _write_member(zf: ZipFile, name: str, data: bytes) -> None:
    zf.writestr(ZipInfo(name, NORMALIZED_DT), data, compress_type=ZIP_DEFLATED, compresslevel=5)


def _make_delta(
    target_zip: Path,
    channel: str,
    target_info: dict,
    entries: dict[str, dict],
    changed: list[str],
    deleted: list[str],
    from_version: str,
    target_version: str,
    source_manifest_sha: str,
    out_dir: Path,
    fp,
) -> dict:
    base_meta = {
        'component_id': 'base',
        'product_id': 'umaa-public',
        'version': target_version,
        'base_version': target_version,
    }
    ident = patch_id(channel, from_version, target_version)
    suffix = '' if channel == 'preview' else '-' + channel
    out_path = out_dir / f'maauma-community-{from_version}-to-{target_version}{suffix}.zip'
    tmp = out_path.with_suffix('.zip.tmp')

    with ZipFile(target_zip, 'r') as zf:
        raw_manifest = zf.read(MANIFEST)
        identity = {
            **base_meta,
            'patch_id': ident,
            'from_version': from_version,
            'channel': channel,
            'from_manifest_sha256': source_manifest_sha,
            'target_archive_sha256': target_info['sha256'],
            'target_manifest_sha256': _sha256_bytes(raw_manifest),
        }
        pm = {
            **identity,
            'schema_version': 'maauma.file_patch_manifest.v1',
            'target_manifest_name': MANIFEST,
            'target_manifest_member': 'target-manifest.json',
            'target_files': entries,
            'operations': [],
            'deleted': deleted,
        }
        with ZipFile(tmp, 'w') as dest:
            _write_member(dest, 'target-manifest.json', raw_manifest)
            for idx, name in enumerate(changed):
                member_name = f'files/{idx:05d}.bin'
                _write_member(dest, member_name, zf.read(name))
                pm['operations'].append({'mode': 'file', 'path': name, 'member': member_name})
            meta_bytes = json.dumps(pm, ensure_ascii=False).encode('utf-8')
            if len(meta_bytes) > LIMIT or len(raw_manifest) > LIMIT:
                raise ValueError('patch_manifest_exceeds_limit')
            _write_member(dest, fp.MANIFEST, meta_bytes)

    row = {
        **identity,
        'schema_version': 'maauma.file_patch.v1',
        'transfer': 'file_patch',
        'sha256': _sha256_file(tmp),
        'size_bytes': tmp.stat().st_size,
        'url': f'/v1/public/patches/{ident}/download',
    }
    full = {
        **base_meta,
        'channel': channel,
        'sha256': target_info['sha256'],
        'size_bytes': target_info['bytes'],
        'url': '/v1/public/downloads/1',
    }
    if row['size_bytes'] >= full['size_bytes']:
        raise ValueError(f'delta_not_smaller_than_full:{out_path.name}')
    if fp.descriptor(row, full, kind='base', source=from_version, channel=channel) != row:
        raise ValueError(f'delta_descriptor_mismatch:{out_path.name}')
    plan = fp.inspect(tmp, row)
    if plan['files'] != entries or plan['operations'] != pm['operations']:
        raise ValueError(f'delta_inspect_mismatch:{out_path.name}')
    os.replace(tmp, out_path)
    return {
        'file': out_path.name,
        'entry': row,
        'operations': changed,
        'deleted': deleted,
    }


def _rehearse_with_previous(
    previous_zip: Path,
    origin_version: str,
    target_zip: Path,
    target_version: str,
    target_info: dict,
    target_entries: dict[str, dict],
    old_entries: dict[str, dict],
    edges_for_origin: dict[str, dict],
    out_dir: Path,
    fallback_version: str,
    fallback_manifest_sha: str,
) -> dict:
    # Load updater modules directly from the pinned previous release zip in isolation.
    saved_modules = dict(sys.modules)
    saved_path = list(sys.path)
    old_env = {k: os.environ.get(k) for k in ('TEMP', 'TMP', 'UMA_PUBLIC_LOCK_ROOT', 'LOCALAPPDATA', 'APPDATA')}
    for key in [k for k in list(sys.modules) if k == 'desktop' or k.startswith('desktop.')]:
        sys.modules.pop(key, None)

    rehearsal_root = out_dir / '_rehearsal_tmp'
    rehearsal_root.mkdir(parents=True, exist_ok=True)
    for k in old_env:
        os.environ[k] = str(rehearsal_root)

    try:
        sys.path.insert(0, str(previous_zip / 'backend'))
        from desktop import maauma_components as mc, maauma_file_patches as fp
        from desktop import maauma_service as svc, product_updates as upd
        from desktop.maauma_components_parts import archives as _arch, installation, maintenance
        for mod in (mc, fp, svc, upd, _arch, installation, maintenance):
            if not Path(mod.__file__).is_relative_to(previous_zip / 'backend'):
                raise RuntimeError(f'stale_module_outside_previous_zip:{mod.__name__}:{mod.__file__}')

        def keep(path: str) -> bool:
            return mc.preserved(path) or path in mc.MUTABLE

        def seed_user_files(root: Path, channel: str) -> dict[str, str]:
            cfg_path = root / svc.PUBLIC_CONFIG
            if _read_json(cfg_path).get('channel') != channel:
                _write_json(cfg_path, {**_read_json(cfg_path), 'channel': channel})
            fixtures = {
                'config/test-preserve-user.json': {'preserve': True},
                'config/maauma-update-announcements.json': {
                    'schema_version': 'maauma.announcement_seen.v1',
                    'seen_versions': [f'{origin_version}:community'],
                },
                'pacer/backend/runs/standalone-panel/career-settings.json': {
                    'schema_version': 'uma.career_panel_presets.v1',
                    'selected_id': 1,
                },
                'backend/runs/shared-skill-lists.json': {'lists': []},
                'backend/runs/harvest-presets.json': {'presets': []},
                'pacer/config/test-preserve-user.json': {'preserve': True},
                'pacer/backend/runs/standalone-panel/test-preserve-user.json': {'preserve': True},
            }
            for rel, payload in fixtures.items():
                if not keep(rel):
                    raise ValueError(f'fixture_not_preserved:{rel}')
                if not (root / rel).exists():
                    _write_json(root / rel, payload)
            names = list(fixtures) + [k for k in _read_json(root / MANIFEST)['files'] if keep(k)]
            return {n: _sha256_file(root / n) for n in names}

        def verify_tree(root: Path, expected: dict, absent: list[str], saved: dict[str, str]) -> int:
            checked = 0
            for name, row in expected.items():
                if keep(name):
                    continue
                fpath = root / name
                if not fpath.is_file() or fpath.stat().st_size != row['size_bytes'] or _sha256_file(fpath) != row['sha256']:
                    raise ValueError(f'rehearsal_file_mismatch:{name}')
                checked += 1
            for name in absent:
                if (root / name).exists():
                    raise ValueError(f'rehearsal_deleted_file_survived:{name}')
            for name, digest in saved.items():
                if _sha256_file(root / name) != digest:
                    raise ValueError(f'rehearsal_user_data_mutated:{name}')
            return checked

        results: dict[str, dict] = {}
        fallback_results: dict[str, dict] = {}

        for channel in CHANNELS:
            edge = edges_for_origin[channel]
            row = edge['entry']
            delta_path = out_dir / edge['file']
            full = {
                'component_id': 'base',
                'product_id': 'umaa-public',
                'version': target_version,
                'base_version': target_version,
                'channel': channel,
                'sha256': target_info['sha256'],
                'size_bytes': target_info['bytes'],
                'url': '/v1/public/downloads/1',
            }
            inline = channel == 'preview' and _version_key(origin_version) >= _version_key('0.8.4')

            # Gate A: Real upgrade + user-data preservation + rollback.
            with TemporaryDirectory(prefix=f'u-{channel}-', dir=rehearsal_root) as tmp:
                root = Path(tmp).resolve()
                with ZipFile(previous_zip, 'r') as zf:
                    zf.extractall(root)
                saved = seed_user_files(root, channel)
                lookups: list[str] = []
                transfers: list[str] = []

                def offline_wire(where, path, **kwargs):
                    if kwargs.get('binary'):
                        if path != row['url']:
                            raise AssertionError(f'unexpected_download_url:{path}')
                        transfers.append(delta_path.name)
                        stream = delta_path.open('rb')
                        stream.headers = {'Content-Length': str(row['size_bytes'])}
                        return stream
                    if path == f'/v1/public/catalog?channel={channel}':
                        lookups.append('catalog')
                        res = {'schema_version': 'maauma.public_catalog.v1', 'base': full, 'components': []}
                        if inline:
                            res['patches'] = {origin_version: row}
                        return res
                    expected_patch_q = f'/v1/public/patches?from_version={origin_version}&to_version={target_version}&channel={channel}'
                    if path == expected_patch_q:
                        lookups.append('patches')
                        return {'schema_version': 'maauma.patch_catalog.v1', 'patch': row}
                    raise AssertionError(f'unexpected_wire_path:{path}')

                def no_private(*_a, **_kw):
                    raise AssertionError('unexpected_private_call')

                with (patch('urllib.request.urlopen', side_effect=AssertionError('unexpected_live_network_in_offline_rehearsal')),
                      patch.object(svc, 'public_wire', side_effect=offline_wire),
                      patch.object(svc, 'wire', side_effect=no_private),
                      patch.object(svc, 'credentials', side_effect=no_private),
                      patch.object(svc, 'identity_helper', side_effect=no_private),
                      patch.object(maintenance, '_live_suite_helpers', return_value=set()),
                      patch.object(installation, '_terminate_installation_pacer_processes', return_value=[])):
                    if hasattr(fp, 'select_transfer'):
                        mismatch = dict(row, from_manifest_sha256='0' * 64)
                        if fp.select_transfer(root, kind='base', full=full, source_version=origin_version,
                                              community=True, community_patches={origin_version: mismatch}) != (None, 'local_state_mismatch'):
                            raise ValueError('expected_local_state_mismatch_fallback')
                        if fp.select_transfer(root, kind='base', full=full, source_version=origin_version,
                                              community=True, community_patches={}) != (None, 'no_patch'):
                            raise ValueError('expected_no_patch_fallback')
                    prepared = mc.prepare(root, mode='update')
                    if prepared['status'] != 'prepared' or prepared['version'] != target_version:
                        raise ValueError(f'prepare_failed:{prepared}')
                    ticket = Path(prepared['ticket'])
                    entry_row, = _read_json(ticket)['entries']
                    if entry_row['delivery'] != 'file_patch':
                        raise ValueError(f'expected_file_patch:{entry_row}')
                    installed = mc.apply_prepared(root, ticket)
                    if installed['status'] != 'installed' or upd.installation(root)[2]['version'] != target_version:
                        raise ValueError(f'install_failed:{installed}')
                    verified_count = verify_tree(root, target_entries, edge['deleted'], saved)
                    rolled = mc.rollback(root, ticket)
                    if rolled['status'] != 'rolled_back' or upd.installation(root)[2]['version'] != origin_version:
                        raise ValueError(f'rollback_failed:{rolled}')
                    restored_count = verify_tree(root, old_entries, list(set(target_entries) - set(old_entries)), saved)
                results[channel] = {
                    'source': origin_version,
                    'target': target_version,
                    'delivery': 'file_patch',
                    'patch_file': delta_path.name,
                    'patch_size_bytes': row['size_bytes'],
                    'operations': len(edge['operations']),
                    'deleted_count': len(edge['deleted']),
                    'prepared': True,
                    'installed': True,
                    'rolled_back': True,
                    'managed_verified': verified_count,
                    'restored_verified': restored_count,
                    'preserved_user_files': len(saved),
                    'lookups': lookups,
                    'transfers': transfers,
                }

            # Gate B: Out-of-window version falls back cleanly to full package.
            with TemporaryDirectory(prefix=f'fb-{channel}-', dir=rehearsal_root) as tmp:
                root = Path(tmp).resolve()
                with ZipFile(previous_zip, 'r') as zf:
                    for rel in (MANIFEST, svc.PUBLIC_CONFIG, 'maauma-suite.json', 'maauma-edition.json'):
                        zf.extract(rel, root)
                for rel in (MANIFEST, 'maauma-suite.json', 'maauma-edition.json'):
                    obj = _read_json(root / rel)
                    if 'version' in obj:
                        obj['version'] = fallback_version
                    if 'base_version' in obj:
                        obj['base_version'] = fallback_version
                    _write_json(root / rel, obj)
                cfg_path = root / svc.PUBLIC_CONFIG
                _write_json(cfg_path, {**_read_json(cfg_path), 'channel': channel})
                cfg_digest = _sha256_file(cfg_path)
                fb_transfers: list[str] = []

                def fb_wire(where, path, **kwargs):
                    if kwargs.get('binary'):
                        if path != full['url']:
                            raise AssertionError(f'unexpected_fb_url:{path}')
                        fb_transfers.append(target_zip.name)
                        stream = target_zip.open('rb')
                        stream.headers = {'Content-Length': str(full['size_bytes'])}
                        return stream
                    if path == f'/v1/public/catalog?channel={channel}':
                        # Advertise only the 12 in-window patches (fallback_version absent).
                        return {'schema_version': 'maauma.public_catalog.v1', 'base': full, 'components': [],
                                'patches': {origin_version: row}}
                    expected_q = f'/v1/public/patches?from_version={fallback_version}&to_version={target_version}&channel={channel}'
                    if path == expected_q:
                        return {'schema_version': 'maauma.patch_catalog.v1', 'patch': None}
                    raise AssertionError(f'unexpected_fb_path:{path}')

                with (patch('urllib.request.urlopen', side_effect=AssertionError('unexpected_live_network_in_offline_rehearsal')),
                      patch.object(svc, 'public_wire', side_effect=fb_wire),
                      patch.object(svc, 'wire', side_effect=no_private),
                      patch.object(svc, 'credentials', side_effect=no_private),
                      patch.object(svc, 'identity_helper', side_effect=no_private),
                      patch.object(maintenance, '_live_suite_helpers', return_value=set()),
                      patch.object(installation, '_terminate_installation_pacer_processes', return_value=[])):
                    if hasattr(fp, 'select_transfer'):
                        sel = fp.select_transfer(root, kind='base', full=full, source_version=fallback_version,
                                               community=True, community_patches={origin_version: row})
                        if sel != (None, 'no_patch'):
                            raise ValueError(f'expected_out_of_window_no_patch:{sel}')
                    prepared = mc.prepare(root, mode='update')
                    if prepared['status'] != 'prepared' or prepared['version'] != target_version:
                        raise ValueError(f'fb_prepare_failed:{prepared}')
                    ticket = Path(prepared['ticket'])
                    item, = _read_json(ticket)['entries']
                    if item.get('delivery', 'full') != 'full':
                        raise ValueError(f'expected_full_fallback:{item}')
                    if fb_transfers != [target_zip.name] or _sha256_file(ticket.parent / item['file']) != full['sha256']:
                        raise ValueError('fb_archive_hash_mismatch')
                    if _sha256_file(cfg_path) != cfg_digest:
                        raise ValueError('fb_config_mutated')
                fallback_results[channel] = {
                    'out_of_window_version': fallback_version,
                    'delivery': 'full',
                    'transfers': fb_transfers,
                    'target_sha256': full['sha256'],
                    'ok': True,
                }

        return {'in_window_upgrade': results, 'out_of_window_fallback': fallback_results}
    finally:
        # Clean temp extraction folder and restore environment / modules.
        import shutil
        shutil.rmtree(rehearsal_root, ignore_errors=True)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sys.path[:] = saved_path
        for key in list(sys.modules):
            if key not in saved_modules:
                sys.modules.pop(key, None)
        sys.modules.update(saved_modules)


def cmd_build_and_rehearse(args) -> dict:
    mc, fp, upd = _load_updater_helpers()
    target_zip = args.target_zip.resolve()
    target_version = args.target_version
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    store = _read_json(args.baselines)

    window_versions = select_window(store, target_version, args.window)
    if not window_versions:
        raise ValueError('no_baseline_versions_available')

    # Inspect and validate target full archive.
    with ZipFile(target_zip, 'r') as zf:
        target_info = {
            'version': target_version,
            'file': target_zip.name,
            'sha256': _sha256_file(target_zip),
            'bytes': target_zip.stat().st_size,
            'members': len(zf.infolist()),
            'manifest_sha256': _sha256_bytes(zf.read(MANIFEST)),
        }
        name, manifest = upd.inspect_archive(target_zip, {'product_id': 'umaa-public', 'version': target_version}, local_test=False)
        if name != MANIFEST or manifest.get('base_version') != target_version:
            raise ValueError('target_manifest_validation_failed')
        upd.require_community_target(manifest)
        entries = archive_inventory(zf, mc)

    def keep(path: str) -> bool:
        return mc.preserved(path) or path in mc.MUTABLE

    def build_one_version(from_ver: str) -> dict:
        old = decode_baseline(store, from_ver)
        changed = sorted(k for k in entries if entries[k] != old.get(k) and not keep(k))
        deleted = sorted(old.keys() - entries.keys())
        if any(keep(k) for k in deleted):
            raise ValueError(f'preserved_path_deleted:{from_ver}')
        if not {MANIFEST, 'interface.json', 'maauma-edition.json'} <= set(changed):
            raise ValueError(f'core_metadata_unchanged:{from_ver}')
        result = {}
        for ch in CHANNELS:
            result[ch] = _make_delta(
                target_zip, ch, target_info, entries, changed, deleted,
                from_ver, target_version, old[MANIFEST]['sha256'], out_dir, fp,
            )
        if result['preview']['entry']['patch_id'] == result['stable']['entry']['patch_id']:
            raise ValueError(f'channel_patch_id_collision:{from_ver}')
        return result

    if args.reuse_existing_patches and (out_dir / 'patches.json').is_file() and (out_dir / 'patches-stable.json').is_file():
        edges = {}
        pm = _read_json(out_dir / 'patches.json')
        sm = _read_json(out_dir / 'patches-stable.json')
        for v in window_versions:
            edges[v] = {'preview': pm[v], 'stable': sm[v]}
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            edges = dict(zip(window_versions, pool.map(build_one_version, window_versions)))

        for ch in CHANNELS:
            matrix = {v: edges[v][ch] for v in window_versions}
            if len({m['entry']['patch_id'] for m in matrix.values()}) != len(window_versions):
                raise ValueError(f'duplicate_patch_ids:{ch}')
            fname = 'patches.json' if ch == 'preview' else 'patches-stable.json'
            _write_json(out_dir / fname, matrix)

    report = {
        'ok': True,
        'target': target_info,
        'window_size': args.window,
        'window_versions': window_versions,
        'total_patches': len(window_versions) * len(CHANNELS),
        'preview_total_bytes': sum(edges[v]['preview']['entry']['size_bytes'] for v in window_versions),
        'stable_total_bytes': sum(edges[v]['stable']['entry']['size_bytes'] for v in window_versions),
        'rehearsal': None,
    }

    if args.previous_zip:
        prev_zip = args.previous_zip.resolve()
        prev_ver = args.previous_version or window_versions[0]
        if prev_ver not in store['versions']:
            raise ValueError(f'previous_version_not_in_baselines:{prev_ver}')
        prev_meta = store['versions'][prev_ver]
        if _sha256_file(prev_zip) != prev_meta['source_sha256']:
            raise ValueError(f'previous_zip_sha_mismatch:{prev_ver}')
        old_entries = decode_baseline(store, prev_ver)
        fallback_ver = args.fallback_version or '0.8.2'
        report['rehearsal'] = _rehearse_with_previous(
            prev_zip, prev_ver, target_zip, target_version, target_info,
            entries, old_entries, edges[prev_ver], out_dir,
            fallback_ver, '0' * 64,
        )

    _write_json(out_dir / 'offline-rehearsal-report.json', report)
    return report


def cmd_update_baseline(args) -> dict:
    mc, _fp, _upd = _load_updater_helpers()
    store = _read_json(args.baselines)
    target_zip = args.target_zip.resolve()
    version = args.version
    with ZipFile(target_zip, 'r') as zf:
        inv = archive_inventory(zf, mc)
        manifest_sha = _sha256_bytes(zf.read(MANIFEST))
    archive_sha = _sha256_file(target_zip)

    inventories = {v: decode_baseline(store, v) for v in store['versions']}
    meta_map = {
        v: {
            'source_sha256': store['versions'][v]['source_sha256'],
            'source_manifest_sha256': store['versions'][v]['source_manifest_sha256'],
        }
        for v in store['versions']
    }
    inventories[version] = inv
    meta_map[version] = {
        'source_sha256': archive_sha,
        'source_manifest_sha256': manifest_sha,
    }
    keep_max = args.window + 1
    ordered = sorted(inventories, key=_version_key, reverse=True)[:keep_max]
    trimmed_inv = {v: inventories[v] for v in ordered}
    trimmed_meta = {v: meta_map[v] for v in ordered}
    new_store = encode_baselines(trimmed_inv, trimmed_meta, window_size=args.window)
    _write_json(args.baselines, new_store)
    return {
        'ok': True,
        'added': version,
        'versions': ordered,
        'size_bytes': args.baselines.stat().st_size,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)

    imp = sub.add_parser('import-legacy-baselines')
    imp.add_argument('--legacy-upgrade-dir', type=Path, required=True)
    imp.add_argument('--out', type=Path, default=ROOT / 'release/baselines.json')
    imp.add_argument('--window', type=int, default=12)
    imp.add_argument('--keep-count', type=int, default=13)

    chk = sub.add_parser('check')
    chk.add_argument('--baselines', type=Path, default=ROOT / 'release/baselines.json')

    br = sub.add_parser('build-and-rehearse')
    br.add_argument('--target-zip', type=Path, required=True)
    br.add_argument('--target-version', required=True)
    br.add_argument('--baselines', type=Path, default=ROOT / 'release/baselines.json')
    br.add_argument('--window', type=int, default=12)
    br.add_argument('--out-dir', type=Path, required=True)
    br.add_argument('--previous-zip', type=Path, default=None)
    br.add_argument('--previous-version', default=None)
    br.add_argument('--fallback-version', default='0.8.2')
    br.add_argument('--reuse-existing-patches', action='store_true')

    ub = sub.add_parser('update-baseline')
    ub.add_argument('--baselines', type=Path, default=ROOT / 'release/baselines.json')
    ub.add_argument('--target-zip', type=Path, required=True)
    ub.add_argument('--version', required=True)
    ub.add_argument('--window', type=int, default=12)

    args = parser.parse_args()
    if args.action == 'import-legacy-baselines':
        result = cmd_import_legacy(args)
    elif args.action == 'check':
        result = cmd_check(args)
    elif args.action == 'build-and-rehearse':
        result = cmd_build_and_rehearse(args)
    else:
        result = cmd_update_baseline(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
