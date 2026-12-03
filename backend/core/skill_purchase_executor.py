"""Fail-closed executor for a U1-promoted skill purchase plan.

This module deliberately owns no device connection and never creates one.  A
caller must inject both the screenshot provider and the fresh-state parser.
The final confirmation tap is intentionally not implemented until a verified
dialog fixture exists.
"""
from __future__ import annotations

if __package__ == "backend.core":
    from .skill_acquisition_parser_parts.worker_imports import load_worker_module

    load_worker_module(__name__, __file__)
else:
    import hashlib
    import json
    import re
    from dataclasses import dataclass, field
    from typing import Any, Callable, Mapping, Protocol
    from core.name_match import name_similarity
    from core.skill_purchase_executor_parts.contracts import (
        _ALLOWED_REMAINING_SEMANTICS,
        _MULTI_CONFIRMATION_CAPTURE_ACTION_ID,
        _REQUIRED_LIVE_ROW_FIELDS,
        _REQUIRED_OCR_CONTRACT_FIELDS,
    )
    from core.skill_purchase_executor_parts.public_evidence import (
        SkillPurchaseExecutionResult,
        _PublicEvidence,
    )
    from core.skill_purchase_executor_parts.validation import _SharedChecks


    SKILL_PURCHASE_SAFETY_TOKEN = 'UG_PARENT_SKILL_PURCHASE_SANDBOX'

    SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN = 'UG_PARENT_SKILL_MULTI_CONFIRMATION_CAPTURE'

    _ALLOWED_EXECUTION_STAGES = {'full', 'select_plus_probe', 'open_confirmation_probe', 'multi_confirmation_capture_probe', 'final_confirmation_probe', 'batch_final_confirmation_probe', 'batch_close_success_probe', 'close_success_probe', 'return_after_purchase_probe', 'batch_return_after_purchase_probe'}

    _SELECT_PLUS_ACTION_ID = 'skill_purchase.select_plus'

    _OPEN_CONFIRMATION_ACTION_ID = 'skill_purchase.open_confirmation'

    _MULTI_CAPTURE_SELECT_ACTION_ID = 'skill_purchase.capture_multi_select_plus'

    _FINAL_CONFIRMATION_ACTION_ID = 'skill_purchase.final_confirm'

    _CLOSE_SUCCESS_ACTION_ID = 'skill_purchase.close_success'

    _RETURN_AFTER_PURCHASE_ACTION_ID = 'skill_purchase.return_after_purchase'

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

        def verify(self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]) -> DialogVerification:
            """Return evidence status for the displayed confirmation dialog."""

    class MissingConfirmationDialogVerifier:
        """Safe default until U1 contributes a real confirmation-dialog fixture."""

        def verify(self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]) -> DialogVerification:
            return DialogVerification(False, 'confirmation_dialog_fixture_missing')

    def validate_skill_purchase_gate(mode: str, execute: bool, safety_token: str | None) -> SkillPurchaseGateResult:
        """Allow an executor run only with all three explicit live controls."""
        if mode != 'live':
            return SkillPurchaseGateResult(False, 'mode=live is required')
        if not execute:
            return SkillPurchaseGateResult(False, 'execute=true is required')
        if safety_token != SKILL_PURCHASE_SAFETY_TOKEN:
            return SkillPurchaseGateResult(False, 'safety token mismatch')
        return SkillPurchaseGateResult(True, 'live_execution_authorized')

    def validate_multi_confirmation_capture_gate(mode: str, execute: bool, safety_token: str | None) -> SkillPurchaseGateResult:
        """Authorize only the terminal capture stage, never a purchase stage."""
        if mode != 'live':
            return SkillPurchaseGateResult(False, 'mode=live is required')
        if not execute:
            return SkillPurchaseGateResult(False, 'execute=true is required')
        if safety_token != SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN:
            return SkillPurchaseGateResult(False, 'capture safety token mismatch')
        return SkillPurchaseGateResult(True, 'capture_only_authorized')

    class SkillPurchaseExecutor(_PublicEvidence, _SharedChecks):
        """Perform only verified planned plus taps, then stop before final confirm."""

        def __init__(self, plan: Mapping[str, Any], *, adb: Any, parse_fresh_state: Callable[[Any], Mapping[str, Any]], dialog_verifier: ConfirmationDialogVerifier | None=None, mode: str='dry_run', execute: bool=False, safety_token: str | None=None, stage: str='full', expected_action_id: str | None=None) -> None:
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
            self._remaining_semantics: str | None = None
            self._seen_frame_capture_ids: set[str] = set()
            self._seen_frame_sha256: set[str] = set()
            self._last_frame_sequence: int | None = None
            self._last_frame_sha256: str | None = None

        def run(self) -> SkillPurchaseExecutionResult:
            if self.stage == 'multi_confirmation_capture_probe':
                gate = validate_multi_confirmation_capture_gate(self.mode, self.execute, self.safety_token)
            else:
                gate = validate_skill_purchase_gate(self.mode, self.execute, self.safety_token)
            if not gate.allowed:
                return self._stop('execution_gate_rejected')
            if self.stage not in _ALLOWED_EXECUTION_STAGES:
                return self._stop('execution_stage_invalid')
            if self.stage == 'select_plus_probe' and self.expected_action_id != _SELECT_PLUS_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            if self.stage == 'open_confirmation_probe' and self.expected_action_id != _OPEN_CONFIRMATION_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            if self.stage == 'multi_confirmation_capture_probe' and self.expected_action_id != _MULTI_CONFIRMATION_CAPTURE_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            if self.stage in {'final_confirmation_probe', 'batch_final_confirmation_probe'} and self.expected_action_id != _FINAL_CONFIRMATION_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            if self.stage in {'close_success_probe', 'batch_close_success_probe'} and self.expected_action_id != _CLOSE_SUCCESS_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            if self.stage in {'return_after_purchase_probe', 'batch_return_after_purchase_probe'} and self.expected_action_id != _RETURN_AFTER_PURCHASE_ACTION_ID:
                return self._stop('expected_action_id_mismatch')
            plan_error = self._validate_capture_only_plan() if self.stage == 'multi_confirmation_capture_probe' else self._validate_batch_final_confirmation_plan() if self.stage in {'batch_final_confirmation_probe', 'batch_close_success_probe', 'batch_return_after_purchase_probe'} else self._validate_plan()
            if plan_error:
                return self._stop(plan_error)
            if self.stage == 'select_plus_probe':
                return self._run_select_plus_probe()
            if self.stage == 'open_confirmation_probe':
                return self._run_open_confirmation_probe()
            if self.stage == 'multi_confirmation_capture_probe':
                return self._run_multi_confirmation_capture_probe()
            if self.stage == 'final_confirmation_probe':
                return self._run_final_confirmation_probe()
            if self.stage == 'batch_final_confirmation_probe':
                return self._run_final_confirmation_probe()
            if self.stage == 'batch_close_success_probe':
                return self._run_batch_close_success_probe()
            if self.stage == 'close_success_probe':
                return self._run_close_success_probe()
            if self.stage == 'return_after_purchase_probe':
                return self._run_return_after_purchase_probe()
            if self.stage == 'batch_return_after_purchase_probe':
                return self._run_return_after_purchase_probe()
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            initial_error = self._validate_initial_state(state)
            if initial_error:
                return self._stop(initial_error)
            purchases = self.plan['purchases']
            selected_ids: list[str] = []
            for purchase in purchases:
                row, row_error = self._planned_row(state, purchase)
                if row_error:
                    return self._stop(row_error)
                assert row is not None
                self._tap_control(row['plus_control'], 'planned_plus')
                selected_ids.append(str(purchase['item_id']))
                state, state_error = self._fresh_state(expect_ui_change=True)
                if state_error:
                    return self._stop(state_error)
                assert state is not None
                selection_error = self._validate_selection_after_purchase(state, purchase, selected_ids)
                if selection_error:
                    return self._stop(selection_error)
            state, state_error = self._fresh_state(expect_ui_change=False)
            if state_error:
                return self._stop(state_error)
            assert state is not None
            confirm_error = self._validate_green_confirm_preconditions(state, selected_ids)
            if confirm_error:
                return self._stop(confirm_error)
            control = state.get('green_confirm_control')
            if not self._valid_control(control):
                return self._stop('green_confirm_control_invalid')
            self._tap_control(control, 'green_confirm')
            dialog_state, state_error = self._fresh_state(expect_ui_change=True)
            if state_error:
                return self._stop(state_error)
            assert dialog_state is not None
            dialog_binding_error = self._validate_fresh_binding(dialog_state)
            if dialog_binding_error:
                return self._stop(f'dialog_{dialog_binding_error}')
            dialog_safety_error = self._validate_live_state_safety(dialog_state)
            if dialog_safety_error:
                return self._stop(f'dialog_{dialog_safety_error}')
            if dialog_state.get('page_kind') != 'confirmation_dialog':
                return self._stop('dialog_page_kind_mismatch')
            dialog_result = self.dialog_verifier.verify(dialog_state, self.plan)
            if not dialog_result.verified:
                return self._stop(dialog_result.reason)
            return self._stop('final_confirmation_disabled')

        def _run_select_plus_probe(self) -> SkillPurchaseExecutionResult:
            purchases = self.plan['purchases']
            if len(purchases) != 1:
                return self._stop('select_plus_probe_requires_one_purchase')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            initial_error = self._validate_initial_state(state)
            if initial_error:
                return self._stop(initial_error)
            purchase = purchases[0]
            row, row_error = self._planned_row(state, purchase)
            if row_error:
                return self._stop(row_error)
            assert row is not None
            self._tap_control(row['plus_control'], _SELECT_PLUS_ACTION_ID)
            post_state, state_error = self._fresh_state(expect_ui_change=True)
            if state_error:
                return self._stop(state_error)
            assert post_state is not None
            page_error = self._validate_skill_acquisition_page(post_state, phase='post_plus_probe')
            if page_error:
                return self._stop(page_error)
            safety_error = self._validate_live_state_safety(post_state)
            if safety_error:
                return self._stop(safety_error)
            return self._stop('select_plus_probe_complete')

        def _run_open_confirmation_probe(self) -> SkillPurchaseExecutionResult:
            purchases = self.plan['purchases']
            if len(purchases) != 1:
                return self._stop('open_confirmation_probe_requires_one_purchase')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            expected_ids = [str(purchases[0]['item_id'])]
            confirm_error = self._validate_green_confirm_preconditions(state, expected_ids)
            if confirm_error:
                return self._stop(confirm_error)
            control = state.get('green_confirm_control')
            if not self._valid_control(control):
                return self._stop('green_confirm_control_invalid')
            self._tap_control(control, _OPEN_CONFIRMATION_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_confirmation_screenshot_failed')
            if post_frame is None:
                return self._stop('post_confirmation_screenshot_failed')
            return self._stop('open_confirmation_probe_complete')

        def _run_multi_confirmation_capture_probe(self) -> SkillPurchaseExecutionResult:
            """Select an exact same-frame multi plan and capture its dialog only.

            This stage deliberately stops after the screenshot produced by opening
            the green confirmation control.  It never parses or taps the dialog,
            so a capture-only plan cannot become a purchase authorization.
            """
            purchases = self.plan['purchases']
            if len(purchases) < 2:
                return self._stop('multi_capture_requires_multiple_purchases')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            initial_error = self._validate_initial_state(state)
            if initial_error:
                return self._stop(initial_error)
            initial_controls: set[tuple[int, int]] = set()
            for purchase in purchases:
                row, row_error = self._planned_row(state, purchase)
                if row_error:
                    return self._stop(row_error)
                assert row is not None
                control = row['plus_control']
                control_key = (control['x'], control['y'])
                if control_key in initial_controls:
                    return self._stop('capture_plus_controls_not_unique')
                initial_controls.add(control_key)
            selected_ids: list[str] = []
            for purchase in purchases:
                row, row_error = self._planned_row(state, purchase)
                if row_error:
                    return self._stop(row_error)
                assert row is not None
                self._tap_control(row['plus_control'], _MULTI_CAPTURE_SELECT_ACTION_ID)
                selected_ids.append(str(purchase['item_id']))
                state, state_error = self._fresh_state(expect_ui_change=True)
                if state_error:
                    return self._stop(state_error)
                assert state is not None
                selection_error = self._validate_selection_after_purchase(state, purchase, selected_ids)
                if selection_error:
                    return self._stop(selection_error)
            confirm_error = self._validate_green_confirm_preconditions(state, selected_ids)
            if confirm_error:
                return self._stop(confirm_error)
            control = state.get('green_confirm_control')
            if not self._valid_control(control):
                return self._stop('green_confirm_control_invalid')
            self._tap_control(control, _MULTI_CONFIRMATION_CAPTURE_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_confirmation_screenshot_failed')
            if post_frame is None:
                return self._stop('post_confirmation_screenshot_failed')
            return self._stop('multi_confirmation_capture_probe_complete')

        def _run_final_confirmation_probe(self) -> SkillPurchaseExecutionResult:
            purchases = self.plan['purchases']
            if self.stage == 'final_confirmation_probe' and len(purchases) != 1:
                return self._stop('final_confirmation_probe_requires_one_purchase')
            if self.stage == 'batch_final_confirmation_probe' and len(purchases) < 2:
                return self._stop('batch_final_confirmation_probe_requires_multiple_purchases')
            for _ in range(3):
                state, state_error = self._fresh_state()
                if state_error not in {'fresh_screenshot_or_parse_failed', 'fresh_state_invalid'}:
                    break
            if state_error:
                return self._stop(state_error)
            assert state is not None
            dialog_error = self._validate_final_dialog_state(state)
            if dialog_error:
                return self._stop(dialog_error)
            control = state.get('final_confirm_control')
            if not self._valid_control(control):
                return self._stop('final_confirm_control_invalid')
            self._tap_control(control, _FINAL_CONFIRMATION_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_final_confirmation_screenshot_failed')
            if post_frame is None:
                return self._stop('post_final_confirmation_screenshot_failed')
            return self._stop('batch_final_confirmation_probe_complete' if self.stage == 'batch_final_confirmation_probe' else 'final_confirmation_probe_complete')

        def _run_close_success_probe(self) -> SkillPurchaseExecutionResult:
            if len(self.plan['purchases']) != 1:
                return self._stop('close_success_probe_requires_one_purchase')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            success_error = self._validate_success_dialog_state(state)
            if success_error:
                return self._stop(success_error)
            self._tap_control(state['close_control'], _CLOSE_SUCCESS_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_close_success_screenshot_failed')
            if post_frame is None:
                return self._stop('post_close_success_screenshot_failed')
            return self._stop('close_success_probe_complete')

        def _run_batch_close_success_probe(self) -> SkillPurchaseExecutionResult:
            if len(self.plan['purchases']) < 2:
                return self._stop('batch_close_success_probe_requires_multiple_purchases')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            success_error = self._validate_batch_success_dialog_state(state)
            if success_error:
                return self._stop(success_error)
            self._tap_control(state['close_control'], _CLOSE_SUCCESS_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_batch_close_success_screenshot_failed')
            if post_frame is None:
                return self._stop('post_batch_close_success_screenshot_failed')
            return self._stop('batch_close_success_probe_complete')

        def _run_return_after_purchase_probe(self) -> SkillPurchaseExecutionResult:
            if self.stage == 'return_after_purchase_probe' and len(self.plan['purchases']) != 1:
                return self._stop('return_after_purchase_requires_one_purchase')
            if self.stage == 'batch_return_after_purchase_probe' and len(self.plan['purchases']) < 2:
                return self._stop('batch_return_after_purchase_requires_multiple_purchases')
            state, state_error = self._fresh_state()
            if state_error:
                return self._stop(state_error)
            assert state is not None
            success_error = self._validate_direct_success_state(state)
            if success_error:
                return self._stop(success_error)
            self._tap_control(state['post_purchase_back_control'], _RETURN_AFTER_PURCHASE_ACTION_ID)
            try:
                post_frame = self.adb.screenshot()
            except Exception:
                return self._stop('post_return_after_purchase_screenshot_failed')
            if post_frame is None:
                return self._stop('post_return_after_purchase_screenshot_failed')
            return self._stop('batch_return_after_purchase_probe_complete' if self.stage == 'batch_return_after_purchase_probe' else 'return_after_purchase_probe_complete')

        def _fresh_state(self, *, expect_ui_change: bool=False) -> tuple[Mapping[str, Any] | None, str | None]:
            try:
                screenshot = self.adb.screenshot()
                state = self.parse_fresh_state(screenshot)
            except Exception:
                return (None, 'fresh_screenshot_or_parse_failed')
            if not isinstance(state, Mapping):
                return (None, 'fresh_state_invalid')
            binding_error = self._validate_fresh_binding(state)
            if binding_error:
                return (None, binding_error)
            evidence_error = self._validate_frame_evidence(state, expect_ui_change=expect_ui_change)
            if evidence_error:
                return (None, evidence_error)
            return (state, None)

        def _stop(self, reason: str) -> SkillPurchaseExecutionResult:
            return SkillPurchaseExecutionResult(reason, tuple(self._actions))

    __all__ = ['ConfirmationDialogVerifier', 'DialogVerification', 'MissingConfirmationDialogVerifier', 'SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN', 'SKILL_PURCHASE_SAFETY_TOKEN', 'SkillPurchaseExecutionResult', 'SkillPurchaseExecutor', 'SkillPurchaseGateResult', 'validate_skill_purchase_gate', 'validate_multi_confirmation_capture_gate']
