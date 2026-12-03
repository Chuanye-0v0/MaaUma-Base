"""Event identity for the supervised UG parent runner."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.career_supervisor_event_context import EventOwnerContextAuthority
from core.auto_trainer.career_supervisor_event_identity_perception import (
    EventIdentityPerceptionRequest,
    produce_event_identity_shadow_report,
)
from core.auto_trainer.career_supervisor_event_identity_shadow import EventIdentityShadowReport
from core.auto_trainer.career_supervisor_prior_event_context import (
    PriorTurnEventContextAuthority,
    PriorTurnEventContextError,
    build_prior_turn_event_context_authority,
)
from core.auto_trainer.career_supervisor_turn import TurnAuthorityBundle
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityAuthority
from .career import EventIdentityShadowArtifact
from .paths import ROOT


def _load_run_trainee_identity_authority(
    path: Path,
    *,
    expected_run_session_id: str,
) -> RunTraineeIdentityAuthority:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise
    authority = RunTraineeIdentityAuthority.from_dict(payload)
    if authority.run_session_id != expected_run_session_id:
        raise ValueError("run_trainee_authority_session_mismatch")
    return authority


def _attach_prior_event_context_shadow(
    *,
    turn_entry: dict[str, Any],
    run_session_id: str,
    global_action_turn: int,
    turn_root: Path,
    one_turn_report: dict[str, Any],
) -> PriorTurnEventContextAuthority | None:
    try:
        authority = build_prior_turn_event_context_authority(
            run_session_id=run_session_id,
            global_action_turn=global_action_turn,
            turn_root=turn_root,
            one_turn_report=one_turn_report,
        )
    except PriorTurnEventContextError as exc:
        turn_entry["prior_event_context_shadow"] = {
            "schema_version": "uma.prior_turn_event_context_shadow_slot.v1",
            "status": "abstain",
            "reason": exc.code,
            "action_eligible": False,
            "usable_for_action": False,
        }
        return None
    turn_entry["prior_event_context_shadow"] = authority.to_dict()
    return authority


def _produce_formal_event_identity_shadow(
    *,
    authority: TurnAuthorityBundle,
    formal_capture: object,
    artifact_path: Path,
    owner_context_authority: EventOwnerContextAuthority | None = None,
) -> EventIdentityShadowReport:
    """Run the local-only perception producer for one verified event capture."""

    if not isinstance(formal_capture, dict):
        return EventIdentityShadowReport(
            status="abstain",
            source_frame_sha256=authority.source_frame_sha256,
            event_page_sha256=authority.source_frame_sha256,
            identity=None,
            audit=None,
            summary=None,
            abstain_reasons=("formal_capture_binding_invalid",),
            action_eligible=False,
        )
    try:
        return produce_event_identity_shadow_report(
            EventIdentityPerceptionRequest(
                authority=authority,
                formal_capture=formal_capture,
                artifact_path=artifact_path,
                artifact_root=artifact_path.parent,
                apk_root=ROOT / "data" / "apk_extracted",
                schema_path=(
                    ROOT
                    / "data"
                    / "event_knowledge"
                    / "schema"
                    / "event_knowledge.schema.json"
                ),
                dataset_path=(
                    ROOT
                    / "data"
                    / "event_knowledge"
                    / "staging"
                    / "current_deck_sample_v1.json"
                ),
                registry_path=(
                    ROOT
                    / "data"
                    / "event_knowledge"
                    / "staging"
                    / "cn_release_registry_v1.json"
                ),
                expected_schema_sha256=_EVENT_KNOWLEDGE_SCHEMA_SHA256,
                expected_dataset_sha256=_EVENT_KNOWLEDGE_DATASET_SHA256,
                expected_registry_sha256=_EVENT_KNOWLEDGE_REGISTRY_SHA256,
                owner_context_authority=owner_context_authority,
            )
        )
    except Exception:
        return EventIdentityShadowReport(
            status="abstain",
            source_frame_sha256=authority.source_frame_sha256,
            event_page_sha256=authority.source_frame_sha256,
            identity=None,
            audit=None,
            summary=None,
            abstain_reasons=("event_identity_perception_unavailable",),
            action_eligible=False,
        )


def _record_event_identity_shadow(
    turn_report: dict[str, Any],
    shadow: EventIdentityShadowReport,
) -> dict[str, object]:
    """Persist detailed diagnostics outside the dashboard's fixed v1 slot."""

    turn_report["event_identity_shadow"] = shadow.to_dict()
    if (
        shadow.status == "available"
        and shadow.identity is not None
        and shadow.identity.status == "identified"
    ):
        return {
            "schema_version": "uma.event_choice_shadow_slot.v1",
            "status": "identified",
            "abstain_reason": None,
            "action_eligible": False,
        }
    reason = next(
        (
            item
            for item in shadow.abstain_reasons
            if isinstance(item, str) and item
        ),
        "event_shadow_report_unavailable",
    )
    return _event_choice_shadow_abstain(reason)


def _event_identity_shadow_artifact_from_route(
    *,
    authority: TurnAuthorityBundle,
    event_dir: Path,
    event_report: dict[str, Any],
    shadow: EventIdentityShadowReport,
) -> tuple[EventIdentityShadowArtifact | None, str]:
    """Bind a shadow report to the first same-turn route capture only."""

    if event_report.get("is_valid") is not True:
        return None, "event_shadow_event_report_invalid"
    artifact_path = event_dir / "event_choice_step_001.png"
    return (
        EventIdentityShadowArtifact(
            run_session_id=authority.run_session_id,
            generation=authority.generation,
            global_action_turn=authority.global_action_turn,
            source_frame_sha256=authority.source_frame_sha256,
            event_page_sha256=authority.source_frame_sha256,
            artifact_path=artifact_path,
            artifact_sha256=authority.source_frame_sha256,
            shadow=shadow,
        ),
        "",
    )


def _verified_event_identity_shadow_artifact(
    *,
    turn_root: Path,
    authority: TurnAuthorityBundle | None,
    artifact: EventIdentityShadowArtifact | None,
) -> tuple[EventIdentityShadowReport | None, str]:
    """Return a report only when its artifact is bound to this authority."""

    if not isinstance(authority, TurnAuthorityBundle):
        return None, "event_shadow_authority_unavailable"
    if not isinstance(artifact, EventIdentityShadowArtifact):
        return None, "event_shadow_artifact_unavailable"
    if (
        artifact.run_session_id != authority.run_session_id
        or artifact.generation != authority.generation
        or artifact.global_action_turn != authority.global_action_turn
    ):
        return None, "event_shadow_authority_binding_mismatch"
    if (
        artifact.source_frame_sha256 != authority.source_frame_sha256
        or artifact.event_page_sha256 != authority.source_frame_sha256
        or artifact.artifact_sha256 != authority.source_frame_sha256
    ):
        return None, "event_shadow_frame_binding_mismatch"
    if not isinstance(artifact.artifact_path, Path):
        return None, "event_shadow_artifact_path_invalid"
    try:
        resolved_root = turn_root.resolve(strict=True)
        resolved_artifact = artifact.artifact_path.resolve(strict=True)
    except OSError:
        return None, "event_shadow_artifact_unreadable"
    if resolved_root != resolved_artifact and resolved_root not in resolved_artifact.parents:
        return None, "event_shadow_artifact_path_invalid"
    try:
        artifact_sha256 = hashlib.sha256(
            resolved_artifact.read_bytes()
        ).hexdigest()
    except OSError:
        return None, "event_shadow_artifact_unreadable"
    if artifact_sha256 != artifact.artifact_sha256:
        return None, "event_shadow_artifact_sha_mismatch"

    shadow = artifact.shadow
    if not isinstance(shadow, EventIdentityShadowReport):
        return None, "event_shadow_report_invalid"
    if (
        shadow.action_eligible is not False
        or shadow.source_frame_sha256 != authority.source_frame_sha256
        or shadow.event_page_sha256 != artifact.event_page_sha256
    ):
        return None, "event_shadow_report_binding_mismatch"
    if shadow.identity is not None and (
        shadow.identity.action_eligible is not False
        or shadow.identity.run_session_id != authority.run_session_id
        or shadow.identity.generation != authority.generation
        or shadow.identity.authority_bundle_sha256 != authority.bundle_sha256
        or shadow.identity.source_frame_sha256 != authority.source_frame_sha256
        or shadow.identity.event_page_sha256 != artifact.event_page_sha256
    ):
        return None, "event_shadow_identity_binding_mismatch"
    if shadow.audit is not None and (
        shadow.audit.action_eligible is not False
        or shadow.audit.run_session_id != authority.run_session_id
        or shadow.audit.generation != authority.generation
        or shadow.audit.authority_bundle_sha256 != authority.bundle_sha256
        or shadow.audit.source_frame_sha256 != authority.source_frame_sha256
        or shadow.audit.event_page_sha256 != artifact.event_page_sha256
    ):
        return None, "event_shadow_knowledge_binding_mismatch"
    if (
        shadow.identity is not None
        and shadow.audit is not None
        and shadow.identity.dataset_sha256 != shadow.audit.dataset_sha256
    ):
        return None, "event_shadow_dataset_binding_mismatch"
    return shadow, ""


def _event_choice_shadow_abstain(reason: str) -> dict[str, object]:
    return {
        "schema_version": "uma.event_choice_shadow_slot.v1",
        "status": "abstain",
        "abstain_reason": reason,
        "action_eligible": False,
    }


_EVENT_KNOWLEDGE_SCHEMA_SHA256 = (
    "d486d5226f0e2cde6c85fe3530266fdec68ad250350baceba45a821b1172be22"
)
_EVENT_KNOWLEDGE_DATASET_SHA256 = (
    "dba68c9b45fa0dd45c64b76a479849554c08bc3b5b09baa5fcc89bb53b075371"
)
_EVENT_KNOWLEDGE_REGISTRY_SHA256 = (
    "078ef3893ce64d97053b39a587540dd6b0cc971458c60be0fdf6a96f8c43d83f"
)
