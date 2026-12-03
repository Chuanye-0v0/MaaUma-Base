"""Translate the parent runner options into child command-line arguments."""
from __future__ import annotations

import argparse
from pathlib import Path
from config.settings import ADB_PORT
from core.auto_trainer.deepseek_two_run_trial import (
    DeepSeekTwoRunTrialError,
    validate_deepseek_two_run_trial,
)
from .career import _career_goal_ledger_path, _route_transition_path, _skip_session_path
from .paths import ROOT


def _one_turn_argv(
    args: argparse.Namespace,
    turn_index: int,
    turn_id: str,
    turn_root: Path,
    start_screen: str,
    state_context_path: Path | None,
    main_menu_screenshot_path: str | None = None,
    main_menu_consensus_screenshot_paths: tuple[str, ...] | list[str] = (),
    condition_report_path: Path | None = None,
) -> list[str]:
    argv = [
        "--goal-config",
        str(Path(args.goal_config)),
        "--output-root",
        str(turn_root / "capture"),
        "--actual-group-id",
        turn_id,
        "--run-session-id",
        args.run_session_id,
        "--turn-index",
        str(turn_index),
        "--source-state-key",
        turn_id,
        "--operator-id",
        args.operator_id,
        "--run-dir",
        str(turn_root / "decision"),
        "--mode",
        args.mode,
        "--max-turns",
        "1",
        "--start-screen",
        start_screen,
        "--settle-seconds",
        str(args.settle_seconds),
        "--min-live-sidecar-confidence",
        str(args.min_live_sidecar_confidence),
        "--min-decision-confidence",
        str(args.min_decision_confidence),
        "--post-action-skip-taps",
        str(args.post_action_skip_taps),
    ]
    if args.state_context_provider:
        argv.extend(
            [
                "--state-context-provider",
                args.state_context_provider,
                "--main-menu-screenshot-path",
                str(main_menu_screenshot_path),
            ]
        )
        for consensus_path in main_menu_consensus_screenshot_paths:
            argv.extend(["--main-menu-consensus-screenshot-path", consensus_path])
    else:
        argv.extend(["--state-context-json", str(state_context_path)])
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.capture_live:
        argv.append("--capture-live")
    if args.capture_execute:
        argv.append("--capture-execute")
    if args.capture_confirm_token:
        argv.extend(["--capture-confirm-token", args.capture_confirm_token])
    if getattr(args, "collect_larc_ss_information", False):
        argv.append("--collect-larc-ss-information")
    if args.execute_training_confirm:
        argv.append("--execute-training-confirm")
    if args.training_confirm_token:
        argv.extend(["--training-confirm-token", args.training_confirm_token])
    if condition_report_path is not None:
        argv.extend(["--condition-report-json", str(condition_report_path)])
        argv.append("--require-explicit-condition-probe")
    if args.allow_partial_live_sidecar:
        argv.append("--allow-partial-live-sidecar")
    if getattr(args, "numeric_blind_fallback", False) is True:
        argv.append("--numeric-blind-fallback")
    if args.ai_review_json:
        argv.extend(["--ai-review-json", str(Path(args.ai_review_json))])
    if args.ai_review_command:
        argv.extend(["--ai-review-command", args.ai_review_command])
        argv.extend(
            [
                "--ai-review-command-timeout-seconds",
                str(args.ai_review_command_timeout_seconds),
            ]
        )
    structured_mode = getattr(
        args,
        "structured_advisor_mode",
        "off",
    )
    if structured_mode != "off":
        argv.extend(
            ["--structured-advisor-mode", structured_mode]
        )
        for command_arg in getattr(
            args,
            "structured_advisor_command_arg",
            [],
        ):
            argv.extend(
                ["--structured-advisor-command-arg", command_arg]
            )
        argv.extend(
            [
                "--structured-advisor-model-id",
                str(args.structured_advisor_model_id),
                "--structured-advisor-invalid-policy",
                str(args.structured_advisor_invalid_policy),
                "--structured-advisor-timeout-seconds",
                str(args.structured_advisor_timeout_seconds),
                "--structured-advisor-ttl-ms",
                str(args.structured_advisor_ttl_ms),
            ]
        )
    if args.pretty:
        argv.append("--pretty")
    return argv


def _validate_ai_review_source(args: argparse.Namespace) -> None:
    if args.mode == "live":
        if args.ai_review_json:
            raise ValueError("ai_review_static_json_forbidden_in_live")
        if args.ai_review_command:
            raise ValueError("ai_review_command_not_sandboxed_for_live")
    if args.ai_review_json and args.ai_review_command:
        raise ValueError("ai_review_source_conflict")
    structured_mode = getattr(
        args,
        "structured_advisor_mode",
        "off",
    )
    trial_contract = getattr(
        args,
        "deepseek_two_run_trial_contract",
        None,
    )
    trial_role = getattr(
        args,
        "deepseek_two_run_trial_role",
        None,
    )
    if bool(trial_contract) != bool(trial_role):
        if trial_contract:
            raise ValueError(
                "deepseek_two_run_trial_role_required"
            )
        raise ValueError(
            "deepseek_two_run_trial_contract_required"
        )
    structured_args = tuple(
        getattr(args, "structured_advisor_command_arg", [])
    )
    if structured_mode == "off":
        if trial_contract:
            raise ValueError(
                "deepseek_trial_requires_structured_advisor"
            )
        if structured_args or getattr(
            args,
            "structured_advisor_model_id",
            None,
        ):
            raise ValueError("structured_advisor_disabled_with_config")
    else:
        if args.mode == "live" and not trial_contract:
            raise ValueError(
                "deepseek_two_run_trial_contract_required"
            )
        if not structured_args:
            raise ValueError("structured_advisor_command_required")
        if not args.structured_advisor_model_id:
            raise ValueError("structured_advisor_model_id_required")
        if args.ai_review_json or args.ai_review_command:
            raise ValueError("legacy_and_structured_advisor_conflict")
        if args.state_context_provider != "main-menu-png":
            raise ValueError(
                "structured_advisor_requires_main_menu_provider"
            )
        if trial_contract:
            try:
                validated_trial = validate_deepseek_two_run_trial(
                    trial_contract,
                    role=trial_role,
                    run_session_id=args.run_session_id,
                    structured_advisor_mode=structured_mode,
                    structured_advisor_command=structured_args,
                    structured_advisor_model_id=(
                        args.structured_advisor_model_id
                    ),
                    structured_advisor_invalid_policy=(
                        args.structured_advisor_invalid_policy
                    ),
                    live=args.mode == "live",
                    adb_port=args.adb_port,
                    command_cwd=(
                        Path(structured_args[1]).parent.parent
                        if len(structured_args) == 2
                        else ROOT
                    ),
                )
            except DeepSeekTwoRunTrialError as exc:
                raise ValueError(str(exc)) from exc
            args.deepseek_two_run_trial_contract_sha256 = (
                validated_trial.contract_sha256
            )
            args.deepseek_two_run_trial_id = (
                validated_trial.trial_id
            )


def _safe_advance_argv(
    args: argparse.Namespace,
    screenshot_dir: Path,
    *,
    career_goal_observed_turn: int | None = None,
    transition_resync: bool = False,
    bootstrap_state: str | None = None,
    finish_after_skill_handoff: bool = False,
    expected_career_end_skill_points: int | None = None,
) -> list[str]:
    argv = [
        "--mode",
        args.mode,
        "--max-steps",
        "1" if finish_after_skill_handoff else str(args.advance_max_steps),
        "--screenshot-dir",
        str(screenshot_dir),
        "--run-session-id",
        args.run_session_id,
        "--skip-session-json",
        str(_skip_session_path(args)),
        "--transition-session-json",
        str(_route_transition_path(args)),
        "--settle-seconds",
        str(args.settle_seconds),
    ]
    if finish_after_skill_handoff:
        argv.extend(["--allow-career-end-finish-after-skill-handoff",
                     "--expected-action-id", "safe_advance.career_end_finish"])
        if expected_career_end_skill_points is not None:
            argv.extend(
                [
                    "--expected-career-end-skill-points",
                    str(expected_career_end_skill_points),
                ]
            )
    if transition_resync:
        argv.append("--transition-resync")
    if bootstrap_state is not None:
        argv.extend(["--route-bootstrap-state", bootstrap_state])
    if career_goal_observed_turn is not None:
        argv.extend(
            [
                "--career-goal-observed-turn",
                str(career_goal_observed_turn),
                "--career-goal-ledger-json",
                str(
                    _career_goal_ledger_path(args)
                ),
            ]
        )
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.advance_execute:
        argv.append("--execute")
    if args.advance_confirm_token:
        argv.extend(["--confirm-token", args.advance_confirm_token])
    freeze_args = (
        ("--post-wait-freeze-poll-seconds", args.advance_post_wait_freeze_poll_seconds),
        ("--post-wait-freeze-timeout-seconds", args.advance_post_wait_freeze_timeout_seconds),
        ("--post-wait-freeze-stable-frames", args.advance_post_wait_freeze_stable_frames),
        ("--post-wait-freeze-max-frame-diff", args.advance_post_wait_freeze_max_frame_diff),
    )
    for flag, value in freeze_args:
        if value is not None:
            argv.extend([flag, str(value)])
    if args.allow_team_formation_confirm:
        argv.append("--allow-team-formation-confirm")
    if args.allow_return_main_menu_from_training:
        argv.append("--allow-return-main-menu-from-training")
    if args.allow_startup_promo_skip:
        argv.append("--allow-startup-promo-skip")
    if args.pretty:
        argv.append("--pretty")
    return argv


def _unbound_goal_summary_argv(
    args: argparse.Namespace,
    screenshot_dir: Path,
) -> list[str]:
    argv = [
        "--mode",
        args.mode,
        "--max-steps",
        "1",
        "--screenshot-dir",
        str(screenshot_dir),
        "--expected-action-id",
        "safe_advance.goal_remaining_continue",
        "--allow-unbound-goal-summary-continue",
        "--settle-seconds",
        str(args.settle_seconds),
    ]
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.advance_execute:
        argv.append("--execute")
    if args.advance_confirm_token:
        argv.extend(["--confirm-token", args.advance_confirm_token])
    if args.pretty:
        argv.append("--pretty")
    return argv


def _race_route_argv(
    args: argparse.Namespace,
    screenshot_dir: Path,
    *,
    planned_race_ids: tuple[str, ...] = (),
    schedule_packet_sha256: str | None = None,
    suppress_result_continue: bool = False,
    wbc_only: bool = False,
    count_reserved_only: bool = False,
    fan_shortfall_only: bool = False,
    return_only: bool = False,
) -> list[str]:
    if wbc_only and (planned_race_ids or schedule_packet_sha256 is not None):
        raise ValueError("wbc_only:scheduled_binding_forbidden")
    if return_only and (
        wbc_only
        or count_reserved_only
        or fan_shortfall_only
        or planned_race_ids
        or schedule_packet_sha256 is not None
    ):
        raise ValueError("return_only:conflicting_binding")
    argv = [
        "--mode",
        args.mode,
        "--max-steps",
        "1" if return_only else str(args.race_route_max_steps),
        "--screenshot-dir",
        str(screenshot_dir),
        "--race-scene-wait-limit",
        str(args.race_scene_wait_limit),
    ]
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if wbc_only:
        argv.append("--wbc-only")
    if args.race_route_execute:
        argv.append("--execute")
    if args.race_route_confirm_token:
        argv.extend(["--confirm-token", args.race_route_confirm_token])
    if return_only:
        argv.extend(
            [
                "--allow-leave-race-list",
                "--allow-leave-unverified-g1-race-list",
            ]
        )
    if args.allow_enter_race and not return_only:
        argv.append("--allow-enter-race")
    if args.allow_enter_race_from_main_menu and not wbc_only and not return_only:
        argv.append("--allow-enter-race-from-main-menu")
    if args.allow_fan_goal_recommended_race and not wbc_only and not count_reserved_only and not return_only:
        argv.append("--allow-fan-goal-recommended-race")
    if args.allow_select_visible_g1 and not wbc_only and not count_reserved_only and not fan_shortfall_only and not return_only:
        argv.append("--allow-select-visible-g1")
    if args.allow_scan_race_list_for_g1 and not wbc_only and not count_reserved_only and not fan_shortfall_only and not return_only:
        argv.append("--allow-scan-race-list-for-g1")
    if args.allow_leave_race_list and not wbc_only and not count_reserved_only and not return_only:
        argv.append("--allow-leave-race-list")
    if (
        args.allow_leave_race_detail
        and not wbc_only
        and not count_reserved_only
        and not fan_shortfall_only
        and not return_only
    ):
        argv.append("--allow-leave-race-detail")
    if args.allow_confirm_race and not return_only:
        argv.append("--allow-confirm-race")
    if args.allow_quick_result and not return_only:
        argv.append("--allow-quick-result")
    if args.allow_skip_race_scene and not return_only:
        argv.append("--allow-skip-race-scene")
    if args.allow_result_continue and not suppress_result_continue and not return_only:
        argv.append("--allow-result-continue")
    if args.allow_locked_race_entry and not count_reserved_only and not fan_shortfall_only and not return_only:
        argv.append("--allow-locked-race-entry")
    if args.allow_grand_masters_final_race_confirm and not wbc_only and not count_reserved_only and not fan_shortfall_only and not return_only:
        argv.append("--allow-grand-masters-final-race-confirm")
    for race_id in planned_race_ids:
        argv.extend(["--planned-race-id", race_id])
    if schedule_packet_sha256 is not None:
        argv.extend(
            ["--schedule-packet-sha256", schedule_packet_sha256]
        )
    if args.pretty:
        argv.append("--pretty")
    return argv


def _event_choice_argv(
    args: argparse.Namespace,
    screenshot_dir: Path,
    *,
    current_turn_index: int | None = None,
) -> list[str]:
    argv = [
        "--mode",
        args.mode,
        "--max-steps",
        str(args.event_choice_max_steps),
        "--screenshot-dir",
        str(screenshot_dir),
        "--choice",
        args.event_choice_selection,
        "--transition-session-json",
        str(_route_transition_path(args)),
        "--transition-run-session-id",
        args.run_session_id,
    ]
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.event_choice_execute:
        argv.append("--execute")
    if args.event_choice_confirm_token:
        argv.extend(["--confirm-token", args.event_choice_confirm_token])
    if args.allow_choose_event:
        argv.append("--allow-choose-event")
    run_session_id = getattr(args, "run_session_id", None)
    generation = getattr(args, "event_formal_generation", None)
    if (
        isinstance(run_session_id, str)
        and run_session_id
        and type(generation) is int
        and generation > 0
        and type(current_turn_index) is int
        and current_turn_index >= 0
    ):
        argv.extend(
            [
                "--formal-run-session-id",
                run_session_id,
                "--formal-generation",
                str(generation),
                "--formal-global-action-turn",
                str(current_turn_index),
                "--formal-game-period",
                "unknown",
            ]
        )
    if args.pretty:
        argv.append("--pretty")
    return argv


def _speed_toggle_argv(args: argparse.Namespace, screenshot_dir: Path) -> list[str]:
    argv = [
        "--mode",
        args.mode,
        "--screenshot-path",
        str(screenshot_dir / "screen.png"),
    ]
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.speed_toggle_execute:
        argv.append("--execute")
    if args.speed_toggle_confirm_token:
        argv.extend(["--confirm-token", args.speed_toggle_confirm_token])
    if args.pretty:
        argv.append("--pretty")
    return argv


def _condition_probe_argv(args: argparse.Namespace, screenshot_dir: Path) -> list[str]:
    argv = [
        "--mode",
        "live",
        "--adb-port",
        str(ADB_PORT),
        "--execute",
        "--confirm-token",
        str(args.condition_probe_confirm_token),
        "--screenshot-dir",
        str(screenshot_dir),
        "--settle-seconds",
        str(args.settle_seconds),
    ]
    if args.pretty:
        argv.append("--pretty")
    return argv
