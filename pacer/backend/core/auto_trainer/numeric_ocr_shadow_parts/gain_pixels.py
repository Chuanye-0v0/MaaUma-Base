"""Color masks, row occupancy and tightly bounded gain crops."""
from __future__ import annotations

import numpy as np


def _gain_mask_crop(hooks, crop: np.ndarray) -> np.ndarray:
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 25) | (hsv[:, :, 0] > 170))
         & (hsv[:, :, 1] > 60)
         & (hsv[:, :, 2] > 80))
        .astype(hooks.np.uint8)
        * 255
    )
    return hooks.cv2.cvtColor(mask, hooks.cv2.COLOR_GRAY2BGR)


def _trim_gain_row_left_to_right(hooks, crop: np.ndarray) -> np.ndarray:
    """Trim a gain row to its left-to-right red/orange foreground tokens."""

    if crop.ndim == 2:
        bgr = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_GRAY2BGR)
    else:
        bgr = crop
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    red_orange = (
        (((hsv[:, :, 0] < 28) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 90))
        .astype(hooks.np.uint8)
        * 255
    )
    columns = hooks.np.flatnonzero(red_orange.any(axis=0))
    if columns.size == 0:
        return crop
    left = max(0, int(columns[0]) - 4)
    right = min(crop.shape[1], int(columns[-1]) + 5)
    return crop[:, left:right]


def _has_red_orange_foreground(hooks, crop: np.ndarray) -> bool:
    bgr = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_GRAY2BGR) if crop.ndim == 2 else crop
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 28) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 90))
    )
    return bool(mask.sum() >= 8)


def _has_visual_gain_plus(hooks, crop: np.ndarray) -> bool:
    """Detect a bounded red/orange plus token inside one gain row ROI."""

    bgr = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_GRAY2BGR) if crop.ndim == 2 else crop
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 28) | (hsv[:, :, 0] > 170))
         & (hsv[:, :, 1] > 70)
         & (hsv[:, :, 2] > 90)).astype(hooks.np.uint8)
        * 255
    )
    _, _, stats, _ = hooks.cv2.connectedComponentsWithStats(mask, 8)
    for x, y, width, height, area in stats[1:]:
        if (
            x <= 1
            or y <= 1
            or x + width >= crop.shape[1] - 1
            or y + height >= crop.shape[0] - 1
        ):
            continue
        if not (13 <= width <= 23 and 13 <= height <= 23 and area >= 70):
            continue
        component = mask[y : y + height, x : x + width] > 0
        horizontal = int((component.sum(axis=1) >= 0.75 * width).sum())
        vertical = int((component.sum(axis=0) >= 0.75 * height).sum())
        if horizontal >= 3 and vertical >= 3:
            return True
    return False


def _has_gain_token_foreground(hooks, crop: np.ndarray) -> bool:
    """Require a bounded digit-sized red/orange component for dynamic OCR."""

    bgr = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_GRAY2BGR) if crop.ndim == 2 else crop
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 28) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 90))
        .astype(hooks.np.uint8)
        * 255
    )
    _, _, stats, _ = hooks.cv2.connectedComponentsWithStats(mask)
    for x, y, width, height, area in stats[1:]:
        if x <= 3 or x + width >= crop.shape[1] - 3:
            continue
        if width >= 15 and height >= 15 and area >= 100:
            return True
    return False


def _has_blue_visual_gain_token(
    hooks,
    top_row: np.ndarray,
    *,
    field_x1: int,
    field_x2: int,
) -> bool:
    """Verify the local blue outline beside a visual ``+digits`` token."""

    bgr = hooks.cv2.cvtColor(top_row, hooks.cv2.COLOR_GRAY2BGR) if top_row.ndim == 2 else top_row
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    red_mask = (
        (((hsv[:, :, 0] < 25) | (hsv[:, :, 0] > 170))
         & (hsv[:, :, 1] > 60)
         & (hsv[:, :, 2] > 80))
        .astype(hooks.np.uint8)
        * 255
    )
    field_mask = red_mask[:, field_x1:field_x2]
    _, _, stats, _ = hooks.cv2.connectedComponentsWithStats(field_mask, 8)
    components = [tuple(int(value) for value in row) for row in stats[1:]]
    for x, y, width, height, area in components:
        if not (17 <= width <= 20 and 17 <= height <= 20):
            continue
        aspect = width / height
        fill = area / (width * height)
        if not (0.90 <= aspect <= 1.10 and 0.60 <= fill <= 0.70):
            continue
        component = field_mask[y : y + height, x : x + width] > 0
        horizontal = int((component.sum(axis=1) >= 0.85 * width).sum())
        vertical = int((component.sum(axis=0) >= 0.85 * height).sum())
        if horizontal < 5 or vertical < 5:
            continue
        digit_components: list[tuple[int, int, int, int, int]] = []
        for digit_x, digit_y, digit_width, digit_height, digit_area in components:
            gap = digit_x - (x + width)
            if not (2 <= gap <= 6 and 3 <= digit_width <= 23):
                continue
            if not (24 <= digit_height <= 32 and digit_area >= 80):
                continue
            plus_center_y = y + height / 2
            digit_center_y = digit_y + digit_height / 2
            if abs(plus_center_y - digit_center_y) <= 7:
                digit_components.append(
                    (digit_x, digit_y, digit_width, digit_height, digit_area)
                )
        if not digit_components:
            continue
        first_digit = min(digit_components, key=lambda item: item[0])
        digit_right = first_digit[0] + first_digit[2]
        remaining = sorted(
            (
                component
                for component in components
                if 24 <= component[3] <= 32
                and component[4] >= 80
                and component[0] >= first_digit[0]
                and abs(component[1] - first_digit[1]) <= 4
            ),
            key=lambda item: item[0],
        )
        for digit in remaining:
            if digit[0] <= digit_right + 6:
                digit_right = max(digit_right, digit[0] + digit[2])
        digit_right += field_x1
        first_digit_top = first_digit[1]

        cyan_mask = (
            ((hsv[:, :, 0] >= 75)
             & (hsv[:, :, 0] <= 110)
             & (hsv[:, :, 1] > 50)
             & (hsv[:, :, 2] > 100))
            .astype(hooks.np.uint8)
            * 255
        )
        _, _, cyan_stats, _ = hooks.cv2.connectedComponentsWithStats(cyan_mask, 8)
        for cyan_x, cyan_y, cyan_width, cyan_height, cyan_area in cyan_stats[1:]:
            if cyan_x <= 0 or cyan_y <= 0:
                continue
            if cyan_x + cyan_width >= top_row.shape[1] or cyan_y + cyan_height >= top_row.shape[0]:
                continue
            if not (-2 <= cyan_x - digit_right <= 4):
                continue
            if not (0 <= cyan_y - first_digit_top <= 6):
                continue
            if not (20 <= cyan_width <= 27 and 23 <= cyan_height <= 30):
                continue
            if not (270 <= cyan_area <= 390):
                continue
            fill = cyan_area / (cyan_width * cyan_height)
            if 0.48 <= fill <= 0.65:
                return True
    return False


def _tight_red_gain_crop(hooks, crop: np.ndarray) -> np.ndarray | None:
    if not hooks._has_red_orange_foreground(crop):
        return None
    bgr = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_GRAY2BGR) if crop.ndim == 2 else crop
    hsv = hooks.cv2.cvtColor(bgr, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 28) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 90))
        .astype(hooks.np.uint8)
        * 255
    )
    ys, xs = hooks.np.where(mask > 0)
    if xs.size == 0:
        return None
    left = max(0, int(xs.min()) - 5)
    right = min(crop.shape[1], int(xs.max()) + 6)
    top = max(0, int(ys.min()) - 5)
    bottom = min(crop.shape[0], int(ys.max()) + 6)
    tight = bgr[top:bottom, left:right]
    # Keep the isolated token bounded; the source glyphs are already large
    # enough for the mobile recognizer at 4x and larger scaling blurs edges.
    return hooks.cv2.resize(tight, None, fx=4, fy=4, interpolation=hooks.cv2.INTER_CUBIC)
