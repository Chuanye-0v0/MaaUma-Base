"""Recover noisy or ambiguous matches using rescue templates and topology."""
from __future__ import annotations

from typing import Any

import numpy as np


def _recover_ten_with_isolated_zero_templates(
    hooks,
    col_strip: np.ndarray,
    members: list[dict[str, Any]],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if len(members) < 3:
        return None
    matcher = hooks._get_zero_rescue_template_matcher()
    if matcher is None or not getattr(matcher, "available", False):
        return None
    for tail_index in range(2, len(members)):
        selected_members = [members[0], members[1], members[tail_index]]
        crops = hooks._crop_group_members(
            col_strip,
            selected_members,
            col_w=col_w,
            strip_h=strip_h,
            pad=pad,
        )
        if len(crops) != 3:
            continue
        result = matcher.match_components(crops)
        if (
            result.get("reliable")
            and result.get("value") == 10
            and [str(token) for token in result.get("tokens") or []]
            == ["+", "1", "0"]
        ):
            recovered = dict(result)
            recovered["reason"] = "isolated_zero_template_ten"
            return hooks._merge_group(selected_members), recovered
    return None


def _recover_noisy_top_row_fourteen(
    hooks,
    matcher: Any,
    rescue_matcher: Any,
    col_strip: np.ndarray,
    col_key: str,
    group: dict[str, Any],
    members: list[dict[str, Any]],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if col_key == "skill_pt":
        return None
    if int(group.get("y", 0)) > 75:
        return None
    if int(group.get("count", 0)) < 5 or int(group.get("w", 0)) < 150:
        return None

    for prefix_index in range(0, len(members) - 2):
        prefix_members = members[prefix_index : prefix_index + 2]
        prefix_crops = hooks._crop_group_members(
            col_strip,
            prefix_members,
            col_w=col_w,
            strip_h=strip_h,
            pad=pad,
        )
        if len(prefix_crops) != 2:
            continue
        prefix_result = rescue_matcher.match_components(prefix_crops)
        if prefix_result.get("tokens") != ["+", "1"] or not prefix_result.get("reliable"):
            continue

        one_x = int(prefix_members[1].get("x", 0))
        for digit_member in members[prefix_index + 2 :]:
            if int(digit_member.get("x", 0)) - one_x > 95:
                break
            digit_crops = hooks._crop_group_members(
                col_strip,
                [digit_member],
                col_w=col_w,
                strip_h=strip_h,
                pad=pad,
            )
            if len(digit_crops) != 1:
                continue
            digit_match = matcher.match_digit(digit_crops[0])
            if digit_match.get("best_digit") != "4":
                continue
            if float(digit_match.get("score", 0.0)) < 0.33:
                continue

            selected_members = [prefix_members[0], prefix_members[1], digit_member]
            selected_group = hooks._merge_group(selected_members)
            prefix_scores = list(prefix_result.get("scores", []))
            component_matches = list(prefix_result.get("component_matches", [])) + [digit_match]
            plus_score = float(prefix_result.get("plus_score", 0.0))
            return selected_group, {
                "value": 14,
                "tokens": ["+", "1", "4"],
                "scores": prefix_scores + [float(digit_match.get("score", 0.0))],
                "digit_scores": [
                    *[
                        float(score)
                        for score in prefix_result.get("digit_scores", [])
                        if isinstance(score, (int, float))
                    ],
                    float(digit_match.get("score", 0.0)),
                ],
                "plus_score": plus_score,
                "component_matches": component_matches,
                "reliable": False,
                "reason": "noisy_top_row_fourteen_recovered",
            }
    return None


def _should_prefer_rescue_full_result(
    hooks,
    col_key: str,
    group: dict[str, Any],
    primary_result: dict[str, Any],
    rescue_result: dict[str, Any],
) -> bool:
    if int(group.get("y", 0)) < 90:
        return False
    primary_value = primary_result.get("value")
    rescue_value = rescue_result.get("value")
    if not isinstance(primary_value, int) or not isinstance(rescue_value, int):
        return False
    if (
        col_key == "skill_pt"
        and int(group.get("y", 0)) >= 90
        and rescue_value == 9
        and bool(rescue_result.get("reliable"))
        and not bool(primary_result.get("reliable"))
    ):
        return True
    if primary_value == rescue_value:
        return False
    if not (10 <= rescue_value <= 40):
        return False

    rescue_tokens = [str(token) for token in rescue_result.get("tokens", [])]
    if not rescue_tokens or rescue_tokens[0] != "+":
        return False
    if not all(token.isdigit() for token in rescue_tokens[1:]):
        return False

    primary_margins = hooks._digit_margins(primary_result)
    rescue_margins = hooks._digit_margins(rescue_result)
    rescue_digit_scores = [
        float(score)
        for score in rescue_result.get("digit_scores", [])
        if isinstance(score, (int, float))
    ]
    if not primary_margins or not rescue_margins or not rescue_digit_scores:
        return False
    if min(primary_margins) > 0.02:
        return False
    if min(rescue_margins) < 0.15:
        return False
    if min(rescue_digit_scores) < 0.65:
        return False
    if float(rescue_result.get("plus_score", 0.0)) >= 0.80:
        return True
    return hooks._is_recoverable_primary_sixty_with_rescue_one_x(
        primary_result,
        rescue_result,
    )


def _digit_margins(match_result: dict[str, Any]) -> list[float]:
    tokens = [str(token) for token in match_result.get("tokens", [])]
    component_matches = match_result.get("component_matches")
    if not isinstance(component_matches, list):
        return []
    margins: list[float] = []
    for token, component in zip(tokens[1:], component_matches[1:]):
        if not token.isdigit() or not isinstance(component, dict):
            continue
        margin = component.get("margin")
        if isinstance(margin, (int, float)):
            margins.append(float(margin))
            continue
        score = component.get("score")
        second_score = component.get("second_score")
        if isinstance(score, (int, float)) and isinstance(second_score, (int, float)):
            margins.append(float(score) - float(second_score))
    return margins


def _is_recoverable_primary_sixty_with_rescue_one_x(
    primary_result: dict[str, Any],
    rescue_result: dict[str, Any],
) -> bool:
    """Allow the proven narrow-leading-one rescue, but not nearby noisy values."""
    if primary_result.get("value") != 60:
        return False
    if [str(token) for token in primary_result.get("tokens", [])] != ["+", "6", "0"]:
        return False
    rescue_tokens = [str(token) for token in rescue_result.get("tokens", [])]
    if len(rescue_tokens) != 3 or rescue_tokens[:2] != ["+", "1"]:
        return False
    rescue_scores = [
        float(score)
        for score in rescue_result.get("digit_scores", [])
        if isinstance(score, (int, float))
    ]
    return (
        len(rescue_scores) == 2
        and min(rescue_scores) >= 0.75
        and float(rescue_result.get("plus_score", 0.0)) >= 0.75
    )


def _compose_rescue_prefix_with_primary_suffix(
    hooks,
    col_key: str,
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    member_count: int,
) -> dict[str, Any] | None:
    if member_count != 3 or not isinstance(rescue_prefix_result, dict):
        return None
    if not rescue_prefix_result.get("reliable"):
        return None
    prefix_tokens = [str(token) for token in rescue_prefix_result.get("tokens", [])]
    if len(prefix_tokens) != 2 or prefix_tokens[0] != "+" or not prefix_tokens[1].isdigit():
        return None
    if prefix_tokens[1] != "1":
        return None

    primary_tokens = [str(token) for token in primary_result.get("tokens", [])]
    if len(primary_tokens) != 3 or primary_tokens[0] != "+" or not primary_tokens[2].isdigit():
        return None
    if primary_tokens[2] != "4":
        return None

    primary_matches = primary_result.get("component_matches")
    if not isinstance(primary_matches, list) or len(primary_matches) < 3:
        return None
    suffix_match = primary_matches[2]
    if not isinstance(suffix_match, dict):
        return None
    suffix_score = float(suffix_match.get("score", 0.0))
    if suffix_score < 0.60:
        return None

    tokens = ["+", prefix_tokens[1], primary_tokens[2]]
    try:
        value = int("".join(tokens[1:]))
    except ValueError:
        return None
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return None
    scores = list(rescue_prefix_result.get("scores", [])) + [suffix_score]
    component_matches = list(rescue_prefix_result.get("component_matches", [])) + [suffix_match]
    reason = primary_result.get("reason") or "rescue_prefix_primary_suffix"
    return {
        "value": value,
        "tokens": tokens,
        "scores": scores,
        "digit_scores": [
            float(score)
            for score in [*rescue_prefix_result.get("digit_scores", []), suffix_score]
            if isinstance(score, (int, float))
        ],
        "plus_score": float(rescue_prefix_result.get("plus_score", 0.0)),
        "component_matches": component_matches,
        "reliable": False,
        "reason": reason,
    }


def _compose_rescue_prefix_with_two_hole_eight(
    hooks,
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    component_crops: list[np.ndarray],
) -> dict[str, Any] | None:
    if len(component_crops) != 3 or not isinstance(rescue_prefix_result, dict):
        return None
    if not rescue_prefix_result.get("reliable"):
        return None
    if [str(token) for token in rescue_prefix_result.get("tokens", [])] != ["+", "2"]:
        return None
    if [str(token) for token in primary_result.get("tokens", [])] != ["+", "2", "8"]:
        return None
    matches = primary_result.get("component_matches")
    if not isinstance(matches, list) or len(matches) != 3:
        return None
    tail = matches[2] if isinstance(matches[2], dict) else {}
    if float(tail.get("score", 0.0)) < 0.8:
        return None
    if hooks._orange_glyph_large_hole_count(component_crops[2]) != 2:
        return None
    result = dict(primary_result)
    result.update(
        {
            "value": 28,
            "tokens": ["+", "2", "8"],
            "reliable": True,
            "reason": "rescue_prefix_two_hole_eight",
        }
    )
    return result


def _tail_is_unambiguous_three_not_zero(hooks, crop: np.ndarray) -> bool:
    """Accept a three tail only when its orange topology excludes zero."""

    if crop.size == 0 or len(crop.shape) != 3:
        return False
    height, width = crop.shape[:2]
    if not (30 <= height <= 60 and 20 <= width <= 50):
        return False
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] >= hooks._ORANGE_H_LOW)
        & (hsv[:, :, 0] <= hooks._ORANGE_H_HIGH)
        & (hsv[:, :, 1] > hooks._ORANGE_S_MIN)
        & (hsv[:, :, 2] > hooks._ORANGE_V_MIN)
    ).astype(hooks.np.uint8) * 255
    mask = hooks.cv2.morphologyEx(
        mask,
        hooks.cv2.MORPH_CLOSE,
        hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (3, 3)),
    )
    contours, hierarchy = hooks.cv2.findContours(
        mask,
        hooks.cv2.RETR_CCOMP,
        hooks.cv2.CHAIN_APPROX_SIMPLE,
    )
    if hierarchy is not None and any(
        hierarchy[0][index][3] >= 0 and hooks.cv2.contourArea(contour) >= 25.0
        for index, contour in enumerate(contours)
    ):
        return False
    middle = mask[height // 4 : (height * 3) // 4] > 0
    if middle.size == 0:
        return False
    third = max(1, width // 3)
    left_fill = float(middle[:, :third].mean())
    right_fill = float(middle[:, width - third :].mean())
    return left_fill <= 0.40 and right_fill >= 0.50


def _compose_rescue_prefix_with_tail_three_topology(
    hooks,
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    component_crops: list[np.ndarray],
) -> dict[str, Any] | None:
    """Use independent prefix and topology evidence for a 3/0 tail tie."""

    if len(component_crops) != 3 or not isinstance(rescue_prefix_result, dict):
        return None
    if not rescue_prefix_result.get("reliable"):
        return None
    if [str(token) for token in rescue_prefix_result.get("tokens", [])] != ["+", "1"]:
        return None
    if [str(token) for token in primary_result.get("tokens", [])] != ["+", "6", "0"]:
        return None
    matches = primary_result.get("component_matches")
    if not isinstance(matches, list) or len(matches) != 3:
        return None
    tail = matches[2] if isinstance(matches[2], dict) else None
    if not isinstance(tail, dict):
        return None
    scores = tail.get("all_scores")
    if not isinstance(scores, dict):
        return None
    zero_score = float(scores.get("0", 0.0))
    three_score = float(scores.get("3", 0.0))
    if zero_score < 0.85 or three_score < 0.85:
        return None
    if zero_score - three_score < 0.0 or zero_score - three_score > 0.04:
        return None
    if not hooks._tail_is_unambiguous_three_not_zero(component_crops[2]):
        return None
    return {
        "value": 13,
        "tokens": ["+", "1", "3"],
        "scores": list(rescue_prefix_result.get("scores", [])) + [three_score],
        "digit_scores": list(rescue_prefix_result.get("digit_scores", [])) + [three_score],
        "plus_score": float(rescue_prefix_result.get("plus_score", 0.0)),
        "component_matches": list(rescue_prefix_result.get("component_matches", [])) + [tail],
        "reliable": True,
        "reason": "tail_three_topology_corroborated",
    }


def _orange_glyph_large_hole_count(hooks, crop: np.ndarray) -> int:
    if crop.size == 0 or len(crop.shape) != 3:
        return 0
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] >= 8)
        & (hsv[:, :, 0] <= 38)
        & (hsv[:, :, 1] > 80)
        & (hsv[:, :, 2] > 120)
    ).astype(hooks.np.uint8) * 255
    contours, hierarchy = hooks.cv2.findContours(
        mask,
        hooks.cv2.RETR_CCOMP,
        hooks.cv2.CHAIN_APPROX_SIMPLE,
    )
    if hierarchy is None:
        return 0
    return sum(
        1
        for index, contour in enumerate(contours)
        if hierarchy[0][index][3] >= 0 and hooks.cv2.contourArea(contour) >= 25.0
    )
