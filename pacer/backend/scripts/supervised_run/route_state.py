"""Options and observations carried between route cycles."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable
from core.auto_trainer.career_supervisor_prior_event_context import PriorTurnEventContextAuthority
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityAuthority


@dataclass(eq=False, repr=False)
class BetweenTurns:
    """Route options and resynchronization state carried between advances."""

    args: argparse.Namespace
    turn_root: Path
    turn_report: dict[str, Any]
    current_turn_index: int | None
    transition_resync: bool
    bootstrap_state: str | None
    control_driver: CooperativeRunnerDriver | None
    condition_race_guard: Callable[[str, dict[str, Any]], tuple[bool, str]] | None
    prior_event_context: PriorTurnEventContextAuthority | None
    run_trainee_authority: RunTraineeIdentityAuthority | None
    consumed_terminal_binding: dict[str, Any] | None

    cycle: int = field(init=False)
    advance_report: dict = field(init=False)
    advance_stop: str = field(init=False)
    advance_transition_resync: bool = field(init=False)
    bootstrap_next_advance: str | None = field(init=False)
    finish_after_skill: bool = field(init=False)
    resync_next_advance: bool = field(init=False)
    wbc_resync_handoff: bool = field(init=False)


class RouteFlow(Enum):
    RETRY = auto()
