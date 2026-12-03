"""Check final confirmation and success state against the purchase plan."""
from __future__ import annotations

from typing import Any, Mapping


def _validate_final_dialog_state(executor, state: Mapping[str, Any]) -> str | None:
    if (
        state.get("page_kind") != "confirmation_dialog"
        or state.get("screen_kind") != "confirmation_dialog"
    ):
        return "dialog_page_kind_mismatch"
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return f"dialog_{safety_error}"
    result = executor.dialog_verifier.verify(state, executor.plan)
    if not result.verified:
        return result.reason
    expected_ids = executor._planned_item_ids()
    confirmed = state.get("confirmed_item_ids")
    if (executor.stage == "final_confirmation_probe" and len(expected_ids) > 1
            and confirmed != expected_ids):
        return "skill_dialog_identity_mismatch"
    if "confirmed_item_ids" in state:
        auto = state.get("auto_included_item_ids", [])
        if (not isinstance(confirmed, list) or not isinstance(auto, list)
                or state.get("planned_item_ids", expected_ids) != expected_ids
                or len(confirmed) != len(expected_ids) + len(auto)
                or not all(isinstance(item, str) for item in confirmed)
                or len(set(confirmed)) != len(confirmed)
                or any(item not in confirmed for item in expected_ids + auto)
                or state.get("observed_row_count", len(confirmed)) != len(confirmed)):
            return "skill_dialog_identity_mismatch"
    # The ordinary dialog verifiers establish identity and layout. They
    # do not read price, so a newly supported count needs an independent
    # observed total from the current dialog.
    count_varies = (len(expected_ids) != 1 if executor.stage == "final_confirmation_probe"
                    else len(expected_ids) < 2)
    if count_varies and state.get("selected_total") is None:
        return "selected_total_unreadable:all_planned_rows"
    if ("selected_total" in state and (not executor._is_int(state["selected_total"])
            or state["selected_total"] != executor.plan["spent_skill_points"])):
        return "selected_total_mismatch:all_planned_rows"
    if (len(expected_ids) == 1 and "observed_final_cost" in state
            and state["observed_final_cost"] != executor.plan["purchases"][0]["observed_final_cost"]):
        return "selected_total_mismatch:all_planned_rows"
    if not executor._valid_control(state.get("final_confirm_control")):
        return "final_confirm_control_invalid"
    return None


def _validate_observed_success(executor, state: Mapping[str, Any]) -> str | None:
    if len(executor.plan["purchases"]) == 1:
        return executor._validate_success_dialog_state(state)
    if executor.stage == "close_success_probe" and state.get("auto_included_item_ids") != []:
        return "batch_success_dialog_identity_mismatch"
    return executor._validate_batch_success_dialog_state(state)


def _validate_success_dialog_state(executor, state: Mapping[str, Any]) -> str | None:
    if (
        state.get("page_kind") != "skill_purchase_success"
        or state.get("screen_kind") != "skill_purchase_success"
        or state.get("accepted") is not True
        or state.get("dialog_title") != "成功获得技能"
        or state.get("status_text") != "已获得技能"
    ):
        return "success_dialog_page_mismatch"
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return f"success_dialog_{safety_error}"
    expected_ids = [executor.plan["purchases"][0]["item_id"]]
    if (state.get("confirmed_item_ids") != expected_ids
            or state.get("icon_count", len(expected_ids)) != len(expected_ids)):
        return "success_dialog_identity_mismatch"
    if not executor._valid_control(state.get("close_control")):
        return "success_dialog_close_control_invalid"
    return None


def _validate_batch_success_dialog_state(
    executor, state: Mapping[str, Any]
) -> str | None:
    if (
        state.get("page_kind") != "skill_purchase_success"
        or state.get("screen_kind") != "skill_purchase_success"
        or state.get("accepted") is not True
        or state.get("dialog_title") != "成功获得技能"
        or state.get("status_text") != "已获得技能"
    ):
        return "batch_success_dialog_page_mismatch"
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return f"batch_success_dialog_{safety_error}"
    planned = [
        str(purchase.get("item_id"))
        for purchase in executor.plan["purchases"]
    ]
    confirmed = state.get("confirmed_item_ids")
    auto = state.get("auto_included_item_ids")
    if (
        state.get("planned_item_ids") != planned
        or not isinstance(confirmed, list)
        or not isinstance(auto, list)
        or len(confirmed) != len(planned) + len(auto)
        or len(set(confirmed)) != len(confirmed)
        or any(item_id not in confirmed for item_id in planned + auto)
        or state.get("icon_count") != len(confirmed)
    ):
        return "batch_success_dialog_identity_mismatch"
    if not executor._valid_control(state.get("close_control")):
        return "batch_success_dialog_close_control_invalid"
    return None


def _validate_direct_success_state(facade, executor, state: Mapping[str, Any]) -> str | None:
    direct_final = executor.stage == "batch_return_after_final_probe"
    if (
        state.get("page_kind") != "skill_acquisition"
        or state.get("screen_kind") != "skill_acquisition"
        or state.get("final_confirmation_evidence_verified") is not True
        or (not direct_final and state.get("success_evidence_verified") is not True)
    ):
        return "direct_success_page_mismatch"
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return f"direct_success_{safety_error}"
    expected_remaining = executor.plan.get("expected_remaining_skill_points")
    report_sha = state.get("final_confirmation_report_sha256")
    success_report_sha = state.get("success_report_sha256")
    if (
        state.get("current_skill_points") != expected_remaining
        or not isinstance(report_sha, str)
        or facade.re.fullmatch(r"[0-9a-f]{64}", report_sha) is None
        or (not direct_final and (not isinstance(success_report_sha, str)
            or facade.re.fullmatch(r"[0-9a-f]{64}", success_report_sha) is None))
    ):
        return "direct_success_purchase_binding_mismatch"
    if (executor.stage == "return_after_purchase_probe" and len(executor.plan["purchases"]) > 1
            and executor._planned_item_ids() not in (
                state.get("final_confirmed_planned_item_ids"), state.get("acquired_item_ids"),
            )):
        return "direct_success_purchase_binding_mismatch"
    if direct_final and (
        state.get("final_confirmed_planned_item_ids") != [p["item_id"] for p in executor.plan["purchases"]]
        or state.get("selected_item_ids") != []
        or type(state.get("selected_total")) is not int or state["selected_total"] != 0
        or state.get("green_confirm_control") is not None
        or state.get("success_evidence_verified") is not None
        or success_report_sha is not None
    ):
        return "direct_final_list_unverified"
    if not executor._valid_control(state.get("post_purchase_back_control")):
        return "direct_success_back_control_invalid"
    return None
