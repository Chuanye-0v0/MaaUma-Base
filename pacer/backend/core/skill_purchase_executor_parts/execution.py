"""Execute the authorized purchase stage and its probes."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_purchase_executor import SkillPurchaseExecutionResult


def run(facade, executor) -> SkillPurchaseExecutionResult:
    if executor.stage == "multi_confirmation_capture_probe":
        gate = facade.validate_multi_confirmation_capture_gate(
            executor.mode, executor.execute, executor.safety_token
        )
    else:
        gate = facade.validate_skill_purchase_gate(
            executor.mode, executor.execute, executor.safety_token
        )
    if not gate.allowed:
        return executor._stop("execution_gate_rejected")

    if executor.stage not in facade._ALLOWED_EXECUTION_STAGES:
        return executor._stop("execution_stage_invalid")
    expected_action = facade._EXPECTED_PROBE_ACTION.get(executor.stage)
    if expected_action is not None and executor.expected_action_id != expected_action:
        return executor._stop("expected_action_id_mismatch")

    plan_error = (
        executor._validate_capture_only_plan()
        if executor.stage == "multi_confirmation_capture_probe"
        else (
            executor._validate_batch_final_confirmation_plan()
            if executor.stage
            in {
                "batch_final_confirmation_probe",
                "batch_close_success_probe",
                "batch_return_after_purchase_probe",
                "batch_return_after_final_probe",
            }
            else executor._validate_plan()
        )
    )
    if plan_error:
        return executor._stop(plan_error)

    if executor.stage == "select_plus_probe":
        return executor._run_select_plus_probe()
    if executor.stage == "open_confirmation_probe":
        return executor._run_open_confirmation_probe()
    if executor.stage == "multi_confirmation_capture_probe":
        return executor._run_multi_confirmation_capture_probe()
    if executor.stage == "final_confirmation_probe":
        return executor._run_final_confirmation_probe()
    if executor.stage == "batch_final_confirmation_probe":
        return executor._run_final_confirmation_probe()
    if executor.stage == "batch_close_success_probe":
        return executor._run_batch_close_success_probe()
    if executor.stage == "close_success_probe":
        return executor._run_close_success_probe()
    if executor.stage == "return_after_purchase_probe":
        return executor._run_return_after_purchase_probe()
    if executor.stage in {"batch_return_after_purchase_probe", "batch_return_after_final_probe"}:
        return executor._run_return_after_purchase_probe()

    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None

    initial_error = executor._validate_initial_state(state)
    if initial_error:
        return executor._stop(initial_error)

    purchases = executor.plan["purchases"]
    selected_ids: list[str] = []
    for purchase in purchases:
        row, row_error = executor._planned_row(state, purchase)
        if row_error:
            return executor._stop(row_error)
        assert row is not None
        executor._tap_control(row["plus_control"], "planned_plus")
        selected_ids.append(str(purchase["item_id"]))

        state, state_error = executor._fresh_state(expect_ui_change=True)
        if state_error:
            return executor._stop(state_error)
        assert state is not None
        selection_error = executor._validate_selection_after_purchase(
            state, purchase, selected_ids
        )
        if selection_error:
            return executor._stop(selection_error)

    state, state_error = executor._read_green_confirmation(selected_ids)
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    executor._tap_control(state["green_confirm_control"], "green_confirm")

    dialog_state, state_error = executor._fresh_state(expect_ui_change=True)
    if state_error:
        return executor._stop(state_error)
    assert dialog_state is not None
    dialog_binding_error = executor._validate_fresh_binding(dialog_state)
    if dialog_binding_error:
        return executor._stop(f"dialog_{dialog_binding_error}")
    dialog_safety_error = executor._validate_live_state_safety(dialog_state)
    if dialog_safety_error:
        return executor._stop(f"dialog_{dialog_safety_error}")
    if dialog_state.get("page_kind") != "confirmation_dialog":
        return executor._stop("dialog_page_kind_mismatch")
    dialog_result = executor.dialog_verifier.verify(dialog_state, executor.plan)
    if not dialog_result.verified:
        return executor._stop(dialog_result.reason)

    # A verifier can be supplied and tested now, but a real fixture must be
    # added before any final-confirm action is even considered.
    return executor._stop("final_confirmation_disabled")


def _run_select_plus_probe(facade, executor) -> SkillPurchaseExecutionResult:
    purchases = executor.plan["purchases"]
    if len(purchases) != 1:
        return executor._stop("select_plus_probe_requires_one_purchase")

    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    initial_error = executor._validate_initial_state(state)
    if initial_error:
        return executor._stop(initial_error)

    purchase = purchases[0]
    row, row_error = executor._planned_row(state, purchase)
    if row_error:
        return executor._stop(row_error)
    assert row is not None
    executor._tap_control(row["plus_control"], facade._SELECT_PLUS_ACTION_ID)

    post_state, state_error = executor._fresh_state(expect_ui_change=True)
    if state_error:
        return executor._stop(state_error)
    assert post_state is not None
    page_error = executor._validate_skill_acquisition_page(
        post_state, phase="post_plus_probe"
    )
    if page_error:
        return executor._stop(page_error)
    safety_error = executor._validate_live_state_safety(post_state)
    if safety_error:
        return executor._stop(safety_error)
    return executor._stop("select_plus_probe_complete")


def _run_open_confirmation_probe(facade, executor) -> SkillPurchaseExecutionResult:
    state, state_error = executor._read_green_confirmation(executor._planned_item_ids())
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    executor._tap_control(state["green_confirm_control"], facade._OPEN_CONFIRMATION_ACTION_ID)
    if not executor._read_post_confirmation_frame():
        return executor._stop("post_confirmation_screenshot_failed")
    return executor._stop("open_confirmation_probe_complete")


def _run_multi_confirmation_capture_probe(facade, executor) -> SkillPurchaseExecutionResult:
    purchases = executor.plan["purchases"]

    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    initial_error = executor._validate_initial_state(state)
    if initial_error:
        return executor._stop(initial_error)

    # Freeze the single-frame visibility premise before the first tap.
    # Cross-page plans must not partially select rows and then discover
    # that the remaining target is hidden.
    initial_controls: set[tuple[int, int]] = set()
    for purchase in purchases:
        row, row_error = executor._planned_row(state, purchase)
        if row_error:
            return executor._stop(row_error)
        assert row is not None
        control = row["plus_control"]
        control_key = (control["x"], control["y"])
        if control_key in initial_controls:
            return executor._stop("capture_plus_controls_not_unique")
        initial_controls.add(control_key)

    selected_ids: list[str] = []
    for purchase in purchases:
        row, row_error = executor._planned_row(state, purchase)
        if row_error:
            return executor._stop(row_error)
        assert row is not None
        executor._tap_control(row["plus_control"], facade._MULTI_CAPTURE_SELECT_ACTION_ID)
        selected_ids.append(str(purchase["item_id"]))

        state, state_error = executor._fresh_state(expect_ui_change=True)
        if state_error:
            return executor._stop(state_error)
        assert state is not None
        selection_error = executor._validate_selection_after_purchase(
            state, purchase, selected_ids
        )
        if selection_error:
            return executor._stop(selection_error)

    state, state_error = executor._read_green_confirmation(selected_ids, state=state)
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    executor._tap_control(state["green_confirm_control"], facade._MULTI_CONFIRMATION_CAPTURE_ACTION_ID)
    if not executor._read_post_confirmation_frame():
        return executor._stop("post_confirmation_screenshot_failed")
    return executor._stop("multi_confirmation_capture_probe_complete")


def _run_final_confirmation_probe(facade, executor) -> SkillPurchaseExecutionResult:
    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    dialog_error = executor._validate_final_dialog_state(state)
    if dialog_error:
        return executor._stop(dialog_error)
    executor._tap_control(state["final_confirm_control"], facade._FINAL_CONFIRMATION_ACTION_ID)
    if not executor._read_post_confirmation_frame():
        return executor._stop("post_final_confirmation_screenshot_failed")
    return executor._stop(
        "batch_final_confirmation_probe_complete"
        if executor.stage == "batch_final_confirmation_probe"
        else "final_confirmation_probe_complete"
    )


def _run_close_success_probe(facade, executor) -> SkillPurchaseExecutionResult:
    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    success_error = executor._validate_observed_success(state)
    if success_error:
        return executor._stop(success_error)
    executor._tap_control(state["close_control"], facade._CLOSE_SUCCESS_ACTION_ID)
    try:
        post_frame = executor.adb.screenshot()
    except Exception:
        return executor._stop("post_close_success_screenshot_failed")
    if post_frame is None:
        return executor._stop("post_close_success_screenshot_failed")
    return executor._stop("close_success_probe_complete")


def _run_batch_close_success_probe(facade, executor) -> SkillPurchaseExecutionResult:
    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    success_error = executor._validate_observed_success(state)
    if success_error:
        return executor._stop(success_error)
    executor._tap_control(
        state["close_control"], facade._CLOSE_SUCCESS_ACTION_ID
    )
    try:
        post_frame = executor.adb.screenshot()
    except Exception:
        return executor._stop("post_batch_close_success_screenshot_failed")
    if post_frame is None:
        return executor._stop("post_batch_close_success_screenshot_failed")
    return executor._stop("batch_close_success_probe_complete")


def _run_return_after_purchase_probe(facade, executor) -> SkillPurchaseExecutionResult:
    state, state_error = executor._fresh_state()
    if state_error:
        return executor._stop(state_error)
    assert state is not None
    success_error = executor._validate_direct_success_state(state)
    if success_error:
        return executor._stop(success_error)
    try:
        executor._tap_control(
            state["post_purchase_back_control"], facade._RETURN_AFTER_PURCHASE_ACTION_ID
        )
    except Exception:
        if executor.stage == "batch_return_after_final_probe":
            return executor._stop("direct_return_tap_failed_or_unknown")
        raise
    try:
        post_frame = executor.adb.screenshot()
    except Exception:
        return executor._stop("post_return_after_purchase_screenshot_failed")
    if post_frame is None:
        return executor._stop("post_return_after_purchase_screenshot_failed")
    return executor._stop(
        "batch_return_after_final_probe_complete"
        if executor.stage == "batch_return_after_final_probe"
        else
        "batch_return_after_purchase_probe_complete"
        if executor.stage == "batch_return_after_purchase_probe"
        else "return_after_purchase_probe_complete"
    )
