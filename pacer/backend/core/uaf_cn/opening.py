"""Ordinary UAF start using the selected trainee, own parents and in-game deck."""
from difflib import SequenceMatcher
import re
from ..career_runtime.portrait import opening_tp_cost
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
    if p.has(r'宝石|购买|支付|回复训练值|训练值不足|确认放弃|使用道具'):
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
        if not (815 <= y <= 885):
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
        if col == 0 and has_remove:
            continue
        rows.append({
            'index': col,
            'col': col,
            'score': score,
            'point': (_PICKER_GRID_COLS[col], 780),
            'owner_name': owner_name if owner_name else None,
            'source': 'friend' if active_parent_picker_tab(p) == 'borrow' else 'own',
        })
    return rows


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
        make_rotation_state, match_borrowed_candidate, resolve_next_run,
    )
    remaining = parse_picker_borrow_remaining(p)
    rot_state = state.setdefault('parent_rotation_state', make_rotation_state(cfg, now_ts=now_ts))
    if p.has('宝石|购买|支付|确认借用|是否借用|是否租借'):
        return dict(action='pause', reason='parent_spend_prompt_unverified',
                    message='借用列表出现未授权的借用或支付提示，已停止操作。', remaining=remaining)
    if remaining == 0:
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=0)
        return dict(dec, remaining=0)
    if remaining is not None:
        rot_state['last_observed_remaining'] = remaining

    active_tab = active_parent_picker_tab(p)
    want_fallback = (cfg.get('mode') == 'own_only' or rot_state.get('active_role') == 'fallback')
    if want_fallback:
        if active_tab != 'own':
            pos = parent_picker_tab_point(p, 'own')
            if pos:
                return dict(action='switch_tab', tab='own', point=pos, reason='switch_to_own_tab',
                            remaining=remaining, message='正在切换至「优俊少女名人堂」选择备用自有种马。')
        fallback_target = (cfg.get('fallback') or {}).get('right')
        if fallback_target and fallback_target.get('score') is not None:
            candidates = extract_picker_grid_candidates(p)
            score_hits = [c for c in candidates if c['score'] == int(fallback_target['score'])]
            if len(score_hits) == 1:
                confirm_pos = p.point('^确定$', 1040, 1118) or (356, 1078)
                if p.im is not None and bright_green(p.im, *confirm_pos) and state.get('parent_fallback_card_tapped'):
                    return dict(action='confirm_parent_card', point=confirm_pos, reason='confirm_fallback_own',
                                remaining=remaining, message='确认备用自有种马。')
                return dict(action='select_parent_card', point=score_hits[0]['point'], index=score_hits[0]['index'],
                            reason='select_fallback_own', remaining=remaining,
                            message=f'已在名人堂定位备用自有种马（评分 {score_hits[0]["score"]}）。')
        return dict(action='list_observed', reason='own_tab_ready',
                    message='已进入「优俊少女名人堂」，请核对并选择备用自有种马后继续。', remaining=remaining)

    # Primary borrow flow
    if active_tab is not None and active_tab != 'borrow':
        pos = parent_picker_tab_point(p, 'borrow')
        if pos:
            return dict(action='switch_tab', tab='borrow', point=pos, reason='switch_to_borrow_tab',
                        remaining=remaining, message='正在切换至「借用」列表核对剩余次数与目标种马。')

    explicit_rows = state.get('observed_borrow_rows')
    rows = explicit_rows if explicit_rows is not None else extract_picker_grid_candidates(p)
    target = (cfg.get('primary') or {}).get('right')
    if active_tab == 'borrow' and remaining is None and not state.get('parent_borrow_probed'):
        if any(c.get('col') == 1 for c in rows):
            return dict(action='probe_borrow_card', point=(_PICKER_GRID_COLS[1], 780),
                        reason='probe_borrow_remaining', remaining=remaining,
                        message='点选首张借用卡以核对今日剩余借用次数。')
    if (explicit_rows is not None or rows) and isinstance(rows, list) and target and rot_state.get('active_role') != 'fallback':
        list_state = state.get('observed_borrow_list_state', 'ready')
        fm = match_borrowed_candidate(
            target, rows, preferred_index=rot_state.get('preferred_friend_index'),
            list_state=list_state, remaining=remaining,
        )
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=remaining, friend_match=fm)
        if fm['status'] in ('matched_same_slot', 'matched_shifted'):
            state['parent_rotation_match'] = 'matched'
            state['matched_borrow_index'] = fm.get('index')
            return dict(dec, action='candidate_matched', index=fm.get('index'),
                        point=fm.get('row', {}).get('point'),
                        remaining=remaining, reason=fm['status'],
                        message=f'已在借用列表核对到目标好友种马（槽位 {fm.get("index")}）。')
        return dict(dec, remaining=remaining)
    return dict(action='list_observed', reason='borrow_list_ready',
                message=f'已识别借用列表（剩余借用 {remaining} 次），待核对目标候选。' if remaining is not None else '已识别借用列表，待核对剩余次数与目标候选。',
                remaining=remaining)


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

    if remaining == 0:
        dec = resolve_next_run(cfg, rot_state, now_ts=now_ts, observed_remaining=0)
        return dict(dec, remaining=0, changed=changed)
    if has_risk:
        return dict(action='pause', reason='parent_spend_prompt_unverified',
                    message='亲代页出现未授权的购买或支付提示，已停止操作。', remaining=remaining, changed=changed)
    match_status = verify_current_parent_match(plan, state)
    if changed == 2 and match_status == 'matched' and not p.has('请选择', 690, 855):
        return dict(action='continue', point=(360, 1080), reason='already_matched_keep',
                    remaining=remaining, changed=changed)
    if changed < 2 or p.has('请选择', 690, 855) or p.has('已移除无法选择的继承优俊少女'):
        # Empty slot is NEVER proof of 0/N daily exhaustion. Open slot 2 to inspect picker.
        return dict(action='open_slot2', point=(530, 790), reason='empty_slot_not_exhausted',
                    message='第 2 人槽位为空（未记为借用次数用完），正在进入选人列表核对剩余借用次数。',
                    remaining=remaining, changed=changed)
    if match_status == 'mismatch':
        return dict(action='needs_verify_current', reason='current_parent_mismatch',
                    message='当前双亲与本方案目标不一致，请更换为指定亲代后继续。',
                    remaining=remaining, changed=changed)
    return dict(action='needs_verify_current', reason='verify_existing_parent',
                message='当前双亲槽位已填满，请先核对是否为本方案指定亲代与祖辈特征后再继续。',
                remaining=remaining, changed=changed)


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
