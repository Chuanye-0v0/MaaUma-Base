"""Scene playback, transitions and final race-route fallbacks."""
from __future__ import annotations

from .stage_frame import NEXT_CHECK, RaceFrame


def plan(planner, frame: RaceFrame, state):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    safe_planner = state.safe_planner
    decision = _preview_controls(planner, frame, safe_planner)
    if decision is not NEXT_CHECK:
        return decision

    swbc_special_entry = planner._swbc_special_entry_go_to_race_button(img)
    if swbc_special_entry is not None:
        if not policy.allow_confirm_race:
            return planner._stop(
                "race_detail:confirm_not_allowed",
                route_state="race_detail",
                evidence=evidence,
            )
        return planner._tap(
            "go_to_race_from_detail",
            "race_detail",
            "race_detail.go_to_race",
            swbc_special_entry,
            evidence,
        )

    if planner._looks_like_event_choice_layout(img):
        return frame.hooks.handoff("event_choice", evidence=evidence)
    if frame.screen == "event_choice" and planner._looks_like_transition_wipe(perception, img):
        return {
            "action": "wait",
            "reason": "transition",
            "route_state": "transition",
            "evidence": evidence,
        }
    if frame.can_handoff_dialogue and frame.screen == "event_choice" and safe_planner._looks_like_training_result_dialogue(img):
        return frame.hooks.handoff("post_race_dialogue", evidence=evidence)
    if frame.can_handoff_dialogue and frame.screen == "training_menu" and safe_planner._looks_like_training_result_dialogue(img):
        return frame.hooks.handoff("post_race_dialogue", evidence=evidence)

    if planner._looks_like_race_detail_go_to_race(perception, img, frame.screen):
        button = planner._bottom_center_green_button(perception, img, min_y_ratio=0.80)
        if button is None:
            return planner._stop("race_detail:no_go_to_race_button", evidence=evidence)
        center_participate_layout = planner._looks_like_center_race_detail_action_layout(img)
        if (
            policy.allow_quick_result
            and not center_participate_layout
            and session is not None
            and session.result_transition_pending
        ):
            return {
                "action": "wait",
                "reason": "loading",
                "route_state": "loading",
                "evidence": evidence,
            }
        if policy.allow_quick_result and not center_participate_layout:
            return planner._configured_decision("race_detail_view_result", img, evidence) or planner._tap(
                "view_race_result",
                "race_detail",
                "race_detail.view_result",
                planner._view_result_button(img, button),
                evidence,
            )
        if not policy.allow_confirm_race:
            return planner._stop("race_detail:confirm_not_allowed", evidence=evidence)
        return planner._tap(
            "go_to_race_from_detail",
            "race_detail",
            "race_detail.go_to_race",
            button,
            evidence,
        )

    if planner._looks_like_result_continue(perception, img):
        # A green footer alone is not verified result ownership.
        if not policy.allow_result_continue:
            return planner._stop("race_result:continue_not_allowed", evidence=evidence)
        button = planner._bottom_center_green_button(perception, img, min_y_ratio=0.72)
        if button is None:
            return planner._stop("race_result:no_continue_button", evidence=evidence)
        return planner._configured_decision("race_result_continue", img, evidence) or planner._tap(
            "race_result_continue",
            "race_result",
            "race_result.continue",
            button,
            evidence,
        )

    if planner._is_landscape(perception):
        # Generic landscape does not establish a race or a skip control.
        if not policy.allow_skip_race_scene:
            return planner._stop("race_scene:skip_not_allowed", evidence=evidence)
        return {
            "action": "wait",
            "reason": "race_scene_running",
            "route_state": "race_scene",
            "evidence": evidence,
        }

    if planner._looks_like_portrait_race_start(perception, img, policy):
        button = planner._bottom_center_green_region(img, min_y_ratio=0.86)
        if button is None:
            return planner._stop("race_scene:no_start_button", evidence=evidence)
        return planner._tap(
            "race_scene_start_or_continue",
            "race_scene",
            "race_scene.start_or_continue",
            button,
            evidence,
        )

    loading_lines = {
        line.strip()
        for line in str((evidence.get("screen_text") or {}).get("normalized_text", "")).splitlines()
        if line.strip()
    }
    if not ("记录" in loading_lines and "关闭" in loading_lines) and planner._looks_like_loading(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "loading",
            "evidence": evidence,
        }

    if planner._looks_like_race_detail_loading(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "race_detail_loading",
            "evidence": evidence,
        }

    if planner._looks_like_portrait_race_scene(perception, img, policy):
        return {
            "action": "wait",
            "reason": "race_scene_running",
            "route_state": "race_scene",
            "evidence": evidence,
        }

    if (
        session is not None
        and session.result_transition_pending
        and frame.screen in {"portrait_ui", "training_menu"}
    ):
        evidence["result_transition_pending"] = True
        return {
            "action": "wait",
            "reason": "race_scene_running",
            "route_state": "race_scene",
            "evidence": evidence,
        }

    return planner._stop(f"unsupported_screen:{frame.screen}", evidence=evidence)


def _preview_controls(planner, frame: RaceFrame, safe_planner):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    if frame.can_handoff_dialogue and planner._looks_like_training_story_dialogue(img):
        return frame.hooks.handoff("post_race_dialogue", evidence=evidence)
    if (
        frame.can_handoff_dialogue and safe_planner._looks_like_story_dialogue_with_record_controls(img)
        and planner._bottom_center_green_button(perception, img, min_y_ratio=0.72) is None
    ):
        return frame.hooks.handoff("post_race_dialogue", evidence=evidence)
    if (
        safe_planner._single_green_event_option_button(img) is not None
        and safe_planner._looks_like_blocking_bottom_dialogue(img)
    ):
        return frame.hooks.handoff("event_choice", evidence=evidence)

    if planner._looks_like_portrait_race_intro_controls(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_intro_skip_button(img), evidence)

    if planner._looks_like_portrait_race_scene_controls(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_intro_skip_button(img), evidence)

    if safe_planner._looks_like_main_training_menu(img):
        return frame.hooks.handoff("ready_main_menu", evidence=evidence)

    race_preview_actions = planner._race_preview_action_points(img)
    quick_result_available = (
        policy.allow_quick_result is True
        and race_preview_actions is not None
        and not race_preview_actions.get("view_result_locked")
    )
    if (
        policy.allow_leave_race_detail is True
        and not quick_result_available
        and planner._looks_like_race_detail_go_to_race(perception, img, frame.screen)
    ):
        back = planner._race_detail_back_button(img)
        if back is None:
            return planner._stop(
                "race_detail:no_back_button",
                route_state="race_detail",
                evidence=evidence,
            )
        return planner._tap(
            "leave_race_detail",
            "race_detail",
            "race_detail.back",
            back,
            evidence,
        )

    if race_preview_actions is not None:
        if policy.allow_quick_result is True and not race_preview_actions.get("view_result_locked"):
            return (None if policy.wbc_only or policy.count_reserved_only else planner._configured_decision("race_detail_view_result", img, evidence)) or planner._tap(
                "view_race_result",
                "race_preview",
                "race_detail.view_result",
                race_preview_actions["view_result"],
                evidence,
            )
        if policy.allow_leave_race_detail is True:
            back = planner._race_detail_back_button(img)
            if back is None:
                return planner._stop(
                    "race_detail:no_back_button",
                    route_state="race_detail",
                    evidence=evidence,
                )
            return planner._tap(
                "leave_race_detail",
                "race_detail",
                "race_detail.back",
                back,
                evidence,
            )
        if (
            policy.allow_quick_result is True
            and race_preview_actions.get("view_result_locked")
            and session is not None
            and session.result_transition_pending
        ):
            return {
                "action": "wait",
                "reason": "loading",
                "route_state": "loading",
                "evidence": evidence,
            }
        if (
            race_preview_actions.get("view_result_locked")
            and policy.allow_locked_race_entry is not True
            and not (policy.count_reserved_only and session is not None
                     and session.count_phase == "confirmed" and session.scheduled_entry_consumed is True)
        ):
            return planner._stop(
                "race_preview:view_result_locked",
                route_state="race_detail",
                evidence=evidence,
            )
        if race_preview_actions.get("view_result_locked") and policy.allow_quick_result is True:
            evidence["quick_result_unavailable_locked"] = True
        if not (policy.allow_confirm_race or policy.allow_skip_race_scene):
            return planner._stop("race_preview:advance_not_allowed", evidence=evidence)
        return planner._tap(
            "go_to_race_from_detail",
            "race_detail",
            "race_detail.go_to_race",
            race_preview_actions["go_to_race"],
            evidence,
        )

    if race_preview_actions is None and planner._looks_like_race_detail_loading(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "race_detail_loading",
            "evidence": evidence,
        }

    if (
        race_preview_actions is None
        and planner._looks_like_unknown_race_preview_action_layout(img)
        and planner._swbc_special_entry_go_to_race_button(img) is None
    ):
        return planner._stop(
            "race_preview:unknown_action_layout",
            route_state="race_detail",
            evidence=evidence,
        )
    return NEXT_CHECK
