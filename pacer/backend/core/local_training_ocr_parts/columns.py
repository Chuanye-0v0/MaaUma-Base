"""Read template candidates and assemble per-column OCR evidence."""
from __future__ import annotations

from typing import Any

import numpy as np


def _recognize_template_production(
    hooks,
    strip: np.ndarray,
    groups: list[dict],
    strip_w: int,
    components: list[dict],
    *,
    image_size: list[int] | None = None,
    normalized_from: list[int] | None = None,
) -> dict[str, Any]:
    """按列裁剪模板匹配：每列独立识别，避免跨列干扰。"""
    from core.gain_template_matcher import GainTemplateMatcher

    matcher = GainTemplateMatcher()
    debug_columns: list[dict[str, Any]] = []
    image_size = image_size or [hooks._REFERENCE_WIDTH, hooks._REFERENCE_HEIGHT]
    if not matcher.available:
        hooks.logger.warning("模板不可用，无法进行模板识别")
        debug = hooks._build_stats_gain_ocr_debug(
            debug_columns,
            image_size=image_size,
            normalized_from=normalized_from,
            status="template_unavailable",
        )
        return {
            "gains": [], "partials": [], "template_matches": [],
            "confidence": 0.0, "position_confidence": 0.0,
            "value_confidence": 0.0, "method": "template_unavailable",
            "value_unreliable": True, "source": "local_template",
            "template_available": False, "stats_gain_ocr": debug,
        }

    gains = []
    partials = []
    template_matches = []
    all_reliable = True
    pad = 3
    strip_h = strip.shape[0]

    for col_key, (x0, x1) in hooks.COLUMN_REGIONS.items():
        column_debug = hooks._new_column_debug(col_key, x0, x1, image_size)
        # 裁剪该列
        col_strip = strip[0:strip_h, x0:x1]
        col_w = x1 - x0

        col_components = _column_components(hooks, col_key, col_strip)

        if not col_components:
            entry = {
                "column": col_key, "groups": [], "value": None,
                "reliable": False, "reason": "no_components",
                "candidates": [],
                "status": "empty",
            }
            template_matches.append(entry)
            column_debug.update({"status": "empty", "reason": "no_components"})
            debug_columns.append(column_debug)
            all_reliable = False
            continue

        # 在列内分组
        col_components.sort(key=lambda c: (int(c["y"] / 20), c["cx"]))
        col_groups = hooks._group_components(col_components)

        candidates = _match_column_groups(
            hooks, col_groups, matcher, col_strip, col_key, col_w, strip_h, pad, x0, image_size,
        )
        row_debug, row_totals = hooks._summarize_column_rows(col_key, candidates)
        row_buckets = hooks._row_buckets(row_debug)
        raw_sum = sum(
            int(candidate["raw_value"])
            for candidate in candidates
            if isinstance(candidate.get("raw_value"), int)
        )
        total_value = sum(
            int(candidate["value"])
            for candidate in candidates
            if hooks._candidate_contributes_to_column_value(col_key, candidate)
        )
        accepted_value = sum(
            int(candidate["value"])
            for candidate in candidates
            if candidate.get("status") == "accepted" and isinstance(candidate.get("value"), int)
        )
        col_reliable = (
            bool(accepted_value)
            and hooks._has_strong_accepted_candidate(candidates)
            and all(
                not hooks._candidate_blocks_column_acceptance(col_key, candidate)
                for candidate in candidates
            )
        )

        for candidate in candidates:
            if hooks._candidate_blocks_overall_reliability(col_key, candidate):
                all_reliable = False

        canonical_value = hooks._canonical_column_value(col_key, row_debug)

        canonical_decision_safe = hooks._is_decision_safe_total_gain_value(
            col_key, canonical_value
        )
        if total_value > 0 or canonical_value is not None:
            column_status = "accepted" if col_reliable and canonical_decision_safe else "partial"
            column_reason = "" if column_status == "accepted" else "low_confidence_or_rejected"
            canonical_status = "accepted" if column_status == "accepted" else "rejected"
            canonical_reason = "" if canonical_status == "accepted" else "canonical_filtered"
            entry = {
                "column": col_key,
                "value": canonical_value,
                "reliable": col_reliable,
                "n_groups": len(col_groups),
                "candidates": candidates,
                "rows": row_debug,
                "raw_rows": row_buckets["raw_rows"],
                "accepted_rows": row_buckets["accepted_rows"],
                "unreliable_rows": row_buckets["unreliable_rows"],
                "status": column_status,
                "reason": column_reason,
                "accepted_value": canonical_value,
                "canonical_value": canonical_value,
                "canonical_status": canonical_status,
                "canonical_reason": canonical_reason,
                "sum": total_value if total_value else None,
                "raw_sum": raw_sum if raw_sum else None,
                "base_value": row_totals["base"] or None,
                "bonus_value": row_totals["bonus"] or None,
            }
            template_matches.append(entry)
            candidate = {
                "value": canonical_value,
                "sum": total_value if total_value else None,
                "raw_sum": raw_sum if raw_sum else None,
                "accepted_value": canonical_value,
                "canonical_value": canonical_value,
                "canonical_status": canonical_status,
                "canonical_reason": canonical_reason,
                "status": column_status,
                "reason": column_reason,
                "candidates": candidates,
                "rows": row_debug,
                "raw_rows": row_buckets["raw_rows"],
                "accepted_rows": row_buckets["accepted_rows"],
                "unreliable_rows": row_buckets["unreliable_rows"],
                "score": hooks._column_score(candidates),
                "base_value": row_totals["base"] or None,
                "bonus_value": row_totals["bonus"] or None,
            }
            column_debug.update(candidate)
            debug_columns.append(column_debug)

            if col_reliable and canonical_decision_safe:
                gains.append({"x": round((x0 + x1) / 2 / 1440, 3), "n": canonical_value, "col": col_key, "confidence": 0.9})
            else:
                partial_value = canonical_value if isinstance(canonical_value, int) else total_value
                if partial_value > 0:
                    partials.append({"x": round((x0 + x1) / 2 / 1440, 3), "n": partial_value, "col": col_key, "reason": "low_confidence"})
        else:
            entry = {
                "column": col_key, "groups": [], "value": None,
                "reliable": False, "reason": "no_value",
                "candidates": candidates,
                "rows": row_debug,
                "raw_rows": row_buckets["raw_rows"],
                "accepted_rows": row_buckets["accepted_rows"],
                "unreliable_rows": row_buckets["unreliable_rows"],
                "status": "candidate" if candidates else "empty",
                "raw_sum": raw_sum if raw_sum else None,
                "base_value": row_totals["base"] or None,
                "bonus_value": row_totals["bonus"] or None,
            }
            template_matches.append(entry)
            column_debug.update(
                {
                    "status": "candidate" if candidates else "empty",
                    "reason": "no_value",
                    "candidates": candidates,
                    "rows": row_debug,
                    "raw_rows": row_buckets["raw_rows"],
                    "accepted_rows": row_buckets["accepted_rows"],
                    "unreliable_rows": row_buckets["unreliable_rows"],
                    "score": hooks._column_score(candidates),
                    "raw_sum": raw_sum if raw_sum else None,
                    "base_value": row_totals["base"] or None,
                    "bonus_value": row_totals["bonus"] or None,
                }
            )
            debug_columns.append(column_debug)
            all_reliable = False

    return _gain_result(
        hooks, gains, partials, template_matches, debug_columns,
        image_size, normalized_from, all_reliable,
    )


def _gain_result(
    hooks, gains, partials, template_matches, debug_columns, image_size, normalized_from, all_reliable,
):
    n_reliable = sum(1 for m in template_matches if m.get("reliable"))
    n_total = sum(1 for m in template_matches if m.get("sum") is not None or m.get("value") is not None)
    debug = hooks._build_stats_gain_ocr_debug(
        debug_columns,
        image_size=image_size,
        normalized_from=normalized_from,
        status="ok",
    )
    base_gain = {
        column["attribute_id"]: int(column.get("base_value"))
        for column in debug_columns
        if isinstance(column.get("base_value"), int) and int(column.get("base_value")) > 0
    }
    bonus_gain = {
        column["attribute_id"]: int(column.get("bonus_value"))
        for column in debug_columns
        if isinstance(column.get("bonus_value"), int) and int(column.get("bonus_value")) > 0
    }
    stats_gain_total = {
        column["attribute_id"]: (
            int(column.get("base_value") or 0)
            + int(column.get("bonus_value") or 0)
        )
        for column in debug_columns
        if (
            int(column.get("base_value") or 0)
            + int(column.get("bonus_value") or 0)
        )
        > 0
    }
    decision_safe = hooks._decision_safe_gain_mappings(debug_columns)
    return {
        "gains": gains,
        "partials": partials,
        "template_matches": template_matches,
        "confidence": round(n_reliable / max(len(hooks.COLUMN_REGIONS), 1), 3),
        "position_confidence": 1.0,
        "value_confidence": 1.0 if all_reliable and n_reliable >= 3 else 0.5,
        "method": "local_template",
        "value_unreliable": not (n_reliable >= 3 and all_reliable),
        "source": "local_template",
        "template_available": True,
        "n_reliable": n_reliable,
        "n_total": n_total,
        "stats_gain_ocr": debug,
        "base_gain": base_gain,
        "bonus_gain": bonus_gain,
        "stats_gain_total": stats_gain_total,
        "decision_safe_base_gain": decision_safe["base_gain"],
        "decision_safe_bonus_gain": decision_safe["bonus_gain"],
        "decision_safe_stats_gain_total": decision_safe["stats_gain_total"],
        "decision_safe_gain_reasons": decision_safe["reasons"],
    }


def _column_components(hooks, col_key, col_strip):
    # 在列内找 glyph 组件
    hsv = hooks.cv2.cvtColor(col_strip, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(col_strip, hooks.cv2.COLOR_BGR2GRAY)

    orange_mask = (
        (hsv[:, :, 0] >= hooks._ORANGE_H_LOW) & (hsv[:, :, 0] <= hooks._ORANGE_H_HIGH)
        & (hsv[:, :, 1] > hooks._ORANGE_S_MIN) & (hsv[:, :, 2] > hooks._ORANGE_V_MIN)
    )
    orange_u8 = (orange_mask * 255).astype(hooks.np.uint8)
    kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (3, 3))
    cleaned = hooks.cv2.morphologyEx(orange_u8, hooks.cv2.MORPH_CLOSE, kernel)

    n_labels, _, stats, centroids = hooks.cv2.connectedComponentsWithStats(cleaned, 8)

    # 收集 glyph 组件
    col_components = []
    for i in range(1, n_labels):
        area = int(stats[i, hooks.cv2.CC_STAT_AREA])
        bw = int(stats[i, hooks.cv2.CC_STAT_WIDTH])
        bh = int(stats[i, hooks.cv2.CC_STAT_HEIGHT])
        if area < hooks._MIN_COMPONENT_AREA or area > hooks._MAX_COMPONENT_AREA:
            continue
        comp = {
            "x": int(stats[i, hooks.cv2.CC_STAT_LEFT]),
            "y": int(stats[i, hooks.cv2.CC_STAT_TOP]),
            "w": bw, "h": bh,
            "cx": float(centroids[i][0]),
            "cy": float(centroids[i][1]),
            "area": area,
        }
        if hooks.is_glyph_like(comp):
            comp["fill"] = round(area / max(bw * bh, 1), 4)
            col_components.append(comp)

    col_components = [comp for comp in col_components if hooks._keep_column_component(col_key, comp)]
    return col_components


def _match_column_groups(hooks, col_groups, matcher, col_strip, col_key, col_w, strip_h, pad, x0, image_size):
    # 对每个 group 匹配模板
    candidates = []

    for group in col_groups:
        refined_group, result = hooks._match_best_group_variant(
            matcher,
            col_strip,
            col_key,
            group,
            col_w=col_w,
            strip_h=strip_h,
            pad=pad,
        )
        if result is None:
            continue

        candidate = hooks._build_candidate(col_key, x0, refined_group, result, image_size)
        candidates.append(candidate)

    candidates = hooks._apply_column_acceptance_rules(col_key, candidates)
    if not any(
        candidate.get("status") == "accepted"
        and isinstance(candidate.get("value"), int)
        and int(candidate.get("group_y", 0)) < 95
        for candidate in candidates
    ):
        highlighted_top = hooks._detect_highlighted_top_single_digit(
            col_strip,
            col_key,
            x0,
            image_size,
        )
        if highlighted_top is not None:
            corroborated = [
                candidate
                for candidate in candidates
                if candidate.get("status") == "low_confidence"
                and candidate.get("value") == highlighted_top.get("value")
                and int(candidate.get("group_y", 0)) < 95
                and hooks._candidate_has_plus_digit_signature(candidate)
            ]
            if len(corroborated) == 1:
                corroborated[0]["status"] = "accepted"
                corroborated[0]["reason"] = (
                    "highlighted_top_red_topology_corroborated"
                )
                corroborated[0]["topology_evidence"] = dict(
                    highlighted_top["topology_evidence"]
                )
            else:
                candidates.append(highlighted_top)
    return candidates
