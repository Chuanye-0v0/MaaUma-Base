"""Normalize screenshot geometry and locate skill rows."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import cv2
import numpy as np


def _read_image(parser, path: Path) -> np.ndarray:
    image = parser.read_image(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f'cannot read skill acquisition image: {path}')
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f'expected BGR image with three channels: {path}')
    return image


def _normalize_image(parser, image: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
    height, width = image.shape[:2]
    if width < 360 or height < 640:
        raise ValueError(f'skill acquisition image is too small: {width}x{height}')
    scale = (width / parser.REFERENCE_WIDTH, height / parser.REFERENCE_HEIGHT)
    if (width, height) == (parser.REFERENCE_WIDTH, parser.REFERENCE_HEIGHT):
        return (image, scale)
    normalized = cv2.resize(image, (parser.REFERENCE_WIDTH, parser.REFERENCE_HEIGHT), interpolation=cv2.INTER_AREA)
    return (normalized, scale)


def _contiguous_true_segments(mask: np.ndarray, min_length: int) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate(mask.tolist()):
        if value and start is None:
            start = index
        elif not value and start is not None:
            if index - start >= min_length:
                segments.append((start, index - 1))
            start = None
    if start is not None and len(mask) - start >= min_length:
        segments.append((start, len(mask) - 1))
    return segments


def detect_skill_row_boxes(parser, image: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Detect usable row cards in a normalized skill page.

    The current UI uses a stable 165 px card and 20 px gap.  We anchor the
    sequence on the first clean horizontal gap, which also handles a clipped
    row at the top after scrolling.
    """
    return parser._detect_skill_row_layout(image)['usable_boxes']


def _detect_skill_row_layout(parser, image: np.ndarray) -> dict[str, Any]:
    normalized, _scale = parser._normalize_image(image)
    x1, viewport_top, x2, viewport_bottom = parser.LIST_VIEWPORT
    gray = cv2.cvtColor(normalized, cv2.COLOR_BGR2GRAY)
    horizontal_mean = gray[:, x1 + 10:x2 - 20].mean(axis=1)
    right_span = gray[:, 250:x2 - 20]
    right_mean = right_span.mean(axis=1)
    right_std = right_span.std(axis=1)

    gap_mask = horizontal_mean[viewport_top:viewport_bottom] > 254.5
    right_gap_mask = right_mean[viewport_top:viewport_bottom] > 254.5
    gaps = parser._contiguous_true_segments(gap_mask, min_length=10)
    if not gaps:
        # Left-aligned "达成进化条件" / "可进化" badges protrude into the top-left of
        # the inter-row gap (x < 250); check the unobstructed right span next.
        gaps = parser._contiguous_true_segments(right_gap_mask, min_length=10)
    if not gaps:
        for candidate_mask, mean_profile in (
            (gap_mask, horizontal_mean),
            (right_gap_mask, right_mean),
        ):
            short_gaps = parser._contiguous_true_segments(candidate_mask, min_length=5)
            if not short_gaps:
                continue
            core_start, core_end = short_gaps[0]
            search_start = viewport_top + core_end + 1
            search_stop = min(search_start + 25, viewport_bottom)
            dark_boundaries = np.flatnonzero(mean_profile[search_start:search_stop] < 220.0)
            if len(dark_boundaries) > 0:
                gap_end_absolute = search_start + int(dark_boundaries[0]) - 1
                gaps = [(core_start, gap_end_absolute - viewport_top)]
                break
    if not gaps:
        # Lower-half subtle light-gray gradient background (~251.5..254.5) fallback.
        grad_mask = (
            (right_mean[viewport_top:viewport_bottom] > 251.0)
            & (right_std[viewport_top:viewport_bottom] < 1.5)
        )
        for seg_start, seg_end in parser._contiguous_true_segments(grad_mask, min_length=12):
            abs_start = viewport_top + seg_start
            abs_end = viewport_top + seg_end
            if abs_end >= 950:
                continue
            above_slice = right_mean[max(viewport_top, abs_start - 3):abs_start]
            below_slice = right_mean[abs_end + 1:min(viewport_bottom, abs_end + 4)]
            if (len(above_slice) > 0 and float(above_slice.min()) < 215.0
                    and len(below_slice) > 0 and float(below_slice.min()) < 215.0):
                gaps = [(seg_start, seg_end)]
                break
    if not gaps:
        return {'usable_boxes': [], 'top_fragment': None, 'bottom_fragment': None}
    gap_start = viewport_top + gaps[0][0]
    gap_end = viewport_top + gaps[0][1]
    boxes: list[tuple[int, int, int, int]] = []

    upper_rows: list[tuple[int, int, int, int]] = []
    cursor_end = gap_start
    while cursor_end - viewport_top > parser.ROW_HEIGHT + 8:
        r_start = cursor_end - parser.ROW_HEIGHT
        upper_rows.append((x1, r_start, x2, cursor_end))
        cursor_end = r_start - (parser.ROW_STRIDE - parser.ROW_HEIGHT)

    top_partial_height = cursor_end - viewport_top
    top_fragment = (x1, viewport_top, x2, cursor_end) if top_partial_height > 0 else None
    if top_partial_height >= parser.MIN_USABLE_ROW_HEIGHT:
        boxes.append(top_fragment)
    boxes.extend(reversed(upper_rows))

    row_start = gap_end + 1
    bottom_fragment: tuple[int, int, int, int] | None = None
    while row_start < viewport_bottom:
        row_end = min(row_start + parser.ROW_HEIGHT, viewport_bottom)
        candidate = (x1, row_start, x2, row_end)
        if row_end - row_start >= parser.MIN_USABLE_ROW_HEIGHT:
            boxes.append(candidate)
        if row_end - row_start < parser.ROW_HEIGHT:
            bottom_fragment = candidate
        row_start += parser.ROW_STRIDE
    return {'usable_boxes': boxes, 'top_fragment': top_fragment, 'bottom_fragment': bottom_fragment}
