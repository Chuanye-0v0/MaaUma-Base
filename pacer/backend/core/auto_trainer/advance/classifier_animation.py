"""Friendship, training, inheritance and route-bound animations."""
from __future__ import annotations

from typing import Any

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy
from core.training_menu_precheck import TrainingMenuPrecheckResult


def _looks_like_friend_training_effect_frame(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    mid = hsv[int(height * 0.18) : int(height * 0.72), :]
    if mid.size == 0:
        return False
    green = hooks.np.mean(
        (mid[:, :, 0] >= 38)
        & (mid[:, :, 0] <= 92)
        & (mid[:, :, 1] > 70)
        & (mid[:, :, 2] > 80)
    )
    orange = hooks.np.mean(
        (mid[:, :, 0] >= 5)
        & (mid[:, :, 0] <= 25)
        & (mid[:, :, 1] > 70)
        & (mid[:, :, 2] > 100)
    )
    white = hooks.np.mean((mid[:, :, 1] < 65) & (mid[:, :, 2] > 170))
    return bool(green > 0.12 and orange > 0.25 and white < 0.35)


def _looks_like_friendship_training_trigger_animation(
    hooks,
    img: np.ndarray, *, allow_white_flash: bool = False,
) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    mid = hsv[int(height * 0.18) : int(height * 0.72), :]
    lower_text = hsv[int(height * 0.78) : int(height * 0.96), int(width * 0.20) : int(width * 0.90)]
    lower_controls = hsv[int(height * 0.90) : height, :]
    if mid.size == 0 or lower_text.size == 0 or lower_controls.size == 0:
        return False
    mid_orange = hooks.np.mean(
        (mid[:, :, 0] >= 5)
        & (mid[:, :, 0] <= 25)
        & (mid[:, :, 1] > 70)
        & (mid[:, :, 2] > 100)
    )
    text_cyan = hooks.np.mean(
        (lower_text[:, :, 0] >= 80)
        & (lower_text[:, :, 0] <= 100)
        & (lower_text[:, :, 1] > 70)
        & (lower_text[:, :, 2] > 140)
    )
    text_pink = hooks.np.mean(
        (lower_text[:, :, 0] >= 135)
        & (lower_text[:, :, 0] <= 170)
        & (lower_text[:, :, 1] > 50)
        & (lower_text[:, :, 2] > 140)
    )
    text_white = hooks.np.mean((lower_text[:, :, 1] < 75) & (lower_text[:, :, 2] > 175))
    controls_green = hooks.np.mean(
        (lower_controls[:, :, 0] >= 38)
        & (lower_controls[:, :, 0] <= 92)
        & (lower_controls[:, :, 1] > 70)
        & (lower_controls[:, :, 2] > 80)
    )
    controls_white = hooks.np.mean((lower_controls[:, :, 1] < 65) & (lower_controls[:, :, 2] > 170))
    classic_friendship_splash = (
        mid_orange > 0.25
        and text_cyan > 0.04
        and text_pink > 0.04
        and text_white > 0.14
        and controls_green < 0.12
        and controls_white < 0.30
    )
    diagonal_friendship_splash = (
        mid_orange > 0.05
        and text_cyan > 0.04
        and text_pink > 0.14
        and text_white > 0.14
        and controls_green < 0.24
        and controls_white < 0.30
    )
    bold_text_friendship_splash = (
        mid_orange > 0.12
        and text_cyan > 0.05
        and text_pink > 0.03
        and text_white > 0.28
        and controls_green < 0.12
        and controls_white > 0.42
    )
    white_flash_splash = False
    if (
        allow_white_flash
        and mid_orange > 0.35
        and text_white > 0.60
        and controls_green < 0.15
        and controls_white > 0.50
    ):
        # The cut-in's long rising white border is distinct from a flat
        # result/dialogue panel.  Color alone does not authorize this wait.
        top = hsv[: int(height * 0.13)]
        white_mask = hooks.np.uint8((top[:, :, 1] < 65) & (top[:, :, 2] > 190)) * 255
        lines = hooks.cv2.HoughLinesP(
            hooks.cv2.Canny(white_mask, 50, 150), 1, hooks.np.pi / 180,
            threshold=max(1, int(width * 0.11)),
            minLineLength=int(width * 0.65), maxLineGap=int(width * 0.03),
        )
        white_flash_splash = lines is not None and any(
            x1 - x0 > width * 0.65 and -0.25 < (y1 - y0) / (x1 - x0) < -0.05
            for x0, y0, x1, y1 in lines[:, 0]
        )
    fullscreen_friendship_splash = False
    if (
        allow_white_flash
        and mid_orange > 0.15
        and text_cyan > 0.015
        and text_white > 0.65
        and controls_green < 0.08
        and controls_white > 0.50
    ):
        gray = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2GRAY)
        lines = hooks.cv2.HoughLinesP(
            hooks.cv2.Canny(gray, 80, 180), 1, hooks.np.pi / 180,
            threshold=max(1, int(width * 0.11)),
            minLineLength=int(width * 0.80), maxLineGap=int(width * 0.08),
        )
        fullscreen_friendship_splash = lines is not None and any(
            x1 - x0 > width * 0.80
            and -0.20 < (y1 - y0) / (x1 - x0) < -0.08
            and height * 0.38 < (y0 + y1) / 2 < height * 0.55
            for x0, y0, x1, y1 in lines[:, 0]
        )
    split_friendship_splash = False
    if (
        allow_white_flash
        and mid_orange > 0.05
        and text_cyan > 0.03
        and text_pink > 0.03
        and text_white > 0.35
        and controls_green < 0.08
        and controls_white > 0.35
    ):
        gray = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2GRAY)
        lines = hooks.cv2.HoughLinesP(
            hooks.cv2.Canny(gray, 80, 180), 1, hooks.np.pi / 180,
            threshold=max(1, int(width * 0.11)),
            minLineLength=int(width * 0.80), maxLineGap=int(width * 0.08),
        )
        split_friendship_splash = lines is not None and any(
            x1 - x0 > width * 0.80
            and -0.20 < (y1 - y0) / (x1 - x0) < -0.08
            and height * 0.38 < (y0 + y1) / 2 < height * 0.55
            for x0, y0, x1, y1 in lines[:, 0]
        )
    return bool(
        classic_friendship_splash
        or diagonal_friendship_splash
        or bold_text_friendship_splash
        or white_flash_splash
        or fullscreen_friendship_splash
        or split_friendship_splash
    )


def _looks_like_landscape_racecourse_establishing_loading(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width <= height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    sky = hsv[0 : int(height * 0.45), :]
    if sky.size == 0:
        return False
    sky_blue = hooks.np.mean(
        (sky[:, :, 0] >= 85)
        & (sky[:, :, 0] <= 115)
        & (sky[:, :, 1] > 35)
        & (sky[:, :, 2] > 120)
    )
    full_green = hooks.np.mean(
        (hsv[:, :, 0] >= 35)
        & (hsv[:, :, 0] <= 95)
        & (hsv[:, :, 1] > 45)
        & (hsv[:, :, 2] > 70)
    )
    return bool(sky_blue > 0.58 and full_green < 0.18)


def _looks_like_inheritance_performance_scene(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if height < width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    middle = hsv[int(height * 0.42) : int(height * 0.73), int(width * 0.02) : int(width * 0.98)]
    lower = hsv[int(height * 0.68) : int(height * 0.91), int(width * 0.02) : int(width * 0.98)]
    if middle.size == 0 or lower.size == 0:
        return False
    middle_gold = hooks.np.mean(
        (middle[:, :, 0] >= 16)
        & (middle[:, :, 0] <= 38)
        & (middle[:, :, 1] > 80)
        & (middle[:, :, 2] > 130)
    )
    middle_white = hooks.np.mean((middle[:, :, 1] < 65) & (middle[:, :, 2] > 170))
    lower_deep_gold = hooks.np.mean(
        (lower[:, :, 0] >= 18)
        & (lower[:, :, 0] <= 32)
        & (lower[:, :, 1] > 110)
        & (lower[:, :, 2] > 140)
    )
    lower_white = hooks.np.mean((lower[:, :, 1] < 65) & (lower[:, :, 2] > 170))
    return bool(
        (middle_gold > 0.18 and middle_white > 0.45)
        or (lower_deep_gold > 0.12 and lower_white > 0.45)
    )


def _looks_like_race_scene_controls(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    if str(perception.get("screen")) != "portrait_ui":
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    lower = hsv[int(height * 0.80) : height, :]
    controls = hsv[int(height * 0.90) : int(height * 0.995), int(width * 0.55) : int(width * 0.99)]
    if lower.size == 0 or controls.size == 0:
        return False
    lower_green = hooks.np.mean(
        (lower[:, :, 0] >= 38)
        & (lower[:, :, 0] <= 92)
        & (lower[:, :, 1] > 70)
        & (lower[:, :, 2] > 80)
    )
    controls_white = hooks.np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
    controls_orange = hooks.np.mean(
        (controls[:, :, 0] >= 5)
        & (controls[:, :, 0] <= 30)
        & (controls[:, :, 1] > 60)
        & (controls[:, :, 2] > 90)
    )
    return bool(lower_green > 0.45 and controls_white > 0.18 and controls_orange > 0.04)


def _looks_like_large_bottom_dialogue(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    dialogue = hsv[
        int(height * 0.70) : int(height * 0.91),
        int(width * 0.02) : int(width * 0.98),
    ]
    if dialogue.size == 0:
        return False
    dialogue_white = hooks.np.mean((dialogue[:, :, 1] < 65) & (dialogue[:, :, 2] > 170))
    dialogue_brown = hooks.np.mean(
        (dialogue[:, :, 0] >= 5)
        & (dialogue[:, :, 0] <= 30)
        & (dialogue[:, :, 1] > 45)
        & (dialogue[:, :, 2] > 70)
    )
    return bool(dialogue_white > 0.42 and dialogue_brown > 0.01)


def _looks_like_training_top_hud(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    top_left = hsv[0 : int(height * 0.18), 0 : int(width * 0.30)]
    if top_left.size == 0:
        return False
    red = hooks.np.mean(
        ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
        & (top_left[:, :, 1] > 70)
        & (top_left[:, :, 2] > 100)
    )
    white = hooks.np.mean((top_left[:, :, 1] < 65) & (top_left[:, :, 2] > 170))
    orange = hooks.np.mean(
        (top_left[:, :, 0] >= 5)
        & (top_left[:, :, 0] <= 30)
        & (top_left[:, :, 1] > 60)
        & (top_left[:, :, 2] > 100)
    )
    return bool(0.08 < red < 0.50 and white > 0.12 and orange < 0.25)


def _looks_like_training_action_animation(
    hooks,
    cls,
    img: np.ndarray,
    *,
    route_policy: SafeAdvanceRoutePolicy | None,
    training_check: TrainingMenuPrecheckResult,
    perception: dict[str, Any],
    scenario: str = "grand_masters",
) -> bool:
    ss_animation_source = (scenario == "larc" and route_policy is not None
        and route_policy.pending_action_id in {
            "safe_advance.larc_ss_confirm", "wait:larc_ss_animation", "wait:bottom_skip_double_enabled"})
    if (
        route_policy is None
        or route_policy.source != "pending"
        or (route_policy.pending_action_id
            not in {"training.execute", "safe_advance.rest_confirm", "safe_advance.rest_outing_confirm"}
            and not ss_animation_source)
        or route_policy.action_source_sha256 is None
        or not route_policy.allows_observed_state("loading")
    ):
        return False
    option_layout = hooks.detect_event_option_layout(img)
    top_hud = (
        bool(training_check.evidence.get("scenario_layout", {}).get("blue_header"))
        if scenario == "larc" else cls._looks_like_training_top_hud(img)
    )
    # L'Arc's pink/cream diagonal wipe may retain the bottom controls.
    # Check only the scene; its pale background resembles a dialogue panel.
    text = str((perception.get("screen_text") or {}).get("normalized_text", ""))
    if (scenario == "larc" and top_hud and not training_check.accepted
            and (route_policy.pending_action_id == "training.execute" or ss_animation_source)
            and hooks.re.fullmatch(r"[0-9a-f]{64}", route_policy.action_source_sha256)
            and (perception.get("screen") == "unknown"
                 or (perception.get("screen") == "portrait_ui"
                     and cls._looks_like_training_animation_controls(img))
                 # The training HUD's "参赛条件" may override the visual screen.
                 or (route_policy.pending_action_id == "training.execute"
                     and perception.get("screen") == "race_participant_list"
                     and perception.get("screen_text_override") is True
                     and ((perception.get("screen_text") or {}).get("primary_hint") or {}).get("reason")
                     == "race_participant_text"
                     and cls._looks_like_training_animation_controls(img)))
            and (text.startswith(("群星赛\n", "超星赛\n")) if ss_animation_source else "训练" in text)
            and ("距离代表交流赛还剩" in text
                 or all(label in text for label in ("回合结束后", "代表交流赛开始"))
                 or (not ss_animation_source and "初级出道前" in text and "还剩" in text))
            and img.shape[:2] in {(1280, 720), (2560, 1440)}):
        scene = hooks.cv2.cvtColor(hooks.cv2.resize(img, (720, 1280)), hooks.cv2.COLOR_BGR2HSV)[200:1180]
        pink = ((scene[:, :, 0] >= 145) & (scene[:, :, 0] <= 170)
                & (scene[:, :, 1] >= 15) & (scene[:, :, 1] <= 65)
                & (scene[:, :, 2] >= 235))
        cyan = ((scene[:, :, 0] >= 80) & (scene[:, :, 0] <= 110)
                & (scene[:, :, 1] >= 15) & (scene[:, :, 1] <= 65)
                & (scene[:, :, 2] >= 235))
        accent = pink | cyan
        cream = ((scene[:, :, 0] >= 20) & (scene[:, :, 0] <= 40)
                 & (scene[:, :, 1] <= 45) & (scene[:, :, 2] >= 235))
        if (hooks.np.mean(accent) > 0.20 and hooks.np.mean(cream) > 0.20
                and hooks.np.mean(accent | cream) > 0.98
                and hooks.np.mean(accent[:-120, :-120] == accent[120:, 120:]) > 0.97
                and hooks.np.mean(accent[:, :-120] != accent[:, 120:]) > 0.20):
            return True
        rose_field = (((scene[:, :, 0] >= 165) | (scene[:, :, 0] <= 12)) & (scene[:, :, 2] >= 240))
        rose_dark = rose_field & (scene[:, :, 1] >= 32) & (scene[:, :, 1] <= 90)
        rose_light = rose_field & (scene[:, :, 1] <= 26)
        if (hooks.np.mean(rose_field) > 0.98
                and hooks.np.mean(rose_dark) > 0.20 and hooks.np.mean(rose_light) > 0.20
                and hooks.np.mean(hooks.np.abs(scene[:-120, :-120, 1].astype(hooks.np.int16)
                                   - scene[120:, 120:, 1].astype(hooks.np.int16)) <= 8) > 0.94
                and hooks.np.mean(hooks.np.abs(scene[:, :-120, 1].astype(hooks.np.int16)
                                   - scene[:, 120:, 1].astype(hooks.np.int16)) >= 12) > 0.25):
            return True
    return bool(
        (not ss_animation_source or text.startswith(("群星赛\n", "超星赛\n")))
        and top_hud
        and cls._looks_like_training_animation_controls(img)
        and not training_check.accepted
        and not cls._looks_like_training_home_controls(img)
        and (ss_animation_source or not cls._looks_like_blocking_bottom_dialogue(img))
        and not cls._looks_like_training_story_dialogue(img)
        and not cls._looks_like_training_hud_dialogue_box(img)
        and not (hooks.event_option_rows_ready(img) if scenario == "larc" else option_layout["points"])
        and not cls._looks_like_confirm_modal_panel(img)
        and perception.get("screen") not in {"modal_confirm", "event_choice"}
    )


def _looks_like_route_bound_wisdom_acquisition_transition(
    hooks,
    cls,
    img: np.ndarray,
    *,
    route_policy: SafeAdvanceRoutePolicy | None,
    training_check: TrainingMenuPrecheckResult,
) -> bool:
    if (
        route_policy is None
        or route_policy.source != "pending"
        or route_policy.pending_action_id != "training.execute"
        or hooks.re.fullmatch(
            r"[0-9a-f]{64}", str(route_policy.action_source_sha256 or "")
        )
        is None
        or not route_policy.allows_observed_state("loading")
        or training_check.accepted
    ):
        return False
    height, width = img.shape[:2]
    if height <= width or not cls._looks_like_active_bottom_skip_button(img):
        return False
    if (
        cls._looks_like_blocking_bottom_dialogue(img)
        or cls._looks_like_confirm_modal_panel(img)
    ):
        return False
    graph_bgr = img[
        int(height * 0.38) : int(height * 0.78),
        int(width * 0.05) : int(width * 0.95),
    ]
    if graph_bgr.size == 0:
        return False
    graph = hooks.cv2.cvtColor(graph_bgr, hooks.cv2.COLOR_BGR2HSV)
    graph_blur = float(
        hooks.cv2.Laplacian(
            hooks.cv2.cvtColor(graph_bgr, hooks.cv2.COLOR_BGR2GRAY),
            hooks.cv2.CV_64F,
        ).var()
    )
    graph_yellow = float(
        hooks.np.mean(
            (graph[:, :, 0] >= 15)
            & (graph[:, :, 0] <= 45)
            & (graph[:, :, 1] > 70)
            & (graph[:, :, 2] > 110)
        )
    )
    graph_blue = float(
        hooks.np.mean(
            (graph[:, :, 0] >= 95)
            & (graph[:, :, 0] <= 130)
            & (graph[:, :, 1] > 60)
            & (graph[:, :, 2] > 80)
        )
    )
    graph_white = float(
        hooks.np.mean((graph[:, :, 1] < 65) & (graph[:, :, 2] > 170))
    )
    full_hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    full_dark = float(hooks.np.mean(full_hsv[:, :, 2] < 120))
    return bool(
        graph_blur < 8.0
        and graph_yellow > 0.06
        and graph_blue > 0.10
        and graph_white < 0.02
        and full_dark > 0.30
    )


def _looks_like_route_bound_training_cut_in(
    hooks,
    cls,
    img: np.ndarray,
    *,
    route_policy: SafeAdvanceRoutePolicy | None,
    training_check: TrainingMenuPrecheckResult,
    perception: dict[str, Any],
) -> bool:
    if (
        route_policy is None
        or route_policy.source != "pending"
        or route_policy.pending_action_id != "training.execute"
        or hooks.re.fullmatch(
            r"[0-9a-f]{64}", str(route_policy.action_source_sha256 or "")
        )
        is None
        or not route_policy.allows_observed_state("loading")
        or training_check.accepted
    ):
        return False
    screen_text = perception.get("screen_text")
    if not isinstance(screen_text, dict):
        return False
    lines = str(screen_text.get("normalized_text", "")).splitlines()
    normalized_text = "".join(lines)
    option_layout = hooks.detect_event_option_layout(img)
    if (
        len(lines) <= 3
        and (
            ("发" in normalized_text and "训练" in normalized_text)
            or normalized_text.rstrip("!") == "友情训练"
        )
        and cls._looks_like_friendship_training_trigger_animation(
            img,
            allow_white_flash=True,
        )
        and not option_layout["points"]
        and not cls._looks_like_training_home_controls(img)
        and not cls._looks_like_blocking_bottom_dialogue(img)
        and not cls._looks_like_training_story_dialogue(img)
        and not cls._looks_like_training_hud_dialogue_box(img)
        and not cls._looks_like_confirm_modal_panel(img)
    ):
        return True
    if lines[:1] != ["训练"]:
        return False
    if "触发" in normalized_text:
        return bool(
            cls._looks_like_training_top_hud(img)
            and not option_layout["points"]
            and not cls._looks_like_training_home_controls(img)
            and not cls._looks_like_blocking_bottom_dialogue(img)
            and not cls._looks_like_training_story_dialogue(img)
            and not cls._looks_like_training_hud_dialogue_box(img)
            and not cls._looks_like_confirm_modal_panel(img)
        )
    if perception.get("screen") != "game_home" or perception.get("buttons"):
        return False
    height, width = img.shape[:2]
    if height <= width:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    lower_glow = hsv[
        int(height * 0.78) : int(height * 0.96),
        int(width * 0.20) : int(width * 0.90),
    ]
    bottom = hsv[int(height * 0.90) : height, :]
    if lower_glow.size == 0 or bottom.size == 0:
        return False
    lower_white = float(
        hooks.np.mean((lower_glow[:, :, 1] < 75) & (lower_glow[:, :, 2] > 175))
    )
    bottom_white = float(
        hooks.np.mean((bottom[:, :, 1] < 65) & (bottom[:, :, 2] > 170))
    )
    bottom_green = float(
        hooks.np.mean(
            (bottom[:, :, 0] >= 38)
            & (bottom[:, :, 0] <= 92)
            & (bottom[:, :, 1] > 70)
            & (bottom[:, :, 2] > 80)
        )
    )
    return bool(
        lower_white > 0.55
        and bottom_white > 0.45
        and bottom_green < 0.12
        and not option_layout["points"]
        and not cls._looks_like_training_home_controls(img)
        and not cls._looks_like_confirm_modal_panel(img)
    )
