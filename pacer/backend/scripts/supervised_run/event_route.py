"""Event route for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any
from core.auto_trainer.career_supervisor_event_context import (
    EventOwnerContextAuthority,
    EventOwnerContextError,
    build_trainee_event_owner_context_from_prior,
)
from core.auto_trainer.career_supervisor_event_identity_shadow import EventIdentityShadowReport
from core.auto_trainer.career_supervisor_event_local_runtime import build_event_local_decision_runtime_shadow
from core.auto_trainer.career_supervisor_prior_event_context import PriorTurnEventContextAuthority
from core.auto_trainer.career_supervisor_turn import (
    TurnAuthorityBundle,
    build_turn_authority_bundle,
)
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.route_transition_session import POST_ACTION_ROUTE_SUCCESSORS
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityAuthority
from .career import EventIdentityShadowArtifact
from .event_identity import (
    _event_choice_shadow_abstain,
    _event_identity_shadow_artifact_from_route,
    _produce_formal_event_identity_shadow,
    _record_event_identity_shadow,
    _verified_event_identity_shadow_artifact,
)
from .options import _event_choice_argv
from .receipts import _canonical_sha256
from .route_io import _invoke_event_choice, _next_route_artifact_dir, _record_route_step


def _build_event_owner_context_shadow(
    *,
    turn_report: dict[str, Any],
    turn_authority: TurnAuthorityBundle,
    prior_event_context: PriorTurnEventContextAuthority | None,
    run_trainee_authority: RunTraineeIdentityAuthority | None,
) -> EventOwnerContextAuthority | None:
    reason: str | None = None
    owner_context: EventOwnerContextAuthority | None = None
    if prior_event_context is None:
        reason = "prior_event_context_unavailable"
    elif run_trainee_authority is None:
        reason = "run_trainee_identity_unavailable"
    else:
        try:
            owner_context = build_trainee_event_owner_context_from_prior(
                turn_authority=turn_authority,
                trainee_authority=run_trainee_authority,
                prior_context=prior_event_context,
            )
        except EventOwnerContextError as exc:
            reason = exc.code
    if owner_context is None:
        turn_report["event_owner_context_shadow"] = {
            "schema_version": "uma.event_owner_context_shadow_slot.v1",
            "status": "abstain",
            "reason": reason or "event_owner_context_unavailable",
            "action_eligible": False,
            "usable_for_action": False,
        }
        return None
    turn_report["event_owner_context_shadow"] = {
        "schema_version": "uma.event_owner_context_shadow_slot.v1",
        "status": "available",
        "authority": owner_context.to_dict(),
        "action_eligible": False,
        "usable_for_action": False,
    }
    return owner_context


def _run_event_choice_step(
    args: argparse.Namespace,
    turn_root: Path,
    turn_report: dict[str, Any],
    *,
    control_driver: CooperativeRunnerDriver | None = None,
    event_identity_shadow: EventIdentityShadowReport | None = None,
    turn_authority: TurnAuthorityBundle | None = None,
    event_identity_artifact: EventIdentityShadowArtifact | None = None,
    current_turn_index: int | None = None,
    prior_event_context: PriorTurnEventContextAuthority | None = None,
    run_trainee_authority: RunTraineeIdentityAuthority | None = None,
) -> tuple[bool, str, int]:
    if not args.event_choice_between_turns:
        return False, "event_choice:disabled", 0
    event_dir = _next_route_artifact_dir(turn_root, turn_report, "event_choice")
    event_argv = _event_choice_argv(
        args,
        event_dir,
        current_turn_index=current_turn_index,
    )
    event_report, event_code = (
        _invoke_event_choice(event_argv)
        if control_driver is None
        else _invoke_event_choice(event_argv, control_driver=control_driver)
    )
    _record_route_step(turn_report, "event_choice", event_code, event_report)
    formal_authority, formal_capture_reason = _event_turn_authority_from_capture(
        event_report=event_report,
        event_dir=event_dir,
        current_turn_index=current_turn_index,
    )
    if turn_authority is None and formal_authority is not None:
        turn_authority = formal_authority
    owner_context_authority = (
        _build_event_owner_context_shadow(
            turn_report=turn_report,
            turn_authority=formal_authority,
            prior_event_context=prior_event_context,
            run_trainee_authority=run_trainee_authority,
        )
        if formal_authority is not None
        else None
    )
    if (
        event_identity_artifact is None
        and event_identity_shadow is None
        and formal_authority is not None
    ):
        event_identity_shadow = _produce_formal_event_identity_shadow(
            authority=formal_authority,
            formal_capture=event_report.get("formal_capture"),
            artifact_path=event_dir / "event_choice_step_001.png",
            owner_context_authority=owner_context_authority,
        )
    verified_identity_shadow: EventIdentityShadowReport | None = None
    if event_identity_artifact is not None:
        shadow, abstain_reason = _verified_event_identity_shadow_artifact(
            turn_root=turn_root,
            authority=turn_authority,
            artifact=event_identity_artifact,
        )
        verified_identity_shadow = shadow
        shadow_payload = (
            _record_event_identity_shadow(turn_report, shadow)
            if shadow is not None
            else _event_choice_shadow_abstain(abstain_reason)
        )
    elif (
        isinstance(turn_authority, TurnAuthorityBundle)
        and isinstance(event_identity_shadow, EventIdentityShadowReport)
    ):
        artifact, abstain_reason = _event_identity_shadow_artifact_from_route(
            authority=turn_authority,
            event_dir=event_dir,
            event_report=event_report,
            shadow=event_identity_shadow,
        )
        if artifact is None:
            shadow_payload = _event_choice_shadow_abstain(abstain_reason)
        else:
            shadow, abstain_reason = _verified_event_identity_shadow_artifact(
                turn_root=turn_root,
                authority=turn_authority,
                artifact=artifact,
            )
            verified_identity_shadow = shadow
            shadow_payload = (
                _record_event_identity_shadow(turn_report, shadow)
                if shadow is not None
                else _event_choice_shadow_abstain(abstain_reason)
            )
    elif isinstance(event_identity_shadow, EventIdentityShadowReport):
        shadow_payload = _event_choice_shadow_abstain(
            "event_shadow_authority_unavailable"
        )
    elif formal_capture_reason is not None:
        shadow_payload = _event_choice_shadow_abstain(formal_capture_reason)
    else:
        shadow_payload = _event_choice_shadow_abstain(
            "reference_evidence_unavailable"
        )
    turn_report["event_choice_shadow"] = shadow_payload
    turn_report["event_local_decision_shadow"] = (
        build_event_local_decision_runtime_shadow(
            authority=(
                turn_authority
                if isinstance(turn_authority, TurnAuthorityBundle)
                else None
            ),
            identity_shadow=verified_identity_shadow,
        )
    )
    if "event_choice" not in turn_report:
        turn_report["event_choice"] = {"code": event_code, "report": event_report}
    if event_code != 0 or not event_report.get("is_valid", False):
        return False, str(event_report.get("status", "event_choice_failed")), 2
    event_stop = str(event_report.get("stop_reason"))
    if event_stop not in {"max_steps_reached", "ready_main_menu", "ready_training_menu"}:
        return False, f"event_choice:{event_stop}", 0
    return True, event_stop, 0


def _event_choice_receipt_persisted(turn_report: dict[str, Any]) -> bool:
    event_report = None
    route_steps = turn_report.get("route_steps")
    if isinstance(route_steps, list):
        for step in reversed(route_steps):
            if isinstance(step, dict) and step.get("kind") == "event_choice":
                event_report = step.get("report")
                break
    if event_report is None:
        event_step = turn_report.get("event_choice")
        if isinstance(event_step, dict):
            event_report = event_step.get("report")
    if not isinstance(event_report, dict):
        return False
    event_transition = event_report.get("route_transition")
    source_sha256 = (
        event_transition.get("action_source_sha256")
        if isinstance(event_transition, dict)
        else None
    )
    return (
        isinstance(event_transition, dict)
        and event_transition.get("status") == "tracking"
        and event_transition.get("current_state") == "event_choice"
        and event_transition.get("last_action_id") in {
            "event_choice.top",
            "event_choice.bottom",
            "event_choice.dialogue_next",
        }
        and type(source_sha256) is str
        and len(source_sha256) == 64
        and not any(char not in "0123456789abcdef" for char in source_sha256)
        and event_transition.get("expected_next_states")
        == list(POST_ACTION_ROUTE_SUCCESSORS)
    )


def _event_turn_authority_from_capture(
    *,
    event_report: dict[str, Any],
    event_dir: Path,
    current_turn_index: int | None,
) -> tuple[TurnAuthorityBundle | None, str | None]:
    capture = event_report.get("formal_capture")
    if capture is None:
        return None, None
    if not isinstance(capture, dict) or type(current_turn_index) is not int:
        return None, "event_shadow_formal_capture_invalid"
    required = {
        "schema_version",
        "run_session_id",
        "generation",
        "global_action_turn",
        "game_period",
        "page_state",
        "source_artifact_path",
        "source_frame_sha256",
        "capture_ttl_turns",
        "expires_after_global_action_turn",
        "capture_metadata_sha256",
    }
    if set(capture) != required:
        return None, "event_shadow_formal_capture_schema_invalid"
    metadata_sha256 = capture["capture_metadata_sha256"]
    material = {key: value for key, value in capture.items() if key != "capture_metadata_sha256"}
    if (
        not isinstance(metadata_sha256, str)
        or metadata_sha256 != _canonical_sha256(material)
        or capture["schema_version"] != "uma.event_choice_formal_capture.v1"
        or not isinstance(capture["run_session_id"], str)
        or not capture["run_session_id"]
        or type(capture["generation"]) is not int
        or capture["generation"] <= 0
        or capture["global_action_turn"] != current_turn_index
        or capture["game_period"] != "unknown"
        or capture["page_state"] != "event_choice"
        or capture["capture_ttl_turns"] != 0
        or capture["expires_after_global_action_turn"] != current_turn_index
        or not isinstance(capture["source_frame_sha256"], str)
        or len(capture["source_frame_sha256"]) != 64
        or any(char not in "0123456789abcdef" for char in capture["source_frame_sha256"])
        or not isinstance(capture["source_artifact_path"], str)
    ):
        return None, "event_shadow_formal_capture_invalid"
    try:
        artifact_path = Path(capture["source_artifact_path"]).resolve(strict=True)
        expected_path = (event_dir / "event_choice_step_001.png").resolve(strict=True)
        artifact_sha256 = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    except OSError:
        return None, "event_shadow_formal_capture_artifact_unreadable"
    if artifact_path != expected_path:
        return None, "event_shadow_formal_capture_path_mismatch"
    if artifact_sha256 != capture["source_frame_sha256"]:
        return None, "event_shadow_formal_capture_sha_mismatch"
    try:
        return (
            build_turn_authority_bundle(
                run_session_id=capture["run_session_id"],
                generation=capture["generation"],
                global_action_turn=capture["global_action_turn"],
                game_period=capture["game_period"],
                source_frame_sha256=capture["source_frame_sha256"],
                perception_packet_sha256=_canonical_sha256(material),
                condition_authority_sha256=None,
                goal_ledger_sha256=None,
                race_plan_sha256=None,
                training_packet_sha256=None,
                scenario_packet_sha256=None,
                unknown_fields=(
                    "condition_authority_sha256",
                    "goal_ledger_sha256",
                    "race_plan_sha256",
                    "scenario_packet_sha256",
                    "training_packet_sha256",
                ),
                hazard_flags=(),
            ),
            None,
        )
    except ValueError:
        return None, "event_shadow_formal_capture_authority_invalid"
