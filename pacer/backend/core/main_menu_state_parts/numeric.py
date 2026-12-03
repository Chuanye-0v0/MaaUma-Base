"""Segment numeric fields, validate geometry and score digit evidence."""
from __future__ import annotations

from typing import Any

import numpy as np


def _analyze_numeric_field(
    facade,
    field: str, image: np.ndarray, *, scenario: str | None = "grand_masters",
) -> dict[str, Any]:
    manifest, assets = facade._load_assets()
    config = manifest["numeric_fields"][field]
    style = config["style"]
    roi = tuple(manifest["rois"][field])
    crop = facade._crop(image, roi)
    mask_style = "remaining_blue" if field == "remaining_turns" and scenario == "larc" else style
    mask = facade._digit_mask(crop, mask_style)
    if field == "skill_pt" and scenario == "larc":
        # The legacy PT ROI includes the scenery to the left of the white box.
        # Match the fixed exclusion already used by training-current-stats.
        mask[:, :16] = 0
    components = facade._segment_glyphs(mask, style)
    # Gold stat gradients can lie above the brown value ceiling. Keep that
    # mask separate and require the existing complete four-digit geometry.
    if field in {"speed", "stamina", "power", "guts", "wisdom"} and not components:
        gold_mask = facade._digit_mask(crop, "small_gold")
        gold_components = facade._segment_glyphs(gold_mask, style, split_touching_gold=True)
        if len(gold_components) in {3, 4}:
            mask_style, mask, components = "small_gold", gold_mask, gold_components
    four_digit_left_extension = False
    # A clipped leading "1" can leave a three-pixel component at the old edge.
    clipped_prefix = (
        len(components) == 4
        and components[0]["bbox"][0] == 0 and components[0]["bbox"][2] <= 3
    )
    if field in {"speed", "stamina", "power", "guts", "wisdom"} and (len(components) == 3 or clipped_prefix):
        extension = 8
        extended_roi = (roi[0] - extension, roi[1], roi[2], roi[3])
        extended_crop = facade._crop(image, extended_roi)
        extended_mask = facade._digit_mask(extended_crop, mask_style)
        extended_components = facade._segment_glyphs(
            extended_mask, style, split_touching_gold=mask_style == "small_gold"
        )
        if len(extended_components) == 4:
            first_x, _, first_width, _ = extended_components[0]["bbox"]
            shifted_tail = [
                (x - extension, y, width, height)
                for x, y, width, height in (
                    component["bbox"] for component in extended_components[1:]
                )
            ]
            base_boxes = [component["bbox"] for component in components[-3:]]
            # Four-digit stat values are right aligned and start eight pixels
            # left of the legacy three-digit ROI.  Recover only when extending
            # the ROI reveals exactly one leading glyph that crosses the old
            # boundary, while the other three components remain pixel-exact.
            if (
                first_x <= 2
                and first_x + first_width > extension
                and first_x + first_width <= extension + 3
                and shifted_tail == base_boxes
            ):
                roi = extended_roi
                crop = extended_crop
                mask = extended_mask
                components = extended_components
                four_digit_left_extension = True
    discarded_left_panel_border: tuple[int, int, int, int] | None = None
    if field == "remaining_turns" and len(components) == 2:
        first_x, first_y, first_width, first_height = components[0]["bbox"]
        if (
            first_x <= 2
            and first_y == 0
            and first_width <= 8
            and first_height == mask.shape[0]
        ):
            discarded_left_panel_border = components[0]["bbox"]
            components = components[1:]
    evidence: dict[str, Any] = {
        "roi": list(roi),
        "score": 0.0,
        "margin": 0.0,
        "coverage": 0.0,
        "accepted_path": "glyphs",
        "segmentation": "binary_connected_components",
        "template_coverage": manifest["glyph_coverage"][style],
        "glyphs": [],
    }
    if mask_style == "remaining_blue":
        evidence["glyph_color_style"] = mask_style
    if mask_style == "small_gold":
        evidence["glyph_color_style"] = "small_gold"
        if any("split_from" in component for component in components):
            evidence["segmentation"] = "binary_connected_components_touching_split"
        if not four_digit_left_extension:
            evidence["rejection_reason"] = "gold_stat_incomplete_four_digit_geometry"
            return facade._abstained_field(evidence)
    if not config["min_glyphs"] <= len(components) <= config["max_glyphs"]:
        evidence["component_count"] = len(components)
        return facade._abstained_field(evidence)

    if len(components) not in config["supported_glyph_counts"]:
        evidence["component_count"] = len(components)
        evidence["rejection_reason"] = "unsupported_glyph_count"
        return facade._abstained_field(evidence)

    geometry_config = config.get("geometry_by_glyph_count", {}).get(
        str(len(components)), config
    )
    alignment_center = geometry_config.get(
        "alignment_center", config["alignment_center"]
    )
    slot_pitch = geometry_config.get("slot_pitch", config["slot_pitch"])
    allowed_slot_offset = geometry_config.get(
        "max_slot_offset", config["max_slot_offset"]
    )
    allowed_gap = geometry_config.get("max_gap", config["max_gap"])
    component_boxes = [component["bbox"] for component in components]
    left_edge_ratio = min(x for x, _, _, _ in component_boxes) / mask.shape[1]
    right_edge_ratio = max(x + width for x, _, width, _ in component_boxes) / mask.shape[1]
    centers = [x + width / 2.0 for x, _, width, _ in component_boxes]
    geometry_variant = "centered"
    rank_evidence: dict[str, Any] | None = None
    if four_digit_left_extension:
        alignment_center += 3.0
        slot_pitch = 17.0
        geometry_variant = "four_digit_left_extension"
    elif style == "small" and len(components) == 2 and field in {
        "speed",
        "stamina",
        "power",
        "guts",
        "wisdom",
    }:
        rank_evidence = facade._two_digit_g_rank_evidence(image, roi)
        if rank_evidence["accepted"]:
            # Main-menu stat values are right aligned.  A genuine two-digit
            # value occupies the final two slots; accepting that geometry is
            # safe only when the adjacent rank is independently verified as
            # gray G.  Otherwise a damaged leading digit of a three-digit
            # value must continue to abstain.
            alignment_center += slot_pitch / 2.0
            geometry_variant = "two_digit_g_rank_right_aligned"
    center_index = (len(centers) - 1) / 2.0
    expected_centers = [
        alignment_center + (index - center_index) * slot_pitch
        for index in range(len(centers))
    ]
    slot_offsets = [
        abs(actual - expected)
        for actual, expected in zip(centers, expected_centers)
    ]
    max_slot_offset = max(slot_offsets)
    gaps = [
        current[0] - (previous[0] + previous[2])
        for previous, current in zip(component_boxes, component_boxes[1:])
    ]
    max_gap = max(gaps, default=0)
    evidence["component_count"] = len(components)
    evidence["segmentation_geometry"] = {
        "variant": geometry_variant,
        "left_edge_ratio": round(left_edge_ratio, 4),
        "right_edge_ratio": round(right_edge_ratio, 4),
        "centers": [round(value, 4) for value in centers],
        "expected_centers": [round(value, 4) for value in expected_centers],
        "slot_offsets": [round(value, 4) for value in slot_offsets],
        "max_slot_offset": round(max_slot_offset, 4),
        "max_gap": max_gap,
    }
    if discarded_left_panel_border is not None:
        evidence["segmentation_geometry"]["discarded_left_panel_border"] = list(
            discarded_left_panel_border
        )
    if rank_evidence is not None:
        evidence["segmentation_geometry"]["rank_evidence"] = rank_evidence
    if (
        max_slot_offset > allowed_slot_offset
        or max_gap > allowed_gap
    ):
        evidence["rejection_reason"] = "incomplete_slot_geometry"
        return facade._abstained_field(evidence)

    return _recognize_numeric_glyphs(
        facade, manifest, assets, config, style, components, evidence,
        roi=roi, mask_style=mask_style, four_digit_left_extension=four_digit_left_extension,
    )


def _recognize_numeric_glyphs(
    facade, manifest, assets, config, style, components, evidence,
    *, roi, mask_style, four_digit_left_extension,
):
    """Read validated glyph slots and apply the configured confidence and range checks."""
    thresholds = manifest["glyph_thresholds"][style]
    size = tuple(manifest["glyph_sizes"][style])
    digits: list[str] = []
    confidences: list[float] = []
    reliable = True
    for component_index, component in enumerate(components):
        normalized = facade._normalize_binary_glyph(component["mask"], size)
        ranked = facade._rank_glyph_digits(normalized, assets["glyphs"][style])
        rank_border_trim_pixels = 0
        if (
            four_digit_left_extension and component_index == 0
            and mask_style == "small" and config["max"] < 2000
            and component["bbox"][0] == 0 and component["bbox"][2] == 11
        ):
            # SS+ can touch the extended ROI's first column. Remove only that
            # boundary column, and still require an independently clear "1".
            trimmed = facade._normalize_binary_glyph(component["mask"][:, 1:], size)
            trial = facade._rank_glyph_digits(trimmed, assets["glyphs"][style])
            if (
                trial[0]["digit"] == 1
                and trial[0]["score"] <= thresholds["max_best_score"]
                and trial[1]["score"] - trial[0]["score"] >= 0.20
                and trial[0]["coverage"] >= 0.85
            ):
                ranked = trial
                rank_border_trim_pixels = 1
        best = ranked[0]
        second = ranked[1]
        margin = second["score"] - best["score"]
        confidence = facade._recognition_confidence(
            best["score"], margin, best["coverage"], thresholds["min_margin"]
        )
        glyph_reliable = (
            best["score"] <= thresholds["max_best_score"]
            and margin >= thresholds["min_margin"]
            and best["coverage"] >= thresholds["min_coverage"]
            and confidence >= facade.HIGH_CONFIDENCE
            and best["digit"] in manifest["glyph_coverage"][style]["supported_digits"]
        )
        range_bounded_four_digit_prefix = (
            four_digit_left_extension
            and component_index == 0
            and config["min"] <= 1000
            and config["max"] < 2000
            and best["digit"] == 1
            and best["score"] <= 0.26
            and margin >= 0.20
            and best["coverage"] >= 0.85
        )
        if range_bounded_four_digit_prefix:
            # The S/S+ rank immediately left of a four-digit stat can connect
            # to the narrow leading "1".  The exact digit is nevertheless
            # bounded by the field range (<2000), and is accepted only when
            # the visual ranking independently prefers 1 by a wide margin.
            glyph_reliable = True
            confidence = max(confidence, 0.82)
        x, y, width, height = component["bbox"]
        glyph_evidence = {
            "digit": best["digit"] if glyph_reliable else None,
            "bbox": [roi[0] + x, roi[1] + y, width, height],
            "best_score": round(best["score"], 4),
            "second_score": round(second["score"], 4),
            "margin": round(margin, 4),
            "coverage": round(best["coverage"], 4),
            "confidence": round(confidence, 4),
            "template": best["template"],
            "acceptance_reason": (
                "range_bounded_four_digit_prefix"
                if range_bounded_four_digit_prefix
                else "template"
            ),
            "digit_supported": best["digit"]
            in manifest["glyph_coverage"][style]["supported_digits"],
            "abstained": not glyph_reliable,
        }
        if rank_border_trim_pixels:
            glyph_evidence["rank_border_trim_pixels"] = rank_border_trim_pixels
        if "split_from" in component:
            glyph_evidence["touching_split"] = {
                "source_bbox": [
                    roi[0] + component["split_from"][0],
                    roi[1] + component["split_from"][1],
                    *component["split_from"][2:],
                ],
                "cut_x": roi[0] + component["split_x"],
            }
        evidence["glyphs"].append(glyph_evidence)
        reliable = reliable and glyph_reliable
        if glyph_reliable:
            digits.append(str(best["digit"]))
            confidences.append(confidence)

    best_scores = [glyph["best_score"] for glyph in evidence["glyphs"]]
    margins = [glyph["margin"] for glyph in evidence["glyphs"]]
    coverages = [glyph["coverage"] for glyph in evidence["glyphs"]]
    evidence["score"] = round(1.0 - max(best_scores), 4)
    evidence["margin"] = round(min(margins), 4)
    evidence["coverage"] = round(min(coverages), 4)
    if not reliable or len(digits) != len(components):
        if four_digit_left_extension:
            low_margin = facade._four_digit_low_margin_value(
                evidence["glyphs"],
                config=config,
                thresholds=thresholds,
            )
            if low_margin is not None:
                value, confidence = low_margin
                evidence["accepted_path"] = "glyphs_four_digit_low_margin"
                evidence["range"] = [config["min"], config["max"]]
                evidence["range_passed"] = config["min"] <= value <= config["max"]
                if evidence["range_passed"]:
                    return facade._field(value, confidence, evidence)
        return facade._abstained_field(evidence)

    value = int("".join(digits))
    evidence["range"] = [config["min"], config["max"]]
    evidence["range_passed"] = config["min"] <= value <= config["max"]
    if not evidence["range_passed"]:
        return facade._abstained_field(evidence)
    return facade._field(value, min(confidences), evidence)


def _four_digit_low_margin_value(
    glyphs: list[dict[str, Any]],
    *,
    config: dict[str, Any],
    thresholds: dict[str, Any],
) -> tuple[int, float] | None:
    if len(glyphs) != 4:
        return None
    if config.get("min", 0) < 1000 or config.get("max", 0) >= 2000:
        return None
    prefix_digits: list[str] = []
    for glyph in glyphs[:2]:
        digit = glyph.get("digit")
        if glyph.get("abstained") is not False or not isinstance(digit, str):
            return None
        prefix_digits.append(digit)
    if prefix_digits[0] != "1":
        return None
    for glyph in glyphs[2:]:
        if (
            glyph.get("abstained") is not True
            or not isinstance(glyph.get("best_score"), (int, float))
            or not isinstance(glyph.get("coverage"), (int, float))
            or glyph["best_score"] > 0.35
            or glyph["coverage"] < thresholds["min_coverage"]
        ):
            return None
        best = glyph.get("best_score")
        second = glyph.get("second_score")
        margin = (
            float(second) - float(best)
            if isinstance(best, (int, float)) and isinstance(second, (int, float))
            else 0.0
        )
        if margin < 0.0:
            return None
    tail_digits = [str(glyph.get("digit")) for glyph in glyphs[2:]]
    if any(digit not in "0123456789" for digit in tail_digits):
        return None
    value = int("".join(prefix_digits + tail_digits))
    if not (config["min"] <= value <= config["max"]):
        return None
    coverage = min(float(glyph["coverage"]) for glyph in glyphs[2:])
    confidence = round(min(0.70, 0.35 + coverage * 0.35), 4)
    return value, confidence


def _two_digit_g_rank_evidence(
    facade,
    image: np.ndarray,
    numeric_roi: tuple[int, int, int, int],
) -> dict[str, Any]:
    x1, y1, _x2, y2 = numeric_roi
    rank_roi = (x1 - 42, y1, x1 - 4, y2)
    rank = facade._crop(image, rank_roi)
    if rank.size == 0:
        return {"accepted": False, "roi": list(rank_roi), "reason": "empty_rank_roi"}
    hsv = facade.cv2.cvtColor(rank, facade.cv2.COLOR_BGR2HSV)
    low_saturation = float(facade.np.mean(hsv[:, :, 1] < 55))
    dark = float(facade.np.mean(hsv[:, :, 2] < 120))
    gray_mid = float(
        facade.np.mean(
            (hsv[:, :, 1] < 55)
            & (hsv[:, :, 2] > 60)
            & (hsv[:, :, 2] < 210)
        )
    )
    gray_mask = (
        (hsv[:, :, 1] < 55)
        & (hsv[:, :, 2] > 60)
        & (hsv[:, :, 2] < 210)
    ).astype(facade.np.uint8)
    normalized_mask = facade.cv2.resize(
        gray_mask,
        facade.G_RANK_TEMPLATE_SIZE,
        interpolation=facade.cv2.INTER_AREA,
    ) >= 0.5
    template_bits = facade.np.unpackbits(
        facade.np.frombuffer(bytes.fromhex(facade.G_RANK_TEMPLATE_HEX), dtype=facade.np.uint8)
    )[: facade.G_RANK_TEMPLATE_SIZE[0] * facade.G_RANK_TEMPLATE_SIZE[1]]
    template_mask = template_bits.reshape(facade.G_RANK_TEMPLATE_SIZE[1], facade.G_RANK_TEMPLATE_SIZE[0]).astype(bool)
    intersection = int(facade.np.sum(normalized_mask & template_mask))
    union = int(facade.np.sum(normalized_mask | template_mask))
    template_iou = intersection / union if union else 0.0
    template_agreement = float(facade.np.mean(normalized_mask == template_mask))
    accepted = (
        low_saturation > 0.90
        and dark > 0.10
        and gray_mid > 0.35
        and template_iou >= 0.85
        and template_agreement >= 0.90
    )
    return {
        "accepted": bool(accepted),
        "roi": list(rank_roi),
        "low_saturation": round(low_saturation, 4),
        "dark": round(dark, 4),
        "gray_mid": round(gray_mid, 4),
        "template_iou": round(template_iou, 4),
        "template_agreement": round(template_agreement, 4),
        "template_source_sha256": facade.G_RANK_TEMPLATE_SOURCE_SHA256,
    }
