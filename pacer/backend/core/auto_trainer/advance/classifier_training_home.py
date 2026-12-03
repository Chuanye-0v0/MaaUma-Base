"""Training home, HUD and animation control recognition."""
from __future__ import annotations

import numpy as np


def _looks_like_main_training_menu(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.70) : height, :]
    if bottom.size == 0:
        return False

    green = hooks.np.mean(
        (bottom[:, :, 0] >= 38)
        & (bottom[:, :, 0] <= 92)
        & (bottom[:, :, 1] > 70)
        & (bottom[:, :, 2] > 80)
    )
    blue = hooks.np.mean(
        (bottom[:, :, 0] >= 85)
        & (bottom[:, :, 0] <= 125)
        & (bottom[:, :, 1] > 60)
        & (bottom[:, :, 2] > 90)
    )
    yellow_or_orange = hooks.np.mean(
        (bottom[:, :, 0] >= 5)
        & (bottom[:, :, 0] <= 38)
        & (bottom[:, :, 1] > 70)
        & (bottom[:, :, 2] > 100)
    )
    saturated = hooks.np.mean((bottom[:, :, 1] > 70) & (bottom[:, :, 2] > 90))
    if green > 0.07 and blue > 0.03 and yellow_or_orange > 0.03 and saturated > 0.18:
        return True

    lower = hsv[int(height * 0.80) : height, :]
    lower_green = hooks.np.mean(
        (lower[:, :, 0] >= 38)
        & (lower[:, :, 0] <= 92)
        & (lower[:, :, 1] > 70)
        & (lower[:, :, 2] > 80)
    )
    lower_blue = hooks.np.mean(
        (lower[:, :, 0] >= 85)
        & (lower[:, :, 0] <= 125)
        & (lower[:, :, 1] > 60)
        & (lower[:, :, 2] > 90)
    )
    lower_pink = hooks.np.mean(
        (lower[:, :, 0] >= 140)
        & (lower[:, :, 0] <= 175)
        & (lower[:, :, 1] > 60)
        & (lower[:, :, 2] > 90)
    )
    lower_orange = hooks.np.mean(
        (lower[:, :, 0] >= 5)
        & (lower[:, :, 0] <= 28)
        & (lower[:, :, 1] > 70)
        & (lower[:, :, 2] > 100)
    )
    return bool(
        lower_green > 0.07
        and lower_blue > 0.03
        and lower_pink > 0.05
        and lower_orange > 0.03
        and lower_orange < 0.24
    )


def _looks_like_training_home_controls(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y1: float,
        y2: float,
        x1: float,
        x2: float,
        mask: Callable[[hooks.np.ndarray], hooks.np.ndarray],
    ) -> float:
        region = hsv[int(height * y1) : int(height * y2), int(width * x1) : int(width * x2)]
        if region.size == 0:
            return 0.0
        return float(hooks.np.mean(mask(region)))

    green = lambda region: (
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    blue = lambda region: (
        (region[:, :, 0] >= 85)
        & (region[:, :, 0] <= 125)
        & (region[:, :, 1] > 60)
        & (region[:, :, 2] > 90)
    )
    orange = lambda region: (
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 38)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 100)
    )
    pink = lambda region: (
        (region[:, :, 0] >= 140)
        & (region[:, :, 0] <= 175)
        & (region[:, :, 1] > 60)
        & (region[:, :, 2] > 90)
    )
    rest_green = ratio(0.72, 0.84, 0.02, 0.29, green)
    train_blue = ratio(0.72, 0.84, 0.30, 0.70, blue)
    skill_blue = ratio(0.72, 0.84, 0.70, 0.98, blue)
    outing_orange = ratio(0.84, 0.94, 0.22, 0.52, orange)
    race_pink = ratio(0.84, 0.94, 0.70, 0.98, pink)
    return bool(
        rest_green > 0.10
        and train_blue > 0.12
        and skill_blue > 0.08
        and (outing_orange > 0.12 or race_pink > 0.10)
    )


def _looks_like_training_animation_controls(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if (width, height) == (1440, 2560):
        img = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    elif (width, height) != (720, 1280):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def white_ratio(y1: int, y2: int, x1: int, x2: int) -> float:
        roi = hsv[y1:y2, x1:x2]
        return float(hooks.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 160)))

    def green_ratio(y1: int, y2: int, x1: int, x2: int) -> float:
        roi = hsv[y1:y2, x1:x2]
        return float(
            hooks.np.mean(
                (roi[:, :, 0] >= 38)
                & (roi[:, :, 0] <= 92)
                & (roi[:, :, 1] > 70)
                & (roi[:, :, 2] > 80)
            )
        )

    def graywhite_ratio(y1: int, y2: int, x1: int, x2: int) -> float:
        roi = hsv[y1:y2, x1:x2]
        return float(hooks.np.mean((roi[:, :, 1] < 95) & (roi[:, :, 2] > 105)))

    return bool(
        (
            white_ratio(1215, 1278, 175, 335) > 0.24
            or hooks.SafeAdvancePlanner._looks_like_active_bottom_skip_button(img)
        )
        and green_ratio(1210, 1278, 337, 497) > 0.32
        and graywhite_ratio(1188, 1278, 505, 595) > 0.42
        and graywhite_ratio(1188, 1278, 598, 690) > 0.42
    )
