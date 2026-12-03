"""Preview individual purchase stages against already parsed frames."""
from __future__ import annotations

from typing import Any, Mapping, TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_purchase_executor import SkillPurchaseExecutionResult


def preview_select_plus_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "select_plus_probe":
        return executor._stop("preview_requires_select_plus_probe_stage")
    plan_error = executor._validate_plan()
    if plan_error:
        return executor._stop(plan_error)
    purchases = executor.plan["purchases"]
    if len(purchases) != 1:
        return executor._stop("select_plus_probe_requires_one_purchase")
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(
        state, expect_ui_change=False
    )
    if evidence_error:
        return executor._stop(evidence_error)
    initial_error = executor._validate_initial_state(state)
    if initial_error:
        return executor._stop(initial_error)
    _row, row_error = executor._planned_row(state, purchases[0])
    if row_error:
        return executor._stop(row_error)
    return executor._stop("select_plus_ready")


def preview_open_confirmation_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "open_confirmation_probe":
        return executor._stop("preview_requires_open_confirmation_probe_stage")
    plan_error = executor._validate_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(state, expect_ui_change=False)
    if evidence_error:
        return executor._stop(evidence_error)
    confirm_error = executor._green_confirmation_error(state, executor._planned_item_ids())
    if confirm_error:
        return executor._stop(confirm_error)
    return executor._stop("open_confirmation_ready")


def preview_multi_confirmation_capture_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "multi_confirmation_capture_probe":
        return executor._stop(
            "preview_requires_multi_confirmation_capture_probe_stage"
        )
    plan_error = executor._validate_capture_only_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(
        state, expect_ui_change=False
    )
    if evidence_error:
        return executor._stop(evidence_error)
    initial_error = executor._validate_initial_state(state)
    if initial_error:
        return executor._stop(initial_error)
    initial_controls: set[tuple[int, int]] = set()
    for purchase in executor.plan["purchases"]:
        row, row_error = executor._planned_row(state, purchase)
        if row_error:
            return executor._stop(row_error)
        assert row is not None
        control = row["plus_control"]
        control_key = (control["x"], control["y"])
        if control_key in initial_controls:
            return executor._stop("capture_plus_controls_not_unique")
        initial_controls.add(control_key)
    return executor._stop("multi_confirmation_capture_ready")


def preview_final_confirmation_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "final_confirmation_probe":
        return executor._stop("preview_requires_final_confirmation_probe_stage")
    plan_error = executor._validate_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(state, expect_ui_change=False)
    if evidence_error:
        return executor._stop(evidence_error)
    dialog_error = executor._validate_final_dialog_state(state)
    if dialog_error:
        return executor._stop(dialog_error)
    return executor._stop("final_confirmation_ready")


def preview_batch_final_confirmation_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "batch_final_confirmation_probe":
        return executor._stop(
            "preview_requires_batch_final_confirmation_probe_stage"
        )
    plan_error = executor._validate_batch_final_confirmation_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(
        state, expect_ui_change=False
    )
    if evidence_error:
        return executor._stop(evidence_error)
    dialog_error = executor._validate_final_dialog_state(state)
    if dialog_error:
        return executor._stop(dialog_error)
    return executor._stop("batch_final_confirmation_ready")


def preview_batch_close_success_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "batch_close_success_probe":
        return executor._stop(
            "preview_requires_batch_close_success_probe_stage"
        )
    plan_error = executor._validate_batch_final_confirmation_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(
        state, expect_ui_change=False
    )
    if evidence_error:
        return executor._stop(evidence_error)
    success_error = executor._validate_observed_success(state)
    if success_error:
        return executor._stop(success_error)
    return executor._stop("batch_close_success_ready")


def preview_close_success_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage != "close_success_probe":
        return executor._stop("preview_requires_close_success_probe_stage")
    plan_error = executor._validate_plan()
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(state, expect_ui_change=False)
    if evidence_error:
        return executor._stop(evidence_error)
    success_error = executor._validate_observed_success(state)
    if success_error:
        return executor._stop(success_error)
    return executor._stop("close_success_ready")


def preview_return_after_purchase_state(
    facade,
    executor, state: Mapping[str, Any]
) -> SkillPurchaseExecutionResult:
    if executor.stage not in {"return_after_purchase_probe", "batch_return_after_purchase_probe", "batch_return_after_final_probe"}:
        return executor._stop("preview_requires_return_after_purchase_stage")
    plan_error = (executor._validate_plan() if executor.stage == "return_after_purchase_probe"
                  else executor._validate_batch_final_confirmation_plan())
    if plan_error:
        return executor._stop(plan_error)
    if not isinstance(state, facade.Mapping):
        return executor._stop("fresh_state_invalid")
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return executor._stop(binding_error)
    evidence_error = executor._validate_frame_evidence(state, expect_ui_change=False)
    if evidence_error:
        return executor._stop(evidence_error)
    success_error = executor._validate_direct_success_state(state)
    if success_error:
        return executor._stop(success_error)
    if executor.stage == "batch_return_after_final_probe":
        return executor._stop("batch_return_after_final_ready")
    return executor._stop("batch_return_after_purchase_ready" if executor.stage == "batch_return_after_purchase_probe" else "return_after_purchase_ready")
