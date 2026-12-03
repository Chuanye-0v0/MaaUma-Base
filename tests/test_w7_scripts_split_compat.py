"""Original script interfaces and offline stage-boundary regressions (906b924)."""
import importlib
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"
# From the original modules, including private helpers, imported names,
# dataclass constructors, and methods. Keep the baseline independent of Git.
DEPENDENCIES = {
    "ug_parent_supervised_run": """
        ADB_ENDPOINT ADB_PORT Any Callable CapturedRouteFrame CareerGoalLedger CareerGoalLedgerError
        CareerGoalLedgerStore ConditionAuthorityCache ConditionProbePolicy ConditionProbeReason
        ConditionStatus ConditionTracker ConditionTrackerStore CooperativeRunnerDriver
        DeepSeekTwoRunTrialError DryRunProgressiveActionPort EventIdentityPerceptionRequest
        EventIdentityShadowReport EventOwnerContextAuthority EventOwnerContextError
        ExternalTerminalSkillHandoffError Formatter OpportunityConstrainedRaceScheduler
        POST_ACTION_ROUTE_SUCCESSORS Path PriorTurnEventContextAuthority PriorTurnEventContextError
        ProgressiveRouteGraph ProgressiveRouteRunner ProgressiveRouteRuntime ProgressiveRouteSession
        READY_ROUTE_STOPS ROOT RaceCalendar RacePlan RaceScheduleDecision RaceSchedulerError
        RouteTransitionError RouteTransitionSession RouteTransitionStatus RunTraineeIdentityAuthority
        RunTraineeIdentityError ScheduledRaceProgressError ScopedRouteRecognizer ScreenGraph
        SimpleNamespace StringIO TERMINAL_HANDOFF_ROUTE_STOPS TERMINAL_ROUTE_STOPS TRAINING_TYPES
        TerminalSkillHandoffError TerminalSkillLifecycleError TrainingTurnState TransitionStore
        TurnAuthorityBundle UGParentAutonomousOrchestrator UGParentGoal
        _EVENT_KNOWLEDGE_DATASET_SHA256 _EVENT_KNOWLEDGE_REGISTRY_SHA256
        _EVENT_KNOWLEDGE_SCHEMA_SHA256 annotations apply_event_chain_risk
        archive_post_action_truth_capture archive_supervised_turn_truth_capture argparse
        attach_formal_condition_binding build_condition_quick_snapshot
        build_count_goal_main_menu_completion_receipt build_count_race_reservation
        build_event_local_decision_runtime_shadow build_prior_turn_event_context_authority
        build_trainee_event_owner_context_from_prior build_turn_authority_bundle condition_probe_main
        copy count_race_cli dataclass decide_condition_probe event_choice_main hashlib
        inspect_scheduled_race_progress inspect_terminal_skill_handoff is_route_handoff
        is_route_handoff_result json load_condition_assessment load_explicit_condition_context
        load_external_terminal_skill_handoff load_terminal_skill_handoff_artifact
        load_terminal_skill_lifecycle load_transition_packet numeric_blind_terminal_state_errors
        one_turn_main os parse_event_choice_args parse_safe_advance_args
        produce_event_identity_shadow_report provide_main_menu_state race_route_main
        race_schedule_decision_to_dict record_dashboard_turn record_external_action_receipt
        redirect_stdout run_event_choice run_safe_advance safe_advance_main secrets speed_toggle_main
        stat sys time validate_deepseek_two_run_trial
    """,
    "ug_parent_one_turn_pipeline": """
        Any Callable ControlledStop CooperativeRunnerDriver GRAND_MASTERS_ACTION_IDS
        GrandMastersScenarioAdapter GrandMastersScenarioRequest GrandMastersTrainingPage
        MAIN_MENU_STATE_CONTEXT_SCHEMA_VERSION PARTIAL_LIVE_SIDECAR_MIN_CONFIDENCE Path
        ProgressiveRouteController ProgressiveRouteGraph ProgressiveRouteSession ROOT StringIO
        TRAINING_TYPES _LEGACY_FORMAL_CAPTURE_ERRORS _io annotations argparse
        build_perception_reliability_artifact build_player_scenario_policy
        build_training_options_sidecar build_training_page_observation build_turn_authority_bundle
        capture_live_tabs_main copy deadline_larc_supporter_goal decision_scope hashlib json
        live_loop_main load_capture_group_raws load_explicit_condition_context load_goal_config
        load_trusted_gate_authorization_registry_from_workspace math merge_explicit_conditions os
        profile_pipeline provide_main_menu_state read_training_current_stats redirect_stdout sleep sys
        tempfile timed_call write_perception_reliability_artifact_exclusive
    """,
    "larc_autonomy_race": """
        ADB HANDOFF_STOPS LarcAdaptationSession MAX_CONSECUTIVE_IDENTICAL_TAPS Path
        RACE_ROUTE_CONFIRM_TOKEN RaceRouteExecutor RaceRoutePlanner RaceRoutePolicy RaceRouteSession
        RouteTransitionSession RunSkipSession SimpleNamespace TransitionBudget _atomic_write_json
        _canonical_sha256 _fan_shortfall_entry_progress _load_race_owner_session
        _record_race_owner_handoff _settle_race_day_owner_preflight _verified_ready_reason advance
        advance_args asdict guarded_input hashlib io_path is_route_handoff is_route_handoff_result
        json larc_exchange_entry_released load_goal_config monotonic re replace technical_wait_stop
        transient_observation
    """,
}

SIGNATURES = {
    "ug_parent_supervised_run": """
_CareerRaceRuntime (run_dir: 'Path', orchestrator: 'UGParentAutonomousOrchestrator', ledger_path: 'Path') -> None
_CareerRaceRuntime.requires_main_menu_schedule (self, *, state: 'TrainingTurnState | None' = None) -> 'bool'
_CareerRaceRuntime.bind_pending_goal (self, *, schedule_state: 'tuple[TrainingTurnState, str | None] | None', provider_source: 'dict[str, Any] | None', turn_index: 'int', recover_from_main_menu: 'bool' = False) -> 'str | None'
_CareerRaceRuntime.plan_and_persist (self, *, state: 'TrainingTurnState', source_frame_sha256: 'str', turn_index: 'int') -> 'tuple[RaceScheduleDecision, Path]'
EventIdentityShadowArtifact (run_session_id: 'str', generation: 'int', global_action_turn: 'int', source_frame_sha256: 'str', event_page_sha256: 'str', artifact_path: 'Path', artifact_sha256: 'str', shadow: 'EventIdentityShadowReport') -> None
parse_args (argv: 'list[str] | None' = None) -> 'argparse.Namespace'
_career_goal_ledger_path (args: 'argparse.Namespace') -> 'Path'
_skip_session_path (args: 'argparse.Namespace') -> 'Path'
_route_transition_path (args: 'argparse.Namespace') -> 'Path'
_prepare_career_race_runtime (args: 'argparse.Namespace') -> '_CareerRaceRuntime'
_write_canonical_json_atomic (path: 'Path', payload: 'object') -> 'None'
_NumericBlindProviderRefresh <opaque>
_race_schedule_state_for_turn (*, turn_index: 'int', turn_root: 'Path', context_path: 'Path | None', provider_source: 'dict[str, Any] | None', race_calendar: 'RaceCalendar', allow_observation_refresh: 'bool' = False) -> 'tuple[TrainingTurnState, str | None] | None'
_race_schedule_before_training (args, *, turn_index, turn_root, context_path, provider_source, seen_sources, race_calendar, control_driver=None)
_fan_shortfall_handoff_due (schedule_state: 'tuple[TrainingTurnState, str | None] | None') -> 'bool'
_fan_shortfall_entry_progress (race_report: 'dict[str, Any]', *, allowed_grades: 'tuple[str, ...]' = ('G2', 'G3')) -> 'dict[str, Any]'
_fan_shortfall_route_authorized (args: 'argparse.Namespace') -> 'bool'
_is_reparse_point (value: 'os.stat_result') -> 'bool'
_reject_existing_reparse_points (path: 'Path') -> 'None'
_load_consumed_terminal_skill_binding (args: 'argparse.Namespace') -> 'dict[str, Any] | None'
main (argv: 'list[str] | None' = None) -> 'int'
run_supervised (args: 'argparse.Namespace', *, control_driver: 'CooperativeRunnerDriver | None' = None) -> 'tuple[dict[str, Any], int]'
_run_progressive_supervised (args: 'argparse.Namespace') -> 'tuple[dict[str, Any], int]'
_validate_progressive_resume_inputs (args: 'argparse.Namespace') -> 'tuple[ProgressiveRouteSession, TransitionStore]'
_StructuredTraceFrameSource (path: 'Path', expected_sha256: 'str') -> 'None'
_StructuredTraceFrameSource.__init__ (self, path: 'Path', expected_sha256: 'str') -> 'None'
_StructuredTraceFrameSource.capture (self, candidate_detector_ids: 'tuple[str, ...]') -> 'CapturedRouteFrame'
_OfflineProgressiveDriver (*, run_id: 'str', session_id: 'str') -> 'None'
_OfflineProgressiveDriver.__init__ (self, *, run_id: 'str', session_id: 'str') -> 'None'
_OfflineProgressiveDriver.reach (self, boundary: 'str') -> 'None'
_OfflineProgressiveDriver.after_fresh_frame (self, evidence: 'object') -> 'None'
_build_progressive_dry_run_runner (args: 'argparse.Namespace', *, session: 'ProgressiveRouteSession', store: 'TransitionStore') -> 'ProgressiveRouteRunner'
_one_turn_argv (args: 'argparse.Namespace', turn_index: 'int', turn_id: 'str', turn_root: 'Path', start_screen: 'str', state_context_path: 'Path | None', main_menu_screenshot_path: 'str | None' = None, main_menu_consensus_screenshot_paths: 'tuple[str, ...] | list[str]' = (), condition_report_path: 'Path | None' = None) -> 'list[str]'
_validate_ai_review_source (args: 'argparse.Namespace') -> 'None'
_resolved_condition_probe_policy (args: 'argparse.Namespace') -> 'ConditionProbePolicy'
_validate_explicit_condition_probe (args: 'argparse.Namespace') -> 'None'
_triggered_condition_failure (args: 'argparse.Namespace', reason: 'str') -> 'tuple[dict[str, Any], int]'
_ConditionTurnAuthority (report_path: 'Path', binding_key: 'str', summary: 'dict[str, Any]', provider_source: 'dict[str, Any]') -> None
_ConditionGateFailure <opaque>
_is_race_day_main_menu (source_path: 'str') -> 'bool'
_ConditionTurnCoordinator (*, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', authority_cache: 'ConditionAuthorityCache', resync_provider: 'Callable[[dict[str, Any], Path], dict[str, Any]] | None' = None) -> 'None'
_ConditionTurnCoordinator.__init__ (self, *, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', authority_cache: 'ConditionAuthorityCache', resync_provider: 'Callable[[dict[str, Any], Path], dict[str, Any]] | None' = None) -> 'None'
_ConditionTurnCoordinator.prepare (self, *, current_provider_source: 'dict[str, Any]', turn_root: 'Path', turn_id: 'str', turn_index: 'int', critical_race: 'bool', recovery_reason: 'str | None') -> '_ConditionTurnAuthority'
_prepare_condition_turn_authority (*, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', authority_cache: 'ConditionAuthorityCache', current_provider_source: 'dict[str, Any]', turn_root: 'Path', turn_id: 'str', turn_index: 'int', critical_race: 'bool', recovery_reason: 'str | None', control_driver: 'CooperativeRunnerDriver | None' = None) -> '_ConditionTurnAuthority'
_save_condition_tracker_after_action (*, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', turn_index: 'int', summary: 'dict[str, Any] | None') -> 'None'
_write_condition_turn_summary (turn_root: 'Path', summary: 'dict[str, Any]') -> 'None'
_apply_condition_route_risk_and_persist (*, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', turn_index: 'int', turn_root: 'Path', turn_entry: 'dict[str, Any]', summary: 'dict[str, Any] | None') -> 'None'
_apply_pre_route_condition_risk_and_persist (*, args: 'argparse.Namespace', tracker: 'ConditionTracker', tracker_store: 'ConditionTrackerStore', pre_route_report: 'dict[str, Any]') -> 'None'
_advisor_source (args: 'argparse.Namespace') -> 'str'
_validate_state_context_configuration (args: 'argparse.Namespace') -> 'None'
_normalized_state_context_pattern_path (pattern: 'str', turn_index: 'int') -> 'Path'
_state_context_path_for_turn (args: 'argparse.Namespace', turn_index: 'int') -> 'str'
_uses_state_context_provider (args: 'argparse.Namespace') -> 'bool'
_ready_report_explicitly_rejects_provider_source (report: 'dict[str, Any]') -> 'bool'
_fresh_provider_source (route_report: 'dict[str, Any]', seen_sources: 'set[tuple[str, str]]') -> 'dict[str, Any]'
_parse_condition_quick_snapshot (provider_source: 'dict[str, Any]', provider_path: 'Path', turn_index: 'int') -> 'Any'
_capture_condition_resync_source (args: 'argparse.Namespace', prior_source: 'dict[str, Any]', capture_root: 'Path', *, control_driver: 'CooperativeRunnerDriver | None' = None) -> 'dict[str, Any]'
_provider_source_failure (args: 'argparse.Namespace', turn_reports: 'list[dict[str, Any]]', pre_route_report: 'dict[str, Any] | None', stop_reason: 'str') -> 'tuple[dict[str, Any], int]'
_add_action_accounting (report: 'dict[str, Any]', *, requested: 'int', completed: 'int') -> 'None'
_last_evidence_sha256 (value: 'Any') -> 'str | None'
_provider_source_from_route_step (report: 'dict[str, Any]') -> 'dict[str, Any]'
_resolve_state_context_path (args: 'argparse.Namespace', turn_index: 'int') -> 'Path'
_requires_critical_race_authority (route_stop_reason: 'str') -> 'bool'
_start_screen_from_route_stop (route_stop_reason: 'str') -> 'str | None'
_load_run_trainee_identity_authority (path: 'Path', *, expected_run_session_id: 'str') -> 'RunTraineeIdentityAuthority'
_attach_prior_event_context_shadow (*, turn_entry: 'dict[str, Any]', run_session_id: 'str', global_action_turn: 'int', turn_root: 'Path', one_turn_report: 'dict[str, Any]') -> 'PriorTurnEventContextAuthority | None'
_route_between_turns (args: 'argparse.Namespace', turn_root: 'Path', turn_report: 'dict[str, Any]', *, current_turn_index: 'int | None' = None, transition_resync: 'bool' = False, bootstrap_state: 'str | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, condition_race_guard: 'Callable[[str, dict[str, Any]], tuple[bool, str]] | None' = None, prior_event_context: 'PriorTurnEventContextAuthority | None' = None, run_trainee_authority: 'RunTraineeIdentityAuthority | None' = None, consumed_terminal_binding: 'dict[str, Any] | None' = None) -> 'tuple[bool, str, int]'
_advance_report_is_wbc_confirmation_handoff (report: 'dict[str, Any]') -> 'bool'
_run_current_count_race_inspection (args: 'argparse.Namespace') -> 'tuple[dict[str, Any], int]'
_pending_career_goal_stop_reason (args: 'argparse.Namespace', *, allow_pending_count_for_wbc: 'bool' = False) -> 'str | None'
_count_policy_defer_decision (proof)
_count_race_previous_turn_root (args, turn_index)
_count_race_previous_entry_evidence (args, turn_index)
_prepare_count_race_reservation (args, turn_root, runtime, *, turn_index, condition_report_path, condition_binding_key, previous_turn_root=None)
_persist_count_race_result (runtime, *, schedule_path, report_path, report, run_session_id)
_load_count_race_resume (args, runtime)
_load_count_watch_resume (args, runtime, outer, source_sha)
_load_count_restart_resume (args, runtime, outer, source_sha)
_resume_count_reserved_race (args)
_run_count_reserved_race (args, turn_root, turn_report, *, schedule_path, runtime, turn_index, resume_invocation=None)
_run_race_route_step (args: 'argparse.Namespace', turn_root: 'Path', turn_report: 'dict[str, Any]', *, planned_race_ids: 'tuple[str, ...]' = (), schedule_packet_sha256: 'str | None' = None, suppress_result_continue: 'bool' = False, wbc_only: 'bool' = False, fan_shortfall_only: 'bool' = False, force_return_only: 'bool' = False, allow_wbc_confirmation_recovery: 'bool' = False) -> 'tuple[bool, str, int]'
_load_wbc_dispatch_session (args: 'argparse.Namespace', turn_report: 'dict[str, Any]') -> 'RouteTransitionSession'
_load_race_owner_session (args: 'argparse.Namespace') -> 'RouteTransitionSession'
_settle_race_day_owner_preflight (args: 'argparse.Namespace', report: 'dict[str, Any]') -> 'dict[str, Any]'
_record_race_owner_handoff (args: 'argparse.Namespace', report: 'dict[str, Any]', before: 'RouteTransitionSession') -> 'dict[str, Any]'
_load_race_list_return_session (args: 'argparse.Namespace') -> 'tuple[Path, RouteTransitionSession]'
_record_race_list_return_receipt (args: 'argparse.Namespace', result: 'Any') -> 'dict[str, Any]'
_build_event_owner_context_shadow (*, turn_report: 'dict[str, Any]', turn_authority: 'TurnAuthorityBundle', prior_event_context: 'PriorTurnEventContextAuthority | None', run_trainee_authority: 'RunTraineeIdentityAuthority | None') -> 'EventOwnerContextAuthority | None'
_run_event_choice_step (args: 'argparse.Namespace', turn_root: 'Path', turn_report: 'dict[str, Any]', *, control_driver: 'CooperativeRunnerDriver | None' = None, event_identity_shadow: 'EventIdentityShadowReport | None' = None, turn_authority: 'TurnAuthorityBundle | None' = None, event_identity_artifact: 'EventIdentityShadowArtifact | None' = None, current_turn_index: 'int | None' = None, prior_event_context: 'PriorTurnEventContextAuthority | None' = None, run_trainee_authority: 'RunTraineeIdentityAuthority | None' = None) -> 'tuple[bool, str, int]'
_event_choice_receipt_persisted (turn_report: 'dict[str, Any]') -> 'bool'
_event_turn_authority_from_capture (*, event_report: 'dict[str, Any]', event_dir: 'Path', current_turn_index: 'int | None') -> 'tuple[TurnAuthorityBundle | None, str | None]'
_canonical_sha256 (value: 'object') -> 'str'
_record_training_route_receipt (*, args: 'argparse.Namespace', execution: 'dict[str, Any]') -> 'dict[str, Any]'
_record_rest_route_receipt (*, args: 'argparse.Namespace', execution: 'dict[str, Any]') -> 'dict[str, Any]'
_record_turn_truth_capture (turn_root: 'Path', turn_entry: 'dict[str, Any]') -> 'None'
_produce_formal_event_identity_shadow (*, authority: 'TurnAuthorityBundle', formal_capture: 'object', artifact_path: 'Path', owner_context_authority: 'EventOwnerContextAuthority | None' = None) -> 'EventIdentityShadowReport'
_record_event_identity_shadow (turn_report: 'dict[str, Any]', shadow: 'EventIdentityShadowReport') -> 'dict[str, object]'
_event_identity_shadow_artifact_from_route (*, authority: 'TurnAuthorityBundle', event_dir: 'Path', event_report: 'dict[str, Any]', shadow: 'EventIdentityShadowReport') -> 'tuple[EventIdentityShadowArtifact | None, str]'
_verified_event_identity_shadow_artifact (*, turn_root: 'Path', authority: 'TurnAuthorityBundle | None', artifact: 'EventIdentityShadowArtifact | None') -> 'tuple[EventIdentityShadowReport | None, str]'
_event_choice_shadow_abstain (reason: 'str') -> 'dict[str, object]'
_run_speed_toggle_step (args: 'argparse.Namespace', turn_root: 'Path', turn_report: 'dict[str, Any]') -> 'tuple[bool, str, int]'
_record_route_step (turn_report: 'dict[str, Any]', kind: 'str', code: 'int', report: 'dict[str, Any]') -> 'None'
_next_route_artifact_dir (turn_root: 'Path', turn_report: 'dict[str, Any]', kind: 'str') -> 'Path'
_safe_advance_failure_reason (report: 'dict[str, Any]') -> 'str'
_maybe_run_terminal_skill_entry (args: 'argparse.Namespace', turn_root: 'Path', context_path: 'Path | None', provider_source: 'dict[str, Any] | None', *, turn_index: 'int') -> 'str | None'
_augment_terminal_skill_state_with_run_history (state: 'dict[str, Any]', args: 'argparse.Namespace', turn_index: 'int') -> 'dict[str, Any]'
_last_known_skill_pt_from_run (args: 'argparse.Namespace', turn_index: 'int') -> 'int | None'
_safe_advance_argv (args: 'argparse.Namespace', screenshot_dir: 'Path', *, career_goal_observed_turn: 'int | None' = None, transition_resync: 'bool' = False, bootstrap_state: 'str | None' = None, finish_after_skill_handoff: 'bool' = False, expected_career_end_skill_points: 'int | None' = None) -> 'list[str]'
_unbound_goal_summary_argv (args: 'argparse.Namespace', screenshot_dir: 'Path') -> 'list[str]'
_race_route_argv (args: 'argparse.Namespace', screenshot_dir: 'Path', *, planned_race_ids: 'tuple[str, ...]' = (), schedule_packet_sha256: 'str | None' = None, suppress_result_continue: 'bool' = False, wbc_only: 'bool' = False, count_reserved_only: 'bool' = False, fan_shortfall_only: 'bool' = False, return_only: 'bool' = False) -> 'list[str]'
_event_choice_argv (args: 'argparse.Namespace', screenshot_dir: 'Path', *, current_turn_index: 'int | None' = None) -> 'list[str]'
_speed_toggle_argv (args: 'argparse.Namespace', screenshot_dir: 'Path') -> 'list[str]'
_condition_probe_argv (args: 'argparse.Namespace', screenshot_dir: 'Path') -> 'list[str]'
_run_explicit_condition_probe (args: 'argparse.Namespace', turn_root: 'Path', *, turn_id: 'str', turn_index: 'int', formal_condition_binding_key: 'str') -> 'tuple[Path | None, dict[str, Any], int]'
_invoke_event_choice (argv: 'list[str]', *, control_driver: 'CooperativeRunnerDriver | None' = None) -> 'tuple[dict[str, Any], int]'
_invoke_condition_probe (argv: 'list[str]') -> 'tuple[dict[str, Any], int]'
_invoke_speed_toggle (argv: 'list[str]') -> 'tuple[dict[str, Any], int]'
_invoke_race_route (argv: 'list[str]') -> 'tuple[dict[str, Any], int]'
_invoke_safe_advance (argv: 'list[str]', *, control_driver: 'CooperativeRunnerDriver | None' = None) -> 'tuple[dict[str, Any], int]'
_invoke_one_turn (argv: 'list[str]', *, formal_condition_binding_key: 'str | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, training_parser: 'Any | None' = None) -> 'tuple[dict[str, Any], int]'
_load_json_from_stdout (raw: 'str', label: 'str') -> 'dict[str, Any]'
_print (data: 'dict[str, Any]', *, indent: 'int | None', code: 'int') -> 'int'
""",
    "ug_parent_one_turn_pipeline": """
parse_args (argv: 'list[str] | None' = None) -> 'argparse.Namespace'
_prepare_progressive_scenario (controller: 'ProgressiveRouteController', pages: 'tuple[GrandMastersTrainingPage, ...]', policy_id: 'str', audit_out: 'Path')
_load_progressive_training_pages (sidecar_path: 'Path', *, state_context: 'dict[str, Any]', expected_frame_sha256: 'dict[str, str]') -> 'tuple[GrandMastersTrainingPage, ...]'
main (argv: 'list[str] | None' = None, *, formal_condition_binding_key: 'str | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, training_parser: 'Any | None' = None) -> 'int'
run_pipeline (args: 'argparse.Namespace', *, formal_condition_binding_key: 'str | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, training_parser: 'Any | None' = None, larc_supporter_goal: 'dict[str, Any] | None' = None, larc_friend_outing: 'dict[str, Any] | None' = None, larc_fan_ss_only: 'bool' = False, larc_fan_plan: 'dict[str, Any] | None' = None, larc_pre_action: 'Callable[[Any], dict[str, Any] | None] | None' = None, larc_ss_sieve_pre_action: 'Callable[[dict[str, Any]], dict[str, Any] | None] | None' = None) -> 'tuple[dict[str, Any], int]'
_run_or_reuse_capture (args: 'argparse.Namespace') -> 'dict[str, Any]'
_can_refresh_candidate_capture (args)
_refresh_candidate_capture (args, capture_report, requests)
_inject_same_turn_purchase_marker (args, state_context)
_capture_context_path (capture_report, execution_root)
_restore_refreshed_context (manifest_path, snapshot_path, state_context, paths, *, condition_context=None)
_capture_argv (args: 'argparse.Namespace') -> 'list[str]'
_live_loop_argv (*, args: 'argparse.Namespace', manifest_path: 'Path', execution_root: 'Path', sidecar_path: 'Path', state_context_snapshot_path: 'Path', condition_report_path: 'Path | None', require_explicit_condition_probe: 'bool', training_page_observation_path: 'Path | None' = None, structured_metadata: 'dict[str, Any] | None' = None, perception_reliability_stage: 'dict[str, Any] | None' = None) -> 'list[str]'
_validate_ai_review_source (args: 'argparse.Namespace') -> 'None'
_build_structured_metadata (*, args: 'argparse.Namespace', state_context: 'dict[str, Any]', state_context_paths: 'dict[str, str]', sidecar_path: 'Path', condition_report_path: 'Path | None', scenario_stage: 'dict[str, Any] | None') -> 'dict[str, Any] | None'
_prepare_perception_reliability_artifact (*, args: 'argparse.Namespace', manifest_path: 'Path', execution_root: 'Path', sidecar_path: 'Path', state_context: 'dict[str, Any]', state_context_snapshot_path: 'Path', condition_report_path: 'Path | None', scenario_stage: 'dict[str, Any] | None') -> 'dict[str, Any]'
_validate_state_context_configuration (args: 'argparse.Namespace') -> 'None'
_advisor_source (args: 'argparse.Namespace') -> 'str'
_read_state_context_snapshot (path: 'Path') -> 'dict[str, Any]'
_load_condition_context (args: 'argparse.Namespace', *, required_turn_root: 'Path', formal_condition_binding_key: 'str | None', expected_turn_index: 'int') -> 'dict[str, Any] | None'
_merge_condition_context_into_state_context (state_context: 'dict[str, Any]', condition_context: 'dict[str, Any] | None', *, mode: 'str') -> 'dict[str, Any]'
_prepare_provider_state_context (args: 'argparse.Namespace') -> 'dict[str, Any] | None'
_archive_source_screenshot (source_path: 'Path', archive_path: 'Path') -> 'str | None'
_provider_path_conflict (screenshot_path: 'Path', destinations: 'dict[str, Path]') -> 'str | None'
_same_file_or_resolved_path (left: 'Path', right: 'Path') -> 'bool'
_validate_progressive_scenario_paths (*, session_path: 'Path', audit_path: 'Path', protected_paths: 'dict[str, Path]') -> 'None'
_read_and_validate_provider_wrapper (provider_path: 'Path', screenshot_path: 'Path', provider_report: 'Any') -> 'tuple[dict[str, Any] | None, str | None]'
_canonical_json_equal (left: 'Any', right: 'Any') -> 'bool'
_json_file_canonically_matches (path: 'Path', expected: 'Any') -> 'bool'
_atomic_write_json (path: 'Path', data: 'dict[str, Any]', *, buffered_diagnostic=False) -> 'None'
_sha256_file (path: 'Path') -> 'str'
_validate_live_min_sidecar_confidence (value: 'float') -> 'None'
_record_state_context_paths (manifest_path: 'Path', paths: 'dict[str, str]') -> 'None'
_record_condition_context (manifest_path: 'Path', metadata: 'dict[str, Any]') -> 'None'
_invoke_json_cli (fn: 'Callable[[list[str]], int]', argv: 'list[str]', *, formal_condition_binding_key: 'str | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, frame_safety_analyzer: 'Any | None' = None) -> 'tuple[dict[str, Any], int]'
_parse_stage_stdout_json (raw: 'str') -> 'Any'
_evaluate_sidecar_quality (*, sidecar_path: 'Path', sidecar_report: 'dict[str, Any]', min_confidence: 'float', allow_partial: 'bool' = False) -> 'dict[str, Any]'
_enable_ss_deadline_comparison (args, *, joint_collect=False)
_record_standalone_deadline_action (args, kind, receipt)
_record_standalone_deadline_execution (args, execution)
_blocked_ss_deadline_report (deadline, report=None)
_scanned_ss_unavailable (capture_report, supporter_goal, *, run_id=None, turn=None, full_group_only=False)
_bound_nonfull_ss_entry (unavailable, state, args)
_run_larc_ss_comparison (args, training_parser, capture_report, state, *, collect_only=False)
_bind_larc_strategy18_growth (args, state_context, provider_stage)
_strategy18_preview_facts (preview)
_apply_strategy18_ss_comparison (state, goal, preview, comparison)
_run_larc_ss_comparison_owned (args, training_parser, capture_report, state, *, collect_only, resources)
_optional_ss_observation_failure (report)
_last_ss_comparison (report)
_latest_ss_observation (report, stage, args)
_is_larc_overseas_expedition_period (args) -> 'bool'
_collect_larc_ss_information (args, training_parser, capture_report)
_record_larc_ss_execution (args, training_parser, steps)
_stage_error (stage: 'str', report: 'dict[str, Any]', capture_report: 'dict[str, Any] | None' = None) -> 'dict[str, Any]'
_print (data: 'dict[str, Any]', *, indent: 'int | None', code: 'int') -> 'int'
""",
    "larc_autonomy_race": """
_file_sha256 (path: pathlib.Path | str) -> str
_race_tactic_state_path (run_root: pathlib.Path) -> pathlib.Path
_load_race_tactic_state (run_root: pathlib.Path, run_id: str) -> dict
_save_race_tactic_state (run_root: pathlib.Path, state: dict) -> None
_debut_retry_scope (rows)
_clock_usage (steps)
_live_clock_session (source)
_cumulative_clock_usage (steps, baseline)
_confirmed_result_repeat_resume (saved)
_fan_shortfall_list_resume (saved, last)
_record_fan_list_home_observation (args, report, before, run_root)
_catalog_read_error_resume (saved, last)
_date_change_safety_resume (run_root, saved, last)
_FanReceiptPlanner (goal)
_FanReceiptPlanner.__init__ (self, goal)
_FanReceiptPlanner.plan (self, *args, **kwargs)
_fan_receipt_from_input (run_root, device, goal, step, decision, receipt)
_post_result_unreadable_recheck (result, previous)
_clock_retry_unavailable_recheck (result, policy, *, unresolved)
_race_text_transition (result, *, result_transition_pending=False)
_fixed_race_entry_confirmed (steps)
_confirmed_race_warning_pending (steps, run_root)
_is_niel_warning_context (steps, *, require_named=False)
_restore_larc_exchange_pending (session, steps, run_root)
_stopped_exchange_confirmation_resume (saved, run_root)
_goal_achievement_terminal_text (visible_text: str) -> bool
_completed_live_result_handoff (run_root, saved)
_fresh_race_day_preflight (preflight, *, required_text=None)
_fresh_exchange_preflight (preflight)
_fresh_entry_preflight_safe (preflight, expected_stops)
_dialogue_handoff_owner (run_root, saved)
_niel_hazard_count_from_ready (text, session, reason)
_prepared_race_optional_upgrade (run_root, device, steps, *, readiness_report=None)
_adaptation_reentry_evidence (run_root, saved, report_path, device, turn)
_revalidate_exchange_entry (run_root, saved, session)
_ReceiptADB (adb, record)
_ReceiptADB.__init__ (self, adb, record)
_ReceiptADB.__getattr__ (self, name)
_ReceiptADB.screenshot (self, path)
_ReceiptADB.tap (self, x, y, *, scaled=False)
run_larc_race_route (*, run_root: pathlib.Path, output_dir: pathlib.Path, adb_port: int, max_steps: int = 24, resume: bool = False, fan_goal=None, incomplete_first_arc_turn=None, resume_after_adaptation=None, optional_upgrade_readiness_report=None, new_exchange_after_race=False, safety_analyzer=None, debut_clock_retry=None, first_win_rescue=False, live_source=None, custom_race: dict | None = None)
_run_larc_race_route (*, run_root: pathlib.Path, output_dir: pathlib.Path, adb_port: int, max_steps: int, resume: bool, fan_goal, incomplete_first_arc_turn, resume_after_adaptation, optional_upgrade_readiness_report, new_exchange_after_race, resources, safety_analyzer=None, debut_clock_retry=None, first_win_rescue=False, live_source=None, custom_race: dict | None = None)
""",
}

CLI_FLAGS = {
    "ug_parent_supervised_run": """
        --adb-port --advance-after-final-action --advance-between-turns --advance-confirm-token
        --advance-execute --advance-max-steps --advance-post-wait-freeze-max-frame-diff
        --advance-post-wait-freeze-poll-seconds --advance-post-wait-freeze-stable-frames
        --advance-post-wait-freeze-timeout-seconds --ai-review-command
        --ai-review-command-timeout-seconds --ai-review-json
        --allow-career-end-finish-after-skill-handoff --allow-choose-event --allow-confirm-race
        --allow-enter-race --allow-enter-race-from-main-menu --allow-fan-goal-recommended-race
        --allow-grand-masters-final-race-confirm --allow-leave-race-detail --allow-leave-race-list
        --allow-locked-race-entry --allow-partial-live-sidecar --allow-quick-result
        --allow-result-continue --allow-return-main-menu-from-training --allow-scan-race-list-for-g1
        --allow-select-visible-g1 --allow-skip-race-scene --allow-startup-promo-skip
        --allow-team-formation-confirm --allow-terminal-skill-entry
        --allow-unbound-goal-summary-continue --capture-confirm-token --capture-execute --capture-live
        --career-goal-ledger-json --collect-larc-ss-information --condition-audit-interval
        --condition-probe-confirm-token --condition-probe-policy --condition-triggered-recovery
        --consumed-terminal-handoff --count-race-history-json --count-race-inspection-report
        --count-race-post-training-route-report --count-race-previous-invocation
        --count-race-previous-training-report --count-race-restart-evidence
        --count-race-restart-evidence-sha256 --count-race-resume-report
        --count-race-resume-report-sha256 --count-race-zero-action-report --dashboard-display-subtitle
        --dashboard-display-title --dashboard-run-dir --deepseek-two-run-trial-contract
        --deepseek-two-run-trial-role --enable-explicit-condition-probe --event-choice-between-turns
        --event-choice-confirm-token --event-choice-execute --event-choice-max-steps
        --event-choice-selection --event-formal-generation --execute-training-confirm
        --expected-consumed-terminal-handoff-sha256 --expected-external-terminal-skill-handoff-sha256
        --expected-terminal-skill-lifecycle-root-sha256 --external-terminal-skill-handoff
        --goal-config --help --inspect-current-count-races --inspection-resume-report
        --inspection-resume-report-sha256 --max-training-turns --min-decision-confidence
        --min-live-sidecar-confidence --mode --numeric-blind-fallback --operator-id --output-root
        --post-action-skip-taps --pretty --progressive-frame-trace --progressive-frame-trace-sha256
        --progressive-max-directives --progressive-recovery --progressive-run-id --progressive-session
        --progressive-transition-packet --race-calendar-json --race-plan-json
        --race-route-between-turns --race-route-confirm-token --race-route-execute
        --race-route-max-steps --race-scene-wait-limit --ready-recheck-delay-seconds
        --recover-career-goal-from-main-menu --route-before-first-turn --route-engine
        --route-max-cycles --route-transition-json --run-session-id --run-trainee-authority-json
        --settle-seconds --skip-session-json --speed-toggle-between-turns --speed-toggle-confirm-token
        --speed-toggle-execute --start-screen --start-turn-index --state-context-json
        --state-context-pattern --state-context-provider --structured-advisor-command-arg
        --structured-advisor-invalid-policy --structured-advisor-mode --structured-advisor-model-id
        --structured-advisor-timeout-seconds --structured-advisor-ttl-ms
        --terminal-skill-entry-settle-seconds --terminal-skill-lifecycle-root --training-confirm-token
        --verify-ready-after-advance
    """,
    "ug_parent_one_turn_pipeline": """
        --actual-group-id --adb-port --ai-review-command --ai-review-command-timeout-seconds
        --ai-review-json --allow-partial-live-sidecar --capture-confirm-token --capture-execute
        --capture-live --capture-manifest --collect-larc-ss-information --condition-report-json
        --execute-training-confirm --execution-root --goal-config --help
        --initialize-larc-reward-cycles --joint-collect-only --larc-member-roster-json
        --main-menu-consensus-screenshot-path --main-menu-screenshot-path --max-turns
        --min-decision-confidence --min-live-sidecar-confidence --mode --numeric-blind-fallback
        --operator-id --output-root --post-action-skip-taps --prefer-larc-ss --pretty
        --progressive-route-session --require-explicit-condition-probe --run-dir --run-session-id
        --scenario-audit-out --scenario-policy-id --settle-seconds --sidecar-output-json
        --skip-session-json --source-state-key --start-screen --state-context-json
        --state-context-provider --structured-advisor-command-arg --structured-advisor-invalid-policy
        --structured-advisor-mode --structured-advisor-model-id --structured-advisor-timeout-seconds
        --structured-advisor-ttl-ms --training-confirm-token --training-options-json
        --transition-session-json --turn-index
    """,
    "larc_autonomy_race": """
        --help
    """,
}


@pytest.fixture(scope="module")
def scripts():
    with backend_imports(BACKEND):
        yield {name: importlib.import_module("scripts." + name) for name in SIGNATURES}


@pytest.mark.parametrize("name", SIGNATURES)
def test_original_module_contract(scripts, name):
    module = scripts[name]
    assert Path(module.__file__).resolve() == BACKEND / "scripts" / (name + ".py")
    assert not (set(DEPENDENCIES[name].split()) - vars(module).keys())
    for row in SIGNATURES[name].strip().splitlines():
        path, expected = row.split(" ", 1)
        obj = module
        for part in path.split("."):
            obj = getattr(obj, part)
        if expected == "<opaque>":
            assert issubclass(obj, Exception)
        else:
            assert str(inspect.signature(obj)) == expected, path


@pytest.mark.parametrize("name", SIGNATURES)
def test_cli_help_without_pythonpath(name):
    env = dict(os.environ, PYTHONUTF8="1", COLUMNS="100")
    env.pop("PYTHONPATH", None)
    root = BACKEND.parents[1]
    outputs = []
    for cwd, invocation in (
        (root, [str(Path("pacer/backend/scripts") / (name + ".py"))]),
        (root, ["-m", "pacer.backend.scripts." + name]),
        (BACKEND, ["-m", "scripts." + name]),
    ):
        proc = subprocess.run(
            [sys.executable, *invocation, "--help"], cwd=cwd, env=env,
            capture_output=True, encoding="utf-8", timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        assert "usage: " + name + ".py" in proc.stdout
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1] == outputs[2]
    assert set(re.findall(r"--[a-z][a-z0-9-]*", outputs[0])) == set(CLI_FLAGS[name].split())


def supervised_args(supervisor, root, *options):
    return supervisor.parse_args([
        "--goal-config", "fixture", "--output-root", str(root), "--operator-id", "local",
        "--run-session-id", "fixture", "--state-context-pattern", str(root / "turn_{turn_index}.json"),
        "--max-training-turns", "2", *options,
    ])


def test_supervised_control_stop_after_completed_turn(scripts, tmp_path, monkeypatch):
    supervisor = scripts["ug_parent_supervised_run"]
    args = supervised_args(supervisor, tmp_path)
    for i in (1, 2):
        (tmp_path / f"turn_{i}.json").write_text("{}", encoding="utf-8")
    invoke = Mock(side_effect=[
        ({"is_valid": True, "status": "completed", "stages": {"live_loop": {
            "decision": {"action": "rest"}, "execution": {"performed": True},
        }}}, 0),
        ({"is_valid": True, "status": "control_stopped", "control_boundary": "before_capture"}, 0),
    ])
    monkeypatch.setattr(supervisor, "_prepare_career_race_runtime", lambda args: None)
    monkeypatch.setattr(importlib.import_module("core.training_parser"), "TrainingParser", Mock())
    monkeypatch.setattr(supervisor, "_invoke_one_turn", invoke)
    monkeypatch.setattr(supervisor, "_record_rest_route_receipt", lambda **kw: {"action": "rest"})
    monkeypatch.setattr(supervisor, "_attach_prior_event_context_shadow", lambda **kw: None)
    monkeypatch.setattr(supervisor, "_record_turn_truth_capture", lambda *args: None)
    report, code = supervisor.run_supervised(args)
    assert code == 0
    assert report["status"] == "control_stopped"
    assert report["stop_reason"] == "control_stopped"
    assert report["control_boundary"] == "before_capture"
    assert report["completed_action_turns"] == report["completed_training_turns"] == 1
    assert report["remaining_action_turns"] == 1
    assert [row["turn_index"] for row in report["turn_reports"]] == [1, 2]
    assert report["turn_reports"][0]["rest_route_receipt"] == {"action": "rest"}


def test_route_retries_with_one_shot_bootstrap(scripts, tmp_path, monkeypatch):
    supervisor = scripts["ug_parent_supervised_run"]
    args = supervised_args(supervisor, tmp_path, "--allow-career-end-finish-after-skill-handoff")
    child = Mock(side_effect=[
        ({"is_valid": True, "stop_reason": "max_steps_reached", "performed_steps": 1}, 0),
        ({"is_valid": True, "stop_reason": "ready_main_menu"}, 0),
    ])
    monkeypatch.setattr(supervisor, "_invoke_safe_advance", child)
    report = {}
    result = supervisor._route_between_turns(
        args, tmp_path, report, bootstrap_state="modal", transition_resync=True,
        consumed_terminal_binding={"external_terminal_skill_expected_remaining_points": 40},
    )
    assert result == (True, "ready_main_menu", 0)
    first, second = [call.args[0] for call in child.call_args_list]
    assert "modal" in first and "modal" not in second
    assert "40" in first and "40" not in second
    assert [step["kind"] for step in report["route_steps"]] == ["advance", "advance"]


def test_pipeline_capture_sieve_preserves_evidence_and_timing(scripts, tmp_path, monkeypatch):
    pipeline = scripts["ug_parent_one_turn_pipeline"]
    args = pipeline.parse_args([
        "--goal-config", "fixture", "--output-root", str(tmp_path), "--actual-group-id", "g",
        "--run-session-id", "fixture", "--turn-index", "2", "--source-state-key", "turn2",
        "--operator-id", "local", "--state-context-json", "state.json",
        "--run-dir", str(tmp_path / "decision"), "--max-turns", "1",
    ])
    capture = {"is_valid": True, "source": "fixture"}
    sieve = Mock(return_value={"score": 3})
    monkeypatch.setattr(pipeline, "_run_or_reuse_capture", lambda args: capture)
    report, code = pipeline.run_pipeline(args, larc_ss_sieve_pre_action=sieve)
    sieve.assert_called_once_with(capture)
    timing = report.pop("pipeline_timing")
    assert code == 0 and report == {
        "is_valid": True, "status": "ss_sieve_return_home", "turn_consumed": False,
        "ss_sieve_evidence": {"score": 3}, "stages": {"capture": capture},
    }
    assert {k: v["calls"] for k, v in timing["stages"].items()} == {"main_menu_state": 1, "capture": 1}


def test_reused_capture_reaches_decision_with_same_context(scripts, tmp_path, monkeypatch):
    pipeline = scripts["ug_parent_one_turn_pipeline"]
    manifest = tmp_path / "manifest.json"
    snapshot = tmp_path / "state_context.json"
    options = tmp_path / "options.json"
    for artifact in (manifest, snapshot, options):
        artifact.write_text("{}", encoding="utf-8")
    args = pipeline.parse_args([
        "--goal-config", "fixture", "--actual-group-id", "g", "--source-state-key", "turn2",
        "--run-session-id", "fixture", "--turn-index", "2", "--operator-id", "local",
        "--state-context-json", str(snapshot), "--capture-manifest", str(manifest),
        "--execution-root", str(tmp_path), "--training-options-json", str(options),
        "--run-dir", str(tmp_path / "decision"), "--max-turns", "1",
    ])
    frame = object()
    read_stats = Mock(return_value={"speed": 300})

    def observe(**inputs):
        assert inputs["reader"](frame) == {"speed": 300}
        assert inputs["manifest_path"] == manifest and inputs["main_menu_context"] == {}
        inputs["output_path"].write_text("{}", encoding="utf-8")
        return {"is_valid": True, "consensus_complete": True}

    decide = Mock(return_value=({"is_valid": True, "status": "completed"}, 0))
    monkeypatch.setattr(pipeline, "load_goal_config", lambda path: SimpleNamespace())
    monkeypatch.setattr(pipeline, "read_training_current_stats", read_stats)
    monkeypatch.setattr(pipeline, "build_training_page_observation", observe)
    monkeypatch.setattr(pipeline, "_prepare_perception_reliability_artifact", lambda **kw: {"status": "unavailable"})
    monkeypatch.setattr(pipeline, "_invoke_json_cli", decide)
    report, code = pipeline.run_pipeline(args)
    assert code == 0 and report["status"] == "completed"
    read_stats.assert_called_once_with(frame)
    decide.assert_called_once()
    child, argv = decide.call_args.args
    assert child is pipeline.live_loop_main and str(options) in argv and str(snapshot) in argv
    evidence = json.loads(manifest.read_text(encoding="utf-8"))["state_context"]
    assert evidence["source_sha256"] == evidence["snapshot_sha256"] == report["artifacts"]["state_context_snapshot_sha256"]
    assert report["stages"]["capture"]["source"] == "existing_capture"


@pytest.mark.parametrize("invalid_style", [False, True])
def test_race_checkpoint_and_early_exit(scripts, tmp_path, monkeypatch, invalid_style):
    race = scripts["larc_autonomy_race"]
    run_root = tmp_path / "fixture"
    session = run_root / "session"
    session.mkdir(parents=True)
    (run_root / "progress.json").write_text(json.dumps({
        "run_session_id": "fixture", "device": "127.0.0.1:7777", "next_turn": 2,
    }), encoding="utf-8")
    owner = race.RouteTransitionSession.new("fixture")
    owner.observe("main_menu", source_sha256="a" * 64, resync=True)
    owner.save(session / "transition_session.json")
    race.RunSkipSession.new("fixture").save(session / "skip_session.json")
    goal = SimpleNamespace(scenario="larc", race_retry=None, larc_policy={}, execution=SimpleNamespace(allow_race=True))
    monkeypatch.setattr(race, "load_goal_config", lambda path: goal)
    monkeypatch.setattr(race, "advance", lambda args: ({"is_valid": True, "stop_reason": "race_day_main_menu"}, 0))
    monkeypatch.setattr(race, "_settle_race_day_owner_preflight", lambda *args: None)
    monkeypatch.setattr(importlib.import_module("core.native_capture_adb"), "native_instance_id", lambda port: None)
    monkeypatch.setattr(importlib.import_module("core.cut_portable_runtime"), "portable_root", lambda: None)
    monkeypatch.setattr(race, "ADB", Mock())
    executor = Mock()
    executor.run_once.return_value = {"performed": False, "reason": "fixture_stop"}
    monkeypatch.setattr(race, "RaceRouteExecutor", lambda **kw: executor)
    if invalid_style:
        policy = run_root / "skill_policy"
        policy.mkdir()
        (policy / "race_build_context.json").write_text('{"race_profile": {"style": "bad"}}', encoding="utf-8")
    output = run_root / "attempt"
    report, code = race.run_larc_race_route(run_root=run_root, output_dir=output, adb_port=7777)
    assert code == 2
    assert report == json.loads((output / "report.json").read_text(encoding="utf-8"))
    if invalid_style:
        executor.run_once.assert_not_called()
        assert report["stop_reason"] == "race_tactic_style_invalid"
        assert not (output / "checkpoint.json").exists()
    else:
        executor.run_once.assert_called_once()
        assert report["stop_reason"] == "fixture_stop"
        assert report["performed_steps"] == 0
        checkpoint = json.loads((output / "checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint == json.loads((session / "larc_race_checkpoint.json").read_text(encoding="utf-8"))
        assert checkpoint["steps"] == report["step_reports"]
        assert checkpoint["status"] == "stopped" and checkpoint["stop_reason"] == "fixture_stop"

