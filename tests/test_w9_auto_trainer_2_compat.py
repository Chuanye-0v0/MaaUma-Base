"""Facade contracts captured on 4cc8bf6 before the Wave 9-B extraction."""
import importlib
import inspect
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
PACKAGE = "core.auto_trainer."


SIGNATURES = {
    "racing.handlers.entry_and_list": """\
class EntryAndListHandlerMixin ()
EntryAndListHandlerMixin._race_day_main_menu_decision (self, img: 'np.ndarray', policy: 'RaceRoutePolicy', evidence: 'dict[str, Any]', *, scenario_final: 'bool' = False) -> 'dict[str, Any]'
static EntryAndListHandlerMixin._looks_like_race_day_main_menu_action_layout (img: 'np.ndarray') -> 'bool'
static EntryAndListHandlerMixin._selected_race_card_evidence (img: 'np.ndarray') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._looks_like_race_list_postcondition (img: 'np.ndarray', visible_text: 'str | None' = None) -> 'bool'
static EntryAndListHandlerMixin._visible_g1_race_candidate (img: 'np.ndarray') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._race_list_viewport_sha256 (img: 'np.ndarray') -> 'str'
EntryAndListHandlerMixin._fan_goal_shortfall_candidate_evidence (self, img: 'np.ndarray', selected_race: 'dict[str, Any] | None') -> 'tuple[bool, dict[str, Any] | None]'
static EntryAndListHandlerMixin._fan_shortfall_card_grade (hsv: 'np.ndarray', row_top: 'float') -> 'str'
static EntryAndListHandlerMixin._surface_star_icon_evidence (img: 'np.ndarray', star_box: 'tuple[int, int, int, int]') -> 'dict[str, Any] | None'
EntryAndListHandlerMixin._fan_goal_recommended_race_evidence (self, evidence: 'dict[str, Any]', img: 'np.ndarray') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._positive_rewards (text: 'str') -> 'list[int]'
static EntryAndListHandlerMixin._localized_fan_goal_texts (img: 'np.ndarray') -> 'tuple[str, str]'
static EntryAndListHandlerMixin._has_pending_target_race (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'bool'
static EntryAndListHandlerMixin._pending_scenario_final_race (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._pending_fan_goal_recommendation (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._pending_fan_goal_shortfall_selected (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
EntryAndListHandlerMixin._fan_goal_shortfall_confirmation (self, evidence: 'dict[str, Any]', pending: 'dict[str, Any] | None', img: 'np.ndarray | None') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._pending_wbc_hub_race (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._pending_gur_race (session: 'RaceRouteSession | None', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._wbc_race_confirmation (evidence: 'dict[str, Any]', img: 'np.ndarray | None' = None) -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._race_confirm_cancel_point (evidence: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int]'
static EntryAndListHandlerMixin._grand_masters_final_selected_list (evidence: 'dict[str, Any]', img: 'np.ndarray') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._grand_masters_final_confirmation (evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
static EntryAndListHandlerMixin._target_race_confirm_tap (state: 'str', button: 'tuple[int, int]', evidence: 'dict[str, Any]') -> 'dict[str, Any]'
""",
    "main_menu_state_provider": """\
provide_main_menu_state (source_png_path: 'str | Path', output_path: 'str | Path', *, turn_index: 'int', scenario: 'str | None' = 'grand_masters', tracker: 'Any | None' = None, consensus_png_paths: 'list[str | Path] | tuple[str | Path, ...] | None' = None, race_calendar: 'RaceCalendar | None' = None) -> 'dict[str, Any]'
_analyze_for_scenario (png_bytes: 'bytes', scenario: 'str | None') -> 'dict[str, Any]'
_read_goal_achieved_marker (png_bytes: 'bytes', calendar_anchor: 'dict[str, Any]') -> 'dict[str, Any]'
_calendar_foreground_date (image: 'np.ndarray')
_read_main_menu_header (png_bytes: 'bytes', atomic_observation: 'dict[str, Any]', *, require_remaining: 'bool', date_line_only: 'bool' = False) -> 'dict[str, Any]'
read_main_menu_date (png_bytes: 'bytes', observation: 'dict[str, Any]', *, allow_pre_debut: 'bool' = False) -> 'dict[str, Any]'
_parse_header_date_value (text: 'str') -> 'dict[str, Any] | None'
_match_main_menu_fan_goal (goal_text: 'object') -> 'dict[str, object] | None'
_build_career_calendar_anchor (png_bytes: 'bytes', atomic_observation: 'dict[str, Any]', calendar: 'RaceCalendar') -> 'dict[str, Any]'
_paths_conflict (source: 'Path', destination: 'Path') -> 'bool'
_apply_ready_main_menu_consensus (*, source_path: 'Path', source_sha256: 'str', observation: 'dict[str, Any]', consensus_png_paths: 'list[str | Path] | tuple[str | Path, ...] | None', scenario: 'str | None' = 'grand_masters') -> 'tuple[dict[str, Any], dict[str, Any] | None]'
_reject_consensus (observation: 'dict[str, Any]', sources: 'list[dict[str, str]]', reason: 'str') -> 'tuple[dict[str, Any], dict[str, Any]]'
_ready_main_menu_layout (observation: 'dict[str, Any]') -> 'dict[str, Any] | None'
_verified_remaining_turns (observation: 'dict[str, Any]') -> 'int | None'
_field_is_high_confidence (field: 'Any') -> 'bool'
_values_match (left: 'Any', right: 'Any') -> 'bool'
_build_report (*, source_path: 'Path', png_bytes: 'bytes', actual_sha256: 'str', observation: 'dict[str, Any]', turn_index: 'int', scenario: 'str | None', tracker_observation: 'dict[str, Any] | None', consensus: 'dict[str, Any] | None') -> 'dict[str, Any]'
main_menu_navigation_check (observation: 'dict[str, Any]', image: 'np.ndarray | None', *, scenario: 'str | None') -> 'dict[str, Any]'
_normalized_fields (fields: 'Any') -> 'dict[str, Any]'
_normalize_target_field (field: 'dict[str, Any]') -> 'None'
_json_safe_target_string (value: 'Any') -> 'bool'
_confidence_is_valid (value: 'Any') -> 'bool'
_normalize_confidence (value: 'Any') -> 'float | None'
_confidence_label (value: 'Any') -> 'str'
_project_state_context (fields: 'dict[str, Any]', turn_index: 'int', scenario: 'str | None') -> 'dict[str, Any]'
_verified_target_text (field: 'dict[str, Any] | None') -> 'str | None'
_target_field_metadata (field: 'dict[str, Any] | None') -> 'dict[str, Any]'
_target_confidence (field: 'dict[str, Any] | None', target_text: 'str | None') -> 'float'
_field_metadata (field: 'dict[str, Any] | None') -> 'dict[str, Any]'
_runner_field_metadata (turn_index: 'int') -> 'dict[str, Any]'
_optional_value (field: 'dict[str, Any] | None') -> 'Any'
_mood_value (field: 'dict[str, Any] | None') -> 'str'
_mood_risk (field: 'dict[str, Any] | None') -> 'str | None'
_vitality_percent (field: 'dict[str, Any] | None') -> 'float | None'
_fragment_state (fragment_count: 'Any') -> 'str'
_atomic_write_json (destination: 'Path', report: 'dict[str, Any]') -> 'None'
_serialize_report (report: 'dict[str, Any]') -> 'bytes'
_write_temp_json (destination: 'Path', payload: 'bytes') -> 'Path'
_fsync_parent_directory (parent: 'Path') -> 'None'
""",
    "career_review_export": """\
_clean (value, depth=0)
_pick (value, *fields)
_read (path, issues=None)
_owned_file (path, run)
_read_run (path, run, issues=None, *, check_run=True)
_ordinary_metadata (run, progress)
_cut_origin_view (run, metadata)
_review_source (run, progress)
_diagnostic_owned (run)
review_feedback_image (run)
_review_diagnostic (run)
_stats (value)
_state (value)
_participant (value)
_diagnostic_pick (value, *fields)
_diagnostic_stats (value)
_diagnostic_route (value)
_stateful_diagnostic (value)
_close_training_diagnostic (value)
_wisdom_reserve_diagnostic (value)
_recovery_policy_diagnostic (value)
_purchase_coupling_diagnostic (value)
_focused_procurement_diagnostic (value)
_ss_cycle_diagnostic (value)
_departure18_diagnostic (value)
_strategy_identity (goal)
_joint192_low_diagnostic (value)
_career_joint_diagnostic (value)
_segment_summary (value)
_score (value)
_ss_review (value, snapshot)
_training (value)
_ai_review (run)
_information_review (value)
_local_reference (value, run)
_review_status (run, attempt, *, mode='cut')
_review_record (base, run, progress, config, attempt, *, mode, index=None, started=None)
list_career_reviews (root, *, mode=None)
checked_review_run (root, identifier)
build_career_review (run_root, *, package_root=None)
_build_career_review (run_root, *, package_root=None)
export_career_review (root, identifier)
_export_career_review (root, identifier)
""",
    "perception_reliability": """\
_is_sha256 (value: 'object') -> 'bool'
_is_token (value: 'object') -> 'bool'
_is_json_scalar (value: 'object') -> 'bool'
_has_exact_string_keys (value: 'object', expected: 'frozenset[str]') -> 'bool'
_closed_reasons (value: 'object') -> 'tuple[str, ...] | None'
_expected_value_type (path: 'object') -> 'str | None'
_value_matches_type (value: 'object', value_type: 'str') -> 'bool'
_json_object_without_duplicates (pairs)
class _GateAuthorization (gate_id: 'str', evidence_schema: 'str', value_type: 'str', verdict: 'str') -> None
class GateAuthorizationRegistry ()
GateAuthorizationRegistry._entry (self, path: 'object') -> '_GateAuthorization | None'
GateAuthorizationRegistry.recognizes_contract (self, path: 'object', *, gate_id: 'object', evidence_schema: 'object') -> 'bool'
GateAuthorizationRegistry.recognizes (self, path: 'object', *, gate_id: 'object', evidence_schema: 'object', value: 'object') -> 'bool'
GateAuthorizationRegistry.authorizes (self, path: 'object', *, gate_id: 'object', evidence_schema: 'object', value: 'object') -> 'bool'
_new_gate_registry (*, manifest_id: 'str', manifest_sha256: 'str', is_valid: 'bool', is_production_trusted: 'bool', errors: 'tuple[str, ...]', authorizations: 'Mapping[str, _GateAuthorization]') -> 'GateAuthorizationRegistry'
_invalid_gate_registry (reason: 'str', *, manifest_id: 'object', manifest_sha256: 'object') -> 'GateAuthorizationRegistry'
_load_gate_authorization_registry_from_pinned_bytes (manifest_bytes: 'object', *, expected_manifest_id: 'str', expected_manifest_sha256: 'str', production_trusted: 'bool') -> 'GateAuthorizationRegistry'
load_trusted_gate_authorization_registry (manifest_bytes: 'object') -> 'GateAuthorizationRegistry'
load_trusted_gate_authorization_registry_from_workspace (workspace_root: 'object') -> 'GateAuthorizationRegistry'
class FieldObservation ()
_new_field_observation (*, path: 'str', status: 'FieldStatus', value: 'JsonScalar', turn_id: 'str', source_frame_sha256: 'str', evidence_schema: 'str', gate_id: 'str', reasons: 'tuple[str, ...]') -> 'FieldObservation'
_unknown_field (*, path: 'object', turn_id: 'object', source_frame_sha256: 'object', reason: 'object') -> 'FieldObservation'
_parse_field_observation (value: 'object', *, expected_path: 'str', expected_turn_id: 'str', expected_source_frame_sha256: 'str', gate_registry: 'GateAuthorizationRegistry') -> 'FieldObservation'
class DecisionFieldObservation ()
_decision_field (observation: 'FieldObservation') -> 'DecisionFieldObservation'
class _TrainingTabReliability (source_frame_sha256: 'str', fields: 'Mapping[str, FieldObservation]') -> None
class PerceptionReliabilityBundle ()
PerceptionReliabilityBundle._authority_matches (self, authority: 'object') -> 'bool'
PerceptionReliabilityBundle._audit_training_field (self, tab: 'object', field: 'object', *, authority: 'TurnAuthorityBundle', expected_turn_id: 'object', expected_source_frame_sha256: 'object') -> 'FieldObservation'
_new_bundle (*, run_session_id: 'str', generation: 'int', global_action_turn: 'int', turn_id: 'str', authority_bundle_sha256: 'str', training_packet_sha256: 'str', gate_manifest_id: 'str', gate_manifest_sha256: 'str', is_schema_valid: 'bool', is_decision_eligible: 'bool', invalid_tabs: 'tuple[str, ...]', errors: 'tuple[str, ...]', training: 'Mapping[str, _TrainingTabReliability]') -> 'PerceptionReliabilityBundle'
_invalid_bundle (expected_turn_id: 'object', reason: 'str', *, authority: 'TurnAuthorityBundle | None' = None, gate_registry: 'GateAuthorizationRegistry | None' = None) -> 'PerceptionReliabilityBundle'
load_perception_reliability_bundle (value: 'object', *, authority: 'TurnAuthorityBundle', expected_turn_id: 'str', expected_frame_sha256_by_tab: 'Mapping[str, str]', gate_registry: 'GateAuthorizationRegistry') -> 'PerceptionReliabilityBundle'
class PerceptionDecisionView ()
property PerceptionDecisionView.is_schema_valid (self) -> 'bool'
property PerceptionDecisionView.is_decision_eligible (self) -> 'bool'
property PerceptionDecisionView.errors (self) -> 'tuple[str, ...]'
PerceptionDecisionView.training_field (self, tab: 'str', field: 'str', *, authority: 'TurnAuthorityBundle', expected_turn_id: 'str', expected_source_frame_sha256: 'str') -> 'DecisionFieldObservation'
build_perception_decision_view (bundle: 'object') -> 'PerceptionDecisionView'
class PerceptionAuditProjection ()
PerceptionAuditProjection.training_field (self, tab: 'str', field: 'str', *, authority: 'TurnAuthorityBundle', expected_turn_id: 'str', expected_source_frame_sha256: 'str') -> 'FieldObservation'
build_perception_audit_projection (bundle: 'object') -> 'PerceptionAuditProjection'
""",
    "pacer_storage": """\
_io (path)
_glob (path, pattern)
_rglob (path, pattern)
_read (path)
_read_token (path)
_linked (path)
_token (path)
_owned_path (path, owner, managed)
_refs (value, base, run)
_closed (run, endpoint)
_pending (run)
_lease_free (workspace, endpoint)
_manual_closed (run, endpoint, workspace)
record_retention (run, endpoint, mode)
_store (path, value, owner)
_retention_mode (run, endpoint)
_keep (run, endpoint)
_rotate (items, after, key)
_history_skip (report, reason)
_receipt_digest (receipt)
_review_owned (record_path, run, row, receipt, cache)
_consumed_scopes (run, segment, output, row, receipt, review_cache=None)
_consumed_histories (run, endpoint, deadline, report, after)
_failure_copies (run, endpoint)
_units (runs, report, deadline, only_run=None, after_root='', attempt_after=None, segment_after=None)
_relative (value)
_scan_directory (value)
_valid_walk (walk)
_frames (run, walk, report, deadline, extensions=None)
_lock (path)
_maintain_images (workspace, *, now=None, dry_run=False, max_seconds=2.0, max_files=20000, min_interval=3600, _completed_run=None)
_storage_leaf (filename)
_json_idle (workspace, shared_backend, endpoint)
_json_runs (runs, report, deadline, after, attempt_after)
_maintain_json (workspace, *, shared_backend, now=None, dry_run=False, max_seconds=2.0, max_files=20000, min_interval=3600)
read_access_for_run (run_root, *, max_wait_seconds=10.0)
prune_completed_attempt (attempt_root, *, outcome='completed', dry_run=False)
maintain (workspace, *, now=None, dry_run=False, max_seconds=2.0, max_files=20000, min_interval=3600, _completed_run=None, json_only=False, shared_backend=None, background_json=False, exclude_run=None, exclude_batch=None, runtime_owner=None)
""",
    "larc_purchase_v3": """\
_route_income_at (day, branch, share)
_cost (slot, level)
_identity (state)
_first_arc_french_budgets (levels, points)
_language (levels, points, now, *, balance_resources=False, arc1_ap_credit=0)
_stage_funding (now, points, levels, current_income, share, *, focused=False)
first_arc_language_reserve_decision (state, goal, levels, points, now, *, balance_resources=False)
_diagnostic (state, period, levels, points, *, balance_resources=False, goal=None)
_deck_upgrade_context (state, goal, period, support_profile)
_facility_value (global_values, upgraded_values, tabs, counts)
_main_pt_exception (row, levels, revised, deck_prior)
_utility_model (state, goal, levels, days, *, deck_prior=None)
_same_day_upgrades (owned, cash, day, *, multiple=False)
_imminent_training_income_credit (candidate, income)
_route (now, points, original, days, utility, *, initial, initial_cost, current_income, share, branch, phases, allow_language_deferral=False, balance_resources=False, focused_first_cycle=False, same_day_purchases=False, allow_power_deferral=False, keep_first_arc_cash_route=False)
_routes (now, points, levels, days, utility, *, initial, initial_cost, current_income, failure, share, phases, allow_language_deferral=False, balance_resources=False, focused_first_cycle=False, same_day_purchases=False, allow_power_deferral=False)
_value (routes)
_representative (routes)
_route_deadline_shortfalls (routes, *, friendship_due)
_route_deadline_benefit (waiting, after, *, friendship_due)
_targeted_language_rows (rows, observation, now, base_rows)
_early_pt_candidates (eligible)
_friendship_timing (routes, already_owned=False)
_focused_trace (considered, plan, now, points, levels, days, waits, selected)
recommend (observation, period, state, goal, legacy, *, support_profile=None, race_day=False)
_recommend_before_career (observation, period, state, goal, legacy, *, support_profile=None, race_day=False)
_recommend_before_joint192_low (observation, period, state, goal, legacy, *, support_profile=None, race_day=False, _joint=None)
""",
}

IMPORTS = {
    "racing.handlers.entry_and_list": {
        "__future__": "annotations",
        "": "hashlib re tempfile time cv2 numpy=np",
        "dataclasses": "dataclass replace",
        "pathlib": "Path",
        "typing": "Any Callable",
        "core.frame_io": "read_image_with_retry",
        "core.auto_trainer.action_table": "ActionTable",
        "core.auto_trainer.career_goal_perception": "is_goal_achievement_title",
        "core.auto_trainer.larc_pages": "LARC_SYSTEM_GOAL_IDS annotate_larc_race_page larc_race_transition_kind plan_larc_explanation",
        "core.auto_trainer.frame_safety": "FormalActionSafetyGate",
        "core.auto_trainer.runtime_control": "reobserving_step controlled_sleep",
        "core.auto_trainer.race_clock_retry": "_ordinary_result_blocked retry_prompt_visible",
        "core.auto_trainer.route_handoff": "handoff is_route_handoff",
        ".._compat": "FrameSafetyAnalyzer LocalRapidOCRScreenTextReader Perception RaceRouteExecutor RaceRoutePlanner SafeAdvancePlanner TrainingMenuPrechecker _current_clock_retry analyze_screen_text classify_landscape_race_screen fuse_perception_with_text match_main_menu_named_goal rr_attr",
        "..models": "RACE_ENTRY_POST_OBSERVATION_RETRIES RACE_LIST_GRADE_REOBSERVATION_RETRIES RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS RACE_ROUTE_CONFIRM_TOKEN RACE_SCENE_WAIT_REASONS RESULT_TRANSITION_RECAPTURE_DELAY_SECONDS RESULT_TRANSITION_RECAPTURE_LIMIT SUPPORTED_RACE_ROUTE_SCREEN_SIZES RaceRoutePolicy RaceRouteSession _RACE_ACCOUNT_CONFLICT_TEXT is_race_scene_wait_result larc_exchange_entry_released",
    },
    "main_menu_state_provider": {
        "__future__": "annotations",
        "": "copy hashlib json math os re tempfile cv2 numpy=np",
        "pathlib": "Path",
        "typing": "Any",
        "core.main_menu_state": "HIGH_CONFIDENCE OPTIONAL_DECISION_FIELDS REQUIRED_FOR_NUMERIC_STATE SUPPORTED_SIZES analyze_main_menu_state field_confidence_accepted _is_valid_for_training _normalize_main_menu_image _numeric_fields_complete",
        "core.auto_trainer.career_goal_perception": "_GOAL_REGION_READER=_CALENDAR_REGION_READER match_main_menu_count_goal match_main_menu_named_goal",
        "core.auto_trainer.race_calendar": "RaceCalendar career_global_turn",
    },
    "career_review_export": {
        "datetime": "datetime timezone",
        "": "json math re uuid",
        "pathlib": "Path",
        "zipfile": "ZIP_DEFLATED ZipFile",
    },
    "perception_reliability": {
        "__future__": "annotations",
        "": "hashlib json math re",
        "dataclasses": "dataclass",
        "pathlib": "Path",
        "types": "MappingProxyType",
        "typing": "Literal Mapping",
        "core.auto_trainer.career_supervisor_turn": "TurnAuthorityBundle",
    },
    "pacer_storage": {
        "": "json hashlib logging os re stat time threading uuid",
        "contextvars": "ContextVar",
        "contextlib": "contextmanager",
        "pathlib": "Path",
    },
    "larc_purchase_v3": {
        "functools": "lru_cache",
        "statistics": "mean",
        "core.auto_trainer.larc_adaptation": "LEVEL_TWO_COSTS GROWTH_PHASE_SLOTS TRAINING_PHASE_SLOTS build_adaptation_plan",
        "core.auto_trainer.larc_adaptation_schedule": "UNLOCK_DAYS income_at mandatory_due training_share canonical_training_share",
        "core.auto_trainer.larc_calendar": "free_action_days period_at period_ordinal is_overseas",
        "core.auto_trainer.rejection_policy": "is_hard_rejected",
        "core.auto_trainer.larc_adaptation_strategy": "_best_purchase _improves_purchase_deadline _purchase_beats_wait",
        "core.auto_trainer.thresholds": "SCORE_TIE_EPSILON",
    },
}

CONSTANTS = {
    ('main_menu_state_provider', 'SCHEMA_VERSION'): 'main_menu_state_context.v1',
    ('main_menu_state_provider', 'TARGET_IDS'): {'参加初级新人战': 'participate_in_debut_race'},
    ('career_review_export', 'TABS'): ('speed', 'stamina', 'power', 'guts', 'wisdom'),
    ('perception_reliability', 'TRUSTED_GATE_MANIFEST_SHA256'): '451d48629ca02f8a20e612f3287ba004cfc83a89f518cc5e74f69e3a87d95eaa',
    ('perception_reliability', '__all__'): ['BUNDLE_SCHEMA_VERSION', 'GATE_AUTHORIZATION_SCHEMA_VERSION', 'DecisionFieldObservation', 'FieldObservation', 'GateAuthorizationRegistry', 'PerceptionAuditProjection', 'PerceptionDecisionView', 'PerceptionReliabilityBundle', 'TRAINING_TABS', 'build_perception_audit_projection', 'build_perception_decision_view', 'load_perception_reliability_bundle', 'load_trusted_gate_authorization_registry', 'load_trusted_gate_authorization_registry_from_workspace'],
    ('pacer_storage', 'ORDINARY_RETENTION_SECONDS'): 14400,
    ('pacer_storage', 'FAILURE_RETENTION_SECONDS'): 43200,
    ('pacer_storage', 'LOG_COMPRESSION_VERSION'): 1,
    ('larc_purchase_v3', 'VERSION'): 'larc_purchase_plan.v3',
    ('larc_purchase_v3', 'BEAM'): 12,
}


@pytest.mark.parametrize("name", SIGNATURES)
def test_original_bindings_and_signatures(name):
    with backend_imports(BACKEND):
        module = importlib.import_module(PACKAGE + name)
        for source, bindings in IMPORTS[name].items():
            for binding in bindings.split():
                original, _, alias = binding.partition("=")
                if source:
                    dependency = importlib.import_module(source, module.__package__)
                    expected = getattr(dependency, original)
                else:
                    expected = importlib.import_module(original)
                assert getattr(module, alias or original) is expected
        for (owner, key), value in CONSTANTS.items():
            if name == owner:
                assert getattr(module, key) == value
        for row in SIGNATURES[name].splitlines():
            key, signature = row.split(" (", 1)
            kind, _, key = key.rpartition(" ")
            cls, _, member = key.rpartition(".")
            owner = getattr(module, cls) if cls else module
            obj = vars(owner)[member]
            if kind == "static":
                assert isinstance(obj, staticmethod)
                obj = obj.__func__
            elif kind == "property":
                assert isinstance(obj, property)
                obj = obj.fget
            elif kind == "class":
                assert inspect.isclass(obj)
            assert obj.__module__ == module.__name__
            assert obj.__qualname__ == key
            assert str(inspect.signature(obj)) == "(" + signature, key


def test_race_card_uses_patched_facade_after_detach(monkeypatch):
    with backend_imports(BACKEND):
        entry = importlib.import_module(PACKAGE + "racing.handlers.entry_and_list")
    image = entry.np.arange(200, dtype=entry.np.uint8).reshape(20, 10)
    digest = Mock()
    digest.return_value.hexdigest.return_value = "patched"
    monkeypatch.setattr(entry, "hashlib", SimpleNamespace(sha256=digest))
    mixin = entry.EntryAndListHandlerMixin()
    assert mixin._race_list_viewport_sha256(image) == "patched"
    digest.assert_called_once_with(image[10:16, 1:9].tobytes())
    mixin._fan_shortfall_regions_reader = Mock()
    mixin._fan_shortfall_regions_reader.read_regions.return_value = []
    assert mixin._fan_goal_shortfall_candidate_evidence(image, None) == (True, None)
    assert mixin._fan_goal_shortfall_candidate_evidence(image.T, None) == (False, None)


def test_menu_conflict_fallback_and_atomic_cleanup(tmp_path, monkeypatch):
    with backend_imports(BACKEND):
        menu = importlib.import_module(PACKAGE + "main_menu_state_provider")
    target = tmp_path / "state.json"
    target.write_bytes(b"previous")
    monkeypatch.setattr(menu.os.path, "samefile", Mock(side_effect=OSError("unavailable")))
    assert menu._paths_conflict(target, target)
    monkeypatch.setattr(menu, "os", SimpleNamespace(
        fsync=menu.os.fsync, replace=Mock(side_effect=OSError("busy"))
    ))
    with pytest.raises(menu.MainMenuStateProviderError, match="replace_failed"):
        menu._atomic_write_json(target, {"turn": 7})
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_review_preserves_partial_decisions_and_timestamp_fallback(tmp_path, monkeypatch):
    with backend_imports(BACKEND):
        review = importlib.import_module(PACKAGE + "career_review_export")
    run = tmp_path / "larc_panel_261203_123456_1"
    (run / "session").mkdir(parents=True)
    (run / "session/ai_decisions.jsonl").write_text(
        '{"node":"train","request":{"run_id":"' + run.name + '","context":{"turn":8}},'
        '"result":{"reason":"ready"}}\n{}\n', encoding="utf8"
    )
    settings = Mock(return_value={"run_id": run.name, "options": {"mode": "local"}})
    monkeypatch.setattr(review, "_read_run", settings)
    assert review._ai_review(run)["decisions"] == [{"node": "train", "turn": 8, "reason": "ready"}]
    settings.assert_called_once_with(run / "session/ai_decision.json", run)
    assert review._review_record(tmp_path, run, {}, {}, {}, mode="career", started="bad")["started_at"] is None
    compact = tmp_path / "larc_panel_261203123456_1"
    record = review._review_record(tmp_path, compact, {}, {}, {}, mode="career", started="bad")
    assert record["started_at"] == "2026-12-03T12:34:56"


def test_reliability_preserves_invalid_authority_and_live_type_checks(monkeypatch):
    with backend_imports(BACKEND):
        reliability = importlib.import_module(PACKAGE + "perception_reliability")
    kwargs = dict(authority=None, expected_turn_id="turn-1", expected_frame_sha256_by_tab={}, gate_registry=None)
    bundle = reliability.load_perception_reliability_bundle({}, **kwargs)
    assert type(bundle) is reliability.PerceptionReliabilityBundle
    assert (bundle.is_schema_valid, bundle.is_decision_eligible, bundle.errors) == (False, False, ("authority_invalid",))
    unavailable = Mock(return_value=object())
    monkeypatch.setattr(reliability, "_invalid_bundle", unavailable)
    assert reliability.load_perception_reliability_bundle({}, **kwargs) is unavailable.return_value
    unavailable.assert_called_once_with("turn-1", "authority_invalid")


def test_standalone_storage_housekeeping(tmp_path, monkeypatch):
    # The base desktop compiles this file directly with its own backend on sys.path.
    from importlib.util import module_from_spec, spec_from_file_location

    source = BACKEND / "core/auto_trainer/pacer_storage.py"
    with backend_imports(BACKEND.parents[1] / "backend"):
        module = module_from_spec(spec_from_file_location("maauma_pacer_storage_housekeeping", source))
        exec(compile(source.read_bytes(), str(source), "exec"), vars(module))
        assert module._storage_leaf("pacer_run_retention.py")["maintain"]
        root = tmp_path / "runs/attempt"
        capture = root / "autonomous_1/turn_001"
        capture.mkdir(parents=True)
        (root / "progress.json").write_text("{}")
        (capture / "frame.png").write_bytes(b"img")
        report = module.prune_completed_attempt(root, dry_run=True)
        assert (report["status"], report["removed_files"], report["removed_bytes"]) == ("dry_run", 1, 3)
        assert (capture / "frame.png").exists()
        monkeypatch.setattr(module, "_owned_path", lambda *args: False)
        assert module.prune_completed_attempt(root)["status"] == "outside_runs"


def test_purchase_route_branch_weights_and_validation(monkeypatch):
    with backend_imports(BACKEND):
        purchase = importlib.import_module(PACKAGE + "larc_purchase_v3")
        legacy = {"reason": "old"}
        assert purchase._recommend_before_joint192_low({}, {}, None, None, legacy) is legacy
    route = Mock(side_effect=lambda *args, **kwargs: {"income": kwargs["current_income"]})
    monkeypatch.setattr(purchase, "_route", route)
    routes = purchase._routes(40, 100, [], [], None, initial=[], initial_cost=0, current_income=20,
                              failure=25, share=1, phases=[])
    assert [(row["income"], row["weight"]) for row in routes] == [(20, .375), (0, .125)] * 2
    assert [call.kwargs["branch"] for call in route.call_args_list] == ["conservative"] * 2 + ["ordinary"] * 2


@pytest.mark.parametrize(("score", "phase", "reason"), [
    (15, "expedition_skill_pt", "v3_full_career_route_preferred"),
    (5, None, "v3_no_funded_purchase_improvement"),
])
@pytest.mark.parametrize("unified", [False, True])
def test_purchase_scoring_through_final_selection(monkeypatch, score, phase, reason, unified):
    with backend_imports(BACKEND):
        purchase = importlib.import_module(PACKAGE + "larc_purchase_v3")
        opening = importlib.import_module(PACKAGE + "larc_opening")
        scorer = SimpleNamespace(evaluate=lambda state: SimpleNamespace(scored_candidates=[]))
        monkeypatch.setattr(opening, "LarcOpeningStrategy", lambda goal: scorer)
        monkeypatch.setattr(purchase, "_deck_upgrade_context", lambda *args: None)
        monkeypatch.setattr(purchase, "_utility_model", lambda *args: (None, ["sample"]))
        monkeypatch.setattr(purchase, "build_adaptation_plan", lambda observation, phase: {
            "cost": 200, "targets": [3] * 10,
        })
        monkeypatch.setattr(purchase, "_routes", lambda *args, **kwargs: [{
            "income_branch": "ordinary", "current_training_success": True, "weight": 1,
            "future_value": 80, "unfunded_estimate": 0, "continuation_feasible": True,
        }])
        row = {"score": 1, "phase": "expedition_skill_pt", "cost": 200, "training": "speed",
               "purchase_phases": ["expedition_skill_pt"], "action_score_after_purchase": score}
        goal = SimpleNamespace(scenario="larc", larc_policy={"variant": "baseline"}) if unified else None
        result = purchase._recommend_before_joint192_low(
            {"points": 500, "levels": [2] * 10, "pending_cost": 0},
            {"status": "verified", "value": purchase.period_at(60)},
            SimpleNamespace(training_options=[], scenario_state={}, turn=60), goal,
            {"baseline_score": 10, "considered": [row]},
        )
        assert (result["phase"], result["reason"]) == (phase, reason)
        assert result["points_after_purchase"] == (300 if phase else 500)
        considered, = result["considered"]
        assert (considered["score"], considered["future_value_change"], considered["rejected"]) == (score, 0, False)
        assert result["purchase_plan"]["selected_route"] == result["purchase_plan"]["waiting_routes"][0]


def test_shortfall_card_requires_matching_grade_and_both_star_labels():
    with backend_imports(BACKEND):
        entry = importlib.import_module(PACKAGE + "racing.handlers.entry_and_list")
    handler = entry.EntryAndListHandlerMixin()
    image = entry.np.zeros((1000, 500, 3), dtype=entry.np.uint8)

    def region(x, y, text):
        return ([(x, y), (x + 15, y + 12)], text, 0.99)

    regions = [
        region(15, 80, "参赛条件剩余"), region(70, 80, "100人"),
        region(50, 550, "测试杯"), region(185, 550, "GⅠ"),
        region(250, 550, "草地中距离"), region(235, 610, "+500人"),
        region(400, 550, "★草地"), region(400, 585, "★中距离"),
    ]
    handler._fan_shortfall_regions_reader = SimpleNamespace(read_regions=lambda img: regions)
    handler._fan_shortfall_card_grade = lambda hsv, top: "G1"

    def observe():
        return handler._fan_goal_shortfall_candidate_evidence(image, None)

    recognized, card = observe()
    assert recognized and card["race_name"] == "测试杯"
    assert (card["grade"], card["fan_shortfall"], card["fan_reward"]) == ("G1", 100, 500)
    assert card["gold_star_surface_distance_evidence"] == ["草地", "中距离"]
    assert card["card_center"] == [250, 605] and not card["selected"]
    regions[3] = region(185, 550, "GⅡ")
    assert observe() == (True, None)
    regions[3] = region(185, 550, "GⅠ")
    regions.pop()
    assert observe() == (True, None)


def test_directory_sync_failure_still_closes_the_descriptor(monkeypatch, tmp_path):
    with backend_imports(BACKEND):
        menu = importlib.import_module(PACKAGE + "main_menu_state_provider")
    close = Mock(side_effect=OSError("close unavailable"))
    native = SimpleNamespace(open=Mock(return_value=42), O_RDONLY=0,
                             fsync=Mock(side_effect=OSError("unsupported")), close=close)
    monkeypatch.setattr(menu, "os", native)
    assert menu._fsync_parent_directory(tmp_path) is None
    native.fsync.assert_called_once_with(42)
    close.assert_called_once_with(42)
