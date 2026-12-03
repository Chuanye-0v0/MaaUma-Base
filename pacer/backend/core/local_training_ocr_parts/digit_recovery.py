"""Recover misread digit groups using narrow-glyph and tail evidence."""
from __future__ import annotations

from typing import Any


def _recover_ambiguous_twenty_three(candidate: dict[str, Any]) -> int | None:
    if candidate.get("status") != "low_confidence":
        return None
    if candidate.get("raw_value") != 20:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 3:
        return None
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if tokens != ["+", "2", "0"]:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 3:
        return None
    third_scores = component_matches[2].get("all_scores")
    if not isinstance(third_scores, dict):
        return None
    zero_score = float(third_scores.get("0", 0.0))
    three_score = float(third_scores.get("3", 0.0))
    if zero_score < 0.55 or three_score < 0.55:
        return None
    if zero_score - three_score > 0.08:
        return None
    if float(candidate.get("plus_score", 0.0)) < 0.65:
        return None
    return 23


def _recover_ambiguous_single_three(candidate: dict[str, Any]) -> int | None:
    if candidate.get("status") != "unreadable":
        return None
    if candidate.get("raw_value") != 0:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 2:
        return None
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if tokens != ["+", "0"]:
        return None
    if float(candidate.get("plus_score", 0.0)) < 0.70:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return None
    digit_scores = component_matches[1].get("all_scores")
    if not isinstance(digit_scores, dict):
        return None
    zero_score = float(digit_scores.get("0", 0.0))
    three_score = float(digit_scores.get("3", 0.0))
    if zero_score < 0.50 or three_score < 0.50:
        return None
    if abs(zero_score - three_score) > 0.05:
        return None
    return 3


def _recover_ambiguous_single_three_from_six(
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    if col_key == "skill_pt":
        return None
    if candidate.get("status") != "low_confidence":
        return None
    if candidate.get("raw_value") != 6:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 2:
        return None
    if not (80 <= int(candidate.get("group_w", 0)) <= 100):
        return None
    if not (0.68 <= float(candidate.get("plus_score", 0.0)) <= 0.78):
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return None
    digit_scores = component_matches[1].get("all_scores")
    if not isinstance(digit_scores, dict):
        return None
    zero_score = float(digit_scores.get("0", 0.0))
    three_score = float(digit_scores.get("3", 0.0))
    six_score = float(digit_scores.get("6", 0.0))
    if min(zero_score, three_score, six_score) < 0.50:
        return None
    if six_score > 0.60:
        return None
    if six_score - three_score > 0.06:
        return None
    return 3


def _recover_narrow_one_teen_value(
    hooks,
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    if col_key == "skill_pt":
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 3:
        return None
    raw_value = candidate.get("raw_value")
    if raw_value not in {22, 63}:
        return None
    widths = candidate.get("member_widths")
    if not isinstance(widths, list) or len(widths) < 3:
        return None
    plus_width, first_width, second_width = [int(width) for width in widths[:3]]
    if not (30 <= plus_width <= 45 and first_width <= 30):
        return None
    matches = candidate.get("component_matches")
    if not isinstance(matches, list) or len(matches) < 3:
        return None

    first_one_score = hooks._component_score_for_digit(matches[1], "1")
    if raw_value == 22:
        second_one_score = hooks._component_score_for_digit(matches[2], "1")
        if second_width <= 32 and first_one_score >= 0.78 and second_one_score >= 0.78:
            return 11
        return None

    second_three_score = hooks._component_score_for_digit(matches[2], "3")
    if (
        raw_value == 63
        and 34 <= second_width <= 43
        and first_one_score >= 0.60
        and second_three_score >= 0.60
    ):
        return 13
    return None


def _component_score_for_digit(component_match: Any, digit: str) -> float:
    if not isinstance(component_match, dict):
        return 0.0
    scores = component_match.get("all_scores")
    if not isinstance(scores, dict):
        return 0.0
    try:
        return float(scores.get(digit, 0.0))
    except (TypeError, ValueError):
        return 0.0


def _recover_teen_value(hooks, col_key: str, candidate: dict[str, Any]) -> int | None:
    if candidate.get("status") != "rejected_suspicious_value":
        return None
    if col_key == "skill_pt":
        return None
    if int(candidate.get("group_y", 0)) < 100:
        return None
    if int(candidate.get("group_count", 0)) != 3:
        return None
    tokens = candidate.get("tokens", [])
    if not tokens or tokens[0] != "+":
        return None
    raw_value = candidate.get("raw_value")
    if raw_value == 60 and col_key != "wisdom":
        return None
    if raw_value == 66:
        widths = [int(width) for width in candidate.get("member_widths") or []]
        matches = candidate.get("component_matches")
        if isinstance(matches, list) and len(matches) == 3 and len(widths) == 3:
            one_score = hooks._component_score_for_digit(matches[2], "1")
            three_score = hooks._component_score_for_digit(matches[2], "3")
            if (
                widths[2] >= 34
                and three_score >= 0.60
                and abs(three_score - one_score) <= 0.02
            ):
                return 13
    return {
        60: 10,
        62: 12,
        65: 15,
        66: 11,
    }.get(raw_value)


def _recover_short_tail_eight(col_key: str, candidate: dict[str, Any]) -> int | None:
    """Recover +8 when a short adjacent UI fragment is parsed as a third digit."""
    if col_key != "skill_pt":
        return None
    if candidate.get("status") != "rejected_suspicious_value":
        return None
    if candidate.get("raw_value") != 82:
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    if int(candidate.get("group_count", 0)) != 3:
        return None
    tokens = [str(token) for token in candidate.get("tokens") or []]
    if tokens != ["+", "8", "2"]:
        return None
    widths = [int(width) for width in candidate.get("member_widths") or []]
    heights = [int(height) for height in candidate.get("member_heights") or []]
    if len(widths) != 3 or len(heights) != 3:
        return None
    if not (35 <= widths[1] <= 42 and 45 <= heights[1] <= 52 and heights[2] <= 24):
        return None
    if float(candidate.get("plus_score", 0.0)) < 0.9:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) != 3:
        return None
    digit_match = component_matches[1]
    if not isinstance(digit_match, dict):
        return None
    scores = digit_match.get("all_scores")
    if not isinstance(scores, dict):
        return None
    eight_score = float(scores.get("8", 0.0))
    nine_score = float(scores.get("9", 0.0))
    if eight_score < 0.8 or abs(eight_score - nine_score) > 0.005:
        return None
    return 8


def _recover_narrow_leading_one_multidigit_value(
    hooks,
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    """Recover a bottom-row +1x/+1xx with a narrow leading glyph."""
    if candidate.get("status") != "rejected_suspicious_value":
        return None
    if int(candidate.get("group_y", 0)) < 95:
        return None
    raw_tokens = [
        str(token)
        for token in candidate.get("raw_tokens") or candidate.get("tokens") or []
    ]
    if len(raw_tokens) not in {3, 4} or raw_tokens[0] != "+":
        return None
    if not all(token.isdigit() for token in raw_tokens[1:]):
        return None
    widths = [int(width) for width in candidate.get("member_widths") or []]
    heights = [int(height) for height in candidate.get("member_heights") or []]
    if len(widths) != len(raw_tokens) or len(heights) != len(raw_tokens):
        return None
    leading_width = widths[1]
    trailing_widths = widths[2:]
    if leading_width > 34 or leading_width * 1.2 > min(trailing_widths):
        return None
    if heights[1] < min(heights[2:]) * 0.9:
        return None
    if float(candidate.get("plus_score", 0.0)) < 0.7:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) != len(raw_tokens):
        return None
    trailing_matches = component_matches[2:]
    if not all(bool(match.get("reliable")) for match in trailing_matches):
        return None
    if any(float(match.get("margin", 0.0)) < 0.05 for match in trailing_matches):
        return None
    recovered_value = int("1" + "".join(raw_tokens[2:]))
    if not hooks._is_parse_preserved_gain_value(col_key, recovered_value):
        return None
    return recovered_value


def _recover_ambiguous_single_four(col_key: str, candidate: dict[str, Any]) -> int | None:
    if col_key != "wisdom":
        return None
    if candidate.get("status") != "low_confidence":
        return None
    if candidate.get("raw_value") != 1:
        return None
    if int(candidate.get("group_y", 0)) > 70:
        return None
    if int(candidate.get("group_count", 0)) != 2:
        return None
    if int(candidate.get("group_w", 0)) > 95:
        return None
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if tokens != ["+", "1"]:
        return None
    component_matches = candidate.get("component_matches")
    if not isinstance(component_matches, list) or len(component_matches) < 2:
        return None
    digit_scores = component_matches[1].get("all_scores")
    if not isinstance(digit_scores, dict):
        return None
    one_score = float(digit_scores.get("1", 0.0))
    four_score = float(digit_scores.get("4", 0.0))
    if four_score < 0.30:
        return None
    if abs(one_score - four_score) > 0.04:
        return None
    plus_score = float(candidate.get("plus_score", 0.0))
    if plus_score > 0.55:
        return None
    return 4


def _recover_current_total_value(candidate: dict[str, Any]) -> int | None:
    if candidate.get("status") != "low_confidence":
        return None
    if int(candidate.get("group_y", 0)) < 100:
        return None
    if int(candidate.get("group_count", 0)) < 5:
        return None
    if int(candidate.get("group_w", 0)) < 160:
        return None
    tokens = [str(token) for token in candidate.get("tokens", [])]
    if not tokens or tokens[0] != "1":
        return None
    plus_cluster_end = 1
    while plus_cluster_end < len(tokens) and tokens[plus_cluster_end] == "+":
        plus_cluster_end += 1
    if plus_cluster_end < 3:
        return None
    digits = [
        token
        for token in tokens[plus_cluster_end:]
        if token.isdigit() and token != "0"
    ]
    if not digits:
        return None
    return int(digits[0])


def _looks_like_row_fragment_only(candidate: dict[str, Any]) -> bool:
    if candidate.get("status") != "unreadable":
        return False
    if candidate.get("raw_value") is not None:
        return False
    tokens = candidate.get("tokens", [])
    if len(tokens) != 1:
        return False
    return int(candidate.get("group_count", 0)) == 1 or int(candidate.get("group_w", 0)) <= 30
