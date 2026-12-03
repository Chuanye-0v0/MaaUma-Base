"""Record goal completions and verified race results."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import (
        CareerGoalLedger,
        CountGoalCompletionReceipt,
        CountGoalMainMenuCompletionReceipt,
        LedgerMergeResult,
        NamedGoalCompletionReceipt,
    )
    from core.auto_trainer.race_calendar import RaceCalendar


def record_named_goal_completion(
    hooks,
    self, ledger: CareerGoalLedger, receipt: NamedGoalCompletionReceipt,
) -> LedgerMergeResult:
    self.verify_hash_chain(ledger)
    hooks._validate_named_goal_completion_receipt(receipt)
    if receipt.run_session_id != ledger.run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    if any(revision["event_kind"] == "named_goal_completion"
           and revision["source_sha256"] == receipt.receipt_sha256 for revision in ledger.revisions):
        return hooks.LedgerMergeResult(ledger, "no_change", "named_goal_completion_duplicate")
    if receipt.observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    active = tuple(goal for goal in ledger.active_goals() if goal.goal_kind == "named_race_rank")
    if len(active) != 1 or active[0].goal_instance_id != receipt.goal_instance_id:
        raise hooks.CareerGoalLedgerError("named_goal_completion_goal_conflict")
    goal = active[0]
    if (goal.target_race_id != receipt.target_race_id or goal.grade != receipt.grade
        or goal.required_rank != receipt.required_rank or goal.required_count != receipt.required_count
        or goal.candidate_race_ids != receipt.candidate_race_ids
        or any(receipt.source_frame_sha256 in item.evidence_refs for item in ledger.goals)):
        raise hooks.CareerGoalLedgerError("named_goal_completion_goal_conflict")
    completed = hooks.replace(goal, completed_count=goal.required_count, status="completed",
        evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, receipt.source_frame_sha256, receipt.receipt_sha256))))
    updated = hooks._append_revision(ledger, observed_turn=receipt.observed_turn,
        goals=tuple(completed if item.goal_instance_id == goal.goal_instance_id else item for item in ledger.goals),
        race_results=ledger.race_results, event_kind="named_goal_completion", source_sha256=receipt.receipt_sha256)
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "named_goal_completed", (goal.goal_instance_id,))


def record_count_goal_completion(
    hooks,
    self, ledger: CareerGoalLedger, receipt: CountGoalCompletionReceipt,
) -> LedgerMergeResult:
    self.verify_hash_chain(ledger)
    hooks._validate_count_goal_completion_receipt(receipt)
    if receipt.run_session_id != ledger.run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    if any(revision["event_kind"] == "count_goal_completion"
           and revision["source_sha256"] == receipt.receipt_sha256 for revision in ledger.revisions):
        return hooks.LedgerMergeResult(ledger, "no_change", "count_goal_completion_duplicate")
    if receipt.observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    active = ledger.active_goals()
    if len(active) != 1 or active[0].goal_instance_id != receipt.goal_instance_id:
        raise hooks.CareerGoalLedgerError("count_goal_completion_goal_conflict")
    goal = active[0]
    if (goal.goal_kind != "graded_race_rank_count" or goal.progress_basis != "verified_lower_bound"
        or goal.deadline_turn is None or goal.completed_count < goal.required_count
        or goal.grade != receipt.grade or goal.required_rank != receipt.required_rank
        or goal.required_count != receipt.required_count
        or any(receipt.source_frame_sha256 in item.evidence_refs for item in ledger.goals)):
        raise hooks.CareerGoalLedgerError("count_goal_completion_goal_conflict")
    completed = hooks.replace(goal, status="completed",
        evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, receipt.source_frame_sha256, receipt.receipt_sha256))))
    updated = hooks._append_revision(ledger, observed_turn=receipt.observed_turn,
        goals=tuple(completed if item.goal_instance_id == goal.goal_instance_id else item for item in ledger.goals),
        race_results=ledger.race_results, event_kind="count_goal_completion", source_sha256=receipt.receipt_sha256)
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "count_goal_completed", (goal.goal_instance_id,))


def record_count_goal_main_menu_completion(
    hooks,
    self, ledger: CareerGoalLedger, receipt: CountGoalMainMenuCompletionReceipt,
) -> LedgerMergeResult:
    self.verify_hash_chain(ledger)
    hooks._validate_count_goal_main_menu_completion_receipt(receipt)
    if receipt.run_session_id != ledger.run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    if any(revision["event_kind"] == "count_goal_main_menu_completion"
           and revision["source_sha256"] == receipt.receipt_sha256 for revision in ledger.revisions):
        return hooks.LedgerMergeResult(ledger, "no_change", "count_goal_main_menu_completion_duplicate")
    if receipt.observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    if receipt.observed_turn != ledger.observed_turn + 1:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_next_turn_required")
    goal = hooks._count_main_menu_completion_goal(ledger)
    if (receipt.ledger_revision != ledger.revision or receipt.ledger_view_sha256 != ledger.current_view_sha256
        or any(getattr(receipt, key) != getattr(goal, key) for key in (
            "goal_instance_id", "grade", "required_rank", "required_count", "deadline_turn"))
        or any(receipt.source_frame_sha256 in item.evidence_refs for item in ledger.goals)):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_ledger_binding_mismatch")
    completed = hooks.replace(goal, completed_count=goal.required_count, status="completed",
        evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, receipt.source_frame_sha256, receipt.receipt_sha256))))
    updated = hooks._append_revision(ledger, observed_turn=receipt.observed_turn,
        goals=tuple(completed if item.goal_instance_id == goal.goal_instance_id else item for item in ledger.goals),
        race_results=ledger.race_results, event_kind="count_goal_main_menu_completion", source_sha256=receipt.receipt_sha256)
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "count_goal_main_menu_completed", (goal.goal_instance_id,))


def record_race_result(
    hooks,
    self,
    ledger: CareerGoalLedger,
    result: object,
) -> LedgerMergeResult:
    self.verify_hash_chain(ledger)
    if any(goal.progress_basis == "verified_lower_bound" for goal in ledger.active_goals()):
        raise hooks.CareerGoalLedgerError("count_goal_result_activation_unverified")
    normalized = hooks._normalize_race_result(result)
    if normalized["run_session_id"] != ledger.run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    observed_turn = int(normalized["observed_turn"])
    if observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    if normalized["abstain_reasons"] or normalized["rank"] is None:
        return hooks.LedgerMergeResult(
            ledger=ledger,
            status="no_change",
            reason="race_result_abstained",
        )

    existing = next(
        (
            item
            for item in ledger.race_results
            if item["race_id"] == normalized["race_id"]
        ),
        None,
    )
    if existing is not None:
        if dict(existing) == normalized:
            return hooks.LedgerMergeResult(
                ledger=ledger,
                status="no_change",
                reason="race_result_duplicate",
            )
        raise hooks.CareerGoalLedgerError("race_result_conflict")

    goals = list(ledger.goals)
    progressed: list[str] = []
    rank = int(normalized["rank"])
    for index, goal in enumerate(goals):
        if (
            goal.status == "active"
            and (
                goal.goal_kind == "graded_race_rank_count"
                or (
                    goal.goal_kind == "named_race_rank"
                    and goal.target_race_id == normalized["race_id"]
                )
            )
            and goal.grade == normalized["grade"]
            and rank <= goal.required_rank
        ):
            completed_count = min(
                goal.completed_count + 1,
                goal.required_count,
            )
            goals[index] = hooks.replace(
                goal,
                completed_count=completed_count,
                status=(
                    "completed"
                    if completed_count >= goal.required_count
                    else "active"
                ),
                evidence_refs=tuple(
                    dict.fromkeys(
                        (
                            *goal.evidence_refs,
                            str(normalized["observation_sha256"]),
                        )
                    )
                ),
            )
            progressed.append(goal.goal_instance_id)

    updated = hooks._append_revision(
        ledger,
        observed_turn=observed_turn,
        goals=tuple(sorted(goals, key=lambda item: item.goal_instance_id)),
        race_results=(*ledger.race_results, normalized),
        event_kind="race_result",
        source_sha256=str(normalized["observation_sha256"]),
    )
    return hooks.LedgerMergeResult(
        ledger=updated,
        status="updated",
        reason="race_result_recorded",
        progressed_goal_ids=tuple(sorted(progressed)),
    )


def record_count_race_result(
    hooks,
    self, ledger: CareerGoalLedger, receipt: object, *, calendar: RaceCalendar,
) -> LedgerMergeResult:
    """Record one activation-bound result without claiming system completion."""
    from core.auto_trainer.race_result_observation import (
        RaceResultObservationError, validate_count_race_result_receipt,
    )

    self.verify_hash_chain(ledger)
    try:
        validate_count_race_result_receipt(receipt, calendar=calendar)
    except (RaceResultObservationError, OSError) as exc:
        raise hooks.CareerGoalLedgerError(f"count_race_result_invalid:{exc}") from exc
    normalized = hooks._normalize_race_result(receipt.observation)
    if normalized["run_session_id"] != ledger.run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    # A genuine exact retry remains idempotent after later observations.
    if any(revision["event_kind"] == "count_race_result"
           and revision["source_sha256"] == receipt.receipt_sha256 for revision in ledger.revisions):
        return hooks.LedgerMergeResult(ledger, "no_change", "count_race_result_duplicate")
    if any(item["race_id"] == normalized["race_id"]
           or item["schedule_packet_sha256"] == normalized["schedule_packet_sha256"]
           for item in ledger.race_results):
        raise hooks.CareerGoalLedgerError("count_race_result_conflict")
    if normalized["observed_turn"] < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    reservation = receipt.schedule["count_reservation"]
    goal_id = reservation["goal_instance_id"]
    active = ledger.active_goals()
    if (len(active) != 1 or active[0].goal_instance_id != goal_id
        or active[0].goal_kind != "graded_race_rank_count"
        or active[0].progress_basis != "verified_lower_bound"
        or active[0].deadline_turn is None):
        raise hooks.CareerGoalLedgerError("count_race_result_active_goal_mismatch")
    goal = active[0]
    revision_number = reservation["ledger_revision"]
    if revision_number > ledger.revision:
        raise hooks.CareerGoalLedgerError("count_race_result_schedule_history_mismatch")
    revision = ledger.revisions[revision_number - 1]
    view = revision["view"]
    if (hooks._view_head_sha(view, revision["revision_sha256"]) != reservation["ledger_view_sha256"]
        or view["observed_turn"] > reservation["observed_runner_turn"]):
        raise hooks.CareerGoalLedgerError("count_race_result_schedule_history_mismatch")
    historical_active = [item for item in view["goals"] if item["status"] == "active"]
    contract_keys = ("goal_instance_id", "goal_kind", "grade", "required_rank", "required_count",
                     "deadline_turn", "progress_basis")
    if (len(historical_active) != 1
        or any(historical_active[0].get(key) != goal.to_dict().get(key) for key in contract_keys)
        or historical_active[0]["completed_count"] > goal.completed_count
        or reservation["grade"] != goal.grade or reservation["deadline_turn"] != goal.deadline_turn):
        raise hooks.CareerGoalLedgerError("count_race_result_schedule_goal_mismatch")
    activation = next((item for item in ledger.revisions
                       if any(g["goal_instance_id"] == goal_id for g in item["view"]["goals"])), None)
    activated_goal = next((item for item in activation["view"]["goals"]
                           if item["goal_instance_id"] == goal_id), {}) if activation else {}
    if (activation is None or activation["event_kind"] != "goal_observation"
        or activated_goal.get("progress_basis") != "verified_lower_bound"
        or activated_goal.get("status") != "active" or activated_goal.get("completed_count") != 0
        or activated_goal.get("deadline_turn") is not None
        or any(activated_goal.get(key) != goal.to_dict().get(key)
               for key in ("goal_kind", "grade", "required_rank", "required_count"))
        or activation["revision"] > revision_number
        or activation["view"]["observed_turn"] > reservation["observed_runner_turn"]
        or hooks._count_goal_instance_id(ledger.run_session_id, grade=goal.grade,
            required_rank=goal.required_rank, required_count=goal.required_count,
            activation_revision=activation["revision"]) != goal_id):
        raise hooks.CareerGoalLedgerError("count_race_result_activation_unverified")
    if normalized["abstain_reasons"] or normalized["rank"] is None:
        return hooks.LedgerMergeResult(ledger, "no_change", "race_result_abstained")
    progressed = normalized["grade"] == goal.grade and normalized["rank"] <= goal.required_rank
    updated_goal = hooks.replace(goal,
        completed_count=min(goal.required_count, goal.completed_count + int(progressed)),
        status="active",
        evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, receipt.receipt_sha256))))
    updated = hooks._append_revision(ledger, observed_turn=normalized["observed_turn"],
        goals=tuple(updated_goal if item.goal_instance_id == goal_id else item for item in ledger.goals),
        race_results=(*ledger.race_results, normalized), event_kind="count_race_result",
        source_sha256=receipt.receipt_sha256)
    return hooks.LedgerMergeResult(updated, "updated", "count_race_result_recorded",
                             (goal_id,) if progressed else ())
