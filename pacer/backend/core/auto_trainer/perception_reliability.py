"""Fail-closed projection of untrusted perception data.

The security boundary is untrusted structured data plus the public production
loaders below. Arbitrary Python code already executing in this process is
trusted code and is outside this module's threat model; strategy APIs must
accept :class:`PerceptionDecisionView`, never the full bundle or audit view.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Mapping

from core.auto_trainer.career_supervisor_turn import TurnAuthorityBundle

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.perception_reliability_parts import (
    gate_registry as _gate_registry,
    field_evidence as _field_evidence,
    bundle as _bundle,
)

_hooks = _ModuleHooks(globals())


BUNDLE_SCHEMA_VERSION = "uma.perception_reliability_bundle.v1"
GATE_AUTHORIZATION_SCHEMA_VERSION = "uma.perception_gate_authorizations.v1"
FIELD_EVIDENCE_SCHEMA = "uma.perception_reliability.synthetic.v1"
NO_GATE_ID = "no-production-gate"
TRAINING_TABS = ("speed", "stamina", "power", "guts", "wisdom")
TRUSTED_GATE_MANIFEST_ID = "perception-gates-20260810-v1"
TRUSTED_GATE_MANIFEST_SHA256 = (
    "451d48629ca02f8a20e612f3287ba004cfc83a89f518cc5e74f69e3a87d95eaa"
)
TRUSTED_GATE_MANIFEST_RELATIVE_PATH = Path(
    "config/perception_gate_authorizations.json"
)

_FIELD_KEYS = frozenset(
    {
        "path",
        "status",
        "value",
        "turn_id",
        "source_frame_sha256",
        "evidence_schema",
        "gate_id",
        "reasons",
    }
)
_BUNDLE_KEYS = frozenset(
    {
        "schema_version",
        "run_session_id",
        "generation",
        "global_action_turn",
        "turn_id",
        "authority_bundle_sha256",
        "training_packet_sha256",
        "gate_manifest_id",
        "gate_manifest_sha256",
        "training",
    }
)
_TAB_KEYS = frozenset({"source_frame_sha256", "fields"})
_GATE_REGISTRY_KEYS = frozenset(
    {"schema_version", "manifest_id", "authorizations"}
)
_GATE_ENTRY_KEYS = frozenset(
    {"gate_id", "evidence_schema", "value_type", "verdict"}
)
_SHA_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_PATTERN = re.compile(r"^[a-z0-9_.-]+$")
_SLOT_FIELD_PATTERN = re.compile(
    r"^support\.(identity|hint|bond_band)\.([0-5])$"
)
_MAX_GATE_MANIFEST_BYTES = 1_000_000

JsonScalar = str | int | float | bool | None
FieldStatus = Literal["decision_safe", "shadow", "unknown"]


def _is_sha256(value: object) -> bool:
    return _field_evidence._is_sha256(_hooks, value)


def _is_token(value: object) -> bool:
    return _field_evidence._is_token(_hooks, value)


def _is_json_scalar(value: object) -> bool:
    return _field_evidence._is_json_scalar(_hooks, value)


def _has_exact_string_keys(
    value: object,
    expected: frozenset[str],
) -> bool:
    return _field_evidence._has_exact_string_keys(value, expected)


def _closed_reasons(value: object) -> tuple[str, ...] | None:
    return _field_evidence._closed_reasons(_hooks, value)


def _expected_value_type(path: object) -> str | None:
    return _field_evidence._expected_value_type(_hooks, path)


def _value_matches_type(value: object, value_type: str) -> bool:
    return _field_evidence._value_matches_type(_hooks, value, value_type)


def _json_object_without_duplicates(pairs):
    return _field_evidence._json_object_without_duplicates(pairs)


@dataclass(frozen=True)
class _GateAuthorization:
    gate_id: str
    evidence_schema: str
    value_type: str
    verdict: str


@dataclass(frozen=True, init=False)
class GateAuthorizationRegistry:
    manifest_id: str
    manifest_sha256: str
    is_valid: bool
    is_production_trusted: bool
    errors: tuple[str, ...]
    __authorizations: Mapping[str, _GateAuthorization]

    def _entry(self, path: object) -> _GateAuthorization | None:
        if not self.is_valid or type(path) is not str:
            return None
        return self.__authorizations.get(path)

    def recognizes_contract(
        self,
        path: object,
        *,
        gate_id: object,
        evidence_schema: object,
    ) -> bool:
        entry = self._entry(path)
        return bool(
            entry is not None
            and type(gate_id) is str
            and gate_id == entry.gate_id
            and type(evidence_schema) is str
            and evidence_schema == entry.evidence_schema
        )

    def recognizes(
        self,
        path: object,
        *,
        gate_id: object,
        evidence_schema: object,
        value: object,
    ) -> bool:
        entry = self._entry(path)
        return bool(
            self.recognizes_contract(
                path,
                gate_id=gate_id,
                evidence_schema=evidence_schema,
            )
            and entry is not None
            and _value_matches_type(value, entry.value_type)
        )

    def authorizes(
        self,
        path: object,
        *,
        gate_id: object,
        evidence_schema: object,
        value: object,
    ) -> bool:
        entry = self._entry(path)
        return bool(
            entry is not None
            and entry.verdict == "decision_safe"
            and self.recognizes(
                path,
                gate_id=gate_id,
                evidence_schema=evidence_schema,
                value=value,
            )
        )


def _new_gate_registry(
    *,
    manifest_id: str,
    manifest_sha256: str,
    is_valid: bool,
    is_production_trusted: bool,
    errors: tuple[str, ...],
    authorizations: Mapping[str, _GateAuthorization],
) -> GateAuthorizationRegistry:
    return _gate_registry._new_gate_registry(
        _hooks, manifest_id=manifest_id, manifest_sha256=manifest_sha256, is_valid=is_valid,
        is_production_trusted=is_production_trusted, errors=errors, authorizations=authorizations,
    )


def _invalid_gate_registry(
    reason: str,
    *,
    manifest_id: object,
    manifest_sha256: object,
) -> GateAuthorizationRegistry:
    return _gate_registry._invalid_gate_registry(
        _hooks, reason, manifest_id=manifest_id, manifest_sha256=manifest_sha256,
    )


def _load_gate_authorization_registry_from_pinned_bytes(
    manifest_bytes: object,
    *,
    expected_manifest_id: str,
    expected_manifest_sha256: str,
    production_trusted: bool,
) -> GateAuthorizationRegistry:
    """Load a frozen gate manifest only after verifying its actual bytes."""
    return _gate_registry._load_gate_authorization_registry_from_pinned_bytes(
        _hooks, manifest_bytes, expected_manifest_id=expected_manifest_id,
        expected_manifest_sha256=expected_manifest_sha256, production_trusted=production_trusted,
    )


def load_trusted_gate_authorization_registry(
    manifest_bytes: object,
) -> GateAuthorizationRegistry:
    """Load bytes against the immutable production trust anchor."""
    return _gate_registry.load_trusted_gate_authorization_registry(_hooks, manifest_bytes)


def load_trusted_gate_authorization_registry_from_workspace(
    workspace_root: object,
) -> GateAuthorizationRegistry:
    return _gate_registry.load_trusted_gate_authorization_registry_from_workspace(
        _hooks, workspace_root,
    )


@dataclass(frozen=True, init=False)
class FieldObservation:
    path: str
    status: FieldStatus
    value: JsonScalar
    turn_id: str
    source_frame_sha256: str
    evidence_schema: str
    gate_id: str
    reasons: tuple[str, ...]


def _new_field_observation(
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
    return _field_evidence._new_field_observation(
        _hooks, path=path, status=status, value=value, turn_id=turn_id,
        source_frame_sha256=source_frame_sha256, evidence_schema=evidence_schema, gate_id=gate_id,
        reasons=reasons,
    )


def _unknown_field(
    *,
    path: object,
    turn_id: object,
    source_frame_sha256: object,
    reason: object,
) -> FieldObservation:
    return _field_evidence._unknown_field(
        _hooks, path=path, turn_id=turn_id, source_frame_sha256=source_frame_sha256, reason=reason,
    )


def _parse_field_observation(
    value: object,
    *,
    expected_path: str,
    expected_turn_id: str,
    expected_source_frame_sha256: str,
    gate_registry: GateAuthorizationRegistry,
) -> FieldObservation:
    return _field_evidence._parse_field_observation(
        _hooks, value, expected_path=expected_path, expected_turn_id=expected_turn_id,
        expected_source_frame_sha256=expected_source_frame_sha256, gate_registry=gate_registry,
    )


@dataclass(frozen=True, init=False)
class DecisionFieldObservation:
    path: str
    status: FieldStatus
    decision_value: JsonScalar
    turn_id: str
    source_frame_sha256: str
    evidence_schema: str
    gate_id: str
    reasons: tuple[str, ...]


def _decision_field(observation: FieldObservation) -> DecisionFieldObservation:
    return _field_evidence._decision_field(_hooks, observation)


@dataclass(frozen=True)
class _TrainingTabReliability:
    source_frame_sha256: str
    fields: Mapping[str, FieldObservation]


@dataclass(frozen=True, init=False)
class PerceptionReliabilityBundle:
    run_session_id: str
    generation: int
    global_action_turn: int
    turn_id: str
    authority_bundle_sha256: str
    training_packet_sha256: str
    gate_manifest_id: str
    gate_manifest_sha256: str
    is_schema_valid: bool
    is_decision_eligible: bool
    invalid_tabs: tuple[str, ...]
    errors: tuple[str, ...]
    __training: Mapping[str, _TrainingTabReliability]

    def _authority_matches(self, authority: object) -> bool:
        return bool(
            type(authority) is TurnAuthorityBundle
            and authority.run_session_id == self.run_session_id
            and authority.generation == self.generation
            and authority.global_action_turn == self.global_action_turn
            and authority.bundle_sha256 == self.authority_bundle_sha256
            and authority.training_packet_sha256
            == self.training_packet_sha256
        )

    def _audit_training_field(
        self,
        tab: object,
        field: object,
        *,
        authority: TurnAuthorityBundle,
        expected_turn_id: object,
        expected_source_frame_sha256: object,
    ) -> FieldObservation:
        if type(tab) is not str or type(field) is not str:
            return _unknown_field(
                path="unknown.field",
                turn_id=expected_turn_id,
                source_frame_sha256=expected_source_frame_sha256,
                reason="query_field_invalid",
            )
        path = f"training.{tab}.{field}"
        unknown = lambda reason: _unknown_field(
            path=path,
            turn_id=expected_turn_id,
            source_frame_sha256=expected_source_frame_sha256,
            reason=reason,
        )
        if not self.is_schema_valid:
            return unknown("bundle_invalid")
        if not self._authority_matches(authority):
            return unknown("query_authority_mismatch")
        if not self.is_decision_eligible:
            return unknown("bundle_authority_binding_invalid")
        if type(expected_turn_id) is not str or expected_turn_id != self.turn_id:
            return unknown("query_turn_mismatch")
        if tab not in TRAINING_TABS or not _is_token(field):
            return unknown("query_field_invalid")
        training_tab = self.__training.get(tab)
        if training_tab is None:
            return unknown("tab_missing")
        if (
            not _is_sha256(expected_source_frame_sha256)
            or expected_source_frame_sha256
            != training_tab.source_frame_sha256
        ):
            return unknown("query_source_frame_mismatch")
        return training_tab.fields.get(field) or unknown("field_missing")

def _new_bundle(
    *,
    run_session_id: str,
    generation: int,
    global_action_turn: int,
    turn_id: str,
    authority_bundle_sha256: str,
    training_packet_sha256: str,
    gate_manifest_id: str,
    gate_manifest_sha256: str,
    is_schema_valid: bool,
    is_decision_eligible: bool,
    invalid_tabs: tuple[str, ...],
    errors: tuple[str, ...],
    training: Mapping[str, _TrainingTabReliability],
) -> PerceptionReliabilityBundle:
    return _bundle._new_bundle(
        _hooks, run_session_id=run_session_id, generation=generation,
        global_action_turn=global_action_turn, turn_id=turn_id,
        authority_bundle_sha256=authority_bundle_sha256, training_packet_sha256=training_packet_sha256,
        gate_manifest_id=gate_manifest_id, gate_manifest_sha256=gate_manifest_sha256,
        is_schema_valid=is_schema_valid, is_decision_eligible=is_decision_eligible,
        invalid_tabs=invalid_tabs, errors=errors, training=training,
    )


def _invalid_bundle(
    expected_turn_id: object,
    reason: str,
    *,
    authority: TurnAuthorityBundle | None = None,
    gate_registry: GateAuthorizationRegistry | None = None,
) -> PerceptionReliabilityBundle:
    return _bundle._invalid_bundle(
        _hooks, expected_turn_id, reason, authority=authority, gate_registry=gate_registry,
    )


def load_perception_reliability_bundle(
    value: object,
    *,
    authority: TurnAuthorityBundle,
    expected_turn_id: str,
    expected_frame_sha256_by_tab: Mapping[str, str],
    gate_registry: GateAuthorizationRegistry,
) -> PerceptionReliabilityBundle:
    """Validate untrusted structured perception into a decision-safe view."""
    return _bundle.load_perception_reliability_bundle(
        _hooks, value, authority=authority, expected_turn_id=expected_turn_id,
        expected_frame_sha256_by_tab=expected_frame_sha256_by_tab, gate_registry=gate_registry,
    )


@dataclass(frozen=True, init=False)
class PerceptionDecisionView:
    __bundle: PerceptionReliabilityBundle

    @property
    def is_schema_valid(self) -> bool:
        return self.__bundle.is_schema_valid

    @property
    def is_decision_eligible(self) -> bool:
        return self.__bundle.is_decision_eligible

    @property
    def errors(self) -> tuple[str, ...]:
        return self.__bundle.errors

    def training_field(
        self,
        tab: str,
        field: str,
        *,
        authority: TurnAuthorityBundle,
        expected_turn_id: str,
        expected_source_frame_sha256: str,
    ) -> DecisionFieldObservation:
        return _decision_field(
            self.__bundle._audit_training_field(
                tab,
                field,
                authority=authority,
                expected_turn_id=expected_turn_id,
                expected_source_frame_sha256=expected_source_frame_sha256,
            )
        )


def build_perception_decision_view(
    bundle: object,
) -> PerceptionDecisionView:
    if type(bundle) is not PerceptionReliabilityBundle:
        raise TypeError("validated perception bundle required")
    instance = object.__new__(PerceptionDecisionView)
    object.__setattr__(
        instance,
        "_PerceptionDecisionView__bundle",
        bundle,
    )
    return instance


@dataclass(frozen=True, init=False)
class PerceptionAuditProjection:
    __bundle: PerceptionReliabilityBundle

    def training_field(
        self,
        tab: str,
        field: str,
        *,
        authority: TurnAuthorityBundle,
        expected_turn_id: str,
        expected_source_frame_sha256: str,
    ) -> FieldObservation:
        return self.__bundle._audit_training_field(
            tab,
            field,
            authority=authority,
            expected_turn_id=expected_turn_id,
            expected_source_frame_sha256=expected_source_frame_sha256,
        )


def build_perception_audit_projection(
    bundle: object,
) -> PerceptionAuditProjection:
    if type(bundle) is not PerceptionReliabilityBundle:
        raise TypeError("validated perception bundle required")
    instance = object.__new__(PerceptionAuditProjection)
    object.__setattr__(
        instance,
        "_PerceptionAuditProjection__bundle",
        bundle,
    )
    return instance


__all__ = [
    "BUNDLE_SCHEMA_VERSION",
    "GATE_AUTHORIZATION_SCHEMA_VERSION",
    "DecisionFieldObservation",
    "FieldObservation",
    "GateAuthorizationRegistry",
    "PerceptionAuditProjection",
    "PerceptionDecisionView",
    "PerceptionReliabilityBundle",
    "TRAINING_TABS",
    "build_perception_audit_projection",
    "build_perception_decision_view",
    "load_perception_reliability_bundle",
    "load_trusted_gate_authorization_registry",
    "load_trusted_gate_authorization_registry_from_workspace",
]
