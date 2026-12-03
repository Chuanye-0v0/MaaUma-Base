"""Execute one supervised action, persist its receipt, and route to the next turn."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from core.auto_trainer.condition_gate import ConditionProbePolicy
from core.auto_trainer.dashboard_v2 import record_dashboard_turn
from core.auto_trainer.route_transition_session import RouteTransitionError
from .conditions import (
    _ConditionGateFailure,
    _apply_condition_route_risk_and_persist,
    _prepare_condition_turn_authority,
    _save_condition_tracker_after_action,
    _write_condition_turn_summary,
)
from .event_identity import _attach_prior_event_context_shadow
from .options import _one_turn_argv
from .paths import ROOT
from .provider import _fresh_provider_source, _provider_source_from_route_step
from .receipts import (
    _record_rest_route_receipt,
    _record_training_route_receipt,
    _record_turn_truth_capture,
)
from .route import (
    TERMINAL_HANDOFF_ROUTE_STOPS,
    TERMINAL_ROUTE_STOPS,
    _requires_critical_race_authority,
    _route_between_turns,
    _start_screen_from_route_stop,
)
from .route_io import _invoke_one_turn
from .run_state import SupervisedRun, SupervisedTurn, TurnFlow


def _execute_training_turn(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    tracker = run.tracker
    tracker_store = run.tracker_store
    turn_id = turn.turn_id
    turn_index = turn.turn_index
    turn_root = turn.turn_root
    if run.training_parser is None:
        from core.training_parser import TrainingParser

        run.training_parser = TrainingParser(
            use_mimo=False, recognition_mode="lightweight",
            larc_roster_path=run.output_root / args.run_session_id / "larc_member_roster.json",
        )
    one_turn_report, one_turn_code = _invoke_one_turn(
        _one_turn_argv(
            args,
            turn_index,
            turn_id,
            turn_root,
            run.current_start_screen,
            turn.context_path,
            run.current_provider_source["path"] if run.current_provider_source else None,
            run.current_provider_source.get("consensus_paths", ())
            if run.current_provider_source
            else (),
            turn.condition_report_path,
        ),
        formal_condition_binding_key=turn.condition_binding_key,
        control_driver=run.control_driver,
        training_parser=run.training_parser,
    )
    turn.turn_entry = {
            "turn_index": turn_index,
            "turn_id": turn_id,
            "code": one_turn_code,
            "state_context_source_path": str(turn.context_path) if turn.context_path else None,
            "report": one_turn_report,
        }
    if turn.fan_shortfall_probe is not None:
        turn.turn_entry["fan_shortfall_probe"] = turn.fan_shortfall_probe
    if turn.condition_probe_report is not None:
        turn.turn_entry["condition_probe"] = turn.condition_probe_report
    if turn.condition_gate_summary is not None:
        turn.turn_entry["condition_gate"] = turn.condition_gate_summary
    if run.current_provider_source is not None:
        turn.turn_entry["state_context_provider"] = dict(run.current_provider_source)
        artifacts = one_turn_report.get("artifacts")
        if isinstance(artifacts, dict):
            for key in (
                "state_context_provider_path",
                "state_context_snapshot_path",
                "source_screenshot_path",
                "source_screenshot_sha256",
            ):
                if isinstance(artifacts.get(key), str):
                    turn.turn_entry["state_context_provider"][key] = artifacts[key]
    if turn.race_schedule_summary is not None:
        turn.turn_entry["race_schedule"] = turn.race_schedule_summary
    run.turn_reports.append(turn.turn_entry)

    if one_turn_code != 0 or not one_turn_report.get("is_valid"):
        _record_turn_truth_capture(turn_root, turn.turn_entry)
        run.stop_reason = str(one_turn_report.get("status", "one_turn_failed"))
        run.exit_code = 2
        return TurnFlow.STOP
    if one_turn_report.get("status") != "completed":
        _record_turn_truth_capture(turn_root, turn.turn_entry)
        run.stop_reason = str(one_turn_report.get("status", "one_turn_not_completed"))
        if run.stop_reason == "control_stopped":
            boundary = one_turn_report.get("control_boundary")
            if isinstance(boundary, str):
                run.control_boundary = boundary
        return TurnFlow.STOP

    live_loop = one_turn_report.get("stages", {}).get("live_loop", {})
    execution = live_loop.get("execution", {}) if isinstance(live_loop, dict) else {}
    if not execution.get("performed"):
        _record_turn_truth_capture(turn_root, turn.turn_entry)
        run.stop_reason = str(execution.get("reason", "training_not_performed"))
        return TurnFlow.STOP
    is_training_action = (
        isinstance(live_loop, dict)
        and isinstance(live_loop.get("decision"), dict)
        and live_loop["decision"].get("action") == "train"
    )
    is_rest_action = (
        isinstance(live_loop, dict)
        and isinstance(live_loop.get("decision"), dict)
        and live_loop["decision"].get("action") == "rest"
    )
    is_clinic_action = (
        isinstance(live_loop, dict)
        and isinstance(live_loop.get("decision"), dict)
        and live_loop["decision"].get("action") == "clinic"
    )
    turn.transition_resync_after_action = True
    if is_training_action:
        try:
            turn.turn_entry["training_route_receipt"] = _record_training_route_receipt(
                args=args,
                execution=execution,
            )
        except (OSError, RouteTransitionError) as exc:
            _record_turn_truth_capture(turn_root, turn.turn_entry)
            run.stop_reason = f"training_route_receipt:{exc}"
            run.exit_code = 2
            return TurnFlow.STOP
        turn.transition_resync_after_action = False
    elif is_rest_action:
        try:
            turn.turn_entry["rest_route_receipt"] = _record_rest_route_receipt(
                args=args,
                execution=execution,
            )
        except (OSError, RouteTransitionError) as exc:
            _record_turn_truth_capture(turn_root, turn.turn_entry)
            run.stop_reason = f"rest_route_receipt:{exc}"
            run.exit_code = 2
            return TurnFlow.STOP
        turn.transition_resync_after_action = False
    turn.prior_event_context = _attach_prior_event_context_shadow(
        turn_entry=turn.turn_entry,
        run_session_id=args.run_session_id,
        global_action_turn=turn_index,
        turn_root=turn_root,
        one_turn_report=one_turn_report,
    )
    if run.condition_policy is ConditionProbePolicy.TRIGGERED:
        assert tracker is not None and tracker_store is not None
        if is_clinic_action:
            tracker.mark_dirty()
            if turn.condition_gate_summary is not None:
                turn.condition_gate_summary["dirty"] = True
                _write_condition_turn_summary(turn_root, turn.condition_gate_summary)
        _save_condition_tracker_after_action(
            args=args,
            tracker=tracker,
            tracker_store=tracker_store,
            turn_index=turn_index,
            summary=turn.condition_gate_summary,
        )
    run.completed_training_turns += 1
    run.completed_action_turns += 1


def _route_after_action(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    authority_cache = run.authority_cache
    control_driver = run.control_driver
    provider_mode = run.provider_mode
    tracker = run.tracker
    tracker_store = run.tracker_store
    turn_entry = turn.turn_entry
    turn_index = turn.turn_index
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    should_route_after_action = (provider_mode and turn.offset < args.max_training_turns - 1) or (
        args.advance_between_turns and (
        turn.offset < args.max_training_turns - 1 or args.advance_after_final_action
        )
    )
    if should_route_after_action:
        def condition_race_guard(
            race_stop: str, advance_report: dict[str, Any]
        ) -> tuple[bool, str]:

            if not _requires_critical_race_authority(race_stop):
                return True, ""
            assert tracker is not None and tracker_store is not None and authority_cache is not None
            assert run.current_provider_source is not None
            try:
                race_source = _provider_source_from_route_step(advance_report)
            except ValueError:
                return False, "condition_probe_required_before_race_route"
            try:
                authority = _prepare_condition_turn_authority(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    authority_cache=authority_cache,
                    current_provider_source=race_source,
                    turn_root=turn_root / "race_condition_gate",
                    turn_id=f"{turn.turn_id}_race_gate",
                    turn_index=turn_index,
                    critical_race=True,
                    recovery_reason=None,
                    control_driver=control_driver,
                )
            except _ConditionGateFailure as exc:
                return False, str(exc)
            turn.condition_gate_summary = authority.summary
            turn_reports[-1]["condition_gate"] = turn.condition_gate_summary
            _write_condition_turn_summary(turn_root, turn.condition_gate_summary)
            _save_condition_tracker_after_action(
                args=args,
                tracker=tracker,
                tracker_store=tracker_store,
                turn_index=turn_index,
                summary=turn.condition_gate_summary,
            )
            return True, ""

        route_ok, route_stop_reason, route_exit_code = _route_between_turns(
            args,
            turn_root,
            turn_reports[-1],
            current_turn_index=turn_index,
            transition_resync=turn.transition_resync_after_action,
            control_driver=control_driver,
            condition_race_guard=(
                condition_race_guard
                if run.condition_policy is ConditionProbePolicy.TRIGGERED
                else None
            ),
            prior_event_context=turn.prior_event_context,
            run_trainee_authority=run.run_trainee_authority,
        )
        if not route_ok:
            _record_turn_truth_capture(turn_root, turn_entry)
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _apply_condition_route_risk_and_persist(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    turn_index=turn_index,
                    turn_root=turn_root,
                    turn_entry=turn_reports[-1],
                    summary=turn.condition_gate_summary,
                )
            run.stop_reason = route_stop_reason
            run.exit_code = route_exit_code if route_exit_code != 0 else 2
            return TurnFlow.STOP
        if route_stop_reason in TERMINAL_ROUTE_STOPS:
            _record_turn_truth_capture(turn_root, turn_entry)
            if run.condition_policy is ConditionProbePolicy.TRIGGERED:
                assert tracker is not None and tracker_store is not None
                _apply_condition_route_risk_and_persist(
                    args=args,
                    tracker=tracker,
                    tracker_store=tracker_store,
                    turn_index=turn_index,
                    turn_root=turn_root,
                    turn_entry=turn_reports[-1],
                    summary=turn.condition_gate_summary,
                )
            run.stop_reason = route_stop_reason
            return TurnFlow.STOP
        if route_stop_reason in TERMINAL_HANDOFF_ROUTE_STOPS:
            _record_turn_truth_capture(turn_root, turn_entry)
            run.stop_reason = route_stop_reason
            return TurnFlow.STOP
        next_start_screen = _start_screen_from_route_stop(route_stop_reason)
        if next_start_screen is not None:
            run.current_start_screen = next_start_screen
        if provider_mode:
            if route_stop_reason != "ready_main_menu":
                _record_turn_truth_capture(turn_root, turn_entry)
                run.stop_reason = "state_context_provider_requires_ready_main_menu"
                run.exit_code = 2
                return TurnFlow.STOP
        if (
            run.condition_policy is ConditionProbePolicy.TRIGGERED
            and route_stop_reason == "ready_main_menu"
        ):
            assert tracker is not None and tracker_store is not None
            _apply_condition_route_risk_and_persist(
                args=args,
                tracker=tracker,
                tracker_store=tracker_store,
                turn_index=turn_index,
                turn_root=turn_root,
                turn_entry=turn_reports[-1],
                summary=turn.condition_gate_summary,
            )
        if provider_mode:
            try:
                run.current_provider_source = _fresh_provider_source(
                    turn_reports[-1],
                    run.provider_sources,
                )
            except ValueError as exc:
                _record_turn_truth_capture(turn_root, turn_entry)
                run.stop_reason = str(exc)
                run.exit_code = 2
                return TurnFlow.STOP


def _archive_turn(run: SupervisedRun, turn: SupervisedTurn):
    args = run.args
    turn_reports = run.turn_reports
    turn_root = turn.turn_root
    _record_turn_truth_capture(turn_root, turn.turn_entry)
    if args.dashboard_run_dir:
        try:
            turn_reports[-1]["dashboard_record"] = record_dashboard_turn(
                Path(args.dashboard_run_dir),
                turn_root,
                turn_index=turn.turn_index,
                workspace_root=ROOT,
                display_title=args.dashboard_display_title,
                display_subtitle=args.dashboard_display_subtitle,
            )
        except (OSError, ValueError) as exc:
            turn_reports[-1]["dashboard_record_error"] = str(exc)
            # Dashboard archival is best-effort: a stale packet conflict
            # or missing archive must never halt training progress.
            return TurnFlow.NEXT
