"""Knowledge table, effects list and goddess wisdom controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _learn_wisdom_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.02) : int(height * 0.10), int(width * 0.01) : int(width * 0.99)]
    body = hsv[int(height * 0.10) : int(height * 0.86), int(width * 0.01) : int(width * 0.99)]
    if header.size == 0 or body.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_yellow_or_blue = hooks.np.mean(
        (
            ((body[:, :, 0] >= 20) & (body[:, :, 0] <= 38))
            | ((body[:, :, 0] >= 85) & (body[:, :, 0] <= 125))
        )
        & (body[:, :, 1] > 60)
        & (body[:, :, 2] > 90)
    )
    body_red = hooks.np.mean(
        ((body[:, :, 0] <= 8) | (body[:, :, 0] >= 170))
        & (body[:, :, 1] > 60)
        & (body[:, :, 2] > 90)
    )
    body_yellow = hooks.np.mean(
        (body[:, :, 0] >= 20)
        & (body[:, :, 0] <= 38)
        & (body[:, :, 1] > 60)
        & (body[:, :, 2] > 90)
    )
    knowledge_graph_colours = bool(
        body_red > 0.01
        and (body_yellow > 0.04 or body_red > 0.04)
    )
    foreground_confirm = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.50) : int(width * 0.95)]
    foreground_cancel = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.05) : int(width * 0.50)]
    foreground_body = hsv[int(height * 0.60) : int(height * 0.82), int(width * 0.08) : int(width * 0.92)]
    foreground_confirm_green = (
        hooks.np.mean(
            (foreground_confirm[:, :, 0] >= 38)
            & (foreground_confirm[:, :, 0] <= 92)
            & (foreground_confirm[:, :, 1] > 70)
            & (foreground_confirm[:, :, 2] > 80)
        )
        if foreground_confirm.size
        else 0.0
    )
    foreground_cancel_white = (
        hooks.np.mean((foreground_cancel[:, :, 1] < 70) & (foreground_cancel[:, :, 2] > 175))
        if foreground_cancel.size
        else 0.0
    )
    foreground_body_graywhite = (
        hooks.np.mean((foreground_body[:, :, 1] < 90) & (foreground_body[:, :, 2] > 120))
        if foreground_body.size
        else 0.0
    )
    candidates: list[tuple[float, int, int]] = []
    foreground_candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.45 <= cx <= width * 0.88):
            continue
        if not (width * 0.30 <= w <= width * 0.55):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        area = float(button.get("area", 0))
        if height * 0.66 <= cy <= height * 0.78:
            foreground_candidates.append((area, int(cx), int(cy)))
        if height * 0.86 <= cy <= height * 0.98:
            candidates.append((area, int(cx), int(cy)))
    if (
        header_green > 0.35
        and foreground_confirm_green > 0.28
        and foreground_cancel_white > 0.75
        and foreground_body_graywhite > 0.80
        and knowledge_graph_colours
    ):
        if foreground_candidates:
            _area, x, y = max(foreground_candidates, key=lambda item: item[0])
            return x, y
        return int(width * 0.72), int(height * 0.717)
    if (
        header_green > 0.35
        and body_yellow_or_blue > 0.08
        and knowledge_graph_colours
        and len(candidates) == 1
    ):
        _area, x, y = candidates[0]
        return x, y
    return None


def _knowledge_table_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.02) : int(height * 0.10), int(width * 0.01) : int(width * 0.99)]
    toast = hsv[int(height * 0.47) : int(height * 0.54), :]
    close = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.05) : int(width * 0.50)]
    right_button = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.50) : int(width * 0.95)]
    if header.size == 0 or toast.size == 0 or close.size == 0 or right_button.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    toast_dark = hooks.np.mean(toast[:, :, 2] < 100)
    close_white = hooks.np.mean((close[:, :, 1] < 65) & (close[:, :, 2] > 170))
    right_button_value_mean = float(hooks.np.mean(right_button[:, :, 2]))
    if header_green > 0.35 and close_white > 0.75 and (
        toast_dark > 0.30 or right_button_value_mean < 200.0
    ):
        return int(width * 0.28), int(height * 0.923)
    return None


def _available_knowledge_table_close_button(
    hooks,
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[
        int(height * 0.02) : int(height * 0.10),
        int(width * 0.01) : int(width * 0.99),
    ]
    close = hsv[
        int(height * 0.88) : int(height * 0.98),
        int(width * 0.05) : int(width * 0.50),
    ]
    right_button = hsv[
        int(height * 0.88) : int(height * 0.98),
        int(width * 0.50) : int(width * 0.95),
    ]
    if header.size == 0 or close.size == 0 or right_button.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    close_white = hooks.np.mean(
        (close[:, :, 1] < 65)
        & (close[:, :, 2] > 170)
    )
    right_green = hooks.np.mean(
        (right_button[:, :, 0] >= 38)
        & (right_button[:, :, 0] <= 92)
        & (right_button[:, :, 1] > 70)
        & (right_button[:, :, 2] > 80)
    )
    if header_green > 0.35 and close_white > 0.75 and right_green > 0.30:
        return int(width * 0.28), int(height * 0.923)
    return None


def _grand_masters_effects_close_button(
    hooks,
    img: np.ndarray,
    screen_text: dict[str, Any] | None,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    if not isinstance(screen_text, dict):
        return None
    normalized_text = "".join(
        str(
            screen_text.get("normalized_text")
            or screen_text.get("visible_text")
            or ""
        ).split()
    )
    if (
        "\u5973\u795e\u7684\u667a\u6167\u6548\u679c\u672a\u751f\u6548" not in normalized_text
        or "\u77e5\u8bc6\u7684\u7ed3\u6676\u6548\u679c" not in normalized_text
    ):
        return None

    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[
        int(height * 0.02) : int(height * 0.08),
        int(width * 0.01) : int(width * 0.99),
    ]
    section = hsv[
        int(height * 0.08) : int(height * 0.11),
        int(width * 0.02) : int(width * 0.98),
    ]
    body = hsv[
        int(height * 0.30) : int(height * 0.88),
        int(width * 0.04) : int(width * 0.96),
    ]
    close = hsv[
        int(height * 0.89) : int(height * 0.96),
        int(width * 0.30) : int(width * 0.70),
    ]
    if header.size == 0 or section.size == 0 or body.size == 0 or close.size == 0:
        return None

    def green_ratio(region: np.ndarray) -> float:
        return float(
            hooks.np.mean(
                (region[:, :, 0] >= 38)
                & (region[:, :, 0] <= 92)
                & (region[:, :, 1] > 70)
                & (region[:, :, 2] > 80)
            )
        )

    header_green = green_ratio(header)
    section_green = green_ratio(section)
    body_white = float(hooks.np.mean((body[:, :, 1] < 65) & (body[:, :, 2] > 170)))
    body_orange = float(
        hooks.np.mean(
            (body[:, :, 0] >= 5)
            & (body[:, :, 0] <= 35)
            & (body[:, :, 1] > 60)
            & (body[:, :, 2] > 100)
        )
    )
    close_white = float(hooks.np.mean((close[:, :, 1] < 65) & (close[:, :, 2] > 170)))
    if (
        header_green > 0.45
        and section_green > 0.35
        and body_white > 0.70
        and body_orange > 0.03
        and close_white > 0.80
    ):
        return int(width * 0.50), int(height * 0.923)
    return None


def _wisdom_learning_prompt_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    knowledge_upgrade = "提升女神的知识等级" in normalized
    fragment_blocked = "无法获得知识的碎片" in normalized
    already_acquired_state = "已获得智慧的状态下" in normalized
    wisdom_acquired = "已获得的智慧" in normalized or (
        "习得" in normalized and knowledge_upgrade
    )
    if not (
        wisdom_acquired
        and fragment_blocked
        and (knowledge_upgrade or already_acquired_state)
    ):
        return None
    return hooks.SafeAdvancePlanner._safe_green_confirm_button(perception, img)


def _goddess_wisdom_acquisition_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    """Recognize the current goddess-wisdom acquisition confirmation.

    This runs before the generic unreadable-resource stop, but it is still
    fail-closed: a title/card OCR anchor and the existing strict green
    foreground-button geometry must both be present.
    """

    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict) or screen_text.get("dangerous"):
        return None
    if screen_text.get("errors") not in (None, (), []):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    title_anchor = (
        "\u5973\u795e" in normalized
        and "\u667a\u6167" in normalized
        and ("\u4e60\u5f97" in normalized or "\u83b7\u5f97" in normalized)
    )
    dialog_anchor = (
        "\u786e\u8ba4" in normalized
        or "\u5173\u95ed" in normalized
    )
    question_anchor = (
        "\u662f\u5426\u4e60\u5f97\u5973\u795e\u7684\u667a\u6167" in normalized
        and "\u53d1\u52a8\u6548\u679c" in normalized
    )
    if not (title_anchor and (dialog_anchor or question_anchor)):
        return None
    if perception.get("screen") != "modal_confirm":
        return None
    strict_button = hooks.SafeAdvancePlanner._safe_green_confirm_button(perception, img)
    if strict_button is not None:
        return strict_button
    return hooks.SafeAdvancePlanner._goddess_wisdom_foreground_learn_button(perception, img)


def _goddess_wisdom_foreground_learn_button(
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    """Select the lower learn button on the two-button wisdom modal.

    Some live layouts place the modal's green title band outside the
    legacy single-button ROI.  We only use this fallback after the
    goddess-specific OCR anchors and ``modal_confirm`` classification
    have passed, and require a matched upper/lower pair of detected
    foreground buttons rather than guessing a coordinate.
    """

    if perception.get("screen") != "modal_confirm":
        return None
    height, width = img.shape[:2]
    candidates: list[tuple[int, int, int, int, float]] = []
    for button in perception.get("buttons", []):
        if button.get("kind") != "primary_green":
            continue
        try:
            cx, cy = (int(button["center"][0]), int(button["center"][1]))
            _x, _y, bw, bh = (int(value) for value in button["bbox"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if not (
            width * 0.34 <= cx <= width * 0.78
            and width * 0.25 <= bw <= width * 0.65
            and height * 0.03 <= bh <= height * 0.10
        ):
            continue
        if not (height * 0.62 <= cy <= height * 0.97):
            continue
        candidates.append((cx, cy, bw, bh, float(button.get("area", 0))))
    if len(candidates) < 2:
        return None
    candidates.sort(key=lambda item: item[1])
    upper, lower = candidates[-2], candidates[-1]
    if lower[1] - upper[1] < height * 0.10:
        return None
    if abs(lower[0] - upper[0]) > width * 0.08:
        return None
    if abs(lower[2] - upper[2]) > width * 0.12:
        return None
    return lower[0], lower[1]
