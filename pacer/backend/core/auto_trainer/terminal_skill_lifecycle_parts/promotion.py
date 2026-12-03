"""Bind the promoted purchase plan to capture, review and economics evidence."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


def _promotion_input(
    hooks,
    value: Mapping[str, Any] | None, key: str, *, code: str
) -> Any:
    if value is None or key not in value:
        raise hooks.TerminalSkillLifecycleError(code)
    return value[key]


def _validate_plan_promotion(
    hooks,
    purchase_plan: Mapping[str, Any],
    *,
    allowed_run_root: Path,
    state: Mapping[str, Any],
    inputs: Mapping[str, Any] | None,
) -> dict[str, Any]:
    invalid = "plan_promotion_report_invalid"
    source = hooks._stored_file(
        hooks._promotion_input(inputs, "source_report_path", code=invalid),
        hooks._promotion_input(inputs, "expected_source_report_sha256", code=invalid),
        allowed_run_root=allowed_run_root, code=invalid,
    )
    review = hooks._stored_file(
        hooks._promotion_input(inputs, "review_path", code=invalid),
        hooks._promotion_input(inputs, "expected_review_sha256", code=invalid),
        allowed_run_root=allowed_run_root, code=invalid,
    )
    evidence = hooks._stored_file(
        hooks._promotion_input(inputs, "evidence_path", code=invalid),
        hooks._promotion_input(inputs, "expected_evidence_sha256", code=invalid),
        allowed_run_root=allowed_run_root, code=invalid,
    )
    session_id = hooks._promotion_input(inputs, "expected_skill_session_id", code=invalid)
    capture_batch_id = hooks._promotion_input(inputs, "expected_capture_batch_id", code=invalid)
    if not isinstance(session_id, str) or not session_id or not isinstance(capture_batch_id, str) or not capture_batch_id:
        raise hooks.TerminalSkillLifecycleError(invalid)
    source_payload = hooks._load_strict_json(source, invalid_code=invalid)
    evidence_payload = hooks._load_strict_json(evidence, invalid_code=invalid)
    verdict = source_payload.get("verdict")
    inventory_packet = source_payload.get("inventory_packet")
    batch_plan = source_payload.get("batch_plan")
    local_auto_plan = evidence_payload.get("local_auto_batch_plan")
    capture_plan_sha = state.get("plan_sha256")
    single_page = isinstance(local_auto_plan, hooks.Mapping) and "single_page_confirmation" in local_auto_plan
    if local_auto_plan is not None:
        try:
            hooks.validate_local_auto_skill_batch_inputs(
                report=source_payload, build_context=evidence_payload.get("build_context", {}),
                batch_plan=local_auto_plan,
            )
        except (TypeError, KeyError, ValueError) as exc:
            raise hooks.TerminalSkillLifecycleError(invalid) from exc
        batch_plan = local_auto_plan
        if single_page:
            from core.skill_batch_purchase import build_skill_batch_plan, select_local_skill_action_ids
            original = build_skill_batch_plan(inventory=inventory_packet,
                selected_action_ids=select_local_skill_action_ids(inventory_packet), decision_source="local_auto",
                skill_relations={item["skill_id"]: item.get("relations", {}).get("lower", []) for item in inventory_packet["candidates"]})
            if original["plan_sha256"] != capture_plan_sha:
                raise hooks.TerminalSkillLifecycleError(invalid)
    dry_run = source_payload.get("planner_dry_run")
    if (
        source_payload.get("schema_version")
        != "uma.fresh_skill_acquisition_dry_run.v1"
        or not isinstance(verdict, hooks.Mapping)
        or verdict.get("parser_verdict") != "PARSER_READY"
        or verdict.get("planner_verdict") != "PLANNER_READY"
        or verdict.get("capture_binding_accepted") is not True
        or (local_auto_plan is None and source_payload.get("capture_binding") != state.get("capture_binding"))
        or (local_auto_plan is not None and inventory_packet.get("capture_binding") != state.get("capture_binding"))
        or not isinstance(inventory_packet, hooks.Mapping)
        or inventory_packet.get("packet_sha256") != state.get("inventory_sha256")
        or not isinstance(batch_plan, hooks.Mapping)
        or (not single_page and batch_plan.get("plan_sha256") != capture_plan_sha)
        or batch_plan.get("inventory_packet_sha256") != state.get("inventory_sha256")
        or not isinstance(dry_run, hooks.Mapping)
        or dry_run.get("executed") is not True
        or dry_run.get("status") != "ok"
        or dry_run.get("trigger") != "final_build"
        or dry_run.get("risk_flags") != []
        or dry_run.get("resource_checks") != hooks._SAFE_RESOURCE_CHECKS
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    selected = batch_plan.get("selected_action_ids")
    if not isinstance(selected, list) or not selected or any(not isinstance(item, str) or not item for item in selected) or len(selected) != len(set(selected)):
        raise hooks.TerminalSkillLifecycleError(invalid)
    source_sha = hooks._sha256_file(source)
    promotion = purchase_plan.get("execution_promotion")
    purchases = purchase_plan.get("purchases")
    policy = purchase_plan.get("policy")
    input_data = purchase_plan.get("input")
    if (
        purchase_plan.get("schema_version") != "uma.skill_purchase_plan.v1"
        or purchase_plan.get("mode") != "live"
        or purchase_plan.get("execution_allowed") is not True
        or not isinstance(policy, hooks.Mapping)
        or policy.get("currency_scope") != "skill_points_only"
        or policy.get("allow_fallback_skill") is not False
        or policy.get("allow_partial_confirmation") is not False
        or policy.get("dangerous_resource_flags") != []
        or not isinstance(input_data, hooks.Mapping)
        or input_data.get("source_report_sha256") != source_sha
        or not isinstance(promotion, hooks.Mapping)
        or not isinstance(purchases, list)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    if local_auto_plan is not None and (
        promotion.get("decision_source") != "local_auto"
        or promotion.get("inventory_packet_sha256") != state.get("inventory_sha256")
        or promotion.get("batch_plan_sha256") != batch_plan.get("plan_sha256")
        or (single_page and promotion.get("confirmation_row_limit") != 5)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    plan_id = purchase_plan.get("plan_id")
    if (
        not isinstance(plan_id, str) or not plan_id
        or promotion.get("plan_id") != plan_id
        or promotion.get("session_id") != session_id
        or promotion.get("fresh_capture_id") != capture_batch_id
        or promotion.get("current_run_scope_only") is not True
        or promotion.get("planned_selection_count") != len(purchases)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    item_ids = [item.get("item_id") if isinstance(item, hooks.Mapping) else None for item in purchases]
    orders = [item.get("order") if isinstance(item, hooks.Mapping) else None for item in purchases]
    spends = [item.get("observed_final_cost") if isinstance(item, hooks.Mapping) else None for item in purchases]
    initial_points = input_data.get("current_skill_points")
    if (
        item_ids != selected
        or len(item_ids) != len(set(item_ids))
        or orders != list(range(1, len(purchases) + 1))
        or any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in spends)
        or not isinstance(initial_points, int)
        or isinstance(initial_points, bool)
        or purchase_plan.get("spent_skill_points") != sum(spends)
        or purchase_plan.get("expected_remaining_skill_points") != initial_points - sum(spends)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    selected_total = 0
    for purchase, spend in zip(purchases, spends, strict=True):
        if not isinstance(purchase, hooks.Mapping):
            raise hooks.TerminalSkillLifecycleError(invalid)
        selected_total += spend
        if (
            purchase.get("expected_selected_total_after") != selected_total
            or purchase.get("expected_skill_points_after") != initial_points - selected_total
        ):
            raise hooks.TerminalSkillLifecycleError(invalid)
    review_payload = hooks._load_strict_json(review, invalid_code=invalid)
    reviewed_rows = review_payload.get("reviewed_rows")
    if (
        review_payload.get("schema_version") != "uma.skill_purchase_current_run_review.v1"
        or review_payload.get("plan_id") != plan_id
        or not isinstance(review_payload.get("sample_id"), str)
        or not review_payload["sample_id"]
        or review_payload.get("sample_id") != input_data.get("sample_id")
        or review_payload.get("sample_id") != promotion.get("sample_id")
        or review_payload.get("session_id") != session_id
        or review_payload.get("capture_batch_id") != capture_batch_id
        or not isinstance(reviewed_rows, hooks.Mapping)
        or not set(item_ids).issubset({row.get("item_id") for row in reviewed_rows.values() if isinstance(row, hooks.Mapping)})
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    fingerprints = [
        purchase.get("source_row_fingerprint")
        if isinstance(purchase, hooks.Mapping)
        else None
        for purchase in purchases
    ]
    if (
        any(not isinstance(value, str) or not value for value in fingerprints)
        or len(fingerprints) != len(set(fingerprints))
        or set(reviewed_rows) != set(fingerprints)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    for purchase in purchases:
        _validate_reviewed_purchase(hooks, purchase, reviewed_rows, source_sha, invalid)
    evidence_payload = hooks._load_strict_json(evidence, invalid_code=invalid)
    if (
        evidence_payload.get("schema_version")
        != "uma.skill_purchase_promotion_evidence.v2"
        or evidence_payload.get("plan_id") != plan_id
        or evidence_payload.get("source_report_sha256") != source_sha
        or not isinstance(evidence_payload.get("economics"), hooks.Mapping)
        or evidence_payload["economics"].get("initial_skill_points") != initial_points
        or evidence_payload["economics"].get("spend") != purchase_plan["spent_skill_points"]
        or evidence_payload["economics"].get("expected_remaining") != purchase_plan["expected_remaining_skill_points"]
        or evidence_payload["economics"].get("cost_basis") != "observed_final"
        or evidence_payload.get("resource_checks") != hooks._SAFE_RESOURCE_CHECKS
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
    return {
        "purchase_plan_raw_sha256": hooks._promotion_input(inputs, "report_raw_sha256", code=invalid),
        "purchase_plan_path": hooks._promotion_input(inputs, "report_path", code=invalid),
        "review_raw_sha256": hooks._sha256_file(review),
        "review_path": hooks._relative(review, allowed_run_root),
        "plan_id": plan_id,
        "skill_session_id": session_id,
        "capture_batch_id": capture_batch_id,
        **({"capture_plan_sha256": capture_plan_sha, "plan_sha256": batch_plan["plan_sha256"]} if single_page else {}),
    }


def _validate_reviewed_purchase(
    hooks,
    purchase: object,
    reviewed_rows: Mapping[str, Any],
    source_sha: str,
    invalid: str,
) -> None:
    if not isinstance(purchase, hooks.Mapping):
        raise hooks.TerminalSkillLifecycleError(invalid)
    row = reviewed_rows[purchase["source_row_fingerprint"]]
    binding = purchase.get("purchase_binding")
    if (
        not isinstance(row, hooks.Mapping)
        or not isinstance(binding, hooks.Mapping)
        or row.get("item_id") != purchase.get("item_id")
        or row.get("source_report_sha256") != source_sha
        or purchase.get("source_report_sha256") != source_sha
        or row.get("purchase_binding_sha256")
        != purchase.get("purchase_binding_sha256")
        or row.get("source_binding") != binding.get("source_binding")
        or row.get("observed_final_cost")
        != purchase.get("observed_final_cost")
        or row.get("expected_selected_total")
        != purchase.get("expected_selected_total_after")
        or row.get("expected_remaining_skill_points")
        != purchase.get("expected_skill_points_after")
        or binding.get("item_id") != purchase.get("item_id")
        or binding.get("source_row_fingerprint")
        != purchase.get("source_row_fingerprint")
        or binding.get("source_report_sha256") != source_sha
        or binding.get("observed_final_cost")
        != purchase.get("observed_final_cost")
        or binding.get("expected_selected_total_after")
        != purchase.get("expected_selected_total_after")
        or binding.get("expected_skill_points_after")
        != purchase.get("expected_skill_points_after")
        or purchase.get("purchase_binding_sha256")
        != hooks._producer_canonical_sha(binding)
    ):
        raise hooks.TerminalSkillLifecycleError(invalid)
