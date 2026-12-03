"""Evaluate confidence and corroborate numeric fields with a second reader."""
from __future__ import annotations

from typing import Any

import numpy as np


def _score(facade, value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return score if facade.math.isfinite(score) and 0.0 <= score <= 1.0 else None


def secondary_number_accepted(facade, second: Any, *, minimum: int = 0, maximum: int | None = None) -> bool:
    if not facade.numeric_crosscheck.crosscheck_enabled() or not isinstance(second, dict):
        return False
    confidence, threshold = facade._score(second.get("confidence")), facade._score(second.get("min_score"))
    value = second.get("value")
    return (second.get("status") == "accepted" and second.get("engine") == "local_rapidocr_numeric"
            and type(value) is int and value >= minimum and (maximum is None or value <= maximum)
            and confidence is not None and threshold is not None
            and confidence >= max(threshold, facade.numeric_crosscheck.second_opinion_min_score()))


def field_confidence_accepted(facade, field: Any, *, primary_threshold: float) -> bool:
    if not isinstance(field, dict) or field.get("abstained") is not False:
        return False
    confidence = facade._score(field.get("confidence"))
    if confidence is None:
        return False
    evidence = field.get("evidence")
    proof = evidence.get("numeric_crosscheck") if isinstance(evidence, dict) else None
    secondary = field.get("source") == "numeric_ocr_secondary" or (
        isinstance(proof, dict) and proof.get("decision") == "secondary_accepted")
    if not secondary:
        return confidence >= primary_threshold
    if not facade.numeric_crosscheck.crosscheck_enabled() or not isinstance(proof, dict):
        return False
    second, primary = proof.get("second"), proof.get("primary")
    minimum, maximum = proof.get("minimum"), proof.get("maximum")
    threshold = facade._score(proof.get("min_score"))
    value = field.get("value")
    if (proof.get("schema_version") != "uma.numeric_ocr_secondary.v1"
            or proof.get("field") not in facade.NUMERIC_FIELDS
            or type(value) is not int or type(minimum) is not int
            or type(maximum) is not int or not minimum <= value <= maximum
            or threshold is None or not isinstance(primary, dict)
            or not facade.secondary_number_accepted(second, minimum=minimum, maximum=maximum)
            or second["value"] != value
            or facade._score(second.get("confidence")) != confidence
            or facade._score(second.get("min_score")) != threshold
            or confidence < max(threshold, facade.numeric_crosscheck.second_opinion_min_score())):
        return False
    primary_score = facade._score(primary.get("confidence"))
    return (primary.get("abstained") is True or type(primary.get("value")) is not int
            or primary_score is None or primary_score < facade.HIGH_CONFIDENCE)


def numeric_field_accepted(facade, field: Any, *, primary_threshold: float) -> bool:
    return (isinstance(field, dict) and type(field.get("value")) is int
            and field["value"] >= 0
            and facade.field_confidence_accepted(field, primary_threshold=primary_threshold))


def supplement_numeric_field(
    facade,
    field: str, image: np.ndarray, primary: dict[str, Any], *,
    numeric_reader: Any = None, site: str = "main_menu_state",
    source_frame_sha256: str | None = None, primary_threshold: float,
) -> dict[str, Any]:
    config, _ = facade._load_assets()
    bounds = config["numeric_fields"][field]
    evidence = primary.get("evidence") if isinstance(primary.get("evidence"), dict) else {}
    roi = list(evidence.get("roi") or config["rois"][field])
    if field in {"speed", "stamina", "power", "guts", "wisdom"}:
        # Same fixed right-aligned stat box: include its existing four-digit
        # left extension, never the adjacent grade or a different field.
        roi[0] = min(roi[0], config["rois"][field][0] - 8)
    primary_summary = {key: facade.copy.deepcopy(primary.get(key)) for key in ("value", "confidence", "abstained")}
    threshold = facade.numeric_crosscheck.second_opinion_min_score()
    metadata = {"field": field, "primary": primary_summary, "second": None,
        "roi": roi, "minimum": bounds["min"], "maximum": bounds["max"],
        "min_score": threshold, "source_frame_sha256": source_frame_sha256}
    if facade.numeric_field_accepted(primary, primary_threshold=primary_threshold):
        if facade.os.environ.get("UMA_NUMERIC_OCR_ARCHIVE_VERBOSE") == "1":
            facade._numeric_archive(site, "primary_accepted", reason="primary_accepted", **metadata)
        return primary
    if not facade.numeric_crosscheck.crosscheck_enabled():
        facade._numeric_archive(site, "primary_retained", reason="crosscheck_disabled", **metadata)
        return primary
    try:
        second = facade.numeric_crosscheck.read_number(facade._crop(image, roi), reader=numeric_reader,
            minimum=bounds["min"], maximum=bounds["max"], prefixes=("",), suffixes=("",))
    except Exception:
        second = {"status": "abstained", "value": None, "confidence": None,
            "engine": "local_rapidocr_numeric", "reason": "secondary_reader_unavailable"}
    metadata["second"] = facade.copy.deepcopy(second)
    result = primary
    decision = "secondary_abstained"
    if isinstance(second, dict) and second.get("status") == "accepted":
        proof = {"schema_version": "uma.numeric_ocr_secondary.v1", "decision": "secondary_accepted", **metadata}
        candidate = {"value": second.get("value"), "confidence": second.get("confidence"),
            "abstained": False, "source": "numeric_ocr_secondary",
            "evidence": {**facade.copy.deepcopy(evidence), "numeric_crosscheck": proof}}
        if facade.numeric_field_accepted(candidate):
            result, decision = candidate, "secondary_accepted"
    reason = second.get("reason") if isinstance(second, dict) else "secondary_invalid"
    if isinstance(second, dict) and second.get("status") == "accepted" and decision != "secondary_accepted":
        reason = "secondary_evidence_invalid"
    facade._numeric_archive(site, decision, reason=reason, **metadata)
    return result
