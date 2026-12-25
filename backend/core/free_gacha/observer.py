"""Fail-closed perception for CN Free Gacha pulls (zero jewel / zero ticket spend)."""
from __future__ import annotations

import hashlib
import re

import cv2
import numpy as np

from core.account_login.observer import observe as observe_login
from core.page_identity import PageIdentity

FORBIDDEN_TOP_RIGHT = (640, 0, 720, 95)

PICKUP_SLOT_POINTS = {
    1: [94, 238], 2: [227, 238], 3: [360, 238], 4: [494, 238], 5: [627, 238],
    6: [94, 430], 7: [227, 430], 8: [360, 430], 9: [494, 430], 10: [627, 430],
}


def _norm(text: str) -> str:
    return re.sub(r'\s+', '', str(text or ''))


def _within(token: dict, box: tuple[int, int, int, int]) -> bool:
    bbox = token.get('bbox') or ()
    if len(bbox) != 4:
        return False
    a, b, c, d = bbox
    x0, y0, x1, y1 = box
    return x0 <= a < c <= x1 and y0 <= b < d <= y1


def _center(bbox: list[int] | tuple[int, int, int, int]) -> list[int]:
    return [(int(bbox[0]) + int(bbox[2])) // 2, (int(bbox[1]) + int(bbox[3])) // 2]


def _green_ratio(image: np.ndarray, box: tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(720, int(box[2])), min(1280, int(box[3]))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    mask = (hsv[:, :, 0] >= 25) & (hsv[:, :, 0] <= 88) & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 100)
    return float(mask.mean()) if mask.size else 0.0


def _green_enabled(image: np.ndarray, token: dict | None, threshold: float = 0.20) -> bool:
    if token is None:
        return False
    x0, y0, x1, y1 = token['bbox']
    return _green_ratio(image, (x0 - 25, y0 - 12, x1 + 25, y1 + 45)) >= threshold


def _footer_bright(image: np.ndarray) -> bool:
    hsv = cv2.cvtColor(image[1190:1275, 20:700], cv2.COLOR_BGR2HSV)
    white = (hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 180)
    return bool(white.size and float(white.mean()) >= 0.20)


def _recruit_tab_selected(image: np.ndarray) -> bool:
    hsv = cv2.cvtColor(image[1195:1275, 580:715], cv2.COLOR_BGR2HSV)
    pink = (hsv[:, :, 0] >= 140) & (hsv[:, :, 0] <= 178) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 120)
    return bool(pink.size and float(pink.mean()) >= 0.18)


def _banner_signature(image: np.ndarray) -> str:
    gray = cv2.cvtColor(cv2.resize(image[705:835, 225:495], (9, 8)), cv2.COLOR_BGR2GRAY)
    return np.packbits(gray[:, 1:] > gray[:, :-1]).tobytes().hex()


def _footer_free_badge_state(
    image: np.ndarray,
    all_tokens: list[dict],
    mid: list[dict],
    *,
    recruit_visible: bool,
) -> bool | None:
    if any('免费' in t['text'] for t in mid if _within(t, (560, 1140, 720, 1210))):
        return True
    if any('免费' in t['text'] for t in all_tokens if _within(t, (560, 1140, 720, 1210)) and t['confidence'] >= 0.75):
        return True
    if not recruit_visible or image is None or image.shape[:2] != (1280, 720):
        return None
    pill = image[1152:1192, 585:705]
    hsv = cv2.cvtColor(pill, cv2.COLOR_BGR2HSV)
    red_pill = ((hsv[:, :, 0] >= 150) | (hsv[:, :, 0] <= 15)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 130)
    if pill.size and float(red_pill.mean()) >= 0.08:
        return None
    return False


def _has_right_banner_arrow(image: np.ndarray) -> bool:
    if image is None or image.shape[:2] != (1280, 720):
        return False
    roi = image[730:808, 640:706]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    bright = float(np.mean((roi[:, :, 0] >= 210) & (roi[:, :, 1] >= 210) & (roi[:, :, 2] >= 210)))
    dark = float(np.mean(gray <= 90))
    return 0.04 <= bright <= 0.55 and 0.04 <= dark <= 0.55


def _detect_banner_kind(good: list[dict]) -> str:
    body = [_norm(t['text']) for t in good if _within(t, (0, 60, 720, 1155))]
    has_support = any(
        any(k in txt for k in ('协助卡详情', '协助卡兑换积分', '精选协助卡', '协助卡介绍'))
        for txt in body
    )
    has_uma = any(
        any(k in txt for k in ('优俊少女详情', '养成优俊少女详情', '优俊少女兑换积分', '养成优俊少女招募'))
        for txt in body
    )
    if has_support and not has_uma:
        return 'support'
    if has_uma and not has_support:
        return 'uma'
    return 'unknown'


def _has_decreasing_numbers(body_tokens: list[dict]) -> bool:
    nums = []
    for t in body_tokens:
        txt = _norm(t['text'])
        if re.fullmatch(r'\d[\d,]*', txt):
            x0, y0, x1, y1 = t['bbox']
            nums.append(((x0 + x1) // 2, (y0 + y1) // 2, int(txt.replace(',', ''))))
    for i in range(len(nums)):
        cx_a, cy_a, val_a = nums[i]
        for j in range(len(nums)):
            if i == j:
                continue
            cx_b, cy_b, val_b = nums[j]
            if cx_a < cx_b and abs(cy_a - cy_b) <= 30 and val_b < val_a:
                return True
    return False


def _modal_cost_and_free_flags(
    body_tokens: list[dict],
    right_btn: dict | None,
) -> tuple[bool, bool]:
    cost_detected = False
    positive_free = False
    right_txt = _norm(right_btn['text']) if right_btn is not None else ''
    if any(k in right_txt for k in ('购买', '充值', '前往')):
        cost_detected = True

    if _has_decreasing_numbers(body_tokens):
        cost_detected = True

    paid_points = []
    tall_free_tokens = []
    for t in body_tokens:
        txt = _norm(t['text'])
        if not txt:
            continue
        stripped = txt.replace(',', '')
        if stripped in {'50', '150', '300', '750', '1500'} or re.fullmatch(r'(?:50|150|300|750|1500)个?', stripped):
            cost_detected = True
        if any(k in txt for k in ('购买', '充值', '不足', '招募券', '1日1次限定', '有偿')):
            cost_detected = True
        if re.search(r'(?:消费|消耗|需|使用)\D{0,4}[1-9]\d{0,5}', stripped):
            cost_detected = True
        if '付费' in txt:
            paid_points.append(_center(t['bbox']))
        if any(p in txt for p in ('免费招募', '免费进行', '免费抽取', '每日仅限1次', '消费0', '不消耗', '免费10连', '10连免费', '1次免费', '免费的精选')):
            positive_free = True
        x0, y0, x1, y1 = t['bbox']
        if txt == '免费' and (y1 - y0) >= 22:
            tall_free_tokens.append((t, _center(t['bbox'])))

    for _, (fcx, fcy) in tall_free_tokens:
        if not any(abs(fcx - pcx) < 180 and abs(fcy - pcy) < 35 for pcx, pcy in paid_points):
            positive_free = True
            break

    return cost_detected, positive_free


def _pull_button_count(text: str) -> int | None:
    base = _norm(text).rstrip('!！')
    if '限定' in base:
        return None
    if base in {'招募10次', '进行招募10次'} or re.fullmatch(r'招[^\d限]?10次', base):
        return 10
    if base in {'招募1次', '进行招募1次'} or re.fullmatch(r'招[^\d限]?1次', base):
        return 1
    return None


def observe(raw: bytes, tokens: list[dict]) -> dict:
    result = dict(
        page='unknown',
        actions={},
        tokens=tokens,
        frame_sha256=hashlib.sha256(raw).hexdigest(),
    )
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1280, 720):
        return result

    all_tokens = [
        dict(t, text=_norm(t.get('text', '')))
        for t in (tokens or [])
        if t.get('confidence', 0) >= 0.55 and len(t.get('bbox', [])) == 4
    ]
    mid = [t for t in all_tokens if t['confidence'] >= 0.75]
    good = [t for t in all_tokens if t['confidence'] >= 0.85]

    def find(names, box=(0, 0, 720, 1280), *, pool=good, contains=False):
        names = (names,) if isinstance(names, str) else tuple(names)
        found = [
            t for t in pool
            if _within(t, box) and any(n in t['text'] if contains else t['text'] == n for n in names)
        ]
        return found[0] if len(found) == 1 else None

    def offer(name: str, token: dict | None, *, effect: str = 'navigation', **extra):
        if token is None:
            return
        pt = _center(token['bbox'])
        if FORBIDDEN_TOP_RIGHT[0] <= pt[0] <= FORBIDDEN_TOP_RIGHT[2] and FORBIDDEN_TOP_RIGHT[1] <= pt[1] <= FORBIDDEN_TOP_RIGHT[3]:
            return
        result['actions'][name] = dict(point=pt, effect=effect, label=token['text'], **extra)

    login = observe_login(raw, tokens)
    result['game_header_detected'] = bool(login.get('game_header_detected'))
    if login['page'] in {'connection_interrupted', 'connection_conflict'}:
        result['page'] = login['page']
        return result
    if login['page'] == 'promotion' and 'skip_promotion' in login.get('actions', {}):
        result['page'] = 'promotion'
        result['actions']['skip_promotion'] = dict(login['actions']['skip_promotion'], effect='navigation')
        return result
    if login.get('tutorial') and 'close_notice' in login.get('actions', {}):
        result['page'] = 'notice'
        result['actions']['close_notice'] = dict(login['actions']['close_notice'], effect='navigation')
        return result

    if (find('日期变化', (250, 360, 480, 470), pool=mid)
            and find('日期发生了变化', (240, 590, 480, 690), pool=mid)
            and find('确定', (280, 780, 440, 890), pool=mid)):
        result['page'] = 'date_change'
        offer('confirm_date_change', find('确定', (280, 780, 440, 890), pool=mid))
        return result

    if login['page'] == 'story_unlock' and 'close_story' in login.get('actions', {}):
        result['page'] = 'story_unlock'
        result['actions']['close_story'] = dict(login['actions']['close_story'], effect='navigation')
        return result

    footer_bright = _footer_bright(image)
    home_footer = find('主页', (260, 1180, 460, 1280), pool=mid)

    # 1. gacha_results (`招募结果`): only ever tap left `返回` (or single centered `确定`/`关闭` when no `再...` button exists).
    results_header = (
        find(('招募结果', '获得协助卡', '获得优俊少女'), (0, 0, 520, 110), pool=mid, contains=True)
        or find(('招募结果',), (220, 260, 500, 370), pool=mid)
    )
    left_back = find(('返回',), (20, 1000, 360, 1265), pool=mid)
    right_again = find(('再招募', '再来', '招募10次', '招募1次'), (360, 980, 705, 1265), pool=all_tokens, contains=True)
    center_close = (
        find(('确定', '关闭'), (200, 1000, 520, 1265), pool=mid)
        or find(('确定', '关闭'), (200, 840, 520, 980), pool=mid)
    )
    if results_header or (not footer_bright and home_footer is None and left_back is not None and right_again is not None):
        result['page'] = 'gacha_results'
        if left_back is not None:
            offer('back_to_hub', left_back)
        elif center_close is not None and right_again is None:
            offer('back_to_hub', center_close)
        return result

    # 2. gacha_confirm: centered confirmation or shortage dialog over dimmed or frosted hub.
    confirm_header = find(('招募确认',), (200, 260, 520, 480), pool=mid, contains=True)
    left_cancel = find(('取消', '关闭'), (30, 620, 365, 980), pool=mid)
    single_cancel = find(('取消', '关闭'), (180, 620, 540, 980), pool=mid)
    right_confirm_candidates = [
        t for t in mid
        if _within(t, (355, 620, 690, 980))
        and (t['text'].rstrip('!！') in {'招募', '进行招募', '确定', '招募10次', '进行招募10次', '招募1次', '进行招募1次'} or any(k in t['text'] for k in ('购买', '充值')))
    ]
    right_btn = right_confirm_candidates[0] if len(right_confirm_candidates) == 1 else None
    body_tokens = [t for t in all_tokens if _within(t, (40, 260, 680, 840))]
    modal_gacha_copy = any(
        any(k in t['text'] for k in ('招募', '宝石', '不足', '招募券', '免费'))
        for t in all_tokens if _within(t, (60, 260, 660, 660))
    )
    modal_buttons_ready = (left_cancel is not None and right_btn is not None) or (single_cancel is not None and modal_gacha_copy)
    backdrop_ok = (not footer_bright) or (confirm_header is not None) or (left_cancel is not None and right_btn is not None and modal_gacha_copy)
    if modal_buttons_ready and backdrop_ok:
        cancel_btn = left_cancel or single_cancel
        cost_detected, positive_free = _modal_cost_and_free_flags(body_tokens, right_btn)
        right_base = right_btn['text'].rstrip('!！') if right_btn is not None else ''
        verified_free = bool(
            positive_free
            and not cost_detected
            and right_btn is not None
            and right_base in {'招募', '进行招募', '确定'}
            and _green_enabled(image, right_btn)
        )
        result['page'] = 'gacha_confirm'
        result['cost_detected'] = bool(cost_detected)
        result['verified_free_confirm'] = verified_free
        offer('cancel_confirm', cancel_btn)
        if verified_free:
            offer('confirm_free_pull', right_btn, effect='free_pull')
        return result

    # 3. Login notices (checked after gacha_confirm so resource modals are never closed as generic notices).
    if login['page'] == 'notice' and 'close_notice' in login.get('actions', {}):
        result['page'] = 'notice'
        result['actions']['close_notice'] = dict(login['actions']['close_notice'], effect='navigation')
        return result

    # 3b. gacha_pickup_select: 10-pick-2 custom pickup selector modal/screen (zero-cost configuration only).
    pickup_header = find(('选择精选对象',), (120, 0, 600, 180), pool=mid, contains=True)
    pickup_confirm = find(('确定',), (350, 1080, 690, 1265), pool=mid)
    pickup_cancel = find(('取消', '返回'), (30, 1080, 365, 1265), pool=mid)
    pickup_has_cost = any(
        any(k in t['text'] for k in ('购买', '充值', '有偿', '宝石', '不足'))
        for t in all_tokens
    )
    if (pickup_header is not None and not pickup_has_cost
            and (pickup_confirm is not None or pickup_cancel is not None)
            and not any(_pull_button_count(t['text']) is not None for t in mid if _within(t, (30, 930, 700, 1050)))):
        result['page'] = 'gacha_pickup_select'
        for slot_idx, pt in PICKUP_SLOT_POINTS.items():
            result['actions'][f'pickup_slot_{slot_idx}'] = dict(
                point=list(pt), effect='navigation', slot=slot_idx, label=f'精选位{slot_idx}'
            )
        if pickup_cancel is not None:
            offer('cancel_pickup', pickup_cancel)
        else:
            result['actions']['cancel_pickup'] = dict(point=[200, 1185], effect='navigation', label='取消')
        confirm_enabled = _green_enabled(image, pickup_confirm)
        result['confirm_pickup_enabled'] = bool(confirm_enabled)
        if pickup_confirm is not None and confirm_enabled:
            offer('confirm_pickup', pickup_confirm)
        return result

    # 4. gacha_hub (`招募` Main Screen)
    top_recruit = find('招募', (0, 0, 220, 85), pool=mid)
    recruit_tab_selected = _recruit_tab_selected(image)
    pull_row_tokens = [
        t for t in mid
        if _within(t, (30, 930, 700, 1050))
        and (_pull_button_count(t['text']) is not None or '日1次限定' in t['text'])
    ]
    if (top_recruit is not None or recruit_tab_selected) and (home_footer is not None or footer_bright) and pull_row_tokens:
        result['page'] = 'gacha_hub'
        jewels_tokens = [
            t for t in good
            if _within(t, (540, 5, 712, 52)) and re.fullmatch(r'\d[\d,]*', t['text'])
        ]
        result['free_jewels'] = int(jewels_tokens[0]['text'].replace(',', '')) if len(jewels_tokens) == 1 else None
        result['footer_free_badge'] = _footer_free_badge_state(
            image,
            all_tokens,
            mid,
            recruit_visible=bool(footer_bright and (recruit_tab_selected or home_footer is not None)),
        )
        banner_kind = _detect_banner_kind(good)
        result['banner_kind'] = banner_kind
        result['banner_signature'] = _banner_signature(image)

        # Gate 1: strictly require explicit `免费` cost inside the green pull button and zero digits/paid/ticket terms.
        candidates = []
        for btn in mid:
            if not _within(btn, (240, 945, 695, 1035)):
                continue
            count = _pull_button_count(btn['text'])
            if count is not None:
                candidates.append((count, btn))
        candidates.sort(key=lambda item: -item[0])

        for pull_count, btn in candidates:
            bx0, by0, bx1, by1 = btn['bbox']
            bcx = (bx0 + bx1) // 2
            col_x0, col_x1 = max(0, bcx - 95), min(720, bcx + 95)
            cost_tokens = [t for t in all_tokens if _within(t, (col_x0, by1 - 4, col_x1, by1 + 58))]
            btn_zone_tokens = [t for t in all_tokens if _within(t, (col_x0, by0 - 15, col_x1, by1 + 60))]
            has_free_label = any(
                t['text'] == '免费' and t['confidence'] >= 0.75 and (t['bbox'][3] - t['bbox'][1]) >= 20
                for t in cost_tokens
            )
            has_cost_disqualifier = any(
                re.search(r'\d', t['text']) or any(k in t['text'] for k in ('付费', '有偿', '张', '招募券', '限定'))
                for t in cost_tokens
            )
            has_zone_disqualifier = any(
                any(k in t['text'] for k in ('1日1次限定', '付费', '有偿', '招募券', '张'))
                for t in btn_zone_tokens
            )
            green_ratio = _green_ratio(image, (bx0 - 25, by0 - 8, bx1 + 25, by1 + 55))
            if has_free_label and not has_cost_disqualifier and not has_zone_disqualifier and green_ratio >= 0.25:
                result['actions']['open_free_pull'] = dict(
                    point=_center(btn['bbox']),
                    effect='navigation',
                    pull_count=pull_count,
                    banner_kind=banner_kind,
                    label=btn['text'],
                )
                break

        if ('open_free_pull' not in result['actions']
                and any('选择精选对象' in t['text'] for t in all_tokens if _within(t, (20, 360, 700, 820)))
                and any(('还剩1次免费' in t['text'] or '1次免费' in t['text']) for t in all_tokens if _within(t, (20, 860, 700, 1120)))):
            setting_token = find('设置', (260, 500, 680, 740), pool=all_tokens)
            if setting_token is not None:
                result['custom_pickup_unconfigured'] = True
                offer('open_pickup_settings', setting_token)

        if _has_right_banner_arrow(image):
            result['actions']['next_banner'] = dict(point=[675, 767], effect='navigation')
        else:
            result['actions']['next_banner'] = dict(swipe=[560, 770, 160, 770], duration_ms=320, effect='navigation')
        if home_footer is not None:
            offer('return_home', home_footer)
        else:
            result['actions']['return_home'] = dict(point=[360, 1250], effect='navigation', label='主页')
        return result

    # 5. Home screen (`主页`)
    if login['page'] == 'home':
        result['page'] = 'home'
        ui = PageIdentity(image)
        recruit_btn = (
            find(('招募', '抽卡', '扭蛋'), (580, 1180, 715, 1280), pool=mid)
            or find('招', (590, 1225, 705, 1275), pool=all_tokens, contains=True)
            or ui.find('招募')
        )
        if recruit_btn is not None:
            offer('open_gacha', recruit_btn)
        elif any('免费' in t['text'] for t in all_tokens if _within(t, (570, 1140, 715, 1205))):
            result['actions']['open_gacha'] = dict(point=[648, 1242], effect='navigation', label='招募')
        result['footer_free_badge'] = _footer_free_badge_state(
            image,
            all_tokens,
            mid,
            recruit_visible=bool(footer_bright and recruit_btn is not None),
        )
        return result

    # 6. Post-draw character/story unlock popup (`关闭` at bottom) without resource terms
    close_popup = find('关闭', (200, 1080, 520, 1260), pool=mid)
    if close_popup is not None and not modal_gacha_copy:
        result['page'] = 'popup'
        offer('close_popup', close_popup)
        return result

    # 7. Animation / card reveal during submitted free pull only (enforced in live.authorize + runner)
    if not result['game_header_detected']:
        result['actions']['advance_draw'] = dict(point=[648, 1218], effect='settlement')
    return result
