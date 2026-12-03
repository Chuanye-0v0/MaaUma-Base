"""Grand Masters tutorial offer, topic and finish controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _grand_masters_tutorial_continue_button(
    hooks,
    self,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    candidate = hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    if candidate is None or candidate[1] < int(height * 0.90):
        return None

    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    white = (hsv[:, :, 1] < 55) & (hsv[:, :, 2] > 175)

    button_green = float(hooks.np.mean(green[1165:1250, 215:510]))
    carousel_green = float(hooks.np.mean(green[1142:1166, 300:430]))
    description_white = float(hooks.np.mean(white[970:1140, 8:712]))
    if (
        button_green > 0.75
        and carousel_green > 0.75
        and description_white > 0.75
    ):
        return int(candidate[0]), int(candidate[1])
    return None


def _grand_masters_tutorial_topic_menu_evidence(
    hooks,
    img: np.ndarray,
) -> dict[str, Any]:
    height, width = img.shape[:2]
    if width > height:
        return {"present": False, "reason": "landscape"}

    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    white = (hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 175)
    dark_text = (hsv[:, :, 1] > 30) & (hsv[:, :, 2] < 135)

    header_green = float(hooks.np.mean(green[210:290, 15:565]))
    option_rows = (343, 455, 567, 680, 792)
    option_white = [
        float(hooks.np.mean(white[y + 12 : y + 65, 35:650]))
        for y in option_rows
    ]
    option_dark_text = [
        float(hooks.np.mean(dark_text[y + 20 : y + 60, 65:330]))
        for y in option_rows
    ]
    skip_level = hooks.SpeedTogglePlanner._bottom_skip_level(img)
    candidate = bool(
        header_green >= 0.55
        and min(option_white[:4]) >= 0.78
        and skip_level in {"single", "double"}
    )
    fifth_row_confirmed = bool(
        option_white[4] >= 0.88
        and 0.05 <= option_dark_text[4] <= 0.18
        and min(option_dark_text[:4]) >= 0.15
    )
    return {
        "candidate": candidate,
        "present": bool(candidate and fifth_row_confirmed),
        "header_green": round(header_green, 4),
        "option_white": [round(value, 4) for value in option_white],
        "option_dark_text": [round(value, 4) for value in option_dark_text],
        "fifth_row_confirmed": fifth_row_confirmed,
        "skip_level": skip_level,
    }


def _grand_masters_tutorial_offer_evidence(
    hooks,
    img: np.ndarray,
) -> dict[str, Any]:
    height, width = img.shape[:2]
    if width > height:
        return {"candidate": False, "reason": "landscape"}

    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    white = (hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 175)
    dark_text = (hsv[:, :, 1] > 30) & (hsv[:, :, 2] < 135)
    header_green = float(hooks.np.mean(green[210:290, 15:565]))
    option_rows = (680, 792)
    option_white = [
        float(hooks.np.mean(white[y + 12 : y + 65, 35:650]))
        for y in option_rows
    ]
    option_dark_text = [
        float(hooks.np.mean(dark_text[y + 20 : y + 60, 65:330]))
        for y in option_rows
    ]
    option_layout = hooks.detect_event_option_layout(img)
    option_count = int(option_layout["option_count"])
    skip_level = hooks.SpeedTogglePlanner._bottom_skip_level(img)
    candidate = bool(
        header_green >= 0.55
        and min(option_white) >= 0.85
        and min(option_dark_text) >= 0.10
        and max(option_dark_text) <= 0.18
        and option_count == 2
        and skip_level in {"single", "double"}
    )
    bottom = option_layout["points"].get("bottom")
    return {
        "candidate": candidate,
        "header_green": round(header_green, 4),
        "option_white": [round(value, 4) for value in option_white],
        "option_dark_text": [round(value, 4) for value in option_dark_text],
        "option_count": option_count,
        "bottom_point": list(bottom) if bottom is not None else None,
        "skip_level": skip_level,
    }


def _grand_masters_tutorial_offer_text_confirmed(
    screen_text: dict[str, Any] | None,
) -> bool:
    if screen_text is None:
        return False
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    decline_term = "不听取说明"
    has_decline = decline_term in normalized
    has_independent_accept = "听取说明" in normalized.replace(decline_term, "")
    return has_decline and has_independent_accept


def _grand_masters_tutorial_topic_text_confirmed(
    screen_text: dict[str, Any] | None,
) -> bool:
    if screen_text is None:
        return False
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    required = (
        "了解养成目标和特殊比赛",
        "了解知识的碎片",
        "了解知识的结晶",
        "了解女神的智慧",
    )
    return all(term in normalized for term in required)


def _grand_masters_tutorial_finish_button(
    hooks,
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    white = (hsv[:, :, 1] < 55) & (hsv[:, :, 2] > 175)

    center_white = float(hooks.np.mean(white[1165:1250, 218:503]))
    right_white = float(hooks.np.mean(white[1165:1250, 535:705]))
    description_white = float(hooks.np.mean(white[970:1140, 8:712]))
    carousel_green = float(hooks.np.mean(green[1142:1166, 300:430]))
    if (
        center_white > 0.75
        and right_white > 0.75
        and description_white > 0.80
        and carousel_green > 0.75
    ):
        return int(round(width * 0.50)), int(round(height * 0.943))
    return None
