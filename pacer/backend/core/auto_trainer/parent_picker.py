"""Select previously trained parents on the ordinary 720 x 1280 setup screen.

The finished-horse library and the inheritance chooser are different pages.
Only the latter is navigable here. The runner owns all input, the final pair's
Continue button and the TP / rental boundaries. A missing plan changes nothing.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from unicodedata import normalize

import cv2
import numpy as np

from core.auto_trainer.parent_identity import normalize_parent_selection, select_parent


_OPEN = 'parent_open'
_TAB = 'parent_switch_tab'
_SCROLL = 'parent_scroll'
_PICK = 'parent_select'
_CONFIRM = 'parent_confirm'
# The five score pills follow the same columns as parent_library_observer.
_COLUMNS = (90, 223, 356, 489, 622)
_OWN = ('名人堂', '殿堂', '自有', '自己的')
_FRIEND = ('租借', '借用', '租用', '好友', '出借')


@lru_cache(maxsize=1)
def _portraits():
    # Pacer and the daily backend are sibling trees with separate core packages.
    # Use the shipped index only. Never consult a different account's cache.
    root = Path(__file__).resolve().parents[2]
    for base in (root.parents[1] / 'backend', root, root / 'bridges/skills/backend'):
        path = base / 'data/uma_portrait_index.npz'
        if path.is_file():
            with np.load(path, allow_pickle=False) as bank:
                return tuple(zip(bank['ids'].astype(str).tolist(), bank['templates']))
    raise FileNotFoundError('uma_portrait_index.npz')


def _portrait(image, x, y):
    # Compare the face interior only. A circular rank badge covers the top
    # right and the selection brackets overlap the icon's outer corners.
    bank = _portraits()
    # The portrait diameter differs slightly between five-column list versions.
    scores = {}
    for half in (51, 47):
        tile = image[y-half:y+half, x-half:x+half]
        if tile.shape[:2] != (2*half, 2*half):
            return None
        patch = cv2.resize(tile, (32, 32), interpolation=cv2.INTER_AREA)[5:25, 7:25]
        for key, ref in bank:
            match = float(cv2.matchTemplate(ref, patch, cv2.TM_CCOEFF_NORMED).max())
            scores[key] = max(scores.get(key, -1.), match)
    best = sorted(((score, key) for key, score in scores.items()), reverse=True)[:2]
    if len(best) < 2 or best[0][0] < .80 or best[0][0]-best[1][0] < .06:
        return None
    return best[0][1]


def _tokens(tokens):
    rows = []
    for t in tokens:
        if t.get('confidence', 1) < .8 or len(t.get('bbox', [])) != 4:
            continue
        l, y, r, b = t['bbox']
        text = ''.join(normalize('NFKC', t['text']).split())
        rows.append((text, round((l+r)/2), round((y+b)/2)))
    return rows


def _green(hsv, x, y, dx, dy):
    patch = hsv[y-dy:y+dy, x-dx:x+dx]
    return bool(patch.size and cv2.inRange(patch, (32, 85, 120), (85, 255, 255)).mean() > 50)


def _highlight(hsv, x, y):
    # The favourite badge can hide the middle of the upper-left arc.
    # Its tips remain visible just beyond the icon. Keep both bottom corners.
    lower = all(_green(hsv,x+dx,y+49,15,15) for dx in (-49,49))
    return lower and (_green(hsv,x-49,y-49,15,15) or (
        _green(hsv,x-64,y-42,9,11) and _green(hsv,x-44,y-61,9,7)))


def _summary_control(hsv, rows, side):
    # Page bounds come from the normal CN inheritance observer. Prefer the
    # localized change button. An empty cell requires the actual plus glyph.
    x0, x1 = (45, 350) if side == 'left' else (370, 675)
    changes = [(x, y) for text, x, y in rows if text in ('更改', '变更')
               and x0 < x < x1 and 735 < y < 935]
    if len(changes) == 1:
        return 'filled', changes[0]
    patch = hsv[704:858, x0:x0+145]
    green = cv2.inRange(patch, (36, 100, 135), (85, 255, 255))
    for contour in cv2.findContours(green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not (18 <= w <= 57 and .8 < w/h < 1.25):
            continue
        shape = green[y:y+h, x:x+w]
        around = patch[max(y-14, 0):y+h+14, max(x-14, 0):x+w+14]
        if (shape[:, w//2].mean() > 190 and shape[h//2].mean() > 190
                and .28 < shape.mean()/255 < .75
                and ((around[:, :, 1] < 65) & (around[:, :, 2] > 175)).mean() > .62):
            return 'empty', (x0+x+w//2, 704+y+h//2)
    return None, None


def _tab_pair(rows):
    own = [(x, y) for text, x, y in rows if 45 < x < 350 and 485 < y < 735
           and any(label in text for label in _OWN)]
    friend = [(x, y) for text, x, y in rows if 365 < x < 680 and 485 < y < 735
              and any(label in text for label in _FRIEND)]
    for left in own:
        for right in friend:
            if abs(left[1]-right[1]) < 24:
                return {'own': left, 'friend': right}
    return None


def _score_cells(hsv, rows, top, bottom):
    """Only read the white points pills below complete five-column portraits."""
    cells = []
    for text, cx, cy in rows:
        if not (top+122 <= cy < bottom and re.fullmatch(r'\d{1,5}|\d{1,2},\d{3}', text)):
            continue
        x = min(_COLUMNS, key=lambda col: abs(col-cx))
        if abs(cx-x) > 16:
            continue
        strip = hsv[cy-6:cy+7, x-46:x+47]
        if ((strip[:, :, 1] < 65) & (strip[:, :, 2] > 205)).mean() < .55:
            continue
        score = int(text.replace(',', ''))
        if not score or any(old[0] == x and abs(old[1]+73-cy) < 14 for old in cells):
            continue
        cells.append((x, cy-73, score))
    return sorted(cells, key=lambda cell: (cell[1], cell[0]))


class ParentPicker:
    """One acknowledged setup gesture at a time, scoped to explicitly supplied sides."""

    def __init__(self, selection):
        self.targets = normalize_parent_selection(selection) or {}
        self._sides = [s for s in ('left', 'right') if s in self.targets]
        self._offer = None
        self.pending_action = None
        self._reset_page()

    @property
    def complete(self):
        return not self._sides

    def _reset_page(self):
        self._reads = 0
        self._scrolls = 0
        self._adjustments = 0
        self._reverse = False
        self._view = None
        self._picked = None

    def submitted(self, action):
        if not self._offer or action != self._offer['parent_action']:
            raise ValueError('parent_action_not_authorized')
        if action == _SCROLL:
            self._scrolls += 1
            if self._offer.get('partial_score'):
                self._adjustments += 1
        self.pending_action = action
        self._offer = None
        self._reads = 0

    def _stop(self, reason, text):
        side = self._sides[0]
        target = self.targets[side]
        label = target.get('character_name') or target.get('variant_id') or ''
        score = target.get('score')
        return dict(state='unknown', reason=reason, parent_side=side,
                    message=('左侧' if side == 'left' else '右侧') + '种马 ' + label +
                    (f'（{score} 分）' if score else '') + '：' + text)

    def _wait(self, reason, text):
        self._reads += 1
        if self._reads >= 6:
            return self._stop(reason, text)
        return dict(state='wait', next_phase='setup', reason=reason)

    def _propose(self, action, point, end=None):
        center = [round(v*self._scale) for v in point]
        data = dict(state=action, reason=action, parent_action=action, next_phase='setup',
                    center=center, parent_side=self._sides[0])
        if end:
            data.update(gesture=center+[round(v*self._scale) for v in end], duration_ms=750)
        if self._picked:
            data['parent_candidate'] = self._picked
        self._offer = data
        return data

    def _summary(self, hsv, rows):
        state, point = _summary_control(hsv, rows, self._sides[0])
        if self.pending_action == _CONFIRM:
            if state != 'filled':
                return self._wait('parent_selection_unverified', '未看到已选种马，请确认。')
            self._sides.pop(0)
            self.pending_action = None
            self._reset_page()
            if self.complete:
                return None
            state, point = _summary_control(hsv, rows, self._sides[0])
        if self.pending_action:
            return self._wait('parent_chooser_not_open', '未确认种马列表，请手动核对。')
        if self.targets[self._sides[0]]['source'] != 'own':
            return self._stop('parent_rental_requires_user', '请手动选择借用种马。')
        if not self.targets[self._sides[0]].get('score'):
            return self._stop('parent_score_missing', '缺少成品评价分，请补录分数或手动选择。')
        if not point:
            return self._wait('parent_slot_unverified', '未识别到加号或更改按钮。')
        return self._propose(_OPEN, point)

    def _chooser(self, image, hsv, rows, tabs):
        if not self.pending_action:
            return self._stop('parent_chooser_unbound', '请先返回双亲选择页。')
        if self.pending_action == _CONFIRM:
            return self._wait('parent_selection_unverified', '未返回双亲选择页，请核对。')
        target = self.targets[self._sides[0]]
        source = target['source']
        active = [key for key, point in tabs.items() if _green(hsv, *point, 54, 17)]
        if len(active) != 1:
            return self._wait('parent_source_unverified', '未辨明自有或借用页签。')
        if active[0] != source:
            if self.pending_action == _OPEN:
                return self._propose(_TAB, tabs[source])
            return self._wait('parent_source_unverified', '未切到目标页签。')
        top = tabs[source][1]+29
        bottom = min([1032]+[y-18 for t, x, y in rows if y > 890 and
                              any(w in t for w in ('筛选', '排序', '升序', '降序'))])
        cells = _score_cells(hsv, rows, top, bottom)
        # CN shows about one and a half rows above the sort bar. A clipped
        # score is a scroll cue only, never sufficient to select a horse.
        if self.pending_action != _PICK and self._adjustments < 2 and not any(
                score == target.get('score') for _, _, score in cells):
            for text, cx, cy in rows:
                if (top+26 < cy < top+122 and
                        min(abs(x-cx) for x in _COLUMNS) <= 16 and
                        text.replace(',', '') == str(target.get('score'))):
                    y = top + 58
                    offer = self._propose(_SCROLL, (510,y), (510,y+min(105,top+160-cy)))
                    offer['partial_score'] = True
                    return offer
        if not cells:
            return self._wait('parent_score_hidden', '请将列表显示切为评价分并检查筛选。')
        choices = []
        for x, y, score in cells:
            if score != target.get('score'):
                continue
            vid = _portrait(image, x, y)
            choices.append(dict(source=source, score=score, variant_id=vid, point=[x, y]))
        selection = select_parent(target, choices)
        if selection['status'] == 'ambiguous' or (len(choices)>1 and any(not row['variant_id'] for row in choices)):
            return self._stop('parent_candidate_ambiguous', '同分候选无法区分，请手选。')
        if selection['status'] == 'matched':
            candidate = choices[selection['index']]
            point = candidate['point']
            if self._picked and (
                    self._picked['variant_id'] != candidate['variant_id'] or
                    any(abs(a-b) > 15 for a, b in zip(self._picked['point'], point))):
                return self._wait('parent_target_moved', '选中项已改变，请核对。')
            self._picked = candidate
            if not _highlight(hsv, *point):
                if self.pending_action == _PICK:
                    return self._wait('parent_selected_not_verified', '未看到目标卡的选中标记。')
                return self._propose(_PICK, point)
            for text, x, y in rows:
                if text in ('确定', '选择', '决定', '确认') and 210 < x < 520 and 1010 < y < 1150:
                    if _green(hsv, x, y, 90, 22):
                        return self._propose(_CONFIRM, (x, y))
            return self._wait('parent_confirm_unverified', '确定按钮未就绪，请核对。')
        if self.pending_action == _PICK or selection['status'] == 'insufficient':
            return self._wait('parent_identity_unverified', '未能用衣装和评价分确认，请手选。')
        signature = cv2.resize(cv2.cvtColor(image[top:bottom, 30:685], cv2.COLOR_BGR2GRAY),
                               (68, 40), interpolation=cv2.INTER_AREA)
        if self._view is not None and cv2.absdiff(signature, self._view).mean() < 3:
            if self._reads < 2:
                return self._wait('parent_scroll_settling', '等待种马列表滚动。')
            if self._reverse:
                return self._stop('parent_not_found', '当前列表没有匹配成品，请检查筛选或手选。')
            self._reverse = True
        if self._scrolls >= 90:
            return self._stop('parent_not_found', '已到检索上限，请检查筛选或手选。')
        self._view = signature
        start = (510, bottom-30)
        # A 160px drag travelled 235px on MuMu, skipping the next full row.
        end = (510, max(top+98, start[1]-102))
        return self._propose(_SCROLL, end, start) if self._reverse else self._propose(_SCROLL, start, end)

    def analyze(self, image, tokens, *, scale=1., source=None):
        self._offer = None
        if self.complete:
            return None
        self._scale = scale
        rows = _tokens(tokens)
        text = ''.join(t for t, _, _ in rows)
        if self.pending_action and any(word in text for word in ('支付', '是否借用', '确认借用', '是否租借', '消耗金币', '关注该', '购买')):
            return self._stop('parent_rental_requires_user', '出现借用或消耗确认，请手动处理。')
        title = '选择继承' in text or '继承优俊少女' in text
        summary = all(w in text for w in ('第1人', '第2人')) and (title or '契合度' in text)
        tabs = _tab_pair(rows)
        if not summary and not tabs:
            if self.pending_action:
                return self._wait('parent_transition_unverified', '未看到种马列表或双亲选择页。')
            if title:
                return self._wait('parent_header_unverified', '无法确认两位直亲位置。')
            return None
        if image.shape[:2] != (1280, 720):
            return self._stop('parent_layout_unknown', '未识别到标准竖屏布局。')
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        try:
            if tabs and (title or self.pending_action):
                return self._chooser(image, hsv, rows, tabs)
            if summary:
                return self._summary(hsv, rows)
        except (OSError, ValueError, KeyError):
            return self._stop('parent_index_unavailable', '种马头像索引不可用。')
        return None
