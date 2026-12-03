"""Goal progress cards, inheritance and career-end actions."""
from __future__ import annotations

from typing import Any

import numpy as np


def _career_end_skill_acquisition_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    has_title_text = "养成结束确认" in normalized
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(box: tuple[float, float, float, float], mask: np.ndarray) -> float:
        x0, y0, x1, y1 = box
        crop = mask[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(crop)) if crop.size else 0.0

    cyan = (
        (hsv[:, :, 0] >= 75)
        & (hsv[:, :, 0] <= 105)
        & (hsv[:, :, 1] > 80)
        & (hsv[:, :, 2] > 120)
    )
    pink = (
        (hsv[:, :, 0] >= 145)
        & (hsv[:, :, 0] <= 179)
        & (hsv[:, :, 1] > 50)
        & (hsv[:, :, 2] > 120)
    )
    white = (hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 175)
    purple = (
        (hsv[:, :, 0] >= 115)
        & (hsv[:, :, 0] <= 160)
        & (hsv[:, :, 1] > 40)
        & (hsv[:, :, 2] > 60)
    )
    title = (0.0, 0.0, 0.32, 0.051)
    left = (0.055, 0.758, 0.486, 0.875)
    right = (0.514, 0.758, 0.917, 0.875)
    if not (
        (has_title_text or ratio(title, purple) > 0.20)
        and
        ratio(left, cyan) > 0.18
        and ratio(left, pink) < 0.08
        and ratio(left, white) > 0.20
        and ratio(right, pink) > 0.25
        and ratio(right, cyan) < 0.12
        and ratio(right, white) > 0.20
    ):
        return None
    return round(width * 0.287), round(height * 0.817)


def _career_end_finish_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if hooks.SafeAdvancePlanner._career_end_skill_acquisition_button(
        screen_text,
        img,
    ) is None:
        return None
    height, width = img.shape[:2]
    return round(width * 0.715), round(height * 0.817)


def _inheritance_factor_confirm_button(hooks, img: np.ndarray, *, named_scene=False) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    scene_like = hooks.SafeAdvancePlanner._looks_like_inheritance_performance_scene(img)
    skip_present = hooks.SpeedTogglePlanner._bottom_skip_state(img) in {"on", "off"}
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    # Sample the orb interior rather than joining it to gold clothing and
    # particles through a large connected component.
    orb = hsv[round(height * 970 / 1280):round(height * 1125 / 1280),
              round(width * 285 / 720):round(width * 435 / 720)]
    if (scene_like or named_scene) and skip_present and orb.size:
        orange = ((orb[:, :, 0] >= 8) & (orb[:, :, 0] <= 40)
                  & (orb[:, :, 1] > 110) & (orb[:, :, 2] > 180))
        if float(orange.mean()) > .80:
            return round(width * .5), round(height * 1047 / 1280)
    side_left = hsv[
        int(height * 0.05) : int(height * 0.75),
        0 : int(width * 0.18),
    ]
    side_right = hsv[
        int(height * 0.05) : int(height * 0.75),
        int(width * 0.82) : width,
    ]
    side_pixels = hooks.np.concatenate(
        (side_left.reshape(-1, 3), side_right.reshape(-1, 3)),
        axis=0,
    )
    closeup_side_navy = hooks.np.mean(
        (side_pixels[:, 0] >= 95)
        & (side_pixels[:, 0] <= 135)
        & (side_pixels[:, 1] > 30)
        & (side_pixels[:, 2] < 140)
    )
    x0 = int(width * 0.15)
    x1 = int(width * 0.85)
    y0 = int(height * 0.65)
    y1 = int(height * 0.92)
    roi = hsv[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    mask = (
        (roi[:, :, 0] >= 8)
        & (roi[:, :, 0] <= 45)
        & (roi[:, :, 1] > 70)
        & (roi[:, :, 2] > 120)
    ).astype(hooks.np.uint8)
    kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_ELLIPSE, (9, 9))
    mask = hooks.cv2.morphologyEx(mask, hooks.cv2.MORPH_CLOSE, kernel, iterations=2)
    n_labels, _, stats, centroids = hooks.cv2.connectedComponentsWithStats(mask, 8)
    min_area = int(width * height * 0.02)
    best: tuple[int, int, int] | None = None
    for index in range(1, n_labels):
        area = int(stats[index, hooks.cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        bw = int(stats[index, hooks.cv2.CC_STAT_WIDTH])
        bh = int(stats[index, hooks.cv2.CC_STAT_HEIGHT])
        if bh <= 0:
            continue
        aspect = bw / bh
        max_aspect = 1.35 if scene_like else 1.65
        if not 0.65 <= aspect <= max_aspect:
            continue
        if not scene_like and not (
            skip_present
            and closeup_side_navy > 0.55
            and area >= int(width * height * 0.04)
            and bw >= int(width * 0.32)
            and bh >= int(height * 0.16)
        ):
            continue
        cx = int(round(float(centroids[index][0]) + x0))
        cy = int(round(float(centroids[index][1]) + y0))
        if not (int(width * 0.32) <= cx <= int(width * 0.68)):
            continue
        if not (int(height * 0.70) <= cy <= int(height * 0.91)):
            continue
        if best is None or area > best[2]:
            best = (cx, cy, area)
    if best is None:
        return None
    return best[0], best[1]


def _looks_like_goal_achievement_animation(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
    *, goal_layout_only: bool = False,
) -> bool:
    height, width = img.shape[:2]
    if width > height or (not goal_layout_only
            and str(perception.get("screen")) not in {"bottom_action", "portrait_ui"}):
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    panel = hsv[int(height * 0.18) : int(height * 0.83), int(width * 0.01) : int(width * 0.99)]
    center = hsv[int(height * 0.28) : int(height * 0.62), int(width * 0.10) : int(width * 0.90)]
    lines = str(perception.get("screen_text", {}).get("normalized_text", "")).splitlines()
    larc_goal = (len(lines) >= 2 and hooks.is_goal_achievement_title(lines[0])
                 and lines[1] in hooks.LARC_SYSTEM_GOAL_IDS)
    # L'Arc navigation only needs the distinctive white/green card. OCR
    # of its decorative title is not proof required for a free Continue.
    larc_goal = larc_goal or goal_layout_only
    if larc_goal:
        center = hooks.np.concatenate((
            hsv[int(height * 0.28):int(height * 0.62), int(width * 0.10):int(width * 0.38)],
            hsv[int(height * 0.28):int(height * 0.62), int(width * 0.62):int(width * 0.90)],
        ), axis=1)
    top_band = hsv[int(height * 0.10) : int(height * 0.30), :]
    button = hsv[int(height * 0.82) : int(height * 0.92), int(width * 0.25) : int(width * 0.75)]
    if any(region.size == 0 for region in (panel, center, top_band, button)):
        return False
    if goal_layout_only and not hooks.diagonal_goal_band(top_band, height):
        return False
    panel_white = hooks.np.mean((panel[:, :, 1] < 65) & (panel[:, :, 2] > 170))
    center_white = hooks.np.mean((center[:, :, 1] < 65) & (center[:, :, 2] > 170))
    top_green = hooks.np.mean((top_band[:, :, 0] >= 38) & (top_band[:, :, 0] <= 92)
        & (top_band[:, :, 1] > 70) & (top_band[:, :, 2] > 80))
    button_green = hooks.np.mean((button[:, :, 0] >= 38) & (button[:, :, 0] <= 92)
        & (button[:, :, 1] > 70) & (button[:, :, 2] > 80))
    # Keep the existing goal-panel thresholds; the continue slot is still empty.
    return bool(panel_white > (0.60 if larc_goal else 0.72) and center_white > 0.85 and top_green > 0.18
        and button_green == 0)


def _goal_achieved_continue_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
    *, goal_layout_only: bool = False,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    screen = str(perception.get("screen"))
    screen_text = perception.get("screen_text")
    goal_lines = (
        str(screen_text.get("normalized_text", "")).splitlines()
        if isinstance(screen_text, dict)
        else []
    )
    text_bound_current_layout = (
        len(goal_lines) == 3
        and hooks.is_goal_achievement_title(goal_lines[0])
        and goal_lines[2] == "继续"
        and (
            (screen == "game_home" and hooks.re.fullmatch(
                r"(?:进入前[0-9]+|获得第[0-9]+名|获得[0-9]+名粉丝)", goal_lines[1]) is not None)
            or (screen in {"bottom_action", "portrait_ui"} and goal_lines[1] in hooks.LARC_SYSTEM_GOAL_IDS)
        )
    )
    all_goals_layout = (screen in {"bottom_action", "portrait_ui"}
                        and goal_lines == ["养成目标达成!", "已达成所有目标!", "继续"])
    if all_goals_layout:
        text_bound_current_layout = True
    if (screen not in {"bottom_action", "portrait_ui"}
            and not text_bound_current_layout and not goal_layout_only):
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    panel = hsv[int(height * 0.18) : int(height * 0.83), int(width * 0.01) : int(width * 0.99)]
    top_band = hsv[int(height * 0.10) : int(height * 0.30), :]
    bottom_band = hsv[int(height * 0.65) : int(height * 0.88), :]
    center = hsv[int(height * 0.28) : int(height * 0.62), int(width * 0.10) : int(width * 0.90)]
    if goal_layout_only or all_goals_layout or (text_bound_current_layout and
            goal_lines[1] in hooks.LARC_SYSTEM_GOAL_IDS):
        # The all-goals card has a chibi character in its center. Verify
        # the white card on both sides without making outfit color a gate.
        center = hooks.np.concatenate((
            hsv[int(height * 0.28):int(height * 0.62), int(width * 0.10):int(width * 0.38)],
            hsv[int(height * 0.28):int(height * 0.62), int(width * 0.62):int(width * 0.90)],
        ), axis=1)
    button = hsv[int(height * 0.82) : int(height * 0.92), int(width * 0.25) : int(width * 0.75)]
    if panel.size == 0 or top_band.size == 0 or bottom_band.size == 0 or center.size == 0 or button.size == 0:
        return None
    if goal_layout_only and not hooks.diagonal_goal_band(top_band, height):
        return None
    panel_white = hooks.np.mean((panel[:, :, 1] < 65) & (panel[:, :, 2] > 170))
    center_white = hooks.np.mean((center[:, :, 1] < 65) & (center[:, :, 2] > 170))
    top_green = hooks.np.mean(
        (top_band[:, :, 0] >= 38)
        & (top_band[:, :, 0] <= 92)
        & (top_band[:, :, 1] > 70)
        & (top_band[:, :, 2] > 80)
    )
    bottom_green = hooks.np.mean(
        (bottom_band[:, :, 0] >= 38)
        & (bottom_band[:, :, 0] <= 92)
        & (bottom_band[:, :, 1] > 70)
        & (bottom_band[:, :, 2] > 80)
    )
    button_green = hooks.np.mean(
        (button[:, :, 0] >= 38)
        & (button[:, :, 0] <= 92)
        & (button[:, :, 1] > 70)
        & (button[:, :, 2] > 80)
    )
    if not (
        panel_white > (0.60 if goal_layout_only or text_bound_current_layout else 0.72)
        and center_white > 0.85
        and top_green > 0.18
        and bottom_green > 0.14
        and button_green > 0.30
    ):
        return None
    return int(width * 0.50), int(height * 0.868)


def _goal_remaining_result_skip_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    if str(perception.get("screen")) not in {"bottom_action", "portrait_ui", "training_menu"}:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    center_text = hsv[
        int(height * 0.35) : int(height * 0.62),
        int(width * 0.05) : int(width * 0.95),
    ]
    skip_region = hsv[
        int(height * 0.92) : int(height * 0.99),
        int(width * 0.20) : int(width * 0.48),
    ]
    if center_text.size == 0 or skip_region.size == 0:
        return None
    center_white = hooks.np.mean((center_text[:, :, 1] < 65) & (center_text[:, :, 2] > 170))
    center_blue = hooks.np.mean(
        (center_text[:, :, 0] >= 85)
        & (center_text[:, :, 0] <= 125)
        & (center_text[:, :, 1] > 45)
        & (center_text[:, :, 2] > 100)
    )
    skip_green = hooks.np.mean(
        (skip_region[:, :, 0] >= 38)
        & (skip_region[:, :, 0] <= 92)
        & (skip_region[:, :, 1] > 70)
        & (skip_region[:, :, 2] > 80)
    )
    if not (center_white > 0.25 and center_blue > 0.30 and skip_green > 0.30):
        return None
    return int(width * 0.355), int(height * 0.956)


def _goal_progress_list_continue_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
    *, scenario: str | None = None,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    legacy_screen = str(perception.get("screen")) in {"bottom_action", "portrait_ui"}
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_band = hsv[0 : int(height * 0.12), :]
    bottom_band = hsv[int(height * 0.78) : int(height * 0.95), :]
    list_area = hsv[int(height * 0.25) : int(height * 0.78), int(width * 0.02) : int(width * 0.98)]
    coach_bubble = hsv[int(height * 0.10) : int(height * 0.22), int(width * 0.15) : int(width * 0.98)]
    button = hsv[int(height * 0.82) : int(height * 0.92), int(width * 0.25) : int(width * 0.75)]
    wbc_cards = hsv[int(height * 0.40) : int(height * 0.72), int(width * 0.03) : int(width * 0.97)]
    wbc_title = hsv[int(height * 0.18) : int(height * 0.42), int(width * 0.12) : int(width * 0.88)]
    if (
        top_band.size == 0
        or bottom_band.size == 0
        or list_area.size == 0
        or coach_bubble.size == 0
        or button.size == 0
        or wbc_cards.size == 0
        or wbc_title.size == 0
    ):
        return None
    top_green = hooks.np.mean(
        (top_band[:, :, 0] >= 38)
        & (top_band[:, :, 0] <= 92)
        & (top_band[:, :, 1] > 70)
        & (top_band[:, :, 2] > 80)
    )
    bottom_green = hooks.np.mean(
        (bottom_band[:, :, 0] >= 38)
        & (bottom_band[:, :, 0] <= 92)
        & (bottom_band[:, :, 1] > 70)
        & (bottom_band[:, :, 2] > 80)
    )
    list_white = hooks.np.mean((list_area[:, :, 1] < 65) & (list_area[:, :, 2] > 170))
    if scenario == "larc":
        # Completed L'Arc goal cards are neutral gray, not white.
        list_white += hooks.np.mean((list_area[:, :, 1] < 25)
                              & (list_area[:, :, 2] >= 100)
                              & (list_area[:, :, 2] <= 150))
    coach_white = hooks.np.mean((coach_bubble[:, :, 1] < 65) & (coach_bubble[:, :, 2] > 170))
    button_green = hooks.np.mean(
        (button[:, :, 0] >= 38)
        & (button[:, :, 0] <= 92)
        & (button[:, :, 1] > 70)
        & (button[:, :, 2] > 80)
    )
    top_white = hooks.np.mean((top_band[:, :, 1] < 65) & (top_band[:, :, 2] > 170))
    wbc_card_coral = hooks.np.mean(
        ((wbc_cards[:, :, 0] <= 8) | (wbc_cards[:, :, 0] >= 170))
        & (wbc_cards[:, :, 1] > 70)
        & (wbc_cards[:, :, 2] > 120)
    )
    wbc_title_orange = hooks.np.mean(
        (wbc_title[:, :, 0] >= 5)
        & (wbc_title[:, :, 0] <= 35)
        & (wbc_title[:, :, 1] > 60)
        & (wbc_title[:, :, 2] > 100)
    )
    legacy_goal_progress = (
        legacy_screen
        and top_green > 0.18
        and bottom_green > 0.25
        and list_white > 0.85
        and coach_white > 0.75
        and button_green > 0.45
    )
    wbc_progress = (
        top_white > 0.75
        and bottom_green > 0.25
        and list_white > 0.55
        and button_green > 0.40
        and wbc_card_coral > 0.25
        and wbc_title_orange > 0.10
    )
    if not (legacy_goal_progress or wbc_progress):
        return None
    return int(width * 0.50), int(height * 0.868)


def _goal_achieved_animation_overlay_point(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    title = hsv[
        int(height * 0.20) : int(height * 0.42),
        int(width * 0.12) : int(width * 0.88),
    ]
    panel = hsv[
        int(height * 0.52) : int(height * 0.64),
        int(width * 0.04) : int(width * 0.96),
    ]
    if title.size == 0 or panel.size == 0:
        return None
    title_green = hooks.np.mean(
        (title[:, :, 0] >= 38)
        & (title[:, :, 0] <= 95)
        & (title[:, :, 1] > 60)
        & (title[:, :, 2] > 100)
    )
    title_yellow = hooks.np.mean(
        (title[:, :, 0] >= 18)
        & (title[:, :, 0] <= 38)
        & (title[:, :, 1] > 60)
        & (title[:, :, 2] > 130)
    )
    panel_white = hooks.np.mean((panel[:, :, 1] < 65) & (panel[:, :, 2] > 170))
    panel_brown = hooks.np.mean(
        (panel[:, :, 0] >= 5)
        & (panel[:, :, 0] <= 30)
        & (panel[:, :, 1] > 45)
        & (panel[:, :, 2] > 70)
    )
    if title_green > 0.04 and title_yellow > 0.04 and panel_white > 0.70 and panel_brown > 0.02:
        return int(width * 0.50), int(height * 0.685)
    return None


def _goal_remaining_text_continue_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    # Tesseract may drop the leading "距离下一个" or confuse the single
    # character "剩".  Require the stable goal/countdown/unit pattern;
    # the fullscreen button geometry remains the second independent gate.
    goal_countdown = hooks.re.search(r"目标还[^0-9]{0,2}[0-9]{1,3}回合", normalized)
    if goal_countdown is None:
        return None
    return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
