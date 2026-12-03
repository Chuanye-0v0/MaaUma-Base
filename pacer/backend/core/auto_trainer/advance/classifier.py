"""Visual and layout classifiers for SafeAdvance pages and HUD controls."""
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
from ._compat import (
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
from .constants import (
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

from . import classifier_training_home as _classifier_training_home
from . import classifier_race as _classifier_race
from . import classifier_dialogue as _classifier_dialogue
from . import classifier_animation as _classifier_animation
from . import classifier_controls as _classifier_controls


# Extracted implementations consult these bindings on every call so facade patches stay live.
_hooks = _ModuleHooks(globals())


class SafeAdvanceClassifierMixin:
    """Stateless visual/HUD page classifiers for SafeAdvancePlanner."""

    @staticmethod
    def _looks_like_main_training_menu(img: np.ndarray) -> bool:
        return _classifier_training_home._looks_like_main_training_menu(_hooks, img)

    @staticmethod
    def _looks_like_training_home_controls(img: np.ndarray) -> bool:
        return _classifier_training_home._looks_like_training_home_controls(_hooks, img)

    @staticmethod
    def _looks_like_training_animation_controls(img: np.ndarray) -> bool:
        return _classifier_training_home._looks_like_training_animation_controls(_hooks, img)

    @staticmethod
    def _looks_like_race_list(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_race_list(_hooks, img)

    @staticmethod
    def _looks_like_race_participant_list(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_race_participant_list(_hooks, img)

    @staticmethod
    def _looks_like_race_day_main_menu(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_race_day_main_menu(_hooks, img)

    @staticmethod
    def _looks_like_race_day_primary_action(img: np.ndarray) -> bool:
        """Confirm the large hot-coloured race action in the bottom centre.

        The atomic main-menu recognizer can accept a race-day frame because the
        three remaining actions still resemble ordinary career controls.  This
        local confirmation keeps a generic race-day colour heuristic from
        overriding a genuine training menu while giving the mandatory race
        button precedence over that atomic false positive.
        """
        return _classifier_race._looks_like_race_day_primary_action(_hooks, img)

    @staticmethod
    def _looks_like_wbc_race_hub(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_wbc_race_hub(_hooks, img)

    @classmethod
    def _looks_like_wbc_entry_splash(cls, img: np.ndarray) -> bool:
        return _classifier_race._looks_like_wbc_entry_splash(_hooks, cls, img)

    @staticmethod
    def _looks_like_grand_masters_final_race_day_main_menu(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_grand_masters_final_race_day_main_menu(_hooks, img)

    @staticmethod
    def _looks_like_race_detail_action_page(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        return _classifier_race._looks_like_race_detail_action_page(_hooks, perception, img)

    @staticmethod
    def _looks_like_strong_portrait_race_detail(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_strong_portrait_race_detail(_hooks, img)

    @staticmethod
    def _looks_like_gur_race_entry(img: np.ndarray) -> bool:
        return _classifier_race._looks_like_gur_race_entry(_hooks, img)

    @staticmethod
    def _looks_like_training_result_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_training_result_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_training_hud_dialogue_box(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_training_hud_dialogue_box(_hooks, img)

    @staticmethod
    def _looks_like_training_story_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_training_story_dialogue(_hooks, img)

    @classmethod
    def _looks_like_dimmed_training_narration(cls, img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_dimmed_training_narration(_hooks, cls, img)

    @classmethod
    def _race_day_story_dialogue_action(
        cls,
        evidence: dict[str, Any],
        img: np.ndarray,
    ) -> dict[str, Any] | None:
        return _classifier_dialogue._race_day_story_dialogue_action(_hooks, cls, evidence, img)

    @classmethod
    def _looks_like_race_day_story_dialogue(cls, img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_race_day_story_dialogue(_hooks, cls, img)

    @staticmethod
    def _looks_like_race_day_badge(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_race_day_badge(_hooks, img)

    @staticmethod
    def _looks_like_blocking_bottom_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_blocking_bottom_dialogue(_hooks, img)

    @staticmethod
    def _global_home_greeting_dialogue_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _classifier_dialogue._global_home_greeting_dialogue_button(_hooks, screen_text, img)

    @staticmethod
    def _looks_like_main_menu_short_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_main_menu_short_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_hot_nameplate_bottom_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_hot_nameplate_bottom_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_green_nameplate_bottom_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_green_nameplate_bottom_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_colored_nameplate_bottom_dialogue(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_colored_nameplate_bottom_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_story_dialogue_with_record_controls(img: np.ndarray) -> bool:
        return _classifier_dialogue._looks_like_story_dialogue_with_record_controls(_hooks, img)

    @staticmethod
    def _looks_like_friend_training_effect_frame(img: np.ndarray) -> bool:
        return _classifier_animation._looks_like_friend_training_effect_frame(_hooks, img)

    @staticmethod
    def _looks_like_friendship_training_trigger_animation(
        img: np.ndarray, *, allow_white_flash: bool = False,
    ) -> bool:
        return _classifier_animation._looks_like_friendship_training_trigger_animation(
            _hooks, img, allow_white_flash=allow_white_flash,
        )

    @staticmethod
    def _looks_like_landscape_racecourse_establishing_loading(img: np.ndarray) -> bool:
        return _classifier_animation._looks_like_landscape_racecourse_establishing_loading(_hooks, img)

    @staticmethod
    def _looks_like_inheritance_performance_scene(img: np.ndarray) -> bool:
        return _classifier_animation._looks_like_inheritance_performance_scene(_hooks, img)

    @staticmethod
    def _looks_like_race_scene_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        return _classifier_animation._looks_like_race_scene_controls(_hooks, perception, img)

    @staticmethod
    def _looks_like_large_bottom_dialogue(img: np.ndarray) -> bool:
        return _classifier_animation._looks_like_large_bottom_dialogue(_hooks, img)

    @staticmethod
    def _looks_like_training_top_hud(img: np.ndarray) -> bool:
        return _classifier_animation._looks_like_training_top_hud(_hooks, img)

    @classmethod
    def _looks_like_training_action_animation(
        cls,
        img: np.ndarray,
        *,
        route_policy: SafeAdvanceRoutePolicy | None,
        training_check: TrainingMenuPrecheckResult,
        perception: dict[str, Any],
        scenario: str = "grand_masters",
    ) -> bool:
        return _classifier_animation._looks_like_training_action_animation(
            _hooks, cls, img, route_policy=route_policy, training_check=training_check,
            perception=perception, scenario=scenario,
        )

    @classmethod
    def _looks_like_route_bound_wisdom_acquisition_transition(
        cls,
        img: np.ndarray,
        *,
        route_policy: SafeAdvanceRoutePolicy | None,
        training_check: TrainingMenuPrecheckResult,
    ) -> bool:
        return _classifier_animation._looks_like_route_bound_wisdom_acquisition_transition(
            _hooks, cls, img, route_policy=route_policy, training_check=training_check,
        )

    @classmethod
    def _looks_like_route_bound_training_cut_in(
        cls,
        img: np.ndarray,
        *,
        route_policy: SafeAdvanceRoutePolicy | None,
        training_check: TrainingMenuPrecheckResult,
        perception: dict[str, Any],
    ) -> bool:
        return _classifier_animation._looks_like_route_bound_training_cut_in(
            _hooks, cls, img, route_policy=route_policy, training_check=training_check,
            perception=perception,
        )

    @staticmethod
    def _looks_like_bottom_skip_off_pill(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_bottom_skip_off_pill(_hooks, img)

    @staticmethod
    def _looks_like_dialogue_continue_arrow(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_dialogue_continue_arrow(_hooks, img)

    @classmethod
    def _looks_like_support_card_event_dialogue(
        cls,
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        return _classifier_controls._looks_like_support_card_event_dialogue(_hooks, cls, screen_text, img)

    @staticmethod
    def _looks_like_confirm_modal_panel(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_confirm_modal_panel(_hooks, img)

    @staticmethod
    def _looks_like_training_success_result(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_training_success_result(_hooks, img)

    @staticmethod
    def _bottom_center_primary_green_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _classifier_controls._bottom_center_primary_green_button(_hooks, perception, img)

    @staticmethod
    def _looks_like_active_bottom_skip_button(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_active_bottom_skip_button(_hooks, img)

    @staticmethod
    def _looks_like_bottom_skip_toggle_off_control(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_bottom_skip_toggle_off_control(_hooks, img)

    @staticmethod
    def _looks_like_live_bottom_skip_toggle_off_control(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_live_bottom_skip_toggle_off_control(_hooks, img)

    @staticmethod
    def _looks_like_race_story_skip_toggle_off_control(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_race_story_skip_toggle_off_control(_hooks, img)

    @staticmethod
    def _looks_like_ready_wisdom_fragment_panel(img: np.ndarray) -> bool:
        return _classifier_controls._looks_like_ready_wisdom_fragment_panel(_hooks, img)
