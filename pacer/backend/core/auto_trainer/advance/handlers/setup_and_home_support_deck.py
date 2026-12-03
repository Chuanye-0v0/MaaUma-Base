"""Support cards, deck confirmation and scenario selection."""
from __future__ import annotations

from typing import Any

import numpy as np


def _friend_support_first_card_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.025) : int(height * 0.085), int(width * 0.01) : int(width * 0.99)]
    first_row = hsv[int(height * 0.17) : int(height * 0.29), int(width * 0.03) : int(width * 0.95)]
    card_left = hsv[int(height * 0.18) : int(height * 0.28), int(width * 0.04) : int(width * 0.20)]
    follow_col = hsv[int(height * 0.16) : int(height * 0.82), int(width * 0.70) : int(width * 0.96)]
    bottom_close = hsv[int(height * 0.89) : int(height * 0.98), int(width * 0.25) : int(width * 0.75)]
    if (
        header.size == 0
        or first_row.size == 0
        or card_left.size == 0
        or follow_col.size == 0
        or bottom_close.size == 0
    ):
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    first_row_white = hooks.np.mean((first_row[:, :, 1] < 65) & (first_row[:, :, 2] > 175))
    card_saturated = hooks.np.mean((card_left[:, :, 1] > 70) & (card_left[:, :, 2] > 90))
    follow_pink = hooks.np.mean(
        (follow_col[:, :, 0] >= 135)
        & (follow_col[:, :, 0] <= 175)
        & (follow_col[:, :, 1] > 60)
        & (follow_col[:, :, 2] > 90)
    )
    close_white = hooks.np.mean((bottom_close[:, :, 1] < 65) & (bottom_close[:, :, 2] > 175))
    if (
        header_green > 0.55
        and first_row_white > 0.70
        and card_saturated > 0.35
        and follow_pink > 0.05
        and close_white > 0.80
    ):
        return int(width * 0.122), int(height * 0.230)
    return None


def _support_deck_empty_friend_slot_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    if not hooks.SafeAdvancePlanner._looks_like_support_deck_page(img):
        return None
    height, width = img.shape[:2]
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    friend_slot = hsv[int(height * 0.42) : int(height * 0.64), int(width * 0.66) : int(width * 0.95)]
    if friend_slot.size == 0:
        return None
    slot_white = hooks.np.mean((friend_slot[:, :, 1] < 65) & (friend_slot[:, :, 2] > 175))
    slot_pink = hooks.np.mean(
        (friend_slot[:, :, 0] >= 135)
        & (friend_slot[:, :, 0] <= 175)
        & (friend_slot[:, :, 1] > 60)
        & (friend_slot[:, :, 2] > 90)
    )
    slot_green = hooks.np.mean(
        (friend_slot[:, :, 0] >= 38)
        & (friend_slot[:, :, 0] <= 92)
        & (friend_slot[:, :, 1] > 70)
        & (friend_slot[:, :, 2] > 80)
    )
    if slot_white > 0.45 and slot_pink > 0.08 and slot_green > 0.012:
        return int(width * 0.797), int(height * 0.531)
    return None


def _support_deck_start_confirm_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    if (
        hooks.SafeAdvancePlanner._knowledge_table_close_button(img) is not None
        or hooks.SafeAdvancePlanner._learn_wisdom_button(perception, img) is not None
    ):
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.02) : int(height * 0.08), int(width * 0.01) : int(width * 0.99)]
    body = hsv[int(height * 0.08) : int(height * 0.96), int(width * 0.01) : int(width * 0.99)]
    warning = hsv[int(height * 0.78) : int(height * 0.90), int(width * 0.05) : int(width * 0.95)]
    confirm_zone = hsv[int(height * 0.89) : int(height * 0.97), int(width * 0.50) : int(width * 0.95)]
    cancel_zone = hsv[int(height * 0.89) : int(height * 0.97), int(width * 0.05) : int(width * 0.50)]
    if (
        header.size == 0
        or body.size == 0
        or warning.size == 0
        or confirm_zone.size == 0
        or cancel_zone.size == 0
    ):
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_graywhite = hooks.np.mean((body[:, :, 1] < 90) & (body[:, :, 2] > 120))
    warning_orange = hooks.np.mean(
        (warning[:, :, 0] >= 5)
        & (warning[:, :, 0] <= 35)
        & (warning[:, :, 1] > 70)
        & (warning[:, :, 2] > 100)
    )
    confirm_green = hooks.np.mean(
        (confirm_zone[:, :, 0] >= 38)
        & (confirm_zone[:, :, 0] <= 92)
        & (confirm_zone[:, :, 1] > 70)
        & (confirm_zone[:, :, 2] > 80)
    )
    cancel_white = hooks.np.mean((cancel_zone[:, :, 1] < 70) & (cancel_zone[:, :, 2] > 175))
    cancel_brown = hooks.np.mean(
        (cancel_zone[:, :, 0] >= 5)
        & (cancel_zone[:, :, 0] <= 30)
        & (cancel_zone[:, :, 1] > 45)
        & (cancel_zone[:, :, 2] > 70)
    )
    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.50 <= cx <= width * 0.95):
            continue
        if not (height * 0.89 <= cy <= height * 0.97):
            continue
        if not (width * 0.30 <= w <= width * 0.55):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if (
        header_green > 0.35
        and body_graywhite > 0.50
        and warning_orange > 0.035
        and confirm_green > 0.35
        and cancel_white > 0.45
        and cancel_brown > 0.01
        and len(candidates) == 1
    ):
        _area, x, y = candidates[0]
        return x, y
    return None


def _looks_like_support_deck_page(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.16) : int(height * 0.22), int(width * 0.04) : int(width * 0.96)]
    card_grid = hsv[int(height * 0.22) : int(height * 0.64), int(width * 0.04) : int(width * 0.96)]
    type_icons = hsv[int(height * 0.62) : int(height * 0.70), int(width * 0.08) : int(width * 0.92)]
    auto_button = hsv[int(height * 0.69) : int(height * 0.76), int(width * 0.48) : int(width * 0.94)]
    start_button = hsv[int(height * 0.80) : int(height * 0.89), int(width * 0.25) : int(width * 0.75)]
    if (
        header.size == 0
        or card_grid.size == 0
        or type_icons.size == 0
        or auto_button.size == 0
        or start_button.size == 0
    ):
        return False

    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    header_white = hooks.np.mean((header[:, :, 1] < 65) & (header[:, :, 2] > 175))
    card_saturated = hooks.np.mean((card_grid[:, :, 1] > 70) & (card_grid[:, :, 2] > 90))
    card_pink = hooks.np.mean(
        (card_grid[:, :, 0] >= 135)
        & (card_grid[:, :, 0] <= 175)
        & (card_grid[:, :, 1] > 60)
        & (card_grid[:, :, 2] > 90)
    )
    icon_white = hooks.np.mean((type_icons[:, :, 1] < 65) & (type_icons[:, :, 2] > 175))
    auto_green = hooks.np.mean(
        (auto_button[:, :, 0] >= 38)
        & (auto_button[:, :, 0] <= 92)
        & (auto_button[:, :, 1] > 70)
        & (auto_button[:, :, 2] > 80)
    )
    start_green = hooks.np.mean(
        (start_button[:, :, 0] >= 38)
        & (start_button[:, :, 0] <= 92)
        & (start_button[:, :, 1] > 70)
        & (start_button[:, :, 2] > 80)
    )
    start_orange = hooks.np.mean(
        (start_button[:, :, 0] >= 5)
        & (start_button[:, :, 0] <= 38)
        & (start_button[:, :, 1] > 70)
        & (start_button[:, :, 2] > 100)
    )
    start_white = hooks.np.mean((start_button[:, :, 1] < 65) & (start_button[:, :, 2] > 175))
    return bool(
        header_green > 0.25
        and header_white > 0.25
        and card_saturated > 0.35
        and card_pink > 0.08
        and icon_white > 0.55
        and auto_green > 0.40
        and start_green > 0.50
        and start_orange > 0.15
        and start_white < 0.20
    )


def _looks_like_scenario_select_page(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_left = hsv[int(height * 0.10) : int(height * 0.18), 0 : int(width * 0.35)]
    center_hero = hsv[int(height * 0.18) : int(height * 0.78), int(width * 0.05) : int(width * 0.95)]
    continue_button = hsv[int(height * 0.80) : int(height * 0.90), int(width * 0.25) : int(width * 0.75)]
    bottom_nav = hsv[int(height * 0.90) : height, :]
    if top_left.size == 0 or center_hero.size == 0 or continue_button.size == 0 or bottom_nav.size == 0:
        return False
    top_blue = hooks.np.mean(
        (top_left[:, :, 0] >= 85)
        & (top_left[:, :, 0] <= 125)
        & (top_left[:, :, 1] > 60)
        & (top_left[:, :, 2] > 90)
    )
    top_purple = hooks.np.mean(
        (top_left[:, :, 0] >= 120)
        & (top_left[:, :, 0] <= 155)
        & (top_left[:, :, 1] > 30)
        & (top_left[:, :, 2] > 70)
    )
    hero_saturated = hooks.np.mean((center_hero[:, :, 1] > 70) & (center_hero[:, :, 2] > 90))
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
    nav_blue = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 85)
        & (bottom_nav[:, :, 0] <= 125)
        & (bottom_nav[:, :, 1] > 60)
        & (bottom_nav[:, :, 2] > 90)
    )
    return bool(
        top_blue > 0.18
        and top_purple > 0.18
        and hero_saturated > 0.42
        and continue_green > 0.55
        and nav_green > 0.25
        and nav_blue > 0.05
    )
