"""CN race-day and UAF meet routes. Clock handling belongs to the common race host."""
import re
from functools import lru_cache

import cv2
import numpy as np

from ..career_runtime.races import (RaceControls, race_home, post_race_visible, target_visible, title_cluster, _race_title,
                                    fan_warning_button, fan_list_visible, fan_gap, fan_candidates,
                                    fan_scroll_available, placement_warning, placement_gap,
                                    matches_placement)
from .device import Hold, vivid
from .opening import bright_green
from .vision import parse_turn, CLOCKS
from ..career_runtime.screen import one_glyph_noise, read_pair, reread_label


def meet_skip_button(image, *, center_x=655, tolerance=5):
    """White disk, two right-facing triangles and a vertical bar, not the menu."""
    if image.shape != (1280,720,3):
        return None
    # The introductory movie and the meet camera place this glyph a few
    # pixels apart. Locate it first, then check the white disc around it.
    top = 1177
    left = center_x - 38
    tile = image[top:top+76, left:left+76]
    h,s,v=cv2.split(cv2.cvtColor(tile,cv2.COLOR_BGR2HSV))
    brown=(h>=3)&(h<=27)&(s>=96)&(v>72)&(v<233)
    for dx,dy,w,hgt,area in cv2.connectedComponentsWithStats(brown.astype(np.uint8))[2][1:]:
        if not (28<=w<=36 and 25<=hgt<=34 and 490<=area<=801 and
                abs(dx+w/2-38)<tolerance and abs(dy+hgt/2-39)<tolerance):
            continue
        x, y = int(left+dx+w//2), int(top+dy+hgt//2)
        disk = image[y-38:y+38, x-38:x+38]
        if disk.shape[:2] != (76,76) or (disk.min(axis=2)>220).mean()<.50:
            continue
        glyph=cv2.resize(brown[dy:dy+hgt,dx:dx+w].astype('uint8'),(32,30),
                         interpolation=cv2.INTER_NEAREST)
        if glyph[2:28,26:31].mean()<.87:
            continue
        if all(glyph[4:26,k+1:k+3].mean()>.76 and
               glyph[12:18,k+4:k+9].mean()>.74 and
               glyph[:6,k+7:k+11].mean()<.28 and glyph[-6:,k+7:k+11].mean()<.28
               for k in (0,12)):
            return x, y
    return None


def _open_grade(text):
    return re.fullmatch(r'(?:PRE[-·.]?)?OP|(?:准|预)?公开赛', text.upper()) is not None


def _badge_grade(label):
    if _open_grade(label):
        return 'Pre-OP'
    return {'GI':'G1','G1':'G1','GII':'G2','G2':'G2','GIII':'G3','G3':'G3'}.get(label)


def _extract_meet_wins(p):
    wins = p.info.get('fields', {}).get('大赛获胜项目')
    if type(wins) is int and 0 <= wins <= 15:
        return wins
    top = ''.join(s for _, _, s in sorted(
        (y // 18, x, t) for t, x, y in p.labels if 210 <= y <= 340 and x < 360
    ))
    if m := re.search(r'获胜(1[0-5]|[0-9])(?![0-9])', top):
        return int(m[1])
    bot = ''.join(s for _, _, s in sorted(
        (y // 18, x, t) for t, x, y in p.labels if 980 <= y <= 1130 and x < 430
    ))
    if m := re.search(r'优胜数(1[0-5]|[0-9])(?![0-9])', bot):
        return int(m[1])
    return None


def _joined_plaque_text(labels, y_lo, y_hi, x_lo, x_hi):
    items = sorted((y, x, s) for s, x, y in labels if y_lo <= y < y_hi and x_lo <= x <= x_hi)
    lines = []
    for y, x, s in items:
        if lines and abs(y - lines[-1][0]) <= 16:
            lines[-1][1].append((x, s))
        else:
            lines.append((y, [(x, s)]))
    return _race_title(''.join(s for _, row in lines for _, s in sorted(row)))


def _blue_grade_badge(image):
    if image is None or image.shape[:2] != (1280,720):
        return False
    h,s,v = cv2.split(cv2.cvtColor(image[372:406, 16:120], cv2.COLOR_BGR2HSV))
    return float(((h>=96)&(h<=121)&(s>=78)&(v>=135)).mean()) > .47


def _green_giii_badge(image):
    """Read the G and all three white strokes on the 720p confirmation ribbon."""
    if image is None or image.shape != (1280, 720, 3):
        return False
    # The two-pixel gaps must be present. Neither green alone nor a count
    # of bright areas anywhere in the race illustration identifies this grade.
    h, s, v = cv2.split(cv2.cvtColor(image[372:414, 36:111], cv2.COLOR_BGR2HSV))
    green = (h >= 55) & (h <= 78) & (s >= 85) & (v >= 135)
    if green.mean() < .45:
        return False
    ink = ((s <= 80) & (v >= 186)).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(ink, connectivity=8)[2][1:]
    letters = [(x,y,w,height) for x,y,w,height,area in stats
               if 5 <= x <= 16 and 18 <= w <= 28 and 23 <= height <= 32
               and .36 <= area/(w*height) <= .80]
    bars = []
    for x,y,w,height,area in stats:
        if not (35 <= x <= 66 and 4 <= w <= 8 and 22 <= height <= 30):
            continue
        if area < .86*w*height:
            # One or two edge pixels can widen a six-pixel stroke by a full
            # column. Recheck its core without splitting or joining components.
            edge = min(int(ink[y:y+height, col].sum()) for col in (x, x+w-1))
            if w <= 4 or edge > 2 or area-edge < .86*(w-1)*height:
                return False
        bars.append((x,y,w,height))
    bars.sort()
    if len(letters) != 1 or len(bars) != 3:
        return False
    gx, gy, gw, gh = letters[0]
    if not 2 <= bars[0][0] - gx - gw <= 9:
        return False
    for x, y, w, height in bars:
        if abs(y - gy) > 3 or abs(y + height - gy - gh) > 3:
            return False
    for (x,y,w,height), (nx,ny,_,nh) in zip(bars, bars[1:]):
        if not (6 <= nx-x <= 10 and 1 <= nx-x-w <= 4):
            return False
        gap = green[max(y,ny)+2:min(y+height,ny+nh)-2, x+w:nx]
        if gap.mean() < .40:
            return False
    return True


_JBC_COURSES = {
    '1103': frozenset({('大井', 1800), ('盛冈', 1800), ('船桥', 1600), ('川崎', 1600)}),
    '1104': frozenset({('大井', 1200), ('盛冈', 1200), ('船桥', 1000), ('川崎', 1400)}),
    '1105': frozenset({('大井', 2000), ('盛冈', 2000), ('船桥', 1800), ('川崎', 2100)}),
}


def _row_course_variants(row):
    apk = str(row.get('apk_code') or '')
    if apk in _JBC_COURSES:
        return _JBC_COURSES[apk]
    venue = {'oi': '大井'}.get(row['venue_zh'], row['venue_zh'])
    return frozenset({(venue, int(row['distance_m']))})


def _course_text_matches_row(text, row):
    if row['surface_zh'] not in text:
        return False
    return any(v in text and f'{d}米' in text for v, d in _row_course_variants(row))


def _same_open_course(text, row):
    return _course_text_matches_row(text, row)


def races_for_plan(plan):
    goals = {int(t) for t in plan['goals']}
    raw = plan.get('schedule') or {}
    schedule={}
    from .plan import race_map
    by_id = {rid: row for rid, (_, row) in race_map().items()}
    for k,v in raw.items():
        turn=int(k)
        if turn in goals:
            continue
        race=by_id.get(str(v).removeprefix('race:'))
        if race is None:
            raise ValueError('缺少国服比赛名称，不能执行赛程 '+str(v))
        schedule[turn]=race['name_zh_cn']
    return schedule


def due_race(plan, hud, p):
    turn=hud['turn']
    planned=races_for_plan(plan).get(turn)
    if planned:
        return planned
    return None


def adapt_goal_day(plan,state,turn):
    """A confirmed race-day HUD overrides a projected branch on the same date."""
    fixed=set(state.get('uaf_fixed',plan['goals']))
    schedule=dict(state.get('uaf_schedule',plan['schedule']))
    if type(turn)is not int or not 11<=turn<78:
        raise Hold('目标赛日期未确认')
    schedule.pop(str(turn),None)
    fixed.add(turn)
    return sorted(fixed),schedule


def placement_requirement_for_turn(plan, turn, need):
    """The CN client calls the floor of a graded quota '三级赛事'.

    Example: program 300 is a graded placing, not exclusively G3.
    Use the current objective only; a later identical quota is independent.
    """
    if not need or need['grade'] != 'G3' or not plan.get('uma_id'):
        return need
    from .assets import REFERENCE
    from .plan import read
    data = read(REFERENCE / 'goals.json')
    goals = next((row['goals'] for row in data['entries']
                  if str(row['card_id']) == str(plan['uma_id'])), ())
    current = next((goal for goal in goals if goal['turn'] >= turn), None)
    if (current and current['type'] == 'condition' and current.get('condition_type') == 2
            and current.get('program_id') == 300
            and current.get('condition_value') == need['rank']
            and current.get('count',0) >= need['count']):
        return dict(need, grade='graded')
    return need


def _match_placement_grade(card, turn, need):
    if card['grade'] == 'other' and not card.get('open_grade'):
        # A small grade badge can be missing in the OCR. Only use a unique
        # match for this date and course, never a similarly named future race.
        from .plan import race_map
        grades = {row['grade'] for day,row in race_map().values()
                  if day == turn and row.get('surface_zh') == card['surface']
                  and row.get('distance_m') == card['meters']
                  and _race_title(row['name_zh_cn']) == _race_title(card['name'])}
        if len(grades) == 1:
            card['grade'] = grades.pop()
    return matches_placement(card, need)


def _calendar_plaque(p, row, lo, hi, center, *, corroborated=False):
    """Match exact known race titles, including both orders of a two-tier logo."""
    name = row['name_zh_cn']
    aliases = list(dict.fromkeys([name, *row.get('ocr_names', ())]))
    # The national Derby plaque puts the short name above its formal name.
    # Only transpose a subtitle independently registered as an OCR alias.
    # Seasons like 天王奖(秋) remain inseparable from the race name.
    pair = re.fullmatch(r'([^()（）]+)[(（]([^()（）]+)[)）]', name)
    parts = ()
    if pair and pair[2] in aliases:
        aliases.remove(pair[2])
        aliases.append(pair[2] + pair[1])
        parts = pair.groups()
    for alias in aliases:
        point = title_cluster(p, alias, lo, hi, center)
        if point is not None:
            return point
    if corroborated:
        for part in parts:
            point = title_cluster(p,part,lo,hi,center)
            if point:
                y = point[1]
                nearby = _joined_plaque_text(p.labels,max(lo,y-65),min(hi,y+66),center-99,center+99)
                if nearby == _race_title(part):
                    return point
    return None


def _race_date_mismatch(p, turn):
    # The list month can differ from the career header while browsing.
    for lo,hi in ((20,74),(609,681)):
        day = parse_turn(''.join(t for t,x,y in p.labels if lo <= y < hi and 140 <= x < 495))
        if day is not None and day != turn:
            return True
    return False


def _unique_planned_course(row, turn, *, confirming=False):
    from .plan import race_map
    # Oaks and the Derby are both classic May G1s on Tokyo turf over 2400m.
    fields = ('venue','surface','distance_m')
    grades = {row['grade']}
    # A GII/GIII read alone cannot distinguish two confirmation plaques on
    # the same course (e.g. 春季锦标赛 and 百花杯). Require the title there.
    if confirming and row['grade'] in ('G2', 'G3'):
        grades = {'G2', 'G3'}
    ids = {item['race_id'] for day,item in race_map().values()
           if day == turn and item['grade'] in grades and all(item[k] == row[k] for k in fields)}
    return ids == {row['race_id']}


def _green_corners(p, y):
    # Green corners follow each list row; a yellow recommendation is not a selection.
    iy = int(y)
    return (p.im is not None and p.im.shape[:2] == (1280,720)
            and all(vivid(p.im,(cx-17,cy-19,cx+17,cy+19),28,78,108,150)>.07
                    for cy in (iy-23,iy+101) for cx in (36,683)))


def _marked_row(p):
    for label,x,y in p.labels:
        if 245 <= x <= 358 and 690 <= y <= 965 and _badge_grade(label) and _green_corners(p, y):
            return y
    return None


def _maiden_name(name):
    return bool(re.fullmatch(r'(?:初级|经典级|高级)?(?:零胜战|未胜战)', name or ''))


def _course_bound(card):
    # A maiden title is shared even when the other course is off screen.
    return card and (card.get('course_bound') or card.get('name', '').endswith(('零胜战', '未胜战')))


def _fan_course_row(rows, card):
    matches = [row for row in rows if _race_title(row['name']) == _race_title(card['name'])
               and row['surface'] == card['surface'] and row['meters'] == card['meters']]
    if len(matches) > 1:
        raise Hold('同名补赛的场地和距离无法区分，请核对赛事')
    if not matches:
        return None
    if not matches[0]['suitable']:
        raise Hold('未核实同名补赛的场地和距离适性，请核对赛事')
    return matches[0]


def _visible_fan_course(p, card, name, turn):
    if _race_title(card['name']) != _race_title(name) or _race_date_mismatch(p, turn):
        return None
    return _fan_course_row(fan_candidates(p, placement=card.get('reward') is None), card)


def _marked_unique_course_matches(p, row, turn, marked, *, reread_grade=None):
    """Confirm the green-bracketed row matches a unique scheduled course on this turn."""
    if marked is None or not _unique_planned_course(row, turn):
        return False
    row_badges = [
        _badge_grade(label) for label, x, yy in p.labels
        if 245 <= x <= 358 and abs(yy - marked) <= 18
    ]
    grades = {g for g in row_badges if g is not None}
    if not grades and reread_grade:
        grades.add(reread_grade)
    if grades != {row['grade']}:
        return False
    course = ''.join(t for t, xx, yy in p.labels if xx >= 260 and abs(yy - marked) <= 18)
    if not _course_text_matches_row(course, row):
        return False
    from .plan import race_map
    if any(_calendar_plaque(p, other, 210, 493, 510)
           for day, other in race_map().values()
           if day == turn and other['race_id'] != row['race_id']):
        return False
    return True


def _known_plaque_slip(title, heading):
    # The same lettering may fool both crops. Only use this observed variant
    # on a green-bracketed row with an independently verified unique course.
    return title == '宝冢纪念' and heading == '宝家纪念'


def _reread_heading(eyes, p, title, heading):
    if not one_glyph_noise(title, heading):
        return False
    value = reread_label(eyes, p, heading, (410,309,610,440), _race_title)
    return bool(value and _race_title(value) == title)


def _recheck_selected_course(eyes, p, row, turn, heading):
    """If a grade was omitted, re-read that badge on the selected course only."""
    title = _race_title(row['name_zh_cn'])
    if not callable(getattr(eyes, 'read', None)) or row['grade'] not in ('G1', 'G2', 'G3'):
        return False
    known_alias = _known_plaque_slip(title, heading)
    slipped = _single_heading_slip(title, heading)
    if not (known_alias or slipped or one_glyph_noise(title, heading)):
        return False
    if (parse_turn(''.join(s for s,x,y in p.labels if 609<=y<681 and 140<=x<495)) != turn
            or not _unique_planned_course(row, turn)):
        return False
    candidates = {y for s,x,y in p.labels if 320 <= x < 665 and 690 <= y <= 965
                  and _course_text_matches_row(s, row) and _green_corners(p, y)}
    if len(candidates) != 1:
        return False
    y = candidates.pop()
    # Never override a conflicting grade or identify an event by colour alone.
    if any(_badge_grade(s) for s,x,yy in p.labels if 245<=x<=358 and abs(yy-y)<=18):
        return False
    plaque = _joined_plaque_text(p.labels, y-18, y+93, 42, 240)
    if plaque != title and not (known_alias and plaque == heading):
        return False
    badge = read_pair(eyes, p.im, [(272,y-12,314,y+12),(272,y-15,314,y+15)])
    if not badge or _badge_grade(badge) != row['grade']:
        return False
    if not (known_alias or slipped or _reread_heading(eyes, p, title, heading)):
        return False
    return _marked_unique_course_matches(p, row, turn, y, reread_grade=row['grade'])


def _listed_plaque(p, row, *, marked=None):
    """Use a partial title only on its own graded row with a matching course."""
    for label,x,y in p.labels:
        if marked is not None and marked != y:
            continue
        if not (245 <= x <= 358 and 690 <= y <= 965 and _badge_grade(label) == row['grade']):
            continue
        course = ''.join(t for t,xx,yy in p.labels if xx>=320 and abs(y-yy)<=18)
        if _same_open_course(course,row):
            point = _calendar_plaque(p,row,y-18,y+93,141,corroborated=True)
            if point:
                return point
    return None


@lru_cache(maxsize=1)
def _fan_course_facts():
    """Read-only confirmation evidence. Never extend the selectable race list."""
    from .plan import REFERENCE, race_map, read

    catalog = tuple(race_map().values())
    venues = {r['venue']: ('大井' if r['venue'] == 'oi' else r['venue_zh']) for _, r in catalog}
    rows = {(day, _race_title(r['name_zh_cn']), r['grade'], r['surface_zh'],
             r['distance_m'], venues[r['venue']], str(r['apk_code'])) for day, r in catalog}
    # Ordinary OPs may be absent from race_map. Only join a localized race
    # goal to the verified calendar by race ID, date, surface and distance.
    try:
        calendar = read(REFERENCE.parents[1] / 'bridges/skills/backend/data/race_calendar/cn_standard_v1.json')
        courses = {}
        for row in calendar['entries']:
            if (row.get('grade') == 'OP' and row.get('schedule_status') == 'verified'
                    and row.get('career_time') and row.get('venue') in venues):
                key = (row['apk_file_ref'].removesuffix('.png'), row['career_time']['global_turn'] - 1,
                       row['surface'], row['distance_m'])
                courses.setdefault(key,set()).add(venues[row['venue']])
        op_rows = set()
        for character in read(REFERENCE / 'goals.json')['entries']:
            for goal in character['goals']:
                if goal.get('type') != 'race' or goal.get('grade') != 'OP' or goal.get('source') != 'cn':
                    continue
                key = str(goal['race_id']), goal['turn'], goal['surface'], goal['distance_m']
                for venue in courses.get(key, ()):
                    op_rows.add((key[1], _race_title(goal['name']), 'OP', {'turf':'草地','dirt':'泥地'}[key[2]],
                                 key[3], venue, key[0]))
        rows.update(op_rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # Optional localized OP data cannot block the original title checks.
    return frozenset(rows)


_HOLDING_YEAR_TOKEN = r'(?:初级|新手|经典|高级|资深)级?'
_HOLDING_DATE_RE = re.compile(
    rf'(?:举办\s*)?({_HOLDING_YEAR_TOKEN}(?:[·・/、,，\s]+{_HOLDING_YEAR_TOKEN})*)\s*0?(\d{{1,2}})月'
)


def _holding_date_clauses(details):
    return [(years, int(month)) for years, month in _HOLDING_DATE_RE.findall(details or '')]


def _holding_date_matches(details, turn):
    clauses = _holding_date_clauses(details)
    if len(clauses) != 1:
        return False
    years, month = clauses[0]
    if month != turn % 24 // 2 + 1:
        return False
    year_pat = (r'(?:初级|新手)级?', r'经典级?', r'(?:高级|资深)级?')[turn // 24]
    return re.search(year_pat, years) is not None


def _holding_date_conflict(details, turn):
    clauses = _holding_date_clauses(details)
    return bool(clauses) and not _holding_date_matches(details, turn)


def _reread_fan_plaque(eyes, p, race, details):
    """A one-glyph disagreement can request two exact reads, never authorize entry."""
    card, turn = race['fan_card'], race['turn']
    title = _race_title(card['name'])
    if (_course_bound(card) or card.get('suitable') is not True or race.get('goal') or race.get('retry_phase')
            or len(title) < 4 or title != _race_title(race['name'])
            or not callable(getattr(eyes, 'read', None)) or type(turn) is not int or not 12 <= turn < 72
            or not p.has('^参赛确认$|^出赛确认$', 280, 370) or not p.has('参加比赛|是否参赛|要参赛')
            or p.has('支付|购买|充值|消耗|使用道具|闹钟|连续参赛|放弃|重试')
            or _race_date_mismatch(p, turn) or parse_turn(details) not in (None, turn)):
        return False
    grade = 'OP' if card.get('open_grade') and card.get('grade') == 'other' else card.get('grade')
    badges = {'OP' if s in ('OP', '公开赛') else _badge_grade(s)
              for s, x, y in p.labels if 340 <= y <= 494 and x < 151}
    if badges - {None} != {grade} or not _holding_date_matches(details, turn):
        return False
    tokens = [token for token in p.info.get('tokens', ()) if token['confidence'] >= .56
              and 430 <= (token['bbox'][1]+token['bbox'][3])/2 < 625
              and token['bbox'][0] >= 15 and token['bbox'][2] <= 705
              and not ((token['bbox'][0]+token['bbox'][2])/2 < 151
                       and (token['bbox'][1]+token['bbox'][3])/2 <= 494)]
    if len(tokens) == 1:
        token = tokens[0]
        x, y, right, bottom = token['bbox']
        if not (460 <= (y+bottom)/2 < 612):
            return False
        text = _race_title(token['text'])
        if (len(text) != len(title) or sum(a != b for a,b in zip(text, title)) != 1
                or abs((x+right)/2 - 360) > 65 or x < 15 or right > 705):
            return False
        facts = _fan_course_facts()
        key = turn, title, grade, card['surface'], card['meters']
        candidates = {row[5:] for row in facts if row[:5] == key}
        if len(candidates) != 1 or any(row[1] == text for row in facts):
            return False
        venue, _ = candidates.pop()
        if f"{venue}{card['surface']}{card['meters']}米" not in details:
            return False
        boxes = [(x-dx, y-dy, right+dx, bottom+dy) for dx,dy in ((10,6), (14,7))]
        try:
            readings = eyes.read(p.im, boxes, .90)
        except (cv2.error, OSError, ValueError):
            return False
        if len(readings) != 2:
            return False
        first, second = map(_race_title, readings)
        if first == second:
            return first == title
        # Ornamental strokes can change a glyph as the crop moves. Only a
        # split pair with one exact hit warrants a second pass on this frame.
        if title not in (first, second):
            return False
        other = second if first == title else first
        if (not one_glyph_noise(title, other) or not one_glyph_noise(title, text)
                or any(row[1] == other for row in facts)):
            return False
        # Shift the wider crop one pixel each way. Both fresh reads must
        # agree on the expected name, independently of the first pair.
        shifted = [(x-14, y-6, right+14, bottom+8), (x-14, y-8, right+14, bottom+6)]
        verified = read_pair(eyes, p.im, shifted, .90)
        return bool(verified and _race_title(verified) == title)
    if len(tokens) == 2:
        ordered = sorted(tokens, key=lambda t: (t['bbox'][1]+t['bbox'][3])/2)
        cys = [(t['bbox'][1]+t['bbox'][3])/2 for t in ordered]
        cxs = [(t['bbox'][0]+t['bbox'][2])/2 for t in ordered]
        if cys[1] - cys[0] < 20 or any(abs(cx - 360) > 95 for cx in cxs):
            return False
        parts = tuple(_race_title(t['text']) for t in ordered)
        if not all(parts):
            return False
        text = parts[0] + parts[1]
        if (len(text) != len(title) or sum(a != b for a, b in zip(text, title)) != 1
                or not one_glyph_noise(title, text)):
            return False
        facts = _fan_course_facts()
        key = turn, title, grade, card['surface'], card['meters']
        candidates = {row[5:] for row in facts if row[:5] == key}
        if len(candidates) != 1 or any(row[1] == text for row in facts):
            return False
        venue, _ = candidates.pop()
        if f"{venue}{card['surface']}{card['meters']}米" not in details:
            return False
        split = len(parts[0])
        expected = (title[:split], title[split:])
        diffs = [i for i in (0, 1) if parts[i] != expected[i]]
        if len(diffs) != 1:
            return False
        idx = diffs[0]
        target = expected[idx]
        if len(target) < 2:
            return False
        x, y, right, bottom = ordered[idx]['bbox']
        boxes = [(x-dx, y-dy, right+dx, bottom+dy) for dx, dy in ((10, 6), (14, 7))]
        try:
            readings = eyes.read(p.im, boxes, .90)
        except (cv2.error, OSError, ValueError):
            return False
        if len(readings) != 2:
            return False
        first, second = map(_race_title, readings)
        if first == second:
            return first in (target, title)
        if target not in (first, second):
            return False
        other = second if first == target else first
        combined_other = (other + parts[1]) if idx == 0 else (parts[0] + other)
        if (not one_glyph_noise(title, combined_other)
                or not one_glyph_noise(title, text)
                or any(row[1] == combined_other for row in facts)):
            return False
        shifted = [(x-14, y-6, right+14, bottom+8), (x-14, y-8, right+14, bottom+6)]
        verified = read_pair(eyes, p.im, shifted, .90)
        return bool(verified and _race_title(verified) == target)
    return False


def _single_heading_slip(title, heading):
    """On the race list only, allow a lost glyph or an extra interior glyph."""
    if len(title) < 5 or abs(len(heading) - len(title)) != 1:
        return False
    if len(heading) > len(title):
        # A prefix or suffix can identify a different event.
        return any(heading[:i] + heading[i+1:] == title for i in range(1, len(heading)-1))
    return any(title[:i] + title[i+1:] == heading for i in range(len(title)))


class Races(RaceControls):
    def _record_rank(self, page, race):
        # Capture only the accepted result, after any permitted retries. A loss
        # permits inspecting the next menu, never replaying a race or a clock.
        pending = self.state.get('pending') or {}
        wanted = (self.plan.get('race_retry') or {}).get('rescue_maiden')
        if (wanted is True and race.get('phase') != 'ranked'
                and race.get('retry_phase') not in ('opening', 'sent')
                and pending.get('turn') == self.state['turn'] == race['turn']
                and pending.get('action') == 'race:' + (race.get('name') or 'goal')
                and self._clock_category() in ('debut','maiden')):
            from ..auto_trainer import race_clock_retry as clock
            # A placement objective (e.g. 目标第2名以内) and popularity
            # aren't the player's final rank. Only use the large rank glyphs.
            header = '\n'.join(t for t, _, y in page.labels if y < 431
                                and re.fullmatch(r'第|名|第名|第?[0-9]{1,2}(?:名第|名)?', t))
            ranks = clock._header_text_rank(header)
            won = page.has('首战告捷|^第?1名$',0,431)
            lost = len(ranks) == 1 and 2 <= next(iter(ranks)) <= 18
            if not ranks and not won:
                _, candidate = clock.read_result_entry_and_candidate(
                    page.im, '\n'.join(t for t, _, _ in page.labels),
                    reader=getattr(self.eyes, 'ocr', None), ordinary=True)
                proof = (candidate or {}).get('rank_header_ocr') or {}
                lost = (bool(candidate) and candidate.get('rank_outcome') == 'nonwinner'
                        and (proof.get('confidence') or 0) >= .90)
            if lost and not won:
                race = dict(race, check_maiden=True)
        super()._record_rank(page,race)

    def _bind_maiden(self, p, race):
        # A fan objective can replace the explicit maiden mission. Only an
        # actual eligible card in the current month can validate that detour.
        if (not (self.plan.get('race_retry') or {}).get('rescue_maiden')
                or not fan_list_visible(p) or _race_date_mismatch(p, self.state['turn'])
                or self.state.get('pending')):
            return False
        rows = [r for r in fan_candidates(p) if r['suitable']
                and _maiden_name(r['name'])]
        choices = [r for r in rows if r['recommended']]
        if not choices:
            choices = [r for r in rows if _green_corners(p, r['y'] - 39)]
        if len(choices) != 1:
            return False
        card = choices[0]
        self.save(race={**race, 'name':card['name'], 'fan_card':card})
        return True

    def _clock_category(self):
        from ..auto_trainer.race_retry_budget import classify_race
        race = self.state.get('race') or {}
        name, turn = race.get('name'), race.get('turn')
        event = self._planned_race_row(name) if name and name != '零胜战' else None
        return classify_race(debut=turn==11 and race.get('goal') is True,
                             maiden=_maiden_name(name), final=turn in (73,75,77),
                             goal=race.get('goal') is True,
                             grade=(race.get('fan_card') or event or {}).get('grade'))

    def recovery_screen(self,p):
        in_meet = (self._meet_final_entry(p) or self._meet_compete_entry(p)
                   or self._meet_result_button(p) is not None
                   or self._meet_overview_button(p, require_green=True) is not None
                   or (not self.state.get('entry_pending')
                       and self._meet_broadcast_skip(p, playing=False) is not None))
        search = self.state.get('fan_search') or {}
        return bool(fan_warning_button(p) or placement_warning(p) or in_meet
                    or self._race_recommendation_button(p)
                    or (fan_list_visible(p) and (fan_gap(p) or placement_gap(p) or search.get('placement'))))

    def _fan_race(self,p):
        """Resume on the free warning or directly on the list after manual navigation."""
        st = self.state
        search = st.get('fan_search')
        warning = placement_warning(p)
        point = warning[0] if warning else fan_warning_button(p)
        if point:
            decision = None
            if not warning and not getattr(self, '_fan_menu_sent', False):
                from .quota_race import fan_warning_plan
                # A reminder can precede settlement of yesterday's training.
                # This date is for navigation only. advance() still needs the
                # next verified home/list date to settle any pending action.
                prior = st.get('turn')
                pending = st.get('pending') or {}
                expected = (prior+1 if type(prior) is int and pending.get('turn')==prior else prior)
                header = ''.join(s for s,x,y in p.labels if 20<=y<74 and 140<=x<495)
                day = parse_turn(header)
                turn = expected if day is None or (day==prior and pending) else day
                decision = fan_warning_plan(p, self.plan, st, turn)
                waits = getattr(self, '_fan_cancel_waits', None)
                if waits is not None and waits < 5:
                    self._fan_cancel_waits += 1
                    self.log.wait(.3)
                    return True
                if decision and decision['cancel']:
                    if st.get('fan_warning_cancelled_turn') == turn:
                        raise Hold('粉丝提醒未关闭，保留本回合原安排，请核对画面')
                    cancel = p.point('^取消$', 740, 1080, 36, 360)
                    if not cancel:
                        return False
                    self.save(fan_warning_cancelled_turn=turn, fan_search=None)
                    self._fan_cancel_waits = 0
                    self.tap('cancel-fan-warning', cancel, limit=1)
                    self.log.event('fan-warning-cancel', **decision,
                                   message='取消粉丝提醒，回主页核对赛程和训练盘面')
                    self.log.wait(.4)
                    return True
            # Briefly allow the dialog to fade. A failed navigation may be
            # tried again on resume, but never spin for the whole session.
            if not getattr(self,'_fan_menu_sent',False):
                self._fan_menu_sent=True
                self._fan_waits=0
                if warning:
                    need = warning[1]
                    self.save(fan_search=dict(opened=True,placement=need))
                    self.tap('placement-race-menu',point,limit=3)
                    self.log.event('placement-warning',**need,
                                   message=f"目标还差 {need['count']} 次前 {need['rank']}，查看符合级别的赛事")
                else:
                    reason = (decision or {}).get('reason', 'verify_on_list')
                    self.save(fan_search=dict(opened=True, reason=reason))
                    self.tap('fan-race-menu',point,limit=3)
                    self.log.event('fan-warning', **(decision or dict(reason=reason)),
                                   message='收到粉丝提醒，核实当日可报名的赛事')
            else:
                self._fan_waits+=1
                if self._fan_waits == 5:
                    self.tap('placement-race-menu-retry' if warning else 'fan-race-menu-retry', point, limit=2)
                if self._fan_waits>14:
                    raise Hold('补赛列表尚未打开，请在提示或赛事一览页继续')
                self.log.wait(.3)
            return True
        if not fan_list_visible(p):
            return None
        self._fan_menu_sent=False
        header = ''.join(t for t,x,y in p.labels if 20<=y<74 and 140<=x<495)
        turn = parse_turn(header)
        displayed = parse_turn(''.join(t for t,x,y in p.labels if 609<=y<=681))
        if displayed is not None and displayed != turn:
            # Defer to the tracked month reset or the unowned list exit.
            # A pending action or quota search still needs its own date.
            return False if st.get('pending') or search else None
        from .quota_race import read_fan_objective, list_fan_window
        reading = read_fan_objective(p, self.plan, st, turn, warning=bool(search))
        gap = reading.gap
        placement = placement_gap(p) or (search or {}).get('placement')
        pt_extra = bool((search or {}).get('pt_extra'))
        if not pt_extra and not placement:
            saved_gap = (search or {}).get('gap')
            if (gap is None and not reading.complete and not reading.conflict
                    and (search or {}).get('proactive') and search.get('turn') == turn
                    and type(saved_gap) is int and saved_gap > 0
                    and (reading.total is None or saved_gap < reading.total)):
                gap = saved_gap
                reading = reading._replace(gap=gap)
            if gap is None:
                if turn is not None and search and search.get('turn',turn)==turn:
                    self.save(fan_search=None, quota_race_skipped_turn=turn)
                    self.log.event('fan-list-skip',turn=turn,
                                   reason='goal_complete' if reading.complete else 'goal_unverified',
                                   message='粉丝目标已达成，取消补赛' if reading.complete else '未核实粉丝缺口，不报名')
                    if not st.get('race') and (back:=p.point('^返回$',1135,1270,20,220)):
                        self.tap('exit-untracked-race-list',back,limit=2)
                        self.log.wait(.45)
                        return True
                return None
        if placement and p.has('达成条件已达成|目标已达成|目标达成！',60,141,135,711):
            if search:
                self.save(fan_search=None)
            return None
        if not (gap or placement or pt_extra) or turn is None:
            return None
        if not pt_extra:
            placement = placement_requirement_for_turn(self.plan, turn, placement)
        existing = st.get('race') or {}
        if existing and not search and (existing.get('turn')==turn or not st.get('pending')):
            return None  # User-planned and already selected races own their menus.
        if turn in st.get('uaf_fixed',self.plan['goals']):
            return None
        if search and search.get('turn',turn)!=turn:
            return None
        self.advance(turn)
        if self.state.get('pending') or self.state.get('race'):
            return None
        if not pt_extra and placement and (search or {}).get('placement') != placement:
            search = dict(placement=placement)
        search = dict(search or {},turn=turn)
        rows = list(fan_candidates(p, placement=bool(placement or pt_extra)))
        candidates = [c for c in rows if _match_placement_grade(c,turn,placement)] if (placement and not pt_extra) else rows
        planned = self._scheduled_race_row()
        fan_window = None
        if gap and not (placement or pt_extra or planned):
            fan_window = list_fan_window(self.plan, st, turn, reading)
        if fan_window:
            blocked = {_race_title(x['name']) for x in fan_window['below_threshold'] if x['turn']==turn}
            candidates=[c for c in candidates if _race_title(c['name']) not in blocked]
            if fan_window['today'] and not search.get('preferred_race'):
                search['preferred_race'] = fan_window['today'][0]['name_zh_cn']
            # A suggested race is only a search key. Verify its name, course
            # and suitability. Do not substitute a recommended OP for a weak
            # training exchange if the remaining graded dates still suffice.
            if fan_window['future_covers'] and search.get('reason') != 'warning_repeated':
                candidates = [card for card in candidates if any(
                    _race_title(card['name'])==_race_title(row['name_zh_cn'])
                    and card['surface']==row.get('surface_zh') and card['meters']==row.get('distance_m')
                    and not card.get('open_grade') and card['grade'] in (row['grade'],'other')
                    for row in fan_window['today'])]
                search['proactive'] = True
            if 'gap' in search and search['gap'] != gap:
                for key in ('covering','backup','recommended'):
                    search.pop(key,None)
            search['gap']=gap
        if not rows and not (search.get('covering') or search.get('recommended') or search.get('backup')):
            return False
        def matches_plan(card):
            return bool(planned and _race_title(card['name']) == _race_title(planned['name_zh_cn'])
                        and card['surface'] == planned['surface_zh'] and card['meters'] == planned['distance_m'])
        def priority(card):
            preferred = bool((search or {}).get('preferred_race')
                             and _race_title(card['name']) == _race_title(search['preferred_race']))
            if placement:
                return (bool(planned and planned['name_zh_cn']==card['name']) or preferred,
                        card['recommended'], card['grade'] == 'G3', card['grade'] == 'G2')
            if fan_window:
                return (preferred, card['grade'] in ('G1','G2','G3'), card['recommended'], card.get('reward') or 0)
            return (matches_plan(card) or preferred, card['recommended'], card.get('reward') or 0)
        if pt_extra:
            pref_title = _race_title(search.get('preferred_race') or '')
            suitable = [card for card in candidates if card['suitable'] and _race_title(card['name']) == pref_title]
            selected = suitable[0] if suitable else None
        else:
            suitable = [card for card in candidates if card['suitable'] and (placement or card['reward']>=gap)]
            selected = max(suitable,key=priority) if suitable else None
        # A warning or manual list entry can bypass home()'s scheduled race.
        # Keep the original covering choice while looking for it on later pages.
        seek_preferred = (fan_window and search.get('preferred_race') and not any(
            _race_title(card['name'])==_race_title(search['preferred_race']) for card in candidates))
        if not selected or seek_preferred or (not pt_extra and not placement and planned and not any(map(matches_plan,candidates))):
            if not pt_extra:
                if selected:
                    search.setdefault('covering',selected)
                for card in candidates:
                    if card['recommended'] and (placement or card['suitable']):
                        search['recommended']=card
                    if not placement and card['suitable'] and card['reward']>search.get('backup',{}).get('reward',0):
                        search['backup']=card
            page_key = [c['name'] for c in rows]
            if (rows and fan_scroll_available(p) and search.get('scrolls',0)<8
                    and page_key!=search.get('last_page')):
                search.update(scrolls=search.get('scrolls',0)+1,last_page=page_key)
                self.save(fan_search=search)
                self.tap('scan-fan-races',(415,943,415,755,400),limit=8)
                self.log.wait(.45)
                return True
            if not pt_extra:
                # When one race cannot close the gap, maximize eligible fans
                # across all pages before relying on the game's recommendation.
                selected = search.get('covering') or (not placement and search.get('backup')) or search.get('recommended')
        if not selected:
            if pt_extra:
                self.save(fan_search=None, pt_race_skipped_turn=turn)
                back = p.point('^返回$', 1135, 1270, 20, 220)
                if back:
                    self.tap('quota-race-back', back, limit=2)
                    self.log.wait(.45)
                return True
            if (search or {}).get('proactive'):
                self.save(fan_search=None, quota_race_skipped_turn=turn)
                if fan_window:
                    self.log.event('fan-list-skip', turn=turn, gap=gap, windows=fan_window['windows'],
                                   reason='no_verified_row',message='未核实合适的补粉赛事，返回主页')
                back = p.point('^返回$', 1135, 1270, 20, 220)
                if back:
                    self.tap('quota-race-back', back, limit=2)
                    self.log.wait(.45)
                return True
            return False
        # Navigation and a race submission are separate. Only the normal
        # confirmation dialog may submit the choice and consume this turn.
        name = selected['name']
        if sum(_race_title(c['name']) == _race_title(name) for c in candidates) > 1:
            selected = dict(selected, course_bound=True)
        visible = (_fan_course_row(candidates, selected) if _course_bound(selected) else
                   next((c for c in candidates if c['name']==name),None))
        race=dict(name=name,turn=turn,phase='menu',goal=False,fan_card=selected,
                  scroll=0 if visible else 6)
        if pt_extra:
            race.update(pt_extra=True, pt_race_id=search.get('race_id'))
            self.save(race=race,fan_search=None)
            self.log.event('pt-extra-race-selected',turn=turn,name=name,race_id=search.get('race_id'),
                           message=f"Pt 优先加赛，选择 {selected.get('grade','')} {name}")
        else:
            if fan_window and not placement:
                race['fan_quota'] = True
            self.save(race=race,fan_search=None,fan_check_after=None if placement else turn)
            if placement:
                self.log.event('placement-race',turn=turn,name=name,**placement,
                               message=f"按目标战绩补赛，选择{selected['grade']} {name}，赛后按游戏实际进度继续")
            else:
                covered=selected['suitable'] and selected['reward']>=gap
                why='单场可补足且适性合适' if covered else '游戏推荐' if selected['recommended'] else '适性合适'
                self.log.event('fan-race',turn=turn,gap=gap,reward=selected['reward'],name=name,
                               reason=search.get('reason','visible_fan_gap'),selection=why,
                               windows=fan_window['windows'] if fan_window else [],
                               message=f"粉丝还差 {gap} 人，选择{name}（{why}，标示 +{selected['reward']} 人）")
        if visible and not self.selected_race_visible(p,name):
            self.tap('select-planned',(144,visible['y']),limit=3)
            self.log.wait(.38)
            return True
        return super().race_screen(p)

    def _lineup_style(self, p):
        """Change a requested style only on this already-submitted race's lineup."""
        from ..career_runtime.presentation import _view_result_point
        from ..auto_trainer.larc_race_tactics import race_tactic_control, STYLE_LABELS
        from .plan import resolve_race_style

        r = self.state.get('race') or {}
        pending = self.state.get('pending') or {}
        turn = self.state.get('turn')
        if (r.get('phase') not in ('submitted','result','ranked') or type(turn) is not int
                or r.get('turn') != turn or pending.get('turn') != turn
                or pending.get('action') != 'race:'+(r.get('name') or 'goal')):
            return False
        modal = p.has('^战术$', 300, 358, 260, 460)
        if not modal and not _view_result_point(p):
            return False
        fixed = self.state.get('uaf_fixed',self.plan.get('goals',()))
        goal = r.get('goal') is True and not r.get('name') and turn in fixed
        planned = None
        if (r.get('goal') is False and not r.get('fan_card') and r.get('name')
                and turn not in fixed and not self.state.get('fan_search')):
            planned = self._planned_race_row(r['name'])
        desired=resolve_race_style(self.plan,turn,goal=goal,race_id=(planned or {}).get('race_id'))
        if desired in (None,'keep'):
            return False
        if p.has('购买|支付|充值|消耗|使用道具|重赛|闹钟|放弃|重试|重新挑战|回溯时间|删除数据'):
            raise Hold('赛前出现其他确认提示，未更改跑法')

        # The current style is printed on the aptitude row. The four entries
        # below are opponents' counts and cannot prove the selected style.
        def line(y0,y1):
            return ''.join(text for x,text in sorted((x,text) for text,x,y in p.labels
                                                    if 490<=x<=650 and y0<=y<y1))
        key=(turn,r.get('name'),r.get('attempts',0),desired)
        if getattr(self,'_tactic_key',None)!=key:
            self._tactic_key=key
            self._tactic_actions=set()
            self._tactic_waits=0
        def wait():
            self._tactic_waits+=1
            if self._tactic_waits>8:
                raise Hold(f'未核实本场跑法「{STYLE_LABELS[desired]}」，请检查赛前战术')
            self.log.wait(.30)
            return True

        if modal:
            if not (p.has('取消',866,966,53,341) and p.has('确定',866,966,374,676)):
                return wait()
            text=''.join(t for t,x,y in p.labels if 295<=y<=962)
        else:
            if p.has('取消|确定|确认|关闭'):
                return wait()
            distance,style=line(478,515),line(515,555)
            if (not re.fullmatch(r'(短距离|英里|中距离|长距离)[SABCDEFG]?',distance)
                    or not re.fullmatch(r'(领跑|跟前|居中|后追)[SABCDEFG]',style)):
                return wait()
            text=distance+style
            if p.has('更改战术',711,782,483,667):
                text+='更改战术'
        control=race_tactic_control(p.im,text,desired,preview=not modal,
                                    modal_closing='confirm' in self._tactic_actions)
        kind=(control or {}).get('kind')
        if kind=='ready' and not modal:
            if 'ready' not in self._tactic_actions:
                self.log.event('race-style',turn=turn,style=desired,
                               message=f'已核实本场跑法 · {STYLE_LABELS[desired]}')
            self._tactic_actions={'ready'}
            self._tactic_waits=0
            return False  # Only the normal result owner may start this race.
        if kind not in ('select','confirm','open') or kind in self._tactic_actions:
            return wait()
        if (kind=='open')==modal or 'confirm' in self._tactic_actions:
            return wait()
        self.log.check()
        self.tap('race-style-'+kind,control['point'],limit=1)
        self._tactic_actions.add(kind)
        self._tactic_waits=0
        self.log.wait(.45)
        return True

    def race_screen(self,p):
        if '赛事推荐功能' in p.text:
            # A list or warning still visible behind the modal does not own this tap.
            return super().race_screen(p)
        if ((self.plan.get('running_style') not in (None,'keep') or self.plan.get('race_running_styles'))
                and self._lineup_style(p)):
            return True
        current = self.state.get('race') or {}
        if (current.get('fan_quota') and current.get('phase') in ('menu','ready')
                and not self.state.get('pending') and fan_list_visible(p)
                and p.has('目标达成|条件已达成|目标已达成',45,141,135,711)):
            self.save(race=None,fan_search=None,fan_check_after=None,quota_race_skipped_turn=current['turn'])
            self.log.event('fan-list-skip',turn=current['turn'],reason='goal_complete',
                           message='目标已达成，已取消尚未报名的补粉赛事')
            return super().race_screen(p)
        from ..auto_trainer.larc_first_win import first_win_required
        decision=self._fan_race(p)
        if decision is not None:
            return decision
        current = self.state.get('race') or {}
        if getattr(self, '_resumed_race_menu', False) and (
                fan_list_visible(p) or p.has('^参赛确认$|^出赛确认$')):
            self._resumed_race_menu = False
        if (getattr(self, '_resumed_race_menu', False) and current.get('phase') in ('menu','ready')
                and current.get('turn') == self.state['turn'] and not self.state.get('pending')
                and not self.state.get('fan_search') and not current.get('retry_phase')
                and not p.has('购买|支付|充值|消耗|使用道具|闹钟|连续参赛|赛事一览|比赛一览|赛事列表|赛事选择')
                and post_race_visible(p)):
            # The player entered a race while paused. Drop only the unsubmitted
            # menu, never infer which race ran or create a clock/action receipt.
            self.save(race=None)
            self._resumed_race_menu = False
            return super().race_screen(p)
        if fan_list_visible(p) and not self.state.get('pending'):
            header_turn = parse_turn(''.join(t for t,x,y in p.labels if 20<=y<74 and 140<=x<495))
            if current and type(header_turn) is int and current.get('turn') != header_turn:
                self.save(race=None)
                current = {}
            elif current.get('phase') in ('menu','ready') and _race_date_mismatch(p, self.state['turn']):
                back = p.point('^返回$', 1135, 1270, 20, 220)
                if not back:
                    return False  # Do not select a row under a different month's banner.
                self.save(race=None)
                self.tap('reset-race-list-month', back, limit=2)
                self.log.wait(.45)
                return True
        if (current.get('phase')=='menu' and current.get('turn')==self.state['turn']
                and current.get('name')=='零胜战' and not current.get('fan_card') and fan_list_visible(p)):
            if self._bind_maiden(p, current):
                return super().race_screen(p)
            if not first_win_required(''.join(s for s,_,y in p.labels if y<152)):
                return False
        if (current.get('phase')=='menu' and current.get('turn')==self.state['turn']
                and current.get('name') and not _maiden_name(current['name'])
                and p.has('赛事一览|比赛一览|赛事列表',0,100)
                and first_win_required(''.join(s for s,_,y in p.labels if y<152))
                and p.has('零胜战',245,473)):
            if not (self.plan.get('race_retry') or {}).get('rescue_maiden'):
                raise Hold('尚未取得首胜，本场无法报名。请先完成零胜战，再核对粉丝要求')
            self.log.event('maiden-required',turn=self.state['turn'],blocked=current['name'],
                           message='目前只能参加零胜战，改为核对推荐补赛')
            self.save(race={**current, 'name':'零胜战','goal':False,'scroll':0})
        if p.has('^连续参赛$',280,510):
            r=self.state.get('race') or {}
            turn=self.state['turn']
            day=re.search(r'连续参赛(?:次数)?(?:将)?(?:达到|达|为)?([3-9]|[1-9][0-9])次',p.text.replace('|',''))
            pos=p.point('^确定$',748,957,410,650)
            if (r.get('phase')!='menu'
                    or r.get('turn')!=turn or r.get('streak_ack')
                    or self.state.get('pending')
                    or not p.has('连续参赛|干劲',480,770)
                    or not p.has('^取消$',748,957,60,319)
                    or p.has('消耗|购买|使用|闹钟|支付|宝石|道具|恢复|训练值')
                    or not pos or not bright_green(p.im,*pos)):
                raise Hold('未确认本回合的连战弹窗，未继续')
            # open_race already recorded this turn's menu before the tap.
            # A branch or maiden rescue can differ from the original calendar.
            if not (r.get('goal') is True or r.get('name')):
                raise Hold('未识别本次参赛入口')
            self.log.shot(p.im,f'consecutive-{turn:02d}')
            # The title, paired buttons and pending menu identify this warning.
            # A missing count should not overwrite the observed race streak.
            self.save(race={**r,'streak_ack':True}, **({'race_streak':int(day[1])-1} if day else {}))
            self.tap('planned-consecutive',pos,limit=1)
            return True
        if self._rescan_planned_list(p, self.state.get('race') or {}):
            return True
        return super().race_screen(p)

    def _rescan_planned_list(self, p, race):
        """One slower downward scan if the reverse search has reached the top."""
        turn = self.state['turn']
        if (race.get('phase') != 'menu' or race.get('turn') != turn or race.get('scroll', 0) < 8
                or not race.get('name') or race.get('goal') or race.get('retry_phase')
                or race.get('fan_card') or self.state.get('pending') or self.state.get('fan_search')
                or not p.has('赛事一览|比赛一览|赛事列表|赛事选择',0,96)
                or not self._planned_race_row(race['name'])):
            return False
        if p.has('支付|购买|充值|消耗|使用道具|闹钟|放弃|重试|确认|取消|确定'):
            raise Hold('赛事列表出现未确认的弹窗，未继续滑动')
        if not fan_list_visible(p):
            return False
        # Both the career date and the browsed list must still belong to this
        # exact calendar entry. A later year can have the same race title.
        scan = race.get('list_rescan')
        if any(parse_turn(''.join(t for t,x,y in p.labels if lo<=y<hi and 140<=x<495)) != turn
               for lo,hi in ((20,74),(609,681))):
            if scan:
                raise Hold('复查赛事列表时日期未确认，未继续选赛')
            return False
        more = fan_scroll_available(p)
        if not more and not scan:
            return False
        if more:
            # Match the scroll strip used by fan_scroll_available. Require a
            # contiguous dark thumb, not scattered dark pixels on the rail.
            strip = p.im[690:1010,698:703].mean(axis=(1,2))
            band = ((strip>80)&(strip<170)).astype(np.uint8)
            runs = np.flatnonzero(np.convolve(band,np.ones(14,np.uint8),'valid')==14)
            if not len(runs):
                if scan:
                    raise Hold('复查赛事列表时未确认滚动位置')
                return False
            top = int(runs[0])
            if not scan and top > 14:
                return False
        # Selection, review and submission remain with the original handlers.
        if self.selected_race_visible(p, race['name']) or self.find_race_in_list(p, race['name']):
            return False
        steps = scan['steps'] if scan else 0
        if not more or steps >= 12:
            raise Hold('本页未找到指定赛事 '+race['name'])
        if scan and top <= scan['top'] + 2:
            if not scan.get('rechecked'):
                self.save(race={**race,'list_rescan':dict(scan,rechecked=True)})
                self.log.wait(.35)
                return True
            raise Hold('赛事列表未继续推进，未找到指定赛事 '+race['name'])
        self.save(race={**race,'list_rescan':dict(steps=steps+1,top=top)})
        self.tap('rescan-planned-races',(490,931,490,811,820),limit=12)
        self.log.wait(.65)
        return True

    def _scheduled_race_row(self):
        calendar = self.state.get('uaf_schedule', self.plan.get('schedule', {}))
        rid = calendar.get(str(self.state.get('turn')))
        if not rid:
            return None
        rid = str(rid).removeprefix('race:')
        from .plan import race_map
        day, row = race_map().get(rid, (None, None))
        return row if day == self.state.get('turn') else None

    def _planned_race_row(self, name):
        row = self._scheduled_race_row()
        return row if row and row['name_zh_cn'] == name else None

    def selected_race_visible(self, p, name):
        card = (self.state.get('race') or {}).get('fan_card')
        if _course_bound(card):
            row = _visible_fan_course(p, card, name, self.state['turn'])
            # fan_candidates anchors the title 18 px above the reward. The
            # course line is 57 px above it, including for ungraded maidens.
            return row is not None and _green_corners(p, row['y'] - 39)
        if name=='零胜战':
            from ..auto_trainer.larc_first_win import selected_first_win_candidate
            title=''.join(s for s,_,y in p.labels if y<152)
            if (p.has('零胜战',245,474) and p.has('零胜',675,853)
                    and selected_first_win_candidate(p.im,title)):
                return True
            raise Hold('请核对已选零胜战的场地和距离适性，不随意替换赛事')
        if super().selected_race_visible(p, name):
            return True
        if card and _race_title(card.get('name', '')) == _race_title(name):
            target = _race_title(name)
            if target and target in _joined_plaque_text(p.labels, 210, 493, 360, 665):
                return True
            marked_fc = _marked_row(p)
            if marked_fc is not None:
                for c in fan_candidates(p):
                    if (abs(int(c['y']) - (marked_fc + 21)) <= 32
                            and c.get('surface') == card.get('surface')
                            and c.get('meters') == card.get('meters')
                            and (_race_title(c['name']) == target or c.get('reward') == card.get('reward'))):
                        return True
        row = self._planned_race_row(name)
        if row and row['grade'] == 'Pre-OP':
            return any(target_visible(p, alias, 210, 493) for alias in row['ocr_names'])
        if row and row.get('apk_code') == '1110':
            return bool(p.has('英里冠军', 240, 430, 380, 640))
        if row:
            if _race_date_mismatch(p, self.state['turn']):
                return False
            marked = _marked_row(p)
            if marked is not None:
                # A list animation can briefly leave the previous title behind.
                from .plan import race_map
                if any(_calendar_plaque(p,other,marked-18,marked+93,141)
                       for day,other in race_map().values()
                       if day == self.state['turn'] and other['race_id'] != row['race_id']):
                    return False
            if _calendar_plaque(p,row,210,493,510):
                return True
            heading = _joined_plaque_text(p.labels,309,440,410,609)
            if marked is None:
                return _recheck_selected_course(getattr(self, 'eyes', None), p, row, self.state['turn'], heading)
            listed = _listed_plaque(p,row,marked=marked)
            title = _race_title(name)
            # This decorative logo often reads 家 for 冢. Handle both mixed
            # and identical OCR readings without changing the confirmation gate.
            if _known_plaque_slip(title, heading):
                plaque = _joined_plaque_text(p.labels, marked-18, marked+93, 42, 240)
                if plaque and plaque not in (title, heading):
                    return False
                return _marked_unique_course_matches(p, row, self.state['turn'], marked)
            slip = _single_heading_slip(title, heading)
            if listed is None:
                row_plaque = _joined_plaque_text(p.labels, marked-18, marked+93, 42, 240)
                same_dropped_glyph = bool(
                    row.get('race_id') == 'race.1007.classic.05.first'
                    and slip and len(heading) == len(title) - 1
                    and heading == title[1:] and row_plaque == heading
                )
                # Keep the course fallback for unreadable plaques, course aliases
                # (oi / 大井), and a single dropped glyph repeated identically on
                # both plaques of a unique scheduled course (e.g. 播协会英里杯).
                if (slip and row_plaque and not same_dropped_glyph
                        and title_cluster(p, name, marked-18, marked+93, 141) is None):
                    return False
                return _marked_unique_course_matches(p, row, self.state['turn'], marked)
            if (_calendar_plaque(p,row,210,493,510,corroborated=True)
                    or not any(409 < x < 610 and 309 <= y < 440 for _,x,y in p.labels)):
                return True
            if (not re.search(r'[0-9A-Za-z]', title)
                    and re.sub(r'[0-9A-Za-z]+', '', heading) == title
                    and title_cluster(p, name, marked-18, marked+93, 141) is not None):
                return True
            if slip and title_cluster(p,name,marked-18,marked+93,141) is not None:
                if len(heading) > len(title):
                    return _marked_unique_course_matches(p,row,self.state['turn'],marked)
                return _unique_planned_course(row,self.state['turn'])
            # Only the unresolved heading reaches this point. The row must
            # already be marked, named and unique before spending another OCR.
            if (one_glyph_noise(title, heading)
                    and title_cluster(p,name,marked-18,marked+93,141) is not None
                    and _marked_unique_course_matches(p,row,self.state['turn'],marked)):
                return _reread_heading(getattr(self,'eyes',None), p, title, heading)
        return False

    def find_race_in_list(self, p, name):
        card = (self.state.get('race') or {}).get('fan_card')
        if _course_bound(card):
            row = _visible_fan_course(p, card, name, self.state['turn'])
            return (144, row['y']) if row else None
        pos = super().find_race_in_list(p, name)
        if pos is not None:
            return pos
        if card and _race_title(card.get('name', '')) == _race_title(name):
            target = _race_title(name)
            for c in fan_candidates(p):
                cy = int(c['y'])
                if (_race_title(c['name']) == target or (
                        c.get('meters') == card.get('meters')
                        and c.get('surface') == card.get('surface')
                        and target in _joined_plaque_text(p.labels, cy - 54, cy + 55, 35, 243))):
                    return (144, min(992, max(705, cy)))
        row = self._planned_race_row(name)
        if row and row['grade'] == 'Pre-OP':
            for alias in row['ocr_names']:
                pos = title_cluster(p, alias, 687, 1016, 141)
                if pos is not None:
                    return pos
            # These six courses are unique by date, venue, surface and distance.
            for label, x, y in p.labels:
                if 670 <= y <= 991 and 245 <= x <= 358 and _open_grade(label):
                    details = ''.join(t for t, xx, yy in p.labels if xx >= 320 and abs(yy-y) <= 18)
                    if _same_open_course(details, row):
                        return (144, min(992, y+28))
            return None
        if row and not _race_date_mismatch(p, self.state['turn']):
            pos = _calendar_plaque(p,row,687,1016,141) or _listed_plaque(p,row)
            if pos is not None:
                return pos
        if not row or row.get('grade') != 'G1' or not _unique_planned_course(row,self.state['turn']):
            return None
        for s, x, y in p.labels:
            if not (672 <= y <= 1005 and x >= 260):
                continue
            row_text = ''.join(s2 for s2, xx, yy in p.labels if xx >= 260 and abs(yy - y) <= 18)
            if _course_text_matches_row(row_text, row):
                bad_grade = any(
                    g in s2
                    for s2, xx, yy in p.labels
                    if abs(yy - y) <= 25 and 250 <= xx <= 355
                    for g in ('OP', 'GII', 'GIII', 'G2', 'G3')
                )
                if not bad_grade:
                    return (144, min(992, max(705, int(y) + 28)))
        return None

    def _confirm_giii_ribbon(self, p, race, grades, details, row=None):
        """Resolve a missing I only with the exact title and a verified G3 course."""
        turn, name = race['turn'], race['name']
        if (grades != {'G2'} or self.state.get('pending') or race.get('retry_phase') or race.get('goal')
                or not p.has('^参赛确认$|^出赛确认$', 280, 370)
                or not p.has('^GII$', 371, 416, 32, 115)
                or p.has('支付|购买|充值|消耗|使用道具|闹钟|连续参赛|放弃|重试')
                or _race_date_mismatch(p, turn)
                or not target_visible(p, name, 450, 625)
                or _joined_plaque_text(p.labels, 450, 625, 150, 570) != _race_title(name)):
            return False
        if row is None:
            # Quota and Pt races come from a list card, not the saved schedule.
            from .plan import race_map
            card = race['fan_card']
            if (card.get('grade') != 'G3' or card.get('open_grade') or _course_bound(card)
                    or card.get('suitable') is not True or card['name'] != name
                    or not _holding_date_matches(details, turn)):
                return False
            matches = [r for day,r in race_map().values() if day == turn and r['name_zh_cn'] == name
                       and r['surface_zh'] == card['surface'] and r['distance_m'] == card['meters']]
            if len(matches) != 1 or (race.get('pt_extra') and race.get('pt_race_id') != matches[0]['race_id']):
                return False
            row = matches[0]
        return (row['grade'] == 'G3' and _same_open_course(details, row)
                and _green_giii_badge(p.im))

    def confirmed_race_title(self,p,race):
        if race.get('name')=='零胜战' and not _course_bound(race.get('fan_card')):
            return (race.get('phase')=='ready' and race.get('turn')==self.state.get('turn')
                    and p.has('零胜战',340,665,100,640))
        if race.get('phase')!='ready' or race.get('turn')!=self.state.get('turn'):
            return False
        if race.get('fan_card'):
            card=race['fan_card']
            details=''.join(t for _,_,t in sorted(
                (y//18,x,s) for s,x,y in p.labels if 635<=y<=745 and 40<=x<=670))
            distances={int(n) for n in re.findall(r'([0-9]{3,4})米',details)}
            if _course_bound(card) and (_race_title(race['name']) != _race_title(card['name'])
                    or not distances or card['surface'] not in details):
                return False
            if (distances and distances!={card['meters']}) or any(
                    s in details and s!=card['surface'] for s in ('泥地','草地')):
                return False
            if _holding_date_conflict(details, race['turn']) or parse_turn(details) not in (None, race['turn']):
                return False
            grade = 'OP' if card.get('open_grade') and card.get('grade') == 'other' else card.get('grade')
            badges = {'OP' if s in ('OP', '公开赛') else _badge_grade(s)
                      for s, x, y in p.labels if 340 <= y <= 494 and x < 151} - {None}
            if badges and grade and badges != {grade}:
                return self._confirm_giii_ribbon(p, race, badges, details)
            facts = _fan_course_facts()
            target = _race_title(card['name'])
            key = race['turn'], target, grade, card['surface'], card['meters']
            candidates = {row[5:] for row in facts if row[:5] == key}
            if len(candidates) == 1:
                expected_venue, _ = next(iter(candidates))
                known_venues = {row[5] for row in facts}
                matched_venues = {v for v in known_venues if v in details}
                if matched_venues and expected_venue not in matched_venues:
                    return False
            return (super().confirmed_race_title(p,race)
                    or p.has('^'+re.escape(card['name'])+'$',320,670,70,660)
                    or bool(target and target in _joined_plaque_text(p.labels,320,671,70,660))
                    or (not self.state.get('pending') and
                        _reread_fan_plaque(getattr(self, 'eyes', None), p, race, details)))
        modal_details=''.join(t for _,_,t in sorted(
            (y//18,x,s) for s,x,y in p.labels if 635<=y<=745 and 40<=x<=670))
        if _holding_date_conflict(modal_details, race['turn']) or parse_turn(modal_details) not in (None, race['turn']):
            return False
        row = self._planned_race_row(race['name'])
        exact = super().confirmed_race_title(p,race)
        if not row:
            return exact
        # A confirmed selection and a unique course identify the event even
        # when its ornamental lettering is unreadable or has a stray stroke.
        course = ''.join(s for s,x,y in p.labels if 638 <= y <= 731 and x < 495)
        variants = _row_course_variants(row)
        allowed_distances = {d for _, d in variants}
        allowed_venues = {v for v, _ in variants}
        distances = {int(n) for n in re.findall(r'([0-9]{3,4})米', course)}
        if distances and not (distances <= allowed_distances):
            return False
        matched_venues = {v for v in allowed_venues if v in course}
        if matched_venues and distances and not any(v in matched_venues and d in distances for v, d in variants):
            return False
        surfaces = {s for s in ('泥地', '草地') if s in course}
        if surfaces and surfaces != {row['surface_zh']}:
            return False
        if surfaces and distances and not matched_venues:
            from .plan import race_map
            venues = {'大井' if item['venue_zh']=='oi' else item['venue_zh']
                      for _,item in race_map().values()}
            if any(v in course for v in venues):
                return False
        badges = {label for label,x,y in p.labels if 340 <= y <= 494 and x < 151}
        grades = {_badge_grade(label) for label in badges} - {None}
        if grades and grades != {row['grade']}:
            return self._confirm_giii_ribbon(p, race, grades, course, row)
        if exact or any(target_visible(p, alias) for alias in row.get('ocr_names', ())):
            return True
        if _race_date_mismatch(p,race['turn']):
            return False
        course_ok = bool(matched_venues and distances and surfaces)
        grade_ok = bool(grades or (row['grade']=='G1' and _blue_grade_badge(p.im)))
        if _calendar_plaque(p,row,230,677,360,corroborated=course_ok and grade_ok):
            return True
        return course_ok and grade_ok and _unique_planned_course(row,race['turn'],confirming=True)

    def race_day(self,p):
        date=''.join(s for s,x,y in p.labels if 25 < y < 132)
        turn=parse_turn(date,None,expected=self.state['turn']+int(bool(self.state.get('pending'))))
        if '出道前' in date and '比赛日' in date:
            turn=11
        if turn not in self.state.get('uaf_fixed',self.plan['goals']):
            if (turn==self.state['turn']+int(bool(self.state.get('pending')))
                    and p.has('比赛日|目标赛事',40,140)):
                # Only the actual goal screen can override the advance schedule.
                fixed,elective=adapt_goal_day(self.plan,self.state,turn)
                self.save(uaf_fixed=fixed,uaf_schedule=elective)
                self.log.event('goal-variant',turn=turn,fixed=fixed,elective=elective)
            else:
                raise Hold('未能核对目标赛日期 '+date[:32])
        self.advance(turn)
        if getattr(self, '_resumed_race_menu', False):
            self._resumed_race_menu = False
            stale_race = self.state.get('race') or {}
            if stale_race.get('phase') in ('menu', 'ready') and not self.state.get('pending'):
                self.save(race=None)
        elif (self.state.get('race') or {}).get('turn') not in (None, turn) and not self.state.get('pending'):
            self.save(race=None)
        if self.state.get('pending'):
            return False
        if self.state.get('race'):
            return False
        if self.before_action(p,turn):
            return True
        self.open_race(p,turn)
        return True

    @staticmethod
    def _meet_final_entry(p):
        return bool(
            (p.has('最终决赛', 0, 120) or p.has('最终决赛', 490, 814))
            and p.has('获得!?', 948, 1136)
            and (p.has('大赛期待[值位]|盛况空前|直播')
                 or (p.has('最终决赛', 0, 120) and p.has('最终决赛', 490, 814)))
            and not p.has('取消|确认|宝石|购买|支付')
        )

    @staticmethod
    def _meet_compete_entry(p):
        return bool(
            p.has('实战', 898, 1158)
            and (p.has('大赛期待[值位]|盛况空前')
                 or p.has('选拔赛|摸底测试|最终决赛|直播', 0, 790)
                 or (p.has(r'U\.?A\.?F', 0, 80) and p.has(r'U\.?A\.?F', 1050, 1165)))
            and not p.has('赛事|^比赛$', 1010)
            and not p.has('取消|确认|宝石|购买|支付')
        )

    @staticmethod
    def _meet_broadcast_skip(p, *, playing=False):
        if p.has('取消|确认|购买|支付|返回|主页|养成!|选择剧本|进入商量|大赛结束|大赛成绩|结果详情|优胜数|跳过|缩短版|记录'):
            return None
        if not (playing
                or p.has('摸底测试|选拔赛|最终决赛|球类项目|格斗项目|自由项目', 0, 150)
                or (p.has(r'ATHLETICFESTIVAL|U\.?A\.?F', 540, 760) and p.has('特雷森', 1000, 1160))):
            return None
        return meet_skip_button(p.im)

    @staticmethod
    def _meet_result_button(p):
        if p.has('取消|购买|支付|确认'):
            return None
        is_sheet = (p.has('大赛结束|大赛成绩', 0, 230)
                    and p.has('竞技详情|结果详情', 240, 560)
                    and p.has('获胜|入围', 210, 360))
        is_champ = (p.has('结果详情', 980, 1130)
                    and (p.has('^优胜数[0-9]*$', 980, 1130)
                         or p.has('总冠军|综合优胜|总合优胜', 780, 960)))
        if (is_sheet or is_champ) and (pos := p.point('^继续$', 1020, 1270, 195, 530)) and bright_green(p.im, *pos):
            return pos
        return None

    @staticmethod
    def _meet_overview_button(p, *, require_green=False):
        if p.has('取消|购买|支付|确认'):
            return None
        if not (p.has('选拔赛第1轮|选拔赛第2轮|选拔赛第3轮')
                and p.has('高级12月下半月|最终决赛|摸底测试')
                and p.has('举办|获胜')):
            return None
        pos = p.point('^继续$', 1020, 1270, 195, 530)
        if require_green:
            return pos if (pos and bright_green(p.im, *pos)) else None
        return pos or (364, 1128)

    def meet_screen(self,p):
        turn = self.state['turn']
        on_clock = (turn + 1) in CLOCKS
        skip_key = f"{turn}:{len(self.state.get('wins', []))}"
        if (self.state.get('meet_skipped') != skip_key
                and (pos := self._meet_broadcast_skip(
                    p, playing=(self.state.get('meet_playing') == turn)))):
            self.log.shot(p.im, f'meet-skip-{turn:02d}')
            self.save(meet_skipped=skip_key)
            if not on_clock:
                self._align_resume = True
            self.tap('skip-uaf-intro', pos, limit=1)
            return True
        if self._meet_final_entry(p):
            self.log.shot(p.im, f'meet-{turn:02d}')
            self.save(meet_playing=turn, meet_skipped=None)
            if not on_clock:
                self._align_resume = True
            self.tap('final-meet', (360, 1052), limit=2)
            return True
        if self._meet_compete_entry(p):
            self.log.shot(p.im, f'meet-{turn:02d}')
            self.save(meet_playing=turn, meet_skipped=None)
            if not on_clock:
                self._align_resume = True
            self.tap('compete-meet', (360, 1084), limit=3)
            return True
        is_on_clock_result = on_clock and (
            p.has('^大赛结束$|^大赛成绩$|^优胜数[0-9]+$')
            or (p.has('结果详情') and (p.has('总冠军|综合优胜|总合优胜') or p.has('^优胜数[0-9]*$', 980, 1130)))
        ) and not p.has('取消|购买|支付|确认')
        off_clock_pos = None if on_clock else self._meet_result_button(p)
        if is_on_clock_result or off_clock_pos is not None:
            if p.has('^关闭$', 1000):
                self.tap('meet-details-close', p.point('^关闭$', 1000))
                return True
            pos = off_clock_pos or p.point('^继续$', 1020, 1270, 195, 530)
            if not pos:
                return False
            wins = _extract_meet_wins(p)
            self.log.shot(p.im, f'meet-result-{turn:02d}')
            if on_clock:
                stage = CLOCKS.index(turn + 1)
                values = list(self.state.get('wins', []))
                if wins is not None and len(values) == stage:
                    values.append(wins)
                    self.save(wins=values, meet_playing=None, meet_skipped=None)
                    self.log.event('meet-result', stage=stage, wins=wins,
                                   message=f'第 {stage+1} 届 UAF 获胜 {wins} 项')
                else:
                    self.save(meet_playing=None, meet_skipped=None)
            else:
                prev_wins = (self.state.get('resumed_meet') or {}).get('wins')
                eff_wins = wins if wins is not None else prev_wins
                self.save(resumed_meet=dict(wins=eff_wins), meet_playing=None, meet_skipped=None)
                self._align_resume = True
            self.tap('meet-continue', pos, limit=3)
            return True
        if pos := self._meet_overview_button(p, require_green=True):
            self.save(meet_playing=None, meet_skipped=None)
            if not on_clock:
                self._align_resume = True
            self.tap('meet-overview', pos, limit=6)
            self.log.wait(.55)
            return True
        if (self._meet_overview_button(p, require_green=False) is not None):
            self.log.wait(.45)
            return True
        return False
