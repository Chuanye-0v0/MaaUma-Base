"""SafeAdvancePlanner orchestrator composed from classifier, transition, and handler mixins."""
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

from core.frame_io import io_path, read_image_with_retry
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
from core.auto_trainer.transition_wait import (
    TransitionBudget,
    career_comic_loading_visible,
    connecting_overlay_visible,
    home_connecting_loading_visible,
    evaluate_gentle_transition_wait,
)
from ._compat import (
    FrameSafetyAnalyzer,
    Perception,
    RaceRoutePlanner,
    SafeAdvanceExecutor,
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
from .classifier import SafeAdvanceClassifierMixin
from .handlers import (
    DialogueAndEventsHandlerMixin,
    LarcCareerHandlerMixin,
    ModalsAndMechanicsHandlerMixin,
    SettlementHandlerMixin,
    SetupAndHomeHandlerMixin,
)
from .transition_policy import SafeAdvanceTransitionMixin
from . import plan_stage_career as _plan_stage_career
from . import plan_stage_modals as _plan_stage_modals
from . import plan_stage_settlement as _plan_stage_settlement
from . import plan_stage_home as _plan_stage_home
from . import plan_stage_screen_graph as _plan_stage_screen_graph
from . import plan_stage_dialogues as _plan_stage_dialogues


_hooks = _ModuleHooks(globals())


@dataclass
class _AdvancePlanState:
    training_check: TrainingMenuPrecheckResult | None = None
    atomic_main_menu_identified: bool = False
    atomic_ready_main_menu: bool = False
    main_menu_idle_hud_ready: bool = False
    crystal_reward: dict[str, Any] | None = None


class SafeAdvancePlanner(
    SafeAdvanceClassifierMixin,
    SafeAdvanceTransitionMixin,
    LarcCareerHandlerMixin,
    SetupAndHomeHandlerMixin,
    DialogueAndEventsHandlerMixin,
    ModalsAndMechanicsHandlerMixin,
    SettlementHandlerMixin,
):
    """Plan one conservative non-training-page advancement action."""

    def __init__(
        self,
        action_table: ActionTable | None = None,
        screen_graph: ScreenGraph | None = None,
        skill_evolution_choice: str = "evolve",
    ):
        self.action_table = action_table or ActionTable()
        self.screen_graph = screen_graph or ScreenGraph.load()
        if skill_evolution_choice not in {"evolve", "no_evolve"}:
            raise ValueError("skill_evolution_choice_invalid")
        self.skill_evolution_choice = skill_evolution_choice
        self._pending_skill_evolution_confirm = False
        self._default_gentle_budget = TransitionBudget()

    def plan(
        self,
        image_path: str | Path,
        *,
        visible_text: str | None = None,
        scenario: str | None = 'grand_masters',
        route_policy: SafeAdvanceRoutePolicy | None = None,
        allow_return_main_menu_from_training: bool = False,
        allow_larc_ss: bool = False,
        allow_larc_first_arc_skill_inspection: bool = False,
        allow_larc_final_arc_skill_inspection: bool = False,
        larc_ss_preview_only: bool = False,
        larc_ss_preview_decider: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        larc_supporter_goal: dict[str, Any] | None = None,
        larc_adaptation_session: LarcAdaptationSession | None = None,
        allow_enter_training_from_global_home: bool = False,
        allow_resume_after_skill_handoff: bool = False,
        allow_career_end_finish_after_skill_handoff: bool = False,
        allow_finish_training_with_unused_skill_points: bool = False,
        allow_recruit_return_home: bool = False,
        prefer_scenario_hold: bool = False,
        authenticated_scenario_select: bool = False,
        career_goal_observed_turn: int | None = None,
        career_goal_text_order_verified: bool = False,
        persisted_career_goal_observation_sha256: str | None = None,
        persisted_career_goal_ledger_revision: int | None = None,
        allow_gentle_transition_wait: bool = False,
        gentle_transition_budget: TransitionBudget | None = None,
    ) -> dict[str, Any]:
        path = Path(image_path)
        img = read_image_with_retry(path)
        if img is None:
            return self._stop("image_read", image_path=str(path))

        image_perception = Perception().analyze_image(img)
        image_screen = str(image_perception.get("screen", "unknown"))
        perception = image_perception
        screen_text = analyze_screen_text(visible_text) if visible_text is not None else None
        if screen_text is not None:
            perception = fuse_perception_with_text(perception, screen_text)
        landscape_kind = classify_landscape_race_screen(img)
        if landscape_kind is not None:
            perception["landscape_race_kind"] = landscape_kind
        screen = str(perception.get("screen", "unknown"))
        evidence: dict[str, Any] = {"image": str(path), "perception": perception}
        training_check: TrainingMenuPrecheckResult | None = None
        if screen_text is not None:
            evidence["screen_text"] = screen_text
        state = _AdvancePlanState(training_check=training_check)
        decision = self._plan_core(
            state=state,
            path=path,
            img=img,
            image_perception=image_perception,
            image_screen=image_screen,
            perception=perception,
            screen_text=screen_text,
            screen=screen,
            evidence=evidence,
            visible_text=visible_text,
            scenario=scenario,
            route_policy=route_policy,
            allow_return_main_menu_from_training=allow_return_main_menu_from_training,
            allow_larc_ss=allow_larc_ss,
            allow_larc_first_arc_skill_inspection=allow_larc_first_arc_skill_inspection,
            allow_larc_final_arc_skill_inspection=allow_larc_final_arc_skill_inspection,
            larc_ss_preview_only=larc_ss_preview_only,
            larc_ss_preview_decider=larc_ss_preview_decider,
            larc_supporter_goal=larc_supporter_goal,
            larc_adaptation_session=larc_adaptation_session,
            allow_enter_training_from_global_home=allow_enter_training_from_global_home,
            allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
            allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
            allow_recruit_return_home=allow_recruit_return_home,
            prefer_scenario_hold=prefer_scenario_hold,
            authenticated_scenario_select=authenticated_scenario_select,
            career_goal_observed_turn=career_goal_observed_turn,
            career_goal_text_order_verified=career_goal_text_order_verified,
            persisted_career_goal_observation_sha256=persisted_career_goal_observation_sha256,
            persisted_career_goal_ledger_revision=persisted_career_goal_ledger_revision,
        )
        if allow_gentle_transition_wait or gentle_transition_budget is not None:
            effective_budget = (
                gentle_transition_budget
                if gentle_transition_budget is not None
                else self._default_gentle_budget
            )
            decision = evaluate_gentle_transition_wait(
                decision,
                img,
                budget=effective_budget,
                visible_text=visible_text,
                owner='safe_advance',
            )
            if scenario == 'larc':
                decision = annotate_larc_page(decision, route_policy)
        if (
            gentle_transition_budget is None
            and (
                decision.get("action") in {"tap", "swipe", "handoff"}
                or decision.get("handoff") is True
                or (
                    decision.get("action") == "stop"
                    and decision.get("reason")
                    in {
                        "ready_main_menu",
                        "ready_training_menu",
                        "ready_larc_ss_preview",
                        "race_day_main_menu",
                        "global_home",
                        "race_inspection_complete",
                    }
                )
            )
        ):
            self._default_gentle_budget.reset()
        return decision

    def _plan_core(
        self,
        *,
        state: _AdvancePlanState,
        path: Path,
        img: np.ndarray,
        image_perception: dict[str, Any],
        image_screen: str,
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        screen: str,
        evidence: dict[str, Any],
        visible_text: str | None,
        scenario: str | None,
        route_policy: SafeAdvanceRoutePolicy | None,
        allow_return_main_menu_from_training: bool,
        allow_larc_ss: bool,
        allow_larc_first_arc_skill_inspection: bool,
        allow_larc_final_arc_skill_inspection: bool,
        larc_ss_preview_only: bool,
        larc_ss_preview_decider: Callable[[dict[str, Any]], dict[str, Any]] | None,
        larc_supporter_goal: dict[str, Any] | None,
        larc_adaptation_session: LarcAdaptationSession | None,
        allow_enter_training_from_global_home: bool,
        allow_resume_after_skill_handoff: bool,
        allow_career_end_finish_after_skill_handoff: bool,
        allow_finish_training_with_unused_skill_points: bool,
        allow_recruit_return_home: bool,
        prefer_scenario_hold: bool,
        authenticated_scenario_select: bool,
        career_goal_observed_turn: int | None,
        career_goal_text_order_verified: bool,
        persisted_career_goal_observation_sha256: str | None,
        persisted_career_goal_ledger_revision: int | None,
    ) -> dict[str, Any]:
        for step in (
            lambda: self._plan_stage_larc_and_common_career(
                path=path,
                img=img,
                image_perception=image_perception,
                perception=perception,
                screen_text=screen_text,
                evidence=evidence,
                scenario=scenario,
                route_policy=route_policy,
                allow_return_main_menu_from_training=allow_return_main_menu_from_training,
                allow_larc_ss=allow_larc_ss,
                allow_larc_first_arc_skill_inspection=allow_larc_first_arc_skill_inspection,
                allow_larc_final_arc_skill_inspection=allow_larc_final_arc_skill_inspection,
                larc_ss_preview_only=larc_ss_preview_only,
                larc_ss_preview_decider=larc_ss_preview_decider,
                larc_supporter_goal=larc_supporter_goal,
                larc_adaptation_session=larc_adaptation_session,
                allow_enter_training_from_global_home=allow_enter_training_from_global_home,
                allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
                allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
            ),
            lambda: self._plan_stage_early_modals_and_safety_text(
                path=path,
                img=img,
                image_perception=image_perception,
                perception=perception,
                screen_text=screen_text,
                evidence=evidence,
                visible_text=visible_text,
                scenario=scenario,
                route_policy=route_policy,
                allow_enter_training_from_global_home=allow_enter_training_from_global_home,
                allow_recruit_return_home=allow_recruit_return_home,
                allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
                allow_return_main_menu_from_training=allow_return_main_menu_from_training,
                authenticated_scenario_select=authenticated_scenario_select,
                career_goal_observed_turn=career_goal_observed_turn,
                career_goal_text_order_verified=career_goal_text_order_verified,
                persisted_career_goal_observation_sha256=persisted_career_goal_observation_sha256,
                persisted_career_goal_ledger_revision=persisted_career_goal_ledger_revision,
            ),
            lambda: self._plan_stage_settlement_and_wisdom_checks(
                state=state,
                path=path,
                img=img,
                image_perception=image_perception,
                image_screen=image_screen,
                perception=perception,
                screen_text=screen_text,
                evidence=evidence,
                route_policy=route_policy,
                allow_enter_training_from_global_home=allow_enter_training_from_global_home,
                allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
            ),
            lambda: self._plan_stage_atomic_home_and_gm_mechanics(
                state=state,
                path=path,
                img=img,
                perception=perception,
                screen_text=screen_text,
                evidence=evidence,
                route_policy=route_policy,
                prefer_scenario_hold=prefer_scenario_hold,
                scenario=scenario,
            ),
            lambda: self._plan_stage_screen_graph_setup_and_race_stops(
                state=state,
                path=path,
                img=img,
                perception=perception,
                screen_text=screen_text,
                screen=screen,
                evidence=evidence,
                route_policy=route_policy,
                allow_return_main_menu_from_training=allow_return_main_menu_from_training,
                allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
            ),
        ):
            res = step()
            if res is not None:
                return res
        return self._plan_stage_dialogues_transitions_and_fallbacks(
            state=state,
            img=img,
            image_screen=image_screen,
            perception=perception,
            screen_text=screen_text,
            screen=screen,
            evidence=evidence,
            route_policy=route_policy,
            allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
        )

    def _plan_stage_larc_and_common_career(
        self,
        *,
        path: Path,
        img: np.ndarray,
        image_perception: dict[str, Any],
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        evidence: dict[str, Any],
        scenario: str | None,
        route_policy: SafeAdvanceRoutePolicy | None,
        allow_return_main_menu_from_training: bool,
        allow_larc_ss: bool,
        allow_larc_first_arc_skill_inspection: bool,
        allow_larc_final_arc_skill_inspection: bool,
        larc_ss_preview_only: bool,
        larc_ss_preview_decider: Callable[[dict[str, Any]], dict[str, Any]] | None,
        larc_supporter_goal: dict[str, Any] | None,
        larc_adaptation_session: LarcAdaptationSession | None,
        allow_enter_training_from_global_home: bool,
        allow_career_end_finish_after_skill_handoff: bool,
        allow_finish_training_with_unused_skill_points: bool,
    ) -> dict[str, Any] | None:
        return _plan_stage_career._plan_stage_larc_and_common_career(
            _hooks, self,
            path=path,
            img=img,
            image_perception=image_perception,
            perception=perception,
            screen_text=screen_text,
            evidence=evidence,
            scenario=scenario,
            route_policy=route_policy,
            allow_return_main_menu_from_training=allow_return_main_menu_from_training,
            allow_larc_ss=allow_larc_ss,
            allow_larc_first_arc_skill_inspection=allow_larc_first_arc_skill_inspection,
            allow_larc_final_arc_skill_inspection=allow_larc_final_arc_skill_inspection,
            larc_ss_preview_only=larc_ss_preview_only,
            larc_ss_preview_decider=larc_ss_preview_decider,
            larc_supporter_goal=larc_supporter_goal,
            larc_adaptation_session=larc_adaptation_session,
            allow_enter_training_from_global_home=allow_enter_training_from_global_home,
            allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
        )

    def _plan_stage_early_modals_and_safety_text(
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
        return _plan_stage_modals._plan_stage_early_modals_and_safety_text(
            _hooks, self,
            path=path,
            img=img,
            image_perception=image_perception,
            perception=perception,
            screen_text=screen_text,
            evidence=evidence,
            visible_text=visible_text,
            scenario=scenario,
            route_policy=route_policy,
            allow_enter_training_from_global_home=allow_enter_training_from_global_home,
            allow_recruit_return_home=allow_recruit_return_home,
            allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
            allow_return_main_menu_from_training=allow_return_main_menu_from_training,
            authenticated_scenario_select=authenticated_scenario_select,
            career_goal_observed_turn=career_goal_observed_turn,
            career_goal_text_order_verified=career_goal_text_order_verified,
            persisted_career_goal_observation_sha256=persisted_career_goal_observation_sha256,
            persisted_career_goal_ledger_revision=persisted_career_goal_ledger_revision,
        )

    def _plan_stage_settlement_and_wisdom_checks(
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
        return _plan_stage_settlement._plan_stage_settlement_and_wisdom_checks(
            _hooks, self,
            state=state,
            path=path,
            img=img,
            image_perception=image_perception,
            image_screen=image_screen,
            perception=perception,
            screen_text=screen_text,
            evidence=evidence,
            route_policy=route_policy,
            allow_enter_training_from_global_home=allow_enter_training_from_global_home,
            allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
        )

    def _plan_stage_atomic_home_and_gm_mechanics(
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
        return _plan_stage_home._plan_stage_atomic_home_and_gm_mechanics(
            _hooks, self,
            state=state,
            path=path,
            img=img,
            perception=perception,
            screen_text=screen_text,
            evidence=evidence,
            route_policy=route_policy,
            prefer_scenario_hold=prefer_scenario_hold,
            scenario=scenario,
        )

    def _plan_stage_screen_graph_setup_and_race_stops(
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
        return _plan_stage_screen_graph._plan_stage_screen_graph_setup_and_race_stops(
            _hooks, self,
            state=state,
            path=path,
            img=img,
            perception=perception,
            screen_text=screen_text,
            screen=screen,
            evidence=evidence,
            route_policy=route_policy,
            allow_return_main_menu_from_training=allow_return_main_menu_from_training,
            allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
        )

    def _plan_stage_dialogues_transitions_and_fallbacks(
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
        return _plan_stage_dialogues._plan_stage_dialogues_transitions_and_fallbacks(
            _hooks, self,
            state=state,
            img=img,
            image_screen=image_screen,
            perception=perception,
            screen_text=screen_text,
            screen=screen,
            evidence=evidence,
            route_policy=route_policy,
            allow_resume_after_skill_handoff=allow_resume_after_skill_handoff,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
        )

    def _configured_decision(
        self,
        state: str,
        img: np.ndarray,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        return self.action_table.decision("safe_advance", state, img, evidence=evidence)

    @staticmethod
    def _tap_decision(
        reason: str,
        coordinate_name: str,
        point: tuple[int, int],
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "action": "tap",
            "reason": reason,
            "tap": {
                "coordinate_name": coordinate_name,
                "x": point[0],
                "y": point[1],
                "scaled": False,
            },
            "evidence": evidence,
        }

    @staticmethod
    def _stop(
        reason: str,
        *,
        evidence: dict[str, Any] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        data = {"action": "stop", "reason": reason, "evidence": evidence or {}}
        data.update(extra)
        return data
