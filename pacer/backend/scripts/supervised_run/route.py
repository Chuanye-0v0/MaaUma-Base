"""Advance between turns and dispatch race or event ownership."""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any, Callable
from core.auto_trainer.career_supervisor_prior_event_context import PriorTurnEventContextAuthority
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.route_transition_session import RouteTransitionError
from core.auto_trainer.run_trainee_identity_authority import RunTraineeIdentityAuthority
from .count_races import _pending_career_goal_stop_reason
from .event_route import _event_choice_receipt_persisted, _run_event_choice_step
from .options import _safe_advance_argv
from .race_route import (
    _advance_report_is_wbc_confirmation_handoff,
    _run_race_route_step,
    _settle_race_day_owner_preflight,
)
from .route_io import (
    _invoke_safe_advance,
    _next_route_artifact_dir,
    _record_route_step,
    _safe_advance_failure_reason,
)
from .route_state import BetweenTurns, RouteFlow


def _requires_critical_race_authority(route_stop_reason: str) -> bool:
    return route_stop_reason == "race_day_main_menu"


def _start_screen_from_route_stop(route_stop_reason: str) -> str | None:
    if route_stop_reason == "ready_main_menu":
        return "main-menu"
    if route_stop_reason == "ready_training_menu":
        return "training-menu"
    return None


READY_ROUTE_STOPS = {"ready_main_menu", "ready_training_menu"}
TERMINAL_ROUTE_STOPS = {"team_formation", "career_complete"}
TERMINAL_HANDOFF_ROUTE_STOPS = {"skill_acquisition_handoff"}


def _advance_to_boundary(route: BetweenTurns):
    args = route.args
    control_driver = route.control_driver
    current_turn_index = route.current_turn_index
    turn_report = route.turn_report
    turn_root = route.turn_root
    route.advance_transition_resync = route.resync_next_advance
    route.wbc_resync_handoff = False
    advance_dir = _next_route_artifact_dir(turn_root, turn_report, "advance")
    advance_argv = _safe_advance_argv(
        args,
        advance_dir,
        career_goal_observed_turn=current_turn_index,
        transition_resync=route.advance_transition_resync,
        bootstrap_state=route.bootstrap_next_advance,
        finish_after_skill_handoff=route.finish_after_skill and route.cycle == 0,
        expected_career_end_skill_points=(
            route.consumed_terminal_binding.get(
                "external_terminal_skill_expected_remaining_points"
            )
            if route.finish_after_skill
            and route.cycle == 0
            and route.consumed_terminal_binding is not None
            else None
        ),
    )
    route.resync_next_advance = False
    route.bootstrap_next_advance = None
    route.advance_report, advance_code = (
        _invoke_safe_advance(advance_argv)
        if control_driver is None
        else _invoke_safe_advance(advance_argv, control_driver=control_driver)
    )
    _record_route_step(turn_report, "advance", advance_code, route.advance_report)
    if "advance" not in turn_report:
        turn_report["advance"] = {"code": advance_code, "report": route.advance_report}
    if advance_code != 0 or not route.advance_report.get("is_valid", False):
        return False, _safe_advance_failure_reason(route.advance_report), 2
    route.advance_stop = str(route.advance_report.get("stop_reason"))
    if route.advance_stop in READY_ROUTE_STOPS:
        if not args.verify_ready_after_advance:
            return True, route.advance_stop, 0
        if args.ready_recheck_delay_seconds > 0:
            time.sleep(args.ready_recheck_delay_seconds)
        verify_dir = _next_route_artifact_dir(turn_root, turn_report, "advance_ready_verify")
        verify_argv = _safe_advance_argv(
            args,
            verify_dir,
            career_goal_observed_turn=current_turn_index,
            transition_resync=route.advance_transition_resync,
        )
        verify_report, verify_code = (
            _invoke_safe_advance(verify_argv)
            if control_driver is None
            else _invoke_safe_advance(verify_argv, control_driver=control_driver)
        )
        _record_route_step(turn_report, "advance_ready_verify", verify_code, verify_report)
        if verify_code != 0 or not verify_report.get("is_valid", False):
            return False, _safe_advance_failure_reason(verify_report), 2
        verify_stop = str(verify_report.get("stop_reason"))
        if verify_stop in READY_ROUTE_STOPS:
            return True, verify_stop, 0
        route.advance_stop = verify_stop
        route.advance_report = verify_report


def _route_between_turns(
    args: argparse.Namespace,
    turn_root: Path,
    turn_report: dict[str, Any],
    *,
    current_turn_index: int | None = None,
    transition_resync: bool = False,
    bootstrap_state: str | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    condition_race_guard: Callable[[str, dict[str, Any]], tuple[bool, str]] | None = None,
    prior_event_context: PriorTurnEventContextAuthority | None = None,
    run_trainee_authority: RunTraineeIdentityAuthority | None = None,
    consumed_terminal_binding: dict[str, Any] | None = None,
) -> tuple[bool, str, int]:
    from .route_boundaries import _check_terminal_or_interrupt, _resolve_classifier_stop

    route = BetweenTurns(
        args=args, turn_root=turn_root, turn_report=turn_report, current_turn_index=current_turn_index,
        transition_resync=transition_resync, bootstrap_state=bootstrap_state,
        control_driver=control_driver, condition_race_guard=condition_race_guard,
        prior_event_context=prior_event_context, run_trainee_authority=run_trainee_authority,
        consumed_terminal_binding=consumed_terminal_binding,
    )
    if route.args.route_max_cycles <= 0:
        raise ValueError("route_max_cycles_must_be_positive")
    route.finish_after_skill = route.args.allow_career_end_finish_after_skill_handoff
    if route.finish_after_skill and route.consumed_terminal_binding is None:
        return False, "career_end_finish_requires_consumed_terminal_resume", 2
    route.turn_report["skip_session_owner"] = "safe_advance"
    route.resync_next_advance = route.transition_resync
    route.bootstrap_next_advance = route.bootstrap_state
    for route.cycle in range(args.route_max_cycles):
        for stage in (
            _advance_to_boundary,
            _resolve_classifier_stop,
            _check_terminal_or_interrupt,
            _dispatch_route_owner,
        ):
            outcome = stage(route)
            if outcome is RouteFlow.RETRY:
                break
            if outcome is not None:
                return outcome
    return False, "route:max_cycles_reached", 0


def _dispatch_route_owner(route: BetweenTurns):
    advance_report = route.advance_report
    advance_stop = route.advance_stop
    args = route.args
    control_driver = route.control_driver
    current_turn_index = route.current_turn_index
    turn_report = route.turn_report
    turn_root = route.turn_root
    if advance_stop in {
        "race_list",
        "race_day_main_menu",
        "race_detail",
        "race_scene",
        "wbc_race_hub",
    }:
        if args.recover_career_goal_from_main_menu:
            return False, "career_goal_recovery_requires_main_menu", 2
        if not args.race_route_between_turns:
            return False, f"safe_advance:{advance_stop}", 0
        force_return_only = (
            advance_stop == "race_list"
            and _pending_career_goal_stop_reason(args)
            == "career_goal_occurrence_unbound"
        )
        wbc_confirmation_recovery = (
            _advance_report_is_wbc_confirmation_handoff(advance_report)
        )
        if (
            advance_stop == "race_day_main_menu"
            and args.mode == "live"
            and args.race_route_execute is True
        ):
            try:
                turn_report["race_day_owner_preflight"] = (
                    _settle_race_day_owner_preflight(args, advance_report)
                )
            except (OSError, RouteTransitionError) as exc:
                return False, f"race_day_owner_preflight:{exc}", 2
        if (
            route.condition_race_guard is not None
            and not force_return_only
            and not wbc_confirmation_recovery
        ):
            race_authorized, race_reason = route.condition_race_guard(
                advance_stop, advance_report
            )
            if not race_authorized:
                return False, race_reason, 2
        wbc_only = advance_stop == "wbc_race_hub"
        if wbc_only and route.advance_transition_resync and not route.wbc_resync_handoff:
            return False, "wbc_dispatch:resync_forbidden", 2
        race_ok, race_stop, race_exit = _run_race_route_step(
            args,
            turn_root,
            turn_report,
            **(
                {"wbc_only": True}
                if wbc_only
                else (
                    {"force_return_only": True}
                    if force_return_only
                    else (
                        {"allow_wbc_confirmation_recovery": True}
                        if wbc_confirmation_recovery
                        else {}
                    )
                )
            ),
        )
        if not race_ok:
            return False, race_stop, race_exit
        if race_stop == "race_list_return_receipt_persisted":
            route.resync_next_advance = False
            return RouteFlow.RETRY
        if race_stop in {"ready_main_menu", "ready_training_menu"}:
            return True, race_stop, 0
        if race_stop == "event_choice":
            event_ok, event_stop, event_exit = _run_event_choice_step(
                args,
                turn_root,
                turn_report,
                control_driver=control_driver,
                current_turn_index=current_turn_index,
                prior_event_context=route.prior_event_context,
                run_trainee_authority=route.run_trainee_authority,
            )
            if not event_ok:
                return False, event_stop, event_exit
            if event_stop in {"ready_main_menu", "ready_training_menu"}:
                return True, event_stop, 0
            route.resync_next_advance = False
            return RouteFlow.RETRY
        if race_stop in {
            "post_race_dialogue",
            "goal_achievement_loading",
            "goal_achievement_result",
            "resource_prompt",
        }:
            route.resync_next_advance = False
            return RouteFlow.RETRY
        return False, f"race_route:{race_stop}", 0
    if advance_stop == "event_choice":
        event_ok, event_stop, event_exit = _run_event_choice_step(
            args,
            turn_root,
            turn_report,
            control_driver=control_driver,
            current_turn_index=current_turn_index,
            prior_event_context=route.prior_event_context,
            run_trainee_authority=route.run_trainee_authority,
        )
        if not event_ok:
            return False, event_stop, event_exit
        if event_stop in {"ready_main_menu", "ready_training_menu"}:
            return True, event_stop, 0
        route.resync_next_advance = not _event_choice_receipt_persisted(turn_report)
        return RouteFlow.RETRY
    return False, f"safe_advance:{advance_stop}", 0
