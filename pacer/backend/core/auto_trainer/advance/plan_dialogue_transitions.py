"""Event, training and loading decisions in the dialogue fallback sequence."""
from __future__ import annotations

from .plan_stage_checks import _NO_DECISION


def _animation_or_fullscreen_result(hooks, self, img, perception, screen_text, evidence, route_policy, scene):
    if (
        hooks.SpeedTogglePlanner._bottom_skip_level(img) == "double"
        and self._looks_like_large_bottom_dialogue(img)
        and self._looks_like_dialogue_continue_arrow(img)
    ):
        return self._skip_bottom_dialogue(evidence, img)
    white_flash_training_pending = bool(
        route_policy is not None
        and route_policy.constrained
        and route_policy.source == "pending"
        and route_policy.pending_action_id == "training.execute"
        and route_policy.allows_observed_state("loading")
        and hooks.re.fullmatch(r"[0-9a-f]{64}", str(route_policy.action_source_sha256 or ""))
        and str((screen_text or {}).get("normalized_text", "")).splitlines()[:1] == ["训练"]
        and not scene.bottom_dialogue_scene
        and not self._looks_like_training_hud_dialogue_box(img)
    )
    if self._looks_like_friendship_training_trigger_animation(
        img, allow_white_flash=white_flash_training_pending,
    ):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "friendship_training_trigger_animation",
            "evidence": evidence,
        }
    if self._looks_like_blank_white_loading(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "blank_white_loading",
            "evidence": evidence,
        }
    fullscreen_continue = self._fullscreen_continue_button(perception, img)
    if (
        fullscreen_continue is not None
        and not scene.dimmed_training_narration
        and not scene.blocking_bottom_dialogue
        and not scene.bottom_dialogue_scene
        and scene.event_option_count < 4
    ):
        return {
            "action": "tap",
            "reason": "continue_fullscreen_result",
            "tap": {
                "coordinate_name": "safe_advance.fullscreen_continue",
                "x": fullscreen_continue[0],
                "y": fullscreen_continue[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return _NO_DECISION


def _event_choice_and_training_transition(
    hooks, self, img, perception, screen_text, evidence, route_policy, scene, skip_state,
):
    if (
        screen_text is not None
        and hooks.is_goal_achievement_title((str(screen_text.get("normalized_text", "")).splitlines() or [None])[0])
        and self._looks_like_goal_achievement_animation(perception, img)
    ):
        return {"action": "wait", "reason": "loading",
                "route_state": "goal_achievement_animation", "evidence": evidence}
    single_event_option = self._single_green_event_option_button(img)
    if single_event_option is not None and not scene.friend_training_effect:
        if route_policy is not None and route_policy.constrained:
            return hooks.handoff("event_choice", evidence=evidence)
        return {
            "action": "tap",
            "reason": "choose_single_event_option",
            "tap": {
                "coordinate_name": "safe_advance.single_event_option",
                "x": single_event_option[0],
                "y": single_event_option[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if scene.event_option_points and not scene.friend_training_effect:
        return self._choose_default_event_option(scene.event_option_points, scene.event_option_count, evidence)
    if (
        skip_state == "off"
        and scene.blocking_bottom_dialogue
        and self._looks_like_training_story_dialogue(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        skip_state == "off"
        and self._looks_like_bottom_skip_toggle_off_control(img)
        and (
            scene.blocking_bottom_dialogue
            or self._looks_like_training_story_dialogue(img)
            or self._looks_like_story_dialogue_with_record_controls(img)
            or self._looks_like_hot_nameplate_bottom_dialogue(img)
        )
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        skip_state == "absent"
        and scene.blocking_bottom_dialogue
        and self._looks_like_bottom_skip_toggle_off_control(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        skip_state in {"off", "on"}
        and self._looks_like_training_success_result(img)
    ):
        return self._skip_bottom_dialogue(evidence, img)
    if (
        skip_state == "on"
        and scene.training_result_dialogue
        and (
            self._looks_like_active_bottom_skip_button(img)
            or self._looks_like_blocking_bottom_dialogue(img)
        )
    ):
        return self._skip_bottom_dialogue(evidence, img)
    if self._looks_like_scenario_connecting_overlay(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "scenario_connecting",
            "evidence": evidence,
        }
    if self._looks_like_game_home_transition(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "game_home_transition",
            "evidence": evidence,
        }
    if scene.scenario_select_page:
        return self._configured_decision("scenario_select_continue", img, evidence) or self._stop(
            "scenario_select",
            evidence=evidence,
        )
    return _NO_DECISION


def _loading_or_title_screen(self, img, perception, screen, evidence, atomic_ready_main_menu):
    if self._looks_like_transition_wipe(perception, img):
        return {
            "action": "wait",
            "reason": "transition",
            "route_state": "transition",
            "evidence": evidence,
        }
    if self._looks_like_loading_spinner(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "loading",
            "evidence": evidence,
        }
    if self._looks_like_white_loading_tips(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "loading_tips",
            "evidence": evidence,
        }
    if self._looks_like_cygames_splash(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "cygames_splash",
            "evidence": evidence,
        }
    if self._looks_like_bilibili_splash(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "bilibili_splash",
            "evidence": evidence,
        }
    if self._looks_like_grand_masters_fragment_animation(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "grand_masters_fragment_animation",
            "evidence": evidence,
        }
    if self._looks_like_grand_masters_wisdom_learn_animation(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "grand_masters_wisdom_learn_animation",
            "evidence": evidence,
        }
    if screen == "landscape_action" and self._looks_like_landscape_racecourse_establishing_loading(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "landscape_racecourse_loading",
            "evidence": evidence,
        }
    if self._looks_like_blurred_loading_overlay(img):
        return self._configured_decision("blurred_loading", img, evidence) or {
            "action": "wait",
            "reason": "loading",
            "route_state": "blurred_loading",
            "evidence": evidence,
        }
    if self._looks_like_startup_progress(img):
        return {
            "action": "wait",
            "reason": "loading",
            "route_state": "startup_loading",
            "evidence": evidence,
        }
    title_start = (
        None
        if atomic_ready_main_menu or self._looks_like_training_top_hud(img)
        else self._title_start_point(img)
    )
    if title_start is not None:
        return {
            "action": "tap",
            "reason": "tap_title_start",
            "tap": {
                "coordinate_name": "safe_advance.title_start",
                "x": title_start[0],
                "y": title_start[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return _NO_DECISION


def _story_and_screen_fallback(
    self, img, perception, screen_text, screen, image_screen, evidence, scene, skip_state,
    atomic_ready_main_menu,
):
    fullscreen_continue = self._fullscreen_continue_button(perception, img)
    if fullscreen_continue is not None and not scene.bottom_dialogue_scene:
        return {
            "action": "tap",
            "reason": "continue_fullscreen_result",
            "tap": {
                "coordinate_name": "safe_advance.fullscreen_continue",
                "x": fullscreen_continue[0],
                "y": fullscreen_continue[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if scene.training_result_dialogue:
        if skip_state == "on":
            return self._skip_bottom_dialogue(evidence, img)
        return self._advance_bottom_dialogue(evidence, img)
    if (
        self._looks_like_training_story_dialogue(img)
        and self._looks_like_bottom_skip_toggle_off_control(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if screen in {"portrait_ui", "unknown", "game_home"} and self._looks_like_story_dialogue_with_record_controls(img):
        if skip_state == "on" and self._looks_like_active_bottom_skip_button(img):
            return self._skip_bottom_dialogue(evidence, img)
        if skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
            return self._enable_bottom_skip_toggle(evidence, img)
        return self._advance_bottom_dialogue(evidence, img)
    if (
        image_screen == "training_menu"
        and not atomic_ready_main_menu
        and self._looks_like_training_top_hud(img)
    ):
        if (
            skip_state == "on"
            and self._looks_like_active_bottom_skip_button(img)
        ):
            return self._skip_bottom_dialogue(evidence, img)
        if skip_state == "absent":
            return {
                "action": "wait",
                "reason": "training_menu_transition",
                "route_state": "loading",
                "evidence": evidence,
            }
    race_story_fast_forward = self._race_story_fast_forward_button(img)
    if race_story_fast_forward is not None:
        return {
            "action": "tap",
            "reason": "skip_race_story_scene",
            "tap": {
                "coordinate_name": "safe_advance.race_story_fast_forward",
                "x": race_story_fast_forward[0],
                "y": race_story_fast_forward[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    story_fast_forward = self._career_opening_closeup_fast_forward_button(
        img
    ) or self._current_vr_opening_fast_forward_button(
        img,
        screen_text,
    ) or self._story_bottom_right_fast_forward_button(img)
    if story_fast_forward is not None:
        return self._configured_decision("story_fast_forward", img, evidence) or self._tap_decision(
            "story_fast_forward",
            "safe_advance.story_fast_forward",
            story_fast_forward,
            evidence,
        )
    if skip_state in {"on", "off"} and screen in {"event_choice", "training_menu", "unknown", "portrait_ui"}:
        return self._advance_dialogue(evidence)
    if screen == "game_home":
        goal_achieved_overlay = self._goal_achieved_animation_overlay_point(img)
        if goal_achieved_overlay is not None:
            return self._tap_decision(
                "continue_goal_achieved_overlay",
                "safe_advance.goal_achieved_overlay",
                goal_achieved_overlay,
                evidence,
            )
    return self._stop(f"unsupported_screen:{screen}", evidence=evidence)
