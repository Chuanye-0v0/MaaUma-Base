"""Temporary registry recovery using only a synthetic installation."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import time
from types import SimpleNamespace

import pytest


SOURCE = (Path(__file__).resolve().parents[1]
          / 'pacer/backend/core/auto_trainer/pacer_run_retention.py')


@pytest.fixture
def registry(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('retention_under_test', SOURCE)
    retention = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(retention)
    workspace = tmp_path / 'pacer' / 'backend'
    directory = workspace / 'runs' / 'maintenance'
    directory.mkdir(parents=True)
    monkeypatch.setattr(retention, '_installed', lambda *_: True)
    return retention, workspace, directory / 'pacer-run-retention.json'


def temporary(path, suffix):
    return path.with_name(f'{path.name}.{suffix}.tmp')


def age(path, seconds=7200):
    timestamp = time.time() - seconds
    os.utime(path, (timestamp, timestamp))


def test_serialization_failure_removes_partial_temp(registry):
    retention, _, path = registry
    retention._write(path, {'original': True})
    original = path.read_bytes()
    with pytest.raises(TypeError, match='not JSON serializable'):
        retention._write(path, {'partial': [1, object()]})
    assert path.read_bytes() == original
    assert list(path.parent.glob('*.tmp')) == []


def test_locked_cycle_reclaims_only_aged_owned_regular_files(registry):
    retention, workspace, path = registry
    assert retention.maintain(workspace)['status'] == 'completed'
    lock = path.with_suffix('.lock')
    lock_before = lock.stat()
    original = lock.read_bytes()
    orphan = temporary(path, 'a' * 32)
    orphan.write_text('{"truncated":', encoding='utf8')
    young = temporary(path, 'b' * 32)
    young.write_text('fresh', encoding='utf8')
    unrelated = [temporary(path, 'c' * 31), temporary(path, 'g' * 32),
                 temporary(path, 'D' * 32), path.parent / 'other.json.tmp']
    for item in unrelated:
        item.write_text('foreign', encoding='utf8')
        age(item)
    directory = temporary(path, 'e' * 32)
    directory.mkdir()
    age(directory)

    # Even a synthetic future retention clock cannot age an active temp file.
    assert retention.maintain(workspace, now=time.time() + 86400)['status'] == 'completed'
    assert orphan.exists() and young.exists()
    age(orphan)
    held = retention._take_lock(lock)
    try:
        assert retention.maintain(workspace)['status'] == 'busy'
        assert orphan.exists()
    finally:
        held.close()

    assert retention.maintain(workspace)['status'] == 'completed'
    assert not orphan.exists()
    assert young.read_text(encoding='utf8') == 'fresh'
    assert all(item.read_text(encoding='utf8') == 'foreign' for item in unrelated)
    assert directory.is_dir()
    assert json.loads(path.read_text(encoding='utf8'))['schema_version'] == retention.SCHEMA
    assert lock.read_bytes() == original
    assert (lock.stat().st_dev, lock.stat().st_ino) == (lock_before.st_dev, lock_before.st_ino)


@pytest.mark.parametrize('kind', ['symlink', 'reparse'])
def test_orphan_link_is_not_followed_or_removed(registry, monkeypatch, kind):
    retention, workspace, path = registry
    target = path.parent / 'foreign.txt'
    target.write_text('keep', encoding='utf8')
    age(target)
    link = temporary(path, 'f' * 32)
    native_symlink = False
    if kind == 'symlink':
        try:
            link.symlink_to(target)
            native_symlink = True
        except OSError:
            pass
    if native_symlink:
        timestamp = time.time() - 7200
        try:
            os.utime(link, (timestamp, timestamp), follow_symlinks=False)
        except NotImplementedError:
            actual_stat = retention._stat

            def aged_link_stat(candidate):
                info = actual_stat(candidate)
                if Path(candidate) == link:
                    return SimpleNamespace(
                        st_mode=info.st_mode,
                        st_file_attributes=getattr(info, 'st_file_attributes', 0),
                        st_mtime=timestamp,
                        st_nlink=info.st_nlink,
                    )
                return info

            monkeypatch.setattr(retention, '_stat', aged_link_stat)
    else:
        # Exercise lstat's metadata guards even on Windows hosts without
        # native symlink/reparse creation privileges.
        link.write_text('keep link', encoding='utf8')
        age(link)
        actual_stat = retention._stat

        def linked_stat(candidate):
            info = actual_stat(candidate)
            if Path(candidate) == link:
                return SimpleNamespace(st_mode=stat.S_IFLNK if kind == 'symlink' else info.st_mode,
                                       st_file_attributes=0x400 if kind == 'reparse' else 0,
                                       st_mtime=info.st_mtime, st_nlink=info.st_nlink)
            return info

        monkeypatch.setattr(retention, '_stat', linked_stat)
    assert retention.maintain(workspace)['status'] == 'completed'
    assert os.path.lexists(link)
    assert target.read_text(encoding='utf8') == 'keep'
    if not native_symlink:
        assert link.read_text(encoding='utf8') == 'keep link'


def test_orphan_cleanup_is_bounded_per_cycle(registry, monkeypatch):
    retention, workspace, path = registry
    monkeypatch.setattr(retention, '_ORPHAN_CLEANUP_LIMIT', 2)
    orphans = [temporary(path, f'{index:032x}') for index in range(3)]
    for orphan in orphans:
        orphan.write_text('incomplete', encoding='utf8')
        age(orphan)
    report = retention.maintain(workspace)
    assert report['status'] == 'partial' and report['budget_exhausted'] is True
    assert sum(orphan.exists() for orphan in orphans) == 1
    assert retention.maintain(workspace)['status'] == 'completed'
    assert not any(orphan.exists() for orphan in orphans)


@pytest.mark.parametrize('failure', ['serialize', 'replace'])
def test_sharing_violation_preserves_original_write_error(registry, monkeypatch, caplog, failure):
    retention, workspace, path = registry
    retention._write(path, {'original': True})
    original = path.read_bytes()
    marker = PermissionError('original replace error')
    actual_unlink = Path.unlink
    actual_replace = os.replace

    def sharing_violation(self, *args, **kwargs):
        if self.name.startswith(path.name + '.') and self.suffix == '.tmp':
            raise PermissionError('sharing violation')
        return actual_unlink(self, *args, **kwargs)

    def replace(source, target):
        if Path(target).name == path.name:
            raise marker
        return actual_replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', sharing_violation)
        if failure == 'replace':
            patch.setattr(retention.os, 'replace', replace)
            with pytest.raises(PermissionError) as caught:
                retention._write(path, {'new': True})
            assert caught.value is marker
        else:
            with pytest.raises(TypeError, match='not JSON serializable'):
                retention._write(path, {'partial': object()})
        assert 'sharing violation' in caplog.text

    assert path.read_bytes() == original
    orphan, = path.parent.glob('*.tmp')
    age(orphan)
    path.unlink()
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', sharing_violation)
        report = retention.maintain(workspace)
        assert report['status'] == 'partial' and report['errors'] == 1
        assert orphan.exists()
    assert retention.maintain(workspace)['status'] == 'completed'
    assert not orphan.exists()
    assert json.loads(path.read_text(encoding='utf8'))['schema_version'] == retention.SCHEMA
