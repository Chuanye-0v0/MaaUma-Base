"""Ordinary UAF start using the selected trainee, own parents and in-game deck."""
from difflib import SequenceMatcher
import re
from ..career_runtime.portrait import opening_tp_cost, friend_borrow_dialog
from ..auto_trainer.parent_rotation import remember_remaining
from ..career_runtime.screen import bright_green, continue_career_modal_point, home_portal, sibling_home_tab_portal
from .device import Hold,vivid


def _alnum_cjk(text):
    return ''.join(re.findall(r'[0-9a-z\u4e00-\u9fff]+', str(text or '').lower()))


def final_trainee_matches(p, plan):
    if not (p.has('^最终确认$', 0, 114) and p.has('普通养成', 180, 260) and bright_green(p.im, 162, 215)):
        return False
    labels_band = [s for s, _, y in p.labels if 260 <= y <= 455]
    band_key = _alnum_cjk(''.join(labels_band))
    name_key = _alnum_cjk(plan.get('name'))
    if not name_key or name_key not in band_key:
        return False
    outfit_key = _alnum_cjk(plan.get('outfit'))
    if outfit_key:
        return outfit_key in band_key or any(
            SequenceMatcher(None, outfit_key, _alnum_cjk(lbl)).ratio() >= 0.75
            for lbl in labels_band if _alnum_cjk(lbl)
        )
    return True


def ready_to_spend(p, plan):
    """Only the standard UAF final entry, never double-reward, refill or rentals."""
    if not (p.has('^最终确认$',0,112) and p.has(r'U\.?A\.?F\.?READYGO|运动员闪耀',90,206)
            and p.has('普通养成',180,260) and bright_green(p.im,162,215)
            and p.has(re.escape(plan['name']),290,443) and p.has('^开始养成!?$',1120,1235,392)
            and bright_green(p.im,517,1181)):
        return False
    from ..career_runtime.tp import is_tp_prompt
    if p.has(r'宝石|购买|支付|回复训练值|训练值不足|确认放弃|使用道具') or is_tp_prompt(p):
        return False
    if vivid(p.im,(49,929,106,985),23,86) > .012:
        return False
    price = opening_tp_cost(p)
    return bool(price in (15,30) and price <= plan.get('tp_limit',30))


def auto_plan_dismiss_action(p):
    """Dismiss the game's built-in auto-plan prompt/modal in any lifecycle phase."""
    if p.has('读取确认', 310, 480) and p.has('参赛计划') and (pos := p.point('^取消$', 760, 915, 25, 360)):
        return 'cancel-auto-plan', pos
    if p.has('^参赛计划$', 0, 114) and p.has('我的参赛计划', 1000, 1145) and (pos := p.point('^关闭$', 1110, 1260, 190, 530)):
        return 'close-auto-plan', pos
    return None


def normal_tab_action(p):
    """The built-in trainer remembers its tab between careers."""
    if not (p.has('^最终确认$',0,114) and p.has(r'U\.?A\.?F\.?READYGO|运动员闪耀',90,206)):
        return False
    if bright_green(p.im,162,215) or p.has('^开始养成!?$',1120,1250,392):
        return False
    auto = p.has('自主训练养成开始',1100,1255,355)
    return bool((p.has('普通养成',180,260) or auto)
                and (bright_green(p.im,530,215) or auto))


def opening_uses_explicit_parents(plan, state=None):
    """True when the plan or active rotation requires explicit parents instead of auto-select."""
    if isinstance(state, dict) and state.get('active_parent_selection'):
        return True
    if not isinstance(plan, dict):
        return False
    return bool(plan.get('parent_rotation') or plan.get('parent_selection'))


_PICKER_GRID_COLS = (88, 222, 356, 490, 625)


def borrow_list_visible(p):
    """True on the real CN parent chooser list (2-tab 50/50 or 3-tab with 活动)."""
    has_cn_tabs = bool(p.has('优俊少女名人堂|名人堂', 615, 695) and p.has('^借用$', 615, 695))
    has_legacy_tabs = bool(p.has('自有', 80, 340) and p.has('借用', 80, 340))
    has_toolbar = bool(p.has('显示因子|筛选|登记日|评价分|升序|降序', 955, 1035) and p.has('^确定$', 1040, 1118))
    has_toast = bool(p.has('今日无剩余借用次数|今日剩余借用次数', 220, 720) and not p.has('第1人|第2人', 625, 700))
    return has_cn_tabs or has_legacy_tabs or has_toolbar or has_toast


def inheritance_summary_visible(p):
    if borrow_list_visible(p):
        return False
    return bool(p.has('选择继承优俊少女|契合度', 136, 218) and p.has('因子一览', 1020, 1130))


def parent_picker_tab_point(p, tab):
    """Dynamically locate the 'own' or 'borrow' tab center in y=620..695 (handles 2-tab 50/50 and 3-tab)."""
    if tab == 'own':
        return p.point('优俊少女名人堂|名人堂|^自有$', 620, 695)
    if tab == 'borrow':
        return p.point('^借用$', 620, 695)
    return None


def active_parent_picker_tab(p):
    """Detect which parent picker tab is currently active via bright_green at its OCR center."""
    if getattr(p, 'im', None) is None:
        return None
    for tab in ('own', 'borrow'):
        pos = parent_picker_tab_point(p, tab)
        if pos and bright_green(p.im, *pos):
            return tab
    ev_pos = p.point('^活动$', 620, 695)
    if ev_pos and bright_green(p.im, *ev_pos):
        return 'event'
    return None


def picker_factors_toggle_point(p):
    """Return tap point for bottom-left '显示因子' button when it is ON (hiding scores), else None."""
    labels = getattr(p, 'labels', ()) or ()
    toolbar = [s for s, x, y in labels if x <= 260 and 955 <= y <= 1035]
    joined = ''.join(toolbar)
    point_fn = getattr(p, 'point', None)
    pos = point_fn('显示因子', 955, 1035, 0, 260) if callable(point_fn) else None
    if '显示因子' not in joined and pos is None:
        return None
    if re.search(r'显示因子.*关', joined) and '开' not in joined:
        return None
    if re.search(r'显示因子.*开', joined):
        return pos or (115, 991)
    im = getattr(p, 'im', None)
    if im is not None:
        check_x = min(215, (pos[0] + 75) if pos else 180)
        check_y = pos[1] if pos else 991
        if (pos and bright_green(im, *pos)) or bright_green(im, check_x, check_y) or bright_green(im, 180, 991):
            return pos or (115, 991)
    return None


def _picker_grid_sig(p):
    """Return a compact quantized signature of the visible parent card grid for bottom-of-list detection."""
    im = getattr(p, 'im', None)
    if im is None or getattr(im, 'shape', (0, 0))[:2] != (1280, 720):
        return None
    import cv2
    crop = im[705:965, 30:690]
    if crop.size == 0:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (16, 8), interpolation=cv2.INTER_AREA) // 16
    return small.tobytes().hex()


def _borrow_summary_sig(p):
    """Compare the fixed portraits only. TP, moving characters and HUD are unrelated."""
    im = getattr(p, 'im', None)
    if getattr(im, 'shape', None) != (1280, 720, 3):
        return None
    import cv2
    badge = im[824:843, 408:505]
    # The second parent's pink 出借 badge remains present on the summary.
    pink = cv2.inRange(badge, (120,65,210), (210,150,255))
    if not (p.has('出借', 808, 861, 370, 565) or cv2.countNonZero(pink) > .35 * pink.size):
        return None
    patches = []
    for x in (0, 340):
        for left, top, right, bottom in ((54,707,181,823), (238,665,327,759), (238,778,327,870)):
            tile = cv2.resize(im[top:bottom, x+left:x+right], (8,8), interpolation=cv2.INTER_AREA)
            if tile.std() < 12:
                return None
            patches.append(tile.tobytes().hex())
    return patches


def _same_borrow_summary(previous, current):
    if not (isinstance(previous, list) and isinstance(current, list) and len(previous)==len(current)==6):
        return False
    import numpy as np
    for old, new in zip(previous, current):
        if not isinstance(old, str) or not re.fullmatch('[0-9a-f]{384}', old):
            return False
        a, b = (np.frombuffer(bytes.fromhex(item), dtype=np.uint8) for item in (old, new))
        if np.abs(a.astype(np.int16) - b).mean() > 6:
            return False
    return True


def parse_picker_borrow_remaining(p):
    """Parse remaining daily borrow count from picker screen, ignoring top TP/RP bar (y < 140)."""
    from ..auto_trainer.parent_rotation import parse_borrow_remaining
    labels = getattr(p, 'labels', ()) or ()
    if not labels:
        return parse_borrow_remaining(getattr(p, 'text', '') or '')
    # Toast: 今日无剩余借用次数
    toast_text = ''.join(s for s, _, y in labels if 580 <= y <= 720)
    if '今日无剩余借用次数' in toast_text:
        return 0
    # Right panel: 今日剩余借用次数 / 0/15 or 1/15 (x >= 480, y=350..445)
    panel_text = ''.join(s for s, x, y in labels if x >= 480 and 350 <= y <= 445)
    rem = parse_borrow_remaining(panel_text)
    if rem is not None:
        return rem
    # Red badge above 借用 tab: 剩余1次 (y=615..660)
    badge_text = ''.join(s for s, _, y in labels if 615 <= y <= 660)
    return parse_borrow_remaining(badge_text)


def extract_picker_grid_candidates(p):
    """Extract visible 5-column parent card scores and selected trainer name from the real CN picker."""
    labels = getattr(p, 'labels', ()) or ()
    if not labels:
        return []
    has_remove = any(s == '移除' and x < 160 and 720 <= y <= 830 for s, x, y in labels)
    # Right panel trainer name (shown when a borrowed card is highlighted)
    owner_name = ''
    owner_hits = [s.strip() for s, x, y in labels if x >= 500 and 334 <= y <= 372 and s.strip()]
    if owner_hits:
        owner_name = owner_hits[0]
    rows = []
    for s, x, y in labels:
        if not (740 <= y <= 1020):
            continue
        cleaned = s.replace(',', '').strip()
        if not cleaned.isdigit():
            continue
        score = int(cleaned)
        if score <= 0 or score > 999999:
            continue
        col = min(range(len(_PICKER_GRID_COLS)), key=lambda i: abs(_PICKER_GRID_COLS[i] - x))
        if abs(_PICKER_GRID_COLS[col] - x) > 55:
            continue
        if col == 0 and y < 865 and has_remove:
            continue
        rows.append({
            'index': col,
            'col': col,
            'score': score,
            'point': (_PICKER_GRID_COLS[col], max(715, int(y) - 65)),
            'owner_name': owner_name if owner_name else None,
            'source': 'friend' if active_parent_picker_tab(p) == 'borrow' else 'own',
        })
    return rows


def parse_selected_parent_from_picker(p, *, expected_source=None):
    """Read the currently green-ring-selected parent card from a 720x1280 picker frame (read-only)."""
    if not borrow_list_visible(p):
        return {
            'ok': False,
            'reason': 'picker_not_visible',
            'message': '请先在游戏里点进第 1 人或第 2 人的「更改」列表，并点中目标种马（头像出现绿圈）后再点读取。',
        }
    active_tab = active_parent_picker_tab(p)
    if expected_source == 'friend' and active_tab != 'borrow':
        return {
            'ok': False,
            'reason': 'wrong_tab',
            'message': '当前游戏不在「借用」页，请切到「借用」标签并点中好友种马后再读取。',
        }
    if expected_source == 'own' and active_tab != 'own':
        return {
            'ok': False,
            'reason': 'wrong_tab',
            'message': '当前游戏不在「优俊少女名人堂」页，请切到「优俊少女名人堂」并点中自有种马后再读取。',
        }
    im = getattr(p, 'im', None)
    if im is None or getattr(im, 'size', 0) == 0:
        return {
            'ok': False,
            'reason': 'empty_frame',
            'message': '未能取得有效截图，请稍后重试。',
        }
    import base64
    import cv2
    import numpy as np

    labels = getattr(p, 'labels', ()) or ()
    has_remove = any(s == '移除' and x < 160 and 720 <= y <= 830 for s, x, y in labels)
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    gmask = (hsv[:, :, 0] >= 30) & (hsv[:, :, 0] <= 80) & (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 160)
    h, w = im.shape[:2]

    best = None
    win_h = 125
    y_min = max(0, 690)
    y_max = min(h, 985)
    for col, cx in enumerate(_PICKER_GRID_COLS):
        lx0, lx1 = max(0, cx - 68), max(0, cx - 40)
        rx0, rx1 = min(w, cx + 40), min(w, cx + 68)
        if lx1 <= lx0 or rx1 <= rx0:
            continue
        for y0 in range(y_min, max(y_min, y_max - win_h) + 1, 5):
            if col == 0 and has_remove and y0 < 835:
                continue
            y1 = min(h, y0 + win_h)
            lr = float(gmask[y0:y1, lx0:lx1].mean())
            rr = float(gmask[y0:y1, rx0:rx1].mean())
            if lr >= 0.04 and rr >= 0.04:
                rank = min(lr, rr) + 0.5 * (lr + rr)
                if best is None or rank > best[0]:
                    best = (rank, col, cx, lx0, lx1, rx0, rx1, y0, y1)

    if best is None:
        return {
            'ok': False,
            'reason': 'no_card_selected',
            'message': '未检测到已选中的种马，请先在游戏列表中点一下目标种马（头像周围出现绿圈）后再读取。',
        }

    _, col, cx, lx0, lx1, rx0, rx1, best_y0, best_y1 = best
    ring_rows = gmask[best_y0:best_y1, lx0:lx1].any(axis=1) | gmask[best_y0:best_y1, rx0:rx1].any(axis=1)
    ring_ys = np.flatnonzero(ring_rows) + best_y0
    if ring_ys.size > 0:
        ring_cy = int((ring_ys[0] + ring_ys[-1]) // 2)
        ring_bottom = int(ring_ys[-1])
    else:
        ring_cy = int((best_y0 + best_y1) // 2)
        ring_bottom = best_y1
    row_idx = 0 if ring_cy < 860 else 1

    score_candidates = []
    score_y_lo = ring_bottom - 12
    score_y_hi = min(1040, ring_bottom + 46)
    target_y = ring_bottom + 14
    for s, x, y in labels:
        if not (score_y_lo <= y <= score_y_hi) or abs(x - cx) > 55:
            continue
        cleaned = s.replace(',', '').strip()
        if cleaned.isdigit():
            val = int(cleaned)
            if 0 < val <= 999999:
                score_candidates.append((abs(y - target_y), val))
    score = min(score_candidates, key=lambda item: item[0])[1] if score_candidates else None
    if score is None:
        if picker_factors_toggle_point(p) is not None:
            return {
                'ok': False,
                'reason': 'factors_display_on',
                'message': '检测到游戏开启了「显示因子 开」，评价分被遮挡；请先点一下左下角切到「显示因子 关」后再点读取。',
            }
        return {
            'ok': False,
            'reason': 'score_unreadable',
            'message': '已定位选中种马但未能读清评价分，请稍等动画稳定后重试。',
        }

    source = 'friend' if active_tab == 'borrow' else 'own'
    owner_name = ''
    if source == 'friend':
        owner_hits = [s.strip() for s, x, y in labels if x >= 500 and 334 <= y <= 372 and s.strip()]
        if owner_hits:
            owner_name = owner_hits[0][:64]
    remaining = parse_picker_borrow_remaining(p) if source == 'friend' else None
    slot_index = row_idx * 5 + col

    crop = im[max(0, ring_cy - 60):min(h, ring_cy + 60), max(0, cx - 60):min(w, cx + 60)]
    portrait_b64 = ''
    if crop.size > 0:
        thumb = cv2.resize(crop, (96, 96), interpolation=cv2.INTER_AREA)
        ok_enc, buf = cv2.imencode('.png', thumb)
        if ok_enc:
            portrait_b64 = base64.b64encode(buf.tobytes()).decode('ascii')

    target = {
        'source': source,
        'score': score,
        'preferred_slot_index': slot_index,
        'capture_mode': 'picker_lightweight',
    }
    if source == 'friend' and owner_name:
        target['owner_name'] = owner_name

    if source == 'friend' and owner_name:
        label = f'好友「{owner_name}」· {score:,} 分'
    elif source == 'friend':
        label = f'借用种马 · {score:,} 分'
    else:
        label = f'自有种马 · {score:,} 分'

    return {
        'ok': True,
        'target': target,
        'label': label,
        'remaining': remaining,
        'portrait_png_base64': portrait_b64,
    }


def active_parent_pair(plan, state=None):
    """Return the parent pair currently in effect (fallback if switched, else primary)."""
    if isinstance(state, dict) and state.get('active_parent_selection'):
        return state['active_parent_selection']
    cfg = (plan or {}).get('parent_rotation')
    if not cfg:
        return None
    rot_state = (state or {}).get('parent_rotation_state') or {}
    if cfg.get('mode') == 'own_only' or rot_state.get('active_role') == 'fallback':
        return cfg.get('fallback')
    return cfg.get('primary')


def verify_current_parent_match(plan, state):
    """Populate state['parent_rotation_match'] from structured observed_parents when available."""
    if not isinstance(state, dict):
        return None
    pair = active_parent_pair(plan, state)
    observed = state.get('observed_parents')
    if not isinstance(pair, dict) or not isinstance(observed, dict):
        return state.get('parent_rotation_match')
    from ..auto_trainer.parent_identity import match_parent
    sides = [side for side in ('left', 'right') if isinstance(pair.get(side), dict)]
    if not sides:
        return state.get('parent_rotation_match')
    verdicts = [match_parent(pair[side], observed.get(side), require_score=False) for side in sides]
    if all(v == 'match' for v in verdicts):
        state['parent_rotation_match'] = 'matched'
    elif any(v == 'mismatch' for v in verdicts):
        state['parent_rotation_match'] = 'mismatch'
    else:
        state['parent_rotation_match'] = 'unverified'
    return state['parent_rotation_match']


def evaluate_borrow_list_frame(p, plan, state, *, now_ts=None):
    """Observe and drive the real CN parent chooser list (supports 2-tab 50/50 and 3-tab)."""
    cfg = (plan or {}).get('parent_rotation')
    if not cfg or not borrow_list_visible(p):
        return None
    from ..auto_trainer.parent_rotation import (
        _norm_text, make_rotation_state, match_borrowed_candidate, resolve_next_run,
    )
    remaining = parse_picker_borrow_remaining(p)
    rot_state = state.setdefault('parent_rotation_state', make_rotation_state(cfg, now_ts=now_ts))
    if friend_borrow_dialog(p, plan, state):
        return dict(action='wait', reason='borrow_confirm_modal_settling',
                    message='等待借用确认弹窗动画稳定。', remaining=remaining)
    if p.has('宝石|购买|支付|借用确认|确认借用|是否借用|是否租借'):
        return dict(action='pause', reason='parent_spend_prompt_unverified',
                    message='借用列表出现未授权的借用或支付提示，已停止操作。', remaining=remaining)
    active_tab = active_parent_picker_tab(p)
    if state.get('parent_picking_slot') == 'left':
        left_target = (cfg.get('primary') or {}).get('left') or (cfg.get('fallback') or {}).get('left')
        if active_tab != 'own':
            pos = parent_picker_tab_point(p, 'own')
            if pos:
                return dict(action='switch_tab', tab='own', point=pos, reason='switch_to_own_tab_left',
                            remaining=remaining, message='正在切换至「优俊少女名人堂」选择固定自有种马 A。')
        toggle_pt = picker_factors_toggle_point(p)
        if toggle_pt is not None:
            return dict(action='toggle_factors_off', point=toggle_pt, reason='hide_factors_for_scores',
                        remaining=remaining, message='当前开启了「显示因子 开」，正在切到「显示因子 关」以识别评价分。')
        if left_target and left_target.get('score') is not None:
            candidates = extract_picker_grid_candidates(p)
            score_hits = [c for c in candidates if c['score'] == int(left_target['score'])]
            if len(score_hits) == 1:
                confirm_pos = p.point('^确定$', 1040, 1118) or (356, 1078)
                back_pos = p.point('^返回$', 1040, 1118) or (115, 1078)
                im = getattr(p, 'im', None)
                if state.get('parent_fallback_card_tapped') and im is not None:
                    if bright_green(im, *confirm_pos):
                        return dict(action='confirm_parent_card', slot='left', point=confirm_pos,
                                    reason='confirm_left_own', remaining=remaining,
                                    message='确认固定自有种马 A。')
                    sel = parse_selected_parent_from_picker(p, expected_source='own')
                    if sel.get('ok') and sel['target'].get('score') == int(left_target['score']):
                        return dict(action='confirm_parent_card', slot='left', point=back_pos,
                                    reason='confirm_left_already_equipped', remaining=remaining,
                                    message='固定自有种马 A 已在槽位中，返回总览继续。')
                return dict(action='select_parent_card', slot='left', point=score_hits[0]['point'],
                            index=score_hits[0]['index'], reason='select_left_own', remaining=remaining,
                            message=f'已在名人堂定位固定自有种马 A（评分 {score_hits[0]["score"]}）。')
            if len(score_hits) == 0 and getattr(p, 'im', None) is not None:
                scrolls = int(state.get('parent_list_scrolls') or 0)
                sig = _picker_grid_sig(p)
                if scrolls < 14 and not (scrolls > 0 and sig and sig == state.get('parent_list_last_sig')):
                    return dict(action='scroll_parent_list', gesture=(360, 910, 360, 725, 480), sig=sig,
                                reason='scroll_search_left_own', remaining=remaining,
                                message=f'当前页未见固定自有种马 A（评分 {left_target["score"]}），正在向下滑动查找（第 {scrolls + 1} 次）。')
                return dict(action='list_observed', reason='left_slot_target_not_found', remaining=remaining,
                            message=f'已滑至列表底部，未找到固定自有种马 A（评分 {left_target["score"]}），请核对筛选条件后继续。')
        return dict(action='list_observed', reason='left_slot_own_tab_ready',
                    message='已进入「优俊少女名人堂」，请核对并选择固定自有种马 A 后继续。', remaining=remaining)
    if remaining == 0 and rot_state.get('active_role') != 'fallback':
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=0)
        return dict(dec, remaining=0)
    remember_remaining(rot_state, remaining, now_ts)

    want_fallback = (cfg.get('mode') == 'own_only' or rot_state.get('active_role') == 'fallback')
    if want_fallback:
        if active_tab != 'own':
            pos = parent_picker_tab_point(p, 'own')
            if pos:
                return dict(action='switch_tab', tab='own', point=pos, reason='switch_to_own_tab',
                            remaining=remaining, message='正在切换至「优俊少女名人堂」选择备用自有种马。')
        toggle_pt = picker_factors_toggle_point(p)
        if toggle_pt is not None:
            return dict(action='toggle_factors_off', point=toggle_pt, reason='hide_factors_for_scores',
                        remaining=remaining, message='当前开启了「显示因子 开」，正在切到「显示因子 关」以识别评价分。')
        fallback_target = (cfg.get('fallback') or {}).get('right')
        if fallback_target and fallback_target.get('score') is not None:
            candidates = extract_picker_grid_candidates(p)
            score_hits = [c for c in candidates if c['score'] == int(fallback_target['score'])]
            if len(score_hits) == 1:
                confirm_pos = p.point('^确定$', 1040, 1118) or (356, 1078)
                back_pos = p.point('^返回$', 1040, 1118) or (115, 1078)
                im = getattr(p, 'im', None)
                if state.get('parent_fallback_card_tapped') and im is not None:
                    if bright_green(im, *confirm_pos):
                        return dict(action='confirm_parent_card', point=confirm_pos, reason='confirm_fallback_own',
                                    remaining=remaining, message='确认备用自有种马。')
                    sel = parse_selected_parent_from_picker(p, expected_source='own')
                    if sel.get('ok') and sel['target'].get('score') == int(fallback_target['score']):
                        return dict(action='confirm_parent_card', point=back_pos,
                                    reason='confirm_fallback_already_equipped',
                                    remaining=remaining, message='备用自有种马已在槽位中，返回总览继续。')
                return dict(action='select_parent_card', point=score_hits[0]['point'], index=score_hits[0]['index'],
                            reason='select_fallback_own', remaining=remaining,
                            message=f'已在名人堂定位备用自有种马（评分 {score_hits[0]["score"]}）。')
            if len(score_hits) == 0 and getattr(p, 'im', None) is not None:
                scrolls = int(state.get('parent_list_scrolls') or 0)
                sig = _picker_grid_sig(p)
                if scrolls < 14 and not (scrolls > 0 and sig and sig == state.get('parent_list_last_sig')):
                    return dict(action='scroll_parent_list', gesture=(360, 910, 360, 725, 480), sig=sig,
                                reason='scroll_search_fallback_own', remaining=remaining,
                                message=f'当前页未见备用自有种马（评分 {fallback_target["score"]}），正在向下滑动查找（第 {scrolls + 1} 次）。')
                return dict(action='list_observed', reason='own_tab_target_not_found', remaining=remaining,
                            message=f'已滑至列表底部，未找到备用自有种马（评分 {fallback_target["score"]}），请核对筛选条件后继续。')
        return dict(action='list_observed', reason='own_tab_ready',
                    message='已进入「优俊少女名人堂」，请核对并选择备用自有种马后继续。', remaining=remaining)

    # Primary borrow flow
    if active_tab is not None and active_tab != 'borrow':
        pos = parent_picker_tab_point(p, 'borrow')
        if pos:
            return dict(action='switch_tab', tab='borrow', point=pos, reason='switch_to_borrow_tab',
                        remaining=remaining, message='正在切换至「借用」列表核对剩余次数与目标种马。')

    explicit_rows = state.get('observed_borrow_rows')
    if explicit_rows is None:
        toggle_pt = picker_factors_toggle_point(p)
        if toggle_pt is not None:
            return dict(action='toggle_factors_off', point=toggle_pt, reason='hide_factors_for_scores',
                        remaining=remaining, message='当前开启了「显示因子 开」，正在切到「显示因子 关」以识别评价分。')
    rows = explicit_rows if explicit_rows is not None else extract_picker_grid_candidates(p)
    target = (cfg.get('primary') or {}).get('right')
    if active_tab == 'borrow' and remaining is None and not state.get('parent_borrow_probed'):
        if rows:
            return dict(action='probe_borrow_card', point=rows[0]['point'],
                        reason='probe_borrow_remaining', remaining=remaining,
                        message='点选首张借用卡以核对今日剩余借用次数。')
    if (explicit_rows is not None or rows) and isinstance(rows, list) and target and rot_state.get('active_role') != 'fallback':
        if (explicit_rows is None and rows and target.get('score') is not None
                and target.get('owner_name')):
            score_hits = [r for r in rows if r.get('score') == int(target['score'])]
            norm_target_owner = _norm_text(target.get('owner_name'))
            panel_owner_matches = any(_norm_text(r.get('owner_name')) == norm_target_owner for r in score_hits)
            if score_hits and not panel_owner_matches:
                tried = [
                    tuple(x) for x in (state.get('parent_borrow_tried_points') or [])
                    if isinstance(x, (list, tuple)) and len(x) == 2
                ]
                for hit in score_hits:
                    tkey = (int(hit.get('col', 0)), int(hit['point'][1]) // 30)
                    if tkey not in tried:
                        return dict(
                            action='probe_borrow_card',
                            point=hit['point'],
                            tried_key=list(tkey),
                            reason='inspect_borrow_score_candidate',
                            remaining=remaining,
                            message=f'发现评分匹配的借用候选（评分 {hit["score"]}），正在点选核对训练员名称。',
                        )
        scrolls = int(state.get('parent_list_scrolls') or 0)
        sig = _picker_grid_sig(p) if (explicit_rows is None and getattr(p, 'im', None) is not None) else None
        at_bottom = bool(
            explicit_rows is None
            and getattr(p, 'im', None) is not None
            and (scrolls >= 14 or (scrolls > 0 and sig and sig == state.get('parent_list_last_sig')))
        )
        list_state = 'complete' if at_bottom else state.get('observed_borrow_list_state', 'ready')
        fm = match_borrowed_candidate(
            target, rows, preferred_index=rot_state.get('preferred_friend_index'),
            list_state=list_state, remaining=remaining,
        )
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=remaining, friend_match=fm)
        if fm['status'] in ('matched_same_slot', 'matched_shifted'):
            state['parent_rotation_match'] = 'matched'
            state['matched_borrow_index'] = fm.get('index')
            im = getattr(p, 'im', None)
            if state.get('parent_borrow_card_tapped') and im is not None:
                confirm_pos = p.point('^确定$', 1040, 1118) or (356, 1078)
                back_pos = p.point('^返回$', 1040, 1118) or (115, 1078)
                if bright_green(im, *confirm_pos):
                    return dict(dec, action='confirm_parent_card', point=confirm_pos,
                                index=fm.get('index'), remaining=remaining,
                                reason='confirm_borrow_card', message='确认目标好友种马。')
                sel = parse_selected_parent_from_picker(p, expected_source='friend')
                if (sel.get('ok') and target.get('score') is not None
                        and sel['target'].get('score') == int(target['score'])
                        and (not target.get('owner_name') or _norm_text(sel['target'].get('owner_name')) == _norm_text(target.get('owner_name')))):
                    return dict(dec, action='confirm_parent_card', point=back_pos,
                                index=fm.get('index'), remaining=remaining,
                                reason='confirm_borrow_already_equipped',
                                message='目标好友种马已在槽位中，返回总览继续。')
            return dict(dec, action='candidate_matched', index=fm.get('index'),
                        point=fm.get('row', {}).get('point'),
                        remaining=remaining, reason=fm['status'],
                        message=f'已在借用列表核对到目标好友种马（槽位 {fm.get("index")}）。')
        if explicit_rows is None and getattr(p, 'im', None) is not None and not at_bottom and fm['status'] in ('unfollowed_or_missing', 'owner_changed_rep', 'list_loading_or_filtered'):
            return dict(action='scroll_parent_list', gesture=(360, 910, 360, 725, 480), sig=sig,
                        reason='scroll_search_borrow_friend', remaining=remaining,
                        message=f'当前页未见目标好友种马（评分 {target.get("score")}），正在向下滑动查找（第 {scrolls + 1} 次）。')
        return dict(dec, remaining=remaining)
    return dict(action='list_observed', reason='borrow_list_ready',
                message=f'已识别借用列表（剩余借用 {remaining} 次），待核对目标候选。' if remaining is not None else '已识别借用列表，待核对剩余次数与目标候选。',
                remaining=remaining)


def _empty_slot_plus_point(p, side):
    """Locate the circular green '+' button inside an empty inheritance slot on 720x1280."""
    fallback = (112, 796) if side == 'left' else (451, 796)
    im = getattr(p, 'im', None)
    if im is None or getattr(im, 'shape', (0, 0))[:2] != (1280, 720):
        return fallback
    import cv2
    import numpy as np
    y0, y1 = 730, 855
    x0, x1 = (45, 180) if side == 'left' else (385, 520)
    roi = cv2.cvtColor(im[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    mask = (roi[:, :, 0] >= 30) & (roi[:, :, 0] <= 85) & (roi[:, :, 1] >= 110) & (roi[:, :, 2] >= 110)
    ys, xs = np.where(mask)
    if len(xs) >= 80:
        return (int(round(x0 + float(xs.mean()))), int(round(y0 + float(ys.mean()))))
    return fallback


def parent_rotation_opening_decision(p, plan, state, *, now_ts=None):
    """Evaluate inheritance summary screen for an active parent_rotation plan.

    Never treats empty slots as daily borrow exhaustion and opens slot 2 to
    verify the real remaining count on the borrow picker screen.
    """
    cfg = (plan or {}).get('parent_rotation')
    if not cfg or not inheritance_summary_visible(p):
        return None
    from ..auto_trainer.parent_rotation import make_rotation_state, parse_borrow_remaining, resolve_next_run
    remaining = parse_borrow_remaining(getattr(p, 'text', '') or '')
    changed = sum(s == '更改' and 860 < y < 922 for s, _, y in getattr(p, 'labels', ()))
    has_risk = bool(p.has('宝石|购买|支付'))
    rot_state = state.setdefault('parent_rotation_state', make_rotation_state(cfg, now_ts=now_ts))

    if remaining == 0 and rot_state.get('active_role') != 'fallback':
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=0)
        return dict(dec, remaining=0, changed=changed)
    if has_risk:
        return dict(action='pause', reason='parent_spend_prompt_unverified',
                    message='亲代页出现未授权的购买或支付提示，已停止操作。', remaining=remaining, changed=changed)
    match_status = verify_current_parent_match(plan, state)
    want_fallback = (cfg.get('mode') == 'own_only' or rot_state.get('active_role') == 'fallback')
    desired_role = 'fallback' if want_fallback else 'primary'
    if (changed == 2 and not p.has('请选择', 690, 855)
            and not p.has('已移除无法选择的继承优俊少女')):
        if not want_fallback and cfg.get('mode') == 'borrow_wait_refresh':
            remember_remaining(rot_state, remaining, now_ts)
            previous = rot_state.get('completed_borrow') or {}
            sig = _borrow_summary_sig(p)
            if (match_status is None and not state.get('active_parent_selection')
                    and not state.get('parent_picking_slot') and previous.get('summary_sig')):
                if _same_borrow_summary(previous['summary_sig'], sig):
                    return dict(action='continue', point=(360,1080), reason='completed_borrow_unchanged',
                                remaining=remaining, changed=changed, summary_sig=sig)
                # A missing badge or different portraits invalidate fast reuse.
                return dict(action='needs_verify_current', reason='verify_existing_parent',
                            remaining=remaining, changed=changed)
        else:
            sig = None
        if match_status == 'matched':
            return dict(action='continue', point=(360, 1080), reason='already_matched_keep',
                        remaining=remaining, changed=changed, summary_sig=sig)
        if (match_status != 'mismatch'
                and rot_state.get('last_verified_role') == desired_role
                and (want_fallback
                     or (rot_state.get('last_observed_remaining') is not None
                         and rot_state['last_observed_remaining'] > 1))):
            return dict(action='continue', point=(360, 1080), reason='verified_role_reused_keep',
                        remaining=remaining, changed=changed, summary_sig=sig)
    labels = getattr(p, 'labels', ()) or ()
    left_filled = any(s == '更改' and x < 360 and 860 < y < 922 for s, x, y in labels)
    left_empty = any('请选择' in s and x < 360 and 690 <= y <= 855 for s, x, y in labels)
    if left_empty or (changed == 0 and not left_filled and p.has('请选择', 690, 855)):
        return dict(action='open_slot1', point=_empty_slot_plus_point(p, 'left'), reason='left_slot_empty',
                    message='第 1 人槽位为空，正在进入名人堂选择固定自有种马 A。',
                    remaining=remaining, changed=changed)
    if changed < 2 or p.has('请选择', 690, 855) or p.has('已移除无法选择的继承优俊少女'):
        # Empty slot is NEVER proof of 0/N daily exhaustion. Open slot 2 to inspect picker.
        return dict(action='open_slot2', point=_empty_slot_plus_point(p, 'right'), reason='empty_slot_not_exhausted',
                    message='第 2 人槽位为空（未记为借用次数用完），正在进入选人列表核对剩余借用次数。',
                    remaining=remaining, changed=changed)
    if match_status == 'mismatch':
        return dict(action='needs_verify_current', reason='current_parent_mismatch',
                    message='当前双亲与本方案目标不一致，请更换为指定亲代后继续。',
                    remaining=remaining, changed=changed)
    return dict(action='needs_verify_current', reason='verify_existing_parent',
                message='当前双亲槽位已填满，请先核对是否为本方案指定亲代与祖辈特征后再继续。',
                remaining=remaining, changed=changed)


def parent_borrow_confirm_point(p, plan, state):
    """Return the bright-green confirm button on the scoped CN 借用确认 modal."""
    if not friend_borrow_dialog(p, plan, state):
        return None
    if not p.has('^取消$', 700, 1120, 20, 360):
        return None
    pos = p.point('^确定$|^借用$|^确认$', 700, 1120, 360, 700)
    if pos is None:
        return None
    im = getattr(p, 'im', None)
    if im is not None and not bright_green(im, *pos):
        return None
    return pos


def setup_action(p, plan, assets, state):
    """Return a non-spending navigation action. TP submission is a distinct step."""
    if act := auto_plan_dismiss_action(p):
        return act
    if normal_tab_action(p):
        return 'switch-normal-career', (190, 215)
    if pos := continue_career_modal_point(p):
        name_key = _alnum_cjk(plan.get('name'))
        if not state.get('entered') and name_key and name_key not in _alnum_cjk(p.text):
            raise Hold('游戏内已有其他马娘的未完成养成存档，请先完成或手动处理后再开新局')
        return 'continue-career', pos
    if pos := home_portal(p):
        if state.get('entered'):
            raise Hold('本局已开始，已返回主页，禁止再开一局')
        return 'home', pos
    if pos := sibling_home_tab_portal(p):
        if state.get('entered'):
            raise Hold('本局已开始，已返回主菜单，禁止再开一局')
        return 'home-tab', pos
    if p.has('^新剧本$') and p.has('已追加新剧本') and (pos:=p.point('关闭',840,1010)):
        return 'new-scenario',pos
    if p.has('^选择养成模式$') and p.has('普通模式') and p.has('技能考试'):
        # Preserve the active event course, never navigate the store.
        # Tap the left-upper safe area of 确定 so a late frame cannot hit the 赛事 badge below.
        if p.has('确定',1100) and bright_green(p.im,518,1183) and bright_green(p.im,435,1162):
            return 'mode', (435,1162)
    if p.has('选择剧本',120,214) and p.has('继续',1030,1132) and bright_green(p.im,360,1080):
        if not (p.has(r'U\.?A\.?F\.?|运动员闪耀',484,992) and p.has('15项|运动会',785,990)):
            raise Hold('请先选中 UAF 剧本，未进入其他剧本')
        return 'scenario', (360,1080)
    if p.has('自动选择确认') and p.has('包含借用'):
        if vivid(p.im,(279,689,331,742),26,82) > .005:
            return 'uncheck-rental',(305,711)
        if bright_green(p.im,518,835):
            return 'own-only',(518,835)
    if p.has('选择继承优俊少女|契合度',136,218) and p.has('因子一览',1020,1130):
        if p.has('请选择',690,855) and p.has('自动选择',910,1030) and bright_green(p.im,518,973):
            if opening_uses_explicit_parents(plan, state):
                return None
            return 'auto-parents',(518,973)
        changed = sum(s=='更改' and 860<y<922 for s,_,y in p.labels)
        if changed==2 and bright_green(p.im,360,1080) and not p.has('宝石|购买|支付|请选择'):
            return 'parents',(360,1080)
    return None
