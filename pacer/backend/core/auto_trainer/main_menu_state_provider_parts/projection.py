"""Normalize menu fields and project the state context and navigation report."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.main_menu_state_provider import (
        Any,
        Path,
        np,
    )


def _build_report(
    hooks,
    *,
    source_path: Path,
    png_bytes: bytes,
    actual_sha256: str,
    observation: dict[str, Any],
    turn_index: int,
    scenario: str | None,
    tracker_observation: dict[str, Any] | None,
    consensus: dict[str, Any] | None,
) -> dict[str, Any]:
    analyzer = {
        "version": observation.get("version"),
        "warnings": hooks.copy.deepcopy(observation.get("warnings", [])),
        "errors": hooks.copy.deepcopy(observation.get("errors", [])),
        "fields": hooks._normalized_fields(observation.get("fields", {})),
    }
    source_observation = observation.get("source", {})
    source = {
        "path": str(source_path),
        "sha256": actual_sha256,
        "byte_size": len(png_bytes),
        "size": hooks.copy.deepcopy(source_observation.get("size")),
        "canonical_size": hooks.copy.deepcopy(observation.get("canonical_size")),
        "normalization": hooks.copy.deepcopy(observation.get("normalization")),
    }
    numeric_complete = (observation.get("numeric_state_complete", observation.get("valid_for_training")) is True
                        and hooks._numeric_fields_complete(analyzer["fields"]))
    image = (hooks.cv2.imdecode(hooks.np.frombuffer(png_bytes, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
             if scenario == "larc" and not numeric_complete else None)
    navigation = hooks.main_menu_navigation_check(
        {**analyzer, "numeric_state_complete": numeric_complete}, image, scenario=scenario,
    )
    executable = navigation["accepted"]
    if executable and not numeric_complete:
        analyzer["warnings"].append("current_stats_deferred_to_training_page")
    report: dict[str, hooks.Any] = {
        "schema_version": hooks.SCHEMA_VERSION,
        "valid_for_training": executable,
        "numeric_state_complete": numeric_complete,
        "source": source,
        "analyzer": analyzer,
        "state_context": (
            hooks._project_state_context(analyzer["fields"], turn_index, scenario)
            if executable
            else None
        ),
        "persistence": {
            "mode": "atomic_replace",
            "parent_directory_fsync": "best_effort",
        },
    }
    if tracker_observation is not None:
        report["tracker"] = hooks.copy.deepcopy(tracker_observation)
    if consensus is not None:
        report["consensus"] = hooks.copy.deepcopy(consensus)
    return report


def main_menu_navigation_check(
    hooks,
    observation: dict[str, Any], image: np.ndarray | None, *, scenario: str | None,
) -> dict[str, Any]:
    """Share the existing entry-only allowance, not a training-action gate.

    A complete analyzer result keeps its normal meaning. On L'Arc only, unread
    stats may instead be obtained on the training page; screen, remaining turns,
    vitality and ready controls are still required on this same frame. This
    helper neither reads another frame nor fills in missing numbers.
    """
    numeric_complete = observation.get("numeric_state_complete", observation.get("valid_for_training")) is True
    result: dict[str, hooks.Any] = {
        "accepted": numeric_complete,
        "numeric_state_complete": numeric_complete,
        "reason": "main_menu_numeric_complete" if numeric_complete else "main_menu_fields_unverified",
        "field_failures": {},
    }
    if numeric_complete:
        return result
    fields = observation.get("fields", {})
    if not isinstance(fields, dict):
        fields = {}
    for name in hooks.REQUIRED_FOR_NUMERIC_STATE:
        field = fields.get(name)
        if not isinstance(field, dict):
            result["field_failures"][name] = "missing_field"
        elif field.get("abstained", True):
            evidence = field.get("evidence")
            result["field_failures"][name] = (
                evidence.get("rejection_reason", "abstained")
                if isinstance(evidence, dict) else "abstained"
            )
        elif not hooks._field_is_high_confidence(field):
            result["field_failures"][name] = "low_or_invalid_confidence"
    screen = fields.get("screen")
    if not isinstance(screen, dict) or screen.get("value") != "main_menu":
        result["field_failures"]["screen"] = "not_main_menu"
    if scenario != "larc":
        return result
    if observation.get("errors"):
        result.update(reason="main_menu_analysis_errors", errors=list(observation["errors"]))
        return result
    if not hooks._is_valid_for_training(fields):
        result["reason"] = "main_menu_navigation_fields_unverified"
        return result
    from core.auto_trainer.safe_advance import SafeAdvanceExecutor
    if image is not None and image.shape[1::-1] not in hooks.SUPPORTED_SIZES:
        image = hooks._normalize_main_menu_image(image)
    if not SafeAdvanceExecutor._career_home_controls_ready(image):
        result["reason"] = "main_menu_controls_not_ready"
        return result
    result.update(accepted=True, reason="current_stats_deferred_to_training_page")
    return result


def _normalized_fields(hooks, fields: Any) -> dict[str, Any]:
    if not isinstance(fields, dict):
        return {}
    normalized = hooks.copy.deepcopy(fields)
    for name, field in normalized.items():
        if not isinstance(field, dict):
            continue
        confidence = hooks._normalize_confidence(field.get("confidence"))
        if confidence is not None:
            field["confidence"] = confidence
            if name == "target_text":
                hooks._normalize_target_field(field)
            continue
        rejected = field.get("confidence")
        evidence = field.get("evidence")
        if not isinstance(evidence, dict):
            evidence = {}
        evidence["provider_rejection_reason"] = "invalid_confidence"
        evidence["provider_rejected_confidence"] = hooks._confidence_label(rejected)
        field.update(
            {
                "value": None,
                "confidence": 0.0,
                "abstained": True,
                "evidence": evidence,
            }
        )
    return normalized


def _normalize_target_field(hooks, field: dict[str, Any]) -> None:
    value = field.get("value")
    if field.get("abstained", True):
        rejection_reason = "target_abstained"
    elif float(field["confidence"]) < hooks.HIGH_CONFIDENCE:
        rejection_reason = "target_not_high_confidence"
    elif not hooks._json_safe_target_string(value):
        rejection_reason = "invalid_target_value"
    else:
        return

    evidence = field.get("evidence")
    if not isinstance(evidence, dict):
        evidence = {}
    evidence["provider_target_status"] = "unknown"
    evidence["provider_rejection_reason"] = rejection_reason
    if rejection_reason == "invalid_target_value":
        evidence["provider_rejected_value_type"] = type(value).__name__
    field.update(
        {
            "value": None,
            "confidence": 0.0,
            "abstained": True,
            "evidence": evidence,
        }
    )


def _json_safe_target_string(hooks, value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        hooks.json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        return False
    return True


def _confidence_is_valid(hooks, value: Any) -> bool:
    return hooks._normalize_confidence(value) is not None


def _normalize_confidence(hooks, value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not hooks.math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        return None
    return confidence


def _confidence_label(hooks, value: Any) -> str:
    if isinstance(value, float) and hooks.math.isnan(value):
        return "nan"
    if value == float("inf"):
        return "+inf"
    if value == float("-inf"):
        return "-inf"
    return "out_of_range"


def _project_state_context(
    hooks,
    fields: dict[str, Any], turn_index: int, scenario: str | None
) -> dict[str, Any]:
    target_field = fields.get("target_text")
    target_text = hooks._verified_target_text(target_field)
    target_id = hooks.TARGET_IDS.get(target_text) if scenario == "grand_masters" else None
    fragments = hooks._optional_value(fields.get("fragments"))
    vitality = hooks._vitality_percent(fields.get("vitality"))
    metadata = {
        "turn": hooks._runner_field_metadata(turn_index),
        "turn_index": hooks._runner_field_metadata(turn_index),
        "remaining_turns": hooks._field_metadata(fields["remaining_turns"]),
        "target_text": hooks._target_field_metadata(target_field),
        "target_id": {
            "value": target_id,
            "source": "verified_target_mapping",
            "confidence": hooks._target_confidence(target_field, target_text),
            "abstained": target_text is None,
            "evidence": {
                "visible_target_text": hooks._optional_value(target_field),
                "provider_target_status": "verified" if target_text else "unknown",
            },
        },
        "vitality": hooks._field_metadata(fields.get("vitality")),
        "mood": hooks._field_metadata(fields.get("mood")),
        "fragments": hooks._field_metadata(fields.get("fragments")),
    }
    for name in hooks.STAT_FIELDS:
        field = fields.get(name)
        metadata[name] = hooks._field_metadata(field)
        value = metadata[name]["value"]
        if not hooks._field_is_high_confidence(field) or type(value) is not int or value < 0:
            metadata[name].update(value=None, abstained=True)
    scenario_state = {
        "scenario": scenario,
        "mood": hooks._mood_value(fields.get("mood")),
        "mood_risk": hooks._mood_risk(fields.get("mood")),
    }
    if scenario == "grand_masters":
        scenario_state.update(fragment_count=fragments, fragment_state=hooks._fragment_state(fragments))
    else:
        metadata.pop("fragments")
        metadata["target_id"].update(source="scenario_mapping_not_applied", confidence=0.0, abstained=True)

    return {
        "turn": turn_index,
        "turn_index": turn_index,
        "remaining_turns": fields["remaining_turns"]["value"],
        "target_text": target_text,
        "target_id": target_id,
        "vitality": vitality,
        "current_stats": {name: metadata[name]["value"] for name in hooks.STAT_FIELDS},
        "scenario_state": scenario_state,
        "condition_snapshot": {
            "visible_condition_signature": None,
            "suspected_negative": False,
        },
        "field_metadata": metadata,
    }


def _verified_target_text(hooks, field: dict[str, Any] | None) -> str | None:
    value = hooks._optional_value(field)
    if (
        not isinstance(value, str)
        or not hooks._confidence_is_valid(field.get("confidence") if field else None)
        or float(field["confidence"]) < hooks.HIGH_CONFIDENCE
        or value not in hooks.TARGET_IDS
    ):
        return None
    return value


def _target_field_metadata(hooks, field: dict[str, Any] | None) -> dict[str, Any]:
    metadata = hooks._field_metadata(field)
    if hooks._verified_target_text(field) is None:
        metadata["value"] = None
        metadata["abstained"] = True
    return metadata


def _target_confidence(field: dict[str, Any] | None, target_text: str | None) -> float:
    if target_text is None or not field:
        return 0.0
    return field.get("confidence", 0.0)


def _field_metadata(hooks, field: dict[str, Any] | None) -> dict[str, Any]:
    field = field or {}
    return {
        "value": hooks.copy.deepcopy(field.get("value")),
        "confidence": field.get("confidence", 0.0),
        "abstained": bool(field.get("abstained", True)),
        "source": "numeric_ocr_secondary" if field.get("source") == "numeric_ocr_secondary" else "pixel_analyzer",
        "evidence": hooks.copy.deepcopy(field.get("evidence", {})),
    }


def _runner_field_metadata(turn_index: int) -> dict[str, Any]:
    return {
        "value": turn_index,
        "confidence": 1.0,
        "abstained": False,
        "source": "runner_monotonic_index",
        "evidence": {"runner_turn_index": turn_index},
    }


def _optional_value(hooks, field: dict[str, Any] | None) -> Any:
    if (
        not field
        or field.get("abstained", True)
        or not hooks._confidence_is_valid(field.get("confidence"))
    ):
        return None
    return field.get("value")


def _mood_value(hooks, field: dict[str, Any] | None) -> str:
    value = hooks._optional_value(field)
    return value if isinstance(value, str) and value else "unknown"


def _mood_risk(hooks, field: dict[str, Any] | None) -> str | None:
    return None if hooks._mood_value(field) != "unknown" else "mood_unknown"


def _vitality_percent(hooks, field: dict[str, Any] | None) -> float | None:
    value = hooks._optional_value(field)
    if not isinstance(value, dict):
        return None
    percent = value.get("percent")
    return percent if isinstance(percent, (int, float)) and not isinstance(percent, bool) else None


def _fragment_state(fragment_count: Any) -> str:
    if not isinstance(fragment_count, int) or isinstance(fragment_count, bool):
        return "unknown"
    if fragment_count == 8:
        return "full"
    if 0 <= fragment_count <= 7:
        return "available"
    return "unknown"
