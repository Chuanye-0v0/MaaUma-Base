"""Multi-account owned Uma Musume box persisted in local-store/uma_box.json."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import tempfile
from hub.accounts import ACCOUNTS_LOCK as UMA_BOX_LOCK
import unicodedata

DATA_DIR = Path(__file__).resolve().parents[1] / 'data' / 'knowledge'
UMA_BOX_SCHEMA = 'uma.uma_box.v1'
UMA_BOX_EXPORT_SCHEMA = 'uma.uma_box.export.v1'
DEFAULT_ACCOUNT_ID = 'default'
DEFAULT_ACCOUNT_LABEL = '默认账号'



def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _normalize(value) -> str:
    return ''.join(unicodedata.normalize('NFKC', str(value or '')).split()).casefold()


def _strip_brackets(value: str) -> str:
    text = str(value or '').strip()
    if len(text) >= 2 and ((text[0] == '[' and text[-1] == ']') or (text[0] == '【' and text[-1] == '】')):
        return text[1:-1].strip()
    return text


def _resolve_storage_root(storage_root=None) -> Path:
    from hub.integration import storage_path
    return storage_path(storage_root)


def _uma_box_file(storage_root=None) -> Path:
    return _resolve_storage_root(storage_root) / 'uma_box.json'


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.uma_box_', suffix='.tmp', dir=str(path.parent))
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


@lru_cache(maxsize=1)
def _uma_catalog() -> dict:
    by_id: dict[str, dict] = {}
    by_full_name: dict[str, str] = {}
    by_char_name: dict[str, list[str]] = {}

    roster_path = DATA_DIR / 'roster.json'
    jp_umas_path = DATA_DIR / 'jp-umas.json'
    entities_path = DATA_DIR / 'entities.json'

    jp_umas = {}
    if jp_umas_path.is_file():
        try:
            jp_umas = json.loads(jp_umas_path.read_text('utf-8-sig'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            jp_umas = {}

    entities_costumes = {}
    if entities_path.is_file():
        try:
            ent = json.loads(entities_path.read_text('utf-8-sig'))
            for ch in ent.get('characters', []):
                for cos in ch.get('costumes', []):
                    cid = str(cos.get('costume_id') or '').strip()
                    if cid:
                        entities_costumes[cid] = cos
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            entities_costumes = {}

    if roster_path.is_file():
        roster = json.loads(roster_path.read_text('utf-8-sig'))
        for rec in roster.get('records', []):
            uid = str(rec.get('id') or rec.get('costume_id') or '').strip()
            if not uid:
                continue
            char_id = str(rec.get('character_id') or '').strip()
            name = str(rec.get('name') or '').strip()
            title = _strip_brackets(str(rec.get('outfit') or '').strip())
            full_name = f'[{title}] {name}' if title else name
            icon = str(rec.get('icon') or f'{uid}.png').strip()
            portrait_key = Path(icon).stem or uid

            jp_entry = jp_umas.get(char_id, {}) if isinstance(jp_umas, dict) else {}
            jp_names = jp_entry.get('name', []) if isinstance(jp_entry, dict) else []
            jp_outfits = jp_entry.get('outfits', {}) if isinstance(jp_entry, dict) else {}
            jp_title = _strip_brackets(str(jp_outfits.get(uid) or ''))

            cos_meta = entities_costumes.get(uid, {})
            entry = {
                'uma_id': uid,
                'character_id': char_id,
                'costume_id': uid,
                'name': name,
                'title': title,
                'full_name': full_name,
                'portrait_key': portrait_key,
                'icon': icon,
                'release': rec.get('release'),
            }
            if 'base_rarity' in rec:
                entry['base_rarity'] = rec['base_rarity']
            elif 'base_rarity' in cos_meta:
                entry['base_rarity'] = cos_meta['base_rarity']
            if 'aptitudes' in rec:
                entry['aptitudes'] = rec['aptitudes']
            elif 'aptitudes' in cos_meta:
                entry['aptitudes'] = cos_meta['aptitudes']

            entry['name_aliases'] = rec.get('aliases') or []
            entry['title_aliases'] = rec.get('outfit_aliases') or []
            by_id[uid] = entry

            # Index lookup keys
            keys = {full_name, f'{title} {name}' if title else name, f'{name} {title}' if title else name}
            for jp_n in jp_names:
                if jp_title:
                    keys.add(f'[{jp_title}] {jp_n}')
                    keys.add(f'{jp_title} {jp_n}')
                keys.add(jp_n)
            # Match older exports with either an old character or an old outfit title.
            for display in [name, *(rec.get('aliases') or [])]:
                for label in [title, *(rec.get('outfit_aliases') or [])]:
                    if label:
                        keys.update((f'[{label}] {display}', f'{label} {display}', f'{display} {label}'))
            for k in keys:
                nk = _normalize(k)
                if nk and nk not in by_full_name:
                    by_full_name[nk] = uid

            for n_candidate in [name] + list(rec.get('aliases') or []) + list(jp_names):
                nn = _normalize(n_candidate)
                if nn:
                    by_char_name.setdefault(nn, []).append(uid)

    # Supplement any jp-umas outfits not in roster
    if isinstance(jp_umas, dict):
        for char_id, jp_entry in jp_umas.items():
            if not isinstance(jp_entry, dict):
                continue
            jp_names = jp_entry.get('name', [])
            jp_name = jp_names[0] if jp_names else str(char_id)
            outfits = jp_entry.get('outfits', {})
            if isinstance(outfits, dict):
                for uid, raw_title in outfits.items():
                    uid_str = str(uid).strip()
                    if uid_str in by_id:
                        continue
                    title = _strip_brackets(str(raw_title or ''))
                    full_name = f'[{title}] {jp_name}' if title else jp_name
                    by_id[uid_str] = {
                        'uma_id': uid_str,
                        'character_id': str(char_id),
                        'costume_id': uid_str,
                        'name': jp_name,
                        'title': title,
                        'full_name': full_name,
                        'portrait_key': uid_str,
                        'icon': f'{uid_str}.png',
                        'release': None,
                    }
                    nk = _normalize(full_name)
                    if nk and nk not in by_full_name:
                        by_full_name[nk] = uid_str

    return {'by_id': by_id, 'by_full_name': by_full_name, 'by_char_name': by_char_name}


def _resolve_uma_catalog(uma_id=None, name=None, title=None, full_name=None) -> dict | None:
    cat = _uma_catalog()
    by_id = cat['by_id']
    by_full = cat['by_full_name']
    by_char = cat['by_char_name']

    uid = str(uma_id or '').strip()
    if uid and uid in by_id:
        return by_id[uid]

    clean_full = str(full_name or '').strip()
    if clean_full:
        nfull = _normalize(clean_full)
        if nfull in by_full:
            return by_id[by_full[nfull]]
        # Try stripping brackets from full_name
        m = re.match(r'^[\[【](.+?)[\]】]\s*(.+)$', clean_full)
        if m:
            t_part, n_part = m.group(1).strip(), m.group(2).strip()
            nk = _normalize(f'[{t_part}] {n_part}')
            if nk in by_full:
                return by_id[by_full[nk]]

    clean_name = str(name or '').strip()
    clean_title = _strip_brackets(str(title or '').strip())
    if clean_name and clean_title:
        for cand in (f'[{clean_title}] {clean_name}', f'{clean_title} {clean_name}', f'{clean_name} {clean_title}'):
            nk = _normalize(cand)
            if nk in by_full:
                return by_id[by_full[nk]]

    if clean_name:
        nn = _normalize(clean_name)
        if nn in by_char and by_char[nn]:
            # Prefer default costume ending in '01' if multiple
            cands = by_char[nn]
            for c in cands:
                if c.endswith('01'):
                    return by_id[c]
            return by_id[cands[0]]
        if nn in by_full:
            return by_id[by_full[nn]]

    return None


def _default_box_data() -> dict:
    return {
        'schema_version': UMA_BOX_SCHEMA,
        'active_account': DEFAULT_ACCOUNT_ID,
        'accounts': {
            DEFAULT_ACCOUNT_ID: {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL, 'umas': {}},
        },
    }


def _reconcile_with_accounts_registry(data: dict, storage_root=None) -> dict:
    reg_path = _resolve_storage_root(storage_root) / 'accounts.json'
    if not reg_path.exists():
        return data
    try:
        raw = json.loads(reg_path.read_text('utf-8-sig'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return data
    if not isinstance(raw, dict) or not isinstance(raw.get('accounts'), dict):
        return data
    reg_accounts = raw['accounts']
    box_accounts = data['accounts']
    for aid, meta in reg_accounts.items():
        if not isinstance(meta, dict):
            continue
        key = str(aid).strip()
        if not key:
            continue
        default_lbl = DEFAULT_ACCOUNT_LABEL if key == DEFAULT_ACCOUNT_ID else key
        lbl = str(meta.get('label') or default_lbl).strip() or default_lbl
        if key in box_accounts:
            box_accounts[key]['label'] = lbl
        else:
            box_accounts[key] = {'id': key, 'label': lbl, 'umas': {}}
    active = str(raw.get('active_account') or '').strip()
    if active in box_accounts:
        data['active_account'] = active
    return data


def _read_uma_box(storage_root=None) -> dict:
    path = _uma_box_file(storage_root)
    with UMA_BOX_LOCK:
        if not path.exists():
            data = _reconcile_with_accounts_registry(_default_box_data(), storage_root)
            return {'ok': True, 'exists': False, 'data': data}
        try:
            raw = json.loads(path.read_text('utf-8-sig'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            return {
                'ok': False,
                'error': 'uma_box_corrupt',
                'message': f'赛马娘盒文件已损坏或无法读取，未覆盖原文件：{error}',
            }
        if not isinstance(raw, dict) or not isinstance(raw.get('accounts'), dict):
            return {
                'ok': False,
                'error': 'uma_box_corrupt',
                'message': '赛马娘盒文件格式无效，未覆盖原文件。',
            }
        accounts = {}
        for acc_id, acc_val in raw['accounts'].items():
            if not isinstance(acc_val, dict) or not isinstance(acc_val.get('umas'), dict):
                return {
                    'ok': False,
                    'error': 'uma_box_corrupt',
                    'message': '赛马娘盒账号数据格式无效，未覆盖原文件。',
                }
            aid = str(acc_id).strip() or DEFAULT_ACCOUNT_ID
            default_lbl = DEFAULT_ACCOUNT_LABEL if aid == DEFAULT_ACCOUNT_ID else aid
            label = str(acc_val.get('label') or default_lbl).strip() or default_lbl
            accounts[aid] = {'id': aid, 'label': label, 'umas': deepcopy(acc_val['umas'])}
        if not accounts:
            accounts[DEFAULT_ACCOUNT_ID] = {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL, 'umas': {}}
        active = str(raw.get('active_account') or '').strip()
        if active not in accounts:
            active = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
        data = {
            'schema_version': UMA_BOX_SCHEMA,
            'active_account': active,
            'accounts': accounts,
        }
        data = _reconcile_with_accounts_registry(data, storage_root)
        catalog_by_id = _uma_catalog().get('by_id', {})
        for acc in data['accounts'].values():
            for uid, entry in (acc.get('umas') or {}).items():
                if not isinstance(entry, dict):
                    continue
                if '待核对' in str(entry.get('title', '')) or '待核对' in str(entry.get('full_name', '')):
                    cat = catalog_by_id.get(str(uid))
                    if cat and cat.get('title') and '待核对' not in cat['title']:
                        entry['title'] = cat['title']
                        entry['full_name'] = cat['full_name']
        return {'ok': True, 'exists': True, 'data': data}


def _write_uma_box(data: dict, storage_root=None) -> dict:
    accounts = deepcopy(data.get('accounts') or {})
    if not accounts:
        accounts = {DEFAULT_ACCOUNT_ID: {'id': DEFAULT_ACCOUNT_ID, 'label': DEFAULT_ACCOUNT_LABEL, 'umas': {}}}
    active = str(data.get('active_account') or '').strip()
    if active not in accounts:
        active = DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
    payload = {
        'schema_version': UMA_BOX_SCHEMA,
        'active_account': active,
        'accounts': accounts,
    }
    with UMA_BOX_LOCK:
        _atomic_write_json(_uma_box_file(storage_root), payload)
    return payload


def _resolve_account(data: dict, account_id=None, expected_active=None) -> tuple[str | None, dict | None]:
    aid = str(account_id or '').strip() or data['active_account']
    if expected_active is not None and (expected_active != data['active_account'] or aid != expected_active):
        return None, {'ok': False, 'error': 'box_account_changed', 'message': '账号已切换，未写入本次修改。请刷新后重试。'}
    if aid not in data['accounts']:
        return None, {'ok': False, 'error': 'account_not_found', 'message': f'未找到赛马娘盒账号：{aid}'}
    return aid, None


def _validate_and_normalize_uma(payload: dict, prev: dict | None = None) -> tuple[dict | None, dict | None]:
    if not isinstance(payload, dict):
        return None, {'ok': False, 'error': 'invalid_uma_entry', 'message': '赛马娘条目必须为对象。'}
    prev = prev or {}

    raw_uid = payload.get('uma_id', payload.get('id', prev.get('uma_id')))
    raw_name = payload.get('name', prev.get('name'))
    raw_title = payload.get('title', payload.get('outfit', prev.get('title')))
    raw_full = payload.get('full_name', prev.get('full_name'))

    cat_match = _resolve_uma_catalog(uma_id=raw_uid, name=raw_name, title=raw_title, full_name=raw_full)

    uid = str(raw_uid or '').strip()
    if cat_match:
        uid = cat_match['uma_id']
        name = str(raw_name or cat_match['name']).strip() or cat_match['name']
        raw_title_str = str(raw_title or '').strip()
        if '待核对' in raw_title_str and cat_match['title'] and '待核对' not in cat_match['title']:
            raw_title_str = cat_match['title']
        title = _strip_brackets(raw_title_str if raw_title is not None else cat_match['title']) or cat_match['title']
        raw_full_str = str(raw_full or '').strip()
        if '待核对' in raw_full_str and '待核对' not in cat_match['full_name']:
            raw_full_str = cat_match['full_name']
        full_name = raw_full_str or (f'[{title}] {name}' if title else name)
        portrait_key = str(payload.get('portrait_key') or prev.get('portrait_key') or cat_match['portrait_key']).strip()
    else:
        if not uid:
            return None, {'ok': False, 'error': 'uma_not_found', 'message': '无法识别赛马娘角色，请提供有效的 uma_id 或角色名称。'}
        name = str(raw_name or '').strip() or uid
        title = _strip_brackets(str(raw_title or '').strip())
        full_name = str(raw_full or '').strip() or (f'[{title}] {name}' if title else name)
        portrait_key = str(payload.get('portrait_key') or prev.get('portrait_key') or uid).strip()

    stars_raw = payload['stars'] if 'stars' in payload else prev.get('stars', 3)
    if stars_raw is None:
        stars_raw = 3
    if type(stars_raw) is not int or not (1 <= stars_raw <= 5):
        return None, {'ok': False, 'error': 'invalid_stars', 'message': '星级必须为 1~5 的整数。'}

    if 'awakening' in payload and payload['awakening'] is not None:
        awakening_raw = payload['awakening']
    elif 'awakening_level' in payload and payload['awakening_level'] is not None:
        awakening_raw = payload['awakening_level']
    else:
        awakening_raw = prev.get('awakening', 1)
    if awakening_raw is None:
        awakening_raw = 1
    if type(awakening_raw) is not int or not (1 <= awakening_raw <= 5):
        return None, {'ok': False, 'error': 'invalid_awakening', 'message': '觉醒等级必须为 1~5 的整数。'}

    source = str(payload.get('source') or prev.get('source') or 'manual').strip() or 'manual'
    entry = {
        'uma_id': uid,
        'name': name,
        'title': title,
        'full_name': full_name,
        'stars': stars_raw,
        'awakening': awakening_raw,
        'portrait_key': portrait_key,
        'source': source,
        'updated_at': _now_iso(),
    }
    return entry, None


def _enrich_item(entry: dict) -> dict:
    item = deepcopy(entry)
    cat = _uma_catalog()['by_id'].get(entry.get('uma_id', ''))
    if cat:
        # Resolve known historical labels only in the display copy, never rewrite saved boxes.
        if item.get('name') in cat.get('name_aliases', ()):
            item['name'] = cat['name']
        if item.get('title') in cat.get('title_aliases', ()):
            item['title'] = cat['title']
        full = str(item.get('full_name') or '').replace('【', '[').replace('】', ']')
        if full and (cat.get('name_aliases') or cat.get('title_aliases')):
            labels = [cat['title'], *cat.get('title_aliases', ())]
            names = [cat['name'], *cat.get('name_aliases', ())]
            if any(_normalize(full) == _normalize(f'[{label}] {name}') for label in labels for name in names):
                item['full_name'] = cat['full_name']
        item['character_id'] = cat.get('character_id')
        item['costume_id'] = cat.get('costume_id')
        item['icon'] = cat.get('icon')
        if cat.get('release') is not None:
            item['release'] = cat['release']
        if 'base_rarity' in cat:
            item['base_rarity'] = cat['base_rarity']
        if 'aptitudes' in cat:
            item['aptitudes'] = cat['aptitudes']
    return item


def _box_payload(data: dict, account_id=None) -> dict:
    aid = str(account_id or '').strip() or data['active_account']
    acc = data['accounts'][aid]
    umas = acc['umas']
    items = [_enrich_item(umas[uid]) for uid in sorted(umas.keys())]
    accounts_list = [{'id': k, 'label': v['label'], 'count': len(v['umas'])} for k, v in data['accounts'].items()]
    return {
        'ok': True,
        'schema_version': UMA_BOX_SCHEMA,
        'active_account': data['active_account'],
        'account_id': aid,
        'account_label': acc['label'],
        'accounts': accounts_list,
        'umas': umas,
        'items': items,
        'count': len(umas),
    }


def dispatch(request, *, storage_root=None):
    if not isinstance(request, dict):
        return {'ok': False, 'error': 'request_must_be_object', 'message': '请求应为 JSON 对象。'}
    action = request.get('action', 'uma.box.get')

    if action == 'uma.box.get':
        res = _read_uma_box(storage_root)
        if not res['ok']:
            return res
        aid, err = _resolve_account(res['data'], request.get('account_id'))
        if err:
            return err
        return _box_payload(res['data'], account_id=aid)

    if action == 'uma.box.upsert':
        with UMA_BOX_LOCK:
            existing = _read_uma_box(storage_root)
            if not existing['ok']:
                return existing
            data = existing['data']
            aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
            if err:
                return err
            umas = data['accounts'][aid]['umas']
            cand_id = str(request.get('uma_id', request.get('id')) or '').strip()
            prev = umas.get(cand_id)
            entry, err = _validate_and_normalize_uma(request, prev=prev)
            if err:
                return err
            # If catalog resolved a canonical uma_id and prev wasn't found by raw id, merge prev if present
            if prev is None and entry['uma_id'] in umas:
                entry, err = _validate_and_normalize_uma(request, prev=umas[entry['uma_id']])
                if err:
                    return err
            umas[entry['uma_id']] = entry
            _write_uma_box(data, storage_root)
        payload = _box_payload(data, account_id=aid)
        payload['uma'] = _enrich_item(entry)
        return payload

    if action == 'uma.box.remove':
        uid = str(request.get('uma_id', request.get('id')) or '').strip()
        if not uid:
            return {'ok': False, 'error': 'invalid_uma_id', 'message': '请提供要移除的 uma_id。'}
        with UMA_BOX_LOCK:
            existing = _read_uma_box(storage_root)
            if not existing['ok']:
                return existing
            data = existing['data']
            aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
            if err:
                return err
            umas = data['accounts'][aid]['umas']
            removed = umas.pop(uid, None) is not None
            if removed or existing['exists']:
                _write_uma_box(data, storage_root)
        payload = _box_payload(data, account_id=aid)
        payload['removed'] = removed
        return payload

    if action == 'uma.box.clear':
        with UMA_BOX_LOCK:
            existing = _read_uma_box(storage_root)
            if not existing['ok']:
                return existing
            data = existing['data']
            aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
            if err:
                return err
            cleared = len(data['accounts'][aid]['umas'])
            data['accounts'][aid]['umas'] = {}
            _write_uma_box(data, storage_root)
        payload = _box_payload(data, account_id=aid)
        payload['cleared'] = cleared
        return payload

    if action == 'uma.box.bulk_sync':
        raw_umas = request.get('umas')
        if not isinstance(raw_umas, list):
            return {'ok': False, 'error': 'invalid_bulk_sync_payload', 'message': 'umas 必须为列表。'}
        replace = request.get('mode') == 'replace'
        with UMA_BOX_LOCK:
            existing = _read_uma_box(storage_root)
            if not existing['ok']:
                return existing
            data = existing['data']
            aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
            if err:
                return err
            target_umas = {} if replace else dict(data['accounts'][aid]['umas'])
            synced = 0
            skipped = 0
            for raw_item in raw_umas:
                if not isinstance(raw_item, dict):
                    skipped += 1
                    continue
                cand_id = str(raw_item.get('uma_id', raw_item.get('id')) or '').strip()
                prev = target_umas.get(cand_id)
                entry, err = _validate_and_normalize_uma(raw_item, prev=prev)
                if err:
                    skipped += 1
                    continue
                target_umas[entry['uma_id']] = entry
                synced += 1
            data['accounts'][aid]['umas'] = target_umas
            _write_uma_box(data, storage_root)
        payload = _box_payload(data, account_id=aid)
        payload['synced'] = synced
        payload['skipped'] = skipped
        payload['total'] = len(target_umas)
        return payload

    if action == 'uma.box.export':
        res = _read_uma_box(storage_root)
        if not res['ok']:
            return res
        data = res['data']
        aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
        if err:
            return err
        acc = data['accounts'][aid]
        return {
            'ok': True,
            'schema_version': UMA_BOX_EXPORT_SCHEMA,
            'account': {'id': aid, 'label': acc['label']},
            'umas': deepcopy(acc['umas']),
        }

    if action == 'uma.box.import':
        raw_import = request.get('data') if 'data' in request else request.get('payload')
        if not isinstance(raw_import, dict):
            return {'ok': False, 'error': 'invalid_import_payload', 'message': '导入数据必须是 JSON 对象。'}
        raw_umas = raw_import.get('umas')
        if isinstance(raw_umas, dict):
            iter_entries = [(k, v if isinstance(v, dict) else {}) for k, v in raw_umas.items()]
        elif isinstance(raw_umas, list):
            iter_entries = [(e.get('uma_id', e.get('id')) if isinstance(e, dict) else None, e if isinstance(e, dict) else {}) for e in raw_umas]
        else:
            return {'ok': False, 'error': 'invalid_import_payload', 'message': '导入数据缺少有效的 umas 字段。'}

        mode = str(request.get('mode') or 'merge').strip().lower()
        if mode not in {'merge', 'replace'}:
            return {'ok': False, 'error': 'invalid_import_mode', 'message': 'mode 仅支持 merge 或 replace。'}

        with UMA_BOX_LOCK:
            existing = _read_uma_box(storage_root)
            if not existing['ok']:
                return existing
            data = existing['data']
            aid, err = _resolve_account(data, request.get('account_id'), request.get('expected_active_account_id'))
            if err:
                return err
            target_umas = {} if mode == 'replace' else dict(data['accounts'][aid]['umas'])
            imported = 0
            skipped = 0
            for raw_uid, meta in iter_entries:
                item_payload = dict(meta)
                if raw_uid is not None and 'uma_id' not in item_payload and 'id' not in item_payload:
                    item_payload['uma_id'] = raw_uid
                cand_id = str(item_payload.get('uma_id', item_payload.get('id')) or '').strip()
                prev = target_umas.get(cand_id)
                entry, err = _validate_and_normalize_uma(item_payload, prev=prev)
                if err:
                    skipped += 1
                    continue
                target_umas[entry['uma_id']] = entry
                imported += 1
            data['accounts'][aid]['umas'] = target_umas
            _write_uma_box(data, storage_root)
        payload = _box_payload(data, account_id=aid)
        payload['imported'] = imported
        payload['skipped'] = skipped
        payload['total'] = len(target_umas)
        return payload

    return {'ok': False, 'error': 'unknown_uma_box_action', 'message': f'不支持的赛马娘盒操作：{action}'}
