"""Offline home HUD observations on native client frames."""

import re

import cv2
import numpy as np

from .layout_profiles import TW_PC_1920X1080, _OCR_SCRIPT
from .ocr_backend import ScreenReader, number, read_lines_batch


def hsv(crop):
    return cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))


def pink(crop):
    h, s, v = hsv(crop)
    return (h >= 153) & (h < 180) & (s > 125) & (v > 175)


def _prepare_consultation_plan(reader):
    entries = []
    stage1_items = []
    for box, button in zip(reader.boxes["badges"], reader.boxes["buttons"]):
        h, s, v = hsv(reader.crop(button))
        orange = ((h >= 4) & (h <= 35) & (s > 100) & (v > 155)).mean()
        mask = pink(reader.crop(box))
        _, _, stats, centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        observed = False
        for (_, _, w, h_box, area), (cx, cy) in zip(stats[1:], centers[1:]):
            if 180 <= area and 15 <= w <= 32 and 15 <= h_box <= 32 and .65 <= w/h_box <= 1.5:
                x, y = box[0]+round(cx), box[1]+round(cy)
                item = ("consultation_badge", (x-10, y-11, x+11, y+10))
                entries.append(("badge", x, y, len(stage1_items)))
                stage1_items.append(item)
                observed = True
        gray_control = ((s < 60) & (v > 75)).mean() > .45
        if not observed and (orange > .12 or gray_control):
            # Orange and disabled, desaturated controls are both valid. The
            # camp and normal layouts overlap other controls, so a visible
            # exact '商量' label is required, not merely a missing pink badge.
            item = (f"consultation_control.{box[0]}", button)
            entries.append(("control", int(mask.sum()), len(stage1_items)))
            stage1_items.append(item)
    return entries, stage1_items


def _consultation_retry_items(entries, stage1_texts):
    retry_items = []
    retry_map = []
    values = {}
    for idx, entry in enumerate(entries):
        if entry[0] == "badge":
            _, x, y, text_idx = entry
            val = number(stage1_texts[text_idx], r"([1-3])", 1, 3)
            values[idx] = val
            if val is None:
                retry_map.append((idx, x, y, len(retry_items)))
                retry_items.append(("consultation_badge.retry", (x-10, y-12, x+13, y+12)))
    return values, retry_map, retry_items


def _consultation_alt_items(retry_map, retry_texts, values):
    alt_items = []
    alt_map = []
    for idx, x, y, r_idx in retry_map:
        val = number(retry_texts[r_idx], r"([1-3])", 1, 3)
        if val is not None:
            values[idx] = val
        else:
            # The visible pink component's centroid can be shifted by
            # the numeral's white cutout, especially for asymmetric
            # single-digit 1. Read adjacent glyph crops and retain a
            # unique positive result; zero isn't a valid pink badge.
            alt_map.append((idx, len(alt_items)))
            alt_items.append(("consultation_badge.upper", (x-11, y-13, x+10, y+8)))
            alt_items.append(("consultation_badge.lower", (x-10, y-7, x+11, y+14)))
    return alt_map, alt_items


def _finalize_consultation(reader, entries, stage1_texts, values, alt_map=(), alt_texts=()):
    for idx, a_idx in alt_map:
        alternatives = [
            number(alt_texts[a_idx], r"([1-3])", 1, 3),
            number(alt_texts[a_idx + 1], r"([1-3])", 1, 3),
        ]
        unique = {n for n in alternatives if n is not None}
        values[idx] = next(iter(unique)) if len(unique) == 1 else None
    candidates = []
    for idx, entry in enumerate(entries):
        if entry[0] == "badge":
            candidates.append(values.get(idx))
        else:
            _, mask_sum, text_idx = entry
            if stage1_texts[text_idx] == reader.profile.vocab["soudan"]:
                candidates.append(0 if mask_sum < 80 else None)
    positive = {v for v in candidates if v is not None and v > 0}
    if len(positive) > 1 or (not positive and None in candidates):
        return None
    return next(iter(positive)) if positive else (0 if candidates else None)


def consultation(reader):
    entries, stage1_items = _prepare_consultation_plan(reader)
    stage1_texts = reader.lines_batch(stage1_items)
    values, retry_map, retry_items = _consultation_retry_items(entries, stage1_texts)
    retry_texts = reader.lines_batch(retry_items)
    alt_map, alt_items = _consultation_alt_items(retry_map, retry_texts, values)
    alt_texts = reader.lines_batch(alt_items)
    return _finalize_consultation(reader, entries, stage1_texts, values, alt_map, alt_texts)


def vital_bar(reader):
    """Measure fill and the contiguous dark preview suffix against the actual border."""
    x, _, _, _ = reader.boxes["vital"]
    strip = reader.crop(reader.boxes["vital"])
    pixels = strip[0]
    gray = np.ptp(pixels, axis=1) <= 10
    white = gray & (pixels[:, 0] > 220)
    for edge in np.flatnonzero(gray & (pixels[:, 0] >= 32) & (pixels[:, 0] <= 110)):
        if edge < 195 or not white[edge-4:edge].any() or not white[edge+1:edge+5].any():
            continue
        width = int(edge)-4
        _, sat, val = hsv(strip[:, :width])
        stops = np.flatnonzero(sat[0] < 90)
        fill = int(stops[0]) if len(stops) else width
        dark = (val[0, :fill] < 190) & (sat[0, :fill] > 90)
        bright = np.flatnonzero(~dark)
        cost = fill - int(bright[-1]) - 1 if len(bright) else fill
        reader.diagnostics["vital_bar"] = dict(right_edge=int(x+edge), width=width,
                                               fill=fill, darkened_suffix=cost)
        return fill / width, int(x+edge), -cost / width
    # The neutral, one-pixel right edge can become much brighter at e.g.
    # 1297x718, even after restoring the 1920x1080 reference geometry. The
    # white rails around that dark edge survive: use a multi-row median and
    # their relative contrast, not a single exact grayscale pixel.
    _, y, right, _ = reader.boxes["vital"]
    patch = reader.crop((x, y-5, right, y+6))
    center = np.median(patch, axis=0).astype(np.uint8)
    gray_range = np.ptp(center, axis=1)
    luminance = center.astype(np.float32).mean(axis=1)
    candidates = []
    for j in range(195, min(len(center)-7, 330)):
        if gray_range[j] > 25 or not 28 <= luminance[j] <= 195:
            continue
        left = luminance[j-6:j][gray_range[j-6:j] < 44]
        right_vals = luminance[j+1:j+7][gray_range[j+1:j+7] < 44]
        if not len(left) or not len(right_vals):
            continue
        peak = min(left.max(), right_vals.max())
        contrast = peak - luminance[j]
        if peak >= 200 and contrast >= 48:
            candidates.append((float(contrast), j))
    if candidates:
        _, edge = max(candidates)
        width = edge - 4
        _, sat, val = hsv(center[None, :width])
        unfilled = (sat[0] < 80) & (val[0] < 200)
        # Require a contiguous run, robust against one interpolated boundary
        # pixel, then clamp to the rail length. Empty and full are both valid.
        stops = np.flatnonzero(unfilled[:-2] & unfilled[1:-1] & unfilled[2:])
        fill = int(stops[0]) if len(stops) else width
        plausible = (sat[0] > 85) | unfilled
        if plausible.mean() >= .85:
            dark = (val[0, :fill] < 190) & (sat[0, :fill] > 90)
            if fill >= 4:
                # At a partial bar's right end the last 1–2 antialiased
                # pixels can be nearly neutral. They do not terminate an
                # otherwise continuous dark preview suffix.
                for tail in (1, 2):
                    if (dark[fill-tail-2:fill-tail].all()
                            and (val[0, fill-tail:fill] < 190).all()
                            and (sat[0, fill-tail:fill] <= 90).all()):
                        dark[fill-tail:] = True
                        break
            bright = np.flatnonzero(~dark)
            cost = fill - int(bright[-1]) - 1 if len(bright) else fill
            reader.diagnostics["vital_bar"] = dict(right_edge=int(x+edge), width=width,
                                                   fill=fill, darkened_suffix=cost,
                                                   method="rail_contrast_multirow")
            return fill / width, int(x+edge), -cost / width
    return None, None, None


def _hud_number(reader, key, box, pattern, low, high):
    value = reader.num(key, box, pattern, low, high)
    if value is None:
        x, y, right, bottom = box
        value = reader.num(key + ".retry", (x, y-2, right, bottom+2), pattern, low, high)
    return value


_TOTALS_PATTERN = r"(?:Lv\.?)?([0-9]{1,3})"


def _totals_retry_items(boxes, values):
    items = []
    indices = []
    for i, (box, val) in enumerate(zip(boxes, values)):
        if val is None:
            x, y, r, b = box
            items.append((f"color_totals[{i}].retry", (x, y-2, r, b+2)))
            indices.append(i)
    return indices, items


def _totals_shifted_items(boxes, values):
    items = []
    indices = []
    for i, (box, val) in enumerate(zip(boxes, values)):
        if val is None:
            x, y, r, b = box
            items.append((f"color_totals[{i}].shifted", (x, y+3, r, b+3)))
            indices.append(i)
    return indices, items


def hud_totals(reader):
    boxes = reader.boxes["totals"]
    texts = reader.lines_batch([(f"color_totals[{i}]", b) for i, b in enumerate(boxes)])
    result = [number(t, _TOTALS_PATTERN, 5, 500) for t in texts]
    retry_idx, retry_items = _totals_retry_items(boxes, result)
    if retry_items:
        for i, text in zip(retry_idx, reader.lines_batch(retry_items)):
            result[i] = number(text, _TOTALS_PATTERN, 5, 500)
    shift_idx, shift_items = _totals_shifted_items(boxes, result)
    if shift_items:
        for i, text in zip(shift_idx, reader.lines_batch(shift_items)):
            result[i] = number(text, _TOTALS_PATTERN, 5, 500)
    return result


def _heat(reader, totals):
    remaining = []
    for i, box in enumerate(reader.boxes["heat"]):
        area = pink(reader.crop(box)).sum()
        count = None
        if area >= 180:
            count = reader.num(f"heat_remaining[{i}]", box, r"\D*([1-5])\D*", 1, 5)
        elif area < 45 and totals[i] is not None:
            count = 0
        remaining.append(count)
    return remaining


def _mood_from_label(reader, edge, label):
    if edge is None:
        return None
    x, y, right, bottom = reader.boxes["mood_badge"]
    words = {**reader.profile.vocab["moods"], "绝佳": 5}
    text_value = next((n for word, n in words.items() if word in label), None)
    h, s, v = hsv(reader.crop((edge + x, y, edge + right, bottom)))
    badge = h[(s > 140) & (v > 150)]
    color_value = None
    if badge.size > 900:
        hue = np.median(badge)
        for low, high, value in ((165, 179, 5), (9, 15, 4), (18, 27, 3)):
            if low <= hue <= high:
                color_value = value
    reader.diagnostics["mood"].update(text_value=text_value, color_value=color_value)
    if text_value and color_value and text_value != color_value:
        return None
    return text_value or color_value


def _mood(reader, edge):
    if edge is None:
        return None
    x, y, right, bottom = reader.boxes["mood_label"]
    label = reader.line("mood", (edge + x, y, edge + right, bottom))
    return _mood_from_label(reader, edge, label)


def _tournament_countdown(reader):
    count = reader.num("tournament_remaining", reader.boxes["competition"], r"([0-9]{1,2})", 0, 99)
    if count is not None:
        return count, "countdown"
    title = reader.line("competition_title", reader.boxes["competition_title"])
    label = reader.line("competition_label", reader.boxes["competition_label"])
    if re.fullmatch(r"回合[結结]束[後后]", title) and "U.A.F" in label:
        return 0, "end_of_turn"
    if re.fullmatch(r"[結结]束", label):
        return None, "completed"
    return None, None


def _is_bad_skin(status: str, profile) -> bool:
    if not status:
        return False
    normalized = "".join(ch for ch in status if ch.isalnum()).translate(_OCR_SCRIPT)
    keywords = (
        profile.vocab["skin"],
        "肌膚粗糙",
        "肌肤粗糙",
        "皮膚粗糙",
        "皮肤粗糙",
        "皮膚異常",
        "皮肤异常",
        "肌荒",
    )
    return any(kw.translate(_OCR_SCRIPT) in normalized for kw in keywords)


def parse_home(frame, profile=TW_PC_1920X1080, *, ocr=None):
    reader = ScreenReader(frame, profile, "home", ocr)
    boxes = reader.boxes
    ratio, edge, _ = vital_bar(reader)
    heat_areas = [pink(reader.crop(box)).sum() for box in boxes["heat"]]
    consult_entries, consult_stage1 = _prepare_consultation_plan(reader)

    pass1 = [
        ("date", boxes["date"]),
        ("goal_remaining", boxes["goal"]),
        ("tournament_remaining", boxes["competition"]),
        ("status", boxes["status"]),
        ("skill_pt", boxes["pt"]),
        *((f"stats_display[{i}]", b) for i, b in enumerate(boxes["stats"])),
        *((f"stat_caps_display[{i}]", b) for i, b in enumerate(boxes["caps"])),
        *((f"color_totals[{i}]", b) for i, b in enumerate(boxes["totals"])),
    ]
    mood_idx = None
    if edge is not None:
        mx, my, mr, mb = boxes["mood_label"]
        mood_idx = len(pass1)
        pass1.append(("mood", (edge + mx, my, edge + mr, mb)))
    heat_indices = []
    for i, (box, area) in enumerate(zip(boxes["heat"], heat_areas)):
        if area >= 180:
            heat_indices.append((i, len(pass1)))
            pass1.append((f"heat_remaining[{i}]", box))
    consult_start = len(pass1)
    pass1.extend(consult_stage1)

    pass1_crops = [reader.crop(box) for _, box in pass1]
    infirmary_boxes = boxes["infirmary"]
    pass1_all_crops = pass1_crops + [reader.crop(b) for b in infirmary_boxes]
    pass1_all_texts = read_lines_batch(pass1_all_crops, reader.ocr)
    pass1_texts = pass1_all_texts[:len(pass1)]
    for (key, box), text in zip(pass1, pass1_texts):
        reader.diagnostics[key] = {"box": box, "text": text}
    infirmary_texts = pass1_all_texts[len(pass1):]

    date = pass1_texts[0]
    period = next((p for p in (*profile.vocab["periods"], "經典級", "经典", "资深", "URA")
                   if p in date), None)
    if re.search(r"[決决][勝胜]系列", date):
        period = "決勝系列賽"
    goal_remaining = number(pass1_texts[1], r"([0-9]{1,2})", 0, 99)
    countdown = number(pass1_texts[2], r"([0-9]{1,2})", 0, 99)
    status = pass1_texts[3]
    skill_pt = number(pass1_texts[4], r"([0-9]{1,5})", 0, 99999)

    n_stats = len(boxes["stats"])
    n_caps = len(boxes["caps"])
    n_totals = len(boxes["totals"])
    s_off = 5
    c_off = s_off + n_stats
    t_off = c_off + n_caps

    stats = [number(pass1_texts[s_off + i], r"([0-9]{1,4})", 1, 2500) for i in range(n_stats)]
    caps = [number(pass1_texts[c_off + i], r"/?([0-9]{4})", 1000, 2500) for i in range(n_caps)]
    totals = [number(pass1_texts[t_off + i], _TOTALS_PATTERN, 5, 500) for i in range(n_totals)]
    consult_texts = pass1_texts[consult_start:consult_start + len(consult_stage1)]
    consult_values, consult_retry_map, consult_retry_items = _consultation_retry_items(
        consult_entries, consult_texts)

    # Pass 2: rare retries batched together.
    pass2 = []
    stat_retry_idx = []
    for i, (box, val) in enumerate(zip(boxes["stats"], stats)):
        if val is None:
            x, y, right, bottom = box
            stat_retry_idx.append((i, len(pass2)))
            pass2.append((f"stats_display[{i}].retry", (x, y-2, right, bottom+2)))
    totals_retry_idx, totals_retry_items = _totals_retry_items(boxes["totals"], totals)
    totals_retry_start = len(pass2)
    pass2.extend(totals_retry_items)
    comp_start = None
    if countdown is None:
        comp_start = len(pass2)
        pass2.append(("competition_title", boxes["competition_title"]))
        pass2.append(("competition_label", boxes["competition_label"]))
    consult_retry_start = len(pass2)
    pass2.extend(consult_retry_items)

    pass2_texts = reader.lines_batch(pass2) if pass2 else []
    for i, p_idx in stat_retry_idx:
        stats[i] = number(pass2_texts[p_idx], r"([0-9]{1,4})", 1, 2500)
    for idx_pos, total_i in enumerate(totals_retry_idx):
        totals[total_i] = number(pass2_texts[totals_retry_start + idx_pos], _TOTALS_PATTERN, 5, 500)

    if countdown is not None:
        tournament_state = "countdown"
    else:
        title = pass2_texts[comp_start]
        label = pass2_texts[comp_start + 1]
        if re.fullmatch(r"回合[結结]束[後后]", title) and "U.A.F" in label:
            countdown, tournament_state = 0, "end_of_turn"
        elif re.fullmatch(r"[結结]束", label):
            countdown, tournament_state = None, "completed"
        else:
            countdown, tournament_state = None, None

    consult_retry_texts = pass2_texts[consult_retry_start:consult_retry_start + len(consult_retry_items)]
    consult_alt_map, consult_alt_items = _consultation_alt_items(
        consult_retry_map, consult_retry_texts, consult_values)

    # Pass 3: very rare shifted totals and consultation alt crops.
    pass3 = []
    totals_shift_idx, totals_shift_items = _totals_shifted_items(boxes["totals"], totals)
    pass3.extend(totals_shift_items)
    consult_alt_start = len(pass3)
    pass3.extend(consult_alt_items)
    pass3_texts = reader.lines_batch(pass3) if pass3 else []
    for idx_pos, total_i in enumerate(totals_shift_idx):
        totals[total_i] = number(pass3_texts[idx_pos], _TOTALS_PATTERN, 5, 500)
    consult_alt_texts = pass3_texts[consult_alt_start:consult_alt_start + len(consult_alt_items)]
    consultation_remaining = _finalize_consultation(
        reader, consult_entries, consult_texts, consult_values, consult_alt_map, consult_alt_texts)

    mood_value = _mood_from_label(reader, edge, pass1_texts[mood_idx]) if mood_idx is not None else None

    heat_ocr = {i: number(pass1_texts[p_idx], r"\D*([1-5])\D*", 1, 5) for i, p_idx in heat_indices}
    heat_remaining = []
    for i, area in enumerate(heat_areas):
        if area >= 180:
            heat_remaining.append(heat_ocr[i])
        elif area < 45 and totals[i] is not None:
            heat_remaining.append(0)
        else:
            heat_remaining.append(None)

    infirmary = None
    for box, label in zip(boxes["infirmary"], infirmary_texts):
        reader.diagnostics["infirmary"] = {"box": box, "text": label}
        if label == profile.vocab["infirmary"]:
            _, sat, val = hsv(reader.crop(box))
            if np.median(val) < 175 and np.mean(val > 230) < .05:
                infirmary = False
            elif np.median(val) > 210 and np.median(sat) > 70:
                infirmary = True
            break

    return reader.finish(dict(
        date=date or None, period=period,
        goal_remaining=goal_remaining,
        tournament_remaining=countdown, tournament_state=tournament_state,
        vital_ratio=ratio, mood=mood_value, stats_display=stats, stat_caps_display=caps,
        stats_internal_lower_bound=[v + max(v-1200, 0) if v is not None else None for v in stats],
        skill_pt=skill_pt,
        color_totals=totals, heat_remaining=heat_remaining,
        consultation_remaining=consultation_remaining, infirmary_available=infirmary,
        bad_skin=True if _is_bad_skin(status, profile) else None,
    ))
