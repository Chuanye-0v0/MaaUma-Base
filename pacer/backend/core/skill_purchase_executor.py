"""Fail-closed executor for a U1-promoted skill purchase plan.

This module owns no device connection. A caller supplies the transport and
fresh-state parser. The ordinary selection flow stops before payment; only
explicitly bound final-confirmation probes can submit a purchase.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol

from core.name_match import name_similarity


def _load_parts():
    """Load sibling helpers even when a filename loader has selected a different core."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = __package__ or "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    return import_module(f"{root}.skill_purchase_executor_parts")


_parts = _load_parts()
_facade = _parts.ModuleHooks(globals())


SKILL_PURCHASE_SAFETY_TOKEN = "UG_PARENT_SKILL_PURCHASE_SANDBOX"
SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN = (
    "UG_PARENT_SKILL_MULTI_CONFIRMATION_CAPTURE"
)
_ALLOWED_REMAINING_SEMANTICS = {
    "post_selection",
    "current_before_confirmation",
}
_SELECT_PLUS_ACTION_ID = "skill_purchase.select_plus"
_OPEN_CONFIRMATION_ACTION_ID = "skill_purchase.open_confirmation"
_MULTI_CONFIRMATION_CAPTURE_ACTION_ID = "skill_purchase.capture_multi_confirmation"
_MULTI_CAPTURE_SELECT_ACTION_ID = "skill_purchase.capture_multi_select_plus"
_FINAL_CONFIRMATION_ACTION_ID = "skill_purchase.final_confirm"
_CLOSE_SUCCESS_ACTION_ID = "skill_purchase.close_success"
_RETURN_AFTER_PURCHASE_ACTION_ID = "skill_purchase.return_after_purchase"
_EXPECTED_PROBE_ACTION = {
    "select_plus_probe": _SELECT_PLUS_ACTION_ID,
    "open_confirmation_probe": _OPEN_CONFIRMATION_ACTION_ID,
    "multi_confirmation_capture_probe": _MULTI_CONFIRMATION_CAPTURE_ACTION_ID,
    "final_confirmation_probe": _FINAL_CONFIRMATION_ACTION_ID,
    "batch_final_confirmation_probe": _FINAL_CONFIRMATION_ACTION_ID,
    "close_success_probe": _CLOSE_SUCCESS_ACTION_ID,
    "batch_close_success_probe": _CLOSE_SUCCESS_ACTION_ID,
    "return_after_purchase_probe": _RETURN_AFTER_PURCHASE_ACTION_ID,
    "batch_return_after_purchase_probe": _RETURN_AFTER_PURCHASE_ACTION_ID,
    "batch_return_after_final_probe": _RETURN_AFTER_PURCHASE_ACTION_ID,
}
_ALLOWED_EXECUTION_STAGES = {"full", *_EXPECTED_PROBE_ACTION}
_FRESH_OBSERVATION_READ_FAILURES = {
    "fresh_screenshot_or_parse_failed", "fresh_state_invalid", "fresh_state_observation_abstained",
}
_REQUIRED_OCR_CONTRACT_FIELDS = (
    "page_kind",
    "screen_kind",
    "row_complete",
    "name_resolution_status",
    "name_resolution_confidence_min",
    "observed_name",
    "observed_final_cost",
    "cost_confidence_min",
    "hint_level",
    "discount_percent",
    "hint_confidence_min",
    "plus_available",
    "skill_type",
    "rarity_or_icon_type",
)
_REQUIRED_LIVE_ROW_FIELDS = (
    "page_kind",
    "screen_kind",
    "row_complete",
    "name_resolution_status",
    "name_resolution_confidence",
    "observed_name",
    "observed_final_cost",
    "cost_confidence",
    "hint_level",
    "discount_percent",
    "hint_confidence",
    "plus_available",
    "skill_type",
    "rarity_or_icon_type",
)


@dataclass(frozen=True)
class SkillPurchaseGateResult:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class DialogVerification:
    verified: bool
    reason: str


class ConfirmationDialogVerifier(Protocol):
    """Validate a freshly parsed confirmation dialog without clicking it."""

    def verify(
        self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]
    ) -> DialogVerification:
        """Return evidence status for the displayed confirmation dialog."""


class MissingConfirmationDialogVerifier:
    """Safe default until U1 contributes a real confirmation-dialog fixture."""

    def verify(
        self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]
    ) -> DialogVerification:
        return DialogVerification(False, "confirmation_dialog_fixture_missing")


@dataclass(frozen=True)
class SkillPurchaseExecutionResult:
    stop_reason: str
    actions: tuple[str, ...] = field(default_factory=tuple)
    observation_flags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def tap_count(self) -> int:
        return len(self.actions)


def validate_skill_purchase_gate(
    mode: str,
    execute: bool,
    safety_token: str | None,
) -> SkillPurchaseGateResult:
    """Allow an executor run only with all three explicit live controls."""

    if mode != "live":
        return SkillPurchaseGateResult(False, "mode=live is required")
    if not execute:
        return SkillPurchaseGateResult(False, "execute=true is required")
    if safety_token != SKILL_PURCHASE_SAFETY_TOKEN:
        return SkillPurchaseGateResult(False, "safety token mismatch")
    return SkillPurchaseGateResult(True, "live_execution_authorized")


def validate_multi_confirmation_capture_gate(
    mode: str,
    execute: bool,
    safety_token: str | None,
) -> SkillPurchaseGateResult:
    """Authorize only the terminal capture stage, never a purchase stage."""

    if mode != "live":
        return SkillPurchaseGateResult(False, "mode=live is required")
    if not execute:
        return SkillPurchaseGateResult(False, "execute=true is required")
    if safety_token != SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN:
        return SkillPurchaseGateResult(False, "capture safety token mismatch")
    return SkillPurchaseGateResult(True, "capture_only_authorized")


class SkillPurchaseExecutor:
    """Perform only the actions authorized by the plan and requested stage."""

    def __init__(
        self,
        plan: Mapping[str, Any],
        *,
        adb: Any,
        parse_fresh_state: Callable[[Any], Mapping[str, Any]],
        dialog_verifier: ConfirmationDialogVerifier | None = None,
        mode: str = "dry_run",
        execute: bool = False,
        safety_token: str | None = None,
        stage: str = "full",
        expected_action_id: str | None = None,
    ) -> None:
        self.plan = plan
        self.adb = adb
        self.parse_fresh_state = parse_fresh_state
        self.dialog_verifier = dialog_verifier or MissingConfirmationDialogVerifier()
        self.mode = mode
        self.execute = execute
        self.safety_token = safety_token
        self.stage = stage
        self.expected_action_id = expected_action_id
        self._actions: list[str] = []
        self._observation_flags: set[str] = set()
        self._remaining_semantics: str | None = None
        self._seen_frame_capture_ids: set[str] = set()
        self._seen_frame_sha256: set[str] = set()
        self._last_frame_sequence: int | None = None
        self._last_frame_sha256: str | None = None

    def run(self) -> SkillPurchaseExecutionResult:
        return _parts.execution.run(_facade, self)

    def _run_select_plus_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_select_plus_probe(_facade, self)

    def _run_open_confirmation_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_open_confirmation_probe(_facade, self)

    def _run_multi_confirmation_capture_probe(self) -> SkillPurchaseExecutionResult:
        """Select an exact same-frame multi plan and capture its dialog only.

        This stage deliberately stops after the screenshot produced by opening
        the green confirmation control.  It never parses or taps the dialog,
        so a capture-only plan cannot become a purchase authorization.
        """
        return _parts.execution._run_multi_confirmation_capture_probe(_facade, self)

    def _run_final_confirmation_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_final_confirmation_probe(_facade, self)

    def _run_close_success_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_close_success_probe(_facade, self)

    def _run_batch_close_success_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_batch_close_success_probe(_facade, self)

    def _run_return_after_purchase_probe(self) -> SkillPurchaseExecutionResult:
        return _parts.execution._run_return_after_purchase_probe(_facade, self)

    def preview_select_plus_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate one already parsed fresh state without device authority."""
        return _parts.previews.preview_select_plus_state(_facade, self, state)

    def preview_open_confirmation_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate a parsed already-selected state without device authority."""
        return _parts.previews.preview_open_confirmation_state(_facade, self, state)

    def preview_multi_confirmation_capture_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate a same-frame capture-only start state without a device."""
        return _parts.previews.preview_multi_confirmation_capture_state(_facade, self, state)

    def preview_final_confirmation_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate one same-frame dialog state without device authority."""
        return _parts.previews.preview_final_confirmation_state(_facade, self, state)

    def preview_batch_final_confirmation_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate a closed multi-page dialog without device authority."""
        return _parts.previews.preview_batch_final_confirmation_state(_facade, self, state)

    def preview_batch_close_success_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate an exact multi-skill success modal without device authority."""
        return _parts.previews.preview_batch_close_success_state(_facade, self, state)

    def preview_close_success_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate the post-purchase success modal without device authority."""
        return _parts.previews.preview_close_success_state(_facade, self, state)

    def preview_return_after_purchase_state(
        self, state: Mapping[str, Any]
    ) -> SkillPurchaseExecutionResult:
        """Validate a direct post-confirm skill page without device authority."""
        return _parts.previews.preview_return_after_purchase_state(_facade, self, state)

    def _validate_final_dialog_state(self, state: Mapping[str, Any]) -> str | None:
        return _parts.dialog_checks._validate_final_dialog_state(self, state)

    def _validate_observed_success(self, state: Mapping[str, Any]) -> str | None:
        return _parts.dialog_checks._validate_observed_success(self, state)

    def _validate_success_dialog_state(self, state: Mapping[str, Any]) -> str | None:
        return _parts.dialog_checks._validate_success_dialog_state(self, state)

    def _validate_batch_success_dialog_state(
        self, state: Mapping[str, Any]
    ) -> str | None:
        return _parts.dialog_checks._validate_batch_success_dialog_state(self, state)

    def _validate_direct_success_state(self, state: Mapping[str, Any]) -> str | None:
        return _parts.dialog_checks._validate_direct_success_state(_facade, self, state)

    def _validate_plan(self) -> str | None:
        return _parts.plans._validate_plan(self)

    def _validate_batch_final_confirmation_plan(self) -> str | None:
        return _parts.plans._validate_batch_final_confirmation_plan(self)

    def _validate_capture_only_plan(self) -> str | None:
        return _parts.plans._validate_capture_only_plan(_facade, self)

    def _validate_plan_structure(self) -> str | None:
        return _parts.plans._validate_plan_structure(_facade, self)

    def _planned_item_ids(self) -> list[str]:
        return _parts.plans._planned_item_ids(self)

    def _validate_plan_economics(
        self, purchases: list[Mapping[str, Any]], input_data: Mapping[str, Any]
    ) -> str | None:
        return _parts.plans._validate_plan_economics(self, purchases, input_data)

    def _validate_ocr_contract(self, purchase: Mapping[str, Any]) -> str | None:
        return _parts.plans._validate_ocr_contract(_facade, self, purchase)

    def _read_green_confirmation(
        self, selected_ids: list[str], *, state: Mapping[str, Any] | None = None,
    ) -> tuple[Mapping[str, Any] | None, str | None]:
        return _parts.observations._read_green_confirmation(self, selected_ids, state=state)

    def _green_confirmation_error(self, state: Mapping[str, Any], selected_ids: list[str]) -> str | None:
        return _parts.observations._green_confirmation_error(self, state, selected_ids)

    def _read_post_confirmation_frame(self) -> bool:
        return _parts.observations._read_post_confirmation_frame(self)

    def _fresh_state(
        self, *, expect_ui_change: bool = False,
        check: Callable[[Mapping[str, Any]], str | None] | None = None, max_reads: int = 2,
    ) -> tuple[Mapping[str, Any] | None, str | None]:
        return _parts.observations._fresh_state(
            _facade, self, expect_ui_change=expect_ui_change, check=check, max_reads=max_reads,
        )

    def _read_fresh_state(
        self, *, expect_ui_change: bool
    ) -> tuple[Mapping[str, Any] | None, str | None]:
        return _parts.observations._read_fresh_state(_facade, self, expect_ui_change=expect_ui_change)

    def _stage_observation_balances(self) -> tuple[int, ...]:
        return _parts.observations._stage_observation_balances(_facade, self)

    @staticmethod
    def _parser_observation_abstained(
        state: Mapping[str, Any], *, accepted_points: tuple[int, ...],
    ) -> bool:
        return _parts.observations._parser_observation_abstained(
            _facade, state, accepted_points=accepted_points,
        )

    def _validate_initial_state(self, state: Mapping[str, Any]) -> str | None:
        return _parts.observations._validate_initial_state(self, state)

    def _validate_fresh_binding(self, state: Mapping[str, Any]) -> str | None:
        return _parts.observations._validate_fresh_binding(self, state)

    def _validate_frame_evidence(
        self, state: Mapping[str, Any], *, expect_ui_change: bool
    ) -> str | None:
        return _parts.observations._validate_frame_evidence(
            _facade, self, state, expect_ui_change=expect_ui_change,
        )

    def _planned_row(
        self, state: Mapping[str, Any], purchase: Mapping[str, Any]
    ) -> tuple[Mapping[str, Any] | None, str | None]:
        return _parts.selection._planned_row(_facade, self, state, purchase)

    def _validate_selection_after_purchase(
        self,
        state: Mapping[str, Any],
        purchase: Mapping[str, Any],
        selected_ids: list[str],
    ) -> str | None:
        return _parts.selection._validate_selection_after_purchase(self, state, purchase, selected_ids)

    def _validate_green_confirm_preconditions(
        self, state: Mapping[str, Any], selected_ids: list[str]
    ) -> str | None:
        return _parts.selection._validate_green_confirm_preconditions(self, state, selected_ids)

    def _validate_selection_state(
        self,
        state: Mapping[str, Any],
        expected_ids: list[str],
        expected_total: Any,
        expected_remaining: Any,
        *,
        purchase_id: str = "initial",
    ) -> str | None:
        return _parts.selection._validate_selection_state(
            _facade, self, state, expected_ids, expected_total, expected_remaining,
            purchase_id=purchase_id,
        )

    @staticmethod
    def _validate_skill_acquisition_page(
        state: Mapping[str, Any], *, phase: str
    ) -> str | None:
        return _parts.selection._validate_skill_acquisition_page(state, phase=phase)

    @staticmethod
    def _validate_live_state_safety(state: Mapping[str, Any]) -> str | None:
        if state.get("currency_scope") != "skill_points_only":
            return "fresh_currency_scope_mismatch"
        if state.get("observed_currency") != "skill_points":
            return "fresh_observed_currency_mismatch"
        flags = state.get("dangerous_resource_flags")
        if not isinstance(flags, list):
            return "dangerous_resource_flags_unreadable"
        if flags:
            return "dangerous_resource_signal_detected"
        return None

    def _tap_control(self, control: Mapping[str, Any], action: str) -> None:
        self.adb.tap(control["x"], control["y"], scaled=False)
        self._actions.append(action)

    def _stop(self, reason: str) -> SkillPurchaseExecutionResult:
        return SkillPurchaseExecutionResult(reason, tuple(self._actions), tuple(sorted(self._observation_flags)))

    @staticmethod
    def _at_least(value: Any, minimum: Any) -> bool:
        try:
            return float(value) >= float(minimum)
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _is_int(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    @staticmethod
    def _is_confidence(value: Any) -> bool:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0.0 <= float(value) <= 1.0
        )

    @classmethod
    def _is_hint_level(cls, value: Any) -> bool:
        return value is None or (cls._is_int(value) and 0 <= value <= 5)

    @classmethod
    def _is_discount_percent(cls, value: Any) -> bool:
        return value is None or (cls._is_int(value) and 0 <= value <= 100)

    @staticmethod
    def _valid_control(control: Any) -> bool:
        return (
            isinstance(control, Mapping)
            and isinstance(control.get("x"), int)
            and not isinstance(control.get("x"), bool)
            and isinstance(control.get("y"), int)
            and not isinstance(control.get("y"), bool)
        )

    @staticmethod
    def _valid_bbox(value: Any) -> bool:
        return (
            isinstance(value, list)
            and len(value) == 4
            and all(
                isinstance(item, int) and not isinstance(item, bool)
                for item in value
            )
            and value[2] > value[0]
            and value[3] > value[1]
        )

    @staticmethod
    def _bboxes_overlap(left: list[int], right: list[int]) -> bool:
        return (
            min(left[2], right[2]) > max(left[0], right[0])
            and min(left[3], right[3]) > max(left[1], right[1])
        )

    @staticmethod
    def _canonical_sha(value: Any) -> str:
        payload = json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


__all__ = [
    "ConfirmationDialogVerifier",
    "DialogVerification",
    "MissingConfirmationDialogVerifier",
    "SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN",
    "SKILL_PURCHASE_SAFETY_TOKEN",
    "SkillPurchaseExecutionResult",
    "SkillPurchaseExecutor",
    "SkillPurchaseGateResult",
    "validate_skill_purchase_gate",
    "validate_multi_confirmation_capture_gate",
]
