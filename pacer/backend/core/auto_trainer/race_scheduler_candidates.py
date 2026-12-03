"""Evaluate race opportunities and reservations against the scheduler's evidence hooks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


def schedule_candidates(hooks, career_state, ledger, calendar, race_plan, scenario_mandatory):
    if not isinstance(career_state, hooks.RaceSchedulingState):
        raise hooks.RaceSchedulerError("career_state_required")
    if not isinstance(calendar, hooks.RaceCalendar):
        raise hooks.RaceSchedulerError("race_calendar_required")
    if not isinstance(race_plan, hooks.RacePlan):
        raise hooks.RaceSchedulerError("race_plan_required")
    if (
        type(scenario_mandatory) is not tuple
        or any(type(item) is not str or not item for item in scenario_mandatory)
        or len(set(scenario_mandatory)) != len(scenario_mandatory)
    ):
        raise hooks.RaceSchedulerError("scenario_mandatory_invalid")
    hooks.CareerGoalLedgerStore().verify_hash_chain(ledger)
    if career_state.observed_runner_turn < ledger.observed_turn:
        raise hooks.RaceSchedulerError("runner_turn_before_ledger")

    lower_bound_goals = tuple(
        goal for goal in ledger.active_goals()
        if goal.goal_kind == "graded_race_rank_count"
        and goal.progress_basis == "verified_lower_bound"
    )
    if lower_bound_goals:
        return _lower_bound_decision(
            hooks, lower_bound_goals, career_state, ledger, calendar, race_plan, scenario_mandatory)
    goals = _goal_opportunities(hooks, career_state, ledger, calendar, race_plan)
    required_remaining = goals.required_remaining
    opportunities = goals.opportunities
    unfulfillable_goal_ids = goals.unfulfillable_goal_ids
    input_packet = hooks._input_packet(
        career_state=career_state,
        ledger=ledger,
        calendar=calendar,
        race_plan=race_plan,
        scenario_mandatory=scenario_mandatory,
        required_remaining=required_remaining,
        opportunities=opportunities,
    )
    input_sha = hooks._canonical_sha(input_packet)
    if unfulfillable_goal_ids and not race_plan.allow_goal_failure:
        candidate = hooks._candidate(
            input_sha=input_sha,
            action_kind="stop",
            race_id=None,
            priority="hard",
            source_goal_ids=tuple(sorted(unfulfillable_goal_ids)),
            reasons=("career_goal_schedule_unfulfillable",),
        )
        return hooks._decision(
            candidates=(candidate,),
            required_remaining=required_remaining,
            opportunities=opportunities,
            status="career_goal_schedule_unfulfillable",
            input_sha=input_sha,
        )
    race_candidates = _current_candidates(
        hooks, career_state, calendar, race_plan, scenario_mandatory, goals, input_sha)
    return _choose_candidates(hooks, race_candidates, goals, input_sha)


def _lower_bound_decision(hooks, lower_bound_goals, career_state, ledger, calendar, race_plan, scenario_mandatory):
    if len(lower_bound_goals) != 1 or len(ledger.active_goals()) != 1:
        raise hooks.RaceSchedulerError("count_goal_active_conflict")
    goal = lower_bound_goals[0]
    if goal.deadline_turn is None:
        raise hooks.RaceSchedulerError("count_goal_calendar_unbound")
    if career_state.current_turn > goal.deadline_turn:
        raise hooks.RaceSchedulerError("count_goal_deadline_passed")
    if any(entry.grade == goal.grade and entry.career_time is None
           for entry in calendar.entries):
        raise hooks.RaceSchedulerError("count_goal_calendar_unverified")
    requirement_verified = goal.completed_count >= goal.required_count
    current_grade_entries = tuple(
        entry for entry in calendar.query_turn(
            career_state.current_turn, formal_only=False,
        )
        if entry.grade == goal.grade
    )
    consecutive_race_blocked = bool(current_grade_entries) and all(
        (evidence := career_state.eligibility_by_race_id.get(entry.race_id)) is not None
        and evidence.consecutive_race_ok is False
        for entry in current_grade_entries
    )
    if (
        not requirement_verified
        and current_grade_entries
        and not consecutive_race_blocked
    ):
        raise hooks.RaceSchedulerError("count_goal_eligibility_required")
    if scenario_mandatory:
        raise hooks.RaceSchedulerError("count_goal_other_race_obligation_pending")
    for race_id in {item.race_id for item in race_plan.directives}:
        resolution = race_plan.resolve(race_id, hard_goal=False, scenario_mandatory=False)
        if resolution.executable and resolution.directive == "must_run":
            entry = calendar.get(race_id)
            if (entry is None or entry.career_time is None
                or entry.career_time.global_turn == career_state.current_turn):
                raise hooks.RaceSchedulerError("count_goal_other_race_obligation_pending")
    # These empty maps mean not computed, never exact zero progress or
    # a claim that the configured calendar exhausts the live schedule.
    input_packet = hooks._input_packet(
        career_state=career_state, ledger=ledger, calendar=calendar,
        race_plan=race_plan, scenario_mandatory=scenario_mandatory,
        required_remaining={}, opportunities={},
    )
    input_sha = hooks._canonical_sha(input_packet)
    candidate = hooks._candidate(
        input_sha=input_sha, action_kind="defer_to_local_policy",
        race_id=None, priority="none", source_goal_ids=(goal.goal_instance_id,),
        reasons=("count_goal_requirement_verified_waiting_system"
                 if requirement_verified else "count_grade_race_consecutive_blocked"
                 if consecutive_race_blocked else "no_current_count_grade_race",),
    )
    return hooks._decision(
        candidates=(candidate,), required_remaining={}, opportunities={},
        status="defer_to_local_policy", input_sha=input_sha,
    )


@dataclass
class _GoalOpportunities:
    required_remaining: dict[str, int]
    opportunities: dict[str, tuple[str, ...]]
    hard_goal_ids_by_race: dict[str, set[str]]
    goal_ids_by_current_race: dict[str, set[str]]
    unfulfillable_goal_ids: list[str]


def _goal_opportunities(hooks, career_state, ledger, calendar, race_plan):
    active_goals = tuple(
        goal
        for goal in ledger.active_goals()
        # Named goals follow the natural mandatory career route. Their
        # relative countdown is not a verified calendar scheduling window.
        if goal.goal_kind == "graded_race_rank_count"
        and ledger.required_remaining(goal.goal_instance_id) > 0
    )
    required_remaining = {
        goal.goal_instance_id: ledger.required_remaining(
            goal.goal_instance_id
        )
        for goal in active_goals
    }
    opportunities: dict[str, tuple[str, ...]] = {}
    hard_goal_ids_by_race: dict[str, set[str]] = {}
    goal_ids_by_current_race: dict[str, set[str]] = {}
    unfulfillable_goal_ids: list[str] = []
    can_verify_opportunities = (
        career_state.fan_count is not None
        and bool(career_state.eligibility_by_race_id)
    )
    for goal in active_goals:
        window = (
            ()
            if career_state.current_turn > goal.deadline_turn
            else calendar.query_window(
                career_state.current_turn,
                goal.deadline_turn,
                formal_only=True,
            )
        )
        eligible = tuple(
            sorted(
                (
                    entry
                    for entry in window
                    if hooks._goal_matches_race(goal, entry)
                    and hooks._entry_is_formally_eligible(entry, career_state)
                ),
                key=lambda item: (
                    item.career_time.global_turn
                    if item.career_time is not None
                    else 10**9,
                    item.race_id,
                ),
            )
        )
        unique_ids = tuple(
            dict.fromkeys(entry.race_id for entry in eligible)
        )
        opportunities[goal.goal_instance_id] = unique_ids
        required = required_remaining[goal.goal_instance_id]
        # A career turn can consume at most one race action. Multiple
        # eligible races on the same turn are alternatives, not multiple
        # opportunities toward a count-based goal.
        opportunity_turn_count = len(
            {
                entry.career_time.global_turn
                for entry in eligible
                if entry.career_time is not None
            }
        )
        if opportunity_turn_count < required and can_verify_opportunities:
            unfulfillable_goal_ids.append(goal.goal_instance_id)
        force_now = opportunity_turn_count <= (
            required + race_plan.reserve_opportunities
        )
        for entry in eligible:
            if (
                entry.career_time is not None
                and entry.career_time.global_turn == career_state.current_turn
            ):
                goal_ids_by_current_race.setdefault(
                    entry.race_id,
                    set(),
                ).add(goal.goal_instance_id)
                if force_now:
                    hard_goal_ids_by_race.setdefault(
                        entry.race_id,
                        set(),
                    ).add(goal.goal_instance_id)
    return _GoalOpportunities(required_remaining, opportunities, hard_goal_ids_by_race,
                              goal_ids_by_current_race, unfulfillable_goal_ids)


def _current_candidates(hooks, career_state, calendar, race_plan, scenario_mandatory, goals, input_sha):
    current_entries = tuple(
        sorted(
            (
                entry
                for entry in calendar.query_turn(
                    career_state.current_turn,
                    formal_only=True,
                )
                if hooks._entry_is_formally_eligible(entry, career_state)
            ),
            key=lambda item: item.race_id,
        )
    )
    scenario_set = set(scenario_mandatory)
    ignored_goal_ids = (
        set(goals.unfulfillable_goal_ids)
        if race_plan.allow_goal_failure
        else set()
    )
    race_candidates = []
    for entry in current_entries:
        hard_goal_ids = (
            goals.hard_goal_ids_by_race.get(entry.race_id, set())
            - ignored_goal_ids
        )
        all_goal_ids = (
            goals.goal_ids_by_current_race.get(entry.race_id, set())
            - ignored_goal_ids
        )
        scenario_required = entry.race_id in scenario_set
        user_resolution = race_plan.resolve(
            entry.race_id,
            hard_goal=False,
            scenario_mandatory=False,
        )
        reasons: list[str] = []
        if hard_goal_ids:
            reasons.append("career_goal_force_window")
        if scenario_required:
            reasons.append("scenario_mandatory")
        if user_resolution.directive == "must_run":
            reasons.append("user_must_run")
        elif user_resolution.directive == "prefer_run":
            reasons.append("user_prefer_run")
        elif user_resolution.directive == "avoid_run":
            if hard_goal_ids:
                reasons.append(
                    "user_avoid_overridden_by_career_hard_goal"
                )
            elif scenario_required:
                reasons.append(
                    "user_avoid_overridden_by_scenario_mandatory"
                )
            else:
                continue

        if hard_goal_ids:
            priority: Literal["hard", "must", "prefer", "none"] = "hard"
        elif scenario_required or user_resolution.directive == "must_run":
            priority = "must"
        elif user_resolution.directive == "prefer_run":
            priority = "prefer"
        elif all_goal_ids:
            priority = "none"
            reasons.append("career_goal_optional_opportunity")
        else:
            continue
        race_candidates.append(
            hooks._candidate(
                input_sha=input_sha,
                action_kind="enter_race",
                race_id=entry.race_id,
                priority=priority,
                source_goal_ids=tuple(sorted(all_goal_ids)),
                reasons=tuple(reasons),
            )
        )
    return race_candidates


def _choose_candidates(hooks, race_candidates, goals, input_sha):
    required_remaining = goals.required_remaining
    opportunities = goals.opportunities
    unfulfillable_goal_ids = goals.unfulfillable_goal_ids
    hard = tuple(
        candidate
        for candidate in race_candidates
        if candidate.priority == "hard"
    )
    must = tuple(
        candidate
        for candidate in race_candidates
        if candidate.priority == "must"
    )
    if hard:
        return hooks._decision(
            candidates=hard,
            required_remaining=required_remaining,
            opportunities=opportunities,
            status="hard_race_candidate",
            input_sha=input_sha,
        )
    if must:
        return hooks._decision(
            candidates=must,
            required_remaining=required_remaining,
            opportunities=opportunities,
            status="must_race_candidate",
            input_sha=input_sha,
        )

    defer_reasons = (
        ("goal_failure_allowed_by_plan",)
        if unfulfillable_goal_ids
        else ("local_policy_retains_primary_action_choice",)
    )
    defer = hooks._candidate(
        input_sha=input_sha,
        action_kind="defer_to_local_policy",
        race_id=None,
        priority="none",
        source_goal_ids=tuple(sorted(unfulfillable_goal_ids)),
        reasons=defer_reasons,
    )
    if unfulfillable_goal_ids:
        return hooks._decision(
            candidates=(defer,),
            required_remaining=required_remaining,
            opportunities=opportunities,
            status="goal_failure_allowed",
            input_sha=input_sha,
        )
    if race_candidates:
        return hooks._decision(
            candidates=(
                defer,
                *tuple(
                    sorted(
                        race_candidates,
                        key=lambda item: (
                            {"prefer": 0, "none": 1}[item.priority],
                            item.race_id or "",
                        ),
                    )
                ),
            ),
            required_remaining=required_remaining,
            opportunities=opportunities,
            status="race_candidates_available",
            input_sha=input_sha,
        )
    status = "no_active_goal" if not required_remaining else "defer_to_local_policy"
    return hooks._decision(
        candidates=(defer,),
        required_remaining=required_remaining,
        opportunities=opportunities,
        status=status,
        input_sha=input_sha,
    )


def count_race_reservation(hooks, *, ledger, calendar, main_anchor, main_source_path,
                           observed_runner_turn, eligibility):

    if not isinstance(ledger, hooks.CareerGoalLedger):
        raise hooks.RaceSchedulerError("career_goal_ledger_required")
    if not isinstance(calendar, hooks.RaceCalendar):
        raise hooks.RaceSchedulerError("race_calendar_required")
    if not isinstance(main_anchor, hooks.Mapping):
        raise hooks.RaceSchedulerError("count_reservation_main_anchor_invalid")
    if type(observed_runner_turn) is not int or observed_runner_turn <= 0:
        raise hooks.RaceSchedulerError("observed_runner_turn_invalid")
    if not isinstance(eligibility, hooks.CountRaceEligibilityEvidence):
        raise hooks.RaceSchedulerError("count_reservation_eligibility_required")

    store = hooks.CareerGoalLedgerStore()
    store.verify_hash_chain(ledger)
    if observed_runner_turn < ledger.observed_turn:
        raise hooks.RaceSchedulerError("runner_turn_before_ledger")
    source_sha = main_anchor.get("source_frame_sha256")
    hooks._require_sha(source_sha, "count_reservation_main_source_invalid")
    source_path = hooks._verified_source_file(
        main_source_path,
        source_sha,
        "count_reservation_main_source_invalid",
    )
    try:
        binding = store.bind_count_goal_deadline(
            ledger,
            anchor=main_anchor,
            observed_turn=observed_runner_turn,
            source_frame_sha256=source_sha,
            expected_run_session_id=ledger.run_session_id,
        )
    except hooks.CareerGoalLedgerError as exc:
        raise hooks.RaceSchedulerError("count_reservation_main_anchor_invalid") from exc
    if binding.status != "no_change" or binding.ledger.to_dict() != ledger.to_dict():
        raise hooks.RaceSchedulerError("count_reservation_main_anchor_invalid")

    active = ledger.active_goals()
    if len(active) != 1:
        raise hooks.RaceSchedulerError("count_goal_active_conflict")
    goal = active[0]
    if (
        goal.goal_kind != "graded_race_rank_count"
        or goal.progress_basis != "verified_lower_bound"
        or goal.deadline_turn is None
    ):
        raise hooks.RaceSchedulerError("count_goal_active_conflict")
    if goal.required_count - goal.completed_count <= 0:
        raise hooks.RaceSchedulerError("count_goal_fresh_observation_required")

    time = main_anchor.get("career_time")
    if not isinstance(time, hooks.Mapping) or type(time.get("global_turn")) is not int:
        raise hooks.RaceSchedulerError("count_reservation_main_anchor_invalid")
    calendar_turn = time["global_turn"]
    if calendar_turn > goal.deadline_turn:
        raise hooks.RaceSchedulerError("count_goal_deadline_passed")
    if any(
        entry.grade == goal.grade and entry.career_time is None
        for entry in calendar.entries
    ):
        raise hooks.RaceSchedulerError("count_reservation_calendar_unverified")
    current = tuple(
        entry
        for entry in calendar.query_turn(calendar_turn, formal_only=False)
        if entry.grade == goal.grade and entry.race_id == eligibility.race_id
    )
    if len(current) != 1:
        raise hooks.RaceSchedulerError("count_reservation_candidate_not_unique")
    entry = current[0]
    if (
        entry.schedule_status != "verified"
        or entry.career_time is None
        or entry.career_time.global_turn != calendar_turn
    ):
        raise hooks.RaceSchedulerError("count_reservation_calendar_unverified")

    if (
        eligibility.run_session_id != ledger.run_session_id
        or eligibility.calendar_turn != calendar_turn
        or eligibility.race_id != entry.race_id
    ):
        raise hooks.RaceSchedulerError("count_reservation_eligibility_mismatch")
    if not eligibility.formally_eligible:
        raise hooks.RaceSchedulerError("count_reservation_eligibility_unverified")
    hooks._verified_source_file(
        eligibility.source_path,
        eligibility.source_frame_sha256,
        "count_reservation_eligibility_source_invalid",
    )

    reservation = {
        "schema_version": "count_race_reservation.v1",
        "run_session_id": ledger.run_session_id,
        "observed_runner_turn": observed_runner_turn,
        "calendar_turn": calendar_turn,
        "goal_instance_id": goal.goal_instance_id,
        "race_id": entry.race_id,
        "grade": entry.grade,
        "deadline_turn": goal.deadline_turn,
        "ledger_revision": ledger.revision,
        "ledger_view_sha256": ledger.current_view_sha256,
        "source_path": str(source_path),
        "source_frame_sha256": source_sha,
        "eligibility": eligibility.to_dict(),
    }
    input_sha = hooks._canonical_sha(reservation)
    candidate = hooks._candidate(
        input_sha=input_sha,
        action_kind="enter_race",
        race_id=entry.race_id,
        priority="none",
        source_goal_ids=(goal.goal_instance_id,),
        reasons=("count_goal_single_race_reservation",),
    )
    decision = hooks._decision(
        candidates=(candidate,),
        required_remaining={},
        opportunities={},
        status="count_race_reserved",
        input_sha=input_sha,
    )
    return hooks.CountRaceReservationPlan(reservation=reservation, decision=decision)
