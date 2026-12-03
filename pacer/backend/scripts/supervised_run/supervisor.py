"""Run initialization, pre-turn routing, supervised turn loop, and final accounting."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.career_goal_ledger import CareerGoalLedgerError
from core.auto_trainer.condition_authority import ConditionAuthorityCache
from core.auto_trainer.condition_gate import ConditionProbePolicy
from core.auto_trainer.condition_tracker_store import ConditionTrackerStore
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.external_terminal_skill_handoff import ExternalTerminalSkillHandoffError
from core.auto_trainer.route_transition_session import (
    RouteTransitionSession,
    RouteTransitionStatus,
)
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityError
from core.auto_trainer.terminal_skill_handoff import TerminalSkillHandoffError
from core.auto_trainer.terminal_skill_lifecycle import TerminalSkillLifecycleError
from .career import _prepare_career_race_runtime, _route_transition_path
from .conditions import (
    _ConditionGateFailure,
    _apply_pre_route_condition_risk_and_persist,
    _prepare_condition_turn_authority,
    _resolved_condition_probe_policy,
    _triggered_condition_failure,
    _validate_explicit_condition_probe,
    _write_condition_turn_summary,
)
from .count_races import _resume_count_reserved_race, _run_current_count_race_inspection
from .event_identity import _load_run_trainee_identity_authority
from .options import _validate_ai_review_source
from .progressive import _run_progressive_supervised
from .provider import (
    _add_action_accounting,
    _fresh_provider_source,
    _provider_source_failure,
    _provider_source_from_route_step,
    _resolve_state_context_path,
    _uses_state_context_provider,
    _validate_state_context_configuration,
)
from .route import (
    TERMINAL_ROUTE_STOPS,
    _requires_critical_race_authority,
    _route_between_turns,
    _start_screen_from_route_stop,
)
from .run_state import SupervisedRun, SupervisedTurn, TurnFlow
from .terminal_skills import _load_consumed_terminal_skill_binding
from .turn_preparation import _check_terminal_entry, _open_turn, _probe_turn_conditions
from .turn_races import _handle_fan_shortfall, _handle_scheduled_race, _schedule_main_menu
from .turn_training import _archive_turn, _execute_training_turn, _route_after_action


def _prepare_run(run: SupervisedRun):
    args = run.args
    if (
        not isinstance(args.start_turn_index, int)
        or isinstance(args.start_turn_index, bool)
        or args.start_turn_index < 1
    ):
        raise ValueError("start_turn_index_must_be_positive")
    if args.max_training_turns <= 0:
        raise ValueError("max_training_turns_must_be_positive")
    if args.inspect_current_count_races:
        return _run_current_count_race_inspection(args)
    if (args.count_race_resume_report or args.count_race_resume_report_sha256
        or getattr(args, "count_race_restart_evidence", None) or getattr(args, "count_race_restart_evidence_sha256", None)):
        return _resume_count_reserved_race(args)
    if args.event_formal_generation <= 0:
        raise ValueError("event_formal_generation_must_be_positive")
    try:
        run.consumed_terminal_binding = _load_consumed_terminal_skill_binding(args)
        if args.allow_career_end_finish_after_skill_handoff and (
            run.consumed_terminal_binding is None
            or not (args.route_before_first_turn or _uses_state_context_provider(args))
        ):
            raise ValueError("career_end_finish_requires_consumed_terminal_resume")
    except (
        OSError,
        ValueError,
        TerminalSkillHandoffError,
        TerminalSkillLifecycleError,
        ExternalTerminalSkillHandoffError,
    ) as exc:
        return (
            {
                "is_valid": False,
                "status": "stopped",
                "run_session_id": args.run_session_id,
                "completed_training_turns": 0,
                "requested_training_turns": args.max_training_turns,
                "stop_reason": "terminal_skill_resume_binding_invalid",
                "error": str(exc),
                "turn_reports": [],
            },
            2,
        )
    _validate_ai_review_source(args)
    _validate_state_context_configuration(args)
    _validate_explicit_condition_probe(args)
    try:
        run.run_trainee_authority = (
            _load_run_trainee_identity_authority(
                Path(args.run_trainee_authority_json),
                expected_run_session_id=args.run_session_id,
            )
            if args.run_trainee_authority_json
            else None
        )
    except (OSError, UnicodeError, json.JSONDecodeError, RunTraineeIdentityError, ValueError) as exc:
        return (
            {
                "is_valid": False,
                "status": "stopped",
                "run_session_id": args.run_session_id,
                "completed_training_turns": 0,
                "requested_training_turns": args.max_training_turns,
                "stop_reason": "run_trainee_authority_invalid",
                "error": str(exc),
                "turn_reports": [],
            },
            2,
        )
    run.condition_policy = _resolved_condition_probe_policy(args)
    if args.route_engine == "progressive":
        if args.mode == "live":
            return _triggered_condition_failure(
                args, "progressive_condition_gate_unavailable"
            )
        progressive_report, progressive_code = _run_progressive_supervised(args)
        _add_action_accounting(
            progressive_report,
            requested=args.max_training_turns,
            completed=int(progressive_report.get("completed_training_turns") or 0),
        )
        return progressive_report, progressive_code

    run.tracker = None
    run.tracker_store = None
    run.authority_cache = None
    run.tracker_recovery_reason = None
    if run.condition_policy is ConditionProbePolicy.TRIGGERED:
        if not args.dashboard_run_dir:
            return _triggered_condition_failure(args, "triggered_condition_tracker_store_required")
        dashboard_run_dir = Path(args.dashboard_run_dir)
        runtime_root = dashboard_run_dir / ".runtime"
        run.tracker_store = ConditionTrackerStore(runtime_root / "condition_tracker.v1.json")
        run.authority_cache = ConditionAuthorityCache(dashboard_run_dir)
        loaded = run.tracker_store.load(
            expected_run_id=dashboard_run_dir.name,
            current_turn=args.start_turn_index,
            audit_interval=args.condition_audit_interval,
        )
        run.tracker = loaded.tracker
        run.tracker_recovery_reason = loaded.recovery_reason

    run.output_root = Path(args.output_root)
    try:
        run.career_race_runtime = _prepare_career_race_runtime(args)
    except (CareerGoalLedgerError, OSError, ValueError) as exc:
        return (
            {
                "is_valid": False,
                "status": "stopped",
                "run_session_id": args.run_session_id,
                "completed_training_turns": 0,
                "requested_training_turns": args.max_training_turns,
                "stop_reason": "career_race_runtime_invalid",
                "error": str(exc),
                "turn_reports": [],
            },
            2,
        )
    run.turn_reports = []
    run.completed_training_turns = 0
    run.completed_race_turns = 0
    run.completed_action_turns = 0
    run.stop_reason = "max_training_turns_reached"
    run.exit_code = 0
    run.pre_route_report = None
    run.provider_mode = _uses_state_context_provider(args)
    run.bootstrap_start_screen = args.start_screen
    run.provider_boundary = "main-menu" if run.provider_mode else None
    run.current_start_screen = run.bootstrap_start_screen
    first_turn_index = args.start_turn_index
    run.resolved_context_paths = (
        {}
        if run.provider_mode
        else {first_turn_index: _resolve_state_context_path(args, first_turn_index)}
    )
    run.provider_sources = set()
    run.current_provider_source = None
    run.control_boundary = None

    route_transition_path = _route_transition_path(args)
    if not route_transition_path.exists():
        RouteTransitionSession.new(args.run_session_id).save(route_transition_path)
    route_transition = RouteTransitionSession.load(
        route_transition_path,
        expected_run_session_id=args.run_session_id,
    )
    run.resume_pending_transition = bool(
        route_transition.status == RouteTransitionStatus.TRACKING
        and route_transition.expected_next_states
    )


def _summarize_run(run: SupervisedRun):
    args = run.args
    turn_reports = run.turn_reports
    completed_stop_reasons = {"max_training_turns_reached", *TERMINAL_ROUTE_STOPS}
    report = {
        "is_valid": run.exit_code == 0,
        "status": (
            "control_stopped"
            if run.stop_reason == "control_stopped"
            else "completed"
            if run.stop_reason in completed_stop_reasons
            else "stopped"
        ),
        "run_session_id": args.run_session_id,
        "completed_training_turns": run.completed_training_turns,
        "completed_race_turns": run.completed_race_turns,
        "completed_action_turns": run.completed_action_turns,
        "requested_training_turns": args.max_training_turns,
        "stop_reason": run.stop_reason,
        "turn_reports": turn_reports,
    }
    if run.pre_route_report is not None:
        report["pre_route"] = run.pre_route_report
    for terminal_entry in reversed(turn_reports):
        terminal_handoff = terminal_entry.get("terminal_skill_handoff")
        if isinstance(terminal_handoff, dict):
            report["terminal_skill_handoff"] = terminal_handoff
            break
    if run.control_boundary is not None:
        report["control_boundary"] = run.control_boundary
    if (
        run.consumed_terminal_binding is not None
        and run.exit_code == 0
        and report["is_valid"] is True
    ):
        report.update(run.consumed_terminal_binding)
    _add_action_accounting(
        report,
        requested=args.max_training_turns,
        completed=run.completed_action_turns,
    )
    return (report, run.exit_code)


def run_supervised(
    args: argparse.Namespace,
    *,
    control_driver: CooperativeRunnerDriver | None = None,
) -> tuple[dict[str, Any], int]:
    run = SupervisedRun(
        args=args, control_driver=control_driver,
    )
    result = _prepare_run(run)
    if result is not None:
        return result
    result = _route_before_first_turn(run)
    if result is not None:
        return result
    run.training_parser = None
    for offset in range(args.max_training_turns):
        turn = SupervisedTurn()
        turn.offset = offset
        outcome = _run_training_stages(run, turn)
        if outcome is TurnFlow.STOP:
            break
        if outcome is not None and outcome is not TurnFlow.NEXT:
            return outcome
    else:
        run.stop_reason = "max_training_turns_reached"
    return _summarize_run(run)


def _run_training_stages(run: SupervisedRun, turn: SupervisedTurn):
    for stage in (
        _open_turn,
        _probe_turn_conditions,
        _schedule_main_menu,
        _handle_fan_shortfall,
        _handle_scheduled_race,
        _check_terminal_entry,
        _execute_training_turn,
        _route_after_action,
        _archive_turn,
    ):
        outcome = stage(run, turn)
        if outcome is not None:
            return outcome
    return None


def _route_before_first_turn(run: SupervisedRun):
    args = run.args
    authority_cache = run.authority_cache
    control_driver = run.control_driver
    output_root = run.output_root
    provider_mode = run.provider_mode
    tracker = run.tracker
    tracker_store = run.tracker_store
    turn_reports = run.turn_reports
    if args.route_before_first_turn or provider_mode:
        run.pre_route_report = {
            "turn_index": args.start_turn_index - 1,
            "turn_id": f"{args.run_session_id}_pre_route",
        }
        def pre_route_condition_race_guard(
            race_stop: str, advance_report: dict[str, Any]
        ) -> tuple[bool, str]:

            if not _requires_critical_race_authority(race_stop):
                return True, ""
            if run.condition_policy is not ConditionProbePolicy.TRIGGERED:
                return True, ""
            assert tracker is not None and tracker_store is not None and authority_cache is not None
            try:
                race_source = _provider_source_from_route_step(advance_report)
                authority = _prepare_condition_turn_authority(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    authority_cache=authority_cache,
                    current_provider_source=race_source,
                    turn_root=output_root / f"{args.run_session_id}_pre_route" / "race_condition_gate",
                    turn_id=f"{args.run_session_id}_pre_route_race_gate",
                    turn_index=args.start_turn_index,
                    critical_race=True,
                    recovery_reason=run.tracker_recovery_reason,
                    control_driver=control_driver,
                )
            except (_ConditionGateFailure, ValueError):
                return False, "condition_probe_required_before_race_route"
            run.tracker_recovery_reason = None
            # This is a pre-action probe.  It is intentionally not committed
            # until a training action has actually completed.
            _write_condition_turn_summary(
                output_root / f"{args.run_session_id}_pre_route", authority.summary
            )
            return True, ""

        route_ok, route_stop_reason, route_exit_code = _route_between_turns(
            args,
            output_root / f"{args.run_session_id}_pre_route",
            run.pre_route_report,
            current_turn_index=args.start_turn_index,
            transition_resync=not run.resume_pending_transition,
            bootstrap_state=(
                None
                if run.resume_pending_transition
                else (
                    "modal"
                    if run.consumed_terminal_binding is not None
                    else run.bootstrap_start_screen
                )
            ),
            consumed_terminal_binding=run.consumed_terminal_binding,
            control_driver=control_driver,
            condition_race_guard=(
                pre_route_condition_race_guard
                if run.condition_policy is ConditionProbePolicy.TRIGGERED
                else None
            ),
        )
        if route_ok and route_stop_reason in TERMINAL_ROUTE_STOPS:
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _apply_pre_route_condition_risk_and_persist(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    pre_route_report=run.pre_route_report,
                )
            early_report = {
                    "is_valid": True,
                    "status": "completed",
                    "run_session_id": args.run_session_id,
                    "completed_training_turns": 0,
                    "requested_training_turns": args.max_training_turns,
                    "stop_reason": route_stop_reason,
                    "pre_route": run.pre_route_report,
                    "turn_reports": turn_reports,
                }
            _add_action_accounting(
                early_report,
                requested=args.max_training_turns,
                completed=0,
            )
            if run.consumed_terminal_binding is not None:
                early_report.update(run.consumed_terminal_binding)
            return early_report, 0
        if not route_ok:
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _apply_pre_route_condition_risk_and_persist(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    pre_route_report=run.pre_route_report,
                )
            failure_code = route_exit_code if route_exit_code != 0 else 2
            early_report = {
                    "is_valid": False,
                    "status": "stopped",
                    "run_session_id": args.run_session_id,
                    "completed_training_turns": 0,
                    "requested_training_turns": args.max_training_turns,
                    "stop_reason": route_stop_reason,
                    "pre_route": run.pre_route_report,
                    "turn_reports": turn_reports,
                }
            _add_action_accounting(
                early_report,
                requested=args.max_training_turns,
                completed=0,
            )
            return early_report, failure_code
        next_start_screen = _start_screen_from_route_stop(route_stop_reason)
        if next_start_screen is not None:
            run.current_start_screen = next_start_screen
        if provider_mode:
            required_stop = f"ready_{run.provider_boundary.replace('-', '_')}"
            if route_stop_reason != required_stop:
                return _provider_source_failure(
                    args,
                    turn_reports,
                    run.pre_route_report,
                    "state_context_provider_requires_ready_main_menu",
                )
            try:
                run.current_provider_source = _fresh_provider_source(
                    run.pre_route_report,
                    run.provider_sources,
                )
            except ValueError as exc:
                return _provider_source_failure(
                    args,
                    turn_reports,
                    run.pre_route_report,
                    str(exc),
                )
        if run.condition_policy is ConditionProbePolicy.TRIGGERED:
            assert tracker is not None and tracker_store is not None
            _apply_pre_route_condition_risk_and_persist(
                args=args,
                tracker=tracker,
                tracker_store=tracker_store,
                pre_route_report=run.pre_route_report,
            )
