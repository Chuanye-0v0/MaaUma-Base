from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import secrets
import stat
import sys
import time
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from string import Formatter
from types import SimpleNamespace
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if not __package__:
    __package__ = "scripts"

from config.settings import ADB_ENDPOINT, ADB_PORT  # noqa: E402


from scripts.ug_parent_event_choice_route import main as event_choice_main
from scripts.ug_parent_event_choice_route import parse_args as parse_event_choice_args
from scripts.ug_parent_event_choice_route import run as run_event_choice
from scripts.ug_parent_condition_probe import main as condition_probe_main
from scripts.ug_parent_one_turn_pipeline import main as one_turn_main
from scripts.ug_parent_race_route import main as race_route_main
from scripts import ug_parent_race_route as count_race_cli
from scripts.ug_parent_safe_advance import main as safe_advance_main
from scripts.ug_parent_safe_advance import parse_args as parse_safe_advance_args
from scripts.ug_parent_safe_advance import run as run_safe_advance
from scripts.ug_parent_speed_toggle import main as speed_toggle_main
from core.auto_trainer.condition_context import (
    attach_formal_condition_binding,
    load_condition_assessment,
    load_explicit_condition_context,
)
from core.auto_trainer.condition_authority import ConditionAuthorityCache
from core.auto_trainer.route_handoff import is_route_handoff, is_route_handoff_result
from core.auto_trainer.condition_gate import (
    ConditionProbePolicy,
    apply_event_chain_risk,
    build_condition_quick_snapshot,
    decide_condition_probe,
)
from core.auto_trainer.condition_tracker import ConditionProbeReason, ConditionStatus, ConditionTracker
from core.auto_trainer.condition_tracker_store import ConditionTrackerStore
from core.auto_trainer.decision import numeric_blind_terminal_state_errors
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.dashboard_v2 import record_dashboard_turn
from core.auto_trainer.next_run_truth_capture_supervisor import (
    archive_supervised_turn_truth_capture,
)
from core.auto_trainer.post_action_truth_capture import (
    archive_post_action_truth_capture,
)
from core.auto_trainer.career_supervisor_event_identity_shadow import (
    EventIdentityShadowReport,
)
from core.auto_trainer.career_supervisor_event_identity_perception import (
    EventIdentityPerceptionRequest,
    produce_event_identity_shadow_report,
)
from core.auto_trainer.career_supervisor_event_local_runtime import (
    build_event_local_decision_runtime_shadow,
)
from core.auto_trainer.career_supervisor_event_context import (
    EventOwnerContextAuthority,
    EventOwnerContextError,
    build_trainee_event_owner_context_from_prior,
)
from core.auto_trainer.career_supervisor_prior_event_context import (
    PriorTurnEventContextAuthority,
    PriorTurnEventContextError,
    build_prior_turn_event_context_authority,
)
from core.auto_trainer.career_supervisor_turn import (
    TurnAuthorityBundle,
    build_turn_authority_bundle,
)
from core.auto_trainer.run_trainee_identity_authority import (
    RunTraineeIdentityAuthority,
    RunTraineeIdentityError,
)
from core.auto_trainer.deepseek_two_run_trial import (
    DeepSeekTwoRunTrialError,
    validate_deepseek_two_run_trial,
)
from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
    build_count_goal_main_menu_completion_receipt,
)
from core.auto_trainer.config import UGParentGoal
from core.auto_trainer.orchestrator import UGParentAutonomousOrchestrator
from core.auto_trainer.race_calendar import RaceCalendar
from core.auto_trainer.race_plan import RacePlan
from core.auto_trainer.race_scheduler import (
    OpportunityConstrainedRaceScheduler,
    RaceScheduleDecision,
    RaceSchedulerError,
    race_schedule_decision_to_dict,
    build_count_race_reservation,
)
from core.auto_trainer.scheduled_race_progress import (
    ScheduledRaceProgressError,
    inspect_scheduled_race_progress,
)
from core.auto_trainer.terminal_skill_handoff import (
    TerminalSkillHandoffError,
    inspect_terminal_skill_handoff,
    load_terminal_skill_handoff_artifact,
)
from core.auto_trainer.terminal_skill_lifecycle import (
    TerminalSkillLifecycleError,
    load_terminal_skill_lifecycle,
)
from core.auto_trainer.route_transition_session import (
    POST_ACTION_ROUTE_SUCCESSORS,
    RouteTransitionError,
    RouteTransitionSession,
    RouteTransitionStatus,
    record_external_action_receipt,
)
from core.auto_trainer.external_terminal_skill_handoff import (
    ExternalTerminalSkillHandoffError,
    load_external_terminal_skill_handoff,
)
from core.auto_trainer.state import TRAINING_TYPES, TrainingTurnState
from core.auto_trainer.progressive_route_action_port import DryRunProgressiveActionPort
from core.auto_trainer.progressive_route_graph import ProgressiveRouteGraph
from core.auto_trainer.progressive_route_packet import load_transition_packet
from core.auto_trainer.progressive_route_recognizer import ScopedRouteRecognizer
from core.auto_trainer.progressive_route_runner import (
    ProgressiveRouteRunner,
    TransitionStore,
)
from core.auto_trainer.progressive_route_runtime import (
    CapturedRouteFrame,
    ProgressiveRouteRuntime,
)
from core.auto_trainer.progressive_route_session import ProgressiveRouteSession
from core.auto_trainer.screen_graph import ScreenGraph
from core.auto_trainer.main_menu_state_provider import provide_main_menu_state

from .supervised_run.career import (
    EventIdentityShadowArtifact,
    _CareerRaceRuntime,
    _NumericBlindProviderRefresh,
    _career_goal_ledger_path,
    _fan_shortfall_entry_progress,
    _fan_shortfall_handoff_due,
    _fan_shortfall_route_authorized,
    _prepare_career_race_runtime,
    _race_schedule_before_training,
    _race_schedule_state_for_turn,
    _route_transition_path,
    _skip_session_path,
    _write_canonical_json_atomic,
)
from .supervised_run.cli import main, parse_args
from .supervised_run.conditions import (
    _ConditionGateFailure,
    _ConditionTurnAuthority,
    _ConditionTurnCoordinator,
    _apply_condition_route_risk_and_persist,
    _apply_pre_route_condition_risk_and_persist,
    _is_race_day_main_menu,
    _prepare_condition_turn_authority,
    _resolved_condition_probe_policy,
    _save_condition_tracker_after_action,
    _triggered_condition_failure,
    _validate_explicit_condition_probe,
    _write_condition_turn_summary,
)
from .supervised_run.count_races import (
    _count_policy_defer_decision,
    _count_race_previous_entry_evidence,
    _count_race_previous_turn_root,
    _pending_career_goal_stop_reason,
    _persist_count_race_result,
    _prepare_count_race_reservation,
    _resume_count_reserved_race,
    _run_count_reserved_race,
    _run_current_count_race_inspection,
)
from .supervised_run.count_resume import (
    _load_count_race_resume,
    _load_count_restart_resume,
    _load_count_watch_resume,
)
from .supervised_run.event_identity import (
    _EVENT_KNOWLEDGE_DATASET_SHA256,
    _EVENT_KNOWLEDGE_REGISTRY_SHA256,
    _EVENT_KNOWLEDGE_SCHEMA_SHA256,
    _attach_prior_event_context_shadow,
    _event_choice_shadow_abstain,
    _event_identity_shadow_artifact_from_route,
    _load_run_trainee_identity_authority,
    _produce_formal_event_identity_shadow,
    _record_event_identity_shadow,
    _verified_event_identity_shadow_artifact,
)
from .supervised_run.event_route import (
    _build_event_owner_context_shadow,
    _event_choice_receipt_persisted,
    _event_turn_authority_from_capture,
    _run_event_choice_step,
)
from .supervised_run.options import (
    _condition_probe_argv,
    _event_choice_argv,
    _one_turn_argv,
    _race_route_argv,
    _safe_advance_argv,
    _speed_toggle_argv,
    _unbound_goal_summary_argv,
    _validate_ai_review_source,
)
from .supervised_run.paths import ROOT
from .supervised_run.progressive import (
    _OfflineProgressiveDriver,
    _StructuredTraceFrameSource,
    _build_progressive_dry_run_runner,
    _run_progressive_supervised,
    _validate_progressive_resume_inputs,
)
from .supervised_run.provider import (
    _add_action_accounting,
    _advisor_source,
    _capture_condition_resync_source,
    _fresh_provider_source,
    _last_evidence_sha256,
    _normalized_state_context_pattern_path,
    _parse_condition_quick_snapshot,
    _provider_source_failure,
    _provider_source_from_route_step,
    _ready_report_explicitly_rejects_provider_source,
    _resolve_state_context_path,
    _state_context_path_for_turn,
    _uses_state_context_provider,
    _validate_state_context_configuration,
)
from .supervised_run.race_route import (
    _advance_report_is_wbc_confirmation_handoff,
    _load_race_list_return_session,
    _load_race_owner_session,
    _load_wbc_dispatch_session,
    _record_race_list_return_receipt,
    _record_race_owner_handoff,
    _run_race_route_step,
    _settle_race_day_owner_preflight,
)
from .supervised_run.receipts import (
    _canonical_sha256,
    _record_rest_route_receipt,
    _record_training_route_receipt,
    _record_turn_truth_capture,
)
from .supervised_run.route import (
    READY_ROUTE_STOPS,
    TERMINAL_HANDOFF_ROUTE_STOPS,
    TERMINAL_ROUTE_STOPS,
    _requires_critical_race_authority,
    _route_between_turns,
    _start_screen_from_route_stop,
)
from .supervised_run.route_io import (
    _invoke_condition_probe,
    _invoke_event_choice,
    _invoke_one_turn,
    _invoke_race_route,
    _invoke_safe_advance,
    _invoke_speed_toggle,
    _load_json_from_stdout,
    _next_route_artifact_dir,
    _print,
    _record_route_step,
    _run_explicit_condition_probe,
    _run_speed_toggle_step,
    _safe_advance_failure_reason,
)
from .supervised_run.supervisor import run_supervised
from .supervised_run.terminal_skills import (
    _augment_terminal_skill_state_with_run_history,
    _is_reparse_point,
    _last_known_skill_pt_from_run,
    _load_consumed_terminal_skill_binding,
    _maybe_run_terminal_skill_entry,
    _reject_existing_reparse_points,
)

from . import supervised_run as _implementation
from ._pacer_script_compat import preserve_script_bindings as _preserve_script_bindings

_preserve_script_bindings(globals(), _implementation)


if __name__ == "__main__":
    raise SystemExit(main())
