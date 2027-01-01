"""Read-only panel history helpers and legacy archive inspection (never executable)."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
import json
from pathlib import Path

from core.career_execution_guard import UNSUPPORTED_MESSAGE


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


_history = ContextVar('panel_history', default=None)


@contextmanager
def panel_history_read():
    """Share read-only lists within one synchronous panel refresh, never between requests."""
    token = _history.set({})
    try:
        yield
    finally:
        _history.reset(token)


def panel_record_list(load):
    @wraps(load)
    def read(root, endpoint):
        history = _history.get()
        if history is None:
            return load(root, endpoint)
        key = (load, Path(root), endpoint)
        if key not in history:
            history[key] = load(root, endpoint)
        return history[key]
    return read


def read_legacy_archive(value, *, root, endpoint=None):
    """Read an archived historical batch directory strictly read-only."""
    path = Path(value).resolve(strict=True)
    runs = Path(root).resolve() / 'runs'
    if path == runs or not path.is_relative_to(runs):
        raise ValueError('请选择本程序运行记录目录内的历史记录。')
    data = read_json(path / 'cut_farming.json')
    if data.get('schema_version') != 'uma.cut_farming_session.v1':
        raise ValueError('历史记录无法读取。')
    config = data.get('config') or {}
    port = config.get('device_port')
    if endpoint and type(port) is int and endpoint != f'127.0.0.1:{port}':
        raise ValueError('所选历史记录与当前设备不一致。')
    return path, data, config


def legacy_archive_snapshot(path, data, config):
    """Return a read-only summary for an unsupported historical record."""
    attempts = data.get('attempts') or []
    current = attempts[-1] if attempts else {}
    return {
        'status': data.get('status'),
        'attempts': len(attempts),
        'max_attempts': config.get('max_attempts'),
        'max_tp_items': config.get('max_tp_items'),
        'max_carrots': config.get('max_carrots'),
        'current_attempt_root': current.get('run_root'),
        'can_resume': False,
        'resume_reason': UNSUPPORTED_MESSAGE,
        'stop': data.get('stop'),
        'stop_reason': (data.get('stop') or {}).get('reason'),
        'read_only_archive': True,
    }


@panel_record_list
def legacy_archive_records(root, endpoint):
    """List existing historical archives for read-only review export only."""
    runs = Path(root) / 'runs'
    paths = set(runs.glob('cut_*/cut_farming.json'))
    paths.update(runs.glob('cut_*/batch/cut_farming.json'))
    paths.update(runs.glob('cut_farming/*/cut_farming.json'))
    records = []
    for file in paths:
        try:
            path, data, config = read_legacy_archive(file.parent, root=root, endpoint=endpoint)
        except (OSError, ValueError, TypeError):
            continue
        snapshot = legacy_archive_snapshot(path, data, config)
        label = path.parent.name if path.name == 'batch' else path.name
        records.append({
            'path': str(path),
            'mode': 'legacy_archive',
            'label': f"{label} · {len(data.get('attempts', []))} 局 · 仅只读查看",
            'settings': deepcopy(config),
            'modified': file.stat().st_mtime,
            'can_resume': False,
            'resume_reason': UNSUPPORTED_MESSAGE,
            'legacy_archive': snapshot,
        })
    return sorted(records, key=lambda row: row['modified'], reverse=True)
