"""CN portrait observations. Never infer safety from missing failure rates."""
from __future__ import annotations

import re
from ..career_runtime.screen import canonical, norm
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from ..auto_trainer.training_current_stats import read_training_current_stats
from ..career_runtime.timing import measure, timed
from ..lightweight_gain_reader import LightweightGainReader
from ..uaf_capture.cn_probe import _CN_TRAINING, analyze_frame, build_ocr
from ..uaf_perception.color_classifier import classify_color
from ..uaf_perception.region_text_cache import RegionTextCache
from ..uaf_perception.ocr_backend import RapidOcrBackend
from ..uaf_perception.portrait_matcher import CharacterAvatarBank, UafPortraitMatcher

SLOTS = ('speed', 'stamina', 'power', 'guts', 'wisdom')
COLORS = ('blue', 'red', 'yellow')
TEAMS = ('球类', '格斗', '自由')
SLOT_X = (104, 232, 360, 488, 616)
MOODS = {'极差': 1, '很差': 1, '较差': 2, '不佳': 2, '普通': 3, '良好': 4,
         '上佳': 4, '极佳': 5, '绝佳': 5}
DATE = re.compile(r'(初级|经典|高级|资深|新手)级?(\d{1,2})月(上|下|前|后)半')
CLOCKS = (24, 36, 48, 60, 72)


def restricted_training_slots(im, tab):
    """Return the four dimmed controls of a one-choice UAF turn, or no evidence.

    The badges and linked arrows light up even on disabled controls. Measure
    the artwork inside the tiles, away from labels, sparkles and the bottom edge.
    Called only on an independently verified training preview.
    """
    if (not tab or tab.get('selected') is not True
            or type(tab.get('slot')) is not int or tab['slot'] not in range(5)
            or type(tab.get('risk')) is not int or not 0 <= tab['risk'] <= 100):
        return ()
    slot = tab['slot']
    colors = tab.get('colors') or []
    if len(colors) != 5 or any(c not in COLORS for c in colors) or colors[slot] != tab.get('color'):
        return ()

    return _dimmed_peers(im, slot)


def _dimmed_peers(im, slot):
    if not isinstance(im, np.ndarray) or im.dtype != np.uint8 or im.shape != (1280, 720, 3):
        return ()
    peers = tuple(i for i in range(5) if i != slot)
    for i in (*peers, slot):
        x = SLOT_X[i]
        roi = im[1043:1104, x-44:x+44]
        value = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 2]
        bright = np.count_nonzero(value > 214) / value.size
        if i == slot:
            return peers if bright >= .28 else ()
        # Most turns exit on the first bright peer. Black or blank is not a lock.
        if bright > .05 or np.count_nonzero(value >= 136) <= .15 * value.size or value.std() < 10:
            return ()
    return ()


def _restricted_peer_color(im, x, selected_color):
    """Read below the hint badge. Linked tiles are raised by 16 px."""
    candidates = set()
    for y, linked in ((1024, True), (1040, False)):
        swatch = classify_color(im[y-4:y+5, x+30:x+45])
        if swatch.confidence >= .63 and (swatch.color == selected_color) == linked:
            candidates.add(swatch.color)
    return candidates.pop() if len(candidates) == 1 else None


def _peer_fallback_color(im, cx):
    """Fallback to clean right-side swatch when Lv/badge clips cx+22 on a peer tile."""
    candidates = set()
    for y in (1026, 1042):
        swatch = classify_color(im[y-4:y+5, cx+30:cx+45])
        if swatch.confidence >= .63:
            candidates.add(swatch.color)
    return candidates.pop() if len(candidates) == 1 else None


def int_token(text, high, prefix='', suffix='', low=0):
    match = re.fullmatch(prefix+r'([0-9]{1,4})'+suffix, text)
    if match and low <= int(match[1]) <= high:
        return int(match[1])
    return None


def parse_turn(text, remaining=None, *, expected=None, countdown=None):
    date = norm(text)
    if '出道前' in date:
        if remaining is not None and 0 <= remaining <= 11:
            return 11 - remaining
        if countdown is not None and 12 <= countdown <= 23:
            return 23 - countdown
    if '出道' in date and '前' not in date and ('比赛日' in date or '出道战' in date):
        return 11
    if m := DATE.search(date):
        offset = {'初级': 0, '新手': 0, '经典': 24, '高级': 48, '资深': 48}[m[1]]
        if 1 <= int(m[2]) <= 12 and (offset or int(m[2]) >= 7):
            return offset + 2*(int(m[2])-1) + int(m[3] in '下后')
    if '总决赛' in date or 'URA' in date:
        stage = 72 if re.search('预赛|预选', date) else 74 if re.search('半决赛|准决赛', date) else 76
        if '比赛日' in date:
            return stage + 1
        if remaining == 1 and re.search('预赛|预选|半决赛|准决赛|URA.*决赛', date):
            return stage
        if expected in (stage, stage + 1):
            return expected
    return None


@timed('ocr.stats')
def numeric_stats(frame):
    raw = read_training_current_stats(frame)['values']
    return [raw.get(k) for k in (*SLOTS, 'skill_pt')]


def vitality(frame):
    """Fractional measure of the gauge, 278 pixels of fill at the 100 cap."""
    # At 123 max vitality the border sits at x=573. Keep its white
    # outer rim in the search, without entering the mood badge.
    line = frame[162, 228:590]
    gray = np.ptp(line, axis=1) < 14
    lum = line.mean(axis=1)
    edges = [int(i) for i in np.flatnonzero(gray & (lum > 30) & (lum < 122))
             if i >= 276 and i+4 < len(line) and lum[i-4:i].max() > 217 and lum[i+1:i+5].max() > 217]
    if not edges:
        return None, None, None
    width = edges[0]-4
    hsv = cv2.cvtColor(line[:width][None, :, :], cv2.COLOR_BGR2HSV)[0]
    missing = np.flatnonzero(hsv[:, 1] < 84)
    fill = int(missing[0]) if len(missing) else width
    bright = np.flatnonzero(hsv[:fill, 2] >= 190)
    spent = fill-int(bright[-1])-1 if len(bright) else fill
    cap = round(width*100/278)
    return round(fill*cap/width), cap, -round(spent*cap/width)


def _pink_blobs(frame):
    h, s, v = cv2.split(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV))
    return cv2.connectedComponentsWithStats(((h >= 160) & (h <= 177) & (s > 122) &
                                              (v > 182)).astype(np.uint8))[2][1:]


def _friend_badge(frame, blobs):
    for x, y, w, h, area in blobs:
        if not (306 <= x <= 325 and 1032 <= y <= 1087 and 31 <= w <= 50 and 29 < h <= 52):
            continue
        if area < 360 or not (0.68 <= (w / max(h, 1)) <= 1.42):
            continue
        patch = frame[y:y+h, x:x+w]
        if patch.size and float(np.mean(patch.min(axis=2) >= 210)) >= 0.16:
            return True
    return False


def _pink_badge(blobs, home):
    for x, y, w, h, area in blobs:
        if (min(abs(x-c) for c in ((480,408) if home else (123,))) < 8 and 26 <= w <= 39 and 24 <= h <= 45 and area > 175
                and (1018 < y < 1090 if home else 630 < y < 716)):
            return tuple(int(v) for v in (x+5, y+5, x+w-5, y+h-5))
    return None


def _readable_flag(frame, x, y, width=87, height=48):
    roi = frame[y:y+height, x:x+width]
    return float(np.mean(roi.min(axis=2) >= 218)) > .14


def in_summer_camp(turn):
    return turn in (36, 37, 38, 39, 60, 61, 62, 63)


def clinic_point(turn):
    # Summer combines rest and outing. Three bottom controls replace four.
    return (175 if in_summer_camp(turn) else 115, 1122)


def clinic_available(frame, turn):
    x = 132 if in_summer_camp(turn) else 57
    return _readable_flag(frame, x, 1089)


def _avatars(frame, matcher, slot):
    """Map the portrait rail only into the established TW portrait matcher."""
    out = []
    for index in range(5):
        y = round(184 + index*113.8)
        lane = frame[y:y+111, 588:696]
        tile = cv2.resize(lane, (91, 94), interpolation=cv2.INTER_AREA)
        rail = tile[76:91, 7:83]
        lum = rail.mean(axis=2)
        gray = (np.ptp(rail, axis=2) <= 28) & (lum > 36) & (lum < 165)
        header = tile[80:86, 13:76]
        h, s, v = cv2.split(cv2.cvtColor(header, cv2.COLOR_BGR2HSV))
        gold = ((h >= 12) & (h <= 39) & (s > 75) & (v > 160)).mean()
        track = (gray.mean(axis=1) > .46).sum() >= 2 or gold > .37
        if not track:
            # Left/right endcaps remain dark even on a filled bond rail.
            caps = np.concatenate((rail[:, 0:5], rail[:, -5:]), axis=1)
            if np.mean((np.ptp(caps, axis=2) < 23) & (caps[:, :, 1] < 151)) < .20:
                continue
        hsv = cv2.cvtColor(tile, cv2.COLOR_BGR2HSV)
        hint = int(np.count_nonzero((hsv[:27, 64:, 0] >= 157) & (hsv[:27, 64:, 1] > 115))) > 76
        left, right = hsv[29:64, 3:10], hsv[29:64, 82:89]
        cool = ((left[:,:,0] >= 88) & (left[:,:,0] <= 168) & (left[:,:,1] > 90) & (left[:,:,2] > 185))
        warm = ((right[:,:,0] >= 18) & (right[:,:,0] <= 85) & (right[:,:,1] > 90) & (right[:,:,2] > 185))
        shining = bool(cool.mean() > .15 and warm.mean() > .15)
        match = matcher.match(tile, clean=not (hint or shining))
        if not match['matched_kind']:
            continue
        n = match['card_slot']
        if n is not None and any(row['card_slot'] == n for row in out):
            continue
        filled = ((s > 94) & (v > 88)).mean(axis=0) > .42
        bond = 100 if gold > .56 else min(100, round(100*float(filled.mean())/.92))
        if shining:
            bond = max(80, bond)
        out.append(dict(card_slot=n, card_id=match['card_id'], kind=match['matched_kind'],
                        score=round(float(match['match_score']), 3), lane=index,
                        bond_estimate=bond, hint=hint, shining=shining))
    return out


def _row_values(raw):
    values = []
    for k in (*SLOTS, 'skill_pt'):
        field = raw[k]
        parts = field['rows']
        if all(x['occupancy'] == 'absent' for x in parts):
            values.append(0)
        elif all(x.get('value') is not None or x['occupancy'] == 'absent' for x in parts):
            values.append(sum(int(x.get('value') or 0) for x in parts))
        else:
            values.append(None)
    return values


def _screen_recognition_engine(engine):
    """Give UAF page scans a private recognizer. The shared reader stays unchanged."""
    from copy import copy
    from ..career_runtime.timing import count

    try:
        from onnxruntime import InferenceSession

        rec = engine.text_rec
        reader = copy(rec.session)
        original = reader.session
        if original.get_providers() != ['CPUExecutionProvider']:
            count('screen_rec_original')
            return engine
        current = original.get_session_options()
        options = reader._init_sess_opts(dict(
            intra_op_num_threads=current.intra_op_num_threads,
            inter_op_num_threads=current.inter_op_num_threads,
        ))
        options.enable_cpu_mem_arena = True
        options.enable_mem_pattern = False
        reader.session = InferenceSession(original._model_path, sess_options=options,
                                          providers=reader._get_ep_list())
        reader._verify_providers()
        private = copy(engine)
        private.text_rec = copy(rec)
        private.text_rec.session = reader
    except Exception:
        # If a particular runtime does not support private sessions, keep the stock engine.
        count('screen_rec_original')
        return engine
    count('screen_rec_arena_v1')
    return private


class Vision:
    def __init__(self, deck, db_path):
        self.engine = build_ocr()
        self._screen_engine = _screen_recognition_engine(self.engine)
        self.ocr = RapidOcrBackend(max_workers=4)
        self._region_text = RegionTextCache()
        self.gains = LightweightGainReader()
        self.matcher = None
        if deck:
            self.bind_deck(deck,db_path)

    def bind_deck(self,deck,db_path):
        self.matcher = UafPortraitMatcher.from_deck(deck,avatar_bank=CharacterAvatarBank.load(),card_db_path=Path(db_path))

    def read(self, im, boxes, threshold=.60, *, reuse=False):
        crops = [im[y:b,x:r] for x,y,r,b in boxes]
        # Only training previews opt in. All confirmations and HUD rereads stay fresh.
        cache = getattr(self, '_region_text', None) if reuse else None
        if cache is not None:
            values = cache.read(crops, self.ocr.read_batch)
        else:
            values = self.ocr.read_batch(crops)
        return [norm(text) if score >= threshold else '' for text,score in values]

    @timed('ocr.screen')
    def scan(self, im):
        return analyze_frame(im, ocr=self._screen_engine)

    def hud(self, im, *, expected=None):
        blobs = _pink_blobs(im)
        badge = _pink_badge(blobs, True)
        boxes = [(4, 4, 100, 40), (155, 37, 370, 72), (18, 65, 91, 125),
                 (482, 137, 710, 190), (14, 149, 93, 184), (186, 73, 635, 121),
                 (16, 62, 148, 128), (285, 990, 439, 1040), (544, 1124, 663, 1193)]
        boxes += [(26,y-14,132,y+14) for y in (402,507,612)]
        boxes += [(30,y-15,126,y+17) for y in (354,460,565)]
        if badge:
            boxes.append(badge)
        vals = self.read(im, boxes)
        title, date, remaining, mood_str, countdown, goal, race, train_button, race_button = vals[:9]
        rem = int_token(remaining, 77)
        count = int_token(countdown, 23)
        turn = parse_turn(date+' '+goal+' '+race, rem, expected=expected, countdown=count)
        hp, cap, _ = vitality(im)
        consults = int_token(vals[15], 3) if badge else None
        mood = next((v for k,v in MOODS.items() if k in mood_str), None)
        total = [int_token(x, 500, '等级') for x in vals[9:12]]
        heat = [int_token(x, 5, '剩余', '次') for x in vals[12:15]]
        friend = _friend_badge(im, blobs)
        return dict(title=title, date=date, remaining=rem, turn=turn, vital=hp, max_vital=cap,
                    stats=numeric_stats(im), mood=mood, countdown=count, goal=goal,
                    race_day='比赛日' in race, consultation_remaining=consults, totals=total,
                    heat_remaining=heat, friend_badge=friend, train_button=train_button,
                    race_button=race_button, clinic_bright=clinic_available(im, turn))

    def detail(self, im, totals=None):
        boxes = [(181,39,531,91)]
        for y in (220,514,809):
            boxes.extend((x-38,y-16,x+38,y+16) for x in (312,390,467,544,621))
            boxes.append((70,y+58,190,y+105))
        result = self.read(im, boxes, .69)
        if '竞技项目详情' not in result[0]:
            return None
        grid = []
        for idx in range(3):
            start = idx*6+1
            line = [int_token(z, 100, '等级', low=1) for z in result[start:start+5]]
            total = int_token(result[start+5], 500)
            valid = [total]
            if totals:
                valid.append(totals[idx])
            if None in line or sum(line) not in valid:
                y = (220,514,809)[idx]
                tighter = self.read(im,[(x-32,y-13,x+32,y+13) for x in (312,390,467,544,621)],.83)
                alternate = [int_token(z,100,'等级',low=1) for z in tighter]
                if None not in alternate and sum(alternate) in valid:
                    line = alternate
            grid.append(line if None not in line and sum(line) in valid else None)
        return grid

    def preview(self, im, slot, *, with_cards=True):
        """Return only the selected stable preview, never fill in an unread risk."""
        x = SLOT_X[slot]
        badge = _pink_badge(_pink_blobs(im), False)
        boxes = [(7, 6, 104, 39), (92, 232, 297, 274), (x-77,907,x+74,951),
                 (x+3,912,x+66,952), (x-51,955,x-1,984), (x-37,955,x-4,984),
                 (x-33,958,x-9,981), (x-31,980,x+31,1009), (x-44,1113,x+45,1154)]
        if badge:
            boxes.append(badge)
        vals = self.read(im, boxes, reuse=True)
        title, name, risk1, risk2 = vals[:4]
        course = _CN_TRAINING.get(name)
        if '训练' not in title or (course and course[0] != slot):
            return None
        fail = int_token(risk1, 100, r'.*?败率', '%')
        second = int_token(risk2, 100, '', '%')
        if fail is not None and second is not None and fail != second:
            return None
        if fail is None:
            if '决定' not in vals[8] or not course:
                return None
            fail = second
        if fail is None:
            return None
        colors = []
        for j,cx in enumerate(SLOT_X):
            y = 994 if slot == j else 1026
            patch = im[y-4:y+5, cx+22:cx+37]
            cl = classify_color(patch)
            colors.append(cl.color if cl.confidence >= .63 else None)
        if course and colors[slot] and colors[slot] != course[1]:
            return None
        if not course and ('决定' not in vals[8] or not colors[slot]):
            return None
        if course:
            colors[slot] = course[1]
        if None in colors and '决定' in vals[8] and _dimmed_peers(im, slot):
            for j, cx in enumerate(SLOT_X):
                if j != slot and colors[j] is None:
                    colors[j] = _restricted_peer_color(im, cx, colors[slot])
        if None in colors and colors[slot] in COLORS:
            for j, cx in enumerate(SLOT_X):
                if j != slot and colors[j] is None:
                    colors[j] = _peer_fallback_color(im, cx)
        gains = [int_token(v, 50, r'\+?') for v in vals[4:7]]
        candidates = Counter(v for v in gains if v is not None)
        inc = None
        if candidates:
            value, hits = candidates.most_common(1)[0]
            if hits >= 2 or (len(candidates) == 1 and any(v.startswith('+') for v in vals[4:7])):
                inc = value
        level = int_token(vals[7], 100, r'LV\.?', low=1)
        with measure('ocr.gains'):
            raw = self.gains.read_gains(im)
        ceilings = self.read(im,[(77+113*j,882,134+113*j,904) for j in range(5)],.86,reuse=True)
        caps = [int_token(v,2500,r'/?',low=1200) for v in ceilings]
        hp, cap, cost = vitality(im)
        portraits = _avatars(im, self.matcher, slot) if with_cards and self.matcher is not None else []
        return dict(slot=slot, name=name, color=colors[slot], colors=colors,
                    risk=fail, gain=_row_values(raw), level_gain=inc, level=level,
                    hp=hp, cap=cap, hp_delta=cost, cards=portraits, stat_caps=caps,
                    consults=int_token(vals[9],3) if badge else None,
                    selected='决定' in vals[8], stats=numeric_stats(im))
