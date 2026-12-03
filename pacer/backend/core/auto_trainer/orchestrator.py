from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
)
from core.auto_trainer.config import UGParentGoal
from core.auto_trainer.event_choice_route import EventChoiceExecutor, EventChoicePolicy
from core.auto_trainer.executor import TrainingActionExecutor
from core.auto_trainer.live_loop import UGParentTrainingLoop
from core.auto_trainer.race_route import (
    RaceRouteExecutor,
    RaceRoutePlanner,
    RaceRoutePolicy,
    RaceRouteSession,
    is_race_scene_wait_result,
)
from core.auto_trainer.race_calendar import RaceCalendar, RaceCalendarError, career_global_turn
from core.auto_trainer.race_plan import RacePlan
from core.auto_trainer.race_scheduler import (
    OpportunityConstrainedRaceScheduler,
    RaceEligibilityEvidence,
    RaceScheduleDecision,
    RaceSchedulerError,
    RaceSchedulingState,
    race_schedule_decision_to_dict,
)
from core.auto_trainer.safe_advance import SafeAdvanceExecutor
from core.auto_trainer.skip_session import RunSkipSession
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.skill_handoff import (
    SkillHandoffResumeAuthorization,
    SkillHandoffSession,
)
from core.auto_trainer.state import TrainingTurnState
from core.coordinates import CoordinateConfig
from core.screen_text import analyze_screen_text
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.orchestrator_parts import (
    actions as _actions,
    dispatch as _dispatch,
    reporting as _reporting,
    routes as _routes,
    scheduling as _scheduling,
    screens as _screens,
    training as _training,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


def _scenario_mandatory_race_ids(scenario_state: dict[str, Any]) -> tuple[str, ...]:
    return _scheduling._scenario_mandatory_race_ids(_hooks, scenario_state)


FINAL_PHASE_TRAINING_SCREENS = {"final_phase_training_menu", "final_phase_training_tab"}
FINAL_PHASE_MAIN_SCREENS = {"final_phase_main_menu"}
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


def _fan_count_from_state(scenario_state: dict[str, Any]) -> int | None:
    return _scheduling._fan_count_from_state(_hooks, scenario_state)


def _race_eligibility_from_state(
    scenario_state: dict[str, Any],
) -> dict[str, RaceEligibilityEvidence]:
    return _scheduling._race_eligibility_from_state(_hooks, scenario_state)


@dataclass(frozen=True)
class AutonomousOrchestratorPolicy:
    execute_training_confirm: bool = False
    training_confirm_token: str | None = None
    execute_safe_advance: bool = False
    safe_advance_confirm_token: str | None = None
    allow_choose_event: bool = False
    execute_event_choice: bool = False
    event_choice_confirm_token: str | None = None
    event_choice: str = "top"
    allow_enter_race: bool = False
    allow_enter_race_from_main_menu: bool = False
    allow_leave_race_list: bool = False
    allow_select_visible_g1: bool = False
    allow_scan_race_list_for_g1: bool = False
    allow_confirm_race: bool = False
    allow_quick_result: bool = False
    allow_skip_race_scene: bool = False
    allow_result_continue: bool = False
    allow_locked_race_entry: bool = False
    execute_race_route: bool = False
    race_route_confirm_token: str | None = None
    race_scene_wait_limit: int = 25
    allow_team_formation_confirm: bool = False
    resync_route_transition: bool = False
    skill_handoff_authorization: SkillHandoffResumeAuthorization | None = None
    skill_handoff_session: SkillHandoffSession | None = None
    visible_text: str | None = None


class DefaultOrchestratorRoutes:
    def __init__(
        self,
        *,
        goal: UGParentGoal,
        run_dir: Path,
        adb_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.goal = goal
        self.run_dir = Path(run_dir)
        self.adb_factory = adb_factory
        self.training_loop = UGParentTrainingLoop(
            goal=goal,
            run_dir=run_dir,
            executor=TrainingActionExecutor(adb_factory=adb_factory),
        )
        self.safe_executor = SafeAdvanceExecutor(adb_factory=adb_factory)
        self.skip_session_path = self.run_dir / "run_skip_session.json"
        self.skip_session = (
            RunSkipSession.load(
                self.skip_session_path,
                expected_run_session_id=self.run_dir.name,
            )
            if self.skip_session_path.exists()
            else RunSkipSession.new(self.run_dir.name)
        )
        self.transition_session_path = self.run_dir / "run_route_transition.json"
        self.transition_session = (
            RouteTransitionSession.load(
                self.transition_session_path,
                expected_run_session_id=self.run_dir.name,
            )
            if self.transition_session_path.exists()
            else RouteTransitionSession.new(self.run_dir.name)
        )
        self.event_executor = EventChoiceExecutor(adb_factory=adb_factory)
        self.race_executor = RaceRouteExecutor(adb_factory=adb_factory)

    def run_training_turn(self, state: TrainingTurnState, **kwargs: Any) -> dict[str, Any]:
        return _routes.run_training_turn(self, state, **kwargs)

    def run_safe_once(self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
        return _routes.run_safe_once(self, image_path, **kwargs)

    def run_event_once(self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
        return _routes.run_event_once(self, image_path, **kwargs)

    def run_race_route(self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
        return _routes.run_race_route(_hooks, self, image_path, **kwargs)


class UGParentAutonomousOrchestrator:
    def __init__(
        self,
        *,
        goal: UGParentGoal,
        run_dir: str | Path,
        routes: Any | None = None,
        screen_detector: Callable[..., str] | None = None,
        adb_factory: Callable[[], Any] | None = None,
        race_calendar: RaceCalendar | None = None,
        race_plan: RacePlan | None = None,
        goal_ledger_store: CareerGoalLedgerStore | None = None,
        race_scheduler: OpportunityConstrainedRaceScheduler | None = None,
        career_goal_ledger_path: str | Path | None = None,
    ) -> None:
        self.goal = goal
        self.run_dir = Path(run_dir)
        self.routes = routes or DefaultOrchestratorRoutes(
            goal=goal,
            run_dir=self.run_dir,
            adb_factory=adb_factory,
        )
        self.screen_detector = screen_detector or self._detect_screen
        self.race_calendar = race_calendar
        self.race_plan = race_plan
        self.goal_ledger_store = goal_ledger_store
        self.race_scheduler = race_scheduler
        self.career_goal_ledger_path = (
            Path(career_goal_ledger_path)
            if career_goal_ledger_path is not None
            else self.run_dir / "career_goal_ledger.json"
        )

    @property
    def race_scheduling_enabled(self) -> bool:
        return _scheduling.race_scheduling_enabled(_hooks, self)

    def requires_main_menu_schedule(self, *, career_state: TrainingTurnState | None = None) -> bool:
        return _scheduling.requires_main_menu_schedule(_hooks, self, career_state=career_state)

    def _calendar_turn_from_anchor(self, career_state: TrainingTurnState, source_sha: str) -> int:
        return _scheduling._calendar_turn_from_anchor(_hooks, self, career_state, source_sha)

    def plan_ready_main_menu(
        self,
        *,
        career_state: TrainingTurnState,
        source_frame_sha256: str,
    ) -> RaceScheduleDecision:
        return _scheduling.plan_ready_main_menu(
            _hooks, self, career_state=career_state, source_frame_sha256=source_frame_sha256,
        )

    def run(
        self,
        *,
        initial_state: TrainingTurnState | None = None,
        screenshot_path: str | Path | None = None,
        screen_hint: str | None = None,
        sidecar_path: str | Path | None = None,
        policy: AutonomousOrchestratorPolicy | None = None,
        mode: str = "dry-run",
        max_turns: int = 1,
        max_route_steps: int = 1,
        min_decision_confidence: float = 0.80,
    ) -> dict[str, Any]:
        return _dispatch.run(
            _hooks, self, initial_state=initial_state, screenshot_path=screenshot_path,
            screen_hint=screen_hint, sidecar_path=sidecar_path, policy=policy, mode=mode,
            max_turns=max_turns, max_route_steps=max_route_steps,
            min_decision_confidence=min_decision_confidence,
        )

    def _run_training(
        self,
        report: dict[str, Any],
        *,
        state: TrainingTurnState,
        policy: AutonomousOrchestratorPolicy,
        mode: str,
        max_turns: int,
        min_decision_confidence: float,
        sidecar_path: str | Path | None,
        screen_label: str = "training_menu",
        completed_stop_reason: str = "turn_completed",
    ) -> dict[str, Any]:
        return _training._run_training(
            self, report, state=state, policy=policy, mode=mode, max_turns=max_turns,
            min_decision_confidence=min_decision_confidence, sidecar_path=sidecar_path,
            screen_label=screen_label, completed_stop_reason=completed_stop_reason,
        )

    def _run_final_phase_policy(
        self,
        report: dict[str, Any],
        *,
        screen: str,
        state: TrainingTurnState | None,
        screenshot_path: str | Path | None,
    ) -> dict[str, Any]:
        return _training._run_final_phase_policy(
            self, report, screen=screen, state=state, screenshot_path=screenshot_path,
        )

    def _final_phase_decision(
        self,
        *,
        screen: str,
        state: TrainingTurnState | None,
    ) -> dict[str, Any]:
        return _training._final_phase_decision(_hooks, self, screen=screen, state=state)

    def _final_phase_rest_tap_plan(self, screen: str) -> list[dict[str, Any]]:
        return _training._final_phase_rest_tap_plan(_hooks, self, screen)

    def _best_final_phase_target(self, state: TrainingTurnState | None) -> str:
        return _training._best_final_phase_target(self, state)

    @staticmethod
    def _tap_record(section: str, name: str) -> dict[str, Any]:
        return _training._tap_record(_hooks, section, name)

    def _run_safe_advance(
        self,
        report: dict[str, Any],
        *,
        image_path: Path,
        policy: AutonomousOrchestratorPolicy,
        mode: str,
        recovery: bool = False,
        career_state: TrainingTurnState | None = None,
    ) -> dict[str, Any]:
        return _actions._run_safe_advance(
            self, report, image_path=image_path, policy=policy, mode=mode, recovery=recovery,
            career_state=career_state,
        )

    def _run_event_choice(
        self,
        report: dict[str, Any],
        *,
        image_path: Path,
        policy: AutonomousOrchestratorPolicy,
        mode: str,
        recovery: bool = False,
    ) -> dict[str, Any]:
        return _actions._run_event_choice(
            _hooks, self, report, image_path=image_path, policy=policy, mode=mode, recovery=recovery,
        )

    def _run_race_route(
        self,
        report: dict[str, Any],
        *,
        image_path: Path,
        policy: AutonomousOrchestratorPolicy,
        mode: str,
        max_route_steps: int,
        planned_race_ids: tuple[str, ...] = (),
        schedule_packet_sha256: str | None = None,
    ) -> dict[str, Any]:
        return _actions._run_race_route(
            _hooks, self, report, image_path=image_path, policy=policy, mode=mode,
            max_route_steps=max_route_steps, planned_race_ids=planned_race_ids,
            schedule_packet_sha256=schedule_packet_sha256,
        )

    def _screen_for(
        self,
        *,
        initial_state: TrainingTurnState | None,
        screenshot_path: str | Path | None,
        screen_hint: str | None,
        visible_text: str | None,
    ) -> str:
        return _screens._screen_for(
            self, initial_state=initial_state, screenshot_path=screenshot_path, screen_hint=screen_hint,
            visible_text=visible_text,
        )

    @staticmethod
    def _detect_screen(**kwargs: Any) -> str:
        return _screens._detect_screen(_hooks, **kwargs)

    @staticmethod
    def _normalize_screen(screen: str | None) -> str:
        return _screens._normalize_screen(screen)

    @staticmethod
    def _is_dangerous_screen(screen: str) -> bool:
        return _screens._is_dangerous_screen(screen)

    @staticmethod
    def _planned_tap(result: dict[str, Any]) -> bool:
        return _screens._planned_tap(result)

    def _append_tool_step(
        self,
        report: dict[str, Any],
        *,
        tool: str,
        screen: str,
        image_path: Path,
        result: dict[str, Any],
        reason: str,
    ) -> None:
        return _reporting._append_tool_step(
            self, report, tool=tool, screen=screen, image_path=image_path, result=result, reason=reason,
        )

    def _base_report(
        self,
        *,
        mode: str,
        max_turns: int,
        min_decision_confidence: float,
        screenshot_path: str | Path | None,
        sidecar_path: str | Path | None,
    ) -> dict[str, Any]:
        return _reporting._base_report(
            self, mode=mode, max_turns=max_turns, min_decision_confidence=min_decision_confidence,
            screenshot_path=screenshot_path, sidecar_path=sidecar_path,
        )

    def _finish(
        self,
        report: dict[str, Any],
        *,
        status: str,
        stop_reason: str,
        next_recommendation: str | None = None,
    ) -> dict[str, Any]:
        return _reporting._finish(
            _hooks, self, report, status=status, stop_reason=stop_reason,
            next_recommendation=next_recommendation,
        )

    @staticmethod
    def _recommendation_for_stop(reason: str) -> str:
        return _reporting._recommendation_for_stop(reason)

    @staticmethod
    def _visible_text_is_final_phase(visible_text: Any) -> bool:
        return _screens._visible_text_is_final_phase(visible_text)

    @staticmethod
    def _training_menu_precheck_accepts(screenshot_path: Any) -> bool:
        return _screens._training_menu_precheck_accepts(screenshot_path)
