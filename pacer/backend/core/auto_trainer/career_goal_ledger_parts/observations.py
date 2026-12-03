"""Merge goal observations and bind count deadlines and named occurrences."""
from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import CareerGoalLedger, LedgerMergeResult
    from core.auto_trainer.career_goal_perception import CareerGoalObservation
    from core.auto_trainer.race_calendar import RaceCalendar


def merge_observation(
    hooks,
    self,
    ledger: CareerGoalLedger,
    observation: CareerGoalObservation,
) -> LedgerMergeResult:
    self.verify_hash_chain(ledger)
    hooks._validate_observation(observation)
    if observation.abstain_reasons or not observation.is_content_complete:
        return hooks.LedgerMergeResult(
            ledger=ledger,
            status="no_change",
            reason="goal_observation_abstained",
        )
    if observation.observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")

    assert observation.goal_kind is not None
    assert observation.grade is not None
    assert observation.required_rank is not None
    assert observation.required_count is not None
    assert observation.completed_count is not None
    lower_bound = observation.progress_basis == "verified_lower_bound"
    if observation.goal_kind != "named_race_rank" and not lower_bound:
        assert observation.cutoff_turn is not None
    if lower_bound:
        active = ledger.active_goals()
        if active and (len(active) != 1 or (
            active[0].progress_basis != observation.progress_basis
            or active[0].goal_kind != observation.goal_kind
            or active[0].grade != observation.grade
            or active[0].required_rank != observation.required_rank
            or active[0].required_count != observation.required_count
        )):
            raise hooks.CareerGoalLedgerError("goal_observation_conflict")
        goal_instance_id = active[0].goal_instance_id if active else hooks._count_goal_instance_id(
            ledger.run_session_id, grade=observation.grade,
            required_rank=observation.required_rank, required_count=observation.required_count,
            activation_revision=ledger.revision + 1,
        )
    else:
        goal_instance_id = hooks._goal_instance_id(
            ledger.run_session_id,
            goal_kind=observation.goal_kind,
            grade=observation.grade,
            deadline_turn=observation.cutoff_turn,
            target_race_id=observation.target_race_id,
            candidate_race_ids=observation.candidate_race_ids,
        )
        prior = next((goal for goal in ledger.goals if goal.goal_instance_id == goal_instance_id), None)
        if (observation.goal_kind == "named_race_rank" and observation.candidate_race_ids
            and prior is not None and prior.status == "completed"
            and prior.required_rank != observation.required_rank):
            # A later highlighted rank contract may reuse the same race
            # candidates. Keep the completed contract's legacy ID intact.
            digest = hooks._canonical_sha({"prior_goal_instance_id": goal_instance_id,
                "required_rank": observation.required_rank, "required_count": observation.required_count})
            goal_instance_id = f"goal-{digest[:16]}"
            if any(goal.goal_instance_id != goal_instance_id for goal in ledger.active_goals()):
                raise hooks.CareerGoalLedgerError("goal_observation_conflict")
    goals = list(ledger.goals)
    existing_index = next(
        (
            index
            for index, goal in enumerate(goals)
            if goal.goal_instance_id == goal_instance_id
        ),
        None,
    )
    if existing_index is None:
        same_contract = next(
            (
                goal
                for goal in goals
                if goal.goal_kind == observation.goal_kind
                and goal.grade == observation.grade
                and goal.required_rank == observation.required_rank
                and goal.required_count == observation.required_count
                and goal.target_race_id == observation.target_race_id
                and goal.candidate_race_ids == observation.candidate_race_ids
            ),
            None,
        )
        if same_contract is not None:
            # Without a static goal ID, a deadline change can be either a
            # new sequential goal or OCR drift.  Treating it as a second
            # target would over-schedule races, so wait for stronger
            # identity evidence instead.
            raise hooks.CareerGoalLedgerError("goal_observation_conflict")
        completed_count = observation.completed_count
        goal = hooks.CareerGoal(
            goal_instance_id=goal_instance_id,
            goal_kind=observation.goal_kind,
            grade=observation.grade,
            required_rank=observation.required_rank,
            required_count=observation.required_count,
            completed_count=completed_count,
            deadline_turn=observation.cutoff_turn,
            status=(
                "completed"
                if not lower_bound and completed_count >= observation.required_count
                else "active"
            ),
            source_packet_sha256=observation.observation_sha256,
            evidence_refs=(
                observation.source_frame_sha256,
                observation.observation_sha256,
            ),
            target_race_id=observation.target_race_id,
            candidate_race_ids=observation.candidate_race_ids,
            remaining_turns=(
                observation.remaining_turns
                if observation.goal_kind == "named_race_rank" or lower_bound
                else None
            ),
            progress_basis=observation.progress_basis,
        )
        hooks._validate_goal(goal)
        goals.append(goal)
    else:
        existing = goals[existing_index]
        if (
            existing.goal_kind != observation.goal_kind
            or existing.grade != observation.grade
            or existing.required_rank != observation.required_rank
            or existing.required_count != observation.required_count
            or (not lower_bound and existing.deadline_turn != observation.cutoff_turn)
            or existing.candidate_race_ids != observation.candidate_race_ids
            or (existing.target_race_id != observation.target_race_id
                and not (observation.candidate_race_ids and observation.target_race_id is None))
        ):
            raise hooks.CareerGoalLedgerError("goal_observation_conflict")
        relative_new_evidence = (
            (observation.goal_kind == "named_race_rank" or lower_bound)
            and observation.observation_sha256 not in existing.evidence_refs
        )
        if (
            observation.completed_count <= existing.completed_count
            and not relative_new_evidence
        ):
            return hooks.LedgerMergeResult(
                ledger=ledger,
                status="no_change",
                reason="goal_observation_not_stronger",
            )
        completed_count = max(observation.completed_count, existing.completed_count)
        goals[existing_index] = hooks.replace(
            existing,
            completed_count=completed_count,
            status=(
                "completed"
                if not lower_bound and completed_count >= existing.required_count
                else "active"
            ),
            source_packet_sha256=observation.observation_sha256,
            evidence_refs=tuple(
                dict.fromkeys(
                    (
                        *existing.evidence_refs,
                        observation.source_frame_sha256,
                        observation.observation_sha256,
                    )
                )
            ),
            remaining_turns=(
                observation.remaining_turns
                if observation.goal_kind == "named_race_rank" or lower_bound
                else None
            ),
        )

    updated = hooks._append_revision(
        ledger,
        observed_turn=observation.observed_turn,
        goals=tuple(sorted(goals, key=lambda item: item.goal_instance_id)),
        race_results=ledger.race_results,
        event_kind="goal_observation",
        source_sha256=observation.observation_sha256,
    )
    return hooks.LedgerMergeResult(
        ledger=updated,
        status="updated",
        reason="goal_observation_merged",
    )


def _validated_main_menu_occurrence(
    hooks,
    self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
    observed_turn: int, source_frame_sha256: str,
    expected_run_session_id: str, race_calendar: RaceCalendar,
) -> tuple[Mapping[str, object], tuple[str, ...], str, int]:
    """Validate the existing same-frame header contract without mutation.

    The supervisor owns freshness: it calls the provider on the final source
    frame in this run, never on a manual state-context anchor.
    """
    self.verify_hash_chain(ledger)
    if ledger.run_session_id != expected_run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    hooks._require_positive_int(observed_turn, "observed_turn_invalid")
    hooks._require_sha(source_frame_sha256, "goal_anchor_source_invalid")
    if observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    if (not isinstance(anchor, hooks.Mapping) or anchor.get("status") != "verified"
        or anchor.get("basis") != "same_frame_main_menu_header"
        or anchor.get("source_frame_sha256") != source_frame_sha256):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_unbound")
    time = anchor.get("career_time")
    evidence = anchor.get("evidence")
    if not isinstance(time, hooks.Mapping) or not isinstance(evidence, hooks.Mapping):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_unbound")
    if any(type(evidence.get(key)) not in (int, float) or not 0.95 <= evidence[key] <= 1
           for key in ("date_confidence", "goal_confidence")):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_unbound")
    try:
        turn = hooks.career_global_turn(stage=time.get("stage"), year_index=time.get("year_index"),
                                  month=time.get("month"), half=time.get("half"))
    except (hooks.RaceCalendarError, TypeError) as exc:
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_unbound") from exc
    goal_text = evidence.get("goal_text")
    contract = hooks.match_main_menu_named_goal(goal_text) if type(goal_text) is str else None
    remaining = anchor.get("remaining_turns")
    remaining_field = evidence.get("remaining_field_evidence")
    candidates = tuple(contract.get("candidate_race_ids", ())) if contract else ()
    if (not candidates or list(candidates) != anchor.get("candidate_race_ids")
        or anchor.get("goal_kind") != "named_race_rank"
        or anchor.get("grade") != contract["grade"]
        or anchor.get("required_rank") != contract["required_rank"]
        or type(time.get("global_turn")) is not int or time["global_turn"] != turn
        or type(remaining) is not int or not 0 <= remaining <= 99
        or not isinstance(remaining_field, hooks.Mapping)
        or remaining_field.get("abstained") is not False
        or type(remaining_field.get("confidence")) not in (int, float)
        or not 0.8 <= remaining_field["confidence"] <= 1
        or type(remaining_field.get("value")) is not int or remaining_field["value"] != remaining):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_unbound")
    matches = [race_calendar.get(race_id) for race_id in candidates]
    matches = [entry for entry in matches if entry is not None
               and entry.schedule_status == "verified" and entry.career_time is not None
               and entry.grade == contract["grade"] and entry.career_time.global_turn == turn + remaining]
    if (len(matches) != 1 or anchor.get("target_race_id") != matches[0].race_id
        or anchor.get("target_calendar_turn") != matches[0].career_time.global_turn):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_conflict")
    return contract, candidates, matches[0].race_id, remaining


def bind_count_goal_deadline(
    hooks,
    self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
    observed_turn: int, source_frame_sha256: str,
    expected_run_session_id: str,
) -> LedgerMergeResult:
    """Bind only a persisted lower-bound count goal; never infer progress."""
    self.verify_hash_chain(ledger)
    if ledger.run_session_id != expected_run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    hooks._require_positive_int(observed_turn, "observed_turn_invalid")
    hooks._require_sha(source_frame_sha256, "goal_anchor_source_invalid")
    if observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    error = "career_goal_count_calendar_unbound"
    if (not isinstance(anchor, hooks.Mapping) or anchor.get("status") != "verified"
        or anchor.get("basis") != "same_frame_main_menu_header"
        or anchor.get("source_frame_sha256") != source_frame_sha256
        or "target_race_id" in anchor or "candidate_race_ids" in anchor):
        raise hooks.CareerGoalLedgerError(error)
    time, evidence = anchor.get("career_time"), anchor.get("evidence")
    if not isinstance(time, hooks.Mapping) or not isinstance(evidence, hooks.Mapping):
        raise hooks.CareerGoalLedgerError(error)
    if any(type(evidence.get(key)) not in (int, float) or not .95 <= evidence[key] <= 1
           for key in ("date_confidence", "goal_confidence")):
        raise hooks.CareerGoalLedgerError(error)
    date_text = evidence.get("date_text")
    date = hooks.re.fullmatch(r"(初级|经典级|高级)([1-9]|1[0-2])月(上|下)半月", date_text) if type(date_text) is str else None
    if date is None:
        raise hooks.CareerGoalLedgerError(error)
    stage, year = {"初级": ("junior", 1), "经典级": ("classic", 2), "高级": ("senior", 3)}[date[1]]
    month, half = int(date[2]), "first" if date[3] == "上" else "second"
    turn = hooks.career_global_turn(stage=stage, year_index=year, month=month, half=half)
    if (time.get("stage") != stage or time.get("half") != half
        or any(type(time.get(key)) is not int or time[key] != value
               for key, value in (("year_index", year), ("month", month), ("global_turn", turn)))):
        raise hooks.CareerGoalLedgerError(error)
    split = evidence.get("split_date_regions")
    if split is not None:
        if not isinstance(split, (list, tuple)) or len(split) != 2:
            raise hooks.CareerGoalLedgerError(error)
        boxes = []
        for row in split:
            if (not isinstance(row, (list, tuple)) or len(row) != 3
                or type(row[1]) is not str or type(row[2]) not in (int, float)
                or not .95 <= row[2] <= 1 or not isinstance(row[0], (list, tuple)) or len(row[0]) != 4):
                raise hooks.CareerGoalLedgerError(error)
            if any(not isinstance(point, (list, tuple)) or len(point) != 2
                   or any(type(v) not in (int, float) for v in point)
                   or not 155 <= point[0] <= 345 or not 4 <= point[1] <= 40 for point in row[0]):
                raise hooks.CareerGoalLedgerError(error)
            xs, ys = [p[0] for p in row[0]], [p[1] + 32 for p in row[0]]
            boxes.append([min(xs), min(ys), max(xs), max(ys)])
        left, right = boxes
        if (split[0][1] != date[1] or split[1][1] != f"{month}月{date[3]}半月"
            or not left[0] < left[2] <= right[0] < right[2]
            or max(left[1], right[1]) >= min(left[3], right[3])
            or evidence.get("date_bbox") != [left[0], min(left[1], right[1]), right[2], max(left[3], right[3])]
            or evidence["date_confidence"] != min(split[0][2], split[1][2])):
            raise hooks.CareerGoalLedgerError(error)
    contract = hooks.match_main_menu_count_goal(evidence.get("goal_text"))
    remaining, deadline = anchor.get("remaining_turns"), anchor.get("deadline_turn")
    remaining_field = evidence.get("remaining_field_evidence")
    if (contract is None or any(anchor.get(k) != v for k, v in contract.items())
        or any(type(anchor.get(k)) is not int for k in ("required_rank", "required_count"))
        or type(remaining) is not int or not 0 <= remaining <= 99
        or type(deadline) is not int or deadline <= 0 or deadline < turn or deadline != turn + remaining
        or not isinstance(remaining_field, hooks.Mapping) or remaining_field.get("abstained") is not False
        or type(remaining_field.get("value")) is not int or remaining_field["value"] != remaining
        or type(remaining_field.get("confidence")) not in (int, float)
        or not .8 <= remaining_field["confidence"] <= 1):
        raise hooks.CareerGoalLedgerError(error)
    active = ledger.active_goals()
    if len(active) != 1:
        raise hooks.CareerGoalLedgerError("count_goal_binding_conflict")
    goal = active[0]
    if (goal.progress_basis != "verified_lower_bound"
        or any(getattr(goal, k) != v for k, v in contract.items())
        or goal.target_race_id is not None or goal.candidate_race_ids):
        raise hooks.CareerGoalLedgerError("count_goal_binding_conflict")
    if goal.deadline_turn is not None:
        if goal.deadline_turn != deadline:
            raise hooks.CareerGoalLedgerError("count_goal_deadline_conflict")
        return hooks.LedgerMergeResult(ledger, "no_change", "count_goal_deadline_already_bound")
    if source_frame_sha256 in goal.evidence_refs:
        raise hooks.CareerGoalLedgerError("goal_anchor_source_not_fresh")
    receipt_sha = hooks._canonical_sha(anchor)
    bound = hooks.replace(goal, deadline_turn=deadline, remaining_turns=remaining,
        source_packet_sha256=receipt_sha,
        evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, source_frame_sha256, receipt_sha))))
    updated = hooks._append_revision(ledger, observed_turn=observed_turn,
        goals=tuple(bound if g.goal_instance_id == goal.goal_instance_id else g for g in ledger.goals),
        race_results=ledger.race_results, event_kind="count_deadline_binding", source_sha256=receipt_sha)
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "count_goal_deadline_bound")


def bind_named_goal_occurrence(
    hooks,
    self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
    observed_turn: int, source_frame_sha256: str,
    expected_run_session_id: str, race_calendar: RaceCalendar,
) -> LedgerMergeResult:
    """Bind persisted summary content; this API cannot seed an empty ledger."""
    contract, candidates, race_id, remaining = self._validated_main_menu_occurrence(
        ledger, anchor=anchor, observed_turn=observed_turn,
        source_frame_sha256=source_frame_sha256,
        expected_run_session_id=expected_run_session_id, race_calendar=race_calendar,
    )
    matching = [goal for goal in ledger.active_goals() if goal.candidate_race_ids == candidates]
    if len(matching) != 1:
        raise hooks.CareerGoalLedgerError("career_goal_pending_content_missing")
    goal = matching[0]
    if (goal.grade != contract["grade"] or goal.required_rank != contract["required_rank"]
        or goal.remaining_turns != remaining
        or goal.target_race_id not in (None, race_id)):
        raise hooks.CareerGoalLedgerError("career_goal_occurrence_conflict")
    if goal.target_race_id is not None:
        return hooks.LedgerMergeResult(ledger, "no_change", "goal_occurrence_already_bound")
    if source_frame_sha256 in goal.evidence_refs:
        raise hooks.CareerGoalLedgerError("goal_anchor_source_not_fresh")
    receipt_sha = hooks._canonical_sha(anchor)
    bound = hooks.replace(goal, target_race_id=race_id,
                    source_packet_sha256=receipt_sha,
                    evidence_refs=tuple(dict.fromkeys((*goal.evidence_refs, source_frame_sha256, receipt_sha))))
    updated = hooks._append_revision(
        ledger, observed_turn=observed_turn,
        goals=tuple(bound if item.goal_instance_id == goal.goal_instance_id else item for item in ledger.goals),
        race_results=ledger.race_results, event_kind="goal_occurrence_binding", source_sha256=receipt_sha,
    )
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "goal_occurrence_bound")


def recover_named_goal_from_main_menu(
    hooks,
    self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
    observed_turn: int, source_frame_sha256: str,
    expected_run_session_id: str, race_calendar: RaceCalendar,
) -> LedgerMergeResult:
    """Explicit recovery from a fresh header, never a synthetic summary event."""
    contract, candidates, race_id, remaining = self._validated_main_menu_occurrence(
        ledger, anchor=anchor, observed_turn=observed_turn,
        source_frame_sha256=source_frame_sha256,
        expected_run_session_id=expected_run_session_id, race_calendar=race_calendar,
    )
    identity = hooks._goal_instance_id(ledger.run_session_id, goal_kind="named_race_rank",
                                grade=contract["grade"], deadline_turn=None, candidate_race_ids=candidates)
    if ledger.goals:
        if (len(ledger.goals) == 1 and ledger.goals[0].goal_instance_id == identity
            and ledger.goals[0].status == "active" and ledger.goals[0].target_race_id == race_id
            and ledger.goals[0].grade == contract["grade"]
            and ledger.goals[0].required_rank == contract["required_rank"]):
            return hooks.LedgerMergeResult(ledger, "no_change", "goal_main_menu_recovery_already_present")
        raise hooks.CareerGoalLedgerError("goal_main_menu_recovery_conflict")
    receipt_sha = hooks._canonical_sha(anchor)
    goal = hooks.CareerGoal(
        goal_instance_id=identity, goal_kind="named_race_rank", grade=contract["grade"],
        required_rank=contract["required_rank"], required_count=1, completed_count=0,
        deadline_turn=None, status="active", source_packet_sha256=receipt_sha,
        evidence_refs=(source_frame_sha256, receipt_sha), target_race_id=race_id,
        remaining_turns=remaining, candidate_race_ids=candidates,
    )
    updated = hooks._append_revision(
        ledger, observed_turn=observed_turn, goals=(goal,), race_results=ledger.race_results,
        event_kind="goal_main_menu_recovery", source_sha256=receipt_sha,
    )
    self.verify_hash_chain(updated)
    return hooks.LedgerMergeResult(updated, "updated", "goal_main_menu_recovered")
