"""Segment and classify failure-percentage digits."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.training_parser import _FailureRateRead


def _read_failure_rate_digits(hooks, self, bubble: np.ndarray) -> _FailureRateRead:
    def read_region(region: np.ndarray) -> _FailureRateRead:
        hsv = hooks.cv2.cvtColor(region, hooks.cv2.COLOR_BGR2HSV)
        yellow = (
            (hsv[:, :, 0] >= 18)
            & (hsv[:, :, 0] <= 42)
            & (hsv[:, :, 1] > 90)
            & (hsv[:, :, 2] > 150)
        )
        white = (hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 185)
        prev_glow = getattr(hooks._FAILURE_CTX, "glow_mask", None)
        prev_contrast = getattr(hooks._FAILURE_CTX, "contrast", None)
        if region.size > 0 and int(region.max()) > 0:
            glow_fg, contrast = hooks.extract_glow_resistant_foreground(region)
            hooks._FAILURE_CTX.glow_mask = glow_fg
            hooks._FAILURE_CTX.contrast = contrast
        else:
            hooks._FAILURE_CTX.glow_mask = None
            hooks._FAILURE_CTX.contrast = None
        try:
            return self._read_failure_rate_digits_from_masks(white, yellow)
        finally:
            hooks._FAILURE_CTX.glow_mask = prev_glow
            hooks._FAILURE_CTX.contrast = prev_contrast

    full = read_region(bubble)
    if full.incomplete:
        return full
    if bubble.shape[0] > 80:
        top = read_region(
            bubble[: max(1, int(bubble.shape[0] * 0.58)), :]
        )
        if (
            full.value == 88
            and full.digit_count >= 2
            and top.value in {98, 99}
            and top.digit_count >= 2
            and not top.incomplete
        ):
            return top
        # A top crop can turn the percent glyph's circle into an extra
        # digit.  Do not replace a readable full value merely because
        # the cropped result contains more digits.
        if full.value is not None:
            return full
        return top

    return full


def _read_failure_rate_digits_from_masks(
    hooks,
    self,
    white: np.ndarray,
    yellow: np.ndarray,
) -> _FailureRateRead:
    white_digits = self._digits_from_failure_mask(white)
    yellow_digits = self._digits_from_failure_mask(yellow)
    glow_mask = getattr(hooks._FAILURE_CTX, "glow_mask", None)
    has_glow = (
        isinstance(glow_mask, hooks.np.ndarray)
        and glow_mask.shape == white.shape
        and bool(glow_mask.any())
    )

    if white_digits is not None and yellow_digits is not None:
        white_value = self._failure_digits_to_value(white_digits)
        yellow_value = self._failure_digits_to_value(yellow_digits)
        if white_value is not None and len(white_digits) >= 2:
            return hooks._FailureRateRead(white_value, len(white_digits))
        if yellow_value is not None and len(yellow_digits) >= 2:
            return hooks._FailureRateRead(yellow_value, len(yellow_digits))
        if not has_glow:
            if white_value is not None:
                return hooks._FailureRateRead(white_value, len(white_digits))
            if yellow_value is not None:
                return hooks._FailureRateRead(yellow_value, len(yellow_digits))
            return hooks._FailureRateRead()

        glow_digits = self._digits_from_failure_mask(glow_mask)
        if glow_digits is None:
            if white_value is not None:
                return hooks._FailureRateRead(white_value, len(white_digits))
            if yellow_value is not None:
                return hooks._FailureRateRead(yellow_value, len(yellow_digits))
            return hooks._FailureRateRead()
        glow_value = self._failure_digits_to_value(glow_digits)
        if glow_value is not None and len(glow_digits) >= 2:
            return hooks._FailureRateRead(glow_value, len(glow_digits))
        if white_value is not None:
            return hooks._FailureRateRead(white_value, len(white_digits))
        if yellow_value is not None:
            return hooks._FailureRateRead(yellow_value, len(yellow_digits))
        if glow_value is not None:
            return hooks._FailureRateRead(glow_value, len(glow_digits))
        return hooks._FailureRateRead()

    # At least one of white/yellow returned None (potential incomplete digit or HSV glow wash).
    if not has_glow:
        return hooks._FailureRateRead(incomplete=True)

    hooks._FAILURE_CTX.last_digit_span = None
    glow_digits = self._digits_from_failure_mask(glow_mask)
    glow_span = getattr(hooks._FAILURE_CTX, "last_digit_span", None)
    if glow_digits is None:
        return hooks._FailureRateRead(incomplete=True)
    glow_value = self._failure_digits_to_value(glow_digits)
    if glow_value is None:
        return hooks._FailureRateRead(incomplete=True)
    if len(glow_digits) == 1 and glow_span is not None:
        gx0, gx1, gps = glow_span
        cut_x = int(white.shape[1] * 0.49) + 4
        end_x = gps if gps is not None else int(white.shape[1] * 0.88)
        for ch_mask in (white, yellow):
            sub = ch_mask[:, cut_x:end_x].copy()
            if not sub.any():
                continue
            n_lb, _, st, _ = hooks.cv2.connectedComponentsWithStats((sub * 255).astype(hooks.np.uint8), 8)
            for lb in range(1, n_lb):
                sx, sy, sw, sh, sa = map(int, st[lb])
                ax0 = cut_x + sx
                ax1 = ax0 + sw
                if sh >= max(8, int(white.shape[0] * 0.20)) and sa >= 8:
                    if ax1 < gx0 - 2 or ax0 > gx1 + 2:
                        return hooks._FailureRateRead(incomplete=True)
    return hooks._FailureRateRead(glow_value, len(glow_digits))


def _failure_digits_to_value(self, digits: list[str]) -> int | None:
    if not digits:
        return None
    value = self._safe_int("".join(digits))
    if value is None or value < 0 or value > 100:
        return None
    return value


def _digits_from_failure_mask(hooks, self, mask: np.ndarray) -> list[str] | None:
    mask = mask.copy()
    cut49 = int(mask.shape[1] * 0.49)
    mask[:, :cut49] = False
    percent_start = self._failure_percent_start(mask)
    if percent_start is not None:
        mask[:, percent_start:] = False
    raw_u8 = (mask * 255).astype(hooks.np.uint8)
    kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (2, 2))
    mask_u8 = hooks.cv2.morphologyEx(raw_u8, hooks.cv2.MORPH_OPEN, kernel)
    n_labels, labels, stats, _ = hooks.cv2.connectedComponentsWithStats(mask_u8, 8)

    components: list[tuple[int, int, int, int, int, int]] = []
    split_source_labels: set[int] = set()
    unsplit_wide_boxes: list[tuple[int, int, int, int]] = []
    next_synth_label = int(n_labels)
    contrast_map = getattr(hooks._FAILURE_CTX, "contrast", None)
    if not (isinstance(contrast_map, hooks.np.ndarray) and contrast_map.shape == mask.shape):
        contrast_map = None

    min_area = max(35, int(mask.shape[0] * mask.shape[1] * 0.008))
    min_height = max(12, int(mask.shape[0] * 0.22))
    for label in range(1, n_labels):
        x = int(stats[label, hooks.cv2.CC_STAT_LEFT])
        y = int(stats[label, hooks.cv2.CC_STAT_TOP])
        w = int(stats[label, hooks.cv2.CC_STAT_WIDTH])
        h = int(stats[label, hooks.cv2.CC_STAT_HEIGHT])
        area = int(stats[label, hooks.cv2.CC_STAT_AREA])
        if area < min_area or area > 3000:
            continue
        if h < min_height or w < 3:
            continue
        aspect = w / max(h, 1)
        # Sparse digits still carry a place in the number. Let the shape
        # classifier decide; dropping one here could authorize a prefix.
        if aspect > 1.25:
            if aspect <= 2.38 and h <= int(mask.shape[0] * 0.65):
                split_pair = hooks.split_touching_failure_digits(
                    labels,
                    label,
                    x,
                    y,
                    w,
                    h,
                    self._classify_failure_digit,
                    gray_region=contrast_map,
                )
                if split_pair is not None:
                    orig_comp = (labels[y : y + h, x : x + w] == label).copy()
                    labels[y : y + h, x : x + w][orig_comp] = 0
                    (_, lx, ly, lw, lh, la), (_, rx, ry, rw, rh, ra) = split_pair
                    s_rel = rx - x
                    l_id = next_synth_label
                    r_id = next_synth_label + 1
                    next_synth_label += 2
                    labels[y : y + h, x : x + s_rel][orig_comp[:, :s_rel]] = l_id
                    labels[y : y + h, x + s_rel : x + w][orig_comp[:, s_rel:]] = r_id
                    components.append((l_id, lx, ly, lw, lh, la))
                    components.append((r_id, rx, ry, rw, rh, ra))
                    split_source_labels.add(label)
                    continue
                if percent_start is not None and x >= cut49 + 3:
                    unsplit_wide_boxes.append((x, y, w, h))
            continue
        components.append((label, x, y, w, h, area))

    if not components:
        rim_margin = max(2, int(mask.shape[0] * 0.14))
        min_band_h = max(12, int(mask.shape[0] * 0.25))
        for _ux, uy, _uw, uh in unsplit_wide_boxes:
            if (
                uy >= rim_margin
                and (uy + uh) <= (mask.shape[0] - rim_margin)
                and uh >= min_band_h
            ):
                return None
        return []

    components.sort(key=lambda item: item[1])
    components = self._filter_failure_digit_components(components)
    if components:
        # The percent glyph can leak into the white mask as a tall trailing
        # component.  Preserve the leftmost plausible digit as the height
        # reference and reject only later components outside that glyph band.
        first_height = components[0][4]
        max_trailing_height = max(first_height + 1, int(first_height * 1.45))
        components = [
            component
            for index, component in enumerate(components)
            if index == 0 or component[4] <= max_trailing_height
        ]
        for _ux, uy, _uw, uh in unsplit_wide_boxes:
            for _, _dx, dy, _dw, dh, _ in components:
                if min(uy + uh, dy + dh) - max(uy, dy) >= min(uh, dh) * 0.65:
                    return None
    digits: list[str] = []
    kept_digit_boxes: list[tuple[int, int, int, int]] = []
    previous_digit_component: tuple[int, int, int, int, int, int] | None = None
    max_digit_gap = max(10, int(mask.shape[1] * 0.12))
    kept_labels = {component[0] for component in components} | split_source_labels
    for label in range(1, n_labels):
        if label in kept_labels:
            continue
        x, y, w, h, _ = map(int, stats[label])
        for _, dx, dy, dw, dh, _ in components:
            overlap = min(y + h, dy + dh) - max(y, dy)
            gap = max(x - (dx + dw), dx - (x + w))
            if (dh * 0.5 <= h <= dh * 1.35 and w <= h * 1.25
                    and 0 <= gap <= max_digit_gap
                    and overlap >= min(h, dh) * 0.75):
                # A small/filtered same-band remnant is not proof of absence.
                return None

    # Pre-morphology 1px stroke remnant guard: 2x2 MORPH_OPEN erases 1px-wide
    # occluded vertical strokes at 720p, which must NEVER authorize a suffix/prefix.
    raw_n, _, raw_stats, _ = hooks.cv2.connectedComponentsWithStats(raw_u8, 8)
    for r_lb in range(1, raw_n):
        rx, ry, rw, rh, r_area = map(int, raw_stats[r_lb])
        if rx <= cut49 + 3 or r_area < 7:
            continue
        if any(min(rx + rw, dx + dw) - max(rx, dx) > 0 and min(ry + rh, dy + dh) - max(ry, dy) > 0 for _, dx, dy, dw, dh, _ in components):
            continue
        for _, dx, dy, dw, dh, _ in components:
            overlap = min(ry + rh, dy + dh) - max(ry, dy)
            gap = max(rx - (dx + dw), dx - (rx + rw))
            if (
                dh * 0.50 <= rh <= dh * 1.60
                and rw <= rh * 1.25
                and 0 <= gap <= max_digit_gap
                and overlap >= min(rh, dh) * 0.75
            ):
                return None

    for index, (label, x, y, w, h, area) in enumerate(components):
        digit = self._classify_failure_digit(labels, label, x, y, w, h, area)
        if digit is None:
            if previous_digit_component is not None:
                _, prev_x, prev_y, prev_w, prev_h, _ = previous_digit_component
                overlap = min(y + h, prev_y + prev_h) - max(y, prev_y)
                if (
                    x - (prev_x + prev_w) <= max_digit_gap
                    and overlap >= min(h, prev_h) * 0.75
                ):
                    # A missing later glyph cannot authorize its prefix.
                    # Off-band artwork and distant percent remnants do not
                    # count as an incomplete digit in this number.
                    return None
                break
            if index + 1 < len(components):
                _, next_x, next_y, _, next_h, _ = components[index + 1]
                overlap = min(y + h, next_y + next_h) - max(y, next_y)
                if (next_x - (x + w) <= max_digit_gap
                        and overlap >= min(h, next_h) * 0.75):
                    # A missing leading glyph cannot authorize its suffix.
                    return None
            continue
        if previous_digit_component is not None:
            _, prev_x, _, prev_w, _, _ = previous_digit_component
            if x - (prev_x + prev_w) > max_digit_gap:
                break
        digits.append(digit)
        kept_digit_boxes.append((x, y, w, h))
        previous_digit_component = (label, x, y, w, h, area)
        if len(digits) >= 3:
            break
    if kept_digit_boxes:
        hooks._FAILURE_CTX.last_digit_span = (
            min(bx for bx, _, _, _ in kept_digit_boxes),
            max(bx + bw for bx, _, bw, _ in kept_digit_boxes),
            percent_start,
        )
    else:
        hooks._FAILURE_CTX.last_digit_span = None
    return digits


def _failure_percent_start(hooks, mask: np.ndarray) -> int | None:
    """Find the percent delimiter by two diagonal rings and its slash."""
    contours, hierarchy = hooks.cv2.findContours(
        mask.astype(hooks.np.uint8), hooks.cv2.RETR_CCOMP, hooks.cv2.CHAIN_APPROX_SIMPLE,
    )
    if hierarchy is None:
        return None
    holes = [(index, int(item[3])) for index, item in enumerate(hierarchy[0]) if item[3] >= 0]
    for first, parent_a in holes:
        ax, ay, aw, ah = hooks.cv2.boundingRect(contours[first])
        for second, parent_b in holes:
            bx, by, bw, bh = hooks.cv2.boundingRect(contours[second])
            if parent_a == parent_b or bx <= ax or by <= ay:
                continue
            dx = bx + bw / 2 - ax - aw / 2
            dy = by + bh / 2 - ay - ah / 2
            if dy <= 0 or not 0.75 <= dx / dy <= 2:
                continue
            if not (0.6 <= aw / ah <= 1.7 and 0.6 <= bw / bh <= 1.7
                    and 0.5 <= ah / bh <= 2):
                continue
            x, y, w, h = hooks.cv2.boundingRect(hooks.np.concatenate((contours[parent_a], contours[parent_b])))
            if h < 8 or not 0.75 <= w / h <= 1.5:
                continue
            slash = hooks.np.zeros((h, w), hooks.np.uint8)
            hooks.cv2.line(slash, (round(w * 0.75), 0), (round(w * 0.20), h - 1), 1, 1)
            if mask[y:y+h, x:x+w][slash > 0].mean() >= 0.75:
                return x
    return hooks.find_failure_percent_start_glyph(mask)


def _filter_failure_digit_components(
    components: list[tuple[int, int, int, int, int, int]],
) -> list[tuple[int, int, int, int, int, int]]:
    reference = [
        (h, area)
        for _, _, _, w, h, area in components
        if area / max(w * h, 1) >= 0.45 and w / max(h, 1) <= 1.25
    ]
    if not reference:
        return components
    # Digits are read left to right.  A partially segmented percent glyph
    # can be taller than the actual first digit, so a median over all
    # components can discard that first digit before classification.
    _, _, _, ref_width, ref_height, ref_area = components[0]
    min_height = max(8, int(ref_height * 0.65))
    max_height = max(min_height + 1, int(ref_height * 1.35))
    return [
        item
        for item in components
        if min_height <= item[4] <= max_height
        # Narrow digits (notably 1) contain less ink than a wide neighbour.
        # Compare area at the same width; keep the absolute component gate.
        and item[5] >= max(20, int(ref_area * 0.50 * min(1, item[3] / ref_width)))
    ]


def _classify_failure_digit(
    hooks,
    labels: np.ndarray,
    label: int,
    x: int,
    y: int,
    w: int,
    h: int,
    area: int,
) -> str | None:
    del area
    if h <= 0 or w <= 0:
        return None
    crop = (labels[y : y + h, x : x + w] == label).astype(hooks.np.uint8) * 255
    contrast = getattr(hooks._FAILURE_CTX, "contrast", None)
    gray_patch = (
        contrast[y : y + h, x : x + w]
        if isinstance(contrast, hooks.np.ndarray) and contrast.shape == labels.shape
        else None
    )
    digit, _score = hooks.classify_failure_digit_glyph(crop, gray_patch=gray_patch)
    return digit


def _failure_digit_segments(hooks, crop: np.ndarray) -> dict[str, float]:
    normalized = hooks.cv2.resize(
        (crop > 0).astype(hooks.np.uint8),
        (21, 35),
        interpolation=hooks.cv2.INTER_NEAREST,
    ).astype(bool)
    # A one-pixel raster phase changes a small horizontal cap from three
    # rows to four. Do not count that full-width cap as a vertical stroke
    # (notably the upper-left of 7 or lower-right of 2).
    full_width = normalized.mean(axis=1) >= 0.80
    top_end = 0
    while top_end < 17 and full_width[top_end]:
        top_end += 1
    bottom_start = 35
    while bottom_start > 18 and full_width[bottom_start - 1]:
        bottom_start -= 1
    regions = {
        "top": normalized[0:8, 5:16],
        "middle": normalized[14:22, 5:16],
        "bottom": normalized[27:35, 5:16],
        "upper_left": normalized[max(5, top_end):18, 0:8],
        "upper_right": normalized[max(5, top_end):18, 13:21],
        "lower_left": normalized[17:min(30, bottom_start), 0:8],
        "lower_right": normalized[17:min(30, bottom_start), 13:21],
    }
    return {key: float(value.mean()) for key, value in regions.items()}


def _merge_index_ranges(indices: np.ndarray) -> list[tuple[int, int]]:
    if len(indices) == 0:
        return []
    ranges: list[tuple[int, int]] = []
    start = int(indices[0])
    last = start
    for raw in indices[1:]:
        value = int(raw)
        if value > last + 1:
            ranges.append((start, last))
            start = value
        last = value
    ranges.append((start, last))
    return ranges
