"""Reusable parent auto-rotation and Beijing 05:00 cross-day resume state machine.

This module is pure and scenario-agnostic (shared by UAF and L'Arc). It never
performs ADB input, invents unverified friend-list coordinates, follows/buys
anything, or interrupts an in-progress career.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import re
import time

from .parent_identity import normalize_parent_selection, prepare_parent_target, select_parent

BEIJING_TZ = timezone(timedelta(hours=8))
REFRESH_HOUR = 5

MODES = (
    'current',
    'own_only',
    'borrow_then_pause',
    'borrow_wait_refresh',
    'borrow_then_own_resume',
)

_EXHAUSTED_PATTERNS = (
    re.compile(r'今日无剩余借用次数'),
    re.compile(r'本日(?:借用|租借)次数已用[完尽]'),
    re.compile(r'(?:今日|本日)?(?:剩余|还可)(?:借用|租借)?(?:次数)?[:：]?\s*0\s*(?:/\s*\d+|次)'),
    re.compile(r'(?:剩余|可借用)(?:次数)?[:：]?\s*0\s*/\s*\d+'),
)
_REMAINING_PATTERNS = (
    re.compile(r'(?:今日|本日)?(?:剩余|还可)(?:借用|租借)?(?:次数)?[:：]?\s*(\d{1,3})\s*/\s*\d{1,3}'),
    re.compile(r'(?:今日|本日)?(?:剩余|还可)(?:借用|租借)?(?:次数)?[:：]?\s*(\d{1,3})\s*次'),
    re.compile(r'(?:剩余|可借用)(?:次数)?[:：]?\s*(\d{1,3})\s*/\s*\d{1,3}'),
)


def _norm_text(value) -> str:
    if not isinstance(value, str):
        return ''
    return re.sub(r'\s+', '', value)


def beijing_game_day(now_ts: float | None = None) -> str:
    """Return game day YYYY-MM-DD using Beijing 05:00 as the rollover boundary."""
    ts = time.time() if now_ts is None else float(now_ts)
    shifted = datetime.fromtimestamp(ts, tz=BEIJING_TZ) - timedelta(hours=REFRESH_HOUR)
    return shifted.strftime('%Y-%m-%d')


def next_beijing_refresh_ts(now_ts: float | None = None) -> float:
    """Return UTC epoch seconds for the next Beijing 05:00:00 strictly after now_ts."""
    ts = time.time() if now_ts is None else float(now_ts)
    now_bj = datetime.fromtimestamp(ts, tz=BEIJING_TZ)
    candidate = now_bj.replace(hour=REFRESH_HOUR, minute=0, second=0, microsecond=0)
    if candidate <= now_bj:
        candidate += timedelta(days=1)
    return candidate.timestamp()


def remember_remaining(state, remaining, now_ts=None):
    """Only counts observed on the same game day can feed the next opening."""
    if type(remaining) is int and remaining >= 0:
        state['last_observed_remaining'] = remaining
        state['remaining_game_day'] = beijing_game_day(now_ts)


def _is_lightweight_target(raw) -> bool:
    if not isinstance(raw, dict):
        return False
    if raw.get('capture_mode') == 'picker_lightweight':
        return True
    has_identity = any(raw.get(k) for k in ('variant_id', 'character_id', 'character_name'))
    has_score = type(raw.get('score')) is int and 0 < raw['score'] <= 999999
    return (not has_identity) and has_score and not raw.get('entry_id')


def _prepare_slot_with_meta(raw, *, source: str):
    if source not in ('own', 'friend'):
        raise ValueError('亲代来源仅支持自有或借用。')
    if _is_lightweight_target(raw):
        score = raw.get('score')
        if type(score) is not int or not (0 < score <= 999999):
            raise ValueError('轻量种马目标必须包含有效的评价分。')
        target = {
            'source': source,
            'score': score,
            'capture_mode': 'picker_lightweight',
        }
        if source == 'friend':
            owner = _norm_text(raw.get('owner_name'))
            if owner:
                target['owner_name'] = owner[:64]
        slot = raw.get('preferred_slot_index')
        if type(slot) is int and slot >= 0:
            target['preferred_slot_index'] = slot
        return target
    target = prepare_parent_target(raw, source=source)
    if source == 'friend':
        owner = _norm_text(raw.get('owner_name'))
        if owner:
            target['owner_name'] = owner[:64]
        slot = raw.get('preferred_slot_index')
        if type(slot) is int and slot >= 0:
            target['preferred_slot_index'] = slot
    return target


def _normalize_pair(raw, *, require_dual_own: bool = False, allow_right_only_fallback: bool = False):
    if raw is None or raw == {}:
        return None
    if not isinstance(raw, dict) or set(raw) - {'left', 'right'}:
        raise ValueError('亲代配置仅支持左、右两位。')
    result = {}
    for side in ('left', 'right'):
        slot_raw = raw.get(side)
        if slot_raw in (None, {}):
            continue
        if not isinstance(slot_raw, dict):
            raise ValueError('种马选择需填写成品信息。')
        source = slot_raw.get('source', 'own')
        if side == 'left' and source != 'own':
            raise ValueError('左侧种马必须为自有，好友借用请选择右侧。')
        if require_dual_own and source != 'own':
            raise ValueError('备用亲代方案的两匹都必须为自有种马。')
        result[side] = _prepare_slot_with_meta(slot_raw, source=source)
    if not result:
        return None
    if require_dual_own:
        if allow_right_only_fallback and set(result) == {'right'}:
            return result
        if set(result) != {'left', 'right'}:
            raise ValueError('备用亲代方案必须同时指定左、右两匹自有种马。')
        left, right = result['left'], result['right']
        if left.get('entry_id') and left.get('entry_id') == right.get('entry_id'):
            raise ValueError('备用亲代方案的左右两位不能是同一匹自有种马。')
        if (left.get('capture_mode') == 'picker_lightweight'
                and right.get('capture_mode') == 'picker_lightweight'
                and left.get('score') == right.get('score')
                and left.get('preferred_slot_index') is not None
                and left.get('preferred_slot_index') == right.get('preferred_slot_index')):
            raise ValueError('备用亲代方案的左右两位不能是同一匹自有种马。')
    return result


def normalize_parent_rotation(value):
    """Normalize optional parent rotation config. None/'current' preserves legacy behavior."""
    if value is None or value == {}:
        return None
    if not isinstance(value, dict):
        raise ValueError('亲代轮换配置格式无效。')
    if value.get('enabled') is False:
        return None
    mode = value.get('mode', 'current')
    if mode not in MODES:
        raise ValueError(f'不支持的亲代轮换模式：{mode}')
    if mode == 'current':
        return None

    primary = _normalize_pair(value.get('primary'), require_dual_own=False)
    allow_right_only = (
        mode == 'borrow_then_own_resume'
        and isinstance(primary, dict)
        and isinstance(primary.get('left'), dict)
        and primary['left'].get('source') == 'own'
    )
    raw_fallback = value.get('fallback')
    if mode in ('borrow_wait_refresh', 'borrow_then_pause'):
        raw_fallback = None
    if allow_right_only and isinstance(raw_fallback, dict) and raw_fallback.get('left') in (None, {}) and raw_fallback.get('right'):
        raw_fallback = {'left': deepcopy(primary['left']), 'right': raw_fallback['right']}
    fallback = _normalize_pair(raw_fallback, require_dual_own=True, allow_right_only_fallback=False)

    if mode == 'own_only':
        if fallback is None:
            if not (primary and set(primary) == {'left', 'right'}
                    and primary['left']['source'] == 'own'
                    and primary['right']['source'] == 'own'):
                raise ValueError('固定双自出模式需指定两匹自有种马。')
            fallback = deepcopy(primary)
        result = {
            'mode': mode,
            'fallback': fallback,
            'fallback_on_borrow_missing': False,
        }
        if primary is not None:
            result['primary'] = primary
        return result

    if not primary or 'right' not in primary or primary['right'].get('source') != 'friend':
        raise ValueError('借用轮换模式必须在主方案右侧指定借用种马。')
    if mode == 'borrow_then_own_resume' and fallback is None:
        raise ValueError('借完双自出次日恢复模式必须配置双自出备用方案。')

    default_missing_fallback = mode == 'borrow_then_own_resume'
    missing_flag = value.get('fallback_on_borrow_missing', default_missing_fallback)
    if type(missing_flag) is not bool:
        raise ValueError('借用失效是否切备用的开关无效。')

    preferred_role = value.get('preferred_role')
    if preferred_role not in (None, 'primary', 'fallback'):
        raise ValueError('亲代优先切换槽位无效。')

    result = {
        'mode': mode,
        'primary': primary,
        'fallback_on_borrow_missing': bool(missing_flag and fallback is not None),
    }
    if fallback is not None:
        result['fallback'] = fallback
    if mode == 'borrow_then_own_resume' and preferred_role == 'fallback' and fallback is not None:
        result['preferred_role'] = 'fallback'
    return result


def parse_borrow_remaining(text_or_tokens) -> int | None:
    """Parse any visible remaining daily borrow count without hardcoding 15."""
    if isinstance(text_or_tokens, str):
        joined = _norm_text(text_or_tokens)
    elif isinstance(text_or_tokens, (list, tuple)):
        parts = []
        for item in text_or_tokens:
            if isinstance(item, dict):
                if item.get('confidence', 1.0) >= 0.75:
                    parts.append(_norm_text(item.get('text', '')))
            elif isinstance(item, str):
                parts.append(_norm_text(item))
        joined = ''.join(parts)
    else:
        return None
    if not joined:
        return None
    for pat in _EXHAUSTED_PATTERNS:
        if pat.search(joined):
            return 0
    for pat in _REMAINING_PATTERNS:
        match = pat.search(joined)
        if match:
            return int(match.group(1))
    return None


def _row_matches_target(target: dict, row: dict) -> bool:
    """Require all explicitly specified identifying attributes to agree."""
    if row.get('requires_follow') or row.get('requires_purchase'):
        return False
    # Owner name check when configured
    target_owner = _norm_text(target.get('owner_name'))
    if target_owner:
        row_owner = _norm_text(row.get('owner_name'))
        if not row_owner or row_owner != target_owner:
            return False
    # Horse identity + score + factors check via existing parent_identity helper
    if target.get('variant_id') or target.get('character_id') or target.get('character_name'):
        if target.get('variant_id'):
            row_vid = str(row.get('variant_id') or '')
            if not row_vid or row_vid != str(target['variant_id']):
                return False
        elif target.get('character_id'):
            row_cid = str(row.get('character_id') or '')
            if not row_cid or row_cid != str(target['character_id']):
                return False
        else:
            row_name = _norm_text(row.get('character_name'))
            if not row_name or row_name != _norm_text(target.get('character_name')):
                return False
    if target.get('score') is not None:
        if row.get('score') is None or int(row['score']) != int(target['score']):
            return False
    if target.get('factors'):
        row_factors = row.get('factors') or []
        row_keys = {(f.get('factor_key'), f.get('stars')) for f in row_factors if isinstance(f, dict)}
        for tf in target['factors']:
            if not isinstance(tf, dict):
                continue
            key = tf.get('factor_key')
            stars = tf.get('stars')
            if stars is not None:
                if (key, stars) not in row_keys:
                    return False
            elif not any(rk == key for rk, _ in row_keys):
                return False
    # Delegate final tie/conflict semantics to shared select_parent when source matches
    if row.get('source', 'friend') != target.get('source', 'friend'):
        return False
    return True


def match_borrowed_candidate(
    target: dict,
    visible_rows: list[dict],
    *,
    preferred_index: int | None = None,
    list_state: str = 'ready',
    remaining: int | None = None,
) -> dict:
    """Distinguish same-slot, shifted, ambiguous, rep-changed, missing, loading, and exhausted."""
    if remaining == 0:
        return {'status': 'borrow_exhausted', 'remaining': 0}
    if list_state in ('loading', 'filtered', 'unreadable'):
        return {'status': 'list_loading_or_filtered', 'detail': list_state}

    rows = [r for r in (visible_rows or []) if isinstance(r, dict)]
    if preferred_index is None:
        preferred_index = target.get('preferred_slot_index')

    matches = [r for r in rows if _row_matches_target(target, r)]
    # Also guard via shared select_parent when multiple candidates share costume/score
    if len(matches) == 1:
        hit = matches[0]
        hit_index = hit.get('index')
        if preferred_index is not None and hit_index != preferred_index:
            return {'status': 'matched_shifted', 'index': hit_index, 'row': hit}
        return {'status': 'matched_same_slot', 'index': hit_index, 'row': hit}
    if len(matches) > 1:
        # Try shared select_parent to see if it can uniquely disambiguate
        verdict = select_parent(target, matches)
        if verdict.get('status') == 'matched':
            hit = matches[verdict['index']]
            hit_index = hit.get('index')
            status = ('matched_shifted' if preferred_index is not None and hit_index != preferred_index
                      else 'matched_same_slot')
            return {'status': status, 'index': hit_index, 'row': hit}
        return {'status': 'ambiguous_conflict', 'indices': [m.get('index') for m in matches]}

    target_owner = _norm_text(target.get('owner_name'))
    if target_owner:
        owner_rows = [r for r in rows if _norm_text(r.get('owner_name')) == target_owner]
        if owner_rows:
            return {'status': 'owner_changed_rep', 'owner_indices': [r.get('index') for r in owner_rows]}

    if list_state == 'complete':
        return {'status': 'unfollowed_or_missing'}
    return {'status': 'list_loading_or_filtered', 'detail': 'incomplete_scan'}


def make_rotation_state(config: dict, now_ts: float | None = None) -> dict:
    """Create initial JSON-serializable rotation state."""
    preferred = None
    right = (config.get('primary') or {}).get('right') or {}
    if type(right.get('preferred_slot_index')) is int:
        preferred = right['preferred_slot_index']
    return {
        'mode': config['mode'],
        'active_role': 'fallback' if (config['mode'] == 'own_only' or (config.get('preferred_role') == 'fallback' and config.get('fallback'))) else 'primary',
        'exhausted_game_day': None,
        'last_observed_remaining': None,
        'waiting_refresh_until': None,
        'waiting_refresh_game_day': None,
        'preferred_friend_index': preferred,
        'last_verified_role': None,
        'notified_keys': [],
        'transitions': [],
    }


def _notify_once(state: dict, key: str) -> bool:
    keys = state.setdefault('notified_keys', [])
    if key in keys:
        return False
    keys.append(key)
    return True


def _record_transition(state: dict, *, day: str, role: str, reason: str) -> None:
    history = state.setdefault('transitions', [])
    history.append({'game_day': day, 'role': role, 'reason': reason})
    if len(history) > 50:
        del history[:-50]


def resolve_next_run(
    config: dict,
    state: dict,
    *,
    now_ts: float | None = None,
    observed_remaining: int | None = None,
    friend_match: dict | None = None,
) -> dict:
    """Decide the parent selection (or pause/wait) for the NEXT run only."""
    ts = time.time() if now_ts is None else float(now_ts)
    today = beijing_game_day(ts)

    # Beijing 05:00 rollover clears prior-day exhaustion & wait flags cleanly.
    restored = False
    if state.get('remaining_game_day') and state['remaining_game_day'] != today:
        state['last_observed_remaining'] = None
        state['remaining_game_day'] = None
    if state.get('exhausted_game_day') and state['exhausted_game_day'] < today:
        state['exhausted_game_day'] = None
        state['last_observed_remaining'] = None
        state['last_verified_role'] = None
        restored = True
    if state.get('waiting_refresh_game_day') and state['waiting_refresh_game_day'] < today:
        state['waiting_refresh_game_day'] = None
        state['waiting_refresh_until'] = None
        state['last_verified_role'] = None
        restored = True

    mode = config['mode']
    if mode == 'own_only':
        if state.get('active_role') != 'fallback':
            state['last_verified_role'] = None
        state['active_role'] = 'fallback'
        return {
            'action': 'use_fallback',
            'role': 'fallback',
            'selection': deepcopy(config['fallback']),
            'reason': 'own_only',
            'notify': False,
        }
    if config.get('preferred_role') == 'fallback' and config.get('fallback'):
        if state.get('active_role') != 'fallback':
            state['last_verified_role'] = None
        state['active_role'] = 'fallback'
        return {
            'action': 'use_fallback',
            'role': 'fallback',
            'selection': deepcopy(config['fallback']),
            'reason': 'manual_fallback_selected',
            'notify': False,
            'message': '面板已切换至备用自有种马 C，本局使用双自出。',
        }

    # Check if newly observed exhausted or already exhausted today.
    remember_remaining(state, observed_remaining, ts)
    match_status = (friend_match or {}).get('status')
    exhausted = (
        observed_remaining == 0
        or match_status == 'borrow_exhausted'
        or state.get('exhausted_game_day') == today
    )
    if exhausted:
        state['exhausted_game_day'] = today
        state['last_observed_remaining'] = 0
        if mode == 'borrow_then_own_resume':
            if state.get('active_role') != 'fallback':
                state['last_verified_role'] = None
            state['active_role'] = 'fallback'
            notify = _notify_once(state, f'{today}:exhausted_fallback')
            _record_transition(state, day=today, role='fallback', reason='exhausted_fallback')
            return {
                'action': 'use_fallback',
                'role': 'fallback',
                'selection': deepcopy(config['fallback']),
                'reason': 'exhausted_fallback',
                'notify': notify,
                'message': '今日借用次数已用完，本局起切换为双自出备用方案，次日 05:00 后恢复借用。',
            }
        if mode == 'borrow_wait_refresh':
            resume_at = next_beijing_refresh_ts(ts)
            state['waiting_refresh_until'] = resume_at
            state['waiting_refresh_game_day'] = today
            state['active_role'] = 'waiting_refresh'
            notify = _notify_once(state, f'{today}:exhausted_wait_refresh')
            _record_transition(state, day=today, role='waiting_refresh', reason='exhausted_wait_refresh')
            return {
                'action': 'wait_refresh',
                'role': 'waiting_refresh',
                'selection': None,
                'resume_after_ts': resume_at,
                'reason': 'exhausted_wait_refresh',
                'notify': notify,
                'message': '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。',
            }
        state['active_role'] = 'paused'
        notify = _notify_once(state, f'{today}:exhausted_pause')
        _record_transition(state, day=today, role='paused', reason='exhausted_pause')
        return {
            'action': 'pause',
            'role': 'paused',
            'selection': None,
            'reason': 'exhausted_pause',
            'notify': notify,
            'message': '今日借用次数已用完，已暂停等待处理。',
        }

    if match_status in ('owner_changed_rep', 'unfollowed_or_missing'):
        # Never treat missing/changed rep as daily borrow exhaustion.
        notify = _notify_once(state, f'{today}:{match_status}')
        label = '好友已更换代表种马' if match_status == 'owner_changed_rep' else '未在借用列表中找到指定种马（可能已掉关注）'
        if mode == 'borrow_then_own_resume' and config.get('fallback_on_borrow_missing') and config.get('fallback'):
            state['active_role'] = 'fallback'
            _record_transition(state, day=today, role='fallback', reason=f'borrow_{match_status}_fallback')
            return {
                'action': 'use_fallback',
                'role': 'fallback',
                'selection': deepcopy(config['fallback']),
                'reason': f'borrow_{match_status}_fallback',
                'notify': notify,
                'message': f'{label}（未记为次数用完），本局改用双自出备用方案。',
            }
        state['active_role'] = 'paused'
        _record_transition(state, day=today, role='paused', reason=f'borrow_{match_status}')
        return {
            'action': 'pause',
            'role': 'paused',
            'selection': None,
            'reason': f'borrow_{match_status}',
            'notify': notify,
            'message': f'{label}（未记为次数用完），请核对后继续。',
        }

    if match_status in ('ambiguous_conflict', 'list_loading_or_filtered'):
        # Ambiguous or unreadable screens must never trigger fallback or mark exhaustion.
        notify = _notify_once(state, f'{today}:{match_status}')
        return {
            'action': 'wait' if match_status == 'list_loading_or_filtered' else 'pause',
            'role': state.get('active_role', 'primary'),
            'selection': None,
            'reason': f'borrow_{match_status}',
            'notify': notify,
            'message': '借用列表仍在加载或被筛选隐藏，暂不切换方案。'
            if match_status == 'list_loading_or_filtered'
            else '借用列表存在同名/同分冲突，请手动确认。',
        }

    if match_status == 'matched_shifted' and type((friend_match or {}).get('index')) is int:
        state['preferred_friend_index'] = friend_match['index']
    elif match_status == 'matched_same_slot' and type((friend_match or {}).get('index')) is int:
        state['preferred_friend_index'] = friend_match['index']

    if state.get('active_role') != 'primary':
        state['last_verified_role'] = None
    state['active_role'] = 'primary'
    reason = 'restored_after_refresh' if restored else (match_status or 'primary_borrow')
    if restored:
        _record_transition(state, day=today, role='primary', reason='restored_after_refresh')
    return {
        'action': 'use_primary',
        'role': 'primary',
        'selection': deepcopy(config['primary']),
        'reason': reason,
        'notify': restored,
        'message': '已过北京时间 05:00 刷新，下一局尝试恢复指定借用种马。' if restored else '',
    }


def record_run_borrow_outcome(
    state: dict,
    *,
    now_ts: float | None = None,
    used_borrow: bool,
    observed_remaining_after: int | None = None,
) -> dict:
    """Record actual borrow outcome after a run completes (never alters the running career)."""
    ts = time.time() if now_ts is None else float(now_ts)
    today = beijing_game_day(ts)
    if type(observed_remaining_after) is int and observed_remaining_after >= 0:
        remember_remaining(state, observed_remaining_after, ts)
        if observed_remaining_after == 0 and used_borrow:
            state['exhausted_game_day'] = today
    return state


def can_resume_waiting_batch(
    state: dict | None,
    batch: dict,
    *,
    now_ts: float | None = None,
    paused: bool = False,
    connected: bool = True,
    has_unfinished_run: bool = False,
) -> tuple[bool, str]:
    """Validate whether a waiting-refresh batch may resume without duplicating runs."""
    if not state or not state.get('waiting_refresh_until'):
        return False, 'not_waiting_refresh'
    if paused:
        return False, 'operator_paused'
    if not connected:
        return False, 'device_disconnected'
    if has_unfinished_run:
        return False, 'unfinished_run_present'
    stopped_after = batch.get('stopped_after')
    if type(stopped_after) is int and 0 < stopped_after == batch.get('completed'):
        return False, 'stopped_after_current'
    if batch.get('completed', 0) >= batch.get('max_careers', 0):
        return False, 'batch_already_completed'
    ts = time.time() if now_ts is None else float(now_ts)
    if ts < float(state['waiting_refresh_until']):
        return False, 'before_refresh_time'
    if state.get('waiting_refresh_game_day') and beijing_game_day(ts) <= state['waiting_refresh_game_day']:
        return False, 'same_game_day'
    return True, 'ready_to_resume'
