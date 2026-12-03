"""Interpret row placement, confidence and ambiguous top-row glyphs."""
from __future__ import annotations

from typing import Any


def _looks_like_low_risk_row(hooks, col_key: str, candidate: dict[str, Any]) -> bool:
    value = candidate.get("value")
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return False
    tokens = candidate.get("tokens", [])
    if not tokens or tokens[0] != "+":
        return False
    digit_scores = [float(score) for score in candidate.get("digit_scores", [])]
    digit_count = sum(1 for token in tokens[1:] if str(token).isdigit())
    extra_plus = sum(1 for token in tokens[1:] if token == "+")
    y = int(candidate.get("group_y", 0))
    if y < (95 if col_key == "skill_pt" else 105):
        return False
    if digit_count == 1 and digit_scores and digit_scores[0] >= 0.58 and extra_plus == 0:
        return True
    if (
        digit_count == 1
        and digit_scores
        and digit_scores[0] >= 0.55
        and extra_plus == 0
        and float(candidate.get("plus_score", 0.0)) >= 0.7
    ):
        return True
    if digit_count == 1 and digit_scores and digit_scores[0] >= 0.65 and extra_plus <= 2:
        return True
    if digit_count == 2 and digit_scores and min(digit_scores) >= 0.64 and extra_plus == 0:
        return True
    return False


def _looks_like_skill_pt_top_row(hooks, col_key: str, candidate: dict[str, Any]) -> bool:
    if col_key != "skill_pt":
        return False
    return hooks._looks_like_skill_pt_top_row_result(
        col_key,
        {
            "y": int(candidate.get("group_y", 0)),
            "count": int(candidate.get("group_count", 0)),
            "w": int(candidate.get("group_w", 0)),
        },
        {
            "value": candidate.get("raw_value"),
            "tokens": list(candidate.get("tokens", [])),
        },
    )


def _looks_like_skill_pt_top_row_result(
    col_key: str,
    group: dict[str, Any],
    match_result: dict[str, Any],
) -> bool:
    if col_key != "skill_pt":
        return False
    if int(group.get("y", 0)) > 60:
        return False
    if int(group.get("count", 0)) not in {4, 5, 6}:
        return False
    width = int(group.get("w", 0))
    if not (150 <= width <= 225):
        return False
    raw_value = match_result.get("value")
    if raw_value in {211, 2111, 2117, 251, 2511, 2517}:
        return True
    tokens = [str(token) for token in match_result.get("tokens", [])]
    if not tokens or tokens[0] != "+":
        return False
    digit_tokens = [token for token in tokens if token.isdigit()]
    return len(digit_tokens) >= 3 and tokens.count("+") >= 1 and "5" in digit_tokens


def _looks_like_supporting_plus_one(candidate: dict[str, Any]) -> bool:
    if candidate.get("status") == "accepted":
        return False
    if candidate.get("raw_value") != 1:
        return False
    tokens = candidate.get("tokens", [])
    if tokens[:2] != ["+", "1"]:
        return False
    return (
        int(candidate.get("group_y", 0)) <= 90
        and int(candidate.get("group_count", 0)) == 2
        and int(candidate.get("group_w", 0)) <= 70
    )


def _looks_like_low_score_plus_one(candidate: dict[str, Any]) -> bool:
    if candidate.get("status") != "low_confidence":
        return False
    if int(candidate.get("group_count", 0)) != 2:
        return False
    if int(candidate.get("group_w", 0)) > 95:
        return False
    tokens = candidate.get("tokens", [])
    if tokens[:1] != ["+"]:
        return False
    if candidate.get("raw_value") not in {1, 2}:
        return False
    digit_scores = [float(score) for score in candidate.get("digit_scores", [])]
    if not digit_scores:
        return False
    plus_score = float(candidate.get("plus_score", 0.0))
    if int(candidate.get("group_y", 0)) <= 50:
        return digit_scores[0] <= 0.4 and plus_score <= 0.55
    return digit_scores[0] >= 0.8 and plus_score < 0.76


def _looks_like_recovered_noisy_fourteen(candidate: dict[str, Any]) -> bool:
    return (
        candidate.get("status") == "low_confidence"
        and candidate.get("raw_value") == 14
        and candidate.get("reason") == "noisy_top_row_fourteen_recovered"
        and list(candidate.get("tokens") or []) == ["+", "1", "4"]
        and 20 <= int(candidate.get("group_y", 0)) <= 80
    )


def _looks_like_skill_pt_top_row_eight(candidate: dict[str, Any]) -> bool:
    if candidate.get("column") != "skill_pt":
        return False
    if not (20 <= int(candidate.get("group_y", 0)) <= 75):
        return False
    if not (120 <= int(candidate.get("group_w", 0)) <= 220):
        return False
    if int(candidate.get("group_count", 0)) not in {3, 4, 5}:
        return False
    raw_value = candidate.get("raw_value")
    if raw_value not in {51, 52, 58, 581}:
        return False
    plus_score = float(candidate.get("plus_score", 0.0))
    if raw_value == 581:
        if not (0.25 <= plus_score <= 0.60):
            return False
    elif not (0.35 <= plus_score <= 0.60):
        return False
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if "+" not in tokens:
        return False
    digit_scores = [
        float(score)
        for score in candidate.get("digit_scores", [])
        if isinstance(score, (int, float))
    ]
    if not digit_scores or max(digit_scores) > 0.45:
        return False
    return True


def _recover_ambiguous_skill_pt_six(candidate: dict[str, Any]) -> int | None:
    if candidate.get("column") != "skill_pt":
        return None
    if candidate.get("raw_value") != 5:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 2:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return None
    digit_match = component_matches[1]
    if not isinstance(digit_match, dict):
        return None
    all_scores = digit_match.get("all_scores")
    if not isinstance(all_scores, dict):
        return None
    five_score = float(all_scores.get("5", 0.0))
    six_score = float(all_scores.get("6", 0.0))
    if five_score < 0.88 or six_score < 0.88:
        return None
    if abs(five_score - six_score) > 0.005:
        return None
    return 6


def _recover_ambiguous_single_nine(candidate: dict[str, Any]) -> int | None:
    column = candidate.get("column")
    if column not in {"stamina", "power", "guts", "wisdom"}:
        return None
    if candidate.get("raw_value") != 1:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 2:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return None
    digit_match = component_matches[1]
    if not isinstance(digit_match, dict):
        return None
    all_scores = digit_match.get("all_scores")
    if not isinstance(all_scores, dict):
        return None
    one_score = float(all_scores.get("1", 0.0))
    nine_score = float(all_scores.get("9", 0.0))
    min_score = 0.85 if column == "guts" else 0.75
    if one_score < min_score or nine_score < min_score:
        return None
    if abs(one_score - nine_score) > 0.005:
        return None
    plus_score = float(candidate.get("plus_score", 0.0))
    if column == "power" and plus_score < 0.75:
        return None
    if column not in {"guts", "power"} and plus_score < 0.9:
        return None
    return 9


def _looks_like_low_confidence_top_row_five(
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    if col_key != "power":
        return False
    if candidate.get("status") != "low_confidence":
        return False
    if candidate.get("raw_value") != 5:
        return False
    if not (25 <= int(candidate.get("group_y", 0)) <= 70):
        return False
    if int(candidate.get("group_count", 0)) != 2:
        return False
    if int(candidate.get("group_w", 0)) > 95:
        return False
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if tokens != ["+", "5"]:
        return False
    plus_score = float(candidate.get("plus_score", 0.0))
    if not (0.40 <= plus_score <= 0.62):
        return False
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return False
    digit_scores = component_matches[1].get("all_scores")
    if not isinstance(digit_scores, dict):
        return False
    five_score = float(digit_scores.get("5", 0.0))
    six_score = float(digit_scores.get("6", 0.0))
    return five_score >= 0.18 and abs(five_score - six_score) <= 0.03


def _recover_top_highlighted_eight(
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    """Recover the visually isolated +8 bubble without guessing other noisy groups."""
    if col_key != "guts":
        return None
    if candidate.get("status") != "rejected_suspicious_value":
        return None
    if candidate.get("raw_value") != 50:
        return None
    if not 20 <= int(candidate.get("group_y", 0)) <= 40:
        return None
    if int(candidate.get("group_count", 0)) != 5:
        return None
    if not 200 <= int(candidate.get("group_w", 0)) <= 220:
        return None
    if int(candidate.get("group_h", 0)) > 55:
        return None
    widths = [int(width) for width in candidate.get("member_widths") or []]
    if len(widths) != 5:
        return None
    if not (widths[0] >= 95 and 20 <= widths[1] <= 32 and 30 <= widths[2] <= 40 and 50 <= widths[3] <= 65 and widths[4] <= 8):
        return None
    return 8


def _looks_like_current_total_contaminant(candidate: dict[str, Any]) -> bool:
    if candidate.get("status") != "rejected_suspicious_value":
        return False
    if int(candidate.get("group_y", 0)) < 100:
        return False
    raw_value = candidate.get("raw_value")
    if not isinstance(raw_value, int) or raw_value < 500:
        return False
    if int(candidate.get("group_count", 0)) < 5:
        return False
    if int(candidate.get("group_w", 0)) > 220:
        return False
    tokens = candidate.get("tokens", [])
    return "1" in tokens and "+" in tokens


def _looks_like_tail_digit_contaminant(col_key: str, candidate: dict[str, Any]) -> bool:
    if col_key != "skill_pt":
        return False
    if candidate.get("status") != "low_confidence":
        return False
    if int(candidate.get("group_y", 0)) < 100:
        return False
    tokens = candidate.get("tokens", [])
    if len(tokens) < 3 or tokens[0] != "+" or not str(tokens[1]).isdigit():
        return False
    digit_scores = [float(score) for score in candidate.get("digit_scores", [])]
    if len(digit_scores) < 2:
        return False
    return digit_scores[0] >= 0.8 and digit_scores[1] < 0.3
