"""Validate condition reports and evidence before the return tap."""
from __future__ import annotations

from typing import Any


def _validate_condition_report(
    hooks,
    report: Any, details_sha256: str
) -> tuple[dict[str, Any], float]:
    if not isinstance(report, dict):
        raise TypeError("condition report must be a dictionary")
    if report.get("schema_version") != "condition_probe.v1":
        raise ValueError("condition report schema version is invalid")
    if not isinstance(report.get("abstained"), bool):
        raise TypeError("condition report abstained must be a boolean")
    source = report.get("source")
    if not isinstance(source, dict):
        raise TypeError("condition report source must be a dictionary")
    source_sha256 = source.get("sha256")
    if not isinstance(source_sha256, str) or not hooks._SHA256_RE.fullmatch(source_sha256):
        raise ValueError("condition report source sha256 is invalid")
    if source_sha256 != details_sha256:
        raise ValueError("condition report source sha256 does not match details capture")

    page = report.get("page")
    if not isinstance(page, dict):
        raise TypeError("condition report page must be a dictionary")
    if page.get("value") is not None and not isinstance(page.get("value"), str):
        raise TypeError("condition report page value must be a string or null")
    if not isinstance(page.get("abstained"), bool):
        raise TypeError("condition report page abstained must be a boolean")
    confidence = hooks.ConditionProbeExecutor._finite_number(page.get("confidence"), "page confidence")
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("condition report page confidence is out of range")
    if page["abstained"] is False:
        hooks.ConditionProbeExecutor._validate_page_evidence(page.get("evidence"))

    conditions = report.get("conditions")
    if not isinstance(conditions, list):
        raise TypeError("condition report conditions must be a list")
    if report["abstained"] is False:
        if conditions:
            hooks.ConditionProbeExecutor._validate_nonempty_conditions_empty_state(
                report.get("empty_state")
            )
            for condition in conditions:
                hooks.ConditionProbeExecutor._validate_condition_entry(condition, source_sha256)
        else:
            hooks.ConditionProbeExecutor._validate_empty_state(report.get("empty_state"), confidence)
    else:
        if conditions:
            raise ValueError("abstained condition report must not contain conditions")
        hooks.ConditionProbeExecutor._validate_abstained_empty_state(report.get("empty_state"))
    return page, confidence


def _validate_page_evidence(hooks, evidence: Any) -> None:
    if not isinstance(evidence, dict):
        raise TypeError("condition report page evidence must be a dictionary")
    if evidence.get("template_source_sha256") != hooks.ABILITY_DETAILS_SOURCE_SHA256:
        raise ValueError("condition report page template source is invalid")
    threshold = hooks.ConditionProbeExecutor._finite_number(evidence.get("threshold"), "page threshold")
    if threshold != hooks.PAGE_MATCH_THRESHOLD:
        raise ValueError("condition report page threshold is invalid")
    anchors = evidence.get("anchors")
    expected = {
        "title": (220, 45, 500, 91),
        "status_tab": (17, 617, 356, 660),
        "close_button": (215, 1142, 505, 1224),
    }
    if not isinstance(anchors, list) or len(anchors) != len(expected):
        raise ValueError("condition report page anchors are invalid")
    for anchor in anchors:
        if not isinstance(anchor, dict) or anchor.get("name") not in expected:
            raise ValueError("condition report page anchor is invalid")
        if anchor.get("roi") != list(expected[anchor["name"]]):
            raise ValueError("condition report page anchor roi is invalid")
        score = hooks.ConditionProbeExecutor._finite_number(anchor.get("score"), "page anchor score")
        if not 0.0 <= score <= 1.0:
            raise ValueError("condition report page anchor score is out of range")


def _validate_condition_entry(hooks, condition: Any, source_sha256: str) -> None:
    if not isinstance(condition, dict):
        raise TypeError("condition report condition must be a dictionary")
    condition_id = condition.get("condition_id")
    definitions = [
        item
        for item in hooks.DEFAULT_CONDITION_REGISTRY
        if item.condition_id == condition_id
    ]
    if not definitions:
        raise ValueError("condition report condition id is invalid")
    if not any(
        condition.get("display_name") == definition.display_name
        for definition in definitions
    ):
        raise ValueError("condition report condition display name is invalid")
    if not any(
        condition.get("effects") == definition.effects
        for definition in definitions
    ):
        raise ValueError("condition report condition effects are invalid")
    if condition.get("source_sha256") != source_sha256:
        raise ValueError("condition report condition source sha256 is invalid")
    confidence = hooks.ConditionProbeExecutor._finite_number(
        condition.get("confidence"), "condition confidence"
    )
    if not hooks.CONDITION_MATCH_THRESHOLD <= confidence <= 1.0:
        raise ValueError("condition report condition confidence is out of range")
    evidence = condition.get("evidence")
    if not isinstance(evidence, dict):
        raise TypeError("condition report condition evidence must be a dictionary")
    if evidence.get("recognizer") != "frozen_same_source_roi_template":
        raise ValueError("condition report condition recognizer is invalid")
    definitions = [
        definition
        for definition in definitions
        if evidence.get("template_source_sha256") == definition.source_sha256
    ]
    if not definitions:
        raise ValueError("condition report condition template source is invalid")
    definitions = [
        definition
        for definition in definitions
        if evidence.get("template_provenance") == definition.provenance
    ]
    if not definitions:
        raise ValueError("condition report condition provenance is invalid")
    if not any(
        evidence.get("roi") == list(definition.roi)
        for definition in definitions
    ):
        raise ValueError("condition report condition roi is invalid")
    score = hooks.ConditionProbeExecutor._finite_number(evidence.get("template_score"), "condition score")
    threshold = hooks.ConditionProbeExecutor._finite_number(
        evidence.get("threshold"), "condition threshold"
    )
    if not hooks.CONDITION_MATCH_THRESHOLD <= score <= 1.0 or threshold != hooks.CONDITION_MATCH_THRESHOLD:
        raise ValueError("condition report condition evidence is invalid")


def _validate_empty_state(hooks, empty_state: Any, page_confidence: float) -> None:
    if not isinstance(empty_state, dict):
        raise TypeError("condition report empty state must be a dictionary")
    if empty_state.get("value") != "no_conditions" or empty_state.get("abstained") is not False:
        raise ValueError("condition report empty state is invalid")
    confidence = hooks.ConditionProbeExecutor._finite_number(
        empty_state.get("confidence"), "empty state confidence"
    )
    if not hooks.PAGE_MATCH_THRESHOLD <= page_confidence <= 1.0 or not 0.0 <= confidence <= 1.0:
        raise ValueError("condition report empty state confidence is invalid")
    evidence = empty_state.get("evidence")
    if not isinstance(evidence, dict):
        raise TypeError("condition report empty state evidence must be a dictionary")
    if evidence.get("recognizer") != "verified_empty_state_roi_template":
        raise ValueError("condition report empty state recognizer is invalid")
    for key in ("template_asset_sha256", "template_source_sha256"):
        value = evidence.get(key)
        if not isinstance(value, str) or not hooks._SHA256_RE.fullmatch(value):
            raise ValueError("condition report empty state template hash is invalid")
    if not isinstance(evidence.get("template_provenance"), str) or not evidence["template_provenance"]:
        raise ValueError("condition report empty state provenance is invalid")
    roi = evidence.get("roi")
    if (
        not isinstance(roi, list)
        or len(roi) != 4
        or any(isinstance(value, bool) or not isinstance(value, int) for value in roi)
        or roi[0] >= roi[2]
        or roi[1] >= roi[3]
    ):
        raise ValueError("condition report empty state roi is invalid")
    score = hooks.ConditionProbeExecutor._finite_number(evidence.get("template_score"), "empty state score")
    threshold = hooks.ConditionProbeExecutor._finite_number(
        evidence.get("threshold"), "empty state threshold"
    )
    if not 0.0 <= score <= 1.0 or not hooks.PAGE_MATCH_THRESHOLD <= threshold <= 1.0:
        raise ValueError("condition report empty state evidence is invalid")


def _validate_nonempty_conditions_empty_state(hooks, empty_state: Any) -> None:
    if (
        not isinstance(empty_state, dict)
        or empty_state.get("value") is not None
        or empty_state.get("abstained") is not True
        or not isinstance(empty_state.get("evidence"), dict)
    ):
        raise ValueError("condition report nonempty conditions empty state is invalid")
    confidence = hooks.ConditionProbeExecutor._finite_number(
        empty_state.get("confidence"), "empty state confidence"
    )
    if confidence != 0.0:
        raise ValueError("condition report nonempty conditions empty state confidence is invalid")


def _validate_abstained_empty_state(hooks, empty_state: Any) -> None:
    hooks.ConditionProbeExecutor._validate_nonempty_conditions_empty_state(empty_state)


def _finite_number(hooks, value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"condition report {name} must be numeric")
    number = float(value)
    if not hooks.math.isfinite(number):
        raise ValueError(f"condition report {name} must be finite")
    return number
