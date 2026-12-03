"""Training and race dialogue, nameplates and story controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _looks_like_training_result_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    lower = hsv[int(height * 0.68) : int(height * 0.93), int(width * 0.02) : int(width * 0.98)]
    if lower.size == 0:
        return False
    white = hooks.np.mean((lower[:, :, 1] < 60) & (lower[:, :, 2] > 175))
    graywhite = hooks.np.mean((lower[:, :, 1] < 90) & (lower[:, :, 2] > 120))
    red_or_orange = hooks.np.mean(
        (
            ((lower[:, :, 0] <= 12) | ((lower[:, :, 0] >= 170) & (lower[:, :, 0] <= 179)))
            | ((lower[:, :, 0] >= 5) & (lower[:, :, 0] <= 30))
        )
        & (lower[:, :, 1] > 70)
        & (lower[:, :, 2] > 100)
    )
    return bool(
        (white > 0.16 and red_or_orange > 0.01)
        or (graywhite > 0.52 and red_or_orange > 0.05)
    )


def _looks_like_training_hud_dialogue_box(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2GRAY)
    y1, y2 = int(height * 0.55), int(height * 0.64)
    x1, x2 = int(width * 0.50), int(width * 0.80)
    region = hsv[y1:y2, x1:x2]
    gray_region = gray[y1:y2, x1:x2]
    if region.size == 0 or gray_region.size == 0:
        return False
    white = hooks.np.mean((region[:, :, 1] < 60) & (region[:, :, 2] > 175))
    graywhite = hooks.np.mean((region[:, :, 1] < 90) & (region[:, :, 2] > 120))
    edges = hooks.cv2.Canny(gray_region, 60, 150)
    edge_ratio = hooks.np.mean(edges > 0)
    if white > 0.84 and graywhite > 0.86 and edge_ratio < 0.13:
        return True

    banner = gray[int(height * 0.47) : int(height * 0.55), :]
    text_panel = hsv[
        int(height * 0.54) : int(height * 0.64),
        int(width * 0.30) : int(width * 0.83),
    ]
    if banner.size == 0 or text_panel.size == 0:
        return False
    banner_dark = hooks.np.mean(banner < 80)
    panel_white = hooks.np.mean((text_panel[:, :, 1] < 60) & (text_panel[:, :, 2] > 175))
    panel_graywhite = hooks.np.mean((text_panel[:, :, 1] < 90) & (text_panel[:, :, 2] > 120))
    return bool(banner_dark > 0.18 and panel_white > 0.78 and panel_graywhite > 0.82)


def _looks_like_training_story_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    dialogue = hsv[
        int(height * 0.70) : int(height * 0.90),
        int(width * 0.02) : int(width * 0.98),
    ]
    bottom = hsv[int(height * 0.88) : height, :]
    top_left = hsv[0 : int(height * 0.20), 0 : int(width * 0.30)]
    if dialogue.size == 0 or bottom.size == 0 or top_left.size == 0:
        return False
    dialogue_white = hooks.np.mean(
        (dialogue[:, :, 1] < 65) & (dialogue[:, :, 2] > 170)
    )
    bottom_white = hooks.np.mean((bottom[:, :, 1] < 65) & (bottom[:, :, 2] > 170))
    hud_red = hooks.np.mean(
        ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
        & (top_left[:, :, 1] > 70)
        & (top_left[:, :, 2] > 120)
    )
    return bool(dialogue_white > 0.48 and bottom_white < 0.35 and hud_red > 0.08)


def _looks_like_dimmed_training_narration(hooks, cls, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height or not cls._looks_like_training_top_hud(img):
        return False
    if not cls._looks_like_active_bottom_skip_button(img):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    panel = hsv[
        int(height * 0.72) : int(height * 0.89),
        int(width * 0.03) : int(width * 0.97),
    ]
    if panel.size == 0:
        return False
    graywhite = hooks.np.mean((panel[:, :, 1] < 90) & (panel[:, :, 2] > 100))
    dark_text = hooks.np.mean(panel[:, :, 2] < 100)
    brown_text = hooks.np.mean(
        (panel[:, :, 0] >= 5)
        & (panel[:, :, 0] <= 30)
        & (panel[:, :, 1] > 35)
        & (panel[:, :, 2] > 45)
    )
    return bool(graywhite > 0.75 and dark_text > 0.08 and brown_text > 0.02)


def _race_day_story_dialogue_action(
    hooks,
    cls,
    evidence: dict[str, Any],
    img: np.ndarray,
) -> dict[str, Any] | None:
    if not cls._looks_like_race_day_story_dialogue(img):
        return None
    if cls._menu_panel_close_button(img) is not None:
        return None
    height, width = img.shape[:2]
    skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
    if skip_state == "on":
        return None
    if (
        skip_state == "off"
        or cls._looks_like_bottom_skip_toggle_off_control(img)
        or cls._looks_like_race_story_skip_toggle_off_control(img)
    ):
        return cls._enable_bottom_skip_toggle(evidence, img)
    return cls._advance_bottom_dialogue(evidence, img)


def _looks_like_race_day_story_dialogue(hooks, cls, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width or not cls._looks_like_blocking_bottom_dialogue(img):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_left = hsv[0 : int(height * 0.18), 0 : int(width * 0.24)]
    goal_band = hsv[int(height * 0.05) : int(height * 0.17), int(width * 0.20) : int(width * 0.98)]
    if top_left.size == 0 or goal_band.size == 0:
        return False
    red = (
        ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
        & (top_left[:, :, 1] > 70)
        & (top_left[:, :, 2] > 110)
    )
    band_white = hooks.np.mean((goal_band[:, :, 1] < 70) & (goal_band[:, :, 2] > 170))
    band_red_or_orange = hooks.np.mean(
        (
            ((goal_band[:, :, 0] <= 8) | (goal_band[:, :, 0] >= 170))
            | ((goal_band[:, :, 0] >= 5) & (goal_band[:, :, 0] <= 35))
        )
        & (goal_band[:, :, 1] > 70)
        & (goal_band[:, :, 2] > 100)
    )
    return bool(hooks.np.mean(red) > 0.12 and band_white > 0.30 and band_red_or_orange > 0.05)


def _looks_like_race_day_badge(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    badge_text = hsv[int(height * 0.03) : int(height * 0.13), int(width * 0.04) : int(width * 0.12)]
    if badge_text.size == 0:
        return False
    orange = hooks.np.mean(
        (badge_text[:, :, 0] >= 5)
        & (badge_text[:, :, 0] <= 35)
        & (badge_text[:, :, 1] > 70)
        & (badge_text[:, :, 2] > 100)
    )
    red = hooks.np.mean(
        ((badge_text[:, :, 0] <= 8) | (badge_text[:, :, 0] >= 170))
        & (badge_text[:, :, 1] > 70)
        & (badge_text[:, :, 2] > 110)
    )
    white = hooks.np.mean((badge_text[:, :, 1] < 70) & (badge_text[:, :, 2] > 170))
    return bool(orange > 0.16 and red > 0.25 and white > 0.30)


def _looks_like_blocking_bottom_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.70) : int(height * 0.92), int(width * 0.02) : int(width * 0.98)]
    nameplate = hsv[int(height * 0.68) : int(height * 0.78), int(width * 0.02) : int(width * 0.55)]
    if bottom.size == 0 or nameplate.size == 0:
        return False
    bottom_graywhite = hooks.np.mean((bottom[:, :, 1] < 110) & (bottom[:, :, 2] > 100))
    nameplate_green = hooks.np.mean(
        (nameplate[:, :, 0] >= 38)
        & (nameplate[:, :, 0] <= 92)
        & (nameplate[:, :, 1] > 50)
        & (nameplate[:, :, 2] > 60)
    )
    nameplate_blue = hooks.np.mean(
        (nameplate[:, :, 0] >= 90)
        & (nameplate[:, :, 0] <= 125)
        & (nameplate[:, :, 1] > 40)
        & (nameplate[:, :, 2] > 60)
    )
    return bool(bottom_graywhite > 0.60 and (nameplate_green > 0.20 or nameplate_blue > 0.20))


def _global_home_greeting_dialogue_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    if screen_text.get("dangerous") or screen_text.get("resource_terms"):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if "开始训练前" not in normalized or "得先去买" not in normalized:
        return None
    height, width = img.shape[:2]
    if (height, width) != (1280, 720):
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    dialogue = hsv[
        int(height * 0.55) : int(height * 0.68),
        int(width * 0.08) : int(width * 0.72),
    ]
    if dialogue.size == 0:
        return None
    dialogue_light = hooks.np.mean(
        (dialogue[:, :, 1] < 110) & (dialogue[:, :, 2] > 120)
    )
    if dialogue_light < 0.70:
        return None
    return 360, 800


def _looks_like_main_menu_short_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    red = (
        ((hsv[:, :, 0] <= 12) | (hsv[:, :, 0] >= 170))
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 100)
    )
    white = (hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 170)
    orange = (
        (hsv[:, :, 0] >= 5)
        & (hsv[:, :, 0] <= 35)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 100)
    )
    gray = (hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 80) & (hsv[:, :, 2] < 190)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )

    def ratio(mask: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> float:
        crop = mask[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]
        if crop.size == 0:
            return 0.0
        return float(hooks.np.mean(crop))

    top_red = ratio(red, 0.0, 0.30, 0.0, 0.20)
    mid_white = ratio(white, 0.30, 0.83, 0.54, 0.64)
    dialogue_white = ratio(white, 0.02, 0.98, 0.68, 0.93)
    bottom_green = ratio(green, 0.20, 0.48, 0.925, 0.985)
    top_green = ratio(green, 0.0, 1.0, 0.0, 0.14)
    effect_badge_orange = ratio(orange, 0.0, 0.22, 0.48, 0.56)
    effect_badge_white = ratio(white, 0.0, 0.22, 0.48, 0.56)
    effect_badge_green = ratio(green, 0.0, 0.22, 0.48, 0.56)
    connect_orange = ratio(orange, 0.70, 0.99, 0.04, 0.13)
    connect_gray = ratio(gray, 0.70, 0.99, 0.04, 0.13)
    connect_white = ratio(white, 0.70, 0.99, 0.04, 0.13)
    final_phase_context = (
        (
            0.243 < effect_badge_orange < 0.28
            and effect_badge_white > 0.45
            and effect_badge_green < 0.02
        )
        or (connect_orange > 0.15 and connect_gray > 0.25 and connect_white < 0.45)
    )
    return bool(
        top_red > 0.12
        and mid_white > 0.40
        and dialogue_white > 0.40
        and bottom_green < 0.35
        and top_green < 0.08
        and final_phase_context
    )


def _looks_like_hot_nameplate_bottom_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.70) : int(height * 0.92), int(width * 0.02) : int(width * 0.98)]
    nameplate = hsv[int(height * 0.68) : int(height * 0.78), int(width * 0.02) : int(width * 0.55)]
    if bottom.size == 0 or nameplate.size == 0:
        return False
    bottom_graywhite = hooks.np.mean((bottom[:, :, 1] < 110) & (bottom[:, :, 2] > 100))
    nameplate_hot = hooks.np.mean(
        (
            ((nameplate[:, :, 0] <= 8) | (nameplate[:, :, 0] >= 170))
            | ((nameplate[:, :, 0] >= 5) & (nameplate[:, :, 0] <= 30))
            | ((nameplate[:, :, 0] >= 140) & (nameplate[:, :, 0] <= 175))
        )
        & (nameplate[:, :, 1] > 50)
        & (nameplate[:, :, 2] > 80)
    )
    return bool(bottom_graywhite > 0.60 and nameplate_hot > 0.20)


def _looks_like_green_nameplate_bottom_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.70) : int(height * 0.92), int(width * 0.02) : int(width * 0.98)]
    nameplate = hsv[int(height * 0.68) : int(height * 0.78), int(width * 0.02) : int(width * 0.55)]
    if bottom.size == 0 or nameplate.size == 0:
        return False
    bottom_graywhite = hooks.np.mean((bottom[:, :, 1] < 110) & (bottom[:, :, 2] > 100))
    nameplate_green = hooks.np.mean(
        (nameplate[:, :, 0] >= 38)
        & (nameplate[:, :, 0] <= 92)
        & (nameplate[:, :, 1] > 50)
        & (nameplate[:, :, 2] > 60)
    )
    return bool(bottom_graywhite > 0.60 and nameplate_green > 0.20)


def _looks_like_colored_nameplate_bottom_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.70) : int(height * 0.92), int(width * 0.02) : int(width * 0.98)]
    nameplate = hsv[int(height * 0.68) : int(height * 0.78), int(width * 0.02) : int(width * 0.55)]
    if bottom.size == 0 or nameplate.size == 0:
        return False
    bottom_graywhite = hooks.np.mean((bottom[:, :, 1] < 110) & (bottom[:, :, 2] > 100))
    nameplate_colored = hooks.np.mean((nameplate[:, :, 1] > 70) & (nameplate[:, :, 2] > 100))
    return bool(bottom_graywhite > 0.60 and nameplate_colored > 0.20)


def _looks_like_story_dialogue_with_record_controls(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    nameplate = hsv[int(height * 0.72) : int(height * 0.83), int(width * 0.02) : int(width * 0.50)]
    left_skip = hsv[int(height * 0.93) : int(height * 0.995), int(width * 0.20) : int(width * 0.48)]
    record_area = hsv[int(height * 0.93) : int(height * 0.995), int(width * 0.58) : int(width * 0.78)]
    menu_area = hsv[int(height * 0.93) : int(height * 0.995), int(width * 0.78) : int(width * 0.98)]
    if nameplate.size == 0 or left_skip.size == 0 or record_area.size == 0 or menu_area.size == 0:
        return False
    nameplate_green = hooks.np.mean(
        (nameplate[:, :, 0] >= 38)
        & (nameplate[:, :, 0] <= 92)
        & (nameplate[:, :, 1] > 50)
        & (nameplate[:, :, 2] > 60)
    )
    left_skip_white = hooks.np.mean((left_skip[:, :, 1] < 65) & (left_skip[:, :, 2] > 170))
    record_graywhite = hooks.np.mean((record_area[:, :, 1] < 90) & (record_area[:, :, 2] > 120))
    menu_white = hooks.np.mean((menu_area[:, :, 1] < 65) & (menu_area[:, :, 2] > 170))
    return bool(
        nameplate_green > 0.20
        and left_skip_white > 0.18
        and record_graywhite > 0.40
        and menu_white > 0.45
    )
