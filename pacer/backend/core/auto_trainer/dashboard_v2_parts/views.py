"""Build turn detail and timeline views from the evidence index."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_v2 import TurnRecordIndexV2


def build_turn_detail_v2(
    hooks,
    run_dir: str | Path,
    turn_index: int,
    *,
    workspace_root: str | Path,
    deck_manifest_path: str | Path | None = None,
    turn_record_index: TurnRecordIndexV2 | None = None,
) -> dict[str, Any]:
    run = hooks.Path(run_dir)
    index = hooks._validated_turn_record_index(run, workspace_root, turn_record_index)
    groups = index.groups if index is not None else hooks._turn_record_groups(
        run,
        workspace_root,
        turn_index=turn_index,
    )
    versions = groups.get(turn_index)
    if not versions:
        raise hooks.DashboardLookupError("turn_not_found")
    selected = hooks._select_turn_record(versions)
    turn_dir = selected["turn_dir"]
    packet = selected["packet"]
    packet_status = selected["packet_status"]
    turn_packet_sha256 = hooks.packet_sha256(packet)
    progress = hooks.build_progress_snapshot(
        run,
        turn_dir,
        deck_manifest_path=deck_manifest_path or hooks._DEFAULT_DECK_MANIFEST,
    )
    return {
        "schema_version": "ug_parent_dashboard.v2.turn_detail",
        "packet_status": packet_status,
        "evidence_versions": hooks._evidence_versions(versions),
        "selected_evidence_version": hooks._evidence_versions([selected])[0],
        "event_choice_shadow_audit": hooks._load_event_choice_shadow_audit(turn_dir),
        "perception_reliability": hooks._load_perception_reliability_audit(
            turn_dir,
            run_dir=run,
            packet=packet,
            packet_status=packet_status,
            workspace_root=workspace_root,
            expected_turn_index=turn_index,
        ),
        **packet,
        "turn_packet_sha256": turn_packet_sha256,
        "training_evidence": hooks.build_training_evidence(
            packet,
            turn_packet_sha256=turn_packet_sha256,
            workspace_root=workspace_root,
            archived_image_paths=hooks._archived_training_image_paths(
                turn_dir,
                packet,
                turn_packet_sha256=turn_packet_sha256,
                workspace_root=workspace_root,
            ),
        ),
        "support_progress": progress["support_progress"],
        "outing_progress": progress["outing_progress"],
        "career_race": hooks._build_career_race_view(run, turn_index),
    }


def build_timeline_v2(
    hooks,
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
    turn_record_index: TurnRecordIndexV2 | None = None,
) -> dict[str, Any]:
    run = hooks.Path(run_dir)
    index = hooks._validated_turn_record_index(run, workspace_root, turn_record_index)
    index = index or hooks.build_turn_record_index_v2(run, workspace_root=workspace_root)
    race_context = hooks._load_race_calendar_context(run)
    points = []
    groups = index.groups
    for point_turn_index, versions in groups.items():
        selected = hooks._select_turn_record(versions)
        packet = selected["packet"]
        evidence_status = selected["packet_status"]
        game_state = packet.get("game_state") if isinstance(packet.get("game_state"), dict) else {}
        decision = packet.get("decision") if isinstance(packet.get("decision"), dict) else {}
        execution = packet.get("execution") if isinstance(packet.get("execution"), dict) else {}
        action = hooks._action_type(decision)
        if execution.get("performed") is True:
            status = "executed"
        elif decision.get("action"):
            status = "planned"
        elif action == "none":
            status = "no_action"
        else:
            status = "unknown"
        points.append({
            "turn_index": point_turn_index,
            "timeline_kind": "action",
            "period_text": game_state.get("period_text"),
            "action_type": action,
            "action_target": decision.get("target"),
            "status": status,
            "evidence_status": evidence_status,
            "turn_packet_sha256": hooks.packet_sha256(packet),
            "race_calendar": hooks._timeline_race_entries(
                race_context,
                point_turn_index,
            ),
            "race_schedule_status": hooks._race_schedule_status_for_turn(
                run,
                point_turn_index,
            ),
            "evidence_version_count": len(versions),
        })
    for event in index.events:
        versions = groups.get(event["turn_index"], [])
        selected = hooks._select_turn_record(versions) if versions else None
        points.append({
            "turn_index": event["turn_index"],
            "timeline_kind": "event",
            "event_id": event["event_id"],
            "event_label": event["event_label"],
            "period_text": None,
            "action_type": event["action_type"],
            "action_target": None,
            "status": "observed",
            "evidence_status": selected["packet_status"] if selected else "event_only",
            "turn_packet_sha256": hooks.packet_sha256(selected["packet"]) if selected else None,
            "race_calendar": hooks._timeline_race_entries(race_context, event["turn_index"]),
            "race_schedule_status": hooks._race_schedule_status_for_turn(run, event["turn_index"]),
            "evidence_version_count": len(versions),
        })
    points.sort(key=lambda point: (point["turn_index"], 0 if point["timeline_kind"] == "action" else 1, point.get("event_id", "")))
    return {"schema_version": "ug_parent_dashboard.v2.timeline", "run_id": run.name, "points": points}
