"""Terminal skills for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import time
from pathlib import Path
from typing import Any
from core.auto_trainer.external_terminal_skill_handoff import load_external_terminal_skill_handoff
from core.auto_trainer.terminal_skill_handoff import load_terminal_skill_handoff_artifact
from core.auto_trainer.terminal_skill_lifecycle import load_terminal_skill_lifecycle
from .conditions import _is_race_day_main_menu
from .route import _route_between_turns


def _maybe_run_terminal_skill_entry(
    args: argparse.Namespace,
    turn_root: Path,
    context_path: Path | None,
    provider_source: dict[str, Any] | None,
    *,
    turn_index: int,
) -> str | None:
    """Visit the skill page for the terminal bulk-buy when skill_timing fires.

    Returns:
    - "handoff" when the skill page was reached and the safe-advance route
      produced a terminal skill handoff artifact;
    - "unverified" when the entry could not be confirmed (fail-closed);
    - None when the timing policy says this turn should train normally.
    """
    from core.auto_trainer.config import load_goal_config
    from core.auto_trainer.skill_timing import should_enter_terminal_skill_turn
    from core.auto_trainer.main_menu_state_provider import provide_main_menu_state
    from core.adb import ADB
    from core.coordinates import DEFAULT_REFERENCE_SIZE, CoordinateScaler

    goal = load_goal_config(args.goal_config)
    if isinstance(provider_source, dict) and isinstance(
        provider_source.get("path"), str
    ):
        state_out = turn_root / "terminal_skill_entry_state_context.json"
        provider_report = provide_main_menu_state(
            provider_source["path"],
            state_out,
            turn_index=turn_index,
            consensus_png_paths=provider_source.get("consensus_paths", ()),
        )
        raw_state = provider_report.get("state_context")
        if not isinstance(raw_state, dict):
            return "unverified"
        state = raw_state
    elif context_path is not None:
        try:
            payload = json.loads(context_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return "unverified"
        raw_state = payload.get("state_context") if isinstance(payload, dict) else None
        if not isinstance(raw_state, dict):
            raw_state = payload
        if not isinstance(raw_state, dict):
            return "unverified"
        state = raw_state
    else:
        return None
    if not should_enter_terminal_skill_turn(
        state, goal.skill_timing, total_turns=goal.total_turns
    ):
        state = _augment_terminal_skill_state_with_run_history(
            state, args, turn_index
        )
    if not should_enter_terminal_skill_turn(
        state, goal.skill_timing, total_turns=goal.total_turns
    ):
        return None
    adb = ADB(port=args.adb_port) if args.adb_port is not None else ADB()
    if not adb.connect():
        return "unverified"
    try:
        size = adb.get_screen_size() or (720, 1280)
        if (
            isinstance(provider_source, dict)
            and isinstance(provider_source.get("path"), str)
            and _is_race_day_main_menu(provider_source["path"])
        ):
            reference_point = (160, 1095)
        else:
            reference_point = (1200, 2000)
        x, y = CoordinateScaler(DEFAULT_REFERENCE_SIZE, size).scale_point(
            *reference_point
        )
        adb.tap(x, y, scaled=False)
    except Exception:
        return "unverified"
    finally:
        adb.disconnect()
    time.sleep(args.terminal_skill_entry_settle_seconds)
    entry_report: dict[str, Any] = {"route_steps": []}
    route_ok, route_stop, route_code = _route_between_turns(
        args,
        turn_root / "terminal_skill_entry",
        entry_report,
        transition_resync=True,
    )
    if route_ok and route_stop == "skill_acquisition_handoff":
        return "handoff"
    return "unverified"


def _augment_terminal_skill_state_with_run_history(
    state: dict[str, Any],
    args: argparse.Namespace,
    turn_index: int,
) -> dict[str, Any]:
    """Fill unreadable skill_pt from the most recent readable provider report."""

    fields = state.get("fields")
    if not isinstance(fields, dict):
        fields = {}
        state = dict(state)
        state["fields"] = fields
    if isinstance(fields.get("skill_pt"), dict):
        current_pt = fields["skill_pt"].get("value")
    else:
        current_pt = None
    if isinstance(current_pt, int):
        return state
    last_pt = _last_known_skill_pt_from_run(args, turn_index)
    if last_pt is None:
        return state
    fields["skill_pt"] = {
        "value": last_pt,
        "abstained": False,
        "source": "run_history_fallback",
    }
    return state


def _last_known_skill_pt_from_run(
    args: argparse.Namespace, turn_index: int
) -> int | None:
    from core.auto_trainer.pacer_storage import _io, _rglob
    output_root = Path(args.output_root)
    if not _io(output_root).is_dir():
        return None
    candidates: list[tuple[int, int]] = []
    for report_path in _rglob(output_root, "main_menu_state.provider.json"):
        try:
            payload = json.loads(_io(report_path).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        context = payload.get("state_context")
        if not isinstance(context, dict):
            continue
        fields = context.get("fields")
        if not isinstance(fields, dict):
            continue
        pt_field = fields.get("skill_pt")
        pt = pt_field.get("value") if isinstance(pt_field, dict) else None
        observed_turn = context.get("turn_index")
        if (
            isinstance(pt, int)
            and isinstance(observed_turn, int)
            and observed_turn < turn_index
        ):
            candidates.append((observed_turn, pt))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def _is_reparse_point(value: os.stat_result) -> bool:
    attributes = getattr(value, "st_file_attributes", 0)
    return stat.S_ISLNK(value.st_mode) or bool(
        attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    )


def _reject_existing_reparse_points(path: Path) -> None:
    raw = Path(path).absolute()
    current = Path(raw.anchor)
    for part in raw.parts[1:]:
        current = current / part
        try:
            value = os.lstat(current)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise ValueError("terminal_skill_resume_path_inspection_failed") from exc
        if _is_reparse_point(value):
            raise ValueError("terminal_skill_resume_reparse_point_rejected")


def _load_consumed_terminal_skill_binding(
    args: argparse.Namespace,
) -> dict[str, Any] | None:
    external_values = (
        args.external_terminal_skill_handoff,
        args.expected_external_terminal_skill_handoff_sha256,
    )
    values = (
        args.consumed_terminal_handoff,
        args.expected_consumed_terminal_handoff_sha256,
        args.terminal_skill_lifecycle_root,
        args.expected_terminal_skill_lifecycle_root_sha256,
    )
    if not any(value is not None for value in values + external_values):
        return None
    if any(value is not None for value in external_values):
        if (
            not all(
                isinstance(value, str) and value
                for value in (
                    args.consumed_terminal_handoff,
                    args.expected_consumed_terminal_handoff_sha256,
                    *external_values,
                )
            )
            or any(
                value is not None
                for value in (
                    args.terminal_skill_lifecycle_root,
                    args.expected_terminal_skill_lifecycle_root_sha256,
                )
            )
        ):
            raise ValueError("external_terminal_skill_resume_binding_incomplete")
        return load_external_terminal_skill_handoff(
            Path(args.external_terminal_skill_handoff),
            expected_sidecar_sha256=(
                args.expected_external_terminal_skill_handoff_sha256
            ),
            allowed_output_root=Path(args.output_root),
            expected_run_session_id=args.run_session_id,
            consumed_terminal_handoff_path=Path(args.consumed_terminal_handoff),
            expected_consumed_terminal_handoff_sha256=(
                args.expected_consumed_terminal_handoff_sha256
            ),
        ).to_dict()
    if not all(isinstance(value, str) and value for value in values):
        raise ValueError("terminal_skill_resume_binding_incomplete")
    raw_output_root = Path(args.output_root)
    _reject_existing_reparse_points(raw_output_root)
    output_root = raw_output_root.resolve(strict=True)

    def inside_output(value: str, *, code: str) -> Path:
        raw_path = Path(value)
        _reject_existing_reparse_points(raw_path)
        path = raw_path.resolve(strict=True)
        try:
            path.relative_to(output_root)
        except ValueError as exc:
            raise ValueError(code) from exc
        if not path.is_file():
            raise ValueError(code)
        return path

    handoff_path = inside_output(
        args.consumed_terminal_handoff,
        code="consumed_terminal_handoff_outside_output_root",
    )
    lifecycle_root = inside_output(
        args.terminal_skill_lifecycle_root,
        code="terminal_skill_lifecycle_root_outside_output_root",
    )
    for expected_sha256, path, code in (
        (
            args.expected_consumed_terminal_handoff_sha256,
            handoff_path,
            "consumed_terminal_handoff_sha_mismatch",
        ),
        (
            args.expected_terminal_skill_lifecycle_root_sha256,
            lifecycle_root,
            "terminal_skill_lifecycle_root_sha_mismatch",
        ),
    ):
        if (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_sha256)
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256
        ):
            raise ValueError(code)
    if lifecycle_root.name != "terminal_skill_lifecycle.json":
        raise ValueError("terminal_skill_lifecycle_root_not_canonical")
    load_terminal_skill_handoff_artifact(
        handoff_path,
        expected_artifact_sha256=args.expected_consumed_terminal_handoff_sha256,
        allowed_root=output_root,
    )
    lifecycle = load_terminal_skill_lifecycle(
        allowed_run_root=output_root,
        lifecycle_dir=lifecycle_root.parent,
        run_session_id=args.run_session_id,
    )
    terminal_receipt = lifecycle_root.parent / "receipt-007-return_after_purchase.json"
    if not terminal_receipt.is_file():
        # The fully validated direct-final chain has no close action/receipt.
        terminal_receipt = lifecycle_root.parent / "receipt-006-return_after_purchase.json"
    if not terminal_receipt.is_file():
        raise ValueError("terminal_skill_lifecycle_incomplete")
    handoff_value = lifecycle.get("handoff_report_path")
    if not isinstance(handoff_value, str):
        raise ValueError("terminal_skill_lifecycle_handoff_invalid")
    bound_handoff = Path(handoff_value)
    if not bound_handoff.is_absolute():
        bound_handoff = output_root / bound_handoff
    if (
        bound_handoff.resolve(strict=True) != handoff_path
        or lifecycle.get("handoff_report_sha256")
        != args.expected_consumed_terminal_handoff_sha256
    ):
        raise ValueError("terminal_skill_lifecycle_handoff_mismatch")
    return {
        "consumed_terminal_handoff_path": str(handoff_path),
        "consumed_terminal_handoff_sha256": (
            args.expected_consumed_terminal_handoff_sha256
        ),
        "consumed_terminal_skill_lifecycle_root_path": str(lifecycle_root),
        "consumed_terminal_skill_lifecycle_root_sha256": (
            args.expected_terminal_skill_lifecycle_root_sha256
        ),
    }
