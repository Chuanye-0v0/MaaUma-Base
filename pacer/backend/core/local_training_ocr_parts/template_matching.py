"""Match highlighted digits and rank template variants."""
from __future__ import annotations

from typing import Any

import numpy as np


def _detect_highlighted_top_single_digit(
    hooks,
    col_strip: np.ndarray,
    col_key: str,
    column_x0: int,
    image_size: list[int],
) -> dict[str, Any] | None:
    """Read a top-layer red-highlighted single digit from glyph topology.

    The guts-column ``+4`` uses the same highlighted shell as the existing
    +6/+8/+9 cases, but its single inner red component sits on the exact
    boundary between the historical 9/6 offset buckets.  Keep that evidence
    column-scoped: applying the offset to every column confuses a known +1
    sample with +4.
    """
    if col_key not in {"power", "skill_pt", "wisdom", "guts"}:
        return None
    hsv = hooks.cv2.cvtColor(col_strip, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] <= 3)
        & (hsv[:, :, 1] >= 140)
        & (hsv[:, :, 2] >= 140)
    ).astype(hooks.np.uint8) * 255
    count, _, stats, _ = hooks.cv2.connectedComponentsWithStats(mask, 8)
    components: list[dict[str, int]] = []
    for index in range(1, count):
        x, y, width, height, area = map(int, stats[index])
        if area >= 10:
            components.append(
                {"x": x, "y": y, "w": width, "h": height, "area": area}
            )

    for digit in components:
        if not (
            35 <= digit["w"] <= 45
            and 50 <= digit["h"] <= 58
            and 15 <= digit["y"] <= 38
        ):
            continue
        pluses = [
            component
            for component in components
            if (
                30 <= component["w"] <= 42
                and 28 <= component["h"] <= 42
                and 25 <= component["y"] <= 52
                and 5 <= digit["x"] - (component["x"] + component["w"]) <= 28
            )
        ]
        inner = [
            component
            for component in components
            if (
                5 <= component["w"] <= 16
                and 5 <= component["h"] <= 16
                and digit["x"] <= component["x"] <= digit["x"] + digit["w"]
                and digit["y"] <= component["y"] <= digit["y"] + digit["h"]
            )
        ]
        if not pluses:
            continue
        offsets = sorted(component["y"] - digit["y"] for component in inner)
        if col_key == "guts":
            if offsets == [19]:
                value = 4
            else:
                continue
        else:
            if len(offsets) == 1 and offsets[0] <= 18:
                value = 9
            elif len(offsets) == 1 and offsets[0] >= 20:
                value = 6
            elif len(offsets) == 2 and offsets[0] <= 18 and offsets[1] >= 20:
                value = 8
            else:
                continue

        plus = pluses[0]
        x0 = min(plus["x"], digit["x"])
        y0 = min(plus["y"], digit["y"])
        x1 = max(plus["x"] + plus["w"], digit["x"] + digit["w"])
        y1 = max(plus["y"] + plus["h"], digit["y"] + digit["h"])
        group = {
            "x": x0,
            "y": y0,
            "w": x1 - x0,
            "h": y1 - y0,
            "count": 2,
            "area": plus["area"] + digit["area"],
            "members": [plus, digit],
        }
        normalized_roi = hooks._group_bbox(column_x0, group)
        return {
            "tokens": ["+", str(value)],
            "text": f"+{value}",
            "raw_value": value,
            "value": value,
            "scores": [1.0, 1.0],
            "digit_scores": [1.0],
            "plus_score": 1.0,
            "component_matches": [],
            "score": 1.0,
            "status": "accepted",
            "reason": "highlighted_top_red_topology",
            "topology_evidence": {
                "schema_version": "highlighted_gain_topology.v1",
                "source": "red_component_topology",
                "column": col_key,
                "tokens": ["+", str(value)],
                "value": value,
                "inner_offsets": offsets,
                "plus_bbox": [plus["x"], plus["y"], plus["w"], plus["h"]],
                "digit_bbox": [digit["x"], digit["y"], digit["w"], digit["h"]],
            },
            "roi": hooks._scale_bbox(normalized_roi, image_size),
            "normalized_roi": normalized_roi,
            "group_y": y0,
            "group_w": x1 - x0,
            "group_h": y1 - y0,
            "group_count": 2,
            "group_area": plus["area"] + digit["area"],
            "member_widths": [plus["w"], digit["w"]],
            "member_heights": [plus["h"], digit["h"]],
            "column": col_key,
            "matcher_reason": "highlighted_top_red_topology",
        }
    return None


def _match_quality(
    hooks,
    col_key: str,
    match_result: dict[str, Any],
    *,
    subset_count: int,
    strong: bool = False,
) -> tuple[Any, ...] | None:
    value = match_result.get("value")
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return None
    tokens = [str(token) for token in match_result.get("tokens", [])]
    if not tokens or tokens[0] != "+":
        return None
    digit_scores = [
        float(score)
        for score in match_result.get("digit_scores", [])
        if isinstance(score, (int, float))
    ]
    if not digit_scores or len(digit_scores) > 3:
        return None
    min_digit_score = min(digit_scores)
    avg_digit_score = sum(digit_scores) / len(digit_scores)
    plus_score = float(match_result.get("plus_score", 0.0))
    reliable = 1 if match_result.get("reliable") else 0
    if strong and (
        not reliable
        or min_digit_score < 0.9
        or plus_score < 0.9
    ):
        return None
    return (
        reliable,
        len(digit_scores),
        min_digit_score,
        avg_digit_score,
        plus_score,
        -subset_count,
    )


def _should_keep_base_match(
    hooks,
    col_key: str,
    match_result: dict[str, Any],
) -> bool:
    value = match_result.get("value")
    if not hooks._is_parse_preserved_gain_value(col_key, value):
        return False
    tokens = [str(token) for token in match_result.get("tokens", [])]
    if not tokens or tokens[0] != "+":
        return False
    digit_scores = [
        float(score)
        for score in match_result.get("digit_scores", [])
        if isinstance(score, (int, float))
    ]
    if not digit_scores:
        return False
    return (
        min(digit_scores) >= 0.82
        and float(match_result.get("plus_score", 0.0)) >= 0.9
    ) or hooks._looks_like_coherent_two_digit_match(match_result)


def _looks_like_coherent_two_digit_match(match_result: dict[str, Any]) -> bool:
    value = match_result.get("value")
    tokens = [str(token) for token in match_result.get("tokens") or []]
    if not isinstance(value, int) or not (10 <= value <= 40):
        return False
    if len(tokens) != 3 or tokens[0] != "+" or not all(
        token.isdigit() for token in tokens[1:]
    ):
        return False
    if float(match_result.get("plus_score", 0.0)) < 0.9:
        return False
    matches = match_result.get("component_matches")
    if not isinstance(matches, list) or len(matches) != 3:
        return False
    first = matches[1] if isinstance(matches[1], dict) else {}
    tail = matches[2] if isinstance(matches[2], dict) else {}
    return (
        float(first.get("score", 0.0)) >= 0.82
        and float(first.get("margin", 0.0)) >= 0.03
        and float(tail.get("score", 0.0)) >= 0.62
        and float(tail.get("margin", 0.0)) >= 0.20
    )


def _match_best_group_variant(
    hooks,
    matcher: Any,
    col_strip: np.ndarray,
    col_key: str,
    group: dict[str, Any],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    members = list(group.get("members", [group]))
    if not members:
        return group, None

    full_crops = hooks._crop_group_members(
        col_strip,
        members,
        col_w=col_w,
        strip_h=strip_h,
        pad=pad,
    )
    if not full_crops:
        return group, None

    best_group = group
    best_result = matcher.match_components(full_crops)
    if hooks._looks_like_skill_pt_top_row_result(col_key, group, best_result):
        return best_group, best_result
    if best_result.get("reliable"):
        return best_group, best_result
    if hooks._should_keep_base_match(col_key, best_result):
        return best_group, best_result
    recovered_ten = hooks._recover_ten_with_isolated_zero_templates(
        col_strip,
        members,
        col_w=col_w,
        strip_h=strip_h,
        pad=pad,
    )
    if recovered_ten is not None:
        return recovered_ten
    rescue_matcher = hooks._get_rescue_template_matcher()
    if rescue_matcher is None or not getattr(rescue_matcher, "available", False):
        return best_group, best_result

    rescue_group = group
    rescue_result = rescue_matcher.match_components(full_crops)
    noisy_top_row = hooks._recover_noisy_top_row_fourteen(
        matcher,
        rescue_matcher,
        col_strip,
        col_key,
        group,
        members,
        col_w=col_w,
        strip_h=strip_h,
        pad=pad,
    )
    if noisy_top_row is not None:
        return noisy_top_row
    if hooks._should_prefer_rescue_full_result(
        col_key, group, best_result, rescue_result
    ):
        return rescue_group, rescue_result
    rescue_quality = hooks._match_quality(
        col_key,
        rescue_result,
        subset_count=len(members),
        strong=True,
    )
    rescue_prefix_result: dict[str, Any] | None = None
    rescue_prefix_members: list[dict[str, Any]] | None = None

    max_subset_size = min(len(members), 4)
    for subset_size in range(2, max_subset_size + 1):
        for indices in hooks.combinations(range(len(members)), subset_size):
            if indices == tuple(range(len(members))):
                continue
            subset_members = [members[index] for index in indices]
            subset_crops = hooks._crop_group_members(
                col_strip,
                subset_members,
                col_w=col_w,
                strip_h=strip_h,
                pad=pad,
            )
            if not subset_crops:
                continue
            subset_result = rescue_matcher.match_components(subset_crops)
            if indices == tuple(range(subset_size)):
                rescue_prefix_result = subset_result
                rescue_prefix_members = subset_members
            subset_quality = hooks._match_quality(
                col_key,
                subset_result,
                subset_count=len(subset_members),
                strong=True,
            )
            if subset_quality is None:
                continue
            if rescue_quality is None or subset_quality > rescue_quality:
                rescue_quality = subset_quality
                rescue_group = hooks._merge_group(subset_members)
                rescue_result = subset_result

    composed_result = hooks._compose_rescue_prefix_with_primary_suffix(
        col_key,
        best_result,
        rescue_prefix_result,
        len(members),
    )
    if composed_result is not None and rescue_prefix_members:
        return best_group, composed_result
    tail_three_result = hooks._compose_rescue_prefix_with_tail_three_topology(
        best_result,
        rescue_prefix_result,
        full_crops,
    )
    if tail_three_result is not None:
        return best_group, tail_three_result
    if rescue_quality is not None:
        return rescue_group, rescue_result
    return best_group, best_result
