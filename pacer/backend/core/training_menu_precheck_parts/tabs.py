"""Measure tab colour, marker, title icon and decision ribbon scores."""
from __future__ import annotations

from typing import Any

import numpy as np


def _detect_selected_tab(facade, checker, img: np.ndarray) -> dict[str, Any]:
    hsv = facade.cv2.cvtColor(img, facade.cv2.COLOR_BGR2HSV)
    scores: dict[str, float] = {}
    for tab, (cx, _) in facade._tab_centers().items():
        x1, x2 = max(0, cx - 70), min(img.shape[1], cx + 70)
        roi = hsv[2200:2280, x1:x2]
        if roi.size == 0:
            scores[tab] = 0.0
            continue
        red = facade.np.mean(
            (((roi[:, :, 0] <= 8) | (roi[:, :, 0] >= 170))
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 100))
        )
        yellow = facade.np.mean(
            (roi[:, :, 0] >= 20)
            & (roi[:, :, 0] <= 38)
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 120)
        )
        orange = facade.np.mean(
            (roi[:, :, 0] >= 5)
            & (roi[:, :, 0] < 24)
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 100)
        )
        green = facade.np.mean(
            (roi[:, :, 0] >= 38)
            & (roi[:, :, 0] <= 92)
            & (roi[:, :, 1] > 70)
            & (roi[:, :, 2] > 80)
        )
        white = facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 180))
        scores[tab] = float(
            (red * 2.0)
            + (orange * 1.3)
            + (yellow * 1.2)
            + (white * 0.2)
            - (green * 0.5)
        )

    best_tab, best_score = max(scores.items(), key=lambda item: item[1])
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    second_tab = ranked[1][0] if len(ranked) > 1 else None
    margin = best_score - second_score
    best_score_threshold = 0.15
    margin_threshold = 0.05
    marker_scores = checker._detect_selected_tab_marker_scores(hsv)
    marker_best_tab, marker_best_score = max(marker_scores.items(), key=lambda item: item[1])
    marker_ranked = sorted(marker_scores.items(), key=lambda item: item[1], reverse=True)
    marker_second_tab = marker_ranked[1][0] if len(marker_ranked) > 1 else None
    marker_second_score = marker_ranked[1][1] if len(marker_ranked) > 1 else 0.0
    marker_primary_gap = marker_best_score - marker_second_score
    marker_best_color_score = scores.get(marker_best_tab, 0.0)
    marker_margin = 0.0
    if second_tab is not None:
        marker_margin = marker_scores.get(best_tab, 0.0) - marker_scores.get(second_tab, 0.0)
    title_icon_scores = checker._detect_title_icon_tab_scores(img)
    title_icon_best_tab, title_icon_best_score = max(title_icon_scores.items(), key=lambda item: item[1])
    title_icon_ranked = sorted(title_icon_scores.items(), key=lambda item: item[1], reverse=True)
    title_icon_second_tab = title_icon_ranked[1][0] if len(title_icon_ranked) > 1 else None
    title_icon_second_score = title_icon_ranked[1][1] if len(title_icon_ranked) > 1 else 0.0
    title_icon_margin = title_icon_best_score - title_icon_second_score
    decision_ribbon_scores = checker._detect_decision_ribbon_scores(hsv)
    decision_ribbon_best_tab, decision_ribbon_best_score = max(
        decision_ribbon_scores.items(), key=lambda item: item[1]
    )
    decision_ribbon_ranked = sorted(
        decision_ribbon_scores.items(), key=lambda item: item[1], reverse=True
    )
    decision_ribbon_second_score = (
        decision_ribbon_ranked[1][1] if len(decision_ribbon_ranked) > 1 else 0.0
    )
    decision_ribbon_margin = decision_ribbon_best_score - decision_ribbon_second_score
    marker_title_reject_color = (
        best_tab != marker_best_tab
        and marker_best_score >= 0.40
        and marker_primary_gap >= 0.04
        and marker_primary_gap <= 0.12
        and title_icon_margin <= 0.12
        and title_icon_scores.get(best_tab, 0.0) <= 0.65
        and title_icon_scores.get(marker_best_tab, 0.0) >= 0.84
        and (title_icon_scores.get(marker_best_tab, 0.0) - title_icon_scores.get(best_tab, 0.0)) >= 0.25
    )
    selected_tab = (
        best_tab
        if best_score >= best_score_threshold and margin >= margin_threshold
        else None
    )
    conflict_fail_closed_mode: str | None = None
    if marker_title_reject_color:
        selected_tab = None
        conflict_fail_closed_mode = "marker_title_reject_color_fail_closed"
    marker_primary_mode: str | None = None
    title_marker_agree = title_icon_best_tab == marker_best_tab
    marker_conflicts_with_color_title = (
        title_icon_best_tab == best_tab
        and title_icon_best_tab != marker_best_tab
        and title_icon_best_score >= 0.90
        and best_score >= 1.30
    )
    strong_color_selected_tab = (
        selected_tab == best_tab
        and best_score >= 1.20
        and margin >= 0.12
        and marker_primary_gap < 0.12
    )
    if (
        title_marker_agree
        and selected_tab != marker_best_tab
        and not marker_title_reject_color
        and marker_best_score >= 0.38
        and marker_primary_gap >= 0.20
        and marker_best_color_score >= 0.65
        and title_icon_best_score >= 0.86
        and title_icon_margin >= 0.35
    ):
        selected_tab = marker_best_tab
        marker_primary_mode = "title_icon_marker_primary_override"
    if selected_tab is None and best_score >= best_score_threshold and margin >= 0.01:
        if (
            not marker_title_reject_color
            and marker_scores.get(best_tab, 0.0) >= 0.6
            and marker_margin >= 0.5
        ):
            selected_tab = best_tab
    if (
        marker_best_score >= 0.38
        and marker_primary_gap >= 0.04
        and marker_best_color_score >= 0.60
        and (best_score - marker_best_color_score) <= 0.40
        and not strong_color_selected_tab
        and not marker_conflicts_with_color_title
        and not marker_title_reject_color
        and selected_tab != marker_best_tab
    ):
        selected_tab = marker_best_tab
        marker_primary_mode = "marker_primary_override"
    if (
        marker_best_score >= 0.42
        and marker_primary_gap >= 0.16
        and marker_scores.get(best_tab, 0.0) <= 0.20
        and marker_best_color_score >= 0.55
        and not marker_conflicts_with_color_title
        and not marker_title_reject_color
        and selected_tab != marker_best_tab
    ):
        selected_tab = marker_best_tab
        marker_primary_mode = "strong_marker_beats_background_color"
    if (
        marker_best_score >= 0.49
        and marker_primary_gap >= 0.16
        and (marker_best_score - marker_scores.get(best_tab, 0.0)) >= 0.15
        and marker_best_color_score >= 0.66
        and not marker_conflicts_with_color_title
        and not marker_title_reject_color
        and selected_tab != marker_best_tab
    ):
        selected_tab = marker_best_tab
        marker_primary_mode = "dominant_marker_beats_speed_color_bleed"
    if (
        selected_tab is None
        and not marker_title_reject_color
        and marker_best_tab == best_tab
        and best_score >= 0.65
        and margin >= 0.025
        and marker_best_score >= 0.50
        and marker_primary_gap >= 0.025
    ):
        selected_tab = best_tab
        marker_primary_mode = "aligned_low_margin_marker"
    return {
        "selected_tab": selected_tab,
        "best_tab": best_tab,
        "best_score": round(best_score, 6),
        "second_tab": second_tab,
        "second_score": round(second_score, 6),
        "margin": round(margin, 6),
        "scores": {key: round(value, 6) for key, value in scores.items()},
        "marker_scores": {key: round(value, 6) for key, value in marker_scores.items()},
        "marker_best_tab": marker_best_tab,
        "marker_best_score": round(marker_best_score, 6),
        "marker_second_tab": marker_second_tab,
        "marker_second_score": round(marker_second_score, 6),
        "marker_primary_gap": round(marker_primary_gap, 6),
        "marker_best_color_score": round(marker_best_color_score, 6),
        "marker_primary_mode": marker_primary_mode,
        "strong_color_selected_tab": strong_color_selected_tab,
        "marker_conflicts_with_color_title": marker_conflicts_with_color_title,
        "marker_title_reject_color": marker_title_reject_color,
        "conflict_fail_closed_mode": conflict_fail_closed_mode,
        "marker_margin": round(marker_margin, 6),
        "title_icon_scores": {key: round(value, 6) for key, value in title_icon_scores.items()},
        "title_icon_best_tab": title_icon_best_tab,
        "title_icon_best_score": round(title_icon_best_score, 6),
        "title_icon_second_tab": title_icon_second_tab,
        "title_icon_second_score": round(title_icon_second_score, 6),
        "title_icon_margin": round(title_icon_margin, 6),
        "decision_ribbon_scores": {
            key: round(value, 6) for key, value in decision_ribbon_scores.items()
        },
        "decision_ribbon_best_tab": decision_ribbon_best_tab,
        "decision_ribbon_best_score": round(decision_ribbon_best_score, 6),
        "decision_ribbon_margin": round(decision_ribbon_margin, 6),
        "best_score_threshold": best_score_threshold,
        "margin_threshold": margin_threshold,
        "roi": [max(0, facade._tab_centers()[best_tab][0] - 70), 2200,
                min(img.shape[1], facade._tab_centers()[best_tab][0] + 70), 2280],
    }


def _detect_title_icon_tab_scores(facade, img: np.ndarray) -> dict[str, float]:
    title_icon = img[400:545, 20:180]
    title_feature = facade._icon_feature(title_icon)
    scores: dict[str, float] = {}
    for tab, (cx, cy) in facade._tab_centers().items():
        best = 0.0
        for y_offset in (-80, -40, 0, 40):
            y1 = max(0, cy - 110 + y_offset)
            y2 = min(img.shape[0], cy + 65 + y_offset)
            x1 = max(0, cx - 95)
            x2 = min(img.shape[1], cx + 95)
            candidate_feature = facade._icon_feature(img[y1:y2, x1:x2])
            best = max(best, float(facade.np.dot(title_feature, candidate_feature)))
        scores[tab] = best
    return scores


def _detect_selected_tab_marker_scores(facade, hsv: np.ndarray) -> dict[str, float]:
    scores: dict[str, float] = {}
    for tab, (cx, _) in facade._tab_centers().items():
        x1, x2 = max(0, cx - 95), min(hsv.shape[1], cx + 95)
        roi = hsv[2250:2425, x1:x2]
        if roi.size == 0:
            scores[tab] = 0.0
            continue
        red = facade.np.mean(
            (((roi[:, :, 0] <= 8) | (roi[:, :, 0] >= 170))
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 100))
        )
        orange = facade.np.mean(
            (roi[:, :, 0] >= 5)
            & (roi[:, :, 0] < 24)
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 100)
        )
        yellow = facade.np.mean(
            (roi[:, :, 0] >= 20)
            & (roi[:, :, 0] <= 38)
            & (roi[:, :, 1] > 80)
            & (roi[:, :, 2] > 120)
        )
        green = facade.np.mean(
            (roi[:, :, 0] >= 38)
            & (roi[:, :, 0] <= 92)
            & (roi[:, :, 1] > 70)
            & (roi[:, :, 2] > 80)
        )
        blue = facade.np.mean(
            (roi[:, :, 0] >= 85)
            & (roi[:, :, 0] <= 125)
            & (roi[:, :, 1] > 60)
            & (roi[:, :, 2] > 90)
        )
        white = facade.np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 180))
        scores[tab] = float(
            (green * 1.5)
            + (yellow * 2.0)
            + (orange * 1.0)
            + (white * 0.2)
            - (blue * 0.7)
            - (red * 0.2)
        )
    return scores


def _detect_decision_ribbon_scores(facade, hsv: np.ndarray) -> dict[str, float]:
    scores: dict[str, float] = {}
    for tab, (cx, _) in facade._tab_centers().items():
        x1, x2 = max(0, cx - 85), min(hsv.shape[1], cx + 115)
        roi = hsv[2290:2345, x1:x2]
        if roi.size == 0:
            scores[tab] = 0.0
            continue
        yellow = (
            (roi[:, :, 0] >= 20)
            & (roi[:, :, 0] <= 38)
            & (roi[:, :, 1] > 100)
            & (roi[:, :, 2] > 150)
        )
        # A shallow friendship glow is not the vertically extended decide ribbon.
        _, labels, components, _ = facade.cv2.connectedComponentsWithStats(yellow.astype(facade.np.uint8), 8)
        for label, component in enumerate(components[1:], start=1):
            if component[facade.cv2.CC_STAT_HEIGHT] < roi.shape[0] * 0.60:
                yellow[labels == label] = False
        scores[tab] = float(facade.np.mean(yellow))
    return scores
