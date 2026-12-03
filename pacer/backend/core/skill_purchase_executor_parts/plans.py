"""Validate capture plans, purchase economics and OCR requirements."""
from __future__ import annotations

from typing import Any, Mapping


def _validate_plan(executor) -> str | None:
    if (
        executor.plan.get("mode") != "live"
        or executor.plan.get("execution_allowed") is not True
    ):
        return "plan_execution_not_allowed"
    return executor._validate_plan_structure()


def _validate_batch_final_confirmation_plan(executor) -> str | None:
    if executor.plan.get("mode") != "live":
        return "plan_execution_not_allowed"
    execution_allowed = executor.plan.get("execution_allowed")
    if execution_allowed is True:
        return executor._validate_plan_structure()
    if (
        execution_allowed is not False
        or executor.plan.get("multi_skill_live_gate")
        != "real_multi_skill_confirmation_and_success_fixture_missing"
        or not isinstance(executor.plan.get("purchases"), list)
        or len(executor.plan["purchases"]) < 2
    ):
        return "batch_final_confirmation_plan_not_promotable"
    return executor._validate_plan_structure()


def _validate_capture_only_plan(facade, executor) -> str | None:
    purchases = executor.plan.get("purchases")
    capture = executor.plan.get("confirmation_fixture_capture")
    input_data = executor.plan.get("input")
    binding_shas = (
        [purchase.get("purchase_binding_sha256") for purchase in purchases]
        if isinstance(purchases, list)
        and all(isinstance(purchase, facade.Mapping) for purchase in purchases)
        else None
    )
    if (
        executor.plan.get("mode") != "live"
        or executor.plan.get("execution_allowed") is not False
        or not isinstance(purchases, list)
        or len(purchases) != 2
        or not isinstance(capture, facade.Mapping)
        or capture.get("allowed") is not True
        or capture.get("gate_reason")
        != "same_frame_two_skill_capture_ready"
        or capture.get("stage") != "multi_confirmation_capture_probe"
        or capture.get("action_id")
        != facade._MULTI_CONFIRMATION_CAPTURE_ACTION_ID
        or capture.get("required_purchase_count") != len(purchases)
        or capture.get("visibility_scope") != "single_fresh_frame_only"
        or capture.get("terminal_state")
        != "confirmation_dialog_screenshot_before_final_confirm"
        or capture.get("final_confirmation_allowed") is not False
        or capture.get("terminal_handoff_required") is not True
        or not isinstance(input_data, facade.Mapping)
        or capture.get("source_report_sha256")
        != input_data.get("source_report_sha256")
        or capture.get("purchase_binding_sha256") != binding_shas
        or not all(
            isinstance(value, str)
            and facade.re.fullmatch(r"[0-9a-f]{64}", value)
            for value in (binding_shas or [])
        )
    ):
        return "capture_only_contract_invalid"
    assert isinstance(purchases, list)
    assert isinstance(input_data, facade.Mapping)
    expected_source_sha = input_data.get("source_report_sha256")
    source_frames: set[tuple[str, int]] = set()
    source_bboxes: list[list[int]] = []
    for purchase in purchases:
        binding = purchase.get("purchase_binding")
        expected_ocr = purchase.get("must_satisfy_ocr")
        source_binding = (
            binding.get("source_binding")
            if isinstance(binding, facade.Mapping)
            else None
        )
        bbox = (
            source_binding.get("row_bbox")
            if isinstance(source_binding, facade.Mapping)
            else None
        )
        if (
            purchase.get("name_binding_source") != "direct_parser_name"
            or purchase.get("source_report_sha256") != expected_source_sha
            or not isinstance(binding, facade.Mapping)
            or not isinstance(expected_ocr, facade.Mapping)
            or executor._canonical_sha(binding)
            != purchase.get("purchase_binding_sha256")
            or binding.get("item_id") != purchase.get("item_id")
            or binding.get("catalog_name") != purchase.get("name")
            or binding.get("observed_name")
            != expected_ocr.get("observed_name")
            or binding.get("name_binding_source") != "direct_parser_name"
            or binding.get("source_row_fingerprint")
            != purchase.get("source_row_fingerprint")
            or binding.get("source_report_sha256") != expected_source_sha
            or binding.get("skill_type") != purchase.get("type")
            or binding.get("rarity") != purchase.get("rarity")
            or binding.get("observed_final_cost")
            != purchase.get("observed_final_cost")
            or binding.get("expected_selected_total_after")
            != purchase.get("expected_selected_total_after")
            or binding.get("expected_skill_points_after")
            != purchase.get("expected_skill_points_after")
            or not isinstance(binding.get("description_sha256"), str)
            or not facade.re.fullmatch(
                r"[0-9a-f]{64}", binding["description_sha256"]
            )
            or not isinstance(source_binding, facade.Mapping)
            or not isinstance(source_binding.get("source_page"), str)
            or not source_binding["source_page"]
            or not executor._is_int(source_binding.get("page_index"))
            or not executor._valid_bbox(bbox)
        ):
            return "capture_only_contract_invalid"
        source_frames.add(
            (source_binding["source_page"], source_binding["page_index"])
        )
        source_bboxes.append(list(bbox))
    if len(source_frames) != 1 or any(
        executor._bboxes_overlap(left, right)
        for index, left in enumerate(source_bboxes)
        for right in source_bboxes[index + 1 :]
    ):
        return "capture_only_contract_invalid"
    return executor._validate_plan_structure()


def _validate_plan_structure(facade, executor) -> str | None:
    policy = executor.plan.get("policy")
    if not isinstance(policy, facade.Mapping):
        return "plan_policy_missing"
    if policy.get("currency_scope") != "skill_points_only":
        return "currency_scope_not_skill_points_only"
    if policy.get("allow_fallback_skill") is not False:
        return "fallback_skill_policy_not_disabled"
    if policy.get("allow_partial_confirmation") is not False:
        return "partial_confirmation_policy_not_disabled"
    if policy.get("dangerous_resource_flags") != []:
        return "dangerous_resource_policy_present"

    purchases = executor.plan.get("purchases")
    preflight = executor.plan.get("preflight_must_satisfy_ocr")
    input_data = executor.plan.get("input")
    promotion = executor.plan.get("execution_promotion")
    if not isinstance(purchases, list) or not purchases:
        return "planned_purchases_missing"
    if not all(isinstance(item, facade.Mapping) for item in purchases):
        return "planned_purchase_invalid"
    item_ids = [item.get("item_id") for item in purchases]
    if not all(isinstance(item_id, str) and item_id for item_id in item_ids) or len(set(item_ids)) != len(item_ids):
        return "planned_purchase_invalid"
    if not isinstance(preflight, facade.Mapping) or not isinstance(input_data, facade.Mapping):
        return "plan_preflight_missing"
    if not isinstance(promotion, facade.Mapping) or promotion.get("promoted_by") != "U1":
        return "u1_promotion_missing"
    if promotion.get("plan_id") != executor.plan.get("plan_id"):
        return "promotion_plan_id_mismatch"
    if promotion.get("sample_id") != input_data.get("sample_id"):
        return "promotion_sample_id_mismatch"
    if not promotion.get("session_id") or not promotion.get("fresh_capture_id"):
        return "promotion_fresh_binding_missing"
    if promotion.get("current_skill_points") != input_data.get("current_skill_points"):
        return "promotion_current_skill_points_mismatch"
    if promotion.get("planned_selection_count") != len(purchases):
        return "promotion_planned_count_mismatch"
    if preflight.get("planned_selection_count") != len(purchases):
        return "preflight_planned_count_mismatch"
    if preflight.get("current_skill_points") != input_data.get("current_skill_points"):
        return "preflight_current_skill_points_mismatch"
    economics_error = executor._validate_plan_economics(purchases, input_data)
    if economics_error:
        return economics_error
    for purchase in purchases:
        ocr_error = executor._validate_ocr_contract(purchase)
        if ocr_error:
            return ocr_error
    if ((len(purchases) > 1 and executor.stage in {
            "open_confirmation_probe", "final_confirmation_probe",
            "close_success_probe", "return_after_purchase_probe",
        }) or (len(purchases) == 1 and executor.stage.startswith("batch_"))):
        executor._observation_flags.add("stage_purchase_count_varies")
    return None


def _planned_item_ids(executor) -> list[str]:
    return [str(purchase["item_id"]) for purchase in executor.plan["purchases"]]


def _validate_plan_economics(
    executor, purchases: list[Mapping[str, Any]], input_data: Mapping[str, Any]
) -> str | None:
    initial_points = input_data.get("current_skill_points")
    if not executor._is_int(initial_points):
        return "plan_economics_inconsistent"
    cumulative_cost = 0
    for purchase in purchases:
        cost = purchase.get("observed_final_cost")
        if not executor._is_int(cost):
            return "plan_economics_inconsistent"
        cumulative_cost += cost
        if purchase.get("expected_selected_total_after") != cumulative_cost:
            return "plan_economics_inconsistent"
        if purchase.get("expected_skill_points_after") != initial_points - cumulative_cost:
            return "plan_economics_inconsistent"
    if executor.plan.get("spent_skill_points") != cumulative_cost:
        return "plan_economics_inconsistent"
    if executor.plan.get("expected_remaining_skill_points") != initial_points - cumulative_cost:
        return "plan_economics_inconsistent"
    return None


def _validate_ocr_contract(facade, executor, purchase: Mapping[str, Any]) -> str | None:
    item_id = purchase.get("item_id")
    expected = purchase.get("must_satisfy_ocr")
    if not isinstance(expected, facade.Mapping):
        return f"planned_ocr_contract_missing:{item_id}:must_satisfy_ocr"
    for field in facade._REQUIRED_OCR_CONTRACT_FIELDS:
        if field not in expected:
            return f"planned_ocr_contract_missing:{item_id}:{field}"
    if expected["page_kind"] != "skill_acquisition":
        return f"planned_ocr_contract_invalid:{item_id}:page_kind"
    if expected["screen_kind"] != "skill_acquisition":
        return f"planned_ocr_contract_invalid:{item_id}:screen_kind"
    if expected["row_complete"] is not True:
        return f"planned_ocr_contract_invalid:{item_id}:row_complete"
    if expected["name_resolution_status"] != "auto_confirmed":
        return f"planned_ocr_contract_invalid:{item_id}:name_resolution_status"
    if expected["plus_available"] is not True:
        return f"planned_ocr_contract_invalid:{item_id}:plus_available"
    if not isinstance(expected["observed_name"], str) or not expected["observed_name"]:
        return f"planned_ocr_contract_invalid:{item_id}:observed_name"
    if not executor._is_int(expected["observed_final_cost"]):
        return f"planned_ocr_contract_invalid:{item_id}:observed_final_cost"
    if expected["observed_final_cost"] != purchase.get("observed_final_cost"):
        return f"planned_ocr_economics_mismatch:{item_id}:observed_final_cost"
    for purchase_field, expected_field in (
        ("type", "skill_type"),
        ("rarity", "rarity_or_icon_type"),
    ):
        value = purchase.get(purchase_field)
        if not isinstance(value, str) or not value:
            return f"planned_row_identity_missing:{item_id}:{purchase_field}"
        if expected[expected_field] != value:
            return f"planned_row_identity_mismatch:{item_id}:{expected_field}"
    for field in (
        "name_resolution_confidence_min",
        "cost_confidence_min",
        "hint_confidence_min",
    ):
        if not executor._is_confidence(expected[field]):
            return f"planned_ocr_contract_invalid:{item_id}:{field}"
    hint = purchase.get("hint")
    if not isinstance(hint, facade.Mapping):
        return f"planned_hint_declaration_missing:{item_id}"
    for field in ("level", "discount_percent"):
        if field not in hint:
            return f"planned_hint_declaration_missing:{item_id}:{field}"
    if not executor._is_hint_level(hint["level"]):
        return f"planned_hint_declaration_invalid:{item_id}:level"
    if not executor._is_discount_percent(hint["discount_percent"]):
        return f"planned_hint_declaration_invalid:{item_id}:discount_percent"
    if expected["hint_level"] != hint["level"]:
        return f"planned_hint_binding_mismatch:{item_id}:level"
    if expected["discount_percent"] != hint["discount_percent"]:
        return f"planned_hint_binding_mismatch:{item_id}:discount_percent"
    return None
