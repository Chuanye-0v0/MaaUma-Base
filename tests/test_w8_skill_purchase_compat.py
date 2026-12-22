"""Pacer facade contracts, including helper bindings, captured at 5602087."""
from __future__ import annotations

import importlib
import inspect
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer" / "backend"


def _literal(value):
    if isinstance(value, (set, frozenset)):
        return f"{type(value).__name__}({sorted(map(_literal, value))})"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k!r}: {_literal(v)}" for k, v in sorted(value.items())) + "}"
    return repr(value)


def _binding(value):
    if isinstance(value, ModuleType):
        return value.__name__
    if hasattr(value, "__qualname__"):
        return f"{value.__module__}.{value.__qualname__}"
    if getattr(value, "__module__", "") == "typing":
        return str(value)
    if value is __import__("__future__").annotations:
        return "__future__.annotations"
    return _literal(value)


def _contract(module, name):
    value = getattr(module, name)
    if getattr(value, "__module__", None) != module.__name__:
        return [f"{name} = {_binding(value)}"]
    if not isinstance(value, type):
        return [f"{value.__qualname__}{inspect.signature(value)}"]
    try:
        signature = inspect.signature(value)
    except ValueError:  # RuntimeError subclasses inherit a builtin constructor.
        signature = ""
    rows = [f"class {value.__qualname__}{signature}"]
    for method, descriptor in vars(value).items():
        if method.startswith("__") and method != "__init__":
            continue
        if isinstance(descriptor, (staticmethod, classmethod)):
            kind, func = type(descriptor).__name__, descriptor.__func__
        elif isinstance(descriptor, property):
            kind, func = "property", descriptor.fget
        elif inspect.isfunction(descriptor):
            kind, func = "method", descriptor
        else:
            continue
        rows.append(f"  {kind} {func.__qualname__}{inspect.signature(func)}")
    return rows


CONTRACTS = {
    "skill_purchase_executor": r"""
Any = typing.Any
Callable = typing.Callable
class ConfirmationDialogVerifier(*args, **kwargs)
  method ConfirmationDialogVerifier.verify(self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
  method _no_init_or_replace_init(self, *args, **kwargs)
class DialogVerification(verified: 'bool', reason: 'str') -> None
  method DialogVerification.__init__(self, verified: 'bool', reason: 'str') -> None
Mapping = typing.Mapping
class MissingConfirmationDialogVerifier()
  method MissingConfirmationDialogVerifier.verify(self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
Protocol = typing.Protocol
SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN = 'UG_PARENT_SKILL_MULTI_CONFIRMATION_CAPTURE'
SKILL_PURCHASE_SAFETY_TOKEN = 'UG_PARENT_SKILL_PURCHASE_SANDBOX'
class SkillPurchaseExecutionResult(stop_reason: 'str', actions: 'tuple[str, ...]' = <factory>, observation_flags: 'tuple[str, ...]' = <factory>) -> None
  property SkillPurchaseExecutionResult.tap_count(self) -> 'int'
  method SkillPurchaseExecutionResult.__init__(self, stop_reason: 'str', actions: 'tuple[str, ...]' = <factory>, observation_flags: 'tuple[str, ...]' = <factory>) -> None
class SkillPurchaseExecutor(plan: 'Mapping[str, Any]', *, adb: 'Any', parse_fresh_state: 'Callable[[Any], Mapping[str, Any]]', dialog_verifier: 'ConfirmationDialogVerifier | None' = None, mode: 'str' = 'dry_run', execute: 'bool' = False, safety_token: 'str | None' = None, stage: 'str' = 'full', expected_action_id: 'str | None' = None) -> 'None'
  method SkillPurchaseExecutor.__init__(self, plan: 'Mapping[str, Any]', *, adb: 'Any', parse_fresh_state: 'Callable[[Any], Mapping[str, Any]]', dialog_verifier: 'ConfirmationDialogVerifier | None' = None, mode: 'str' = 'dry_run', execute: 'bool' = False, safety_token: 'str | None' = None, stage: 'str' = 'full', expected_action_id: 'str | None' = None) -> 'None'
  method SkillPurchaseExecutor.run(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_select_plus_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_open_confirmation_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_multi_confirmation_capture_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_final_confirmation_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_close_success_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_batch_close_success_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._run_return_after_purchase_probe(self) -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_select_plus_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_open_confirmation_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_multi_confirmation_capture_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_final_confirmation_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_batch_final_confirmation_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_batch_close_success_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_close_success_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor.preview_return_after_purchase_state(self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
  method SkillPurchaseExecutor._validate_final_dialog_state(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_observed_success(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_success_dialog_state(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_batch_success_dialog_state(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_direct_success_state(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_plan(self) -> 'str | None'
  method SkillPurchaseExecutor._validate_batch_final_confirmation_plan(self) -> 'str | None'
  method SkillPurchaseExecutor._validate_capture_only_plan(self) -> 'str | None'
  method SkillPurchaseExecutor._validate_plan_structure(self) -> 'str | None'
  method SkillPurchaseExecutor._planned_item_ids(self) -> 'list[str]'
  method SkillPurchaseExecutor._validate_plan_economics(self, purchases: 'list[Mapping[str, Any]]', input_data: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_ocr_contract(self, purchase: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._read_green_confirmation(self, selected_ids: 'list[str]', *, state: 'Mapping[str, Any] | None' = None) -> 'tuple[Mapping[str, Any] | None, str | None]'
  method SkillPurchaseExecutor._green_confirmation_error(self, state: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
  method SkillPurchaseExecutor._read_post_confirmation_frame(self) -> 'bool'
  method SkillPurchaseExecutor._fresh_state(self, *, expect_ui_change: 'bool' = False, check: 'Callable[[Mapping[str, Any]], str | None] | None' = None, max_reads: 'int' = 2) -> 'tuple[Mapping[str, Any] | None, str | None]'
  method SkillPurchaseExecutor._read_fresh_state(self, *, expect_ui_change: 'bool') -> 'tuple[Mapping[str, Any] | None, str | None]'
  method SkillPurchaseExecutor._stage_observation_balances(self) -> 'tuple[int, ...]'
  staticmethod SkillPurchaseExecutor._parser_observation_abstained(state: 'Mapping[str, Any]', *, accepted_points: 'tuple[int, ...]') -> 'bool'
  method SkillPurchaseExecutor._validate_initial_state(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_fresh_binding(self, state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._validate_frame_evidence(self, state: 'Mapping[str, Any]', *, expect_ui_change: 'bool') -> 'str | None'
  method SkillPurchaseExecutor._planned_row(self, state: 'Mapping[str, Any]', purchase: 'Mapping[str, Any]') -> 'tuple[Mapping[str, Any] | None, str | None]'
  method SkillPurchaseExecutor._validate_selection_after_purchase(self, state: 'Mapping[str, Any]', purchase: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
  method SkillPurchaseExecutor._validate_green_confirm_preconditions(self, state: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
  method SkillPurchaseExecutor._validate_selection_state(self, state: 'Mapping[str, Any]', expected_ids: 'list[str]', expected_total: 'Any', expected_remaining: 'Any', *, purchase_id: 'str' = 'initial') -> 'str | None'
  staticmethod SkillPurchaseExecutor._validate_skill_acquisition_page(state: 'Mapping[str, Any]', *, phase: 'str') -> 'str | None'
  staticmethod SkillPurchaseExecutor._validate_live_state_safety(state: 'Mapping[str, Any]') -> 'str | None'
  method SkillPurchaseExecutor._tap_control(self, control: 'Mapping[str, Any]', action: 'str') -> 'None'
  method SkillPurchaseExecutor._stop(self, reason: 'str') -> 'SkillPurchaseExecutionResult'
  staticmethod SkillPurchaseExecutor._at_least(value: 'Any', minimum: 'Any') -> 'bool'
  staticmethod SkillPurchaseExecutor._is_int(value: 'Any') -> 'bool'
  staticmethod SkillPurchaseExecutor._is_confidence(value: 'Any') -> 'bool'
  classmethod SkillPurchaseExecutor._is_hint_level(cls, value: 'Any') -> 'bool'
  classmethod SkillPurchaseExecutor._is_discount_percent(cls, value: 'Any') -> 'bool'
  staticmethod SkillPurchaseExecutor._valid_control(control: 'Any') -> 'bool'
  staticmethod SkillPurchaseExecutor._valid_bbox(value: 'Any') -> 'bool'
  staticmethod SkillPurchaseExecutor._bboxes_overlap(left: 'list[int]', right: 'list[int]') -> 'bool'
  staticmethod SkillPurchaseExecutor._canonical_sha(value: 'Any') -> 'str'
class SkillPurchaseGateResult(allowed: 'bool', reason: 'str') -> None
  method SkillPurchaseGateResult.__init__(self, allowed: 'bool', reason: 'str') -> None
_ALLOWED_EXECUTION_STAGES = set(["'batch_close_success_probe'", "'batch_final_confirmation_probe'", "'batch_return_after_final_probe'", "'batch_return_after_purchase_probe'", "'close_success_probe'", "'final_confirmation_probe'", "'full'", "'multi_confirmation_capture_probe'", "'open_confirmation_probe'", "'return_after_purchase_probe'", "'select_plus_probe'"])
_ALLOWED_REMAINING_SEMANTICS = set(["'current_before_confirmation'", "'post_selection'"])
_CLOSE_SUCCESS_ACTION_ID = 'skill_purchase.close_success'
_EXPECTED_PROBE_ACTION = {'batch_close_success_probe': 'skill_purchase.close_success', 'batch_final_confirmation_probe': 'skill_purchase.final_confirm', 'batch_return_after_final_probe': 'skill_purchase.return_after_purchase', 'batch_return_after_purchase_probe': 'skill_purchase.return_after_purchase', 'close_success_probe': 'skill_purchase.close_success', 'final_confirmation_probe': 'skill_purchase.final_confirm', 'multi_confirmation_capture_probe': 'skill_purchase.capture_multi_confirmation', 'open_confirmation_probe': 'skill_purchase.open_confirmation', 'return_after_purchase_probe': 'skill_purchase.return_after_purchase', 'select_plus_probe': 'skill_purchase.select_plus'}
_FINAL_CONFIRMATION_ACTION_ID = 'skill_purchase.final_confirm'
_FRESH_OBSERVATION_READ_FAILURES = set(["'fresh_screenshot_or_parse_failed'", "'fresh_state_invalid'", "'fresh_state_observation_abstained'"])
_MULTI_CAPTURE_SELECT_ACTION_ID = 'skill_purchase.capture_multi_select_plus'
_MULTI_CONFIRMATION_CAPTURE_ACTION_ID = 'skill_purchase.capture_multi_confirmation'
_OPEN_CONFIRMATION_ACTION_ID = 'skill_purchase.open_confirmation'
_REQUIRED_LIVE_ROW_FIELDS = ('page_kind', 'screen_kind', 'row_complete', 'name_resolution_status', 'name_resolution_confidence', 'observed_name', 'observed_final_cost', 'cost_confidence', 'hint_level', 'discount_percent', 'hint_confidence', 'plus_available', 'skill_type', 'rarity_or_icon_type')
_REQUIRED_OCR_CONTRACT_FIELDS = ('page_kind', 'screen_kind', 'row_complete', 'name_resolution_status', 'name_resolution_confidence_min', 'observed_name', 'observed_final_cost', 'cost_confidence_min', 'hint_level', 'discount_percent', 'hint_confidence_min', 'plus_available', 'skill_type', 'rarity_or_icon_type')
_RETURN_AFTER_PURCHASE_ACTION_ID = 'skill_purchase.return_after_purchase'
_SELECT_PLUS_ACTION_ID = 'skill_purchase.select_plus'
__all__ = ['ConfirmationDialogVerifier', 'DialogVerification', 'MissingConfirmationDialogVerifier', 'SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN', 'SKILL_PURCHASE_SAFETY_TOKEN', 'SkillPurchaseExecutionResult', 'SkillPurchaseExecutor', 'SkillPurchaseGateResult', 'validate_skill_purchase_gate', 'validate_multi_confirmation_capture_gate']
annotations = __future__.annotations
dataclass = dataclasses.dataclass
field = dataclasses.field
hashlib = hashlib
json = json
name_similarity = core.name_match.name_similarity
re = re
validate_multi_confirmation_capture_gate(mode: 'str', execute: 'bool', safety_token: 'str | None') -> 'SkillPurchaseGateResult'
validate_skill_purchase_gate(mode: 'str', execute: 'bool', safety_token: 'str | None') -> 'SkillPurchaseGateResult'
""",
    "training_menu_precheck": r"""
Any = typing.Any
EXPECTED_SIZE = (1440, 2560)
NORMALIZABLE_SIZES = set(['(720, 1280)'])
Path = pathlib.Path
Perception = core.perception.Perception
TRAINING_TABS = ('speed', 'stamina', 'power', 'guts', 'wisdom')
class TrainingMenuPrecheckResult(accepted: 'bool', reason: 'str', selected_tab: 'str | None' = None, evidence: 'dict[str, Any]' = <factory>, failures: 'list[str]' = <factory>) -> None
  method TrainingMenuPrecheckResult.__init__(self, accepted: 'bool', reason: 'str', selected_tab: 'str | None' = None, evidence: 'dict[str, Any]' = <factory>, failures: 'list[str]' = <factory>) -> None
class TrainingMenuPrechecker(*, extra_forbidden_regions: 'list[tuple[str, tuple[int, int, int, int]]] | None' = None, scenario: 'str' = 'grand_masters') -> 'None'
  method TrainingMenuPrechecker.__init__(self, *, extra_forbidden_regions: 'list[tuple[str, tuple[int, int, int, int]]] | None' = None, scenario: 'str' = 'grand_masters') -> 'None'
  method TrainingMenuPrechecker.check(self, image_path: 'str | Path', *, expected_tab: 'str | None' = None) -> 'TrainingMenuPrecheckResult'
  method TrainingMenuPrechecker._check_larc(self, img: 'np.ndarray', hsv: 'np.ndarray', *, expected_tab: 'str | None', evidence: 'dict[str, Any]') -> 'TrainingMenuPrecheckResult'
  method TrainingMenuPrechecker._check_training_option_rois(self, img: 'np.ndarray') -> 'dict[str, Any]'
  method TrainingMenuPrechecker._detect_selected_tab(self, img: 'np.ndarray') -> 'dict[str, Any]'
  method TrainingMenuPrechecker._detect_title_icon_tab_scores(self, img: 'np.ndarray') -> 'dict[str, float]'
  method TrainingMenuPrechecker._detect_selected_tab_marker_scores(self, hsv: 'np.ndarray') -> 'dict[str, float]'
  method TrainingMenuPrechecker._detect_decision_ribbon_scores(self, hsv: 'np.ndarray') -> 'dict[str, float]'
  method TrainingMenuPrechecker._expected_tab_evidence_override(self, detection: 'dict[str, Any]', *, expected_tab: 'str', selected_before_override: 'str | None', selected_score: 'float', option_rois_all_present: 'bool') -> 'dict[str, Any] | None'
  method TrainingMenuPrechecker._check_attribute_panel(self, img: 'np.ndarray', *, hsv: 'np.ndarray | None' = None) -> 'dict[str, Any]'
  method TrainingMenuPrechecker._check_failure_region(self, img: 'np.ndarray', *, hsv: 'np.ndarray | None' = None) -> 'dict[str, Any]'
  method TrainingMenuPrechecker._check_race_entry_overlay(self, img: 'np.ndarray', *, hsv: 'np.ndarray | None' = None) -> 'dict[str, Any]'
  method TrainingMenuPrechecker._check_race_hub_overlay(self, img: 'np.ndarray', *, hsv: 'np.ndarray | None' = None) -> 'dict[str, Any]'
  method TrainingMenuPrechecker._check_settings_overlay(self, img: 'np.ndarray', *, hsv: 'np.ndarray | None' = None) -> 'dict[str, Any]'
  method TrainingMenuPrechecker._check_forbidden_intersections(self, rois: 'dict[str, list[int]]') -> 'dict[str, Any]'
  staticmethod TrainingMenuPrechecker._blocking_screen_override_if_training_menu(*, perception_screen: 'str', option_evidence: 'dict[str, Any]', selected: 'str | None', expected_tab: 'str | None', attribute_evidence: 'dict[str, Any]', failure_evidence: 'dict[str, Any]', race_entry_evidence: 'dict[str, Any]', race_hub_evidence: 'dict[str, Any]', settings_evidence: 'dict[str, Any]', crystal_reward_evidence: 'dict[str, Any]', intersection_evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'
  staticmethod TrainingMenuPrechecker._reject(failures: 'list[str]', evidence: 'dict[str, Any]', reason: 'str') -> 'TrainingMenuPrecheckResult'
_icon_feature(bgr: 'np.ndarray') -> 'np.ndarray'
_intersects(a: 'tuple[int, int, int, int]', b: 'tuple[int, int, int, int]') -> 'bool'
_tab_centers() -> 'dict[str, tuple[int, int]]'
analyze_main_menu_state = core.main_menu_state.analyze_main_menu_state
annotations = __future__.annotations
cv2 = cv2
dataclass = dataclasses.dataclass
detect_grand_masters_crystal_reward_overlay = core.grand_masters_overlay.detect_grand_masters_crystal_reward_overlay
field = dataclasses.field
np = numpy
""",
    "skill_purchase_dialog": r"""
Any = typing.Any
class CurrentRunMultiPageSkillDialogVerifier(expected_rows: 'Any') -> 'None'
  method CurrentRunMultiPageSkillDialogVerifier.__init__(self, expected_rows: 'Any') -> 'None'
  method CurrentRunMultiPageSkillDialogVerifier.verify(self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
class CurrentRunSkillDialogVerifier()
  method CurrentRunSkillDialogVerifier.verify(self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
DialogVerification = core.skill_purchase_executor.DialogVerification
Mapping = typing.Mapping
Perception = core.perception.Perception
SequenceMatcher = difflib.SequenceMatcher
_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS = {'arc_master': 'corner_adept_circle', 'cn:曲线行家': 'cn:弯道加速○', 'cn:永不言弃': 'cn:坚定之心', 'cn:耳边风': 'cn:临危不乱', 'ears_in_wind': 'near_danger', 'ura_db_200341': 'ura_db_200342'}
_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V1 = {'arc_master': 'corner_adept_circle', 'ears_in_wind': 'near_danger', 'ura_db_200341': 'ura_db_200342'}
_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V2 = {'arc_master': 'corner_adept_circle', 'cn:耳边风': 'cn:临危不乱', 'ears_in_wind': 'near_danger', 'ura_db_200341': 'ura_db_200342'}
_FORBIDDEN_RESOURCE_TERMS = ('萝卜', '付费', '充值', '购买体力', '恢复体力', '闹钟', '复活')
__all__ = ['CurrentRunMultiPageSkillDialogVerifier', 'CurrentRunSkillDialogVerifier', 'inspect_skill_batch_purchase_confirmation_dialog', 'inspect_skill_multi_page_purchase_confirmation_dialog', 'inspect_skill_multi_purchase_success_dialog', 'inspect_skill_batch_purchase_success_dialog', 'inspect_skill_purchase_confirmation_dialog', 'inspect_skill_purchase_success_dialog']
_bright_green_ratio(image: 'np.ndarray') -> 'float'
_common_suffix_length(left: 'str', right: 'str') -> 'int'
_compact(text: 'Any') -> 'str'
_confirmation_row_slot_state(image: 'np.ndarray', y: 'int') -> 'bool | None'
_contains_forbidden_resource_terms(text: 'str') -> 'bool'
_description_token_matches(expected: 'Any', observed: 'Any') -> 'bool'
_description_token_supported(expected: 'Any', candidates: 'Any', *, minimum: 'float' = 0.8) -> 'bool'
_dialog_identity_evidence_accepted(*, name_ok: 'bool', description_ok: 'bool', full_description_once_ok: 'bool', high_margin_review: 'bool', direct_parser_review: 'bool' = False) -> 'bool'
_direct_parser_review_enabled(review: 'Mapping[str, Any]') -> 'bool'
_final_green_control(image: 'np.ndarray') -> 'dict[str, int] | None'
_full_description_exact(expected: 'Any', observed: 'Any') -> 'bool'
_high_margin_review_enabled(review: 'Mapping[str, Any]') -> 'bool'
_icon_chroma_ratio(image: 'np.ndarray') -> 'float'
_inspect_skill_purchase_success_layout(image: 'Any', *, confirmed_item_ids: 'list[str]', expected_icon_count: 'int') -> 'dict[str, Any]'
_matching_multi_page_expected_indexes(expected_rows: 'list[Mapping[str, Any]]', *, name_candidates: 'list[dict[str, Any]]', description_candidates: 'list[dict[str, Any]]') -> 'list[int]'
_multi_page_rapidocr_variants(image: 'np.ndarray', *, runtime: 'Any') -> 'list[dict[str, Any]]'
_multi_success_rapidocr_variants(image: 'np.ndarray', *, runtime: 'Any') -> 'list[dict[str, Any]]'
_normalize_ocr_text = core.skill_acquisition_parser._normalize_ocr_text
_ocr_data = core.skill_acquisition_parser._ocr_data
_ocr_variants(image: 'np.ndarray', *, runtime: 'Any') -> 'list[dict[str, Any]]'
_outlined_enabled_control(image: 'np.ndarray', region: 'tuple[int, int, int, int]') -> 'dict[str, int] | None'
_prepare_text_variants = core.skill_acquisition_parser._prepare_text_variants
_rejected_state() -> 'dict[str, Any]'
_rejected_success_state() -> 'dict[str, Any]'
_supported_catalog_alias_name(candidates: 'list[dict[str, Any]]', review: 'Mapping[str, Any]') -> 'bool'
_supported_contains(candidates: 'list[dict[str, Any]]', expected: 'str', *, minimum: 'float', count: 'int') -> 'bool'
_supported_direct_exact_name(candidates: 'list[dict[str, Any]]', expected: 'str') -> 'bool'
_supported_exact(candidates: 'list[dict[str, Any]]', expected: 'str', *, minimum: 'float', count: 'int') -> 'bool'
_supported_exact_across_variants(candidates: 'list[dict[str, Any]]', expected: 'str', *, minimum: 'float', distinct_variants: 'int') -> 'bool'
_supported_full_description_once(expected: 'str', candidates: 'list[dict[str, Any]]', *, minimum: 'float') -> 'bool'
_supported_high_similarity_description(expected: 'str', candidates: 'list[dict[str, Any]]') -> 'bool'
_supported_multi_page_expected_row(expected: 'Mapping[str, Any]', *, name_candidates: 'list[dict[str, Any]]', description_candidates: 'list[dict[str, Any]]') -> 'bool'
_valid_batch_reviews(reviews: 'list[Any]') -> 'bool'
_valid_bbox(value: 'Any') -> 'bool'
_valid_control(value: 'Any') -> 'bool'
_valid_multi_page_expected_rows(value: 'Any') -> 'bool'
_valid_review(review: 'Any') -> 'bool'
_white_ratio(image: 'np.ndarray') -> 'float'
annotations = __future__.annotations
cv2 = cv2
inspect_skill_batch_purchase_confirmation_dialog(image: 'Any', *, reviewed_rows: 'Mapping[str, Any]') -> 'dict[str, Any]'
inspect_skill_batch_purchase_success_dialog(image: 'Any', *, reviewed_rows: 'Mapping[str, Any]') -> 'dict[str, Any]'
inspect_skill_multi_page_purchase_confirmation_dialog(images: 'Any', *, expected_rows: 'Any') -> 'dict[str, Any]'
inspect_skill_multi_purchase_success_dialog(image: 'Any', *, confirmed_item_ids: 'Any') -> 'dict[str, Any]'
inspect_skill_purchase_confirmation_dialog(image: 'Any', *, reviewed_rows: 'Mapping[str, Any]') -> 'dict[str, Any]'
inspect_skill_purchase_success_dialog(image: 'Any', *, reviewed_rows: 'Mapping[str, Any]') -> 'dict[str, Any]'
name_similarity = core.name_match.name_similarity
np = numpy
re = re
resolve_tesseract_runtime = core.skill_acquisition_parser.resolve_tesseract_runtime
""",
    "skill_acquisition_parser": r"""
Any = typing.Any
Counter = collections.Counter
Iterable = typing.Iterable
LIST_VIEWPORT = (30, 468, 690, 1029)
MIN_USABLE_ROW_HEIGHT = 75
Path = pathlib.Path
REFERENCE_HEIGHT = 1280
REFERENCE_WIDTH = 720
ROW_HEIGHT = 165
ROW_STRIDE = 185
SCHEMA_VERSION = 'uma.skill_acquisition_manifest.v1'
SUPPORTED_OCR_BACKENDS = frozenset(["'auto'", "'none'", "'rapidocr'", "'tesseract'"])
class SkillAcquisitionOcrRuntimeError
class TesseractRuntime(executable: 'Path', tessdata_dir: 'Path', available_languages: 'frozenset[str]') -> None
  method TesseractRuntime.__init__(self, executable: 'Path', tessdata_dir: 'Path', available_languages: 'frozenset[str]') -> None
_RAPIDOCR_ENGINE = None
_TESSERACT_RUNTIME_HEALTH = {}
__all__ = ['LIST_VIEWPORT', 'SCHEMA_VERSION', 'SUPPORTED_OCR_BACKENDS', 'SkillAcquisitionOcrRuntimeError', 'TesseractRuntime', 'build_skill_planner_observation', 'deduplicate_skill_entries', 'detect_skill_row_boxes', 'inspect_skill_acquisition_page', 'parse_hint_ocr_text', 'parse_skill_acquisition_pages', 'rapidocr_available', 'read_current_skill_points', 'resolve_ocr_backend', 'resolve_tesseract_runtime']
_contiguous_true_segments(mask: 'np.ndarray', min_length: 'int') -> 'list[tuple[int, int]]'
_dedupe_key(entry: 'dict[str, Any]') -> 'tuple[str, str]'
_detect_skill_row_layout(image: 'np.ndarray') -> 'dict[str, Any]'
_green_ratio(roi: 'np.ndarray') -> 'float'
_has_current_run_multi_evidence_binding(skill: 'dict[str, Any]', resolution: 'Any') -> 'bool'
_normalize_image(image: 'np.ndarray') -> 'tuple[np.ndarray, tuple[float, float]]'
_normalize_ocr_text(text: 'str') -> 'str'
_ocr_data(image: 'np.ndarray', *, lang: 'str' = 'chi_sim+eng', psm: 'int' = 7, whitelist: 'str | None' = None, runtime: 'TesseractRuntime | None' = None) -> 'tuple[str, float]'
_parse_row(normalized: 'np.ndarray', bbox: 'tuple[int, int, int, int]', *, source_page: 'Path', page_index: 'int', row_index: 'int', source_scale: 'tuple[float, float]', output_dir: 'Path | None', ocr_backend: 'str', runtime: 'TesseractRuntime | None') -> 'dict[str, Any]'
_perceptual_fingerprint(image: 'np.ndarray') -> 'str'
_pink_ratio(roi: 'np.ndarray') -> 'float'
_prepare_text_variants(crop: 'np.ndarray') -> 'list[tuple[str, np.ndarray]]'
_probe_tesseract_binary(path: 'Path') -> 'bool'
_rapidocr_box_center(box: 'Any') -> 'tuple[float, float]'
_rapidocr_engine()
_rapidocr_join_text(items: 'list[dict[str, Any]]', *, min_confidence: 'float' = 0.5, multi_line: 'bool' = False) -> 'tuple[str, float]'
_rapidocr_ocr_data(image: 'np.ndarray', *, upscale: 'int' = 2) -> 'list[dict[str, Any]]'
_read_cost(row: 'np.ndarray', *, top_partial: 'bool' = False, runtime: 'TesseractRuntime | None' = None) -> 'int | None'
_read_description(crop: 'np.ndarray', backend: 'str', runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
_read_description_rapidocr(crop: 'np.ndarray') -> 'dict[str, Any]'
_read_hint(row: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None) -> 'tuple[int | None, int | None, str]'
_read_image(path: 'Path') -> 'np.ndarray'
_read_name(crop: 'np.ndarray', backend: 'str', runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
_read_name_rapidocr(crop: 'np.ndarray') -> 'dict[str, Any]'
_read_numeric_tokens(crop: 'np.ndarray', psm: 'int' = 6, runtime: 'TesseractRuntime | None' = None) -> 'list[int]'
_row_frame(row: 'np.ndarray', acquired: 'bool') -> 'tuple[str, str]'
_scaled_bbox(bbox: 'tuple[int, int, int, int]', scale: 'tuple[float, float]') -> 'list[int]'
_tessdata_candidates(executable: 'Path') -> 'list[Path]'
_tesseract_module(runtime: 'TesseractRuntime')
_trained_languages(directory: 'Path') -> 'frozenset[str]'
_write_review_pack(manifest: 'dict[str, Any]', output_dir: 'Path') -> 'None'
annotations = __future__.annotations
build_skill_planner_observation(manifest: 'dict[str, Any]', *, name_to_skill_id: 'dict[str, str]', min_confidence: 'float' = 0.75) -> 'dict[str, Any]'
copy = copy
cv2 = cv2
dataclass = dataclasses.dataclass
deduplicate_skill_entries(entries: 'Iterable[dict[str, Any]]') -> 'list[dict[str, Any]]'
detect_skill_row_boxes(image: 'np.ndarray') -> 'list[tuple[int, int, int, int]]'
hashlib = hashlib
inspect_skill_acquisition_page(image: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
json = json
np = numpy
os = os
parse_hint_ocr_text(raw_text: 'str') -> 'tuple[int | None, int | None]'
parse_skill_acquisition_pages(page_paths: 'Iterable[str | Path]', *, output_dir: 'str | Path | None' = None, ocr_backend: 'str' = 'auto', assume_continuous_scroll: 'bool' = False, tessdata_dir: 'str | Path | None' = None) -> 'dict[str, Any]'
rapidocr_available() -> 'bool'
re = re
read_current_skill_points(image: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None) -> 'int | None'
resolve_ocr_backend(requested: 'str') -> 'tuple[str, bool]'
resolve_tesseract_runtime(*, tessdata_dir: 'str | Path | None' = None) -> 'TesseractRuntime'
shutil = shutil
sys = sys
""",
    "main_menu_state": r"""
Any = typing.Any
CANONICAL_SIZE = (720, 1280)
FIELD_NAMES = ('screen', 'remaining_turns', 'target_text', 'speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt', 'vitality', 'mood', 'fragments')
G_RANK_TEMPLATE_HEX = '00000000000007181ffc3076604343678ffe8dfc98fcbbf8fe18fff8fff8fff8'
G_RANK_TEMPLATE_SIZE = (16, 16)
G_RANK_TEMPLATE_SOURCE_SHA256 = '40bda623f0c1907ae32dade81ae99f6a5ad0d0ac008caecaedc851ba020a44b9'
HIGH_CONFIDENCE = 0.8
class ImageTemplate(label: 'Any', path: 'str', image: 'np.ndarray', min_prior_improvement: 'float' = 0.0) -> None
  method ImageTemplate.__init__(self, label: 'Any', path: 'str', image: 'np.ndarray', min_prior_improvement: 'float' = 0.0) -> None
class MainMenuTurnTracker(confidence_threshold: 'float' = 0.8) -> 'None'
  method MainMenuTurnTracker.__init__(self, confidence_threshold: 'float' = 0.8) -> 'None'
  method MainMenuTurnTracker.observe(self, observation: 'dict[str, Any]') -> 'dict[str, Any]'
NUMERIC_FIELDS = ('remaining_turns', 'speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt')
OPTIONAL_DECISION_FIELDS = ('speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt')
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
Path = pathlib.Path
REQUIRED_FOR_DECISION = ('screen', 'remaining_turns', 'vitality')
REQUIRED_FOR_NUMERIC_STATE = ('screen', 'remaining_turns', 'vitality', 'speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt')
SUPPORTED_SIZES = set(['(1440, 2560)', '(720, 1280)'])
VITALITY_ROI = (229, 149, 505, 174)
_abstained_field(evidence: 'dict[str, Any] | None' = None) -> 'dict[str, Any]'
_analyze_fragments(image: 'np.ndarray') -> 'dict[str, Any]'
_analyze_numeric_field(field: 'str', image: 'np.ndarray', *, scenario: 'str | None' = 'grand_masters') -> 'dict[str, Any]'
_analyze_target_text(image: 'np.ndarray') -> 'dict[str, Any]'
_analyze_vitality(image: 'np.ndarray') -> 'dict[str, Any]'
_binary_metrics(left: 'np.ndarray', right: 'np.ndarray') -> 'tuple[float, float]'
_blue_ratio(crop: 'np.ndarray') -> 'float'
_classify_local_template(field: 'str', image: 'np.ndarray') -> 'dict[str, Any]'
_crop(image: 'np.ndarray', roi: 'tuple[int, int, int, int] | list[int]') -> 'np.ndarray'
_decode_png(png_bytes: 'bytes') -> 'np.ndarray | None'
_detect_main_menu(image: 'np.ndarray', *, scenario: 'str | None' = 'grand_masters') -> 'dict[str, Any]'
_digit_mask(crop: 'np.ndarray', style: 'str') -> 'np.ndarray'
_field(value: 'Any', confidence: 'float', evidence: 'dict[str, Any]') -> 'dict[str, Any]'
_four_digit_low_margin_value(glyphs: 'list[dict[str, Any]]', *, config: 'dict[str, Any]', thresholds: 'dict[str, Any]') -> 'tuple[int, float] | None'
_green_ratio(crop: 'np.ndarray') -> 'float'
_is_valid_for_training(fields: 'dict[str, dict[str, Any]]') -> 'bool'
_load_assets() -> 'tuple[dict[str, Any], dict[str, Any]]'
_new_result(source_sha: 'str') -> 'dict[str, Any]'
_normalization_evidence(width: 'int', height: 'int') -> 'dict[str, Any]'
_normalize_binary_glyph(mask: 'np.ndarray', size: 'tuple[int, int]') -> 'np.ndarray'
_normalize_main_menu_image(image: 'np.ndarray | None') -> 'np.ndarray | None'
_normalized_absdiff(left: 'np.ndarray', right: 'np.ndarray') -> 'float'
_numeric_archive(site: 'str', decision: 'str', **payload: 'Any') -> 'None'
_numeric_fields_complete(fields)
_rank_glyph_digits(query: 'np.ndarray', templates: 'list[ImageTemplate]') -> 'list[dict[str, Any]]'
_read_template(root: 'Path', relative_path: 'str', label: 'Any', read_mode: 'int', *, min_prior_improvement: 'float' = 0.0) -> 'ImageTemplate'
_recognition_confidence(best_score: 'float', margin: 'float', coverage: 'float', minimum_margin: 'float') -> 'float'
_red_ratio(crop: 'np.ndarray') -> 'float'
_saturated_ratio(crop: 'np.ndarray') -> 'float'
_score(value: 'Any') -> 'float | None'
_segment_glyphs(mask: 'np.ndarray', style: 'str', *, split_touching_gold: 'bool' = False) -> 'list[dict[str, Any]]'
_set_training_readiness(result, *, allow_partial)
_split_touching_gold_stat(components: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
_target_text_mask(crop: 'np.ndarray') -> 'np.ndarray'
_to_canonical(image: 'np.ndarray', width: 'int', height: 'int') -> 'np.ndarray'
_two_digit_g_rank_evidence(image: 'np.ndarray', numeric_roi: 'tuple[int, int, int, int]') -> 'dict[str, Any]'
_white_ratio(crop: 'np.ndarray') -> 'float'
analyze_main_menu_navigation(png_bytes: 'bytes', *, numeric_reader: 'Any' = None) -> 'dict[str, Any]'
analyze_main_menu_state(png_bytes: 'bytes', *, scenario: 'str | None' = 'grand_masters', numeric_reader: 'Any' = None) -> 'dict[str, Any]'
annotations = __future__.annotations
copy = copy
cv2 = cv2
dataclass = dataclasses.dataclass
field_confidence_accepted(field: 'Any', *, primary_threshold: 'float' = 0.8) -> 'bool'
hashlib = hashlib
json = json
lru_cache = functools.lru_cache
math = math
np = numpy
numeric_crosscheck = core.numeric_ocr_crosscheck
numeric_field_accepted(field: 'Any', *, primary_threshold: 'float' = 0.8) -> 'bool'
os = os
secondary_number_accepted(second: 'Any', *, minimum: 'int' = 0, maximum: 'int | None' = None) -> 'bool'
supplement_numeric_field(field: 'str', image: 'np.ndarray', primary: 'dict[str, Any]', *, numeric_reader: 'Any' = None, site: 'str' = 'main_menu_state', source_frame_sha256: 'str | None' = None, primary_threshold: 'float' = 0.8) -> 'dict[str, Any]'
""",
}


@pytest.fixture
def facades():
    with backend_imports(PACER):
        yield SimpleNamespace(**{
            name: importlib.import_module("core." + name) for name in CONTRACTS
        })


@pytest.mark.parametrize("name", CONTRACTS)
def test_original_bindings_and_signatures(facades, name):
    expected = CONTRACTS[name].strip().splitlines()
    names = [
        line.removeprefix("class ").split("(", 1)[0].split(" = ", 1)[0]
        for line in expected if not line.startswith(" ")
    ]
    module = getattr(facades, name)
    assert [row for key in names for row in _contract(module, key)] == expected


HOME_FRAME = PACER / "tests/fixtures/auto_trainer/condition_probe/before_main_menu.png"


def test_main_menu_numeric_fields_and_anchor_patch(facades, monkeypatch):
    menu = facades.main_menu_state
    archive = Mock()
    monkeypatch.setattr(menu.numeric_crosscheck, "archive", archive)
    frame = HOME_FRAME.read_bytes()
    state = menu.analyze_main_menu_state(frame)
    assert state["valid_for_training"] and state["numeric_state_complete"]
    fields = state["fields"]
    assert [fields[key]["value"] for key in menu.NUMERIC_FIELDS] == [8, 178, 175, 229, 183, 171, 351]
    assert fields["vitality"]["value"] == {"ratio": 0.6775, "percent": 67.75}
    assert fields["mood"]["value"] == "normal"
    assert fields["fragments"]["value"] == 6
    monkeypatch.setattr(menu, "_blue_ratio", lambda crop: 0.0)
    rejected = menu.analyze_main_menu_state(frame)
    assert rejected["fields"]["screen"]["abstained"]
    assert rejected["warnings"] == ["main_menu_anchor_missing"]
    archive.assert_called_with("main_menu_state", decision="page_unconfirmed",
                               reason="main_menu_anchor_missing", source_frame_sha256=state["source"]["sha256"])


def test_training_precheck_selection_and_failure_order(facades, monkeypatch):
    pre = facades.training_menu_precheck
    checker = pre.TrainingMenuPrechecker()
    result = checker.check(HOME_FRAME)
    assert (result.accepted, result.selected_tab, result.failures) == (False, "power", ["main_menu", "tab_presence"])
    assert result.evidence["layout"]["normalized_from"] == [720, 1280]
    monkeypatch.setattr(pre, "analyze_main_menu_state", lambda data: {})
    monkeypatch.setattr(pre, "detect_grand_masters_crystal_reward_overlay", lambda img: {"present": True})
    result = checker.check(HOME_FRAME, expected_tab="speed")
    assert result.selected_tab == "power"
    assert result.failures == ["tab_presence", "selected_tab", "grand_masters_crystal_reward"]


def test_executor_gates_and_live_row_dispatch(facades, monkeypatch):
    mod = facades.skill_purchase_executor
    adb = Mock(spec_set=["tap"])
    parser = Mock()
    executor = mod.SkillPurchaseExecutor({}, adb=adb, parse_fresh_state=parser)
    assert executor.run() == mod.SkillPurchaseExecutionResult("execution_gate_rejected")
    assert mod.validate_skill_purchase_gate("live", True, mod.SKILL_PURCHASE_SAFETY_TOKEN).allowed
    monkeypatch.setattr(mod, "SKILL_PURCHASE_SAFETY_TOKEN", "another-token")
    assert mod.validate_skill_purchase_gate("live", True, "another-token").allowed
    row = {"item_id": "a", "observed_name": "old"}
    purchase = {"item_id": "a", "must_satisfy_ocr": {"observed_name": "new"}}
    state = {"screen_kind": "skill_acquisition", "rows": [row]}
    similarity = Mock(return_value=0.59)
    monkeypatch.setattr(mod, "name_similarity", similarity)
    assert executor._planned_row(state, purchase) == (None, "planned_row_missing:a")
    similarity.assert_called_once_with("old", "new")
    similarity.return_value = 0.60
    assert executor._planned_row(state, purchase) == (None, "planned_row_ocr_missing:a:page_kind")
    parser.assert_not_called()
    adb.tap.assert_not_called()


def test_dialog_verification_and_frame_rejection(facades, monkeypatch):
    mod = facades.skill_purchase_dialog
    rejected = mod.inspect_skill_purchase_confirmation_dialog(None, reviewed_rows={})
    assert (rejected["accepted"], rejected["page_kind"], rejected["final_confirm_control"]) == (False, "unknown", None)
    marker = {"accepted": False, "source": "patched"}
    monkeypatch.setattr(mod, "_rejected_state", lambda: marker)
    assert mod.inspect_skill_purchase_confirmation_dialog(None, reviewed_rows={}) is marker
    state = dict(accepted=True, page_kind="confirmation_dialog", screen_kind="confirmation_dialog",
                 dialog_title="技能获取确认", observed_name="加快节奏", confirmed_item_ids=["tempo"],
                 dangerous_resource_flags=[], final_confirm_control={"x": 20, "y": 25})
    plan = {"purchases": [{"item_id": "tempo", "must_satisfy_ocr": {"observed_name": "加快节奏"}}]}
    verifier = mod.CurrentRunSkillDialogVerifier()
    assert verifier.verify(state, plan) == mod.DialogVerification(True, "current_run_skill_dialog_verified")
    state["dangerous_resource_flags"].append("currency")
    assert verifier.verify(state, plan) == mod.DialogVerification(False, "skill_dialog_resource_signal")


def test_parser_merges_evidence_and_observes_patched_ocr(facades, monkeypatch):
    mod = facades.skill_acquisition_parser
    first = dict(name="skill", source_pages=["a"], source_evidence=[1], confidence=0.5,
                 unknown_reason=["row_partially_visible"])
    second = dict(name="SKILL", source_pages=["b"], source_evidence=[2], confidence=0.9)
    assert mod.deduplicate_skill_entries([first, second]) == [
        dict(second, source_pages=["a", "b"], source_evidence=[1, 2], unknown_reason=[])
    ]
    assert first["unknown_reason"] == ["row_partially_visible"]
    monkeypatch.setattr(mod, "_ocr_data", lambda *args, **kwargs: ("技能获取", 0.98))
    monkeypatch.setattr(mod, "read_current_skill_points", lambda *args, **kwargs: 125)
    monkeypatch.setattr(mod, "detect_skill_row_boxes", lambda image: [(0, 0, 1, 1)])
    assert mod.inspect_skill_acquisition_page(np.zeros((1280, 720, 3), np.uint8)) == {
        "accepted": True, "title_ocr": "技能获取", "title_confidence": 0.98, "title_matches": True,
        "title_visual_matches": False, "title_visual_evidence": {"purple_ratio": 0.0, "white_ratio": 0.0},
        "current_skill_points": 125, "detected_usable_rows": 1,
    }


def test_filename_loaded_parser_uses_its_own_globals(monkeypatch):
    public = PACER.parents[1] / "backend"
    name = "w8_detached_skill_parser"
    private_root = f"_pacer_split_core_{hash(PACER / 'core'):x}"
    with backend_imports(public, prefixes=("core", "config", private_root)):
        import core
        spec = importlib.util.spec_from_file_location(name, PACER / "core/skill_acquisition_parser.py")
        parser = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, parser)
        spec.loader.exec_module(parser)
        monkeypatch.delitem(sys.modules, name)
        engine = Mock(return_value=([], None))
        monkeypatch.setattr(parser, "_RAPIDOCR_ENGINE", engine)
        parser._rapidocr_ocr_data(np.zeros((20, 20, 3), np.uint8))
        engine.assert_called_once()
        assert sys.modules["core"] is core
