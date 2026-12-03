"""Detect blocking race-entry, race-hub and settings overlays."""
from __future__ import annotations

from typing import Any

import numpy as np


def _check_race_entry_overlay(
    facade,
    img: np.ndarray, *, hsv: np.ndarray | None = None
) -> dict[str, Any]:
    src_hsv = hsv if (hsv is not None and hsv.ndim == 3 and hsv.shape[2] == 3) else None
    height, width = (src_hsv.shape[:2] if src_hsv is not None else img.shape[:2])
    coord_scale = 2 if (width, height) == (720, 1280) else 1
    x1, x2 = int(width * 0.45), int(width * 0.90)
    y1, y2 = int(height * 0.72), int(height * 0.92)
    if src_hsv is not None:
        roi = src_hsv[y1:y2, x1:x2]
        if roi.size == 0:
            return {
                "bbox_xyxy": [x1 * coord_scale, y1 * coord_scale, x2 * coord_scale, y2 * coord_scale],
                "pink_ratio": 0.0,
                "red_ratio": 0.0,
                "white_ratio": 0.0,
                "present": False,
            }
    else:
        bgr_roi = img[y1:y2, x1:x2]
        if bgr_roi.size == 0:
            return {
                "bbox_xyxy": [x1 * coord_scale, y1 * coord_scale, x2 * coord_scale, y2 * coord_scale],
                "pink_ratio": 0.0,
                "red_ratio": 0.0,
                "white_ratio": 0.0,
                "present": False,
            }
        roi = facade.cv2.cvtColor(bgr_roi, facade.cv2.COLOR_BGR2HSV)
    pink = float(
        facade.np.mean(
            (roi[:, :, 0] >= 145)
            & (roi[:, :, 0] <= 175)
            & (roi[:, :, 1] > 70)
            & (roi[:, :, 2] > 100)
        )
    )
    red = float(
        facade.np.mean(
            (((roi[:, :, 0] <= 8) | (roi[:, :, 0] >= 170)))
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 100)
        )
    )
    white = float(facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 180)))
    if src_hsv is not None:
        title_slice = src_hsv[int(height * 0.07):int(height * 0.28), int(width * 0.15):int(width * 0.85)]
        title = title_slice if title_slice.size else facade.np.zeros((1, 1, 3), dtype=facade.np.uint8)
    else:
        title_bgr = img[int(height * 0.07):int(height * 0.28), int(width * 0.15):int(width * 0.85)]
        title = facade.cv2.cvtColor(title_bgr, facade.cv2.COLOR_BGR2HSV) if title_bgr.size else facade.np.zeros((1, 1, 3), dtype=facade.np.uint8)
    title_pale_green = float(
        facade.np.mean(
            (title[:, :, 0] >= 35)
            & (title[:, :, 0] <= 85)
            & (title[:, :, 1] > 20)
            & (title[:, :, 1] < 110)
            & (title[:, :, 2] > 150)
        )
    )
    title_dark = float(facade.np.mean(title[:, :, 2] < 80))
    present = (
        pink >= 0.08
        and red >= 0.12
        and white >= 0.30
        and title_pale_green >= 0.05
        and title_dark >= 0.05
    )
    return {
        "bbox_xyxy": [x1 * coord_scale, y1 * coord_scale, x2 * coord_scale, y2 * coord_scale],
        "pink_ratio": round(pink, 4),
        "red_ratio": round(red, 4),
        "white_ratio": round(white, 4),
        "title_pale_green_ratio": round(title_pale_green, 4),
        "title_dark_ratio": round(title_dark, 4),
        "present": bool(present),
    }


def _check_race_hub_overlay(
    facade,
    img: np.ndarray, *, hsv: np.ndarray | None = None
) -> dict[str, Any]:
    src_hsv = hsv if (hsv is not None and hsv.ndim == 3 and hsv.shape[2] == 3) else None
    height, width = (src_hsv.shape[:2] if src_hsv is not None else img.shape[:2])

    def crop_hsv(region: tuple[float, float, float, float]) -> np.ndarray | None:
        x0, x1, y0, y1 = region
        if src_hsv is not None:
            sub = src_hsv[int(height * y0): int(height * y1), int(width * x0): int(width * x1)]
            return sub if sub.size else None
        sub = img[int(height * y0): int(height * y1), int(width * x0): int(width * x1)]
        if sub.size == 0:
            return None
        return facade.cv2.cvtColor(sub, facade.cv2.COLOR_BGR2HSV)

    title_hsv = crop_hsv((0.15, 0.90, 0.08, 0.30))
    left_hsv = crop_hsv((0.04, 0.48, 0.78, 0.90))
    right_hsv = crop_hsv((0.48, 0.96, 0.76, 0.91))

    title_blue = 0.0 if title_hsv is None else float(facade.np.mean((title_hsv[:, :, 0] >= 85) & (title_hsv[:, :, 0] <= 130) & (title_hsv[:, :, 1] > 40) & (title_hsv[:, :, 2] > 80)))
    title_gold = 0.0 if title_hsv is None else float(facade.np.mean((title_hsv[:, :, 0] >= 15) & (title_hsv[:, :, 0] <= 35) & (title_hsv[:, :, 1] > 60) & (title_hsv[:, :, 2] > 120)))
    title_white = 0.0 if title_hsv is None else float(facade.np.mean((title_hsv[:, :, 1] < 60) & (title_hsv[:, :, 2] > 175)))
    left_white = 0.0 if left_hsv is None else float(facade.np.mean((left_hsv[:, :, 1] < 60) & (left_hsv[:, :, 2] > 175)))
    left_green = 0.0 if left_hsv is None else float(facade.np.mean((left_hsv[:, :, 0] >= 38) & (left_hsv[:, :, 0] <= 92) & (left_hsv[:, :, 1] > 70) & (left_hsv[:, :, 2] > 80)))
    right_pink = 0.0 if right_hsv is None else float(facade.np.mean((right_hsv[:, :, 0] >= 140) & (right_hsv[:, :, 0] <= 175) & (right_hsv[:, :, 1] > 60) & (right_hsv[:, :, 2] > 100)))
    right_gold = 0.0 if right_hsv is None else float(facade.np.mean((right_hsv[:, :, 0] >= 15) & (right_hsv[:, :, 0] <= 35) & (right_hsv[:, :, 1] > 60) & (right_hsv[:, :, 2] > 120)))

    present = (
        title_blue > 0.45
        and title_gold > 0.04
        and title_white < 0.18
        and left_white > 0.35
        and left_green > 0.08
    )
    return {
        "title_blue_ratio": round(title_blue, 4),
        "title_gold_ratio": round(title_gold, 4),
        "title_white_ratio": round(title_white, 4),
        "left_white_ratio": round(left_white, 4),
        "left_green_ratio": round(left_green, 4),
        "right_pink_ratio": round(right_pink, 4),
        "right_gold_ratio": round(right_gold, 4),
        "present": bool(present),
    }


def _check_settings_overlay(
    facade,
    img: np.ndarray, *, hsv: np.ndarray | None = None
) -> dict[str, Any]:
    src_hsv = hsv if (hsv is not None and hsv.ndim == 3 and hsv.shape[2] == 3) else facade.cv2.cvtColor(img, facade.cv2.COLOR_BGR2HSV)
    height, width = src_hsv.shape[:2]

    def ratio(
        region: tuple[float, float, float, float],
        kind: str,
    ) -> float:
        x0, x1, y0, y1 = region
        roi = src_hsv[int(height * y0): int(height * y1), int(width * x0): int(width * x1)]
        if roi.size == 0:
            return 0.0
        if kind == "green":
            return float(facade.np.mean((roi[:, :, 0] >= 38) & (roi[:, :, 0] <= 92) & (roi[:, :, 1] > 70) & (roi[:, :, 2] > 80)))
        if kind == "white":
            return float(facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 175)))
        return float(facade.np.mean((roi[:, :, 0] >= 125) & (roi[:, :, 0] <= 155) & (roi[:, :, 1] > 20) & (roi[:, :, 2] > 80)))

    top_header = (0.02, 0.98, 0.02, 0.095)
    left_bottom = (0.08, 0.48, 0.895, 0.965)
    right_bottom = (0.52, 0.92, 0.895, 0.965)
    center_panel = (0.05, 0.95, 0.10, 0.88)
    right_scrollbar = (0.965, 0.985, 0.10, 0.88)

    top_green = ratio(top_header, "green")
    top_white = ratio(top_header, "white")
    left_white = ratio(left_bottom, "white")
    left_green = ratio(left_bottom, "green")
    right_green = ratio(right_bottom, "green")
    right_white = ratio(right_bottom, "white")
    center_white = ratio(center_panel, "white")
    scrollbar_purple = ratio(right_scrollbar, "purple")

    present = (
        top_green > 0.45
        and top_white < 0.40
        and left_white > 0.65
        and left_green < 0.15
        and right_green > 0.45
        and right_white > 0.08
        and center_white > 0.65
        and scrollbar_purple > 0.04
    )
    return {
        "top_green_ratio": round(top_green, 4),
        "top_white_ratio": round(top_white, 4),
        "left_white_ratio": round(left_white, 4),
        "left_green_ratio": round(left_green, 4),
        "right_green_ratio": round(right_green, 4),
        "right_white_ratio": round(right_white, 4),
        "center_white_ratio": round(center_white, 4),
        "scrollbar_purple_ratio": round(scrollbar_purple, 4),
        "present": bool(present),
    }
