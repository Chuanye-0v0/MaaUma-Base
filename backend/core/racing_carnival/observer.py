"""Read-only same-frame Racing Carnival ('竞速嘉年华') UI observer.

Reuses shared UMAA observers (`core.event_menu`, `core.legend_selection.observer`,
`core.legend_race.observer`, `core.page_identity.PageIdentity`,
`core.limited_legend.observer`, passive UI detectors, and
`Page`/`clean`/`integer`/`template` from `strongest_team.observer`).
"""
from pathlib import Path
import re

import cv2
import numpy as np

from core.event_menu import menu_entries
from core.legend_race.observer import selected_horse
from core.legend_selection.observer import _green, observe as observe_selection, radio_choice
from core.page_identity import PageIdentity
from core.strongest_team.observer import Page, clean, integer, template

from . import observer_dialogs, observer_hub, observer_race


def _items_slots_empty(image, page):
    """Measure both boost slots under '选中道具'; True ONLY if both are empty."""
    label = page.find('选中道具', (0, 480, 400, 760))
    please = page.find('请选择道具', (180, 320, 540, 560))
    anchor_y = label['bbox'][3] if label else (please['bbox'][3] + 234 if please else 683)
    y0 = max(0, anchor_y + 10)
    y1 = min(1280, y0 + 108)
    if y1 - y0 < 30:
        return False
    # Two centered item boxes below 选中道具 on 720x1280 portrait.
    slots = ((225, 330), (390, 495))
    for x0, x1 in slots:
        crop = image[y0:y1, x0:x1]
        if crop.size == 0:
            return False
        # Interior away from border radius & thin frame.
        ih, iw = crop.shape[:2]
        inner = crop[max(0, int(ih * 0.2)):max(1, int(ih * 0.8)),
                     max(0, int(iw * 0.2)):max(1, int(iw * 0.8))]
        if inner.size == 0:
            return False
        hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
        sat_mean = float(hsv[:, :, 1].mean())
        val_mean = float(hsv[:, :, 2].mean())
        std_val = float(inner.std())
        vivid_frac = float(((hsv[:, :, 1] > 75) & (hsv[:, :, 2] > 70)).mean())
        if sat_mean > 32.0 or val_mean < 175.0 or std_val > 28.0 or vivid_frac > 0.08:
            return False
    return True


def _pill_difficulty(image, page):
    pills = {}
    for diff in ('困难', '普通', '简单'):
        found = [t for t in page.rows((0, 120, 720, 650)) if t['text'] == diff]
        if len(found) == 1:
            pills[diff] = found[0]
    if len(pills) >= 2:
        scores = {}
        for diff, tok in pills.items():
            x, y, r, b = tok['bbox']
            crop = image[max(0, y - 10):min(1280, b + 10), max(0, x - 20):min(720, r + 20)]
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            scores[diff] = float(((hsv[:, :, 1] > 85) & (hsv[:, :, 2] > 150)).mean())
        best = max(scores, key=scores.get)
        second = max((v for k, v in scores.items() if k != best), default=0.0)
        selected = best if scores[best] > 0.15 and scores[best] - second > 0.08 else None
        return selected, pills
    # Single difficulty header / pill inside detail modal.
    for diff in ('困难', '普通', '简单'):
        if any((t['text'] == diff or t['text'].endswith(diff)) and '活动' not in t['text']
               for t in page.rows((120, 120, 620, 560))):
            return diff, pills
    return None, pills


def _raw_bytes(image):
    ok, encoded = cv2.imencode('.png', image)
    return encoded.tobytes() if ok else b''


def _is_dimmed_portrait(image, cx, cy):
    if not (35 <= cx <= 685 and 35 <= cy <= 1245):
        return False
    patch = image[max(0, cy - 25):min(1280, cy + 30), max(0, cx - 30):min(720, cx + 30)]
    if not patch.size:
        return False
    return float(np.percentile(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[:, :, 2], 90)) < 185.0


def _bottom_center_green_region(img, *, min_y_ratio):
    height, width = img.shape[:2]
    x0, x1 = int(width * 0.18), int(width * 0.82)
    y0, y1 = int(height * min_y_ratio), int(height * 0.98)
    crop = img[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(
        hsv,
        np.array([38, 70, 80], dtype=np.uint8),
        np.array([92, 255, 255], dtype=np.uint8),
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = int(cv2.contourArea(contour))
        if area < width * height * 0.002:
            continue
        cx = x0 + x + w // 2
        cy = y0 + y + h // 2
        if not (width * 0.24 <= cx <= width * 0.76):
            continue
        candidates.append((area, int(cx), int(cy)))
    if not candidates:
        return None
    _, cx, cy = max(candidates, key=lambda item: item[0])
    return cx, cy


def _race_preview_action_points(img):
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    left = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.18) : int(width * 0.50)]
    right = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.50) : int(width * 0.82)]
    gap = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.47) : int(width * 0.53)]
    if left.size == 0 or right.size == 0:
        return None
    left_green = np.mean(
        (left[:, :, 0] >= 38) & (left[:, :, 0] <= 92) & (left[:, :, 1] > 70) & (left[:, :, 2] > 80)
    )
    left_white = np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 170))
    left_brown = np.mean(
        (left[:, :, 0] >= 5) & (left[:, :, 0] <= 30) & (left[:, :, 1] > 50) & (left[:, :, 2] > 70)
    )
    right_green = np.mean(
        (right[:, :, 0] >= 38) & (right[:, :, 0] <= 92) & (right[:, :, 1] > 70) & (right[:, :, 2] > 80)
    )
    right_white = np.mean((right[:, :, 1] < 70) & (right[:, :, 2] > 170))
    lock_icon = hsv[int(height * 0.83) : int(height * 0.90), int(width * 0.18) : int(width * 0.30)]
    lock_gold = 0.0
    if lock_icon.size:
        lock_gold = np.mean(
            (lock_icon[:, :, 0] >= 15) & (lock_icon[:, :, 0] <= 35)
            & (lock_icon[:, :, 1] > 60) & (lock_icon[:, :, 2] > 120)
        )
    gap_green = 0.0
    if gap.size:
        gap_green = np.mean(
            (gap[:, :, 0] >= 38) & (gap[:, :, 0] <= 92) & (gap[:, :, 1] > 70) & (gap[:, :, 2] > 80)
        )
    if not (left_white > 0.42 and left_brown > 0.04 and right_green > 0.35 and right_white < 0.20):
        left_gray = np.mean((left[:, :, 1] < 60) & (left[:, :, 2] > 80) & (left[:, :, 2] < 210))
        left_locked = (
            (left_gray > 0.45 and left_white < 0.10 and left_green < 0.10 and right_green > 0.35 and gap_green < 0.35)
            or (lock_gold > 0.04 and left_gray > 0.35 and left_green < 0.20 and right_green > 0.35)
        )
        if not left_locked:
            return None
    else:
        left_gray = np.mean((left[:, :, 1] < 60) & (left[:, :, 2] > 80) & (left[:, :, 2] < 210))
        left_locked = False
    left_locked = bool(
        left_locked
        or (lock_gold > 0.04 and left_gray > 0.35 and left_green < 0.20 and right_green > 0.35 and gap_green < 0.35)
    )
    return {
        'view_result': (int(width * 0.351), int(height * 0.919)),
        'go_to_race': _bottom_center_green_region(img, min_y_ratio=0.86) or (int(width * 0.65), int(height * 0.919)),
        'view_result_locked': left_locked,
    }


def _sort(page, image, context, sel, finish):
    actions = {
        k: dict(v, effect='navigation', resource_kind='free')
        for k, v in sel.get('actions', {}).items()
    }
    eval_tok = page.find('评价', (60, 225, 680, 740))
    evaluation_selected = sel.get('evaluation_selected')
    if eval_tok:
        ex0, ey0, ex1, ey1 = eval_tok['bbox']
        actions['sort_evaluation'] = dict(
            point=[(ex0 + ex1) // 2, (ey0 + ey1) // 2],
            bbox=eval_tok['bbox'],
            effect='navigation',
            resource_kind='free',
        )
        rx = 73 if ex0 < 300 else 363
        ry = (ey0 + ey1) // 2
        centers = [
            (73, 274), (363, 274),
            (73, 374), (363, 374),
            (73, 474), (363, 474),
            (73, 574), (363, 574),
        ]
        if page.rows((60, 635, 680, 720)):
            centers.extend([(73, 674), (363, 674)])
        snapped = False
        for idx, (cx, cy) in enumerate(centers):
            if abs(cx - rx) <= 28 and abs(cy - ry) <= 28:
                centers[idx] = (rx, ry)
                snapped = True
                break
        if not snapped:
            centers.append((rx, ry))
        choice = radio_choice(image, centers)
        eval_patch = image[max(0, ry - 9):min(1280, ry + 9), max(0, rx - 9):min(720, rx + 9)]
        eval_green = float(_green(eval_patch).mean()) if eval_patch.size else 0.0
        other_green = max(
            (
                float(_green(image[max(0, cy - 9):min(1280, cy + 9), max(0, cx - 9):min(720, cx + 9)]).mean())
                for (cx, cy) in centers
                if (cx, cy) != (rx, ry)
            ),
            default=0.0,
        )
        if (choice is not None and centers[choice] == (rx, ry)) or (eval_green >= 0.35 and other_green < 0.10):
            evaluation_selected = True
        elif (choice is not None and centers[choice] != (rx, ry)) or (eval_green < 0.08 and other_green >= 0.35):
            evaluation_selected = False
    if evaluation_selected is True:
        apply_tok = page.find('确定', (380, 1130, 670, 1230))
        if apply_tok:
            ax0, ay0, ax1, ay1 = apply_tok['bbox']
            actions['apply_sort'] = dict(
                point=[(ax0 + ax1) // 2, (ay0 + ay1) // 2],
                bbox=apply_tok['bbox'],
                effect='navigation',
                resource_kind='free',
            )
    else:
        actions.pop('apply_sort', None)
    has_bonus_skill = page.has('加成技能', (60, 225, 680, 740))
    sort_verified = bool(context.get('context_verified') or has_bonus_skill)
    extra_sort = {'event_verified': True} if has_bonus_skill else {}
    return finish(
        'sort',
        'shared_legend_selection_sort',
        actions,
        evaluation_selected=evaluation_selected,
        requires_context=not sort_verified,
        **extra_sort,
    )


def _selection(page, image, tokens, sel, finish):
    actions = {
        k: dict(v, effect='navigation', resource_kind='free')
        for k, v in sel.get('actions', {}).items()
    }
    for idx, cand in enumerate(sel.get('candidates') or []):
        pt = cand.get('point') or []
        if len(pt) == 2 and _is_dimmed_portrait(image, int(pt[0]), int(pt[1])):
            actions.pop(f'horse_{idx}', None)
    copied = {
        k: sel[k]
        for k in (
            'sort_field', 'direction', 'filter_off', 'filter_state',
            'surface', 'distance', 'name', 'candidates', 'selected',
            'grid_complete', 'grid_geometry_verified', 'at_top', 'at_bottom',
            'selection_rejection', 'frame_sha256',
        )
        if k in sel
    }
    if 'open_sort' not in actions:
        sort_cands = [
            t for t in page.rows((385, 960, 575, 1028))
            if t['text'] and not t['text'].startswith(('筛选', '升序', '降序'))
        ]
        if sort_cands:
            sort_tok = sort_cands[0]
            sx, sy, sr, sb = sort_tok['bbox']
            actions['open_sort'] = dict(
                point=[(sx + sr) // 2, (sy + sb) // 2],
                bbox=sort_tok['bbox'],
                effect='navigation',
                resource_kind='free',
                basis='carnival_selection_sort_button',
            )
            if copied.get('sort_field') is None and sort_tok['text'] != '评价':
                copied['sort_field'] = sort_tok['text']
        elif sel.get('filter_state') is not None and sel.get('direction') in ('升序', '降序'):
            actions['open_sort'] = dict(
                point=[452, 993],
                effect='navigation',
                resource_kind='free',
                basis='carnival_selection_sort_pill_anchor',
            )
    if not copied.get('selection_rejection') and any(
        ('无法选择' in t['text']) or ('重复' in t['text'] and '优俊少女' in t['text'])
        for t in page.rows((60, 590, 660, 700))
    ):
        copied['selection_rejection'] = 'opponent_duplicate'
    if image is not None and image.shape[:2] == (1280, 720):
        s_tpl = cv2.imread(str(Path(__file__).resolve().parent.parent / 'legend_selection/assets/aptitude-s.png'))
        if s_tpl is not None:
            for g_key, g_labels, l_box, c_box in [
                ('surface', ('草地', '泥地'), (470, 190, 548, 239), (548, 196, 580, 232)),
                ('distance', ('短距离', '英里', '中距离', '长距离'), (463, 239, 548, 283), (548, 242, 580, 277)),
            ]:
                if sel.get(g_key) is None and any(page.has(lbl, l_box) for lbl in g_labels):
                    grade_tokens = [
                        t for t in tokens
                        if t.get('source') == g_key + '_grade' and len(t['text']) == 1
                        and t['text'] in 'SABCDEFG'
                    ]
                    weak = {t['text'] for t in grade_tokens if t.get('confidence', 0) >= 0.50}
                    other_strong = any(t['text'] != 'S' and t.get('confidence', 0) >= 0.80 for t in grade_tokens)
                    gx0, gy0, gx1, gy1 = c_box
                    g_score = float(cv2.minMaxLoc(cv2.matchTemplate(image[gy0:gy1, gx0:gx1], s_tpl, cv2.TM_CCOEFF_NORMED))[1])
                    if (weak == {'S'} and g_score >= 0.82) or (not other_strong and g_score >= 0.86):
                        sel[g_key] = 'S'
                        copied[g_key] = 'S'
    horse = selected_horse(sel)
    if horse is not None:
        actions.update(
            page.button('confirm_selected', ('确定', '决定', '下一步'), (200, 1040, 560, 1260),
                        effect='navigation', resource_kind='free')
        )
    actions.update(page.button('cancel_selection', '返回', (0, 1040, 195, 1260)))
    legend_vs = any(t['text'].replace(' ', '').startswith('VS') for t in page.rows((110, 45, 480, 105)))
    extra_sel = (
        dict(event_verified=True, requires_context=False)
        if (not legend_vs or page.has('加成技能', (380, 955, 580, 1030)))
        else {}
    )
    return finish('selection', 'shared_legend_selection', actions, horse=horse, **extra_sel, **copied)


def _shared_navigation(page, image, home, raw_buf, finish):
    # Event menu (uses shared core.event_menu.menu_entries!)
    entries = menu_entries(image, page.tokens)
    if entries is not None:
        actions = dict(home)
        for nav_key in ('event_scroll_down', 'event_scroll_up'):
            nav = entries.get('navigation_actions', {}).get(nav_key)
            if nav and 'start' in nav and 'end' in nav:
                actions[nav_key] = dict(
                    swipe=[
                        nav['start'][0], nav['start'][1],
                        nav['end'][0], nav['end'][1],
                        nav.get('duration_ms', 450),
                    ],
                    effect='navigation',
                    resource_kind='free',
                    basis='shared_event_menu_scroll',
                )
        if 'open_carnival' in entries['actions']:
            actions['open_carnival'] = dict(
                entries['actions']['open_carnival'],
                effect='navigation',
                resource_kind='free',
                basis='named_carnival_event_card',
            )
        return finish(
            'events',
            'shared_event_menu',
            actions,
            requires_context=False,
            carnival_available=entries.get('carnival_available'),
            carnival_availability_basis=entries.get('carnival_availability_basis'),
            navigation_actions=entries.get('navigation_actions', {}),
            event_cards=entries.get('event_cards', {}),
        )

    # Races & Home (shared identity & navigation)
    if PageIdentity(image).home(page.tokens):
        actions = page.tab('open_races', '赛事', (430, 1200, 580, 1280))
        if not actions:
            target = PageIdentity(image).find('赛事', (430, 1200, 580, 1280))
            if target:
                x, y, r, b = target['bbox']
                actions['open_races'] = dict(
                    point=[(x + r) // 2, (y + b) // 2],
                    effect='navigation',
                    resource_kind='free',
                    basis='shared_races_caption_template',
                )
        return finish('home', 'shared_home_identity', actions, requires_context=False)

    if page.has('赛事', (0, 0, 300, 150)):
        actions = page.button('open_events', '赛事活动', (200, 650, 700, 1000))
        if actions:
            return finish('races', 'native_races_menu', actions, requires_context=False)

    from core.limited_legend.observer import observe as navigation_observe
    nav = navigation_observe(raw_buf or _raw_bytes(image), image, page.tokens)
    if nav.get('page') == 'races' and 'open_events' in nav.get('actions', {}):
        candidate = dict(nav['actions']['open_events'], effect='navigation', resource_kind='free')
        return finish('races', 'shared_native_races_navigation', {'open_events': candidate}, requires_context=False)


def _passive(page, image, context, text, finish):
    if context.get('context_verified'):
        if context.get('pending_entry'):
            if page.has('拍摄', (350, 1150, 550, 1280)):
                icon = template('native_race_fast_forward')
                if icon is not None:
                    scores = cv2.matchTemplate(image[1150:1280], icon, cv2.TM_CCOEFF_NORMED)
                    _, score, _, loc = cv2.minMaxLoc(scores)
                    clusters, _ = cv2.connectedComponents((scores >= .97).astype(np.uint8))
                    if score >= .97 and clusters == 2:
                        h, w = icon.shape[:2]
                        return finish(
                            'carnival_race',
                            'owned_native_fast_forward_icon',
                            {
                                'skip_race': dict(
                                    point=[loc[0] + w // 2, 1150 + loc[1] + h // 2],
                                    effect='progress',
                                    resource_kind='free',
                                    basis='measured_native_fast_forward_icon',
                                )
                            },
                        )
            from core.passive_skip import detect as detect_skip
            skip = detect_skip(image, page.tokens)
            if skip:
                return finish(
                    'carnival_race',
                    'owned_native_skip',
                    {'skip_race': dict(point=skip['point'], effect='progress', resource_kind='free')},
                )
        from core.passive_tutorial import detect as detect_tutorial
        tutorial = detect_tutorial(image, page.tokens)
        if tutorial:
            return finish(
                'carnival_notice',
                'shared_native_tutorial',
                {'continue_notice': dict(point=tutorial['point'], effect='navigation', resource_kind='free')},
            )
        if not any(s in text for s in ['消耗', '回复', '宝石', '养成', '兑换']):
            neutral = page.button('continue_notice', ('继续', '下一步', '点击', '跳过'), (180, 950, 560, 1260))
            if neutral:
                return finish('carnival_notice', 'owned_neutral_presentation', neutral)

    if not page.tokens or any(s in text for s in ['加载中', '连接中', '正在下载', '手纲小姐的建议']):
        return finish('loading', 'native_loading')


def observe(image, tokens, context=None, *, raw=None):
    context = context or {}
    if not isinstance(image, np.ndarray) or image.shape[:2] != (1280, 720):
        return dict(page='unknown', actions={}, reason='portrait_720_required')
    page = Page(image, tokens)
    text = ''.join(t['text'] for t in page.tokens)
    rp_matches = [re.search(r'(?:[:：]\d{2}|^|\D)([0-5])/5(?:\D|$)', t['text']) for t in page.rows((450, 0, 715, 115))]
    rp_values = [int(m[1]) for m in rp_matches if m]
    rp = rp_values[0] if len(rp_values) == 1 else None
    result = dict(
        page='unknown',
        actions={},
        reason='racing_carnival_page_unknown',
        rp=rp,
        tokens=page.tokens,
        requires_context=True,
        native_busy=page.find('连接中', (500, 0, 710, 145)) is not None,
    )

    def finish(page_name, reason_text, actions=None, **fields):
        # Defense-in-depth: never expose 兑换, 养成, or 宝石 anywhere in actions.
        cleaned = {}
        for k, v in (actions or {}).items():
            label = clean(v.get('label', '')) if isinstance(v, dict) else ''
            if any(bad in k or bad in label for bad in ('兑换', '养成', '宝石', 'exchange', 'cultivate', 'jewel')):
                continue
            cleaned[k] = v
        return dict(result, page=page_name, reason=reason_text, actions=cleaned, **fields)

    home = page.tab('home', '主页', (280, 1200, 430, 1280))
    if not home:
        target = PageIdentity(image).find('主页', (290, 1200, 430, 1280))
        if target:
            x, y, r, b = target['bbox']
            home = {
                'home': dict(
                    point=[(x + r) // 2, (y + b) // 2],
                    effect='navigation',
                    resource_kind='free',
                    basis='shared_home_caption_template',
                )
            }
    cancel = page.button('cancel', ('取消', '关闭'), (0, 700, 360, 1250))

    # A modal can overlay the hub or a race. Stop at the first recognized page.
    observed = (
        observer_dialogs.interruptions(page, text, home, finish)
        or observer_dialogs.refill(page, image, text, rp, cancel, finish)
        or observer_dialogs.missions(page, image, context, finish)
        or observer_dialogs.settlement(page, context, finish)
        or observer_race.lineup(page, image, rp, finish, _items_slots_empty)
        or observer_race.preview(page, image, context, finish, _race_preview_action_points)
        or observer_race.track_detail(page, image, finish, _pill_difficulty)
    )
    if observed:
        return observed

    raw_buf = raw if raw is not None else _raw_bytes(image)
    if raw_buf:
        sel = observe_selection(raw_buf, page.tokens, daily=True)
        if sel.get('page') == 'sort' or (
            page.has('显示设置', (200, 20, 540, 100))
            and page.has('显示顺序', (30, 160, 260, 240))
        ):
            return _sort(page, image, context, sel, finish)
        if sel.get('page') == 'selection':
            return _selection(page, image, tokens, sel, finish)

    return (
        observer_hub.tutorial(page, context, text, home, finish)
        or observer_hub.hub(page, text, rp, home, finish)
        or _shared_navigation(page, image, home, raw_buf, finish)
        or _passive(page, image, context, text, finish)
        or result
    )
