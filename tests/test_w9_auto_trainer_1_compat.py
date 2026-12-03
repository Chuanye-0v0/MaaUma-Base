"""Wave 9-A facade contracts, captured from 4cc8bf6 before extraction."""
from __future__ import annotations

import dataclasses
import hashlib
import importlib
import inspect
import json
import re
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer" / "backend"


class _DefaultName(str):
    __repr__ = str.__str__


def _signature(owner, obj):
    signature = inspect.signature(obj)
    parameters = []
    for parameter in signature.parameters.values():
        if inspect.isfunction(parameter.default):
            name = parameter.default.__name__
            assert parameter.default is getattr(owner, name)
            parameter = parameter.replace(default=_DefaultName(name))
        parameters.append(parameter)
    return str(signature.replace(parameters=parameters))


def _constant(value):
    if dataclasses.is_dataclass(value):
        return [type(value).__name__, _constant(dataclasses.asdict(value))]
    if isinstance(value, Path):
        return ["path", value.relative_to(PACER).as_posix()]
    if isinstance(value, re.Pattern):
        return ["pattern", value.pattern, value.flags]
    if isinstance(value, bytes):
        return ["bytes", value.hex()]
    if isinstance(value, tuple):
        return ["tuple", [_constant(item) for item in value]]
    if isinstance(value, set):
        return ["set", sorted(_constant(item) for item in value)]
    if isinstance(value, dict):
        return {key: _constant(item) for key, item in value.items()}
    return value


def _constant_text(value):
    text = json.dumps(_constant(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    # Large template banks and nested phase policies have path-portable golden digests.
    if len(text) > 200:
        return "sha256=" + hashlib.sha256(text.encode()).hexdigest()
    return text


# Each row records a binding and its origin, value or callable signature.
CONTRACTS = {
    "condition_probe": r"""
import __future__ annotations
import - hashlib,json,math,re,tempfile,time
import dataclasses dataclass
import pathlib Path
import typing Any,Callable,Sequence
import - cv2,numpy=np
import core.adb resolve_screen_size
import core.coordinates CoordinateConfig,CoordinateScaler
import core.main_menu_state HIGH_CONFIDENCE,analyze_main_menu_state
constant CANONICAL_SIZE ["tuple",[720,1280]]
constant SUPPORTED_SIZES ["set",[["tuple",[720,1280]],["tuple",[1440,2560]]]]
constant PNG_SIGNATURE ["bytes","89504e470d0a1a0a"]
constant PAGE_MATCH_THRESHOLD 0.985
constant CONDITION_MATCH_THRESHOLD 0.985
constant BLANK_EMPTY_STATE_THRESHOLD 0.995
constant BLANK_CONDITIONS_SECOND_ROW_ROI ["tuple",[32,813,686,918]]
constant _BLANK_REGION_STD_LIMIT 2.0
constant _BLANK_REGION_EDGE_LIMIT 0.001
constant RETURN_VERIFY_MAX_ATTEMPTS 3
constant RETURN_VERIFY_RETRY_SECONDS 0.8
constant TEMPLATE_ROOT ["path","tests/fixtures/auto_trainer/condition_probe"]
constant CONDITION_TEMPLATE_ROOT ["path","assets/main_menu_state_templates/condition_details"]
constant ABILITY_DETAILS_SOURCE_SHA256 "e63f222a025c24e8e92b670dbdfe81311b92a8692d9037fed9326401e72b5bb8"
constant ABILITY_BUTTON_TEMPLATE_ROOT ["path","assets/main_menu_state_templates"]
constant ABILITY_BUTTON_BANK_MANIFEST ["path","assets/main_menu_state_templates/condition_probe_ability_button_bank.json"]
constant EMPTY_STATE_MANIFEST ["path","assets/main_menu_state_templates/condition_probe_empty_state_manifest.json"]
constant HINT_CARD_MANIFEST ["path","assets/main_menu_state_templates/condition_probe_skill_hint_card_manifest.json"]
constant CONDITION_PROBE_CONFIRM_TOKEN "UG_PARENT_CONDITION_PROBE_SANDBOX"
constant _SHA256_RE ["pattern","^[0-9a-f]{64}$",32]
class ConditionTemplate (condition_id: 'str', display_name: 'str', effects: 'dict[str, bool]', template_path: 'Path', source_sha256: 'str', roi: 'tuple[int, int, int, int]', provenance: 'str') -> None
class AbilityButtonTemplate (template_id: 'str', template_path: 'Path', template_sha256: 'str', source_sha256: 'str', provenance: 'str') -> None
class EmptyStateTemplate (value: 'str', template_path: 'Path', template_sha256: 'str', source_sha256: 'str', roi: 'tuple[int, int, int, int]', provenance: 'str') -> None
class AbilityButtonBank (roi: 'tuple[int, int, int, int]', threshold: 'float', templates: 'tuple[AbilityButtonTemplate, ...]') -> None
constant CHUBBY_TENDENCY sha256=d2177d22b317b0dbd266c368d6d018eba3db0745858f3f638acca34a9520c251
constant INSOMNIA_TENDENCY sha256=f8cc5762525c85c259df1b32fcf4f86b6d8d1e5c3cf969fbe34cc817b62eca87
constant ANCESTRAL_GUIDANCE_PASSION_ZONE sha256=a6f64b043af6d56cf44be400e6c8ff0884a7eed34051fee7b987f724b733690f
constant ANCESTRAL_GUIDANCE_PASSION_ZONE_SECOND_ROW sha256=cd0b33209bd5e278f9a741898356635df0b7c421fe3186354b16723ddc64c266
constant CHARM_CIRCLE sha256=4e1572897d7b6ca7c2834c25352e1597d52c5b91c51f638f29e0a377bc2d2724
constant MIGRAINE_AND_CHARM_SOURCE ["path","assets/main_menu_state_templates/condition_details/migraine_and_charm_circle.png"]
constant MIGRAINE_AND_CHARM_SOURCE_SHA256 "dd51912a6d957203d2aa7b319aefa88c8db32717d835f25f083d29d7d149af7e"
constant MIGRAINE sha256=28f5760ab719c56c739711fb425714b7c4ce126a6b899a1a93c97cfa012cfcae
constant CHARM_CIRCLE_SECOND_ROW sha256=c8c38c187673186c1919f054a96213a22991b0db8cbeea95bc4d4a72a336f31b
constant DEFAULT_CONDITION_REGISTRY sha256=447395ba310cc322d03bc88bf4b0334e37be9852b976d24f80c5555737731ce3
function _load_json_manifest (path: 'Path') -> 'dict[str, Any] | None'
function _manifest_sha256 (value: 'Any') -> 'str | None'
function _manifest_roi (value: 'Any') -> 'tuple[int, int, int, int] | None'
function _manifest_threshold (value: 'Any') -> 'float | None'
function _manifest_asset_path (value: 'Any') -> 'Path | None'
function _load_ability_button_bank () -> 'AbilityButtonBank | None'
function _load_empty_state_template () -> 'tuple[EmptyStateTemplate, float] | None'
constant _INITIAL_ABILITY_BUTTON_BANK sha256=01cc0a0eca82ad207b7b5755eb2cbdcf3255bf33a3a26406429e13f7b0889cac
constant _INITIAL_EMPTY_STATE sha256=0613cab7adf84b7fa33939545146122a3a60b830395eecd4c8fd9ca8b2cf4549
constant ABILITY_BUTTON_TEMPLATE_BANK sha256=e9c38e2dba53cd38dbff4350cdd5708711995cadb9d24c9ae69a21f90adcac88
constant ABILITY_BUTTON_ROI ["tuple",[610,739,686,808]]
constant ABILITY_BUTTON_MATCH_THRESHOLD 0.985
constant ABILITY_BUTTON_INK_MATCH_THRESHOLD 0.99
constant EMPTY_STATE_NO_CONDITIONS sha256=5edb5da5a3078426782980c31d04756558925f24679f0025c21dc8d410b9b278
constant EMPTY_STATE_MATCH_THRESHOLD 0.985
function analyze_condition_details (png_bytes: 'bytes', *, registry: 'Sequence[ConditionTemplate] | None' = None) -> 'dict[str, Any]'
function analyze_condition_details_file (image_path: 'str | Path', *, registry: 'Sequence[ConditionTemplate] | None' = None) -> 'dict[str, Any]'
function analyze_ability_details_button_anchor (png_bytes: 'bytes') -> 'dict[str, Any]'
function analyze_race_day_ability_details_button_anchor (png_bytes: 'bytes', *, require_primary_action: 'bool' = True) -> 'dict[str, Any]'
function _new_result (source_sha256: 'str | None') -> 'dict[str, Any]'
function _abstained_field (evidence: 'dict[str, Any] | None' = None) -> 'dict[str, Any]'
function _field (value: 'str', confidence: 'float', evidence: 'dict[str, Any]') -> 'dict[str, Any]'
function _decode_png (png_bytes: 'bytes') -> 'np.ndarray | None'
function _to_canonical (image: 'np.ndarray', width: 'int', height: 'int') -> 'np.ndarray'
function _load_verified_template (path: 'Path', source_sha256: 'str') -> 'np.ndarray | None'
function _load_verified_ability_button_template (definition: 'AbilityButtonTemplate', roi: 'tuple[int, int, int, int]') -> 'np.ndarray | None'
function _load_verified_roi_template (path: 'Path', template_sha256: 'str', roi: 'tuple[int, int, int, int]') -> 'np.ndarray | None'
function _analyze_details_page (image: 'np.ndarray', template: 'np.ndarray') -> 'dict[str, Any]'
function _match_empty_state (image: 'np.ndarray') -> 'dict[str, Any]'
function _load_hint_card_template () -> 'tuple[np.ndarray, tuple[int, int, int, int], float] | None'
function _blank_region_verified (image: 'np.ndarray', roi: 'tuple[int, int, int, int]') -> 'bool'
function _match_registered_conditions (image: 'np.ndarray', template: 'np.ndarray', registry: 'Sequence[ConditionTemplate]', source_sha256: 'str') -> 'list[dict[str, Any]]'
function _roi_score (image: 'np.ndarray', template: 'np.ndarray', roi: 'tuple[int, int, int, int]') -> 'float'
function _roi_template_score (image: 'np.ndarray', reference: 'np.ndarray', roi: 'tuple[int, int, int, int]') -> 'float'
function _ability_button_ink_mask (crop: 'np.ndarray') -> 'np.ndarray'
function _binary_dice (left: 'np.ndarray', right: 'np.ndarray') -> 'float'
function _ability_button_circle (crop: 'np.ndarray') -> 'dict[str, Any]'
function _ability_button_structure_evidence (image: 'np.ndarray', roi: 'tuple[int, int, int, int]', references: 'Sequence[tuple[AbilityButtonTemplate, np.ndarray]]') -> 'dict[str, Any]'
class ConditionProbeExecutor (*, adb_factory: 'Callable[[], Any] | None' = None, main_menu_analyzer: 'Callable[[bytes], dict[str, Any]]' = analyze_main_menu_state, condition_analyzer: 'Callable[[str | Path], dict[str, Any]]' = analyze_condition_details_file) -> 'None'
function ConditionProbeExecutor.__init__ (self, *, adb_factory: 'Callable[[], Any] | None' = None, main_menu_analyzer: 'Callable[[bytes], dict[str, Any]]' = analyze_main_menu_state, condition_analyzer: 'Callable[[str | Path], dict[str, Any]]' = analyze_condition_details_file) -> 'None'
function ConditionProbeExecutor.run_once (self, *, execute: 'bool', confirm_token: 'str | None', screenshot_dir: 'str | Path | None' = None, settle_seconds: 'float' = 0.3) -> 'dict[str, Any]'
staticmethod ConditionProbeExecutor._capture (adb: 'Any', path: 'Path') -> 'dict[str, Any]'
staticmethod ConditionProbeExecutor._read_capture (path: 'Path') -> 'bytes | None'
function ConditionProbeExecutor._recover_close (self, adb: 'Any', screen_size: 'tuple[int, int]', settle_seconds: 'float') -> 'dict[str, Any]'
function ConditionProbeExecutor._stop_after_open (self, reason: 'str', *, adb: 'Any', screen_size: 'tuple[int, int]', settle_seconds: 'float', **extra: 'Any') -> 'dict[str, Any]'
staticmethod ConditionProbeExecutor._validate_condition_report (report: 'Any', details_sha256: 'str') -> 'tuple[dict[str, Any], float]'
staticmethod ConditionProbeExecutor._validate_page_evidence (evidence: 'Any') -> 'None'
staticmethod ConditionProbeExecutor._validate_condition_entry (condition: 'Any', source_sha256: 'str') -> 'None'
staticmethod ConditionProbeExecutor._validate_empty_state (empty_state: 'Any', page_confidence: 'float') -> 'None'
staticmethod ConditionProbeExecutor._validate_nonempty_conditions_empty_state (empty_state: 'Any') -> 'None'
staticmethod ConditionProbeExecutor._validate_abstained_empty_state (empty_state: 'Any') -> 'None'
staticmethod ConditionProbeExecutor._finite_number (value: 'Any', name: 'str') -> 'float'
staticmethod ConditionProbeExecutor._is_high_confidence_main_menu (observation: 'dict[str, Any]') -> 'bool'
function ConditionProbeExecutor._scaled_tap (self, section: 'str', name: 'str', screen_size: 'tuple[int, int]') -> 'dict[str, Any]'
staticmethod ConditionProbeExecutor._stop (reason: 'str', **extra: 'Any') -> 'dict[str, Any]'
staticmethod ConditionProbeExecutor._default_adb_factory () -> 'Any'
""",
    "parser_sidecar": r"""
import __future__ annotations
import - json,os
import pathlib Path
import typing Any
import core.auto_trainer.capture_adapter load_capture_group_raws
import core.auto_trainer.pacer_storage _glob,_io
import core.auto_trainer.state TRAINING_TYPES
import core.training_gain_reliability classify_reliable_exact_gain,validate_dynamic_gain_column
constant SIDECAR_SCHEMA_VERSION "ug_parent_training_options_sidecar.v1"
constant SUPPORT_RIGHT_LANE_SHADOW_SCHEMA_VERSION "support_right_lane_shadow_sidecar.v1"
constant LIVE_SUPPORT_RIGHT_LANE_SHADOW_ENABLED false
constant STAT_KEYS ["tuple",["speed","stamina","power","guts","wisdom","skill_pt"]]
constant _EXPECTED_TRAINING_GAIN_KEYS sha256=5dd32c325e7724210212155e1075c5fe792d2d962f9c78b867d9022b923a4511
constant _FRAGMENT_PRODUCTION_ALIASES {"no_new_fragments":"no_new_fragment"}
function _canonicalize_fragment_production (scenario_mechanics: 'dict[str, Any]') -> 'dict[str, Any]'
function build_training_options_sidecar (*, manifest_path: 'str | Path', execution_root: 'str | Path', actual_group_id: 'str', output_path: 'str | Path', parser: 'Any | None' = None, support_right_lane_recognizer: 'Any | None' = None, state_context: 'dict[str, Any] | None' = None, formal_capture: 'bool' = True, overwrite: 'bool' = False, pretty: 'bool' = False) -> 'dict[str, Any]'
function _validate_formal_sidecar_context (*, state_context: 'dict[str, Any] | None', group_turn: 'Any', formal_capture: 'bool') -> 'None'
function _aggregate_grand_masters_fragment_layers (options: 'list[dict[str, Any]]') -> 'None'
function _stable_fragment_slot_state (observed: 'list[dict[str, Any]]') -> 'str | None'
function _default_parser () -> 'Any'
function _parse_for_scenario (parser: 'Any', image_path: 'str | Path', scenario: 'str | None') -> 'Any'
function _default_support_right_lane_recognizer () -> 'Any'
function _build_support_right_lane_shadow (*, image_path: 'Path', source_sha256: 'Any', option: 'dict[str, Any]', recognizer: 'Any') -> 'dict[str, Any]'
function _abstained_support_right_lane_shadow (*, reason: 'str', source_sha256: 'str | None', recognizer_schema_version: 'Any' = None) -> 'dict[str, Any]'
function _apply_stable_precheck_gain_consensus (*, option: 'dict[str, Any]', parser: 'Any', execution_root: 'Path', tab: 'str', scenario: 'str | None' = 'grand_masters') -> 'dict[str, Any] | None'
function _with_stable_conserved_fields (option: 'dict[str, Any]', accepted: 'dict[str, int]', expected_keys: 'set[str]') -> 'dict[str, int]'
function _canonical_conserved_field_is_reliable (column: 'dict[str, Any] | None', value: 'int') -> 'bool'
function _demote_ambiguous_precheck_primary (option: 'dict[str, Any]', tab: 'str') -> 'None'
function _precheck_field_vote_state (option: 'dict[str, Any]', key: 'str') -> 'str'
function _precheck_field_observed_value (option: 'dict[str, Any]', key: 'str') -> 'int | None'
function _accepted_precheck_gain_fields (option: 'dict[str, Any]', expected_keys: 'set[str]') -> 'dict[str, int]'
function _column_accepted_components_are_reliable (column: 'dict[str, Any]') -> 'bool'
function _normalize_parsed_option (parsed: 'Any', *, fallback_tab: 'str', scenario: 'str | None' = 'grand_masters') -> 'dict[str, Any]'
function _apply_scenario_context_to_option (option: 'dict[str, Any]', state_context: 'dict[str, Any] | None') -> 'None'
function _passion_zone_is_explicitly_enabled (scenario_state: 'dict[str, Any]') -> 'bool'
function _promote_self_consistent_layered_totals (option: 'dict[str, Any]') -> 'None'
function _clean_stats_mapping (values: 'Any') -> 'dict[str, int]'
function _collect_identity_candidates (support_slots: 'list[Any]') -> 'list[dict[str, Any]]'
function _empty_gain_breakdown () -> 'dict[str, dict[str, Any]]'
function _build_gain_breakdown (*, stats_gain: 'dict[str, int]', base_gain: 'dict[str, int]', fragment_or_scenario_gain: 'dict[str, int]', total_gain: 'dict[str, int]', stats_gain_ocr: 'dict[str, Any] | None', unknown_fields: 'list[Any]') -> 'dict[str, dict[str, Any]]'
function _stats_gain_columns_by_attr (stats_gain_ocr: 'dict[str, Any] | None') -> 'dict[str, dict[str, Any]]'
function _gain_breakdown_confidence (*, reliable: 'bool', partial: 'bool', status: 'str', column: 'dict[str, Any] | None', unknown_fields: 'list[Any]') -> 'float'
function _clean_fragments (values: 'Any') -> 'list[dict[str, Any]]'
function _clean_json_object (value: 'Any') -> 'dict[str, Any]'
function _clean_json_value (value: 'Any') -> 'Any'
function _append_unknown (unknown_fields: 'list[Any]', field: 'str') -> 'None'
function _remove_unknown (unknown_fields: 'list[Any]', field: 'str') -> 'None'
function _optional_int (value: 'Any') -> 'int | None'
function _bounded_optional_count (value: 'Any') -> 'int | None'
function _stats_gain_is_unreliable (data: 'dict[str, Any]', unknown_fields: 'list[Any]') -> 'bool'
function _partial_stats_gain_is_usable (stats_gain: 'dict[str, Any]', stats_gain_ocr: 'dict[str, Any] | None') -> 'bool'
function _reliable_exact_stats_gain (stats_gain: 'dict[str, Any]', stats_gain_ocr: 'dict[str, Any] | None') -> 'dict[str, int]'
function _dynamic_gain_is_reliable (stats_gain_ocr: 'dict[str, Any] | None', column: 'dict[str, Any] | None', key: 'str', value: 'Any') -> 'bool'
""",
    "dashboard": r"""
import __future__ annotations
import - json
import pathlib Path
import typing Any
constant TRAINING_TYPES ["tuple",["speed","stamina","power","guts","wisdom"]]
constant ROUTE_DIRS ["tuple",["advance","race_route","event_choice","speed_toggle"]]
constant DECISION_UNRELIABLE_FIELDS ["set",["hint_detection_unreliable","local_template_incomplete","stats_gain_partial","stats_gain_unreliable"]]
constant DEFAULT_DASHBOARD_RUN_LIMIT 20
constant DASHBOARD_FEATURED_RUN_LIMIT 1
constant DASHBOARD_FEATURE_SCAN_LIMIT 200
constant DASHBOARD_TURN_LOAD_LIMIT 8
function build_dashboard_snapshot (runs_root: 'str | Path', *, workspace_root: 'str | Path', limit: 'int' = 20) -> 'dict[str, Any]'
function _has_multiple_turn_records (path: 'Path') -> 'bool'
function summarize_run (run_dir: 'str | Path', *, workspace_root: 'str | Path', turn_limit: 'int | None' = None) -> 'dict[str, Any]'
function _run_display_text (run_id: 'str', turns: 'list[dict[str, Any]]', standalone: 'dict[str, Any]', recent_logs: 'list[dict[str, Any]]', total_turn_count: 'int | None' = None) -> 'tuple[str, str]'
function _calendar_display_title (game_state: 'dict[str, Any]') -> 'str'
function _calendar_period_text (value: 'Any') -> 'str'
function _format_period_id (text: 'str') -> 'str'
function _month_label (value: 'str') -> 'str'
function _calendar_period_from_dict (value: 'dict[str, Any]') -> 'str'
function _year_label (value: 'Any') -> 'str'
function _half_label (value: 'Any') -> 'str'
function _standalone_display_title (run_id: 'str', standalone: 'dict[str, Any]', recent_logs: 'list[dict[str, Any]]') -> 'str'
function _standalone_kind (run_id: 'str') -> 'str'
function summarize_turn (turn_dir: 'str | Path', *, workspace_root: 'str | Path') -> 'dict[str, Any]'
function _summarize_capture (turn_dir: 'Path', workspace: 'Path') -> 'dict[str, Any]'
function _summarize_raw_tab_options (capture_dir: 'Path', workspace: 'Path') -> 'list[dict[str, Any]]'
function _summarize_capture_screenshots (capture_dir: 'Path', workspace: 'Path') -> 'list[dict[str, Any]]'
function _capture_screenshot_summary (path: 'Path', workspace: 'Path') -> 'dict[str, Any]'
function _capture_screenshot_label (name: 'str', training_type: 'str', kind: 'str') -> 'str'
function _summarize_training_option (option: 'dict[str, Any]', capture_dir: 'Path', workspace: 'Path') -> 'dict[str, Any]'
function _reliable_failure_rate (value: 'Any', unknown_fields: 'list[Any]') -> 'int | None'
function _reliable_count (value: 'Any', unknown_fields: 'list[Any]', unreliable_fields: 'set[str]') -> 'int | None'
function _summarize_support_right_lane_shadow (value: 'Any') -> 'dict[str, Any]'
function _reliable_stats_gain (value: 'Any', unknown_fields: 'list[Any]') -> 'dict[str, Any]'
function _dict_or_empty (value: 'Any') -> 'dict[str, Any]'
function _decision_summary_status (unknown_fields: 'list[Any]') -> 'str'
function _decision_summary_label (unknown_fields: 'list[Any]') -> 'str'
function _summarize_stats_gain_ocr (value: 'Any') -> 'dict[str, Any] | None'
function _summarize_support_slots (value: 'Any') -> 'list[dict[str, Any]]'
function _summarize_support_identity (slot: 'dict[str, Any]') -> 'dict[str, Any]'
function _summarize_support_bond_bar (value: 'Any') -> 'dict[str, Any]'
function _support_identity_summary (support_slots: 'list[dict[str, Any]]') -> 'dict[str, Any]'
function _support_identity_annotation_status (slot: 'dict[str, Any]') -> 'str'
function _support_identity_candidate_name (slot: 'dict[str, Any]') -> 'str'
function _support_identity_annotation_label (*, candidate_name: 'str', annotation_status: 'str', card_id: 'Any') -> 'str'
function _collect_identity_candidates (support_slots: 'Any') -> 'list[dict[str, Any]]'
function _summarize_game_state (turn_dir: 'Path') -> 'dict[str, Any]'
function _summarize_decision (turn_dir: 'Path') -> 'dict[str, Any]'
function _summarize_execution (turn_dir: 'Path') -> 'dict[str, Any]'
function _summarize_route (route_dir: 'Path', workspace: 'Path') -> 'dict[str, Any]'
function _summarize_standalone_run (run_dir: 'Path', workspace: 'Path') -> 'dict[str, Any]'
function _capture_status (capture_dir: 'Path', sidecar_path: 'Path', sidecar: 'Any', options: 'Any') -> 'tuple[str, str]'
function _candidate_rejected_reason (item: 'dict[str, Any]') -> 'str | None'
function _resolve_capture_image (raw_capture: 'dict[str, Any]', capture_dir: 'Path') -> 'Path | None'
function _resolve_training_option_image (training_type: 'Any', raw_capture: 'dict[str, Any]', capture_dir: 'Path') -> 'Path | None'
function _image_belongs_to_other_training_type (path: 'Path | None', training_type: 'Any') -> 'bool'
function _load_json (path: 'Path') -> 'Any'
function _load_first_json (*paths: 'Path') -> 'Any'
function _first_manifest_group (manifest: 'dict[str, Any]') -> 'dict[str, Any]'
function _current_screenshot (turn_dir: 'Path', workspace: 'Path') -> 'str | None'
function _task_steps (turn_dir: 'Path', workspace: 'Path') -> 'list[dict[str, Any]]'
function _capture_step_reason (capture: 'dict[str, Any]') -> 'str'
function _summarize_safety_checks (checks: 'Any', workspace: 'Path | None') -> 'list[dict[str, Any]]'
function _first_tap (tap_plan: 'Any') -> 'dict[str, Any] | None'
function _last_safety_check (checks: 'Any') -> 'dict[str, Any] | None'
function _route_label (name: 'str') -> 'str'
function _summarize_recent_logs (run_dir: 'Path', *, max_lines: 'int' = 80) -> 'list[dict[str, Any]]'
function _turn_sort_key (path: 'Path') -> 'tuple[int, str]'
function _turn_index_from_name (name: 'str') -> 'int | None'
function _looks_like_turn_dir (path: 'Path') -> 'bool'
function _rel (path: 'Path', workspace: 'Path') -> 'str'
function _get (data: 'dict[str, Any]', *keys: 'str') -> 'Any'
function _int_or_none (value: 'Any') -> 'int | None'
""",
    "terminal_skill_lifecycle": r"""
import __future__ annotations
import - hashlib,json,os,re,stat
import pathlib Path
import typing Any,Mapping
import core.skill_batch_purchase validate_skill_batch_plan,validate_skill_inventory_packet
import core.skill_purchase_plan_promotion validate_local_auto_skill_batch_inputs
import core.skill_batch_completion load_batch_final_evidence
constant _SHA256_RE ["pattern","^[0-9a-f]{64}$",32]
constant _ROOT_NAME "terminal_skill_lifecycle.json"
constant _ROOT_SCHEMA "uma.terminal_skill_lifecycle.v1"
constant _RECEIPT_SCHEMA "uma.terminal_skill_lifecycle_receipt.v1"
constant _IMPLEMENTED_PHASES ["tuple",["terminal_handoff","capture_plan","plan_promotion","selection","final_confirmation","close_success","return_after_purchase","supervisor_resume"]]
constant _SAFE_RESOURCE_CHECKS {"uses_carrots":false,"uses_clocks":false,"uses_paid_currency":false,"uses_skill_points_only":true}
constant _ATOMIC_TERMINAL_PHASES sha256=4a202866747074f83b65e77dd2626c3ae0f0c2f5e66dc364be1ae1a08fda12f3
class TerminalSkillLifecycleError (code: 'str')
function TerminalSkillLifecycleError.__init__ (self, code: 'str')
function _canonical_json_bytes (value: 'Mapping[str, Any]') -> 'bytes'
function _producer_canonical_sha (value: 'Mapping[str, Any]') -> 'str'
function _sha256_file (path: 'Path') -> 'str'
function _is_reparse_stat (value: 'os.stat_result') -> 'bool'
function _reject_existing_reparse_points (path: 'Path') -> 'None'
function _require_inside_root (path: 'Path', *, allowed_run_root: 'Path', code: 'str', allow_missing_tail: 'bool' = False) -> 'Path'
function _require_sha256 (value: 'str', *, code: 'str') -> 'None'
function _load_canonical_json (path: 'Path', *, invalid_code: 'str') -> 'dict[str, Any]'
function _json_object (pairs: 'list[tuple[str, Any]]') -> 'dict[str, Any]'
function _load_strict_json (path: 'Path', *, invalid_code: 'str') -> 'dict[str, Any]'
function _validate_handoff (payload: 'Mapping[str, Any]') -> 'None'
function _stored_file (value: 'Any', expected_sha: 'Any', *, allowed_run_root: 'Path', code: 'str') -> 'Path'
function _relative (path: 'Path', root: 'Path') -> 'str'
function _promotion_input (value: 'Mapping[str, Any] | None', key: 'str', *, code: 'str') -> 'Any'
function _validate_plan_promotion (purchase_plan: 'Mapping[str, Any]', *, allowed_run_root: 'Path', state: 'Mapping[str, Any]', inputs: 'Mapping[str, Any] | None') -> 'dict[str, Any]'
function _receipt_name (sequence: 'int', phase: 'str') -> 'str'
function _validate_atomic_terminal_phase (phase: 'str', report: 'Mapping[str, Any]', *, allowed_run_root: 'Path', state: 'Mapping[str, Any]', inputs: 'Mapping[str, Any] | None') -> 'dict[str, Any]'
function _validate_supervisor_resume (report: 'Mapping[str, Any]', *, allowed_run_root: 'Path', lifecycle: 'Mapping[str, Any]', lifecycle_root_path: 'Path | None') -> 'dict[str, Any]'
function _validate_phase_report (phase: 'str', report: 'Mapping[str, Any]', *, allowed_run_root: 'Path', lifecycle: 'Mapping[str, Any]', state: 'Mapping[str, Any]', checkpoint_path: 'Path | None', expected_checkpoint_sha256: 'str | None', promotion_inputs: 'Mapping[str, Any] | None' = None, atomic_inputs: 'Mapping[str, Any] | None' = None, lifecycle_root_path: 'Path | None' = None) -> 'dict[str, Any]'
function _write_exclusive (path: 'Path', payload: 'Mapping[str, Any]') -> 'None'
function initialize_terminal_skill_lifecycle (*, allowed_run_root: 'Path', lifecycle_dir: 'Path', run_session_id: 'str', handoff_report_path: 'Path', expected_handoff_report_sha256: 'str') -> 'Path'
function _load_root (*, allowed_run_root: 'Path', lifecycle_dir: 'Path', run_session_id: 'str') -> 'tuple[dict[str, Any], Path]'
function _receipt_state (*, allowed_run_root: 'Path', lifecycle_dir: 'Path', lifecycle: 'Mapping[str, Any]') -> 'tuple[int, str, str, dict[str, Any]]'
function load_terminal_skill_lifecycle (*, allowed_run_root: 'Path', lifecycle_dir: 'Path', run_session_id: 'str') -> 'dict[str, object]'
function record_terminal_skill_phase (*, allowed_run_root: 'Path', lifecycle_dir: 'Path', run_session_id: 'str', phase: 'str', report_path: 'Path', expected_report_sha256: 'str', checkpoint_path: 'Path | None' = None, expected_checkpoint_sha256: 'str | None' = None, source_report_path: 'Path | None' = None, expected_source_report_sha256: 'str | None' = None, review_path: 'Path | None' = None, expected_review_sha256: 'str | None' = None, evidence_path: 'Path | None' = None, expected_evidence_sha256: 'str | None' = None, expected_skill_session_id: 'str | None' = None, expected_capture_batch_id: 'str | None' = None, atomic_session_receipt_path: 'Path | None' = None, expected_atomic_session_receipt_sha256: 'str | None' = None) -> 'Path'
constant __all__ ["TerminalSkillLifecycleError","initialize_terminal_skill_lifecycle","load_terminal_skill_lifecycle","record_terminal_skill_phase"]
""",
    "orchestrator": r"""
import __future__ annotations
import - hashlib,json,re
import dataclasses dataclass,replace
import pathlib Path
import typing Any,Callable
import core.auto_trainer.career_goal_ledger CareerGoalLedger,CareerGoalLedgerError,CareerGoalLedgerStore
import core.auto_trainer.config UGParentGoal
import core.auto_trainer.event_choice_route EventChoiceExecutor,EventChoicePolicy
import core.auto_trainer.executor TrainingActionExecutor
import core.auto_trainer.live_loop UGParentTrainingLoop
import core.auto_trainer.race_route RaceRouteExecutor,RaceRoutePlanner,RaceRoutePolicy,RaceRouteSession,is_race_scene_wait_result
import core.auto_trainer.race_calendar RaceCalendar,RaceCalendarError,career_global_turn
import core.auto_trainer.race_plan RacePlan
import core.auto_trainer.race_scheduler OpportunityConstrainedRaceScheduler,RaceEligibilityEvidence,RaceScheduleDecision,RaceSchedulerError,RaceSchedulingState,race_schedule_decision_to_dict
import core.auto_trainer.safe_advance SafeAdvanceExecutor
import core.auto_trainer.skip_session RunSkipSession
import core.auto_trainer.route_transition_session RouteTransitionSession
import core.auto_trainer.skill_handoff SkillHandoffResumeAuthorization,SkillHandoffSession
import core.auto_trainer.state TrainingTurnState
import core.coordinates CoordinateConfig
import core.screen_text analyze_screen_text
function _scenario_mandatory_race_ids (scenario_state: 'dict[str, Any]') -> 'tuple[str, ...]'
constant FINAL_PHASE_TRAINING_SCREENS ["set",["final_phase_training_menu","final_phase_training_tab"]]
constant FINAL_PHASE_MAIN_SCREENS ["set",["final_phase_main_menu"]]
constant _SHA256_RE ["pattern","[0-9a-f]{64}\\Z",32]
function _fan_count_from_state (scenario_state: 'dict[str, Any]') -> 'int | None'
function _race_eligibility_from_state (scenario_state: 'dict[str, Any]') -> 'dict[str, RaceEligibilityEvidence]'
class AutonomousOrchestratorPolicy (execute_training_confirm: 'bool' = False, training_confirm_token: 'str | None' = None, execute_safe_advance: 'bool' = False, safe_advance_confirm_token: 'str | None' = None, allow_choose_event: 'bool' = False, execute_event_choice: 'bool' = False, event_choice_confirm_token: 'str | None' = None, event_choice: 'str' = 'top', allow_enter_race: 'bool' = False, allow_enter_race_from_main_menu: 'bool' = False, allow_leave_race_list: 'bool' = False, allow_select_visible_g1: 'bool' = False, allow_scan_race_list_for_g1: 'bool' = False, allow_confirm_race: 'bool' = False, allow_quick_result: 'bool' = False, allow_skip_race_scene: 'bool' = False, allow_result_continue: 'bool' = False, allow_locked_race_entry: 'bool' = False, execute_race_route: 'bool' = False, race_route_confirm_token: 'str | None' = None, race_scene_wait_limit: 'int' = 25, allow_team_formation_confirm: 'bool' = False, resync_route_transition: 'bool' = False, skill_handoff_authorization: 'SkillHandoffResumeAuthorization | None' = None, skill_handoff_session: 'SkillHandoffSession | None' = None, visible_text: 'str | None' = None) -> None
class DefaultOrchestratorRoutes (*, goal: 'UGParentGoal', run_dir: 'Path', adb_factory: 'Callable[[], Any] | None' = None) -> 'None'
function DefaultOrchestratorRoutes.__init__ (self, *, goal: 'UGParentGoal', run_dir: 'Path', adb_factory: 'Callable[[], Any] | None' = None) -> 'None'
function DefaultOrchestratorRoutes.run_training_turn (self, state: 'TrainingTurnState', **kwargs: 'Any') -> 'dict[str, Any]'
function DefaultOrchestratorRoutes.run_safe_once (self, image_path: 'str | Path', **kwargs: 'Any') -> 'dict[str, Any]'
function DefaultOrchestratorRoutes.run_event_once (self, image_path: 'str | Path', **kwargs: 'Any') -> 'dict[str, Any]'
function DefaultOrchestratorRoutes.run_race_route (self, image_path: 'str | Path', **kwargs: 'Any') -> 'dict[str, Any]'
class UGParentAutonomousOrchestrator (*, goal: 'UGParentGoal', run_dir: 'str | Path', routes: 'Any | None' = None, screen_detector: 'Callable[..., str] | None' = None, adb_factory: 'Callable[[], Any] | None' = None, race_calendar: 'RaceCalendar | None' = None, race_plan: 'RacePlan | None' = None, goal_ledger_store: 'CareerGoalLedgerStore | None' = None, race_scheduler: 'OpportunityConstrainedRaceScheduler | None' = None, career_goal_ledger_path: 'str | Path | None' = None) -> 'None'
function UGParentAutonomousOrchestrator.__init__ (self, *, goal: 'UGParentGoal', run_dir: 'str | Path', routes: 'Any | None' = None, screen_detector: 'Callable[..., str] | None' = None, adb_factory: 'Callable[[], Any] | None' = None, race_calendar: 'RaceCalendar | None' = None, race_plan: 'RacePlan | None' = None, goal_ledger_store: 'CareerGoalLedgerStore | None' = None, race_scheduler: 'OpportunityConstrainedRaceScheduler | None' = None, career_goal_ledger_path: 'str | Path | None' = None) -> 'None'
property UGParentAutonomousOrchestrator.race_scheduling_enabled (self) -> 'bool'
function UGParentAutonomousOrchestrator.requires_main_menu_schedule (self, *, career_state: 'TrainingTurnState | None' = None) -> 'bool'
function UGParentAutonomousOrchestrator._calendar_turn_from_anchor (self, career_state: 'TrainingTurnState', source_sha: 'str') -> 'int'
function UGParentAutonomousOrchestrator.plan_ready_main_menu (self, *, career_state: 'TrainingTurnState', source_frame_sha256: 'str') -> 'RaceScheduleDecision'
function UGParentAutonomousOrchestrator.run (self, *, initial_state: 'TrainingTurnState | None' = None, screenshot_path: 'str | Path | None' = None, screen_hint: 'str | None' = None, sidecar_path: 'str | Path | None' = None, policy: 'AutonomousOrchestratorPolicy | None' = None, mode: 'str' = 'dry-run', max_turns: 'int' = 1, max_route_steps: 'int' = 1, min_decision_confidence: 'float' = 0.8) -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._run_training (self, report: 'dict[str, Any]', *, state: 'TrainingTurnState', policy: 'AutonomousOrchestratorPolicy', mode: 'str', max_turns: 'int', min_decision_confidence: 'float', sidecar_path: 'str | Path | None', screen_label: 'str' = 'training_menu', completed_stop_reason: 'str' = 'turn_completed') -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._run_final_phase_policy (self, report: 'dict[str, Any]', *, screen: 'str', state: 'TrainingTurnState | None', screenshot_path: 'str | Path | None') -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._final_phase_decision (self, *, screen: 'str', state: 'TrainingTurnState | None') -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._final_phase_rest_tap_plan (self, screen: 'str') -> 'list[dict[str, Any]]'
function UGParentAutonomousOrchestrator._best_final_phase_target (self, state: 'TrainingTurnState | None') -> 'str'
staticmethod UGParentAutonomousOrchestrator._tap_record (section: 'str', name: 'str') -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._run_safe_advance (self, report: 'dict[str, Any]', *, image_path: 'Path', policy: 'AutonomousOrchestratorPolicy', mode: 'str', recovery: 'bool' = False, career_state: 'TrainingTurnState | None' = None) -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._run_event_choice (self, report: 'dict[str, Any]', *, image_path: 'Path', policy: 'AutonomousOrchestratorPolicy', mode: 'str', recovery: 'bool' = False) -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._run_race_route (self, report: 'dict[str, Any]', *, image_path: 'Path', policy: 'AutonomousOrchestratorPolicy', mode: 'str', max_route_steps: 'int', planned_race_ids: 'tuple[str, ...]' = (), schedule_packet_sha256: 'str | None' = None) -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._screen_for (self, *, initial_state: 'TrainingTurnState | None', screenshot_path: 'str | Path | None', screen_hint: 'str | None', visible_text: 'str | None') -> 'str'
staticmethod UGParentAutonomousOrchestrator._detect_screen (**kwargs: 'Any') -> 'str'
staticmethod UGParentAutonomousOrchestrator._normalize_screen (screen: 'str | None') -> 'str'
staticmethod UGParentAutonomousOrchestrator._is_dangerous_screen (screen: 'str') -> 'bool'
staticmethod UGParentAutonomousOrchestrator._planned_tap (result: 'dict[str, Any]') -> 'bool'
function UGParentAutonomousOrchestrator._append_tool_step (self, report: 'dict[str, Any]', *, tool: 'str', screen: 'str', image_path: 'Path', result: 'dict[str, Any]', reason: 'str') -> 'None'
function UGParentAutonomousOrchestrator._base_report (self, *, mode: 'str', max_turns: 'int', min_decision_confidence: 'float', screenshot_path: 'str | Path | None', sidecar_path: 'str | Path | None') -> 'dict[str, Any]'
function UGParentAutonomousOrchestrator._finish (self, report: 'dict[str, Any]', *, status: 'str', stop_reason: 'str', next_recommendation: 'str | None' = None) -> 'dict[str, Any]'
staticmethod UGParentAutonomousOrchestrator._recommendation_for_stop (reason: 'str') -> 'str'
staticmethod UGParentAutonomousOrchestrator._visible_text_is_final_phase (visible_text: 'Any') -> 'bool'
staticmethod UGParentAutonomousOrchestrator._training_menu_precheck_accepts (screenshot_path: 'Any') -> 'bool'
""",
    "career_setup_perception": r"""
import __future__ annotations
import - csv,hashlib,io,re,subprocess
import pathlib Path
import - cv2,numpy=np
import core.auto_trainer.career_setup_allowlist CareerSetupAllowlist,IdentityEvidence
import core.auto_trainer.career_setup_contracts CareerSetupPagePacket
import core.auto_trainer.career_setup_friend_support analyze_friend_support_structure
import core.auto_trainer.career_start_safety LocalizedOcrToken,TesseractTsvTokenReader
import core.auto_trainer.frame_safety LocalRapidOCRScreenTextReader
import core.auto_trainer.safe_advance SafeAdvancePlanner
import core.perception Perception
import core.character_names character_candidates,match_character_name
import core.name_match is_confident,match_character
import core.skill_acquisition_parser _read_name_rapidocr,resolve_tesseract_runtime
constant TRAINEE_SEARCH_BBOX ["tuple",[15,630,705,1030]]
constant TRAINEE_NAME_BBOX ["tuple",[35,410,170,447]]
constant TRAINEE_MATCH_THRESHOLD 0.94
constant TRAINEE_MATCH_MARGIN 0.1
constant PARENT_MATCH_THRESHOLD 0.94
constant SUPPORT_MATCH_THRESHOLD 0.94
constant _FORBIDDEN_START_TERMS ["tuple",["胡萝卜","萝卜","恢复TP","恢复体力","购买","购入","付费","有偿","充值","支付","商店","商城"]]
constant _AUTO_SELECT_CONFIRM_TERMS ["tuple",["自动选择确认","是否重置当前选择","统一选择继承优俊少女","包含借用","借用会消耗金币"]]
function _decode_and_normalize (png_bytes: 'bytes') -> 'np.ndarray | None'
function _load_identity_template (evidence: 'IdentityEvidence') -> 'np.ndarray'
function _nms_two_scores (response: 'np.ndarray', template_size: 'tuple[int, int]') -> 'tuple[float, tuple[int, int], float]'
function _trainee_green_selection_marker (frame: 'np.ndarray', *, x: 'int', y: 'int', width: 'int', height: 'int') -> 'tuple[bool, tuple[float, float, float, float]]'
function _normalize_name (raw_text: 'str') -> 'str | None'
function _read_trainee_name (frame: 'np.ndarray') -> 'tuple[str | None, str, str]'
class CareerSetupPerceptor (allowlist: 'CareerSetupAllowlist', token_reader: 'object | None' = None, screen_text_reader: 'object | None' = None) -> 'None'
function CareerSetupPerceptor.__init__ (self, allowlist: 'CareerSetupAllowlist', token_reader: 'object | None' = None, screen_text_reader: 'object | None' = None) -> 'None'
function CareerSetupPerceptor._read_tokens (self, png_bytes: 'bytes') -> 'tuple[LocalizedOcrToken, ...]'
function CareerSetupPerceptor._read_screen_tokens (self, frame: 'np.ndarray') -> 'tuple[tuple[str, tuple[int, int, int, int]], ...]'
function CareerSetupPerceptor._modal_confirm_button (self, frame: 'np.ndarray', perception: 'dict[str, object]', *, required_terms: 'tuple[str, ...]') -> 'tuple[int, int, int, int] | None'
function CareerSetupPerceptor._auto_select_confirm_button (self, frame: 'np.ndarray', perception: 'dict[str, object]') -> 'tuple[int, int, int, int] | None'
function CareerSetupPerceptor._support_auto_formation_confirm_button (self, frame: 'np.ndarray', perception: 'dict[str, object]') -> 'tuple[int, int, int, int] | None'
function CareerSetupPerceptor._auto_selected_inheritance_page (self, frame: 'np.ndarray', continue_button: 'tuple[int, int]') -> 'bool'
function CareerSetupPerceptor._filled_inheritance_auto_select_button (self, frame: 'np.ndarray', continue_button: 'tuple[int, int]') -> 'tuple[int, int, int, int] | None'
function CareerSetupPerceptor._support_auto_formation_button (self, frame: 'np.ndarray', *, page_match: 'bool', empty_friend: 'tuple[int, int] | None') -> 'tuple[int, int, int, int] | None'
function CareerSetupPerceptor._auto_formed_support_deck (self, frame: 'np.ndarray', *, page_match: 'bool', empty_friend: 'tuple[int, int] | None') -> 'bool'
staticmethod CareerSetupPerceptor._training_points_equation (tokens: 'tuple[tuple[str, tuple[int, int, int, int]], ...]') -> 'bool'
staticmethod CareerSetupPerceptor._invalid_packet (png_bytes: 'bytes', family: 'str') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_trainee (self, png_bytes: 'bytes') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_inheritance (self, png_bytes: 'bytes', *, allow_auto_selected: 'bool' = False, allow_filled_auto_select: 'bool' = False) -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_support (self, png_bytes: 'bytes', *, allow_auto_formed: 'bool' = False) -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_start_confirm (self, png_bytes: 'bytes') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_friend_support (self, png_bytes: 'bytes') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_shorten_settings (self, png_bytes: 'bytes') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_career_opening (self, png_bytes: 'bytes') -> 'CareerSetupPagePacket'
function CareerSetupPerceptor.analyze_expected (self, png_bytes: 'bytes', status: 'str') -> 'CareerSetupPagePacket'
constant __all__ ["CareerSetupPerceptor"]
""",
}


@pytest.fixture(scope="module")
def modules():
    with backend_imports(PACER):
        yield {key: importlib.import_module("core.auto_trainer." + key) for key in CONTRACTS}


@pytest.mark.parametrize("name", CONTRACTS)
def test_facade_contract(modules, name):
    module = modules[name]
    bindings = set()
    for row in CONTRACTS[name].strip().splitlines():
        kind, symbol, expected = row.split(" ", 2)
        if kind == "import":
            for entry in expected.split(","):
                source, _, alias = entry.partition("=")
                bindings.add(alias or source)
                origin = importlib.import_module(source if symbol == "-" else symbol)
                value = origin if symbol == "-" else getattr(origin, source)
                assert getattr(module, alias or source) is value
            continue
        top, _, member = symbol.partition(".")
        bindings.add(top)
        value = getattr(module, top)
        if kind == "constant":
            assert _constant_text(value) == expected, symbol
            continue
        if member:
            value = inspect.getattr_static(value, member)
            assert type(value).__name__ == kind, symbol
            if isinstance(value, property):
                value = value.fget
            elif isinstance(value, staticmethod):
                value = value.__func__
        assert value.__module__ == module.__name__
        assert value.__qualname__ == symbol
        assert _signature(module, value) == expected, symbol
    assert {k for k in vars(module) if not k.startswith("_")} == {k for k in bindings if not k.startswith("_")}


def test_condition_details_and_decoder_patch(modules, monkeypatch):
    probe = modules["condition_probe"]
    monkeypatch.delitem(sys.modules, probe.__name__)
    image = probe.TEMPLATE_ROOT / "ability_details.png"
    result = probe.analyze_condition_details_file(image)
    assert not result["abstained"]
    assert [item["condition_id"] for item in result["conditions"]] == ["chubby_tendency"]
    decoder = Mock(return_value=None)
    monkeypatch.setattr(probe, "_decode_png", decoder)
    assert probe.analyze_condition_details_file(image)["errors"] == ["decode_failed"]
    decoder.assert_called_once_with(image.read_bytes())


def test_sidecar_rejects_mismatched_capture_before_parsing(modules, tmp_path, monkeypatch):
    sidecar = modules["parser_sidecar"]
    monkeypatch.delitem(sys.modules, sidecar.__name__)
    loader = Mock(return_value={"speed": {"turn_index": 5}})
    monkeypatch.setattr(sidecar, "load_capture_group_raws", loader)
    args = dict(manifest_path="manifest.json", execution_root=tmp_path, actual_group_id="g")
    with pytest.raises(ValueError, match="^capture_context_turn_mismatch$"):
        sidecar.build_training_options_sidecar(**args, output_path=tmp_path / "out", state_context={"turn": 4})
    loader.assert_called_once_with(**args, formal_capture=True)
    assert not (tmp_path / "out").exists()


def test_dashboard_snapshot_dispatch(modules, tmp_path, monkeypatch):
    dashboard = modules["dashboard"]
    monkeypatch.delitem(sys.modules, dashboard.__name__)
    run = tmp_path / "run"
    run.mkdir()
    summary = Mock(return_value={"run_id": "patched"})
    monkeypatch.setattr(dashboard, "summarize_run", summary)
    assert dashboard.build_dashboard_snapshot(tmp_path, workspace_root=tmp_path) == {
        "schema_version": "ug_parent_dashboard.v1", "runs_root": ".", "run_count": 1,
        "total_run_count": 1, "runs": [{"run_id": "patched"}],
    }
    summary.assert_called_once_with(run, workspace_root=tmp_path, turn_limit=8)


def test_lifecycle_rejects_changed_handoff(modules, tmp_path, monkeypatch):
    lifecycle = modules["terminal_skill_lifecycle"]
    monkeypatch.delitem(sys.modules, lifecycle.__name__)
    handoff = tmp_path / "handoff.json"
    handoff.write_bytes(b"{}")
    digest = Mock(return_value="a" * 64)
    monkeypatch.setattr(lifecycle, "_sha256_file", digest)
    with pytest.raises(lifecycle.TerminalSkillLifecycleError, match="^handoff_report_sha_mismatch$"):
        lifecycle.initialize_terminal_skill_lifecycle(
            allowed_run_root=tmp_path, lifecycle_dir=tmp_path / "lifecycle", run_session_id="run",
            handoff_report_path=handoff, expected_handoff_report_sha256="b" * 64,
        )
    digest.assert_called_once_with(handoff)
    assert not (tmp_path / "lifecycle").exists()


def test_lifecycle_roundtrip_and_receipt_chain(modules, tmp_path):
    lifecycle = modules["terminal_skill_lifecycle"]
    source = tmp_path / "frame.png"
    source.write_bytes(b"evidence")
    handoff = tmp_path / "handoff.json"
    handoff.write_text(json.dumps({
        "schema_version": "uma.terminal_skill_handoff_progress.v1", "phase": "terminal_skill",
        "handoff_ready": True, "source_image_path": source.name,
        "source_image_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "purchase_executed": False,
        "action_eligible": False, "next_required_phase": "full_page_capture_required",
    }), encoding="utf-8")
    scope = dict(allowed_run_root=tmp_path, lifecycle_dir=tmp_path / "lifecycle", run_session_id="run")
    path = lifecycle.initialize_terminal_skill_lifecycle(
        **scope, handoff_report_path=handoff, expected_handoff_report_sha256=hashlib.sha256(handoff.read_bytes()).hexdigest(),
    )
    assert lifecycle.load_terminal_skill_lifecycle(**scope) == json.loads(path.read_bytes())
    assert json.loads(path.read_bytes())["phase_receipts"] == []
    (path.parent / "receipt-999-selection.json").write_bytes(b"{}")
    with pytest.raises(lifecycle.TerminalSkillLifecycleError, match="^receipt_chain_invalid$"):
        lifecycle.load_terminal_skill_lifecycle(**scope)


def test_orchestrator_resource_stop_report(modules, tmp_path, monkeypatch):
    orchestrator = modules["orchestrator"]
    monkeypatch.delitem(sys.modules, orchestrator.__name__)
    check = Mock(return_value={"dangerous": True})
    monkeypatch.setattr(orchestrator, "analyze_screen_text", check)
    runner = orchestrator.UGParentAutonomousOrchestrator(goal=Mock(), run_dir=tmp_path, routes=Mock())
    report = runner.run(policy=orchestrator.AutonomousOrchestratorPolicy(visible_text="prompt"))
    assert (report["status"], report["stop_reason"]) == ("stopped", "resource_prompt")
    assert report["steps"] == [{"step": 1, "tool": "screen_text_safety", "screen": "resource_prompt", "action": None,
                                "reason": "resource_prompt", "screenshot_path": None, "result": {"screen_text": {"dangerous": True}}}]
    assert json.loads((tmp_path / "autonomous_run_report.json").read_bytes()) == report
    check.assert_called_once_with("prompt")


def test_career_setup_dispatch_and_invalid_frame(modules, monkeypatch):
    setup = modules["career_setup_perception"]
    monkeypatch.delitem(sys.modules, setup.__name__)
    decode = Mock(return_value=None)
    monkeypatch.setattr(setup, "_decode_and_normalize", decode)
    reader = object.__new__(setup.CareerSetupPerceptor)
    packet = reader.analyze_expected(b"test", "scenario_verified")
    assert (packet.page_family, packet.page_state, packet.errors) == ("trainee", "invalid_frame", ("image_decode_or_size",))
    assert packet.source_sha256 == hashlib.sha256(b"test").hexdigest()
    decode.assert_called_once_with(b"test")
