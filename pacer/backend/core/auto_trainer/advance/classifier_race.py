"""Race list, race day, race detail and entry recognition."""
from __future__ import annotations

from typing import Any

import numpy as np


def _looks_like_race_list(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    if hooks.SafeAdvancePlanner._looks_like_race_participant_list(img):
        return True
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    card_region = hsv[
        int(height * 0.55) : int(height * 0.82),
        int(width * 0.02) : int(width * 0.98),
    ]
    bottom_region = hsv[int(height * 0.80) : height, :]
    title_region = hsv[0 : int(height * 0.08), 0 : int(width * 0.35)]
    if card_region.size == 0 or bottom_region.size == 0 or title_region.size == 0:
        return False
    title_blue = hooks.np.mean(
        (title_region[:, :, 0] >= 85)
        & (title_region[:, :, 0] <= 125)
        & (title_region[:, :, 1] > 60)
        & (title_region[:, :, 2] > 90)
    )
    card_white = hooks.np.mean((card_region[:, :, 1] < 60) & (card_region[:, :, 2] > 175))
    card_blue = hooks.np.mean(
        (card_region[:, :, 0] >= 85)
        & (card_region[:, :, 0] <= 125)
        & (card_region[:, :, 1] > 60)
        & (card_region[:, :, 2] > 90)
    )
    card_orange = hooks.np.mean(
        (card_region[:, :, 0] >= 5)
        & (card_region[:, :, 0] <= 38)
        & (card_region[:, :, 1] > 70)
        & (card_region[:, :, 2] > 100)
    )
    card_red = hooks.np.mean(
        ((card_region[:, :, 0] <= 8) | (card_region[:, :, 0] >= 170))
        & (card_region[:, :, 1] > 70)
        & (card_region[:, :, 2] > 100)
    )
    bottom_white = hooks.np.mean((bottom_region[:, :, 1] < 60) & (bottom_region[:, :, 2] > 175))
    entry_zone = hsv[int(height * 0.80) : int(height * 0.90), int(width * 0.25) : int(width * 0.75)]
    entry_green = hooks.np.mean(
        (entry_zone[:, :, 0] >= 38)
        & (entry_zone[:, :, 0] <= 92)
        & (entry_zone[:, :, 1] > 70)
        & (entry_zone[:, :, 2] > 80)
    )
    if (
        entry_green < 0.30
        and hooks.SpeedTogglePlanner._bottom_skip_state(img) in {"on", "off"}
        and (
            hooks.SafeAdvancePlanner._looks_like_training_result_dialogue(img)
            or hooks.SafeAdvancePlanner._looks_like_blocking_bottom_dialogue(img)
        )
    ):
        return False
    modal_header = hsv[int(height * 0.22) : int(height * 0.31), int(width * 0.01) : int(width * 0.99)]
    modal_body = hsv[int(height * 0.31) : int(height * 0.79), int(width * 0.01) : int(width * 0.99)]
    modal_buttons = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.05) : int(width * 0.95)]
    modal_header_green = hooks.np.mean(
        (modal_header[:, :, 0] >= 38)
        & (modal_header[:, :, 0] <= 92)
        & (modal_header[:, :, 1] > 70)
        & (modal_header[:, :, 2] > 80)
    )
    modal_body_white = hooks.np.mean((modal_body[:, :, 1] < 65) & (modal_body[:, :, 2] > 170))
    modal_body_blue = hooks.np.mean(
        (modal_body[:, :, 0] >= 85)
        & (modal_body[:, :, 0] <= 125)
        & (modal_body[:, :, 1] > 60)
        & (modal_body[:, :, 2] > 90)
    )
    modal_buttons_green = hooks.np.mean(
        (modal_buttons[:, :, 0] >= 38)
        & (modal_buttons[:, :, 0] <= 92)
        & (modal_buttons[:, :, 1] > 70)
        & (modal_buttons[:, :, 2] > 80)
    )
    race_detail_modal = (
        modal_header_green > 0.35
        and modal_body_white > 0.55
        and modal_body_blue > 0.06
        and modal_buttons_green > 0.15
    )
    return bool(
        race_detail_modal
        or (
            card_white > 0.65
            and bottom_white > 0.65
            and (
                card_blue > 0.14
                or (entry_green > 0.30 and (card_blue + card_orange + card_red) > 0.15)
                or (title_blue > 0.30 and entry_green > 0.40 and card_orange > 0.08)
                or (
                    title_blue > 0.20
                    and (card_blue > 0.07 or (card_blue + card_orange) > 0.18)
                )
            )
        )
    )


def _looks_like_race_participant_list(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.05) : int(height * 0.10), int(width * 0.02) : int(width * 0.98)]
    rows = hsv[int(height * 0.15) : int(height * 0.82), int(width * 0.02) : int(width * 0.98)]
    bottom_button = hsv[int(height * 0.86) : int(height * 0.96), int(width * 0.20) : int(width * 0.80)]
    right_scroll = hsv[int(height * 0.12) : int(height * 0.86), int(width * 0.94) : int(width * 0.99)]
    if header.size == 0 or rows.size == 0 or bottom_button.size == 0 or right_scroll.size == 0:
        return False
    header_white = hooks.np.mean((header[:, :, 1] < 60) & (header[:, :, 2] > 175))
    rows_white = hooks.np.mean((rows[:, :, 1] < 60) & (rows[:, :, 2] > 175))
    button_green = hooks.np.mean(
        (bottom_button[:, :, 0] >= 38)
        & (bottom_button[:, :, 0] <= 92)
        & (bottom_button[:, :, 1] > 70)
        & (bottom_button[:, :, 2] > 80)
    )
    scroll_white = hooks.np.mean((right_scroll[:, :, 1] < 60) & (right_scroll[:, :, 2] > 175))
    return bool(header_white > 0.55 and rows_white > 0.65 and button_green > 0.45 and scroll_white > 0.50)


def _looks_like_race_day_main_menu(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    if hooks.SafeAdvancePlanner._looks_like_grand_masters_final_race_day_main_menu(img):
        return True
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    practice = hsv[
        int(height * 0.73) : int(height * 0.84),
        int(width * 0.26) : int(width * 0.74),
    ]
    date_badge = hsv[
        int(height * 0.02) : int(height * 0.16),
        0 : int(width * 0.23),
    ]
    top_goal = hsv[
        int(height * 0.05) : int(height * 0.18),
        int(width * 0.20) : int(width * 0.99),
    ]
    attribute_strip = hsv[
        int(height * 0.69) : int(height * 0.77),
        :,
    ]
    attribute_strip_gray = hooks.cv2.cvtColor(
        img[int(height * 0.69) : int(height * 0.77), :],
        hooks.cv2.COLOR_BGR2GRAY,
    )
    bottom_actions = hsv[int(height * 0.76) : int(height * 0.92), :]
    if (
        practice.size == 0
        or date_badge.size == 0
        or top_goal.size == 0
        or attribute_strip.size == 0
        or attribute_strip_gray.size == 0
        or bottom_actions.size == 0
    ):
        return False

    date_red = hooks.np.mean(
        ((date_badge[:, :, 0] <= 8) | (date_badge[:, :, 0] >= 170))
        & (date_badge[:, :, 1] > 70)
        & (date_badge[:, :, 2] > 100)
    )
    date_orange = hooks.np.mean(
        (date_badge[:, :, 0] >= 5)
        & (date_badge[:, :, 0] <= 30)
        & (date_badge[:, :, 1] > 70)
        & (date_badge[:, :, 2] > 100)
    )
    date_white = hooks.np.mean((date_badge[:, :, 1] < 70) & (date_badge[:, :, 2] > 170))
    top_goal_white = hooks.np.mean((top_goal[:, :, 1] < 70) & (top_goal[:, :, 2] > 170))
    top_goal_saturated = hooks.np.mean((top_goal[:, :, 1] > 70) & (top_goal[:, :, 2] > 90))
    practice_red = hooks.np.mean(
        ((practice[:, :, 0] <= 8) | (practice[:, :, 0] >= 170))
        & (practice[:, :, 1] > 70)
        & (practice[:, :, 2] > 100)
    )
    practice_orange = hooks.np.mean(
        (practice[:, :, 0] >= 5)
        & (practice[:, :, 0] <= 30)
        & (practice[:, :, 1] > 70)
        & (practice[:, :, 2] > 100)
    )
    practice_pink = hooks.np.mean(
        (practice[:, :, 0] >= 140)
        & (practice[:, :, 0] <= 175)
        & (practice[:, :, 1] > 50)
        & (practice[:, :, 2] > 100)
    )
    practice_blue = hooks.np.mean(
        (practice[:, :, 0] >= 85)
        & (practice[:, :, 0] <= 125)
        & (practice[:, :, 1] > 60)
        & (practice[:, :, 2] > 90)
    )
    bottom_green = hooks.np.mean(
        (bottom_actions[:, :, 0] >= 38)
        & (bottom_actions[:, :, 0] <= 92)
        & (bottom_actions[:, :, 1] > 70)
        & (bottom_actions[:, :, 2] > 80)
    )
    bottom_blue = hooks.np.mean(
        (bottom_actions[:, :, 0] >= 85)
        & (bottom_actions[:, :, 0] <= 125)
        & (bottom_actions[:, :, 1] > 60)
        & (bottom_actions[:, :, 2] > 90)
    )
    bottom_hot = hooks.np.mean(
        (
            ((bottom_actions[:, :, 0] <= 8) | (bottom_actions[:, :, 0] >= 170))
            | ((bottom_actions[:, :, 0] >= 5) & (bottom_actions[:, :, 0] <= 30))
            | ((bottom_actions[:, :, 0] >= 140) & (bottom_actions[:, :, 0] <= 175))
        )
        & (bottom_actions[:, :, 1] > 55)
        & (bottom_actions[:, :, 2] > 95)
    )
    attribute_strip_white = hooks.np.mean(
        (attribute_strip[:, :, 1] < 70)
        & (attribute_strip[:, :, 2] > 170)
    )
    attribute_strip_edge = hooks.np.mean(
        hooks.cv2.Canny(attribute_strip_gray, 80, 160) > 0
    )
    practice_hot = practice_red + practice_orange + practice_pink
    date_hot = date_red + date_orange
    return bool(
        0.25 < date_hot < 0.55
        and date_white > 0.30
        and top_goal_white > 0.55
        and top_goal_saturated < 0.40
        and practice_hot > 0.35
        and practice_red > 0.12
        and practice_orange < 0.40
        and practice_blue < 0.10
        and bottom_hot > 0.24
        and bottom_green < 0.08
        # Ordinary race-day pages carry a dense, pale five-attribute strip
        # immediately above the large race action.  Requiring its geometry
        # prevents a red training outfit from impersonating the race
        # button while keeping the dedicated final-race detector above.
        and attribute_strip_white > 0.42
        and attribute_strip_edge > 0.10
        # The race-day screen keeps the blue attribute strip immediately
        # above the action row.  Character/background drift can move that
        # strip into this coarse crop, so retain a bounded allowance while
        # the red date badge, goal panel, and hot race button remain the
        # primary positive evidence.
        and bottom_blue < 0.16
    )


def _looks_like_race_day_primary_action(hooks, img: np.ndarray) -> bool:
    """Confirm the large hot-coloured race action in the bottom centre.

    The atomic main-menu recognizer can accept a race-day frame because the
    three remaining actions still resemble ordinary career controls.  This
    local confirmation keeps a generic race-day colour heuristic from
    overriding a genuine training menu while giving the mandatory race
    button precedence over that atomic false positive.
    """
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    action = hsv[
        int(height * 0.78) : int(height * 0.92),
        int(width * 0.28) : int(width * 0.70),
    ]
    if action.size == 0:
        return False
    hue = action[:, :, 0]
    saturation = action[:, :, 1]
    value = action[:, :, 2]
    red = hooks.np.mean(
        ((hue <= 8) | (hue >= 170))
        & (saturation > 70)
        & (value > 100)
    )
    orange = hooks.np.mean(
        (hue >= 5)
        & (hue <= 30)
        & (saturation > 70)
        & (value > 100)
    )
    pink = hooks.np.mean(
        (hue >= 140)
        & (hue <= 175)
        & (saturation > 50)
        & (value > 100)
    )
    blue = hooks.np.mean(
        (hue >= 85)
        & (hue <= 125)
        & (saturation > 60)
        & (value > 90)
    )
    # The animated sparkle layer shifts the same race button between
    # orange and pink from frame to frame.  Treat their combined hot-colour
    # mass as stable evidence while retaining an independent red floor.
    return bool(red > 0.20 and orange + pink > 0.23 and blue < 0.18)


def _looks_like_wbc_race_hub(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(mask: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> float:
        crop = mask[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        if crop.size == 0:
            return 0.0
        return float(hooks.np.mean(crop))

    blue = (
        (hsv[:, :, 0] >= 85)
        & (hsv[:, :, 0] <= 130)
        & (hsv[:, :, 1] > 40)
        & (hsv[:, :, 2] > 80)
    )
    gold = (
        (hsv[:, :, 0] >= 15)
        & (hsv[:, :, 0] <= 35)
        & (hsv[:, :, 1] > 60)
        & (hsv[:, :, 2] > 120)
    )
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    pink = (
        (hsv[:, :, 0] >= 140)
        & (hsv[:, :, 0] <= 175)
        & (hsv[:, :, 1] > 60)
        & (hsv[:, :, 2] > 100)
    )
    white = (hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 175)

    title_blue = ratio(blue, 0.15, 0.90, 0.08, 0.30)
    title_gold = ratio(gold, 0.15, 0.90, 0.08, 0.30)
    title_center_gold = ratio(gold, 0.25, 0.75, 0.10, 0.25)
    title_white = ratio(white, 0.15, 0.90, 0.08, 0.30)
    left_white = ratio(white, 0.04, 0.48, 0.78, 0.90)
    left_green = ratio(green, 0.04, 0.48, 0.78, 0.90)
    right_pink = ratio(pink, 0.48, 0.96, 0.76, 0.91)
    right_gold = ratio(gold, 0.48, 0.96, 0.76, 0.91)
    return bool(
        title_blue > 0.45
        and title_gold > 0.04
        and title_center_gold > 0.10
        and title_white < 0.25
        and (
            (left_white > 0.35 and left_green > 0.08)
            or (right_pink + right_gold > 0.30)
        )
    )


def _looks_like_wbc_entry_splash(hooks, cls, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height <= width:
        return False
    if (
        not cls._looks_like_training_top_hud(img)
        or not cls._looks_like_training_animation_controls(img)
        or cls._looks_like_training_home_controls(img)
        or cls._looks_like_blocking_bottom_dialogue(img)
    ):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y0: float,
        y1: float,
        x0: float,
        x1: float,
        mask: Callable[[hooks.np.ndarray], hooks.np.ndarray],
    ) -> float:
        region = hsv[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(mask(region))) if region.size else 0.0

    green = lambda region: (
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    gold = lambda region: (
        (region[:, :, 0] >= 15)
        & (region[:, :, 0] <= 35)
        & (region[:, :, 1] > 60)
        & (region[:, :, 2] > 120)
    )
    blue = lambda region: (
        (region[:, :, 0] >= 85)
        & (region[:, :, 0] <= 130)
        & (region[:, :, 1] > 40)
        & (region[:, :, 2] > 80)
    )
    white = lambda region: (
        (region[:, :, 1] < 60) & (region[:, :, 2] > 175)
    )
    return bool(
        ratio(0.16, 0.28, 0.00, 0.82, green) > 0.25
        and ratio(0.16, 0.28, 0.00, 0.82, blue) > 0.20
        and ratio(0.38, 0.56, 0.24, 0.76, gold) > 0.15
        and ratio(0.53, 0.67, 0.25, 0.75, green) > 0.05
        and ratio(0.53, 0.67, 0.25, 0.75, white) > 0.50
    )


def _looks_like_grand_masters_final_race_day_main_menu(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height or not hooks.SafeAdvancePlanner._looks_like_race_day_badge(img):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    left_action = hsv[
        int(height * 0.78) : int(height * 0.92),
        int(width * 0.02) : int(width * 0.30),
    ]
    center_action = hsv[
        int(height * 0.78) : int(height * 0.92),
        int(width * 0.28) : int(width * 0.70),
    ]
    right_action = hsv[
        int(height * 0.78) : int(height * 0.92),
        int(width * 0.70) : int(width * 0.98),
    ]
    action_band = hsv[int(height * 0.76) : int(height * 0.92), :]
    if (
        left_action.size == 0
        or center_action.size == 0
        or right_action.size == 0
        or action_band.size == 0
    ):
        return False

    left_cyan = hooks.np.mean(
        (left_action[:, :, 0] >= 80)
        & (left_action[:, :, 0] <= 110)
        & (left_action[:, :, 1] > 70)
        & (left_action[:, :, 2] > 90)
    )
    center_hot = hooks.np.mean(
        ((center_action[:, :, 0] <= 30) | (center_action[:, :, 0] >= 140))
        & (center_action[:, :, 1] > 55)
        & (center_action[:, :, 2] > 95)
    )
    right_red = hooks.np.mean(
        ((right_action[:, :, 0] <= 8) | (right_action[:, :, 0] >= 170))
        & (right_action[:, :, 1] > 70)
        & (right_action[:, :, 2] > 100)
    )
    band_green = hooks.np.mean(
        (action_band[:, :, 0] >= 38)
        & (action_band[:, :, 0] <= 92)
        & (action_band[:, :, 1] > 70)
        & (action_band[:, :, 2] > 80)
    )
    return bool(
        left_cyan > 0.12
        and center_hot > 0.60
        and right_red > 0.20
        and band_green < 0.05
    )


def _looks_like_race_detail_action_page(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    if perception.get("screen") != "bottom_action":
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_left = hsv[0 : int(height * 0.08), 0 : int(width * 0.20)]
    right_panel = hsv[
        int(height * 0.10) : int(height * 0.67),
        int(width * 0.48) : int(width * 0.98),
    ]
    bottom_buttons = hsv[
        int(height * 0.86) : int(height * 0.98),
        int(width * 0.15) : int(width * 0.85),
    ]
    if top_left.size == 0 or right_panel.size == 0 or bottom_buttons.size == 0:
        return False
    top_left_red = hooks.np.mean(
        ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
        & (top_left[:, :, 1] > 70)
        & (top_left[:, :, 2] > 100)
    )
    right_green = hooks.np.mean(
        (right_panel[:, :, 0] >= 38)
        & (right_panel[:, :, 0] <= 92)
        & (right_panel[:, :, 1] > 70)
        & (right_panel[:, :, 2] > 80)
    )
    right_white = hooks.np.mean((right_panel[:, :, 1] < 70) & (right_panel[:, :, 2] > 170))
    bottom_green = hooks.np.mean(
        (bottom_buttons[:, :, 0] >= 38)
        & (bottom_buttons[:, :, 0] <= 92)
        & (bottom_buttons[:, :, 1] > 70)
        & (bottom_buttons[:, :, 2] > 80)
    )
    return bool(
        top_left_red > 0.30
        and right_green > 0.05
        and right_white > 0.35
        and bottom_green > 0.10
    )


def _looks_like_strong_portrait_race_detail(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    title = hsv[
        int(height * 0.015) : int(height * 0.065),
        int(width * 0.04) : int(width * 0.96),
    ]
    backdrop = hsv[
        int(height * 0.06) : int(height * 0.70),
        0 : int(width * 0.48),
    ]
    right_panel = hsv[
        int(height * 0.10) : int(height * 0.67),
        int(width * 0.48) : int(width * 0.98),
    ]
    bottom_buttons = hsv[
        int(height * 0.86) : int(height * 0.98),
        int(width * 0.15) : int(width * 0.85),
    ]
    if (
        title.size == 0
        or backdrop.size == 0
        or right_panel.size == 0
        or bottom_buttons.size == 0
    ):
        return False
    title_white = hooks.np.mean(
        (title[:, :, 1] < 70) & (title[:, :, 2] > 170)
    )
    backdrop_red = hooks.np.mean(
        ((backdrop[:, :, 0] <= 8) | (backdrop[:, :, 0] >= 170))
        & (backdrop[:, :, 1] > 70)
        & (backdrop[:, :, 2] > 100)
    )
    right_green = hooks.np.mean(
        (right_panel[:, :, 0] >= 38)
        & (right_panel[:, :, 0] <= 92)
        & (right_panel[:, :, 1] > 70)
        & (right_panel[:, :, 2] > 80)
    )
    right_white = hooks.np.mean(
        (right_panel[:, :, 1] < 70) & (right_panel[:, :, 2] > 170)
    )
    bottom_green = hooks.np.mean(
        (bottom_buttons[:, :, 0] >= 38)
        & (bottom_buttons[:, :, 0] <= 92)
        & (bottom_buttons[:, :, 1] > 70)
        & (bottom_buttons[:, :, 2] > 80)
    )
    bottom_dark = hooks.np.mean(bottom_buttons[:, :, 2] < 95)
    return bool(
        0.50 < title_white < 0.90
        and backdrop_red > 0.25
        and right_green > 0.10
        and 0.12 < right_white < 0.35
        and bottom_green > 0.12
        and bottom_dark > 0.35
    )


def _looks_like_gur_race_entry(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    if hooks.SafeAdvancePlanner._looks_like_blocking_bottom_dialogue(img):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    button = hsv[int(height * 0.72) : int(height * 0.94), int(width * 0.40) : int(width * 0.92)]
    title = hsv[int(height * 0.05) : int(height * 0.28), int(width * 0.05) : int(width * 0.95)]
    if button.size == 0 or title.size == 0:
        return False
    pink = hooks.np.mean(
        (button[:, :, 0] >= 140)
        & (button[:, :, 0] <= 175)
        & (button[:, :, 1] > 60)
        & (button[:, :, 2] > 90)
    )
    green = hooks.np.mean(
        (button[:, :, 0] >= 38)
        & (button[:, :, 0] <= 92)
        & (button[:, :, 1] > 70)
        & (button[:, :, 2] > 80)
    )
    red = hooks.np.mean(
        ((button[:, :, 0] <= 8) | (button[:, :, 0] >= 170))
        & (button[:, :, 1] > 70)
        & (button[:, :, 2] > 100)
    )
    white = hooks.np.mean((button[:, :, 1] < 60) & (button[:, :, 2] > 175))
    title_cyan = hooks.np.mean(
        (title[:, :, 0] >= 85)
        & (title[:, :, 0] <= 105)
        & (title[:, :, 1] > 60)
        & (title[:, :, 2] > 90)
    )
    title_white = hooks.np.mean((title[:, :, 1] < 60) & (title[:, :, 2] > 175))
    return bool(
        pink > 0.07
        and green > 0.06
        and red > 0.08
        and white > 0.25
        and title_cyan > 0.08
        and title_white > 0.08
    )
