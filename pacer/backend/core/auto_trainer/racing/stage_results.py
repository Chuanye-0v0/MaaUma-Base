"""Landscape playback and portrait result handling."""
from __future__ import annotations

from .stage_frame import NEXT_CHECK, RaceFrame


def plan(planner, frame: RaceFrame, state):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    screen_text = frame.screen_text
    session = frame.session
    safe_planner = state.safe_planner
    training_check = state.training_check
    decision = _landscape_or_home(planner, frame, safe_planner, training_check)
    if decision is not NEXT_CHECK:
        return decision

    is_visual_race_list = safe_planner._looks_like_race_list(img)
    early_selected_race_card = planner._selected_race_card_evidence(img)
    early_race_list_title = planner._screen_text_has_race_list_title(evidence)
    early_text_verified_race_list = bool(
        early_race_list_title
        and early_selected_race_card is not None
    )
    norm_check_text = "".join(str((screen_text or {}).get("normalized_text", "")).split())
    if (
        not early_race_list_title
        and planner._screen_text_has_fan_count_result(evidence)
        and (planner._looks_like_rank_points_result(img) or "获得道具" in norm_check_text or "排名表" in norm_check_text)
        and not any(m in norm_check_text for m in ("赛事一览", "赛事详情", "前往赛事", "查看结果", "预测"))
    ):
        is_visual_race_list = False

    reward_continue = planner._race_reward_continue_button(perception, img)
    if reward_continue is not None:
        return planner._continue_observed_result(
            policy, frame.observed_free_control and frame.result_owner, reward_continue, evidence)

    if planner._looks_like_race_reward_next_page(perception, img):
        button = planner._bottom_center_green_button(perception, img, min_y_ratio=0.80)
        if button is None and (policy.allow_result_continue or frame.observed_free_control):
            return planner._stop("race_result:no_continue_button", evidence=evidence)
        return planner._continue_observed_result(policy, frame.observed_free_control, button, evidence)

    image_result_next = planner._race_result_next_button_from_image(img)
    if image_result_next is not None:
        return planner._continue_observed_result(policy, frame.observed_free_control, image_result_next, evidence)

    # A fan/reward list has a real next button; it is not the rank-only
    # animation even when its upper gold badge also matches that layout.
    portrait_result_click = planner._portrait_race_result_click_point(perception, img)
    if (
        not is_visual_race_list
        and not early_race_list_title
        and planner._screen_text_has_fan_count_result(evidence)
        and (planner._looks_like_rank_points_result(img)
             or policy.scenario == "larc" and policy.post_entry_only and portrait_result_click is not None)
    ):
        point = planner._race_result_continue_button(perception, img, screen_text)
        if not policy.allow_result_continue:
            return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)
        if point is None and policy.scenario == "larc" and policy.post_entry_only:
            # Item headers can change the white/green panel ratios, and
            # the mascot may hide the footer label. Require its actual
            # green control instead of the animation's tap-anywhere point.
            return {"action":"wait", "reason":"race_result_controls_loading",
                    "route_state":"race_result", "evidence":evidence}
        point = point or planner._rank_points_next_button(perception, img) or planner._screen_continue_point(img)
        return planner._tap(
            "race_result_continue", "race_result", "race_result.continue", point, evidence,
        )

    normalized_result_text = "".join(
        str((screen_text or {}).get("normalized_text", "")).split()
    )
    if (
        not is_visual_race_list
        and not early_race_list_title
        and not early_text_verified_race_list
        and not planner._has_fan_goal_shortfall_warning_text(evidence)
        and not any(
            marker in normalized_result_text
            for marker in ("赛事详情", "前往赛事", "查看结果", "目标粉丝数")
        )
    ):
        summary_point = safe_planner._race_result_summary_continue_button(
            img, screen_text
        )
        if summary_point is not None:
            return planner._continue_observed_result(
                policy,
                frame.observed_free_control and frame.result_owner,
                summary_point,
                evidence,
            )

    if (portrait_result_click is not None
            and "下一页" in str((screen_text or {}).get("normalized_text", ""))):
        # A finished ranking list can share the gold animation artwork.
        # Its visible Next control takes precedence over tapping the overlay.
        portrait_result_click = planner._race_result_continue_button(perception, img, screen_text) or portrait_result_click
    if portrait_result_click is None:
        brown_overlay = planner._compact_brown_result_overlay(perception, img,
            result_owned=(policy.scenario == "larc" and policy.post_entry_only
                and session is not None and session.result_transition_pending
                and not policy.inspection_only and not policy.count_reserved_only and not policy.wbc_only))
        if brown_overlay is not None:
            evidence["compact_brown_overlay_evidence"] = {
                **brown_overlay, "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            }
            portrait_result_click = (int(img.shape[1] * 0.50), int(img.shape[0] * 0.83))
    if (
        portrait_result_click is None
        and "".join(str((screen_text or {}).get("normalized_text", "")).split()) in {"点击", "名第点击"}
        and planner._compact_gold_result_layout(perception, img)
    ):
        local_rank = planner._read_compact_result_rank(frame.path, img)
        if local_rank is not None:
            evidence["compact_rank_evidence"] = local_rank
            portrait_result_click = (int(img.shape[1] * 0.50), int(img.shape[0] * 0.83))
    if portrait_result_click is not None:
        return planner._continue_observed_result(
            policy, frame.observed_free_control and frame.result_owner, portrait_result_click, evidence)

    if (
        not early_race_list_title
        and planner._looks_like_fan_rank_result(img)
    ):
        point = planner._rank_points_next_button(perception, img)
        if point is None and policy.allow_result_continue:
            point = planner._screen_continue_point(img)
        return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)

    # Story dialogue may retain the race-list header behind its overlay. Resolve the
    # foreground dialogue before text fusion can route the stale header into a
    # non-G1 leave action.
    if (frame.can_handoff_dialogue and planner._looks_like_training_story_dialogue(img)
        and not planner._looks_like_training_home_ready_for_race_entry(perception, img, safe_planner)):
        return frame.hooks.handoff("post_race_dialogue", evidence=evidence)

    participant_text = str(evidence.get("screen_text", {}).get("normalized_text", ""))
    if (policy.scenario == "larc" and frame.screen == "race_participant_list"
            and participant_text.count("人气第") >= 3
            and "参赛!" in participant_text and "赛事一览" not in participant_text):
        button = planner._bottom_center_green_region(img, min_y_ratio=0.82)
        if button is not None:
            evidence["larc_race_participants"] = {"verified": True}
            # This control starts the race. A free skip cannot authorize it.
            if not policy.allow_skip_race_scene:
                return planner._stop("race_scene:skip_not_allowed", evidence=evidence)
            return planner._tap("race_scene_start_or_continue", "race_scene",
                "race_scene.start_or_continue", button, evidence)
    state.is_visual_race_list = is_visual_race_list
    state.early_selected_race_card = early_selected_race_card
    state.early_race_list_title = early_race_list_title
    state.early_text_verified_race_list = early_text_verified_race_list
    return None


def _landscape_or_home(planner, frame: RaceFrame, safe_planner, training_check):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    if frame.landscape_kind == "landscape_loading":
        text = str((frame.screen_text or {}).get("normalized_text", ""))
        if (policy.scenario == "larc" and policy.post_entry_only
                and all(label in text for label in ("获得歌曲", "已获得乐曲", "关闭"))
                and img.shape[:2] == (720, 1280)):
            return planner._tap(
                "close_larc_song_reward", "race_reward", "race_reward.close_song",
                (640, 555), evidence,
            )
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "loading",
            "evidence": evidence,
        }
    if frame.landscape_kind == "landscape_race_menu":
        close_button = safe_planner._landscape_race_menu_close_button(img)
        if close_button is None:
            return planner._stop("race_menu:no_close_button", route_state="race_menu", evidence=evidence)
        return planner._tap(
            "close_landscape_race_menu",
            "race_menu",
            "race_menu.close",
            close_button,
            evidence,
        )
    if frame.landscape_kind == "landscape_race_list":
        button = planner._bottom_center_green_region(img, min_y_ratio=0.82)
        if button is None:
            return planner._stop("race_list:no_primary_entry", evidence=evidence)
        if not policy.allow_enter_race:
            return planner._stop("race_list:enter_not_allowed", evidence=evidence)
        return planner._tap(
            "enter_race_from_list",
            "race_list",
            "race_list.primary_entry",
            button,
            evidence,
        )
    if frame.landscape_kind in {"landscape_race_title", "landscape_race_pre_start"}:
        start_button = planner._landscape_bottom_center_green_action_button(img)
        if start_button is not None:
            if frame.landscape_kind == "landscape_race_pre_start":
                height, width = img.shape[:2]
                start_button = (width // 2, max(start_button[1], int(height * 0.90)))
            if not (policy.allow_enter_race or policy.allow_confirm_race):
                return planner._stop("race_scene:start_not_allowed", evidence=evidence)
            return planner._tap(
                "race_scene_start_or_continue",
                "race_scene",
                "race_scene.start_or_continue",
                start_button,
                evidence,
            )

    if frame.landscape_kind == "landscape_race_running":
        if not (policy.allow_skip_race_scene or frame.observed_free_control):
            return planner._stop("race_scene:skip_not_allowed", evidence=evidence)
        skip_point = planner._right_bottom_race_skip_to_end_point(img)
        if skip_point is not None:
            return planner._skip_observed_scene(policy, skip_point, evidence)
        return {
            "action": "wait",
            "reason": "race_scene_running",
            "route_state": "race_scene",
            "evidence": evidence,
        }

    if frame.landscape_kind is None:
        landscape_skip_state = planner._landscape_race_skip_toggle_state(img)
    else:
        landscape_skip_state = None
    if landscape_skip_state in {"on", "off"}:
        if not (policy.allow_skip_race_scene or frame.observed_free_control):
            return planner._stop("race_scene:skip_not_allowed", evidence=evidence)
        skip_point = planner._right_bottom_race_skip_to_end_point(img)
        if skip_point is not None:
            return planner._skip_observed_scene(policy, skip_point, evidence)
        return {
            "action": "wait",
            "reason": "landscape_race_skip_enabled",
            "route_state": "race_scene",
            "evidence": evidence,
        }

    if policy.scenario != "larc" and "race_hub" in set(training_check.failures):
        if not policy.allow_enter_race:
            return planner._stop("wbc_hub:enter_not_allowed", evidence=evidence)
        height, width = img.shape[:2]
        decision = planner._configured_decision("wbc_race_hub", img, evidence) or planner._tap(
            "enter_race_from_wbc_hub",
            "wbc_race_hub",
            "wbc_hub.race",
            (int(width * 0.71), int(height * 0.835)),
            evidence,
        )
        decision["wbc_hub_verification"] = {
            "source": "wbc_race_hub",
            "scenario": "grand_masters",
            "action_id": "wbc_hub.race",
            "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            "single_use": True,
        }
        return decision
    if safe_planner._connection_conflict_return_title_button(img) is not None:
        return planner._stop("connection_conflict", evidence=evidence)
    if safe_planner._looks_like_race_day_main_menu(img):
        if not policy.allow_enter_race:
            return planner._stop("race_day:enter_not_allowed", evidence=evidence)
        return planner._race_day_main_menu_decision(
            img,
            policy,
            evidence,
        )
    return NEXT_CHECK
