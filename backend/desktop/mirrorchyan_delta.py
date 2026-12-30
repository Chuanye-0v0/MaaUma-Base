"""Rebuild one authenticated public file patch from a MirrorChyan delta ZIP.

Never extract members or apply changes.json. The caller has checked the wire
digest; this module still requires the exact bytes of the signed-off patch.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from desktop import maauma_components as components
from desktop import maauma_file_patches as patches
from desktop import product_updates as updates

_MANIFEST = 'public-package-manifest.json'
_CHANGES = 'changes.json'
_FIELDS = ('added', 'modified', 'deleted', 'added_dir', 'deleted_dir')
_LIMIT = 4 * 1024**2
_RESERVED = {_CHANGES, 'distribution-receipt.json', 'pacer/distribution-receipt.json'}
_MUTABLE = {path.casefold() for path in components.MUTABLE}


def _require(ok):
    if not ok:
        raise updates.UpdateError('mirror_delta_invalid')


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _json(raw):
    _require(0 < len(raw) <= _LIMIT)
    value = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_object)
    _require(isinstance(value, dict))
    return value


def _name(path, directory=False):
    _require(isinstance(path, str) and len(path) <= 4096 and path.count('/') < 128)
    if directory:
        path = path.removesuffix('/')
    updates.relative_path(path)
    _require(path != '.' and not re.search(r'[\x00-\x1f<>?"*|]', path)
             and not any(part in ('', '.', '..') for part in path.split('/')))
    return path


def _protected(path):
    return path.casefold() in _MUTABLE or components.preserved(path.casefold())


def _directories(files):
    return {path[:m.start()] for path in files for m in re.finditer('/', path)}


def _inventory(archive):
    files = components._archive_inventory(archive)
    directories = set()
    for info in archive.infolist():
        directory = info.is_dir()
        name = _name(info.filename, directory)
        kind = stat.S_IFMT(info.external_attr >> 16)
        _require(info.orig_filename == info.filename and not info.flag_bits & 0x41
                 and info.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                 and not info.external_attr & 0x400
                 and kind in (0, stat.S_IFDIR if directory else stat.S_IFREG))
        if directory:
            _require(info.file_size == 0 and name not in directories)
            directories.add(name)
        else:
            _require(not info.external_attr & 0x10)
    _require(_CHANGES in files and _MANIFEST in files
             and max(files[_CHANGES].file_size, files[_MANIFEST].file_size) <= _LIMIT)
    return files, directories


def _file_set(raw, version, digest):
    _require(hashlib.sha256(raw).hexdigest() == digest)
    manifest = updates.validate_manifest(_json(raw))
    updates.require_community_target(manifest)
    _require(manifest['schema_version'] == 'umaa.public_package.v1'
             and manifest['version'] == version and manifest.get('base_version', version) == version
             and manifest.get('publication_ready') is True and not manifest.get('release_holds')
             and len(manifest['files']) < updates.MAX_FILES)
    files = {_MANIFEST} | {_name(p) for p in manifest['files']}
    _require(not {p.casefold() for p in files} & _RESERVED)
    return files, manifest


def _check_changes(changes, source, target, files, directories):
    _require(changes.keys() <= set(_FIELDS))
    sets = []
    for key in _FIELDS:
        values = changes.get(key, [])
        _require(isinstance(values, list) and len(values) <= updates.MAX_FILES)
        paths = {_name(p, key.endswith('_dir')) for p in values}
        _require(len(paths) == len(values))
        sets.append(paths)
    added, modified, deleted, new_dirs, old_dirs = sets
    source_dirs, target_dirs = _directories(source), _directories(target)
    all_names = source | target
    all_dirs = source_dirs | target_dirs
    # No case aliases, file-to-directory swaps, or instructions outside the
    # two authenticated file sets. Directories are informative, never applied.
    _require(len({p.casefold() for p in all_names | all_dirs}) == len(all_names) + len(all_dirs))
    _require(added == target - source and deleted == source - target
             and _MANIFEST in modified and modified <= (source & target)
             and set(files) == added | modified | {_CHANGES}
             and new_dirs <= target_dirs - source_dirs and old_dirs <= source_dirs - target_dirs
             and directories <= target_dirs and not any(map(_protected, deleted | old_dirs)))
    return added | modified, sorted(deleted)


def _target_index(manifest, target):
    """The target manifest digest authenticates the entire index, except itself."""
    if 'mirror_file_inventory' not in manifest:
        return None
    declared = manifest['mirror_file_inventory']
    _require(isinstance(declared, dict) and set(declared) == target - {_MANIFEST})
    total = 0
    for row in declared.values():
        _require(isinstance(row, dict) and set(row) == {'sha256', 'size_bytes'}
                 and isinstance(row['sha256'], str) and re.fullmatch('[0-9a-f]{64}', row['sha256'])
                 and type(row['size_bytes']) is int and 0 <= row['size_bytes'] <= updates.MAX_UNPACKED)
        total += row['size_bytes']
    _require(total <= updates.MAX_UNPACKED)
    return declared


def _plain(path, *, directory=False):
    info = path.lstat()
    _require(not getattr(info, 'st_file_attributes', 0) & 0x400
             and (stat.S_ISDIR(info.st_mode) if directory else
                  stat.S_ISREG(info.st_mode) and info.st_nlink == 1))
    return info


def _local(root, name, checked):
    parent = root
    for part in name.split('/')[:-1]:
        parent = parent / part
        if parent not in checked:
            _plain(parent, directory=True)
            checked.add(parent)
    path = root / name
    return path, _plain(path)


def _member(name):
    # Keep the public Windows release builder's ZIP header and deflate level.
    info = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    info.create_system = 0
    info.compress_type = ZIP_DEFLATED
    if hasattr(info, 'compress_level'):
        info.compress_level = 5
    else:  # The embedded Python 3.11 uses this spelling.
        info._compresslevel = 5
    return info


def _stream(source, size, destination=None):
    digest = hashlib.sha256()
    count = 0
    while block := source.read(1024**2):
        count += len(block)
        _require(count <= size)
        digest.update(block)
        if destination is not None:
            destination.write(block)
    _require(count == size)
    return dict(sha256=digest.hexdigest(), size_bytes=size)


def _convert(root, delta_path, output, entry):
    channel, version = entry['channel'], entry['version']
    _require(channel in updates.CHANNELS and entry['base_version'] == version)
    patches.descriptor(entry, dict(version=version, sha256=entry['target_archive_sha256']),
                       kind='base', source=entry['from_version'], channel=channel)
    _require(updates.newer(version, entry['from_version']))
    for directory in (root, delta_path.parent, output.parent):
        for parent in reversed((directory, *directory.parents)):
            _plain(parent, directory=True)
    _require(not os.path.lexists(output))
    if output.is_relative_to(root):
        _require(output.is_relative_to(root / 'updates' / 'suite-staged'))
    _require(0 < _plain(delta_path).st_size <= updates.MAX_ARCHIVE)
    checked = {root}
    source_path, source_stat = _local(root, _MANIFEST, checked)
    _require(0 < source_stat.st_size <= _LIMIT)
    with source_path.open('rb') as stream:
        _require(os.path.samestat(source_stat, os.fstat(stream.fileno())))
        source, _ = _file_set(stream.read(_LIMIT+1), entry['from_version'], entry['from_manifest_sha256'])
    with ZipFile(delta_path) as archive:
        files, directories = _inventory(archive)
        raw = archive.read(_MANIFEST)
        target, manifest = _file_set(raw, version, entry['target_manifest_sha256'])
        provided, deleted = _check_changes(_json(archive.read(_CHANGES)), source, target, files, directories)
        indexed = _target_index(manifest, target)
        for name in provided | set(deleted):
            if not _protected(name):
                try:
                    _local(root, name, checked)
                except FileNotFoundError:
                    pass  # Newly added or already absent. Never operate on it.
        # Reproduce scripts/build_release_patches.py::_make_delta including
        # key order, manifest duplication and member order. Only generated
        # names (never remote paths) appear in the output ZIP.
        changed = {name for name in provided if not _protected(name)}
        identity = {k:entry[k] for k in ('component_id','product_id','version','base_version','patch_id',
                    'from_version','channel','from_manifest_sha256','target_archive_sha256','target_manifest_sha256')}
        inventory, operations = {}, []
        pm = dict(identity, schema_version='maauma.file_patch_manifest.v1', target_manifest_name=_MANIFEST,
                  target_manifest_member='target-manifest.json', target_files=inventory,
                  operations=operations, deleted=deleted)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=output.parent, suffix='.tmp', delete=False) as stream:
                tmp = Path(stream.name)
                with ZipFile(stream, 'w') as result:
                    result.writestr(_member('target-manifest.json'), raw)
                    remaining = updates.MAX_UNPACKED
                    for name in sorted(target):
                        if name in changed:
                            size = files[name].file_size
                            _require(size <= remaining)
                            if indexed is not None and name != _MANIFEST:
                                _require(indexed[name]['size_bytes'] == size)
                            member = f'files/{len(operations):05d}.bin'
                            info = _member(member)
                            info.file_size = size
                            with archive.open(files[name]) as src, result.open(info, 'w') as dest:
                                row = _stream(src, size, dest)
                            if indexed is not None and name != _MANIFEST:
                                _require(row == indexed[name])
                            operations.append(dict(mode='file', path=name, member=member))
                            _require(stream.tell() <= entry['size_bytes'])
                        elif indexed is not None:
                            # Reuse validation remains the normal installer's job.
                            # Never consult the user's mutable settings for an indexed release.
                            item = indexed[name]
                            row = dict(sha256=item['sha256'], size_bytes=item['size_bytes'])
                            if name in provided:
                                _require(files[name].file_size == row['size_bytes'] <= remaining)
                                with archive.open(files[name]) as src:
                                    _require(_stream(src, row['size_bytes']) == row)
                        else:
                            _require(name not in provided)
                            path, before = _local(root, name, checked)
                            _require(before.st_size <= remaining)
                            with path.open('rb') as src:
                                _require(os.path.samestat(before, os.fstat(src.fileno())))
                                row = _stream(src, before.st_size)
                        remaining -= row['size_bytes']
                        _require(remaining >= 0)
                        inventory[name] = row
                    metadata = json.dumps(pm, ensure_ascii=False).encode('utf-8')
                    _require(len(metadata) <= _LIMIT)
                    result.writestr(_member(patches.MANIFEST), metadata)
            _require(tmp.stat().st_size == entry['size_bytes'] and patches._hash(tmp) == entry['sha256'])
            _require(not os.path.lexists(output))
            if os.name == 'nt':
                tmp.rename(output)  # Does not overwrite an existing Windows file.
                tmp = None
            else:
                os.link(tmp, output)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return output


def convert(root: Path, delta_path: Path, output_path: Path, entry: dict) -> Path:
    """Validate and publish a draft ZIP only. All other cases use the normal fallback."""
    try:
        return _convert(*(Path(os.path.abspath(p)) for p in (root, delta_path, output_path)), entry)
    except Exception:
        # Do not expose member names, local paths or any underlying URL.
        raise updates.UpdateError('mirror_delta_invalid') from None
