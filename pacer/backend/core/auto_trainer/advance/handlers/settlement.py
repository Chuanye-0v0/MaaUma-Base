"""Career goals, clock-cancel recovery, race summaries, and terminal settlement."""
from __future__ import annotations
from core.auto_trainer.runtime_control import reobserving_step, controlled_sleep

import hashlib
import inspect
import json
import math
import re
import copy
import tempfile
import time
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping

import cv2
import numpy as np

from core.frame_io import read_image_with_retry
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.action_table import ActionTable
from core.auto_trainer.career_start_perception import CareerStartPerceptor
from core.auto_trainer.global_home_layout import is_global_home, global_home_portal_point
from core.auto_trainer.career_goal_perception import (
    CareerGoalPerceptionError,
    career_goal_observation_to_dict,
    is_goal_achievement_title,
    match_main_menu_count_goal,
    match_main_menu_named_goal,
)
from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
    build_count_goal_completion_receipt,
    build_named_goal_completion_receipt,
)
from core.auto_trainer.main_menu_state_provider import TARGET_IDS, _CALENDAR_REGION_READER
from core.auto_trainer.larc_pages import (
    LARC_SYSTEM_GOAL_IDS,
    annotate_larc_page,
    plan_larc_explanation,
    plan_larc_ss_entry,
    plan_larc_ss_preview,
)
from core.auto_trainer.larc_race_day_context import read_larc_race_day_context
from core.auto_trainer.larc_adaptation import (
    LarcAdaptationSession,
    plan_larc_adaptation,
    plan_larc_adaptation_entry,
    plan_larc_adaptation_return,
)
from core.auto_trainer.career_start_route import _post_binding_valid
from core.auto_trainer.event_options import (
    event_option_rows_ready,
    single_story_event_option_point,
    is_carrot_event_narrative,
)
from core.auto_trainer.career_result_layouts import (
    diagonal_goal_band,
    exchange_history_continue_point,
)
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence
from core.auto_trainer.frame_safety import FormalActionSafetyGate
from core.auto_trainer.screen_graph import ScreenGraph, classify_landscape_race_screen
from core.auto_trainer.skip_session import RunSkipSession, SkipSessionError, SkipSessionState
from core.auto_trainer.route_transition_session import (
    POST_ACTION_ROUTE_SUCCESSORS,
    RouteTransitionError,
    RouteTransitionSession,
    RouteTransitionStatus,
)
from core.auto_trainer.route_handoff import handoff, is_route_handoff
from core.auto_trainer.safe_advance_transition import (
    SafeAdvanceRoutePolicy,
    action_allowed_from_state,
    expected_next_states_for_decision,
    is_global_route_interrupt,
    observed_route_state,
)
from core.auto_trainer.skill_handoff import (
    SkillAcquisitionHandoffSafetyError,
    SkillHandoffResumeAuthorization,
    SkillHandoffSession,
    validate_resume_authorization,
    validate_resume_session,
)
from core.coordinates import CoordinateConfig, CoordinateScaler
from core.grand_masters_overlay import detect_grand_masters_crystal_reward_overlay
from core.main_menu_state import HIGH_CONFIDENCE
from core.training_menu_precheck import TrainingMenuPrecheckResult
from .._compat import (
    FrameSafetyAnalyzer,
    Perception,
    RaceRoutePlanner,
    SafeAdvanceExecutor,
    SafeAdvancePlanner,
    SpeedTogglePlanner,
    TesseractTsvTokenReader,
    TrainingMenuPrechecker,
    analyze_main_menu_state,
    analyze_screen_text,
    detect_event_option_layout,
    fuse_perception_with_text,
    inspect_skill_acquisition_page,
    is_larc_race_day,
    perceive_goal_page,
    rating_continue_point,
    sa_attr,
)
from ..constants import (
    ADVANCE_CONFIRM_TOKEN,
    DIALOGUE_NEXT_POINT,
    LONG_SETTLE_REASONS,
    POST_WAIT_FREEZE_DIFF_HISTORY_LIMIT,
    POST_WAIT_FREEZE_MAX_FRAME_DIFF,
    POST_WAIT_FREEZE_POLL_SECONDS,
    POST_WAIT_FREEZE_STABLE_FRAMES,
    POST_WAIT_FREEZE_TIMEOUT_SECONDS,
    POST_WAIT_TRAINING_HUD_REFERENCE_SIZE,
    POST_WAIT_TRAINING_HUD_STABILITY_ROIS,
    RECRUIT_HOME_NAV_REFERENCE_PATH,
    RECRUIT_HOME_NAV_REFERENCE_SHA256,
    SPECIAL_PAGE_WAIT_DEFAULT_LIMIT,
    SPECIAL_PAGE_WAIT_MAX_LIMIT,
    SPECIAL_PAGE_WAIT_REASONS,
    START_TRAINING_SETTLE_SECONDS,
    SUPPORTED_ADVANCE_SCREEN_SIZES,
    WISDOM_FRAGMENT_DIALOG_ANCHORS,
    WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH,
    WISDOM_FRAGMENT_DIALOG_ROI,
    WISDOM_FRAGMENT_DIALOG_SOURCE_PATH,
    WISDOM_FRAGMENT_DIALOG_SOURCE_SHA256,
    WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH,
    WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256,
    SpecialPageWaitBudget,
    WisdomFragmentDialogResult,
    WisdomFragmentDialogState,
    _GLOBAL_HOME_PASSIVE_RESOURCE_TERMS,
    _OPTIONAL_NAVIGATION_PAIRS,
    _UNBOUND_GOAL_SUMMARY_ACTION_IDS,
    _UNBOUND_GOAL_SUMMARY_ACTION_PAIRS,
    _WisdomFragmentTemplateLoad,
    _career_end_skill_points_from_visible_text,
    _unused_skill_points_from_visible_text,
    post_wait_navigation_reobserve,
)

from . import settlement_goals as _settlement_goals
from . import settlement_race_results as _settlement_race_results
from . import settlement_training_results as _settlement_training_results
from . import settlement_rewards as _settlement_rewards


# Extracted implementations consult these bindings on every call so facade patches stay live.
_hooks = _ModuleHooks(globals())


class SettlementHandlerMixin:
    """Goal progress/failure, clock cancel, and career-end settlement handlers."""

    @staticmethod
    def _career_end_skill_acquisition_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_goals._career_end_skill_acquisition_button(_hooks, screen_text, img)

    @staticmethod
    def _career_end_finish_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_goals._career_end_finish_button(_hooks, screen_text, img)

    @staticmethod
    def _inheritance_factor_confirm_button(img: np.ndarray, *, named_scene=False) -> tuple[int, int] | None:
        return _settlement_goals._inheritance_factor_confirm_button(_hooks, img, named_scene=named_scene)

    @staticmethod
    def _looks_like_goal_achievement_animation(
        perception: dict[str, Any],
        img: np.ndarray,
        *, goal_layout_only: bool = False,
    ) -> bool:
        return _settlement_goals._looks_like_goal_achievement_animation(
            _hooks, perception, img, goal_layout_only=goal_layout_only,
        )

    @staticmethod
    def _goal_achieved_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
        *, goal_layout_only: bool = False,
    ) -> tuple[int, int] | None:
        return _settlement_goals._goal_achieved_continue_button(
            _hooks, perception, img, goal_layout_only=goal_layout_only,
        )

    @staticmethod
    def _goal_remaining_result_skip_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_goals._goal_remaining_result_skip_button(_hooks, perception, img)

    @staticmethod
    def _goal_progress_list_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
        *, scenario: str | None = None,
    ) -> tuple[int, int] | None:
        return _settlement_goals._goal_progress_list_continue_button(
            _hooks, perception, img, scenario=scenario,
        )

    @staticmethod
    def _looks_like_team_formation_page(img: np.ndarray) -> bool:
        return _settlement_rewards._looks_like_team_formation_page(_hooks, img)

    @staticmethod
    def _final_loss_result_next_button(
        img: np.ndarray, perception: dict[str, Any], screen_text: dict[str, Any] | None,
        route_policy: SafeAdvanceRoutePolicy | None,
    ) -> tuple[int, int] | None:
        return _settlement_race_results._final_loss_result_next_button(
            _hooks, img, perception, screen_text, route_policy,
        )

    @staticmethod
    def _clock_retry_cancel_decision(
        img: np.ndarray, screen_text: dict[str, Any] | None, evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        return _settlement_race_results._clock_retry_cancel_decision(_hooks, img, screen_text, evidence)

    @staticmethod
    def _final_loss_recovery_decision(
        img: np.ndarray,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Recognize the post-loss chain before generic green-button handling."""
        return _settlement_race_results._final_loss_recovery_decision(_hooks, img, evidence)

    @staticmethod
    def _race_result_summary_continue_button(
        img: np.ndarray,
        screen_text: dict[str, Any] | None,
    ) -> tuple[int, int] | None:
        """Race-result summary pages (prize/fan breakdown) are repeatedly
        misclassified as dialogue boxes.  Detect the summary layout and return
        the real bottom-right continue button."""
        return _settlement_race_results._race_result_summary_continue_button(_hooks, img, screen_text)

    @staticmethod
    def _trophy_reward_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _settlement_race_results._trophy_reward_close_button(_hooks, img)

    @staticmethod
    def _honor_title_confirm_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_race_results._honor_title_confirm_button(_hooks, perception, img)

    @staticmethod
    def _record_modal_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _settlement_race_results._record_modal_close_button(_hooks, img)

    @staticmethod
    def _goal_achieved_animation_overlay_point(img: np.ndarray) -> tuple[int, int] | None:
        return _settlement_goals._goal_achieved_animation_overlay_point(_hooks, img)

    @staticmethod
    def _finish_training_cancel_for_unused_points(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
        *,
        unused_points: int | None = None,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._finish_training_cancel_for_unused_points(
            _hooks, screen_text, img, unused_points=unused_points,
        )

    def _plan_finish_training_confirmation(
        self,
        finish_button: tuple[int, int],
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
        evidence: dict[str, Any],
        *,
        allow_finish_training_with_unused_skill_points: bool,
        visual_fallback: bool = False,
    ) -> dict[str, Any]:
        return _settlement_training_results._plan_finish_training_confirmation(
            _hooks, self, finish_button, screen_text, img, evidence,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
            visual_fallback=visual_fallback,
        )

    @staticmethod
    def _finish_training_confirm_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._finish_training_confirm_button(_hooks, perception, img)

    @staticmethod
    def _finish_training_unused_points_confirm_button(
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._finish_training_unused_points_confirm_button(
            _hooks, perception, screen_text, img,
        )

    @staticmethod
    def _goal_remaining_text_continue_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_goals._goal_remaining_text_continue_button(_hooks, evidence, perception, img)

    @classmethod
    def _looks_like_pending_training_result_log(
        cls,
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
        *,
        route_policy: SafeAdvanceRoutePolicy | None,
    ) -> bool:
        return _settlement_training_results._looks_like_pending_training_result_log(
            _hooks, cls, evidence, perception, img, route_policy=route_policy,
        )

    @staticmethod
    def _training_result_summary_continue_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._training_result_summary_continue_button(
            _hooks, evidence, perception, img,
        )

    @staticmethod
    def _swbc_skill_shortage_result_continue_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._swbc_skill_shortage_result_continue_button(
            _hooks, evidence, perception, img,
        )

    @staticmethod
    def _swbc_ranked_reward_continue_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._swbc_ranked_reward_continue_button(
            _hooks, evidence, perception, img,
        )

    @staticmethod
    def _swbc_growth_summary_continue_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_training_results._swbc_growth_summary_continue_button(
            _hooks, evidence, perception, img,
        )

    @staticmethod
    def _looks_like_final_training_rating(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
        *, rating_layout_only: bool = False,
    ) -> bool:
        return _settlement_training_results._looks_like_final_training_rating(
            _hooks, screen_text, img, rating_layout_only=rating_layout_only,
        )

    @staticmethod
    def _inheritance_factor_result_confirm_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_rewards._inheritance_factor_result_confirm_button(_hooks, screen_text, img)

    @staticmethod
    def _inheritance_factor_second_confirmation_text_verified(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        return _settlement_rewards._inheritance_factor_second_confirmation_text_verified(_hooks, screen_text)

    @staticmethod
    def _looks_like_event_point_reward(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        return _settlement_rewards._looks_like_event_point_reward(_hooks, screen_text)

    def _post_career_participation_prompt_action(
        self,
        img: np.ndarray,
        screen_text: dict[str, Any] | None,
    ) -> tuple[int, int] | None:
        """Close the post-career ``要报名参加比赛吗?`` prompt.

        The prompt offers team-arena / event / daily / exhibition entries.
        Decline by tapping the bottom close control; point recorded from the
        2026-08-10 run (generic fullscreen continue).
        """
        return _settlement_rewards._post_career_participation_prompt_action(_hooks, self, img, screen_text)

    @staticmethod
    def _team_formation_page_close_button(
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        """Return the top-left back control of the full team-formation page.

        The JJC team page appears after a career completes; the user only
        wants it closed.  The top-left arrow is the standard back control.
        """
        return _settlement_rewards._team_formation_page_close_button(_hooks, img)

    def _team_formation_completion_prompt_close_button(
        self,
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_rewards._team_formation_completion_prompt_close_button(
            _hooks, self, screen_text, img,
        )

    @staticmethod
    def _activity_story_unlock_close_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_rewards._activity_story_unlock_close_button(_hooks, screen_text, img)

    @staticmethod
    def _looks_like_event_reward_overlay(img: np.ndarray) -> bool:
        return _settlement_rewards._looks_like_event_reward_overlay(_hooks, img)

    @staticmethod
    def _looks_like_final_career_summary(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        return _settlement_rewards._looks_like_final_career_summary(_hooks, screen_text, img)

    @classmethod
    def _goal_failure_summary_continue_button(
        cls,
        screen_text: dict[str, Any] | None,
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_rewards._goal_failure_summary_continue_button(
            _hooks, cls, screen_text, perception, img,
        )

    @staticmethod
    def _final_settlement_bottom_green_button(
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _settlement_rewards._final_settlement_bottom_green_button(_hooks, img)

    @staticmethod
    def _looks_like_final_career_reward(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        return _settlement_rewards._looks_like_final_career_reward(_hooks, screen_text, img)

    @staticmethod
    def _looks_like_factor_research_slot_upgrade(img: np.ndarray) -> bool:
        return _settlement_rewards._looks_like_factor_research_slot_upgrade(_hooks, img)

    @staticmethod
    def _looks_like_final_support_reward(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        return _settlement_rewards._looks_like_final_support_reward(_hooks, screen_text, img)
