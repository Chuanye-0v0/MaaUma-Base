"""Decode ledger views and calculate canonical JSON digests."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import CareerGoal, CareerGoalLedger


def _view_dict(
    *,
    run_session_id: str,
    revision: int,
    observed_turn: int,
    goals: tuple[CareerGoal, ...],
    race_results: tuple[Mapping[str, object], ...],
) -> dict[str, object]:
    return {
        "run_session_id": run_session_id,
        "revision": revision,
        "observed_turn": observed_turn,
        "goals": [goal.to_dict() for goal in goals],
        "race_results": [dict(result) for result in race_results],
    }


def _validate_view(hooks, view: object) -> None:
    if not isinstance(view, hooks.Mapping) or frozenset(view) != hooks._VIEW_KEYS:
        raise hooks.CareerGoalLedgerError("ledger_view_invalid")
    hooks._require_nonempty_string(view["run_session_id"], "ledger_view_invalid")
    hooks._require_positive_int(view["revision"], "ledger_view_invalid")
    hooks._require_nonnegative_int(view["observed_turn"], "ledger_view_invalid")
    if type(view["goals"]) is not list or type(view["race_results"]) is not list:
        raise hooks.CareerGoalLedgerError("ledger_view_invalid")
    for raw_goal in view["goals"]:
        hooks._goal_from_dict(raw_goal)
    for result in view["race_results"]:
        hooks._validate_stored_race_result(result)


def _ledger_from_payload(hooks, payload: object) -> CareerGoalLedger:
    if not isinstance(payload, hooks.Mapping) or frozenset(payload) != hooks._TOP_LEVEL_KEYS:
        raise hooks.CareerGoalLedgerError("ledger_payload_invalid")
    if payload["schema_version"] != hooks.SCHEMA_VERSION:
        raise hooks.CareerGoalLedgerError("ledger_schema_invalid")
    if type(payload["goals"]) is not list or type(payload["race_results"]) is not list:
        raise hooks.CareerGoalLedgerError("ledger_payload_invalid")
    if type(payload["revisions"]) is not list:
        raise hooks.CareerGoalLedgerError("ledger_payload_invalid")
    goals = tuple(hooks._goal_from_dict(item) for item in payload["goals"])
    if any(not isinstance(item, hooks.Mapping) for item in payload["race_results"]):
        raise hooks.CareerGoalLedgerError("ledger_payload_invalid")
    if any(not isinstance(item, hooks.Mapping) for item in payload["revisions"]):
        raise hooks.CareerGoalLedgerError("ledger_payload_invalid")
    race_results = tuple(dict(item) for item in payload["race_results"])
    revisions = tuple(hooks._json_copy(item) for item in payload["revisions"])
    ledger = hooks.CareerGoalLedger(
        schema_version=str(payload["schema_version"]),
        run_session_id=payload["run_session_id"],
        revision=payload["revision"],
        observed_turn=payload["observed_turn"],
        goals=goals,
        race_results=race_results,
        revisions=revisions,
        current_view_sha256=payload["current_view_sha256"],
    )
    return ledger


def _goal_from_dict(hooks, value: object) -> CareerGoal:
    if not isinstance(value, hooks.Mapping):
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    keys = (
        hooks._GOAL_KEYS | {"target_race_id", "remaining_turns"}
        if value.get("goal_kind") == "named_race_rank"
        else hooks._GOAL_KEYS
    )
    if "progress_basis" in value:
        if value["progress_basis"] != "verified_lower_bound":
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
        keys = keys | {"progress_basis", "remaining_turns"}
    if "candidate_race_ids" in value:
        keys = keys | {"candidate_race_ids"}
        if type(value["candidate_race_ids"]) is not list or not value["candidate_race_ids"]:
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    if frozenset(value) != keys:
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    refs = value["evidence_refs"]
    if type(refs) is not list:
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    goal = hooks.CareerGoal(
        goal_instance_id=value["goal_instance_id"],
        goal_kind=value["goal_kind"],
        grade=value["grade"],
        required_rank=value["required_rank"],
        required_count=value["required_count"],
        completed_count=value["completed_count"],
        deadline_turn=value["deadline_turn"],
        status=value["status"],
        source_packet_sha256=value["source_packet_sha256"],
        evidence_refs=tuple(refs),
        target_race_id=value.get("target_race_id"),
        remaining_turns=value.get("remaining_turns"),
        candidate_race_ids=tuple(value.get("candidate_race_ids", ())),
        progress_basis=value.get("progress_basis"),
    )
    hooks._validate_goal(goal)
    return goal


def _encode_ledger(hooks, ledger: CareerGoalLedger) -> bytes:
    return (hooks._canonical_json(ledger.to_dict()) + "\n").encode("utf-8")


def _view_head_sha(hooks, view: Mapping[str, object], head_sha: str) -> str:
    return hooks._canonical_sha(
        {
            "view": view,
            "head_revision_sha256": head_sha,
        }
    )


def _canonical_json(hooks, value: object) -> str:
    try:
        return hooks.json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise hooks.CareerGoalLedgerError("ledger_noncanonical_value") from exc


def _canonical_sha(hooks, value: object) -> str:
    return hooks.hashlib.sha256(hooks._canonical_json(value).encode("utf-8")).hexdigest()


def _json_copy(hooks, value: object) -> Any:
    return hooks.json.loads(hooks._canonical_json(value))


def _require_sha(hooks, value: object, reason: str) -> None:
    if type(value) is not str or hooks._SHA256_RE.fullmatch(value) is None:
        raise hooks.CareerGoalLedgerError(reason)


def _require_nonempty_string(hooks, value: object, reason: str) -> None:
    if type(value) is not str or not value:
        raise hooks.CareerGoalLedgerError(reason)


def _require_nonnegative_int(hooks, value: object, reason: str) -> None:
    if type(value) is not int or value < 0:
        raise hooks.CareerGoalLedgerError(reason)


def _require_positive_int(hooks, value: object, reason: str) -> None:
    if type(value) is not int or value <= 0:
        raise hooks.CareerGoalLedgerError(reason)


def _reject_duplicate_members(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"nonstandard JSON constant: {value}")


def _fsync_parent_directory(hooks, parent: Path) -> None:
    try:
        descriptor = hooks.os.open(parent, hooks.os.O_RDONLY)
    except (AttributeError, OSError):
        return
    try:
        hooks.os.fsync(descriptor)
    except OSError:
        pass
    finally:
        hooks.os.close(descriptor)
