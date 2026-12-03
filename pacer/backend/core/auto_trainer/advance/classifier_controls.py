"""Skip controls, confirmation panels and result buttons."""
from __future__ import annotations

from typing import Any

import numpy as np


def _looks_like_bottom_skip_off_pill(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[
        int(height * 0.94) : int(height * 0.995),
        int(width * 0.22) : int(width * 0.47),
    ]
    if region.size == 0:
        return False
    white = hooks.np.mean((region[:, :, 1] < 65) & (region[:, :, 2] > 170))
    brown = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 30)
        & (region[:, :, 1] > 45)
        & (region[:, :, 2] > 70)
    )
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    return bool(white > 0.25 and brown > 0.025 and green < 0.05)


def _looks_like_dialogue_continue_arrow(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    arrow = hsv[
        int(height * 0.84) : int(height * 0.91),
        int(width * 0.80) : int(width * 0.93),
    ]
    if arrow.size == 0:
        return False
    green = hooks.np.mean(
        (arrow[:, :, 0] >= 38)
        & (arrow[:, :, 0] <= 92)
        & (arrow[:, :, 1] > 70)
        & (arrow[:, :, 2] > 80)
    )
    blue = hooks.np.mean(
        (arrow[:, :, 0] >= 100)
        & (arrow[:, :, 0] <= 140)
        & (arrow[:, :, 1] > 40)
        & (arrow[:, :, 2] > 70)
    )
    return bool(green > 0.06 or blue > 0.08)


def _looks_like_support_card_event_dialogue(
    hooks,
    cls,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if "协助卡事件" not in normalized:
        return False
    return bool(
        cls._looks_like_training_top_hud(img)
        and cls._looks_like_large_bottom_dialogue(img)
        and cls._looks_like_dialogue_continue_arrow(img)
        and not cls._looks_like_training_home_controls(img)
        and not cls._looks_like_confirm_modal_panel(img)
        and not hooks.detect_event_option_layout(img)["points"]
    )


def _looks_like_confirm_modal_panel(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.22) : int(height * 0.30), int(width * 0.02) : int(width * 0.98)]
    confirm_zone = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.50) : int(width * 0.95)]
    if header.size == 0 or confirm_zone.size == 0:
        return False
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    confirm_green = hooks.np.mean(
        (confirm_zone[:, :, 0] >= 38)
        & (confirm_zone[:, :, 0] <= 92)
        & (confirm_zone[:, :, 1] > 70)
        & (confirm_zone[:, :, 2] > 80)
    )
    return bool(header_green > 0.30 and confirm_green > 0.20)


def _looks_like_training_success_result(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    title = hsv[int(height * 0.15) : int(height * 0.25), : int(width * 0.75)]
    cards = hsv[int(height * 0.72) : int(height * 0.94), int(width * 0.02) : int(width * 0.98)]
    if title.size == 0 or cards.size == 0:
        return False
    title_green = hooks.np.mean(
        (title[:, :, 0] >= 38)
        & (title[:, :, 0] <= 92)
        & (title[:, :, 1] > 70)
        & (title[:, :, 2] > 80)
    )
    card_blue = hooks.np.mean(
        (cards[:, :, 0] >= 85)
        & (cards[:, :, 0] <= 125)
        & (cards[:, :, 1] > 45)
        & (cards[:, :, 2] > 70)
    )
    card_gray = hooks.np.mean((cards[:, :, 1] < 55) & (cards[:, :, 2] > 80) & (cards[:, :, 2] < 210))
    card_white = hooks.np.mean((cards[:, :, 1] < 60) & (cards[:, :, 2] > 175))
    card_orange = hooks.np.mean(
        (cards[:, :, 0] >= 5)
        & (cards[:, :, 0] <= 35)
        & (cards[:, :, 1] > 60)
        & (cards[:, :, 2] > 120)
    )
    return bool(
        title_green > 0.15
        and card_blue > 0.16
        and card_gray > 0.12
        and card_white > 0.35
        and card_orange > 0.07
    )


def _bottom_center_primary_green_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    buttons = perception.get("buttons", [])
    if not isinstance(buttons, list):
        return None
    for button in buttons:
        if not isinstance(button, dict):
            continue
        if button.get("kind") != "primary_green":
            continue
        center = button.get("center")
        bbox = button.get("bbox")
        if (
            not isinstance(center, tuple)
            or len(center) != 2
            or not isinstance(bbox, tuple)
            or len(bbox) != 4
        ):
            continue
        center_x, center_y = center
        _, _, box_w, box_h = bbox
        if (
            width * 0.30 <= center_x <= width * 0.70
            and center_y >= height * 0.78
            and box_w >= width * 0.22
            and box_h >= height * 0.04
        ):
            return int(center_x), int(center_y)
    return None


def _looks_like_active_bottom_skip_button(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[int(height * 0.925) : int(height * 0.985), int(width * 0.20) : int(width * 0.48)]
    if region.size == 0:
        return False
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    white = hooks.np.mean((region[:, :, 1] < 60) & (region[:, :, 2] > 175))
    return bool(green > 0.22 and white < 0.50)


def _looks_like_bottom_skip_toggle_off_control(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[int(height * 0.925) : int(height * 0.985), int(width * 0.20) : int(width * 0.48)]
    if region.size == 0:
        return False
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    white = hooks.np.mean((region[:, :, 1] < 70) & (region[:, :, 2] > 170))
    gray = hooks.np.mean((region[:, :, 1] < 60) & (region[:, :, 2] > 80) & (region[:, :, 2] < 210))
    brown = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 30)
        & (region[:, :, 1] > 50)
        & (region[:, :, 2] > 70)
    )
    orange = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 35)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 120)
    )
    return bool(green < 0.05 and white > 0.15 and gray > 0.25 and (brown > 0.02 or orange > 0.02))


def _looks_like_live_bottom_skip_toggle_off_control(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[int(height * 0.925) : int(height * 0.985), int(width * 0.20) : int(width * 0.48)]
    if region.size == 0:
        return False
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    white = hooks.np.mean((region[:, :, 1] < 70) & (region[:, :, 2] > 170))
    gray_edge = hooks.np.mean(
        (region[:, :, 1] < 60)
        & (region[:, :, 2] > 80)
        & (region[:, :, 2] < 210)
    )
    brown_or_orange = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 35)
        & (region[:, :, 1] > 50)
        & (region[:, :, 2] > 70)
    )
    return bool(
        green < 0.05
        and white > 0.35
        and 0.02 < gray_edge < 0.18
        and brown_or_orange > 0.05
    )


def _looks_like_race_story_skip_toggle_off_control(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    region = hsv[int(height * 0.925) : int(height * 0.985), int(width * 0.20) : int(width * 0.48)]
    if region.size == 0:
        return False
    green = hooks.np.mean(
        (region[:, :, 0] >= 38)
        & (region[:, :, 0] <= 92)
        & (region[:, :, 1] > 70)
        & (region[:, :, 2] > 80)
    )
    white = hooks.np.mean((region[:, :, 1] < 70) & (region[:, :, 2] > 170))
    brown_or_orange = hooks.np.mean(
        (region[:, :, 0] >= 5)
        & (region[:, :, 0] <= 35)
        & (region[:, :, 1] > 50)
        & (region[:, :, 2] > 70)
    )
    return bool(green < 0.05 and white > 0.20 and brown_or_orange > 0.035)


def _looks_like_ready_wisdom_fragment_panel(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    panel = hsv[int(height * 0.28) : int(height * 0.56), int(width * 0.02) : int(width * 0.21)]
    if panel.size == 0:
        return False
    saturated = hooks.np.mean((panel[:, :, 1] > 80) & (panel[:, :, 2] > 100))
    gray = hooks.np.mean((panel[:, :, 1] < 50) & (panel[:, :, 2] > 80) & (panel[:, :, 2] < 230))
    red = hooks.np.mean(
        ((panel[:, :, 0] <= 8) | (panel[:, :, 0] >= 170))
        & (panel[:, :, 1] > 70)
        & (panel[:, :, 2] > 100)
    )
    yellow = hooks.np.mean(
        (panel[:, :, 0] >= 18)
        & (panel[:, :, 0] <= 38)
        & (panel[:, :, 1] > 70)
        & (panel[:, :, 2] > 120)
    )
    return bool(saturated > 0.34 and gray < 0.10 and red > 0.12 and yellow > 0.10)
