"""State shared by the stages of one run."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any
from core.auto_trainer.career_supervisor_prior_event_context import PriorTurnEventContextAuthority
from core.auto_trainer.condition_authority import ConditionAuthorityCache
from core.auto_trainer.condition_gate import ConditionProbePolicy
from core.auto_trainer.condition_tracker import ConditionTracker
from core.auto_trainer.condition_tracker_store import ConditionTrackerStore
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityAuthority
from core.auto_trainer.state import TrainingTurnState
from .career import _CareerRaceRuntime


@dataclass(eq=False, repr=False)
class SupervisedRun:
    """Inputs and evidence carried across supervised training turns."""

    args: argparse.Namespace
    control_driver: CooperativeRunnerDriver | None

    authority_cache: ConditionAuthorityCache | None = field(init=False)
    bootstrap_start_screen: str = field(init=False)
    career_race_runtime: _CareerRaceRuntime = field(init=False)
    completed_action_turns: int = field(init=False)
    completed_race_turns: int = field(init=False)
    completed_training_turns: int = field(init=False)
    condition_policy: ConditionProbePolicy = field(init=False)
    consumed_terminal_binding: dict | None = field(init=False)
    control_boundary: str | None = field(init=False)
    current_provider_source: dict[str, str] | None = field(init=False)
    current_start_screen: str = field(init=False)
    exit_code: int = field(init=False)
    output_root: Path = field(init=False)
    pre_route_report: dict[str, Any] | None = field(init=False)
    provider_boundary: str | None = field(init=False)
    provider_mode: bool = field(init=False)
    provider_sources: set[tuple[str, str]] = field(init=False)
    resolved_context_paths: dict[int, Path] = field(init=False)
    resume_pending_transition: bool = field(init=False)
    run_trainee_authority: RunTraineeIdentityAuthority | None = field(init=False)
    stop_reason: str = field(init=False)
    tracker: ConditionTracker | None = field(init=False)
    tracker_recovery_reason: str | None = field(init=False)
    tracker_store: ConditionTrackerStore | None = field(init=False)
    training_parser: Any | None = field(init=False)
    turn_reports: list[dict[str, Any]] = field(init=False)


@dataclass(eq=False, repr=False)
class SupervisedTurn:
    """Evidence and decisions for the current supervised turn."""

    condition_binding_key: str | None = field(init=False)
    condition_gate_summary: dict[str, Any] | None = field(init=False)
    condition_probe_report: dict[str, Any] | None = field(init=False)
    condition_report_path: Path | None = field(init=False)
    context_path: Path | None = field(init=False)
    fan_shortfall_probe: dict[str, Any] | None = field(init=False)
    offset: int = field(init=False)
    prior_event_context: PriorTurnEventContextAuthority | None = field(init=False)
    race_schedule_summary: dict[str, Any] | None = field(init=False)
    schedule_state: tuple[TrainingTurnState, str | None] | None = field(init=False)
    transition_resync_after_action: bool = field(init=False)
    turn_entry: dict = field(init=False)
    turn_id: str = field(init=False)
    turn_index: int = field(init=False)
    turn_root: Path = field(init=False)


class TurnFlow(Enum):
    STOP = auto()
    NEXT = auto()
