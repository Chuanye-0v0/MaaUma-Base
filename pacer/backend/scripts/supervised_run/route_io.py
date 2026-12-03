"""Route io for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any
from core.auto_trainer.condition_context import (
    attach_formal_condition_binding,
    load_explicit_condition_context,
)
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from scripts.ug_parent_condition_probe import main as condition_probe_main
from scripts.ug_parent_event_choice_route import (
    main as event_choice_main,
    parse_args as parse_event_choice_args,
    run as run_event_choice,
)
from scripts.ug_parent_one_turn_pipeline import main as one_turn_main
from scripts.ug_parent_race_route import main as race_route_main
from scripts.ug_parent_safe_advance import (
    main as safe_advance_main,
    parse_args as parse_safe_advance_args,
    run as run_safe_advance,
)
from scripts.ug_parent_speed_toggle import main as speed_toggle_main
from .options import _condition_probe_argv, _speed_toggle_argv


def _run_speed_toggle_step(
    args: argparse.Namespace,
    turn_root: Path,
    turn_report: dict[str, Any],
) -> tuple[bool, str, int]:
    speed_dir = _next_route_artifact_dir(turn_root, turn_report, "speed_toggle")
    speed_report, speed_code = _invoke_speed_toggle(_speed_toggle_argv(args, speed_dir))
    _record_route_step(turn_report, "speed_toggle", speed_code, speed_report)
    if "speed_toggle" not in turn_report:
        turn_report["speed_toggle"] = {"code": speed_code, "report": speed_report}
    if speed_code != 0 or not speed_report.get("is_valid", False):
        return False, str(speed_report.get("status", "speed_toggle_failed")), 2
    return True, str(speed_report.get("reason", "speed_toggle")), 0


def _record_route_step(
    turn_report: dict[str, Any],
    kind: str,
    code: int,
    report: dict[str, Any],
) -> None:
    steps = turn_report.setdefault("route_steps", [])
    if isinstance(steps, list):
        steps.append(
            {
                "kind": kind,
                "code": code,
                "success": code == 0 and report.get("is_valid") is True,
                "report": report,
            }
        )


def _next_route_artifact_dir(turn_root: Path, turn_report: dict[str, Any], kind: str) -> Path:
    route_steps = turn_report.get("route_steps")
    sequence = len(route_steps) + 1 if isinstance(route_steps, list) else 1
    route_steps_dir = turn_root / "route_steps"
    candidate = route_steps_dir / f"{sequence:03d}_{kind}"
    while candidate.exists():
        sequence += 1
        candidate = route_steps_dir / f"{sequence:03d}_{kind}"
    return candidate


def _safe_advance_failure_reason(report: dict[str, Any]) -> str:
    stop_reason = report.get("stop_reason")
    if isinstance(stop_reason, str) and stop_reason:
        return stop_reason
    return str(report.get("status", "safe_advance_failed"))


def _run_explicit_condition_probe(
    args: argparse.Namespace,
    turn_root: Path,
    *,
    turn_id: str,
    turn_index: int,
    formal_condition_binding_key: str,
) -> tuple[Path | None, dict[str, Any], int]:
    probe_root = turn_root / "condition_probe"
    if probe_root.exists():
        probe_root = _next_route_artifact_dir(turn_root, {}, "condition_attempt") / "condition_probe"
    report, code = _invoke_condition_probe(_condition_probe_argv(args, probe_root))
    if code != 0 or not report.get("is_valid"):
        report_path = probe_root / "condition_probe.report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return None, report, 2
    report_path = probe_root / "condition_probe.report.json"
    try:
        report = attach_formal_condition_binding(
            report,
            turn_id=turn_id,
            turn_index=turn_index,
            artifact_path=probe_root / "ability_details.png",
            binding_key=formal_condition_binding_key,
        )
    except (OSError, ValueError) as exc:
        report["is_valid"] = False
        report["condition_context_error"] = str(exc)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return None, report, 2
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        load_explicit_condition_context(
            report_path,
            required_turn_root=turn_root,
            formal_live=True,
            formal_binding_key=formal_condition_binding_key,
            expected_turn_id=turn_id,
            expected_turn_index=turn_index,
        )
    except ValueError as exc:
        report["is_valid"] = False
        report["condition_context_error"] = str(exc)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return None, report, 2
    return report_path, report, 0


def _invoke_event_choice(
    argv: list[str],
    *,
    control_driver: CooperativeRunnerDriver | None = None,
) -> tuple[dict[str, Any], int]:
    if control_driver is not None:
        return run_event_choice(parse_event_choice_args(argv), control_driver=control_driver)
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = event_choice_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_event_choice_stdout"}, code
    return _load_json_from_stdout(raw, "event_choice"), code


def _invoke_condition_probe(argv: list[str]) -> tuple[dict[str, Any], int]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = condition_probe_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_condition_probe_stdout"}, code
    return _load_json_from_stdout(raw, "condition_probe"), code


def _invoke_speed_toggle(argv: list[str]) -> tuple[dict[str, Any], int]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = speed_toggle_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_speed_toggle_stdout"}, code
    return _load_json_from_stdout(raw, "speed_toggle"), code


def _invoke_race_route(argv: list[str]) -> tuple[dict[str, Any], int]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = race_route_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_race_route_stdout"}, code
    return _load_json_from_stdout(raw, "race_route"), code


def _invoke_safe_advance(
    argv: list[str],
    *,
    control_driver: CooperativeRunnerDriver | None = None,
) -> tuple[dict[str, Any], int]:
    if control_driver is not None:
        return run_safe_advance(parse_safe_advance_args(argv), control_driver=control_driver)
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = safe_advance_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_safe_advance_stdout"}, code
    return _load_json_from_stdout(raw, "safe_advance"), code


def _invoke_one_turn(
    argv: list[str],
    *,
    formal_condition_binding_key: str | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    training_parser: Any | None = None,
) -> tuple[dict[str, Any], int]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        kwargs: dict[str, Any] = {}
        if formal_condition_binding_key is not None:
            kwargs["formal_condition_binding_key"] = formal_condition_binding_key
        if control_driver is not None:
            kwargs["control_driver"] = control_driver
        if training_parser is not None:
            kwargs["training_parser"] = training_parser
        code = one_turn_main(argv, **kwargs) if kwargs else one_turn_main(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "status": "empty_one_turn_stdout"}, code
    return _load_json_from_stdout(raw, "one_turn"), code


def _load_json_from_stdout(raw: str, label: str) -> dict[str, Any]:
    start = raw.find("{")
    if start < 0:
        raise ValueError(f"{label}_stdout_missing_json_object")
    data = json.loads(raw[start:])
    if not isinstance(data, dict):
        raise ValueError(f"{label}_stdout_root_not_object")
    return data


def _print(data: dict[str, Any], *, indent: int | None, code: int) -> int:
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    output_encoding = getattr(sys.stdout, "encoding", None)
    if output_encoding:
        try:
            payload.encode(output_encoding)
        except (LookupError, UnicodeEncodeError):
            # PowerShell commonly exposes a GBK stdout on Chinese Windows.
            # Escape only when required so a valid report can never fail
            # after live work merely because OCR emitted an uncommon glyph.
            payload = json.dumps(data, ensure_ascii=True, indent=indent)
    print(payload)
    return code
