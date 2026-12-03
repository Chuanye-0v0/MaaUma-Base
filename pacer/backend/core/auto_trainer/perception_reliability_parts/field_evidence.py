"""Validate and project individual training field observations."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.perception_reliability import (
        DecisionFieldObservation,
        FieldObservation,
        FieldStatus,
        GateAuthorizationRegistry,
        JsonScalar,
    )


def _is_sha256(hooks, value: object) -> bool:
    return type(value) is str and hooks._SHA_PATTERN.fullmatch(value) is not None


def _is_token(hooks, value: object) -> bool:
    return (
        type(value) is str
        and bool(value)
        and hooks._TOKEN_PATTERN.fullmatch(value) is not None
    )


def _is_json_scalar(hooks, value: object) -> bool:
    if value is None:
        return True
    if type(value) in {str, int, bool}:
        return type(value) is not str or bool(value)
    return type(value) is float and hooks.math.isfinite(value)


def _has_exact_string_keys(
    value: object,
    expected: frozenset[str],
) -> bool:
    return bool(
        type(value) is dict
        and len(value) == len(expected)
        and all(type(key) is str for key in value)
        and frozenset(value) == expected
    )


def _closed_reasons(hooks, value: object) -> tuple[str, ...] | None:
    if type(value) is not list:
        return None
    reasons: list[str] = []
    for item in value:
        if not hooks._is_token(item) or item in reasons:
            return None
        reasons.append(item)
    return tuple(reasons)


def _expected_value_type(hooks, path: object) -> str | None:
    if type(path) is not str:
        return None
    parts = path.split(".", 2)
    if (
        len(parts) != 3
        or parts[0] != "training"
        or parts[1] not in hooks.TRAINING_TABS
    ):
        return None
    field = parts[2]
    fixed = {
        "failure_rate": "integer",
        "vitality_delta": "number",
        "support.visible_count": "integer",
        "support.effective_count": "integer",
        "support.hint_count": "integer",
        "fragment.count": "integer",
        "fragment.color": "string",
        "fragment.kind": "string",
    }
    if field in fixed:
        return fixed[field]
    if field.startswith("training_gain."):
        stat = field.removeprefix("training_gain.")
        return "integer" if stat in {*hooks.TRAINING_TABS, "skill_pt"} else None
    match = hooks._SLOT_FIELD_PATTERN.fullmatch(field)
    if match is None:
        return None
    return {
        "identity": "string",
        "hint": "boolean",
        "bond_band": "string",
    }[match.group(1)]


def _value_matches_type(hooks, value: object, value_type: str) -> bool:
    if value_type == "integer":
        return type(value) is int
    if value_type == "number":
        return type(value) is int or (
            type(value) is float and hooks.math.isfinite(value)
        )
    if value_type == "string":
        return type(value) is str and bool(value)
    if value_type == "boolean":
        return type(value) is bool
    return False


def _json_object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _new_field_observation(
    hooks,
    *,
    path: str,
    status: FieldStatus,
    value: JsonScalar,
    turn_id: str,
    source_frame_sha256: str,
    evidence_schema: str,
    gate_id: str,
    reasons: tuple[str, ...],
) -> FieldObservation:
    instance = object.__new__(hooks.FieldObservation)
    for name, item in (
        ("path", path),
        ("status", status),
        ("value", value),
        ("turn_id", turn_id),
        ("source_frame_sha256", source_frame_sha256),
        ("evidence_schema", evidence_schema),
        ("gate_id", gate_id),
        ("reasons", reasons),
    ):
        object.__setattr__(instance, name, item)
    return instance


def _unknown_field(
    hooks,
    *,
    path: object,
    turn_id: object,
    source_frame_sha256: object,
    reason: object,
) -> FieldObservation:
    return hooks._new_field_observation(
        path=path if hooks._is_token(path) else "unknown.field",
        status="unknown",
        value=None,
        turn_id=turn_id if hooks._is_token(turn_id) else "unknown-turn",
        source_frame_sha256=(
            source_frame_sha256
            if hooks._is_sha256(source_frame_sha256)
            else "0" * 64
        ),
        evidence_schema=hooks.FIELD_EVIDENCE_SCHEMA,
        gate_id=hooks.NO_GATE_ID,
        reasons=(reason if hooks._is_token(reason) else "field_invalid",),
    )


def _parse_field_observation(
    hooks,
    value: object,
    *,
    expected_path: str,
    expected_turn_id: str,
    expected_source_frame_sha256: str,
    gate_registry: GateAuthorizationRegistry,
) -> FieldObservation:
    unknown = lambda reason: hooks._unknown_field(
        path=expected_path,
        turn_id=expected_turn_id,
        source_frame_sha256=expected_source_frame_sha256,
        reason=reason,
    )
    if hooks._expected_value_type(expected_path) is None:
        return unknown("field_path_not_allowed")
    if not hooks._has_exact_string_keys(value, hooks._FIELD_KEYS):
        return unknown("field_schema_invalid")
    if type(value.get("path")) is not str or value["path"] != expected_path:
        return unknown("field_path_mismatch")
    if (
        type(value.get("turn_id")) is not str
        or value["turn_id"] != expected_turn_id
    ):
        return unknown("field_turn_mismatch")
    if (
        type(value.get("source_frame_sha256")) is not str
        or value["source_frame_sha256"] != expected_source_frame_sha256
        or not hooks._is_sha256(value["source_frame_sha256"])
    ):
        return unknown("field_source_frame_mismatch")
    status = value.get("status")
    if (
        type(status) is not str
        or status not in {"decision_safe", "shadow", "unknown"}
    ):
        return unknown("field_status_invalid")
    if not hooks._is_token(value.get("evidence_schema")):
        return unknown("field_evidence_schema_invalid")
    if not hooks._is_token(value.get("gate_id")):
        return unknown("field_gate_id_invalid")
    reasons = hooks._closed_reasons(value.get("reasons"))
    if reasons is None:
        return unknown("field_reasons_invalid")
    raw_value = value.get("value")

    if status == "decision_safe":
        if reasons or raw_value is None:
            return unknown("decision_safe_contract_invalid")
        if not gate_registry.authorizes(
            expected_path,
            gate_id=value["gate_id"],
            evidence_schema=value["evidence_schema"],
            value=raw_value,
        ):
            return unknown("field_gate_unauthorized")
        stored_value = raw_value
    elif status == "shadow":
        if (
            not reasons
            or raw_value is None
            or not gate_registry.recognizes(
                expected_path,
                gate_id=value["gate_id"],
                evidence_schema=value["evidence_schema"],
                value=raw_value,
            )
        ):
            return unknown("shadow_contract_invalid")
        stored_value = raw_value
    else:
        if (
            not reasons
            or raw_value is not None
            or not gate_registry.recognizes_contract(
                expected_path,
                gate_id=value["gate_id"],
                evidence_schema=value["evidence_schema"],
            )
        ):
            return unknown("unknown_contract_invalid")
        stored_value = None

    return hooks._new_field_observation(
        path=value["path"],
        status=status,
        value=stored_value,
        turn_id=value["turn_id"],
        source_frame_sha256=value["source_frame_sha256"],
        evidence_schema=value["evidence_schema"],
        gate_id=value["gate_id"],
        reasons=reasons,
    )


def _decision_field(hooks, observation: FieldObservation) -> DecisionFieldObservation:
    instance = object.__new__(hooks.DecisionFieldObservation)
    for name, value in (
        ("path", observation.path),
        ("status", observation.status),
        (
            "decision_value",
            observation.value
            if observation.status == "decision_safe"
            else None,
        ),
        ("turn_id", observation.turn_id),
        ("source_frame_sha256", observation.source_frame_sha256),
        ("evidence_schema", observation.evidence_schema),
        ("gate_id", observation.gate_id),
        ("reasons", observation.reasons),
    ):
        object.__setattr__(instance, name, value)
    return instance
