"""Schedule a career race, handle fan shortfalls, and resume training after races."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from core.auto_trainer.career_goal_ledger import CareerGoalLedgerError
from core.auto_trainer.condition_gate import ConditionProbePolicy
from core.auto_trainer.race_scheduler import (
    RaceScheduleDecision,
    RaceSchedulerError,
    race_schedule_decision_to_dict,
)
from core.auto_trainer.scheduled_race_progress import (
    ScheduledRaceProgressError,
    inspect_scheduled_race_progress,
)
from core.auto_trainer.state import TrainingTurnState
from .career import (
    _fan_shortfall_entry_progress,
    _fan_shortfall_handoff_due,
    _fan_shortfall_route_authorized,
    _race_schedule_before_training,
    _race_schedule_state_for_turn,
    _write_canonical_json_atomic,
)
from .conditions import (
    _ConditionGateFailure,
    _apply_condition_route_risk_and_persist,
    _prepare_condition_turn_authority,
    _save_condition_tracker_after_action,
)
from .count_races import (
    _count_policy_defer_decision,
    _count_race_previous_entry_evidence,
    _count_race_previous_turn_root,
    _prepare_count_race_reservation,
    _run_count_reserved_race,
)
from .provider import _fresh_provider_source
from .race_route import _run_race_route_step
from .receipts import _record_turn_truth_capture
from .route import (
    TERMINAL_HANDOFF_ROUTE_STOPS,
    TERMINAL_ROUTE_STOPS,
    _route_between_turns,
    _start_screen_from_route_stop,
)
from .run_state import SupervisedRun, SupervisedTurn, TurnFlow


def _handle_fan_shortfall(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    authority_cache = run.authority_cache
    control_driver = run.control_driver
    provider_mode = run.provider_mode
    tracker = run.tracker
    tracker_store = run.tracker_store
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    if _fan_shortfall_handoff_due(turn.schedule_state):
        fan_entry = {
            "turn_index": turn_index,
            "turn_id": turn_id,
            "code": 0,
            "route_steps": [],
            "fan_shortfall_handoff": {
                "status": "due",
                "max_remaining_turns": 6,
            },
        }
        if not _fan_shortfall_route_authorized(args):
            fan_entry["code"] = 2
            fan_entry["report"] = {
                "is_valid": False,
                "status": "fan_shortfall_race_route_not_authorized",
            }
            turn_reports.append(fan_entry)
            run.stop_reason = "fan_shortfall_race_route_not_authorized"
            run.exit_code = 2
            return TurnFlow.STOP
        if run.condition_policy is ConditionProbePolicy.TRIGGERED:
            assert tracker is not None and tracker_store is not None and authority_cache is not None
            assert run.current_provider_source is not None
            try:
                authority = _prepare_condition_turn_authority(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    authority_cache=authority_cache,
                    current_provider_source=run.current_provider_source,
                    turn_root=turn_root / "fan_race_condition_gate",
                    turn_id=f"{turn_id}_fan_race_gate",
                    turn_index=turn_index,
                    critical_race=True,
                    recovery_reason=None,
                    control_driver=control_driver,
                )
            except _ConditionGateFailure as exc:
                fan_entry["code"] = 2
                fan_entry["report"] = {
                    "is_valid": False,
                    "status": str(exc),
                }
                turn_reports.append(fan_entry)
                run.stop_reason = str(exc)
                run.exit_code = 2
                return TurnFlow.STOP
            turn.condition_report_path = authority.report_path
            turn.condition_binding_key = authority.binding_key
            turn.condition_gate_summary = authority.summary
            prior_provider_path = run.current_provider_source["path"]
            run.current_provider_source = authority.provider_source
            if run.current_provider_source["path"] != prior_provider_path:
                run.provider_sources.add(
                    (run.current_provider_source["path"], run.current_provider_source["sha256"])
                )
            fan_entry["condition_gate"] = turn.condition_gate_summary
        route_ok, route_stop, route_code = _run_race_route_step(
            args,
            turn_root,
            fan_entry,
            fan_shortfall_only=True,
        )
        fan_entry["code"] = route_code
        fan_entry["report"] = {
            "is_valid": route_ok,
            "status": "fan_shortfall_race_routed",
            "stop_reason": route_stop,
        }
        race_report = fan_entry.get("race_route", {}).get("report", {})
        fan_progress = _fan_shortfall_entry_progress(race_report)
        fan_entry["fan_shortfall_progress"] = fan_progress
        if not route_ok:
            turn_reports.append(fan_entry)
            run.stop_reason = route_stop
            run.exit_code = route_code if route_code != 0 else 2
            return TurnFlow.STOP
        if fan_progress["entry_consumed"]:
            run.completed_race_turns += 1
            run.completed_action_turns += 1
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _save_condition_tracker_after_action(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    turn_index=turn_index,
                    summary=turn.condition_gate_summary,
                )
            continuation_ok, continuation_stop, continuation_code = _route_between_turns(
                args,
                turn_root,
                fan_entry,
                current_turn_index=turn_index,
                transition_resync=False,
                control_driver=control_driver,
                condition_race_guard=lambda _race_stop, _report: (
                    False,
                    "fan_shortfall_continuation_race_boundary",
                ),
            )
            fan_entry["report"] = {
                "is_valid": continuation_ok,
                "status": "fan_shortfall_race_action_completed",
                "stop_reason": continuation_stop,
            }
            turn_reports.append(fan_entry)
            if not continuation_ok:
                run.stop_reason = continuation_stop
                run.exit_code = continuation_code if continuation_code != 0 else 2
                return TurnFlow.STOP
            if continuation_stop in TERMINAL_ROUTE_STOPS | TERMINAL_HANDOFF_ROUTE_STOPS:
                run.stop_reason = continuation_stop
                return TurnFlow.STOP
            next_start_screen = _start_screen_from_route_stop(continuation_stop)
            if next_start_screen is not None:
                run.current_start_screen = next_start_screen
            if provider_mode:
                if continuation_stop != "ready_main_menu":
                    run.stop_reason = "state_context_provider_requires_ready_main_menu"
                    run.exit_code = 2
                    return TurnFlow.STOP
                try:
                    run.current_provider_source = _fresh_provider_source(
                        fan_entry,
                        run.provider_sources,
                    )
                except ValueError as exc:
                    run.stop_reason = str(exc)
                    run.exit_code = 2
                    return TurnFlow.STOP
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _apply_condition_route_risk_and_persist(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    turn_index=turn_index,
                    turn_root=turn_root,
                    turn_entry=fan_entry,
                    summary=turn.condition_gate_summary,
                )
            _record_turn_truth_capture(turn_root, fan_entry)
            return TurnFlow.NEXT
        if route_stop != "ready_main_menu":
            fan_entry["code"] = 2
            fan_entry["report"] = {
                "is_valid": False,
                "status": fan_progress["reason"],
                "stop_reason": route_stop,
            }
            turn_reports.append(fan_entry)
            run.stop_reason = fan_progress["reason"]
            run.exit_code = 2
            return TurnFlow.STOP
        if provider_mode:
            try:
                run.current_provider_source = _fresh_provider_source(
                    fan_entry,
                    run.provider_sources,
                )
            except ValueError as exc:
                turn_reports.append(fan_entry)
                run.stop_reason = str(exc)
                run.exit_code = 2
                return TurnFlow.STOP
        turn.fan_shortfall_probe = fan_entry


def _handle_scheduled_race(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    if turn.race_schedule_summary is not None:
        if (
            turn.race_schedule_summary["status"]
            == "career_goal_schedule_unfulfillable"
        ):
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 0,
                    "race_schedule": turn.race_schedule_summary,
                    "report": {
                        "is_valid": True,
                        "status": "career_goal_schedule_unfulfillable",
                    },
                }
            )
            run.stop_reason = "career_goal_schedule_unfulfillable"
            return TurnFlow.STOP
        planned_race_ids = tuple(
            candidate["race_id"]
            for candidate in turn.race_schedule_summary["candidates"]
            if candidate["action_kind"] == "enter_race"
            and (candidate["priority"] in {"hard", "must"} or turn.race_schedule_summary["status"] == "count_race_reserved")
            and isinstance(candidate.get("race_id"), str)
        )
        if planned_race_ids:
            turn.turn_entry = {
                "turn_index": turn_index,
                "turn_id": turn_id,
                "code": 0,
                "race_schedule": turn.race_schedule_summary,
                "route_steps": [],
            }
            if turn.race_schedule_summary["status"] == "count_race_reserved":
                route_ok, route_stop, route_code = _run_count_reserved_race(
                    args, turn_root, turn.turn_entry, schedule_path=Path(turn.race_schedule_summary["path"]),
                    runtime=run.career_race_runtime, turn_index=turn_index)
                turn.turn_entry["code"] = route_code
                turn.turn_entry["report"] = {"is_valid": route_ok, "status": "count_race_routed", "stop_reason": route_stop}
                if turn.turn_entry.get("count_entry_confirmed") is True:
                    run.completed_race_turns += 1
                    run.completed_action_turns += 1
                turn_reports.append(turn.turn_entry)
                run.stop_reason, run.exit_code = route_stop, route_code
                return TurnFlow.STOP
            route_ok, route_stop, route_code = _run_race_route_step(
                args,
                turn_root,
                turn.turn_entry,
                planned_race_ids=planned_race_ids,
                schedule_packet_sha256=turn.race_schedule_summary[
                    "packet_sha256"
                ],
                suppress_result_continue=True,
            )
            turn.turn_entry["code"] = route_code
            turn.turn_entry["report"] = {
                "is_valid": route_ok,
                "status": "race_schedule_routed",
                "stop_reason": route_stop,
            }
            race_report = turn.turn_entry.get("race_route", {}).get("report", {})
            try:
                race_progress = inspect_scheduled_race_progress(
                    race_report,
                    planned_race_ids=planned_race_ids,
                    schedule_packet_sha256=turn.race_schedule_summary[
                        "packet_sha256"
                    ],
                )
            except ScheduledRaceProgressError as exc:
                race_progress = None
                turn.turn_entry["scheduled_race_progress"] = {
                    "schema_version": "uma.scheduled_race_progress.v1",
                    "entry_consumed": False,
                    "race_id": None,
                    "confirmation_step": None,
                    "reason": str(exc),
                }
            else:
                turn.turn_entry["scheduled_race_progress"] = race_progress.to_dict()
            if race_progress is None or not race_progress.entry_consumed:
                turn_reports.append(turn.turn_entry)
                run.stop_reason = route_stop
                run.exit_code = route_code
                return TurnFlow.STOP

            run.completed_race_turns += 1
            run.completed_action_turns += 1
            continuation_ok, continuation_stop, continuation_code = (
                _route_between_turns(
                    args,
                    turn_root,
                    turn.turn_entry,
                    current_turn_index=turn_index,
                    transition_resync=True,
                    control_driver=run.control_driver,
                    condition_race_guard=lambda _race_stop, _report: (
                        False,
                        "scheduled_race_continuation_race_boundary",
                    ),
                )
            )
            turn.turn_entry["report"] = {
                "is_valid": continuation_ok,
                "status": "scheduled_race_action_completed",
                "stop_reason": continuation_stop,
            }
            turn_reports.append(turn.turn_entry)
            if not continuation_ok:
                run.stop_reason = continuation_stop
                run.exit_code = continuation_code if continuation_code != 0 else 2
                return TurnFlow.STOP
            if continuation_stop in TERMINAL_ROUTE_STOPS:
                run.stop_reason = continuation_stop
                return TurnFlow.STOP
            if continuation_stop in TERMINAL_HANDOFF_ROUTE_STOPS:
                run.stop_reason = continuation_stop
                return TurnFlow.STOP
            next_start_screen = _start_screen_from_route_stop(
                continuation_stop
            )
            if next_start_screen is not None:
                run.current_start_screen = next_start_screen
            if run.provider_mode:
                if continuation_stop != "ready_main_menu":
                    run.stop_reason = (
                        "state_context_provider_requires_ready_main_menu"
                    )
                    run.exit_code = 2
                    return TurnFlow.STOP
                try:
                    run.current_provider_source = _fresh_provider_source(
                        turn.turn_entry,
                        run.provider_sources,
                    )
                except ValueError as exc:
                    run.stop_reason = str(exc)
                    run.exit_code = 2
                    return TurnFlow.STOP
            _record_turn_truth_capture(turn_root, turn.turn_entry)
            return TurnFlow.NEXT


def _schedule_main_menu(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    career_race_runtime = run.career_race_runtime
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    turn.race_schedule_summary = None
    turn.schedule_state = None
    turn.fan_shortfall_probe = None
    count_requires_schedule = False
    if run.current_start_screen == "main-menu":
        try:
            turn.schedule_state, run.current_provider_source = _race_schedule_before_training(
                args,
                turn_index=turn_index,
                turn_root=turn_root,
                context_path=turn.context_path,
                provider_source=run.current_provider_source,
                seen_sources=run.provider_sources,
                race_calendar=career_race_runtime.orchestrator.race_calendar,
                control_driver=run.control_driver,
            )
            binding_stop = career_race_runtime.bind_pending_goal(
                schedule_state=turn.schedule_state, provider_source=run.current_provider_source,
                turn_index=turn_index,
                recover_from_main_menu=args.recover_career_goal_from_main_menu,
            )
            count_requires_schedule = binding_stop == "count_calendar_bound_reservation_pending"
            if binding_stop is not None and (
                not count_requires_schedule
                or not career_race_runtime.orchestrator.race_scheduling_enabled
            ):
                turn_reports.append({
                    "turn_index": turn_index, "turn_id": turn_id, "code": 0,
                    "report": {"is_valid": True, "status": binding_stop},
                })
                run.stop_reason = binding_stop
                return TurnFlow.STOP
            if count_requires_schedule or career_race_runtime.requires_main_menu_schedule(
                state=turn.schedule_state[0] if turn.schedule_state is not None else None,
            ):
                if turn.schedule_state is None:
                    raise RaceSchedulerError("race_schedule_calendar_unbound")
                state, source_frame_sha256 = turn.schedule_state
                if source_frame_sha256 is None:
                    raise RaceSchedulerError("race_schedule_calendar_unbound")
                count_active = (career_race_runtime.orchestrator.goal_ledger_store.load(
                    career_race_runtime.ledger_path,
                    expected_run_session_id=career_race_runtime.run_dir.name).active_goals()
                    if count_requires_schedule else ())
                count_requirement_verified = (len(count_active) == 1
                    and count_active[0].goal_kind == "graded_race_rank_count"
                    and count_active[0].progress_basis == "verified_lower_bound"
                    and count_active[0].completed_count >= count_active[0].required_count)
                count_current = count_requires_schedule and not count_requirement_verified and any(
                    entry.grade == "G1" for entry in career_race_runtime.orchestrator.race_calendar.query_turn(
                        state.scenario_state["career_calendar_anchor"]["career_time"]["global_turn"], formal_only=False))
                policy_defer = False
                consecutive_defer = False
                previous_turn_root = _count_race_previous_turn_root(args, turn_index)
                previous_race = (
                    _count_race_previous_entry_evidence(args, turn_index)
                    if count_current and previous_turn_root is None
                    else None
                )
                if previous_race is not None:
                    current_races = tuple(
                        entry.race_id
                        for entry in career_race_runtime.orchestrator.race_calendar.query_turn(
                            state.scenario_state["career_calendar_anchor"]["career_time"]["global_turn"],
                            formal_only=False,
                        )
                        if entry.grade == "G1"
                    )
                    proof_path = turn_root / "count_consecutive_race_block.json"
                    _write_canonical_json_atomic(proof_path, {
                        "schema_version": "count_consecutive_race_block.v1",
                        "run_session_id": args.run_session_id,
                        "previous_runner_turn": turn_index - 1,
                        "current_runner_turn": turn_index,
                        "current_race_ids": list(current_races),
                        "previous_race_report": previous_race,
                    })
                    proof_sha = hashlib.sha256(proof_path.read_bytes()).hexdigest()
                    state_payload = state.to_dict()
                    state_payload["scenario_state"]["race_eligibility"] = {
                        race_id: {
                            "aptitude_ok": None,
                            "condition_ok": None,
                            "consecutive_race_ok": False,
                            "evidence_sha256": proof_sha,
                        }
                        for race_id in current_races
                    }
                    state = TrainingTurnState.from_dict(state_payload)
                    consecutive_defer = True
                if count_current and (
                    args.count_race_inspection_report
                    or args.count_race_history_json
                    or previous_turn_root is not None
                ):
                    schedule_decision, schedule_path = _prepare_count_race_reservation(
                        args, turn_root, career_race_runtime, turn_index=turn_index,
                        condition_report_path=turn.condition_report_path,
                        condition_binding_key=turn.condition_binding_key,
                        previous_turn_root=previous_turn_root,
                    )
                    if args.count_race_history_json and schedule_decision.status == "defer_to_local_policy":
                        persisted = json.loads(schedule_path.read_text(encoding="utf-8"))
                        proof = persisted["count_race_policy"]
                        if _count_policy_defer_decision(proof) != schedule_decision:
                            raise RaceSchedulerError("count_goal_current_schedule_persistence_mismatch")
                        run.current_provider_source = dict(proof["main_source"])
                        turn.schedule_state = _race_schedule_state_for_turn(turn_index=turn_index,
                            turn_root=turn_root, context_path=turn.context_path, provider_source=run.current_provider_source,
                            race_calendar=career_race_runtime.orchestrator.race_calendar)
                        if career_race_runtime.bind_pending_goal(schedule_state=turn.schedule_state,
                            provider_source=run.current_provider_source, turn_index=turn_index) != "count_calendar_bound_reservation_pending":
                            raise RaceSchedulerError("count_goal_current_schedule_required")
                        state, source_frame_sha256 = turn.schedule_state
                        run.provider_sources.add((run.current_provider_source["path"], run.current_provider_source["sha256"]))
                        policy_defer = True
                else:
                    schedule_decision, schedule_path = career_race_runtime.plan_and_persist(
                        state=state,
                        source_frame_sha256=source_frame_sha256,
                        turn_index=turn_index,
                    )
                if count_requires_schedule and (not isinstance(schedule_decision, RaceScheduleDecision)
                                                or schedule_decision.status != "count_race_reserved"):
                    store = career_race_runtime.orchestrator.goal_ledger_store
                    ledger = store.load(career_race_runtime.ledger_path,
                                        expected_run_session_id=career_race_runtime.run_dir.name)
                    active = ledger.active_goals()
                    if (not isinstance(schedule_decision, RaceScheduleDecision)
                        or schedule_decision.status != "defer_to_local_policy"
                        or len(schedule_decision.candidates) != 1
                        or schedule_decision.required_remaining
                        or schedule_decision.verified_opportunity_race_ids
                        or len(active) != 1 or active[0].goal_kind != "graded_race_rank_count"
                        or active[0].progress_basis != "verified_lower_bound"
                        or active[0].deadline_turn is None):
                        raise RaceSchedulerError("count_goal_current_schedule_required")
                    candidate = schedule_decision.candidates[0]
                    if (candidate.action_kind != "defer_to_local_policy" or candidate.race_id is not None
                         or candidate.priority != "none" or candidate.reasons != (
                             "count_goal_requirement_verified_waiting_system"
                             if active[0].completed_count >= active[0].required_count else
                             "count_grade_race_consecutive_blocked" if consecutive_defer else
                             "count_race_policy_defer" if policy_defer else "no_current_count_grade_race",)
                        or candidate.source_goal_ids != (active[0].goal_instance_id,)):
                        raise RaceSchedulerError("count_goal_current_schedule_required")
                    persisted = json.loads(schedule_path.read_text(encoding="utf-8"))
                    if persisted != {
                        "schema_version": "race_schedule_decision.v1",
                        "run_session_id": career_race_runtime.run_dir.name,
                        "turn_index": turn_index, "source_frame_sha256": source_frame_sha256,
                        "ledger_path": str(career_race_runtime.ledger_path),
                        "ledger_revision": ledger.revision, "ledger_view_sha256": ledger.current_view_sha256,
                        "decision": race_schedule_decision_to_dict(schedule_decision),
                        **({"count_race_policy": proof} if policy_defer else {}),
                    }:
                        raise RaceSchedulerError("count_goal_current_schedule_persistence_mismatch")
                turn.race_schedule_summary = {
                    "path": str(schedule_path),
                    **race_schedule_decision_to_dict(schedule_decision),
                }
        except (
            CareerGoalLedgerError,
            OSError,
            RaceSchedulerError,
            UnicodeError,
            ValueError,
        ) as exc:
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 2,
                    "race_schedule": {
                        "status": "race_schedule_invalid",
                        "error": str(exc),
                    },
                    "report": {
                        "is_valid": False,
                        "status": "race_schedule_invalid",
                    },
                }
            )
            run.stop_reason = "race_schedule_invalid"
            run.exit_code = 2
            return TurnFlow.STOP
