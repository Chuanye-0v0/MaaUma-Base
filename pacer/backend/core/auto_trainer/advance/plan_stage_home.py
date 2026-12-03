"""Atomic training-home and Grand Masters mechanic planning.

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

from .plan_stage_checks import _support_deck_start_decision

# A matched handler may itself return None. Only this sentinel continues the stage.
_NO_MATCH = object()


def _plan_stage_atomic_home_and_gm_mechanics(
    hooks,
    self,
    *,
    state: _AdvancePlanState,
    path: Path,
    img: np.ndarray,
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    evidence: dict[str, Any],
    route_policy: SafeAdvanceRoutePolicy | None,
    prefer_scenario_hold: bool,
    scenario: str | None = None,
) -> dict[str, Any] | None:
    training_check = state.training_check
    atomic_main_menu = hooks.analyze_main_menu_state(
        hooks.io_path(path).read_bytes(),
        scenario=scenario or "grand_masters",
    )
    atomic_screen = atomic_main_menu.get("fields", {}).get("screen", {})
    atomic_evidence = {
        "screen": atomic_screen.get("value"),
        "confidence": atomic_screen.get("confidence"),
        "abstained": atomic_screen.get("abstained"),
        "valid_for_training": atomic_main_menu.get("valid_for_training"),
    }
    evidence["atomic_main_menu_state"] = atomic_evidence
    atomic_main_menu_identified = bool(
        atomic_evidence["screen"] == "main_menu"
        and not atomic_evidence["abstained"]
        and float(atomic_evidence["confidence"] or 0.0) >= hooks.HIGH_CONFIDENCE
    )
    atomic_ready_main_menu = bool(
        atomic_main_menu_identified
        and atomic_evidence["valid_for_training"] is True
    )
    if self._looks_like_post_action_connection_wait(
        ready_surface=atomic_ready_main_menu,
        screen_text=screen_text,
        route_policy=route_policy,
    ):
        evidence = dict(evidence)
        evidence["post_action_main_menu_connection_wait"] = True
        return {
            "action": "wait",
            "reason": "loading",
            "state": "connection_overlay_wait",
            "route_state": "connection_overlay",
            "evidence": evidence,
        }
    main_menu_idle_hud_ready = bool(
        route_policy is not None
        and route_policy.allows_observed_state("main_menu")
        and atomic_ready_main_menu
        and self._looks_like_training_home_controls(img)
        and not self._looks_like_blocking_bottom_dialogue(img)
    )
    decision = _title_or_training_home(
        hooks, self, img, screen_text, evidence, route_policy,
        atomic_ready_main_menu=atomic_ready_main_menu,
        atomic_main_menu_identified=atomic_main_menu_identified,
    )
    if decision is not _NO_MATCH:
        return decision

    decision = _grand_masters_tutorial(hooks, self, img, perception, screen_text, evidence)
    if decision is not _NO_MATCH:
        return decision

    if training_check is None:
        training_check = hooks.TrainingMenuPrechecker().check(path)
    evidence["training_menu_precheck"] = {
        "accepted": training_check.accepted,
        "reason": training_check.reason,
        "selected_tab": training_check.selected_tab,
        "failures": list(training_check.failures),
    }
    if self._looks_like_post_action_connection_wait(
        ready_surface=training_check.accepted,
        screen_text=screen_text,
        route_policy=route_policy,
    ):
        evidence = dict(evidence)
        evidence["post_action_training_menu_connection_wait"] = True
        return {
            "action": "wait",
            "reason": "loading",
            "state": "connection_overlay_wait",
            "route_state": "connection_overlay",
            "evidence": evidence,
        }
    # A support-deck page can contain generic "continue"/rating text in
    # its OCR stream.  Resolve its visual controls before text-only final
    # rating branches below; the formal safety gate still evaluates the
    # same frame packet before any live tap.
    support_friend_slot = self._support_deck_empty_friend_slot_button(img)
    if support_friend_slot is not None:
        return self._configured_decision("support_deck_select_friend", img, evidence) or self._tap_decision(
            "support_deck_select_friend",
            "safe_advance.support_deck_friend_slot",
            support_friend_slot,
            evidence,
        )
    if self._looks_like_support_deck_page(img):
        return _support_deck_start_decision(self, img, evidence)
    grand_masters_effects_close = self._grand_masters_effects_close_button(
        img,
        screen_text,
    )
    if grand_masters_effects_close is not None:
        evidence["grand_masters_effects_list"] = {
            "present": True,
            "source": "specific_text_and_layout",
        }
        return {
            "action": "tap",
            "reason": "close_grand_masters_effects",
            "route_state": "scenario_effects_close",
            "tap": {
                "coordinate_name": "safe_advance.grand_masters_effects_close",
                "x": grand_masters_effects_close[0],
                "y": grand_masters_effects_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    crystal_reward = hooks.detect_grand_masters_crystal_reward_overlay(
        img,
        visible_text=screen_text,
    )
    evidence["grand_masters_crystal_reward"] = crystal_reward
    if crystal_reward["text_match"]:
        return self._grand_masters_crystal_reward_decision(evidence, img)
    if crystal_reward["present"]:
        return {
            "action": "wait",
            "reason": "grand_masters_crystal_reward_unconfirmed",
            "route_state": "loading",
            "evidence": evidence,
        }
    decision = _wisdom_and_result_controls(
        self, img, perception, screen_text, evidence, route_policy, prefer_scenario_hold,
    )
    if decision is not _NO_MATCH:
        return decision
    state.training_check = training_check
    state.atomic_main_menu_identified = atomic_main_menu_identified
    state.atomic_ready_main_menu = atomic_ready_main_menu
    state.main_menu_idle_hud_ready = main_menu_idle_hud_ready
    state.crystal_reward = crystal_reward
    return None


def _title_or_training_home(
    hooks, self, img, screen_text, evidence, route_policy, *,
    atomic_ready_main_menu, atomic_main_menu_identified,
):
    title_start = (
        None
        if atomic_ready_main_menu
        else self._current_cn_title_start_point(img)
    )
    title_text_hint = (
        screen_text.get("primary_hint")
        if isinstance(screen_text, dict)
        else None
    )
    if (
        title_start is None
        and not atomic_ready_main_menu
        and isinstance(title_text_hint, dict)
        and title_text_hint.get("screen") == "title_screen"
        and float(title_text_hint.get("confidence", 0.0) or 0.0) >= 0.95
    ):
        title_start = (int(img.shape[1] * 0.50), int(img.shape[0] * 0.85))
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
    if (
        self._looks_like_race_day_main_menu(img)
        and self._looks_like_race_day_primary_action(img)
    ):
        if (
            self._looks_like_race_day_badge(img)
            and self._looks_like_active_bottom_skip_button(img)
            and hooks.SpeedTogglePlanner._bottom_skip_level(img) == "single"
        ):
            return self._skip_bottom_dialogue(evidence, img)
        return hooks.handoff("race_day_main_menu", evidence=evidence)
    if (
        atomic_main_menu_identified
        and self._looks_like_main_training_menu(img)
        and not (
            route_policy is not None
            and route_policy.allows_observed_state("main_menu")
            and atomic_ready_main_menu
        )
    ):
        if (
            self._looks_like_training_story_dialogue(img)
            and self._looks_like_training_hud_dialogue_box(img)
        ):
            skip_level = hooks.SpeedTogglePlanner._bottom_skip_level(img)
            if skip_level in {"off", "single"}:
                return self._skip_bottom_dialogue(evidence, img)
            if (
                skip_level == "double"
                and self._looks_like_main_menu_short_dialogue(img)
            ):
                evidence = dict(evidence)
                evidence["bottom_skip_level"] = skip_level
                return hooks.handoff("ready_main_menu", evidence=evidence)
            if skip_level == "double":
                return self._skip_bottom_dialogue(evidence, img)
        if (
            not atomic_ready_main_menu
            and self._looks_like_training_home_controls(img)
            and not self._looks_like_training_story_dialogue(img)
            and not self._looks_like_blocking_bottom_dialogue(img)
        ):
            return hooks.handoff("ready_main_menu", evidence=evidence)
        return hooks.handoff("ready_training_menu", evidence=evidence)
    return _NO_MATCH


def _grand_masters_tutorial(hooks, self, img, perception, screen_text, evidence):
    tutorial_offer = self._grand_masters_tutorial_offer_evidence(img)
    evidence["grand_masters_tutorial_offer"] = tutorial_offer
    if tutorial_offer["candidate"]:
        if not self._grand_masters_tutorial_offer_text_confirmed(screen_text):
            return self._stop(
                "grand_masters_tutorial_offer_unconfirmed",
                evidence=evidence,
            )
        bottom = tutorial_offer.get("bottom_point")
        if not isinstance(bottom, list) or len(bottom) != 2:
            return self._stop(
                "grand_masters_tutorial_offer_unconfirmed",
                evidence=evidence,
            )
        return self._tap_decision(
            "decline_grand_masters_tutorial",
            "safe_advance.grand_masters_tutorial_decline",
            (int(bottom[0]), int(bottom[1])),
            evidence,
        )

    tutorial_topics = self._grand_masters_tutorial_topic_menu_evidence(img)
    evidence["grand_masters_tutorial_topics"] = tutorial_topics
    if tutorial_topics.get("candidate"):
        if not tutorial_topics["present"]:
            return self._stop(
                "grand_masters_tutorial_topics_unconfirmed",
                evidence=evidence,
            )
        if screen_text is None:
            # Preserve the established offline planner contract for this
            # exact five-option menu.  Formal live execution always supplies
            # a FrameSafety text packet and therefore cannot use this path.
            option_layout = hooks.detect_event_option_layout(img)
            if int(option_layout["option_count"]) == 5:
                return self._choose_default_event_option(
                    option_layout["points"],
                    5,
                    evidence,
                )
            return self._stop(
                "grand_masters_tutorial_topics_unconfirmed",
                evidence=evidence,
            )
        if not self._grand_masters_tutorial_topic_text_confirmed(screen_text):
            return self._stop(
                "grand_masters_tutorial_topics_unconfirmed",
                evidence=evidence,
            )
        height, width = img.shape[:2]
        return self._tap_decision(
            "skip_grand_masters_tutorial_topics",
            "safe_advance.grand_masters_tutorial_skip",
            (
                int(round(width * 360 / 720)),
                int(round(height * 831 / 1280)),
            ),
            evidence,
        )

    grand_masters_tutorial_finish = self._grand_masters_tutorial_finish_button(img)
    if grand_masters_tutorial_finish is not None:
        return self._tap_decision(
            "finish_grand_masters_tutorial",
            "safe_advance.grand_masters_tutorial_close",
            grand_masters_tutorial_finish,
            evidence,
        )

    grand_masters_tutorial = self._grand_masters_tutorial_continue_button(
        perception,
        img,
    )
    if grand_masters_tutorial is not None:
        return self._tap_decision(
            "continue_grand_masters_tutorial",
            "safe_advance.grand_masters_tutorial_continue",
            grand_masters_tutorial,
            evidence,
        )
    return _NO_MATCH


def _wisdom_and_result_controls(
    self, img, perception, screen_text, evidence, route_policy, prefer_scenario_hold,
):
    skill_evolution = self._skill_evolution_action(img, screen_text)
    if skill_evolution is not None:
        action, point = skill_evolution
        if action == "select":
            self._pending_skill_evolution_confirm = True
            return self._tap_decision(
                "select_skill_evolution",
                "safe_advance.skill_evolution_select",
                point,
                evidence,
            )
        if action == "confirm_selection":
            self._pending_skill_evolution_confirm = False
            return self._tap_decision(
                "confirm_skill_evolution_selection",
                "safe_advance.skill_evolution_confirm",
                point,
                evidence,
            )
        self._pending_skill_evolution_confirm = False
        return self._tap_decision(
            "confirm_skill_evolution",
            "safe_advance.skill_evolution_dialog_confirm",
            point,
            evidence,
        )
    else:
        self._pending_skill_evolution_confirm = False
    knowledge_close = self._knowledge_table_close_button(img)
    if knowledge_close is not None:
        return {
            "action": "tap",
            "reason": "close_knowledge_table",
            "tap": {
                "coordinate_name": "safe_advance.knowledge_close",
                "x": knowledge_close[0],
                "y": knowledge_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    learn_wisdom = self._learn_wisdom_button(perception, img)
    if learn_wisdom is not None:
        if prefer_scenario_hold:
            hold_close = self._available_knowledge_table_close_button(img)
            if hold_close is None:
                return self._stop(
                    "scenario_hold_close_unconfirmed",
                    evidence=evidence,
                )
            return {
                "action": "tap",
                "reason": "hold_available_wisdom",
                "route_state": "scenario_hold",
                "tap": {
                    "coordinate_name": "safe_advance.knowledge_hold_close",
                    "x": hold_close[0],
                    "y": hold_close[1],
                    "scaled": False,
                },
                "evidence": evidence,
            }
        return {
            "action": "tap",
            "reason": "learn_wisdom_modal",
            "tap": {
                "coordinate_name": "safe_advance.learn_wisdom",
                "x": learn_wisdom[0],
                "y": learn_wisdom[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    goal_remaining_summary = self._goal_remaining_text_continue_button(
        evidence,
        perception,
        img,
    )
    if goal_remaining_summary is not None:
        return {
            "action": "tap",
            "reason": "continue_goal_remaining_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_remaining_continue",
                "x": goal_remaining_summary[0],
                "y": goal_remaining_summary[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    trainee_detail_close = self._trainee_detail_close_button(
        screen_text,
        img,
    )
    if (
        trainee_detail_close is not None
        and route_policy is not None
        and route_policy.source == "pending"
        and route_policy.pending_action_id
        == "safe_advance.confirm_inheritance_factors"
        and route_policy.allows_observed_state("dialogue")
    ):
        return self._tap_decision(
            "close_trainee_detail",
            "safe_advance.trainee_detail_close",
            trainee_detail_close,
            evidence,
        )
    return _NO_MATCH
