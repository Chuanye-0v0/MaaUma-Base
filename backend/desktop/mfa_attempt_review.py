"""Inspect and retire a public daily-task marker without connecting to the game."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import time

from desktop.mfa_retry_lock import retry_cleanup_guard
from desktop.receipts import TASK_NAMES
from desktop.umaa_public_context import TASKS, lock_root, normalize_endpoint

RESUME_HINT = '请确认游戏仍是原账号和原场次，单独启动相同设置的大赛可尝试收尾。'
MONTHLY_RESUME_HINT = '请确认仍是原账号，按原赛道和 RP 上限单独启动月度对抗赛常规赛，可继续原任务。'
MANUAL_HINT = '如已手动完成或确认放弃，请先核对游戏结果和消耗，再解除占用。'


def same_endpoint(left, right):
    try:
        return normalize_endpoint(left) == normalize_endpoint(right)
    except ValueError:
        return False


def _optional(path):
    try:
        if path.resolve() != path:
            return None
        value = json.loads(path.read_bytes().decode('utf-8-sig'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, RuntimeError):
        return None


def _load(root):
    root = Path(root).resolve()
    active = root / 'active.json'
    if not active.exists():
        return None
    if active.resolve() != active:
        raise ValueError('invalid_marker')
    stat = active.stat()
    raw = active.read_bytes()
    marker = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(marker, dict) or marker.get('task') not in TASKS:
        raise ValueError('invalid_task')
    task = marker['task']
    endpoint = normalize_endpoint(marker.get('endpoint'))
    # Do not follow a relocated or linked run path. Only the outer marker
    # can be retired when the original output is no longer present.
    output = Path(marker.get('output') or '')
    if (not output.is_absolute() or output.parent.parent != root or output.name != task
            or output.resolve() != output or not output.is_dir()):
        output = None
    result = _optional(output / 'adapter_result.json') if output else None
    reason = (result or {}).get('reason')
    if not isinstance(reason, str) or not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,128}', reason):
        reason = '结果未记录' if result is None else '详见任务记录'
    pending = (result or {}).get('pending')
    if type(pending) is not bool:
        pending = None
    book = _optional(output / 'active.json') if task == 'champions_race' and output else None
    resumable = bool(book and book.get('started') is True and book.get('kind') == task
                     and book.get('endpoint') == endpoint and book.get('state') == 'pending'
                     and isinstance(book.get('active_round'), dict)
                     and pending is not False and not (result or {}).get('account_conflict')
                     and reason != 'account_connection_conflict')
    watched = ['adapter_result.json', 'active.json', 'context.json']
    if task == 'monthly_match':
        from desktop.mfa_monthly_match import STATE_FILE, resumable as monthly_resumable
        watched.append(STATE_FILE)
        resumable = monthly_resumable(output, marker, result or {})
    token = hashlib.sha256(raw)
    token.update(str(stat.st_mtime_ns).encode())
    # An open review dialog never authorizes clearing a retried attempt.
    if output:
        for key in watched:
            try:
                info = (output / key).stat()
                token.update(f'{key} {info.st_size} {info.st_mtime_ns}'.encode())
            except FileNotFoundError:
                pass
    view = dict(task=task, task_label=TASK_NAMES.get(task,task), endpoint=endpoint,
                started_at=datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S'),
                reason=reason, pending=pending, token=token.hexdigest(), can_resume=resumable)
    return view, output, marker


def blocked(root):
    result = dict(ok=False, game_task_complete=False, device_actions=0,
                  reason='mfa_active_attempt_requires_review')
    try:
        loaded = _load(root)
        if loaded:
            view = loaded[0]
            result['occupancy'] = {k:v for k,v in view.items() if k != 'token'}
    except (OSError, ValueError, TypeError, RuntimeError):
        pass
    return result


def champions_source(root, options, endpoint, validate):
    try:
        loaded = _load(root)
        if not loaded:
            return None
        view, output, marker = loaded
        if (view['can_resume'] and same_endpoint(view['endpoint'], endpoint)
                and validate('champions_race', marker.get('options')) == options):
            return output
    except (OSError, ValueError, TypeError, RuntimeError):
        pass
    return None


def _status(status, hint, view=None):
    result = dict(view or {})
    if status != 'active':
        result.pop('token', None)
        result['can_resume'] = False
    return dict(result, ok=True, status=status, can_archive=status=='active', hint=hint)


def review(app, request):
    """Acknowledge only the inspected attempt, under its original device lease."""
    from core.device_occupancy import DeviceBusy, review_guard
    if os.environ.get('MAAUMA_SESSION_CATALOG'):
        return _status('unavailable', '此入口仅适用于公版日活。')
    app = Path(app).resolve()
    root = app / 'backend' / 'runs' / 'public-tasks'
    archive = request.get('action') == 'archive_public_attempt'
    try:
        if root.resolve() != root:
            raise ValueError('invalid_root')
        loaded = _load(root)
        if not loaded:
            return _status('idle', '当前没有待处理的日活占用。')
        view = loaded[0]
        if archive and (request.get('confirmed') is not True or request.get('token') != view['token']):
            return _status('changed', '请重新查看占用并确认已处理原任务。')
        with review_guard(lock_root(), view['endpoint'], acquire=archive):
            if not archive:
                resume_hint = MONTHLY_RESUME_HINT if view['task'] == 'monthly_match' else RESUME_HINT
                hint = (resume_hint if view['can_resume'] else '') + MANUAL_HINT
                return _status('active', hint, view)
            with retry_cleanup_guard(root) as acquired:
                if not acquired:
                    return _status('busy', '另一操作正在处理占用，请稍后再查看。')
                latest = _load(root)
                if not latest or latest[0]['token'] != view['token']:
                    return _status('changed', '占用记录已变化，请重新查看。')
                # Archive the marker only. Keep all game receipts and recovery data.
                history = root / 'reviewed'
                if history.resolve() != history:
                    raise ValueError('invalid_history')
                history.mkdir(exist_ok=True)
                (root/'active.json').rename(history / f"{time.time_ns()}-{view['task']}.json")
                return _status('archived', '已归档旧占用，未操作游戏。请确认当前画面后再启动任务。')
    except DeviceBusy:
        return _status('busy', '原设备仍有任务运行，请先等待任务结束。', view)
    except (OSError, ValueError, TypeError, RuntimeError):
        return _status('unreadable', '无法核实原占用或设备状态，已保留原记录。请导出日志。')
