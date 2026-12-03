"""Recognize the details page and classify the trainee conditions."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..condition_probe import ConditionTemplate


def analyze_condition_details(
    hooks,
    png_bytes: bytes,
    *,
    registry: Sequence[ConditionTemplate] | None = None,
) -> dict[str, Any]:
    """Recognize only registered conditions on a verified details/status page."""
    source_sha256 = hooks.hashlib.sha256(png_bytes).hexdigest()
    result = hooks._new_result(source_sha256)
    image = hooks._decode_png(png_bytes)
    if image is None:
        result["errors"].append("decode_failed")
        return result

    height, width = image.shape[:2]
    result["source"]["size"] = [width, height]
    if (width, height) not in hooks.SUPPORTED_SIZES:
        result["errors"].append("unsupported_layout")
        return result

    canonical = hooks._to_canonical(image, width, height)
    result["normalization"] = {
        "canonical_size": list(hooks.CANONICAL_SIZE),
        "source_size": [width, height],
        "mode": "native" if (width, height) == hooks.CANONICAL_SIZE else "controlled_downscale",
    }
    template = hooks._load_verified_template(
        hooks.CHUBBY_TENDENCY.template_path, hooks.CHUBBY_TENDENCY.source_sha256
    )
    if template is None:
        result["errors"].append("template_provenance_invalid")
        return result

    page = hooks._analyze_details_page(canonical, template)
    result["page"] = page
    if page["abstained"]:
        result["warnings"].append("ability_details_page_unverified")
        return result

    conditions = hooks._match_registered_conditions(
        canonical,
        template,
        registry if registry is not None else hooks.DEFAULT_CONDITION_REGISTRY,
        source_sha256,
    )
    result["conditions"] = conditions
    if conditions:
        result["abstained"] = False
        return result

    empty_state = hooks._match_empty_state(canonical)
    result["empty_state"] = empty_state
    if not empty_state["abstained"]:
        result["abstained"] = False
        return result

    result["warnings"].append("unknown_or_uncovered_condition")
    return result


def analyze_condition_details_file(
    hooks,
    image_path: str | Path,
    *,
    registry: Sequence[ConditionTemplate] | None = None,
) -> dict[str, Any]:
    """Load an offline PNG and return the fail-closed condition report."""
    path = hooks.Path(image_path)
    try:
        return hooks.analyze_condition_details(path.read_bytes(), registry=registry)
    except OSError:
        result = hooks._new_result(None)
        result["errors"].append("image_read_failed")
        return result


def _new_result(hooks, source_sha256: str | None) -> dict[str, Any]:
    return {
        "schema_version": "condition_probe.v1",
        "source": {"sha256": source_sha256, "size": None},
        "normalization": None,
        "page": hooks._abstained_field(),
        "empty_state": hooks._abstained_field(),
        "conditions": [],
        "abstained": True,
        "warnings": [],
        "errors": [],
    }


def _abstained_field(evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"value": None, "confidence": 0.0, "abstained": True, "evidence": evidence or {}}


def _field(value: str, confidence: float, evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "value": value,
        "confidence": round(float(confidence), 4),
        "abstained": False,
        "evidence": evidence,
    }


def _analyze_details_page(hooks, image: np.ndarray, template: np.ndarray) -> dict[str, Any]:
    anchors = {
        "title": (220, 45, 500, 91),
        "status_tab": (17, 617, 356, 660),
        "close_button": (215, 1142, 505, 1224),
    }
    scores = {name: hooks._roi_score(image, template, roi) for name, roi in anchors.items()}
    confidence = min(scores.values()) if scores else 0.0
    evidence = {
        "template_source_sha256": hooks.ABILITY_DETAILS_SOURCE_SHA256,
        "anchors": [
            {"name": name, "roi": list(roi), "score": round(scores[name], 4)}
            for name, roi in anchors.items()
        ],
        "threshold": hooks.PAGE_MATCH_THRESHOLD,
    }
    if confidence < hooks.PAGE_MATCH_THRESHOLD:
        return hooks._abstained_field(evidence)
    return hooks._field("ability_details", confidence, evidence)


def _match_empty_state(hooks, image: np.ndarray) -> dict[str, Any]:
    loaded = hooks._load_empty_state_template()
    if loaded is None:
        return hooks._abstained_field({"reason": "template_manifest_invalid"})
    definition, threshold = loaded
    template = hooks._load_verified_roi_template(
        definition.template_path,
        definition.template_sha256,
        definition.roi,
    )
    if template is None:
        return hooks._abstained_field(
            {
                "reason": "template_provenance_invalid",
                "template_source_sha256": definition.source_sha256,
                "template_provenance": definition.provenance,
            }
        )
    score = hooks._roi_template_score(image, template, definition.roi)
    evidence = {
        "recognizer": "verified_empty_state_roi_template",
        "template_asset_sha256": definition.template_sha256,
        "template_source_sha256": definition.source_sha256,
        "template_provenance": definition.provenance,
        "roi": list(definition.roi),
        "template_score": round(score, 4),
        "threshold": threshold,
    }
    if score < threshold:
        hint = hooks._load_hint_card_template()
        if (
            hint is not None
            and hooks._blank_region_verified(image, hooks.BLANK_CONDITIONS_SECOND_ROW_ROI)
            and hooks._blank_region_verified(image, definition.roi)
        ):
            hint_template, hint_roi, hint_threshold = hint
            hint_score = hooks._roi_template_score(image, hint_template, hint_roi)
            if hint_score >= hint_threshold:
                blank_evidence = dict(evidence)
                blank_evidence["blank_fallback"] = True
                blank_evidence["blank_threshold"] = hooks.BLANK_EMPTY_STATE_THRESHOLD
                blank_evidence["hint_card_roi"] = list(hint_roi)
                blank_evidence["hint_card_score"] = round(hint_score, 4)
                blank_evidence["template_score"] = 1.0
                blank_evidence["threshold"] = hooks.BLANK_EMPTY_STATE_THRESHOLD
                return hooks._field(definition.value, 1.0, blank_evidence)
        return hooks._abstained_field(evidence)
    return hooks._field(definition.value, score, evidence)


def _blank_region_verified(hooks, image: np.ndarray, roi: tuple[int, int, int, int]) -> bool:
    """Return whether an ROI is uniformly near-white with no visible edges."""

    x0, y0, x1, y1 = roi
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0:
        return False
    patch = image[y0:y1, x0:x1]
    if patch.size == 0:
        return False
    gray = hooks.cv2.cvtColor(patch, hooks.cv2.COLOR_BGR2GRAY)
    if float(gray.std()) >= hooks._BLANK_REGION_STD_LIMIT:
        return False
    edge_x = hooks.cv2.Sobel(gray, hooks.cv2.CV_64F, 1, 0, ksize=3)
    edge_y = hooks.cv2.Sobel(gray, hooks.cv2.CV_64F, 0, 1, ksize=3)
    edge = hooks.np.hypot(edge_x, edge_y)
    if float((edge > 30).mean()) >= hooks._BLANK_REGION_EDGE_LIMIT:
        return False
    return True


def _match_registered_conditions(
    hooks,
    image: np.ndarray,
    template: np.ndarray,
    registry: Sequence[ConditionTemplate],
    source_sha256: str,
) -> list[dict[str, Any]]:
    conditions: list[dict[str, Any]] = []
    for definition in registry:
        condition_template = hooks._load_verified_template(
            definition.template_path, definition.source_sha256
        )
        if condition_template is None:
            continue
        score = hooks._roi_score(image, condition_template, definition.roi)
        if score < hooks.CONDITION_MATCH_THRESHOLD:
            continue
        conditions.append(
            {
                "condition_id": definition.condition_id,
                "display_name": definition.display_name,
                "effects": dict(definition.effects),
                "confidence": round(score, 4),
                "evidence": {
                    "recognizer": "frozen_same_source_roi_template",
                    "template_source_sha256": definition.source_sha256,
                    "template_provenance": definition.provenance,
                    "roi": list(definition.roi),
                    "template_score": round(score, 4),
                    "threshold": hooks.CONDITION_MATCH_THRESHOLD,
                },
                "source_sha256": source_sha256,
            }
        )
    return conditions
