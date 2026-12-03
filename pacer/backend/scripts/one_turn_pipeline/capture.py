"""Capture for the one-turn UG parent pipeline."""
from __future__ import annotations

import argparse
import copy
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Callable
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.state import TRAINING_TYPES
from scripts.capture_ug_parent_live_tabs import main as capture_live_tabs_main
from .artifacts import (
    _atomic_write_json,
    _record_condition_context,
    _record_state_context_paths,
    _sha256_file,
)
from .options import _capture_argv


def _run_or_reuse_capture(args: argparse.Namespace) -> dict[str, Any]:
    has_existing = bool(args.capture_manifest or args.execution_root)
    if has_existing:
        if not (args.capture_manifest and args.execution_root):
            raise ValueError("existing_capture_requires_manifest_and_execution_root")
        return {
            "is_valid": True,
            "source": "existing_capture",
            "manifest_path": str(Path(args.capture_manifest)),
            "output_root": str(Path(args.execution_root)),
            "actual_group_id": args.actual_group_id,
        }

    if not args.output_root:
        raise ValueError("output_root_required_without_existing_capture")
    capture_report, capture_code = _invoke_json_cli(
        capture_live_tabs_main,
        _capture_argv(args),
    )
    if capture_code != 0:
        capture_report.setdefault("is_valid", False)
    return capture_report


def _can_refresh_candidate_capture(args):
    return (args.mode == 'live' and args.capture_live and args.capture_execute
            and args.capture_confirm_token == 'CAPTURE_UG_PARENT_LIVE_TABS'
            and bool(args.transition_session_json) and not args.capture_manifest and not args.execution_root)


def _refresh_candidate_capture(args, capture_report, requests):
    """One bounded observation round; never invokes a consuming executor."""
    if not _can_refresh_candidate_capture(args):
        return {'is_valid': False, 'errors': ['candidate_refresh_requires_current_live_capture']}
    tabs = [row['training_type'] for row in requests]
    if not 1 <= len(tabs) <= 2 or len(set(tabs)) != len(tabs):
        return {'is_valid': False, 'errors': ['candidate_refresh_bound_invalid']}
    refresh_args = copy.copy(args)
    refresh_args.start_screen = 'training-menu'
    argv = _capture_argv(refresh_args) + [
        '--refresh-tabs', *tabs, '--prior-manifest', capture_report['manifest_path'],
        '--prior-execution-root', capture_report['output_root']]
    report, code = _invoke_json_cli(capture_live_tabs_main, argv)
    if code != 0:
        report['is_valid'] = False
    report.setdefault('candidate_quality_refresh', {}).update(
        requests=requests, max_tabs=2, rounds=1, turn_consumed=False,
        consuming_actions_repeated=False)
    return report


def _inject_same_turn_purchase_marker(args, state_context):
    career_marker_added = False
    if getattr(args, '_larc_career_joint_main', None) is not None:
        from core.auto_trainer.larc_joint_career.binding import inject_settled_marker
        career_marker_added = inject_settled_marker(args._larc_career_joint_main, state_context,
            run_id=args.run_session_id, turn=args.turn_index, goal=load_goal_config(args.goal_config))
    marker = getattr(args, '_larc_last_training_purchase', None)
    scenario = state_context.get('scenario_state') or {}
    if (scenario.get('scenario') != 'larc' or not isinstance(marker, dict)
            or type(marker.get('turn')) is not int or marker['turn'] != args.turn_index
            or state_context.get('turn') != args.turn_index
            or marker.get('training_type') not in TRAINING_TYPES):
        return career_marker_added
    state_context.setdefault('scenario_state', {})['larc_last_training_purchase'] = {
        'turn': marker['turn'], 'training_type': marker['training_type']}
    return True


def _capture_context_path(capture_report, execution_root):
    root = Path(execution_root).resolve()
    value = capture_report.get("state_context_path")
    if not value:
        manifest = json.loads(_io(Path(capture_report["manifest_path"])).read_text(encoding="utf-8-sig"))
        group = next((g for g in manifest.get("groups", [])
                      if g.get("actual_group_id") == capture_report.get("actual_group_id")), {})
        value = group.get("provenance", {}).get("capture_artifacts", {}).get("state_context")
    if isinstance(value, str) and value:
        path = Path(value)
        path = (path if path.is_absolute() else root / path).resolve()
        if path.is_relative_to(root):
            return path
    return root / "state_context.json"


def _restore_refreshed_context(manifest_path, snapshot_path, state_context, paths, *, condition_context=None):
    """Keep the enhanced context authoritative after the capture builder writes."""
    _atomic_write_json(snapshot_path, state_context)
    paths['snapshot_sha256'] = _sha256_file(snapshot_path)
    _record_state_context_paths(manifest_path, paths)
    if condition_context is not None:
        _record_condition_context(manifest_path, condition_context['metadata'])


def _invoke_json_cli(
    fn: Callable[[list[str]], int],
    argv: list[str],
    *,
    formal_condition_binding_key: str | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    frame_safety_analyzer: Any | None = None,
) -> tuple[dict[str, Any], int]:
    stdout = StringIO()
    with redirect_stdout(stdout):
        kwargs: dict[str, Any] = {}
        if formal_condition_binding_key is not None:
            kwargs["formal_condition_binding_key"] = formal_condition_binding_key
        if control_driver is not None:
            kwargs["control_driver"] = control_driver
        if frame_safety_analyzer is not None:
            kwargs["frame_safety_analyzer"] = frame_safety_analyzer
        code = fn(argv, **kwargs) if kwargs else fn(argv)
    raw = stdout.getvalue().strip()
    if not raw:
        return {"is_valid": False, "error": "empty_stage_stdout"}, code
    data = _parse_stage_stdout_json(raw)
    if not isinstance(data, dict):
        raise ValueError("stage_stdout_root_not_object")
    return data, code


def _parse_stage_stdout_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for index, char in enumerate(raw):
            if char != "{":
                continue
            try:
                data, end = decoder.raw_decode(raw[index:])
            except json.JSONDecodeError:
                continue
            if raw[index + end :].strip() == "":
                return data
        raise


def _stage_error(
    stage: str,
    report: dict[str, Any],
    capture_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stages: dict[str, Any] = {}
    if capture_report is not None:
        stages["capture"] = capture_report
    stages[stage] = report
    return {
        "is_valid": False,
        "status": f"{stage}_failed",
        "stages": stages,
    }


def _print(data: dict[str, Any], *, indent: int | None, code: int) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=indent))
    return code
