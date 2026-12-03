"""Classify gain candidates and decide which values contribute to a column."""
from __future__ import annotations

from typing import Any


def _build_candidate(
    hooks,
    col_key: str,
    column_x0: int,
    group: dict[str, Any],
    match_result: dict[str, Any],
    image_size: list[int],
) -> dict[str, Any]:
    raw_value = match_result.get("value")
    reliable = bool(match_result.get("reliable"))
    status, reason = hooks._candidate_status(col_key, raw_value, reliable, match_result.get("reason", ""))
    digit_scores = match_result.get("digit_scores", [])
    plus_score = float(match_result.get("plus_score", 0.0))
    group_bbox = hooks._group_bbox(column_x0, group)
    members = list(group.get("members", []))
    return {
        "tokens": match_result.get("tokens", []),
        "text": "".join(str(token) for token in match_result.get("tokens", [])),
        "raw_value": raw_value,
        "value": raw_value,
        "scores": match_result.get("scores", []),
        "digit_scores": digit_scores,
        "plus_score": plus_score,
        "component_matches": match_result.get("component_matches", []),
        "score": hooks._min_score(match_result.get("scores", [])),
        "status": status,
        "reason": reason,
        "roi": hooks._scale_bbox(group_bbox, image_size),
        "normalized_roi": group_bbox,
        "group_y": int(group.get("y", 0)),
        "group_w": int(group.get("w", 0)),
        "group_h": int(group.get("h", 0)),
        "group_count": int(group.get("count", 0)),
        "group_area": int(group.get("area", 0)),
        "member_widths": [int(member.get("w", 0)) for member in members],
        "member_heights": [int(member.get("h", 0)) for member in members],
        "column": col_key,
        "matcher_reason": match_result.get("reason", ""),
    }


def _apply_column_acceptance_rules(
    hooks,
    col_key: str,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    for candidate in candidates:
        if (
            candidate.get("status") == "low_confidence"
            and hooks._looks_like_coherent_two_digit_match(candidate)
        ):
            candidate["status"] = "accepted"
            candidate["reason"] = "coherent_two_digit_match"
            continue
        if hooks._looks_like_tail_digit_contaminant(col_key, candidate):
            candidate["value"] = int(candidate["tokens"][1])
            candidate["status"] = "accepted"
            candidate["reason"] = "tail_digit_contaminant"
            continue
        recovered_ambiguous_23 = hooks._recover_ambiguous_twenty_three(candidate)
        if recovered_ambiguous_23 is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_ambiguous_23
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_zero_to_three_recovered"
            continue
        recovered_narrow_teen = hooks._recover_narrow_one_teen_value(col_key, candidate)
        if recovered_narrow_teen is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_narrow_teen
            candidate["status"] = "accepted"
            candidate["reason"] = "narrow_one_teen_recovered"
            continue
        recovered_teen = hooks._recover_teen_value(col_key, candidate)
        if recovered_teen is not None:
            candidate["value"] = recovered_teen
            candidate["status"] = "accepted"
            candidate["reason"] = "teen_value_recovered"
            continue
        recovered_multidigit = hooks._recover_narrow_leading_one_multidigit_value(
            col_key,
            candidate,
        )
        if recovered_multidigit is not None:
            candidate["corrected_from"] = candidate.get("raw_value")
            candidate["tokens"] = ["+"] + list(str(recovered_multidigit))
            candidate["value"] = recovered_multidigit
            candidate["status"] = "accepted"
            candidate["reason"] = "narrow_leading_one_multidigit_recovered"
            continue
        recovered_short_tail_eight = hooks._recover_short_tail_eight(col_key, candidate)
        if recovered_short_tail_eight is not None:
            candidate["corrected_from"] = candidate.get("raw_value")
            candidate["tokens"] = ["+", "8"]
            candidate["value"] = recovered_short_tail_eight
            candidate["status"] = "accepted"
            candidate["reason"] = "short_tail_eight_recovered"
            continue
        recovered_total = hooks._recover_current_total_value(candidate)
        if recovered_total is not None:
            candidate["value"] = recovered_total
            candidate["status"] = "accepted"
            candidate["reason"] = "current_total_contaminant"
            continue
        if hooks._looks_like_row_fragment_only(candidate):
            candidate["reason"] = "row_fragment_only"
            continue
        recovered_top_eight = hooks._recover_top_highlighted_eight(col_key, candidate)
        if recovered_top_eight is not None:
            candidate["corrected_from"] = candidate.get("raw_value")
            candidate["value"] = recovered_top_eight
            candidate["status"] = "accepted"
            candidate["reason"] = "top_highlighted_eight_recovered"
            continue
        if hooks._looks_like_current_total_contaminant(candidate):
            candidate["value"] = 1
            candidate["status"] = "accepted"
            candidate["reason"] = "current_total_contaminant"
            continue
        recovered_single_four = hooks._recover_ambiguous_single_four(col_key, candidate)
        if recovered_single_four is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_single_four
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_one_to_four_recovered"
            continue
        if hooks._looks_like_recovered_noisy_fourteen(candidate):
            candidate["status"] = "accepted"
            candidate["reason"] = "noisy_top_row_fourteen_recovered"
            continue
        recovered_single_nine = hooks._recover_ambiguous_single_nine(candidate)
        if recovered_single_nine is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_single_nine
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_one_to_nine_recovered"
            continue
        if hooks._looks_like_low_score_plus_one(candidate):
            candidate["value"] = 1
            candidate["status"] = "accepted"
            candidate["reason"] = "low_digit_score"
            continue
        if hooks._looks_like_low_confidence_top_row_five(col_key, candidate):
            candidate["value"] = 5
            candidate["status"] = "accepted"
            candidate["reason"] = "low_confidence_top_row_five"
            continue
        recovered_single_three = hooks._recover_ambiguous_single_three(candidate)
        if recovered_single_three is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_single_three
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_zero_to_three_recovered"
            continue
        recovered_single_three_from_six = hooks._recover_ambiguous_single_three_from_six(col_key, candidate)
        if recovered_single_three_from_six is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_single_three_from_six
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_six_to_three_recovered"
            continue
        if hooks._looks_like_skill_pt_top_row(col_key, candidate):
            candidate["value"] = 15
            candidate["status"] = "accepted"
            candidate["reason"] = "heuristic_skill_pt_top_row"
            continue
        if hooks._looks_like_skill_pt_top_row_eight(candidate):
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = 8
            candidate["status"] = "accepted"
            candidate["reason"] = "skill_pt_top_row_eight_recovered"
            continue
        recovered_skill_pt_six = hooks._recover_ambiguous_skill_pt_six(candidate)
        if recovered_skill_pt_six is not None:
            candidate["corrected_from"] = candidate.get("value")
            candidate["value"] = recovered_skill_pt_six
            candidate["status"] = "accepted"
            candidate["reason"] = "ambiguous_skill_pt_five_to_six_recovered"
            continue
        if hooks._looks_like_low_risk_row(col_key, candidate):
            candidate["status"] = "accepted"
            candidate["reason"] = candidate["reason"] or "heuristic_row_accept"

    has_other_accepted = any(
        candidate.get("status") == "accepted" and int(candidate.get("value") or 0) > 0
        for candidate in candidates
    )
    if has_other_accepted:
        for candidate in candidates:
            if hooks._looks_like_supporting_plus_one(candidate):
                candidate["value"] = 1
                candidate["status"] = "accepted"
                candidate["reason"] = "heuristic_supporting_plus_one"

    accepted_by_value = {
        int(candidate["value"])
        for candidate in candidates
        if candidate.get("status") == "accepted"
        and isinstance(candidate.get("value"), int)
    }
    for candidate in candidates:
        if candidate.get("status") != "low_confidence":
            continue
        value = candidate.get("value")
        if not isinstance(value, int) or value not in accepted_by_value:
            continue
        if not hooks._candidate_has_plus_digit_signature(candidate):
            continue
        if float(candidate.get("score", 0.0)) < 0.35:
            continue
        candidate["status"] = "accepted"
        candidate["reason"] = "corroborated_layered_row"

    for candidate in candidates:
        hooks._normalize_accepted_candidate_tokens(candidate)
        if candidate.get("status") == "rejected_suspicious_value":
            candidate["rejected_value"] = candidate.get("value")
            candidate["raw_tokens"] = list(candidate.get("tokens", []))
            candidate["raw_text"] = candidate.get("text", "")
            candidate["value"] = None
            candidate["tokens"] = []
            candidate["text"] = ""

    return candidates


def _candidate_contributes_to_column_value(
    hooks,
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    value = candidate.get("value")
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return False
    if not hooks._candidate_has_plus_digit_signature(candidate):
        return False
    return candidate.get("status") in {"accepted", "low_confidence"}


def _candidate_blocks_column_acceptance(
    hooks,
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    status = candidate.get("status")
    if status == "low_confidence" and hooks._candidate_contributes_to_column_value(col_key, candidate):
        return True
    if status == "unreadable":
        return False
    if status == "rejected_suspicious_value":
        return False
    return False


def _candidate_blocks_overall_reliability(
    hooks,
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    status = candidate.get("status")
    if status == "low_confidence" and hooks._candidate_contributes_to_column_value(col_key, candidate):
        return True
    if status == "accepted":
        return False
    if status == "rejected_suspicious_value":
        return False
    if status == "unreadable":
        return False
    return bool(candidate.get("raw_value") is not None)


def _has_strong_accepted_candidate(candidates: list[dict[str, Any]]) -> bool:
    weak_reasons = {
        "ambiguous_zero_to_three_recovered",
        "low_digit_score",
        "heuristic_supporting_plus_one",
    }
    for candidate in candidates:
        if candidate.get("status") != "accepted":
            continue
        if candidate.get("reason") in weak_reasons:
            continue
        if isinstance(candidate.get("value"), int) and candidate.get("value") > 0:
            return True
    return False
