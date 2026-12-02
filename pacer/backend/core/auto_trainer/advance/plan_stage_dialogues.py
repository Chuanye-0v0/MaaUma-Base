"""Dialogue, transition and final visual-fallback planning.

The planner supplies its live dependency namespace as hooks so legacy
patches of planner globals and the safe_advance facade remain effective.
"""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy

if TYPE_CHECKING:
    from .planner import _AdvancePlanState


def _safe_confirm_decision(self, perception, img, evidence):
    safe_confirm = self._safe_green_confirm_button(perception, img)
    if safe_confirm is not None:
        return {
            "action": "tap",
            "reason": "confirm_safe_modal",
            "tap": {
                "coordinate_name": "safe_advance.safe_confirm",
                "x": safe_confirm[0],
                "y": safe_confirm[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return None


def _reward_skip_decision(hooks, self, img, evidence):
    reward_skip = self._bottom_right_skip_button(img)
    if (
        reward_skip is not None
        and hooks.SpeedTogglePlanner._bottom_skip_state(img) == "absent"
        and not self._looks_like_blocking_bottom_dialogue(img)
        and not self._looks_like_bottom_skip_toggle_off_control(img)
        and not self._looks_like_bottom_skip_off_pill(img)
    ):
        return {
            "action": "tap",
            "reason": "skip_bottom_right_reward",
            "tap": {
                "coordinate_name": "safe_advance.bottom_right_skip",
                "x": reward_skip[0],
                "y": reward_skip[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return None


def _go_to_race_decision(self, go_to_race, screen_text, evidence):
    if not self._fan_goal_shortfall_warning_text_verified(screen_text):
        return self._stop("fan_goal_warning_text_unverified", evidence=evidence)
    return {
        "action": "tap",
        "reason": "go_to_race_modal",
        "tap": {
            "coordinate_name": "safe_advance.go_to_race",
            "x": go_to_race[0],
            "y": go_to_race[1],
            "scaled": False,
        },
        "evidence": evidence,
    }


def _team_formation_decision(self, img, evidence):
    team_close = self._team_formation_page_close_button(img)
    if team_close is not None:
        return self._tap_decision(
            "close_team_formation_page",
            "safe_advance.team_formation_page_close",
            team_close,
            evidence,
        )
    return self._configured_decision("team_formation", img, evidence) or self._stop(
        "team_formation",
        evidence=evidence,
    )


def _plan_stage_dialogues_transitions_and_fallbacks(
    hooks,
    self,
    *,
    state: _AdvancePlanState,
    img: np.ndarray,
    image_screen: str,
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    screen: str,
    evidence: dict[str, Any],
    route_policy: SafeAdvanceRoutePolicy | None,
    allow_resume_after_skill_handoff: bool,
    allow_finish_training_with_unused_skill_points: bool,
) -> dict[str, Any]:
    training_check = state.training_check
    assert training_check is not None
    atomic_main_menu_identified = state.atomic_main_menu_identified
    atomic_ready_main_menu = state.atomic_ready_main_menu
    main_menu_idle_hud_ready = state.main_menu_idle_hud_ready
    skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
    if (
        self._looks_like_training_home_controls(img)
        and self._go_to_race_modal_button(perception, img) is None
        and self._safe_green_confirm_button(perception, img) is None
        and not self._looks_like_confirm_modal_panel(img)
    ):
        home_dialogue = (
            self._looks_like_training_hud_dialogue_box(img)
            or self._looks_like_training_story_dialogue(img)
        )
        home_blocking = (
            (
                "blocking_screen" in set(training_check.failures)
                and not main_menu_idle_hud_ready
            )
            or (
                self._looks_like_training_story_dialogue(img)
                and not main_menu_idle_hud_ready
            )
        )
        if (
            home_dialogue
            and skip_state == "on"
            and self._looks_like_active_bottom_skip_button(img)
            and not self._looks_like_ready_wisdom_fragment_panel(img)
            and not main_menu_idle_hud_ready
        ):
            return self._skip_bottom_dialogue(evidence, img)
        if home_dialogue and home_blocking:
            if skip_state == "on":
                return self._skip_bottom_dialogue(evidence, img)
            if skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
                return self._enable_bottom_skip_toggle(evidence, img)
            return self._advance_bottom_dialogue(evidence, img)
        if (
            screen == "event_choice"
            and skip_state == "on"
            and home_dialogue
            and home_blocking
        ):
            return self._skip_bottom_dialogue(evidence, img)
        if (
            screen == "event_choice"
            and skip_state == "off"
            and home_dialogue
            and home_blocking
        ):
            return self._enable_bottom_skip_toggle(evidence, img)
        if (
            home_dialogue
            and not self._looks_like_ready_wisdom_fragment_panel(img)
            and self._looks_like_live_bottom_skip_toggle_off_control(img)
        ):
            return self._enable_bottom_skip_toggle(evidence, img)
        if (
            not home_dialogue
            and not self._looks_like_ready_wisdom_fragment_panel(img)
            and self._looks_like_live_bottom_skip_toggle_off_control(img)
        ):
            return self._enable_bottom_skip_toggle(evidence, img)
        decision = hooks.handoff("ready_main_menu", evidence=evidence)
        if (
            route_policy is not None
            and route_policy.allows_observed_state("main_menu")
            and atomic_ready_main_menu
        ):
            decision["route_state"] = "main_menu"
        return decision
    participation_close = self._post_career_participation_prompt_action(
        img,
        screen_text,
    )
    if participation_close is not None:
        return self._tap_decision(
            "close_post_career_participation_prompt",
            "safe_advance.post_career_participation_close",
            participation_close,
            evidence,
        )
    if self._looks_like_team_formation_page(img):
        return _team_formation_decision(self, img, evidence)
    event_option_layout = hooks.detect_event_option_layout(img)
    event_option_points = event_option_layout["points"]
    event_option_count = int(event_option_layout["option_count"])
    friend_training_effect = self._looks_like_friend_training_effect_frame(img)
    blocking_bottom_dialogue = self._looks_like_blocking_bottom_dialogue(img)
    scenario_select_page = self._looks_like_scenario_select_page(img)
    training_result_dialogue = (
        self._looks_like_training_result_dialogue(img)
        and not scenario_select_page
    )
    bottom_dialogue_scene = (
        (blocking_bottom_dialogue or self._looks_like_training_story_dialogue(img))
        and not scenario_select_page
    )
    dimmed_training_narration = self._looks_like_dimmed_training_narration(img)
    # A post-training gain animation keeps the training HUD and the global
    # skip/shorten controls visible.  The generic fullscreen-button detector
    # can merge those two adjacent green controls and mistake them for a
    # continue button.  Route the frame through the skip-level policy first:
    # single upgrades once; double waits for the already-enabled auto skip.
    if (
        screen == "training_menu"
        and self._looks_like_main_training_menu(img)
        and training_result_dialogue
        and hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}
        and not main_menu_idle_hud_ready
    ):
        return self._skip_bottom_dialogue(evidence, img)
    wisdom_prompt_confirm = self._wisdom_learning_prompt_confirm_button(
        evidence,
        perception,
        img,
    )
    if wisdom_prompt_confirm is not None:
        return {
            "action": "tap",
            "reason": "confirm_wisdom_learning_prompt",
            "tap": {
                "coordinate_name": "safe_advance.wisdom_learning_prompt_confirm",
                "x": wisdom_prompt_confirm[0],
                "y": wisdom_prompt_confirm[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    rest_confirm = self._common_rest_confirmation_decision(evidence, perception, img)
    if rest_confirm is not None:
        return rest_confirm
    swbc_skill_shortage_result = self._swbc_skill_shortage_result_continue_button(
        evidence,
        perception,
        img,
    )
    if swbc_skill_shortage_result is not None:
        return {
            "action": "tap",
            "reason": "continue_swbc_skill_shortage_result",
            "tap": {
                "coordinate_name": "safe_advance.swbc_result_continue",
                "x": swbc_skill_shortage_result[0],
                "y": swbc_skill_shortage_result[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    swbc_ranked_reward = self._swbc_ranked_reward_continue_button(
        evidence,
        perception,
        img,
    )
    if swbc_ranked_reward is not None:
        return {
            "action": "tap",
            "reason": "continue_swbc_ranked_reward",
            "tap": {
                "coordinate_name": "safe_advance.swbc_ranked_reward_continue",
                "x": swbc_ranked_reward[0],
                "y": swbc_ranked_reward[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    swbc_growth_summary = self._swbc_growth_summary_continue_button(
        evidence,
        perception,
        img,
    )
    if swbc_growth_summary is not None:
        return {
            "action": "tap",
            "reason": "continue_swbc_growth_summary",
            "tap": {
                "coordinate_name": "safe_advance.swbc_growth_summary_continue",
                "x": swbc_growth_summary[0],
                "y": swbc_growth_summary[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    unused_points_finish = self._finish_training_unused_points_confirm_button(
        perception, screen_text, img
    )
    if unused_points_finish is not None:
        return self._plan_finish_training_confirmation(
            unused_points_finish, screen_text, img, evidence,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
        )
    safe_confirm_decision = _safe_confirm_decision(self, perception, img, evidence)
    if safe_confirm_decision is not None:
        return safe_confirm_decision
    race_recommendation_confirm = self._race_recommendation_top_confirm_button(
        evidence,
        perception,
        img,
    )
    if race_recommendation_confirm is not None:
        return {
            "action": "tap",
            "reason": "confirm_race_recommendation_top",
            "tap": {
                "coordinate_name": "safe_advance.race_recommendation_top_confirm",
                "x": race_recommendation_confirm[0],
                "y": race_recommendation_confirm[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if allow_resume_after_skill_handoff:
        skill_page = hooks.inspect_skill_acquisition_page(img)
        evidence["skill_acquisition_resume_page"] = skill_page
        if skill_page.get("accepted") is True:
            back_control = self._skill_acquisition_back_control(img)
            if back_control is None:
                return self._stop(
                    "skill_handoff_resume_back_control_unverified",
                    evidence=evidence,
                )
            return {
                "action": "tap",
                "reason": "resume_after_skill_acquisition_handoff",
                "tap": {
                    "coordinate_name": "safe_advance.skill_acquisition_back",
                    "x": back_control[0],
                    "y": back_control[1],
                    "scaled": False,
                },
                "evidence": evidence,
            }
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
        and not bottom_dialogue_scene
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
        and not dimmed_training_narration
        and not blocking_bottom_dialogue
        and not bottom_dialogue_scene
        and event_option_count < 4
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
    go_to_race = self._go_to_race_modal_button(perception, img)
    if go_to_race is not None:
        return _go_to_race_decision(self, go_to_race, screen_text, evidence)
    finish_training = self._finish_training_confirm_button(perception, img)
    if finish_training is not None:
        return self._plan_finish_training_confirmation(
            finish_training, screen_text, img, evidence,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
            visual_fallback=True,
        )
    safe_confirm_decision = _safe_confirm_decision(self, perception, img, evidence)
    if safe_confirm_decision is not None:
        return safe_confirm_decision
    # Login-reward pages can momentarily resemble a stack of event-choice
    # cards while their reward icons animate.  Their dedicated bottom-right
    # skip control is more specific than the generic option-layout detector,
    # so resolve it before event-choice routing.
    reward_skip_decision = _reward_skip_decision(hooks, self, img, evidence)
    if reward_skip_decision is not None:
        return reward_skip_decision
    if (
        screen_text is not None
        and hooks.is_goal_achievement_title((str(screen_text.get("normalized_text", "")).splitlines() or [None])[0])
        and self._looks_like_goal_achievement_animation(perception, img)
    ):
        return {"action": "wait", "reason": "loading",
                "route_state": "goal_achievement_animation", "evidence": evidence}
    single_event_option = self._single_green_event_option_button(img)
    if single_event_option is not None and not friend_training_effect:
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
    if event_option_points and not friend_training_effect:
        return self._choose_default_event_option(event_option_points, event_option_count, evidence)
    if (
        skip_state == "off"
        and blocking_bottom_dialogue
        and self._looks_like_training_story_dialogue(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        skip_state == "off"
        and self._looks_like_bottom_skip_toggle_off_control(img)
        and (
            blocking_bottom_dialogue
            or self._looks_like_training_story_dialogue(img)
            or self._looks_like_story_dialogue_with_record_controls(img)
            or self._looks_like_hot_nameplate_bottom_dialogue(img)
        )
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        skip_state == "absent"
        and blocking_bottom_dialogue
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
        and training_result_dialogue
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
    if scenario_select_page:
        return self._configured_decision("scenario_select_continue", img, evidence) or self._stop(
            "scenario_select",
            evidence=evidence,
        )
    participation_close = self._post_career_participation_prompt_action(
        img,
        screen_text,
    )
    if participation_close is not None:
        return self._tap_decision(
            "close_post_career_participation_prompt",
            "safe_advance.post_career_participation_close",
            participation_close,
            evidence,
        )
    if self._looks_like_team_formation_page(img):
        return _team_formation_decision(self, img, evidence)
    fullscreen_continue = self._fullscreen_continue_button(perception, img)
    if (
        fullscreen_continue is not None
        and not dimmed_training_narration
        and not bottom_dialogue_scene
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
    if (
        dimmed_training_narration
        and not event_option_points
        and hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}
    ):
        return self._skip_bottom_dialogue(evidence, img)
    if event_option_points and not friend_training_effect:
        return self._choose_default_event_option(event_option_points, event_option_count, evidence)
    if self._looks_like_main_training_menu(img):
        if (
            not atomic_main_menu_identified
            and not self._looks_like_training_home_controls(img)
            and training_result_dialogue
            and hooks.SpeedTogglePlanner._bottom_skip_level(img) == "double"
        ):
            return self._skip_bottom_dialogue(evidence, img)
        if self._looks_like_blocking_bottom_dialogue(img):
            if skip_state == "off":
                return self._enable_bottom_skip_toggle(evidence, img)
            if skip_state == "on":
                return self._skip_bottom_dialogue(evidence, img)
            return self._advance_bottom_dialogue(evidence, img)
        if self._looks_like_bottom_skip_toggle_off_control(img):
            return self._enable_bottom_skip_toggle(evidence, img)
        return hooks.handoff("ready_main_menu", evidence=evidence)
    if skip_state == "off" and self._looks_like_inheritance_performance_scene(img):
        return self._enable_bottom_skip_toggle(evidence, img)
    if skip_state == "off" and self._looks_like_blocking_bottom_dialogue(img):
        if not self._looks_like_green_nameplate_bottom_dialogue(img):
            return self._advance_bottom_dialogue(evidence, img)
        return self._enable_bottom_skip_toggle(evidence, img)
    if skip_state == "on" and self._looks_like_blocking_bottom_dialogue(img):
        return self._skip_bottom_dialogue(evidence, img)
    if (
        skip_state in {"on", "off"}
        and self._looks_like_blocking_bottom_dialogue(img)
    ):
        return self._advance_bottom_dialogue(evidence, img)
    if skip_state in {"on", "off"} and friend_training_effect:
        return self._advance_dialogue(evidence)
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
    go_to_race = self._go_to_race_modal_button(perception, img)
    if go_to_race is not None:
        return _go_to_race_decision(self, go_to_race, screen_text, evidence)
    finish_training = self._finish_training_confirm_button(perception, img)
    if finish_training is not None:
        return self._plan_finish_training_confirmation(
            finish_training, screen_text, img, evidence,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
            visual_fallback=True,
        )
    safe_confirm_decision = _safe_confirm_decision(self, perception, img, evidence)
    if safe_confirm_decision is not None:
        return safe_confirm_decision
    if (
        training_result_dialogue
        and skip_state == "off"
        and self._looks_like_training_story_dialogue(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    menu_close = self._menu_panel_close_button(img)
    if menu_close is not None:
        return {
            "action": "tap",
            "reason": "close_menu_panel",
            "tap": {
                "coordinate_name": "safe_advance.menu_close",
                "x": menu_close[0],
                "y": menu_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    reward_skip_decision = _reward_skip_decision(hooks, self, img, evidence)
    if reward_skip_decision is not None:
        return reward_skip_decision
    if (
        screen == "modal_confirm"
        and training_result_dialogue
        and not self._looks_like_confirm_modal_panel(img)
    ):
        return self._advance_bottom_dialogue(evidence, img)
    if screen == "modal_confirm":
        return self._stop("modal_confirm", evidence=evidence)
    fullscreen_continue = self._fullscreen_continue_button(perception, img)
    if fullscreen_continue is not None and not bottom_dialogue_scene:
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
    if training_result_dialogue:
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
