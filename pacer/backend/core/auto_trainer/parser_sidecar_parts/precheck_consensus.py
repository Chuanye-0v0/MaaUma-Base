"""Reconcile OCR gain votes across repeated precheck frames."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _apply_stable_precheck_gain_consensus(
    hooks,
    *,
    option: dict[str, Any],
    parser: Any,
    execution_root: Path,
    tab: str,
    scenario: str | None = "grand_masters",
) -> dict[str, Any] | None:
    unknown_fields = option.get("unknown_fields")
    stats_gain_unreliable = isinstance(unknown_fields, list) and any(
        field in unknown_fields
        for field in (
            "local_template_incomplete",
            "local_ocr_value_unreliable",
            "stats_gain_unreliable",
            "stats_gain_partial",
            "stats_gain",
        )
    )
    if float(option.get("confidence", 0.0) or 0.0) >= 0.65 and not stats_gain_unreliable:
        return None

    expected_keys = hooks._EXPECTED_TRAINING_GAIN_KEYS.get(tab)
    if expected_keys is None:
        return None

    # Precheck frames are only a recovery path.  Once the selected live frame
    # already has a strict, decision-safe primary gain, weaker prechecks must
    # not erase it or lower the option confidence.
    primary_column = hooks._stats_gain_columns_by_attr(option.get("stats_gain_ocr")).get(tab)
    primary_value = hooks._clean_stats_mapping(option.get("stats_gain")).get(tab)
    if hooks._dynamic_gain_is_reliable(option.get("stats_gain_ocr"), primary_column, tab, primary_value):
        return None
    primary_strict = hooks.classify_reliable_exact_gain(primary_column, attribute_id=tab)
    if (
        primary_strict.get("status") == "reliable_exact"
        and hooks._clean_stats_mapping(option.get("stats_gain")).get(tab)
        == primary_strict.get("value")
    ):
        return None

    candidate_paths = sorted(
        hooks._glob(execution_root / "raw_720", f"{tab}.attempt-*.precheck_*.png")
    )
    if len(candidate_paths) < 2:
        return None

    candidates: list[tuple[Path, dict[str, Any], dict[str, int]]] = []
    for path in candidate_paths:
        try:
            candidate = hooks._normalize_parsed_option(
                hooks._parse_for_scenario(parser, path, scenario),
                fallback_tab=tab,
                scenario=scenario,
            )
        except Exception:
            return None
        candidates.append(
            (path, candidate, hooks._accepted_precheck_gain_fields(candidate, expected_keys))
        )

    # A field that is conservative-partial in one frame may still be safe to
    # promote when every precheck independently reports the same internally
    # conserved value.  Do not use this fallback for a missing primary field.
    candidates = [
        (path, candidate, hooks._with_stable_conserved_fields(candidate, accepted, expected_keys))
        for path, candidate, accepted in candidates
    ]

    field_votes: dict[str, list[tuple[Path, dict[str, Any], int]]] = {
        key: [] for key in expected_keys
    }
    for path, candidate, accepted_fields in candidates:
        for key, value in accepted_fields.items():
            field_votes[key].append((path, candidate, value))

    consensus_fields: dict[str, tuple[Path, dict[str, Any], int]] = {}
    conflicting_fields: dict[str, list[int]] = {}
    for key, votes in field_votes.items():
        values = {value for _, _, value in votes}
        if len(values) > 1:
            conflicting_fields[key] = sorted(values)
            continue
        missing_candidates = [
            candidate
            for _, candidate, accepted_fields in candidates
            if key not in accepted_fields
        ]
        vote_states = [
            hooks._precheck_field_vote_state(candidate, key)
            for candidate in missing_candidates
        ]
        rejected_values = {
            value
            for candidate, state in zip(missing_candidates, vote_states)
            if state == "explicitly_rejected"
            if (value := hooks._precheck_field_observed_value(candidate, key)) is not None
        }
        unresolved_values = {
            value
            for candidate, state in zip(missing_candidates, vote_states)
            if state == "missing"
            if (value := hooks._precheck_field_observed_value(candidate, key)) is not None
        }

        # Only accepted OCR values vote.  A known rejected multi-digit token
        # is not a missing frame; it carries no vote.  Conversely, an
        # unresolved token with a numeric value is still ambiguous and must
        # block a primary-field promotion.  Non-primary fields also stay out
        # when rejected evidence itself disagrees across frames.
        if unresolved_values:
            conflicting_fields[key] = sorted(values | unresolved_values)
            continue
        if key != tab and len(rejected_values) > 1:
            conflicting_fields[key] = sorted(values | rejected_values)
            continue
        if votes:
            consensus_fields[key] = max(
                votes,
                key=lambda item: (
                    float(item[1].get("confidence", 0.0) or 0.0),
                    str(item[0]),
                ),
            )

    if tab in conflicting_fields:
        hooks._demote_ambiguous_precheck_primary(option, tab)
        return None
    if tab not in consensus_fields:
        hooks._demote_ambiguous_precheck_primary(option, tab)
        return None

    selected_path, selected, _ = max(
        candidates,
        key=lambda item: (float(item[1].get("confidence", 0.0) or 0.0), str(item[0])),
    )
    consensus_total = {
        key: value for key, (_path, _candidate, value) in consensus_fields.items()
    }
    option["stats_gain"] = dict(consensus_total)
    option["base_gain"] = {
        key: value
        for key, (_path, candidate, _value) in consensus_fields.items()
        if (value := hooks._clean_stats_mapping(candidate.get("base_gain")).get(key, 0)) > 0
    }
    option["bonus_gain"] = {
        key: value
        for key, (_path, candidate, _value) in consensus_fields.items()
        if (value := hooks._clean_stats_mapping(candidate.get("bonus_gain")).get(key, 0)) > 0
    }
    option["fragment_or_scenario_gain"] = dict(option["bonus_gain"])
    option["stats_gain_total"] = dict(consensus_total)
    option["total_gain"] = dict(consensus_total)
    option["stats_gain_ocr"] = selected.get("stats_gain_ocr")
    option["confidence"] = max(float(option.get("confidence", 0.0) or 0.0), 0.7)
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
        stats_gain=option["stats_gain"],
        base_gain=option["base_gain"],
        fragment_or_scenario_gain=option["bonus_gain"],
        total_gain=option["total_gain"],
        stats_gain_ocr=option["stats_gain_ocr"],
        unknown_fields=unknown_fields if isinstance(unknown_fields, list) else [],
    )
    return {
        "candidate_count": len(candidates),
        "candidate_paths": [str(path.relative_to(execution_root)) for path, _, _ in candidates],
        "selected_path": str(selected_path.relative_to(execution_root)),
        "stats_gain": consensus_total,
        "consensus_fields": {
            key: {
                "accepted_count": len(field_votes[key]),
                "source_path": str(path.relative_to(execution_root)),
                "value": value,
            }
            for key, (path, _candidate, value) in consensus_fields.items()
        },
        "conflicting_fields": conflicting_fields,
    }


def _with_stable_conserved_fields(
    hooks,
    option: dict[str, Any],
    accepted: dict[str, int],
    expected_keys: set[str],
) -> dict[str, int]:
    result = dict(accepted)
    stats_gain = hooks._clean_stats_mapping(option.get("stats_gain"))
    total_gain = hooks._clean_stats_mapping(option.get("total_gain"))
    base_gain = hooks._clean_stats_mapping(option.get("base_gain"))
    bonus_gain = hooks._clean_stats_mapping(option.get("bonus_gain"))
    columns = hooks._stats_gain_columns_by_attr(option.get("stats_gain_ocr"))
    for key in expected_keys:
        value = stats_gain.get(key)
        if value is None or total_gain.get(key) != value:
            continue
        if base_gain.get(key, 0) + bonus_gain.get(key, 0) != value:
            continue
        strict = hooks.classify_reliable_exact_gain(columns.get(key), attribute_id=key)
        if strict.get("status") != "reliable_exact" or strict.get("value") != value:
            continue
        result.setdefault(key, value)
    return result


def _canonical_conserved_field_is_reliable(
    hooks,
    column: dict[str, Any] | None,
    value: int,
) -> bool:
    strict = hooks.classify_reliable_exact_gain(
        column,
        attribute_id=str(column.get("attribute_id") or "") if isinstance(column, dict) else None,
    )
    return strict.get("status") == "reliable_exact" and strict.get("value") == value


def _demote_ambiguous_precheck_primary(hooks, option: dict[str, Any], tab: str) -> None:
    option["stats_gain"].pop(tab, None)
    unknown_fields = option.get("unknown_fields")
    if isinstance(unknown_fields, list):
        hooks._append_unknown(unknown_fields, "stats_gain_partial")
    option["confidence"] = min(float(option.get("confidence", 0.0) or 0.0), 0.64)
    option["gain_breakdown"] = hooks._build_gain_breakdown(
        stats_gain=option["stats_gain"],
        base_gain=hooks._clean_stats_mapping(option.get("base_gain")),
        fragment_or_scenario_gain=hooks._clean_stats_mapping(option.get("bonus_gain")),
        total_gain=hooks._clean_stats_mapping(option.get("total_gain")),
        stats_gain_ocr=option.get("stats_gain_ocr"),
        unknown_fields=unknown_fields if isinstance(unknown_fields, list) else [],
    )


def _precheck_field_vote_state(hooks, option: dict[str, Any], key: str) -> str:
    """Classify a precheck field without letting unsafe values cast a vote."""
    column = hooks._stats_gain_columns_by_attr(option.get("stats_gain_ocr")).get(key)
    if not isinstance(column, dict):
        return "missing"
    if str(column.get("status") or "") in {"rejected", "unreliable"}:
        return "explicitly_rejected"
    # A confirmed '+' with an unreliable multi-digit token is an explicit
    # refusal of that layer.  It remains distinct from a missing observation.
    for candidate in column.get("candidates") or []:
        if not isinstance(candidate, dict) or candidate.get("value") is None:
            continue
        tokens = [str(token) for token in candidate.get("tokens") or []]
        if sum(token.isdigit() for token in tokens[1:]) < 2:
            continue
        matches = candidate.get("component_matches")
        if not isinstance(matches, list) or not matches:
            continue
        if len(matches) != len(tokens):
            return "missing"
        if all(
            isinstance(match, dict) and bool(match.get("reliable"))
            for match in matches
        ):
            continue
        plus = matches[0]
        if isinstance(plus, dict) and bool(plus.get("reliable")):
            return "explicitly_rejected"
    return "missing"


def _precheck_field_observed_value(hooks, option: dict[str, Any], key: str) -> int | None:
    value = hooks._clean_stats_mapping(option.get("total_gain")).get(key)
    return value if isinstance(value, int) else None


def _accepted_precheck_gain_fields(
    hooks,
    option: dict[str, Any],
    expected_keys: set[str],
) -> dict[str, int]:
    total_gain = hooks._clean_stats_mapping(option.get("total_gain"))
    columns = hooks._stats_gain_columns_by_attr(option.get("stats_gain_ocr"))
    accepted: dict[str, int] = {}
    base_gain = hooks._clean_stats_mapping(option.get("base_gain"))
    bonus_gain = hooks._clean_stats_mapping(option.get("bonus_gain"))
    for key in expected_keys:
        value = total_gain.get(key)
        column = columns.get(key)
        if not isinstance(value, int) or not isinstance(column, dict):
            continue
        if (
            hooks.classify_reliable_exact_gain(column, attribute_id=key).get("status") != "reliable_exact"
            or hooks.classify_reliable_exact_gain(column, attribute_id=key).get("value") != value
        ):
            continue
        if base_gain.get(key, 0) + bonus_gain.get(key, 0) != value:
            continue
        accepted[key] = value
    return accepted


def _column_accepted_components_are_reliable(hooks, column: dict[str, Any]) -> bool:
    return hooks.classify_reliable_exact_gain(
        column,
        attribute_id=str(column.get("attribute_id") or ""),
    ).get("status") == "reliable_exact"
