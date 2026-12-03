"""SafeAdvanceExecutor with staged preflight, goal ledger, safety gate, and post-tap freeze."""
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

from core.adb import resolve_screen_size
from core.frame_io import io_path, read_image_compat, read_image_with_retry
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
from types import SimpleNamespace
from core.auto_trainer.transition_wait import TransitionBudget, verified_home_connecting_wait
from ._compat import (
    FrameSafetyAnalyzer,
    Perception,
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

from . import executor_preflight as _executor_preflight
from . import executor_capture as _executor_capture
from . import executor_goals as _executor_goals
from . import executor_planning as _executor_planning
from . import executor_action as _executor_action
from . import executor_freeze as _executor_freeze


# Extracted implementations consult these bindings on every call so facade patches stay live.
_hooks = _ModuleHooks(globals())


class SafeAdvanceExecutor:

    def __init__(
        self,
        *,
        adb_factory: Callable[[], Any] | None = None,
        planner: SafeAdvancePlanner | None = None,
        safety_analyzer: FrameSafetyAnalyzer | None = None,
        safety_gate: FormalActionSafetyGate | None = None,
        sleep_fn: Callable[[float], None] = controlled_sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.adb_factory = adb_factory or self._default_adb_factory
        self.planner = planner or SafeAdvancePlanner()
        self.safety_analyzer = safety_analyzer or FrameSafetyAnalyzer()
        self.safety_gate = safety_gate or FormalActionSafetyGate()
        self.sleep_fn = sleep_fn
        self.monotonic_fn = monotonic_fn
        self._default_gentle_budget = TransitionBudget(clock=monotonic_fn)

    @staticmethod
    def _expected_clinic_cancel_decision(
        screenshot_path: Path,
        *,
        expected_action_id: str | None,
    ) -> dict[str, Any] | None:
        return _executor_preflight._expected_clinic_cancel_decision(
            _hooks, screenshot_path, expected_action_id=expected_action_id,
        )

    @staticmethod
    def _scope_global_home_training_navigation_packet(
        packet: Any,
        decision: dict[str, Any],
        screenshot_path: Path,
        *,
        expected_action_id: str | None,
    ) -> Any:
        """Ignore only fixed global-home status and navigation labels.

        These labels are not resource prompts for the independently detected
        training button, but the raw full-frame OCR correctly remains
        dangerous.  Produce a same-frame scoped packet only when every route
        and geometry binding below is exact; all other resource terms keep the
        original fail-closed packet.
        """
        return _executor_preflight._scope_global_home_training_navigation_packet(
            _hooks, packet, decision, screenshot_path, expected_action_id=expected_action_id,
        )

    @staticmethod
    def _loading_wait_wisdom_resume(
        report_path: str | Path, report_sha256: str, session: RouteTransitionSession,
        decision: dict[str, Any], fresh_sha256: str,
    ) -> tuple[RouteTransitionSession, dict[str, Any]]:
        """Amend one recorded wait contract, never execute or synthesize a wait."""
        return _executor_preflight._loading_wait_wisdom_resume(
            _hooks, report_path, report_sha256, session, decision, fresh_sha256,
        )

    @reobserving_step
    def _reread_unreadable_resource_prompt(self, path, packet, decision, planner_kwargs):
        return _executor_preflight._reread_unreadable_resource_prompt(
            _hooks, self, path, packet, decision, planner_kwargs,
        )

    def run_once(
        self,
        *,
        mode: str,
        execute: bool,
        confirm_token: str | None,
        scenario: str = "grand_masters",
        goal_completion_observe_only: bool = False,
        screenshot_path: str | Path | None = None,
        initial_frame: Any | None = None,
        wait_seconds: float = 0.0,
        settle_seconds: float = 0.0,
        post_wait_freezes: bool = True,
        post_wait_freeze_poll_seconds: float = POST_WAIT_FREEZE_POLL_SECONDS,
        post_wait_freeze_timeout_seconds: float = POST_WAIT_FREEZE_TIMEOUT_SECONDS,
        post_wait_freeze_stable_frames: int = POST_WAIT_FREEZE_STABLE_FRAMES,
        post_wait_freeze_max_frame_diff: float = POST_WAIT_FREEZE_MAX_FRAME_DIFF,
        allow_team_formation_confirm: bool = False,
        allow_return_main_menu_from_training: bool = False,
        allow_larc_ss: bool = False,
        allow_larc_first_arc_skill_inspection: bool = False,
        allow_larc_final_arc_skill_inspection: bool = False,
        larc_ss_preview_only: bool = False,
        larc_ss_preview_decider: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        larc_supporter_goal: dict[str, Any] | None = None,
        larc_adaptation_session: LarcAdaptationSession | None = None,
        larc_member_roster: Any | None = None,
        larc_member_roster_path: str | Path | None = None,
        larc_observed_turn: int | None = None,
        allow_enter_training_from_global_home: bool = False,
        allow_career_end_finish_after_skill_handoff: bool = False,
        expected_career_end_skill_points: int | None = None,
        expected_unused_skill_points: int | None = None,
        allow_finish_training_with_unused_skill_points: bool = False,
        allow_startup_promo_skip: bool = False,
        visible_text: str | None = None,
        expected_action_id: str | None = None,
        skill_handoff_authorization: SkillHandoffResumeAuthorization | None = None,
        skill_handoff_session: SkillHandoffSession | None = None,
        skip_session: RunSkipSession | None = None,
        transition_session: RouteTransitionSession | None = None,
        route_bootstrap_state: str | None = None,
        transition_resync: bool = False,
        loading_wait_resume_report: str | Path | None = None,
        loading_wait_resume_report_sha256: str | None = None,
        loading_wait_resume_session_path: str | Path | None = None,
        capture_observation_report: str | Path | None = None,
        capture_observation_report_sha256: str | None = None,
        capture_observation_invocation: str | Path | None = None,
        capture_observation_invocation_sha256: str | None = None,
        capture_observation_session_path: str | Path | None = None,
        special_page_wait_budget: SpecialPageWaitBudget | None = None,
        control_driver: CooperativeRunnerDriver | None = None,
        career_goal_observed_turn: int | None = None,
        career_goal_ledger_path: str | Path | None = None,
        career_goal_run_session_id: str | None = None,
        career_goal_ledger_store: CareerGoalLedgerStore | None = None,
        allow_unbound_goal_summary_continue: bool = False,
        allow_gentle_transition_wait: bool = False,
        gentle_transition_budget: TransitionBudget | None = None,
    ) -> dict[str, Any]:
        _ctx = SimpleNamespace(**{k: v for k, v in locals().items() if k != 'self'})
        for step in (
            self._run_stage_validate_and_paths,
            self._run_stage_capture_and_safety_read,
            self._run_stage_goal_ledger_and_handoff_args,
            self._run_stage_plan_and_safety_gate,
        ):
            early = step(_ctx)
            if early is not None:
                return early
        return self._run_stage_execute_and_post_freeze(_ctx)

    def _run_stage_validate_and_paths(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        return _executor_preflight._run_stage_validate_and_paths(_hooks, self, _ctx)

    def _run_stage_capture_and_safety_read(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        return _executor_capture._run_stage_capture_and_safety_read(_hooks, self, _ctx)

    def _run_stage_goal_ledger_and_handoff_args(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        return _executor_goals._run_stage_goal_ledger_and_handoff_args(_hooks, self, _ctx)

    def _run_stage_plan_and_safety_gate(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        return _executor_planning._run_stage_plan_and_safety_gate(_hooks, self, _ctx)

    def _run_stage_execute_and_post_freeze(self, _ctx: SimpleNamespace) -> dict[str, Any]:
        return _executor_action._run_stage_execute_and_post_freeze(_hooks, self, _ctx)

    def _wait_for_post_tap_freeze(
        self,
        adb: Any,
        screenshot_path: Path,
        *,
        enabled: bool,
        poll_seconds: float,
        timeout_seconds: float,
        required_stable_frames: int,
        max_frame_diff: float,
        stop_on_home: bool = False,
        ready_predicate: Callable[[np.ndarray], bool] | None = None,
        semantic_pages: bool = False,
    ) -> dict[str, Any]:
        return _executor_freeze._wait_for_post_tap_freeze(
            _hooks, self, adb, screenshot_path, enabled=enabled, poll_seconds=poll_seconds,
            timeout_seconds=timeout_seconds, required_stable_frames=required_stable_frames,
            max_frame_diff=max_frame_diff, stop_on_home=stop_on_home, ready_predicate=ready_predicate,
            semantic_pages=semantic_pages,
        )

    @staticmethod
    def _post_tap_page_ready(frame):
        # Identity/control readiness, not character art, sparkles or arrow animation.
        return _executor_freeze._post_tap_page_ready(_hooks, frame)

    @staticmethod
    def _capture_screenshot(
        adb: Any,
        screenshot_path: Path,
        *,
        deadline: float,
        timeout_seconds: float,
    ) -> Any:
        return _executor_freeze._capture_screenshot(
            _hooks, adb, screenshot_path, deadline=deadline, timeout_seconds=timeout_seconds,
        )

    @staticmethod
    def _career_home_controls_ready(image: np.ndarray) -> bool:
        # This only ends polling. The normal planner still checks the next action.
        return _executor_freeze._career_home_controls_ready(_hooks, image)

    def _wait_for_career_home(self, adb, wait_seconds: float) -> dict[str, Any]:
        """Observe cheap native frames during an existing wait; never tap or run OCR."""
        return _executor_freeze._wait_for_career_home(_hooks, self, adb, wait_seconds)

    @staticmethod
    def _normalized_frame_difference(previous_frame: np.ndarray, current_frame: np.ndarray) -> float:
        return _executor_freeze._normalized_frame_difference(_hooks, previous_frame, current_frame)

    @staticmethod
    def _post_wait_freeze_result(
        *,
        enabled: bool,
        status: str,
        poll_count: int,
        stable_frames: int,
        required_stable_frames: int,
        max_frame_diff: float,
        poll_interval_seconds: float,
        timeout_seconds: float,
        elapsed_seconds: float,
        normalized_differences: list[float],
        difference_count: int,
        difference_min: float | None,
        difference_max: float | None,
        difference_last: float | None,
        capture_latencies: list[float] | None = None,
        readiness_basis: str | None = None,
    ) -> dict[str, Any]:
        return _executor_freeze._post_wait_freeze_result(
            _hooks, enabled=enabled, status=status, poll_count=poll_count, stable_frames=stable_frames,
            required_stable_frames=required_stable_frames, max_frame_diff=max_frame_diff,
            poll_interval_seconds=poll_interval_seconds, timeout_seconds=timeout_seconds,
            elapsed_seconds=elapsed_seconds, normalized_differences=normalized_differences,
            difference_count=difference_count, difference_min=difference_min,
            difference_max=difference_max, difference_last=difference_last,
            capture_latencies=capture_latencies, readiness_basis=readiness_basis,
        )

    @staticmethod
    def validate_post_wait_freeze_options(
        *,
        poll_seconds: float,
        timeout_seconds: float,
        stable_frames: int,
        max_frame_diff: float,
    ) -> None:
        return _executor_freeze.validate_post_wait_freeze_options(
            _hooks, poll_seconds=poll_seconds, timeout_seconds=timeout_seconds,
            stable_frames=stable_frames, max_frame_diff=max_frame_diff,
        )

    @staticmethod
    def _team_formation_confirm_decision(
        decision: dict[str, Any],
        screenshot_path: Path,
    ) -> dict[str, Any]:
        reason = str(decision.get("reason", ""))
        route_state = str(decision.get("route_state", ""))
        if decision.get("action") != "stop":
            return decision
        if reason not in {"team_formation", "team_formation:confirm_not_allowed"} and route_state != "team_formation":
            return decision
        img = read_image_compat(screenshot_path)
        if img is None:
            return decision
        height, width = img.shape[:2]
        x, y = CoordinateScaler(
            reference_size=(720, 1280),
            current_size=(width, height),
        ).scale_point(360, 1077)
        converted = dict(decision)
        converted["action"] = "tap"
        converted["reason"] = "team_formation_confirm"
        converted["route_state"] = "team_formation"
        converted["tap"] = {
            "coordinate_name": "safe_advance.team_formation_confirm",
            "x": int(x),
            "y": int(y),
            "scaled": False,
        }
        return converted

    @staticmethod
    def _settle_seconds_for_decision(decision: dict[str, Any], settle_seconds: float) -> float:
        base = max(0.0, float(settle_seconds))
        if str(decision.get("reason", "")) in LONG_SETTLE_REASONS:
            return max(base, START_TRAINING_SETTLE_SECONDS)
        return base

    @staticmethod
    def _default_adb_factory() -> Any:
        from core.adb import ADB

        return ADB()
