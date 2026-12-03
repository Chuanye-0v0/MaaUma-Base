"""Detect avatar circles and bond bars in the support lane."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.support_slot_recognizer import _BarCandidate, _CircleCandidate


def compute_roi(hooks, width: int, height: int) -> tuple[int, int, int, int]:
    sx = width / hooks.REF_W
    sy = height / hooks.REF_H
    return (
        int(hooks.ROI_X1 * sx),
        int(hooks.ROI_Y1 * sy),
        int(hooks.ROI_X2 * sx),
        int(hooks.ROI_Y2 * sy),
    )


def _detect_avatar_candidates(hooks, self, roi_image: np.ndarray) -> list[_CircleCandidate]:
    gray = hooks.cv2.cvtColor(roi_image, hooks.cv2.COLOR_BGR2GRAY)
    gray = hooks.cv2.medianBlur(gray, 5)
    scale = roi_image.shape[1] / 320.0
    slot_scale = roi_image.shape[1] / 160.0
    circles = hooks.cv2.HoughCircles(
        gray,
        hooks.cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(26, int(52 * scale)),
        param1=80,
        param2=24,
        minRadius=max(14, int(36 * scale)),
        maxRadius=max(24, int(76 * scale)),
    )
    if circles is None:
        return []

    max_y = int(roi_image.shape[0] * 0.86)
    candidates: list[_CircleCandidate] = []
    for raw in hooks.np.round(circles[0]).astype(int):
        cx, cy, r = (int(raw[0]), int(raw[1]), int(raw[2]))
        if cx < int(roi_image.shape[1] * 0.34):
            continue
        if cy < int(max(48, 70 * scale)) or cy > max_y:
            continue
        band_score = self._band_score(roi_image, cx, cy, r)
        candidates.append(hooks._CircleCandidate(cx=cx, cy=cy, r=r, band_score=band_score))

    candidates.sort(key=lambda item: item.cy)
    upper_limit = int(roi_image.shape[0] * 0.53)
    upper_candidates = [
        candidate for candidate in candidates
        if candidate.cy <= upper_limit
    ]
    lower = [
        candidate for candidate in candidates
        if candidate.cy > upper_limit
    ]
    deduped: list[_CircleCandidate] = []
    y_gap = int(max(58, 58 * slot_scale))
    for candidate in upper_candidates:
        if deduped and abs(candidate.cy - deduped[-1].cy) < y_gap and abs(candidate.cx - deduped[-1].cx) < y_gap:
            candidate_score = (
                candidate.r,
                candidate.cx,
                candidate.band_score,
            )
            current_score = (
                deduped[-1].r,
                deduped[-1].cx,
                deduped[-1].band_score,
            )
            if candidate_score > current_score:
                deduped[-1] = candidate
            continue
        deduped.append(candidate)
    upper = deduped
    if len(upper) < 3:
        return upper

    # Lower roster slots are admitted only as a continuation of an
    # already-observed three-slot vertical lattice.  This recovers real
    # fourth/fifth portraits without reopening the broad lower-panel
    # circle false positives that motivated the old hard cutoff.
    recent_centers = [candidate.cy for candidate in upper[-3:]]
    spacings = hooks.np.diff(hooks.np.asarray(recent_centers, dtype=hooks.np.float32))
    expected_spacing = float(hooks.np.median(spacings))
    if not (
        80.0 * slot_scale
        <= expected_spacing
        <= 145.0 * slot_scale
        and float(hooks.np.max(hooks.np.abs(spacings - expected_spacing)))
        <= 18.0 * slot_scale
    ):
        return upper
    roster_x = float(hooks.np.median([candidate.cx for candidate in upper[-3:]]))
    admitted = list(upper)
    next_y = admitted[-1].cy + expected_spacing
    remaining = list(lower)
    for _ in range(2):
        eligible = [
            candidate
            for candidate in remaining
            if candidate.band_score >= 0.42
            and abs(candidate.cx - roster_x) <= 40.0 * slot_scale
            and abs(candidate.cy - next_y) <= 32.0 * slot_scale
            and self._portrait_visual_evidence(
                roi_image,
                [
                    max(0, candidate.cx - candidate.r),
                    max(0, candidate.cy - candidate.r),
                    min(roi_image.shape[1], candidate.cx + candidate.r),
                    min(roi_image.shape[0], candidate.cy + candidate.r),
                ],
            )["accepted"]
        ]
        if not eligible:
            break
        candidate = min(
            eligible,
            key=lambda item: (
                abs(item.cy - next_y),
                -item.band_score,
                -item.r,
            ),
        )
        admitted.append(candidate)
        remaining = [
            item
            for item in remaining
            if abs(item.cy - candidate.cy) > 32.0 * slot_scale
        ]
        next_y = candidate.cy + expected_spacing
    return admitted


def _detect_bond_bars(hooks, self, roi_image: np.ndarray) -> list[_BarCandidate]:
    search_h = int(min(roi_image.shape[0], roi_image.shape[0] * 0.58))
    x_start = int(roi_image.shape[1] * 0.16)
    x_end = int(roi_image.shape[1] * 0.94)
    region = roi_image[:search_h, x_start:x_end]
    gray = hooks.cv2.cvtColor(region, hooks.cv2.COLOR_BGR2GRAY)
    hsv = hooks.cv2.cvtColor(region, hooks.cv2.COLOR_BGR2HSV)
    mask = (((gray < 210) & (hsv[:, :, 1] > 20)) | (gray < 120)).astype(hooks.np.uint8) * 255
    kernel = hooks.cv2.getStructuringElement(
        hooks.cv2.MORPH_RECT,
        (max(15, int(roi_image.shape[1] * 0.16)), max(3, int(roi_image.shape[1] * 0.02))),
    )
    opened = hooks.cv2.morphologyEx(mask, hooks.cv2.MORPH_OPEN, kernel)
    count, _, stats, _ = hooks.cv2.connectedComponentsWithStats(opened, 8)
    bars: list[_BarCandidate] = []
    for index in range(1, count):
        x, y, w, h, area = [int(v) for v in stats[index]]
        if w < int(roi_image.shape[1] * 0.22) or w > int(roi_image.shape[1] * 0.62):
            continue
        if h < max(6, int(roi_image.shape[1] * 0.035)) or h > max(22, int(roi_image.shape[1] * 0.16)):
            continue
        if y < int(roi_image.shape[0] * 0.17) or y > int(roi_image.shape[0] * 0.52):
            continue
        bars.append(
            hooks._BarCandidate(
                x1=x + x_start,
                y1=y,
                x2=x + x_start + w,
                y2=y + h,
                width=w,
                area=area,
            )
        )

    bars.sort(key=lambda item: item.y1)
    deduped: list[_BarCandidate] = []
    slot_scale = roi_image.shape[1] / 160.0
    y_gap = int(max(44, 52 * slot_scale))
    for bar in bars:
        if deduped and abs(bar.y1 - deduped[-1].y1) < y_gap:
            if bar.area > deduped[-1].area:
                deduped[-1] = bar
            continue
        deduped.append(bar)
    return deduped


def _infer_bond_bar(hooks, self, roi_image: np.ndarray, circle: _CircleCandidate) -> _BarCandidate:
    y1 = min(roi_image.shape[0] - 1, circle.cy + circle.r + 2)
    y2 = min(roi_image.shape[0], y1 + max(8, int(circle.r * 0.42)))
    x1 = max(0, circle.cx - circle.r - 10)
    x2 = min(roi_image.shape[1], circle.cx + circle.r + 12)
    return hooks._BarCandidate(x1=x1, y1=y1, x2=x2, y2=y2, width=x2 - x1, area=(x2 - x1) * max(1, y2 - y1))


def _summarize_bond_bar(hooks, self, roi_image: np.ndarray, bar: _BarCandidate) -> dict[str, Any]:
    x1, y1, x2, y2 = bar.x1, bar.y1, bar.x2, bar.y2
    patch = roi_image[max(0, y1):min(roi_image.shape[0], y2), max(0, x1):min(roi_image.shape[1], x2)]
    if patch.size == 0:
        return {
            "bbox": [x1, y1, x2, y2],
            "status": "unknown",
            "ratio": 0.0,
            "color_class": "unknown",
            "confidence": 0.0,
        }
    hsv = hooks.cv2.cvtColor(patch, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(patch, hooks.cv2.COLOR_BGR2GRAY)
    colored = ((hsv[:, :, 1] > 45) & (hsv[:, :, 2] > 70)).mean()
    bright = ((hsv[:, :, 1] > 60) & (hsv[:, :, 2] > 185)).mean()
    if bright > 0.55 and colored > 0.35:
        status = "friendship"
        color_class = "bright_colored"
        confidence = min(0.99, 0.65 + (bright - 0.55) + (colored - 0.35))
    elif colored > 0.42:
        status = "high"
        color_class = "colored"
        confidence = min(0.9, 0.55 + (colored - 0.42))
    elif colored > 0.22:
        status = "medium"
        color_class = "colored"
        confidence = min(0.8, 0.45 + (colored - 0.22))
    elif (gray < 215).mean() > 0.18:
        status = "low"
        color_class = "dark_or_desaturated"
        confidence = 0.35
    else:
        status = "unknown"
        color_class = "desaturated"
        confidence = 0.0
    provisional_status = status
    if confidence < 0.6:
        status = "unknown"
    return {
        "bbox": [x1, y1, x2, y2],
        "status": status,
        "provisional_status": provisional_status,
        "ratio": round(float(colored), 3),
        "color_class": color_class,
        "confidence": round(float(confidence), 3),
    }


def _is_header_band_circle(roi_image: np.ndarray, circle: _CircleCandidate) -> bool:
    return circle.cy < int(roi_image.shape[0] * 0.22)


def _map_bbox_to_original(
    bbox_roi: list[int],
    roi: tuple[int, int, int, int],
) -> list[int]:
    return [
        int(bbox_roi[0] + roi[0]),
        int(bbox_roi[1] + roi[1]),
        int(bbox_roi[2] + roi[0]),
        int(bbox_roi[3] + roi[1]),
    ]
