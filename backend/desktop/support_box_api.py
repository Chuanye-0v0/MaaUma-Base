"""Desktop panel adapter for read-only support-card scan and toolbox box sync."""
from __future__ import annotations

import json
import sys

SCAN_ACTIONS = frozenset({'support_box_scan_start', 'support_box_scan_status', 'support_box_scan_stop'})
ALL_ACTIONS = SCAN_ACTIONS | {'support_box_sync'}
SCAN_ALLOWED = frozenset({'action', 'request_id', 'mode', 'endpoint', 'adb_path', 'scan_id', 'limit', 'owner_pid', 'toolbox_storage_root'})
SYNC_ALLOWED = frozenset({'action', 'request_id', 'mode', 'cards', 'toolbox_storage_root'})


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
        return _error('support_box_invalid_request', '支援卡扫描请求格式不正确。')
    action = request['action']
    if action not in ALL_ACTIONS:
        return _error('support_box_action_unknown', '不支持这项支援卡操作。')

    if action in SCAN_ACTIONS:
        if set(request) - SCAN_ALLOWED:
            return _error('support_box_invalid_request', '支援卡扫描仅接受设备与数量参数。')
        from desktop.support_box_jobs import scan_status, start_scan, stop_scan
        try:
            if action == 'support_box_scan_start':
                value = start_scan(request, root=root)
            elif action == 'support_box_scan_stop':
                value = stop_scan(request, root=root)
            else:
                value = scan_status(root=root)
            return _success({'scan_status': value})
        except ValueError as error:
            return _error('support_box_scan_unavailable', str(error))
        except OSError:
            return _error('support_box_scan_unavailable', '无法保存支援卡扫描任务，请检查本机目录是否可写。')

    if set(request) - SYNC_ALLOWED:
        return _error('support_box_invalid_request', '支援卡同步仅接受卡片列表和存储根目录参数。')
    cards = request.get('cards')
    if not isinstance(cards, list):
        return _error('support_box_invalid_request', 'cards 应为数组。')
    from desktop.support_box_jobs import sync_scanned_cards_to_toolbox
    sync_res = sync_scanned_cards_to_toolbox(cards, toolbox_storage_root=request.get('toolbox_storage_root'))
    if not sync_res.get('ok'):
        return _error(sync_res.get('error') or 'support_box_sync_failed', sync_res.get('message') or '同步支援卡盒失败。')
    return _success(sync_res)


def main() -> int:
    raw = sys.stdin.read(32 * 1024 * 1024 + 1)
    try:
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError()
        value = dispatch(json.loads(raw))
    except (ValueError, TypeError):
        value = _error('support_box_invalid_request', '支援卡请求格式不正确或内容过大。')
    print(json.dumps(value, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
