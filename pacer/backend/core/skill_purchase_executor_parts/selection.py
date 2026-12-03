"""Bind a planned row and verify selection and confirmation prerequisites."""
from __future__ import annotations

from typing import Any, Mapping


def _planned_row(
    facade,
    executor, state: Mapping[str, Any], purchase: Mapping[str, Any]
) -> tuple[Mapping[str, Any] | None, str | None]:
    expected = purchase.get("must_satisfy_ocr")
    if not isinstance(expected, facade.Mapping):
        return None, f"planned_row_ocr_missing:{purchase.get('item_id')}"
    item_id = str(purchase.get("item_id"))
    if state.get("screen_kind") != "skill_acquisition":
        return None, f"planned_row_safety_violation:{item_id}:screen_kind"
    rows = state.get("rows")
    if not isinstance(rows, list):
        return None, "fresh_rows_missing"
    expected_name = expected.get("observed_name")
    # The stable skill ID selects the row; another skill's similar name
    # cannot make the planned target ambiguous or replace it.
    same_name = [row for row in rows if isinstance(row, facade.Mapping)
                 and row.get("item_id") == purchase.get("item_id")
                 and facade.name_similarity(row.get("observed_name"), expected_name) >= 0.60]
    if not same_name:
        return None, f"planned_row_missing:{purchase.get('item_id')}"
    if len(same_name) != 1:
        return None, f"planned_row_name_not_unique:{purchase.get('item_id')}"
    row = same_name[0]
    for field in facade._REQUIRED_LIVE_ROW_FIELDS:
        if field not in row:
            return None, f"planned_row_ocr_missing:{item_id}:{field}"
    if state.get("page_kind") != expected["page_kind"]:
        return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:page_kind"
    if state.get("screen_kind") != expected["screen_kind"]:
        return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:screen_kind"
    for field in ("page_kind", "screen_kind"):
        if row[field] != state[field] or row[field] != expected[field]:
            return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{field}"
    if row.get("item_id") != purchase.get("item_id"):
        return None, f"planned_row_item_id_mismatch:{purchase.get('item_id')}"
    for field, required_value in (
        ("row_complete", True),
        ("name_resolution_status", "auto_confirmed"),
        ("plus_available", True),
    ):
        if row[field] != required_value:
            return None, f"planned_row_safety_violation:{item_id}:{field}"
    for field in (
        "name_resolution_confidence",
        "cost_confidence",
        "hint_confidence",
    ):
        if not executor._is_confidence(row[field]):
            return None, f"planned_row_ocr_invalid:{item_id}:{field}"
    if not executor._is_hint_level(row["hint_level"]):
        return None, f"planned_row_ocr_invalid:{item_id}:hint_level"
    if not executor._is_discount_percent(row["discount_percent"]):
        return None, f"planned_row_ocr_invalid:{item_id}:discount_percent"
    exact_fields = (
        "row_complete",
        "name_resolution_status",
        "observed_name",
        "observed_final_cost",
        "plus_available",
        "discount_percent",
        "skill_type",
        "rarity_or_icon_type",
    )
    for field in exact_fields:
        if (facade.name_similarity(row[field], expected[field]) < 0.60
                if field == "observed_name" else row[field] != expected[field]):
            return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{field}"
    if (
        row["hint_level"] is not None
        and expected["hint_level"] is not None
        and row["hint_level"] != expected["hint_level"]
    ):
        return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:hint_level"
    minimum_fields = (
        ("name_resolution_confidence", "name_resolution_confidence_min"),
        ("cost_confidence", "cost_confidence_min"),
        ("hint_confidence", "hint_confidence_min"),
    )
    for actual, minimum in minimum_fields:
        if not executor._at_least(row[actual], expected[minimum]):
            return None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{actual}"
    if not executor._valid_control(row.get("plus_control")):
        return None, f"planned_plus_control_invalid:{purchase.get('item_id')}"
    return row, None


def _validate_selection_after_purchase(
    executor,
    state: Mapping[str, Any],
    purchase: Mapping[str, Any],
    selected_ids: list[str],
) -> str | None:
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return binding_error
    page_error = executor._validate_skill_acquisition_page(state, phase="selection")
    if page_error:
        return page_error
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return safety_error
    expected_total = purchase.get("expected_selected_total_after")
    expected_remaining = purchase.get("expected_skill_points_after")
    return executor._validate_selection_state(
        state,
        selected_ids,
        expected_total,
        expected_remaining,
        purchase_id=str(purchase.get("item_id")),
    )


def _validate_green_confirm_preconditions(
    executor, state: Mapping[str, Any], selected_ids: list[str]
) -> str | None:
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return binding_error
    page_error = executor._validate_skill_acquisition_page(state, phase="green_confirm")
    if page_error:
        return page_error
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return safety_error
    purchases = executor.plan["purchases"]
    last = purchases[-1]
    return executor._validate_selection_state(
        state,
        selected_ids,
        last.get("expected_selected_total_after"),
        last.get("expected_skill_points_after"),
        purchase_id="all_planned_rows",
    )


def _validate_selection_state(
    facade,
    executor,
    state: Mapping[str, Any],
    expected_ids: list[str],
    expected_total: Any,
    expected_remaining: Any,
    *,
    purchase_id: str = "initial",
) -> str | None:
    selected = state.get("selected_item_ids")
    if not isinstance(selected, list) or not all(isinstance(item, str) for item in selected):
        return "selected_items_unreadable"
    planned_ids = {str(item["item_id"]) for item in executor.plan["purchases"]}
    if any(item not in planned_ids for item in selected):
        return "unexpected_selected_items"
    if selected != expected_ids:
        return f"planned_selection_mismatch:{purchase_id}"
    if state.get("selected_total") != expected_total:
        return f"selected_total_mismatch:{purchase_id}"
    semantics = state.get("remaining_points_semantics")
    if semantics not in facade._ALLOWED_REMAINING_SEMANTICS:
        return "remaining_points_semantics_ambiguous"
    if executor._remaining_semantics is None:
        executor._remaining_semantics = str(semantics)
    elif semantics != executor._remaining_semantics:
        return "remaining_points_semantics_changed"
    required_remaining = (
        expected_remaining
        if semantics == "post_selection"
        else executor.plan["input"]["current_skill_points"]
    )
    if state.get("remaining_skill_points") != required_remaining:
        return f"remaining_skill_points_mismatch:{purchase_id}"
    return None


def _validate_skill_acquisition_page(
    state: Mapping[str, Any], *, phase: str
) -> str | None:
    if "page_kind" not in state:
        return f"{phase}_page_kind_missing"
    if "screen_kind" not in state:
        return f"{phase}_screen_kind_missing"
    page_kind = state["page_kind"]
    screen_kind = state["screen_kind"]
    if page_kind != screen_kind:
        return f"{phase}_page_screen_kind_conflict"
    if page_kind != "skill_acquisition":
        return f"{phase}_page_kind_mismatch"
    return None
