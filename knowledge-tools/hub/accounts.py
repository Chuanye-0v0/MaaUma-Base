"""Unified multi-account registry and full account bundle export/import."""
from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from threading import RLock

ACCOUNTS_SCHEMA = 'uma.accounts.v1'
ACCOUNT_BUNDLE_SCHEMA = 'uma.account_bundle.v1'
PARENT_LIBRARY_SCHEMA = 'uma.parent_library.v1'
DEFAULT_ACCOUNT_ID = 'default'
DEFAULT_ACCOUNT_LABEL = '默认账号'

# Registry and both account-indexed boxes share one reentrant critical section.
# This also covers legacy box -> registry updates without reversing lock order.
ACCOUNTS_LOCK = RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _resolve_storage_root(storage_root=None) -> Path:
    from hub.integration import storage_path
    return storage_path(storage_root)


def _accounts_file(storage_root=None) -> Path:
    return _resolve_storage_root(storage_root) / 'accounts.json'


def _default_parent_library_root() -> Path:
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local' / 'share')
    return base / 'MaaUma' / 'parent-library'


def _resolve_parent_library_root(parent_library_root=None) -> Path:
    if parent_library_root is not None:
        return Path(parent_library_root)
    return _default_parent_library_root()


def _parent_library_file(account_id: str, parent_library_root=None) -> Path:
    root = _resolve_parent_library_root(parent_library_root)
    if account_id == DEFAULT_ACCOUNT_ID:
        return root / 'library.json'
    return root / 'accounts' / account_id / 'library.json'


def _parent_alias(account_id, accounts, parent_library_root=None):
    """A Windows account folder cannot safely distinguish two case variants."""
    def collides(other):
        return other != account_id and other.casefold() == account_id.casefold()
    if any(collides(other) for other in accounts):
        return True
    directory = _resolve_parent_library_root(parent_library_root) / 'accounts'
    return directory.is_dir() and any(collides(child.name) for child in directory.iterdir() if child.is_dir())


def _atomic_write_json(path: Path, payload: dict, prefix: str = '.tmp_') -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _sanitize_account_id(raw_id) -> str:
    text = str(raw_id or '').strip()
    if not text:
        return ''
    if text == DEFAULT_ACCOUNT_ID:
        return DEFAULT_ACCOUNT_ID
    return re.sub(r'[^a-zA-Z0-9_-]+', '_', text).strip('_')


def _generate_account_id(label: str, existing_ids: set[str]) -> str:
    slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', label).strip('_')
    base = slug or 'acc'
    candidate = base
    idx = 2
    folded = {aid.casefold() for aid in existing_ids}
    while candidate.casefold() in folded:
        candidate = f'{base}_{idx}'
        idx += 1
    return candidate


def _default_registry() -> dict:
    return {
        'schema_version': ACCOUNTS_SCHEMA,
        'active_account': DEFAULT_ACCOUNT_ID,
        'accounts': {
            DEFAULT_ACCOUNT_ID: {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL},
        },
    }


def _read_json_safe(path: Path):
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text('utf-8-sig'))
        return raw if isinstance(raw, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _seed_from_support_box(storage_root=None) -> dict | None:
    box_path = _resolve_storage_root(storage_root) / 'support_card_box.json'
    raw = _read_json_safe(box_path)
    if not raw:
        return None
    accounts = {}
    if isinstance(raw.get('accounts'), dict):
        for raw_id, acc_val in raw['accounts'].items():
            if not isinstance(acc_val, dict):
                continue
            aid = str(raw_id).strip() or DEFAULT_ACCOUNT_ID
            default_lbl = DEFAULT_ACCOUNT_LABEL if aid == DEFAULT_ACCOUNT_ID else aid
            label = str(acc_val.get('label') or default_lbl).strip() or default_lbl
            accounts[aid] = {'id': aid, 'label': label}
    if not accounts:
        accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL}
    if DEFAULT_ACCOUNT_ID not in accounts:
        accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL}
    active = str(raw.get('active_account') or '').strip()
    if active not in accounts:
        active = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
    return {
        'schema_version': ACCOUNTS_SCHEMA,
        'active_account': active,
        'accounts': accounts,
    }


def _read_registry(storage_root=None, *, persist_seed=True) -> dict:
    path = _accounts_file(storage_root)
    with ACCOUNTS_LOCK:
        if not path.exists():
            seeded = _seed_from_support_box(storage_root)
            if seeded is not None:
                if persist_seed:
                    _atomic_write_json(path, seeded, prefix='.accounts_')
                return seeded
            return _default_registry()
        try:
            raw = json.loads(path.read_text('utf-8-sig'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            return {
                'ok': False,
                'error': 'accounts_corrupt',
                'message': f'账号注册表文件已损坏或无法读取，未覆盖原文件：{error}',
            }
        if not isinstance(raw, dict) or not isinstance(raw.get('accounts'), dict):
            return {
                'ok': False,
                'error': 'accounts_corrupt',
                'message': '账号注册表文件格式无效，未覆盖原文件。',
            }
        accounts = {}
        for raw_id, acc_val in raw['accounts'].items():
            if not isinstance(acc_val, dict):
                continue
            aid = str(raw_id).strip()
            if not aid:
                continue
            default_lbl = DEFAULT_ACCOUNT_LABEL if aid == DEFAULT_ACCOUNT_ID else aid
            label = str(acc_val.get('label') or default_lbl).strip() or default_lbl
            accounts[aid] = {'id': aid, 'label': label}
        if not accounts:
            accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL}
        active = str(raw.get('active_account') or '').strip()
        if active not in accounts:
            active = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
        return {
            'schema_version': ACCOUNTS_SCHEMA,
            'active_account': active,
            'accounts': accounts,
        }


def _write_registry(data: dict, storage_root=None) -> dict:
    accounts = {}
    for raw_id, acc_val in (data.get('accounts') or {}).items():
        aid = str(raw_id).strip()
        if not aid or not isinstance(acc_val, dict):
            continue
        default_lbl = DEFAULT_ACCOUNT_LABEL if aid == DEFAULT_ACCOUNT_ID else aid
        label = str(acc_val.get('label') or default_lbl).strip() or default_lbl
        accounts[aid] = {'id': aid, 'label': label}
    if not accounts:
        accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL}
    active = str(data.get('active_account') or '').strip()
    if active not in accounts:
        active = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
    payload = {
        'schema_version': ACCOUNTS_SCHEMA,
        'active_account': active,
        'accounts': accounts,
    }
    with ACCOUNTS_LOCK:
        _atomic_write_json(_accounts_file(storage_root), payload, prefix='.accounts_')
    return payload


def sync_registry_from_external(accounts_map: dict, active_account: str, storage_root=None) -> None:
    """Called by knowledge.py / uma_box.py when account state changes there."""
    with ACCOUNTS_LOCK:
        accounts = {}
        for aid, acc_val in accounts_map.items():
            key = str(aid).strip()
            if not key or not isinstance(acc_val, dict):
                continue
            default_lbl = DEFAULT_ACCOUNT_LABEL if key == DEFAULT_ACCOUNT_ID else key
            label = str(acc_val.get('label') or default_lbl).strip() or default_lbl
            accounts[key] = {'id': key, 'label': label}
        if DEFAULT_ACCOUNT_ID not in accounts:
            accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL}
        active = active_account if active_account in accounts else DEFAULT_ACCOUNT_ID
        _write_registry(
            {'schema_version': ACCOUNTS_SCHEMA, 'active_account': active, 'accounts': accounts},
            storage_root=storage_root,
        )


def _sync_support_and_uma_boxes(registry: dict, storage_root=None, deleted_id: str | None = None) -> None:
    with ACCOUNTS_LOCK:
        # A newer switch can finish while an earlier request is about to sync.
        # Never republish the old active account over the newer registry.
        if registry != _read_registry(storage_root, persist_seed=False):
            return
        _sync_boxes_locked(registry, storage_root, deleted_id)


def _sync_boxes_locked(registry, storage_root, deleted_id):
    """Propagate active_account, account labels, and deletions to support_card_box.json and uma_box.json."""
    from hub import knowledge, uma_box

    reg_accounts = registry['accounts']
    active = registry['active_account']

    # Sync support_card_box.json
    with knowledge.SUPPORT_BOX_LOCK:
        res = knowledge._read_support_box(storage_root)
        if res.get('ok'):
            data = res['data']
            box_accounts = data['accounts']
            if deleted_id and deleted_id in box_accounts:
                del box_accounts[deleted_id]
            for aid, meta in reg_accounts.items():
                if aid in box_accounts:
                    box_accounts[aid]['label'] = meta['label']
                else:
                    box_accounts[aid] = {'id': aid, 'label': meta['label'], 'cards': {}}
            data['active_account'] = active
            if res.get('exists') or len(reg_accounts) > 1 or active != DEFAULT_ACCOUNT_ID or deleted_id:
                knowledge._write_support_box(data, storage_root)

    # Sync uma_box.json
    with uma_box.UMA_BOX_LOCK:
        res = uma_box._read_uma_box(storage_root)
        if res.get('ok'):
            data = res['data']
            u_accounts = data['accounts']
            if deleted_id and deleted_id in u_accounts:
                del u_accounts[deleted_id]
            for aid, meta in reg_accounts.items():
                if aid in u_accounts:
                    u_accounts[aid]['label'] = meta['label']
                else:
                    u_accounts[aid] = {'id': aid, 'label': meta['label'], 'umas': {}}
            data['active_account'] = active
            if res.get('exists') or len(reg_accounts) > 1 or active != DEFAULT_ACCOUNT_ID or deleted_id:
                uma_box._write_uma_box(data, storage_root)


def _count_support_cards(storage_root=None) -> dict[str, int]:
    from hub import knowledge
    res = knowledge._read_support_box(storage_root)
    if not res.get('ok'):
        return {}
    return {aid: len(acc.get('cards') or {}) for aid, acc in res['data']['accounts'].items()}


def _count_umas(storage_root=None) -> dict[str, int]:
    from hub import uma_box
    res = uma_box._read_uma_box(storage_root)
    if not res.get('ok'):
        return {}
    return {aid: len(acc.get('umas') or {}) for aid, acc in res['data']['accounts'].items()}


def _read_parent_library(account_id: str, label: str, parent_library_root=None) -> tuple[dict, int]:
    path = _parent_library_file(account_id, parent_library_root)
    raw = _read_json_safe(path)
    if raw is None:
        empty = {
            'schema_version': PARENT_LIBRARY_SCHEMA,
            'library_id': account_id,
            'name': label,
            'revision': 0,
            'entries': [],
        }
        return empty, 0
    entries = raw.get('entries')
    count = len(entries) if isinstance(entries, list) else 0
    return raw, count


def _build_accounts_list(registry: dict, storage_root=None, parent_library_root=None) -> list[dict]:
    support_counts = _count_support_cards(storage_root)
    uma_counts = _count_umas(storage_root)
    items = []
    for aid, acc in registry['accounts'].items():
        parent, parent_count = _read_parent_library(aid, acc['label'], parent_library_root)
        items.append({
            'id': aid,
            'label': acc['label'],
            'support_count': support_counts.get(aid, 0),
            'uma_count': uma_counts.get(aid, 0),
            'parent_count': parent_count,
            'parent_revision': parent.get('revision', 0),
        })
    return items


def dispatch(request, *, storage_root=None):
    if not isinstance(request, dict):
        return {'ok': False, 'error': 'request_must_be_object', 'message': '请求应为 JSON 对象。'}
    action = request.get('action', 'accounts.list')
    parent_library_root = request.get('parent_library_root')

    if action == 'accounts.list':
        reg = _read_registry(storage_root)
        if reg.get('ok') is False:
            return reg
        return {
            'ok': True,
            'active_account': reg['active_account'],
            'accounts': _build_accounts_list(reg, storage_root, parent_library_root),
        }

    if action == 'accounts.switch':
        aid = str(request.get('account_id') or '').strip()
        if not aid:
            return {'ok': False, 'error': 'invalid_account_id', 'message': '请提供要切换的账号 ID。'}
        with ACCOUNTS_LOCK:
            reg = _read_registry(storage_root)
            if reg.get('ok') is False:
                return reg
            if aid not in reg['accounts']:
                return {'ok': False, 'error': 'account_not_found', 'message': f'未找到账号：{aid}'}
            reg['active_account'] = aid
            reg = _write_registry(reg, storage_root)
        _sync_support_and_uma_boxes(reg, storage_root)
        return {
            'ok': True,
            'active_account': reg['active_account'],
            'accounts': _build_accounts_list(reg, storage_root, parent_library_root),
        }

    if action == 'accounts.create':
        label = str(request.get('label') or request.get('name') or '').strip()
        raw_aid = request.get('account_id')
        with ACCOUNTS_LOCK:
            reg = _read_registry(storage_root)
            if reg.get('ok') is False:
                return reg
            accounts = reg['accounts']
            if raw_aid is not None and str(raw_aid).strip():
                aid = _sanitize_account_id(raw_aid)
                if not aid:
                    return {'ok': False, 'error': 'invalid_account_id', 'message': '账号 ID 仅支持字母、数字、下划线或连字符。'}
                if aid in accounts:
                    return {'ok': False, 'error': 'account_already_exists', 'message': f'账号已存在：{aid}'}
                if not label:
                    label = aid
            else:
                if not label:
                    return {'ok': False, 'error': 'invalid_account_label', 'message': '请提供账号名称或账号 ID。'}
                aid = _generate_account_id(label, set(accounts.keys()))
            if _parent_alias(aid, accounts, parent_library_root):
                return {'ok': False, 'error': 'account_already_exists', 'message': '账号 ID 与现有种马库大小写冲突，请换一个 ID。'}
            account_obj = {'id': aid, 'label': label}
            accounts[aid] = account_obj
            if request.get('activate', True) is not False:
                reg['active_account'] = aid
            reg = _write_registry(reg, storage_root)
        _sync_support_and_uma_boxes(reg, storage_root)
        return {
            'ok': True,
            'active_account': reg['active_account'],
            'account': account_obj,
            'accounts': _build_accounts_list(reg, storage_root, parent_library_root),
        }

    if action == 'accounts.rename':
        aid = str(request.get('account_id') or '').strip()
        label = str(request.get('label') or request.get('name') or '').strip()
        if not aid:
            return {'ok': False, 'error': 'invalid_account_id', 'message': '请提供账号 ID。'}
        if not label:
            return {'ok': False, 'error': 'invalid_account_label', 'message': '请提供新的账号名称。'}
        with ACCOUNTS_LOCK:
            reg = _read_registry(storage_root)
            if reg.get('ok') is False:
                return reg
            if aid not in reg['accounts']:
                return {'ok': False, 'error': 'account_not_found', 'message': f'未找到账号：{aid}'}
            reg['accounts'][aid]['label'] = label
            reg = _write_registry(reg, storage_root)
        _sync_support_and_uma_boxes(reg, storage_root)
        return {
            'ok': True,
            'active_account': reg['active_account'],
            'account': deepcopy(reg['accounts'][aid]),
            'accounts': _build_accounts_list(reg, storage_root, parent_library_root),
        }

    if action == 'accounts.delete':
        aid = str(request.get('account_id') or '').strip()
        if not aid:
            return {'ok': False, 'error': 'invalid_account_id', 'message': '请提供要删除的账号 ID。'}
        if aid == DEFAULT_ACCOUNT_ID:
            return {'ok': False, 'error': 'cannot_delete_default_account', 'message': '默认账号不可删除。'}
        with ACCOUNTS_LOCK:
            reg = _read_registry(storage_root)
            if reg.get('ok') is False:
                return reg
            accounts = reg['accounts']
            if aid not in accounts:
                return {'ok': False, 'error': 'account_not_found', 'message': f'未找到账号：{aid}'}
            if len(accounts) <= 1:
                return {'ok': False, 'error': 'cannot_delete_last_account', 'message': '至少保留一个账号。'}
            del accounts[aid]
            if reg['active_account'] == aid:
                reg['active_account'] = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
            reg = _write_registry(reg, storage_root)
            _sync_support_and_uma_boxes(reg, storage_root, deleted_id=aid)
        return {
            'ok': True,
            'active_account': reg['active_account'],
            'deleted_account_id': aid,
            'accounts': _build_accounts_list(reg, storage_root, parent_library_root),
        }

    if action == 'accounts.bundle.export':
        reg = _read_registry(storage_root)
        if reg.get('ok') is False:
            return reg
        aid = str(request.get('account_id') or '').strip() or reg['active_account']
        if aid not in reg['accounts']:
            return {'ok': False, 'error': 'account_not_found', 'message': f'未找到账号：{aid}'}
        acc = reg['accounts'][aid]

        from hub import knowledge, uma_box
        support_res = knowledge._read_support_box(storage_root)
        if not support_res.get('ok'):
            return support_res
        support_cards = deepcopy((support_res['data']['accounts'].get(aid) or {}).get('cards') or {})

        uma_res = uma_box._read_uma_box(storage_root)
        if not uma_res.get('ok'):
            return uma_res
        umas = deepcopy((uma_res['data']['accounts'].get(aid) or {}).get('umas') or {})

        parent_library, _ = _read_parent_library(aid, acc['label'], parent_library_root)
        return {
            'ok': True,
            'bundle': {
                'schema_version': ACCOUNT_BUNDLE_SCHEMA,
                'exported_at': _now_iso(),
                'account': {'id': aid, 'label': acc['label']},
                'support_box': {'cards': support_cards},
                'uma_box': {'umas': umas},
                'parent_library': deepcopy(parent_library),
            },
        }

    if action == 'accounts.bundle.import':
        bundle = request.get('bundle')
        if not isinstance(bundle, dict):
            return {'ok': False, 'error': 'invalid_bundle', 'message': '导入数据必须是 JSON 对象。'}
        if bundle.get('schema_version') != ACCOUNT_BUNDLE_SCHEMA:
            return {
                'ok': False,
                'error': 'invalid_bundle_schema',
                'message': f'不支持的账号包格式：{bundle.get("schema_version")}',
            }

        bundle_acc = bundle.get('account') if isinstance(bundle.get('account'), dict) else {}
        req_target = request.get('target_account_id')
        raw_target = req_target if req_target is not None and str(req_target).strip() else bundle_acc.get('id')
        create_if_missing = request.get('create_if_missing', True) is not False

        # Check every input before mutating the registry or either box.
        raw_support = bundle.get('support_box')
        raw_cards = raw_support.get('cards') if isinstance(raw_support, dict) else {}
        if raw_cards is None:
            raw_cards = {}
        if not isinstance(raw_cards, dict):
            return {'ok': False, 'error': 'invalid_bundle_support_box', 'message': 'bundle.support_box.cards 必须为对象。'}
        raw_uma_box = bundle.get('uma_box')
        raw_umas = raw_uma_box.get('umas') if isinstance(raw_uma_box, dict) else {}
        if raw_umas is None:
            raw_umas = {}
        if not isinstance(raw_umas, dict):
            return {'ok': False, 'error': 'invalid_bundle_uma_box', 'message': 'bundle.uma_box.umas 必须为对象。'}
        raw_parent = bundle.get('parent_library')
        if raw_parent is not None and not isinstance(raw_parent, dict):
            return {'ok': False, 'error': 'invalid_bundle_parent_library', 'message': 'bundle.parent_library 必须为对象。'}

        # Share the panel's exact library.lock protocol. The lock outlives
        # registration and both box updates, through the final atomic replace.
        with ACCOUNTS_LOCK, ExitStack() as guard:
            with ACCOUNTS_LOCK:
                reg = _read_registry(storage_root, persist_seed=False)
                if reg.get('ok') is False:
                    return reg
                expected_active = request.get('expected_active_account_id')
                if ((expected_active is not None and expected_active != reg['active_account']) or
                        (not raw_target and expected_active is None and len(reg['accounts']) > 1)):
                    return {'ok': False, 'error': 'parent_library_account_conflict',
                            'message': '导入目标未绑定或当前账号已切换，请重新选择文件。'}
                target_aid = _sanitize_account_id(raw_target) if raw_target else reg['active_account']
                if not target_aid:
                    return {'ok': False, 'error': 'invalid_account_id', 'message': '目标账号 ID 无效。'}
                if _parent_alias(target_aid, reg['accounts'], parent_library_root):
                    return {'ok': False, 'error': 'parent_library_account_conflict',
                            'message': '目标账号与现有种马库大小写冲突。'}
                if target_aid not in reg['accounts'] and not create_if_missing:
                    return {'ok': False, 'error': 'account_not_found', 'message': f'未找到目标账号：{target_aid}'}
                parent_path = _parent_library_file(target_aid, parent_library_root)
                parent_path.parent.mkdir(parents=True, exist_ok=True)
                lock = parent_path.with_suffix('.lock')
                try:
                    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    return {'ok': False, 'error': 'parent_library_revision_conflict',
                            'message': '种马库正在另一面板保存，请稍后刷新后重试。'}
                guard.callback(lock.unlink)
                os.close(fd)
                current = _read_json_safe(parent_path) if parent_path.exists() else {}
                revision = current.get('revision', 0) if current is not None else None
                if type(revision) is not int or revision < 0:
                    return {'ok': False, 'error': 'parent_library_revision_conflict',
                            'message': '当前种马库版本无法确认，未覆盖已有资料。'}
                if 'expected_parent_revisions' in request:
                    revisions = request['expected_parent_revisions']
                    if not isinstance(revisions, dict) or (target_aid in revisions) != (target_aid in reg['accounts']):
                        return {'ok': False, 'error': 'parent_library_account_conflict',
                                'message': '导入目标账号已变化，未覆盖已有资料。'}
                    expected = revisions.get(target_aid, 0)
                    if type(expected) is not int or revision != expected:
                        return {'ok': False, 'error': 'parent_library_revision_conflict',
                                'message': '导入前种马库已更新，请刷新后重试。'}

                req_label = str(request.get('label') or '').strip()
                bundle_label = str(bundle_acc.get('label') or '').strip()

                if target_aid not in reg['accounts']:
                    label = req_label or bundle_label or (DEFAULT_ACCOUNT_LABEL if target_aid == DEFAULT_ACCOUNT_ID else target_aid)
                    reg['accounts'][target_aid] = {'id': target_aid, 'label': label}
                elif req_label:
                    reg['accounts'][target_aid]['label'] = req_label

                if request.get('activate', True) is not False:
                    reg['active_account'] = target_aid
                reg = _write_registry(reg, storage_root)

            acc_label = reg['accounts'][target_aid]['label']
            _sync_support_and_uma_boxes(reg, storage_root)

            from hub import knowledge, uma_box

            with knowledge.SUPPORT_BOX_LOCK:
                s_res = knowledge._read_support_box(storage_root)
                if not s_res.get('ok'):
                    return s_res
                s_data = s_res['data']
                if target_aid not in s_data['accounts']:
                    s_data['accounts'][target_aid] = {'id': target_aid, 'label': acc_label, 'cards': {}}
                s_data['accounts'][target_aid]['label'] = acc_label
                s_data['accounts'][target_aid]['cards'] = deepcopy(raw_cards)
                s_data['active_account'] = reg['active_account']
                knowledge._write_support_box(s_data, storage_root)

            with uma_box.UMA_BOX_LOCK:
                u_res = uma_box._read_uma_box(storage_root)
                if not u_res.get('ok'):
                    return u_res
                u_data = u_res['data']
                if target_aid not in u_data['accounts']:
                    u_data['accounts'][target_aid] = {'id': target_aid, 'label': acc_label, 'umas': {}}
                u_data['accounts'][target_aid]['label'] = acc_label
                u_data['accounts'][target_aid]['umas'] = deepcopy(raw_umas)
                u_data['active_account'] = reg['active_account']
                uma_box._write_uma_box(u_data, storage_root)

            # Write parent_library
            if raw_parent is None:
                parent_payload = {
                    'schema_version': PARENT_LIBRARY_SCHEMA,
                    'library_id': target_aid,
                    'name': acc_label,
                    'entries': [],
                }
            else:
                parent_payload = deepcopy(raw_parent)
                if 'schema_version' not in parent_payload:
                    parent_payload['schema_version'] = PARENT_LIBRARY_SCHEMA
                if not isinstance(parent_payload.get('entries'), list):
                    parent_payload['entries'] = []

            # Imported revisions are local to their source system. Always
            # invalidate outstanding edits from this destination's previous revision.
            parent_payload['revision'] = revision + 1
            _atomic_write_json(parent_path, parent_payload, prefix='.parent_lib_')

            return {
                'ok': True,
                'active_account': reg['active_account'],
                'parent_revision': parent_payload['revision'],
                'account': deepcopy(reg['accounts'][target_aid]),
                'imported': {
                    'support_cards': len(raw_cards),
                    'umas': len(raw_umas),
                    'parent_entries': len(parent_payload.get('entries') or []),
                },
            }

    return {'ok': False, 'error': 'unknown_accounts_action', 'message': f'不支持的账号操作：{action}'}
