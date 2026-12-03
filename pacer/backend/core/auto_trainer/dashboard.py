from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.dashboard_parts import (
    capture as _capture,
    files as _files,
    runs as _runs,
    support as _support,
    turns as _turns,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


TRAINING_TYPES = ("speed", "stamina", "power", "guts", "wisdom")
ROUTE_DIRS = ("advance", "race_route", "event_choice", "speed_toggle")
DECISION_UNRELIABLE_FIELDS = {
    "stats_gain_partial",
    "stats_gain_unreliable",
    "local_template_incomplete",
    "hint_detection_unreliable",
}
DEFAULT_DASHBOARD_RUN_LIMIT = 20
DASHBOARD_FEATURED_RUN_LIMIT = 1
DASHBOARD_FEATURE_SCAN_LIMIT = 200
DASHBOARD_TURN_LOAD_LIMIT = 8


def build_dashboard_snapshot(
    runs_root: str | Path,
    *,
    workspace_root: str | Path,
    limit: int = DEFAULT_DASHBOARD_RUN_LIMIT,
) -> dict[str, Any]:
    return _runs.build_dashboard_snapshot(_hooks, runs_root, workspace_root=workspace_root, limit=limit)


def _has_multiple_turn_records(path: Path) -> bool:
    return _runs._has_multiple_turn_records(_hooks, path)


def summarize_run(
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
    turn_limit: int | None = None,
) -> dict[str, Any]:
    return _runs.summarize_run(_hooks, run_dir, workspace_root=workspace_root, turn_limit=turn_limit)


def _run_display_text(
    run_id: str,
    turns: list[dict[str, Any]],
    standalone: dict[str, Any],
    recent_logs: list[dict[str, Any]],
    total_turn_count: int | None = None,
) -> tuple[str, str]:
    return _runs._run_display_text(_hooks, run_id, turns, standalone, recent_logs, total_turn_count)


def _calendar_display_title(game_state: dict[str, Any]) -> str:
    return _runs._calendar_display_title(_hooks, game_state)


def _calendar_period_text(value: Any) -> str:
    return _runs._calendar_period_text(_hooks, value)


def _format_period_id(text: str) -> str:
    return _runs._format_period_id(_hooks, text)


def _month_label(value: str) -> str:
    return _runs._month_label(value)


def _calendar_period_from_dict(value: dict[str, Any]) -> str:
    return _runs._calendar_period_from_dict(_hooks, value)


def _year_label(value: Any) -> str:
    return _runs._year_label(value)


def _half_label(value: Any) -> str:
    return _runs._half_label(value)


def _standalone_display_title(
    run_id: str,
    standalone: dict[str, Any],
    recent_logs: list[dict[str, Any]],
) -> str:
    return _runs._standalone_display_title(_hooks, run_id, standalone, recent_logs)


def _standalone_kind(run_id: str) -> str:
    return _runs._standalone_kind(run_id)


def summarize_turn(turn_dir: str | Path, *, workspace_root: str | Path) -> dict[str, Any]:
    return _turns.summarize_turn(_hooks, turn_dir, workspace_root=workspace_root)


def _summarize_capture(turn_dir: Path, workspace: Path) -> dict[str, Any]:
    return _capture._summarize_capture(_hooks, turn_dir, workspace)


def _summarize_raw_tab_options(capture_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    return _capture._summarize_raw_tab_options(_hooks, capture_dir, workspace)


def _summarize_capture_screenshots(capture_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    return _capture._summarize_capture_screenshots(_hooks, capture_dir, workspace)


def _capture_screenshot_summary(path: Path, workspace: Path) -> dict[str, Any]:
    return _capture._capture_screenshot_summary(_hooks, path, workspace)


def _capture_screenshot_label(name: str, training_type: str, kind: str) -> str:
    return _capture._capture_screenshot_label(name, training_type, kind)


def _summarize_training_option(option: dict[str, Any], capture_dir: Path, workspace: Path) -> dict[str, Any]:
    return _capture._summarize_training_option(_hooks, option, capture_dir, workspace)


def _reliable_failure_rate(value: Any, unknown_fields: list[Any]) -> int | None:
    return _capture._reliable_failure_rate(value, unknown_fields)


def _reliable_count(value: Any, unknown_fields: list[Any], unreliable_fields: set[str]) -> int | None:
    return _capture._reliable_count(value, unknown_fields, unreliable_fields)


def _summarize_support_right_lane_shadow(value: Any) -> dict[str, Any]:
    return _capture._summarize_support_right_lane_shadow(value)


def _reliable_stats_gain(value: Any, unknown_fields: list[Any]) -> dict[str, Any]:
    return _capture._reliable_stats_gain(value, unknown_fields)


def _dict_or_empty(value: Any) -> dict[str, Any]:
    return _capture._dict_or_empty(value)


def _decision_summary_status(unknown_fields: list[Any]) -> str:
    return _capture._decision_summary_status(_hooks, unknown_fields)


def _decision_summary_label(unknown_fields: list[Any]) -> str:
    return _capture._decision_summary_label(_hooks, unknown_fields)


def _summarize_stats_gain_ocr(value: Any) -> dict[str, Any] | None:
    return _capture._summarize_stats_gain_ocr(value)


def _summarize_support_slots(value: Any) -> list[dict[str, Any]]:
    return _support._summarize_support_slots(_hooks, value)


def _summarize_support_identity(slot: dict[str, Any]) -> dict[str, Any]:
    return _support._summarize_support_identity(slot)


def _summarize_support_bond_bar(value: Any) -> dict[str, Any]:
    return _support._summarize_support_bond_bar(value)


def _support_identity_summary(support_slots: list[dict[str, Any]]) -> dict[str, Any]:
    return _support._support_identity_summary(support_slots)


def _support_identity_annotation_status(slot: dict[str, Any]) -> str:
    return _support._support_identity_annotation_status(_hooks, slot)


def _support_identity_candidate_name(slot: dict[str, Any]) -> str:
    return _support._support_identity_candidate_name(slot)


def _support_identity_annotation_label(
    *,
    candidate_name: str,
    annotation_status: str,
    card_id: Any,
) -> str:
    return _support._support_identity_annotation_label(
        candidate_name=candidate_name, annotation_status=annotation_status, card_id=card_id,
    )


def _collect_identity_candidates(support_slots: Any) -> list[dict[str, Any]]:
    return _support._collect_identity_candidates(_hooks, support_slots)


def _summarize_game_state(turn_dir: Path) -> dict[str, Any]:
    return _turns._summarize_game_state(_hooks, turn_dir)


def _summarize_decision(turn_dir: Path) -> dict[str, Any]:
    return _turns._summarize_decision(_hooks, turn_dir)


def _summarize_execution(turn_dir: Path) -> dict[str, Any]:
    return _turns._summarize_execution(_hooks, turn_dir)


def _summarize_route(route_dir: Path, workspace: Path) -> dict[str, Any]:
    return _turns._summarize_route(_hooks, route_dir, workspace)


def _summarize_standalone_run(run_dir: Path, workspace: Path) -> dict[str, Any]:
    return _runs._summarize_standalone_run(_hooks, run_dir, workspace)


def _capture_status(
    capture_dir: Path,
    sidecar_path: Path,
    sidecar: Any,
    options: Any,
) -> tuple[str, str]:
    return _capture._capture_status(capture_dir, sidecar_path, sidecar, options)


def _candidate_rejected_reason(item: dict[str, Any]) -> str | None:
    return _capture._candidate_rejected_reason(item)


def _resolve_capture_image(raw_capture: dict[str, Any], capture_dir: Path) -> Path | None:
    return _capture._resolve_capture_image(_hooks, raw_capture, capture_dir)


def _resolve_training_option_image(training_type: Any, raw_capture: dict[str, Any], capture_dir: Path) -> Path | None:
    return _capture._resolve_training_option_image(_hooks, training_type, raw_capture, capture_dir)


def _image_belongs_to_other_training_type(path: Path | None, training_type: Any) -> bool:
    return _capture._image_belongs_to_other_training_type(_hooks, path, training_type)


def _load_json(path: Path) -> Any:
    return _files._load_json(_hooks, path)


def _load_first_json(*paths: Path) -> Any:
    return _files._load_first_json(_hooks, *paths)


def _first_manifest_group(manifest: dict[str, Any]) -> dict[str, Any]:
    return _files._first_manifest_group(manifest)


def _current_screenshot(turn_dir: Path, workspace: Path) -> str | None:
    return _turns._current_screenshot(_hooks, turn_dir, workspace)


def _task_steps(turn_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    return _turns._task_steps(_hooks, turn_dir, workspace)


def _capture_step_reason(capture: dict[str, Any]) -> str:
    return _turns._capture_step_reason(capture)


def _summarize_safety_checks(checks: Any, workspace: Path | None) -> list[dict[str, Any]]:
    return _turns._summarize_safety_checks(_hooks, checks, workspace)


def _first_tap(tap_plan: Any) -> dict[str, Any] | None:
    return _turns._first_tap(tap_plan)


def _last_safety_check(checks: Any) -> dict[str, Any] | None:
    return _turns._last_safety_check(checks)


def _route_label(name: str) -> str:
    return _turns._route_label(name)


def _summarize_recent_logs(run_dir: Path, *, max_lines: int = 80) -> list[dict[str, Any]]:
    return _runs._summarize_recent_logs(run_dir, max_lines=max_lines)


def _turn_sort_key(path: Path) -> tuple[int, str]:
    return _files._turn_sort_key(path)


def _turn_index_from_name(name: str) -> int | None:
    return _files._turn_index_from_name(name)


def _looks_like_turn_dir(path: Path) -> bool:
    return _files._looks_like_turn_dir(path)


def _rel(path: Path, workspace: Path) -> str:
    return _files._rel(path, workspace)


def _get(data: dict[str, Any], *keys: str) -> Any:
    return _files._get(data, *keys)


def _int_or_none(value: Any) -> int | None:
    return _files._int_or_none(value)
