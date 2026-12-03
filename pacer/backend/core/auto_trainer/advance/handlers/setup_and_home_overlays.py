"""Startup promotions, panel dismissal and connection conflicts."""
from __future__ import annotations

from typing import Any

import numpy as np


def _startup_promo_skip_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    # The ordinary in-career story shell keeps the persistent bottom
    # skip control visible.  Its right-side record/menu buttons can mimic
    # the promo's isolated bottom-right skip geometry, but must never be
    # tapped as a startup promo.  With double skip already enabled the
    # correct action is to wait for automatic story progression.
    if hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[
        int(height * 0.86) : int(height * 0.98),
        int(width * 0.82) : int(width * 0.99),
    ]
    top = hsv[0 : int(height * 0.12), :]
    middle = hsv[int(height * 0.15) : int(height * 0.80), :]
    center = hsv[
        int(height * 0.30) : int(height * 0.62),
        int(width * 0.12) : int(width * 0.88),
    ]
    if region.size == 0 or top.size == 0 or middle.size == 0 or center.size == 0:
        return None
    top_yellow = hooks.np.mean(
        (top[:, :, 0] >= 18)
        & (top[:, :, 0] <= 38)
        & (top[:, :, 1] > 60)
        & (top[:, :, 2] > 130)
    )
    top_red = hooks.np.mean(
        ((top[:, :, 0] <= 8) | (top[:, :, 0] >= 170))
        & (top[:, :, 1] > 70)
        & (top[:, :, 2] > 120)
    )
    middle_saturated = hooks.np.mean((middle[:, :, 1] > 80) & (middle[:, :, 2] > 100))
    center_yellow = hooks.np.mean(
        (center[:, :, 0] >= 18)
        & (center[:, :, 0] <= 38)
        & (center[:, :, 1] > 60)
        & (center[:, :, 2] > 130)
    )
    white = hooks.np.mean((region[:, :, 1] < 65) & (region[:, :, 2] > 170))
    orange = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 30)
        & (region[:, :, 1] > 55)
        & (region[:, :, 2] > 90)
    )
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    promo_visual = (top_yellow > 0.04 and middle_saturated > 0.35) or center_yellow > 0.06
    skip_button = (white > 0.30 and orange > 0.05) or (white > 0.10 and orange > 0.20)
    if top_red < 0.04 and promo_visual and skip_button and green < 0.05:
        return int(width * 0.92), int(height * 0.93)
    return None


def _menu_panel_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[
        int(height * 0.23) : int(height * 0.29),
        int(width * 0.01) : int(width * 0.99),
    ]
    panel = hsv[
        int(height * 0.30) : int(height * 0.78),
        int(width * 0.01) : int(width * 0.99),
    ]
    close = hsv[
        int(height * 0.72) : int(height * 0.80),
        int(width * 0.28) : int(width * 0.72),
    ]
    if header.size == 0 or panel.size == 0 or close.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 35)
        & (header[:, :, 0] <= 105)
        & (header[:, :, 1] > 30)
        & (header[:, :, 2] > 100)
    )
    header_dark = hooks.np.mean(header[:, :, 2] < 80)
    panel_green = hooks.np.mean(
        (panel[:, :, 0] >= 35)
        & (panel[:, :, 0] <= 105)
        & (panel[:, :, 1] > 30)
        & (panel[:, :, 2] > 100)
    )
    panel_white = hooks.np.mean((panel[:, :, 1] < 70) & (panel[:, :, 2] > 170))
    close_white = hooks.np.mean((close[:, :, 1] < 70) & (close[:, :, 2] > 170))
    close_brown = hooks.np.mean(
        (close[:, :, 0] >= 5)
        & (close[:, :, 0] <= 30)
        & (close[:, :, 1] > 50)
        & (close[:, :, 2] > 70)
    )
    close_blue = hooks.np.mean(
        (close[:, :, 0] >= 85)
        & (close[:, :, 0] <= 125)
        & (close[:, :, 1] > 50)
        & (close[:, :, 2] > 90)
    )
    if (
        header_green > 0.18
        and header_dark < 0.05
        and panel_green < 0.10
        and panel_white > 0.45
        and close_white > 0.65
        and close_brown > 0.01
    ):
        return int(width * 0.50), int(height * 0.718)
    return None


def _announcement_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.03) : int(height * 0.08), int(width * 0.01) : int(width * 0.99)]
    body = hsv[int(height * 0.14) : int(height * 0.86), int(width * 0.01) : int(width * 0.99)]
    close = hsv[int(height * 0.89) : int(height * 0.965), int(width * 0.28) : int(width * 0.72)]
    if header.size == 0 or body.size == 0 or close.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_graywhite = hooks.np.mean((body[:, :, 1] < 90) & (body[:, :, 2] > 120))
    close_white = hooks.np.mean((close[:, :, 1] < 65) & (close[:, :, 2] > 170))
    close_brown = hooks.np.mean(
        (close[:, :, 0] >= 5)
        & (close[:, :, 0] <= 30)
        & (close[:, :, 1] > 50)
        & (close[:, :, 2] > 80)
    )
    close_orange = hooks.np.mean(
        (close[:, :, 0] >= 5)
        & (close[:, :, 0] <= 25)
        & (close[:, :, 1] > 80)
        & (close[:, :, 2] > 120)
    )
    has_close_text = (close_white > 0.35 and close_orange > 0.15) or (close_white > 0.80 and close_brown > 0.015)
    if header_green > 0.10 and body_graywhite > 0.45 and has_close_text:
        return int(width * 0.50), int(height * 0.92)
    return None


def _trainee_detail_close_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    lines = tuple(
        "".join(line.split())
        for line in str(screen_text.get("visible_text", "")).splitlines()
        if line.strip()
    )
    if not (
        screen_text.get("dangerous") is False
        and not screen_text.get("resource_terms")
        and lines
        and lines[0] == "优俊少女详情"
        and lines[-1] == "关闭"
        and all(
            marker in lines
            for marker in (
                "场地适应性",
                "距离适应性",
                "跑法适应性",
                "养成信息",
                "技能",
            )
        )
    ):
        return None
    return hooks.SafeAdvancePlanner._announcement_close_button(img)


def _connection_conflict_return_title_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.30) : int(height * 0.35), int(width * 0.02) : int(width * 0.98)]
    body = hsv[int(height * 0.35) : int(height * 0.70), int(width * 0.02) : int(width * 0.98)]
    button = hsv[int(height * 0.61) : int(height * 0.69), int(width * 0.25) : int(width * 0.75)]
    if header.size == 0 or body.size == 0 or button.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_white = hooks.np.mean((body[:, :, 1] < 65) & (body[:, :, 2] > 170))
    button_white = hooks.np.mean((button[:, :, 1] < 65) & (button[:, :, 2] > 170))
    button_brown = hooks.np.mean(
        (button[:, :, 0] >= 5)
        & (button[:, :, 0] <= 30)
        & (button[:, :, 1] > 50)
        & (button[:, :, 2] > 80)
    )
    button_green = hooks.np.mean(
        (button[:, :, 0] >= 38)
        & (button[:, :, 0] <= 92)
        & (button[:, :, 1] > 70)
        & (button[:, :, 2] > 80)
    )
    if (
        header_green > 0.55
        and body_white > 0.85
        and button_white > 0.75
        and button_brown > 0.04
        and button_green < 0.05
    ):
        # L'Arc's supporter-points award shares this green/white modal
        # frame. Its foreground blue Pt badge plus large orange amount
        # identifies a reward, not the plain connection message. Abstain
        # here only; the existing page owner still decides any close tap.
        badge = hsv[int(height * 0.40) : int(height * 0.46), int(width * 0.28) : int(width * 0.43)]
        amount = hsv[int(height * 0.46) : int(height * 0.55), int(width * 0.25) : int(width * 0.77)]
        blue_pt = hooks.np.mean((badge[:, :, 0] > 92) & (badge[:, :, 0] < 125)
                          & (badge[:, :, 1] > 110) & (badge[:, :, 2] > 100))
        orange_amount = hooks.np.mean((amount[:, :, 0] > 5) & (amount[:, :, 0] < 35)
                                & (amount[:, :, 1] > 75) & (amount[:, :, 2] > 180))
        if blue_pt > 0.02 and orange_amount > 0.04:
            return None
        return int(width * 0.50), int(height * 0.652)
    return None
