"""Grand Masters mechanics, wisdom fragment dialogs, tutorials, and modal buttons."""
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

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from . import modals_and_mechanics_confirmations as _confirmations
from . import modals_and_mechanics_skills as _skills
from . import modals_and_mechanics_tutorial as _tutorial
from . import modals_and_mechanics_wisdom_fragment as _wisdom_fragment
from . import modals_and_mechanics_knowledge as _knowledge

# Resolve dependencies from this facade on every call, including during patched replays.
_hooks = _ModuleHooks(globals())


class ModalsAndMechanicsHandlerMixin:
    """Scenario mechanics, wisdom dialogs, skill back controls, and safe modals."""

    @staticmethod
    def _looks_like_grand_masters_fragment_animation(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        center = hsv[int(height * 0.14) : int(height * 0.32), int(width * 0.32) : int(width * 0.68)]
        background = hsv[int(height * 0.36) : int(height * 0.85), :]
        bottom_controls = hsv[int(height * 0.90) : int(height * 0.99), int(width * 0.20) : width]
        if center.size == 0 or background.size == 0 or bottom_controls.size == 0:
            return False
        center_bright = np.mean(center[:, :, 2] > 180)
        center_saturated = np.mean((center[:, :, 1] > 80) & (center[:, :, 2] > 100))
        center_red = np.mean(
            ((center[:, :, 0] <= 10) | (center[:, :, 0] >= 170))
            & (center[:, :, 1] > 60)
            & (center[:, :, 2] > 120)
        )
        center_white = np.mean((center[:, :, 1] < 65) & (center[:, :, 2] > 170))
        background_white = np.mean((background[:, :, 1] < 65) & (background[:, :, 2] > 170))
        bottom_dark = np.mean(bottom_controls[:, :, 2] < 90)
        if (
            center_bright > 0.45
            and center_saturated > 0.30
            and center_red > 0.18
            and center_white > 0.10
            and background_white < 0.04
            and bottom_dark > 0.35
        ):
            return True

        knowledge_table = hsv[int(height * 0.38) : int(height * 0.78), int(width * 0.05) : int(width * 0.95)]
        top_band = hsv[int(height * 0.16) : int(height * 0.29), : int(width * 0.80)]
        if knowledge_table.size == 0 or top_band.size == 0:
            return False
        knowledge_yellow = np.mean(
            (knowledge_table[:, :, 0] >= 15)
            & (knowledge_table[:, :, 0] <= 45)
            & (knowledge_table[:, :, 1] > 70)
            & (knowledge_table[:, :, 2] > 110)
        )
        knowledge_blue = np.mean(
            (knowledge_table[:, :, 0] >= 95)
            & (knowledge_table[:, :, 0] <= 130)
            & (knowledge_table[:, :, 1] > 60)
            & (knowledge_table[:, :, 2] > 80)
        )
        knowledge_white = np.mean((knowledge_table[:, :, 1] < 65) & (knowledge_table[:, :, 2] > 170))
        full_dark = np.mean(hsv[:, :, 2] < 120)
        top_green = np.mean(
            (top_band[:, :, 0] >= 38)
            & (top_band[:, :, 0] <= 92)
            & (top_band[:, :, 1] > 70)
            & (top_band[:, :, 2] > 80)
        )
        return bool(
            full_dark > 0.50
            and bottom_dark > 0.45
            and top_green > 0.25
            and knowledge_yellow > 0.18
            and knowledge_blue > 0.06
            and knowledge_white < 0.08
        )

    @staticmethod
    def _looks_like_grand_masters_wisdom_learn_animation(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        middle = hsv[int(height * 0.52) : int(height * 0.76), int(width * 0.10) : int(width * 0.90)]
        text_band = hsv[int(height * 0.62) : int(height * 0.82), int(width * 0.05) : int(width * 0.95)]
        bottom = hsv[int(height * 0.88) : height, :]
        center = hsv[int(height * 0.16) : int(height * 0.65), int(width * 0.18) : int(width * 0.82)]
        if middle.size == 0 or text_band.size == 0 or bottom.size == 0 or center.size == 0:
            return False
        middle_gold = np.mean(
            (middle[:, :, 0] >= 12)
            & (middle[:, :, 0] <= 40)
            & (middle[:, :, 1] > 70)
            & (middle[:, :, 2] > 130)
        )
        text_gold = np.mean(
            (text_band[:, :, 0] >= 12)
            & (text_band[:, :, 0] <= 40)
            & (text_band[:, :, 1] > 65)
            & (text_band[:, :, 2] > 120)
        )
        text_white = np.mean((text_band[:, :, 1] < 65) & (text_band[:, :, 2] > 185))
        bottom_controls = np.mean((bottom[:, :, 1] < 85) & (bottom[:, :, 2] > 120))
        character_foreground = np.mean(
            ((center[:, :, 0] < 25) | (center[:, :, 0] > 150))
            & (center[:, :, 1] > 35)
            & (center[:, :, 2] > 70)
        )
        return bool(
            middle_gold > 0.30
            and text_gold > 0.28
            and text_white > 0.12
            and character_foreground > 0.32
            and bottom_controls < 0.35
        )

    @staticmethod
    def _looks_like_unreadable_resource_modal(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        def ratio(y0: float, y1: float, x0: float, x1: float, mask: np.ndarray) -> float:
            region = hsv[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]
            return float(np.mean(mask(region))) if region.size else 0.0

        def green(region: np.ndarray) -> np.ndarray:
            return (
                (region[:, :, 0] >= 38)
                & (region[:, :, 0] <= 92)
                & (region[:, :, 1] > 70)
                & (region[:, :, 2] > 80)
            )

        def white(region: np.ndarray) -> np.ndarray:
            return (region[:, :, 1] < 65) & (region[:, :, 2] > 175)

        blur_variance = cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
        legacy_blurred_modal = bool(
            blur_variance < 12.0
            and ratio(0.23, 0.30, 0.02, 0.98, green) > 0.45
            and ratio(0.31, 0.77, 0.02, 0.98, white) > 0.60
            and ratio(0.68, 0.77, 0.08, 0.48, white) > 0.55
            and ratio(0.68, 0.77, 0.52, 0.92, green) > 0.45
        )
        # Portrait final-confirmation cards use a bright green header and a
        # white cancel/green confirm pair near the bottom.  This is deliberately
        # a stop-only visual signature; it does not authorize either button.
        final_confirmation_modal = bool(
            ratio(0.02, 0.11, 0.03, 0.97, green) > 0.45
            and ratio(0.11, 0.84, 0.03, 0.97, white) > 0.65
            and ratio(0.88, 0.98, 0.05, 0.49, white) > 0.80
            and ratio(0.88, 0.98, 0.51, 0.95, green) > 0.35
        )
        return legacy_blurred_modal or final_confirmation_modal

    @staticmethod
    def _looks_like_gur_race_confirmation_text(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        return _confirmations._looks_like_gur_race_confirmation_text(_hooks, screen_text)

    @staticmethod
    def _looks_like_wbc_race_confirmation(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        return _confirmations._looks_like_wbc_race_confirmation(_hooks, screen_text, img)

    def _skill_evolution_action(
        self,
        img: np.ndarray,
        screen_text: dict[str, Any] | None,
    ) -> tuple[str, tuple[int, int]] | None:
        """Drive the post-career skill-evolution selection page.

        The selection page (技能进化选择) offers 不进化 / 进化 for each
        evolvable skill, then a confirm dialog (技能进化确认).  Points were
        recorded from the 2026-08-10 run; the evolve path is verified live,
        the no-evolve radio position is provisional.
        """
        return _skills._skill_evolution_action(self, img, screen_text)

    def _grand_masters_tutorial_continue_button(
        self,
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _tutorial._grand_masters_tutorial_continue_button(_hooks, self, perception, img)

    @staticmethod
    def _grand_masters_tutorial_topic_menu_evidence(
        img: np.ndarray,
    ) -> dict[str, Any]:
        return _tutorial._grand_masters_tutorial_topic_menu_evidence(_hooks, img)

    @staticmethod
    def _grand_masters_tutorial_offer_evidence(
        img: np.ndarray,
    ) -> dict[str, Any]:
        return _tutorial._grand_masters_tutorial_offer_evidence(_hooks, img)

    @staticmethod
    def _grand_masters_tutorial_offer_text_confirmed(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        return _tutorial._grand_masters_tutorial_offer_text_confirmed(screen_text)

    @staticmethod
    def _grand_masters_tutorial_topic_text_confirmed(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        return _tutorial._grand_masters_tutorial_topic_text_confirmed(screen_text)

    @staticmethod
    def _grand_masters_tutorial_finish_button(
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _tutorial._grand_masters_tutorial_finish_button(_hooks, img)

    @staticmethod
    def _classify_wisdom_fragment_dialog(
        img: np.ndarray,
    ) -> WisdomFragmentDialogResult:
        """Recognize the exact Grand Masters no-fragment confirmation."""
        return _wisdom_fragment._classify_wisdom_fragment_dialog(_hooks, img)

    @staticmethod
    def _normalize_wisdom_fragment_frame(img: np.ndarray) -> np.ndarray | None:
        return _wisdom_fragment._normalize_wisdom_fragment_frame(_hooks, img)

    @staticmethod
    def _load_wisdom_fragment_dialog_template() -> _WisdomFragmentTemplateLoad:
        return _wisdom_fragment._load_wisdom_fragment_dialog_template(_hooks)

    @staticmethod
    def _looks_like_wisdom_fragment_candidate(img: np.ndarray) -> bool:
        """Coarsely identify this modal family without consulting production assets."""
        return _wisdom_fragment._looks_like_wisdom_fragment_candidate(_hooks, img)

    @staticmethod
    def _wisdom_fragment_anchor_matches(
        candidate: np.ndarray,
        template: np.ndarray,
        roi: tuple[int, int, int, int],
        *,
        gray_threshold: float,
        edge_threshold: float,
        color_distance_threshold: float,
    ) -> bool:
        return _wisdom_fragment._wisdom_fragment_anchor_matches(
            _hooks,
            candidate,
            template,
            roi,
            gray_threshold=gray_threshold,
            edge_threshold=edge_threshold,
            color_distance_threshold=color_distance_threshold,
        )

    @staticmethod
    def _looks_like_forbidden_spend_modal(img: np.ndarray) -> bool:
        """Fail closed on spend icons or values inside this dialog's otherwise blank body."""
        return _wisdom_fragment._looks_like_forbidden_spend_modal(_hooks, img)

    @staticmethod
    def _learn_wisdom_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _knowledge._learn_wisdom_button(_hooks, perception, img)

    @staticmethod
    def _knowledge_table_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _knowledge._knowledge_table_close_button(_hooks, img)

    @staticmethod
    def _available_knowledge_table_close_button(
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _knowledge._available_knowledge_table_close_button(_hooks, img)

    @staticmethod
    def _grand_masters_effects_close_button(
        img: np.ndarray,
        screen_text: dict[str, Any] | None,
    ) -> tuple[int, int] | None:
        return _knowledge._grand_masters_effects_close_button(_hooks, img, screen_text)

    @staticmethod
    def _race_reservation_list_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _confirmations._race_reservation_list_close_button(_hooks, img)

    @staticmethod
    def _wisdom_learning_prompt_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _knowledge._wisdom_learning_prompt_confirm_button(_hooks, evidence, perception, img)

    @staticmethod
    def _rest_outing_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _confirmations._rest_outing_confirm_button(_hooks, evidence, perception, img)

    @staticmethod
    def _rest_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _confirmations._rest_confirm_button(_hooks, evidence, perception, img)

    @staticmethod
    def _goddess_wisdom_acquisition_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        """Recognize the current goddess-wisdom acquisition confirmation.

        This runs before the generic unreadable-resource stop, but it is still
        fail-closed: a title/card OCR anchor and the existing strict green
        foreground-button geometry must both be present.
        """
        return _knowledge._goddess_wisdom_acquisition_confirm_button(_hooks, evidence, perception, img)

    @staticmethod
    def _goddess_wisdom_foreground_learn_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        """Select the lower learn button on the two-button wisdom modal.

        Some live layouts place the modal's green title band outside the
        legacy single-button ROI.  We only use this fallback after the
        goddess-specific OCR anchors and ``modal_confirm`` classification
        have passed, and require a matched upper/lower pair of detected
        foreground buttons rather than guessing a coordinate.
        """
        return _knowledge._goddess_wisdom_foreground_learn_button(perception, img)

    @staticmethod
    def _additional_data_download_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _confirmations._additional_data_download_confirm_button(_hooks, evidence, perception, img)

    @staticmethod
    def _safe_green_confirm_button(
        perception: dict[str, Any],
        img: np.ndarray,
        *,
        allow_obscured_background: bool = False,
    ) -> tuple[int, int] | None:
        return _confirmations._safe_green_confirm_button(
            _hooks,
            perception,
            img,
            allow_obscured_background=allow_obscured_background,
        )

    @staticmethod
    def _fullscreen_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _confirmations._fullscreen_continue_button(_hooks, perception, img)

    @staticmethod
    def _race_recommendation_top_confirm_button(
        evidence: dict[str, Any],
        perception: dict[str, Any],
        img: np.ndarray,
        *, current_setting_only: bool = False,
    ) -> tuple[int, int] | None:
        return _confirmations._race_recommendation_top_confirm_button(
            _hooks,
            evidence,
            perception,
            img,
            current_setting_only=current_setting_only,
        )

    @staticmethod
    def _skill_acquisition_back_button(img: np.ndarray) -> tuple[int, int] | None:
        return _skills._skill_acquisition_back_button(_hooks, img)

    @staticmethod
    def _skill_acquisition_back_control(img: np.ndarray) -> tuple[int, int] | None:
        return _skills._skill_acquisition_back_control(_hooks, img)

    @staticmethod
    def _grand_masters_crystal_reward_decision(
        evidence: dict[str, Any],
        img: np.ndarray,
    ) -> dict[str, Any]:
        decision = SafeAdvancePlanner._advance_bottom_dialogue(evidence, img)
        decision["reason"] = "grand_masters_crystal_reward"
        decision["route_state"] = "scenario_reward_continue"
        return decision

    @staticmethod
    def _looks_like_healthy_game_advisory(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> bool:
        if not isinstance(screen_text, dict):
            return False
        normalized_text = str(screen_text.get("normalized_text", ""))
        if "游戏忠告" not in normalized_text:
            return False
        height, width = img.shape[:2]
        if width >= height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        center = hsv[
            int(height * 0.15) : int(height * 0.90),
            int(width * 0.05) : int(width * 0.95),
        ]
        if center.size == 0:
            return False
        blue = np.mean(
            (center[:, :, 0] >= 90)
            & (center[:, :, 0] <= 135)
            & (center[:, :, 1] > 60)
            & (center[:, :, 2] > 80)
        )
        return bool(blue > 0.55)
