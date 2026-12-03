"""Validate the pinned gate manifest and build an authorization registry."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.perception_reliability import (
        GateAuthorizationRegistry,
        Mapping,
        _GateAuthorization,
    )


def _new_gate_registry(
    hooks,
    *,
    manifest_id: str,
    manifest_sha256: str,
    is_valid: bool,
    is_production_trusted: bool,
    errors: tuple[str, ...],
    authorizations: Mapping[str, _GateAuthorization],
) -> GateAuthorizationRegistry:
    instance = object.__new__(hooks.GateAuthorizationRegistry)
    object.__setattr__(instance, "manifest_id", manifest_id)
    object.__setattr__(instance, "manifest_sha256", manifest_sha256)
    object.__setattr__(instance, "is_valid", is_valid)
    object.__setattr__(
        instance,
        "is_production_trusted",
        is_production_trusted,
    )
    object.__setattr__(instance, "errors", errors)
    object.__setattr__(
        instance,
        "_GateAuthorizationRegistry__authorizations",
        hooks.MappingProxyType(dict(authorizations)),
    )
    return instance


def _invalid_gate_registry(
    hooks,
    reason: str,
    *,
    manifest_id: object,
    manifest_sha256: object,
) -> GateAuthorizationRegistry:
    return hooks._new_gate_registry(
        manifest_id=(
            manifest_id if hooks._is_token(manifest_id) else "invalid-manifest"
        ),
        manifest_sha256=(
            manifest_sha256 if hooks._is_sha256(manifest_sha256) else "0" * 64
        ),
        is_valid=False,
        is_production_trusted=False,
        errors=(reason,),
        authorizations={},
    )


def _load_gate_authorization_registry_from_pinned_bytes(
    hooks,
    manifest_bytes: object,
    *,
    expected_manifest_id: str,
    expected_manifest_sha256: str,
    production_trusted: bool,
) -> GateAuthorizationRegistry:
    """Load a frozen gate manifest only after verifying its actual bytes."""

    invalid = lambda reason: hooks._invalid_gate_registry(
        reason,
        manifest_id=expected_manifest_id,
        manifest_sha256=expected_manifest_sha256,
    )
    if (
        not hooks._is_token(expected_manifest_id)
        or not hooks._is_sha256(expected_manifest_sha256)
    ):
        return invalid("expected_gate_manifest_invalid")
    if (
        type(manifest_bytes) is not bytes
        or not manifest_bytes
        or len(manifest_bytes) > hooks._MAX_GATE_MANIFEST_BYTES
    ):
        return invalid("gate_manifest_bytes_invalid")
    actual_sha256 = hooks.hashlib.sha256(manifest_bytes).hexdigest()
    if actual_sha256 != expected_manifest_sha256:
        return invalid("gate_manifest_hash_mismatch")
    try:
        value = hooks.json.loads(
            manifest_bytes.decode("utf-8"),
            object_pairs_hook=hooks._json_object_without_duplicates,
        )
    except (UnicodeDecodeError, ValueError, hooks.json.JSONDecodeError):
        return invalid("gate_manifest_json_invalid")
    if (
        not hooks._has_exact_string_keys(value, hooks._GATE_REGISTRY_KEYS)
        or value.get("schema_version")
        != hooks.GATE_AUTHORIZATION_SCHEMA_VERSION
    ):
        return invalid("gate_registry_schema_invalid")
    if (
        type(value.get("manifest_id")) is not str
        or value["manifest_id"] != expected_manifest_id
    ):
        return invalid("gate_manifest_binding_mismatch")
    raw_authorizations = value.get("authorizations")
    if type(raw_authorizations) is not dict:
        return invalid("gate_authorizations_invalid")

    authorizations: dict[str, hooks._GateAuthorization] = {}
    for path, raw in raw_authorizations.items():
        expected_type = hooks._expected_value_type(path)
        if (
            expected_type is None
            or not hooks._has_exact_string_keys(raw, hooks._GATE_ENTRY_KEYS)
            or not hooks._is_token(raw.get("gate_id"))
            or not hooks._is_token(raw.get("evidence_schema"))
            or raw.get("value_type") != expected_type
            or raw.get("verdict") not in {"decision_safe", "shadow"}
        ):
            return invalid("gate_authorization_entry_invalid")
        authorizations[path] = hooks._GateAuthorization(
            gate_id=raw["gate_id"],
            evidence_schema=raw["evidence_schema"],
            value_type=raw["value_type"],
            verdict=raw["verdict"],
        )
    return hooks._new_gate_registry(
        manifest_id=value["manifest_id"],
        manifest_sha256=actual_sha256,
        is_valid=True,
        is_production_trusted=production_trusted,
        errors=(),
        authorizations=authorizations,
    )


def load_trusted_gate_authorization_registry(
    hooks,
    manifest_bytes: object,
) -> GateAuthorizationRegistry:
    """Load bytes against the immutable production trust anchor."""

    return hooks._load_gate_authorization_registry_from_pinned_bytes(
        manifest_bytes,
        expected_manifest_id=hooks.TRUSTED_GATE_MANIFEST_ID,
        expected_manifest_sha256=hooks.TRUSTED_GATE_MANIFEST_SHA256,
        production_trusted=True,
    )


def load_trusted_gate_authorization_registry_from_workspace(
    hooks,
    workspace_root: object,
) -> GateAuthorizationRegistry:
    if not isinstance(workspace_root, hooks.Path):
        return hooks._invalid_gate_registry(
            "workspace_root_invalid",
            manifest_id=hooks.TRUSTED_GATE_MANIFEST_ID,
            manifest_sha256=hooks.TRUSTED_GATE_MANIFEST_SHA256,
        )
    try:
        raw = (
            workspace_root / hooks.TRUSTED_GATE_MANIFEST_RELATIVE_PATH
        ).read_bytes()
    except OSError:
        return hooks._invalid_gate_registry(
            "gate_manifest_unavailable",
            manifest_id=hooks.TRUSTED_GATE_MANIFEST_ID,
            manifest_sha256=hooks.TRUSTED_GATE_MANIFEST_SHA256,
        )
    return hooks.load_trusted_gate_authorization_registry(raw)
