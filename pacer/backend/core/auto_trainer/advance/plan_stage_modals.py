"""Early modal recognition and safety-text planning.

The planner supplies its live dependency namespace as hooks so legacy
patches of planner globals and the safe_advance facade remain effective.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy

from .plan_stage_checks import _NO_DECISION, _verified_continue_training_point


def _plan_stage_early_modals_and_safety_text(
    hooks,
    self,
    *,
    path: Path,
    img: np.ndarray,
    image_perception: dict[str, Any],
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    evidence: dict[str, Any],
    visible_text: str | None,
    scenario: str | None,
    route_policy: SafeAdvanceRoutePolicy | None,
    allow_enter_training_from_global_home: bool,
    allow_recruit_return_home: bool,
    allow_resume_after_skill_handoff: bool,
    allow_return_main_menu_from_training: bool,
    authenticated_scenario_select: bool,
    career_goal_observed_turn: int | None,
    career_goal_text_order_verified: bool,
    persisted_career_goal_observation_sha256: str | None,
    persisted_career_goal_ledger_revision: int | None,
) -> dict[str, Any] | None:
    decision = _race_and_confirmation_modals(
        self, img, image_perception, perception, screen_text, evidence, route_policy, scenario,
    )
    if decision is not _NO_DECISION:
        return decision
    decision = _screen_text_decision(
        hooks, self, path, img, image_perception, perception, screen_text, evidence, route_policy,
        allow_enter_training_from_global_home, allow_recruit_return_home,
    )
    if decision is not _NO_DECISION:
        return decision
    decision = _route_training_menu(
        hooks, self, path, img, evidence, route_policy, allow_return_main_menu_from_training,
    )
    if decision is not _NO_DECISION:
        return decision
    decision = _career_goal_observation(
        hooks, self, path, evidence, visible_text, career_goal_observed_turn,
        career_goal_text_order_verified, persisted_career_goal_observation_sha256,
        persisted_career_goal_ledger_revision,
    )
    if decision is not _NO_DECISION:
        return decision

    return _skill_handoff_or_scenario_select(
        hooks, self, img, screen_text, evidence, allow_resume_after_skill_handoff,
        authenticated_scenario_select,
    )


def _race_and_confirmation_modals(
    self, img, image_perception, perception, screen_text, evidence, route_policy, scenario,
):
    if screen_text is not None:
        goddess_wisdom_confirm = self._goddess_wisdom_acquisition_confirm_button(
            evidence,
            perception,
            img,
        )
        if goddess_wisdom_confirm is not None:
            return self._tap_decision(
                "confirm_wisdom_learning_prompt",
                "safe_advance.wisdom_learning_prompt_confirm",
                goddess_wisdom_confirm,
                evidence,
            )
    inheritance_confirm = self._inheritance_factor_result_confirm_button(
        screen_text,
        img,
    )
    if (
        inheritance_confirm is not None
        and route_policy is not None
        and route_policy.source == "pending"
        and route_policy.pending_action_id
        == "safe_advance.confirm_inheritance_factors"
        and route_policy.allows_observed_state("dialogue")
        and self._inheritance_factor_second_confirmation_text_verified(
            screen_text
        )
    ):
        return self._tap_decision(
            "confirm_inheritance_factors",
            "safe_advance.confirm_inheritance_factors",
            inheritance_confirm,
            evidence,
        )
    if self._looks_like_gur_race_confirmation_text(screen_text):
        return self._stop(
            "race_detail",
            route_state="race_detail_confirm",
            evidence=evidence,
        )
    if self._looks_like_wbc_race_confirmation(screen_text, img):
        return self._stop(
            "race_detail",
            route_state="race_detail_confirm",
            evidence=evidence,
        )
    pre_resource = self._plan_pre_resource_race_confirmation(
        img,
        screen_text,
        scenario or "",
        evidence,
    )
    if pre_resource is not None:
        return pre_resource
    # A final confirmation modal can be visually identified even when the
    # OCR fallback returns mojibake.  Stop before any generic green-button
    # route so an unreadable resource-spend confirmation can never be
    # mistaken for the support-deck start action.
    if (
        (screen_text is None or not bool(screen_text.get("dangerous")))
        and self._looks_like_unreadable_resource_modal(img)
    ):
        return self._stop("resource_prompt_unreadable", evidence=evidence)
    continue_training = _verified_continue_training_point(self, screen_text, image_perception, img)
    if continue_training is not None:
        return self._tap_decision(
            "continue_training_modal",
            "safe_advance.continue_training",
            continue_training,
            evidence,
        )
    clock_cancel = self._clock_retry_cancel_decision(img, screen_text, evidence)
    if clock_cancel is not None:
        return clock_cancel
    final_loss_next = self._final_loss_result_next_button(img, perception, screen_text, route_policy)
    if final_loss_next is not None:
        return self._tap_decision("continue_final_loss_result", "safe_advance.final_loss_result_continue",
            final_loss_next, evidence)
    shortened_event_settings = self._common_shorten_settings_decision(img, evidence, enable_skip_first=scenario == "larc")
    if shortened_event_settings is not None:
        return shortened_event_settings
    go_to_race = self._go_to_race_modal_button(perception, img)
    if go_to_race is not None:
        if not self._fan_goal_shortfall_warning_text_verified(screen_text):
            return self._stop("fan_goal_warning_text_unverified", evidence=evidence)
        return self._tap_decision(
            "go_to_race_modal",
            "safe_advance.go_to_race",
            go_to_race,
            evidence,
        )
    result_summary = None
    if not (
        route_policy is not None
        and route_policy.allows_observed_state("training_menu")
    ):
        result_summary = self._race_result_summary_continue_button(img, screen_text)
    if result_summary is not None:
        return self._tap_decision(
            "continue_race_result",
            "safe_advance.race_result_continue",
            result_summary,
            evidence,
        )
    return _NO_DECISION


def _screen_text_decision(
    hooks, self, path, img, image_perception, perception, screen_text, evidence, route_policy,
    allow_enter_training_from_global_home, allow_recruit_return_home,
):
    if screen_text is None:
        return _NO_DECISION
    evidence["screen_text"] = screen_text
    if allow_recruit_return_home:
        recruit_home = self._recruit_return_home_point(
            path,
            img,
            screen_text,
        )
        if recruit_home is not None:
            return self._tap_decision(
                "return_home_from_recruit",
                "safe_advance.recruit_return_home",
                recruit_home,
                evidence,
            )
    received_reward_skip = self._received_login_reward_skip_point(
        img,
        perception,
        screen_text,
    )
    if received_reward_skip is not None:
        return self._tap_decision(
            "skip_received_login_reward",
            "safe_advance.bottom_right_skip",
            received_reward_skip,
            evidence,
        )
    if screen_text.get("dangerous"):
        return _dangerous_resource_prompt(
            hooks, self, img, image_perception, screen_text, evidence, route_policy,
            allow_enter_training_from_global_home,
        )

    normalized_text = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    if (
        "\u65e5\u671f\u53d8\u5316" in normalized_text
        or "\u65e5\u671f\u53d1\u751f\u4e86\u53d8\u5316" in normalized_text
    ):
        date_change_confirm = self._safe_green_confirm_button(
            perception,
            img,
            allow_obscured_background=True,
        )
        if date_change_confirm is not None:
            return self._tap_decision(
                "date_change_confirm",
                "safe_advance.date_change_confirm",
                date_change_confirm,
                evidence,
            )
    additional_data_download = self._additional_data_download_confirm_button(
        evidence,
        perception,
        img,
    )
    if additional_data_download is not None:
        return self._tap_decision(
            "confirm_additional_data_download",
            "safe_advance.additional_data_download_confirm",
            additional_data_download,
            evidence,
        )
    pass_renewal_cancel = self._pass_renewal_cancel_button(
        screen_text,
        img,
    )
    if pass_renewal_cancel is not None:
        return self._tap_decision(
            "close_pass_renewal_popup",
            "safe_advance.pass_renewal_cancel",
            pass_renewal_cancel,
            evidence,
        )
    return _NO_DECISION


def _route_training_menu(
    hooks, self, path, img, evidence, route_policy, allow_return_main_menu_from_training,
):
    if route_policy is None or not route_policy.allows_observed_state("training_menu"):
        return _NO_DECISION
    training_check = hooks.TrainingMenuPrechecker().check(path)
    evidence["training_menu_precheck"] = {
        "accepted": training_check.accepted,
        "reason": training_check.reason,
        "selected_tab": training_check.selected_tab,
        "failures": list(training_check.failures),
        "evidence": training_check.evidence,
    }
    if training_check.accepted:
        if allow_return_main_menu_from_training:
            return self._configured_decision(
                "return_main_menu_from_training", img, evidence
            ) or self._stop(
                "training_menu_return_action_missing", evidence=evidence
            )
        decision = hooks.handoff("ready_training_menu", evidence=evidence)
        decision["route_state"] = "training_menu"
        return decision
    return _NO_DECISION


def _career_goal_observation(
    hooks, self, path, evidence, visible_text, career_goal_observed_turn,
    career_goal_text_order_verified, persisted_career_goal_observation_sha256,
    persisted_career_goal_ledger_revision,
):
    if career_goal_observed_turn is None:
        return _NO_DECISION
    try:
        goal_observation = hooks.perceive_goal_page(
            path,
            visible_text=visible_text or "",
            source_frame_sha256=hooks.hashlib.sha256(hooks.io_path(path).read_bytes()).hexdigest(),
            observed_turn=career_goal_observed_turn,
            text_order_verified=career_goal_text_order_verified,
        )
    except hooks.CareerGoalPerceptionError as exc:
        return self._stop(
            "career_goal_observation_invalid",
            evidence={
                **evidence,
                "career_goal_error": str(exc),
            },
        )
    if goal_observation.screen != "unknown":
        evidence["career_goal_observation"] = (
            hooks.career_goal_observation_to_dict(goal_observation)
        )
        if goal_observation.screen == "goal_failure_summary":
            return self._stop(
                "career_goal_failure_evidence_required",
                evidence=evidence,
            )
        if not goal_observation.is_content_complete:
            return self._stop(
                "career_goal_observation_required",
                evidence=evidence,
            )
        if (
            persisted_career_goal_observation_sha256
            != goal_observation.observation_sha256
            or type(persisted_career_goal_ledger_revision) is not int
            or persisted_career_goal_ledger_revision <= 0
        ):
            reason = (
                "career_goal_observation_required"
                if persisted_career_goal_observation_sha256 is None
                and persisted_career_goal_ledger_revision is None
                else "career_goal_persistence_mismatch"
            )
            return self._stop(reason, evidence=evidence)
        evidence["career_goal_persistence"] = {
            "observation_sha256": (
                persisted_career_goal_observation_sha256
            ),
            "ledger_revision": persisted_career_goal_ledger_revision,
        }
    return _NO_DECISION


def _skill_handoff_or_scenario_select(
    hooks, self, img, screen_text, evidence, allow_resume_after_skill_handoff,
    authenticated_scenario_select,
):
    if allow_resume_after_skill_handoff or (
        screen_text is not None
        and "技能获取" in str(screen_text.get("normalized_text", ""))
        and self._skill_acquisition_back_control(img) is not None
    ):
        skill_page = hooks.inspect_skill_acquisition_page(img)
        evidence[
            "skill_acquisition_resume_page" if allow_resume_after_skill_handoff
            else "skill_acquisition_page"
        ] = skill_page
        if skill_page.get("accepted") is True:
            back_control = self._skill_acquisition_back_control(img)
            if back_control is None:
                return self._stop(
                    "skill_handoff_resume_back_control_unverified",
                    evidence=evidence,
                )
            if not allow_resume_after_skill_handoff:
                return hooks.handoff(
                    "skill_acquisition_handoff", evidence=evidence,
                    route_state="skill_acquisition", purchase_executed=False,
                    resume_available=True,
                )
            return self._tap_decision(
                "resume_after_skill_acquisition_handoff",
                "safe_advance.skill_acquisition_back",
                back_control,
                evidence,
            )

    if authenticated_scenario_select:
        if not self._looks_like_scenario_select_page(img):
            return self._stop(
                "authenticated_scenario_scope_mismatch",
                evidence=evidence,
            )
        return self._configured_decision(
            "scenario_select_continue", img, evidence
        ) or self._stop("scenario_select", evidence=evidence)
    return None


def _dangerous_resource_prompt(
    hooks, self, img, image_perception, screen_text, evidence, route_policy,
    allow_enter_training_from_global_home,
):
    if self._is_account_login_conflict_text(screen_text.get("normalized_text", "")):
        return self._stop("account_login_conflict", evidence=evidence)
    resource_terms = {
        str(term)
        for term in screen_text.get("resource_terms", [])
        if isinstance(term, str)
    }
    carrot_event_narrative = hooks.is_carrot_event_narrative(
        str(screen_text.get("visible_text", "")),
        tuple(resource_terms),
    )
    if (
        carrot_event_narrative
        and route_policy is not None
        and route_policy.source == "pending"
        and str(route_policy.pending_action_id or "").startswith(
            "event_choice."
        )
        and route_policy.allows_observed_state("dialogue")
        and self._looks_like_large_bottom_dialogue(img)
        and self._looks_like_dialogue_continue_arrow(img)
        and hooks.SpeedTogglePlanner._bottom_skip_level(img) == "double"
    ):
        evidence["carrot_event_followup_scope"] = {
            "pending_action_id": route_policy.pending_action_id,
            "resource_terms": sorted(resource_terms),
        }
        return self._skip_bottom_dialogue(evidence, img)
    if (
        hooks.detect_event_option_layout(img)["points"]
        and carrot_event_narrative
    ):
        return hooks.handoff(
            "event_choice",
            route_state="event_choice",
            evidence=evidence,
        )
    if (
        resource_terms
        and resource_terms.issubset(hooks._GLOBAL_HOME_PASSIVE_RESOURCE_TERMS)
        and self.is_post_career_global_home(img)
    ):
        greeting_dialogue = self._global_home_greeting_dialogue_button(
            screen_text,
            img,
        )
        if greeting_dialogue is not None:
            return self._tap_decision(
                "dismiss_global_home_greeting",
                "safe_advance.global_home_dialogue",
                greeting_dialogue,
                evidence,
            )
        if allow_enter_training_from_global_home:
            home_training = self._game_home_training_button(
                image_perception,
                img,
            )
            if home_training is not None:
                return self._tap_decision(
                    "enter_training_from_home",
                    "safe_advance.home_training",
                    home_training,
                    evidence,
                )
        return self._stop("global_home", evidence=evidence)
    announcement_close = self._announcement_close_button(img)
    if announcement_close is not None:
        return self._tap_decision(
            "close_announcement",
            "safe_advance.announcement_close",
            announcement_close,
            evidence,
        )
    trophy_reward_close = self._trophy_reward_close_button(img)
    if trophy_reward_close is not None:
        return self._tap_decision(
            "close_trophy_reward",
            "safe_advance.trophy_reward_close",
            trophy_reward_close,
            evidence,
        )
    final_loss_recovery = self._final_loss_recovery_decision(
        img,
        evidence,
    )
    if (
        isinstance(final_loss_recovery, dict)
        and final_loss_recovery.get("reason") == "cancel_clock_retry"
    ):
        return final_loss_recovery
    training_pass_close = self._training_pass_reset_close_button(
        screen_text,
        img,
    )
    if training_pass_close is not None:
        return self._tap_decision(
            "close_training_pass_reset",
            "safe_advance.training_pass_reset_close",
            training_pass_close,
            evidence,
        )
    pass_renewal_cancel = self._pass_renewal_cancel_button(
        screen_text,
        img,
    )
    if pass_renewal_cancel is not None:
        return self._tap_decision(
            "close_pass_renewal_popup",
            "safe_advance.pass_renewal_cancel",
            pass_renewal_cancel,
            evidence,
        )
    return self._stop("resource_prompt", evidence=evidence)
