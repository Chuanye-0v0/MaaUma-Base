"""Scenario for the one-turn UG parent pipeline."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.capture_adapter import load_capture_group_raws
from core.auto_trainer.grand_masters_scenario import (
    GRAND_MASTERS_ACTION_IDS,
    GrandMastersScenarioAdapter,
    GrandMastersScenarioRequest,
    GrandMastersTrainingPage,
)
from core.auto_trainer.progressive_route_controller import ProgressiveRouteController
from core.auto_trainer.progressive_route_graph import ProgressiveRouteGraph
from core.auto_trainer.progressive_route_policy import build_player_scenario_policy
from core.auto_trainer.progressive_route_session import ProgressiveRouteSession
from core.auto_trainer.state import TRAINING_TYPES
from .artifacts import _atomic_write_json, _sha256_file
from .paths import ROOT
from .provider import _validate_progressive_scenario_paths
from .turn_state import PipelineTurn


def _prepare_progressive_scenario(
    controller: ProgressiveRouteController,
    pages: tuple[GrandMastersTrainingPage, ...],
    policy_id: str,
    audit_out: Path,
):
    """Bind five structured pages and choose only through a finite local policy."""
    if not isinstance(controller, ProgressiveRouteController):
        raise TypeError("controller must be ProgressiveRouteController")
    if not isinstance(pages, tuple) or len(pages) != len(TRAINING_TYPES) or any(
        not isinstance(page, GrandMastersTrainingPage) for page in pages
    ):
        raise TypeError("pages must be structured GrandMastersTrainingPage records")
    if (
        {page.training_type for page in pages} != set(TRAINING_TYPES)
        or len({page.source_frame_sha256 for page in pages}) != len(TRAINING_TYPES)
    ):
        raise TypeError("pages must be structured GrandMastersTrainingPage records")
    adapter = GrandMastersScenarioAdapter(
        player_policy=build_player_scenario_policy(policy_id)
    )
    session = controller.session
    recollection = session.scenario_recollection_required
    source_frame_sha256 = (
        pages[-1].source_frame_sha256
        if recollection
        else session.last_observation_sha256
    )
    if source_frame_sha256 is None:
        raise ValueError("scenario source frame is unavailable")
    request = GrandMastersScenarioRequest(
        run_session_id=session.run_session_id,
        transition_version=session.transition_version,
        generation=session.scenario_generation + (1 if recollection else 0),
        source_frame_sha256=source_frame_sha256,
        current_node_id=session.current_node_id,
        training_pages=pages,
        usable_goddess_action_ids=GRAND_MASTERS_ACTION_IDS[1:],
        goddess_availability_known=True,
    )
    packet = (
        controller.build_recollected_scenario_packet(adapter=adapter, request=request)
        if recollection
        else controller.build_scenario_packet(adapter=adapter, request=request)
    )
    decision = controller.choose_and_commit_scenario_action(
        adapter=adapter,
        packet=packet,
        recollection=recollection,
    )
    audit = {
        "schema": "uma.progressive_scenario_preparation.v1",
        "run_session_id": session.run_session_id,
        "policy_id": policy_id,
        "packet": packet.to_dict(),
        "decision": {
            "action_id": decision.action_id,
            "packet_sha256": decision.packet_sha256,
            "source": decision.source,
            "confidence": decision.confidence,
            "invalidates_collection": decision.invalidates_collection,
        },
        "session_transition_version": session.transition_version,
        "scenario_recollection_required": session.scenario_recollection_required,
    }
    audit["audit_sha256"] = hashlib.sha256(
        json.dumps(
            audit,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    _atomic_write_json(audit_out, audit)
    return decision


def _load_progressive_training_pages(
    sidecar_path: Path,
    *,
    state_context: dict[str, Any],
    expected_frame_sha256: dict[str, str],
) -> tuple[GrandMastersTrainingPage, ...]:
    try:
        payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("progressive scenario sidecar is invalid") from exc
    options = payload.get("training_options") if isinstance(payload, dict) else None
    if not isinstance(options, list) or len(options) != len(TRAINING_TYPES):
        raise ValueError("progressive scenario requires exactly five training pages")
    mood_value = state_context.get("mood", state_context.get("motivation"))
    mood = mood_value if type(mood_value) is str and mood_value else None
    pages: list[GrandMastersTrainingPage] = []
    for option in options:
        if not isinstance(option, dict):
            raise ValueError("progressive scenario training option is invalid")
        raw_data = option.get("raw_data")
        capture = raw_data.get("capture") if isinstance(raw_data, dict) else None
        source_sha256 = capture.get("sha256") if isinstance(capture, dict) else None
        if type(source_sha256) is not str:
            raise ValueError("progressive scenario page lacks source frame SHA")
        training_type = option.get("training_type")
        if (
            type(training_type) is not str
            or expected_frame_sha256.get(training_type) != source_sha256
        ):
            raise ValueError("progressive scenario page SHA does not match capture manifest")
        pages.append(
            GrandMastersTrainingPage.from_training_data(
                source_sha256,
                option,
                mood=mood,
            )
        )
    if {page.training_type for page in pages} != set(TRAINING_TYPES):
        raise ValueError("progressive scenario training page types are incomplete")
    if len({page.source_frame_sha256 for page in pages}) != len(TRAINING_TYPES):
        raise ValueError("progressive scenario training page frames must be distinct")
    return tuple(pages)


def _apply_progressive_scenario(turn: PipelineTurn):
    args = turn.args
    manifest_path = turn.manifest_path
    turn.scenario_stage = None
    if args.progressive_route_session:
        session_path = Path(args.progressive_route_session)
        audit_path = Path(args.scenario_audit_out)
        _validate_progressive_scenario_paths(
            session_path=session_path,
            audit_path=audit_path,
            protected_paths={
                "manifest": manifest_path,
                "sidecar": turn.sidecar_path,
                "training_page_observation": turn.training_page_observation_path,
                "state_context_snapshot": turn.state_context_snapshot_path,
                "state_context_source": turn.state_context_source_path,
            },
        )
        session = ProgressiveRouteSession.load(session_path)
        if session.run_session_id != args.run_session_id:
            raise ValueError("progressive route session run_session_id mismatch")
        pages = _load_progressive_training_pages(
            turn.sidecar_path,
            state_context=turn.state_context,
            expected_frame_sha256={
                training_type: raw["sha256"]
                for training_type, raw in load_capture_group_raws(
                    manifest_path=manifest_path,
                    execution_root=turn.execution_root,
                    actual_group_id=args.actual_group_id,
                    formal_capture=True,
                ).items()
            },
        )
        controller = ProgressiveRouteController(
            ProgressiveRouteGraph.load(
                ROOT / "config" / "progressive_route_grand_masters.json"
            ),
            session,
        )
        decision = _prepare_progressive_scenario(
            controller,
            pages,
            args.scenario_policy_id,
            audit_path,
        )
        session.save(session_path)
        turn.scenario_stage = {
            "is_valid": True,
            "policy_id": args.scenario_policy_id,
            "action_id": decision.action_id,
            "packet_sha256": decision.packet_sha256,
            "invalidates_collection": decision.invalidates_collection,
            "audit_path": str(audit_path),
            "audit_sha256": _sha256_file(audit_path),
            "performed": False,
        }
        if decision.action_id != "scenario.hold":
            return (
                {
                    "is_valid": True,
                    "status": "scenario_recollection_required",
                    "action_id": decision.action_id,
                    "stages": {
                        "capture": turn.capture_report,
                        "sidecar": turn.sidecar_report,
                        "training_page_observation": turn.training_page_observation_report,
                        "scenario": turn.scenario_stage,
                    },
                },
                0,
            )
