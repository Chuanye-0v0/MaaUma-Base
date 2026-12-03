"""Team formation, participation prompts and post-career rewards."""
from __future__ import annotations

from typing import Any

import numpy as np


def _looks_like_team_formation_page(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_left = hsv[0 : int(height * 0.07), 0 : int(width * 0.35)]
    card_area = hsv[int(height * 0.35) : int(height * 0.75), :]
    center_button = hsv[int(height * 0.78) : int(height * 0.89), int(width * 0.25) : int(width * 0.75)]
    back_button = hsv[int(height * 0.78) : int(height * 0.89), 0 : int(width * 0.25)]
    bottom_nav = hsv[int(height * 0.90) : height, :]
    if (
        top_left.size == 0
        or card_area.size == 0
        or center_button.size == 0
        or back_button.size == 0
        or bottom_nav.size == 0
    ):
        return False

    top_purple = hooks.np.mean(
        (top_left[:, :, 0] >= 120)
        & (top_left[:, :, 0] <= 155)
        & (top_left[:, :, 1] > 30)
        & (top_left[:, :, 2] > 70)
    )
    top_white = hooks.np.mean((top_left[:, :, 1] < 65) & (top_left[:, :, 2] > 170))
    cards_white = hooks.np.mean((card_area[:, :, 1] < 65) & (card_area[:, :, 2] > 170))
    cards_orange = hooks.np.mean(
        (card_area[:, :, 0] >= 5)
        & (card_area[:, :, 0] <= 30)
        & (card_area[:, :, 1] > 70)
        & (card_area[:, :, 2] > 100)
    )
    center_green = hooks.np.mean(
        (center_button[:, :, 0] >= 38)
        & (center_button[:, :, 0] <= 92)
        & (center_button[:, :, 1] > 70)
        & (center_button[:, :, 2] > 80)
    )
    back_white = hooks.np.mean((back_button[:, :, 1] < 65) & (back_button[:, :, 2] > 170))
    nav_white = hooks.np.mean((bottom_nav[:, :, 1] < 65) & (bottom_nav[:, :, 2] > 170))
    nav_green = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 38)
        & (bottom_nav[:, :, 0] <= 92)
        & (bottom_nav[:, :, 1] > 70)
        & (bottom_nav[:, :, 2] > 80)
    )
    nav_orange = hooks.np.mean(
        (bottom_nav[:, :, 0] >= 5)
        & (bottom_nav[:, :, 0] <= 30)
        & (bottom_nav[:, :, 1] > 70)
        & (bottom_nav[:, :, 2] > 100)
    )
    return bool(
        top_purple > 0.20
        and top_white > 0.15
        and cards_white > 0.45
        and cards_orange > 0.06
        and center_green > 0.30
        and back_white > 0.75
        and nav_white > 0.50
        and nav_green > 0.05
        and nav_orange > 0.08
    )


def _inheritance_factor_result_confirm_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if "因子" not in normalized:
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    left = hsv[
        int(height * 0.87) : int(height * 0.98),
        int(width * 0.04) : int(width * 0.49),
    ]
    right = hsv[
        int(height * 0.87) : int(height * 0.98),
        int(width * 0.50) : int(width * 0.96),
    ]
    if left.size == 0 or right.size == 0:
        return None
    left_white = float(
        hooks.np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 165))
    )
    right_green = float(
        hooks.np.mean(
            (right[:, :, 0] >= 35)
            & (right[:, :, 0] <= 95)
            & (right[:, :, 1] > 75)
            & (right[:, :, 2] > 90)
        )
    )
    if left_white < 0.25 or right_green < 0.18:
        return None
    return int(width * 0.714), int(height * 0.92)


def _inheritance_factor_second_confirmation_text_verified(
    hooks,
    screen_text: dict[str, Any] | None,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    lines = tuple(
        "".join(line.split())
        for line in str(screen_text.get("visible_text", "")).splitlines()
        if line.strip()
    )
    normalized = "".join(lines)
    return bool(
        screen_text.get("dangerous") is False
        and not screen_text.get("resource_terms")
        and lines
        and lines[0] == "确定因子确认"
        and lines[-2:] == ("取消", "确定")
        and "是否确定获得该因子" in normalized
        and "确定后将无法重新获得因子" in normalized
    )


def _looks_like_event_point_reward(
    hooks,
    screen_text: dict[str, Any] | None,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    return bool(
        "\u6d3b\u52a8\u79ef\u5206" in normalized
        and (
            "\u6d3b\u52a8\u52a0\u6210\u603b\u8ba1" in normalized
            or "\u6e38\u620f\u8fdb\u5ea6" in normalized
        )
    )


def _post_career_participation_prompt_action(
    hooks,
    self,
    img: np.ndarray,
    screen_text: dict[str, Any] | None,
) -> tuple[int, int] | None:
    """Close the post-career ``要报名参加比赛吗?`` prompt.

    The prompt offers team-arena / event / daily / exhibition entries.
    Decline by tapping the bottom close control; point recorded from the
    2026-08-10 run (generic fullscreen continue).
    """

    normalized = ""
    if isinstance(screen_text, dict):
        normalized = "".join(
            str(screen_text.get("normalized_text", "")).split()
        )
    if "报名参加比赛" not in normalized:
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    return (
        int(round(width * 360 / 720)),
        int(round(height * 1080 / 1280)),
    )


def _team_formation_page_close_button(
    hooks,
    img: np.ndarray,
) -> tuple[int, int] | None:
    """Return the top-left back control of the full team-formation page.

    The JJC team page appears after a career completes; the user only
    wants it closed.  The top-left arrow is the standard back control.
    """

    height, width = img.shape[:2]
    if width > height:
        return None
    return int(round(width * 30 / 720)), int(round(height * 25 / 1280))


def _team_formation_completion_prompt_close_button(
    hooks,
    self,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if not (
        "\u56e2\u961f\u7f16\u6210" in normalized
        and (
            "\u5173\u95ed" in normalized
            or "\u524d\u5f80\u4e3b\u9875" in normalized
        )
        and (
            "\u5b8c\u6210\u517b\u6210" in normalized
            or "\u7f16\u5165\u961f\u4f0d" in normalized
        )
    ):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    left = hsv[
        int(height * 0.60) : int(height * 0.70),
        int(width * 0.05) : int(width * 0.48),
    ]
    right = hsv[
        int(height * 0.60) : int(height * 0.70),
        int(width * 0.52) : int(width * 0.95),
    ]
    if left.size == 0 or right.size == 0:
        return None
    left_white = float(
        hooks.np.mean((left[:, :, 1] < 65) & (left[:, :, 2] > 170))
    )
    right_green = float(
        hooks.np.mean(
            (right[:, :, 0] >= 35)
            & (right[:, :, 0] <= 95)
            & (right[:, :, 1] > 70)
            & (right[:, :, 2] > 80)
        )
    )
    if left_white < 0.75 or right_green < 0.25:
        return None
    return int(width * 0.28), int(height * 0.652)


def _activity_story_unlock_close_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if not (
        "\u6d3b\u52a8\u5267\u60c5\u89e3\u9501" in normalized
        and (
            "\u5173\u95ed" in normalized
            or "\u73b0\u53ef\u89e3\u9501\u6d3b\u52a8\u5267\u60c5" in normalized
        )
    ):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    close_button = hsv[
        int(height * 0.60) : int(height * 0.70),
        int(width * 0.28) : int(width * 0.72),
    ]
    if close_button.size == 0:
        return None
    button_white = float(
        hooks.np.mean(
            (close_button[:, :, 1] < 65)
            & (close_button[:, :, 2] > 170)
        )
    )
    if button_white < 0.75:
        return None
    return int(width * 0.50), int(height * 0.652)


def _looks_like_event_reward_overlay(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y0: float,
        y1: float,
        x0: float,
        x1: float,
        predicate: Any,
    ) -> float:
        region = hsv[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(predicate(region))) if region.size else 0.0

    gold = lambda r: (
        (r[:, :, 0] >= 10)
        & (r[:, :, 0] <= 38)
        & (r[:, :, 1] > 100)
        & (r[:, :, 2] > 140)
    )
    pink = lambda r: (
        ((r[:, :, 0] <= 10) | (r[:, :, 0] >= 165))
        & (r[:, :, 1] > 35)
        & (r[:, :, 2] > 130)
    )
    red = lambda r: (
        ((r[:, :, 0] <= 10) | (r[:, :, 0] >= 170))
        & (r[:, :, 1] > 120)
        & (r[:, :, 2] > 100)
    )
    green = lambda r: (
        (r[:, :, 0] >= 35)
        & (r[:, :, 0] <= 95)
        & (r[:, :, 1] > 75)
        & (r[:, :, 2] > 95)
    )
    return bool(
        ratio(0.03, 0.16, 0.18, 0.82, gold) > 0.10
        and ratio(0.34, 0.51, 0.30, 0.70, pink) > 0.08
        and ratio(0.64, 0.90, 0.15, 0.85, red) > 0.18
        and ratio(0.88, 0.97, 0.24, 0.76, green) > 0.35
    )


def _looks_like_final_career_summary(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    if hooks.SafeAdvancePlanner._looks_like_training_top_hud(img):
        return False
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if bool(
        "下一页" in normalized
        and any(
            term in normalized
            for term in ("主要获胜经历", "总成绩", "天王奖")
        )
    ):
        return True
    if hooks.re.search(r"\d{1,3}[,，]\d{3}", normalized) is None:
        return False
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    body = hsv[
        0 : int(height * 0.84),
        0:width,
    ]
    bottom = hsv[
        int(height * 0.86) : int(height * 0.97),
        int(width * 0.24) : int(width * 0.76),
    ]
    blue = float(
        hooks.np.mean(
            (body[:, :, 0] >= 95)
            & (body[:, :, 0] <= 130)
            & (body[:, :, 1] > 70)
            & (body[:, :, 2] > 100)
        )
    )
    green = float(
        hooks.np.mean(
            (bottom[:, :, 0] >= 35)
            & (bottom[:, :, 0] <= 95)
            & (bottom[:, :, 1] > 75)
            & (bottom[:, :, 2] > 95)
        )
    )
    return blue > 0.12 and green > 0.10


def _goal_failure_summary_continue_button(
    hooks,
    cls,
    screen_text: dict[str, Any] | None,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    # The explicit failure title also survives when OCR misses the small
    # badge and score. Neither number is needed for the free Continue,
    # and navigation does not supply a count to the goal ledger.
    if "失败" not in normalized and "目标未达成" not in normalized:
        return None
    if not any(
        marker in normalized
        for marker in (
            "目标未达成",
            "参加目标级别比赛",
            "推荐选择与优俊少女适应性相符的比赛",
        )
    ):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    return cls._fullscreen_continue_button(perception, img)


def _final_settlement_bottom_green_button(
    hooks,
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    x0, x1 = int(width * 0.15), int(width * 0.85)
    y0, y1 = int(height * 0.80), int(height * 0.98)
    roi = hsv[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    green = (
        (roi[:, :, 0] >= 35)
        & (roi[:, :, 0] <= 95)
        & (roi[:, :, 1] > 75)
        & (roi[:, :, 2] > 95)
    ).astype(hooks.np.uint8)
    count, _labels, stats, _centroids = hooks.cv2.connectedComponentsWithStats(green)
    candidates: list[tuple[int, int, int]] = []
    for index in range(1, count):
        x, y, box_width, box_height, area = (
            int(value) for value in stats[index]
        )
        absolute_x = x0 + x
        absolute_y = y0 + y
        if not int(width * 0.14) <= absolute_x <= int(width * 0.35):
            continue
        if not int(width * 0.35) <= box_width <= int(width * 0.72):
            continue
        if not int(height * 0.05) <= box_height <= int(height * 0.10):
            continue
        if not int(height * 0.80) <= absolute_y <= int(height * 0.92):
            continue
        if area < int(width * height * 0.02):
            continue
        candidates.append(
            (
                area,
                absolute_x + box_width // 2,
                absolute_y + box_height // 2,
            )
        )
    if not candidates:
        return None
    _area, center_x, center_y = max(candidates)
    return center_x, center_y


def _looks_like_final_career_reward(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if hooks.re.search(r"\d{2,4}/\d{2,4}", normalized) is None:
        return False
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    body = hsv[0 : int(height * 0.84), 0:width]
    bottom = hsv[
        int(height * 0.86) : int(height * 0.97),
        int(width * 0.24) : int(width * 0.76),
    ]
    blue = float(
        hooks.np.mean(
            (body[:, :, 0] >= 95)
            & (body[:, :, 0] <= 130)
            & (body[:, :, 1] > 45)
            & (body[:, :, 2] > 100)
        )
    )
    green = float(
        hooks.np.mean(
            (bottom[:, :, 0] >= 35)
            & (bottom[:, :, 0] <= 95)
            & (bottom[:, :, 1] > 75)
            & (bottom[:, :, 2] > 95)
        )
    )
    return blue > 0.18 and green > 0.10


def _looks_like_factor_research_slot_upgrade(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y0: float,
        y1: float,
        x0: float,
        x1: float,
        predicate: Any,
    ) -> float:
        region = hsv[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(predicate(region))) if region.size else 0.0

    navy = lambda r: (
        (r[:, :, 0] >= 100)
        & (r[:, :, 0] <= 135)
        & (r[:, :, 1] > 40)
        & (r[:, :, 2] > 45)
        & (r[:, :, 2] < 210)
    )
    cyan = lambda r: (
        (r[:, :, 0] >= 80)
        & (r[:, :, 0] <= 105)
        & (r[:, :, 1] > 80)
        & (r[:, :, 2] > 120)
    )
    yellow = lambda r: (
        (r[:, :, 0] >= 18)
        & (r[:, :, 0] <= 38)
        & (r[:, :, 1] > 80)
        & (r[:, :, 2] > 140)
    )
    purple = lambda r: (
        (r[:, :, 0] >= 135)
        & (r[:, :, 0] <= 170)
        & (r[:, :, 1] > 80)
        & (r[:, :, 2] > 100)
    )
    green = lambda r: (
        (r[:, :, 0] >= 38)
        & (r[:, :, 0] <= 92)
        & (r[:, :, 1] > 70)
        & (r[:, :, 2] > 80)
    )
    return bool(
        ratio(0.00, 0.82, 0.00, 1.00, navy) > 0.60
        and ratio(0.07, 0.28, 0.18, 0.82, cyan) > 0.18
        and ratio(0.25, 0.36, 0.15, 0.85, yellow) > 0.10
        and ratio(0.34, 0.53, 0.30, 0.70, purple) > 0.07
        and ratio(0.82, 0.94, 0.22, 0.78, green) > 0.25
    )


def _looks_like_final_support_reward(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> bool:
    if not isinstance(screen_text, dict):
        return False
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y0: float,
        y1: float,
        x0: float,
        x1: float,
        predicate: Any,
    ) -> float:
        region = hsv[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(predicate(region))) if region.size else 0.0

    green = lambda r: (
        (r[:, :, 0] >= 38)
        & (r[:, :, 0] <= 92)
        & (r[:, :, 1] > 70)
        & (r[:, :, 2] > 80)
    )
    white = lambda r: (r[:, :, 1] < 65) & (r[:, :, 2] > 170)
    colorful_slots: list[float] = []
    for x0, x1 in (
        (0.04, 0.21),
        (0.22, 0.40),
        (0.41, 0.59),
        (0.60, 0.78),
        (0.79, 0.96),
    ):
        slot = hsv[
            int(height * 0.19) : int(height * 0.36),
            int(width * x0) : int(width * x1),
        ]
        colorful_slots.append(
            float(hooks.np.mean((slot[:, :, 1] > 80) & (slot[:, :, 2] > 90)))
            if slot.size
            else 0.0
        )
    has_reward_count = hooks.re.search(r"[xX×]\d{3,}", normalized) is not None
    return bool(
        min(colorful_slots) > 0.30
        and ratio(0.02, 0.10, 0.20, 0.80, green) > 0.12
        and ratio(0.10, 0.15, 0.02, 0.98, green) > 0.28
        and ratio(0.38, 0.42, 0.02, 0.98, green) > 0.35
        and ratio(0.48, 0.52, 0.02, 0.98, green) > 0.20
        and ratio(0.52, 0.86, 0.02, 0.98, white) > 0.90
        and ratio(0.88, 0.97, 0.25, 0.75, green) > 0.45
        and (has_reward_count or "," in normalized)
    )
