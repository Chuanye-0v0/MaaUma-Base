"""New-career setup only: fill an explicitly designated saved support deck.

The caller owns navigation between groups and the friend slot. Input is never
issued here: one observed action is proposed, then acknowledged via submitted()
by the normal setup runner. An existing declaration alone does not opt in.
"""
from __future__ import annotations

import re

import cv2
import numpy as np


# First five positions of the 720x1280 deck. The friend position is never opened.
_OWNED = ((50, 260), (265, 260), (478, 260), (50, 535), (265, 535))
_DECK = re.compile(r'(?:协助|辅助|支援)卡牌?编成')
_PICKER = re.compile(r'(?:(?:选择|更换|变更)(?:协助|辅助|支援)卡|(?:协助|辅助|支援)卡(?:选择|更换|变更))')
_MAX_SCROLLS = 64
_OPEN = 'support_owned_open'
_SCROLL = 'support_owned_scroll'
_PICK = 'support_owned_pick'
_CONFIRM = 'support_owned_confirm'


def _find_art(image, matcher, card_id, top, bottom):
    """Find the requested tile across scroll offsets, then verify against all IDs.

    Match only the central artwork to ignore rarity, level and bonus ribbons.
    The catalog matcher has normalized grayscale templates at ~96x128. Search
    at half resolution to avoid a full catalog comparison for every list tile.
    """
    variants = matcher.templates.get(card_id)
    if not variants:
        return None
    reference = min(variants, key=lambda tile: abs(tile.shape[1] - 96))
    gray = cv2.cvtColor(image[top:bottom], cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (360, gray.shape[0] // 2), interpolation=cv2.INTER_AREA)
    hits = []
    # Standard five-column tiles are 116x155, larger list tiles around 132x176.
    for width in (90, 99, 109, 116, 124, 132, 142, 154, 166):
        w, h = round(width / 2), round(width * 2 / 3)
        dx, dy = round(w * .18), round(h * .25)
        patch = cv2.resize(reference, (w, h), interpolation=cv2.INTER_AREA)[dy:round(h * .63), dx:w-dx]
        scores = cv2.matchTemplate(small, patch, cv2.TM_CCOEFF_NORMED)
        # Ignore clipped first/last rows and neighboring panels.
        full = scores[dy:small.shape[0]-h+dy+1, dx:small.shape[1]-w+dx+1]
        if not full.size:
            continue
        # Multiple nearby scales of the same tile used to exhaust both checks.
        for _ in range(3):
            _, score, _, (x, y) = cv2.minMaxLoc(full)
            if score < .65:
                break
            hits.append((score, 2*x, top+2*y, width, round(width * 4 / 3)))
            full[max(0,y-h//2):y+h//2, max(0,x-w//2):x+w//2] = -1
    checked = []
    for _, x, y, w, h in sorted(hits, reverse=True):
        cx, cy = x+w/2, y+h/2
        if any(abs(cx-a) < w*.32 and abs(cy-b) < h*.32 for a,b in checked):
            continue
        checked.append((cx,cy))
        match = matcher.match(image[y:y+h, x:x+w])
        if match.card_id == card_id:
            return x, y, x+w, y+h
        if len(checked) >= 5:
            break
    return None


def _empty_slot(frame, x, y):
    """Only inspect a known slot of the numbered deck. A fade alone is not a slot."""
    tile = frame[max(0,y-9):y+269, max(0,x-9):x+205]
    gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    center = gray[37:241, 29:185]
    # Empty panels have a plain interior surrounding the central plus.
    if sum(np.std(corner) < 13 for corner in
           (center[:62,:56],center[:62,-56:],center[-62:,:56],center[-62:,-56:])) < 3:
        return False
    edges = cv2.Canny(gray, 32, 84)
    for contour in cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[0]:
        l,t,w,h = cv2.boundingRect(contour)
        if not (165 <= w <= 213 and 222 <= h <= 278):
            continue
        if abs(l+w/2-107) < 12 and abs(t+h/2-139) < 13 and cv2.contourArea(contour) > .85*w*h:
            return True
    # A dashed frame has no closed contour. Require a centered cross then.
    hsv = cv2.cvtColor(tile,cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (30,70,95), (95,255,255))
    for l,t,w,h,area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (18 <= w <= 70 and .78*w <= h <= 1.25*w and .24 < area/(w*h) < .78):
            continue
        if abs(l+w/2-107)<21 and abs(t+h/2-139)<32:
            part = mask[t:t+h,l:l+w]
            if (part[h//2]>0).mean()>.8 and (part[:,w//2]>0).mean()>.8:
                return True
    return False


def _tile_blocked(tokens, bounds):
    x, y, r, b = bounds
    for text, (left, top, right, bottom) in tokens:
        if (x <= (left+right)/2 <= r and y-16 <= (top+bottom)/2 <= b
                and any(word in text for word in ('已编成', '编成中', '重复', '育成优俊少女', '不可选择', '无法编成'))):
            return True
    return False


def _confirm_button(image, tokens):
    """Optional explicit chooser footer after a card tap, never a general dialog."""
    for text, (x, y, r, b) in tokens:
        if text in {'确定', '选择', '更换', '变更'} and y > 930:
            cx, cy = round((x+r)/2), round((y+b)/2)
            bg = cv2.cvtColor(image[cy-18:cy+18, max(0, cx-60):cx+60], cv2.COLOR_BGR2HSV)
            if cv2.inRange(bg, (30, 80, 100), (85, 255, 255)).mean() > 60:
                return cx, cy
    return None


class OwnedSupportPlanner:
    """Reconcile membership, not order: don't churn an already correct team."""

    def __init__(self, *, deck, card_ids, api):
        if (type(deck) is not int or not 1 <= deck <= 10
                or not isinstance(card_ids, (tuple, list)) or len(card_ids) != 5
                or any(type(i) is not int or i <= 0 for i in card_ids) or len(set(card_ids)) != 5):
            raise ValueError('support_owned_plan_invalid')
        self.deck = deck
        self.card_ids = tuple(card_ids)
        self.api = api
        self._card_cache = {}
        self.reset()

    def reset(self):
        self.pending_action = None
        self._offer = None
        self._waiting = 0
        self._slot = self._target = None
        self._scrolls = 0
        self._backwards = False
        self._previous_page = None

    @property
    def pending(self):
        return self.pending_action is not None

    def submitted(self, action):
        if not self._offer or action != self._offer:
            raise ValueError('support_owned_action_not_authorized')
        self.pending_action = action
        self._offer = None
        self._waiting = 0
        if action == _SCROLL:
            self._scrolls += 1

    def _target_info(self):
        card = self.api.catalog().get(self._target, {}) if self._target is not None else {}
        name = card.get('name_cn') or card.get('name_jp') or ''
        title = card.get('title_cn') or card.get('title_jp') or ''
        label = f'{name} {title}'.strip()
        return dict(deck=self.deck, slot=self._slot, card_id=self._target, name=label)

    def _stop(self, reason, message):
        info = self._target_info()
        if self._target is not None:
            message += f" · {info['name']} (ID={self._target})"
        return dict(state='unknown', reason=reason, message=f'卡组 {self.deck} · {message}',
                    owned_support_target=info)

    def _wait(self, reason, message):
        self._waiting += 1
        if self._waiting >= 6:
            return self._stop(reason, message)
        return dict(state='wait', next_phase='setup', reason=reason,
                    owned_support_target=self._target_info())

    def _propose(self, name, point, scale, end=None):
        self._offer = name
        result = dict(state=name, reason=name, support_action=name, next_phase='setup',
                      center=[round(v * scale) for v in point], owned_support_target=self._target_info())
        if end:
            result.update(gesture=[round(v * scale) for v in (*point, *end)], duration_ms=1050)
        return result

    def _not_found(self):
        return self._stop('support_owned_card_not_found', '未找到指定自有卡，请检查持有情况和筛选条件')

    def _picker(self, image, tokens, scale):
        if self.pending_action in (_PICK, _CONFIRM):
            if self.pending_action == _PICK:
                confirm = _confirm_button(image, tokens)
                if confirm:
                    return self._propose(_CONFIRM, confirm, scale)
            return self._wait('support_owned_change_unverified', '未返回卡组确认换卡结果')
        if any('无符合' in t or '没有符合' in t for t, _ in tokens):
            return self._not_found()
        top = max([90] + [int(box[3]) for t, box in tokens if box[1] < 140 and _PICKER.search(t)])
        bottom = min([1060] + [int(box[1]) for t, box in tokens if box[1] >= 900 and
                               re.search('筛选|升序|降序|确定|以.*排序', t)])
        tile = _find_art(image, self.api.matcher(), self._target, top, bottom)
        if tile:
            if _tile_blocked(tokens, tile):
                return self._stop('support_owned_card_unavailable', '目标卡不可编成')
            x, y, r, b = tile
            return self._propose(_PICK, ((x+r)//2, (y+b)//2), scale)
        grid = cv2.cvtColor(image[top:bottom, 28:680], cv2.COLOR_BGR2GRAY)
        if grid.std() < 10:
            return self._wait('support_owned_list_unreadable', '自有卡列表未显示')
        signature = cv2.resize(grid, (48, 56), interpolation=cv2.INTER_AREA)
        if self._previous_page is not None and cv2.absdiff(signature, self._previous_page).mean() < 3:
            # Wait out swipe latency before deciding this was the last page.
            if self._waiting < 2:
                return self._wait('support_owned_scroll_settling', '等待卡片列表滚动')
            if self._backwards:
                return self._not_found()
            # The game can reopen at a previous scroll position. Cover the
            # earlier rows on the way back, then stop at the opposite end.
            self._backwards = True
        if self._scrolls >= _MAX_SCROLLS:
            return self._not_found()
        self._previous_page = signature
        start, end = (540, bottom-86), (540, bottom-504)
        if self._backwards:
            start, end = end, start
        return self._propose(_SCROLL, start, scale, end)

    def _read_cards(self, image):
        # Each catalog pass compares hundreds of references. Reuse only an
        # identical crop from this slot; the group is checked on every frame.
        matcher = self.api.matcher()
        for i, (x, y) in enumerate(_OWNED):
            crop = image[y:y+260, x:x+196]
            pixels = crop.tobytes()
            if i not in self._card_cache or self._card_cache[i][0] != pixels:
                self._card_cache[i] = pixels, matcher.match(crop).card_id
        return [self._card_cache[i][1] for i in range(5)]

    def _deck(self, image, tokens, scale, *, require_target):
        group = self.api.deck_index(image)
        if group is None:
            return self._wait('support_deck_index_unverified', '正在确认卡组编号')
        if group != self.deck:
            if self.pending or require_target:
                return self._stop('support_owned_deck_changed', '换卡过程中卡组编号已改变')
            return None  # Existing route navigates to the requested group.
        if self.pending_action in (_OPEN, _SCROLL):
            return self._wait('support_owned_picker_unverified', '未进入自有协助卡选择页')

        catalog = self.api.catalog()
        for cid in self.card_ids:
            if cid not in catalog:
                self._target = cid
                return self._stop('support_owned_card_unavailable', '缺少指定支援卡的图鉴数据')
        cards = self._read_cards(image)
        if self.pending:
            if cards[self._slot] != self._target:
                return self._wait('support_owned_change_unverified', f'自有第 {self._slot+1} 位未读到目标卡')
            self.reset()

        missing = [cid for cid in self.card_ids if cid not in cards]
        if not missing:
            self.reset()
            return None  # All five verified. Let the existing friend flow run.
        # Wait for portraits to finish fading in. Never open a slot solely
        # because an animation made a currently equipped card unreadable.
        for i, (x, y) in enumerate(_OWNED):
            if cards[i] is None:
                empty = any((text in ('+', '＋') or '请选择' in text or '未编成' in text)
                            and x <= (l+r)/2 < x+196 and y <= (t+b)/2 < y+260
                            for text, (l, t, r, b) in tokens)
                if not empty and not _empty_slot(image,x,y):
                    return self._wait('support_owned_slot_unverified', f'未识别自有第 {i+1} 位卡面')
        unwanted = [i for i, cid in enumerate(cards) if cid not in self.card_ids]
        if not unwanted:
            return self._wait('support_owned_slot_unverified', '自有卡位识别重复')
        # An alternate version of the same character must replace that
        # character's existing card, otherwise the game disables the new card.
        by_character = {catalog[cid]['character_id']: cid for cid in missing if catalog[cid].get('character_id')}
        # A borrowed version of the same character makes an owned tile
        # unavailable. Defer that edit to the existing, verified borrow flow.
        friend_id = self.api.matcher().match(image[535:795,478:674]).card_id
        friend = catalog.get(friend_id) or {}
        conflict = by_character.get(friend.get('character_id'))
        if conflict and friend.get('type') != 'group' and catalog[conflict].get('type') != 'group':
            if all(cards) or len(missing) == 1:
                self._target = conflict
                self._slot = unwanted[0]
                return self._stop('support_owned_borrow_first', '旧借卡与目标自有卡同角色，请先更换借卡')
            missing.remove(conflict)
            by_character.pop(friend.get('character_id'), None)
            unwanted.sort(key=lambda i: cards[i] is not None)
        self._slot = unwanted[0]
        self._target = missing[0]
        for i in unwanted:
            same = by_character.get(catalog.get(cards[i], {}).get('character_id'))
            if same:
                self._slot, self._target = i, same
                break
        x, y = _OWNED[self._slot]
        return self._propose(_OPEN, (x+98, y+130), scale)

    def analyze_deck(self, image, tokens, *, scale=1.0):
        """Called after normal group navigation. None means the five matched."""
        return self._analyze(image, tokens, scale, require_target=True)

    def analyze(self, image, tokens, *, scale=1.0):
        """Route an in-flight action through the chooser or back to the deck."""
        return self._analyze(image, tokens, scale, require_target=False)

    def _analyze(self, image, tokens, scale, *, require_target):
        self._offer = None
        visible = [(''.join(t['text'].split()), t['bbox']) for t in tokens
                   if t.get('confidence', 1) >= .80 and len(t.get('bbox', ())) == 4]
        # On CN the deck title is below the TP bar at y=163. The group below it can be renamed.
        title = ''.join(t for t, box in visible if box[1] < 200)
        deck_header = _DECK.search(title) or any(t.startswith('卡组') and 180 < box[1] < 260
                                                 for t, box in visible)
        picker = _PICKER.search(title) and '好友' not in title
        if not require_target and not self.pending and not deck_header and not picker:
            return None
        if image.shape[:2] != (1280, 720):
            return self._stop('support_owned_layout_unverified', '未能识别卡组页面尺寸')
        try:
            if require_target:
                return self._deck(image, visible, scale, require_target=True)
            if picker:
                if not self.pending:
                    return self._stop('support_owned_picker_unbound', '请返回指定卡组后继续')
                return self._picker(image, visible, scale)
            if deck_header and '好友协助卡' not in title:
                return self._deck(image, visible, scale, require_target=False)
            if self.pending:
                return self._wait('support_owned_transition_unverified', '等待自有卡页面切换')
            return None
        except (OSError, ValueError) as exc:
            if not isinstance(exc, OSError) and not str(exc).startswith(
                    ('Cannot decode card image', 'No support-card reference', 'support_catalog_invalid')):
                raise
            return dict(state='unknown', reason='support_owned_catalog_unavailable',
                        message=f'卡组 {self.deck} · 无法读取本地支援卡图鉴')
