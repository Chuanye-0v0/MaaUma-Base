"""Detect menu anchors, target text, fragments, mood and vitality."""
from __future__ import annotations

from typing import Any

import numpy as np


def _detect_main_menu(
    facade,
    image: np.ndarray, *, scenario: str | None = "grand_masters",
) -> dict[str, Any]:
    remaining_color = facade._blue_ratio if scenario == "larc" else facade._red_ratio
    is_larc = scenario == "larc"
    anchors = [
        ("remaining_panel", (15, 42, 149, 126), remaining_color, 0.22),
        ("objective_panel", (158, 75, 711, 136), facade._white_ratio, 0.45),
        (
            "stats_panel",
            (25, 825, 591, 906),
            facade._white_ratio if is_larc else facade._blue_ratio,
            0.30 if is_larc else 0.20,
        ),
        ("bottom_actions", (28, 939, 686, 1155), facade._saturated_ratio, 0.18),
        ("training_action", (220, 930, 500, 1045), facade._blue_ratio, 0.14 if is_larc else 0.25),
        ("rest_action", (25, 930, 210, 1045), facade._green_ratio, 0.16 if is_larc else 0.20),
        ("skill_action", (515, 930, 695, 1045), facade._blue_ratio, 0.11 if is_larc else 0.20),
    ]
    scores = []
    for name, roi, scorer, threshold in anchors:
        score = scorer(facade._crop(image, roi))
        scores.append(
            {
                "anchor": name,
                "score": round(score, 4),
                "threshold": threshold,
                "passed": score >= threshold,
            }
        )
    passed = sum(1 for score in scores if score["passed"])
    action_names = {"training_action", "rest_action", "skill_action"}
    actions_pass = all(
        score["passed"] for score in scores if score["anchor"] in action_names
    )
    confidence = passed / len(anchors)
    evidence = {
        "roi": [list(anchor[1]) for anchor in anchors],
        "score": round(confidence, 4),
        "margin": round((passed - 5.5) / len(anchors), 4),
        "anchors": scores,
    }
    if passed < 6 or not actions_pass:
        return facade._abstained_field(evidence)
    return facade._field("main_menu", confidence, evidence)


def _analyze_target_text(facade, image: np.ndarray) -> dict[str, Any]:
    manifest, assets = facade._load_assets()
    roi = tuple(manifest["rois"]["target_text"])
    query = facade._target_text_mask(facade._crop(image, roi))
    target_config = manifest["target_templates"][0]
    template = assets["targets"][0]
    thresholds = manifest["target_thresholds"]
    characters = []
    for index, block in enumerate(target_config["character_blocks"]):
        relative_roi = tuple(block["roi"])
        score, coverage = facade._binary_metrics(
            facade._crop(query, relative_roi), facade._crop(template.image, relative_roi)
        )
        second_score = 1.0
        margin = second_score - score
        confidence = max(0.0, min(0.99, 1.0 - score, coverage))
        reliable = (
            score <= thresholds["max_character_score"]
            and coverage >= thresholds["min_character_coverage"]
            and confidence >= facade.HIGH_CONFIDENCE
        )
        x1, y1, x2, y2 = relative_roi
        characters.append(
            {
                "index": index,
                "character": block["character"],
                "roi": [roi[0] + x1, roi[1] + y1, roi[0] + x2, roi[1] + y2],
                "best_score": round(score, 4),
                "second_score": second_score,
                "margin": round(margin, 4),
                "coverage": round(coverage, 4),
                "confidence": round(confidence if reliable else 0.0, 4),
                "abstained": not reliable,
                "template": f"{template.path}#character-{index}",
            }
        )

    worst_score = max(item["best_score"] for item in characters)
    minimum_margin = min(item["margin"] for item in characters)
    minimum_coverage = min(item["coverage"] for item in characters)
    evidence = {
        "roi": list(roi),
        "score": round(1.0 - worst_score, 4),
        "margin": round(minimum_margin, 4),
        "best_score": round(worst_score, 4),
        "coverage": round(minimum_coverage, 4),
        "template": template.path,
        "accepted_path": "verified_character_blocks",
        "recognizer_scope": "verified_strings_only_not_ocr",
        "characters": characters,
    }
    if any(item["abstained"] for item in characters):
        return facade._abstained_field(evidence)
    confidence = min(item["confidence"] for item in characters)
    return facade._field(template.label, confidence, evidence)


def _target_text_mask(facade, crop: np.ndarray) -> np.ndarray:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    selected = (
        (hsv[:, :, 0] >= 5)
        & (hsv[:, :, 0] <= 35)
        & (hsv[:, :, 1] > 55)
        & (hsv[:, :, 2] < 210)
    )
    return selected.astype(facade.np.uint8) * 255


def _analyze_fragments(facade, image: np.ndarray) -> dict[str, Any]:
    manifest, assets = facade._load_assets()
    slots = [tuple(roi) for roi in manifest["fragment_slots"]]
    size = tuple(manifest["fragment_size"])
    thresholds = manifest["fragment_thresholds"]
    slot_results = []
    for index, roi in enumerate(slots):
        query = facade.cv2.resize(facade._crop(image, roi), size, interpolation=facade.cv2.INTER_AREA)
        ranked_states = []
        for state, templates in assets["fragments"].items():
            scored = [(facade._normalized_absdiff(query, item.image), item) for item in templates]
            score, template = min(scored, key=lambda candidate: candidate[0])
            ranked_states.append((score, state, template))
        ranked_states.sort(key=lambda candidate: candidate[0])
        best_score, state, best = ranked_states[0]
        second_score = ranked_states[1][0]
        margin = second_score - best_score
        coverage = 1.0 - best_score
        confidence = facade._recognition_confidence(
            best_score, margin, coverage, thresholds["min_margin"]
        )
        reliable = (
            best_score <= thresholds["max_best_score"]
            and margin >= thresholds["min_margin"]
            and coverage >= thresholds["min_coverage"]
            and confidence >= facade.HIGH_CONFIDENCE
        )
        slot_results.append(
            {
                "index": index,
                "state": state if reliable else "unknown",
                "confidence": round(confidence if reliable else 0.0, 4),
                "abstained": not reliable,
                "evidence": {
                    "roi": list(roi),
                    "best_score": round(best_score, 4),
                    "second_score": round(second_score, 4),
                    "margin": round(margin, 4),
                    "coverage": round(coverage, 4),
                    "template": best.path,
                },
            }
        )

    evidence = {
        "roi": [list(roi) for roi in slots],
        "score": round(
            min(1.0 - slot["evidence"]["best_score"] for slot in slot_results), 4
        ),
        "margin": round(
            min(slot["evidence"]["margin"] for slot in slot_results), 4
        ),
        "accepted_path": "slot_occupancy",
        "grid": [2, 4],
        "slots": slot_results,
    }
    if any(slot["abstained"] for slot in slot_results):
        return facade._abstained_field(evidence)
    value = sum(1 for slot in slot_results if slot["state"] == "filled")
    confidence = min(slot["confidence"] for slot in slot_results)
    return facade._field(value, confidence, evidence)


def _classify_local_template(facade, field: str, image: np.ndarray) -> dict[str, Any]:
    manifest, assets = facade._load_assets()
    roi = tuple(manifest["rois"][field])
    crop = facade._crop(image, roi)
    scores = [
        (facade._normalized_absdiff(crop, template.image), template)
        for template in assets["local"][field]
    ]
    scores.sort(key=lambda item: item[0])
    best_score, best = scores[0]
    second_score = scores[1][0] if len(scores) > 1 else 1.0
    margin = second_score - best_score
    confidence = max(0.0, min(0.99, 1.0 - best_score * 8.0))
    evidence = {
        "roi": list(roi),
        "score": round(1.0 - best_score, 4),
        "margin": round(margin, 4),
        "template": best.path,
    }
    if (
        best_score > manifest["template_thresholds"][field]
        or confidence < facade.HIGH_CONFIDENCE
    ):
        if field == "mood":
            from core.mood_reader import read_mood_label
            return read_mood_label(image)
        return facade._abstained_field(evidence)
    return facade._field(best.label, confidence, evidence)


def _analyze_vitality(facade, image: np.ndarray) -> dict[str, Any]:
    crop = facade._crop(image, facade.VITALITY_ROI)
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    gray = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2GRAY)
    mask = (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 120)
    columns = facade.np.where(mask.mean(axis=0) > 0.2)[0]
    evidence = {"roi": list(facade.VITALITY_ROI), "score": 0.0, "margin": 0.0}
    if columns.size == 0:
        neutral_mid = (
            (hsv[:, :, 1] < 40)
            & (hsv[:, :, 2] > 50)
            & (hsv[:, :, 2] < 180)
        )
        gray_mean = float(gray.mean())
        gray_std = float(gray.std())
        column_span = float(facade.np.ptp(gray.mean(axis=0)))
        evidence.update(
            {
                "neutral_mid_ratio": round(float(neutral_mid.mean()), 4),
                "gray_mean": round(gray_mean, 4),
                "gray_std": round(gray_std, 4),
                "column_span": round(column_span, 4),
            }
        )
        empty_rail = bool(
            neutral_mid.mean() >= 0.90
            and 95.0 <= gray_mean <= 145.0
            and 6.0 <= gray_std <= 25.0
            and column_span >= 35.0
        )
        if empty_rail:
            evidence["accepted_path"] = "empty_rail"
            evidence["score"] = round(float(neutral_mid.mean()), 4)
            return facade._field(
                {"ratio": 0.0, "percent": 0.0},
                0.9,
                evidence,
            )
        return facade._abstained_field(evidence)
    ratio = float((columns[-1] - columns[0] + 1) / crop.shape[1])
    ratio = max(0.0, min(1.0, ratio))
    evidence["score"] = round(float(mask.mean()), 4)
    evidence["margin"] = round(min(ratio, 1.0 - ratio), 4)
    return facade._field(
        {"ratio": round(ratio, 4), "percent": round(ratio * 100.0, 2)},
        0.9,
        evidence,
    )
