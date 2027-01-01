"""Shared trainee identity, title recognition and list navigation."""
from pathlib import Path
from functools import lru_cache
from difflib import SequenceMatcher
import cv2
import numpy as np
REQUIRED_TRAINEE = '樱花进王'
ASSET_DIR = Path(__file__).with_name('assets')
OUTFIT_OCR_THRESHOLD = .90
PORTRAIT_FAST_THRESHOLD = .58
PORTRAIT_FAST_MARGIN = .15
PORTRAIT_FAST_TOP_K = 2

def _read_image(path, flags=cv2.IMREAD_COLOR):
    """Decode bundled artwork without Windows narrow-path imread failures."""
    try:
        raw = Path(path).read_bytes()
        return cv2.imdecode(np.frombuffer(raw, np.uint8), flags) if raw else None
    except (OSError, cv2.error):
        return None


def _normalize_portrait_card(raw):
    """Map the visible card to a 240 px square before taking the face crop."""
    bgr = raw[:, :, :3] if raw.ndim == 3 else cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
    h, w = bgr.shape[:2]
    card = bgr[max(0, h - w):]
    if raw.ndim == 3 and raw.shape[2] == 4:
        alpha = raw[:, :, 3]
        if int(alpha[:6, :6].max()) < 32 and int(alpha[-4:, -4:].max()) < 32:
            # On transparent portraits, the ears rise above the square border.
            mx = round(w * 10 / 256)
            inner = bgr[round(h * 36 / 280):round(h * 272 / 280), mx:w - mx]
            if inner.size:
                card = inner
    interpolation = cv2.INTER_AREA if card.shape[1] > 240 else cv2.INTER_CUBIC
    return cv2.resize(card, (240, 240), interpolation=interpolation)


def fast_portrait_keys(actions, candidates, inspected_keys=(), inspected_points=()):
    """Prioritize likely portraits on this page. Only the selected title can confirm identity."""
    def score(key):
        return actions[key].get('portrait_score', 0.)

    best = max(map(score, candidates), default=0.)
    if best < PORTRAIT_FAST_THRESHOLD:
        return []
    floor = max(PORTRAIT_FAST_THRESHOLD, best - PORTRAIT_FAST_MARGIN)
    ordered = sorted((k for k in candidates if score(k) >= floor), key=score, reverse=True)
    hints = []
    for rank, key in enumerate(ordered):
        if rank >= PORTRAIT_FAST_TOP_K and score(key) < .80:
            break
        if key in inspected_keys:
            continue
        point = actions[key].get('point')
        if point and any(abs(point[0] - x) < 35 and abs(point[1] - y) < 45 for x, y in inspected_points):
            continue
        hints.append(key)
    return hints


@lru_cache(maxsize=160)
def portrait_templates(key):
    """Face-only hints; exact outfit identity is still checked after selection."""
    root = Path(__file__).resolve().parents[2]
    # Standalone Pacer can ship its own art. In a combined distribution
    # the same roster portraits live in the application resource directory.
    relative = Path('resource') / 'portraits' / f'{key}.png'
    if root.parts[-3:] == ('bridges', 'skills', 'backend'):
        packaged = root / 'integrations' / 'mfa' / relative
        portrait_path = packaged
        if not portrait_path.is_file():
            portrait_path = next((base / relative for base in root.parents if (base / relative).is_file()), packaged)
    else:
        portrait_path = root.parent / relative
    portrait = _read_image(portrait_path, cv2.IMREAD_UNCHANGED)
    templates = []
    if portrait is not None:
        card = _normalize_portrait_card(portrait)
        face = card[26:146, 38:202]
        templates.extend(cv2.resize(face, None, fx=s, fy=s)
                         for s in (.42, .45, .48, .51, .54, .58))
    for appearance in ('school', 'race'):
        path = ASSET_DIR / f'{key}_{appearance}_face.png'
        if path.exists():
            face = _read_image(path)
            if face is not None:
                templates.extend((cv2.resize(face, None, fx=s, fy=s) for s in (0.9, 1.0, 1.1)))
    return templates

def portrait_scores(image, key, points):
    """Search only visible card interiors, excluding stars and bottom controls."""
    templates = portrait_templates(key)
    scores = []
    for x, y in points:
        region = image[max(640, y - 75):min(970, y + 45), max(10, x - 65):min(710, x + 65)]
        best = 0.0
        for template in templates:
            if region.shape[0] >= template.shape[0] and region.shape[1] >= template.shape[1]:
                score = cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1]
                best = max(best, score)
        scores.append(round(best, 4))
    return scores

def read_outfit_text(image, read_line):
    """Read only the text between the white brackets on the selected trainee's banner."""
    # At 720x1280 the title sits above the name. A bracket is narrower and
    # taller than a normal glyph. Its position varies with the title length.
    x0, y0, x1, y1 = 35, 390, 315, 416
    strip = image[y0:y1, x0:x1]
    ink = cv2.inRange(strip, (175, 175, 175), (255, 255, 255))
    stats = cv2.connectedComponentsWithStats(ink)[2][1:]
    tall = sorted((int(x), int(w)) for x, _, w, h, _ in stats if h >= 14)
    if len(tall) < 2:
        return None
    (left, lw), (right, rw) = tall[0], tall[-1]
    if not (3 <= lw <= 8 and 3 <= rw <= 8):
        return None
    start, end = left + lw + 1, right - 1
    if end - start < 12:
        return None
    crop = cv2.resize(strip[:, start:end], None, fx=3, fy=3)
    text, confidence = read_line(crop)
    if str(text).strip() and float(confidence) >= OUTFIT_OCR_THRESHOLD:
        return dict(text=text, confidence=float(confidence), bbox=[x0 + start, y0, x0 + end, y1],
                    source='selected_outfit_text')
    return None


def with_outfit_title(image, tokens, read_line, *, read_strip=None):
    """Supplement a missing/uncertain title once, before deciding which card to inspect.

    Both OCR engines can read a single line. The Pacer reader also has a
    detection pass for the wider strip, which it uses for difficult layouts.
    """
    if image.shape[:2] != (1280, 720):
        return tokens
    for token in tokens:
        x, y, _, bottom = token['bbox']
        if (token.get('confidence', 1.) >= OUTFIT_OCR_THRESHOLD and 0 <= x < 400 and 375 <= y < 416
                and (bottom <= 420 or token['text'].startswith(('[', '［', '【')))):
            return tokens

    title = read_outfit_text(image, read_line)
    if title:
        return [title, *tokens]
    if read_strip is not None:
        strip = image[382:422, 30:380]
        if float(strip.std()) < 5.0:
            return tokens
        extra = []
        for row in read_strip(cv2.resize(strip, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)):
            x0, y0, x1, y1 = row['bbox']
            extra.append({**row, 'bbox': [30 + x0 / 2, 382 + y0 / 2, 30 + x1 / 2, 382 + y1 / 2]})
        return [*extra, *tokens] if extra else tokens

    # Continuous training previously read the whole title band without detection.
    text, confidence = read_line(cv2.resize(image[387:417, 35:325], None, fx=3, fy=3))
    if str(text).strip() and float(confidence) >= OUTFIT_OCR_THRESHOLD:
        return [dict(text=text, confidence=float(confidence), bbox=[35, 387, 325, 417],
                     source='selected_outfit_title'), *tokens]
    return tokens


def list_signature(image):
    """Compare the card grid only, excluding the animated header and controls."""
    gray = cv2.cvtColor(image[640:970], cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (24, 12)).flatten().tolist()


def same_trainee_list(before, after):
    return bool(before and after and len(before) == len(after)
                and sum(abs(a - b) for a, b in zip(before, after)) / len(before) < 2)


def trainee_swipe(reverse=False):
    start, end = [360, 920], [360, 690]
    if reverse:
        start, end = end, start
    return dict(gesture='swipe', point=start, end=end)


def variant_observation(image, tokens, key):
    """Read selected name/outfit, and expose only visible card-shaped candidates."""
    import re
    from core.autonomous_training.plant_catalog import VARIANTS, trainee_identity
    identity = trainee_identity(key)
    key = identity['card_id']
    record = VARIANTS[key]
    normalize = lambda value: re.sub('[^\\w\\u4e00-\\u9fff]', '', value).replace('菈', '拉').replace('茉', '莫').replace('奴', '娜').lower()
    # Weaker reads still help detect a stable frame. Both exact and fuzzy
    # identity checks require the same OCR confidence as a title reread.
    parts = [(normalize(t['text']), t['confidence']) for t in tokens
             if t.get('confidence', 0) >= 0.75 and 0 <= t['bbox'][0] < 400 and 375 <= t['bbox'][1] < 450]
    header = ''.join(text for text, _ in parts)
    trusted_header = ''.join(text for text, score in parts if score >= OUTFIT_OCR_THRESHOLD)
    names = [record['name'], *record.get('aliases', [])]
    outfit = normalize(record['outfit'])
    outfits = [outfit, *[normalize(value) for value in record.get('outfit_aliases', [])]]
    # A title can contain a name alias (105201). Mask every copy of the
    # title, keeping a separate name even when OCR merged both lines.
    observed_titles = [value for value in outfits if value and value in trusted_header]
    name_text = trusted_header
    for value in observed_titles:
        name_text = name_text.replace(value, ' ')
    name_matched = any(normalize(name) in name_text for name in names)
    matched = name_matched and bool(observed_titles)
    if name_matched and (not matched):
        path = ASSET_DIR / f'{key}_outfit_title.png'
        if path.exists():
            title = _read_image(path)
            if title is not None:
                score = cv2.minMaxLoc(cv2.matchTemplate(image[385:420, 30:330], title, cv2.TM_CCOEFF_NORMED))[1]
                matched = score >= 0.94
    if name_matched and (not matched):
        name = next((normalize(n) for n in sorted(names, key=len, reverse=True) if normalize(n) and trusted_header.endswith(normalize(n))), '')
        observed_outfit = trusted_header[:-len(name)] if name else ''
        if len(observed_outfit) >= 4 and len(outfit) >= 4:
            scores = sorted(((SequenceMatcher(None, observed_outfit, normalize(r['outfit'])).ratio(), k) for k, r in VARIANTS.items() if r['character_id'] == record['character_id']))
            best, selected = scores[-1]
            runner_up = scores[-2][0] if len(scores) > 1 else 0.0
            matched = selected == key and best >= 0.75 and (best - runner_up >= 0.2)
    edges = cv2.Canny(image[640:970], 70, 160)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    points = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (85 < w < 145 and 85 < h < 160):
            continue
        point = [x + w // 2, 640 + y + h // 2]
        if not any((abs(point[0] - p[0]) < 45 and abs(point[1] - p[1]) < 65 for p in points)):
            points.append(point)
    rows = []
    for point in sorted(points, key=lambda p: p[1]):
        if not rows or abs(point[1] - float(np.median(rows[-1]))) > 65:
            rows.append([point[1]])
        else:
            rows[-1].append(point[1])
    points = []
    for row in rows:
        y = int(np.median(row))
        for x in (88, 221, 355, 489, 622):
            crop = image[max(640, y - 48):min(970, y + 48), x - 45:x + 45]
            if crop.size and float(np.mean(np.min(crop, axis=2) < 180)) > 0.2:
                points.append([x, y])
    candidates = [dict(point=p, confidence=0.95, variant_key=key) for p in points]
    initial = initial_candidate(image, record['initial_key']) if record['initial_key'] else None
    has_template = bool(portrait_templates(key) or initial)
    if has_template:
        for candidate, score in zip(candidates, portrait_scores(image, key, points)):
            x, y = candidate['point']
            if initial and abs(x - initial['point'][0]) < 45 and abs(y - initial['point'][1]) < 65:
                score = max(score, initial['confidence'])
            candidate['portrait_score'] = score
    return dict(selected_variant=key if matched else None, selected_header=header, selected_name=record['name'] if matched else None, selected_card_id=key if matched else None, selected_character_id=record['character_id'] if matched else None, selected_costume_id=record['costume_id'] if matched else None, identity_basis='selected_name_and_outfit' if matched else None, portrait_template_available=has_template, candidates=candidates, signature=list_signature(image))

def initial_candidate(image, key):
    """Match either appearance of the five initial cards, never list ordinals."""
    from core.autonomous_training.plant_catalog import trainee_name
    if image.shape[:2] != (1280, 720):
        return None
    templates = []
    for name in (f'{key}_face.png', f'{key}_race_face.png'):
        path = ASSET_DIR / name
        if path.exists():
            template = _read_image(path)
            if template is not None:
                templates.append((template, (0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1)))
    if key == 'scarlet':
        reference = _read_image(ASSET_DIR / 'scarlet_reference.png')
        if reference is not None:
            templates.append((reference[20:100, 20:78], (*np.arange(0.8, 1.61, 0.025), 4 / 3)))
    region = image[640:1010, 10:710]
    candidates = []
    for template, scales in templates:
        for scale in scales:
            scaled = cv2.resize(template, None, fx=scale, fy=scale)
            scores = cv2.matchTemplate(region, scaled, cv2.TM_CCOEFF_NORMED)
            for y, x in zip(*np.where(scores >= 0.94)):
                candidates.append((float(scores[y, x]), int(x + scaled.shape[1] // 2 + 10), int(y + scaled.shape[0] // 2 + 640)))
    if not candidates:
        return None
    best = max(candidates)
    if any((abs(x - best[1]) > 35 or abs(y - best[2]) > 35 for _, x, y in candidates)):
        return None
    return dict(point=list(best[1:]), confidence=best[0], trainee_name=trainee_name(key))

def scarlet_candidate(image):
    return initial_candidate(image, 'scarlet')

def bakushin_candidate(image):
    return initial_candidate(image, 'bakushin')
