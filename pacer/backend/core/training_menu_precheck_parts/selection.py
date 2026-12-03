"""Resolve selected-tab evidence and expected-tab overrides."""
from __future__ import annotations

from typing import Any


def apply_ribbon_consensus(selected_detection, option_evidence):
    """Resolve the selected tab and adjust its shifted ROI when the evidence agrees."""
    selected = selected_detection["selected_tab"]
    ribbon_best_tab = selected_detection.get("decision_ribbon_best_tab")
    ribbon_best_score = float(
        selected_detection.get("decision_ribbon_best_score", 0.0)
    )
    ribbon_margin = float(selected_detection.get("decision_ribbon_margin", 0.0))
    color_best_tab = selected_detection.get("best_tab")
    title_best_tab = selected_detection.get("title_icon_best_tab")
    title_best_score = float(selected_detection.get("title_icon_best_score", 0.0))
    title_margin = float(selected_detection.get("title_icon_margin", 0.0))
    marker_scores = selected_detection.get("marker_scores", {})
    marker_best_score = float(selected_detection.get("marker_best_score", 0.0))
    ribbon_marker_score = float(marker_scores.get(ribbon_best_tab, 0.0))
    ribbon_title_marker_tie_consensus = (
        ribbon_best_tab in {"speed", "stamina", "power", "guts", "wisdom"}
        and ribbon_best_tab == title_best_tab
        and ribbon_best_score >= 0.15
        and ribbon_margin >= 0.035
        and title_best_score >= 0.65
        and title_margin >= 0.25
        and (marker_best_score - ribbon_marker_score) <= 0.01
    )
    decisive_ribbon = (
        (
            ribbon_best_tab in {"speed", "stamina", "power", "guts", "wisdom"}
            and ribbon_best_score >= 0.15
            and ribbon_margin >= 0.045
        )
        or ribbon_title_marker_tie_consensus
    )
    decisive_ribbon_agrees_with_color = decisive_ribbon and ribbon_best_tab == color_best_tab
    if decisive_ribbon:
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab_before_ribbon_consensus"] = selected
        selected_detection["selected_tab"] = ribbon_best_tab
        selected_detection["selected_tab_mode"] = (
            "decision_ribbon_title_consensus"
            if ribbon_title_marker_tie_consensus
            else (
                "decision_ribbon_color_consensus"
                if decisive_ribbon_agrees_with_color
                else "decision_ribbon_primary"
            )
        )
        selected = ribbon_best_tab
    absent_tabs = [
        tab
        for tab, check in option_evidence.get("checks", {}).items()
        if not bool(check.get("present"))
    ]
    selected_check = option_evidence.get("checks", {}).get(str(selected), {})
    selected_layout_override = bool(
        len(absent_tabs) == 1
        and absent_tabs[0] == selected
        and decisive_ribbon_agrees_with_color
        and selected_detection.get("title_icon_best_tab") == selected
        and float(selected_detection.get("title_icon_best_score", 0.0)) >= 0.75
        and float(selected_detection.get("best_score", 0.0)) >= 0.45
        and float(selected_check.get("white_ratio", 0.0)) >= 0.20
        and float(selected_check.get("saturated_bright_ratio", 0.0)) >= 0.40
    )
    if selected_layout_override:
        option_evidence["all_present"] = True
        option_evidence["selected_tab_layout_override"] = {
            "tab": selected,
            "mode": "selected_button_shifted_above_static_roi",
            "decision_ribbon_score": round(ribbon_best_score, 6),
            "decision_ribbon_margin": round(ribbon_margin, 6),
            "title_icon_score": round(
                float(selected_detection.get("title_icon_best_score", 0.0)),
                6,
            ),
        }
    return selected, selected_detection, decisive_ribbon


def apply_expected_tab_override(
    checker, selected_detection, option_evidence, selected, expected_tab, decisive_ribbon,
):
    """Resolve disagreement with the requested tab using the measured marker and ribbon."""
    expected_score = float(selected_detection["scores"].get(expected_tab, 0.0))
    expected_marker = float(selected_detection["marker_scores"].get(expected_tab, 0.0))
    best_tab = str(selected_detection.get("best_tab") or "")
    best_score = float(selected_detection.get("best_score", 0.0))
    selected_score = float(selected_detection["scores"].get(selected, 0.0)) if selected is not None else 0.0
    best_marker = float(selected_detection["marker_scores"].get(best_tab, 0.0))
    marker_advantage = expected_marker - best_marker
    score_gap = best_score - expected_score
    color_margin = float(selected_detection.get("margin", 0.0))
    marker_primary_gap = float(selected_detection.get("marker_primary_gap", 0.0))
    decision_ribbon_scores = selected_detection.get("decision_ribbon_scores", {})
    decision_ribbon_best_tab = selected_detection.get("decision_ribbon_best_tab")
    decision_ribbon_best_score = float(
        selected_detection.get("decision_ribbon_best_score", 0.0)
    )
    decision_ribbon_margin = float(
        selected_detection.get("decision_ribbon_margin", 0.0)
    )
    conflicting_tab = selected if selected is not None else best_tab
    competing_ribbon_score = float(
        decision_ribbon_scores.get(conflicting_tab, 0.0)
    )
    selected_before_override = selected
    override = checker._expected_tab_evidence_override(
        selected_detection,
        expected_tab=expected_tab,
        selected_before_override=selected_before_override,
        selected_score=selected_score,
        option_rois_all_present=bool(option_evidence["all_present"]),
    )
    if (
        decisive_ribbon
        and decision_ribbon_best_tab != expected_tab
    ):
        selected_detection = dict(selected_detection)
        selected_detection["expected_tab_override_rejected"] = {
            "expected_tab": expected_tab,
            "decision_ribbon_best_tab": decision_ribbon_best_tab,
            "decision_ribbon_best_score": round(decision_ribbon_best_score, 6),
            "decision_ribbon_margin": round(decision_ribbon_margin, 6),
            "mode": "decisive_ribbon_conflicts_with_expected",
        }
    elif (
        decision_ribbon_best_tab == expected_tab
        and decision_ribbon_best_score >= 0.15
        and decision_ribbon_margin >= 0.06
        and selected != expected_tab
        and (selected is None or conflicting_tab != expected_tab)
        and not (
            expected_tab == best_tab
            and selected_detection.get("marker_primary_mode") is not None
            and expected_score >= 1.0
            and (expected_score - selected_score) >= 0.12
            and score_gap <= 0.02
            and color_margin <= 0.03
            and marker_primary_gap <= 0.08
        )
    ):
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = {
            "expected_tab": expected_tab,
            "selected_tab_before_override": selected_before_override,
            "best_tab": best_tab,
            "conflicting_tab": conflicting_tab,
            "decision_ribbon_best_score": round(decision_ribbon_best_score, 6),
            "decision_ribbon_margin": round(decision_ribbon_margin, 6),
            "competing_ribbon_score": round(competing_ribbon_score, 6),
            "mode": "decision_ribbon_over_friendship_glow",
        }
    elif (
        expected_score >= 0.70
        and expected_marker >= 0.25
        and marker_advantage >= 0.30
        and score_gap <= 0.18
    ):
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = {
            "expected_tab": expected_tab,
            "expected_score": round(expected_score, 6),
            "expected_marker_score": round(expected_marker, 6),
            "best_tab": best_tab,
            "best_score": round(best_score, 6),
            "best_marker_score": round(best_marker, 6),
            "marker_advantage": round(marker_advantage, 6),
            "score_gap": round(score_gap, 6),
            "mode": "strong_marker_override",
        }
    elif (
        expected_score >= 0.68
        and expected_marker >= 0.50
        and marker_advantage >= 0.15
        and score_gap <= 0.18
    ):
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = {
            "expected_tab": expected_tab,
            "expected_score": round(expected_score, 6),
            "expected_marker_score": round(expected_marker, 6),
            "best_tab": best_tab,
            "best_score": round(best_score, 6),
            "best_marker_score": round(best_marker, 6),
            "marker_advantage": round(marker_advantage, 6),
            "score_gap": round(score_gap, 6),
            "mode": "near_match_marker_override",
        }
    elif (
        expected_score >= 0.72
        and expected_marker >= 0.49
        and -0.08 <= marker_advantage
        and score_gap <= 0.15
    ):
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = {
            "expected_tab": expected_tab,
            "expected_score": round(expected_score, 6),
            "expected_marker_score": round(expected_marker, 6),
            "best_tab": best_tab,
            "best_score": round(best_score, 6),
            "best_marker_score": round(best_marker, 6),
            "marker_advantage": round(marker_advantage, 6),
            "score_gap": round(score_gap, 6),
            "mode": "borderline_expected_marker_override",
        }
    elif (
        expected_tab == best_tab
        and selected_detection.get("marker_primary_mode") is not None
        and expected_score >= 1.0
        and (expected_score - selected_score) >= 0.12
        and score_gap <= 0.02
        and color_margin <= 0.03
        and marker_primary_gap <= 0.08
    ):
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = {
            "expected_tab": expected_tab,
            "expected_score": round(expected_score, 6),
            "expected_marker_score": round(expected_marker, 6),
            "selected_tab_before_override": selected_before_override,
            "selected_score": round(selected_score, 6),
            "best_tab": best_tab,
            "best_score": round(best_score, 6),
            "best_marker_score": round(best_marker, 6),
            "marker_advantage": round(marker_advantage, 6),
            "score_gap": round(score_gap, 6),
            "mode": "expected_color_winner_over_marker_drift",
        }
    elif override is not None:
        selected = expected_tab
        selected_detection = dict(selected_detection)
        selected_detection["selected_tab"] = expected_tab
        selected_detection["expected_tab_override"] = override
    return selected, selected_detection


def _expected_tab_evidence_override(
    facade,
    detection: dict[str, Any],
    *,
    expected_tab: str,
    selected_before_override: str | None,
    selected_score: float,
    option_rois_all_present: bool,
) -> dict[str, Any] | None:
    if expected_tab not in facade.TRAINING_TABS or not option_rois_all_present:
        return None

    expected_score = float(detection["scores"].get(expected_tab, 0.0))
    expected_marker = float(detection["marker_scores"].get(expected_tab, 0.0))
    best_tab = str(detection.get("best_tab") or "")
    best_score = float(detection.get("best_score", 0.0))
    best_marker = float(detection["marker_scores"].get(best_tab, 0.0))
    score_gap = best_score - expected_score
    marker_advantage = expected_marker - best_marker
    marker_primary_gap = float(detection.get("marker_primary_gap", 0.0))
    title_icon_best_score = float(detection.get("title_icon_best_score", 0.0))
    title_icon_margin = float(detection.get("title_icon_margin", 0.0))
    title_icon_scores = detection.get("title_icon_scores", {})
    expected_title_score = float(title_icon_scores.get(expected_tab, 0.0))
    best_title_score = float(title_icon_scores.get(best_tab, 0.0))

    base = {
        "expected_tab": expected_tab,
        "expected_score": round(expected_score, 6),
        "expected_marker_score": round(expected_marker, 6),
        "selected_tab_before_override": selected_before_override,
        "selected_score": round(selected_score, 6),
        "best_tab": best_tab,
        "best_score": round(best_score, 6),
        "best_marker_score": round(best_marker, 6),
        "marker_advantage": round(marker_advantage, 6),
        "marker_primary_gap": round(marker_primary_gap, 6),
        "score_gap": round(score_gap, 6),
        "title_icon_best_score": round(title_icon_best_score, 6),
        "title_icon_margin": round(title_icon_margin, 6),
        "expected_title_icon_score": round(expected_title_score, 6),
        "best_title_icon_score": round(best_title_score, 6),
    }

    title_and_marker_agree = (
        detection.get("marker_best_tab") == expected_tab
        and detection.get("title_icon_best_tab") == expected_tab
    )
    dominant_marker_title = (
        title_and_marker_agree
        and expected_score >= 0.70
        and expected_marker >= 0.40
        and marker_advantage >= 0.45
        and marker_primary_gap >= 0.30
        and title_icon_best_score >= 0.90
        and title_icon_margin >= 0.60
    )
    balanced_title_marker = (
        title_and_marker_agree
        and expected_score >= 1.30
        and expected_marker >= 0.10
        and marker_primary_gap >= 0.07
        and (marker_advantage >= 0.05 or best_tab == expected_tab)
        and score_gap <= 0.30
        and title_icon_best_score >= 0.89
    )
    if dominant_marker_title or balanced_title_marker:
        return {
            **base,
            "marker_best_tab": detection.get("marker_best_tab"),
            "title_icon_best_tab": detection.get("title_icon_best_tab"),
            "mode": "title_icon_marker_expected_override",
        }

    title_only_high_confidence = (
        detection.get("title_icon_best_tab") == expected_tab
        and title_icon_best_score >= 0.86
        and title_icon_margin >= 0.35
        and expected_score >= 1.25
        and score_gap <= 0.30
    )
    if title_only_high_confidence:
        return {
            **base,
            "title_icon_best_tab": detection.get("title_icon_best_tab"),
            "mode": "title_icon_expected_override",
        }

    strong_color_expected = (
        best_tab == expected_tab
        and expected_score >= 1.25
        and float(detection.get("margin", 0.0)) >= 0.12
        and detection.get("marker_primary_mode") == "marker_primary_override"
        and marker_primary_gap <= 0.14
    )
    if strong_color_expected:
        return {
            **base,
            "color_margin": round(float(detection.get("margin", 0.0)), 6),
            "marker_best_tab": detection.get("marker_best_tab"),
            "title_icon_best_tab": detection.get("title_icon_best_tab"),
            "mode": "strong_color_expected_override",
        }

    color_title_low_margin_expected = (
        best_tab == expected_tab
        and detection.get("title_icon_best_tab") == expected_tab
        and expected_score >= 1.35
        and float(detection.get("margin", 0.0)) >= 0.03
        and title_icon_best_score >= 0.90
        and (
            selected_before_override is None
            or (expected_score - selected_score) >= 0.20
        )
    )
    if color_title_low_margin_expected:
        return {
            **base,
            "color_margin": round(float(detection.get("margin", 0.0)), 6),
            "marker_best_tab": detection.get("marker_best_tab"),
            "title_icon_best_tab": detection.get("title_icon_best_tab"),
            "mode": "color_title_low_margin_expected_override",
        }

    marker_title_rejects_color_for_expected = (
        detection.get("marker_best_tab") == expected_tab
        and detection.get("best_tab") != expected_tab
        and expected_score >= 0.60
        and expected_marker >= 0.40
        and marker_primary_gap >= 0.04
        and marker_primary_gap <= 0.12
        and expected_title_score >= 0.84
        and best_title_score <= 0.65
        and (expected_title_score - best_title_score) >= 0.25
    )
    if marker_title_rejects_color_for_expected:
        return {
            **base,
            "marker_best_tab": detection.get("marker_best_tab"),
            "title_icon_best_tab": detection.get("title_icon_best_tab"),
            "conflict_fail_closed_mode": detection.get("conflict_fail_closed_mode"),
            "mode": "expected_marker_title_reject_color_override",
        }

    return None
