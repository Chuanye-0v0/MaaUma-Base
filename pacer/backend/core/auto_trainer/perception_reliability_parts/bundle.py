"""Validate turn-bound perception bundles and construct fail-closed results."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.perception_reliability import (
        GateAuthorizationRegistry,
        Mapping,
        PerceptionReliabilityBundle,
        TurnAuthorityBundle,
        _TrainingTabReliability,
    )


def _new_bundle(
    hooks,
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
    instance = object.__new__(hooks.PerceptionReliabilityBundle)
    for name, value in (
        ("run_session_id", run_session_id),
        ("generation", generation),
        ("global_action_turn", global_action_turn),
        ("turn_id", turn_id),
        ("authority_bundle_sha256", authority_bundle_sha256),
        ("training_packet_sha256", training_packet_sha256),
        ("gate_manifest_id", gate_manifest_id),
        ("gate_manifest_sha256", gate_manifest_sha256),
        ("is_schema_valid", is_schema_valid),
        ("is_decision_eligible", is_decision_eligible),
        ("invalid_tabs", invalid_tabs),
        ("errors", errors),
    ):
        object.__setattr__(instance, name, value)
    object.__setattr__(
        instance,
        "_PerceptionReliabilityBundle__training",
        hooks.MappingProxyType(dict(training)),
    )
    return instance


def _invalid_bundle(
    hooks,
    expected_turn_id: object,
    reason: str,
    *,
    authority: TurnAuthorityBundle | None = None,
    gate_registry: GateAuthorizationRegistry | None = None,
) -> PerceptionReliabilityBundle:
    return hooks._new_bundle(
        run_session_id=(
            authority.run_session_id
            if type(authority) is hooks.TurnAuthorityBundle
            else "invalid-run"
        ),
        generation=(
            authority.generation
            if type(authority) is hooks.TurnAuthorityBundle
            else 0
        ),
        global_action_turn=(
            authority.global_action_turn
            if type(authority) is hooks.TurnAuthorityBundle
            else 0
        ),
        turn_id=(
            expected_turn_id
            if hooks._is_token(expected_turn_id)
            else "unknown-turn"
        ),
        authority_bundle_sha256=(
            authority.bundle_sha256
            if type(authority) is hooks.TurnAuthorityBundle
            else "0" * 64
        ),
        training_packet_sha256=(
            authority.training_packet_sha256
            if type(authority) is hooks.TurnAuthorityBundle
            and authority.training_packet_sha256 is not None
            else "0" * 64
        ),
        gate_manifest_id=(
            gate_registry.manifest_id
            if type(gate_registry) is hooks.GateAuthorizationRegistry
            else "invalid-manifest"
        ),
        gate_manifest_sha256=(
            gate_registry.manifest_sha256
            if type(gate_registry) is hooks.GateAuthorizationRegistry
            else "0" * 64
        ),
        is_schema_valid=False,
        is_decision_eligible=False,
        invalid_tabs=(),
        errors=(reason,),
        training={},
    )


def load_perception_reliability_bundle(
    hooks,
    value: object,
    *,
    authority: TurnAuthorityBundle,
    expected_turn_id: str,
    expected_frame_sha256_by_tab: Mapping[str, str],
    gate_registry: GateAuthorizationRegistry,
) -> PerceptionReliabilityBundle:
    """Validate untrusted structured perception into a decision-safe view."""

    if (
        type(authority) is not hooks.TurnAuthorityBundle
        or authority.training_packet_sha256 is None
    ):
        return hooks._invalid_bundle(expected_turn_id, "authority_invalid")
    if (
        type(gate_registry) is not hooks.GateAuthorizationRegistry
        or not gate_registry.is_valid
        or not gate_registry.is_production_trusted
    ):
        return hooks._invalid_bundle(
            expected_turn_id,
            "gate_registry_invalid",
            authority=authority,
        )
    if (
        not hooks._has_exact_string_keys(
            expected_frame_sha256_by_tab,
            frozenset(hooks.TRAINING_TABS),
        )
        or any(
            not hooks._is_sha256(expected_frame_sha256_by_tab.get(tab))
            for tab in hooks.TRAINING_TABS
        )
    ):
        return hooks._invalid_bundle(
            expected_turn_id,
            "expected_frames_invalid",
            authority=authority,
            gate_registry=gate_registry,
        )
    if (
        not hooks._has_exact_string_keys(value, hooks._BUNDLE_KEYS)
        or type(value.get("schema_version")) is not str
        or value["schema_version"] != hooks.BUNDLE_SCHEMA_VERSION
    ):
        return hooks._invalid_bundle(
            expected_turn_id,
            "bundle_schema_invalid",
            authority=authority,
            gate_registry=gate_registry,
        )
    scalar_types_valid = (
        hooks._is_token(value.get("run_session_id"))
        and type(value.get("generation")) is int
        and value["generation"] >= 0
        and type(value.get("global_action_turn")) is int
        and value["global_action_turn"] >= 0
        and hooks._is_token(value.get("turn_id"))
        and hooks._is_sha256(value.get("authority_bundle_sha256"))
        and hooks._is_sha256(value.get("training_packet_sha256"))
        and hooks._is_token(value.get("gate_manifest_id"))
        and hooks._is_sha256(value.get("gate_manifest_sha256"))
    )
    if not scalar_types_valid:
        return hooks._invalid_bundle(
            expected_turn_id,
            "bundle_scalar_types_invalid",
            authority=authority,
            gate_registry=gate_registry,
        )
    raw_training = value.get("training")
    if (
        type(raw_training) is not dict
        or len(raw_training) != len(hooks.TRAINING_TABS)
        or any(type(key) is not str for key in raw_training)
        or frozenset(raw_training) != frozenset(hooks.TRAINING_TABS)
    ):
        return hooks._invalid_bundle(
            expected_turn_id,
            "training_tabs_invalid",
            authority=authority,
            gate_registry=gate_registry,
        )

    binding_valid = (
        value["run_session_id"] == authority.run_session_id
        and value["generation"] == authority.generation
        and value["global_action_turn"] == authority.global_action_turn
        and value["turn_id"] == expected_turn_id
        and value["authority_bundle_sha256"] == authority.bundle_sha256
        and value["training_packet_sha256"]
        == authority.training_packet_sha256
        and value["gate_manifest_id"] == gate_registry.manifest_id
        and value["gate_manifest_sha256"]
        == gate_registry.manifest_sha256
    )

    training: dict[str, hooks._TrainingTabReliability] = {}
    invalid_tabs: list[str] = []
    for tab in hooks.TRAINING_TABS:
        raw_tab = raw_training.get(tab)
        expected_sha = expected_frame_sha256_by_tab[tab]
        if (
            not hooks._has_exact_string_keys(raw_tab, hooks._TAB_KEYS)
            or not hooks._is_sha256(raw_tab.get("source_frame_sha256"))
            or type(raw_tab.get("fields")) is not dict
        ):
            invalid_tabs.append(tab)
            training[tab] = hooks._TrainingTabReliability(
                source_frame_sha256=expected_sha,
                fields=hooks.MappingProxyType({}),
            )
            continue
        source_sha = raw_tab["source_frame_sha256"]
        if source_sha != expected_sha:
            invalid_tabs.append(tab)
        fields: dict[str, hooks.FieldObservation] = {}
        for field_name, raw_field in raw_tab["fields"].items():
            if not hooks._is_token(field_name):
                invalid_tabs.append(tab)
                fields = {}
                break
            full_path = f"training.{tab}.{field_name}"
            fields[field_name] = hooks._parse_field_observation(
                raw_field,
                expected_path=full_path,
                expected_turn_id=expected_turn_id,
                expected_source_frame_sha256=source_sha,
                gate_registry=gate_registry,
            )
        training[tab] = hooks._TrainingTabReliability(
            source_frame_sha256=source_sha,
            fields=hooks.MappingProxyType(fields),
        )

    decision_eligible = binding_valid and not invalid_tabs
    errors: list[str] = []
    if not binding_valid:
        errors.append("bundle_authority_binding_invalid")
    if invalid_tabs:
        errors.append("bundle_tab_binding_invalid")
    return hooks._new_bundle(
        run_session_id=value["run_session_id"],
        generation=value["generation"],
        global_action_turn=value["global_action_turn"],
        turn_id=value["turn_id"],
        authority_bundle_sha256=value["authority_bundle_sha256"],
        training_packet_sha256=value["training_packet_sha256"],
        gate_manifest_id=value["gate_manifest_id"],
        gate_manifest_sha256=value["gate_manifest_sha256"],
        is_schema_valid=True,
        is_decision_eligible=decision_eligible,
        invalid_tabs=tuple(dict.fromkeys(invalid_tabs)),
        errors=tuple(errors),
        training=training,
    )
