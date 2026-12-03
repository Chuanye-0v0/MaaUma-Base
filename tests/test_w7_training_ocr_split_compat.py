"""Frozen facade contracts and offline sample outputs from the W7-B parent."""
from __future__ import annotations

import inspect
import json
import logging
from pathlib import Path
import re
import threading
import types
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer/backend"


def _binding(value, module):
    if isinstance(value, types.ModuleType):
        return value.__name__
    if value is module.annotations:
        return "__future__.annotations"
    if isinstance(value, logging.Logger):
        return f"logger {value.name}"
    if isinstance(value, type(threading.local())):
        return "threading.local"
    if isinstance(value, re.Pattern):
        return f"regex {value.pattern} flags={value.flags}"
    if isinstance(value, Path):
        return f"path {value.as_posix()}"
    if isinstance(value, set):
        return f"set {sorted(value)!r}"
    if hasattr(value, "__qualname__"):
        return value.__module__ + "." + value.__qualname__
    if getattr(value, "__module__", None) == "typing":
        return str(value)
    return repr(value)


def _contract(module, names):
    entries = []
    for name in names:
        value = getattr(module, name)
        if inspect.isfunction(value) and value.__module__.startswith(module.__package__ + ".") and (
            value.__module__ == module.__name__ or value.__module__.startswith(module.__name__ + "_")
        ):
            entries.append(f"{name}{inspect.signature(value)}")
        elif inspect.isclass(value) and value.__module__ == module.__name__:
            entries.append(f"{name}{inspect.signature(value)}")
            for key, member in vars(value).items():
                if key.startswith("__") and key != "__init__":
                    continue
                if isinstance(member, property):
                    kind, func = "property", member.fget
                elif isinstance(member, (classmethod, staticmethod)):
                    kind, func = type(member).__name__, member.__func__
                elif inspect.isfunction(member):
                    kind, func = "method", member
                elif key.startswith("_") and key.isupper():
                    entries.append(f"  {key} = {member!r}")
                    continue
                else:
                    continue
                entries.append(f"  {kind} {key}{inspect.signature(func)}")
        else:
            entries.append(f"{name} = {_binding(value, module)}")
    return entries


# Each indented entry freezes a class descriptor and its unbound signature.
CONTRACTS = {
    "training_parser": r"""
Any = typing.Any
COLUMN_REGIONS = {'speed': (30, 260), 'stamina': (260, 490), 'power': (490, 720), 'guts': (720, 950), 'wisdom': (950, 1150), 'skill_pt': (1150, 1410)}
GRAND_MASTERS_LEGACY_FRAGMENT_GATE_V1 = 'legacy_v1_reviewed_crop'
Path = pathlib.Path
PpOcrV5NumericReader = core.auto_trainer.numeric_ocr_shadow.PpOcrV5NumericReader
StatsGain(speed: 'int | None' = None, stamina: 'int | None' = None, power: 'int | None' = None, guts: 'int | None' = None, wisdom: 'int | None' = None, skill_pt: 'int | None' = None) -> None
  method __init__(self, speed: 'int | None' = None, stamina: 'int | None' = None, power: 'int | None' = None, guts: 'int | None' = None, wisdom: 'int | None' = None, skill_pt: 'int | None' = None) -> None
SupportSlotRecognizer = core.support_slot_recognizer.SupportSlotRecognizer
TYPE_MAP = {'速度': 'speed', '耐力': 'stamina', '力量': 'power', '毅力': 'guts', '根性': 'guts', '智力': 'wisdom', 'speed': 'speed', 'stamina': 'stamina', 'power': 'power', 'guts': 'guts', 'wisdom': 'wisdom'}
TrainingData(screen: 'str' = 'training_menu', training_type: 'str' = 'unknown', stats_gain: 'StatsGain' = <factory>, base_gain: 'StatsGain | None' = None, bonus_gain: 'StatsGain | None' = None, stats_gain_total: 'StatsGain | None' = None, failure_rate: 'int | None' = None, failure_rate_ocr: 'dict | None' = None, support_count: 'int | None' = None, visible_portrait_count: 'int | None' = None, effective_support_count: 'int | None' = None, non_support_npc_count: 'int | None' = None, unresolved_portrait_count: 'int | None' = None, hint_count: 'int | None' = None, friendship: 'bool | None' = None, fragment_color: 'str | None' = None, fragment_stat: 'str | None' = None, fragment_available: 'bool | None' = None, fragment_state: 'str | None' = None, fragment_count: 'int | None' = None, fragments: 'list[dict[str, Any]]' = <factory>, scenario_mechanics: 'dict[str, Any]' = <factory>, vitality_bar_percent: 'int | None' = None, confidence: 'float' = 0.0, unknown_fields: 'list[str]' = <factory>, field_reliability: 'dict[str, Any]' = <factory>, raw_mimo: 'dict | None' = None, stats_gain_ocr: 'dict | None' = None, support_slots: 'list[dict[str, Any]]' = <factory>, support_slots_source: 'str | None' = None) -> None
  method to_dict(self) -> 'dict[str, Any]'
  method to_json(self, pretty: 'bool' = False) -> 'str'
  method __init__(self, screen: 'str' = 'training_menu', training_type: 'str' = 'unknown', stats_gain: 'StatsGain' = <factory>, base_gain: 'StatsGain | None' = None, bonus_gain: 'StatsGain | None' = None, stats_gain_total: 'StatsGain | None' = None, failure_rate: 'int | None' = None, failure_rate_ocr: 'dict | None' = None, support_count: 'int | None' = None, visible_portrait_count: 'int | None' = None, effective_support_count: 'int | None' = None, non_support_npc_count: 'int | None' = None, unresolved_portrait_count: 'int | None' = None, hint_count: 'int | None' = None, friendship: 'bool | None' = None, fragment_color: 'str | None' = None, fragment_stat: 'str | None' = None, fragment_available: 'bool | None' = None, fragment_state: 'str | None' = None, fragment_count: 'int | None' = None, fragments: 'list[dict[str, Any]]' = <factory>, scenario_mechanics: 'dict[str, Any]' = <factory>, vitality_bar_percent: 'int | None' = None, confidence: 'float' = 0.0, unknown_fields: 'list[str]' = <factory>, field_reliability: 'dict[str, Any]' = <factory>, raw_mimo: 'dict | None' = None, stats_gain_ocr: 'dict | None' = None, support_slots: 'list[dict[str, Any]]' = <factory>, support_slots_source: 'str | None' = None) -> None
TrainingParser(use_mimo: 'bool' = False, cache_dir: 'str | Path | None' = 'logs/cache/training_parser', cache_enabled: 'bool' = True, recognition_mode: 'str' = 'template', grand_masters_legacy_fragment_gate: 'str | None' = None, numeric_reader: 'Any | None' = None, larc_roster_path: 'str | Path | None' = None)
  _CACHE_VERSION = 'training_parser_mimo_v2'
  method __init__(self, use_mimo: 'bool' = False, cache_dir: 'str | Path | None' = 'logs/cache/training_parser', cache_enabled: 'bool' = True, recognition_mode: 'str' = 'template', grand_masters_legacy_fragment_gate: 'str | None' = None, numeric_reader: 'Any | None' = None, larc_roster_path: 'str | Path | None' = None)
  method bind_larc_capture(self, source: 'dict[str, Any]') -> 'None'
  property larc_roster_path(self)
  method get_larc_roster(self, run_session_id: 'str')
  method refresh_larc_roster(self, run_session_id: 'str') -> 'bool'
  method record_larc_ss_execution(self, receipt: 'dict[str, Any]') -> 'bool'
  method parse(self, image_path: 'str | Path') -> 'TrainingData'
  method parse_for_scenario(self, image_path: 'str | Path', *, scenario: 'str | None') -> 'TrainingData'
  method _recognize_support_slots(self, image_path: 'Path', img: 'np.ndarray', result: 'TrainingData') -> 'bool'
  method _detect_support_count(self, img: 'np.ndarray', result: 'TrainingData') -> 'None'
  method _detect_fragment_color(self, img: 'np.ndarray', result: 'TrainingData') -> 'None'
  staticmethod _detect_grand_masters_inventory(img: 'np.ndarray') -> 'dict[str, Any]'
  method _detect_grand_masters_selected_fragment(self, img: 'np.ndarray', result: 'TrainingData') -> 'bool'
  staticmethod _classify_grand_masters_fragment_color(crop: 'np.ndarray') -> 'tuple[str | None, float]'
  staticmethod _classify_grand_masters_fragment_stat(crop: 'np.ndarray', *, training_type: 'str', color: 'str') -> 'str | None'
  staticmethod _looks_like_double_grand_masters_fragment(crop: 'np.ndarray', *, training_type: 'str', color: 'str') -> 'bool'
  staticmethod _looks_like_grand_masters_effect_active(img: 'np.ndarray') -> 'bool'
  method _detect_failure_rate(self, img: 'np.ndarray', result: 'TrainingData', *, scenario: 'str | None' = None, _canonical_720: 'np.ndarray | None' = None) -> 'None'
  method _detect_failure_rate_bubble(self, img: 'np.ndarray', training_type: 'str', *, scenario: 'str | None' = None, _canonical_720: 'np.ndarray | None' = None) -> 'tuple[int | None, bool, dict[str, Any]]'
  staticmethod _crop_failure_rate_roi(img: 'np.ndarray', tab: 'str') -> 'np.ndarray | None'
  staticmethod _crop_failure_rate_roi_with_bbox(img: 'np.ndarray', tab: 'str', *, rois: 'dict[str, tuple[float, float, float, float]] | None' = None) -> 'tuple[np.ndarray | None, list[int] | None]'
  method _read_failure_rate_from_tab_roi(self, roi: 'np.ndarray', *, dense_blue: 'bool' = False) -> 'tuple[int | None, bool, dict[str, Any]]'
  method _crop_failure_rate_bubble_from_mask(self, roi: 'np.ndarray', mask: 'np.ndarray', *, row_fill_ratio: 'float' = 0.2) -> 'tuple[np.ndarray | None, int | None, list[int] | None]'
  method _read_failure_rate_digits(self, bubble: 'np.ndarray') -> '_FailureRateRead'
  method _read_failure_rate_digits_from_masks(self, white: 'np.ndarray', yellow: 'np.ndarray') -> '_FailureRateRead'
  method _failure_digits_to_value(self, digits: 'list[str]') -> 'int | None'
  method _digits_from_failure_mask(self, mask: 'np.ndarray') -> 'list[str] | None'
  staticmethod _failure_percent_start(mask: 'np.ndarray') -> 'int | None'
  staticmethod _filter_failure_digit_components(components: 'list[tuple[int, int, int, int, int, int]]') -> 'list[tuple[int, int, int, int, int, int]]'
  staticmethod _classify_failure_digit(labels: 'np.ndarray', label: 'int', x: 'int', y: 'int', w: 'int', h: 'int', area: 'int') -> 'str | None'
  staticmethod _failure_digit_segments(crop: 'np.ndarray') -> 'dict[str, float]'
  staticmethod _merge_index_ranges(indices: 'np.ndarray') -> 'list[tuple[int, int]]'
  method _detect_vitality(self, img: 'np.ndarray', result: 'TrainingData') -> 'None'
  method _detect_hint_count(self, img: 'np.ndarray', result: 'TrainingData') -> 'None'
  method _detect_hint_count_conservative(self, img: 'np.ndarray', result: 'TrainingData') -> 'None'
  staticmethod _hint_count_candidate_is_plausible(value: 'Any', support_count: 'int | None') -> 'bool'
  method _extract_via_dynamic_ocr(self, img: 'np.ndarray', result: 'TrainingData', *, lightweight: 'bool' = False, scenario: 'str | None' = None) -> 'bool'
  method _extract_via_local_template(self, image_path: 'str', result: 'TrainingData', *, image: 'np.ndarray | None' = None) -> 'bool'
  method _extract_via_local_ocr(self, image_path: 'str', result: 'TrainingData', *, image: 'np.ndarray | None' = None) -> 'bool'
  method _assign_gains_to_columns(self, gains_list: 'list[dict]') -> 'tuple[dict[str, int], dict[str, list[int]]]'
  method _extract_via_mimo(self, image_path: 'str', result: 'TrainingData') -> 'None'
  method _extract_via_columns(self, image_path: 'str', client: 'Any', result: 'TrainingData') -> 'bool'
  method _extract_via_whole_image(self, image_path: 'str', client: 'Any', result: 'TrainingData') -> 'None'
  method _apply_gains_from_mimo(self, parsed: 'dict', sg: 'StatsGain') -> 'None'
  staticmethod _check_pt_misassign(parsed: 'dict', result: 'TrainingData') -> 'None'
  staticmethod _safe_int(value) -> 'int | None'
  method _call_mimo_cached(self, mode: 'str', image_bytes: 'bytes', prompt: 'str', call) -> 'Any'
  staticmethod _is_verified_layered_stat_gain(attr: 'str', value: 'int', result: 'TrainingData') -> 'bool'
  staticmethod _validate_gains(sg: 'StatsGain', result: 'TrainingData') -> 'None'
  method _extract_json_from_mimo(self, text: 'str') -> 'dict | None'
  method _populate_field_reliability(self, result: 'TrainingData') -> 'None'
  staticmethod _column_field_reliability(column: 'dict[str, Any]') -> 'str'
  staticmethod _scalar_field_reliability(value: 'Any', debug: 'dict | None') -> 'str'
  staticmethod _fragment_field_reliability(fragments: 'list[dict[str, Any]]') -> 'str'
  method _calc_confidence(self, result: 'TrainingData') -> 'float'
  method _collect_unknowns(self, result: 'TrainingData') -> 'list[str]'
_FAILURE_CTX = threading.local
_FAILURE_RATE_ROIS = {'speed': (0.0, 0.69, 0.34, 0.82), 'stamina': (0.2, 0.69, 0.45, 0.82), 'power': (0.36, 0.69, 0.65, 0.82), 'guts': (0.52, 0.69, 0.84, 0.82), 'wisdom': (0.7, 0.69, 1.0, 0.82)}
_FILENAME_TYPE_RE = regex (?:^|[_-])(?:training[_-])?(speed|stamina|power|guts|wisdom)(?:$|[_-]) flags=34
_FailureRateRead(value: 'int | None' = None, digit_count: 'int' = 0, incomplete: 'bool' = False) -> None
  method __init__(self, value: 'int | None' = None, digit_count: 'int' = 0, incomplete: 'bool' = False) -> None
_GAIN_Y_BOTTOM = 1660
_GAIN_Y_TOP = 1490
_GM_SELECTED_FRAGMENT_CARD_ROIS = {'speed': (0.06, 0.78, 0.16, 0.84), 'stamina': (0.305, 0.79, 0.375, 0.83), 'power': (0.38, 0.75, 0.62, 0.86), 'guts': (0.76, 0.74, 1.0, 0.84), 'wisdom': (0.72, 0.82, 0.83, 0.9)}
_GM_SELECTED_FRAGMENT_ROIS = {'speed': (0.0486, 0.7344, 0.1319, 0.7891), 'stamina': (0.2222, 0.7344, 0.3056, 0.7891), 'power': (0.4583, 0.7422, 0.5486, 0.793), 'guts': (0.5833, 0.7188, 0.75, 0.793), 'wisdom': (0.8125, 0.7422, 0.9028, 0.7891)}
_LARC_FAILURE_RATE_ROIS = {'speed': (0.0, 0.69, 0.23, 0.82), 'stamina': (0.14, 0.69, 0.39, 0.82), 'power': (0.31, 0.69, 0.56, 0.82), 'guts': (0.47, 0.69, 0.72, 0.82), 'wisdom': (0.63, 0.69, 0.88, 0.82)}
_MAX_LAYERED_STAT_GAIN = 199
_MAX_SKILL_PT_GAIN = 60
_MAX_STAT_GAIN = 40
_accepted_row_values(column: 'dict[str, Any]') -> 'list[dict[str, Any]]'
_analyze_fragments = core.main_menu_state._analyze_fragments
_column_canonical_is_decision_safe(attr: 'str', column: 'dict[str, Any]') -> 'int | None'
_conservative_stats_gain_from_ocr(stats_gain_ocr: 'dict[str, Any] | None') -> 'dict[str, int]'
_dynamic_candidate_rows(candidate: 'Any') -> 'list[dict[str, Any]]'
_is_vetted_power_five_plus_three_recovery(attr: 'str', canonical: 'int', accepted_rows: 'list[dict[str, Any]]') -> 'bool'
_safe_gain_int(value: 'Any') -> 'int | None'
_stats_gain_from_mapping(values: 'dict[str, Any] | None') -> 'StatsGain | None'
annotations = __future__.annotations
asdict = dataclasses.asdict
base64 = base64
classify_failure_digit_glyph = core.failure_rate_glyph_kernel.classify_failure_digit_glyph
classify_reliable_exact_gain = core.training_gain_reliability.classify_reliable_exact_gain
cv2 = cv2
dataclass = dataclasses.dataclass
extract_glow_resistant_foreground = core.failure_rate_glyph_kernel.extract_glow_resistant_foreground
field = dataclasses.field
find_failure_percent_start_glyph = core.failure_rate_glyph_kernel.find_failure_percent_start_glyph
hashlib = hashlib
infer_training_type_from_filename(image_path: 'str | Path') -> 'str | None'
io_path = core.frame_io.io_path
json = json
logger = logger core.training_parser
logging = logging
np = numpy
os = os
parse_training_screenshot(image_path: 'str | Path', use_mimo: 'bool' = True) -> 'dict[str, Any]'
re = re
read_image_compat = core.frame_io.read_image_compat
recognize_grand_masters_training_fragment = core.grand_masters_fragment_recognizer.recognize_grand_masters_training_fragment
split_touching_failure_digits = core.failure_rate_glyph_kernel.split_touching_failure_digits
threading = threading
validate_dynamic_gain_column = core.training_gain_reliability.validate_dynamic_gain_column
""",
    "local_training_ocr": r"""
Any = typing.Any
COLUMN_REGIONS = {'speed': (30, 260), 'stamina': (260, 490), 'power': (490, 720), 'guts': (720, 950), 'wisdom': (950, 1150), 'skill_pt': (1150, 1410)}
Path = pathlib.Path
_EXPECTED_GAIN_COUNT = (2, 6)
_GAIN_Y_BOTTOM = 1660
_GAIN_Y_TOP = 1490
_GLYPH_MAX_ASPECT = 5.0
_GLYPH_MAX_WIDTH = 80
_GLYPH_MIN_ASPECT = 0.15
_GLYPH_MIN_HEIGHT = 20
_GLYPH_TYPIAL_MAX_H = 70
_GLYPH_TYPIAL_MAX_W = 60
_GLYPH_TYPIAL_MIN_H = 30
_GLYPH_TYPIAL_MIN_W = 20
_GROUP_GAP = 28
_MAX_COMPONENT_AREA = 3000
_MIN_COMPONENT_AREA = 20
_ORANGE_H_HIGH = 35
_ORANGE_H_LOW = 10
_ORANGE_S_MIN = 100
_ORANGE_V_MIN = 150
_REFERENCE_HEIGHT = 2560
_REFERENCE_WIDTH = 1440
_RESCUE_MATCHER = None
_RESCUE_TEMPLATE_DIR = path assets/digit_templates_live_rescue
_VALUE_CONFIDENCE_CAP = 0.35
_ZERO_RESCUE_MATCHER = None
_ZERO_RESCUE_TEMPLATE_DIR = path assets/digit_templates_zero_rescue
_apply_column_acceptance_rules(col_key: 'str', candidates: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
_assign_column_local(x_px: 'float') -> 'str'
_build_candidate(col_key: 'str', column_x0: 'int', group: 'dict[str, Any]', match_result: 'dict[str, Any]', image_size: 'list[int]') -> 'dict[str, Any]'
_build_stats_gain_ocr_debug(columns: 'list[dict[str, Any]]', *, image_size: 'list[int]', normalized_from: 'list[int] | None', status: 'str') -> 'dict[str, Any]'
_calc_position_confidence(gains: 'list[dict]', components: 'list[dict]') -> 'float'
_candidate_blocks_column_acceptance(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_candidate_blocks_overall_reliability(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_candidate_contributes_to_column_value(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_candidate_has_plus_digit_signature(candidate: 'dict[str, Any]') -> 'bool'
_candidate_status(col_key: 'str', value: 'Any', reliable: 'bool', matcher_reason: 'str') -> 'tuple[str, str]'
_canonical_column_value(col_key: 'str', rows: 'list[dict[str, Any]]') -> 'int | None'
_column_score(candidates: 'list[dict[str, Any]]') -> 'float'
_component_row_threshold(components: 'list[dict]') -> 'int'
_component_score_for_digit(component_match: 'Any', digit: 'str') -> 'float'
_compose_rescue_prefix_with_primary_suffix(col_key: 'str', primary_result: 'dict[str, Any]', rescue_prefix_result: 'dict[str, Any] | None', member_count: 'int') -> 'dict[str, Any] | None'
_compose_rescue_prefix_with_tail_three_topology(primary_result: 'dict[str, Any]', rescue_prefix_result: 'dict[str, Any] | None', component_crops: 'list[np.ndarray]') -> 'dict[str, Any] | None'
_compose_rescue_prefix_with_two_hole_eight(primary_result: 'dict[str, Any]', rescue_prefix_result: 'dict[str, Any] | None', component_crops: 'list[np.ndarray]') -> 'dict[str, Any] | None'
_crop_group_members(col_strip: 'np.ndarray', members: 'list[dict[str, Any]]', *, col_w: 'int', strip_h: 'int', pad: 'int') -> 'list[np.ndarray]'
_decision_safe_gain_mappings(debug_columns: 'list[dict[str, Any]]') -> 'dict[str, dict[str, Any]]'
_detect_highlighted_top_single_digit(col_strip: 'np.ndarray', col_key: 'str', column_x0: 'int', image_size: 'list[int]') -> 'dict[str, Any] | None'
_digit_margins(match_result: 'dict[str, Any]') -> 'list[float]'
_empty_result(reason: 'str') -> 'dict[str, Any]'
_gain_limit(col_key: 'str') -> 'int'
_get_rescue_template_matcher() -> 'Any | None'
_get_zero_rescue_template_matcher() -> 'Any | None'
_group_bbox(column_x0: 'int', group: 'dict') -> 'list[int]'
_group_components(components: 'list[dict]') -> 'list[dict]'
_has_strong_accepted_candidate(candidates: 'list[dict[str, Any]]') -> 'bool'
_is_decision_safe_gain_value(col_key: 'str', value: 'Any') -> 'bool'
_is_decision_safe_total_gain_value(col_key: 'str', value: 'Any') -> 'bool'
_is_parse_preserved_gain_value(col_key: 'str', value: 'Any') -> 'bool'
_is_recoverable_primary_sixty_with_rescue_one_x(primary_result: 'dict[str, Any]', rescue_result: 'dict[str, Any]') -> 'bool'
_is_wide_layered_gain_value(col_key: 'str', value: 'int') -> 'bool'
_keep_column_component(col_key: 'str', comp: 'dict[str, Any]') -> 'bool'
_looks_like_coherent_two_digit_match(match_result: 'dict[str, Any]') -> 'bool'
_looks_like_current_total_contaminant(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_low_confidence_top_row_five(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_looks_like_low_risk_row(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_looks_like_low_score_plus_one(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_recovered_noisy_fourteen(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_row_fragment_only(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_skill_pt_top_row(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_looks_like_skill_pt_top_row_eight(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_skill_pt_top_row_result(col_key: 'str', group: 'dict[str, Any]', match_result: 'dict[str, Any]') -> 'bool'
_looks_like_supporting_plus_one(candidate: 'dict[str, Any]') -> 'bool'
_looks_like_tail_digit_contaminant(col_key: 'str', candidate: 'dict[str, Any]') -> 'bool'
_match_best_group_variant(matcher: 'Any', col_strip: 'np.ndarray', col_key: 'str', group: 'dict[str, Any]', *, col_w: 'int', strip_h: 'int', pad: 'int') -> 'tuple[dict[str, Any], dict[str, Any] | None]'
_match_quality(col_key: 'str', match_result: 'dict[str, Any]', *, subset_count: 'int', strong: 'bool' = False) -> 'tuple[Any, ...] | None'
_merge_group(members: 'list[dict]') -> 'dict'
_min_score(scores: 'Any') -> 'float'
_new_column_debug(col_key: 'str', x0: 'int', x1: 'int', image_size: 'list[int]') -> 'dict[str, Any]'
_normalize_accepted_candidate_tokens(candidate: 'dict[str, Any]') -> 'None'
_orange_glyph_large_hole_count(crop: 'np.ndarray') -> 'int'
_parse_gain_limit(col_key: 'str') -> 'int'
_recognize_template_production(strip: 'np.ndarray', groups: 'list[dict]', strip_w: 'int', components: 'list[dict]', *, image_size: 'list[int] | None' = None, normalized_from: 'list[int] | None' = None) -> 'dict[str, Any]'
_recognize_with_templates(strip: 'np.ndarray', groups: 'list[dict]', strip_w: 'int', components: 'list[dict]') -> 'dict[str, Any]'
_recover_ambiguous_single_four(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_ambiguous_single_nine(candidate: 'dict[str, Any]') -> 'int | None'
_recover_ambiguous_single_three(candidate: 'dict[str, Any]') -> 'int | None'
_recover_ambiguous_single_three_from_six(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_ambiguous_skill_pt_six(candidate: 'dict[str, Any]') -> 'int | None'
_recover_ambiguous_twenty_three(candidate: 'dict[str, Any]') -> 'int | None'
_recover_current_total_value(candidate: 'dict[str, Any]') -> 'int | None'
_recover_narrow_leading_one_multidigit_value(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_narrow_one_teen_value(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_noisy_top_row_fourteen(matcher: 'Any', rescue_matcher: 'Any', col_strip: 'np.ndarray', col_key: 'str', group: 'dict[str, Any]', members: 'list[dict[str, Any]]', *, col_w: 'int', strip_h: 'int', pad: 'int') -> 'tuple[dict[str, Any], dict[str, Any]] | None'
_recover_short_tail_eight(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_teen_value(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_recover_ten_with_isolated_zero_templates(col_strip: 'np.ndarray', members: 'list[dict[str, Any]]', *, col_w: 'int', strip_h: 'int', pad: 'int') -> 'tuple[dict[str, Any], dict[str, Any]] | None'
_recover_top_highlighted_eight(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_row_buckets(rows: 'list[dict[str, Any]]') -> 'dict[str, list[dict[str, Any]]]'
_row_kind_for_candidate(candidate: 'dict[str, Any]') -> 'str'
_row_value_for_candidate(col_key: 'str', candidate: 'dict[str, Any]') -> 'int | None'
_scale_bbox(bbox: 'list[int]', image_size: 'list[int]') -> 'list[int]'
_should_keep_base_match(col_key: 'str', match_result: 'dict[str, Any]') -> 'bool'
_should_prefer_rescue_full_result(col_key: 'str', group: 'dict[str, Any]', primary_result: 'dict[str, Any]', rescue_result: 'dict[str, Any]') -> 'bool'
_summarize_column_rows(col_key: 'str', candidates: 'list[dict[str, Any]]') -> 'tuple[list[dict[str, Any]], dict[str, int]]'
_tail_is_unambiguous_three_not_zero(crop: 'np.ndarray') -> 'bool'
_tokens_for_gain_value(value: 'int') -> 'list[str]'
annotations = __future__.annotations
combinations = itertools.combinations
cv2 = cv2
is_glyph_like(comp: 'dict') -> 'bool'
logger = logger core.local_training_ocr
logging = logging
np = numpy
recognize_gains(image_path: 'str | Path', mode: 'str' = 'template', *, image: 'np.ndarray | None' = None) -> 'dict[str, Any]'
""",
    "support_slot_recognizer": r"""
Any = typing.Any
Path = pathlib.Path
REF_H = 2560
REF_W = 1440
ROI_X1 = 1120
ROI_X2 = 1440
ROI_Y1 = 250
ROI_Y2 = 1700
SupportIdentityMatcher = core.support_identity_matcher.SupportIdentityMatcher
SupportSlotRecognizer(identity_matcher: 'SupportIdentityMatcher | None' = None)
  method __init__(self, identity_matcher: 'SupportIdentityMatcher | None' = None)
  method recognize(self, image_path: 'str | Path') -> 'dict[str, Any]'
  method recognize_array(self, image: 'np.ndarray', *, image_path: 'str | Path | None' = None, debug_output_dir: 'str | Path | None' = None) -> 'dict[str, Any]'
  method _recognize_native_resolution(self, image: 'np.ndarray', *, image_path: 'str | Path | None') -> 'dict[str, Any]'
  staticmethod _prefer_native_single_slot_result(canonical: 'dict[str, Any]', native: 'dict[str, Any]') -> 'bool'
  staticmethod _is_unsupported_inferred_slot(slot: 'dict[str, Any]') -> 'bool'
  method _reconcile_scaled_template_geometry_slots(self, image: 'np.ndarray', result: 'dict[str, Any]') -> 'bool'
  method _apply_scaled_template_identity_overlays(self, roi_image: 'np.ndarray', roi: 'tuple[int, int, int, int]', slots: 'list[dict[str, Any]]', matches: 'list[dict[str, Any]]', geometry_candidates: 'list[_CircleCandidate]') -> 'None'
  method _correct_verified_template_hint_badges(self, roi_image: 'np.ndarray', slots: 'list[dict[str, Any]]', roi: 'tuple[int, int, int, int]') -> 'None'
  staticmethod _legacy_hint_bbox_is_red(roi_image: 'np.ndarray', slot: 'dict[str, Any]', roi: 'tuple[int, int, int, int]') -> 'bool'
  method _detect_template_geometry_candidates(self, roi_image: 'np.ndarray') -> 'list[_CircleCandidate]'
  staticmethod _find_overlapping_template_geometry(candidates: 'list[_CircleCandidate]', roi: 'tuple[int, int, int, int]', template_bbox: 'list[int]', used_indices: 'set[int]') -> 'tuple[int, _CircleCandidate | None]'
  method _apply_full_roi_hint_badges(self, roi_image: 'np.ndarray', slots: 'list[dict[str, Any]]', roi: 'tuple[int, int, int, int]') -> 'None'
  method _confirm_legacy_hint_badges(self, roi_image: 'np.ndarray', slots: 'list[dict[str, Any]]', roi: 'tuple[int, int, int, int]') -> 'None'
  staticmethod _full_roi_badge_for_slot(slot: 'dict[str, Any]', badges: 'list[dict[str, Any]]', roi: 'tuple[int, int, int, int]') -> 'dict[str, Any] | None'
  method _set_full_roi_hint_badge(self, slot: 'dict[str, Any]', badge: 'dict[str, Any]', roi: 'tuple[int, int, int, int]') -> 'None'
  staticmethod _detect_full_roi_hint_badges(roi_image: 'np.ndarray') -> 'list[dict[str, Any]]'
  staticmethod compute_roi(width: 'int', height: 'int') -> 'tuple[int, int, int, int]'
  method _build_slots(self, roi_image: 'np.ndarray', circles: 'list[_CircleCandidate]', bars: 'list[_BarCandidate]', roi: 'tuple[int, int, int, int]') -> 'list[dict[str, Any]]'
  staticmethod _summarize_entity_counts(slots: 'list[dict[str, Any]]') -> 'dict[str, int]'
  method _reconcile_exact_template_slots(self, image: 'np.ndarray', result: 'dict[str, Any]', *, image_path: 'str | Path | None') -> 'None'
  method _refresh_result_slots(self, result: 'dict[str, Any]', slots: 'list[dict[str, Any]]') -> 'None'
  staticmethod _legacy_friendship_from_slots(slots: 'list[dict[str, Any]]') -> 'bool'
  staticmethod _identity_entity_key(identity: 'Any') -> 'tuple[str, str] | None'
  staticmethod _mark_slot_unresolved_duplicate_entity(slot: 'dict[str, Any]', match: 'dict[str, Any]') -> 'None'
  staticmethod _slot_template_overlap_score(slot: 'dict[str, Any]', template_bbox: 'list[int]') -> 'float'
  classmethod _slot_overlaps_template_geometry(cls, slot: 'dict[str, Any]', template_bbox: 'list[int]') -> 'bool'
  staticmethod _circle_overlapping_template(circles: 'list[_CircleCandidate]', roi: 'tuple[int, int, int, int]', template_bbox: 'list[int]') -> '_CircleCandidate | None'
  staticmethod _slot_is_near_circle_geometry(slot: 'dict[str, Any]', circle: '_CircleCandidate', roi: 'tuple[int, int, int, int]') -> 'bool'
  staticmethod _apply_identity_match(slot: 'dict[str, Any]', match: 'Any') -> 'None'
  method _write_debug_artifacts(self, *, image: 'np.ndarray', roi: 'tuple[int, int, int, int]', roi_image: 'np.ndarray', circles: 'list[_CircleCandidate]', bars: 'list[_BarCandidate]', result: 'dict[str, Any]', debug_output_dir: 'Path') -> 'None'
  method _make_slot(self, roi_image: 'np.ndarray', circle: '_CircleCandidate', bar: '_BarCandidate', roi: 'tuple[int, int, int, int]', *, bond_bar_source: 'str') -> 'dict[str, Any]'
  staticmethod _portrait_visual_evidence(roi_image: 'np.ndarray', bbox: 'list[int]') -> 'dict[str, Any]'
  method _detect_avatar_candidates(self, roi_image: 'np.ndarray') -> 'list[_CircleCandidate]'
  method _detect_bond_bars(self, roi_image: 'np.ndarray') -> 'list[_BarCandidate]'
  method _infer_bond_bar(self, roi_image: 'np.ndarray', circle: '_CircleCandidate') -> '_BarCandidate'
  method _summarize_bond_bar(self, roi_image: 'np.ndarray', bar: '_BarCandidate') -> 'dict[str, Any]'
  method _detect_badge(self, roi_image: 'np.ndarray', circle: '_CircleCandidate') -> 'dict[str, Any]'
  staticmethod _is_header_band_circle(roi_image: 'np.ndarray', circle: '_CircleCandidate') -> 'bool'
  method _detect_badge_region(self, roi_image: 'np.ndarray', circle: '_CircleCandidate', *, side: 'str') -> 'dict[str, Any]'
  staticmethod _map_bbox_to_original(bbox_roi: 'list[int]', roi: 'tuple[int, int, int, int]') -> 'list[int]'
  staticmethod _normalize_badge_bbox(raw_bbox: 'Any', width: 'int', height: 'int') -> 'list[int] | None'
  staticmethod _collect_identity_candidates(slots: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
  staticmethod _band_score(roi_image: 'np.ndarray', cx: 'int', cy: 'int', r: 'int') -> 'float'
_BarCandidate(x1: 'int', y1: 'int', x2: 'int', y2: 'int', width: 'int', area: 'int') -> None
  method __init__(self, x1: 'int', y1: 'int', x2: 'int', y2: 'int', width: 'int', area: 'int') -> None
_CircleCandidate(cx: 'int', cy: 'int', r: 'int', band_score: 'float') -> None
  method __init__(self, cx: 'int', cy: 'int', r: 'int', band_score: 'float') -> None
annotations = __future__.annotations
cv2 = cv2
dataclass = dataclasses.dataclass
json = json
measure_bond_bar = core.support_bond_bar.measure_bond_bar
np = numpy
""",
    "skill_purchase_plan_promotion": r"""
Any = typing.Any
CATALOG_ALIAS_MIN_IDENTITY_MARGIN = 0.25
CATALOG_ALIAS_MIN_OCR_CONFIDENCE = 0.45
CATALOG_ALIAS_REQUIRED_EVIDENCE = set ['cost', 'description', 'icon_color', 'name', 'rarity']
CURRENT_RUN_FUZZY_MIN_OCR_CONFIDENCE = 0.25
CURRENT_RUN_FUZZY_REQUIRED_EVIDENCE = set ['cost', 'icon_color', 'name', 'rarity']
EXPECTED_REMAINING = 2007
GENERIC_EXACT_NAME_REBIND_CONFIDENCE = 0.8
GENERIC_HIGH_MARGIN_IDENTITY_CONFIDENCE = 0.82
GENERIC_HIGH_MARGIN_IDENTITY_MARGIN = 0.5
GENERIC_MIN_IDENTITY_CONFIDENCE = 0.88
GENERIC_MIN_IDENTITY_DIMENSIONS = 3
GENERIC_MIN_IDENTITY_MARGIN = 0.1
GOLD_EXTERNAL_RARITY = 'レア'
INITIAL_SKILL_POINTS = 2119
MIN_IDENTITY_CONFIDENCE = 0.9
Mapping = typing.Mapping
NORMAL_EXTERNAL_RARITY = 'ノーマル'
SUPPORTED_EXTERNAL_RARITIES = {'normal': 'ノーマル', 'gold': 'レア'}
TARGET_COST = 112
TARGET_NAME = '加快节奏'
TARGET_SKILL_ID = 'tempo_up'
__all__ = ['EXPECTED_REMAINING', 'INITIAL_SKILL_POINTS', 'TARGET_COST', 'TARGET_NAME', 'TARGET_SKILL_ID', 'promote_current_final_skill_plan', 'promote_planner_final_skill_plan']
_batch_plan_source(batch_plan: 'Any', item_id: 'str') -> 'Mapping[str, Any] | None'
_bboxes_overlap(left: 'list[int]', right: 'list[int]') -> 'bool'
_build_single_page_local_auto_skill_batch(*, report: 'Mapping[str, Any]', source_policy: 'str | None') -> 'dict[str, Any]'
_canonical_sha(value: 'Any') -> 'str'
_catalog_corroborated_alias_binding(binding: 'Mapping[str, Any]') -> 'bool'
_confidence_at_least(value: 'Any', minimum: 'float') -> 'bool'
_current_run_fuzzy_identity_binding(binding: 'Mapping[str, Any]') -> 'bool'
_current_run_multi_evidence_identity_binding(binding: 'Mapping[str, Any]') -> 'bool'
_description_binding_token(row: 'Mapping[str, Any]', item_id: 'str') -> 'str'
_find_corroboration(database: 'Mapping[str, Any]') -> 'Mapping[str, Any]'
_find_generic_alias_corroboration(database: 'Mapping[str, Any]', *, aliases: 'list[str]', rarity: 'str') -> 'Mapping[str, Any]'
_find_generic_corroboration(database: 'Mapping[str, Any]', *, name: 'str', rarity: 'str', allow_inherited_unique_rarity: 'bool' = False) -> 'Mapping[str, Any]'
_has_matching_unique_source(item: 'Mapping[str, Any]', candidate_source: 'Mapping[str, Any]') -> 'bool'
_has_single_matching_source(item: 'Mapping[str, Any]', candidate_source: 'Mapping[str, Any]') -> 'bool'
_high_margin_identity_binding(binding: 'Mapping[str, Any]') -> 'bool'
_is_positive_int(value: 'Any') -> 'bool'
_live_name_binding_source(binding: 'Mapping[str, Any]', row: 'Mapping[str, Any]') -> 'str'
_normalized_source_binding(source: 'Mapping[str, Any]', item_id: 'str') -> 'dict[str, Any]'
_promote_planner_final_skill_plan(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', external_skill_db: 'Mapping[str, Any]', source_report_sha256: 'str', session_id: 'str', capture_batch_id: 'str', local_auto_batch: 'Mapping[str, Any] | None' = None) -> 'dict[str, Any]'
_require_mapping(mapping: 'Mapping[str, Any]', name: 'str') -> 'Mapping[str, Any]'
_required_mapping(mapping: 'Mapping[str, Any]', key: 'str') -> 'Mapping[str, Any]'
_required_nonempty_string(mapping: 'Mapping[str, Any]', key: 'str') -> 'str'
_review_hint_confidence(row: 'Mapping[str, Any]') -> 'float'
_reviewed_name_aliases(row: 'Mapping[str, Any]', *, min_confidence: 'float' = 0.6) -> 'list[dict[str, Any]]'
_same_source(left: 'Mapping[str, Any]', right: 'Mapping[str, Any]') -> 'bool'
_select_complete_source_row(item: 'Mapping[str, Any]', parser_rows: 'list[Any]', item_id: 'str', *, planned_source: 'Mapping[str, Any] | None' = None) -> 'tuple[dict[str, Any], Mapping[str, Any]]'
_select_unique_planner_candidate(candidates: 'list[Any]', item_id: 'str') -> 'Mapping[str, Any]'
_source_auto_included_rows(report: 'Mapping[str, Any]', candidate: 'Mapping[str, Any]', *, legacy_source_policy: 'bool' = False, source_policy: 'str' = 'live_name_bound_v3') -> 'list[dict[str, Any]]'
_unique_source(item: 'Mapping[str, Any]') -> 'Mapping[str, Any]'
_validate_generic_row(row: 'Mapping[str, Any]', purchase: 'Mapping[str, Any]', candidate: 'Mapping[str, Any]') -> 'None'
_validate_identity_binding(binding: 'Mapping[str, Any]', item_id: 'str') -> 'None'
_validate_resource_checks(checks: 'Mapping[str, Any]') -> 'None'
_validate_target_row(row: 'Mapping[str, Any]') -> 'None'
annotations = __future__.annotations
build_single_page_local_auto_skill_batch(*, report: 'Mapping[str, Any]') -> 'dict[str, Any]'
build_skill_batch_plan = core.skill_batch_purchase.build_skill_batch_plan
build_skill_inventory_packet = core.skill_batch_purchase.build_skill_inventory_packet
deepcopy = copy.deepcopy
hashlib = hashlib
json = json
project_ai_skill_actions = core.skill_batch_purchase.project_ai_skill_actions
promote_advisor_skill_batch_plan(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', batch_plan: 'Mapping[str, Any]', advisor_response: 'Mapping[str, Any]', external_skill_db: 'Mapping[str, Any]', source_report_sha256: 'str', session_id: 'str', capture_batch_id: 'str') -> 'dict[str, Any]'
promote_current_final_skill_plan(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', external_skill_db: 'Mapping[str, Any]', source_report_sha256: 'str', session_id: 'str', capture_batch_id: 'str') -> 'dict[str, Any]'
promote_local_auto_skill_batch_plan(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', batch_plan: 'Mapping[str, Any]', external_skill_db: 'Mapping[str, Any]', source_report_sha256: 'str', session_id: 'str', capture_batch_id: 'str') -> 'dict[str, Any]'
promote_planner_final_skill_plan(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', external_skill_db: 'Mapping[str, Any]', source_report_sha256: 'str', session_id: 'str', capture_batch_id: 'str') -> 'dict[str, Any]'
re = re
select_local_skill_action_ids = core.skill_batch_purchase.select_local_skill_action_ids
validate_local_auto_skill_batch_inputs(*, report: 'Mapping[str, Any]', build_context: 'Mapping[str, Any]', batch_plan: 'Mapping[str, Any]') -> 'None'
validate_skill_batch_plan = core.skill_batch_purchase.validate_skill_batch_plan
""",
}


@pytest.fixture(scope="module")
def facades():
    from importlib import import_module

    with backend_imports(PACER):
        yield {name: import_module("core." + name) for name in CONTRACTS}


@pytest.mark.parametrize("name", CONTRACTS)
def test_original_symbol_bindings_signatures_and_descriptors(facades, name):
    module = facades[name]
    rows = CONTRACTS[name].strip("\n").splitlines()
    names = [re.match(r"\w+", row)[0] for row in rows if not row.startswith(" ")]
    assert {n for n in vars(module) if not n.startswith("_")} == {n for n in names if not n.startswith("_")}
    assert _contract(module, names) == rows


def test_ocr_components_through_column_decisions(facades, monkeypatch):
    ocr = facades["local_training_ocr"]
    image = np.zeros((2560, 1440, 3), np.uint8)
    for x in (60, 98, 510, 548):
        image[1520:1565, x:x + 23] = (0, 160, 255)

    def score(matcher, strip, key, group, **geometry):
        value = {"speed": 4, "power": 8}[key]
        return group, dict(reliable=True, value=value, tokens=["+", str(value)],
                           scores=[1., 1.], digit_scores=[1.], plus_score=1.)

    match = Mock(side_effect=score)
    monkeypatch.setattr(ocr, "_match_best_group_variant", match)
    result = ocr.recognize_gains("training_speed.png", image=image)
    assert match.call_count == 2
    assert result["gains"] == [
        {"x": 0.101, "n": 4, "col": "speed", "confidence": 0.9},
        {"x": 0.42, "n": 8, "col": "power", "confidence": 0.9},
    ]
    assert result["stats_gain_total"] == {"speed": 4, "power": 8}
    assert result["decision_safe_stats_gain_total"] == {}
    assert [(row["status"], row.get("canonical_value")) for row in result["stats_gain_ocr"]["columns"]] == [
        ("accepted", 4), ("empty", None), ("accepted", 8), ("empty", None), ("empty", None), ("empty", None),
    ]


def test_ocr_rescue_cache_can_be_reset_on_the_facade(facades, monkeypatch):
    from core import gain_template_matcher

    ocr = facades["local_training_ocr"]
    matcher = Mock(side_effect=[object(), object()])
    monkeypatch.setattr(gain_template_matcher, "GainTemplateMatcher", matcher)
    monkeypatch.setattr(ocr, "_RESCUE_MATCHER", None)
    first = ocr._get_rescue_template_matcher()
    assert first is ocr._RESCUE_MATCHER is ocr._get_rescue_template_matcher()
    monkeypatch.setattr(ocr, "_RESCUE_MATCHER", None)
    assert ocr._get_rescue_template_matcher() is not first
    assert matcher.call_count == 2


@pytest.fixture
def training_image():
    import cv2

    frame = np.full((1280, 720, 3), 245, np.uint8)
    frame[195:280, :250] = (0, 220, 0)
    frame[195:280, 250:500] = (0, 0, 220)
    cv2.circle(frame, (660, 225), 31, (220, 180, 50), 4)
    cv2.circle(frame, (660, 225), 22, (210, 105, 50), -1)
    cv2.rectangle(frame, (631, 269), (688, 279), (0, 220, 0), -1)
    return frame


def test_support_slot_geometry_and_bond_read(facades, training_image, monkeypatch):
    slots = facades["support_slot_recognizer"]
    measure = Mock(wraps=slots.measure_bond_bar)
    monkeypatch.setattr(slots, "measure_bond_bar", measure)
    result = slots.SupportSlotRecognizer().recognize_array(training_image, image_path="training_speed.png")
    assert result["roi"] == [560, 125, 720, 850]
    assert result["support_count"] == result["unresolved_portrait_count"] == 1
    assert result["hint_count"] == result["effective_support_count"] == 0
    slot, = result["support_slots"]
    assert slot["bbox"] == [626, 191, 690, 255]
    assert (slot["bond_bar_source"], slot["identity_status"]) == ("detected", "unknown")
    assert slot["bond_bar"]["measurement_status"] == "abstain"
    assert measure.called


def test_training_parse_with_no_readable_gains(facades, training_image, monkeypatch):
    parser = facades["training_parser"]
    reader = Mock(return_value=training_image)
    monkeypatch.setattr(parser, "read_image_compat", reader)
    data = parser.TrainingParser(cache_dir=None).parse_for_scenario("training_speed.png", scenario=None)
    reader.assert_called_once_with(Path("training_speed.png"))
    assert (data.training_type, data.vitality_bar_percent, data.support_count) == ("speed", 50, 1)
    assert data.unknown_fields == ["hint_detection_unreliable", "local_template_incomplete", "stats_gain", "failure_rate"]
    assert data.confidence == 0.5
    assert json.loads(data.to_json()) == data.to_dict()


def test_planner_promotion_matches_complete_parent_packet(facades, monkeypatch):
    import hashlib
    from test_skill_promotion_source_alignment import _fixture, _promote

    promoter = facades["skill_purchase_plan_promotion"]
    report, context, catalog, full_row = _fixture()
    select = Mock(wraps=promoter._select_complete_source_row)
    monkeypatch.setattr(promoter, "_select_complete_source_row", select)
    result = _promote(promoter, report, context, catalog)
    assert select.call_count == 2  # execution order, then the purchase binding
    purchase, = result["plan"]["purchases"]
    assert purchase["purchase_binding"]["source_binding"] == full_row
    assert result["plan"]["plan_id"] == "u1-final-skills-4f3df4a5b018e4e397f0"
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(encoded).hexdigest() == "db572a037a053b9e9442dd51490b8f3e434cbc0747ba855187e3c58c63b64b5d"
    report["planner_dry_run"]["remaining_skill_pt"] += 1
    with pytest.raises(ValueError, match="^planner_remaining_mismatch$"):
        _promote(promoter, report, context, catalog)


def test_filename_loaded_promotion_keeps_its_own_patch_targets(facades, monkeypatch):
    import importlib.util
    from test_skill_promotion_source_alignment import _fixture, _promote

    canonical = facades["skill_purchase_plan_promotion"]
    spec = importlib.util.spec_from_file_location("detached_skill_promoter", canonical.__file__)
    detached = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(detached)

    def hash_packet(value):
        if "purchases" in value:
            return "f" * 64
        return canonical._canonical_sha(value)

    monkeypatch.setattr(detached, "_canonical_sha", hash_packet)
    args = _fixture()[:3]
    assert _promote(detached, *args)["plan"]["plan_id"] == "u1-final-skills-" + "f" * 20
    assert _promote(canonical, *args)["plan"]["plan_id"] == "u1-final-skills-4f3df4a5b018e4e397f0"


def test_two_rows_bind_in_screen_order_before_gating_confirmation(facades):
    from test_skill_promotion_source_alignment import GOLD, _fixture, _promote

    report, context, catalog, full_row = _fixture()
    source = dict(full_row, row_index=1, row_bbox=[30, 710, 690, 845])
    item_id = "cn:其他技能"
    rows = report["parser_manifest"]["skills"]
    rows.append(dict(rows[0], name="其他技能", source_evidence=[source], row_fingerprint="second"))
    candidates = report["planner_observation"]["available_skills"]
    candidates.append(dict(candidates[0], skill_id=item_id, source_evidence=[source]))
    purchases = report["planner_dry_run"]["purchases"]
    purchases.insert(0, dict(purchases[0], name="其他技能", skill_id=item_id))
    report["planner_dry_run"].update(spent_skill_pt=504, remaining_skill_pt=2202)
    report["batch_plan"]["items"].append(dict(source, skill_id=item_id, action_id=item_id))
    catalog["skills"].append(dict(catalog["skills"][0], name="其他技能"))

    plan = _promote(facades["skill_purchase_plan_promotion"], report, context, catalog)["plan"]
    assert [(p["item_id"], p["expected_skill_points_after"]) for p in plan["purchases"]] == [
        (GOLD, 2454), (item_id, 2202),
    ]
    assert plan["plan_id"] == "u1-final-skills-c291f475df12ec424fe3"
    assert plan["execution_allowed"] is False
    assert plan["confirmation_fixture_capture"]["gate_reason"] == "same_frame_two_skill_capture_ready"
    assert plan["confirmation_fixture_capture"]["final_confirmation_allowed"] is False


def test_filename_loads_with_public_backend_owning_core():
    import importlib.util
    import sys
    from test_skill_promotion_source_alignment import _fixture, _promote

    public = PACER.parents[1] / "backend"
    private_root = f"_pacer_split_core_{hash(PACER / 'core'):x}"
    with backend_imports(public, prefixes=("core", private_root)):
        import core

        for name in ("local_training_ocr", "skill_purchase_plan_promotion"):
            path = PACER / "core" / (name + ".py")
            spec = importlib.util.spec_from_file_location("detached_" + name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if name == "local_training_ocr":
                assert module.is_glyph_like({"w": 22, "h": 40, "area": 880})
            else:
                packet = _promote(module, *_fixture()[:3])
                assert packet["plan"]["plan_id"] == "u1-final-skills-4f3df4a5b018e4e397f0"
        assert sys.modules["core"] is core
        assert list(map(Path, core.__path__)) == [public / "core"]
