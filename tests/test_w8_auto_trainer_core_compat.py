"""Public and private facade contracts captured from 5602087, including default identities."""
from __future__ import annotations

import importlib
import inspect
import json
import re
import sys
import time
from contextvars import Context, ContextVar
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer" / "backend"
PACKAGE = "core.auto_trainer."


class _DefaultName(str):
    def __repr__(self):
        return str(self)


def signature(owner, value):
    sig = inspect.signature(value)
    parameters = []
    for param in sig.parameters.values():
        for name, default in (
            ("DEFAULT_PARAMS", getattr(owner, "DEFAULT_PARAMS", object())),
            ("controlled_sleep", getattr(owner, "controlled_sleep", object())),
            ("time.time", time.time),
        ):
            if param.default is default:
                param = param.replace(default=_DefaultName(name))
                break
        parameters.append(param)
    return str(sig.replace(parameters=parameters))


IMPORTS = {
    "larc_year1_engine": {
        "__future__": "annotations",
        "collections": "defaultdict",
        "contextvars": "ContextVar",
        "copy": "deepcopy",
        "itertools": "product",
        "math": "isclose isfinite prod",
        "core.auto_trainer.larc_calendar": "period_ordinal",
        "core.auto_trainer.larc_capacity": "capacity_bounds recover_points",
        "core.auto_trainer.larc_friend_outing": "outing_effects",
        "core.auto_trainer.larc_gain_evidence": "gain_evidence",
        "core.auto_trainer.larc_mood": "MOODS",
        "core.auto_trainer.larc_participant_evidence": "effective_domestic_charge training_rows visible_charge",
        "core.auto_trainer.larc_phase": "phase_for_period",
        "core.auto_trainer.larc_ss_visible": "ss_victory_evidence",
        "core.auto_trainer.larc_strategy_params": "DEFAULT_PARAMS larc_enabled params_for_goal",
        "core.auto_trainer.larc_vitality_preview": "accepted_preview",
        "core.auto_trainer.mei_outing_effects": "resolve_mei_effects",
    },
    "dashboard_v2": {
        "__future__": "annotations",
        "": "hashlib json re",
        "dataclasses": "dataclass",
        "pathlib": "Path",
        "typing": "Any",
        "core.auto_trainer.pacer_storage": "_io _rglob",
        "core.auto_trainer.dashboard_progress": "build_progress_snapshot build_verified_deck_status",
        "core.auto_trainer.dashboard_training_evidence": "build_training_evidence",
        "core.auto_trainer.career_goal_ledger": "CareerGoalLedgerError CareerGoalLedgerStore",
        "core.auto_trainer.race_calendar": "RaceCalendar RaceCalendarError",
        "core.auto_trainer.race_plan": "RacePlan RacePlanError",
        "core.auto_trainer.dashboard": "_looks_like_turn_dir _turn_sort_key summarize_turn",
    },
    "executor": {
        "__future__": "annotations",
        "": "hashlib tempfile time",
        "collections.abc": "Callable",
        "dataclasses": "replace",
        "pathlib": "Path",
        "typing": "Any",
        "core.auto_trainer.state": "TRAINING_TYPES",
        "core.auto_trainer.frame_safety": "FormalActionSafetyGate FrameSafetyAnalyzer",
        "core.auto_trainer.dashboard_runner": "ControlledStop CooperativeRunnerDriver FreshFrameEvidence",
        "core.coordinates": "CoordinateConfig CoordinateScaler",
        "core.main_menu_state": "analyze_main_menu_state",
        "core.training_menu_precheck": "TrainingMenuPrecheckResult",
        "core.execution_frames": "tap_without_settle",
        "core.auto_trainer.runtime_control": "turn_action controlled_sleep",
        "core.auto_trainer.transition_wait": "precheck_page_handoff main_menu_page_handoff",
    },
    "career_goal_ledger": {
        "__future__": "annotations",
        "": "hashlib json math os re tempfile unicodedata",
        "dataclasses": "asdict dataclass replace",
        "pathlib": "Path",
        "typing": "Any Mapping",
        "core.auto_trainer.career_goal_perception": "CareerGoalObservation career_goal_observation_to_dict is_goal_achievement_title match_main_menu_count_goal match_main_menu_named_goal",
        "core.auto_trainer.race_calendar": "RaceCalendar RaceCalendarError career_global_turn",
    },
}

CONSTANTS = {
    "larc_year1_engine": {
        "ATTRIBUTES": ('speed', 'stamina', 'power', 'guts', 'wisdom'),
        "NUMERIC": ('skill_pt', 'adaptation_pt', 'hp_points', 'hp_percent_points', 'hp_cap_points', 'mood', 'bond_gain'),
        "ROLE": {'support': 'support_card', 'npc': 'scenario_npc', 'friend': 'friend'},
        "REWARD": {'aptitude_pt': 'adaptation_pt',
         'max_vitality_and_recovery': 'energy_and_cap',
         'motivation_and_vitality': 'energy_and_mood',
         'charge_gain': 'recharge',
         'charming': 'charm'},
        "DOMESTIC_REST_REFERENCE": ((30, 0.18), (50, 0.57), (70, 0.25)),
        "EFFECTS": ('hp', 'ap', 'bond', 'charge', 'charm', 'training_failure', 'ss_some_member_failure'),
        "DEFAULT_PREFERENCES": {'numeric': 1.0, 'bond': 1.0, 'charge': 1.0, 'gold_ship_bonus': 0.0, 'mei_bonus': 0.0},
        "NONFULL_ENTRY": 'larc_b198_nonfull_entry',
        "ORDINARY_CONTACT_POINTS": 7.0,
        "BOND_SOURCES": set("confirmed_points estimated_visible_bond_bar".split()),
        "_FALLBACK": ('b197_fallback', None),
    },
    "dashboard_v2": {
        "_DEFAULT_RUN_PHASES": (('career_setup', '新局配置', 'completed'), ('shorten_events', '缩短所有事件', 'completed'), ('double_skip', '跳过双箭头', 'completed'),
         ('regular_turns', '常规回合', 'running'), ('career_goals', '生涯目标', 'pending'), ('skill_purchase', '技能购买', 'pending'), ('settlement', '终局结算', 'pending'),
         ('factor_inheritance', '因子继承', 'pending')),
        "_PHASE_STATUSES": set("blocked completed pending running warning".split()),
        "_TRAINING_TYPES": ('speed', 'stamina', 'power', 'guts', 'wisdom'),
        "_TRAINING_ARCHIVE_SCHEMA": 'ug_parent_dashboard.v2.training_evidence_archive',
        "_TRAINING_ARCHIVE_KEYS": frozenset("cards schema_version turn_packet_bytes_sha256 turn_packet_sha256".split()),
        "_TRAINING_ARCHIVE_CARD_KEYS": frozenset("archive_path packet_image_path source_image_sha256 training_type".split()),
        "_MAX_TRAINING_ARCHIVE_BYTES": 1000000,
        "_DEFAULT_RACE_CALENDAR": PACER / "data/race_calendar/cn_standard_v1.json",
        "_STAT_KEYS": ('speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt'),
        "_FINAL_SECTIONS": ('profile', 'final_stats', 'skills', 'races', 'factors', 'inheritance', 'evidence'),
        "_CONDITION_SUMMARY_KEYS": frozenset("authority_id authority_rebound dirty last_explicit_probe_turn next_periodic_due_turn policy probe_performed probe_reasons provider_source_sha256 recovery_reason report_sha256 schema_version source_frame_sha256 status".split()),
        "_CONDITION_STATUSES": frozenset("healthy negative registered".split()),
        "_CONDITION_PROBE_REASONS": ('dirty', 'suspected_negative', 'last_unknown', 'critical_race', 'periodic_audit'),
        "_EVENT_CHOICE_SHADOW_SCHEMA": 'uma.event_choice_shadow_slot.v1',
        "_EVENT_CHOICE_SHADOW_FIELDS": frozenset("abstain_reason action_eligible schema_version status".split()),
        "_RELIABILITY_BUNDLE_KEYS": frozenset("authority_bundle_sha256 gate_manifest_id gate_manifest_sha256 generation global_action_turn run_session_id schema_version training training_packet_sha256 turn_id".split()),
        "_RELIABILITY_TAB_KEYS": frozenset("fields source_frame_sha256".split()),
        "_RELIABILITY_FIELD_KEYS": frozenset("evidence_schema gate_id path reasons source_frame_sha256 status turn_id value".split()),
        "_RELIABILITY_TABS": ('speed', 'stamina', 'power', 'guts', 'wisdom'),
        "_RELIABILITY_BINDING_KEYS": frozenset("authority_bundle_sha256 generation global_action_turn perception_reliability_sha256 run_session_id schema_version training_packet_sha256 turn_id".split()),
        "_RELIABILITY_UNAVAILABLE": {'status': 'unavailable', 'reason': 'perception_reliability_unavailable'},
        "_TRUSTED_RELIABILITY_GATE_SHA": '451d48629ca02f8a20e612f3287ba004cfc83a89f518cc5e74f69e3a87d95eaa',
        "_TRUSTED_RELIABILITY_GATE_ID": 'perception-gates-20260810-v1',
        "_RELIABILITY_SUPPORT_COUNT_FIELDS": {'support.visible_count': {'evidence_schema': 'support-visible-count-evidence.v1', 'gate_id': 'support-visible-count-20260729-v1'},
         'support.effective_count': {'evidence_schema': 'support-effective-count-evidence.v1', 'gate_id': 'support-effective-count-20260729-v1'}},
        "_DEFAULT_DECK_MANIFEST": PACER / "config/current_support_deck.json",
    },
    "executor": {
        "REQUIRED_EXECUTION_TOKEN": 'UG_PARENT_AUTOTRAINER_SANDBOX',
        "SKIP_BUTTON_POINT": (514, 2430),
        "SUPPORTED_EXECUTION_SCREEN_SIZES": {(1440, 2560), (720, 1280)},
        "PRECHECK_REFERENCE_SIZE": (1440, 2560),
        "CLINIC_POST_VERIFY_ATTEMPTS": 3,
        "CLINIC_CONFIRM_TEMPLATE_SHA256": 'e3b2850450ebeb78c0c9f0721df8b7437ed22831da2b740e7c0c44403e0cc554',
        "CLINIC_CONFIRM_TEMPLATE_PATH": PACER / "tests/fixtures/auto_trainer/clinic_confirm/clinic_confirm.png",
        "CLINIC_CONFIRM_TEMPLATE_ANCHORS": (('clinic_title', (20, 370, 700, 455), 0.92), ('clinic_illustration', (220, 470, 500, 725), 0.9), ('confirm_button', (370, 790, 665, 880), 0.985)),
        "CLINIC_CONFIRM_TEMPLATE_SIZE": (720, 1280),
    },
    "career_goal_ledger": {
        "SCHEMA_VERSION": 'career_goal_ledger.v1',
        "_SHA256_RE": re.compile('[0-9a-f]{64}\\Z'),
        "_ZERO_SHA": '0000000000000000000000000000000000000000000000000000000000000000',
        "_TOP_LEVEL_KEYS": frozenset("current_view_sha256 goals observed_turn race_results revision revisions run_session_id schema_version".split()),
        "_REVISION_KEYS": frozenset("event_kind previous_revision_sha256 revision revision_sha256 source_sha256 view".split()),
        "_VIEW_KEYS": frozenset("goals observed_turn race_results revision run_session_id".split()),
        "_GOAL_KEYS": frozenset("completed_count deadline_turn evidence_refs goal_instance_id goal_kind grade required_count required_rank source_packet_sha256 status".split()),
        "_RACE_RESULT_KEYS": frozenset("abstain_reasons confidence grade observation_sha256 observed_turn race_id race_route_session_id rank run_session_id schedule_packet_sha256 source_frame_sha256".split()),
    },
}

# Each line freezes a qualified name, descriptor kind (when applicable), and signature.
SIGNATURES = {
    "larc_year1_engine": r"""
fallback_reason () -> 'str | None'
enabled (goal) -> 'bool'
finite (value)
_mapping (value)
_number (value)
_bounded (value, lo, hi)
_unit (value)
_count (value)
_vector (values)
_direct (values=None, *, zero=False)
_delta_packet (packet)
_current_run (state)
_declared_profile (state, supplied)
_stage (ctx, turn, run)
_state_packet (state, goal, preview, profile)
_person (raw, *, ss=False)
_bond (person, gain, probability, timing, *, before=None)
_mei_reference (profile)
_training_mechanics (state, people, complete, success, profile, direct, inventory)
_training (state, candidate, action, profile, page, inventory)
_page_people (rows, *, state=None, candidate=None)
_lower (value)
_heal (hp, points, cap=0)
_mei_hp_distribution (effects)
_recovery (state, row, action, people, profile)
_member_probability (row, rates, guaranteed)
_member_reward (raw, person)
_member_hp_on_success (kind, reward, heal, cap)
_expected_healing (hp, fixed, members, independent)
_ss_action (state, action, preview, win_policy)
project (state, goal, rows, *, ss_preview=None, win_policy=None, support_profile=None)
apply_known_mechanics (action)
mei_phase_bonus (state, action, *, params=DEFAULT_PARAMS)
_preferences (preferences)
_extra_presence (action, preferences, probability)
score_action (state, action, *, preferences=None, params=DEFAULT_PARAMS)
_failure (action)
_branch (heal, cap, weight, source)
_hp_packet (packet)
_ss_branches (action)
_hp_branches (action)
_hp_quote (state, action, evidence, *, params=DEFAULT_PARAMS)
_identity (row)
_charge_bounds (action)
_window (state, training)
_cross80 (action, *, cross80_price=6.0)
_select (scores)
_reprice_combo198 (state, actions, scores, evidence, *, params=DEFAULT_PARAMS)
_card_keys (row)
_confirmed_npc (person)
_solo_mei_status (action, people)
_ordinary_contacts (action, people, cross, preference, *, ordinary_contact_q)
_reprice_contact (state, actions, scores, evidence, *, combo, params=DEFAULT_PARAMS)
_ready_count_for_close (state, preview)
_reprice_close (state, actions, scores, *, selected, preferences, ss_preview=None, params=DEFAULT_PARAMS)
choose (state, goal, rows, *, ss_preview=None, ss_executions=None)
decorate_rows (rows, decision)
""",
    "dashboard_v2": r"""
DashboardLookupError ValueError
TurnRecordIndexV2 (run_root: 'Path', workspace_root: 'Path', groups: 'dict[int, list[dict[str, Any]]]', events: 'tuple[dict[str, Any], ...]') -> None
resolve_run_dir (runs_root: 'str | Path', run_id: 'str') -> 'Path'
find_turn_dirs (run_dir: 'str | Path') -> 'list[Path]'
_supervised_turn_roots (run_dir: 'Path') -> 'list[Path]'
_is_within (path: 'Path', root: 'Path') -> 'bool'
list_runs_v2 (runs_root: 'str | Path', *, workspace_root: 'str | Path', full_limit: 'int' = 2) -> 'dict[str, Any]'
_catalog_display_text (run_dir: 'Path') -> 'tuple[str, str]'
_canonical_run_manifest (run_dir: 'Path') -> 'dict[str, Any] | None'
record_dashboard_turn (run_dir: 'str | Path', source_turn_dir: 'str | Path', *, turn_index: 'int', workspace_root: 'str | Path', display_title: 'str',\
     display_subtitle: 'str') -> 'dict[str, Any]'
archive_recorded_turn_training_evidence (run_dir: 'str | Path', *, turn_index: 'int', source_workspace_root: 'str | Path') -> 'dict[str, Any]'
_write_json_exclusive (path: 'Path', payload: 'dict[str, Any]') -> 'None'
_archive_training_images (turn_dir: 'Path', packet: 'dict[str, Any]', *, turn_packet_sha256: 'str', workspace_root: 'str | Path', source_turn_root: 'str | Path | None'\
     = None) -> 'Path | None'
_path_is_within (path: 'Path', root: 'Path') -> 'bool'
_load_strict_training_archive (path: 'Path') -> 'dict[str, Any] | None'
_validate_training_archive_cards (turn_dir: 'Path', packet: 'dict[str, Any]', *, turn_packet_sha256: 'str', workspace_root: 'str | Path', manifest: 'dict[str, Any]')\
     -> 'dict[str, str]'
_archived_training_image_paths (turn_dir: 'Path', packet: 'dict[str, Any]', *, turn_packet_sha256: 'str', workspace_root: 'str | Path') -> 'dict[str, str] | None'
_load_json (path: 'Path') -> 'dict[str, Any] | None'
_unknown_progress () -> 'dict[str, str]'
_load_tracker_or_unknown (turn_dir: 'Path', name: 'str') -> 'dict[str, Any]'
_unknown_condition_summary () -> 'dict[str, Any]'
_is_sha256 (value: 'Any') -> 'bool'
_load_condition_summary_or_unknown (turn_dir: 'Path') -> 'dict[str, Any]'
_load_event_choice_shadow_audit (turn_dir: 'Path') -> 'dict[str, Any]'
_has_trusted_detached_turn_packet_digest (turn_dir: 'Path', packet: 'dict[str, Any]', *, workspace_root: 'str | Path') -> 'bool'
_load_perception_reliability_audit (turn_dir: 'Path', *, run_dir: 'Path', packet: 'dict[str, Any]', packet_status: 'str', workspace_root: 'str | Path',\
     expected_turn_index: 'int') -> 'dict[str, Any]'
_normalize_game_state (game_state: 'dict[str, Any]') -> 'dict[str, Any]'
_relative_debug_evidence (turn_dir: 'Path', workspace_root: 'str | Path') -> 'list[str]'
_summarize_safety (execution: 'dict[str, Any]') -> 'dict[str, Any]'
_turn_index (turn_dir: 'Path', turn: 'dict[str, Any]') -> 'int | None'
_packet_for_candidate (run_dir: 'Path', turn_dir: 'Path', turn_index: 'int', workspace_root: 'str | Path', legacy: 'dict[str, Any]') -> 'tuple[dict[str, Any], str]'
_candidate_has_complete_training_evidence (packet: 'dict[str, Any]', *, workspace_root: 'str | Path') -> 'bool'
_source_priority (run_dir: 'Path', turn_dir: 'Path') -> 'tuple[int, float, str]'
_turn_record_groups (run_dir: 'Path', workspace_root: 'str | Path', *, turn_index: 'int | None' = None) -> 'dict[int, list[dict[str, Any]]]'
_select_turn_record (versions: 'list[dict[str, Any]]') -> 'dict[str, Any]'
_evidence_versions (versions: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
_extra_timeline_events (run_dir: 'Path') -> 'list[dict[str, Any]]'
build_turn_record_index_v2 (run_dir: 'str | Path', *, workspace_root: 'str | Path') -> 'TurnRecordIndexV2'
_validated_turn_record_index (run_dir: 'Path', workspace_root: 'str | Path', index: 'TurnRecordIndexV2 | None') -> 'TurnRecordIndexV2 | None'
canonical_turn_packet (turn_dir: 'str | Path', workspace_root: 'str | Path', *, legacy: 'dict[str, Any] | None' = None) -> 'dict[str, Any]'
packet_sha256 (packet: 'dict[str, Any]') -> 'str'
_conflict_packet (run_dir: 'Path', turn_index: 'int') -> 'dict[str, Any]'
_packet_for_turn (run_dir: 'Path', turn_dir: 'Path', turn_index: 'int', workspace_root: 'str | Path', *, legacy: 'dict[str, Any] | None' = None) -> 'tuple[dict[str,\
     Any], str]'
_find_turn_dir (run_dir: 'Path', turn_index: 'int', workspace_root: 'str | Path') -> 'Path'
_action_type (decision: 'dict[str, Any]') -> 'str'
build_turn_detail_v2 (run_dir: 'str | Path', turn_index: 'int', *, workspace_root: 'str | Path', deck_manifest_path: 'str | Path | None' = None, turn_record_index:\
     'TurnRecordIndexV2 | None' = None) -> 'dict[str, Any]'
build_timeline_v2 (run_dir: 'str | Path', *, workspace_root: 'str | Path', turn_record_index: 'TurnRecordIndexV2 | None' = None) -> 'dict[str, Any]'
_build_career_race_view (run_dir: 'Path', turn_index: 'int') -> 'dict[str, Any]'
_load_race_calendar_context (run_dir: 'Path') -> 'dict[str, Any]'
_validated_schedule_decision (payload: 'dict[str, Any] | None', *, run_dir: 'Path', turn_index: 'int', ledger: 'Any') -> 'tuple[dict[str, Any], dict[str, Any]]'
_current_ledger_view (ledger: 'Any') -> 'dict[str, Any]'
_ledger_view_for_revision (ledger: 'Any', revision: 'object', expected_view_sha256: 'object') -> 'dict[str, Any]'
_force_by_turn (calendar: 'RaceCalendar', race_ids: 'object', *, required_remaining: 'int', reserve_opportunities: 'int') -> 'int | None'
_timeline_race_entries (context: 'dict[str, Any]', turn_index: 'int') -> 'list[dict[str, Any]]'
_race_schedule_status_for_turn (run_dir: 'Path', turn_index: 'int') -> 'str'
_calendar_entry_for_dashboard (entry: 'Any') -> 'dict[str, Any]'
_artifact_sha256 (paths: 'list[Path]') -> 'str | None'
build_final_summary_v2 (run_dir: 'str | Path', *, workspace_root: 'str | Path') -> 'dict[str, Any]'
build_career_setup_status_v2 (run_dir: 'str | Path', *, deck_manifest_path: 'str | Path | None' = None) -> 'dict[str, Any]'
""",
    "executor": r"""
validate_training_execution_gate (*, mode: 'str', execute_training_confirm: 'bool', confirm_token: 'str | None', max_turns: 'int | None') -> 'tuple[bool, str]'
analyze_clinic_confirm_modal (image_path: 'str | Path') -> 'dict[str, Any]'
DefaultTrainingExecutionVerifier <constructor>
DefaultTrainingExecutionVerifier.__init__ (self, *, scenario: 'str' = 'grand_masters') -> 'None'
DefaultTrainingExecutionVerifier.precheck (self, image_path: 'str | Path') -> 'Any'
DefaultTrainingExecutionVerifier.verify_target_tab (self, target: 'str', image_path: 'str | Path') -> 'Any'
DefaultTrainingExecutionVerifier._check (self, image_path: 'str | Path', *, expected_tab: 'str | None') -> 'Any'
DefaultTrainingExecutionVerifier._precheck_image_path (self, image_path: 'Path') -> 'Path'
_precheck_requires_target_tab_normalization (precheck: 'Any', *, target: 'str') -> 'bool'
_ordinary_larc_training_visual_check (check, *, expected_tab=None)
TrainingActionExecutor <constructor>
TrainingActionExecutor.__init__ (self, *, scenario: 'str' = 'grand_masters', adb_factory: 'Callable[[], Any] | None' = None, outing_adb_factory: 'Callable[[], Any] |\
     None' = None, coordinate_config: 'CoordinateConfig | None' = None, execution_verifier: 'Any | None' = None, main_menu_analyzer: 'Callable[[bytes], dict[str, Any]]\
     | None' = None, frame_safety_analyzer: 'Any | None' = None, action_safety_gate: 'Any | None' = None, clinic_confirm_verifier: 'Callable[[str | Path], dict[str,\
     Any]] | None' = None, rest_confirm_planner: 'Callable[..., dict[str, Any]] | None' = None, screenshot_dir: 'str | Path | None' = None, sleep_fn:\
     'Callable[[float], None]' = controlled_sleep, wall_clock: 'Callable[[], float]' = time.time) -> 'None'
TrainingActionExecutor._resolve_screen_size (self, adb: 'Any', *, max_retries: 'int' = 2, retry_delay: 'float' = 0.6) -> 'tuple[Any, ...]'
TrainingActionExecutor.execute_training (self, *, target: 'str', mode: 'str', execute_training_confirm: 'bool', confirm_token: 'str | None', max_turns: 'int | None',\
     post_action_skip_taps: 'int' = 0, settle_seconds: 'float' = 0.7, safety_screenshot_dir: 'str | Path | None' = None, control_driver: 'CooperativeRunnerDriver |\
     None' = None, structured_action_guard: 'Any | None' = None) -> 'dict[str, Any]'
TrainingActionExecutor.execute_mei_outing (self, *, packet, mode, execute_training_confirm, confirm_token, max_turns, safety_screenshot_dir, control_driver=None,\
     structured_action_guard=None)
TrainingActionExecutor.execute_rest (self, *, mode: 'str', execute_training_confirm: 'bool', confirm_token: 'str | None', max_turns: 'int | None', settle_seconds:\
     'float' = 0.7, safety_screenshot_dir: 'str | Path | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None, structured_action_guard: 'Any | None' =\
     None, recovery_kind: 'str' = 'rest') -> 'dict[str, Any]'
TrainingActionExecutor._confirm_open_rest (self, *, adb: 'Any', screen_size: 'tuple[int, int]', tap_plan: 'list[dict[str, Any]]', safety_checks: 'list[dict[str,\
     Any]]', fresh_frames: 'list[FreshFrameEvidence]', control_driver: 'CooperativeRunnerDriver | None', safety_screenshot_dir: 'str | Path | None', settle_seconds:\
     'float', expected_confirmation_pair: 'tuple[str, str] | None' = None, opening_source: 'Path | None' = None, _read_attempt: 'int' = 0, recovery_kind: 'str' =\
     'rest') -> 'dict[str, Any]'
TrainingActionExecutor.execute_low_vitality_rest_from_main_menu (self, *, mode: 'str', execute_training_confirm: 'bool', confirm_token: 'str | None', max_turns: 'int |\
     None', vitality_threshold: 'float' = 35.0, capture_preflight: 'bool' = False, settle_seconds: 'float' = 0.7, safety_screenshot_dir: 'str | Path | None' = None,\
     control_driver: 'CooperativeRunnerDriver | None' = None) -> 'dict[str, Any]'
TrainingActionExecutor.execute_clinic (self, *, mode: 'str', execute_training_confirm: 'bool', confirm_token: 'str | None', max_turns: 'int | None', allow_clinic:\
     'bool', settle_seconds: 'float' = 0.7, safety_screenshot_dir: 'str | Path | None' = None, control_driver: 'CooperativeRunnerDriver | None' = None,\
     structured_action_guard: 'Any | None' = None) -> 'dict[str, Any]'
TrainingActionExecutor._tap_plan (self, target: 'str', post_action_skip_taps: 'int') -> 'list[dict[str, Any]]'
TrainingActionExecutor._rest_tap_plan (self, recovery_kind='rest') -> 'list[dict[str, Any]]'
TrainingActionExecutor._clinic_tap_plan (self, *, verified: 'bool' = False) -> 'list[dict[str, Any]]'
TrainingActionExecutor._tap_plan_with_device_points (self, tap_plan: 'list[dict[str, Any]]', screen_size: 'tuple[int, int]') -> 'list[dict[str, Any]]'
TrainingActionExecutor._execution_context (self, screen_size: 'tuple[int, int]') -> 'dict[str, Any]'
TrainingActionExecutor._size_record:staticmethod (size: 'tuple[int, int]') -> 'dict[str, int]'
TrainingActionExecutor._default_adb_factory:staticmethod () -> 'Any'
TrainingActionExecutor._default_rest_confirm_planner (self, image_path: 'str | Path', *, visible_text: 'str | None' = None) -> 'dict[str, Any]'
TrainingActionExecutor._verified_clinic_confirm (self, image_path: 'Path') -> 'tuple[bool, dict[str, Any] | None]'
TrainingActionExecutor._perform_controlled_tap (self, *, adb: 'Any', tap: 'dict[str, Any]', target: 'str', control_driver: 'CooperativeRunnerDriver | None',\
     safety_screenshot_dir: 'str | Path | None', settle_seconds: 'float', structured_action_guard: 'Any | None' = None) -> 'dict[str, Any] | None'
TrainingActionExecutor._tap_outcome_result:classmethod (cls, outcome: 'dict[str, Any]', *, target: 'str | None', tap_plan: 'list[dict[str, Any]]', fresh_frames:\
     'list[FreshFrameEvidence]', **extra: 'Any') -> 'dict[str, Any]'
TrainingActionExecutor._append_structured_action_safety:staticmethod (safety_checks: 'list[dict[str, Any]]', outcome: 'dict[str, Any] | None') -> 'None'
TrainingActionExecutor._fresh_frame_record:staticmethod (evidence: 'FreshFrameEvidence') -> 'dict[str, Any]'
TrainingActionExecutor._structured_post_action_frame_record:classmethod (cls, outcome: 'dict[str, Any] | None') -> 'dict[str, Any] | None'
TrainingActionExecutor._append_fresh_frame:staticmethod (fresh_frames: 'list[FreshFrameEvidence]', outcome: 'dict[str, Any] | None') -> 'None'
TrainingActionExecutor._fresh_frames_report:classmethod (cls, fresh_frames: 'list[FreshFrameEvidence]') -> 'dict[str, Any]'
TrainingActionExecutor._capture_safety_frame (self, adb: 'Any', label: 'str', target: 'str', *, safety_screenshot_dir: 'str | Path | None') -> 'Path'
TrainingActionExecutor._verification_record:staticmethod (label: 'str', result: 'Any', image_path: 'Path') -> 'dict[str, Any]'
TrainingActionExecutor._main_menu_verification_record (self, image_path: 'Path') -> 'dict[str, Any]'
TrainingActionExecutor._main_menu_vitality_percent:staticmethod (observation: 'Any') -> 'float | None'
""",
    "career_goal_ledger": r"""
CareerGoalLedgerError ValueError
CareerGoal (goal_instance_id: 'str', goal_kind: 'str', grade: 'str', required_rank: 'int', required_count: 'int', completed_count: 'int', deadline_turn: 'int | None',\
     status: 'str', source_packet_sha256: 'str', evidence_refs: 'tuple[str, ...]', target_race_id: 'str | None' = None, remaining_turns: 'int | None' = None,\
     candidate_race_ids: 'tuple[str, ...]' = (), progress_basis: 'str | None' = None) -> None
CareerGoal.to_dict (self) -> 'dict[str, object]'
CareerGoalLedger (schema_version: 'str', run_session_id: 'str', revision: 'int', observed_turn: 'int', goals: 'tuple[CareerGoal, ...]', race_results:\
     'tuple[Mapping[str, object], ...]', revisions: 'tuple[Mapping[str, object], ...]', current_view_sha256: 'str') -> None
CareerGoalLedger.empty:classmethod (cls, run_session_id: 'str') -> "'CareerGoalLedger'"
CareerGoalLedger.active_goals (self) -> 'tuple[CareerGoal, ...]'
CareerGoalLedger.pending_named_goals (self) -> 'tuple[CareerGoal, ...]'
CareerGoalLedger.pending_count_goals (self) -> 'tuple[CareerGoal, ...]'
CareerGoalLedger.required_remaining (self, goal_instance_id: 'str') -> 'int'
CareerGoalLedger.to_dict (self) -> 'dict[str, object]'
LedgerMergeResult (ledger: 'CareerGoalLedger', status: 'str', reason: 'str', progressed_goal_ids: 'tuple[str, ...]' = ()) -> None
NamedGoalCompletionReceipt (run_session_id: 'str', observed_turn: 'int', goal_instance_id: 'str', target_race_id: 'str', grade: 'str', required_rank: 'int',\
     required_count: 'int', candidate_race_ids: 'tuple[str, ...]', source_path: 'str', source_frame_sha256: 'str', normalized_text: 'str', normalized_text_sha256:\
     'str', receipt_sha256: 'str') -> None
NamedGoalCompletionReceipt.to_dict (self) -> 'dict[str, object]'
build_named_goal_completion_receipt (*, run_session_id: 'str', observed_turn: 'int', active_goal: 'CareerGoal', source_path: 'str | Path', source_frame_sha256: 'str',\
     visible_text: 'str', allow_continue_variant: 'bool' = False) -> 'NamedGoalCompletionReceipt'
_validate_named_goal_completion_receipt (receipt: 'NamedGoalCompletionReceipt') -> 'None'
CountGoalCompletionReceipt (run_session_id: 'str', observed_turn: 'int', goal_instance_id: 'str', grade: 'str', required_rank: 'int', required_count: 'int',\
     source_path: 'str', source_frame_sha256: 'str', normalized_text: 'str', normalized_text_sha256: 'str', receipt_sha256: 'str') -> None
CountGoalCompletionReceipt.to_dict (self) -> 'dict[str, object]'
build_count_goal_completion_receipt (*, run_session_id: 'str', observed_turn: 'int', active_goal: 'CareerGoal', source_path: 'str | Path', source_frame_sha256: 'str',\
     visible_text: 'str', allow_continue_variant: 'bool' = False) -> 'CountGoalCompletionReceipt'
_validate_count_goal_completion_receipt (receipt: 'CountGoalCompletionReceipt') -> 'None'
CountGoalMainMenuCompletionReceipt (run_session_id: 'str', observed_turn: 'int', ledger_revision: 'int', ledger_view_sha256: 'str', goal_instance_id: 'str', grade:\
     'str', required_rank: 'int', required_count: 'int', deadline_turn: 'int', anchor: 'dict[str, object]', source_path: 'str', source_frame_sha256: 'str',\
     receipt_sha256: 'str') -> None
CountGoalMainMenuCompletionReceipt.to_dict (self) -> 'dict[str, object]'
_validate_count_main_menu_predecessor (goal: 'Mapping[str, object]', revision: 'Mapping[str, object]', prior_view: 'Mapping[str, object]') -> 'None'
_count_main_menu_completion_goal (ledger: 'CareerGoalLedger') -> 'CareerGoal'
build_count_goal_main_menu_completion_receipt (*, ledger: 'CareerGoalLedger', anchor: 'Mapping[str, object]', run_session_id: 'str', observed_turn: 'int', source_path:\
     'str | Path', source_frame_sha256: 'str') -> 'CountGoalMainMenuCompletionReceipt'
_validate_count_goal_main_menu_completion_receipt (receipt: 'CountGoalMainMenuCompletionReceipt') -> 'None'
CareerGoalLedgerStore ()
CareerGoalLedgerStore.load (self, path: 'Path', *, expected_run_session_id: 'str') -> 'CareerGoalLedger'
CareerGoalLedgerStore.merge_observation (self, ledger: 'CareerGoalLedger', observation: 'CareerGoalObservation') -> 'LedgerMergeResult'
CareerGoalLedgerStore._validated_main_menu_occurrence (self, ledger: 'CareerGoalLedger', *, anchor: 'Mapping[str, object]', observed_turn: 'int', source_frame_sha256:\
     'str', expected_run_session_id: 'str', race_calendar: 'RaceCalendar') -> 'tuple[Mapping[str, object], tuple[str, ...], str, int]'
CareerGoalLedgerStore.bind_count_goal_deadline (self, ledger: 'CareerGoalLedger', *, anchor: 'Mapping[str, object]', observed_turn: 'int', source_frame_sha256: 'str',\
     expected_run_session_id: 'str') -> 'LedgerMergeResult'
CareerGoalLedgerStore.bind_named_goal_occurrence (self, ledger: 'CareerGoalLedger', *, anchor: 'Mapping[str, object]', observed_turn: 'int', source_frame_sha256:\
     'str', expected_run_session_id: 'str', race_calendar: 'RaceCalendar') -> 'LedgerMergeResult'
CareerGoalLedgerStore.recover_named_goal_from_main_menu (self, ledger: 'CareerGoalLedger', *, anchor: 'Mapping[str, object]', observed_turn: 'int',\
     source_frame_sha256: 'str', expected_run_session_id: 'str', race_calendar: 'RaceCalendar') -> 'LedgerMergeResult'
CareerGoalLedgerStore.record_named_goal_completion (self, ledger: 'CareerGoalLedger', receipt: 'NamedGoalCompletionReceipt') -> 'LedgerMergeResult'
CareerGoalLedgerStore.record_count_goal_completion (self, ledger: 'CareerGoalLedger', receipt: 'CountGoalCompletionReceipt') -> 'LedgerMergeResult'
CareerGoalLedgerStore.record_count_goal_main_menu_completion (self, ledger: 'CareerGoalLedger', receipt: 'CountGoalMainMenuCompletionReceipt') -> 'LedgerMergeResult'
CareerGoalLedgerStore.record_race_result (self, ledger: 'CareerGoalLedger', result: 'object') -> 'LedgerMergeResult'
CareerGoalLedgerStore.record_count_race_result (self, ledger: 'CareerGoalLedger', receipt: 'object', *, calendar: 'RaceCalendar') -> 'LedgerMergeResult'
CareerGoalLedgerStore.write_atomic (self, path: 'Path', ledger: 'CareerGoalLedger') -> 'None'
CareerGoalLedgerStore.verify_hash_chain (self, ledger: 'CareerGoalLedger') -> 'None'
_append_revision (ledger: 'CareerGoalLedger', *, observed_turn: 'int', goals: 'tuple[CareerGoal, ...]', race_results: 'tuple[Mapping[str, object], ...]', event_kind:\
     'str', source_sha256: 'str') -> 'CareerGoalLedger'
_count_goal_instance_id (run_session_id: 'str', *, grade: 'str', required_rank: 'int', required_count: 'int', activation_revision: 'int') -> 'str'
_goal_instance_id (run_session_id: 'str', *, goal_kind: 'str', grade: 'str', deadline_turn: 'int | None', target_race_id: 'str | None' = None, candidate_race_ids:\
     'tuple[str, ...]' = ()) -> 'str'
_normalize_race_result (result: 'object') -> 'dict[str, object]'
_validate_observation (observation: 'CareerGoalObservation') -> 'None'
_validate_candidate_ids (candidates: 'tuple[str, ...]') -> 'None'
_validate_goal (goal: 'CareerGoal') -> 'None'
_validate_stored_race_result (result: 'Mapping[str, object]') -> 'None'
_view_dict (*, run_session_id: 'str', revision: 'int', observed_turn: 'int', goals: 'tuple[CareerGoal, ...]', race_results: 'tuple[Mapping[str, object], ...]') ->\
     'dict[str, object]'
_validate_view (view: 'object') -> 'None'
_ledger_from_payload (payload: 'object') -> 'CareerGoalLedger'
_goal_from_dict (value: 'object') -> 'CareerGoal'
_encode_ledger (ledger: 'CareerGoalLedger') -> 'bytes'
_view_head_sha (view: 'Mapping[str, object]', head_sha: 'str') -> 'str'
_canonical_json (value: 'object') -> 'str'
_canonical_sha (value: 'object') -> 'str'
_json_copy (value: 'object') -> 'Any'
_require_sha (value: 'object', reason: 'str') -> 'None'
_require_nonempty_string (value: 'object', reason: 'str') -> 'None'
_require_nonnegative_int (value: 'object', reason: 'str') -> 'None'
_require_positive_int (value: 'object', reason: 'str') -> 'None'
_reject_duplicate_members (pairs: 'list[tuple[str, object]]') -> 'dict[str, object]'
_reject_nonstandard_constant (value: 'str') -> 'None'
_fsync_parent_directory (parent: 'Path') -> 'None'
""",
}

DASHBOARD_PACKET_SHA = '0121c7ba05f12344c455443cfded1112b33a722d03a6f92acfc4c87ca23c2d11'
DRY_RUN_TAPS = [
    {'coordinate_name': 'training_menu.speed', 'coordinate_config_name': 'training_menu.speed', 'x': 11, 'y': 23, 'scaled': True},
    {'coordinate_name': 'training_menu.speed_decide', 'coordinate_config_name': 'training_menu.speed_decide', 'x': 11, 'y': 23, 'scaled': True},
    {'coordinate_name': 'post_action.skip:1', 'x': 514, 'y': 2430, 'scaled': True},
]


@pytest.fixture(scope="module")
def modules():
    with backend_imports(PACER):
        yield {name: importlib.import_module(PACKAGE + name) for name in SIGNATURES}


@pytest.mark.parametrize("name", SIGNATURES)
def test_facade_bindings_and_signatures(modules, name):
    module = modules[name]
    expected_names = set()
    for origin, names in IMPORTS[name].items():
        for symbol in names.split():
            expected_names.add(symbol)
            imported = importlib.import_module(origin or symbol)
            assert getattr(module, symbol) is (getattr(imported, symbol) if origin else imported)
    for symbol, expected in CONSTANTS[name].items():
        expected_names.add(symbol)
        actual = getattr(module, symbol)
        if symbol == "_FALLBACK":
            assert isinstance(actual, ContextVar)
            actual = (actual.name, Context().run(actual.get))
        assert type(actual) is type(expected) and actual == expected, symbol
    for line in SIGNATURES[name].replace("\\\n    ", "").strip().splitlines():
        label, _, expected = line.partition(" ")
        dotted, _, kind = label.partition(":")
        symbol, _, method = dotted.partition(".")
        expected_names.add(symbol)
        item = getattr(module, symbol)
        if method:
            item = inspect.getattr_static(item, method)
            if kind:
                assert type(item).__name__ == kind
                item = item.__func__
            else:
                assert inspect.isfunction(item)
        assert item.__module__ == module.__name__
        assert item.__qualname__ == dotted
        if expected == "ValueError":
            assert item.__bases__ == (ValueError,)
        elif expected == "<constructor>":
            init = inspect.signature(item.__init__)
            assert inspect.signature(item) == init.replace(parameters=list(init.parameters.values())[1:])
        else:
            assert signature(module, item) == expected, dotted
    assert expected_names <= vars(module).keys()
    assert {key for key in vars(module) if not key.startswith("_")} == {
        key for key in expected_names if not key.startswith("_")
    }


def test_year_one_hp_branches_and_detached_facade(modules, monkeypatch):
    engine = modules["larc_year1_engine"]
    monkeypatch.delitem(sys.modules, engine.__name__)
    source = "estimated_pinned_model_domestic_rest_hp_distribution"
    rows, basis = engine._hp_branches({"kind": "rest"})
    assert basis == source
    assert rows == [
        {"hp_points": heal, "hp_cap_points": 0.0, "weight": weight, "source": source}
        for heal, weight in ((30, 0.18), (50, 0.57), (70, 0.25))
    ]
    branch = Mock(return_value="patched")
    monkeypatch.setattr(engine, "_branch", branch)
    monkeypatch.setattr(engine, "DOMESTIC_REST_REFERENCE", [(60, 1.0)])
    assert engine._hp_branches({"kind": "rest"}) == (["patched"], source)
    branch.assert_called_once_with(60, 0.0, 1.0, source)


def test_dashboard_archive_idempotence_and_conflict(modules, tmp_path, monkeypatch):
    dashboard = modules["dashboard_v2"]
    monkeypatch.delitem(sys.modules, dashboard.__name__)
    source = tmp_path / "source"
    source.mkdir()
    run = tmp_path / "run"
    canonical = Mock(side_effect=lambda *_: {"decision": {"action": "rest"}})
    monkeypatch.setattr(dashboard, "canonical_turn_packet", canonical)
    args = dict(turn_index=3, workspace_root=tmp_path, display_title="Test", display_subtitle="")
    receipt = dashboard.record_dashboard_turn(run, source, **args)
    assert dashboard.record_dashboard_turn(run, source, **args) == receipt
    packet = json.loads(Path(receipt["turn_packet_path"]).read_text(encoding="utf-8"))
    assert packet["packet"] == {"identity": {"run_id": "run", "turn_index": 3}, "decision": {"action": "rest"}}
    assert packet["turn_packet_sha256"] == receipt["turn_packet_sha256"] == DASHBOARD_PACKET_SHA
    assert dashboard.list_runs_v2(tmp_path, workspace_root=tmp_path)["runs"][0]["turn_count"] == 1
    index = dashboard.build_turn_record_index_v2(run, workspace_root=tmp_path)
    assert list(index.groups) == [3]
    # The synthetic packet omits the condition evidence required by the index.
    assert index.groups[3][0]["packet_status"] == "conflict"
    assert index.groups[3][0]["packet"]["identity"] == packet["packet"]["identity"]
    canonical.side_effect = lambda *_: {"decision": {"action": "train"}}
    with pytest.raises(ValueError, match="^turn_packet_conflict$"):
        dashboard.record_dashboard_turn(run, source, **args)
    assert json.loads(Path(receipt["turn_packet_path"]).read_text(encoding="utf-8")) == packet


def test_executor_dry_run_and_patched_gate(modules, monkeypatch):
    executor = modules["executor"]
    monkeypatch.delitem(sys.modules, executor.__name__)
    coordinates = SimpleNamespace(point=lambda section, name: (11, 23))
    adb = Mock(side_effect=AssertionError("unexpected device access"))
    runner = executor.TrainingActionExecutor(coordinate_config=coordinates, adb_factory=adb)
    args = dict(target="speed", mode="dry-run", execute_training_confirm=False, confirm_token=None, max_turns=None)
    result = runner.execute_training(post_action_skip_taps=1, **args)
    assert result == {
        "performed": False, "target": "speed", "reason": "dry_run", "tap_plan": DRY_RUN_TAPS
    }
    gate = Mock(return_value=(False, "patched_gate"))
    monkeypatch.setattr(executor, "validate_training_execution_gate", gate)
    assert runner.execute_training(**args)["reason"] == "patched_gate"
    gate.assert_called_once_with(mode="dry-run", execute_training_confirm=False, confirm_token=None, max_turns=None)
    adb.assert_not_called()
    result = runner._tap_outcome_result({"reason": "test"}, target=None, tap_plan=[], fresh_frames=[], hooks="evidence")
    assert result["hooks"] == "evidence"


def test_ledger_persistence_and_detached_codec(modules, tmp_path, monkeypatch):
    ledger = modules["career_goal_ledger"]
    monkeypatch.delitem(sys.modules, ledger.__name__)
    store = ledger.CareerGoalLedgerStore()
    empty = ledger.CareerGoalLedger.empty("wave-8")
    assert empty.current_view_sha256 == "ead9834cf4a95e63f43c023705ef25be2e53b0f1f7a99dea9beebcbf42cff076"
    path = tmp_path / "ledger.json"
    revised = ledger._append_revision(
        empty, event_kind="goal_observation", observed_turn=2, goals=(), race_results=(), source_sha256="d" * 64,
    )
    assert revised.revisions[0]["revision_sha256"] == "208913d6b5200471f7f4a7aca47a8bcb5b87dca0f5f3b361620ccca14eaa54c8"
    assert revised.current_view_sha256 == "12a843eb1583dbae7d1445f39d45e8ce7a6fd8019e304b3063864159dc24934b"
    store.write_atomic(path, revised)
    assert store.load(path, expected_run_session_id="wave-8") == revised
    with pytest.raises(ledger.CareerGoalLedgerError, match="^run_session_mismatch$"):
        store.load(path, expected_run_session_id="other")
    data = json.loads(path.read_bytes())
    data["current_view_sha256"] = "a" * 64
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ledger.CareerGoalLedgerError, match="^ledger_current_view_hash_mismatch$"):
        store.load(path, expected_run_session_id="wave-8")
    digest = Mock(return_value="b" * 64)
    monkeypatch.setattr(ledger, "_canonical_sha", digest)
    assert ledger.CareerGoalLedger.empty("wave-8").current_view_sha256 == "b" * 64
    digest.assert_called()
