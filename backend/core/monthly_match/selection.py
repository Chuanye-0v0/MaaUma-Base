"""Monthly single-entry roster. Preserve the user's current filter."""
import re

import cv2
import numpy as np

from core.legend_selection import observer as legend
from core.legend_selection.runner import next_list_overlap, qualifies as legend_qualifies
from core.racing_carnival.observer import _is_dimmed_portrait
from core.strongest_team.observer import Page, clean

from .options import TRACKS


_TRACK = {label: track for track, label in TRACKS.items()}


def qualifies(observed):
    """In Monthly Match a distance A receives the S bonus. Surface is unchanged."""
    ready = legend_qualifies(observed)
    if ready is not True:
        return ready
    return observed['distance'] in ('A', 'S')


def _track(page):
    def line(box):
        return ''.join(t['text'] for t in sorted(page.rows(box), key=lambda t: t['bbox'][0])
                       if t['confidence'] >= .9)

    header = line((20, 52, 705, 104))
    match = re.fullmatch(r'(?:特殊)?常规赛事第\d+周(泥地|短距离|英里|中距离|长距离)', header)
    if not match:
        return None
    # Dirt is a separate category even on a mile course. Compare both grade
    # labels with the actual course rather than deriving distance from the tab.
    course = re.search(r'(泥地|草地)\d{3,4}米\((短距离|英里|中距离|长距离)\)', line((15, 104, 705, 150)))
    if not course:
        return None
    surface, distance = course.groups()
    if (match[1] != ('泥地' if surface == '泥地' else distance)
            or line((463, 190, 548, 239)) != surface or line((455, 239, 548, 284)) != distance):
        return None
    return _TRACK[match[1]]


def _scrollbar(image, observed):
    # The recording's track extends to y=1010. The legend observer samples
    # only to 1007 and can also miss the rounded leading end at y=653.
    slots = observed['candidates']
    top_row = bool(slots) and abs(slots[0]['row_y'] - 791) <= 8
    observed.update(at_top=False, at_bottom=False)
    b, g, _ = cv2.split(image[647:1013, 697:708].astype(np.int16))
    thumb = np.flatnonzero(((b - g > 4) & (b < 185) & (g < 165) & (g > 60)).sum(axis=1) >= 3)
    if len(thumb) >= 6 and np.max(np.diff(thumb)) <= 2:
        observed.update(at_top=top_row and bool(thumb[0] <= 9), at_bottom=bool(thumb[-1] >= 355),
                        thumb_y=int(thumb[0]) + 647)
    elif not len(thumb) and observed['grid_complete']:
        # No scroll bar on a short filtered list. Require visible empty space
        # below a top-aligned grid, outside the sort controls.
        last = slots[-1]['row_y']
        if (top_row and last <= 955
                and (image[last + 18:1017, 35:240].min(axis=2) > 215).mean() > .95):
            observed.update(at_top=True, at_bottom=True)


def _highlight(image, slots):
    # Rank badges can fool the colour-independent legend bracket detector.
    # Check for the monthly page's green ink on all four matching corners.
    green = legend._green(image)
    selected = []
    for index, slot in enumerate(slots):
        x, y = slot['point'][0], slot['row_y']
        if (all(green[top:bottom, left:right].sum() >= 45
                for left, right in ((x - 79, x - 48), (x + 38, x + 69))
                for top, bottom in ((y - 145, y - 95), (y - 42, y - 1)))
                and legend._selection_brackets(image, x, y)):
            selected.append(index)
    return selected[0] if len(selected) == 1 else None


def _verified_roster(obs):
    slots = obs.get('candidates') or []
    if not slots or not legend.grid_ready(obs):
        return False
    for i, slot in enumerate(slots):
        if slot['column'] != i % 5 or slot['row_y'] != slots[i - i % 5]['row_y']:
            return False
        if not slot.get('dimmed') and (type(slot.get('score')) is not int or slot['score'] <= 0):
            return False
    scores = [slot['score'] for slot in slots if type(slot.get('score')) is int]
    return scores == sorted(scores, reverse=True)


def _selected(obs):
    index = obs.get('selected')
    slots = obs['candidates']
    if (type(index) is not int or not 0 <= index < len(slots) or slots[index].get('dimmed')
            or not obs.get('name') or qualifies(obs) is not True):
        return None
    return dict(name=obs['name'], score=slots[index]['score'], surface=obs['surface'], distance=obs['distance'])


def observe_selection(image, tokens, ocr=None):
    """Return same-frame evidence and navigation targets, with no filter controls."""
    if image is None or image.shape[:2] != (1280, 720):
        return None
    page = Page(image, tokens)
    title = page.find('选择参赛优俊少女', (0, 0, 280, 55))
    if not title or title['confidence'] < .9:
        return None
    track = _track(page)
    if not track:
        return None
    rows = list(page.tokens)
    if ocr is not None:
        # A compressed frame can weaken the white text on the filter pill.
        # Accept a weak reading only when the enlarged local text agrees.
        label = page.find(('筛选:开', '筛选:关'), (250, 960, 400, 1020))
        if label and label['confidence'] < .9:
            crop = cv2.resize(image[974:1010, 270:365], None, fx=4, fy=4)
            reads, _ = ocr(crop, use_det=False, use_cls=False)
            if reads and len(reads) == 1 and reads[0][1] >= .95 and clean(reads[0][0]) == label['text']:
                rows.append(dict(label, confidence=float(reads[0][1])))
        legend._read_selection_grades(image, rows, ocr)
        rows = legend.refine_scores(image, rows, ocr)
    # Consider the full-frame letters alongside the local reads. The shared
    # observer ignores conflicting strong grades and never borrows running style.
    for source, box in [('surface_grade', (542, 192, 586, 237)),
                        ('distance_grade', (542, 239, 586, 283))]:
        rows.extend(dict(t, source=source) for t in page.rows(box)
                    if not t.get('source') and re.fullmatch('[SABCDEFG]', t['text']))
    obs = legend.observe(cv2.imencode('.bmp', image)[1].tobytes(), rows)
    if obs['page'] != 'selection':
        return None
    obs.pop('tokens')
    obs.pop('frame_sha256')  # the caller owns the original screenshot
    controls = obs['actions']
    obs.update(actions={}, track=track, horse=None, selected=_highlight(image, obs['candidates']))
    if any('无法选择' in t['text'] for t in page.rows((45, 585, 675, 705))):
        obs['selection_rejection'] = 'unavailable'
    for slot in obs['candidates']:
        if _is_dimmed_portrait(image, *slot['point']):
            slot['dimmed'] = True
    _scrollbar(image, obs)
    if (obs['sort_field'] != '评价' or obs['direction'] != '降序'
            or obs['filter_state'] is None or not _verified_roster(obs) or obs.get('selection_rejection')):
        return obs

    for index, slot in enumerate(obs['candidates']):
        key = f'horse_{index}'
        if not slot['dimmed'] and key in controls and index != obs['selected']:
            obs['actions'][key] = controls[key]
    if obs.get('thumb_y') is not None:
        for key, edge in [('scroll_top', 'at_top'), ('scroll_next', 'at_bottom')]:
            if not obs[edge] and key in controls:
                obs['actions'][key] = controls[key]
    obs['horse'] = _selected(obs)
    confirm = page.find('确定', (245, 1030, 475, 1130))
    if (obs['horse'] and confirm and confirm['confidence'] >= .9 and page.enabled(confirm)
            and legend._green(image[1050:1110, 240:480]).mean() > .5):
        x, y, r, b = confirm['bbox']
        obs['actions']['confirm_selected'] = dict(point=[(x + r) // 2, (y + b) // 2])
    return obs


def choose_selection(observed, memory):
    """Call once per fresh observation, with a new dictionary for each entry."""
    if not observed or observed.get('page') != 'selection' or not observed.get('track'):
        return None
    obs = observed
    if obs.get('sort_field') not in (None, '评价') or obs.get('direction') not in (None, '降序'):
        raise RuntimeError('selection_not_sorted')
    if (not obs.get('sort_field') or not obs.get('direction') or not obs.get('filter_state')
            or not _verified_roster(obs)):
        return None
    for field in ('track', 'filter_state'):
        if memory.setdefault(field, obs[field]) != obs[field]:
            raise RuntimeError('selection_context_changed')
    actions = obs['actions']
    slots = obs['candidates']
    previous = memory.get('viewport')
    pending = memory.get('pending')
    start = memory.get('start', 0)

    if pending == 'confirm_selected':
        return None
    if pending == 'scroll_top':
        if not obs.get('at_top') and (obs.get('thumb_y') is None or obs['thumb_y'] >= previous['thumb_y']):
            return None
    elif pending == 'scroll_next':
        if legend.same_list(previous, obs):
            return None
        start = next_list_overlap(previous, obs)
        if not start:
            raise RuntimeError('selection_scroll_overlap_unverified')
    elif previous:
        if not legend.same_list(previous, obs):
            raise RuntimeError('selection_candidate_list_changed')
        if pending is not None:
            if obs.get('selection_rejection') and obs.get('selected') != pending:
                memory.update(start=pending + 1, pending=None)
                return None
            if obs.get('selected') != pending:
                return None  # old highlight, never tap twice or infer a receipt
            start = pending
    if obs.get('selection_rejection'):
        return None

    def request(action, target=None):
        if action not in actions:
            return None
        memory.update(viewport=dict(candidates=slots, grid_geometry_verified=True, thumb_y=obs.get('thumb_y')),
                      start=start, pending=action if target is None else target)
        return action

    if (not previous or pending == 'scroll_top') and not obs.get('at_top'):
        return request('scroll_top')
    selected = obs.get('selected')
    for index in range(start, len(slots)):
        if slots[index].get('dimmed'):
            continue
        # A tied, already selected horse has the same priority.
        if (type(selected) is int and index <= selected < len(slots)
                and slots[selected]['score'] == slots[index]['score'] and _selected(obs)):
            return request('confirm_selected')
        if index != selected:
            return request(f'horse_{index}', index)
        if qualifies(obs) is not False:
            return None  # unknown grade or missing name cannot justify a skip
    if obs.get('at_bottom'):
        raise RuntimeError('no_qualified_horse')
    return request('scroll_next')
