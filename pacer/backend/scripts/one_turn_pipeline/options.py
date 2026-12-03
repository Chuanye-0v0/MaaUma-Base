"""Translate the parent runner options into child command-line arguments."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any


def _capture_argv(args: argparse.Namespace) -> list[str]:
    argv = [
        "--output-root",
        str(Path(args.output_root)),
        "--actual-group-id",
        args.actual_group_id,
        "--run-session-id",
        args.run_session_id,
        "--turn-index",
        str(args.turn_index),
        "--source-state-key",
        args.source_state_key,
        "--operator-id",
        args.operator_id,
        "--state-context-json",
        str(
            Path(
                args._provider_state_context_source_path
                if args.state_context_provider
                else args.state_context_json
            )
        ),
        "--start-screen",
        args.start_screen,
        "--settle-seconds",
        str(args.settle_seconds),
    ]
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.transition_session_json:
        argv.extend(["--transition-session-json", args.transition_session_json])
    if args.capture_live:
        argv.append("--live")
    if args.capture_execute:
        argv.append("--execute")
    if args.capture_confirm_token:
        argv.extend(["--confirm-token", args.capture_confirm_token])
    if args.pretty:
        argv.append("--pretty")
    return argv


def _live_loop_argv(
    *,
    args: argparse.Namespace,
    manifest_path: Path,
    execution_root: Path,
    sidecar_path: Path,
    state_context_snapshot_path: Path,
    condition_report_path: Path | None,
    require_explicit_condition_probe: bool,
    training_page_observation_path: Path | None = None,
    structured_metadata: dict[str, Any] | None = None,
    perception_reliability_stage: dict[str, Any] | None = None,
) -> list[str]:
    argv = [
        "--goal-config",
        str(Path(args.goal_config)),
        "--capture-manifest",
        str(manifest_path),
        "--execution-root",
        str(execution_root),
        "--actual-group-id",
        args.actual_group_id,
        "--training-options-json",
        str(sidecar_path),
        "--state-context-json",
        str(state_context_snapshot_path),
        "--run-dir",
        str(Path(args.run_dir)),
        "--mode",
        args.mode,
        "--max-turns",
        str(args.max_turns),
        "--post-action-skip-taps",
        str(args.post_action_skip_taps),
        "--min-decision-confidence",
        str(args.min_decision_confidence),
    ]
    if training_page_observation_path is not None:
        argv.extend(
            [
                "--training-page-observation-json",
                str(training_page_observation_path),
            ]
        )
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if condition_report_path is not None:
        argv.extend(["--condition-report-json", str(condition_report_path)])
    if require_explicit_condition_probe:
        argv.append("--require-explicit-condition-probe")
    if (
        isinstance(perception_reliability_stage, dict)
        and perception_reliability_stage.get("status") == "available"
        and isinstance(perception_reliability_stage.get("path"), str)
        and isinstance(perception_reliability_stage.get("authority_path"), str)
        and isinstance(perception_reliability_stage.get("frames_path"), str)
    ):
        argv.extend(
            [
                "--perception-reliability-json",
                perception_reliability_stage["path"],
                "--perception-authority-json",
                perception_reliability_stage["authority_path"],
                "--perception-frames-json",
                perception_reliability_stage["frames_path"],
                "--perception-turn-id",
                args.actual_group_id,
            ]
        )
    if args.execute_training_confirm:
        argv.append("--execute-training-confirm")
    if args.training_confirm_token:
        argv.extend(["--confirm-token", args.training_confirm_token])
    if args.allow_partial_live_sidecar:
        argv.append("--require-selected-primary-gain-reliable")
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
        if not isinstance(structured_metadata, dict):
            raise ValueError("structured_advisor_metadata_required")
        metadata_flags = {
            "run_session_id": "--structured-run-session-id",
            "generation": "--structured-generation",
            "global_action_turn": "--structured-global-action-turn",
            "game_period": "--structured-game-period",
            "source_frame_path": "--structured-source-frame-path",
            "source_frame_sha256": "--structured-source-frame-sha256",
            "perception_packet_sha256": (
                "--structured-perception-packet-sha256"
            ),
            "training_packet_sha256": (
                "--structured-training-packet-sha256"
            ),
            "condition_authority_sha256": (
                "--structured-condition-authority-sha256"
            ),
        }
        for key, flag in metadata_flags.items():
            value = structured_metadata.get(key)
            if value is None:
                raise ValueError(
                    f"structured_advisor_metadata_missing:{key}"
                )
            argv.extend([flag, str(value)])
    if args.pretty:
        argv.append("--pretty")
    return argv


def _validate_ai_review_source(args: argparse.Namespace) -> None:
    from core.auto_trainer.larc_ai_runtime import current_larc_ai
    runtime=current_larc_ai()
    if runtime is not None and runtime.mode!='local' and (getattr(args,'structured_advisor_mode','off')!='off'
            or args.ai_review_json or args.ai_review_command):
        raise ValueError('larc_ai_and_structured_advisor_conflict')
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
    structured_args = tuple(
        getattr(args, "structured_advisor_command_arg", [])
    )
    if structured_mode == "off":
        if structured_args or getattr(
            args,
            "structured_advisor_model_id",
            None,
        ):
            raise ValueError("structured_advisor_disabled_with_config")
    else:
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
