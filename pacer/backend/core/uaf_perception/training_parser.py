"""Read the currently raised training card and its preview, in display units."""

import cv2
import numpy as np

from .color_classifier import COLORS
from .home_parser import (
    _TOTALS_PATTERN,
    _consultation_alt_items,
    _consultation_retry_items,
    _finalize_consultation,
    _prepare_consultation_plan,
    _totals_retry_items,
    _totals_shifted_items,
    consultation,
    hsv,
    hud_totals,
    pink,
    vital_bar,
)
from .layout_profiles import TW_PC_1920X1080
from .ocr_backend import (
    ScreenReader,
    number,
    parse_gain_text,
    read_gain_number_dual_crop,
    read_line,
    read_lines_batch,
)
from .portrait_matcher import classify_badge
from .roi_spec import TRAINING_SLOTS


def _use_ink_prefilter(ocr) -> bool:
    return ocr is None or bool(getattr(ocr, "allow_prefilter", False))


def _has_gain_ink(crop, layer: str) -> bool:
    h, s, v = hsv(crop)
    warm = (((h <= 32) | (h >= 168)) & (s > 80) & (v > 140)).mean()
    white = ((s < 90) & (v > 195)).mean()
    return (warm >= 0.15 and white >= 0.08) if layer == "base" else (warm >= 0.22 and white >= 0.10)


def _has_delta_ink(crop) -> bool:
    h, s, v = hsv(crop)
    warm = (((h <= 32) | (h >= 168)) & (s > 80) & (v > 140)).mean()
    white = ((s < 90) & (v > 195)).mean()
    return warm >= 0.10 and white >= 0.12


def _has_failure_ink(crop) -> bool:
    _, s, v = hsv(crop)
    sat_ink = ((s > 80) & (v > 120)).mean()
    white = ((s < 90) & (v > 195)).mean()
    return sat_ink >= 0.35 and white >= 0.06


def course_color(crop):
    h, s, v = hsv(crop)
    ink = (s > 105) & (v > 125)
    counts = [np.count_nonzero(ink & band) for band in
              ((h >= 86) & (h <= 133), (h <= 9) | (h >= 168), (h >= 10) & (h <= 39))]
    first, second = sorted(counts, reverse=True)[:2]
    if first < .13*h.size or first-second < .07*h.size:
        return None
    return COLORS[np.argmax(counts)]


def _features(crop):
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    enlarged = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    points, descriptors = cv2.SIFT_create(contrastThreshold=.025).detectAndCompute(enlarged, None)
    return np.float32([p.pt for p in points]), descriptors


def build_discipline_templates(frame, profile=TW_PC_1920X1080):
    """Extract fifteen named icon descriptors from a native UAF detail frame."""
    groups = profile.screen(frame, "uaf_info")["icons"]
    return {f"{color}_{name}": _features(profile.crop(frame, box))
            for color, boxes in zip(COLORS, groups)
            for name, box in zip(TRAINING_SLOTS, boxes)}


def _icon_score(template, target):
    src_points, src = template
    dst_points, dst = target
    if src is None or dst is None or len(dst) < 2:
        return 0
    matches = cv2.BFMatcher().knnMatch(src, dst, k=2)
    good = [m for m, n in matches if m.distance < .85*n.distance and m.distance < 280]
    if len(good) < 4:
        return 0
    before = src_points[[m.queryIdx for m in good]]
    after = dst_points[[m.trainIdx for m in good]]
    affine, mask = cv2.estimateAffinePartial2D(before, after, ransacReprojThreshold=7)
    if affine is None or not .7 < np.linalg.norm(affine[0, :2]) < 2.5:
        return 0
    # Coincident keypoints at different orientations count as a single location.
    return len(np.unique(before[mask.ravel() != 0].astype(int)//8, axis=0))


def _match_icon(reader, templates):
    crop = reader.crop(reader.boxes["banner_icon"])
    # Animated sprites can turn or face the other direction on a banner.
    targets = [_features(crop), _features(cv2.flip(crop, 1))]
    scores = {name: max(_icon_score(template, dst) for dst in targets)
              for name, template in templates.items()}
    ranked = sorted(scores, key=scores.get, reverse=True)
    reader.diagnostics["icon_scores"] = scores
    if ranked and scores[ranked[0]] >= 5:
        if len(ranked) == 1 or scores[ranked[0]] >= scores[ranked[1]] + 2:
            return ranked[0]
    return None


def _active_tab(reader):
    # A pool/sky can be bluer than the bubble. Require a unique percentage.
    boxes = reader.boxes["failure"]
    prefilter = _use_ink_prefilter(reader.ocr)
    cand = [i for i, box in enumerate(boxes) if _has_failure_ink(reader.crop(box))] if prefilter else list(range(len(boxes)))
    matches = []
    for i, text in zip(cand, reader.lines_batch([(f"failure_bubble[{i}]", boxes[i]) for i in cand])):
        value = number(text, r"(?:失[敗败]率)?([0-9]{1,3})%", 0, 100)
        if value is not None:
            matches.append((i, value))
    if len(matches) != 1 and len(cand) < len(boxes):
        cand_set = set(cand)
        rem = [i for i in range(len(boxes)) if i not in cand_set]
        for i, text in zip(rem, reader.lines_batch([(f"failure_bubble[{i}]", boxes[i]) for i in rem])):
            value = number(text, r"(?:失[敗败]率)?([0-9]{1,3})%", 0, 100)
            if value is not None:
                matches.append((i, value))
    if len(matches) == 1:
        return matches[0]
    # The raised card still identifies the tab when the percentage is obscured.
    ribbon_texts = reader.lines_batch([(f"ribbon[{i}]", box) for i, box in enumerate(reader.boxes["ribbons"])])
    confirmed = [i for i, text in enumerate(ribbon_texts) if text in ("確定", "确定")]
    if len(confirmed) == 1:
        slot = confirmed[0]
        return slot, dict(matches).get(slot)
    return None, None


def _link_count(reader, slot, color, cards):
    if slot is None:
        return None
    count = 0
    for i, box in enumerate(reader.boxes["ribbons"]):
        if i == slot:
            continue
        h, s, v = hsv(reader.crop(box)[:, 4:-5])
        gold = ((h >= 15) & (h < 34) & (s > 150) & (v > 190)).mean()
        white = ((s < 45) & (v > 230)).mean()
        if gold > .12 and white > .20:
            count += 1
        elif cards[i] is None or color is None or cards[i] == color:
            # A linked card should also have a visible gold/white stamp.
            return None
    return count


def _base_glyph_retry(reader, layer, i, box, value):
    if layer != "base" or value is None or value < 10:
        return value
    x, y, r, b = box
    # Small-client interpolation can make the edge of the character
    # background look like another digit. Only challenge the OCR if a
    # distinct orange '+' and a single digit glyph are visible, and a
    # tightly recropped OCR confirms that single digit.
    check = reader.crop((x, y-4, r, b))
    h, s, v = hsv(check)
    ink = (((h <= 29) | (h >= 171)) & (s > 100) & (v > 160)).astype(np.uint8)
    _, _, components, _ = cv2.connectedComponentsWithStats(ink)
    glyphs = sorted((int(gx), int(gy), int(gw), int(gh))
                    for gx, gy, gw, gh, area in components[1:]
                    if 8 <= gw <= 22 and 13 <= gh <= 28 and 70 <= area <= 360)
    if len(glyphs) == 2:
        plus, digit = glyphs
        if (12 <= plus[2] <= 20 and 0.78 <= plus[2] / plus[3] <= 1.3
                and digit[3] >= 18 and digit[0] > plus[0]+plus[2]
                and digit[0]-plus[0]-plus[2] <= 8):
            left = x + max(0, plus[0]-4)
            right = x + min(check.shape[1], digit[0]+digit[2]+4)
            tight = reader.num(f"{layer}_gains[{i}].glyph_retry", (left, y-4, right, b),
                               r"\+([0-9])", 0, 9)
            if tight is not None:
                reader.diagnostics[f"{layer}_gains[{i}]"] = {
                    "reason": "two visible glyphs and tight OCR corrected spurious extra numeral",
                    "original_ocr": value, "corrected": tight,
                }
                return tight
    return value


def _gains(reader, layer):
    values = []
    for i, box in enumerate(reader.boxes[layer]):
        x, y, r, b = box
        narrow = reader.crop((x+10, y-1, r-8, b))
        value, reason = read_gain_number_dual_crop(narrow, reader.crop(box), ocr=reader.ocr)
        value = _base_glyph_retry(reader, layer, i, box, value)
        if reason:
            reader.diagnostics[f"{layer}_gains[{i}]"] = {"reason": reason, "wide_box": box}
        values.append(value)
    return values


def _scan_portraits(reader, portrait_matcher=None):
    """Pure-numpy portrait scan; returns (rows, max_bond_requests)."""
    rows = []
    max_bond_reqs = []
    for i, box in enumerate(reader.boxes["portraits"]):
        tile = reader.crop(box)
        # All five places share the same rounded dark endcap and segmented track.
        cap = tile[82:85, 9].astype(int)
        has_cap = np.mean(np.max(np.abs(cap - [84, 83, 83]), axis=1) < 16) >= .33
        if not has_cap:
            # On scaled PC frames this 1px endcap is usually displaced a
            # few pixels. The long neutral-grey rail is still visible.
            track = tile[76:91, 7:83].astype(np.int16)
            luminance = track.mean(axis=2)
            neutral = (np.ptp(track, axis=2) < 25) & (luminance > 35) & (luminance < 165)
            track_rows = neutral.mean(axis=1) > .42
            right_rail = neutral[:, -12:].mean(axis=1) > .25
            has_cap = np.count_nonzero(track_rows & right_rail) >= 5
        if not has_cap:
            break
        h, s, v = hsv(tile[80:86, 13:75])
        occupied = (s > 100) & (v > 90)
        fraction = float(np.mean(occupied.mean(axis=0) > .45))
        gold = (h >= 12) & (h <= 39) & (s > 80) & (v > 160)
        max_bond = False
        if gold.mean() > .5:
            x, y = box[:2]
            max_bond = None
            max_bond_reqs.append((len(rows), f"portraits[{i}].max_bond", (x+15, y+71, x+76, y+94)))
        band = [max(0., fraction-.08), min(1., fraction+.08)] if max_bond is False else None
        # Sample opposite sides of the circular rim, outside the face and type marker.
        lh, ls, lv = hsv(tile[29:64, 1:8])
        rh, rs, rv = hsv(tile[29:64, 80:88])
        cool = ((lh >= 88) & (lh <= 168) & (ls > 90) & (lv > 185)).mean()
        warm = ((rh >= 18) & (rh <= 85) & (rs > 90) & (rv > 185)).mean()
        hint = bool(pink(tile[:27, 63:]).sum() > 100)
        shining = bool(cool > .16 and warm > .16)
        if portrait_matcher is None:
            identity = dict(badge_type=classify_badge(tile), matched_kind=None, card_slot=None,
                            card_id=None, match_score=None, match_margin=None)
        else:
            identity = portrait_matcher.match(tile, clean=not (hint or shining))
        rows.append(dict(max_bond=max_bond, bond_ratio_band=band, hint=hint,
                         shining=shining, **identity))
    return rows, max_bond_reqs


def _apply_max_bond_texts(rows, max_bond_reqs, texts):
    for (row_idx, _, _), label in zip(max_bond_reqs, texts):
        max_bond = True if "MAX" in label.upper() else None
        rows[row_idx]["max_bond"] = max_bond
        if max_bond:
            rows[row_idx]["bond_ratio_band"] = [1., 1.]


def _portraits(reader, portrait_matcher=None):
    """Detect the segmented bond bar or its MAX overlay, including untyped NPCs."""
    rows, max_bond_reqs = _scan_portraits(reader, portrait_matcher)
    if max_bond_reqs:
        texts = reader.lines_batch([(key, box) for _, key, box in max_bond_reqs])
        _apply_max_bond_texts(rows, max_bond_reqs, texts)
    return rows


def parse_training(frame, profile=TW_PC_1920X1080, *, ocr=None, discipline_templates=None,
                   portrait_matcher=None, include_hud: bool = True):
    reader = ScreenReader(frame, profile, "training", ocr)
    boxes = reader.boxes
    prefilter = _use_ink_prefilter(reader.ocr)

    # Pure-numpy pre-scans before Wave 1 OCR
    failure_boxes = boxes["failure"]
    fail_cand = (
        [i for i, b in enumerate(failure_boxes) if _has_failure_ink(reader.crop(b))]
        if prefilter
        else list(range(len(failure_boxes)))
    )
    portraits, max_bond_reqs = _scan_portraits(reader, portrait_matcher)
    _, _, preview = vital_bar(reader)

    # Wave 1: failure candidates, ink-filtered narrow gains, deltas, max_bond, and optional HUD.
    b1_crops = []
    b1_diag = []  # (idx, key, box)
    def _add_b1_diag(key, box):
        idx = len(b1_crops)
        b1_crops.append(reader.crop(box))
        b1_diag.append((idx, key, box))
        return idx

    fail_indices = [(i, _add_b1_diag(f"failure_bubble[{i}]", failure_boxes[i])) for i in fail_cand]

    gain_meta = {"base": [None] * len(boxes["base"]), "link": [None] * len(boxes["link"])}
    gain_narrow_items = []
    for layer in ("base", "link"):
        for i, box in enumerate(boxes[layer]):
            x, y, r, b = box
            narrow_box = (x+10, y-1, r-8, b)
            narrow_crop = reader.crop(narrow_box)
            wide_crop = reader.crop(box)
            if prefilter and not _has_gain_ink(wide_crop, layer) and not _has_gain_ink(narrow_crop, layer):
                reader.diagnostics[f"{layer}_gains[{i}]"] = {
                    "reason": "unread gain (narrow='', wide='')",
                    "wide_box": box,
                }
            else:
                idx = len(b1_crops)
                b1_crops.append(narrow_crop)
                gain_narrow_items.append((layer, i, box, wide_crop, idx))

    delta_items = []
    deltas = [None] * len(boxes["delta"])
    for i, box in enumerate(boxes["delta"]):
        if prefilter and not _has_delta_ink(reader.crop(box)):
            reader.diagnostics[f"color_level_deltas[{i}]"] = {"box": box, "text": ""}
        else:
            delta_items.append((i, _add_b1_diag(f"color_level_deltas[{i}]", box)))

    max_bond_indices = [_add_b1_diag(key, box) for _, key, box in max_bond_reqs]

    totals_indices = []
    consult_entries = consult_stage1 = ()
    consult_indices = []
    if include_hud:
        totals_indices = [_add_b1_diag(f"color_totals[{i}]", b) for i, b in enumerate(boxes["totals"])]
        consult_entries, consult_stage1 = _prepare_consultation_plan(reader)
        consult_indices = [_add_b1_diag(key, box) for key, box in consult_stage1]

    b1_texts = read_lines_batch(b1_crops, reader.ocr) if b1_crops else []
    for idx, key, box in b1_diag:
        reader.diagnostics[key] = {"box": box, "text": b1_texts[idx]}

    # Resolve active tab from Wave 1 failure candidates (with exact fallbacks if needed).
    matches = []
    for i, idx in fail_indices:
        val = number(b1_texts[idx], r"(?:失[敗败]率)?([0-9]{1,3})%", 0, 100)
        if val is not None:
            matches.append((i, val))
    if len(matches) != 1 and len(fail_cand) < len(failure_boxes):
        cand_set = set(fail_cand)
        rem = [i for i in range(len(failure_boxes)) if i not in cand_set]
        for i, text in zip(rem, reader.lines_batch([(f"failure_bubble[{i}]", failure_boxes[i]) for i in rem])):
            val = number(text, r"(?:失[敗败]率)?([0-9]{1,3})%", 0, 100)
            if val is not None:
                matches.append((i, val))
    if len(matches) == 1:
        slot, failure = matches[0]
    else:
        ribbon_texts = reader.lines_batch([(f"ribbon[{i}]", box) for i, box in enumerate(boxes["ribbons"])])
        confirmed = [i for i, text in enumerate(ribbon_texts) if text in ("確定", "确定")]
        if len(confirmed) == 1:
            slot = confirmed[0]
            failure = dict(matches).get(slot)
        else:
            slot, failure = None, None

    tab = TRAINING_SLOTS[slot] if slot is not None else None
    color = course_color(reader.crop(boxes["banner"]))
    cards = [course_color(reader.crop(b)) for b in boxes["card_headers"]]
    if slot is not None:
        cards[slot] = color
    links = _link_count(reader, slot, color, cards)
    identity = f"{color}_{tab}" if color and tab else None
    if discipline_templates is not None:
        match = _match_icon(reader, discipline_templates)
        reader.diagnostics["discipline"] = dict(icon_match=match, card_identity=identity)
        if match and identity and match != identity:
            identity = None
        else:
            identity = match or identity

    if max_bond_reqs:
        _apply_max_bond_texts(portraits, max_bond_reqs, [b1_texts[idx] for idx in max_bond_indices])

    for i, idx in delta_items:
        deltas[i] = number(b1_texts[idx], r"\+([0-9]{1,3})", 1, 100)

    # Wave 2: selected_level, visible_effective_level_gain, wide gains (for parsed narrows), rare HUD retries.
    b2_crops = []
    b2_diag = []
    level_idx = gain_idx = None
    if slot is not None:
        level_idx = len(b2_crops)
        b2_crops.append(reader.crop(boxes["level"][slot]))
        b2_diag.append((level_idx, "selected_level", boxes["level"][slot]))
        gain_idx = len(b2_crops)
        b2_crops.append(reader.crop(boxes["gain"][slot]))
        b2_diag.append((gain_idx, "visible_effective_level_gain", boxes["gain"][slot]))

    gain_wide_items = []
    for layer, i, box, wide_crop, n_idx in gain_narrow_items:
        narrow_text = b1_texts[n_idx]
        narrow_val = parse_gain_text(narrow_text)
        if narrow_val is None:
            reader.diagnostics[f"{layer}_gains[{i}]"] = {
                "reason": f"unread gain (narrow={narrow_text!r}, wide='')",
                "wide_box": box,
            }
        else:
            w_idx = len(b2_crops)
            b2_crops.append(wide_crop)
            gain_wide_items.append((layer, i, box, narrow_text, narrow_val, w_idx))

    totals = [None] * len(boxes["totals"])
    totals_retry_idx = consult_retry_map = consult_retry_items = ()
    consult_texts = []
    consult_values = {}
    totals_retry_indices = []
    consult_retry_indices = []
    if include_hud:
        totals = [number(b1_texts[idx], _TOTALS_PATTERN, 5, 500) for idx in totals_indices]
        totals_retry_idx, totals_retry_items = _totals_retry_items(boxes["totals"], totals)
        for key, box in totals_retry_items:
            idx = len(b2_crops)
            b2_crops.append(reader.crop(box))
            b2_diag.append((idx, key, box))
            totals_retry_indices.append(idx)
        consult_texts = [b1_texts[idx] for idx in consult_indices]
        consult_values, consult_retry_map, consult_retry_items = _consultation_retry_items(
            consult_entries, consult_texts)
        for key, box in consult_retry_items:
            idx = len(b2_crops)
            b2_crops.append(reader.crop(box))
            b2_diag.append((idx, key, box))
            consult_retry_indices.append(idx)

    b2_texts = read_lines_batch(b2_crops, reader.ocr) if b2_crops else []
    for idx, key, box in b2_diag:
        reader.diagnostics[key] = {"box": box, "text": b2_texts[idx]}

    level = maximum = gain = None
    need_gain_fallback = False
    if slot is not None:
        text = b2_texts[level_idx].upper()
        if text in ("LVMAX", "LV.MAX", "MAX"):
            level, maximum, gain = 100, True, 0
            reader.diagnostics.pop("visible_effective_level_gain", None)
        else:
            level = number(text, r"(?:LV\.?)?([0-9]{1,3})\.?", 1, 100)
            if level is not None:
                maximum = level == 100
            gain = number(b2_texts[gain_idx], r"\+([0-9]{1,2})", 1, 99)
            if gain is None:
                need_gain_fallback = True
            elif level is not None:
                gain = 0 if maximum else min(100-level, gain)
        reader.diagnostics["failure_rate"] = reader.diagnostics[f"failure_bubble[{slot}]"]

    for layer, i, box, narrow_text, narrow_val, w_idx in gain_wide_items:
        wide_text = b2_texts[w_idx]
        wide_val = parse_gain_text(wide_text)
        if wide_val is None:
            reader.diagnostics[f"{layer}_gains[{i}]"] = {
                "reason": f"unread gain (narrow={narrow_text!r}, wide={wide_text!r})",
                "wide_box": box,
            }
        elif narrow_val != wide_val:
            reader.diagnostics[f"{layer}_gains[{i}]"] = {
                "reason": f"conflicting gain (narrow={narrow_val}, wide={wide_val})",
                "wide_box": box,
            }
        else:
            gain_meta[layer][i] = _base_glyph_retry(reader, layer, i, box, narrow_val)

    base, link = gain_meta["base"], gain_meta["link"]
    total = [a+b if a is not None and b is not None else None for a, b in zip(base, link)]

    # Wave 3: rare fallbacks only
    if need_gain_fallback:
        x, y, right, bottom = boxes["gain"][slot]
        gain = reader.num("level_gain_inset", (x+2, y, right, bottom),
                          r"\+([0-9]{1,2})", 1, 99)
        if gain is None:
            gain = reader.num("level_gain_tight", (x+4, y, right-6, bottom),
                              r"\+([0-9]{1,2})", 1, 99)
        if gain is None:
            # Confirm the orange badge itself, then OCR its white
            # ink without the outline/background. A white '+' may
            # be recognized as 't' at reduced client size.
            badge = reader.crop((x, y, right-4, bottom-1))
            h, s, v = hsv(badge)
            orange = ((h >= 4) & (h <= 28) & (s > 130) & (v > 170))
            if orange.mean() > .35:
                glyph = ((s < 105) & (v > 195)).astype(np.uint8) * 255
                glyph = cv2.copyMakeBorder(255-glyph, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=255)
                masked_text = read_line(cv2.cvtColor(glyph, cv2.COLOR_GRAY2BGR), reader.ocr)
                gain = number(masked_text, r"[+t]([0-9]{1,2})", 1, 99)
                reader.diagnostics["level_gain_masked"] = {"text": masked_text, "orange_fraction": float(orange.mean())}
        if level is not None:
            gain = 0 if maximum else (min(100-level, gain) if gain is not None else None)

    consultation_remaining = None
    color_totals = None
    if include_hud:
        for total_i, idx in zip(totals_retry_idx, totals_retry_indices):
            totals[total_i] = number(b2_texts[idx], _TOTALS_PATTERN, 5, 500)
        totals_shift_idx, totals_shift_items = _totals_shifted_items(boxes["totals"], totals)
        consult_retry_texts = [b2_texts[idx] for idx in consult_retry_indices]
        consult_alt_map, consult_alt_items = _consultation_alt_items(
            consult_retry_map, consult_retry_texts, consult_values)
        b3_items = [*totals_shift_items, *consult_alt_items]
        b3_texts = reader.lines_batch(b3_items) if b3_items else []
        for pos, total_i in enumerate(totals_shift_idx):
            totals[total_i] = number(b3_texts[pos], _TOTALS_PATTERN, 5, 500)
        consult_alt_texts = b3_texts[len(totals_shift_items):]
        consultation_remaining = _finalize_consultation(
            reader, consult_entries, consult_texts, consult_values, consult_alt_map, consult_alt_texts)
        color_totals = totals

    return reader.finish(dict(
        selected_tab=tab, color=color, card_colors=cards, discipline=identity,
        selected_level=level, is_lv_max=maximum, visible_effective_level_gain=gain,
        link_highlight_count=links, base_gains=base, link_gains=link, total_gains=total,
        failure_rate=failure, vital_preview_delta_ratio=preview,
        portraits=portraits, count=len(portraits) if tab else None,
        consultation_remaining=consultation_remaining, color_totals=color_totals,
        color_level_deltas=deltas,
    ))
