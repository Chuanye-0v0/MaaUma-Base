"""Report field-level evidence, confidence and unknowns."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def _populate_field_reliability(hooks, self, result: TrainingData) -> None:
    quality: dict[str, Any] = {
        key: value
        for key, value in result.field_reliability.items()
        if isinstance(key, str)
    }

    stats_quality = {key: "unreliable" for key in hooks.COLUMN_REGIONS}
    base_quality = {key: "unreliable" for key in hooks.COLUMN_REGIONS}
    bonus_quality = {key: "unreliable" for key in hooks.COLUMN_REGIONS}
    total_quality = {key: "unreliable" for key in hooks.COLUMN_REGIONS}

    stats_gain_ocr = result.stats_gain_ocr
    columns = stats_gain_ocr.get("columns") if isinstance(stats_gain_ocr, dict) else None
    dynamic_source = (
        isinstance(stats_gain_ocr, dict)
        and stats_gain_ocr.get("source") in {"ppocrv5_dynamic", "own_template_v4"}
    )
    if isinstance(columns, list):
        for column in columns:
            if not isinstance(column, dict):
                continue
            attr = str(column.get("attribute_id") or "")
            if attr not in hooks.COLUMN_REGIONS:
                continue
            if dynamic_source:
                column_quality = (
                    "reliable"
                    if column.get("status") == "accepted"
                    and column.get("canonical_status") == "accepted"
                    and type(column.get("canonical_value")) is int
                    and hooks.validate_dynamic_gain_column(
                        stats_gain_ocr,
                        column,
                        attribute=attr,
                        value=column.get("canonical_value"),
                    )
                    else "unreliable"
                )
            else:
                column_quality = self._column_field_reliability(column)
            stats_quality[attr] = column_quality
            if column.get("base_value") is not None:
                base_quality[attr] = column_quality
            if column.get("bonus_value") is not None:
                bonus_quality[attr] = column_quality
            if column.get("sum") is not None or column.get("canonical_value") is not None:
                total_quality[attr] = column_quality

    quality["stats_gain"] = stats_quality
    quality["base_gain"] = base_quality
    quality["bonus_gain"] = bonus_quality
    quality["stats_gain_total"] = total_quality
    quality["failure_rate"] = self._scalar_field_reliability(
        value=result.failure_rate,
        debug=result.failure_rate_ocr,
    )

    if result.hint_count is None:
        quality["hint_count"] = "unreliable"
    elif "hint_detection_unreliable" in result.unknown_fields:
        quality["hint_count"] = "unreliable"
    else:
        quality["hint_count"] = "reliable"

    if result.fragment_available is True:
        quality["fragment"] = self._fragment_field_reliability(result.fragments)
    elif result.fragment_available is False:
        quality["fragment"] = "reliable"
    else:
        quality["fragment"] = "unreliable"

    result.field_reliability = quality


def _column_field_reliability(hooks, column: dict[str, Any]) -> str:
    strict = hooks.classify_reliable_exact_gain(
        column,
        attribute_id=str(column.get("attribute_id") or ""),
    )
    if strict.get("status") == "reliable_exact":
        return "reliable"
    status = str(column.get("status") or "")
    if status in {"partial", "candidate", "low_confidence"}:
        return "partial"
    if status == "accepted":
        return "partial"
    if column.get("rows") or column.get("candidates"):
        return "partial"
    return "unreliable"


def _scalar_field_reliability(value: Any, debug: dict | None) -> str:
    if isinstance(debug, dict):
        status = str(debug.get("status") or "")
        if status == "accepted" and value is not None:
            return "reliable"
        if status in {"unreadable", "missing"}:
            return "unreliable"
        if status:
            return "partial"
    return "reliable" if value is not None else "unreliable"


def _fragment_field_reliability(fragments: list[dict[str, Any]]) -> str:
    if not fragments:
        return "partial"
    confidences: list[float] = []
    for fragment in fragments:
        if not isinstance(fragment, dict):
            return "partial"
        if (
            fragment.get("color") in {None, "", "unknown"}
            or fragment.get("stat") in {None, "", "unknown"}
        ):
            return "partial"
        try:
            confidences.append(float(fragment.get("confidence", 0.0)))
        except (TypeError, ValueError):
            return "partial"
    if not confidences or min(confidences) < 0.5:
        return "partial"
    return "reliable"


def _calc_confidence(self, result: TrainingData) -> float:
    score = 0.0
    sg = result.stats_gain

    if result.training_type != "unknown":
        score += 0.15

    gains = [sg.speed, sg.stamina, sg.power, sg.guts, sg.wisdom, sg.skill_pt]
    non_null = sum(1 for g in gains if g is not None)
    score += 0.30 * (non_null / len(gains))

    if result.failure_rate is not None:
        score += 0.10

    if result.support_count is not None:
        score += 0.15

    if result.friendship is not None:
        score += 0.10

    if result.fragment_color is not None:
        score += 0.10

    if result.vitality_bar_percent is not None:
        score += 0.10

    return round(min(1.0, score), 2)


def _collect_unknowns(self, result: TrainingData) -> list[str]:
    unknowns = []
    sg = result.stats_gain

    if result.training_type == "unknown":
        unknowns.append("training_type")
    if all(g is None for g in [sg.speed, sg.stamina, sg.power, sg.guts, sg.wisdom]):
        unknowns.append("stats_gain")
    if result.failure_rate is None:
        unknowns.append("failure_rate")
    if result.support_count is None:
        unknowns.append("support_count")
    if result.friendship is None:
        unknowns.append("friendship")
    if result.fragment_color is None and result.fragment_available is not False:
        unknowns.append("fragment_color")
    if result.vitality_bar_percent is None:
        unknowns.append("vitality_bar_percent")
    return unknowns
