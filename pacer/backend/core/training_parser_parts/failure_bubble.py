"""Locate the selected failure bubble and read its training-tab ROI."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def _detect_failure_rate(
    self,
    img: np.ndarray,
    result: TrainingData,
    *,
    scenario: str | None = None,
    _canonical_720: np.ndarray | None = None,
) -> None:
    """检测失败率（蓝色文字区域存在性）。"""
    if result.failure_rate is not None:
        result.failure_rate_ocr = {
            "status": "accepted",
            "reason": "prepopulated",
            "selected_tab": result.training_type,
            "value": result.failure_rate,
            "attempts": [],
        }
        return

    parsed_rate, saw_rate_bubble, debug = self._detect_failure_rate_bubble(
        img,
        result.training_type,
        scenario=scenario,
        _canonical_720=_canonical_720,
    )
    result.failure_rate_ocr = debug
    if parsed_rate is not None:
        result.failure_rate = parsed_rate
        return
    if saw_rate_bubble:
        return
    return


def _detect_failure_rate_bubble(
    hooks,
    self,
    img: np.ndarray,
    training_type: str,
    *,
    scenario: str | None = None,
    _canonical_720: np.ndarray | None = None,
) -> tuple[int | None, bool, dict[str, Any]]:
    rois = hooks._LARC_FAILURE_RATE_ROIS if scenario == "larc" else hooks._FAILURE_RATE_ROIS
    coordinate_scale = 1
    normalization: dict[str, Any] = {}
    if img.shape[:2] == (2560, 1440):
        img = (
            _canonical_720
            if _canonical_720 is not None and _canonical_720.shape[:2] == (1280, 720)
            else hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
        )
        coordinate_scale = 2
        normalization = {"normalization": {
            "method": "INTER_AREA",
            "source_resolution": [1440, 2560],
            "reader_resolution": [720, 1280],
        }}
    tabs: list[str] = []
    if training_type in rois:
        tabs.append(training_type)
    tabs.extend(tab for tab in rois if tab not in tabs)
    saw_bubble = False
    attempts: list[dict[str, Any]] = []
    for tab in tabs:
        roi, roi_bbox = self._crop_failure_rate_roi_with_bbox(img, tab, rois=rois)
        if roi is None:
            continue
        if scenario == "larc":
            # The blue stat outline/background must not join the blue
            # failure pill. Preserve detector padding above its fixed band.
            roi = roi.copy()
            roi[:max(0, round(img.shape[0] * 930 / 1280) - roi_bbox[1])] = 0
        value, saw, debug = self._read_failure_rate_from_tab_roi(
            roi, dense_blue=scenario == "larc" and tab == "guts"
        )
        attempt = {
            "tab": tab,
            "roi": [value * coordinate_scale for value in roi_bbox],
            "status": debug.get("status"),
            "reason": debug.get("reason"),
            "saw_bubble": saw,
            "value": value,
        }
        bubble_bbox = debug.get("bubble_bbox")
        if isinstance(bubble_bbox, list) and len(bubble_bbox) == 4 and roi_bbox is not None:
            attempt["bubble_roi"] = [
                (roi_bbox[0] + bubble_bbox[0]) * coordinate_scale,
                (roi_bbox[1] + bubble_bbox[1]) * coordinate_scale,
                (roi_bbox[0] + bubble_bbox[2]) * coordinate_scale,
                (roi_bbox[1] + bubble_bbox[3]) * coordinate_scale,
            ]
        palette = debug.get("palette")
        if isinstance(palette, str) and palette:
            attempt["palette"] = palette
        readable_candidates = debug.get("readable_candidates")
        if isinstance(readable_candidates, list):
            attempt["readable_candidates"] = [
                {**candidate, "bubble_bbox": [
                    value * coordinate_scale for value in candidate["bubble_bbox"]
                ]}
                for candidate in readable_candidates
                if isinstance(candidate, dict)
            ]
        attempts.append(attempt)
        saw_bubble = saw_bubble or saw
        if debug.get("reason") == "incomplete_digits":
            return None, saw_bubble, {
                "status": "unreadable", "reason": "incomplete_digits",
                "selected_tab": None, "value": None, "attempts": attempts,
                **normalization,
            }
        if value is not None:
            return value, True, {
                "status": "accepted",
                "reason": "",
                "selected_tab": tab,
                "value": value,
                "attempts": attempts,
                **normalization,
            }
    return None, saw_bubble, {
        "status": "unreadable" if saw_bubble else "missing",
        "reason": "digit_unreadable" if saw_bubble else "no_colored_bubble_detected",
        "selected_tab": None,
        "value": None,
        "attempts": attempts,
        **normalization,
    }


def _crop_failure_rate_roi(hooks, img: np.ndarray, tab: str) -> np.ndarray | None:
    roi, _bbox = hooks.TrainingParser._crop_failure_rate_roi_with_bbox(img, tab)
    return roi


def _crop_failure_rate_roi_with_bbox(
    hooks,
    img: np.ndarray,
    tab: str,
    *,
    rois: dict[str, tuple[float, float, float, float]] | None = None,
) -> tuple[np.ndarray | None, list[int] | None]:
    rel = (rois or hooks._FAILURE_RATE_ROIS).get(tab)
    if rel is None:
        return None, None
    h, w = img.shape[:2]
    x0 = max(0, min(w, int(w * rel[0])))
    y0 = max(0, min(h, int(h * rel[1])))
    x1 = max(0, min(w, int(w * rel[2])))
    y1 = max(0, min(h, int(h * rel[3])))
    if x1 <= x0 or y1 <= y0:
        return None, None
    return img[y0:y1, x0:x1], [x0, y0, x1, y1]


def _read_failure_rate_from_tab_roi(
    hooks,
    self,
    roi: np.ndarray,
    *,
    dense_blue: bool = False,
) -> tuple[int | None, bool, dict[str, Any]]:
    hsv = hooks.cv2.cvtColor(roi, hooks.cv2.COLOR_BGR2HSV)
    orange_mask = (
        (hsv[:, :, 0] >= 3)
        & (hsv[:, :, 0] <= 35)
        # The pill is vivid orange; brown track pixels can share its hue
        # and otherwise merge into its right edge, moving the digit crop.
        & (hsv[:, :, 1] > 180)
        & (hsv[:, :, 2] > 120)
    )
    blue_mask = (
        (hsv[:, :, 0] >= 88)
        & (hsv[:, :, 0] <= 118)
        & (hsv[:, :, 1] > 80)
        & (hsv[:, :, 2] > 120)
    )

    candidates: list[tuple[str, np.ndarray, int, list[int]]] = []
    for palette, background_mask in (("orange", orange_mask), ("blue", blue_mask)):
        bubble, score, bbox = self._crop_failure_rate_bubble_from_mask(
            roi, background_mask,
            row_fill_ratio=0.40 if dense_blue and palette == "blue" else 0.20,
        )
        if bubble is None or score is None or bbox is None:
            continue
        candidates.append((palette, bubble, score, bbox))

    if not candidates:
        crimson_mask = (
            ((hsv[:, :, 0] <= 35) | (hsv[:, :, 0] >= 170))
            & (hsv[:, :, 1] > 165)
            & (hsv[:, :, 2] > 120)
        )
        glow_warm_mask = (
            ((hsv[:, :, 0] <= 38) | (hsv[:, :, 0] >= 145))
            & (hsv[:, :, 1] > 95)
            & (hsv[:, :, 2] > 180)
        )
        for fallback_palette, fallback_mask in (
            ("crimson", crimson_mask),
            ("orange_glow", glow_warm_mask),
        ):
            if not fallback_mask.any():
                continue
            for ratio in (0.20, 0.40):
                bubble, score, bbox = self._crop_failure_rate_bubble_from_mask(
                    roi, fallback_mask, row_fill_ratio=ratio
                )
                if bubble is not None and score is not None and bbox is not None:
                    candidates.append((fallback_palette, bubble, score, bbox))
                    break
            if candidates:
                break

    if not candidates:
        return None, False, {"status": "missing", "reason": "no_colored_bubble_detected"}

    # A training icon can share the orange palette and dominate by area.
    # Read every structurally valid candidate before deciding: palette is
    # useful evidence, never a tie-breaker for conflicting numeric values.
    readable_candidates: list[dict[str, Any]] = []
    for palette, bubble, _score, bbox in sorted(
        candidates,
        key=lambda item: (item[0] != "blue", -item[2]),
    ):
        reading = self._read_failure_rate_digits(bubble)
        if reading.incomplete:
            return None, True, {
                "status": "unreadable", "reason": "incomplete_digits",
                "bubble_bbox": bbox, "palette": palette,
            }
        value = reading.value
        if value is not None:
            if bbox[0] == 0 or bbox[2] == roi.shape[1]:
                # A pill joined to same-colour artwork can reach the ROI
                # edge. Its width is then not a valid text-layout anchor:
                # the left-label crop can delete a whole leading digit.
                return None, True, {
                    "status": "unreadable", "reason": "incomplete_digits",
                    "bubble_bbox": bbox, "palette": palette,
                    "bubble_clipped": True,
                }
            readable_candidates.append(
                {
                    "palette": palette,
                    "value": value,
                    "bubble_bbox": bbox,
                }
            )

    if readable_candidates:
        values = {candidate["value"] for candidate in readable_candidates}
        if len(values) == 1:
            selected = readable_candidates[0]
            return selected["value"], True, {
                "status": "accepted",
                "reason": "",
                "bubble_bbox": selected["bubble_bbox"],
                "palette": selected["palette"],
                "readable_candidates": readable_candidates,
            }
        return None, True, {
            "status": "unreadable",
            "reason": "conflicting_readable_values",
            "readable_candidates": readable_candidates,
        }

    palette, _bubble, _score, bbox = max(candidates, key=lambda item: item[2])
    return None, True, {
        "status": "unreadable",
        "reason": "digit_unreadable",
        "bubble_bbox": bbox,
        "palette": palette,
    }


def _crop_failure_rate_bubble_from_mask(
    hooks,
    self,
    roi: np.ndarray,
    mask: np.ndarray,
    *,
    row_fill_ratio: float = 0.20,
) -> tuple[np.ndarray | None, int | None, list[int] | None]:
    mask_u8 = (mask * 255).astype(hooks.np.uint8)
    mask_u8 = hooks.cv2.morphologyEx(
        mask_u8,
        hooks.cv2.MORPH_CLOSE,
        hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (5, 3)),
    )
    row_counts = (mask_u8 > 0).sum(axis=1)
    row_threshold = max(18, int(roi.shape[1] * row_fill_ratio))
    row_ranges = self._merge_index_ranges(hooks.np.where(row_counts > row_threshold)[0])
    min_height = max(18, int(roi.shape[0] * 0.12))
    min_start = int(roi.shape[0] * 0.10)
    max_start = int(roi.shape[0] * 0.55)
    candidates = [
        (start, end, int(row_counts[start : end + 1].max()))
        for start, end in row_ranges
        if min_start <= start <= max_start and (end - start + 1) >= min_height
    ]
    if not candidates:
        return None, None, None

    best: tuple[int, int, int, int, int] | None = None
    for y0, y1, row_peak in candidates:
        body = mask_u8[y0 : y1 + 1, :] > 0
        col_counts = body.sum(axis=0)
        col_threshold = max(5, int(body.shape[0] * 0.22))
        col_ranges = self._merge_index_ranges(hooks.np.where(col_counts > col_threshold)[0])
        if not col_ranges:
            continue
        x0, x1 = max(col_ranges, key=lambda item: item[1] - item[0])
        width = x1 - x0 + 1
        if width < int(roi.shape[1] * 0.30):
            continue
        height = y1 - y0 + 1
        # Failure-rate bubbles are wide pills.  This rejects the round
        # orange training-card artwork that can share the same palette.
        if width < int(roi.shape[1] * 0.60) or width * 5 < height * 8:
            continue
        score = (y1 - y0 + 1) * width + row_peak * 5 - y0 * 100
        if best is None or score > best[0]:
            best = (score, y0, y1, x0, x1)
    if best is None:
        return None, None, None

    score, y0, y1, x0, x1 = best
    pad = max(4, int(min(roi.shape[:2]) * 0.035))
    bubble_y0 = max(0, y0 - pad)
    bubble_y1 = min(roi.shape[0], y1 + pad + 1)
    bubble_x0 = max(0, x0 - pad)
    bubble_x1 = min(roi.shape[1], x1 + pad + 1)
    bubble = roi[bubble_y0:bubble_y1, bubble_x0:bubble_x1]
    return bubble, score, [bubble_x0, bubble_y0, bubble_x1, bubble_y1]
