"""Detect row geometry and parse individual skill rows."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def _read_image(facade, path: Path) -> np.ndarray:
    image = facade.cv2.imread(str(path), facade.cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"cannot read skill acquisition image: {path}")
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"expected BGR image with three channels: {path}")
    return image


def _normalize_image(facade, image: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
    height, width = image.shape[:2]
    if width < 360 or height < 640:
        raise ValueError(f"skill acquisition image is too small: {width}x{height}")
    scale = (width / facade.REFERENCE_WIDTH, height / facade.REFERENCE_HEIGHT)
    if (width, height) == (facade.REFERENCE_WIDTH, facade.REFERENCE_HEIGHT):
        return image, scale
    normalized = facade.cv2.resize(
        image,
        (facade.REFERENCE_WIDTH, facade.REFERENCE_HEIGHT),
        interpolation=facade.cv2.INTER_AREA,
    )
    return normalized, scale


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


def detect_skill_row_boxes(facade, image: np.ndarray) -> list[tuple[int, int, int, int]]:
    return facade._detect_skill_row_layout(image)["usable_boxes"]


def _detect_skill_row_layout(facade, image: np.ndarray) -> dict[str, Any]:
    normalized, _scale = facade._normalize_image(image)
    x1, viewport_top, x2, viewport_bottom = facade.LIST_VIEWPORT
    gray = facade.cv2.cvtColor(normalized, facade.cv2.COLOR_BGR2GRAY)
    horizontal_mean = gray[:, x1 + 10 : x2 - 20].mean(axis=1)
    right_span = gray[:, 250 : x2 - 20]
    right_mean = right_span.mean(axis=1)
    right_std = right_span.std(axis=1)

    gap_mask = horizontal_mean[viewport_top:viewport_bottom] > 254.5
    right_gap_mask = right_mean[viewport_top:viewport_bottom] > 254.5
    gaps = facade._contiguous_true_segments(gap_mask, min_length=10)
    if not gaps:
        # Left-aligned "达成进化条件" / "可进化" badges protrude into the top-left of
        # the inter-row gap (x < 250); check the unobstructed right span next.
        gaps = facade._contiguous_true_segments(right_gap_mask, min_length=10)
    if not gaps:
        for candidate_mask, mean_profile in (
            (gap_mask, horizontal_mean),
            (right_gap_mask, right_mean),
        ):
            short_gaps = facade._contiguous_true_segments(candidate_mask, min_length=5)
            if not short_gaps:
                continue
            core_start, core_end = short_gaps[0]
            search_start = viewport_top + core_end + 1
            search_stop = min(search_start + 25, viewport_bottom)
            dark_boundaries = facade.np.flatnonzero(
                mean_profile[search_start:search_stop] < 220.0
            )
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
        for seg_start, seg_end in facade._contiguous_true_segments(grad_mask, min_length=12):
            abs_start = viewport_top + seg_start
            abs_end = viewport_top + seg_end
            if abs_end >= 950:
                continue
            above_slice = right_mean[max(viewport_top, abs_start - 3) : abs_start]
            below_slice = right_mean[abs_end + 1 : min(viewport_bottom, abs_end + 4)]
            if (
                len(above_slice) > 0
                and float(above_slice.min()) < 215.0
                and len(below_slice) > 0
                and float(below_slice.min()) < 215.0
            ):
                gaps = [(seg_start, seg_end)]
                break
    if not gaps:
        return {"usable_boxes": [], "top_fragment": None, "bottom_fragment": None}

    gap_start = viewport_top + gaps[0][0]
    gap_end = viewport_top + gaps[0][1]
    boxes: list[tuple[int, int, int, int]] = []

    upper_rows: list[tuple[int, int, int, int]] = []
    cursor_end = gap_start
    while cursor_end - viewport_top > facade.ROW_HEIGHT + 8:
        r_start = cursor_end - facade.ROW_HEIGHT
        upper_rows.append((x1, r_start, x2, cursor_end))
        cursor_end = r_start - (facade.ROW_STRIDE - facade.ROW_HEIGHT)

    top_partial_height = cursor_end - viewport_top
    top_fragment = (
        (x1, viewport_top, x2, cursor_end) if top_partial_height > 0 else None
    )
    if top_partial_height >= facade.MIN_USABLE_ROW_HEIGHT:
        boxes.append(top_fragment)
    boxes.extend(reversed(upper_rows))

    row_start = gap_end + 1
    bottom_fragment: tuple[int, int, int, int] | None = None
    while row_start < viewport_bottom:
        row_end = min(row_start + facade.ROW_HEIGHT, viewport_bottom)
        candidate = (x1, row_start, x2, row_end)
        if row_end - row_start >= facade.MIN_USABLE_ROW_HEIGHT:
            boxes.append(candidate)
        if row_end - row_start < facade.ROW_HEIGHT:
            bottom_fragment = candidate
        row_start += facade.ROW_STRIDE
    return {
        "usable_boxes": boxes,
        "top_fragment": top_fragment,
        "bottom_fragment": bottom_fragment,
    }


def _green_ratio(facade, roi: np.ndarray) -> float:
    if roi.size == 0:
        return 0.0
    hsv = facade.cv2.cvtColor(roi, facade.cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] >= 35)
        & (hsv[:, :, 0] <= 90)
        & (hsv[:, :, 1] > 100)
        & (hsv[:, :, 2] > 100)
    )
    return float(mask.mean())


def _pink_ratio(facade, roi: np.ndarray) -> float:
    if roi.size == 0:
        return 0.0
    hsv = facade.cv2.cvtColor(roi, facade.cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] >= 145)
        & (hsv[:, :, 0] <= 179)
        & (hsv[:, :, 1] > 100)
        & (hsv[:, :, 2] > 150)
    )
    return float(mask.mean())


def _row_frame(facade, row: np.ndarray, acquired: bool) -> tuple[str, str]:
    if acquired:
        return "unknown", "acquired_gradient"
    height = row.shape[0]
    sample = row[min(100, max(0, height - 20)) : min(145, height), 270:450]
    if sample.size == 0:
        return "unknown", "unknown"
    mean_saturation = float(facade.cv2.cvtColor(sample, facade.cv2.COLOR_BGR2HSV)[:, :, 1].mean())
    if mean_saturation > 50:
        return "gold", "gold"
    return "normal", "normal"


def _perceptual_fingerprint(facade, image: np.ndarray) -> str:
    gray = facade.cv2.cvtColor(image, facade.cv2.COLOR_BGR2GRAY)
    resized = facade.cv2.resize(gray, (32, 16), interpolation=facade.cv2.INTER_AREA)
    binary = resized > float(resized.mean())
    packed = facade.np.packbits(binary.astype(facade.np.uint8)).tobytes()
    return facade.hashlib.sha256(packed).hexdigest()[:24]


def _scaled_bbox(
    bbox: tuple[int, int, int, int], scale: tuple[float, float]
) -> list[int]:
    x1, y1, x2, y2 = bbox
    sx, sy = scale
    return [round(x1 * sx), round(y1 * sy), round(x2 * sx), round(y2 * sy)]


def _parse_row(
    facade,
    normalized: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    source_page: Path,
    page_index: int,
    row_index: int,
    source_scale: tuple[float, float],
    output_dir: Path | None,
    ocr_backend: str,
    runtime: TesseractRuntime | None,
) -> dict[str, Any]:
    x1, y1, x2, y2 = bbox
    row = normalized[y1:y2, x1:x2]
    row_height = row.shape[0]
    top_partial = y1 == facade.LIST_VIEWPORT[1] and row_height < facade.ROW_HEIGHT
    name_crop = row[0 : min(50, row_height), 100:470]
    description_crop = (
        row[0:row_height, 100:470]
        if top_partial
        else row[45 : min(132, row_height), 100:470]
    )
    name_result = (
        {"text": None, "confidence": 0.0, "accepted": False, "candidates": []}
        if top_partial
        else facade._read_name(name_crop, ocr_backend, runtime)
    )
    description_result = facade._read_description(description_crop, ocr_backend, runtime)

    acquired = facade._pink_ratio(row[:, 490:650]) > 0.01
    plus_available = (not acquired) and facade._green_ratio(row[:, 590:650]) > 0.01
    cost = None if acquired else facade._read_cost(
        row, top_partial=top_partial, runtime=runtime
    )
    hint_level, discount_percent, hint_ocr_raw = facade._read_hint(row, runtime=runtime)
    rarity, frame = facade._row_frame(row, acquired)
    minus_state = (
        "not_applicable"
        if acquired
        else ("available" if facade._green_ratio(row[:, 465:525]) > 0.01 else "disabled")
    )

    icon_crop_relative: str | None = None
    icon = row[35 : min(125, row_height), 12:98]
    if output_dir is not None and icon.size:
        icon_dir = output_dir / "icons"
        icon_dir.mkdir(parents=True, exist_ok=True)
        icon_name = f"page_{page_index:02d}_row_{row_index:02d}_icon.png"
        icon_path = icon_dir / icon_name
        if not facade.cv2.imwrite(str(icon_path), icon):
            raise OSError(f"failed to write icon crop: {icon_path}")
        icon_crop_relative = str(facade.Path("icons") / icon_name).replace("\\", "/")

    unknown_reason: list[str] = []
    if ocr_backend == "none":
        unknown_reason.extend(["name_ocr_unavailable", "description_ocr_unavailable"])
    else:
        if top_partial:
            unknown_reason.append("name_not_visible_in_top_partial")
        elif name_result["text"] is None:
            unknown_reason.append(
                "name_low_confidence_requires_review"
                if name_result["candidates"]
                else "name_ocr_empty"
            )
        elif name_result["confidence"] < 0.75:
            unknown_reason.append("name_low_confidence_requires_review")
        if description_result["text"] is None:
            unknown_reason.append("description_ocr_empty")
        elif description_result["confidence"] < 0.6:
            unknown_reason.append("description_low_confidence_requires_review")
    if not acquired and cost is None:
        unknown_reason.append("cost_unreadable")
    if rarity == "unknown":
        unknown_reason.append("rarity_acquired_frame_ambiguous")
    if row_height < facade.ROW_HEIGHT:
        unknown_reason.append("row_partially_visible")

    effective_name_confidence = (
        name_result["confidence"] if name_result["accepted"] else 0.0
    )
    field_confidences = [0.95, effective_name_confidence, description_result["confidence"]]
    if acquired or cost is not None:
        field_confidences.append(0.95)
    if hint_level is not None:
        field_confidences.append(0.9)
    confidence = round(sum(field_confidences) / len(field_confidences), 4)
    scaled_bbox = facade._scaled_bbox(bbox, source_scale)
    evidence = {
        "source_page": str(source_page),
        "page_index": page_index,
        "row_index": row_index,
        "row_bbox": scaled_bbox,
        "normalized_row_bbox": list(bbox),
        "icon_crop": icon_crop_relative,
        "name_ocr_candidates": name_result["candidates"],
        "description_ocr_raw": description_result["raw"],
        "hint_ocr_raw": hint_ocr_raw,
    }
    return {
        "name": name_result["text"],
        "description": description_result["text"],
        "rarity": rarity,
        "frame": frame,
        "acquired": acquired,
        "hint_level": hint_level,
        "discount_percent": discount_percent,
        "cost": cost,
        "plus_available": plus_available,
        "minus_state": minus_state,
        "icon_crop": icon_crop_relative,
        "source_pages": [str(source_page)],
        "source_evidence": [evidence],
        "confidence": confidence,
        "field_confidence": {
            "structure": 0.95,
            "name": round(effective_name_confidence, 4),
            "description": description_result["confidence"],
            "cost": 0.95 if acquired or cost is not None else 0.0,
            "hint": 0.9 if hint_level is not None else None,
        },
        "unknown_reason": unknown_reason,
        "row_fingerprint": facade._perceptual_fingerprint(row),
        "ocr_raw": {
            "name_candidates": name_result["candidates"],
            "description": description_result["raw"],
            "hint": hint_ocr_raw,
        },
    }
