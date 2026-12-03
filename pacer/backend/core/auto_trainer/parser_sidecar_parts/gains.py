"""Validate layered gains and construct the gain breakdown."""
from __future__ import annotations

from typing import Any


def _promote_self_consistent_layered_totals(hooks, option: dict[str, Any]) -> None:
    base_gain = hooks._clean_stats_mapping(option.get("base_gain"))
    bonus_gain = hooks._clean_stats_mapping(option.get("bonus_gain"))
    total_gain = hooks._clean_stats_mapping(option.get("total_gain"))
    columns = hooks._stats_gain_columns_by_attr(option.get("stats_gain_ocr"))
    if not total_gain or not columns:
        return

    promoted: dict[str, int] = {}
    for key, total_value in total_gain.items():
        if total_value > 199:
            continue
        base_value = int(base_gain.get(key, 0) or 0)
        bonus_value = int(bonus_gain.get(key, 0) or 0)
        if base_value + bonus_value != total_value:
            continue
        column = columns.get(key)
        if not isinstance(column, dict):
            continue
        strict = hooks.classify_reliable_exact_gain(column, attribute_id=key)
        if strict.get("status") != "reliable_exact" or strict.get("value") != total_value:
            continue
        promoted[key] = total_value

    if set(promoted) != set(total_gain):
        return

    option["stats_gain"] = promoted
    expected_keys = hooks._EXPECTED_TRAINING_GAIN_KEYS.get(str(option.get("training_type")))
    failure_rate = hooks._optional_int(option.get("failure_rate"))
    if (
        expected_keys is not None
        and set(promoted) == expected_keys
        and failure_rate is not None
        and 0 <= failure_rate <= 100
    ):
        option["confidence"] = max(
            float(option.get("confidence", 0.0) or 0.0),
            0.65,
        )
    unknown_fields = option.get("unknown_fields")
    if isinstance(unknown_fields, list):
        for field in (
            "local_template_incomplete",
            "local_ocr_value_unreliable",
            "stats_gain_unreliable",
            "stats_gain_partial",
            "stats_gain",
        ):
            hooks._remove_unknown(unknown_fields, field)
    option["gain_breakdown"] = hooks._build_gain_breakdown(
        stats_gain=promoted,
        base_gain=base_gain,
        fragment_or_scenario_gain=bonus_gain,
        total_gain=total_gain,
        stats_gain_ocr=option.get("stats_gain_ocr"),
        unknown_fields=unknown_fields if isinstance(unknown_fields, list) else [],
    )
    scenario_mechanics = option.get("scenario_mechanics")
    if not isinstance(scenario_mechanics, dict):
        scenario_mechanics = {}
    scenario_mechanics["condition_bound_layered_gain"] = {
        "condition_id": "ancestral_guidance_passion_zone",
        "status": "verified_self_consistent",
        "promoted_stats": sorted(promoted),
    }
    option["scenario_mechanics"] = scenario_mechanics


def _clean_stats_mapping(hooks, values: Any) -> dict[str, int]:
    if not isinstance(values, dict):
        return {}
    return {
        key: value
        for key, value in values.items()
        if key in hooks.STAT_KEYS
        and type(value) is int
        and value > 0
    }


def _empty_gain_breakdown(hooks) -> dict[str, dict[str, Any]]:
    return {
        key: {
            "base_gain": 0,
            "fragment_or_scenario_gain": 0,
            "total_gain": 0,
            "confidence": 0.0,
            "partial": True,
            "reliable": False,
            "status": "missing",
        }
        for key in hooks.STAT_KEYS
    }


def _build_gain_breakdown(
    hooks,
    *,
    stats_gain: dict[str, int],
    base_gain: dict[str, int],
    fragment_or_scenario_gain: dict[str, int],
    total_gain: dict[str, int],
    stats_gain_ocr: dict[str, Any] | None,
    unknown_fields: list[Any],
) -> dict[str, dict[str, Any]]:
    columns = hooks._stats_gain_columns_by_attr(stats_gain_ocr)
    breakdown: dict[str, dict[str, Any]] = {}
    for key in hooks.STAT_KEYS:
        base_value = int(base_gain.get(key, 0) or 0)
        fragment_value = int(fragment_or_scenario_gain.get(key, 0) or 0)
        total_value = int(total_gain.get(key, 0) or 0)
        if total_value <= 0 and (base_value > 0 or fragment_value > 0):
            total_value = base_value + fragment_value

        column = columns.get(key)
        reliable_value = int(stats_gain.get(key, 0) or 0)
        reliable = reliable_value > 0 and reliable_value == total_value
        status = str(column.get("status") or "") if isinstance(column, dict) else ""
        if not status:
            status = "accepted" if reliable else ("partial" if total_value > 0 else "missing")
        elif not reliable and total_value > 0:
            status = "partial"

        partial = not reliable
        confidence = hooks._gain_breakdown_confidence(
            reliable=reliable,
            partial=partial,
            status=status,
            column=column,
            unknown_fields=unknown_fields,
        )
        breakdown[key] = {
            "base_gain": base_value,
            "fragment_or_scenario_gain": fragment_value,
            "total_gain": total_value,
            "confidence": confidence,
            "partial": partial,
            "reliable": reliable,
            "status": status,
        }
    return breakdown


def _stats_gain_columns_by_attr(
    hooks,
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    if not isinstance(stats_gain_ocr, dict):
        return {}
    columns = stats_gain_ocr.get("columns")
    if not isinstance(columns, list):
        return {}
    by_attr: dict[str, dict[str, Any]] = {}
    for column in columns:
        if not isinstance(column, dict):
            continue
        attr = str(column.get("attribute_id") or "")
        if attr in hooks.STAT_KEYS:
            by_attr[attr] = column
    return by_attr


def _gain_breakdown_confidence(
    *,
    reliable: bool,
    partial: bool,
    status: str,
    column: dict[str, Any] | None,
    unknown_fields: list[Any],
) -> float:
    if reliable:
        return 0.9
    if status == "missing":
        return 0.0
    if status == "partial":
        return 0.5
    if status in {"candidate", "empty"}:
        return 0.0
    if partial or any(
        field in unknown_fields
        for field in ("local_template_incomplete", "local_ocr_value_unreliable", "stats_gain_partial")
    ):
        return 0.5
    if isinstance(column, dict) and column.get("status") == "accepted":
        return 0.7
    return 0.0


def _stats_gain_is_unreliable(data: dict[str, Any], unknown_fields: list[Any]) -> bool:
    raw_mimo = data.get("raw_mimo")
    value_unreliable = (
        isinstance(raw_mimo, dict)
        and raw_mimo.get("value_unreliable") is True
    )
    return bool(
        value_unreliable
        or "local_template_incomplete" in unknown_fields
        or "local_ocr_value_unreliable" in unknown_fields
    )


def _partial_stats_gain_is_usable(
    hooks,
    stats_gain: dict[str, Any],
    stats_gain_ocr: dict[str, Any] | None,
) -> bool:
    if not isinstance(stats_gain, dict) or not stats_gain:
        return False
    if not isinstance(stats_gain_ocr, dict):
        return False
    columns = stats_gain_ocr.get("columns")
    if not isinstance(columns, list):
        return False

    by_attr = {
        column.get("attribute_id"): column
        for column in columns
        if isinstance(column, dict) and column.get("attribute_id")
    }
    matched = 0
    for key, value in stats_gain.items():
        if key == "skill_pt":
            limit = 60
        else:
            limit = 40
        if type(value) is not int:
            return False
        numeric = value
        if numeric <= 0 or numeric > limit:
            return False
        column = by_attr.get(key)
        strict = hooks.classify_reliable_exact_gain(column, attribute_id=key)
        if strict.get("status") != "reliable_exact" or strict.get("value") != numeric:
            return False
        matched += 1
    return matched > 0


def _reliable_exact_stats_gain(
    hooks,
    stats_gain: dict[str, Any],
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, int]:
    columns = hooks._stats_gain_columns_by_attr(stats_gain_ocr)
    reliable: dict[str, int] = {}
    dynamic_source = (
        isinstance(stats_gain_ocr, dict)
        and stats_gain_ocr.get("source") in {"ppocrv5_dynamic", "own_template_v4"}
    )
    for key, value in stats_gain.items():
        if hooks._dynamic_gain_is_reliable(stats_gain_ocr, columns.get(key), key, value):
            reliable[key] = value
            continue
        if dynamic_source and isinstance(columns.get(key), dict):
            continue
        strict = hooks.classify_reliable_exact_gain(columns.get(key), attribute_id=key)
        if strict.get("status") == "reliable_exact" and strict.get("value") == value:
            reliable[key] = value
    return reliable


def _dynamic_gain_is_reliable(
    hooks,
    stats_gain_ocr: dict[str, Any] | None,
    column: dict[str, Any] | None,
    key: str,
    value: Any,
) -> bool:
    """Validate the bounded two-row local gain provenance shape."""
    return hooks.validate_dynamic_gain_column(
        stats_gain_ocr,
        column,
        attribute=key,
        value=value,
    )
