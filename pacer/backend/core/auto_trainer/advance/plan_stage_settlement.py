"""Career settlement, setup and wisdom-fragment checks.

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

from .plan_stage_checks import _support_deck_start_decision, _verified_continue_training_point

# A matched handler may itself return None. Only this sentinel continues the stage.
_NO_MATCH = object()


def _plan_stage_settlement_and_wisdom_checks(
    hooks,
    self,
    *,
    state: _AdvancePlanState,
    path: Path,
    img: np.ndarray,
    image_perception: dict[str, Any],
    image_screen: str,
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    evidence: dict[str, Any],
    route_policy: SafeAdvanceRoutePolicy | None,
    allow_enter_training_from_global_home: bool,
    allow_career_end_finish_after_skill_handoff: bool,
) -> dict[str, Any] | None:
    decision = _global_home_and_login_rewards(
        self, img, perception, screen_text, evidence, allow_enter_training_from_global_home,
    )
    if decision is not _NO_MATCH:
        return decision

    decision = _result_and_race_screens(
        hooks, self, img, perception, screen_text, evidence, route_policy,
    )
    if decision is not _NO_MATCH:
        return decision

    # The support-deck screen also contains generic continuation text.
    # Check its stronger visual/page evidence before the text-driven final
    # training rating classifier can claim the same frame.
    training_check = hooks.TrainingMenuPrechecker().check(path)
    if training_check.accepted:
        early_support_friend_slot = self._support_deck_empty_friend_slot_button(img)
        if early_support_friend_slot is not None:
            return self._configured_decision("support_deck_select_friend", img, evidence) or self._tap_decision(
                "support_deck_select_friend",
                "safe_advance.support_deck_friend_slot",
                early_support_friend_slot,
                evidence,
            )
        if self._looks_like_support_deck_page(img):
            return _support_deck_start_decision(self, img, evidence)

    if self._looks_like_route_bound_training_cut_in(
        img,
        route_policy=route_policy,
        training_check=training_check,
        perception=perception,
    ) or self._looks_like_route_bound_wisdom_acquisition_transition(
        img,
        route_policy=route_policy,
        training_check=training_check,
    ) or self._looks_like_training_action_animation(
        img,
        route_policy=route_policy,
        training_check=training_check,
        perception=perception,
    ):
        return {
            "action": "wait",
            "reason": "training_action_animation_wait",
            "route_state": "loading",
            "evidence": evidence,
        }

    if image_screen != "training_menu" and self._looks_like_final_career_reward(
        screen_text, img
    ):
        point = self._fullscreen_continue_button(perception, img)
        if point is None:
            return self._stop(
                "final_career_reward:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_final_career_reward",
            "safe_advance.final_career_reward_continue",
            point,
            evidence,
        )

    if self._looks_like_final_training_rating(screen_text, img):
        point = self._fullscreen_continue_button(perception, img)
        if point is None:
            return self._stop(
                "final_training_rating:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_final_training_rating",
            "safe_advance.final_training_rating_continue",
            point,
            evidence,
        )

    inheritance_confirm = self._inheritance_factor_result_confirm_button(
        screen_text,
        img,
    )
    if inheritance_confirm is not None:
        return self._tap_decision(
            "confirm_inheritance_factors",
            "safe_advance.confirm_inheritance_factors",
            inheritance_confirm,
            evidence,
        )

    if allow_career_end_finish_after_skill_handoff:
        career_end_finish = self._career_end_finish_button(screen_text, img)
        if career_end_finish is not None:
            return self._tap_decision(
                "open_career_end_finish_confirmation",
                "safe_advance.career_end_finish",
                career_end_finish,
                evidence,
            )

    career_end_skill = self._career_end_skill_acquisition_button(
        screen_text,
        img,
    )
    if career_end_skill is not None:
        return self._tap_decision(
            "open_career_end_skill_acquisition",
            "safe_advance.career_end_skill_acquisition",
            career_end_skill,
            evidence,
        )

    inheritance_factor = self._inheritance_factor_confirm_button(img)
    if inheritance_factor is not None:
        return self._tap_decision(
            "inheritance_factor_confirm",
            "safe_advance.inheritance_factor_confirm",
            inheritance_factor,
            evidence,
        )

    if self._looks_like_healthy_game_advisory(screen_text, img):
        height, width = img.shape[:2]
        point = self._fullscreen_continue_button(perception, img) or (
            int(width * 0.50),
            int(height * 0.95),
        )
        return self._tap_decision(
            "continue_healthy_game_advisory",
            "safe_advance.healthy_game_advisory_continue",
            point,
            evidence,
        )

    continue_training = _verified_continue_training_point(self, screen_text, image_perception, img)
    if continue_training is not None:
        return self._tap_decision(
            "continue_training_modal",
            "safe_advance.continue_training",
            continue_training,
            evidence,
        )

    final_loss_recovery = self._final_loss_recovery_decision(img, evidence)
    if final_loss_recovery is not None:
        return final_loss_recovery

    decision = _wisdom_or_connection_dialog(hooks, self, img, screen_text, evidence)
    if decision is not _NO_MATCH:
        return decision
    state.training_check = training_check
    return None


def _global_home_and_login_rewards(
    self, img, perception, screen_text, evidence, allow_enter_training_from_global_home,
):
    if self.is_post_career_global_home(img):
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
            home_training = self._game_home_training_button(perception, img)
            if home_training is not None:
                return self._tap_decision(
                    "enter_training_from_home",
                    "safe_advance.home_training",
                    home_training,
                    evidence,
                )
        return self._stop("global_home", evidence=evidence)

    team_prompt_close = self._team_formation_completion_prompt_close_button(
        screen_text,
        img,
    )
    if team_prompt_close is not None:
        return self._tap_decision(
            "close_team_formation_prompt",
            "safe_advance.team_formation_prompt_close",
            team_prompt_close,
            evidence,
        )

    activity_story_close = self._activity_story_unlock_close_button(
        screen_text,
        img,
    )
    if activity_story_close is not None:
        return self._tap_decision(
            "close_activity_story_unlock",
            "safe_advance.activity_story_unlock_close",
            activity_story_close,
            evidence,
        )

    login_walk_reward = self._login_walk_reward_continue_point(screen_text, img)
    if login_walk_reward is not None:
        return self._tap_decision(
            "continue_login_walk_reward",
            "safe_advance.login_walk_reward_continue",
            login_walk_reward,
            evidence,
        )
    return _NO_MATCH


def _result_and_race_screens(hooks, self, img, perception, screen_text, evidence, route_policy):
    if self._looks_like_final_support_reward(screen_text, img):
        height, width = img.shape[:2]
        decision = self._tap_decision(
            "next_support_reward_page",
            "safe_advance.support_reward_next_page",
            (int(width * 0.50), int(height * 0.936)),
            evidence,
        )
        decision["post_tap_confirmation"] = "career_complete_global_home"
        return decision

    if self._looks_like_factor_research_slot_upgrade(img):
        point = self._fullscreen_continue_button(perception, img)
        if point is None:
            return self._stop(
                "factor_research_slot_upgrade:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_factor_research_slot_upgrade",
            "safe_advance.factor_research_slot_upgrade_continue",
            point,
            evidence,
        )

    if self._looks_like_pending_training_result_log(
        evidence, perception, img, route_policy=route_policy,
    ):
        return self._skip_bottom_dialogue(evidence, img)

    training_result_summary = self._training_result_summary_continue_button(
        evidence,
        perception,
        img,
    )
    if training_result_summary is not None:
        return self._tap_decision(
            "continue_training_result_summary",
            "safe_advance.training_result_continue",
            training_result_summary,
            evidence,
        )

    if (
        (
            self._looks_like_wbc_race_hub(img)
            or self._looks_like_wbc_entry_splash(img)
        )
        and not self._looks_like_story_dialogue_with_record_controls(img)
        and not self._looks_like_training_story_dialogue(img)
    ):
        return self._stop("wbc_race_hub", evidence=evidence)

    if (
        self._looks_like_gur_race_entry(img)
        and not self._looks_like_story_dialogue_with_record_controls(img)
        and not self._looks_like_training_story_dialogue(img)
    ):
        return hooks.handoff("race_list", evidence=evidence)

    if self._looks_like_event_point_reward(screen_text):
        point = self._fullscreen_continue_button(perception, img)
        if point is None:
            return self._stop(
                "event_point_reward:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_event_point_reward",
            "safe_advance.event_point_reward_next_page",
            point,
            evidence,
        )

    if self._looks_like_event_reward_overlay(img):
        point = self._fullscreen_continue_button(perception, img)
        if point is None:
            return self._stop(
                "event_reward_overlay:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_event_reward_overlay",
            "safe_advance.event_reward_overlay_continue",
            point,
            evidence,
        )

    goal_failure_summary = self._goal_failure_summary_continue_button(
        screen_text,
        perception,
        img,
    )
    if goal_failure_summary is not None:
        evidence['career_outcome']={'goal_failed':True,'source':'visible_goal_failure_summary'}
        return self._tap_decision(
            "continue_goal_failure_summary",
            "safe_advance.goal_failure_summary_continue",
            goal_failure_summary,
            evidence,
        )

    if self._looks_like_final_career_summary(screen_text, img):
        point = self._fullscreen_continue_button(
            perception,
            img,
        ) or self._final_settlement_bottom_green_button(img)
        if point is None:
            return self._stop(
                "final_career_summary:no_continue_button",
                evidence=evidence,
            )
        return self._tap_decision(
            "continue_final_career_summary",
            "safe_advance.final_career_summary_continue",
            point,
            evidence,
        )
    return _NO_MATCH


def _wisdom_or_connection_dialog(hooks, self, img, screen_text, evidence):
    wisdom_candidate = self._looks_like_wisdom_fragment_candidate(img)
    if wisdom_candidate and self._looks_like_forbidden_spend_modal(img):
        return self._stop("resource_prompt_unreadable", evidence=evidence)
    if wisdom_candidate:
        wisdom_result = self._classify_wisdom_fragment_dialog(img)
        height, width = img.shape[:2]
        normalization = (
            "native_720"
            if (width, height) == (720, 1280)
            else "controlled_synthetic_1440_to_720"
        )
        evidence["wisdom_fragment_unavailable"] = {
            "normalization": normalization,
            "template_reference_size": [720, 1280],
            "match_state": wisdom_result.state.value,
        }
        if wisdom_result.state is hooks.WisdomFragmentDialogState.ASSET_ERROR:
            evidence["wisdom_fragment_unavailable"]["asset_error"] = wisdom_result.asset_error
            return self._stop("wisdom_fragment_template_unavailable", evidence=evidence)
        if wisdom_result.state is hooks.WisdomFragmentDialogState.NO_MATCH:
            return self._stop("wisdom_fragment_confirmation_unverified", evidence=evidence)
        if wisdom_result.tap is None:
            return self._stop("wisdom_fragment_confirmation_unverified", evidence=evidence)
        return {
            "action": "tap",
            "reason": "confirm_wisdom_fragment_unavailable",
            "route_state": "scenario_confirmation",
            "tap": {
                "coordinate_name": "safe_advance.wisdom_fragment_unavailable_confirm",
                "x": wisdom_result.tap[0],
                "y": wisdom_result.tap[1],
                "scaled": False,
            },
            "evidence": evidence,
        }

    connection_conflict_return = self._connection_conflict_return_title_button(img)
    if connection_conflict_return is not None:
        raw_text = str((screen_text or {}).get("normalized_text", ""))
        if self._is_account_login_conflict_text(raw_text):
            return self._stop("account_login_conflict", evidence=evidence)
        return {
            "action": "tap",
            "reason": "return_title_from_connection_conflict",
            "tap": {
                "coordinate_name": "safe_advance.return_title",
                "x": connection_conflict_return[0],
                "y": connection_conflict_return[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return _NO_MATCH
