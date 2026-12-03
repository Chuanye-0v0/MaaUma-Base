"""Measure the option, attribute and failure-rate regions."""
from __future__ import annotations

from typing import Any

import numpy as np


def _check_training_option_rois(facade, img: np.ndarray) -> dict[str, Any]:
    from scripts.extract_training_option_rois import compute_training_option_rois

    # Build from dimensions using the existing read-only ROI extractor, but
    # classify actual image content locally so fixed coordinates alone are
    # not sufficient for acceptance.
    roi_result = compute_training_option_rois(
        img.shape[1],
        img.shape[0],
        "umamusume_1440x2560_v1",
    )

    rois: dict[str, list[int]] = {}
    checks: dict[str, dict[str, Any]] = {}
    all_present = not roi_result.get("errors") and len(roi_result.get("training_options", [])) == 5
    hsv = facade.cv2.cvtColor(img, facade.cv2.COLOR_BGR2HSV)

    for opt in roi_result.get("training_options", []):
        option_id = opt.get("option_id")
        bbox = opt.get("bbox_xyxy")
        if option_id not in facade.TRAINING_TABS or not isinstance(bbox, list) or len(bbox) != 4:
            all_present = False
            continue
        x1, y1, x2, y2 = [int(v) for v in bbox]
        rois[option_id] = [x1, y1, x2, y2]
        roi = hsv[y1:y2, x1:x2]
        if roi.size == 0:
            present = False
            green_ratio = 0.0
            white_ratio = 0.0
            saturated_bright_ratio = 0.0
        else:
            green_ratio = float(
                facade.np.mean(
                    (roi[:, :, 0] >= 38)
                    & (roi[:, :, 0] <= 92)
                    & (roi[:, :, 1] > 70)
                    & (roi[:, :, 2] > 80)
                )
            )
            white_ratio = float(facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 180)))
            saturated_bright_ratio = float(facade.np.mean((roi[:, :, 1] > 70) & (roi[:, :, 2] > 80)))
            # Some late-game training buttons render with a denser colored
            # icon stack and slightly less white fill (turn061 power:
            # 0.0727).  Keep the saturated-button structure mandatory,
            # but allow that observed white-fill floor.
            present = green_ratio > 0.08 or (
                white_ratio >= 0.07
                and saturated_bright_ratio >= 0.45
            ) or (
                # Dense late-game icons can replace much of the white
                # button fill, while still retaining white glyph strokes
                # over a strongly saturated circular control.
                white_ratio >= 0.04
                and saturated_bright_ratio >= 0.80
            )
        checks[option_id] = {
            "bbox_xyxy": [x1, y1, x2, y2],
            "green_ratio": round(green_ratio, 4),
            "white_ratio": round(white_ratio, 4),
            "saturated_bright_ratio": round(saturated_bright_ratio, 4),
            "present": present,
        }
        if not present:
            all_present = False

    missing = [tab for tab in facade.TRAINING_TABS if tab not in rois]
    if missing:
        all_present = False

    strong_green_count = sum(
        1 for check in checks.values() if float(check.get("green_ratio", 0.0)) > 0.80
    )
    if strong_green_count >= 3:
        all_present = False

    return {
        "schema_errors": roi_result.get("errors", []),
        "schema_warnings": roi_result.get("warnings", []),
        "rois": rois,
        "checks": checks,
        "missing": missing,
        "strong_green_count": strong_green_count,
        "all_present": bool(all_present),
    }


def _check_attribute_panel(
    facade,
    checker, img: np.ndarray, *, hsv: np.ndarray | None = None
) -> dict[str, Any]:
    is_720p = (
        (hsv is not None and hsv.shape[:2] == (1280, 720))
        or img.shape[:2] == (1280, 720)
    )
    if is_720p:
        band_hsv = (
            hsv[740:890, :703]
            if (hsv is not None and hsv.shape[:2] == (1280, 720))
            else facade.cv2.cvtColor(img[740:890, :703], facade.cv2.COLOR_BGR2HSV)
        )
        legacy_roi = band_hsv[0:90, 22:703]
        header = band_hsv[80:110, 22:703]
        values = band_hsv[110:150, 22:703]
        edges = (22, 135, 253, 371, 490, 598, 703)
        label_band = band_hsv[90:110]
        cell_top, cell_bottom = 110, 150
        rank_pad, cell_right_pad = 35, 2
    else:
        if img.shape[1] < 1405 or img.shape[0] < 1780:
            return {"present": False, "reason": "image_too_small"}
        band_hsv = facade.cv2.cvtColor(img[1480:1780, :1405], facade.cv2.COLOR_BGR2HSV)
        legacy_roi = band_hsv[0:180, 45:1405]
        header = band_hsv[160:220, 45:1405]
        values = band_hsv[220:300, 45:1405]
        edges = (45, 270, 506, 742, 979, 1196, 1405)
        label_band = band_hsv[180:220]
        cell_top, cell_bottom = 220, 300
        rank_pad, cell_right_pad = 70, 5
    legacy_blue = float(
        facade.np.mean(
            (legacy_roi[:, :, 0] >= 85)
            & (legacy_roi[:, :, 0] <= 130)
            & (legacy_roi[:, :, 1] > 40)
            & (legacy_roi[:, :, 2] > 80)
        )
    )
    legacy_white = float(
        facade.np.mean((legacy_roi[:, :, 1] < 70) & (legacy_roi[:, :, 2] > 170))
    )
    legacy_orange = float(
        facade.np.mean(
            (legacy_roi[:, :, 0] >= 5)
            & (legacy_roi[:, :, 0] <= 32)
            & (legacy_roi[:, :, 1] > 60)
            & (legacy_roi[:, :, 2] > 100)
        )
    )
    legacy_signal_present = (
        (
            (legacy_blue > 0.03 and legacy_white > 0.12)
            or (legacy_orange > 0.04 and legacy_white > 0.12)
        )
        and not (legacy_blue > 0.75 and legacy_orange < 0.05)
    )

    header_pink = float(
        facade.np.mean(
            (header[:, :, 0] >= 145)
            & (header[:, :, 0] <= 175)
            & (header[:, :, 1] > 60)
            & (header[:, :, 2] > 100)
        )
    )
    header_white = float(
        facade.np.mean((header[:, :, 1] < 70) & (header[:, :, 2] > 170))
    )
    label_cells: list[dict[str, float]] = []
    label_cells_present = False
    if checker.scenario == "larc":
        # Floating training gains can overlap the upper header strip.
        # Read each actual label cell so a blank cell cannot borrow its
        # neighbours' labels, and pair this fallback with numeric readiness.
        for left, right in zip(edges, edges[1:]):
            cell = label_band[:, left:right]
            label_cells.append({
                "white_ratio": float(facade.np.mean((cell[:, :, 1] < 70) & (cell[:, :, 2] > 170))),
                "saturated_ratio": float(facade.np.mean((cell[:, :, 1] > 60) & (cell[:, :, 2] > 100))),
            })
        label_cells_present = all(cell["white_ratio"] >= .12 and cell["saturated_ratio"] >= .45
                                  for cell in label_cells)
    header_blue = float(
        facade.np.mean(
            (header[:, :, 0] >= 85)
            & (header[:, :, 0] <= 130)
            & (header[:, :, 1] > 40)
            & (header[:, :, 2] > 80)
        )
    )
    header_yellow = float(
        facade.np.mean(
            (header[:, :, 0] >= 15)
            & (header[:, :, 0] <= 38)
            & (header[:, :, 1] > 60)
            & (header[:, :, 2] > 100)
        )
    )
    header_saturated = float(facade.np.mean(
        (header[:, :, 1] > 60) & (header[:, :, 2] > 100)
    ))
    values_blue = float(
        facade.np.mean(
            (values[:, :, 0] >= 85)
            & (values[:, :, 0] <= 130)
            & (values[:, :, 1] > 40)
            & (values[:, :, 2] > 80)
        )
    )
    values_white = float(
        facade.np.mean((values[:, :, 1] < 70) & (values[:, :, 2] > 170))
    )
    numeric_cells_white = values_white
    numeric_cells_loaded = False
    if checker.scenario == "larc":
        # Rank badges (SS/A/etc.) may be large and gold. Locate the six
        # numeric cells without counting their left-hand rank artwork as
        # missing white panel background.
        cells = [band_hsv[cell_top:cell_bottom, edges[index] + (rank_pad if index < 5 else 0):edges[index + 1] - cell_right_pad]
                 for index in range(6)]
        numeric_cells_white = float(facade.np.mean([facade.np.mean((cell[:, :, 1] < 70) &
            (cell[:, :, 2] > 170)) for cell in cells]))
        numeric_cells_loaded = all(
            float(facade.np.mean((cell[:, :, 1] < 70) & (cell[:, :, 2] > 170))) >= .50
            and float(facade.np.mean((cell[:, :, 0] <= 35) & (cell[:, :, 1] > 50)
                & (cell[:, :, 2] > 45) & (cell[:, :, 2] < 180))) >= .025
            for cell in cells)
    # L'Arc's label strip can be orange as well as blue/pink/yellow.
    # Its hue does not determine whether the training page is ready.
    # Keep the white labels, numeric ink/background and the enclosing
    # training-menu controls as the structural checks.
    header_color_present = (
        header_saturated >= 0.45 if checker.scenario == "larc"
        else header_pink >= 0.45 or header_blue >= 0.45
    )
    value_ink = float(facade.np.mean(
        (values[:, :, 0] <= 35) & (values[:, :, 1] > 50)
        & (values[:, :, 2] > 45) & (values[:, :, 2] < 180)
    ))
    # L'Arc ranks change colour as attributes improve; check the brown
    # numeric ink instead of requiring a quota of blue rank glyphs.
    values_present = value_ink >= 0.025 if checker.scenario == "larc" else values_blue >= 0.075
    present = (
        header_color_present
        and (header_white >= 0.18 or label_cells_present and numeric_cells_loaded)
        and values_present
        and (values_white >= (0.57 if checker.scenario == "larc" else 0.575)
             or checker.scenario == "larc" and numeric_cells_white >= 0.57)
    )
    return {
        "blue_ratio": round(legacy_blue, 4),
        "white_ratio": round(legacy_white, 4),
        "orange_ratio": round(legacy_orange, 4),
        "legacy_roi": [45, 1480, 1405, 1660],
        "legacy_signal_present": bool(legacy_signal_present),
        "live_header": {
            "roi": [45, 1640, 1405, 1700],
            "pink_ratio": round(header_pink, 4),
            "blue_ratio": round(header_blue, 4),
            "yellow_ratio": round(header_yellow, 4),
            "saturated_ratio": round(header_saturated, 4),
            "white_ratio": round(header_white, 4),
            "label_cell_roi": [45, 1660, 1405, 1700] if label_cells else None,
            "label_cells": [{key: round(value, 4) for key, value in cell.items()} for cell in label_cells],
            "label_cells_present": bool(label_cells_present),
            "label_row_fallback_present": bool(label_cells_present and numeric_cells_loaded),
        },
        "live_values": {
            "roi": [45, 1700, 1405, 1780],
            "number_ink_ratio": round(value_ink, 4),
            "blue_ratio": round(values_blue, 4),
            "white_ratio": round(values_white, 4),
            "numeric_cells_white_ratio": round(numeric_cells_white, 4),
            "all_numeric_cells_loaded": bool(numeric_cells_loaded),
        },
        "present": bool(present),
    }


def _check_failure_region(
    facade,
    img: np.ndarray, *, hsv: np.ndarray | None = None
) -> dict[str, Any]:
    if hsv is not None and hsv.shape[:2] == (1280, 720):
        roi = hsv[830:930, 0:180]
    elif img.shape[:2] == (1280, 720):
        roi = facade.cv2.cvtColor(img[830:930, 0:180], facade.cv2.COLOR_BGR2HSV)
    else:
        if img.shape[1] < 360 or img.shape[0] < 1860:
            return {"present": False, "reason": "image_too_small"}
        roi = facade.cv2.cvtColor(img[1660:1860, 0:360], facade.cv2.COLOR_BGR2HSV)
    orange = float(facade.np.mean((roi[:, :, 0] >= 5) & (roi[:, :, 0] <= 32) & (roi[:, :, 1] > 70) & (roi[:, :, 2] > 100)))
    blue = float(facade.np.mean((roi[:, :, 0] >= 88) & (roi[:, :, 0] <= 118) & (roi[:, :, 1] > 70) & (roi[:, :, 2] > 100)))
    white = float(facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 170)))
    present = (orange + blue) > 0.04 and white > 0.08
    return {
        "orange_ratio": round(orange, 4),
        "blue_ratio": round(blue, 4),
        "white_ratio": round(white, 4),
        "present": bool(present),
    }
