"""Read-only support card library scanner; mutating actions are strictly forbidden."""
from __future__ import annotations

from pathlib import Path
import re

import cv2
import numpy as np

from core.support_library.card_inventory import load_support_catalog_cards, match_catalog_card, short_name
from core.support_library.card_matcher import SupportCardMatcher

READ_ONLY_SUPPORT_ACTIONS = frozenset({
    'open_enhance',
    'open_support',
    'open_overview',
    'open_upgrade',
    'open_breakthrough',
    'close_help',
    'open_sort',
    'sort_rarity',
    'confirm_sort',
    'scroll_library',
    'scroll_library_top',
    'scroll_overview',
    'back',
})
_CARD_SLOT_RE = re.compile(r'card_(\d+)')
_LIST_PAGES = frozenset({'support_overview_list', 'upgrade_list', 'breakthrough_list'})
_HELP_PAGES = frozenset({'upgrade_help', 'breakthrough_help'})
_NAV_ACTIONS = {
    'home': 'open_enhance',
    'enhance_menu': 'open_support',
    'support_menu': 'open_upgrade',
}


def is_read_only_action(action_id) -> bool:
    return action_id in READ_ONLY_SUPPORT_ACTIONS or bool(re.fullmatch(r'card_\d+', str(action_id)))


def _safe_step(device, action_id, stop_event=None):
    if not is_read_only_action(action_id):
        raise RuntimeError('forbidden_mutating_action')
    if stop_event is not None:
        return device.step(action_id, stop_event=stop_event)
    return device.step(action_id)


def _is_stopped(stop) -> bool:
    if stop is None:
        return False
    if callable(stop):
        return bool(stop())
    if hasattr(stop, 'is_set'):
        return bool(stop.is_set())
    return bool(stop)


def _stop_event_for_device(stop):
    if stop is None or hasattr(stop, 'is_set'):
        return stop
    if callable(stop):
        class _StopEvent:
            def is_set(self):
                return bool(stop())
        return _StopEvent()
    return None


def _sorted_card_slots(actions: dict) -> list[str]:
    slots = []
    for key in actions or {}:
        match = _CARD_SLOT_RE.fullmatch(str(key))
        if match:
            slots.append((int(match.group(1)), str(key)))
    slots.sort(key=lambda item: item[0])
    return [key for _, key in slots]


def _signatures_close(sig_a, sig_b, tol: float = 2.0) -> bool:
    if sig_a is None or sig_b is None or len(sig_a) != len(sig_b):
        return False
    total = 0.0
    count = 0
    for row_a, row_b in zip(sig_a, sig_b):
        if len(row_a) != len(row_b):
            return False
        for va, vb in zip(row_a, row_b):
            total += abs(float(va) - float(vb))
            count += 1
    return count > 0 and (total / count) < tol


def _card_identity(observation: dict) -> tuple[str | None, str | None]:
    return observation.get('card_key'), observation.get('card_name')


def _navigate_to_list(device, stop, stop_event, max_nav_steps=12, max_unsupported_retries=3):
    unsupported_retries = 0
    obs = None
    for _ in range(max_nav_steps):
        if _is_stopped(stop):
            return None, 'operator_stop'
        if obs is None:
            obs = device.capture()
        page = obs.get('page')
        if page == 'disconnected':
            return obs, 'device_disconnected'
        if page in _LIST_PAGES:
            return obs, None
        if page in _HELP_PAGES:
            step_res = _safe_step(device, 'close_help', stop_event)
            if not step_res.get('ok'):
                return step_res.get('observation') or obs, step_res.get('reason') or 'close_help_failed'
            obs = step_res.get('observation')
            continue
        if page in _NAV_ACTIONS:
            action_id = 'open_overview' if page == 'support_menu' and 'open_overview' in (obs.get('actions') or {}) else _NAV_ACTIONS[page]
            step_res = _safe_step(device, action_id, stop_event)
            if not step_res.get('ok'):
                return step_res.get('observation') or obs, step_res.get('reason') or 'navigation_failed'
            obs = step_res.get('observation')
            continue
        unsupported_retries += 1
        if unsupported_retries >= max_unsupported_retries:
            return obs, 'support_list_required'
        obs = None
    return None, 'support_list_required'


_OVERVIEW_COL_X = (30, 166, 302, 438, 574)
_OVERVIEW_ROW_STEP = 183
_OVERVIEW_TILE_W = 116
_OVERVIEW_TILE_H = 155
_OVERVIEW_DIAMOND_DX = (5, 20, 35, 50)
_OVERVIEW_LEVEL_RE = re.compile(r'(?:等级|Lv\.?)\s*(\d{1,2})(?!\d)', re.IGNORECASE)
_SUPPORT_TYPE_ZH = {
    'speed': '速',
    'stamina': '耐',
    'power': '力',
    'guts': '根',
    'intelligence': '智',
    'wisdom': '智',
    'friend': '友',
    'group': '团',
}


def _detect_overview_rows(tokens: list[dict]) -> list[int]:
    """Detect visible complete grid row y0 values in 协助卡一览 via circular phase clustering."""
    candidates: list[float] = []
    for tok in tokens or []:
        text = str(tok.get('text') or '').replace(' ', '')
        bbox = tok.get('bbox') or []
        if len(bbox) < 4:
            continue
        if any(tag in text for tag in ('超稀有', '稀有', '普通')) and 80 <= bbox[1] <= 940:
            candidates.append(float(bbox[1]) - 5.0)
        elif _OVERVIEW_LEVEL_RE.search(text) and 220 <= bbox[1] <= 955:
            candidates.append(float(bbox[1]) - 136.0)
    if not candidates:
        return [112, 295, 478, 661]
    phases = [c % _OVERVIEW_ROW_STEP for c in candidates]
    best_phase = phases[0]
    best_hits = -1
    for phase_cand in phases:
        hits = sum(
            1
            for q in phases
            if min(abs(q - phase_cand), _OVERVIEW_ROW_STEP - abs(q - phase_cand)) <= 10
        )
        if hits > best_hits:
            best_hits = hits
            best_phase = phase_cand
    inliers = [
        q
        for q in phases
        if min(abs(q - best_phase), _OVERVIEW_ROW_STEP - abs(q - best_phase)) <= 10
    ]
    unwrapped = [
        q + _OVERVIEW_ROW_STEP
        if q - best_phase < -(_OVERVIEW_ROW_STEP / 2.0)
        else q - _OVERVIEW_ROW_STEP
        if q - best_phase > (_OVERVIEW_ROW_STEP / 2.0)
        else q
        for q in inliers
    ]
    phase = (sum(unwrapped) / len(unwrapped)) % _OVERVIEW_ROW_STEP
    rows = []
    y0 = int(round(phase))
    while y0 < 95:
        y0 += _OVERVIEW_ROW_STEP
    while y0 + _OVERVIEW_TILE_H <= 955:
        rows.append(y0)
        y0 += _OVERVIEW_ROW_STEP
    return rows or [112, 295, 478, 661]


def _read_tile_breakthrough(hsv: np.ndarray, x0: int, y0: int) -> int | None:
    h, w = hsv.shape[:2]
    if y0 + 152 > h or x0 + 54 > w:
        return None
    filled = []
    for dx in _OVERVIEW_DIAMOND_DX:
        patch = hsv[y0 + 141:y0 + 152, x0 + dx - 3:x0 + dx + 4]
        cyan = ((patch[:, :, 0] >= 78) & (patch[:, :, 0] <= 108) & (patch[:, :, 1] > 90) & (patch[:, :, 2] > 120)).mean()
        filled.append(1 if cyan >= 0.25 else 0)
    if filled != sorted(filled, reverse=True):
        return None
    return sum(filled)


def _read_tile_level(tokens: list[dict], x0: int, y0: int, image: np.ndarray, device=None) -> int | None:
    for tok in tokens or []:
        if float(tok.get('confidence', 0.0)) < 0.75:
            continue
        bbox = tok.get('bbox') or []
        if len(bbox) < 4:
            continue
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        if x0 - 6 <= cx <= x0 + _OVERVIEW_TILE_W + 6 and y0 + 124 <= cy <= y0 + _OVERVIEW_TILE_H + 10:
            m = _OVERVIEW_LEVEL_RE.search(str(tok.get('text') or '').strip())
            if m:
                lv = int(m.group(1))
                if 1 <= lv <= 50:
                    return lv
    if device is not None and hasattr(device, 'ocr_level_crop'):
        return device.ocr_level_crop(image, x0, y0)
    return None


def _read_tile_rarity_hint(tokens: list[dict], x0: int, y0: int) -> str | None:
    for tok in tokens or []:
        bbox = tok.get('bbox') or []
        if len(bbox) < 4:
            continue
        if x0 - 4 <= bbox[0] <= x0 + 60 and y0 - 8 <= bbox[1] <= y0 + 30:
            text = str(tok.get('text') or '').replace(' ', '')
            if '超稀有' in text:
                return 'SSR'
            if '稀有' in text:
                return 'SR'
            if '普通' in text:
                return 'R'
    return None


def _scan_overview_frame(
    image: np.ndarray,
    tokens: list[dict],
    matcher: SupportCardMatcher,
    catalog_by_id: dict[str, dict],
    device=None,
) -> list[dict]:
    """Extract all visible support cards from one 协助卡一览 frame."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    rows = _detect_overview_rows(tokens)
    found: list[dict] = []
    for y0 in rows:
        for x0 in _OVERVIEW_COL_X:
            tile = image[y0:y0 + _OVERVIEW_TILE_H, x0:x0 + _OVERVIEW_TILE_W]
            if tile.shape[:2] != (_OVERVIEW_TILE_H, _OVERVIEW_TILE_W):
                continue
            if float(tile.std()) < 14.0:
                continue
            rarity_hint = _read_tile_rarity_hint(tokens, x0, y0)
            match_res = matcher.match(tile, rarity_hint=rarity_hint)
            if match_res['status'] != 'matched' and rarity_hint is not None:
                match_res = matcher.match(tile, rarity_hint=None)
            cid = match_res.get('card_id')
            if not cid:
                continue
            cat = catalog_by_id.get(str(cid), {})
            support_type = _SUPPORT_TYPE_ZH.get(str(cat.get('type') or '').lower(), '')
            full_name = str(cat.get('name_zh_cn') or cat.get('name_ja') or cid)
            found.append({
                'card_id': str(cid),
                'match_status': 'matched',
                'card_key': str(cid),
                'full_name': full_name,
                'short_name': short_name(full_name, support_type),
                'rarity': cat.get('rarity') or rarity_hint,
                'support_type': support_type,
                'limit_breaks': _read_tile_breakthrough(hsv, x0, y0),
                'level': _read_tile_level(tokens, x0, y0, image, device=device),
                'candidates': [str(cid)],
            })
    return found


def _scan_support_overview_list(
    device,
    initial_obs: dict,
    *,
    limit=None,
    stop=None,
    emit=None,
    catalog_cards=None,
    max_scrolls=80,
) -> dict:
    """Swipe-only read-only scan on 协助卡一览 without tapping individual cards."""
    if catalog_cards is None:
        catalog_cards = load_support_catalog_cards()
    catalog_by_id = {str(c['card_id']): c for c in catalog_cards if isinstance(c, dict) and c.get('card_id')}
    matcher = SupportCardMatcher()
    stop_event = _stop_event_for_device(stop)

    obs = initial_obs
    cards: list[dict] = []
    by_id: dict[str, dict] = {}
    scrolls = 0
    unchanged_scrolls = 0

    while not _is_stopped(stop):
        page = obs.get('page')
        if page == 'disconnected':
            return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'cards': cards, 'scanned': len(cards)}
        if page != 'support_overview_list':
            return {'ok': False, 'complete': False, 'reason': 'support_list_lost', 'cards': cards, 'scanned': len(cards)}

        page_signature = obs.get('list_signature')
        shot_path = obs.get('screenshot_path')
        image = cv2.imread(str(shot_path)) if shot_path and Path(shot_path).is_file() else None
        if image is not None:
            frame_cards = _scan_overview_frame(image, obs.get('tokens') or [], matcher, catalog_by_id, device=device)
            added_any = False
            for rec in frame_cards:
                cid = rec['card_id']
                prev = by_id.get(cid)
                if prev is None:
                    by_id[cid] = rec
                    cards.append(rec)
                    added_any = True
                    if limit is not None and len(cards) >= limit:
                        if emit is not None:
                            emit({'scanned': len(cards), 'matched': len(cards), 'unmatched': 0, 'card': rec, 'scrolls': scrolls, 'complete': False})
                        return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'cards': cards, 'scanned': len(cards)}
                else:
                    if prev.get('level') is None and rec.get('level') is not None:
                        prev['level'] = rec['level']
                    if prev.get('limit_breaks') is None and rec.get('limit_breaks') is not None:
                        prev['limit_breaks'] = rec['limit_breaks']
            if added_any and emit is not None:
                emit({'scanned': len(cards), 'matched': len(cards), 'unmatched': 0, 'card': cards[-1], 'scrolls': scrolls, 'complete': False})

        if scrolls >= max_scrolls:
            return {'ok': True, 'complete': True, 'reason': 'max_scrolls', 'cards': cards, 'scanned': len(cards)}

        scroll_res = _safe_step(device, 'scroll_overview', stop_event)
        scrolls += 1
        if not scroll_res.get('ok'):
            reason = scroll_res.get('reason')
            if reason == 'device_disconnected':
                return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'cards': cards, 'scanned': len(cards)}
            return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'cards': cards, 'scanned': len(cards)}

        obs = scroll_res.get('observation') or {}
        next_signature = obs.get('list_signature')
        if _signatures_close(next_signature, page_signature):
            unchanged_scrolls += 1
        else:
            unchanged_scrolls = 0
        if unchanged_scrolls >= 2:
            return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'cards': cards, 'scanned': len(cards)}

    return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'cards': cards, 'scanned': len(cards)}


def scan_support_library(
    device,
    *,
    limit=None,
    stop=None,
    emit=None,
    catalog_cards=None,
    max_scrolls=80,
) -> dict:
    """Scan owned support cards read-only from the in-game support list."""
    if catalog_cards is None:
        catalog_cards = load_support_catalog_cards()
    stop_event = _stop_event_for_device(stop)

    obs, nav_error = _navigate_to_list(device, stop, stop_event)
    if nav_error == 'operator_stop':
        return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'cards': [], 'scanned': 0}
    if nav_error is not None:
        return {'ok': False, 'complete': False, 'reason': nav_error, 'cards': [], 'scanned': 0}
    if obs.get('page') == 'support_overview_list':
        return _scan_support_overview_list(
            device,
            obs,
            limit=limit,
            stop=stop,
            emit=emit,
            catalog_cards=catalog_cards,
            max_scrolls=max_scrolls,
        )

    cards: list[dict] = []
    seen_keys: set[str] = set()
    scrolls = 0
    unchanged_scrolls = 0

    while not _is_stopped(stop):
        page = obs.get('page')
        if page in _HELP_PAGES:
            step_res = _safe_step(device, 'close_help', stop_event)
            if not step_res.get('ok'):
                return {'ok': False, 'complete': False, 'reason': step_res.get('reason') or 'close_help_failed', 'cards': cards, 'scanned': len(cards)}
            obs = step_res.get('observation') or device.capture()
            page = obs.get('page')
        if page == 'disconnected':
            return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'cards': cards, 'scanned': len(cards)}
        if page not in _LIST_PAGES:
            return {'ok': False, 'complete': False, 'reason': 'support_list_lost', 'cards': cards, 'scanned': len(cards)}

        page_signature = obs.get('list_signature')
        prev_identity = _card_identity(obs)
        slots = _sorted_card_slots(obs.get('actions', {}))

        for slot_idx, action_id in enumerate(slots):
            if _is_stopped(stop):
                return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'cards': cards, 'scanned': len(cards)}
            if limit is not None and len(cards) >= limit:
                return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'cards': cards, 'scanned': len(cards)}

            step_res = _safe_step(device, action_id, stop_event)
            if not step_res.get('ok'):
                if step_res.get('reason') == 'device_disconnected':
                    return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'cards': cards, 'scanned': len(cards)}
                continue
            after = step_res.get('observation') or {}
            cur_identity = _card_identity(after)
            if slot_idx > 0 and cur_identity == prev_identity:
                continue
            prev_identity = cur_identity

            inv = after.get('inventory_card') or {}
            card_key = after.get('card_key')
            level = inv.get('level')
            match_res = match_catalog_card(inv, catalog_cards)
            dedup_key = match_res.get('card_id') or card_key
            if dedup_key and dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                record = {
                    'card_id': match_res.get('card_id'),
                    'match_status': match_res.get('status'),
                    'card_key': card_key,
                    'full_name': inv.get('full_name') or after.get('card_name') or '',
                    'short_name': inv.get('short_name') or '',
                    'rarity': inv.get('rarity'),
                    'support_type': inv.get('support_type') or '',
                    'limit_breaks': inv.get('breakthrough_stage'),
                    'level': level,
                    'candidates': list(match_res.get('candidates') or []),
                }
                cards.append(record)
                if emit is not None:
                    emit({'scanned': len(cards), 'card': record, 'scrolls': scrolls, 'complete': False})
            if limit is not None and len(cards) >= limit:
                return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'cards': cards, 'scanned': len(cards)}

        if scrolls >= max_scrolls:
            return {'ok': True, 'complete': True, 'reason': 'max_scrolls', 'cards': cards, 'scanned': len(cards)}

        scroll_res = _safe_step(device, 'scroll_library', stop_event)
        scrolls += 1
        if not scroll_res.get('ok'):
            reason = scroll_res.get('reason')
            if reason == 'device_disconnected':
                return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'cards': cards, 'scanned': len(cards)}
            return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'cards': cards, 'scanned': len(cards)}

        obs = scroll_res.get('observation') or {}
        next_signature = obs.get('list_signature')
        if _signatures_close(next_signature, page_signature):
            unchanged_scrolls += 1
        else:
            unchanged_scrolls = 0
        if unchanged_scrolls >= 2:
            return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'cards': cards, 'scanned': len(cards)}

    return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'cards': cards, 'scanned': len(cards)}
