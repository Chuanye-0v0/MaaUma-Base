"""Validate handoff, atomic phase and resume evidence."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


def _validate_handoff(hooks, payload: Mapping[str, Any]) -> None:
    expected_keys = {
        "schema_version",
        "phase",
        "handoff_ready",
        "source_image_path",
        "source_image_sha256",
        "purchase_executed",
        "action_eligible",
        "next_required_phase",
    }
    if set(payload) != expected_keys:
        raise hooks.TerminalSkillLifecycleError("handoff_report_schema_invalid")
    if (
        payload.get("schema_version") != "uma.terminal_skill_handoff_progress.v1"
        or payload.get("phase") != "terminal_skill"
        or payload.get("handoff_ready") is not True
        or payload.get("purchase_executed") is not False
        or payload.get("action_eligible") is not False
        or payload.get("next_required_phase") != "full_page_capture_required"
        or not isinstance(payload.get("source_image_path"), str)
        or not payload["source_image_path"]
    ):
        raise hooks.TerminalSkillLifecycleError("handoff_report_state_invalid")
    hooks._require_sha256(str(payload.get("source_image_sha256")), code="handoff_report_schema_invalid")


def _validate_atomic_terminal_phase(
    hooks,
    phase: str,
    report: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    state: Mapping[str, Any],
    inputs: Mapping[str, Any] | None,
) -> dict[str, Any]:
    invalid = f"{phase}_report_invalid"
    contract = hooks._ATOMIC_TERMINAL_PHASES[phase]
    if phase == "final_confirmation" and report.get("schema_version") == "uma.skill_batch_final_confirmation_report.v1":
        try:
            native = hooks.load_batch_final_evidence(
                hooks._stored_file(hooks._promotion_input(inputs, "report_path", code=invalid),
                             hooks._promotion_input(inputs, "report_raw_sha256", code=invalid),
                             allowed_run_root=allowed_run_root, code=invalid),
                root=allowed_run_root,
                plan_path=hooks._stored_file(state.get("purchase_plan_path"), state.get("purchase_plan_raw_sha256"),
                                       allowed_run_root=allowed_run_root, code=invalid),
                review_path=hooks._stored_file(state.get("review_path"), state.get("review_raw_sha256"),
                                        allowed_run_root=allowed_run_root, code=invalid),
            )
            receipt = hooks._stored_file(hooks._promotion_input(inputs, "atomic_session_receipt_path", code=invalid),
                                  hooks._promotion_input(inputs, "expected_atomic_session_receipt_sha256", code=invalid),
                                  allowed_run_root=allowed_run_root, code=invalid)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise hooks.TerminalSkillLifecycleError(invalid) from exc
        if (receipt != hooks.Path(native["receipt_path"]) or native["plan_id"] != state.get("plan_id")
            or native["session_id"] != state.get("skill_session_id")
            or native["capture_batch_id"] != state.get("capture_batch_id")):
            raise hooks.TerminalSkillLifecycleError(invalid)
        return {"atomic_session_receipt_path": hooks._relative(receipt, allowed_run_root),
                "atomic_session_receipt_sha256": hooks._sha256_file(receipt),
                "final_confirmation_report_sha256": native["report_sha256"], "batch_final_confirmation": True,
                "confirmed_planned_item_ids": native["planned_item_ids"],
                "expected_remaining_skill_points": native["expected_remaining_skill_points"]}
    batch_phase = state.get("batch_final_confirmation") is True
    direct_return = batch_phase and phase == "return_after_purchase" and report.get("stage") == "batch-return-after-final-probe"
    if batch_phase and phase in {"close_success", "return_after_purchase"}:
        contract = {**contract, "stage": "batch-" + contract["stage"], "stop_reason": "batch_" + contract["stop_reason"]}
    if direct_return:
        contract = {**contract, "stage": "batch-return-after-final-probe", "stop_reason": "batch_return_after_final_probe_complete"}
        if state.get("close_success_report_sha256") is not None:
            raise hooks.TerminalSkillLifecycleError(invalid)
    expected_report_keys = {
        "is_valid", "stage", "mode", "performed", "action_id",
        "tap_count", "device_command_count", "plan_id",
        "live_session_receipt_sha256", "stop_reason", "actions",
        "captured_frames", "pre_frame_path", "pre_frame_sha256",
        "post_frame_path", "post_frame_sha256",
    }
    if phase == "final_confirmation":
        expected_report_keys.add("final_confirmation_performed")
    if phase == "return_after_purchase":
        expected_report_keys.update(
            {"final_confirmation_report_sha256", "close_success_performed", "direct_return_evidence"}
            if direct_return else {"final_confirmation_report_sha256", "success_report_sha256"}
        )
    elif batch_phase and phase == "close_success":
        expected_report_keys.add("final_confirmation_report_sha256")
    if set(report) != expected_report_keys:
        raise hooks.TerminalSkillLifecycleError(invalid)
    receipt_path = hooks._stored_file(
        hooks._promotion_input(inputs, "atomic_session_receipt_path", code=invalid),
        hooks._promotion_input(
            inputs, "expected_atomic_session_receipt_sha256", code=invalid
        ),
        allowed_run_root=allowed_run_root,
        code=invalid,
    )
    receipt_sha256 = hooks._sha256_file(receipt_path)
    pre_frame = hooks._stored_file(
        report.get("pre_frame_path"),
        report.get("pre_frame_sha256"),
        allowed_run_root=allowed_run_root,
        code=invalid,
    )
    post_frame = hooks._stored_file(
        report.get("post_frame_path"),
        report.get("post_frame_sha256"),
        allowed_run_root=allowed_run_root,
        code=invalid,
    )
    captured_frames = report.get("captured_frames")
    if not isinstance(captured_frames, list) or len(captured_frames) != 2:
        raise hooks.TerminalSkillLifecycleError(invalid)
    captured_pre = hooks._stored_file(
        captured_frames[0], report.get("pre_frame_sha256"),
        allowed_run_root=allowed_run_root, code=invalid,
    )
    captured_post = hooks._stored_file(
        captured_frames[1], report.get("post_frame_sha256"),
        allowed_run_root=allowed_run_root, code=invalid,
    )
    if captured_pre != pre_frame or captured_post != post_frame:
        raise hooks.TerminalSkillLifecycleError(invalid)
    if (
        report.get("mode") != "live"
        or report.get("is_valid") is not True
        or report.get("performed") is not True
        or report.get("stage") != contract["stage"]
        or report.get("action_id") != contract["action_id"]
        or report.get("actions") != [contract["action_id"]]
        or report.get("tap_count") != 1
        or report.get("stop_reason") != contract["stop_reason"]
        or report.get("plan_id") != state.get("plan_id")
        or report.get("live_session_receipt_sha256") != receipt_sha256
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    receipt = hooks._load_strict_json(receipt_path, invalid_code=invalid)
    expected_receipt_keys = {
        "schema_version", "status", "stage", "action_id", "plan_id",
        "plan_sha256", "review_sha256", "session_id", "capture_batch_id",
    }
    if phase == "return_after_purchase":
        expected_receipt_keys.update(
            {"final_confirmation_report_sha256", "close_success_performed"}
            if direct_return else {"final_confirmation_report_sha256", "success_report_sha256"}
        )
    elif batch_phase and phase == "close_success":
        expected_receipt_keys.add("final_confirmation_report_sha256")
    if (
        set(receipt) != expected_receipt_keys
        or receipt.get("schema_version")
        != "uma.skill_purchase_atomic_live_session.v1"
        or receipt.get("status") != "consumed_before_device_connect"
        or receipt.get("stage") != contract["stage"]
        or receipt.get("action_id") != contract["action_id"]
        or receipt.get("plan_id") != state.get("plan_id")
        or receipt.get("plan_sha256") != state.get("purchase_plan_raw_sha256")
        or receipt.get("review_sha256") != state.get("review_raw_sha256")
        or receipt.get("session_id") != state.get("skill_session_id")
        or receipt.get("capture_batch_id") != state.get("capture_batch_id")
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    if phase == "final_confirmation":
        if report.get("final_confirmation_performed") is not True:
            raise hooks.TerminalSkillLifecycleError(invalid)
    if batch_phase and phase == "close_success" and (
        report.get("final_confirmation_report_sha256") != state.get("final_confirmation_report_sha256")
        or receipt.get("final_confirmation_report_sha256") != state.get("final_confirmation_report_sha256")
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    if phase == "return_after_purchase":
        final_sha256 = state.get("final_confirmation_report_sha256")
        success_sha256 = state.get("close_success_report_sha256")
        if (
            report.get("final_confirmation_report_sha256") != final_sha256
            or report.get("success_report_sha256") != success_sha256
            or receipt.get("final_confirmation_report_sha256") != final_sha256
            or receipt.get("success_report_sha256") != success_sha256
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
        if direct_return and (
            report.get("close_success_performed") is not False
            or receipt.get("close_success_performed") is not False
            or report.get("direct_return_evidence") != {
                "source_frame_sha256": report["pre_frame_sha256"],
                "current_skill_points": state["expected_remaining_skill_points"],
                "planned_item_ids": state["confirmed_planned_item_ids"],
                "selected_item_ids": [], "selected_total": 0,
            }
            or type(report["direct_return_evidence"].get("current_skill_points")) is not int
            or type(report["direct_return_evidence"].get("selected_total")) is not int
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
    update = {
        "atomic_session_receipt_path": hooks._relative(receipt_path, allowed_run_root),
        "atomic_session_receipt_sha256": receipt_sha256,
    }
    if direct_return:
        update["direct_final_return"] = True
    if phase == "final_confirmation":
        update["final_confirmation_report_sha256"] = hooks._promotion_input(
            inputs, "report_raw_sha256", code=invalid
        )
    if phase == "close_success":
        update["close_success_report_sha256"] = hooks._promotion_input(
            inputs, "report_raw_sha256", code=invalid
        )
    return update


def _validate_supervisor_resume(
    hooks,
    report: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    lifecycle: Mapping[str, Any],
    lifecycle_root_path: Path | None,
) -> dict[str, Any]:
    required = {
        "consumed_terminal_handoff_path",
        "consumed_terminal_handoff_sha256",
        "consumed_terminal_skill_lifecycle_root_path",
        "consumed_terminal_skill_lifecycle_root_sha256",
    }
    if not required.issubset(report):
        raise hooks.TerminalSkillLifecycleError("supervisor_resume_binding_unavailable")
    invalid = "supervisor_resume_report_invalid"
    if lifecycle_root_path is None:
        raise hooks.TerminalSkillLifecycleError(invalid)
    if (
        report.get("is_valid") is not True
        or report.get("status") != "completed"
        or report.get("run_session_id") != lifecycle.get("run_session_id")
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    handoff = hooks._stored_file(
        report.get("consumed_terminal_handoff_path"),
        report.get("consumed_terminal_handoff_sha256"),
        allowed_run_root=allowed_run_root,
        code=invalid,
    )
    if (
        hooks._relative(handoff, allowed_run_root)
        != lifecycle.get("handoff_report_path")
        or report.get("consumed_terminal_handoff_sha256")
        != lifecycle.get("handoff_report_sha256")
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    lifecycle_root = hooks._stored_file(
        report.get("consumed_terminal_skill_lifecycle_root_path"),
        report.get("consumed_terminal_skill_lifecycle_root_sha256"),
        allowed_run_root=allowed_run_root,
        code=invalid,
    )
    if (
        lifecycle_root != lifecycle_root_path
        or lifecycle_root.name != hooks._ROOT_NAME
        or report.get("consumed_terminal_skill_lifecycle_root_sha256")
        != hooks._sha256_file(lifecycle_root_path)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    return {}


def _validate_phase_report(
    hooks,
    phase: str,
    report: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    lifecycle: Mapping[str, Any],
    state: Mapping[str, Any],
    checkpoint_path: Path | None,
    expected_checkpoint_sha256: str | None,
    promotion_inputs: Mapping[str, Any] | None = None,
    atomic_inputs: Mapping[str, Any] | None = None,
    lifecycle_root_path: Path | None = None,
) -> dict[str, Any]:
    if phase == "terminal_handoff":
        hooks._validate_handoff(report)
        hooks._stored_file(
            report.get("source_image_path"), report.get("source_image_sha256"),
            allowed_run_root=allowed_run_root, code="terminal_handoff_report_invalid"
        )
        return {}
    if phase == "capture_plan":
        invalid = "capture_plan_report_invalid"
        if (
            report.get("schema_version") != "uma.terminal_skill_prepare.v1"
            or report.get("is_valid") is not True
            or report.get("stop_reason") != "plan_ready"
            or report.get("performed") is not False
            or report.get("tap_count") != 0
            or report.get("selection_executed") is not False
            or report.get("purchase_executed") is not False
            or report.get("confirmation_opened") is not False
            or report.get("handoff_artifact_sha256") != lifecycle["handoff_report_sha256"]
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
        handoff = hooks._stored_file(
            report.get("handoff_artifact_path"), report.get("handoff_artifact_sha256"),
            allowed_run_root=allowed_run_root, code=invalid
        )
        if hooks._relative(handoff, allowed_run_root) != lifecycle["handoff_report_path"]:
            raise hooks.TerminalSkillLifecycleError(invalid)
        capture = hooks._stored_file(report.get("capture_manifest_path"), report.get("capture_manifest_sha256"), allowed_run_root=allowed_run_root, code=invalid)
        inventory = hooks._stored_file(report.get("inventory_path"), report.get("inventory_raw_sha256"), allowed_run_root=allowed_run_root, code=invalid)
        plan = hooks._stored_file(report.get("plan_path"), report.get("plan_raw_sha256"), allowed_run_root=allowed_run_root, code=invalid)
        hooks._require_sha256(report.get("inventory_sha256"), code=invalid)
        hooks._require_sha256(report.get("plan_sha256"), code=invalid)
        inventory_payload = hooks._load_strict_json(inventory, invalid_code=invalid)
        plan_payload = hooks._load_strict_json(plan, invalid_code=invalid)
        inventory_valid, _ = hooks.validate_skill_inventory_packet(inventory_payload)
        plan_valid, _ = hooks.validate_skill_batch_plan(plan_payload, inventory_payload)
        capture_binding = inventory_payload.get("capture_binding")
        if (
            not inventory_valid
            or not plan_valid
            or inventory_payload.get("packet_sha256") != report["inventory_sha256"]
            or not isinstance(capture_binding, hooks.Mapping)
            or plan_payload.get("plan_sha256") != report["plan_sha256"]
            or plan_payload.get("inventory_packet_sha256")
            != inventory_payload.get("packet_sha256")
            or plan_payload.get("selected_action_ids")
            != report.get("selected_action_ids")
            or plan_payload.get("resource_checks") != hooks._SAFE_RESOURCE_CHECKS
            or report.get("resource_checks") != hooks._SAFE_RESOURCE_CHECKS
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
        return {
            "capture_manifest_sha256": hooks._sha256_file(capture),
            "inventory_raw_sha256": hooks._sha256_file(inventory),
            "plan_raw_sha256": hooks._sha256_file(plan),
            "inventory_sha256": inventory_payload["packet_sha256"],
            "plan_sha256": plan_payload["plan_sha256"],
            "capture_binding": dict(capture_binding),
        }
    if phase == "plan_promotion":
        return hooks._validate_plan_promotion(
            report,
            allowed_run_root=allowed_run_root,
            state=state,
            inputs=promotion_inputs,
        )
    if phase == "selection":
        invalid = "selection_report_invalid"
        if (
            report.get("schema_version") != "uma.skill_batch_cli_summary.v1"
            or report.get("phase") != "select"
            or report.get("mode") != "live"
            or report.get("is_valid") is not True
            or report.get("stop_reason") != "confirmation_opened"
            or report.get("performed") is not True
            or report.get("confirmation_opened") is not True
            or report.get("remaining_action_ids") != []
            or report.get("inventory_sha256") != state.get("inventory_sha256")
            or report.get("plan_sha256") != state.get("plan_sha256")
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
        if checkpoint_path is None or expected_checkpoint_sha256 is None:
            raise hooks.TerminalSkillLifecycleError("selection_checkpoint_required")
        checkpoint = hooks._stored_file(checkpoint_path, expected_checkpoint_sha256, allowed_run_root=allowed_run_root, code="selection_checkpoint_invalid")
        payload = hooks._load_strict_json(checkpoint, invalid_code="selection_checkpoint_invalid")
        if (
            payload.get("schema_version") != "uma.skill_batch_selection_checkpoint.v1"
            or payload.get("status") != "page_verified"
            or payload.get("pending_group_ids") != []
            or payload.get("remaining_action_ids") != []
            or payload.get("inventory_packet_sha256") != state.get("inventory_sha256")
            or payload.get("plan_sha256") != state.get("plan_sha256")
        ):
            raise hooks.TerminalSkillLifecycleError("selection_checkpoint_invalid")
        return {"checkpoint_path": hooks._relative(checkpoint, allowed_run_root), "checkpoint_sha256": expected_checkpoint_sha256}
    if phase in hooks._ATOMIC_TERMINAL_PHASES:
        return hooks._validate_atomic_terminal_phase(
            phase,
            report,
            allowed_run_root=allowed_run_root,
            state=state,
            inputs=atomic_inputs,
        )
    if phase == "supervisor_resume":
        return hooks._validate_supervisor_resume(
            report,
            allowed_run_root=allowed_run_root,
            lifecycle=lifecycle,
            lifecycle_root_path=lifecycle_root_path,
        )
    raise hooks.TerminalSkillLifecycleError("phase_order_invalid")
