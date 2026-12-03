"""Trainee and inheritance selection controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _trainee_select_continue_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    title = hsv[int(height * 0.04) : int(height * 0.15), 0 : int(width * 0.42)]
    card_area = hsv[int(height * 0.42) : int(height * 0.78), int(width * 0.02) : int(width * 0.98)]
    continue_button = hsv[int(height * 0.80) : int(height * 0.89), int(width * 0.25) : int(width * 0.75)]
    bottom_nav = hsv[int(height * 0.90) : height, :]
    if title.size == 0 or card_area.size == 0 or continue_button.size == 0 or bottom_nav.size == 0:
        return None

    title_dark = hooks.np.mean(title[:, :, 2] < 90)
    cards_white = hooks.np.mean((card_area[:, :, 1] < 65) & (card_area[:, :, 2] > 175))
    cards_orange = hooks.np.mean(
        (card_area[:, :, 0] >= 5)
        & (card_area[:, :, 0] <= 38)
        & (card_area[:, :, 1] > 70)
        & (card_area[:, :, 2] > 100)
    )
    continue_green = hooks.np.mean(
        (continue_button[:, :, 0] >= 38)
        & (continue_button[:, :, 0] <= 92)
        & (continue_button[:, :, 1] > 70)
        & (continue_button[:, :, 2] > 80)
    )
    continue_white = hooks.np.mean((continue_button[:, :, 1] < 65) & (continue_button[:, :, 2] > 175))
    nav_white = hooks.np.mean((bottom_nav[:, :, 1] < 65) & (bottom_nav[:, :, 2] > 175))
    nav_green = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 38)
        & (bottom_nav[:, :, 0] <= 92)
        & (bottom_nav[:, :, 1] > 70)
        & (bottom_nav[:, :, 2] > 80)
    )

    if not (
        title_dark > 0.20
        and cards_white > 0.56
        and 0.09 < cards_orange < 0.25
        and 0.35 < continue_green < 0.70
        and continue_white > 0.35
        and nav_white > 0.45
        and nav_green < 0.18
    ):
        return None

    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.35 <= cx <= width * 0.65):
            continue
        if not (height * 0.80 <= cy <= height * 0.89):
            continue
        if not (width * 0.25 <= w <= width * 0.50):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if candidates:
        _area, x, y = max(candidates, key=lambda item: item[0])
        return x, y
    return int(width * 0.50), int(height * 0.842)


def _inheritance_select_continue_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top = hsv[int(height * 0.02) : int(height * 0.20), :]
    parent_cards = hsv[int(height * 0.50) : int(height * 0.74), int(width * 0.02) : int(width * 0.98)]
    continue_button = hsv[int(height * 0.78) : int(height * 0.89), int(width * 0.25) : int(width * 0.75)]
    bottom_nav = hsv[int(height * 0.90) : height, :]
    if top.size == 0 or parent_cards.size == 0 or continue_button.size == 0 or bottom_nav.size == 0:
        return None

    top_dark = hooks.np.mean(top[:, :, 2] < 90)
    top_blue = hooks.np.mean(
        (top[:, :, 0] >= 85)
        & (top[:, :, 0] <= 125)
        & (top[:, :, 1] > 60)
        & (top[:, :, 2] > 90)
    )
    parent_white = hooks.np.mean((parent_cards[:, :, 1] < 65) & (parent_cards[:, :, 2] > 175))
    continue_green = hooks.np.mean(
        (continue_button[:, :, 0] >= 38)
        & (continue_button[:, :, 0] <= 92)
        & (continue_button[:, :, 1] > 70)
        & (continue_button[:, :, 2] > 80)
    )
    continue_white = hooks.np.mean((continue_button[:, :, 1] < 65) & (continue_button[:, :, 2] > 175))
    nav_green = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 38)
        & (bottom_nav[:, :, 0] <= 92)
        & (bottom_nav[:, :, 1] > 70)
        & (bottom_nav[:, :, 2] > 80)
    )
    nav_white = hooks.np.mean((bottom_nav[:, :, 1] < 65) & (bottom_nav[:, :, 2] > 175))

    if not (
        top_dark > 0.40
        and top_blue < 0.12
        and parent_white > 0.70
        and 0.25 < continue_green < 0.60
        and continue_white > 0.40
        and nav_green < 0.09
        and nav_white > 0.50
    ):
        return None

    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.35 <= cx <= width * 0.65):
            continue
        if not (height * 0.78 <= cy <= height * 0.89):
            continue
        if not (width * 0.25 <= w <= width * 0.50):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if candidates:
        _area, x, y = max(candidates, key=lambda item: item[0])
        return x, y
    return int(width * 0.50), int(height * 0.842)


def _looks_like_partial_inheritance_select_page(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top = hsv[int(height * 0.02) : int(height * 0.20), :]
    parent_cards = hsv[
        int(height * 0.50) : int(height * 0.74),
        int(width * 0.02) : int(width * 0.98),
    ]
    if top.size == 0 or parent_cards.size == 0:
        return False
    top_dark = hooks.np.mean(top[:, :, 2] < 90)
    parent_white = hooks.np.mean(
        (parent_cards[:, :, 1] < 65) & (parent_cards[:, :, 2] > 175)
    )
    return bool(top_dark > 0.40 or parent_white > 0.70)


def _inheritance_auto_select_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top = hsv[int(height * 0.02) : int(height * 0.20), :]
    left_plus = hsv[int(height * 0.55) : int(height * 0.67), int(width * 0.07) : int(width * 0.25)]
    right_plus = hsv[int(height * 0.55) : int(height * 0.67), int(width * 0.55) : int(width * 0.73)]
    auto_button = hsv[int(height * 0.72) : int(height * 0.79), int(width * 0.50) : int(width * 0.94)]
    continue_button = hsv[int(height * 0.78) : int(height * 0.89), int(width * 0.25) : int(width * 0.75)]
    bottom_nav = hsv[int(height * 0.90) : height, :]
    if (
        top.size == 0
        or left_plus.size == 0
        or right_plus.size == 0
        or auto_button.size == 0
        or continue_button.size == 0
        or bottom_nav.size == 0
    ):
        return None

    top_dark = hooks.np.mean(top[:, :, 2] < 90)
    left_empty = hooks.SafeAdvancePlanner._empty_inheritance_slot_score(left_plus)
    right_empty = hooks.SafeAdvancePlanner._empty_inheritance_slot_score(right_plus)
    auto_green = hooks.np.mean(
        (auto_button[:, :, 0] >= 38)
        & (auto_button[:, :, 0] <= 92)
        & (auto_button[:, :, 1] > 70)
        & (auto_button[:, :, 2] > 80)
    )
    continue_green = hooks.np.mean(
        (continue_button[:, :, 0] >= 38)
        & (continue_button[:, :, 0] <= 92)
        & (continue_button[:, :, 1] > 70)
        & (continue_button[:, :, 2] > 80)
    )
    nav_green = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 38)
        & (bottom_nav[:, :, 0] <= 92)
        & (bottom_nav[:, :, 1] > 70)
        & (bottom_nav[:, :, 2] > 80)
    )
    if not (
        top_dark > 0.40
        and left_empty > 0.75
        and right_empty > 0.75
        and auto_green > 0.25
        and continue_green > 0.25
        and nav_green < 0.09
    ):
        return None
    return int(width * 0.72), int(height * 0.756)


def _empty_inheritance_slot_score(hooks, region: np.ndarray) -> float:
    if region.size == 0:
        return 0.0
    white = hooks.np.mean((region[:, :, 1] < 65) & (region[:, :, 2] > 175))
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    saturated = hooks.np.mean((region[:, :, 1] > 70) & (region[:, :, 2] > 90))
    return float(min(1.0, white * 0.85 + green * 5.0 - saturated * 0.35))
