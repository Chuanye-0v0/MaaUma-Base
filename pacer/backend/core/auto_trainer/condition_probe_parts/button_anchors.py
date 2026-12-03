"""Verify the ability-details button on the main menu and on race day."""
from __future__ import annotations

from typing import Any, Sequence, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..condition_probe import AbilityButtonTemplate


def analyze_ability_details_button_anchor(hooks, png_bytes: bytes) -> dict[str, Any]:
    """Verify the explicit ability-details button on an otherwise verified main menu."""
    source_sha256 = hooks.hashlib.sha256(png_bytes).hexdigest()
    image = hooks._decode_png(png_bytes)
    if image is None:
        return hooks._abstained_field({"reason": "decode_failed", "source_sha256": source_sha256})
    height, width = image.shape[:2]
    if (width, height) not in hooks.SUPPORTED_SIZES:
        return hooks._abstained_field(
            {"reason": "unsupported_layout", "source_sha256": source_sha256, "size": [width, height]}
        )
    canonical = hooks._to_canonical(image, width, height)
    bank = hooks._load_ability_button_bank()
    if bank is None:
        return hooks._abstained_field(
            {"reason": "template_manifest_invalid", "source_sha256": source_sha256}
        )
    candidates: list[tuple[AbilityButtonTemplate, np.ndarray, float]] = []
    for definition in bank.templates:
        template = hooks._load_verified_ability_button_template(definition, bank.roi)
        if template is None:
            return hooks._abstained_field(
                {
                    "reason": "template_provenance_invalid",
                    "source_sha256": source_sha256,
                    "template_id": definition.template_id,
                }
            )
        candidates.append(
            (
                definition,
                template,
                hooks._roi_template_score(canonical, template, bank.roi),
            )
        )
    matched_template, _matched_image, score = max(
        candidates, key=lambda candidate: candidate[2]
    )
    structure = hooks._ability_button_structure_evidence(
        canonical,
        bank.roi,
        [(definition, template) for definition, template, _score in candidates],
    )
    evidence = {
        "recognizer": "verified_ability_button_template_bank",
        "template_id": matched_template.template_id,
        "template_asset_sha256": matched_template.template_sha256,
        "template_source_sha256": matched_template.source_sha256,
        "template_provenance": matched_template.provenance,
        "template_candidates": [
            {
                "template_id": definition.template_id,
                "template_asset_sha256": definition.template_sha256,
                "template_source_sha256": definition.source_sha256,
                "template_provenance": definition.provenance,
                "score": round(candidate_score, 4),
            }
            for definition, _template, candidate_score in candidates
        ],
        "roi": list(bank.roi),
        "template_score": round(score, 4),
        "threshold": bank.threshold,
        "structure": structure,
    }
    if score < bank.threshold:
        consensus_template_count = sum(
            1
            for _definition, _template, candidate_score in candidates
            if candidate_score >= 0.97
        )
        if score >= 0.98 and consensus_template_count >= 4:
            evidence["acceptance"] = "template_bank_consensus"
            evidence["consensus_template_count"] = consensus_template_count
        elif structure["accepted"]:
            evidence["acceptance"] = "masked_button_structure"
            evidence["template_id"] = structure["template_id"]
            return hooks._field("ability_details", structure["ink_score"], evidence)
        else:
            return hooks._abstained_field(evidence)
    return hooks._field("ability_details", score, evidence)


def analyze_race_day_ability_details_button_anchor(
    hooks,
    png_bytes: bytes,
    *,
    require_primary_action: bool = True,
) -> dict[str, Any]:
    """Verify the shifted ability-details control on a mandatory race-day frame."""
    source_sha256 = hooks.hashlib.sha256(png_bytes).hexdigest()
    image = hooks._decode_png(png_bytes)
    if image is None:
        return hooks._abstained_field({"reason": "decode_failed", "source_sha256": source_sha256})
    height, width = image.shape[:2]
    if (width, height) not in hooks.SUPPORTED_SIZES:
        return hooks._abstained_field(
            {"reason": "unsupported_layout", "source_sha256": source_sha256, "size": [width, height]}
        )
    canonical = hooks._to_canonical(image, width, height)

    # Reuse the race router's structural evidence, but independently verify the
    # shifted white/brown button before authorising its dedicated coordinate.
    from core.auto_trainer.safe_advance import SafeAdvancePlanner

    race_day_layout = SafeAdvancePlanner._looks_like_race_day_main_menu(canonical)
    primary_action = SafeAdvancePlanner._looks_like_race_day_primary_action(canonical)
    if not race_day_layout or (require_primary_action and not primary_action):
        return hooks._abstained_field(
            {
                "reason": "race_day_layout_unverified",
                "source_sha256": source_sha256,
                "race_day_layout": race_day_layout,
                "primary_action": primary_action,
                "primary_action_required": require_primary_action,
            }
        )

    roi = (610, 800, 690, 875)
    x0, y0, x1, y1 = roi
    crop = hooks.cv2.cvtColor(canonical[y0:y1, x0:x1], hooks.cv2.COLOR_BGR2HSV)
    if crop.size == 0:
        return hooks._abstained_field({"reason": "button_roi_empty", "source_sha256": source_sha256})
    hue = crop[:, :, 0]
    saturation = crop[:, :, 1]
    value = crop[:, :, 2]
    white = float(hooks.np.mean((saturation < 70) & (value > 170)))
    brown = float(
        hooks.np.mean(
            (hue >= 5)
            & (hue <= 30)
            & (saturation > 50)
            & (value > 60)
        )
    )
    dark = float(hooks.np.mean(value < 130))
    saturated = float(hooks.np.mean(saturation > 70))
    evidence = {
        "recognizer": "race_day_layout_and_button_geometry",
        "source_sha256": source_sha256,
        "roi": list(roi),
        "point": [645, 835],
        "ratios": {
            "white": round(white, 4),
            "brown": round(brown, 4),
            "dark": round(dark, 4),
            "saturated": round(saturated, 4),
        },
        "thresholds": {
            "white_min": 0.75,
            "brown_min": 0.12,
            "dark_min": 0.08,
            "saturated_max": 0.20,
        },
    }
    if not (white >= 0.75 and brown >= 0.12 and dark >= 0.08 and saturated <= 0.20):
        return hooks._abstained_field(evidence)
    confidence = min(1.0, white, brown / 0.12, dark / 0.08, 0.20 / max(saturated, 1e-6))
    return hooks._field("ability_details", confidence, evidence)


def _ability_button_ink_mask(hooks, crop: np.ndarray) -> np.ndarray:
    """Keep the stable brown label/outline ink, excluding character/background colours."""
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    return hooks.cv2.inRange(hsv, (3, 55, 0), (25, 255, 210)) > 0


def _binary_dice(hooks, left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        return 0.0
    left_count = int(hooks.np.count_nonzero(left))
    right_count = int(hooks.np.count_nonzero(right))
    if left_count == 0 or right_count == 0:
        return 0.0
    overlap = int(hooks.np.count_nonzero(left & right))
    return (2.0 * overlap) / float(left_count + right_count)


def _ability_button_circle(hooks, crop: np.ndarray) -> dict[str, Any]:
    gray = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2GRAY)
    circles = hooks.cv2.HoughCircles(
        gray,
        hooks.cv2.HOUGH_GRADIENT,
        dp=1,
        minDist=12,
        param1=90,
        param2=18,
        minRadius=27,
        maxRadius=38,
    )
    if circles is None:
        return {"circle_verified": False, "circle": None}
    height, width = crop.shape[:2]
    accepted: list[tuple[float, float, float]] = []
    for center_x, center_y, radius in circles[0]:
        if (
            0.39 * width <= center_x <= 0.55 * width
            and 0.35 * height <= center_y <= 0.58 * height
            and 0.39 * height <= radius <= 0.56 * height
        ):
            accepted.append((float(center_x), float(center_y), float(radius)))
    if not accepted:
        return {"circle_verified": False, "circle": None}
    center_x, center_y, radius = min(
        accepted,
        key=lambda item: abs(item[0] - 35.0) + abs(item[1] - 32.0),
    )
    return {
        "circle_verified": True,
        "circle": [
            round(center_x, 1),
            round(center_y, 1),
            round(radius, 1),
        ],
    }


def _ability_button_structure_evidence(
    hooks,
    image: np.ndarray,
    roi: tuple[int, int, int, int],
    references: Sequence[tuple[AbilityButtonTemplate, np.ndarray]],
) -> dict[str, Any]:
    x0, y0, x1, y1 = roi
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return {
            "accepted": False,
            "template_id": None,
            "ink_score": 0.0,
            "ink_threshold": hooks.ABILITY_BUTTON_INK_MATCH_THRESHOLD,
            "ink_pixels": 0,
            "circle_verified": False,
            "circle": None,
        }
    ink = hooks._ability_button_ink_mask(crop)
    scored = [
        (definition, hooks._binary_dice(ink, hooks._ability_button_ink_mask(reference)))
        for definition, reference in references
    ]
    if not scored:
        return {
            "accepted": False,
            "template_id": None,
            "ink_score": 0.0,
            "ink_threshold": hooks.ABILITY_BUTTON_INK_MATCH_THRESHOLD,
            "ink_pixels": int(hooks.np.count_nonzero(ink)),
            "circle_verified": False,
            "circle": None,
        }
    definition, ink_score = max(scored, key=lambda item: item[1])
    circle = hooks._ability_button_circle(crop)
    accepted = bool(
        ink_score >= hooks.ABILITY_BUTTON_INK_MATCH_THRESHOLD
        and circle["circle_verified"]
    )
    return {
        "accepted": accepted,
        "template_id": definition.template_id,
        "ink_score": round(ink_score, 4),
        "ink_threshold": hooks.ABILITY_BUTTON_INK_MATCH_THRESHOLD,
        "ink_pixels": int(hooks.np.count_nonzero(ink)),
        **circle,
    }
