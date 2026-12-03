"""Receipts for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.next_run_truth_capture_supervisor import archive_supervised_turn_truth_capture
from core.auto_trainer.post_action_truth_capture import archive_post_action_truth_capture
from core.auto_trainer.route_transition_session import (
    RouteTransitionError,
    record_external_action_receipt,
)
from core.auto_trainer.state import TRAINING_TYPES
from .career import _route_transition_path


def _canonical_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _record_training_route_receipt(
    *,
    args: argparse.Namespace,
    execution: dict[str, Any],
) -> dict[str, Any]:
    if execution.get("performed") is not True or execution.get("reason") != "executed":
        raise RouteTransitionError("training_action_not_executed")
    target = execution.get("target")
    if target not in TRAINING_TYPES:
        raise RouteTransitionError("training_action_target_invalid")
    source = execution.get("route_action_receipt_source")
    if not isinstance(source, dict):
        raise RouteTransitionError("training_action_receipt_source_missing")
    expected_coordinate = f"training_menu.{target}_decide"
    if (
        source.get("action_id") != "training.execute"
        or source.get("action_state") != "training_menu"
        or source.get("coordinate_name") != expected_coordinate
    ):
        raise RouteTransitionError("training_action_receipt_source_invalid")
    source_path = source.get("source_path")
    if not isinstance(source_path, (str, Path)):
        raise RouteTransitionError("training_action_receipt_source_invalid")
    updated = record_external_action_receipt(
        _route_transition_path(args),
        expected_run_session_id=args.run_session_id,
        action_state="training_menu",
        action_id="training.execute",
        source_path=source_path,
        source_sha256=source.get("source_sha256"),
    )
    return updated.to_dict()


def _record_rest_route_receipt(
    *,
    args: argparse.Namespace,
    execution: dict[str, Any],
) -> dict[str, Any]:
    if (
        execution.get("performed") is not True
        or execution.get("reason") not in {"executed_rest_confirmed","executed_normal_outing"}
    ):
        raise RouteTransitionError("rest_action_not_confirmed")
    source = execution.get("route_action_receipt_source")
    if not isinstance(source, dict):
        raise RouteTransitionError("rest_action_receipt_source_missing")
    normal_outing=execution.get('reason')=='executed_normal_outing'
    recovery_kind='outing' if normal_outing else 'rest'
    direct = (execution.get('confirmation_mode') == 'disabled'
        and source.get('action_id') == recovery_kind+'.execute'
        and source.get('action_state') == 'main_menu'
        and source.get('coordinate_name') == 'main_menu.'+recovery_kind
        and execution.get('direct_start_observation', {}).get('screen') in {'main_menu','dialogue','event_choice'})
    modal = (source.get("action_id") in ({'safe_advance.normal_outing_confirm'} if normal_outing else
            {"safe_advance.rest_confirm", "safe_advance.rest_outing_confirm"})
        and source.get("action_state") == "modal"
        and source.get("coordinate_name") == source.get("action_id"))
    if not (direct or modal):
        raise RouteTransitionError("rest_action_receipt_source_invalid")
    source_path = source.get("source_path")
    if not isinstance(source_path, (str, Path)):
        raise RouteTransitionError("rest_action_receipt_source_invalid")
    updated = record_external_action_receipt(
        _route_transition_path(args),
        expected_run_session_id=args.run_session_id,
        action_state=source['action_state'],
        action_id=source["action_id"],
        source_path=source_path,
        source_sha256=source.get("source_sha256"),
    )
    return updated.to_dict()


def _record_turn_truth_capture(
    turn_root: Path,
    turn_entry: dict[str, Any],
) -> None:
    """Attach a best-effort, read-only truth archive result to the turn report."""

    if "truth_capture" not in turn_entry:
        turn_entry["truth_capture"] = archive_supervised_turn_truth_capture(
            turn_root=turn_root,
            turn_entry=turn_entry,
            turn_id=turn_entry.get("turn_id"),
            turn_index=turn_entry.get("turn_index"),
        )
    if "post_action_truth_capture" not in turn_entry:
        turn_entry["post_action_truth_capture"] = (
            archive_post_action_truth_capture(
                turn_root=turn_root,
                turn_entry=turn_entry,
                pre_capture=turn_entry["truth_capture"],
                turn_id=turn_entry.get("turn_id"),
                turn_index=turn_entry.get("turn_index"),
            )
        )
