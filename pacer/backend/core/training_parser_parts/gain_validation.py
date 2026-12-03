"""Validate accepted OCR rows and convert reliable column totals to gains."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from core.training_parser import StatsGain, TrainingData


def _stats_gain_from_mapping(hooks, values: dict[str, Any] | None) -> StatsGain | None:
    if not isinstance(values, dict):
        return None
    gain = hooks.StatsGain(
        speed=hooks._safe_gain_int(values.get("speed")),
        stamina=hooks._safe_gain_int(values.get("stamina")),
        power=hooks._safe_gain_int(values.get("power")),
        guts=hooks._safe_gain_int(values.get("guts")),
        wisdom=hooks._safe_gain_int(values.get("wisdom")),
        skill_pt=hooks._safe_gain_int(values.get("skill_pt")),
    )
    if all(getattr(gain, key) is None for key in hooks.COLUMN_REGIONS):
        return None
    return gain


def _safe_gain_int(value: Any) -> int | None:
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return None
    return numeric if numeric > 0 else None


def _dynamic_candidate_rows(candidate: Any) -> list[dict[str, Any]]:
    raw_rows = (
        candidate.get("rows")
        if isinstance(candidate, dict)
        else getattr(candidate, "rows", ())
    )
    if not isinstance(raw_rows, (list, tuple)):
        return []
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        if isinstance(raw, dict):
            rows.append(dict(raw))
            continue
        rows.append(
            {
                "row_index": getattr(raw, "row_index", None),
                "occupancy": getattr(raw, "occupancy", None),
                "status": getattr(raw, "status", None),
                "raw_text": getattr(raw, "raw_text", ""),
                "value": getattr(raw, "value", None),
                "reason": getattr(raw, "reason", ""),
            }
        )
    return rows


def _accepted_row_values(hooks, column: dict[str, Any]) -> list[dict[str, Any]]:
    rows = column.get("rows")
    if not isinstance(rows, list):
        return []
    accepted: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != "accepted":
            continue
        value = 0 if type(row.get('value')) is int and row['value'] == 0 else hooks._safe_gain_int(row.get("value"))
        if value is None:
            continue
        accepted.append(
            {
                "kind": str(row.get("kind") or ""),
                "value": value,
                "reason": str(row.get("reason") or ""),
            }
        )
    return accepted


def _column_canonical_is_decision_safe(
    hooks,
    attr: str,
    column: dict[str, Any],
) -> int | None:
    strict = hooks.classify_reliable_exact_gain(column, attribute_id=attr)
    canonical = strict.get("value") if strict.get("status") == "reliable_exact" else None
    return canonical if type(canonical) is int else None


def _is_vetted_power_five_plus_three_recovery(
    attr: str,
    canonical: int,
    accepted_rows: list[dict[str, Any]],
) -> bool:
    if attr != "power" or canonical != 8:
        return False
    if len(accepted_rows) != 2:
        return False
    base = next((row for row in accepted_rows if row["kind"] == "base"), None)
    bonus = next((row for row in accepted_rows if row["kind"] == "bonus"), None)
    return (
        base is not None
        and bonus is not None
        and base["value"] == 5
        and base["reason"] == "low_confidence_top_row_five"
        and bonus["value"] == 3
        and bonus["reason"] == "ambiguous_zero_to_three_recovered"
    )


def _conservative_stats_gain_from_ocr(
    hooks,
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, int]:
    if not isinstance(stats_gain_ocr, dict):
        return {}
    columns = stats_gain_ocr.get("columns")
    if not isinstance(columns, list):
        return {}

    gains: dict[str, int] = {}
    for column in columns:
        if not isinstance(column, dict):
            continue
        attr = str(column.get("attribute_id") or "")
        if attr not in {"speed", "stamina", "power", "guts", "wisdom", "skill_pt"}:
            continue
        value = hooks._column_canonical_is_decision_safe(attr, column)
        if value is not None:
            gains[attr] = value
    return gains


def _is_verified_layered_stat_gain(
    hooks,
    attr: str,
    value: int,
    result: TrainingData,
) -> bool:
    debug = result.stats_gain_ocr
    columns = debug.get("columns") if isinstance(debug, dict) else None
    dynamic_column = next(
        (
            item
            for item in columns or ()
            if isinstance(item, dict) and item.get("attribute_id") == attr
        ),
        None,
    )
    if hooks.validate_dynamic_gain_column(
        debug,
        dynamic_column,
        attribute=attr,
        value=value,
    ):
        return True
    if hooks.classify_reliable_exact_gain(dynamic_column, attribute_id=attr).get("value") == value:
        return True
    if not (hooks._MAX_STAT_GAIN < value <= hooks._MAX_LAYERED_STAT_GAIN):
        return False
    if any(
        gain is None
        for gain in (result.base_gain, result.bonus_gain, result.stats_gain_total)
    ):
        return False
    base_value = getattr(result.base_gain, attr, None)
    bonus_value = getattr(result.bonus_gain, attr, None)
    total_value = getattr(result.stats_gain_total, attr, None)
    if not all(isinstance(item, int) and item >= 0 for item in (base_value, bonus_value)):
        return False
    if total_value != value or base_value + bonus_value != value:
        return False

    columns = debug.get("columns") if isinstance(debug, dict) else None
    if not isinstance(columns, list):
        return False
    column = next(
        (
            item
            for item in columns
            if isinstance(item, dict) and item.get("attribute_id") == attr
        ),
        None,
    )
    if not isinstance(column, dict):
        return False
    if column.get("status") != "accepted":
        return False
    if column.get("canonical_status") != "accepted":
        return False
    if column.get("canonical_value") != value:
        return False
    rows = column.get("rows")
    if not isinstance(rows, list):
        return False
    accepted_rows = {
        row.get("kind"): row.get("value")
        for row in rows
        if isinstance(row, dict) and row.get("status") == "accepted"
    }
    return (
        accepted_rows.get("base") == base_value
        and accepted_rows.get("bonus") == bonus_value
    )


def _validate_gains(hooks, sg: StatsGain, result: TrainingData) -> None:
    """校验增益数值合理性，异常值置 None 并标记。"""
    # 检查常规属性增益
    for attr in ("speed", "stamina", "power", "guts", "wisdom"):
        val = getattr(sg, attr)
        if (
            val is not None
            and val > hooks._MAX_STAT_GAIN
            and not hooks.TrainingParser._is_verified_layered_stat_gain(
                attr, val, result
            )
        ):
            setattr(sg, attr, None)
            result.unknown_fields.append(f"{attr}_suspicious_total_value")

    # Legacy limits apply only to values without verified gain-row evidence.
    if sg.skill_pt is not None and sg.skill_pt > hooks._MAX_SKILL_PT_GAIN:
        debug = result.stats_gain_ocr or {}
        column = next((c for c in debug.get("columns", []) if c.get("attribute_id") == "skill_pt"), None)
        if not (hooks.validate_dynamic_gain_column(
                debug, column, attribute="skill_pt", value=sg.skill_pt)
                or hooks.classify_reliable_exact_gain(column, attribute_id="skill_pt").get("value") == sg.skill_pt):
            sg.skill_pt = None
            result.unknown_fields.append("skill_pt_suspicious_total_value")
