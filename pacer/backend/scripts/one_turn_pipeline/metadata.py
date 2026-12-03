"""Build decision metadata and reliability evidence, then run and report the chosen action."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.capture_adapter import load_capture_group_raws
from core.auto_trainer.career_supervisor_turn import build_turn_authority_bundle
from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.perception_reliability import load_trusted_gate_authorization_registry_from_workspace
from core.auto_trainer.perception_reliability_builder import (
    build_perception_reliability_artifact,
    write_perception_reliability_artifact_exclusive,
)
from core.auto_trainer.pipeline_timing import timed_call
from core.auto_trainer.state import TRAINING_TYPES
from scripts.ug_parent_live_loop import main as live_loop_main
from .artifacts import _sha256_file
from .capture import _invoke_json_cli
from .observation import _LEGACY_FORMAL_CAPTURE_ERRORS
from .options import _live_loop_argv
from .paths import ROOT
from .ss_comparison import _record_standalone_deadline_execution
from .turn_state import PipelineTurn


def _build_structured_metadata(
    *,
    args: argparse.Namespace,
    state_context: dict[str, Any],
    state_context_paths: dict[str, str],
    sidecar_path: Path,
    condition_report_path: Path | None,
    scenario_stage: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if getattr(args, "structured_advisor_mode", "off") == "off":
        return None
    source_path_value = state_context_paths.get(
        "source_screenshot_path"
    )
    source_sha = state_context_paths.get(
        "source_screenshot_sha256"
    )
    if not source_path_value or not source_sha:
        raise ValueError("structured_advisor_source_frame_missing")
    source_path = Path(source_path_value)
    if _sha256_file(source_path) != source_sha:
        raise ValueError("structured_advisor_source_frame_mismatch")
    training_sha = _sha256_file(sidecar_path)
    condition_sha = (
        _sha256_file(condition_report_path)
        if condition_report_path is not None
        else state_context_paths["snapshot_sha256"]
    )
    scenario_sha = (
        scenario_stage.get("packet_sha256")
        if isinstance(scenario_stage, dict)
        else None
    )
    perception_material = {
        "source_frame_sha256": source_sha,
        "state_context_snapshot_sha256": (
            state_context_paths["snapshot_sha256"]
        ),
        "training_packet_sha256": training_sha,
        "condition_authority_sha256": condition_sha,
        "scenario_packet_sha256": scenario_sha,
    }
    perception_sha = hashlib.sha256(
        json.dumps(
            perception_material,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    game_period = state_context.get("game_calendar")
    if not isinstance(game_period, str) or not game_period.strip():
        game_period = f"global_turn_{args.turn_index}"
    return {
        "run_session_id": args.run_session_id,
        "generation": 1,
        "global_action_turn": args.turn_index,
        "game_period": game_period,
        "source_frame_path": str(source_path),
        "source_frame_sha256": source_sha,
        "perception_packet_sha256": perception_sha,
        "training_packet_sha256": training_sha,
        "condition_authority_sha256": condition_sha,
    }


def _prepare_perception_reliability_artifact(
    *,
    args: argparse.Namespace,
    manifest_path: Path,
    execution_root: Path,
    sidecar_path: Path,
    state_context: dict[str, Any],
    state_context_snapshot_path: Path,
    condition_report_path: Path | None,
    scenario_stage: dict[str, Any] | None,
) -> dict[str, Any]:
    """Persist same-turn reliability evidence before any decision loop."""

    try:
        raw_by_tab = load_capture_group_raws(
            manifest_path=manifest_path,
            execution_root=execution_root,
            actual_group_id=args.actual_group_id,
            formal_capture=True,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        reason = str(exc)
        legacy_missing = any(
            reason.startswith(prefix)
            for prefix in _LEGACY_FORMAL_CAPTURE_ERRORS
        )
        if args.mode == "dry-run" and legacy_missing:
            return {
                "status": "unavailable",
                "reason": "legacy_formal_capture_provenance_missing",
            }
        raise ValueError(
            f"formal_five_tab_provenance_required:{reason}"
        ) from exc

    frames = {
        tab: str(raw_by_tab[tab]["sha256"]).lower()
        for tab in TRAINING_TYPES
    }
    try:
        sidecar_bytes = _io(sidecar_path).read_bytes()
        sidecar = json.loads(sidecar_bytes.decode("utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("perception_sidecar_invalid") from exc
    if not isinstance(sidecar, dict):
        raise ValueError("perception_sidecar_invalid")
    training_sha = hashlib.sha256(sidecar_bytes).hexdigest()
    snapshot_sha = _sha256_file(state_context_snapshot_path)
    condition_sha = (
        _sha256_file(condition_report_path)
        if condition_report_path is not None
        else snapshot_sha
    )
    scenario_sha = (
        scenario_stage.get("packet_sha256")
        if isinstance(scenario_stage, dict)
        else None
    )
    if scenario_sha is not None and (
        not isinstance(scenario_sha, str)
        or len(scenario_sha) != 64
        or any(char not in "0123456789abcdef" for char in scenario_sha)
    ):
        raise ValueError("scenario_packet_sha256_invalid")
    perception_material = {
        "raw_frame_sha256_by_tab": frames,
        "state_context_snapshot_sha256": snapshot_sha,
        "training_packet_sha256": training_sha,
        "condition_authority_sha256": condition_sha,
        "scenario_packet_sha256": scenario_sha,
    }
    perception_sha = hashlib.sha256(
        json.dumps(
            perception_material,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    game_period = state_context.get("game_calendar")
    if not isinstance(game_period, str) or not game_period.strip():
        game_period = f"global_turn_{args.turn_index}"
    unknown_fields = [
        "goal_ledger_sha256",
        "race_plan_sha256",
    ]
    if scenario_sha is None:
        unknown_fields.append("scenario_packet_sha256")
    authority = build_turn_authority_bundle(
        run_session_id=args.run_session_id,
        generation=1,
        global_action_turn=args.turn_index,
        game_period=game_period,
        source_frame_sha256=frames["speed"],
        perception_packet_sha256=perception_sha,
        condition_authority_sha256=condition_sha,
        goal_ledger_sha256=None,
        race_plan_sha256=None,
        training_packet_sha256=training_sha,
        scenario_packet_sha256=scenario_sha,
        unknown_fields=tuple(unknown_fields),
        hazard_flags=(),
    )
    gate_registry = (
        load_trusted_gate_authorization_registry_from_workspace(ROOT)
    )
    if not gate_registry.is_production_trusted:
        raise ValueError("trusted_perception_gate_registry_unavailable")
    artifact = build_perception_reliability_artifact(
        sidecar=sidecar,
        raw_frame_sha256_by_tab=frames,
        authority=authority,
        gate_registry=gate_registry,
        turn_id=args.actual_group_id,
    )
    output_path = execution_root / "perception_reliability.json"
    artifact_sha = write_perception_reliability_artifact_exclusive(
        output_path,
        artifact,
    )
    authority_path = execution_root / "perception_authority.json"
    _io(authority_path).write_text(
        json.dumps(authority.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    frames_path = execution_root / "perception_frames.json"
    _io(frames_path).write_text(
        json.dumps(frames, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "status": "available",
        "path": str(output_path),
        "sha256": artifact_sha,
        "authority_path": str(authority_path),
        "frames_path": str(frames_path),
        "authority_bundle_sha256": authority.bundle_sha256,
        "perception_packet_sha256": perception_sha,
        "turn_authority": authority.to_dict(),
    }


def _decide_and_report(turn: PipelineTurn):
    args = turn.args
    capture_report = turn.capture_report
    condition_context = turn.condition_context
    execution_root = turn.execution_root
    manifest_path = turn.manifest_path
    provider_stage = turn.provider_stage
    sidecar_report = turn.sidecar_report
    state_context = turn.state_context
    state_context_paths = turn.state_context_paths
    training_page_observation_report = turn.training_page_observation_report
    structured_metadata = _build_structured_metadata(
        args=args,
        state_context=state_context,
        state_context_paths=state_context_paths,
        sidecar_path=turn.sidecar_path,
        condition_report_path=(
            Path(args.condition_report_json)
            if args.condition_report_json
            else None
        ),
        scenario_stage=turn.scenario_stage,
    )
    condition_report_path = (
        Path(args.condition_report_json)
        if args.condition_report_json
        else None
    )
    perception_reliability_stage = (
        _prepare_perception_reliability_artifact(
            args=args,
            manifest_path=manifest_path,
            execution_root=execution_root,
            sidecar_path=turn.sidecar_path,
            state_context=state_context,
            state_context_snapshot_path=turn.state_context_snapshot_path,
            condition_report_path=condition_report_path,
            scenario_stage=turn.scenario_stage,
        )
    )
    live_loop_report, live_loop_code = timed_call('training_decide_and_execute',_invoke_json_cli,
        live_loop_main,
        _live_loop_argv(
            args=args,
            manifest_path=manifest_path,
            execution_root=execution_root,
            sidecar_path=turn.sidecar_path,
            training_page_observation_path=turn.training_page_observation_path,
            state_context_snapshot_path=turn.state_context_snapshot_path,
            condition_report_path=condition_report_path,
            require_explicit_condition_probe=args.require_explicit_condition_probe,
            structured_metadata=structured_metadata,
            perception_reliability_stage=perception_reliability_stage,
        ),
        formal_condition_binding_key=turn.formal_condition_binding_key,
        control_driver=turn.control_driver,
        frame_safety_analyzer=getattr(args, "_safety_analyzer", None),
    )
    _record_standalone_deadline_execution(args,live_loop_report.get('execution')or{})
    if live_loop_code != 0 or not live_loop_report.get("is_valid"):
        return (
            {
                "is_valid": False,
                "status": "live_loop_failed",
                "stages": {
                    "capture": capture_report,
                    "sidecar": sidecar_report,
                    "training_page_observation": training_page_observation_report,
                    "perception_reliability": perception_reliability_stage,
                    **({"scenario": turn.scenario_stage} if turn.scenario_stage else {}),
                    "live_loop": live_loop_report,
                    **({"state_context_provider": provider_stage} if provider_stage else {}),
                    **({"condition_context": condition_context["metadata"]} if condition_context else {}),
                },
            },
            2,
        )

    control_stopped = live_loop_report.get("status") == "control_stopped"
    deadline_stopped = "goal_deadline_unresolved" in live_loop_report.get("decision", {}).get("risk_flags", [])
    report = {
        "is_valid": True,
        "status": "control_stopped" if control_stopped else "goal_deadline_unresolved" if deadline_stopped else "completed",
        **({"turn_consumed": False, "goal_deadline": {
            "reason": "no_executable_ss" if turn.ss_report is not None else "missing_ss_evidence",
            "supporter_goal": turn.larc_supporter_goal,
        }} if deadline_stopped else {}),
        "stages": {
            "capture": capture_report,
            **({"larc_ss": turn.ss_report} if turn.ss_report is not None else {}),
            "sidecar": sidecar_report,
            "training_page_observation": training_page_observation_report,
            "perception_reliability": perception_reliability_stage,
            **({"scenario": turn.scenario_stage} if turn.scenario_stage else {}),
            "live_loop": live_loop_report,
            **({"state_context_provider": provider_stage} if provider_stage else {}),
            **({"condition_context": condition_context["metadata"]} if condition_context else {}),
        },
        "artifacts": {
            "manifest_path": str(manifest_path),
            "sidecar_path": str(turn.sidecar_path),
            "training_page_observation_path": str(turn.training_page_observation_path),
            "run_dir": str(Path(args.run_dir)),
            "state_context_source_path": state_context_paths["source_path"],
            "state_context_source_sha256": state_context_paths["source_sha256"],
            "state_context_snapshot_path": state_context_paths["snapshot_path"],
            "state_context_snapshot_sha256": state_context_paths["snapshot_sha256"],
            **(
                {
                    "perception_reliability_path": (
                        perception_reliability_stage["path"]
                    ),
                    "perception_reliability_sha256": (
                        perception_reliability_stage["sha256"]
                    ),
                    "perception_authority_bundle_sha256": (
                        perception_reliability_stage[
                            "authority_bundle_sha256"
                        ]
                    ),
                }
                if perception_reliability_stage["status"] == "available"
                else {}
            ),
            **(
                {
                    "condition_report_path": condition_context["metadata"]["source"]["report_path"],
                    "condition_report_sha256": condition_context["metadata"]["source"]["report_sha256"],
                    "condition_provenance": condition_context["metadata"]["provenance"],
                }
                if condition_context
                else {}
            ),
            **(
                {
                    "state_context_provider_path": state_context_paths["provider_path"],
                    "source_screenshot_path": state_context_paths["source_screenshot_path"],
                    "source_screenshot_sha256": state_context_paths["source_screenshot_sha256"],
                }
                if provider_stage
                else {}
            ),
        },
    }
    if turn.quality_gate is not None:
        report["quality_gate"] = turn.quality_gate
    if control_stopped:
        report["control_boundary"] = live_loop_report.get("control_boundary")
    return (report, 0)
