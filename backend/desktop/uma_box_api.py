"""Desktop panel adapter for read-only owned Uma scan and toolbox box sync."""
from __future__ import annotations

import json
import sys

SCAN_ACTIONS = frozenset({'uma_box_scan_start', 'uma_box_scan_status', 'uma_box_scan_stop'})
ALL_ACTIONS = SCAN_ACTIONS | {'uma_box_sync'}
SCAN_ALLOWED = frozenset({'action', 'request_id', 'mode', 'endpoint', 'adb_path', 'scan_id', 'limit', 'owner_pid', 'toolbox_storage_root', 'account_id'})
SYNC_ALLOWED = frozenset({'action', 'request_id', 'mode', 'umas', 'toolbox_storage_root', 'account_id'})


def supports(action: str) -> bool:
    return action in ALL_ACTIONS


def _success(payload: dict) -> dict:
    return {'ok': True, 'results': [payload]}


def _error(code: str, message: str) -> dict:
    return {
        'ok': False,
        'code': code,
        'message': message,
        'error': message,
        'results': [{'code': code, 'message': message, 'error': {'code': code, 'message': message}}],
    }


def dispatch(request: dict, *, root=None) -> dict:
    """Return the shared panel result envelope."""
    if not isinstance(request, dict) or not isinstance(request.get('action'), str):
        return _error('uma_box_invalid_request', '优俊少女扫描请求格式不正确。')
    action = request['action']
    if action not in ALL_ACTIONS:
        return _error('uma_box_action_unknown', '不支持这项优俊少女操作。')

    if action in SCAN_ACTIONS:
        if set(request) - SCAN_ALLOWED:
            return _error('uma_box_invalid_request', '优俊少女扫描仅接受设备与数量参数。')
        from desktop.uma_box_jobs import scan_status, start_scan, stop_scan
        try:
            if action == 'uma_box_scan_start':
                value = start_scan(request, root=root)
            elif action == 'uma_box_scan_stop':
                value = stop_scan(request, root=root)
            else:
                value = scan_status(root=root)
            return _success({'scan_status': value})
        except ValueError as error:
            return _error('uma_box_scan_unavailable', str(error))
        except OSError:
            return _error('uma_box_scan_unavailable', '无法保存优俊少女扫描任务，请检查本机目录是否可写。')

    if set(request) - SYNC_ALLOWED:
        return _error('uma_box_invalid_request', '优俊少女同步仅接受列表和存储根目录参数。')
    umas = request.get('umas')
    if not isinstance(umas, list):
        return _error('uma_box_invalid_request', 'umas 应为数组。')
    from desktop.uma_box_jobs import sync_scanned_umas_to_toolbox
    sync_res = sync_scanned_umas_to_toolbox(
        umas,
        toolbox_storage_root=request.get('toolbox_storage_root'),
        account_id=request.get('account_id'),
    )
    if not sync_res.get('ok'):
        return _error(sync_res.get('error') or 'uma_box_sync_failed', sync_res.get('message') or '同步优俊少女盒失败。')
    return _success(sync_res)


def main() -> int:
    raw = sys.stdin.read(32 * 1024 * 1024 + 1)
    try:
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError()
        value = dispatch(json.loads(raw))
    except (ValueError, TypeError):
        value = _error('uma_box_invalid_request', '优俊少女请求格式不正确或内容过大。')
    print(json.dumps(value, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
