"""Open a turn, resolve its condition authority, and check terminal skill entry."""
from __future__ import annotations

import secrets
from core.auto_trainer.condition_gate import ConditionProbePolicy
from .conditions import _ConditionGateFailure, _prepare_condition_turn_authority
from .count_races import _pending_career_goal_stop_reason
from .provider import (
    _provider_source_failure,
    _resolve_state_context_path,
    _state_context_path_for_turn,
)
from .route_io import _next_route_artifact_dir, _run_explicit_condition_probe
from .run_state import SupervisedRun, SupervisedTurn, TurnFlow
from .terminal_skills import _maybe_run_terminal_skill_entry


def _open_turn(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    provider_mode = run.provider_mode
    turn_reports = run.turn_reports
    turn.turn_index = args.start_turn_index + turn.offset
    turn.turn_id = f"{args.run_session_id}_turn_{turn.turn_index:03d}"
    turn.turn_root = run.output_root / turn.turn_id
    prior_roots = (turn.turn_root, *turn.turn_root.glob("route_steps/*_one_turn_attempt"))
    if any((root / "decision").exists() for root in prior_roots):
        run.stop_reason, run.exit_code = "one_turn_retry_execution_evidence_present", 2
        turn_reports.append({"turn_index": turn.turn_index, "turn_id": turn.turn_id, "code": 2,
                             "report": {"is_valid": False, "status": run.stop_reason}})
        return TurnFlow.STOP
    if turn.turn_root.exists() and any(turn.turn_root.iterdir()):
        turn.turn_root = _next_route_artifact_dir(turn.turn_root, {}, "one_turn_attempt")
        turn.turn_root.mkdir(parents=True, exist_ok=False)
    if provider_mode:
        if run.current_provider_source is None:
            return _provider_source_failure(
                args,
                turn_reports,
                run.pre_route_report,
                "state_context_provider_source_missing",
            )
        turn.context_path = None
    else:
        try:
            turn.context_path = run.resolved_context_paths.pop(turn.turn_index, None)
            if turn.context_path is None:
                turn.context_path = _resolve_state_context_path(args, turn.turn_index)
        except ValueError as exc:
            turn_reports.append(
                {
                    "turn_index": turn.turn_index,
                    "turn_id": turn.turn_id,
                    "code": 2,
                    "state_context_source_path": _state_context_path_for_turn(args, turn.turn_index),
                    "report": {
                        "is_valid": False,
                        "status": "state_context_invalid",
                        "error": str(exc),
                    },
                }
            )
            run.stop_reason = "state_context_invalid"
            run.exit_code = 2
            return TurnFlow.STOP
    if not provider_mode and turn.context_path is None:
        turn_reports.append(
            {
                "turn_index": turn.turn_index,
                "turn_id": turn.turn_id,
                "code": 2,
                "state_context_source_path": _state_context_path_for_turn(args, turn.turn_index),
                "report": {
                    "is_valid": False,
                    "status": "state_context_invalid",
                    "error": str(exc),
                },
            }
        )
        run.stop_reason = "state_context_invalid"
        run.exit_code = 2
        return TurnFlow.STOP


def _probe_turn_conditions(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    authority_cache = run.authority_cache
    tracker = run.tracker
    tracker_store = run.tracker_store
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    turn.condition_report_path = None
    turn.condition_probe_report = None
    turn.condition_binding_key = None
    turn.condition_gate_summary = None
    if run.condition_policy is ConditionProbePolicy.ALWAYS:
        turn.condition_binding_key = secrets.token_hex(32)
        turn.condition_report_path, turn.condition_probe_report, condition_probe_code = (
            _run_explicit_condition_probe(
                args,
                turn_root,
                turn_id=turn_id,
                turn_index=turn_index,
                formal_condition_binding_key=turn.condition_binding_key,
            )
        )
        if condition_probe_code != 0 or turn.condition_report_path is None:
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 2,
                    "condition_probe": turn.condition_probe_report,
                    "report": {
                        "is_valid": False,
                        "status": "condition_probe_failed",
                    },
                }
            )
            run.stop_reason = "condition_probe_failed"
            run.exit_code = 2
            return TurnFlow.STOP
    elif run.condition_policy is ConditionProbePolicy.TRIGGERED:
        assert tracker is not None and tracker_store is not None and authority_cache is not None
        assert run.current_provider_source is not None
        try:
            authority = _prepare_condition_turn_authority(
                args=args,
                tracker=tracker,
                tracker_store=tracker_store,
                authority_cache=authority_cache,
                current_provider_source=run.current_provider_source,
                turn_root=turn_root,
                turn_id=turn_id,
                turn_index=turn_index,
                critical_race=False,
                recovery_reason=run.tracker_recovery_reason,
                control_driver=run.control_driver,
            )
        except _ConditionGateFailure as exc:
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 2,
                    "condition_gate": {"status": str(exc)},
                    "report": {"is_valid": False, "status": str(exc)},
                }
            )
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
        run.tracker_recovery_reason = None


def _check_terminal_entry(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    pending_reason = None
    if run.current_start_screen != "main-menu":
        pending_reason = (
            "career_goal_recovery_requires_main_menu" if args.recover_career_goal_from_main_menu
            else _pending_career_goal_stop_reason(args)
        )
    if pending_reason is not None:
        turn_reports.append({"turn_index": turn_index, "turn_id": turn_id, "code": 2,
                             "report": {"is_valid": False, "status": pending_reason}})
        run.stop_reason, run.exit_code = pending_reason, 2
        return TurnFlow.STOP
    if run.current_start_screen == "main-menu" and args.allow_terminal_skill_entry:
        skill_entry = _maybe_run_terminal_skill_entry(
            args,
            turn.turn_root,
            turn.context_path,
            run.current_provider_source,
            turn_index=turn_index,
        )
        if skill_entry == "handoff":
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 0,
                    "terminal_skill_entry": {"status": "handoff_ready"},
                    "report": {
                        "is_valid": True,
                        "status": "skill_acquisition_handoff",
                    },
                }
            )
            run.stop_reason = "skill_acquisition_handoff"
            return TurnFlow.STOP
        if skill_entry == "unverified":
            turn_reports.append(
                {
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "code": 2,
                    "terminal_skill_entry": {"status": "unverified"},
                    "report": {
                        "is_valid": False,
                        "status": "terminal_skill_entry_unverified",
                    },
                }
            )
            run.stop_reason = "terminal_skill_entry_unverified"
            run.exit_code = 2
            return TurnFlow.STOP
