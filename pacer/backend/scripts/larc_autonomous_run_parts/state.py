"""State with segment lifetime and observations scoped to a single turn attempt."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path


class TurnFlow(Enum):
    REOBSERVE = auto()
    STOP = auto()


@dataclass
class CareerRun:
    hooks: object
    args: object
    ctx: object
    output: Path
    summary: dict
    save_summary: Callable
    commit_consumption: Callable
    parser: object = None
    source: str | None = None
    reason: str | None = None
    page_retries: dict = field(default_factory=dict)
    handoff_budgets: dict = field(default_factory=dict)
    control_reobservations: dict = field(default_factory=dict)
    home_preparation_pending: dict = field(default_factory=dict)


@dataclass
class TurnAttempt:
    index: int
    provider: dict | None = None
    state: dict | None = None
    suffix: str = ""
    home_timing: dict | None = None
    home_preparation_started: float = 0.
    home_preparation_carried: float = 0.
    sieve_config: dict | None = None
    sieve_ready_evidence: dict | None = None
    turn_root: Path | None = None
    retry: int = 0
    fan_ss_plan: dict | None = None
    outing: dict | None = None
    menu_text: str = ""
    row: dict | None = None
    supporter_goal: dict | None = None
    before_outing: list | None = None
    report: dict | None = None
    code: int | None = None
