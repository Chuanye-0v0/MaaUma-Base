"""Provider for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from string import Formatter
from typing import Any
from core.auto_trainer.condition_gate import build_condition_quick_snapshot
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.main_menu_state_provider import provide_main_menu_state
from .options import _safe_advance_argv
from .route_io import _invoke_safe_advance


def _advisor_source(args: argparse.Namespace) -> str:
    if getattr(args, "structured_advisor_mode", "off") != "off":
        return f"structured_{args.structured_advisor_mode}"
    if args.ai_review_command:
        return "command"
    if args.ai_review_json:
        return "static_dry_run"
    return "none"


def _validate_state_context_configuration(args: argparse.Namespace) -> None:
    if args.mode == "live" and args.state_context_provider != "main-menu-png":
        raise ValueError("live_requires_main_menu_state_provider")
    if args.state_context_provider:
        return
    if args.state_context_json:
        if args.max_training_turns > 1:
            raise ValueError(
                "static_state_context_requires_max_training_turns_1: "
                "use --state-context-pattern with {turn_index}"
            )
        return

    pattern = str(args.state_context_pattern)
    try:
        parsed_fields = list(Formatter().parse(pattern))
    except ValueError as exc:
        raise ValueError(f"state_context_pattern_invalid:{exc}") from exc

    replacement_fields = [item for item in parsed_fields if item[1] is not None]
    if not replacement_fields:
        raise ValueError("state_context_pattern_requires_turn_index_placeholder")
    for _literal_text, field_name, format_spec, conversion in replacement_fields:
        if field_name != "turn_index":
            raise ValueError(f"state_context_pattern_invalid_field:{field_name}")
        if conversion is not None:
            raise ValueError("state_context_pattern_conversion_not_allowed")
        if format_spec:
            raise ValueError("state_context_pattern_format_spec_not_allowed")

    first_path = _normalized_state_context_pattern_path(pattern, args.start_turn_index)
    next_path = _normalized_state_context_pattern_path(pattern, args.start_turn_index + 1)
    if first_path == next_path:
        raise ValueError(
            "state_context_pattern_resolves_to_same_path:"
            f"{args.start_turn_index}:{args.start_turn_index + 1}:{first_path}"
        )


def _normalized_state_context_pattern_path(pattern: str, turn_index: int) -> Path:
    try:
        formatted = pattern.format(turn_index=turn_index)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"state_context_pattern_invalid:{exc}") from exc
    return Path(formatted).expanduser().resolve(strict=False)


def _state_context_path_for_turn(args: argparse.Namespace, turn_index: int) -> str:
    if args.state_context_pattern:
        try:
            return str(Path(str(args.state_context_pattern).format(turn_index=turn_index)))
        except (KeyError, ValueError) as exc:
            raise ValueError(f"state_context_pattern_invalid:{exc}") from exc
    return str(Path(args.state_context_json))


def _uses_state_context_provider(args: argparse.Namespace) -> bool:
    return args.state_context_provider == "main-menu-png"


def _ready_report_explicitly_rejects_provider_source(report: dict[str, Any]) -> bool:
    step_reports = report.get("step_reports")
    if not isinstance(step_reports, list) or not step_reports:
        return False
    last_step = step_reports[-1]
    if not isinstance(last_step, dict):
        return False
    result = last_step.get("result")
    decision = result.get("decision") if isinstance(result, dict) else None
    evidence = decision.get("evidence") if isinstance(decision, dict) else None
    atomic_state = (
        evidence.get("atomic_main_menu_state")
        if isinstance(evidence, dict)
        else None
    )
    return bool(
        isinstance(atomic_state, dict)
        and atomic_state.get("valid_for_training") is False
    )


def _fresh_provider_source(
    route_report: dict[str, Any],
    seen_sources: set[tuple[str, str]],
) -> dict[str, Any]:
    route_steps = route_report.get("route_steps")
    if not isinstance(route_steps, list):
        raise ValueError("state_context_provider_source_missing")
    ready_sources: list[tuple[str, str]] = []
    for step in reversed(route_steps):
        if not isinstance(step, dict):
            continue
        report = step.get("report")
        if not isinstance(report, dict) or report.get("stop_reason") != "ready_main_menu":
            continue
        if _ready_report_explicitly_rejects_provider_source(report):
            continue
        source_path = report.get("source_screenshot_path")
        if not isinstance(source_path, str) or not source_path:
            raise ValueError("state_context_provider_source_missing")
        path = Path(source_path)
        if not path.is_file():
            raise ValueError("state_context_provider_source_missing")
        source_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        source = (str(path), source_sha256)
        if any(existing_path == source[0] for existing_path, _existing_sha in ready_sources):
            raise ValueError("state_context_provider_source_duplicate_path")
        if any(existing_sha == source[1] for _existing_path, existing_sha in ready_sources):
            raise ValueError("state_context_provider_source_duplicate_sha")
        if any(existing_path == source[0] for existing_path, _existing_sha in seen_sources):
            raise ValueError("state_context_provider_source_duplicate_path")
        if source in seen_sources:
            raise ValueError("state_context_provider_source_duplicate_path")
        if any(existing_sha == source_sha256 for _existing_path, existing_sha in seen_sources):
            raise ValueError("state_context_provider_source_duplicate_sha")
        ready_sources.append(source)
    if not ready_sources:
        raise ValueError("state_context_provider_source_missing")
    seen_sources.update(ready_sources)
    primary_path, primary_sha256 = ready_sources[0]
    return {
        "path": primary_path,
        "sha256": primary_sha256,
        "consensus_paths": [path for path, _sha256 in ready_sources[1:]],
    }


def _parse_condition_quick_snapshot(
    provider_source: dict[str, Any], provider_path: Path, turn_index: int
) -> Any:
    source_path = provider_source.get("path")
    source_sha256 = provider_source.get("sha256")
    if not isinstance(source_path, str) or not isinstance(source_sha256, str):
        raise ValueError("condition_quick_snapshot_invalid")
    provider_report = provide_main_menu_state(
        source_path,
        provider_path,
        turn_index=turn_index,
        consensus_png_paths=provider_source.get("consensus_paths", ()),
    )
    return build_condition_quick_snapshot(
        provider_report,
        expected_turn=turn_index,
        expected_source_sha256=source_sha256,
    )


def _capture_condition_resync_source(
    args: argparse.Namespace,
    prior_source: dict[str, Any],
    capture_root: Path,
    *,
    control_driver: CooperativeRunnerDriver | None = None,
) -> dict[str, Any]:
    """Take exactly one read-only capture; never reuse the previous source path."""
    argv = _safe_advance_argv(args, capture_root, transition_resync=True)
    max_steps_index = argv.index("--max-steps") + 1
    argv[max_steps_index] = "1"
    if "--execute" in argv:
        argv.remove("--execute")
    if "--confirm-token" in argv:
        token_index = argv.index("--confirm-token")
        del argv[token_index : token_index + 2]
    report, code = (
        _invoke_safe_advance(argv)
        if control_driver is None
        else _invoke_safe_advance(argv, control_driver=control_driver)
    )
    if (
        code != 0
        or report.get("is_valid") is not True
        or report.get("stop_reason") != "ready_main_menu"
        or report.get("performed_steps") != 0
    ):
        raise ValueError("condition_resync_capture_failed")
    source = _provider_source_from_route_step(report)
    if source["path"] == prior_source.get("path"):
        raise ValueError("condition_resync_source_not_fresh")
    return source


def _provider_source_failure(
    args: argparse.Namespace,
    turn_reports: list[dict[str, Any]],
    pre_route_report: dict[str, Any] | None,
    stop_reason: str,
) -> tuple[dict[str, Any], int]:
    report: dict[str, Any] = {
        "is_valid": False,
        "status": "stopped",
        "run_session_id": args.run_session_id,
        "completed_training_turns": 0,
        "requested_training_turns": args.max_training_turns,
        "stop_reason": stop_reason,
        "turn_reports": turn_reports,
    }
    if pre_route_report is not None:
        report["pre_route"] = pre_route_report
    _add_action_accounting(
        report,
        requested=args.max_training_turns,
        completed=0,
    )
    return report, 2


def _add_action_accounting(
    report: dict[str, Any],
    *,
    requested: int,
    completed: int,
) -> None:
    report["requested_action_turns"] = requested
    report["completed_action_turns"] = completed
    report["remaining_action_turns"] = max(0, requested - completed)
    evidence_sha256 = _last_evidence_sha256(report)
    if evidence_sha256 is not None:
        report["last_evidence_sha256"] = evidence_sha256


def _last_evidence_sha256(value: Any) -> str | None:
    candidates: list[str] = []
    evidence_keys = {
        "source_image_sha256",
        "source_screenshot_sha256",
        "frame_sha256",
        "turn_packet_sha256",
    }

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                if (
                    key in evidence_keys
                    and isinstance(child, str)
                    and len(child) == 64
                    and all(char in "0123456789abcdef" for char in child)
                ):
                    candidates.append(child)
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)
    return candidates[-1] if candidates else None


def _provider_source_from_route_step(report: dict[str, Any]) -> dict[str, Any]:
    """Bind a race-day probe to the route capture that detected that race."""
    source_path = report.get("source_screenshot_path")
    if (
        (not isinstance(source_path, str) or not source_path)
        and report.get("stop_reason") == "race_day_main_menu"
    ):
        step_reports = report.get("step_reports")
        if isinstance(step_reports, list) and step_reports:
            last_step = step_reports[-1]
            if isinstance(last_step, dict):
                source_path = last_step.get("screenshot_path")
    if not isinstance(source_path, str) or not source_path:
        raise ValueError("state_context_provider_source_missing")
    path = Path(source_path)
    if not path.is_file():
        raise ValueError("state_context_provider_source_missing")
    return {
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "consensus_paths": (),
    }


def _resolve_state_context_path(args: argparse.Namespace, turn_index: int) -> Path:
    path = Path(_state_context_path_for_turn(args, turn_index))
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ValueError(f"state_context_missing_for_turn:{turn_index}:{path}") from exc
    except OSError as exc:
        raise ValueError(f"state_context_unreadable_for_turn:{turn_index}:{path}:{exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"state_context_invalid_for_turn:{turn_index}:{path}:{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"state_context_root_not_object_for_turn:{turn_index}:{path}")
    return path
