from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from core.auto_trainer.capture_adapter import load_capture_group_raws
from core.auto_trainer.pacer_storage import _glob, _io
from core.auto_trainer.state import TRAINING_TYPES
from core.training_gain_reliability import (
    classify_reliable_exact_gain,
    validate_dynamic_gain_column,
)
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.parser_sidecar_parts import (
    capture as _capture,
    fragments as _fragments,
    gains as _gains,
    options as _options,
    precheck_consensus as _precheck_consensus,
    support_shadow as _support_shadow,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


SIDECAR_SCHEMA_VERSION = "ug_parent_training_options_sidecar.v1"
SUPPORT_RIGHT_LANE_SHADOW_SCHEMA_VERSION = "support_right_lane_shadow_sidecar.v1"
LIVE_SUPPORT_RIGHT_LANE_SHADOW_ENABLED = False
STAT_KEYS = ("speed", "stamina", "power", "guts", "wisdom", "skill_pt")
_EXPECTED_TRAINING_GAIN_KEYS = {
    "speed": {"speed", "power", "skill_pt"},
    "stamina": {"stamina", "guts", "skill_pt"},
    "power": {"stamina", "power", "skill_pt"},
    "guts": {"speed", "power", "guts", "skill_pt"},
    "wisdom": {"speed", "wisdom", "skill_pt"},
}
_FRAGMENT_PRODUCTION_ALIASES = {
    "no_new_fragments": "no_new_fragment",
}


def _canonicalize_fragment_production(
    scenario_mechanics: dict[str, Any],
) -> dict[str, Any]:
    return _fragments._canonicalize_fragment_production(_hooks, scenario_mechanics)


def build_training_options_sidecar(
    *,
    manifest_path: str | Path,
    execution_root: str | Path,
    actual_group_id: str,
    output_path: str | Path,
    parser: Any | None = None,
    support_right_lane_recognizer: Any | None = None,
    state_context: dict[str, Any] | None = None,
    formal_capture: bool = True,
    overwrite: bool = False,
    pretty: bool = False,
) -> dict[str, Any]:
    return _capture.build_training_options_sidecar(
        _hooks, manifest_path=manifest_path, execution_root=execution_root,
        actual_group_id=actual_group_id, output_path=output_path, parser=parser,
        support_right_lane_recognizer=support_right_lane_recognizer, state_context=state_context,
        formal_capture=formal_capture, overwrite=overwrite, pretty=pretty,
    )


def _validate_formal_sidecar_context(
    *,
    state_context: dict[str, Any] | None,
    group_turn: Any,
    formal_capture: bool,
) -> None:
    return _capture._validate_formal_sidecar_context(
        state_context=state_context, group_turn=group_turn, formal_capture=formal_capture,
    )


def _aggregate_grand_masters_fragment_layers(options: list[dict[str, Any]]) -> None:
    """Attach one turn-global inventory and one per-tab prospective output.

    A slot enters inventory only when every captured tab independently calls it
    filled.  This prevents the selected card's changing fourth tile from being
    promoted into the shared table.
    """
    return _fragments._aggregate_grand_masters_fragment_layers(_hooks, options)


def _stable_fragment_slot_state(observed: list[dict[str, Any]]) -> str | None:
    """Return a conservative cross-tab occupancy class for one fixed slot.

    Template filenames are candidate evidence only; different source templates
    may represent the same occupancy.  An abstained page participates only
    when its candidate class and quality bounds agree across all five pages.
    """
    return _fragments._stable_fragment_slot_state(observed)


def _default_parser() -> Any:
    return _capture._default_parser()


def _parse_for_scenario(parser: Any, image_path: str | Path, scenario: str | None) -> Any:
    return _capture._parse_for_scenario(parser, image_path, scenario)


def _default_support_right_lane_recognizer() -> Any:
    return _support_shadow._default_support_right_lane_recognizer()


def _build_support_right_lane_shadow(
    *,
    image_path: Path,
    source_sha256: Any,
    option: dict[str, Any],
    recognizer: Any,
) -> dict[str, Any]:
    return _support_shadow._build_support_right_lane_shadow(
        _hooks, image_path=image_path, source_sha256=source_sha256, option=option,
        recognizer=recognizer,
    )


def _abstained_support_right_lane_shadow(
    *,
    reason: str,
    source_sha256: str | None,
    recognizer_schema_version: Any = None,
) -> dict[str, Any]:
    return _support_shadow._abstained_support_right_lane_shadow(
        _hooks, reason=reason, source_sha256=source_sha256,
        recognizer_schema_version=recognizer_schema_version,
    )


def _apply_stable_precheck_gain_consensus(
    *,
    option: dict[str, Any],
    parser: Any,
    execution_root: Path,
    tab: str,
    scenario: str | None = "grand_masters",
) -> dict[str, Any] | None:
    return _precheck_consensus._apply_stable_precheck_gain_consensus(
        _hooks, option=option, parser=parser, execution_root=execution_root, tab=tab, scenario=scenario,
    )


def _with_stable_conserved_fields(
    option: dict[str, Any],
    accepted: dict[str, int],
    expected_keys: set[str],
) -> dict[str, int]:
    return _precheck_consensus._with_stable_conserved_fields(_hooks, option, accepted, expected_keys)


def _canonical_conserved_field_is_reliable(
    column: dict[str, Any] | None,
    value: int,
) -> bool:
    return _precheck_consensus._canonical_conserved_field_is_reliable(_hooks, column, value)


def _demote_ambiguous_precheck_primary(option: dict[str, Any], tab: str) -> None:
    return _precheck_consensus._demote_ambiguous_precheck_primary(_hooks, option, tab)


def _precheck_field_vote_state(option: dict[str, Any], key: str) -> str:
    """Classify a precheck field without letting unsafe values cast a vote."""
    return _precheck_consensus._precheck_field_vote_state(_hooks, option, key)


def _precheck_field_observed_value(option: dict[str, Any], key: str) -> int | None:
    return _precheck_consensus._precheck_field_observed_value(_hooks, option, key)


def _accepted_precheck_gain_fields(
    option: dict[str, Any],
    expected_keys: set[str],
) -> dict[str, int]:
    return _precheck_consensus._accepted_precheck_gain_fields(_hooks, option, expected_keys)


def _column_accepted_components_are_reliable(column: dict[str, Any]) -> bool:
    return _precheck_consensus._column_accepted_components_are_reliable(_hooks, column)


def _normalize_parsed_option(
    parsed: Any, *, fallback_tab: str, scenario: str | None = "grand_masters"
) -> dict[str, Any]:
    return _options._normalize_parsed_option(_hooks, parsed, fallback_tab=fallback_tab, scenario=scenario)


def _apply_scenario_context_to_option(
    option: dict[str, Any],
    state_context: dict[str, Any] | None,
) -> None:
    return _options._apply_scenario_context_to_option(_hooks, option, state_context)


def _passion_zone_is_explicitly_enabled(scenario_state: dict[str, Any]) -> bool:
    return _options._passion_zone_is_explicitly_enabled(scenario_state)


def _promote_self_consistent_layered_totals(option: dict[str, Any]) -> None:
    return _gains._promote_self_consistent_layered_totals(_hooks, option)


def _clean_stats_mapping(values: Any) -> dict[str, int]:
    return _gains._clean_stats_mapping(_hooks, values)


def _collect_identity_candidates(support_slots: list[Any]) -> list[dict[str, Any]]:
    return _options._collect_identity_candidates(_hooks, support_slots)


def _empty_gain_breakdown() -> dict[str, dict[str, Any]]:
    return _gains._empty_gain_breakdown(_hooks)


def _build_gain_breakdown(
    *,
    stats_gain: dict[str, int],
    base_gain: dict[str, int],
    fragment_or_scenario_gain: dict[str, int],
    total_gain: dict[str, int],
    stats_gain_ocr: dict[str, Any] | None,
    unknown_fields: list[Any],
) -> dict[str, dict[str, Any]]:
    return _gains._build_gain_breakdown(
        _hooks, stats_gain=stats_gain, base_gain=base_gain,
        fragment_or_scenario_gain=fragment_or_scenario_gain, total_gain=total_gain,
        stats_gain_ocr=stats_gain_ocr, unknown_fields=unknown_fields,
    )


def _stats_gain_columns_by_attr(
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    return _gains._stats_gain_columns_by_attr(_hooks, stats_gain_ocr)


def _gain_breakdown_confidence(
    *,
    reliable: bool,
    partial: bool,
    status: str,
    column: dict[str, Any] | None,
    unknown_fields: list[Any],
) -> float:
    return _gains._gain_breakdown_confidence(
        reliable=reliable, partial=partial, status=status, column=column, unknown_fields=unknown_fields,
    )


def _clean_fragments(values: Any) -> list[dict[str, Any]]:
    return _options._clean_fragments(_hooks, values)


def _clean_json_object(value: Any) -> dict[str, Any]:
    return _options._clean_json_object(_hooks, value)


def _clean_json_value(value: Any) -> Any:
    return _options._clean_json_value(_hooks, value)


def _append_unknown(unknown_fields: list[Any], field: str) -> None:
    return _options._append_unknown(unknown_fields, field)


def _remove_unknown(unknown_fields: list[Any], field: str) -> None:
    return _options._remove_unknown(unknown_fields, field)


def _optional_int(value: Any) -> int | None:
    return _options._optional_int(value)


def _bounded_optional_count(value: Any) -> int | None:
    return _options._bounded_optional_count(_hooks, value)


def _stats_gain_is_unreliable(data: dict[str, Any], unknown_fields: list[Any]) -> bool:
    return _gains._stats_gain_is_unreliable(data, unknown_fields)


def _partial_stats_gain_is_usable(
    stats_gain: dict[str, Any],
    stats_gain_ocr: dict[str, Any] | None,
) -> bool:
    return _gains._partial_stats_gain_is_usable(_hooks, stats_gain, stats_gain_ocr)


def _reliable_exact_stats_gain(
    stats_gain: dict[str, Any],
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, int]:
    return _gains._reliable_exact_stats_gain(_hooks, stats_gain, stats_gain_ocr)


def _dynamic_gain_is_reliable(
    stats_gain_ocr: dict[str, Any] | None,
    column: dict[str, Any] | None,
    key: str,
    value: Any,
) -> bool:
    """Validate the bounded two-row local gain provenance shape."""
    return _gains._dynamic_gain_is_reliable(_hooks, stats_gain_ocr, column, key, value)
