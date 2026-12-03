"""Construct append-only revisions and stable goal instance identities."""
from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import CareerGoal, CareerGoalLedger


def _append_revision(
    hooks,
    ledger: CareerGoalLedger,
    *,
    observed_turn: int,
    goals: tuple[CareerGoal, ...],
    race_results: tuple[Mapping[str, object], ...],
    event_kind: str,
    source_sha256: str,
) -> CareerGoalLedger:
    hooks._require_sha(source_sha256, "ledger_source_sha_invalid")
    revision_number = ledger.revision + 1
    view = hooks._view_dict(
        run_session_id=ledger.run_session_id,
        revision=revision_number,
        observed_turn=observed_turn,
        goals=goals,
        race_results=race_results,
    )
    previous_sha = (
        str(ledger.revisions[-1]["revision_sha256"])
        if ledger.revisions
        else hooks._ZERO_SHA
    )
    revision_payload = {
        "revision": revision_number,
        "previous_revision_sha256": previous_sha,
        "event_kind": event_kind,
        "source_sha256": source_sha256,
        "view": view,
    }
    revision_sha = hooks._canonical_sha(revision_payload)
    revision_record = {
        **revision_payload,
        "revision_sha256": revision_sha,
    }
    return hooks.CareerGoalLedger(
        schema_version=hooks.SCHEMA_VERSION,
        run_session_id=ledger.run_session_id,
        revision=revision_number,
        observed_turn=observed_turn,
        goals=goals,
        race_results=tuple(dict(item) for item in race_results),
        revisions=(*ledger.revisions, revision_record),
        current_view_sha256=hooks._view_head_sha(view, revision_sha),
    )


def _count_goal_instance_id(
    hooks,
    run_session_id: str, *, grade: str, required_rank: int,
    required_count: int, activation_revision: int,
) -> str:
    identity = {
        "run_session_id": run_session_id, "goal_kind": "graded_race_rank_count",
        "grade": grade, "required_rank": required_rank, "required_count": required_count,
        "activation_revision": activation_revision,
    }
    return f"goal-{hooks._canonical_sha(identity)[:16]}"


def _goal_instance_id(
    hooks,
    run_session_id: str,
    *,
    goal_kind: str,
    grade: str,
    deadline_turn: int | None,
    target_race_id: str | None = None,
    candidate_race_ids: tuple[str, ...] = (),
) -> str:
    identity = {
        "run_session_id": run_session_id,
        "goal_kind": goal_kind,
        "grade": grade,
        "deadline_turn": deadline_turn,
    }
    if candidate_race_ids:
        identity["candidate_race_ids"] = list(candidate_race_ids)
    elif target_race_id is not None:
        identity["target_race_id"] = target_race_id
    digest = hooks._canonical_sha(identity)
    return f"goal-{digest[:16]}"
