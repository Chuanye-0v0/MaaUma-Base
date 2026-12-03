"""Read the ordered receipt chain and persist lifecycle transitions."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


def _receipt_name(sequence: int, phase: str) -> str:
    return f"receipt-{sequence:03d}-{phase}.json"


def initialize_terminal_skill_lifecycle(
    hooks,
    *,
    allowed_run_root: Path,
    lifecycle_dir: Path,
    run_session_id: str,
    handoff_report_path: Path,
    expected_handoff_report_sha256: str,
) -> Path:
    if not isinstance(run_session_id, str) or not run_session_id:
        raise hooks.TerminalSkillLifecycleError("run_session_id_invalid")
    hooks._require_sha256(expected_handoff_report_sha256, code="handoff_report_sha_invalid")
    handoff_path = hooks._require_inside_root(
        handoff_report_path,
        allowed_run_root=allowed_run_root,
        code="handoff_report_outside_root",
    )
    target_dir = hooks._require_inside_root(
        lifecycle_dir,
        allowed_run_root=allowed_run_root,
        code="lifecycle_dir_outside_root",
        allow_missing_tail=True,
    )
    if not handoff_path.is_file():
        raise hooks.TerminalSkillLifecycleError("handoff_report_missing")
    if hooks._sha256_file(handoff_path) != expected_handoff_report_sha256:
        raise hooks.TerminalSkillLifecycleError("handoff_report_sha_mismatch")
    handoff_payload = hooks._load_strict_json(handoff_path, invalid_code="handoff_report_invalid")
    hooks._validate_handoff(handoff_payload)
    hooks._stored_file(
        handoff_payload["source_image_path"], handoff_payload["source_image_sha256"],
        allowed_run_root=allowed_run_root, code="handoff_report_invalid"
    )
    target = target_dir / hooks._ROOT_NAME
    hooks._require_inside_root(
        target,
        allowed_run_root=allowed_run_root,
        code="lifecycle_dir_outside_root",
        allow_missing_tail=True,
    )
    payload: dict[str, Any] = {
        "action_eligible": False,
        "device_action_performed": False,
        "handoff_report_path": str(handoff_path.relative_to(allowed_run_root.absolute())),
        "handoff_report_sha256": expected_handoff_report_sha256,
        "paid_resource_allowed": False,
        "phase_receipts": [],
        "run_session_id": run_session_id,
        "schema_version": hooks._ROOT_SCHEMA,
    }
    hooks._write_exclusive(target, payload)
    return target


def _load_root(
    hooks,
    *, allowed_run_root: Path, lifecycle_dir: Path, run_session_id: str
) -> tuple[dict[str, Any], Path]:
    target_dir = hooks._require_inside_root(
        lifecycle_dir,
        allowed_run_root=allowed_run_root,
        code="lifecycle_dir_outside_root",
    )
    target = hooks._require_inside_root(
        target_dir / hooks._ROOT_NAME,
        allowed_run_root=allowed_run_root,
        code="lifecycle_dir_outside_root",
    )
    if not target.is_file():
        raise hooks.TerminalSkillLifecycleError("lifecycle_missing")
    payload = hooks._load_canonical_json(target, invalid_code="lifecycle_invalid")
    expected_keys = {
        "action_eligible",
        "device_action_performed",
        "handoff_report_path",
        "handoff_report_sha256",
        "paid_resource_allowed",
        "phase_receipts",
        "run_session_id",
        "schema_version",
    }
    if (
        set(payload) != expected_keys
        or payload.get("schema_version") != hooks._ROOT_SCHEMA
        or payload.get("action_eligible") is not False
        or payload.get("device_action_performed") is not False
        or payload.get("paid_resource_allowed") is not False
        or payload.get("phase_receipts") != []
        or not isinstance(payload.get("handoff_report_path"), str)
    ):
        raise hooks.TerminalSkillLifecycleError("lifecycle_state_invalid")
    if payload.get("run_session_id") != run_session_id:
        raise hooks.TerminalSkillLifecycleError("run_session_id_mismatch")
    hooks._require_sha256(str(payload.get("handoff_report_sha256")), code="lifecycle_invalid")
    handoff = hooks._stored_file(
        payload["handoff_report_path"], payload["handoff_report_sha256"],
        allowed_run_root=allowed_run_root, code="lifecycle_invalid"
    )
    hooks._validate_handoff(hooks._load_strict_json(handoff, invalid_code="lifecycle_invalid"))
    return payload, target


def _receipt_state(
    hooks,
    *, allowed_run_root: Path, lifecycle_dir: Path, lifecycle: Mapping[str, Any]
) -> tuple[int, str, str, dict[str, Any]]:
    previous_path = hooks._relative(lifecycle_dir / hooks._ROOT_NAME, allowed_run_root)
    previous_sha = hooks._sha256_file(lifecycle_dir / hooks._ROOT_NAME)
    state: dict[str, Any] = {}
    sequence = 0
    found: set[str] = set()
    if lifecycle_dir.exists():
        for path in lifecycle_dir.iterdir():
            if path.name != hooks._ROOT_NAME:
                if hooks._is_reparse_stat(hooks.os.lstat(path)) or not path.is_file():
                    raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
                found.add(path.name)
    for expected_phase in hooks._IMPLEMENTED_PHASES:
        if (expected_phase == "close_success" and state.get("batch_final_confirmation") is True
            and (lifecycle_dir / hooks._receipt_name(sequence + 1, "return_after_purchase")).exists()):
            # A native direct-list return has no close action or close receipt.
            continue
        candidate = lifecycle_dir / hooks._receipt_name(sequence + 1, expected_phase)
        if not candidate.exists():
            break
        sequence += 1
        found.discard(candidate.name)
        receipt = hooks._load_canonical_json(candidate, invalid_code="receipt_chain_invalid")
        expected_keys = {
            "action_eligible", "device_action_performed", "input_report_path",
            "input_report_sha256", "paid_resource_allowed", "phase",
            "previous_receipt_path", "previous_receipt_sha256", "run_session_id",
            "schema_version", "sequence",
        }
        if expected_phase == "selection":
            expected_keys.update({"checkpoint_path", "checkpoint_sha256"})
        if expected_phase == "plan_promotion":
            expected_keys.update({
                "source_report_path", "expected_source_report_sha256",
                "review_path", "expected_review_sha256",
                "evidence_path", "expected_evidence_sha256",
                "expected_skill_session_id", "expected_capture_batch_id",
                "promoted_purchase_plan_path", "promoted_purchase_plan_raw_sha256",
            })
        if expected_phase in hooks._ATOMIC_TERMINAL_PHASES:
            expected_keys.update(
                {
                    "atomic_session_receipt_path",
                    "atomic_session_receipt_sha256",
                }
            )
        if expected_phase == "return_after_purchase":
            expected_keys.update({"final_confirmation_report_sha256"})
            expected_keys.add("close_success_performed" if state.get("close_success_report_sha256") is None
                              else "close_success_report_sha256")
        if set(receipt) != expected_keys or (
            receipt.get("schema_version") != hooks._RECEIPT_SCHEMA
            or receipt.get("sequence") != sequence
            or receipt.get("phase") != expected_phase
            or receipt.get("run_session_id") != lifecycle["run_session_id"]
            or receipt.get("previous_receipt_path") != previous_path
            or receipt.get("previous_receipt_sha256") != previous_sha
            or receipt.get("action_eligible") is not False
            or receipt.get("device_action_performed") is not False
            or receipt.get("paid_resource_allowed") is not False
        ):
            raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
        report = hooks._stored_file(
            receipt.get("input_report_path"), receipt.get("input_report_sha256"),
            allowed_run_root=allowed_run_root, code="receipt_chain_invalid"
        )
        report_payload = hooks._load_strict_json(report, invalid_code="receipt_chain_invalid")
        checkpoint: Path | None = None
        checkpoint_sha: str | None = None
        promotion_inputs: dict[str, Any] | None = None
        if expected_phase == "selection":
            checkpoint_value = receipt.get("checkpoint_path")
            checkpoint_sha = receipt.get("checkpoint_sha256")
            if not isinstance(checkpoint_value, str) or not isinstance(checkpoint_sha, str):
                raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
            checkpoint = hooks._stored_file(
                checkpoint_value, checkpoint_sha, allowed_run_root=allowed_run_root,
                code="receipt_chain_invalid"
            )
        if expected_phase == "plan_promotion":
            if (
                receipt.get("promoted_purchase_plan_path")
                != receipt.get("input_report_path")
                or receipt.get("promoted_purchase_plan_raw_sha256")
                != receipt.get("input_report_sha256")
            ):
                raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
            promotion_inputs = {
                key: receipt.get(key)
                for key in (
                    "source_report_path", "expected_source_report_sha256",
                    "review_path", "expected_review_sha256",
                    "evidence_path", "expected_evidence_sha256",
                    "expected_skill_session_id", "expected_capture_batch_id",
                )
            }
            promotion_inputs["report_raw_sha256"] = receipt["input_report_sha256"]
            promotion_inputs["report_path"] = receipt["input_report_path"]
        atomic_inputs: dict[str, Any] | None = None
        if expected_phase in hooks._ATOMIC_TERMINAL_PHASES:
            if expected_phase == "return_after_purchase" and (
                receipt.get("final_confirmation_report_sha256")
                != state.get("final_confirmation_report_sha256")
                or receipt.get("close_success_report_sha256")
                != state.get("close_success_report_sha256")
            ):
                raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
            if (expected_phase == "return_after_purchase" and state.get("close_success_report_sha256") is None
                and receipt.get("close_success_performed") is not False):
                raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
            atomic_inputs = {
                "atomic_session_receipt_path": receipt.get(
                    "atomic_session_receipt_path"
                ),
                "expected_atomic_session_receipt_sha256": receipt.get(
                    "atomic_session_receipt_sha256"
                ),
                "report_raw_sha256": receipt["input_report_sha256"],
                "report_path": receipt["input_report_path"],
            }
        try:
            state_update = hooks._validate_phase_report(
                expected_phase, report_payload, allowed_run_root=allowed_run_root,
                lifecycle=lifecycle, state=state, checkpoint_path=checkpoint,
            expected_checkpoint_sha256=checkpoint_sha,
            promotion_inputs=promotion_inputs,
            atomic_inputs=atomic_inputs,
            lifecycle_root_path=lifecycle_dir / hooks._ROOT_NAME,
        )
        except hooks.TerminalSkillLifecycleError as exc:
            if expected_phase in hooks._ATOMIC_TERMINAL_PHASES:
                raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid") from exc
            raise
        state.update(state_update)
        previous_path = hooks._relative(candidate, allowed_run_root)
        previous_sha = hooks._sha256_file(candidate)
    if found:
        raise hooks.TerminalSkillLifecycleError("receipt_chain_invalid")
    return sequence, previous_path, previous_sha, state


def load_terminal_skill_lifecycle(
    hooks,
    *, allowed_run_root: Path, lifecycle_dir: Path, run_session_id: str
) -> dict[str, object]:
    lifecycle, lifecycle_root_path = hooks._load_root(
        allowed_run_root=allowed_run_root,
        lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id,
    )
    hooks._receipt_state(
        allowed_run_root=allowed_run_root,
        lifecycle_dir=lifecycle_dir.absolute(), lifecycle=lifecycle,
    )
    return lifecycle


def record_terminal_skill_phase(
    hooks,
    *,
    allowed_run_root: Path,
    lifecycle_dir: Path,
    run_session_id: str,
    phase: str,
    report_path: Path,
    expected_report_sha256: str,
    checkpoint_path: Path | None = None,
    expected_checkpoint_sha256: str | None = None,
    source_report_path: Path | None = None,
    expected_source_report_sha256: str | None = None,
    review_path: Path | None = None,
    expected_review_sha256: str | None = None,
    evidence_path: Path | None = None,
    expected_evidence_sha256: str | None = None,
    expected_skill_session_id: str | None = None,
    expected_capture_batch_id: str | None = None,
    atomic_session_receipt_path: Path | None = None,
    expected_atomic_session_receipt_sha256: str | None = None,
) -> Path:
    lifecycle, lifecycle_root_path = hooks._load_root(
        allowed_run_root=allowed_run_root,
        lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id,
    )
    if run_session_id != lifecycle["run_session_id"]:
        raise hooks.TerminalSkillLifecycleError("run_session_id_mismatch")
    if phase not in hooks._IMPLEMENTED_PHASES:
        raise hooks.TerminalSkillLifecycleError("phase_order_invalid")
    resolved_dir = hooks._require_inside_root(lifecycle_dir, allowed_run_root=allowed_run_root, code="lifecycle_dir_outside_root")
    sequence, previous_path, previous_sha, state = hooks._receipt_state(
        allowed_run_root=allowed_run_root, lifecycle_dir=resolved_dir, lifecycle=lifecycle
    )
    phase_index = sequence + (1 if state.get("direct_final_return") is True else 0)
    if phase_index >= len(hooks._IMPLEMENTED_PHASES):
        raise hooks.TerminalSkillLifecycleError("phase_order_invalid")
    expected_phase = hooks._IMPLEMENTED_PHASES[phase_index]
    if (expected_phase == "close_success" and phase == "return_after_purchase"
        and state.get("batch_final_confirmation") is True):
        expected_phase = "return_after_purchase"
    if phase in hooks._IMPLEMENTED_PHASES[:sequence]:
        raise hooks.TerminalSkillLifecycleError("phase_replay_rejected")
    target = resolved_dir / hooks._receipt_name(sequence + 1, phase)
    if target.exists():
        raise hooks.TerminalSkillLifecycleError("phase_replay_rejected")
    if phase != expected_phase:
        raise hooks.TerminalSkillLifecycleError("phase_order_invalid")
    hooks._require_sha256(expected_report_sha256, code="report_sha_invalid")
    report = hooks._stored_file(
        report_path, expected_report_sha256, allowed_run_root=allowed_run_root,
        code="report_sha_mismatch"
    )
    report_payload = hooks._load_strict_json(report, invalid_code=f"{phase}_report_invalid")
    promotion_inputs = {
        "source_report_path": source_report_path,
        "expected_source_report_sha256": expected_source_report_sha256,
        "review_path": review_path,
        "expected_review_sha256": expected_review_sha256,
        "evidence_path": evidence_path,
        "expected_evidence_sha256": expected_evidence_sha256,
        "expected_skill_session_id": expected_skill_session_id,
        "expected_capture_batch_id": expected_capture_batch_id,
        "report_raw_sha256": expected_report_sha256,
        "report_path": hooks._relative(report, allowed_run_root),
    }
    atomic_inputs = {
        "atomic_session_receipt_path": atomic_session_receipt_path,
        "expected_atomic_session_receipt_sha256": (
            expected_atomic_session_receipt_sha256
        ),
        "report_raw_sha256": expected_report_sha256,
        "report_path": report,
    }
    state_update = hooks._validate_phase_report(
        phase, report_payload, allowed_run_root=allowed_run_root, lifecycle=lifecycle,
        state=state, checkpoint_path=checkpoint_path,
        expected_checkpoint_sha256=expected_checkpoint_sha256,
        promotion_inputs=promotion_inputs,
        atomic_inputs=atomic_inputs,
        lifecycle_root_path=lifecycle_root_path,
    )
    state.update(state_update)
    receipt = {
        "action_eligible": False,
        "device_action_performed": False,
        "input_report_path": hooks._relative(report, allowed_run_root),
        "input_report_sha256": expected_report_sha256,
        "paid_resource_allowed": False,
        "phase": phase,
        "previous_receipt_path": previous_path,
        "previous_receipt_sha256": previous_sha,
        "run_session_id": run_session_id,
        "schema_version": hooks._RECEIPT_SCHEMA,
        "sequence": sequence + 1,
    }
    if phase == "selection":
        receipt["checkpoint_path"] = state["checkpoint_path"]
        receipt["checkpoint_sha256"] = state["checkpoint_sha256"]
    if phase == "plan_promotion":
        for path_key, sha_key in (
            ("source_report_path", "expected_source_report_sha256"),
            ("review_path", "expected_review_sha256"),
            ("evidence_path", "expected_evidence_sha256"),
        ):
            bound = hooks._stored_file(
                promotion_inputs[path_key], promotion_inputs[sha_key],
                allowed_run_root=allowed_run_root,
                code="plan_promotion_report_invalid",
            )
            receipt[path_key] = hooks._relative(bound, allowed_run_root)
            receipt[sha_key] = promotion_inputs[sha_key]
        receipt["expected_skill_session_id"] = expected_skill_session_id
        receipt["expected_capture_batch_id"] = expected_capture_batch_id
        receipt["promoted_purchase_plan_path"] = state["purchase_plan_path"]
        receipt["promoted_purchase_plan_raw_sha256"] = state[
            "purchase_plan_raw_sha256"
        ]
    if phase in hooks._ATOMIC_TERMINAL_PHASES:
        atomic_receipt = hooks._stored_file(
            atomic_session_receipt_path,
            expected_atomic_session_receipt_sha256,
            allowed_run_root=allowed_run_root,
            code=f"{phase}_report_invalid",
        )
        receipt["atomic_session_receipt_path"] = hooks._relative(
            atomic_receipt, allowed_run_root
        )
        receipt["atomic_session_receipt_sha256"] = (
            expected_atomic_session_receipt_sha256
        )
    if phase == "return_after_purchase":
        receipt["final_confirmation_report_sha256"] = state[
            "final_confirmation_report_sha256"
        ]
        if state.get("direct_final_return") is True:
            receipt["close_success_performed"] = False
        else:
            receipt["close_success_report_sha256"] = state["close_success_report_sha256"]
    hooks._write_exclusive(target, receipt)
    hooks._receipt_state(
        allowed_run_root=allowed_run_root,
        lifecycle_dir=resolved_dir,
        lifecycle=lifecycle,
    )
    return target
