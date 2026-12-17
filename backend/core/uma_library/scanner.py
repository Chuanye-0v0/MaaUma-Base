"""Read-only owned Uma library scanner; mutating or unlock actions are strictly forbidden."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time

import cv2
import numpy as np

from core.current_profile.observer import (
    _portrait_key,
    _stars,
    observe as observe_inventory,
    read_tokens,
)

READ_ONLY_UMA_ACTIONS = frozenset({
    'open_enhance',
    'open_uma',
    'open_uma_list',
    'scroll_uma_top',
    'scroll_uma',
    'close_detail',
    'back_home',
    'close_uma_help',
    'close_notice',
    'close_story',
    'confirm_date_change',
})
_UMA_SLOT_RE = re.compile(r'uma_(\d+)')
_AWAKENING_RE = re.compile(r'觉醒(?:等级|Lv\.?)?\s*(\d+)', re.IGNORECASE)
_POPUP_ACTIONS = {
    'uma_unlock_help': 'close_uma_help',
    'notice': 'close_notice',
    'story_unlock': 'close_story',
    'date_change': 'confirm_date_change',
    'uma_detail': 'close_detail',
}
_NAV_ACTIONS = {
    'home': 'open_enhance',
    'enhance_menu': 'open_uma',
    'uma_menu': 'open_uma_list',
}


def is_read_only_action(action_id) -> bool:
    return action_id in READ_ONLY_UMA_ACTIONS or bool(_UMA_SLOT_RE.fullmatch(str(action_id)))


def _safe_step(device, action_id, stop_event=None):
    if not is_read_only_action(action_id):
        raise RuntimeError('forbidden_mutating_action')
    if stop_event is not None:
        return device.step(action_id, stop_event=stop_event)
    return device.step(action_id)


def _is_stopped(stop) -> bool:
    if stop is None:
        return False
    if callable(stop):
        return bool(stop())
    if hasattr(stop, 'is_set'):
        return bool(stop.is_set())
    return bool(stop)


def _stop_event_for_device(stop):
    if stop is None or hasattr(stop, 'is_set'):
        return stop
    if callable(stop):
        class _StopEvent:
            def is_set(self):
                return bool(stop())
        return _StopEvent()
    return None


def _boxes_overlap(a, b) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _normalize_text(value) -> str:
    if not isinstance(value, str):
        return ''
    text = value.strip()
    text = text.replace('【', '[').replace('】', ']')
    if text.startswith('[') and text.endswith(']') and len(text) >= 2:
        text = text[1:-1]
    return re.sub(r'[\s·・•\-_—–!！?？:：\'\"‘’“”()（）\[\]【】]', '', text).casefold()


def _knowledge_data_dir() -> Path:
    candidates = []
    env_tools = os.environ.get('MAAUMA_KNOWLEDGE_TOOLS_DIR')
    if env_tools:
        candidates.append(Path(env_tools) / 'data' / 'knowledge')
    root = Path(__file__).resolve().parents[3]
    candidates.extend([
        root / 'knowledge-tools' / 'data' / 'knowledge',
        Path(__file__).resolve().parents[2] / 'knowledge-tools' / 'data' / 'knowledge',
    ])
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def load_uma_catalog(roster_path=None, jp_umas_path=None) -> tuple[list[dict], dict]:
    """Load roster.json records and jp-umas.json character/outfit references."""
    data_dir = _knowledge_data_dir()
    r_path = Path(roster_path) if roster_path is not None else data_dir / 'roster.json'
    j_path = Path(jp_umas_path) if jp_umas_path is not None else data_dir / 'jp-umas.json'
    roster_records: list[dict] = []
    jp_umas: dict = {}
    try:
        raw_roster = json.loads(r_path.read_text(encoding='utf-8-sig'))
        if isinstance(raw_roster, dict) and isinstance(raw_roster.get('records'), list):
            roster_records = raw_roster['records']
        elif isinstance(raw_roster, list):
            roster_records = raw_roster
    except (OSError, UnicodeError, ValueError):
        roster_records = []
    try:
        raw_jp = json.loads(j_path.read_text(encoding='utf-8-sig'))
        if isinstance(raw_jp, dict):
            jp_umas = raw_jp
    except (OSError, UnicodeError, ValueError):
        jp_umas = {}
    return roster_records, jp_umas


def load_entities_costume_index(entities_path=None) -> dict[str, dict]:
    """Load costume_id -> {uma_id, character_id, name, title, full_name, all_titles} from entities.json."""
    data_dir = _knowledge_data_dir()
    e_path = Path(entities_path) if entities_path is not None else data_dir / 'entities.json'
    index: dict[str, dict] = {}
    try:
        raw = json.loads(e_path.read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeError, ValueError):
        return index
    for ch in raw.get('characters', []) if isinstance(raw, dict) else []:
        if not isinstance(ch, dict):
            continue
        cid = ch.get('character_id')
        names_dict = ch.get('names') or {}
        char_name = str(names_dict.get('zh_cn') or names_dict.get('zh_tw') or names_dict.get('ja') or '').strip()
        all_char_names = [str(v).strip() for v in names_dict.values() if isinstance(v, str) and v.strip()]
        all_char_names.extend(str(a).strip() for a in (ch.get('aliases') or []) if isinstance(a, str) and a.strip())
        for costume in ch.get('costumes', []) or []:
            if not isinstance(costume, dict) or not costume.get('costume_id'):
                continue
            oid = str(costume['costume_id']).strip()
            c_names = costume.get('names') or {}
            raw_title = str(c_names.get('zh_cn') or c_names.get('zh_tw') or c_names.get('ja') or '').strip()
            title = raw_title[1:-1] if raw_title.startswith('[') and raw_title.endswith(']') and len(raw_title) >= 2 else raw_title
            all_titles = [str(v).strip() for v in c_names.values() if isinstance(v, str) and v.strip()]
            index[oid] = {
                'uma_id': oid,
                'character_id': int(cid) if str(cid).isdigit() else cid,
                'costume_id': int(oid) if oid.isdigit() else oid,
                'name': char_name,
                'title': title,
                'full_name': f'[{title}] {char_name}' if title and char_name else char_name,
                'all_names': all_char_names,
                'all_titles': all_titles,
            }
    return index


def resolve_catalog_by_uma_id(
    uma_id: str,
    roster_records: list[dict] | None = None,
    jp_umas: dict | None = None,
    entities_by_id: dict[str, dict] | None = None,
) -> dict:
    """Resolve canonical name/title/full_name for a matched 6-digit costume uma_id."""
    oid = str(uma_id or '').strip()
    if roster_records is None or jp_umas is None:
        loaded_roster, loaded_jp = load_uma_catalog()
        if roster_records is None:
            roster_records = loaded_roster
        if jp_umas is None:
            jp_umas = loaded_jp
    if entities_by_id is None:
        entities_by_id = load_entities_costume_index()

    rec = next((r for r in roster_records if isinstance(r, dict) and (str(r.get('id')) == oid or str(r.get('costume_id')) == oid)), None)
    ent = entities_by_id.get(oid) if isinstance(entities_by_id, dict) else None
    name = (rec or {}).get('name') or (ent or {}).get('name') or ''
    title = (rec or {}).get('outfit') or (ent or {}).get('title') or ''
    character_id = (rec or {}).get('character_id') if rec is not None else (ent or {}).get('character_id')
    if not name and len(oid) >= 4:
        cid_str = oid[:4]
        jp_entry = jp_umas.get(cid_str) if isinstance(jp_umas, dict) else None
        if isinstance(jp_entry, dict):
            jp_names = jp_entry.get('name') or []
            name = str(jp_names[0]) if jp_names else ''
            title = title or str((jp_entry.get('outfits') or {}).get(oid) or '')
            if character_id is None and cid_str.isdigit():
                character_id = int(cid_str)
    full_name = f'[{title}] {name}' if title and name else name
    return {
        'uma_id': oid,
        'character_id': character_id,
        'costume_id': int(oid) if oid.isdigit() else oid,
        'name': name,
        'title': title,
        'full_name': full_name,
    }


def match_uma_catalog(
    detail_char: dict,
    roster_records: list[dict] | None = None,
    jp_umas: dict | None = None,
    entities_by_id: dict[str, dict] | None = None,
) -> dict:
    """Match [title] name from uma_detail against roster.json, entities.json, and jp-umas.json."""
    if roster_records is None or jp_umas is None:
        loaded_roster, loaded_jp = load_uma_catalog()
        if roster_records is None:
            roster_records = loaded_roster
        if jp_umas is None:
            jp_umas = loaded_jp
    if entities_by_id is None:
        entities_by_id = load_entities_costume_index()

    name_norm = _normalize_text(detail_char.get('name'))
    title_norm = _normalize_text(detail_char.get('title'))
    if not name_norm:
        return {'uma_id': None, 'character_id': None, 'costume_id': None, 'name': '', 'outfit': '', 'status': 'unmatched', 'candidates': []}

    char_matches = []
    for rec in roster_records:
        if not isinstance(rec, dict):
            continue
        names = [rec.get('name'), *(rec.get('aliases') or [])]
        if any(_normalize_text(n) == name_norm for n in names if n):
            char_matches.append(rec)

    if char_matches:
        if title_norm:
            for rec in char_matches:
                oid = str(rec.get('id') or '')
                ent = entities_by_id.get(oid, {})
                outfits = [
                    rec.get('outfit'),
                    rec.get('outfit_reference_tw'),
                    rec.get('outfit_reference_jp'),
                    *(ent.get('all_titles') or []),
                ]
                if any(_normalize_text(o) == title_norm for o in outfits if o):
                    return {
                        'uma_id': str(rec['id']),
                        'character_id': rec.get('character_id'),
                        'costume_id': rec.get('costume_id'),
                        'name': rec.get('name') or detail_char.get('name') or '',
                        'outfit': rec.get('outfit') or detail_char.get('title') or '',
                        'status': 'matched',
                        'candidates': [str(rec['id'])],
                    }
            # Fallback: check entities.json & jp-umas.json outfits for the matched character_id
            char_ids = {str(rec.get('character_id')) for rec in char_matches if rec.get('character_id') is not None}
            for oid, ent in entities_by_id.items():
                if str(ent.get('character_id')) in char_ids and any(_normalize_text(t) == title_norm for t in ent.get('all_titles') or [] if t):
                    return {
                        'uma_id': str(oid),
                        'character_id': ent.get('character_id'),
                        'costume_id': ent.get('costume_id'),
                        'name': ent.get('name') or detail_char.get('name') or '',
                        'outfit': ent.get('title') or detail_char.get('title') or '',
                        'status': 'matched',
                        'candidates': [str(oid)],
                    }
            for cid in char_ids:
                jp_entry = jp_umas.get(cid)
                if not isinstance(jp_entry, dict):
                    continue
                for oid, oname in (jp_entry.get('outfits') or {}).items():
                    if _normalize_text(oname) == title_norm:
                        rec_by_id = next((r for r in char_matches if str(r.get('id')) == str(oid) or str(r.get('costume_id')) == str(oid)), None)
                        return {
                            'uma_id': str(oid),
                            'character_id': int(cid) if cid.isdigit() else cid,
                            'costume_id': rec_by_id.get('costume_id') if rec_by_id else (int(oid) if str(oid).isdigit() else oid),
                            'name': (rec_by_id or char_matches[0]).get('name') or detail_char.get('name') or '',
                            'outfit': detail_char.get('title') or oname,
                            'status': 'matched',
                            'candidates': [str(oid)],
                        }
        elif len(char_matches) == 1:
            rec = char_matches[0]
            return {
                'uma_id': str(rec['id']),
                'character_id': rec.get('character_id'),
                'costume_id': rec.get('costume_id'),
                'name': rec.get('name') or detail_char.get('name') or '',
                'outfit': rec.get('outfit') or '',
                'status': 'matched',
                'candidates': [str(rec['id'])],
            }
        return {
            'uma_id': None,
            'character_id': char_matches[0].get('character_id'),
            'costume_id': None,
            'name': char_matches[0].get('name') or detail_char.get('name') or '',
            'outfit': detail_char.get('title') or '',
            'status': 'ambiguous',
            'candidates': [str(r['id']) for r in char_matches if r.get('id')],
        }

    # Try matching directly against jp-umas.json
    for cid, jp_entry in jp_umas.items():
        if not isinstance(jp_entry, dict):
            continue
        jp_names = jp_entry.get('name') or []
        if any(_normalize_text(n) == name_norm for n in jp_names if n):
            outfits = jp_entry.get('outfits') or {}
            if title_norm:
                for oid, oname in outfits.items():
                    if _normalize_text(oname) == title_norm:
                        return {
                            'uma_id': str(oid),
                            'character_id': int(cid) if str(cid).isdigit() else cid,
                            'costume_id': int(oid) if str(oid).isdigit() else oid,
                            'name': detail_char.get('name') or '',
                            'outfit': detail_char.get('title') or oname,
                            'status': 'matched',
                            'candidates': [str(oid)],
                        }
            return {
                'uma_id': None,
                'character_id': int(cid) if str(cid).isdigit() else cid,
                'costume_id': None,
                'name': detail_char.get('name') or '',
                'outfit': detail_char.get('title') or '',
                'status': 'ambiguous',
                'candidates': [str(oid) for oid in outfits],
            }

    return {
        'uma_id': None,
        'character_id': None,
        'costume_id': None,
        'name': detail_char.get('name') or '',
        'outfit': detail_char.get('title') or '',
        'status': 'unmatched',
        'candidates': [],
    }


def _extract_awakening_level(tokens: list[dict], awakening_tokens: list[tuple[list[int], int]], boxes: list[list[int]]):
    for bbox, level in awakening_tokens:
        if any(_boxes_overlap(bbox, box) for box in boxes):
            return level
    # Handle split OCR tokens where '觉醒等级' and digit '1'..'5' are emitted separately.
    for box in boxes:
        has_label = any(
            t.get('confidence', 0) >= 0.75
            and '觉醒等级' in str(t.get('text', '')).replace(' ', '')
            and _boxes_overlap(t['bbox'], box)
            for t in tokens
        )
        if not has_label:
            continue
        for t in tokens:
            if t.get('confidence', 0) < 0.75:
                continue
            txt = str(t.get('text', '')).strip()
            if txt in {'1', '2', '3', '4', '5'} and _boxes_overlap(t['bbox'], box):
                return int(txt)
    return None


def _detect_grid_tiles(image, tokens: list[dict], bottom: int, unlockable_tokens: list[dict], awakening_tokens: list[tuple[list[int], int]]):
    """Detect 5-column Uma tiles via fixed star-slot geometry, resilient to 3-5★ gold frames."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, np.array([15, 110, 170]), np.array([36, 255, 255]))
    origin = 37.0
    col_pitch = 134.25
    max_y = min(int(bottom), 955) - 22
    if max_y <= 200:
        return []

    candidates = []
    for y in range(200, max_y):
        valid_cols = 0
        slot0_sum = 0.0
        col_counts = []
        for c in range(5):
            x0 = round(origin + c * col_pitch)
            if x0 + 100 > image.shape[1]:
                col_counts.append(0)
                continue
            below_mean = float(gold[y + 24:min(image.shape[0], y + 32), x0:x0 + 100].mean() / 255.0)
            if below_mean > 0.22:
                col_counts.append(0)
                continue
            scores = []
            for s in range(5):
                sx = x0 + round(s * 19.5)
                patch = gold[y + 3:y + 21, sx + 2:sx + 18]
                scores.append(float(patch.mean() / 255.0) if patch.size else 0.0)
            cnt = sum(1 for sc in scores if sc >= 0.35)
            if cnt > 0 and all(sc >= 0.35 for sc in scores[:cnt]):
                valid_cols += 1
                slot0_sum += scores[0]
                col_counts.append(cnt)
            else:
                col_counts.append(0)
        if valid_cols >= 1:
            candidates.append(((valid_cols, slot0_sum), y, col_counts))

    if not candidates:
        return []

    # Non-maximum suppression with >= 130px vertical spacing (real row pitch is ~161.5px).
    candidates.sort(key=lambda item: item[0], reverse=True)
    chosen_rows = []
    for score, y, col_counts in candidates:
        if all(abs(y - prev_y) >= 130 for prev_y, _ in chosen_rows):
            chosen_rows.append((y, col_counts))
    chosen_rows.sort(key=lambda item: item[0])

    strips = []
    for y_star, col_counts in chosen_rows:
        for c, stars in enumerate(col_counts):
            if stars <= 0:
                continue
            x0 = round(origin + c * col_pitch)
            if y_star - 103 < 0 or x0 + 94 > image.shape[1]:
                continue
            portrait_box = [x0 - 15, y_star - 140, x0 + 115, y_star + 10]
            unlockable = any(_boxes_overlap(t['bbox'], portrait_box) for t in unlockable_tokens)
            awakening_boxes = [
                [x0 - 10, y_star - 32, x0 + 125, y_star + 4],
                [x0 - 15, y_star + 10, x0 + 125, y_star + 70],
            ]
            awakening_level = _extract_awakening_level(tokens, awakening_tokens, awakening_boxes)
            key = _portrait_key(image[y_star - 103:y_star - 24, x0 + 8:x0 + 94])
            strips.append((x0, y_star, stars, key, awakening_level, unlockable))
    return strips


def parse_uma_list_tiles(image, tokens: list[dict], *, portrait_matcher=None) -> dict:
    """Parse all owned Uma tiles on uma_list (including 1★/2★), skipping 可解锁! and below 未解锁优俊少女."""
    good = [t for t in tokens if t.get('confidence', 0) >= 0.9]
    unlockable_tokens = [
        t for t in tokens
        if t.get('confidence', 0) >= 0.7 and '可解锁' in str(t.get('text', '')).replace(' ', '')
    ]
    awakening_tokens = []
    for t in tokens:
        if t.get('confidence', 0) < 0.75:
            continue
        m = _AWAKENING_RE.search(str(t.get('text', '')).replace(' ', ''))
        if m:
            awakening_tokens.append((t['bbox'], int(m.group(1))))

    boundary = None
    for t in good:
        if t['text'].replace(' ', '') == '未解锁优俊少女':
            a, b, c, d = t['bbox']
            if 15 <= a < c <= 300 and 85 <= b < d <= 990:
                boundary = t
                break

    bottom = 970
    locked_boundary_visible = False
    if boundary is not None:
        _, y0, _, y1 = boundary['bbox']
        hsv = cv2.cvtColor(image[y0:y1, 300:660], cv2.COLOR_BGR2HSV)
        if hsv.size and ((hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 65) & (hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 150)).mean() > 0.9:
            locked_boundary_visible = True
            bottom = y0

    strips = _detect_grid_tiles(image, tokens, bottom, unlockable_tokens, awakening_tokens)
    if not strips:
        star_strips = _stars(image)
        offsets = [x - round((x - 40) / 134.25) * 134.25 for x, y, _, h, _ in star_strips if 205 <= y and y + h < bottom and 30 <= x <= 630]
        origin = float(np.median(offsets)) if len(offsets) >= 3 else 40.0

        for x, y, w, h, stars in star_strips:
            column = round((x - origin) / 134.25)
            if not (34 <= origin <= 46 and 0 <= column < 5 and abs(x - (origin + column * 134.25)) < 4 and 205 <= y and y + h < bottom and 20 <= h <= 26):
                continue
            if y - 103 < 0 or x + 94 > image.shape[1]:
                continue
            portrait_box = [x - 15, y - 140, x + 115, y + 10]
            unlockable = any(_boxes_overlap(t['bbox'], portrait_box) for t in unlockable_tokens)
            awakening_boxes = [
                [x - 10, y - 32, x + 125, y + 4],
                [x - 15, y + 10, x + 125, y + 70],
            ]
            awakening_level = _extract_awakening_level(tokens, awakening_tokens, awakening_boxes)
            key = _portrait_key(image[y - 103:y - 24, x + 8:x + 94])
            strips.append((x, y, stars, key, awakening_level, unlockable))

        strips.sort(key=lambda s: (round(s[1] / 5), s[0]))
        rows = {}
        for x, y, _, _, _, _ in strips:
            rows.setdefault(round(y / 5), []).append(round((x - origin) / 134.25))
        row_columns = list(rows.values())
        if any(cols != list(range(5)) for cols in row_columns[:-1]) or (row_columns and row_columns[-1] != list(range(len(row_columns[-1])))):
            return {
                'locked_boundary_visible': locked_boundary_visible,
                'list_signature': None,
                'characters': [],
                'actions': {},
            }

    list_signature = [[x, y, stars, key] for x, y, stars, key, _, _ in strips] or None
    if list_signature is None:
        return {
            'locked_boundary_visible': locked_boundary_visible,
            'list_signature': None,
            'characters': [],
            'actions': {},
        }

    characters = []
    actions = {}
    for x, y, stars, key, awakening_level, unlockable in strips:
        if unlockable:
            continue
        name = f'uma_{len(characters)}'
        tile_entry = {
            'action_id': name,
            'portrait_key': key,
            'stars': stars,
            'awakening_level': awakening_level,
            'tile_box': [int(x), int(y)],
        }
        if portrait_matcher is not None:
            tile_crop = image[max(0, y - 105):max(1, y - 10), max(0, x + 5):min(image.shape[1], x + 100)]
            tile_entry['visual_match'] = portrait_matcher.match(tile_crop)
        characters.append(tile_entry)
        actions[name] = {'point': [x + 52, y - 60]}

    return {
        'locked_boundary_visible': locked_boundary_visible,
        'list_signature': list_signature,
        'characters': characters,
        'actions': actions,
    }


def _looks_like_uma_list(tokens: list[dict]) -> dict | None:
    """Recover uma_list page identity when top-left title OCR flickers into other_event/unknown."""
    back = None
    has_filter = False
    has_sort_stars = False
    has_sort_dir = False
    for t in tokens:
        if t.get('confidence', 0) < 0.8:
            continue
        txt = str(t.get('text', '')).replace(' ', '')
        x0, y0, x1, y1 = t['bbox']
        if txt == '返回' and 0 <= x0 < x1 <= 160 and 1010 <= y0 < y1 <= 1140:
            back = t
        elif txt.startswith('筛选') and 210 <= x0 < x1 <= 420 and 930 <= y0 < y1 <= 1040:
            has_filter = True
        elif '★数' in txt and 380 <= x0 < x1 <= 540 and 930 <= y0 < y1 <= 1040:
            has_sort_stars = True
        elif (txt.startswith('降序') or txt.startswith('升序')) and 570 <= x0 < x1 <= 710 and 930 <= y0 < y1 <= 1040:
            has_sort_dir = True
    if back is not None and (has_filter or (has_sort_stars and has_sort_dir)):
        return {'has_filter': has_filter, 'has_sort_stars': has_sort_stars, 'has_sort_dir': has_sort_dir}
    return None


def observe_uma(raw: bytes, tokens: list[dict], *, portrait_matcher=None) -> dict:
    """Observe game screen for owned Uma scanning (includes 1★/2★, awakening level, and visual matching)."""
    result = observe_inventory(raw, tokens)
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if result.get('page') in {'other_event', 'unknown'} and image is not None and image.shape[:2] == (1280, 720):
        recovered = _looks_like_uma_list(tokens)
        if recovered is not None:
            result['page'] = 'uma_list'
            result['filter_off'] = recovered['has_filter']
            result['sort_stars'] = recovered['has_sort_stars']
            result['sort_descending'] = recovered['has_sort_dir']
    if result.get('page') == 'uma_list':
        if image is not None and image.shape[:2] == (1280, 720):
            parsed = parse_uma_list_tiles(image, tokens, portrait_matcher=portrait_matcher)
            result['locked_boundary_visible'] = parsed['locked_boundary_visible']
            result['list_signature'] = parsed['list_signature']
            result['characters'] = parsed['characters']
            for k in [k for k in result.get('actions', {}) if _UMA_SLOT_RE.fullmatch(str(k))]:
                result['actions'].pop(k, None)
            result['actions'].update(parsed['actions'])
            if parsed['list_signature'] is not None:
                result['actions']['scroll_uma_top'] = {'swipe': [360, 300, 360, 860, 500]}
                result['actions']['scroll_uma'] = {'swipe': [360, 820, 360, 420, 1100]}
    elif result.get('page') == 'uma_detail' and result.get('character') is None:
        titles = [
            t for t in tokens
            if t.get('confidence', 0) >= 0.80
            and 240 <= t['bbox'][0] < t['bbox'][2] <= 620
            and 115 <= t['bbox'][1] < t['bbox'][3] <= 195
            and re.fullmatch(r'[\[【][^\]】]{2,30}[\]】]', str(t.get('text', '')).strip())
        ]
        names = [
            t for t in tokens
            if t.get('confidence', 0) >= 0.85
            and 240 <= t['bbox'][0] < t['bbox'][2] <= 620
            and 165 <= t['bbox'][1] < t['bbox'][3] <= 225
            and re.fullmatch(r'[\u4e00-\u9fff·・]{2,20}', str(t.get('text', '')).strip())
        ]
        if len(names) == 1:
            name = str(names[0]['text']).strip()
            title = str(titles[0]['text']).strip()[1:-1] if len(titles) == 1 else None
            result['character'] = {
                'title': title,
                'name': name,
                'full_name': f'[{title}] {name}' if title else None,
                'stars': None,
                'version_verified': title is not None,
                'name_verified': True,
            }
    return result


class UmaDevice:
    """Read-only ADB device wrapper reusing SupportDevice connection and retry logic."""

    def __init__(self, endpoint: str, adb_path: str, output_dir: Path, *, portrait_matcher=None):
        from core.support_library.live import SupportDevice
        from core.uma_library.portrait_matcher import UmaPortraitMatcher

        self._support = SupportDevice(endpoint, adb_path, output_dir)
        self.endpoint = self._support.endpoint
        self.adb = self._support.adb
        self.output_dir = self._support.output_dir
        self.ocr = self._support.ocr
        self.portrait_matcher = portrait_matcher if portrait_matcher is not None else UmaPortraitMatcher()

    def remember_portrait(self, uma_id: str, screenshot_path: str | None, tile_box: list[int] | None) -> bool:
        if not uma_id or not screenshot_path or not tile_box or len(tile_box) != 2:
            return False
        image = cv2.imread(screenshot_path)
        if image is None or image.shape[:2] != (1280, 720):
            return False
        x0, y_star = int(tile_box[0]), int(tile_box[1])
        crop = image[max(0, y_star - 105):max(1, y_star - 10), max(0, x0 + 5):min(image.shape[1], x0 + 100)]
        return self.portrait_matcher.remember(uma_id, crop)

    def _read_tile_awakening(self, image: np.ndarray, x0: int, y_star: int) -> int | None:
        crop = image[max(0, y_star - 21):min(image.shape[0], y_star), max(0, x0 + 18):min(image.shape[1], x0 + 112)]
        if crop.size == 0:
            return None
        upscaled = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        try:
            rows, _ = self.ocr(upscaled, use_det=False, use_cls=False)
        except TypeError:
            rows, _ = self.ocr(upscaled)
        except Exception:
            return None
        texts = []
        for row in (rows or []):
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            text, conf = (row[1], row[2]) if len(row) >= 3 else (row[0], row[1])
            if float(conf) >= 0.7:
                texts.append(str(text or '').replace(' ', ''))
        joined = ''.join(texts)
        m = re.search(r'觉醒(?:等级|Lv\.?)?[^\d]{0,3}([1-5])', joined, re.IGNORECASE)
        if m:
            val = int(m.group(1))
            return val if 1 <= val <= 5 else None
        if '觉醒' in joined:
            digits = [int(ch) for ch in re.findall(r'[1-5]', joined)]
            if digits:
                return digits[-1]
        return None

    def command(self, *args):
        return self._support.command(*args)

    def connect(self):
        return self._support.connect()

    def close(self):
        return self._support.close()

    def capture(self, *, read_awakening: bool = True) -> dict:
        raw = self.command('-s', self.endpoint, 'exec-out', 'screencap', '-p')
        captured_monotonic = time.monotonic()
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError('screenshot_invalid')
        tokens = read_tokens(image, self.ocr)
        observed = observe_uma(raw, tokens, portrait_matcher=self.portrait_matcher)
        if observed.get('page') == 'auth_blocked':
            raise RuntimeError('login_required')
        if read_awakening and observed.get('page') == 'uma_list':
            for tile in observed.get('characters') or []:
                if tile.get('awakening_level') is None and isinstance(tile.get('tile_box'), list) and len(tile['tile_box']) == 2:
                    tile['awakening_level'] = self._read_tile_awakening(image, tile['tile_box'][0], tile['tile_box'][1])
        stem = str(time.time_ns())
        path = self.output_dir / (stem + '.png')
        path.write_bytes(raw)
        observed.update(
            screenshot_path=str(path),
            captured_monotonic=captured_monotonic,
            observed_monotonic=time.monotonic(),
            endpoint=self.endpoint,
        )
        (self.output_dir / (stem + '.json')).write_text(
            json.dumps(observed, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
        return observed

    def step(self, action_id: str, stop_event=None) -> dict:
        if not is_read_only_action(action_id):
            raise RuntimeError('forbidden_mutating_action')
        observed = self.capture(read_awakening=False)
        candidate = observed.get('actions', {}).get(action_id)
        if candidate is None:
            return {'ok': False, 'reason': 'action_not_allowed', 'observation': observed, 'tap_count': 0}
        if stop_event is not None and stop_event.is_set():
            return {'ok': False, 'reason': 'operator_stop', 'tap_count': 0}
        fresh_ts = observed.get('observed_monotonic', observed['captured_monotonic'])
        if time.monotonic() - fresh_ts > 5.0:
            return {'ok': False, 'reason': 'stale_frame', 'tap_count': 0}

        if 'swipe' in candidate:
            x1, y1, x2, y2, duration = candidate['swipe']
            self.command('-s', self.endpoint, 'shell', 'input', 'swipe', str(x1), str(y1), str(x2), str(y2), str(duration))
            time.sleep(0.9)
        else:
            x, y = candidate['point']
            self.command('-s', self.endpoint, 'shell', 'input', 'tap', str(x), str(y))
            time.sleep(0.8)
        after = self.capture()
        result = {
            'ok': after.get('page') != 'disconnected',
            'reason': 'device_disconnected' if after.get('page') == 'disconnected' else 'step_observed',
            'action_id': action_id,
            'source_frame_sha256': observed.get('frame_sha256'),
            'tap_count': 1,
            'observation': after,
        }
        (self.output_dir / (str(time.time_ns()) + '-receipt.json')).write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
        return result


class UmaLibraryScanner:
    """Read-only scanner for owned Umas in 养成优俊少女一览·解锁."""

    def __init__(
        self,
        device,
        *,
        limit=None,
        stop=None,
        emit=None,
        roster_records=None,
        jp_umas=None,
        max_scrolls: int = 80,
    ):
        self.device = device
        self.limit = limit
        self.stop = stop
        self.emit = emit
        self.max_scrolls = max_scrolls
        if roster_records is None or jp_umas is None:
            loaded_roster, loaded_jp = load_uma_catalog()
            self.roster_records = loaded_roster if roster_records is None else roster_records
            self.jp_umas = loaded_jp if jp_umas is None else jp_umas
        else:
            self.roster_records = roster_records
            self.jp_umas = jp_umas
        self.entities_by_id = load_entities_costume_index()

    def _navigate_to_list(self, stop_event, max_nav_steps=14, max_unsupported_retries=3):
        unsupported_retries = 0
        obs = None
        for _ in range(max_nav_steps):
            if _is_stopped(self.stop):
                return None, 'operator_stop'
            if obs is None:
                obs = self.device.capture()
            page = obs.get('page')
            if page == 'disconnected':
                return obs, 'device_disconnected'
            if page == 'uma_list':
                return obs, None
            if page in _POPUP_ACTIONS:
                action_id = _POPUP_ACTIONS[page]
                if action_id in (obs.get('actions') or {}):
                    step_res = _safe_step(self.device, action_id, stop_event)
                    if not step_res.get('ok'):
                        return step_res.get('observation') or obs, step_res.get('reason') or f'{action_id}_failed'
                    obs = step_res.get('observation')
                    continue
            if page in _NAV_ACTIONS:
                action_id = _NAV_ACTIONS[page]
                step_res = _safe_step(self.device, action_id, stop_event)
                if not step_res.get('ok'):
                    return step_res.get('observation') or obs, step_res.get('reason') or 'navigation_failed'
                obs = step_res.get('observation')
                continue
            unsupported_retries += 1
            if unsupported_retries >= max_unsupported_retries:
                return obs, 'uma_list_required'
            obs = None
        return None, 'uma_list_required'

    def scan(self) -> dict:
        stop_event = _stop_event_for_device(self.stop)
        obs, nav_error = self._navigate_to_list(stop_event)
        if nav_error == 'operator_stop':
            return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'umas': [], 'scanned': 0}
        if nav_error is not None:
            return {'ok': False, 'complete': False, 'reason': nav_error, 'umas': [], 'scanned': 0}

        umas: list[dict] = []
        matched_count = 0
        unmatched_count = 0
        seen_portrait_keys: set[str] = set()
        seen_uma_ids: set[str] = set()
        scrolls = 0
        unchanged_scrolls = 0

        while not _is_stopped(self.stop):
            page = obs.get('page')
            if page in _POPUP_ACTIONS:
                action_id = _POPUP_ACTIONS[page]
                step_res = _safe_step(self.device, action_id, stop_event)
                if not step_res.get('ok'):
                    return {'ok': False, 'complete': False, 'reason': step_res.get('reason') or f'{action_id}_failed', 'umas': umas, 'scanned': len(umas)}
                obs = step_res.get('observation') or self.device.capture()
                page = obs.get('page')
            if page not in {'uma_list', 'disconnected'} and page not in _POPUP_ACTIONS:
                for _ in range(2):
                    if _is_stopped(self.stop):
                        break
                    time.sleep(0.4)
                    obs = self.device.capture()
                    page = obs.get('page')
                    if page in {'uma_list', 'disconnected'} or page in _POPUP_ACTIONS:
                        break
            if page == 'disconnected':
                return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'umas': umas, 'scanned': len(umas)}
            if page != 'uma_list':
                return {'ok': False, 'complete': False, 'reason': 'uma_list_lost', 'umas': umas, 'scanned': len(umas)}

            page_signature = obs.get('list_signature')
            locked_boundary_visible = bool(obs.get('locked_boundary_visible'))
            tiles = list(obs.get('characters') or [])
            list_screenshot = obs.get('screenshot_path')

            for tile in tiles:
                if _is_stopped(self.stop):
                    return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'umas': umas, 'scanned': len(umas)}
                if self.limit is not None and len(umas) >= self.limit:
                    return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'umas': umas, 'scanned': len(umas)}

                portrait_key = tile.get('portrait_key')
                action_id = tile.get('action_id')
                if not action_id or (portrait_key and portrait_key in seen_portrait_keys):
                    continue
                if portrait_key:
                    seen_portrait_keys.add(portrait_key)

                # Fast Swipe-Only Path: skip detail tap when prebuilt/cached portrait index matches cleanly.
                visual = tile.get('visual_match') if isinstance(tile.get('visual_match'), dict) else None
                if visual and visual.get('status') == 'matched' and visual.get('uma_id'):
                    uma_id = str(visual['uma_id'])
                    if uma_id in seen_uma_ids:
                        continue
                    seen_uma_ids.add(uma_id)
                    resolved = resolve_catalog_by_uma_id(uma_id, self.roster_records, self.jp_umas, self.entities_by_id)
                    record = {
                        'uma_id': uma_id,
                        'character_id': resolved.get('character_id'),
                        'costume_id': resolved.get('costume_id'),
                        'match_status': 'matched',
                        'match_source': 'portrait_index',
                        'source': 'scan',
                        'portrait_key': portrait_key,
                        'name': resolved.get('name') or '',
                        'title': resolved.get('title') or '',
                        'full_name': resolved.get('full_name') or '',
                        'stars': tile.get('stars'),
                        'awakening': tile.get('awakening_level'),
                        'awakening_level': tile.get('awakening_level'),
                        'candidates': [uma_id],
                    }
                    umas.append(record)
                    matched_count += 1
                    if self.emit is not None:
                        self.emit({
                            'scanned': len(umas),
                            'matched': matched_count,
                            'unmatched': unmatched_count,
                            'uma': record,
                            'scrolls': scrolls,
                            'complete': False,
                        })
                    if self.limit is not None and len(umas) >= self.limit:
                        return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'umas': umas, 'scanned': len(umas)}
                    continue

                step_res = _safe_step(self.device, action_id, stop_event)
                if not step_res.get('ok'):
                    if step_res.get('reason') == 'device_disconnected':
                        return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'umas': umas, 'scanned': len(umas)}
                    continue

                after = step_res.get('observation') or {}
                if after.get('page') != 'uma_detail':
                    if after.get('page') == 'uma_list':
                        obs = after
                    continue

                detail_char = after.get('character') or {}
                close_res = _safe_step(self.device, 'close_detail', stop_event)
                if not close_res.get('ok'):
                    if close_res.get('reason') == 'device_disconnected':
                        return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'umas': umas, 'scanned': len(umas)}
                else:
                    closed_obs = close_res.get('observation') or {}
                    if closed_obs.get('page') == 'uma_list':
                        obs = closed_obs

                match_res = match_uma_catalog(detail_char, self.roster_records, self.jp_umas, self.entities_by_id)
                uma_id = match_res.get('uma_id')
                if uma_id and hasattr(self.device, 'remember_portrait'):
                    try:
                        self.device.remember_portrait(uma_id, list_screenshot, tile.get('tile_box'))
                    except Exception:
                        pass
                if uma_id and uma_id in seen_uma_ids:
                    continue
                if uma_id:
                    seen_uma_ids.add(uma_id)

                record = {
                    'uma_id': uma_id,
                    'character_id': match_res.get('character_id'),
                    'costume_id': match_res.get('costume_id'),
                    'match_status': match_res.get('status'),
                    'match_source': 'detail_ocr',
                    'source': 'scan',
                    'portrait_key': portrait_key,
                    'name': detail_char.get('name') or match_res.get('name') or '',
                    'title': detail_char.get('title') or match_res.get('outfit') or '',
                    'full_name': detail_char.get('full_name') or '',
                    'stars': detail_char.get('stars') or tile.get('stars'),
                    'awakening': tile.get('awakening_level'),
                    'awakening_level': tile.get('awakening_level'),
                    'candidates': list(match_res.get('candidates') or []),
                }
                umas.append(record)
                if uma_id:
                    matched_count += 1
                else:
                    unmatched_count += 1
                if self.emit is not None:
                    self.emit({
                        'scanned': len(umas),
                        'matched': matched_count,
                        'unmatched': unmatched_count,
                        'uma': record,
                        'scrolls': scrolls,
                        'complete': False,
                    })

                if self.limit is not None and len(umas) >= self.limit:
                    return {'ok': True, 'complete': False, 'reason': 'scan_limit', 'umas': umas, 'scanned': len(umas)}

            if locked_boundary_visible:
                return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'umas': umas, 'scanned': len(umas)}

            if scrolls >= self.max_scrolls:
                return {'ok': True, 'complete': True, 'reason': 'max_scrolls', 'umas': umas, 'scanned': len(umas)}

            if 'scroll_uma' not in (obs.get('actions') or {}):
                return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'umas': umas, 'scanned': len(umas)}

            scroll_res = _safe_step(self.device, 'scroll_uma', stop_event)
            scrolls += 1
            if not scroll_res.get('ok'):
                reason = scroll_res.get('reason')
                if reason == 'device_disconnected':
                    return {'ok': False, 'complete': False, 'reason': 'device_disconnected', 'umas': umas, 'scanned': len(umas)}
                return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'umas': umas, 'scanned': len(umas)}

            obs = scroll_res.get('observation') or {}
            next_signature = obs.get('list_signature')
            if next_signature is not None and next_signature == page_signature:
                unchanged_scrolls += 1
            else:
                unchanged_scrolls = 0
            if unchanged_scrolls >= 2:
                return {'ok': True, 'complete': True, 'reason': 'scan_complete', 'umas': umas, 'scanned': len(umas)}

        return {'ok': True, 'complete': False, 'reason': 'operator_stop', 'umas': umas, 'scanned': len(umas)}


def scan_uma_box(
    device,
    *,
    limit=None,
    stop=None,
    emit=None,
    roster_records=None,
    jp_umas=None,
    max_scrolls: int = 80,
) -> dict:
    """Scan owned Umas read-only from 养成优俊少女一览·解锁."""
    return UmaLibraryScanner(
        device,
        limit=limit,
        stop=stop,
        emit=emit,
        roster_records=roster_records,
        jp_umas=jp_umas,
        max_scrolls=max_scrolls,
    ).scan()
