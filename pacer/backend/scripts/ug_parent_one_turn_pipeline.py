from __future__ import annotations

import copy

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
from time import sleep
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if not __package__:
    __package__ = "scripts"

from core.auto_trainer.capture_adapter import load_capture_group_raws
from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.runtime_control import decision_scope
from core.auto_trainer.pipeline_timing import timed_call,profile_pipeline
from core.auto_trainer.larc_supporter_goal import deadline_larc_supporter_goal
from core.auto_trainer.parser_sidecar import build_training_options_sidecar
from core.auto_trainer.training_page_observation import (
    build_training_page_observation,
)
from core.auto_trainer.training_current_stats import read_training_current_stats
from core.auto_trainer.main_menu_state_provider import (
    SCHEMA_VERSION as MAIN_MENU_STATE_CONTEXT_SCHEMA_VERSION,
    provide_main_menu_state,
)
from core.auto_trainer.condition_context import (
    load_explicit_condition_context,
    merge_explicit_conditions,
)
from core.auto_trainer.dashboard_runner import ControlledStop, CooperativeRunnerDriver
from core.auto_trainer.grand_masters_scenario import (
    GRAND_MASTERS_ACTION_IDS,
    GrandMastersScenarioAdapter,
    GrandMastersScenarioRequest,
    GrandMastersTrainingPage,
)
from core.auto_trainer.progressive_route_controller import ProgressiveRouteController
from core.auto_trainer.progressive_route_graph import ProgressiveRouteGraph
from core.auto_trainer.progressive_route_policy import build_player_scenario_policy
from core.auto_trainer.progressive_route_session import ProgressiveRouteSession
from core.auto_trainer.career_supervisor_turn import (
    build_turn_authority_bundle,
)
from core.auto_trainer.perception_reliability import (
    load_trusted_gate_authorization_registry_from_workspace,
)
from core.auto_trainer.perception_reliability_builder import (
    build_perception_reliability_artifact,
    write_perception_reliability_artifact_exclusive,
)
from core.auto_trainer.state import TRAINING_TYPES
from scripts.capture_ug_parent_live_tabs import main as capture_live_tabs_main
from scripts.ug_parent_live_loop import main as live_loop_main

from .one_turn_pipeline.artifacts import (
    _atomic_write_json,
    _canonical_json_equal,
    _json_file_canonically_matches,
    _record_condition_context,
    _record_state_context_paths,
    _sha256_file,
    _validate_live_min_sidecar_confidence,
)
from .one_turn_pipeline.capture import (
    _can_refresh_candidate_capture,
    _capture_context_path,
    _inject_same_turn_purchase_marker,
    _invoke_json_cli,
    _parse_stage_stdout_json,
    _print,
    _refresh_candidate_capture,
    _restore_refreshed_context,
    _run_or_reuse_capture,
    _stage_error,
)
from .one_turn_pipeline.cli import main, parse_args
from .one_turn_pipeline.metadata import (
    _build_structured_metadata,
    _prepare_perception_reliability_artifact,
)
from .one_turn_pipeline.observation import (
    PARTIAL_LIVE_SIDECAR_MIN_CONFIDENCE,
    _LEGACY_FORMAL_CAPTURE_ERRORS,
    _evaluate_sidecar_quality,
)
from .one_turn_pipeline.options import (
    _capture_argv,
    _live_loop_argv,
    _validate_ai_review_source,
)
from .one_turn_pipeline.paths import ROOT
from .one_turn_pipeline.pipeline import run_pipeline
from .one_turn_pipeline.provider import (
    _archive_source_screenshot,
    _prepare_provider_state_context,
    _provider_path_conflict,
    _read_and_validate_provider_wrapper,
    _same_file_or_resolved_path,
    _validate_progressive_scenario_paths,
)
from .one_turn_pipeline.scenario import (
    _load_progressive_training_pages,
    _prepare_progressive_scenario,
)
from .one_turn_pipeline.ss_comparison import (
    _apply_strategy18_ss_comparison,
    _bind_larc_strategy18_growth,
    _blocked_ss_deadline_report,
    _bound_nonfull_ss_entry,
    _collect_larc_ss_information,
    _enable_ss_deadline_comparison,
    _is_larc_overseas_expedition_period,
    _last_ss_comparison,
    _latest_ss_observation,
    _optional_ss_observation_failure,
    _record_larc_ss_execution,
    _record_standalone_deadline_action,
    _record_standalone_deadline_execution,
    _run_larc_ss_comparison,
    _run_larc_ss_comparison_owned,
    _scanned_ss_unavailable,
    _strategy18_preview_facts,
)
from .one_turn_pipeline.state_context import (
    _advisor_source,
    _load_condition_context,
    _merge_condition_context_into_state_context,
    _read_state_context_snapshot,
    _validate_state_context_configuration,
)

from . import one_turn_pipeline as _implementation
from ._pacer_script_compat import preserve_script_bindings as _preserve_script_bindings

_preserve_script_bindings(globals(), _implementation)


if __name__ == "__main__":
    raise SystemExit(main())
