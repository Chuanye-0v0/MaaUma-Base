"""Validate one-turn inputs, acquire a capture, and dispatch the decision stages."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Callable
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.dashboard_runner import ControlledStop, CooperativeRunnerDriver
from core.auto_trainer.larc_supporter_goal import deadline_larc_supporter_goal
from core.auto_trainer.pipeline_timing import profile_pipeline, timed_call
from core.auto_trainer.runtime_control import decision_scope
from .artifacts import _validate_live_min_sidecar_confidence
from .capture import _run_or_reuse_capture, _stage_error
from .metadata import _decide_and_report
from .observation import _read_training_pages
from .options import _validate_ai_review_source
from .provider import _prepare_provider_state_context
from .scenario import _apply_progressive_scenario
from .ss_action import _collect_joint_choice, _compare_ss_action
from .ss_comparison import _collect_larc_ss_information, _enable_ss_deadline_comparison
from .state_context import (
    _bind_turn_context,
    _load_condition_context,
    _validate_state_context_configuration,
)
from .turn_state import PipelineTurn


@decision_scope
@profile_pipeline
def run_pipeline(
    args: argparse.Namespace,
    *,
    formal_condition_binding_key: str | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    training_parser: Any | None = None,
    larc_supporter_goal: dict[str, Any] | None = None,
    larc_friend_outing: dict[str, Any] | None = None,
    larc_fan_ss_only: bool = False,
    larc_fan_plan: dict[str, Any] | None = None,
    larc_pre_action: Callable[[Any], dict[str, Any] | None] | None = None,
    larc_ss_sieve_pre_action: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], int]:
    turn = PipelineTurn(
        args=args, formal_condition_binding_key=formal_condition_binding_key,
        control_driver=control_driver, training_parser=training_parser,
        larc_supporter_goal=larc_supporter_goal, larc_friend_outing=larc_friend_outing,
        larc_fan_ss_only=larc_fan_ss_only, larc_fan_plan=larc_fan_plan,
        larc_pre_action=larc_pre_action, larc_ss_sieve_pre_action=larc_ss_sieve_pre_action,
    )
    for stage in (
        _validate_turn,
        _capture_turn,
        _bind_turn_context,
        _read_training_pages,
        _collect_joint_choice,
        _compare_ss_action,
        _apply_progressive_scenario,
    ):
        result = stage(turn)
        if result is not None:
            return result
    return _decide_and_report(turn)


def _validate_turn(turn: PipelineTurn):
    args = turn.args
    control_driver = turn.control_driver
    _validate_ai_review_source(args)
    _validate_state_context_configuration(args)
    turn.joint_collect = getattr(args, "joint_collect_only", False)
    _enable_ss_deadline_comparison(args, joint_collect=turn.joint_collect)
    if turn.joint_collect and (args.prefer_larc_ss or args.execute_training_confirm
            or args.structured_advisor_mode != "off" or args.mode != "live"
            or not args.capture_live or not args.capture_execute
            or args.capture_confirm_token != "CAPTURE_UG_PARENT_LIVE_TABS"
            or not args.transition_session_json or not args.skip_session_json or args.adb_port is None
            or load_goal_config(args.goal_config).scenario != "larc"):
        raise ValueError("joint_collect_context_or_execution_conflict")
    if turn.larc_fan_ss_only and not getattr(args, "prefer_larc_ss", False):
        raise ValueError("larc_fan_ss_comparison_required")
    if args.larc_member_roster_json and turn.training_parser is None:
        from core.training_parser import TrainingParser

        turn.training_parser = TrainingParser(use_mimo=False, recognition_mode="lightweight",
                                         larc_roster_path=args.larc_member_roster_json)
    turn.initialize_cycles = getattr(args, "initialize_larc_reward_cycles", False)
    if (args.collect_larc_ss_information or turn.initialize_cycles) and (
        args.mode != "live" or not args.capture_live or not args.capture_execute
        or args.capture_confirm_token != "CAPTURE_UG_PARENT_LIVE_TABS"
        or args.capture_manifest or args.execution_root or args.adb_port is None
        or not args.transition_session_json or turn.training_parser is None
        or turn.training_parser.larc_roster_path is None
        or load_goal_config(args.goal_config).scenario != "larc"
    ):
        raise ValueError("larc_information_capture_context_required")
    if getattr(args, "prefer_larc_ss", False) and (
        args.mode != "live" or not args.execute_training_confirm
        or args.training_confirm_token != "UG_PARENT_AUTOTRAINER_SANDBOX"
        or not args.transition_session_json or not args.skip_session_json or args.adb_port is None
        or load_goal_config(args.goal_config).scenario != "larc"
    ):
        raise ValueError("larc_ss_execution_context_required")
    if bool(args.progressive_route_session) != bool(args.scenario_audit_out):
        raise ValueError(
            "progressive route session and scenario audit output must be provided together"
        )
    if args.progressive_route_session and args.mode != "dry-run":
        raise ValueError("progressive scenario preparation is dry-run-only")
    turn.condition_context = _load_condition_context(
        args,
        required_turn_root=(
            Path(args.output_root).parent
            if args.output_root
            else Path(args.run_dir).parent
        ),
        formal_condition_binding_key=turn.formal_condition_binding_key,
        expected_turn_index=args.turn_index,
    )
    if args.mode == "live":
        _validate_live_min_sidecar_confidence(args.min_live_sidecar_confidence)
    if args.state_context_provider and (args.capture_manifest or args.execution_root):
        return (
            {
                "is_valid": False,
                "status": "provider_requires_fresh_capture",
                "error": "provider_requires_fresh_capture",
            },
            2,
        )
    if control_driver is not None:
        try:
            control_driver.reach("before_capture")
        except ControlledStop as exc:
            return (
                {
                    "is_valid": True,
                    "status": "control_stopped",
                    "control_boundary": exc.boundary,
                },
                0,
            )


def _capture_turn(turn: PipelineTurn):
    args = turn.args
    turn.provider_stage = timed_call('main_menu_state',_prepare_provider_state_context,args)
    if turn.provider_stage is not None and not turn.provider_stage["is_valid"]:
        return (
            {
                "is_valid": False,
                "status": "state_context_provider_invalid",
                "state_context_provider": turn.provider_stage,
            },
            2,
        )
    if turn.larc_supporter_goal is not None:
        source = turn.larc_supporter_goal.get("source", {})
        if (not (args.prefer_larc_ss or turn.joint_collect) or turn.provider_stage is None
                or source.get("run_session_id") != args.run_session_id
                or source.get("turn_index") != args.turn_index
                or Path(source.get("path", "")).resolve() != Path(args.main_menu_screenshot_path).resolve()
                or not source.get("sha256")
                or source["sha256"] != turn.provider_stage.get("source_screenshot_sha256")):
            raise ValueError("larc_supporter_goal_source_mismatch")
    if turn.larc_fan_plan is not None:
        source = turn.larc_fan_plan.get("source", {})
        if (turn.provider_stage is None or source.get("run_session_id") != args.run_session_id
                or source.get("turn_index") != args.turn_index
                or source.get("sha256") != turn.provider_stage.get("source_screenshot_sha256")
                or Path(source.get("path", "")).resolve() != Path(args.main_menu_screenshot_path).resolve()):
            raise ValueError("larc_fan_plan_source_mismatch")
    turn.deadline_ss_only = deadline_larc_supporter_goal(turn.larc_supporter_goal)
    turn.capture_report = timed_call('capture',_run_or_reuse_capture,args)
    if turn.capture_report.get("dry_run"):
        return (
            {
                "is_valid": True,
                "status": "capture_dry_run",
                "stages": {
                    "capture": turn.capture_report,
                    **({"state_context_provider": turn.provider_stage} if turn.provider_stage else {}),
                },
            },
            0,
        )
    if not turn.capture_report.get("is_valid", True):
        return _stage_error("capture", turn.capture_report), 2

    if turn.larc_ss_sieve_pre_action is not None:
        sieve = turn.larc_ss_sieve_pre_action(turn.capture_report)
        if sieve is not None:
            return {"is_valid": True, "status": "ss_sieve_return_home", "turn_consumed": False,
                    "ss_sieve_evidence": sieve, "stages": {"capture": turn.capture_report}}, 0

    if args.collect_larc_ss_information or turn.initialize_cycles:
        information = ({"status": "not_required", "reason": "independent_deadline_ss"}
                       if turn.deadline_ss_only else timed_call('ss_reward_information',_collect_larc_ss_information,args, turn.training_parser, turn.capture_report))
        turn.capture_report["larc_ss_information"] = information
        if (information.get("fresh_training_capture_required") is True
                and information.get("returned_to_training") is True
                and information.get("turn_consumed") is False
                and information.get("turn_consuming_action_executed") is False):
            # The probe closed a pre-existing information page. Its old
            # training collection cannot authorize an action after recovery.
            return {"is_valid": True, "status": "larc_ss_information_recollect",
                    "stages": {"capture": turn.capture_report,
                               "larc_ss_information": information}}, 0
        if not turn.deadline_ss_only and information["status"] not in {"completed", "cached", "optional_unavailable"}:
            return _stage_error("larc_ss_information", information, turn.capture_report), 2

    turn.ss_report = None
