"""Screen-graph setup, race stops and result-page planning.

The planner supplies its live dependency namespace as hooks so legacy
patches of planner globals and the safe_advance facade remain effective.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy

if TYPE_CHECKING:
    from .planner import _AdvancePlanState


def _goal_progress_continue_decision(self, perception, img, evidence):
    goal_progress_continue = self._goal_progress_list_continue_button(perception, img)
    if goal_progress_continue is not None:
        return {
            "action": "tap",
            "reason": "continue_goal_progress_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_progress_continue",
                "x": goal_progress_continue[0],
                "y": goal_progress_continue[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return None


def _plan_stage_screen_graph_setup_and_race_stops(
    hooks,
    self,
    *,
    state: _AdvancePlanState,
    path: Path,
    img: np.ndarray,
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    screen: str,
    evidence: dict[str, Any],
    route_policy: SafeAdvanceRoutePolicy | None,
    allow_return_main_menu_from_training: bool,
    allow_resume_after_skill_handoff: bool,
) -> dict[str, Any] | None:
    training_check = state.training_check
    assert training_check is not None
    atomic_ready_main_menu = state.atomic_ready_main_menu
    main_menu_idle_hud_ready = state.main_menu_idle_hud_ready
    crystal_reward = state.crystal_reward
    assert crystal_reward is not None
    graph_state = dict(perception)
    graph_state["training_menu_precheck"] = evidence["training_menu_precheck"]
    graph_match = self.screen_graph.match(graph_state, img, image_path=str(path))
    if (
        graph_match is not None
        and graph_match.get("node_id") == "resource_prompt"
        and graph_match.get("evidence", {}).get("matched")
        == [{"text_terms": ["恢复"]}]
        and isinstance(screen_text, dict)
        and screen_text.get("dangerous") is False
        and not screen_text.get("resource_terms")
    ):
        hint_lines = tuple(
            "".join(line.split()).replace("！", "!")
            for line in str(screen_text.get("visible_text", "")).splitlines()
            if line.strip()
        )
        if hint_lines[:1] == ("启发等级提升!",) and any(
            hooks.re.fullmatch(r"“[^”]+”的启发等级提升了[1-9][0-9]*", line)
            for line in hint_lines[1:]
        ):
            graph_match = self.screen_graph.match(
                graph_state, img, image_path=str(path),
                candidate_node_ids=[
                    node["id"] for node in self.screen_graph.nodes
                    if node["id"] != "resource_prompt"
                ],
            )
    graph_decision = graph_match.get("decision") if graph_match else None
    if (
        isinstance(graph_decision, dict)
        and graph_match.get("node_id") == "goal_achievement_result"
        and graph_decision.get("action") == "tap"
    ):
        graph_decision = dict(graph_decision)
        graph_decision["reason"] = "continue_goal_achievement_result"
        graph_tap = graph_decision.get("tap")
        if isinstance(graph_tap, dict):
            graph_decision["tap"] = {
                **graph_tap,
                "coordinate_name": "safe_advance.goal_achievement_continue",
            }
    if (
        isinstance(graph_decision, dict)
        and graph_decision.get("reason") == "skip_bottom_dialogue"
        and hooks.SpeedTogglePlanner._bottom_skip_state(img) == "on"
        and not (
            main_menu_idle_hud_ready
            and graph_match.get("node_id") == "bottom_dialogue_main_menu"
        )
    ):
        skip_evidence = dict(evidence)
        skip_evidence["screen_graph"] = graph_decision.get("evidence", {}).get(
            "screen_graph",
            {},
        )
        return self._skip_bottom_dialogue(skip_evidence, img)
    trainee_continue = self._trainee_select_continue_button(perception, img)
    if trainee_continue is not None:
        return self._configured_decision("trainee_select_continue", img, evidence) or self._tap_decision(
            "trainee_select_continue",
            "safe_advance.trainee_continue",
            trainee_continue,
            evidence,
        )
    inheritance_auto_select = self._inheritance_auto_select_button(img)
    if inheritance_auto_select is not None:
        return self._configured_decision("inheritance_auto_select", img, evidence) or self._tap_decision(
            "inheritance_auto_select",
            "safe_advance.inheritance_auto_select",
            inheritance_auto_select,
            evidence,
        )
    inheritance_continue = self._inheritance_select_continue_button(perception, img)
    if inheritance_continue is not None:
        return self._configured_decision("inheritance_select_continue", img, evidence) or self._tap_decision(
            "inheritance_select_continue",
            "safe_advance.inheritance_continue",
            inheritance_continue,
            evidence,
        )
    opening_skip = self._common_bottom_skip_decision(evidence, img)
    if opening_skip is not None:
        return opening_skip
    startup_promo_skip = self._startup_promo_skip_button(img)
    if startup_promo_skip is not None:
        if self._looks_like_partial_inheritance_select_page(img):
            return self._stop("ambiguous_inheritance_page", evidence=evidence)
        return self._tap_decision(
            "skip_startup_promo",
            "safe_advance.bottom_right_skip",
            startup_promo_skip,
            evidence,
        )
    if self._looks_like_support_card_event_dialogue(screen_text, img):
        return self._advance_bottom_dialogue(evidence, img)
    if (
        (graph_match is None or graph_match.get("node_id") == "goal_result")
        and not main_menu_idle_hud_ready
        and self._looks_like_training_top_hud(img)
        and self._looks_like_large_bottom_dialogue(img)
        and not self._looks_like_main_menu_short_dialogue(img)
        and not self._looks_like_race_list(img)
        and not self._looks_like_race_day_main_menu(img)
        and not self._looks_like_training_success_result(img)
        and not self._looks_like_bottom_skip_off_pill(img)
        and not self._looks_like_bottom_skip_toggle_off_control(img)
        and (
            self._looks_like_green_nameplate_bottom_dialogue(img)
            or self._looks_like_training_story_dialogue(img)
        )
    ):
        skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
        if skip_state == "on":
            return self._skip_bottom_dialogue(evidence, img)
        if skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
            return self._enable_bottom_skip_toggle(evidence, img)
        return self._advance_bottom_dialogue(evidence, img)
    if self._looks_like_main_menu_short_dialogue(img):
        if self._looks_like_training_success_result(img):
            return self._skip_bottom_dialogue(evidence, img)
        return hooks.handoff("ready_main_menu", evidence=evidence)
    skill_back = self._skill_acquisition_back_button(img)
    if skill_back is not None:
        if allow_resume_after_skill_handoff:
            return {
                "action": "tap",
                "reason": "resume_after_skill_acquisition_handoff",
                "tap": {
                    "coordinate_name": "safe_advance.skill_acquisition_back",
                    "x": skill_back[0],
                    "y": skill_back[1],
                    "scaled": False,
                },
                "evidence": evidence,
            }
        return hooks.handoff(
            "skill_acquisition_handoff",
            evidence=evidence,
            route_state="skill_acquisition",
            purchase_executed=False,
            resume_available=True,
        )
    support_start_confirm = self._support_deck_start_confirm_button(perception, img)
    if support_start_confirm is not None:
        return self._configured_decision("support_deck_start_confirm", img, evidence) or self._tap_decision(
            "support_deck_start_confirm",
            "safe_advance.support_deck_start_confirm",
            support_start_confirm,
            evidence,
        )
    if "settings_overlay" in set(training_check.failures):
        height, width = img.shape[:2]
        return {
            "action": "tap",
            "reason": "close_settings_overlay",
            "tap": {
                "coordinate_name": "safe_advance.settings_cancel",
                "x": int(width * 0.28),
                "y": int(height * 0.923),
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        isinstance(graph_decision, dict)
        and graph_decision.get("action") in {"stop", "tap", "wait"}
        and graph_match.get("node_id") != "unknown_stop"
    ):
        race_list_like = self._looks_like_race_list(img)
        race_day_like = self._looks_like_race_day_main_menu(img)
        if training_check.accepted:
            race_day_like = bool(
                race_day_like
                and self._looks_like_grand_masters_final_race_day_main_menu(img)
            )
        race_primary_entry = self._bottom_center_primary_green_button(perception, img)
        if race_list_like or race_day_like:
            if (
                race_day_like
                and self._looks_like_race_day_badge(img)
                and self._looks_like_active_bottom_skip_button(img)
                and hooks.SpeedTogglePlanner._bottom_skip_level(img)
                in {"single", "double"}
            ):
                return self._skip_bottom_dialogue(evidence, img)
            goal_progress_decision = _goal_progress_continue_decision(self, perception, img, evidence)
            if goal_progress_decision is not None:
                return goal_progress_decision
            goal_achieved_continue = self._goal_achieved_continue_button(perception, img)
            if goal_achieved_continue is not None:
                return {
                    "action": "tap",
                    "reason": "continue_goal_achievement_result",
                    "tap": {
                        "coordinate_name": "safe_advance.goal_achievement_continue",
                        "x": goal_achieved_continue[0],
                        "y": goal_achieved_continue[1],
                        "scaled": False,
                    },
                    "evidence": evidence,
                }
            if race_primary_entry is not None:
                if race_day_like:
                    return hooks.handoff("race_day_main_menu", evidence=evidence)
                return hooks.handoff("race_list", evidence=evidence)
            goal_remaining_skip = self._goal_remaining_result_skip_button(perception, img)
            if goal_remaining_skip is not None:
                if hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}:
                    return self._skip_bottom_dialogue(evidence, img)
                return {
                    "action": "tap",
                    "reason": "continue_goal_remaining_result",
                    "tap": {
                        "coordinate_name": "safe_advance.goal_remaining_continue",
                        "x": goal_remaining_skip[0],
                        "y": goal_remaining_skip[1],
                        "scaled": False,
                    },
                    "evidence": evidence,
                }
            if self._looks_like_training_story_dialogue(img) or self._looks_like_story_dialogue_with_record_controls(img):
                race_skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
                race_fast_forward = self._race_story_fast_forward_button(
                    img,
                    allow_with_bottom_skip=True,
                )
                if race_fast_forward is not None:
                    return self._race_story_fast_forward_decision(evidence, race_fast_forward)
                if race_skip_state == "on":
                    return self._skip_bottom_dialogue(evidence, img)
                if race_skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
                    return self._enable_bottom_skip_toggle(evidence, img)
                return self._advance_bottom_dialogue(evidence, img)
            if race_day_like:
                return hooks.handoff("race_day_main_menu", evidence=evidence)
            return hooks.handoff("race_list", evidence=evidence)
        if graph_match.get("node_id") == "training_success_result_dialogue":
            skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
            if skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
                return self._enable_bottom_skip_toggle(evidence, img)
            if skip_state == "on" and self._looks_like_active_bottom_skip_button(img):
                return self._skip_bottom_dialogue(evidence, img)
        if graph_match.get("node_id") == "landscape_race_menu":
            landscape_menu_close = self._landscape_race_menu_close_button(img)
            if landscape_menu_close is not None:
                decision_evidence = dict(evidence)
                decision_evidence["screen_graph"] = graph_decision.get("evidence", {}).get("screen_graph", {})
                return self._tap_decision(
                    "close_landscape_race_menu",
                    "safe_advance.landscape_race_menu_close",
                    landscape_menu_close,
                    decision_evidence,
                )
        graph_reason = str(graph_decision.get("reason", ""))
        landscape_race_list_like = (
            str(perception.get("landscape_race_kind", "")) == "landscape_race_list"
        )
        ignore_graph_race_list = (
            graph_reason == "race_list"
            and not race_list_like
            and not race_day_like
            and not landscape_race_list_like
        )
        defer_training_menu_ready = (
            training_check.accepted
            and allow_return_main_menu_from_training
            and graph_match.get("node_id") == "training_menu_ready"
        )
        ignore_graph_bottom_dialogue_main_menu = (
            main_menu_idle_hud_ready
            and graph_match.get("node_id") == "bottom_dialogue_main_menu"
        )
        if (
            not ignore_graph_race_list
            and not defer_training_menu_ready
            and not ignore_graph_bottom_dialogue_main_menu
        ):
            if graph_reason in {
                "skip_bottom_dialogue",
                "enable_bottom_skip_toggle",
            }:
                skip_evidence = dict(evidence)
                skip_evidence["screen_graph"] = graph_decision.get(
                    "evidence", {}
                ).get("screen_graph", {})
                if graph_reason == "enable_bottom_skip_toggle":
                    return self._enable_bottom_skip_toggle(skip_evidence, img)
                return self._skip_bottom_dialogue(skip_evidence, img)
            decision = dict(graph_decision)
            decision_evidence = dict(decision.get("evidence", {}))
            decision_evidence.update(evidence)
            decision_evidence["screen_graph"] = graph_decision.get("evidence", {}).get("screen_graph", {})
            decision["evidence"] = decision_evidence
            return decision
    if training_check.accepted:
        if allow_return_main_menu_from_training and not crystal_reward["present"]:
            decision = self._configured_decision(
                "return_main_menu_from_training",
                img,
                evidence,
            )
            if isinstance(decision, dict) and decision.get("action") == "tap":
                return decision
            return self._stop(
                "return_main_menu_from_training_action_missing",
                evidence=evidence,
            )
        return hooks.handoff("ready_training_menu", evidence=evidence)
    home_training = self._game_home_training_button(perception, img)
    if home_training is not None:
        return {
            "action": "tap",
            "reason": "enter_training_from_home",
            "tap": {
                "coordinate_name": "safe_advance.home_training",
                "x": home_training[0],
                "y": home_training[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    friend_support = self._friend_support_first_card_button(img)
    if friend_support is not None:
        return self._configured_decision("friend_support_select_first", img, evidence) or self._tap_decision(
            "friend_support_select_first",
            "safe_advance.friend_support_first_card",
            friend_support,
            evidence,
        )
    record_close = self._record_modal_close_button(img)
    if record_close is not None:
        return {
            "action": "tap",
            "reason": "close_record_modal",
            "tap": {
                "coordinate_name": "safe_advance.record_close",
                "x": record_close[0],
                "y": record_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    reservation_close = self._race_reservation_list_close_button(img)
    if reservation_close is not None:
        return {
            "action": "tap",
            "reason": "race_reservation_list_close",
            "tap": {
                "coordinate_name": "safe_advance.race_reservation_close",
                "x": reservation_close[0],
                "y": reservation_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    training_result_summary = self._training_result_summary_continue_button(
        evidence,
        perception,
        img,
    )
    if training_result_summary is not None:
        return {
            "action": "tap",
            "reason": "continue_training_result_summary",
            "tap": {
                "coordinate_name": "safe_advance.training_result_continue",
                "x": training_result_summary[0],
                "y": training_result_summary[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    goal_progress_decision = _goal_progress_continue_decision(self, perception, img, evidence)
    if goal_progress_decision is not None:
        return goal_progress_decision
    announcement_close = self._announcement_close_button(img)
    if announcement_close is not None:
        return {
            "action": "tap",
            "reason": "close_announcement",
            "tap": {
                "coordinate_name": "safe_advance.announcement_close",
                "x": announcement_close[0],
                "y": announcement_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    race_playback_menu_close = self._race_playback_menu_close_button(img)
    if race_playback_menu_close is not None:
        return {
            "action": "tap",
            "reason": "close_menu_panel",
            "tap": {
                "coordinate_name": "safe_advance.menu_close",
                "x": race_playback_menu_close[0],
                "y": race_playback_menu_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    trophy_reward_close = self._trophy_reward_close_button(img)
    if trophy_reward_close is not None:
        return {
            "action": "tap",
            "reason": "close_trophy_reward",
            "tap": {
                "coordinate_name": "safe_advance.trophy_reward_close",
                "x": trophy_reward_close[0],
                "y": trophy_reward_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    continue_training = self._continue_training_modal_button(perception, img)
    if continue_training is not None:
        return {
            "action": "tap",
            "reason": "continue_training_modal",
            "tap": {
                "coordinate_name": "safe_advance.continue_training",
                "x": continue_training[0],
                "y": continue_training[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    goal_achieved_continue = self._goal_achieved_continue_button(perception, img)
    if goal_achieved_continue is not None:
        return {
            "action": "tap",
            "reason": "continue_goal_achievement_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_achievement_continue",
                "x": goal_achieved_continue[0],
                "y": goal_achieved_continue[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if self._looks_like_gur_race_entry(img) or (
        self._looks_like_race_list(img)
        and self._bottom_center_primary_green_button(perception, img) is not None
    ):
        return hooks.handoff("race_list", evidence=evidence)
    goal_remaining_skip = self._goal_remaining_result_skip_button(perception, img)
    if goal_remaining_skip is not None:
        if hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}:
            return self._skip_bottom_dialogue(evidence, img)
        return {
            "action": "tap",
            "reason": "continue_goal_remaining_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_remaining_continue",
                "x": goal_remaining_skip[0],
                "y": goal_remaining_skip[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        self._looks_like_training_top_hud(img)
        and self._looks_like_large_bottom_dialogue(img)
        and self._looks_like_dialogue_continue_arrow(img)
        and (
        self._looks_like_bottom_skip_toggle_off_control(img)
        or self._looks_like_bottom_skip_off_pill(img)
        )
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    cn_title_start = (
        None
        if atomic_ready_main_menu or self._looks_like_training_top_hud(img)
        else self._cn_title_start_point(img)
    )
    if cn_title_start is not None:
        return {
            "action": "tap",
            "reason": "tap_title_start",
            "tap": {
                "coordinate_name": "safe_advance.title_start",
                "x": cn_title_start[0],
                "y": cn_title_start[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    race_story_dialogue = (
        self._looks_like_story_dialogue_with_record_controls(img)
        or self._looks_like_training_story_dialogue(img)
    )
    race_primary_entry = self._bottom_center_primary_green_button(perception, img)
    if (
        race_primary_entry is None
        and (self._looks_like_race_day_main_menu(img) or self._looks_like_race_list(img))
        and race_story_dialogue
    ):
        race_skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
        race_fast_forward = self._race_story_fast_forward_button(
            img,
            allow_with_bottom_skip=True,
        )
        if race_fast_forward is not None:
            return self._race_story_fast_forward_decision(evidence, race_fast_forward)
        if race_skip_state == "on":
            return self._skip_bottom_dialogue(evidence, img)
        if race_skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
            return self._enable_bottom_skip_toggle(evidence, img)
        return self._advance_bottom_dialogue(evidence, img)
    if self._looks_like_race_day_main_menu(img):
        return hooks.handoff("race_day_main_menu", evidence=evidence)
    if screen == "race_participant_list":
        from core.auto_trainer.race_route import RaceRoutePlanner

        if RaceRoutePlanner._grand_masters_final_selected_list(evidence, img) is not None:
            return hooks.handoff("race_list", evidence=evidence)
        if {"查看结果", "前往赛事"}.issubset(
            set(str((screen_text or {}).get("normalized_text", "")).splitlines())
        ) and RaceRoutePlanner._race_preview_action_points(img) is not None:
            return self._stop("race_detail", evidence=evidence)
    if (
        self._looks_like_race_detail_action_page(perception, img)
        or self._looks_like_strong_portrait_race_detail(img)
    ):
        return self._stop("race_detail", evidence=evidence)
    if self._looks_like_race_list(img):
        return hooks.handoff("race_list", evidence=evidence)
    if self._looks_like_gur_race_entry(img) and not race_story_dialogue:
        return hooks.handoff("race_list", evidence=evidence)
    if self._looks_like_race_scene_controls(perception, img):
        if self._looks_like_training_story_dialogue(img):
            race_scene_skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
            if race_scene_skip_state == "on" and self._looks_like_active_bottom_skip_button(img):
                return self._skip_bottom_dialogue(evidence, img)
            if race_scene_skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
                return self._enable_bottom_skip_toggle(evidence, img)
            return self._advance_bottom_dialogue(evidence, img)
        return self._stop("race_scene", evidence=evidence)
    honor_title_confirm = self._honor_title_confirm_button(perception, img)
    if honor_title_confirm is not None:
        return self._configured_decision("honor_title", img, evidence) or self._tap_decision(
            "close_honor_title",
            "safe_advance.honor_title_confirm",
            honor_title_confirm,
            evidence,
        )
    early_event_option_layout = hooks.detect_event_option_layout(img)
    race_story_dialogue = self._race_day_story_dialogue_action(evidence, img)
    race_story_single_option = self._single_green_event_option_button(img)
    if (
        race_story_single_option is not None
        and hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}
    ):
        if route_policy is not None and route_policy.constrained:
            return hooks.handoff("event_choice", evidence=evidence)
        return {
            "action": "tap",
            "reason": "choose_single_event_option",
            "tap": {
                "coordinate_name": "safe_advance.single_event_option",
                "x": race_story_single_option[0],
                "y": race_story_single_option[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        race_story_dialogue is not None
        and not early_event_option_layout["points"]
        and self._looks_like_race_day_badge(img)
    ):
        return race_story_dialogue
    single_event_option = race_story_single_option
    if single_event_option is not None:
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
    if (
        self._looks_like_blocking_bottom_dialogue(img)
        and self._looks_like_bottom_skip_toggle_off_control(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        not atomic_ready_main_menu
        and self._looks_like_training_top_hud(img)
        and self._looks_like_training_result_dialogue(img)
        and not early_event_option_layout["points"]
        and hooks.SpeedTogglePlanner._bottom_skip_state(img) == "on"
        and self._looks_like_active_bottom_skip_button(img)
    ):
        return self._skip_bottom_dialogue(evidence, img)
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
    return None
