"""Index candidate turn records and resolve canonical packets."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_v2 import TurnRecordIndexV2


def _normalize_game_state(hooks, game_state: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(game_state)
    stats = normalized.get("current_stats") if isinstance(normalized.get("current_stats"), dict) else {}
    normalized["current_stats"] = {key: stats.get(key) for key in hooks._STAT_KEYS}
    return normalized


def _relative_debug_evidence(hooks, turn_dir: Path, workspace_root: str | Path) -> list[str]:
    workspace = hooks.Path(workspace_root).resolve()
    evidence: list[str] = []
    try:
        candidates = hooks._rglob(turn_dir, "*")
        for path in candidates:
            if not hooks._io(path).is_file() or path.name in {"turn_packet.json", "support_progress.json", "outing_progress.json"}:
                continue
            if path.suffix.lower() not in {".json", ".png", ".jpg", ".jpeg"}:
                continue
            resolved = path.resolve()
            if workspace not in resolved.parents:
                continue
            evidence.append(str(resolved.relative_to(workspace)))
    except OSError:
        return []
    return sorted(evidence)[:50]


def _summarize_safety(execution: dict[str, Any]) -> dict[str, Any]:
    checks = execution.get("safety_checks") if isinstance(execution.get("safety_checks"), list) else []
    return {"status": "unknown" if not checks else "observed", "checks": checks}


def _turn_index(hooks, turn_dir: Path, turn: dict[str, Any]) -> int | None:
    value = (turn.get("game_state") or {}).get("turn_index")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    match = hooks.re.search(r"(?:^|_)turn_?(\d+)(?:_|$)", turn_dir.name)
    if match is not None:
        return int(match.group(1))
    key = hooks._turn_sort_key(turn_dir)[0]
    return key if key != 999999 else None


def _packet_for_candidate(
    hooks,
    run_dir: Path,
    turn_dir: Path,
    turn_index: int,
    workspace_root: str | Path,
    legacy: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    packet, status = hooks._packet_for_turn(
        run_dir,
        turn_dir,
        turn_index,
        workspace_root,
        legacy=legacy,
    )
    if status == "reliable":
        return packet, status
    rebound = dict(packet)
    rebound["identity"] = {"run_id": run_dir.name, "turn_index": turn_index}
    return rebound, status


def _candidate_has_complete_training_evidence(
    hooks,
    packet: dict[str, Any],
    *,
    workspace_root: str | Path,
) -> bool:
    evidence = hooks.build_training_evidence(
        packet,
        turn_packet_sha256=hooks.packet_sha256(packet),
        workspace_root=workspace_root,
    )
    return evidence.get("status") == "reliable"


def _source_priority(run_dir: Path, turn_dir: Path) -> tuple[int, float, str]:
    try:
        relative = turn_dir.resolve().relative_to(run_dir.resolve())
    except (OSError, ValueError):
        return (-1, -1.0, "")
    first = relative.parts[0] if relative.parts else ""
    if first == "turns":
        rank = 0
    elif first == "supervisor_runs":
        rank = 1
    elif first.startswith("supervisor_continuation_"):
        rank = 2
    else:
        rank = 1
    try:
        modified = turn_dir.stat().st_mtime
    except OSError:
        modified = -1.0
    return rank, modified, relative.as_posix()


def _turn_record_groups(
    hooks,
    run_dir: Path,
    workspace_root: str | Path,
    *,
    turn_index: int | None = None,
) -> dict[int, list[dict[str, Any]]]:
    groups: dict[int, list[dict[str, Any]]] = {}
    run_root = run_dir.resolve()
    for turn_dir in hooks.find_turn_dirs(run_dir):
        if not hooks._is_within(turn_dir, run_root):
            continue
        named_index = hooks._turn_index(turn_dir, {})
        if turn_index is not None and named_index is not None and named_index != turn_index:
            continue
        legacy = hooks.summarize_turn(turn_dir, workspace_root=workspace_root)
        index = named_index if named_index is not None else hooks._turn_index(turn_dir, legacy)
        if index is None or (turn_index is not None and index != turn_index):
            continue
        packet, packet_status = hooks._packet_for_candidate(
            run_dir,
            turn_dir,
            index,
            workspace_root,
            legacy,
        )
        complete = packet_status != "conflict" and hooks._candidate_has_complete_training_evidence(
            packet,
            workspace_root=workspace_root,
        )
        try:
            source_path = turn_dir.resolve().relative_to(run_root).as_posix()
        except (OSError, ValueError):
            continue
        groups.setdefault(index, []).append(
            {
                "turn_dir": turn_dir,
                "packet": packet,
                "packet_status": packet_status,
                "complete": complete,
                "source_turn_id": turn_dir.name,
                "source_path": source_path,
                "source_priority": hooks._source_priority(run_dir, turn_dir),
            }
        )
    for versions in groups.values():
        versions.sort(key=lambda version: version["source_priority"])
    return groups


def _select_turn_record(versions: list[dict[str, Any]]) -> dict[str, Any]:
    complete = [version for version in versions if version["complete"]]
    non_conflict = [version for version in versions if version["packet_status"] != "conflict"]
    return (complete or non_conflict or versions)[-1]


def _evidence_versions(hooks, versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "source_turn_id": version["source_turn_id"],
            "source_path": version["source_path"],
            "packet_status": version["packet_status"],
            "complete": version["complete"],
            "turn_packet_sha256": hooks.packet_sha256(version["packet"]),
        }
        for version in versions
    ]


def _extra_timeline_events(hooks, run_dir: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not run_dir.is_dir():
        return events
    for path in run_dir.iterdir():
        if not path.is_dir() or not hooks._is_within(path, run_dir):
            continue
        index = hooks._turn_index(path, {})
        name = path.name.lower()
        action = "event" if "event" in name else "race" if "race" in name else None
        if index is None or action is None:
            continue
        events.append({
            "turn_index": index,
            "timeline_kind": "event",
            "event_id": path.name,
            "event_label": path.name.replace("_", " "),
            "action_type": action,
        })
    return sorted(events, key=lambda event: (event["turn_index"], event["event_id"]))


def build_turn_record_index_v2(
    hooks,
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
) -> TurnRecordIndexV2:
    """Build one bounded snapshot for a single dashboard request.

    Callers that need a timeline plus several details can pass this object back to
    both builders.  The object is intentionally not stored outside the request.
    """
    run = hooks.Path(run_dir).resolve()
    workspace = hooks.Path(workspace_root).resolve()
    return hooks.TurnRecordIndexV2(
        run_root=run,
        workspace_root=workspace,
        groups=hooks._turn_record_groups(run, workspace),
        events=tuple(hooks._extra_timeline_events(run)),
    )


def _validated_turn_record_index(
    hooks,
    run_dir: Path,
    workspace_root: str | Path,
    index: TurnRecordIndexV2 | None,
) -> TurnRecordIndexV2 | None:
    if index is None:
        return None
    run = run_dir.resolve()
    workspace = hooks.Path(workspace_root).resolve()
    if not isinstance(index, hooks.TurnRecordIndexV2) or index.run_root != run or index.workspace_root != workspace:
        raise hooks.DashboardLookupError("turn_record_index_mismatch")
    for versions in index.groups.values():
        for version in versions:
            turn_dir = version.get("turn_dir") if isinstance(version, dict) else None
            if not isinstance(turn_dir, hooks.Path) or not hooks._is_within(turn_dir, run):
                raise hooks.DashboardLookupError("turn_record_index_invalid")
    return index


def canonical_turn_packet(
    hooks,
    turn_dir: str | Path,
    workspace_root: str | Path,
    *,
    legacy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = hooks.Path(turn_dir)
    legacy = legacy if isinstance(legacy, dict) else hooks.summarize_turn(path, workspace_root=workspace_root)
    index = hooks._turn_index(path, legacy)
    game_state = hooks._normalize_game_state(legacy.get("game_state") if isinstance(legacy.get("game_state"), dict) else {})
    execution = legacy.get("execution") if isinstance(legacy.get("execution"), dict) else {}
    return {
        "identity": {"run_id": path.parent.parent.name if path.parent.name == "turns" else path.parent.name, "turn_index": index},
        "game_state": game_state,
        "current_screenshot": legacy.get("current_screenshot"),
        "capture": legacy.get("capture") if isinstance(legacy.get("capture"), dict) else {},
        "support_progress": hooks._load_tracker_or_unknown(path, "support_progress.json"),
        "outing_progress": hooks._load_tracker_or_unknown(path, "outing_progress.json"),
        "condition": hooks._load_condition_summary_or_unknown(path),
        "decision": legacy.get("decision") if isinstance(legacy.get("decision"), dict) else {},
        "safety_gate": hooks._summarize_safety(execution),
        "execution": execution,
        "post_action": hooks._load_json(path / "post_action.json") or {},
        "debug_evidence": hooks._relative_debug_evidence(path, workspace_root),
    }


def packet_sha256(hooks, packet: dict[str, Any]) -> str:
    encoded = hooks.json.dumps(packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hooks.hashlib.sha256(encoded).hexdigest()


def _conflict_packet(hooks, run_dir: Path, turn_index: int) -> dict[str, Any]:
    return {
        "identity": {"run_id": run_dir.name, "turn_index": turn_index},
        "game_state": {"current_stats": {key: None for key in hooks._STAT_KEYS}},
        "current_screenshot": None,
        "capture": {},
        "support_progress": hooks._unknown_progress(),
        "outing_progress": hooks._unknown_progress(),
        "condition": hooks._unknown_condition_summary(),
        "decision": {},
        "safety_gate": {"status": "conflict"},
        "execution": {},
        "post_action": {},
        "debug_evidence": [],
    }


def _packet_for_turn(
    hooks,
    run_dir: Path,
    turn_dir: Path,
    turn_index: int,
    workspace_root: str | Path,
    *,
    legacy: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    stored = hooks._load_json(turn_dir / "turn_packet.json")
    if stored is not None:
        packet = stored.get("packet")
        stored_hash = stored.get("turn_packet_sha256")
        identity = packet.get("identity") if isinstance(packet, dict) else None
        condition = packet.get("condition") if isinstance(packet, dict) else None
        if (
            stored.get("schema_version") == "ug_parent_dashboard.v2.turn_packet"
            and isinstance(packet, dict)
            and isinstance(identity, dict)
            and identity.get("run_id") == run_dir.name
            and identity.get("turn_index") == turn_index
            and condition == hooks._load_condition_summary_or_unknown(turn_dir)
            and isinstance(stored_hash, str)
            and hooks.packet_sha256(packet) == stored_hash
        ):
            return packet, "reliable"
        return hooks._conflict_packet(run_dir, turn_index), "conflict"
    return hooks.canonical_turn_packet(turn_dir, workspace_root, legacy=legacy), "partial"


def _find_turn_dir(hooks, run_dir: Path, turn_index: int, workspace_root: str | Path) -> Path:
    if not isinstance(turn_index, int) or isinstance(turn_index, bool) or turn_index < 0:
        raise hooks.DashboardLookupError("turn_not_found")
    for turn_dir in hooks.find_turn_dirs(run_dir):
        turn = hooks.summarize_turn(turn_dir, workspace_root=workspace_root)
        if hooks._turn_index(turn_dir, turn) == turn_index:
            return turn_dir
    raise hooks.DashboardLookupError("turn_not_found")


def _action_type(decision: dict[str, Any]) -> str:
    action = str(decision.get("action") or "").lower()
    if action in {"train", "training"}:
        return "training"
    if action in {"race", "event", "rest", "skill"}:
        return action
    return "none" if not action else "unknown"
