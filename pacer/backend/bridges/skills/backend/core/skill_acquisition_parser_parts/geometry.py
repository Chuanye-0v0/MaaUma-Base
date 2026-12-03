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
    # Skip x1..x1+130 (x=30..160) where protruding "达成进化条件" badges sit in the inter-row gap.
    horizontal_mean = gray[:, x1 + 130:x2 - 20].mean(axis=1)
    gap_mask = horizontal_mean[viewport_top:viewport_bottom] > 254.5
    gaps = parser._contiguous_true_segments(gap_mask, min_length=10)
    if not gaps:
        short_gaps = parser._contiguous_true_segments(gap_mask, min_length=5)
        if not short_gaps:
            return {'usable_boxes': [], 'top_fragment': None, 'bottom_fragment': None}
        core_start, core_end = short_gaps[0]
        search_start = viewport_top + core_end + 1
        search_stop = min(search_start + 25, viewport_bottom)
        dark_boundaries = np.flatnonzero(horizontal_mean[search_start:search_stop] < 220.0)
        if len(dark_boundaries) == 0:
            return {'usable_boxes': [], 'top_fragment': None, 'bottom_fragment': None}
        gap_end_absolute = search_start + int(dark_boundaries[0]) - 1
        gaps = [(core_start, gap_end_absolute - viewport_top)]
    gap_start = viewport_top + gaps[0][0]
    gap_end = viewport_top + gaps[0][1]
    boxes: list[tuple[int, int, int, int]] = []
    top_partial_height = gap_start - viewport_top
    top_fragment = (x1, viewport_top, x2, gap_start) if top_partial_height > 0 else None
    if top_partial_height >= parser.MIN_USABLE_ROW_HEIGHT:
        boxes.append(top_fragment)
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
