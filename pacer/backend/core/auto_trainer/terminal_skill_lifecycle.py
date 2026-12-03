from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Mapping

from core.skill_batch_purchase import (
    validate_skill_batch_plan,
    validate_skill_inventory_packet,
)
from core.skill_purchase_plan_promotion import validate_local_auto_skill_batch_inputs
from core.skill_batch_completion import load_batch_final_evidence
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.terminal_skill_lifecycle_parts import (
    artifacts as _artifacts,
    phases as _phases,
    promotion as _promotion,
    receipts as _receipts,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ROOT_NAME = "terminal_skill_lifecycle.json"
_ROOT_SCHEMA = "uma.terminal_skill_lifecycle.v1"
_RECEIPT_SCHEMA = "uma.terminal_skill_lifecycle_receipt.v1"
_IMPLEMENTED_PHASES = (
    "terminal_handoff",
    "capture_plan",
    "plan_promotion",
    "selection",
    "final_confirmation",
    "close_success",
    "return_after_purchase",
    "supervisor_resume",
)
_SAFE_RESOURCE_CHECKS = {
    "uses_skill_points_only": True,
    "uses_carrots": False,
    "uses_clocks": False,
    "uses_paid_currency": False,
}
_ATOMIC_TERMINAL_PHASES = {
    "final_confirmation": {
        "stage": "final-confirmation-probe",
        "action_id": "skill_purchase.final_confirm",
        "stop_reason": "final_confirmation_probe_complete",
    },
    "close_success": {
        "stage": "close-success-probe",
        "action_id": "skill_purchase.close_success",
        "stop_reason": "close_success_probe_complete",
    },
    "return_after_purchase": {
        "stage": "return-after-purchase-probe",
        "action_id": "skill_purchase.return_after_purchase",
        "stop_reason": "return_after_purchase_probe_complete",
    },
}


class TerminalSkillLifecycleError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _canonical_json_bytes(value: Mapping[str, Any]) -> bytes:
    return _artifacts._canonical_json_bytes(_hooks, value)


def _producer_canonical_sha(value: Mapping[str, Any]) -> str:
    return _artifacts._producer_canonical_sha(_hooks, value)


def _sha256_file(path: Path) -> str:
    return _artifacts._sha256_file(_hooks, path)


def _is_reparse_stat(value: os.stat_result) -> bool:
    return _artifacts._is_reparse_stat(_hooks, value)


def _reject_existing_reparse_points(path: Path) -> None:
    return _artifacts._reject_existing_reparse_points(_hooks, path)


def _require_inside_root(
    path: Path,
    *,
    allowed_run_root: Path,
    code: str,
    allow_missing_tail: bool = False,
) -> Path:
    return _artifacts._require_inside_root(
        _hooks, path, allowed_run_root=allowed_run_root, code=code,
        allow_missing_tail=allow_missing_tail,
    )


def _require_sha256(value: str, *, code: str) -> None:
    return _artifacts._require_sha256(_hooks, value, code=code)


def _load_canonical_json(path: Path, *, invalid_code: str) -> dict[str, Any]:
    return _artifacts._load_canonical_json(_hooks, path, invalid_code=invalid_code)


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    return _artifacts._json_object(pairs)


def _load_strict_json(path: Path, *, invalid_code: str) -> dict[str, Any]:
    return _artifacts._load_strict_json(_hooks, path, invalid_code=invalid_code)


def _validate_handoff(payload: Mapping[str, Any]) -> None:
    return _phases._validate_handoff(_hooks, payload)


def _stored_file(
    value: Any,
    expected_sha: Any,
    *,
    allowed_run_root: Path,
    code: str,
) -> Path:
    return _artifacts._stored_file(
        _hooks, value, expected_sha, allowed_run_root=allowed_run_root, code=code,
    )


def _relative(path: Path, root: Path) -> str:
    return _artifacts._relative(path, root)


def _promotion_input(
    value: Mapping[str, Any] | None, key: str, *, code: str
) -> Any:
    return _promotion._promotion_input(_hooks, value, key, code=code)


def _validate_plan_promotion(
    purchase_plan: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    state: Mapping[str, Any],
    inputs: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return _promotion._validate_plan_promotion(
        _hooks, purchase_plan, allowed_run_root=allowed_run_root, state=state, inputs=inputs,
    )


def _receipt_name(sequence: int, phase: str) -> str:
    return _receipts._receipt_name(sequence, phase)


def _validate_atomic_terminal_phase(
    phase: str,
    report: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    state: Mapping[str, Any],
    inputs: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return _phases._validate_atomic_terminal_phase(
        _hooks, phase, report, allowed_run_root=allowed_run_root, state=state, inputs=inputs,
    )


def _validate_supervisor_resume(
    report: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    lifecycle: Mapping[str, Any],
    lifecycle_root_path: Path | None,
) -> dict[str, Any]:
    return _phases._validate_supervisor_resume(
        _hooks, report, allowed_run_root=allowed_run_root, lifecycle=lifecycle,
        lifecycle_root_path=lifecycle_root_path,
    )


def _validate_phase_report(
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
    return _phases._validate_phase_report(
        _hooks, phase, report, allowed_run_root=allowed_run_root, lifecycle=lifecycle, state=state,
        checkpoint_path=checkpoint_path, expected_checkpoint_sha256=expected_checkpoint_sha256,
        promotion_inputs=promotion_inputs, atomic_inputs=atomic_inputs,
        lifecycle_root_path=lifecycle_root_path,
    )


def _write_exclusive(path: Path, payload: Mapping[str, Any]) -> None:
    return _artifacts._write_exclusive(_hooks, path, payload)


def initialize_terminal_skill_lifecycle(
    *,
    allowed_run_root: Path,
    lifecycle_dir: Path,
    run_session_id: str,
    handoff_report_path: Path,
    expected_handoff_report_sha256: str,
) -> Path:
    return _receipts.initialize_terminal_skill_lifecycle(
        _hooks, allowed_run_root=allowed_run_root, lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id, handoff_report_path=handoff_report_path,
        expected_handoff_report_sha256=expected_handoff_report_sha256,
    )


def _load_root(
    *, allowed_run_root: Path, lifecycle_dir: Path, run_session_id: str
) -> tuple[dict[str, Any], Path]:
    return _receipts._load_root(
        _hooks, allowed_run_root=allowed_run_root, lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id,
    )


def _receipt_state(
    *, allowed_run_root: Path, lifecycle_dir: Path, lifecycle: Mapping[str, Any]
) -> tuple[int, str, str, dict[str, Any]]:
    return _receipts._receipt_state(
        _hooks, allowed_run_root=allowed_run_root, lifecycle_dir=lifecycle_dir, lifecycle=lifecycle,
    )


def load_terminal_skill_lifecycle(
    *, allowed_run_root: Path, lifecycle_dir: Path, run_session_id: str
) -> dict[str, object]:
    return _receipts.load_terminal_skill_lifecycle(
        _hooks, allowed_run_root=allowed_run_root, lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id,
    )


def record_terminal_skill_phase(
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
    return _receipts.record_terminal_skill_phase(
        _hooks, allowed_run_root=allowed_run_root, lifecycle_dir=lifecycle_dir,
        run_session_id=run_session_id, phase=phase, report_path=report_path,
        expected_report_sha256=expected_report_sha256, checkpoint_path=checkpoint_path,
        expected_checkpoint_sha256=expected_checkpoint_sha256, source_report_path=source_report_path,
        expected_source_report_sha256=expected_source_report_sha256, review_path=review_path,
        expected_review_sha256=expected_review_sha256, evidence_path=evidence_path,
        expected_evidence_sha256=expected_evidence_sha256,
        expected_skill_session_id=expected_skill_session_id,
        expected_capture_batch_id=expected_capture_batch_id,
        atomic_session_receipt_path=atomic_session_receipt_path,
        expected_atomic_session_receipt_sha256=expected_atomic_session_receipt_sha256,
    )


__all__ = [
    "TerminalSkillLifecycleError",
    "initialize_terminal_skill_lifecycle",
    "load_terminal_skill_lifecycle",
    "record_terminal_skill_phase",
]
