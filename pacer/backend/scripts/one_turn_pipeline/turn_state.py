"""State shared by the stages of one training turn."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.training_current_stats import read_training_current_stats


@dataclass(eq=False, repr=False)
class PipelineTurn:
    """Inputs and capture artifacts passed to the one-turn decision stages."""

    args: argparse.Namespace
    formal_condition_binding_key: str | None
    control_driver: CooperativeRunnerDriver | None
    training_parser: Any | None
    larc_supporter_goal: dict[str, Any] | None
    larc_friend_outing: dict[str, Any] | None
    larc_fan_ss_only: bool
    larc_fan_plan: dict[str, Any] | None
    larc_pre_action: Callable[[Any], dict[str, Any] | None] | None
    larc_ss_sieve_pre_action: Callable[[dict[str, Any]], dict[str, Any] | None] | None

    attribute_session: Path | None = field(init=False)
    attribute_state: Any | None = field(init=False)
    capture_report: dict = field(init=False)
    condition_context: dict | None = field(init=False)
    deadline_ss_only: bool = field(init=False)
    execution_root: Path = field(init=False)
    growth_reader: Callable | None = field(init=False)
    initialize_cycles: bool = field(init=False)
    joint_collect: bool = field(init=False)
    manifest_path: Path = field(init=False)
    observation_reads: list = field(init=False)
    provider_stage: dict | None = field(init=False)
    quality_gate: dict[str, Any] | None = field(init=False)
    scenario_stage: dict[str, Any] | None = field(init=False)
    sidecar_path: Path | None = field(init=False)
    sidecar_report: dict = field(init=False)
    ss_report: dict | None = field(init=False)
    state_context: dict = field(init=False)
    state_context_paths: dict = field(init=False)
    state_context_snapshot_path: Path = field(init=False)
    state_context_source_path: Path = field(init=False)
    training_page_observation_path: Path | None = field(init=False)
    training_page_observation_report: dict = field(init=False)

    def remember_stats(self, image):
        result = read_training_current_stats(image)
        self.observation_reads.append((image, result))
        return result
