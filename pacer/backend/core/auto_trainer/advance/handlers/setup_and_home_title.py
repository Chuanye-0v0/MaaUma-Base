"""Title-screen and startup progress recognition."""
from __future__ import annotations

import numpy as np


def _title_start_point(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    upper = hsv[int(height * 0.02) : int(height * 0.45), :]
    center = hsv[int(height * 0.40) : int(height * 0.80), int(width * 0.10) : int(width * 0.90)]
    start_bar = hsv[int(height * 0.80) : int(height * 0.90), int(width * 0.10) : int(width * 0.90)]
    if upper.size == 0 or center.size == 0 or start_bar.size == 0:
        return None
    full_blue = hooks.np.mean(
        (hsv[:, :, 0] >= 85)
        & (hsv[:, :, 0] <= 115)
        & (hsv[:, :, 1] > 50)
        & (hsv[:, :, 2] > 100)
    )
    upper_blue = hooks.np.mean(
        (upper[:, :, 0] >= 85)
        & (upper[:, :, 0] <= 115)
        & (upper[:, :, 1] > 50)
        & (upper[:, :, 2] > 100)
    )
    center_saturated = hooks.np.mean((center[:, :, 1] > 70) & (center[:, :, 2] > 100))
    center_pink = hooks.np.mean(
        (center[:, :, 0] >= 140)
        & (center[:, :, 0] <= 175)
        & (center[:, :, 1] > 60)
        & (center[:, :, 2] > 90)
    )
    center_yellow = hooks.np.mean(
        (center[:, :, 0] >= 20)
        & (center[:, :, 0] <= 38)
        & (center[:, :, 1] > 70)
        & (center[:, :, 2] > 100)
    )
    start_white = hooks.np.mean((start_bar[:, :, 1] < 65) & (start_bar[:, :, 2] > 170))
    if full_blue > 0.40 and upper_blue > 0.55 and center_saturated > 0.35 and start_white > 0.25:
        return int(width * 0.50), int(height * 0.85)
    full_white = hooks.np.mean((hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 170))
    upper_white = hooks.np.mean((upper[:, :, 1] < 65) & (upper[:, :, 2] > 170))
    if (
        full_white > 0.75
        and upper_white > 0.80
        and center_pink > 0.05
        and center_yellow > 0.02
        and start_white > 0.50
    ):
        return int(width * 0.50), int(height * 0.85)
    return None


def _cn_title_start_point(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    very_top = hsv[0 : int(height * 0.12), :]
    logo = hsv[
        int(height * 0.48) : int(height * 0.78),
        int(width * 0.12) : int(width * 0.88),
    ]
    start_bar = hsv[
        int(height * 0.80) : int(height * 0.90),
        int(width * 0.10) : int(width * 0.90),
    ]
    if very_top.size == 0 or logo.size == 0 or start_bar.size == 0:
        return None
    very_top_blue = hooks.np.mean(
        (very_top[:, :, 0] >= 85)
        & (very_top[:, :, 0] <= 115)
        & (very_top[:, :, 1] > 50)
        & (very_top[:, :, 2] > 100)
    )
    logo_pink = hooks.np.mean(
        (logo[:, :, 0] >= 140)
        & (logo[:, :, 0] <= 175)
        & (logo[:, :, 1] > 60)
        & (logo[:, :, 2] > 90)
    )
    logo_yellow = hooks.np.mean(
        (logo[:, :, 0] >= 20)
        & (logo[:, :, 0] <= 38)
        & (logo[:, :, 1] > 70)
        & (logo[:, :, 2] > 100)
    )
    logo_orange = hooks.np.mean(
        (logo[:, :, 0] >= 5)
        & (logo[:, :, 0] <= 35)
        & (logo[:, :, 1] > 60)
        & (logo[:, :, 2] > 100)
    )
    start_pink = hooks.np.mean(
        (start_bar[:, :, 0] >= 140)
        & (start_bar[:, :, 0] <= 175)
        & (start_bar[:, :, 1] > 60)
        & (start_bar[:, :, 2] > 90)
    )
    start_white = hooks.np.mean((start_bar[:, :, 1] < 65) & (start_bar[:, :, 2] > 170))
    legal = hsv[int(height * 0.90) : int(height * 0.99), int(width * 0.02) : int(width * 0.98)]
    legal_white = hooks.np.mean((legal[:, :, 1] < 65) & (legal[:, :, 2] > 170)) if legal.size else 0.0
    legal_orange = (
        hooks.np.mean(
            (legal[:, :, 0] >= 5)
            & (legal[:, :, 0] <= 35)
            & (legal[:, :, 1] > 60)
            & (legal[:, :, 2] > 100)
        )
        if legal.size
        else 0.0
    )
    if (
        very_top_blue > 0.45
        and logo_pink > 0.15
        and logo_yellow > 0.03
        and start_pink > 0.18
        and start_white > 0.20
    ):
        return int(width * 0.50), int(height * 0.85)
    if (
        logo_pink > 0.08
        and logo_yellow > 0.03
        and logo_orange > 0.12
        and start_white > 0.45
        and legal_white > 0.55
        and legal_orange > 0.08
    ):
        return int(width * 0.50), int(height * 0.85)
    return None


def _current_cn_title_start_point(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    logo_bgr = img[
        int(height * 0.57) : int(height * 0.81),
        int(width * 0.18) : int(width * 0.82),
    ]
    menu_bgr = img[
        int(height * 0.89) : int(height * 0.965),
        int(width * 0.86) : int(width * 0.99),
    ]
    if logo_bgr.size == 0 or menu_bgr.size == 0:
        return None
    logo_bgr = hooks.cv2.resize(logo_bgr, (460, 305), interpolation=hooks.cv2.INTER_AREA)
    menu_bgr = hooks.cv2.resize(menu_bgr, (90, 95), interpolation=hooks.cv2.INTER_AREA)
    logo = hooks.cv2.cvtColor(logo_bgr, hooks.cv2.COLOR_BGR2HSV)
    menu = hooks.cv2.cvtColor(menu_bgr, hooks.cv2.COLOR_BGR2HSV)
    logo_pink = hooks.np.mean(
        (logo[:, :, 0] >= 140)
        & (logo[:, :, 0] <= 175)
        & (logo[:, :, 1] > 60)
        & (logo[:, :, 2] > 90)
    )
    logo_yellow = hooks.np.mean(
        (logo[:, :, 0] >= 20)
        & (logo[:, :, 0] <= 38)
        & (logo[:, :, 1] > 70)
        & (logo[:, :, 2] > 100)
    )
    logo_white = hooks.np.mean((logo[:, :, 1] < 65) & (logo[:, :, 2] > 170))
    logo_edges = hooks.cv2.Canny(hooks.cv2.cvtColor(logo_bgr, hooks.cv2.COLOR_BGR2GRAY), 80, 160)
    logo_edge_ratio = hooks.np.mean(logo_edges > 0)
    menu_white = hooks.np.mean((menu[:, :, 1] < 65) & (menu[:, :, 2] > 170))
    menu_brown = hooks.np.mean(
        (menu[:, :, 0] >= 5)
        & (menu[:, :, 0] <= 30)
        & (menu[:, :, 1] > 50)
        & (menu[:, :, 2] > 80)
    )
    menu_blue = hooks.np.mean(
        (menu[:, :, 0] >= 90)
        & (menu[:, :, 0] <= 135)
        & (menu[:, :, 1] > 30)
        & (menu[:, :, 2] > 50)
    )
    if (
        logo_pink > 0.16
        and 0.06 < logo_yellow < 0.115
        and logo_white > 0.30
        and logo_edge_ratio > 0.11
        and menu_white > 0.40
        and menu_brown > 0.05
        and menu_blue > 0.025
    ):
        return int(width * 0.50), int(height * 0.85)
    return None


def _looks_like_startup_progress(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    progress_line = hsv[int(height * 0.872) : int(height * 0.895), int(width * 0.16) : int(width * 0.84)]
    if progress_line.size == 0:
        return False
    bottom_action = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.40) : int(width * 0.98)]
    bottom_green = hooks.np.mean(
        (bottom_action[:, :, 0] >= 38)
        & (bottom_action[:, :, 0] <= 92)
        & (bottom_action[:, :, 1] > 70)
        & (bottom_action[:, :, 2] > 80)
    )
    if bottom_green > 0.10:
        return False
    progress_dark = hooks.np.mean(progress_line[:, :, 2] < 100)
    full_dark = hooks.np.mean(hsv[:, :, 2] < 100)
    full_blue = hooks.np.mean(
        (hsv[:, :, 0] >= 85)
        & (hsv[:, :, 0] <= 115)
        & (hsv[:, :, 1] > 50)
        & (hsv[:, :, 2] > 100)
    )
    top_notice = hsv[int(height * 0.07) : int(height * 0.15), int(width * 0.03) : int(width * 0.97)]
    notice_white = hooks.np.mean((top_notice[:, :, 1] < 65) & (top_notice[:, :, 2] > 170)) if top_notice.size else 0.0
    return bool(progress_dark > 0.10 and (full_blue > 0.35 or full_dark > 0.70 or notice_white > 0.60))
