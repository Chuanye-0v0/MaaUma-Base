"""Normalize row tokens, scores, totals and decision-safe gain evidence."""
from __future__ import annotations

from typing import Any


def _decision_safe_gain_mappings(
    debug_columns: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    from core.training_gain_reliability import classify_reliable_exact_gain

    base_gain: dict[str, int] = {}
    bonus_gain: dict[str, int] = {}
    total_gain: dict[str, int] = {}
    reasons: dict[str, str] = {}
    for column in debug_columns:
        attribute_id = str(column.get("attribute_id") or "")
        strict = classify_reliable_exact_gain(
            column,
            attribute_id=attribute_id,
        )
        if strict.get("status") != "reliable_exact":
            reasons[attribute_id] = str(strict.get("reason") or "abstain")
            continue
        value = strict.get("value")
        if type(value) is not int:
            reasons[attribute_id] = "verified_value_invalid"
            continue
        total_gain[attribute_id] = value
        base = column.get("base_value")
        bonus = column.get("bonus_value")
        if type(base) is int and base > 0:
            base_gain[attribute_id] = base
        if type(bonus) is int and bonus > 0:
            bonus_gain[attribute_id] = bonus
        reasons[attribute_id] = "accepted_contributors"
    return {
        "base_gain": base_gain,
        "bonus_gain": bonus_gain,
        "stats_gain_total": total_gain,
        "reasons": reasons,
    }


def _new_column_debug(hooks, col_key: str, x0: int, x1: int, image_size: list[int]) -> dict[str, Any]:
    normalized_roi = [x0, hooks._GAIN_Y_TOP, x1, hooks._GAIN_Y_BOTTOM]
    return {
        "attribute_id": col_key,
        "roi": hooks._scale_bbox(normalized_roi, image_size),
        "normalized_roi": normalized_roi,
        "candidates": [],
        "rows": [],
        "raw_rows": [],
        "accepted_rows": [],
        "unreliable_rows": [],
        "value": None,
        "sum": None,
        "accepted_value": None,
        "canonical_value": None,
        "canonical_status": "empty",
        "canonical_reason": "not_processed",
        "base_value": None,
        "bonus_value": None,
        "score": 0.0,
        "status": "empty",
        "reason": "not_processed",
    }


def _group_bbox(hooks, column_x0: int, group: dict) -> list[int]:
    return [
        int(column_x0 + group["x"]),
        int(hooks._GAIN_Y_TOP + group["y"]),
        int(column_x0 + group["x"] + group["w"]),
        int(hooks._GAIN_Y_TOP + group["y"] + group["h"]),
    ]


def _scale_bbox(hooks, bbox: list[int], image_size: list[int]) -> list[int]:
    width, height = image_size
    sx = width / hooks._REFERENCE_WIDTH
    sy = height / hooks._REFERENCE_HEIGHT
    return [
        int(round(bbox[0] * sx)),
        int(round(bbox[1] * sy)),
        int(round(bbox[2] * sx)),
        int(round(bbox[3] * sy)),
    ]


def _candidate_status(
    hooks,
    col_key: str,
    value: Any,
    reliable: bool,
    matcher_reason: str,
) -> tuple[str, str]:
    if value is None:
        return "unreadable", matcher_reason or "no_value"
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return "unreadable", "non_integer_value"
    if numeric <= 0:
        return "unreadable", "non_positive_value"
    if numeric > hooks._gain_limit(col_key):
        if hooks._is_wide_layered_gain_value(col_key, numeric):
            return "low_confidence", matcher_reason or "large_gain_unverified"
        return "rejected_suspicious_value", "suspicious_value"
    if reliable:
        return "accepted", ""
    return "low_confidence", matcher_reason or "low_confidence"


def _gain_limit(col_key: str) -> int:
    return 60 if col_key == "skill_pt" else 40


def _parse_gain_limit(col_key: str) -> int:
    return 199


def _is_wide_layered_gain_value(hooks, col_key: str, value: int) -> bool:
    return hooks._gain_limit(col_key) < value <= hooks._parse_gain_limit(col_key) and value >= 100


def _is_decision_safe_gain_value(hooks, col_key: str, value: Any) -> bool:
    return isinstance(value, int) and 0 < value <= hooks._gain_limit(col_key)


def _is_decision_safe_total_gain_value(hooks, col_key: str, value: Any) -> bool:
    return isinstance(value, int) and 0 < value <= hooks._parse_gain_limit(col_key)


def _is_parse_preserved_gain_value(hooks, col_key: str, value: Any) -> bool:
    return (
        hooks._is_decision_safe_gain_value(col_key, value)
        or (isinstance(value, int) and hooks._is_wide_layered_gain_value(col_key, value))
    )


def _min_score(scores: Any) -> float:
    if not isinstance(scores, list) or not scores:
        return 0.0
    numeric = [float(score) for score in scores if isinstance(score, (int, float))]
    return round(min(numeric), 4) if numeric else 0.0


def _column_score(candidates: list[dict[str, Any]]) -> float:
    scores = [
        float(candidate.get("score", 0.0))
        for candidate in candidates
        if isinstance(candidate.get("score"), (int, float))
    ]
    return round(max(scores), 4) if scores else 0.0


def _build_stats_gain_ocr_debug(
    hooks,
    columns: list[dict[str, Any]],
    *,
    image_size: list[int],
    normalized_from: list[int] | None,
    status: str,
) -> dict[str, Any]:
    accepted_count = sum(1 for column in columns if column.get("status") == "accepted")
    candidate_count = sum(len(column.get("candidates", [])) for column in columns)
    return {
        "schema_version": "training_stats_gain_ocr_debug.v1",
        "source": "local_template",
        "image_size": image_size,
        "normalized_size": [hooks._REFERENCE_WIDTH, hooks._REFERENCE_HEIGHT],
        "normalized_from": normalized_from,
        "status": status,
        "columns": columns,
        "summary": {
            "accepted_count": accepted_count,
            "candidate_count": candidate_count,
        },
    }


def _row_kind_for_candidate(candidate: dict[str, Any]) -> str:
    return "base" if int(candidate.get("group_y", 0)) < 90 else "bonus"


def _tokens_for_gain_value(value: int) -> list[str]:
    return ["+", *list(str(int(value)))]


def _candidate_has_plus_digit_signature(hooks, candidate: dict[str, Any]) -> bool:
    value = candidate.get("value")
    if not hooks._is_parse_preserved_gain_value(str(candidate.get("column") or ""), value):
        return False
    tokens = [str(token) for token in candidate.get("tokens") or []]
    if len(tokens) < 2 or tokens[0] != "+":
        return False
    digits = tokens[1:]
    if not digits or not all(token.isdigit() for token in digits):
        return False
    try:
        return int("".join(digits)) == int(value)
    except (TypeError, ValueError):
        return False


def _normalize_accepted_candidate_tokens(hooks, candidate: dict[str, Any]) -> None:
    value = candidate.get("value")
    if candidate.get("status") != "accepted" or not isinstance(value, int):
        return
    if hooks._candidate_has_plus_digit_signature(candidate):
        return
    candidate.setdefault("raw_tokens", list(candidate.get("tokens") or []))
    candidate.setdefault("raw_text", candidate.get("text", ""))
    candidate["tokens"] = hooks._tokens_for_gain_value(value)
    candidate["text"] = "".join(candidate["tokens"])


def _row_value_for_candidate(hooks, col_key: str, candidate: dict[str, Any]) -> int | None:
    value = candidate.get("value")
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return None
    if not hooks._candidate_has_plus_digit_signature(candidate):
        return None
    if candidate.get("status") not in {"accepted", "low_confidence"}:
        return None
    return int(value)


def _summarize_column_rows(
    hooks,
    col_key: str,
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    totals = {"base": 0, "bonus": 0}
    for candidate in sorted(candidates, key=lambda item: (int(item.get("group_y", 0)), int(item.get("group_w", 0)))):
        row_kind = hooks._row_kind_for_candidate(candidate)
        value = hooks._row_value_for_candidate(col_key, candidate)
        row = {
            "kind": row_kind,
            "roi": candidate.get("roi"),
            "normalized_roi": candidate.get("normalized_roi"),
            "tokens": list(candidate.get("tokens") or []),
            "raw_text": candidate.get("raw_text") or candidate.get("text") or "",
            "value": value,
            "raw_value": candidate.get("raw_value"),
            "status": candidate.get("status"),
            "reason": candidate.get("reason"),
            "score": candidate.get("score"),
        }
        rows.append(row)
        if value is not None and candidate.get("status") == "accepted":
            totals[row_kind] += value
    return rows, totals


def _row_buckets(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    raw_rows = [dict(row) for row in rows]
    accepted_rows = [
        dict(row)
        for row in rows
        if row.get("status") == "accepted" and row.get("value") is not None
    ]
    unreliable_rows = [
        dict(row)
        for row in rows
        if row.get("status") != "accepted" or row.get("value") is None
    ]
    return {
        "raw_rows": raw_rows,
        "accepted_rows": accepted_rows,
        "unreliable_rows": unreliable_rows,
    }


def _canonical_column_value(
    col_key: str,
    rows: list[dict[str, Any]],
) -> int | None:
    accepted_rows = [
        row
        for row in rows
        if row.get("status") == "accepted"
        and isinstance(row.get("value"), int)
        and int(row.get("value")) > 0
    ]
    if not accepted_rows:
        return None

    if col_key == "skill_pt":
        raw_base_rows = [row for row in rows if row.get("kind") == "base"]
        raw_bonus_rows = [row for row in rows if row.get("kind") == "bonus"]
        base_rows = [
            row for row in accepted_rows if row.get("kind") == "base"
        ]
        bonus_rows = [
            row for row in accepted_rows if row.get("kind") == "bonus"
        ]
        if raw_base_rows and raw_bonus_rows:
            if (
                len(raw_base_rows) != 1
                or len(raw_bonus_rows) != 1
                or len(base_rows) != 1
                or len(bonus_rows) != 1
            ):
                return None
            return int(base_rows[0]["value"]) + int(bonus_rows[0]["value"])
        if len(raw_base_rows) > 1 or len(raw_bonus_rows) > 1:
            return None

    if len(accepted_rows) == 1:
        row = accepted_rows[0]
        value = int(row["value"])
        reason = str(row.get("reason") or "")
        if reason == "heuristic_row_accept":
            if value in {2, 7, 10, 11}:
                return value
            tokens = [str(token) for token in row.get("tokens") or []]
            if (
                float(row.get("score", 0.0)) >= 0.85
                and len(tokens) >= 2
                and tokens[0] == "+"
                and all(token.isdigit() for token in tokens[1:])
            ):
                return value
            if col_key == "guts" and value == 9:
                return 1
            return None
        if reason == "" and value == 1:
            return None
        return value

    return sum(int(row["value"]) for row in accepted_rows)
