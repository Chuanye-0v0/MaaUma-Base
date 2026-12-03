"""Validate and normalize goals, observations and race results."""
from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import CareerGoal
    from core.auto_trainer.career_goal_perception import CareerGoalObservation


def _normalize_race_result(hooks, result: object) -> dict[str, object]:
    required = (
        "run_session_id",
        "observed_turn",
        "race_id",
        "grade",
        "rank",
        "source_frame_sha256",
        "schedule_packet_sha256",
        "race_route_session_id",
        "confidence",
        "abstain_reasons",
    )
    try:
        values = {field: getattr(result, field) for field in required}
    except AttributeError as exc:
        raise hooks.CareerGoalLedgerError("race_result_invalid") from exc
    for field in (
        "run_session_id",
        "race_id",
        "grade",
        "race_route_session_id",
    ):
        hooks._require_nonempty_string(values[field], "race_result_invalid")
    hooks._require_nonnegative_int(values["observed_turn"], "race_result_invalid")
    rank = values["rank"]
    if rank is not None and (
        type(rank) is not int or rank <= 0
    ):
        raise hooks.CareerGoalLedgerError("race_result_invalid")
    for field in ("source_frame_sha256", "schedule_packet_sha256"):
        hooks._require_sha(values[field], "race_result_sha_invalid")
    confidence = values["confidence"]
    if (
        type(confidence) not in {int, float}
        or isinstance(confidence, bool)
        or not 0.0 <= float(confidence) <= 1.0
    ):
        raise hooks.CareerGoalLedgerError("race_result_invalid")
    abstain = values["abstain_reasons"]
    if (
        type(abstain) is not tuple
        or any(type(item) is not str or not item for item in abstain)
        or len(set(abstain)) != len(abstain)
    ):
        raise hooks.CareerGoalLedgerError("race_result_invalid")
    canonical = {
        **values,
        "confidence": float(confidence),
        "abstain_reasons": list(abstain),
    }
    canonical["observation_sha256"] = hooks._canonical_sha(canonical)
    return canonical


def _validate_observation(hooks, observation: CareerGoalObservation) -> None:
    if not isinstance(observation, hooks.CareerGoalObservation):
        raise hooks.CareerGoalLedgerError("goal_observation_invalid")
    payload = hooks.career_goal_observation_to_dict(observation)
    expected_sha = payload.pop("observation_sha256")
    payload.pop("is_complete")
    if hooks._canonical_sha(payload) != expected_sha:
        raise hooks.CareerGoalLedgerError("goal_observation_sha_mismatch")
    hooks._require_sha(
        observation.source_frame_sha256,
        "goal_observation_source_sha_invalid",
    )
    if observation.progress_basis is not None:
        binding = observation.field_evidence.get("current_goal_binding", {})
        if (observation.progress_basis != "verified_lower_bound"
            or observation.goal_kind != "graded_race_rank_count"
            or type(observation.completed_count) is not int or observation.completed_count != 0
            or observation.cutoff_turn is not None or observation.target_race_id is not None
            or observation.candidate_race_ids or binding.get("verified") is not True
            or binding.get("source_frame_sha256") != observation.source_frame_sha256):
            raise hooks.CareerGoalLedgerError("count_goal_observation_invalid")
        hooks._require_positive_int(observation.required_rank, "count_goal_observation_invalid")
        hooks._require_positive_int(observation.required_count, "count_goal_observation_invalid")
        hooks._require_nonnegative_int(observation.remaining_turns, "count_goal_observation_invalid")
    if observation.goal_kind == "named_race_rank" and observation.is_content_complete:
        if observation.completed_count != 0 or observation.cutoff_turn is not None:
            raise hooks.CareerGoalLedgerError("named_goal_observation_invalid")
    hooks._validate_candidate_ids(observation.candidate_race_ids)
    if observation.candidate_race_ids and (
        observation.goal_kind != "named_race_rank"
        or observation.target_race_id is not None
        and observation.target_race_id not in observation.candidate_race_ids
    ):
        raise hooks.CareerGoalLedgerError("named_goal_observation_invalid")


def _validate_candidate_ids(hooks, candidates: tuple[str, ...]) -> None:
    if (type(candidates) is not tuple
        or any(type(item) is not str or not item for item in candidates)
        or len(set(candidates)) != len(candidates)):
        raise hooks.CareerGoalLedgerError("named_goal_candidates_invalid")


def _validate_goal(hooks, goal: CareerGoal) -> None:
    if not isinstance(goal, hooks.CareerGoal):
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    hooks._require_nonempty_string(goal.goal_instance_id, "ledger_goal_invalid")
    hooks._require_nonempty_string(goal.goal_kind, "ledger_goal_invalid")
    hooks._require_nonempty_string(goal.grade, "ledger_goal_invalid")
    hooks._require_positive_int(goal.required_rank, "ledger_goal_invalid")
    hooks._require_positive_int(goal.required_count, "ledger_goal_invalid")
    hooks._require_nonnegative_int(goal.completed_count, "ledger_goal_invalid")
    hooks._validate_candidate_ids(goal.candidate_race_ids)
    if goal.progress_basis is not None:
        if (goal.progress_basis != "verified_lower_bound"
            or goal.goal_kind != "graded_race_rank_count"
            or goal.target_race_id is not None or goal.candidate_race_ids):
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
        hooks._require_nonnegative_int(goal.remaining_turns, "ledger_goal_invalid")
        if goal.deadline_turn is not None:
            hooks._require_positive_int(goal.deadline_turn, "ledger_goal_invalid")
    elif goal.goal_kind == "named_race_rank":
        if not goal.candidate_race_ids or goal.target_race_id is not None:
            hooks._require_nonempty_string(goal.target_race_id, "ledger_goal_invalid")
        if goal.candidate_race_ids and (
            goal.target_race_id is not None and goal.target_race_id not in goal.candidate_race_ids
            or goal.target_race_id is None and goal.completed_count != 0
        ):
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
        hooks._require_nonnegative_int(goal.remaining_turns, "ledger_goal_invalid")
        if goal.deadline_turn is not None or goal.required_count != 1:
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    else:
        hooks._require_positive_int(goal.deadline_turn, "ledger_goal_invalid")
        if goal.target_race_id is not None or goal.remaining_turns is not None or goal.candidate_race_ids:
            raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    if goal.status not in {"active", "completed"}:
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")
    expected_status = (
        "completed"
        if goal.progress_basis is None and goal.completed_count >= goal.required_count
        else "active"
    )
    verified_count_completion = (goal.progress_basis == "verified_lower_bound"
        and goal.status == "completed" and goal.deadline_turn is not None
        and goal.completed_count >= goal.required_count)
    if goal.status != expected_status and not verified_count_completion:
        raise hooks.CareerGoalLedgerError("ledger_goal_status_invalid")
    hooks._require_sha(goal.source_packet_sha256, "ledger_goal_invalid")
    if (
        type(goal.evidence_refs) is not tuple
        or not goal.evidence_refs
        or any(hooks._SHA256_RE.fullmatch(item) is None for item in goal.evidence_refs)
        or len(set(goal.evidence_refs)) != len(goal.evidence_refs)
    ):
        raise hooks.CareerGoalLedgerError("ledger_goal_invalid")


def _validate_stored_race_result(hooks, result: Mapping[str, object]) -> None:
    if not isinstance(result, hooks.Mapping) or frozenset(result) != hooks._RACE_RESULT_KEYS:
        raise hooks.CareerGoalLedgerError("ledger_race_result_invalid")
    copy = dict(result)
    observation_sha = copy.pop("observation_sha256")
    hooks._require_sha(observation_sha, "ledger_race_result_invalid")
    if hooks._canonical_sha(copy) != observation_sha:
        raise hooks.CareerGoalLedgerError("ledger_race_result_hash_mismatch")
    for field in (
        "run_session_id",
        "race_id",
        "grade",
        "race_route_session_id",
    ):
        hooks._require_nonempty_string(copy[field], "ledger_race_result_invalid")
    hooks._require_nonnegative_int(
        copy["observed_turn"],
        "ledger_race_result_invalid",
    )
    hooks._require_positive_int(copy["rank"], "ledger_race_result_invalid")
    for field in ("source_frame_sha256", "schedule_packet_sha256"):
        hooks._require_sha(copy[field], "ledger_race_result_invalid")
    confidence = copy["confidence"]
    if (
        type(confidence) not in {int, float}
        or isinstance(confidence, bool)
        or not 0.0 <= float(confidence) <= 1.0
    ):
        raise hooks.CareerGoalLedgerError("ledger_race_result_invalid")
    normalized_abstain = copy["abstain_reasons"]
    if type(normalized_abstain) is not list or normalized_abstain:
        raise hooks.CareerGoalLedgerError("ledger_race_result_invalid")
