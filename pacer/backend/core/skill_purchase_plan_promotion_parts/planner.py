"""Validate the planner observation, order its purchases and compose the plan."""
from __future__ import annotations

from typing import Any, Mapping

from .purchase_rows import PlannerInputs, PurchaseReview


def _promote_planner_final_skill_plan(
    hooks,
    *,
    report: Mapping[str, Any],
    build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any],
    source_report_sha256: str,
    session_id: str,
    capture_batch_id: str,
    local_auto_batch: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Promote every safe planner purchase with per-row current-run bindings.

    This generic path deliberately supports only normal-rarity rows for which
    the planner emitted verified type/rarity metadata.  The APK database is
    identity corroboration only; its opaque ``type`` value is never converted
    into planner semantics.
    """
    inputs = _validate_planner_inputs(
        hooks, report, build_context, external_skill_db, source_report_sha256,
        session_id, capture_batch_id, local_auto_batch,
    )
    review = PurchaseReview()
    for order, purchase in enumerate(inputs.planned, start=1):
        review.add_purchase(
            hooks, inputs, order, purchase, external_skill_db, source_report_sha256,
        )
    return _assemble_plan(
        hooks, inputs, review, build_context, source_report_sha256,
        session_id, capture_batch_id, local_auto_batch,
    )


def _validate_planner_inputs(
    hooks, report, build_context, external_skill_db, source_report_sha256,
    session_id, capture_batch_id, local_auto_batch,
) -> PlannerInputs:
    hooks._require_mapping(report, "report")
    hooks._require_mapping(build_context, "build_context")
    hooks._require_mapping(external_skill_db, "external_skill_db")
    if not isinstance(source_report_sha256, str) or not hooks.re.fullmatch(
        r"[0-9a-f]{64}", source_report_sha256
    ):
        raise ValueError("source_report_sha256_invalid")
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id_missing")
    if not isinstance(capture_batch_id, str) or not capture_batch_id:
        raise ValueError("capture_batch_id_missing")

    race_profile = hooks._required_mapping(build_context, "race_profile")
    report_inventory = report.get("inventory_packet")
    if local_auto_batch is None:
        if isinstance(report_inventory, hooks.Mapping):
            if report_inventory.get("build_context") != dict(build_context):
                raise ValueError("build_context_inventory_mismatch")
            if build_context.get("target_mode") not in {"parent", "race"}:
                raise ValueError("target_mode_mismatch")
        elif build_context.get("target_mode") != "parent":
            raise ValueError("target_mode_mismatch")
        if not isinstance(report_inventory, hooks.Mapping) and race_profile.get("distance_type") != "middle":
            raise ValueError("build_distance_mismatch")
        if not isinstance(report_inventory, hooks.Mapping) and race_profile.get("style") != "betweener":
            raise ValueError("build_style_mismatch")
        if not isinstance(race_profile.get("distance_type"), str) or not race_profile["distance_type"]:
            raise ValueError("build_distance_mismatch")
        if not isinstance(race_profile.get("style"), str) or not race_profile["style"]:
            raise ValueError("build_style_mismatch")

    verdict = hooks._required_mapping(report, "verdict")
    if verdict.get("parser_verdict") != "PARSER_READY":
        raise ValueError("parser_not_ready")
    if verdict.get("planner_verdict") != "PLANNER_READY":
        raise ValueError("planner_not_ready")
    if verdict.get("capture_binding_accepted") is not True:
        raise ValueError("capture_binding_not_accepted")
    if report.get("build_context_provided") is not True:
        raise ValueError("build_context_not_provided")

    observation = hooks._required_mapping(report, "planner_observation")
    initial_points = observation.get("current_skill_pt")
    if not hooks._is_positive_int(initial_points):
        raise ValueError("planner_skill_points_invalid")
    if verdict.get("current_skill_points") != initial_points:
        raise ValueError("verdict_skill_points_mismatch")
    if observation.get("pricing_contract") != (
        "display_cost_is_observed_final; do_not_apply_hint_discount_again"
    ):
        raise ValueError("pricing_contract_mismatch")
    candidates = observation.get("available_skills")
    if not isinstance(candidates, list):
        raise ValueError("available_skills_invalid")

    parser_manifest = hooks._required_mapping(report, "parser_manifest")
    if parser_manifest.get("current_skill_points") != initial_points:
        raise ValueError("parser_skill_points_mismatch")
    parser_rows = parser_manifest.get("skills")
    if not isinstance(parser_rows, list):
        raise ValueError("parser_skills_invalid")

    dry_run = hooks._required_mapping(report, "planner_dry_run")
    dry_run_warnings = dry_run.get("warnings")
    allow_race_unmet_partial = (
        dry_run.get("status") == "partial"
        and build_context.get("target_mode") == "race"
        and dry_run.get("optimizer_status") == "ok"
        and dry_run.get("risk_flags") == []
        and isinstance(dry_run_warnings, list)
        and set(dry_run_warnings) <= {"unmet_required_skills"}
        and bool(dry_run.get("purchases"))
    )
    if dry_run.get("executed") is not True or (
        dry_run.get("status") != "ok" and not allow_race_unmet_partial
    ):
        raise ValueError("planner_dry_run_not_ready")
    if dry_run.get("target_mode") != build_context.get("target_mode"):
        raise ValueError("planner_target_mode_mismatch")
    if dry_run.get("trigger") != "final_build":
        raise ValueError("planner_trigger_mismatch")
    if dry_run.get("risk_flags") != []:
        raise ValueError("planner_risk_flags_present")
    hooks._validate_resource_checks(hooks._required_mapping(dry_run, "resource_checks"))
    planned = dry_run.get("purchases")
    if not isinstance(planned, list) or not planned:
        raise ValueError("planner_purchases_missing")
    if not all(isinstance(item, hooks.Mapping) for item in planned):
        raise ValueError("planner_purchase_invalid")
    if local_auto_batch is not None:
        original_spend = sum(item.get("final_cost", 0) for item in planned)
        if (dry_run.get("spent_skill_pt") != original_spend
                or dry_run.get("remaining_skill_pt") != initial_points - original_spend):
            raise ValueError("planner_spend_mismatch")
        selected = set(local_auto_batch["selected_action_ids"])
        planned = [item for item in planned if item.get("skill_id") in selected]
        if len(planned) != len(selected):
            raise ValueError("local_auto_planner_purchase_missing")

    batch_plan = local_auto_batch if local_auto_batch is not None else report.get("batch_plan")

    def execution_order_key(purchase: Mapping[str, Any]) -> tuple[int, int, str]:
        item_id = hooks._required_nonempty_string(purchase, "skill_id")
        candidate = hooks._select_unique_planner_candidate(candidates, item_id)
        source, _row = hooks._select_complete_source_row(
            candidate, parser_rows, item_id, planned_source=hooks._batch_plan_source(batch_plan, item_id)
        )
        return (source["page_index"], source["row_index"], item_id)

    # Planner score order is not the live execution order.  The live batch
    # scrolls monotonically down the skill list, so every cumulative Pt
    # binding must be generated in source-page order as well.
    planned = sorted(planned, key=execution_order_key)
    return PlannerInputs(initial_points, dry_run, candidates, parser_rows, batch_plan, planned)


def _assemble_plan(
    hooks, inputs, review, build_context, source_report_sha256,
    session_id, capture_batch_id, local_auto_batch,
):
    initial_points = inputs.initial_points
    dry_run = inputs.dry_run
    selected_total = review.selected_total
    live_purchases = review.live_purchases
    reviewed_rows = review.reviewed_rows
    expected_spend = dry_run.get("spent_skill_pt") if local_auto_batch is None else local_auto_batch["spent_skill_points"]
    expected_remaining = dry_run.get("remaining_skill_pt") if local_auto_batch is None else local_auto_batch["expected_remaining_skill_points"]
    if expected_spend != selected_total:
        raise ValueError("planner_spend_mismatch")
    if expected_remaining != int(initial_points) - selected_total:
        raise ValueError("planner_remaining_mismatch")

    sample_id = f"current-final-skills-{source_report_sha256[:16]}"
    plan_seed = {
        "sample_id": sample_id,
        "source_report_sha256": source_report_sha256,
        "session_id": session_id,
        "capture_batch_id": capture_batch_id,
        "purchases": [
            (item["item_id"], item["observed_final_cost"])
            for item in live_purchases
        ],
    }
    plan_id = "u1-final-skills-" + hooks._canonical_sha(plan_seed)[:20]
    count = len(live_purchases)
    if count > 1:
        multi_skill_gate = "real_multi_skill_confirmation_and_success_fixture_missing"
    elif not review.all_names_live_bindable:
        multi_skill_gate = "direct_name_observation_missing"
    else:
        multi_skill_gate = "single_skill_fixture_supported"
    capture_sources = [
        review["source_binding"] for review in reviewed_rows.values()
    ]
    capture_same_frame = (
        len(
            {
                (source["source_page"], source["page_index"])
                for source in capture_sources
            }
        )
        == 1
    )
    capture_bboxes_non_overlapping = all(
        not hooks._bboxes_overlap(left["row_bbox"], right["row_bbox"])
        for index, left in enumerate(capture_sources)
        for right in capture_sources[index + 1 :]
    )
    capture_allowed = (
        count == 2
        and review.all_names_directly_observed
        and capture_same_frame
        and capture_bboxes_non_overlapping
    )
    if count != 2:
        capture_gate_reason = "capture_requires_exactly_two_skills"
    elif not review.all_names_directly_observed:
        capture_gate_reason = "direct_name_observation_missing"
    elif not capture_same_frame:
        capture_gate_reason = "planned_rows_not_same_frame"
    elif not capture_bboxes_non_overlapping:
        capture_gate_reason = "planned_row_bboxes_overlap"
    else:
        capture_gate_reason = "same_frame_two_skill_capture_ready"
    plan = {
        "schema_version": "uma.skill_purchase_plan.v1",
        "mode": "live",
        "execution_allowed": (count == 1 or local_auto_batch is not None) and review.all_names_live_bindable,
        "confirmation_fixture_capture": {
            "allowed": capture_allowed,
            "gate_reason": capture_gate_reason,
            "stage": "multi_confirmation_capture_probe",
            "action_id": "skill_purchase.capture_multi_confirmation",
            "required_purchase_count": count,
            "visibility_scope": "single_fresh_frame_only",
            "terminal_state": "confirmation_dialog_screenshot_before_final_confirm",
            "final_confirmation_allowed": False,
            "terminal_handoff_required": True,
            "source_report_sha256": source_report_sha256,
            "purchase_binding_sha256": [
                purchase["purchase_binding_sha256"]
                for purchase in live_purchases
            ],
        },
        "multi_skill_live_gate": multi_skill_gate,
        "plan_id": plan_id,
        "input": {
            "sample_id": sample_id,
            "current_skill_points": int(initial_points),
            "source_report_sha256": source_report_sha256,
        },
        "policy": {
            "currency_scope": "skill_points_only",
            "allow_fallback_skill": False,
            "allow_partial_confirmation": False,
            "dangerous_resource_flags": [],
        },
        "preflight_must_satisfy_ocr": {
            "page_kind": "skill_acquisition",
            "current_skill_points": int(initial_points),
            "current_skill_points_confidence_min": 0.95,
            "planned_selection_count": count,
        },
        "purchases": live_purchases,
        "spent_skill_points": selected_total,
        "expected_remaining_skill_points": int(initial_points) - selected_total,
        "execution_promotion": {
            "promoted_by": "U1",
            "plan_id": plan_id,
            "sample_id": sample_id,
            "session_id": session_id,
            "fresh_capture_id": capture_batch_id,
            "current_skill_points": int(initial_points),
            "planned_selection_count": count,
            "current_run_scope_only": True,
        },
    }
    review_packet = {
        "schema_version": "uma.skill_purchase_current_run_review.v1",
        "plan_id": plan_id,
        "sample_id": sample_id,
        "session_id": session_id,
        "capture_batch_id": capture_batch_id,
        "reviewed_rows": reviewed_rows,
    }
    evidence = {
        "schema_version": "uma.skill_purchase_promotion_evidence.v2",
        "plan_id": plan_id,
        "source_report_sha256": source_report_sha256,
        "build_context": hooks.deepcopy(build_context),
        "external_corroboration": review.corroborations,
        "economics": {
            "initial_skill_points": int(initial_points),
            "spend": selected_total,
            "expected_remaining": int(initial_points) - selected_total,
            "cost_basis": "observed_final",
        },
        "resource_checks": {
            "uses_skill_points_only": True,
            "uses_carrots": False,
            "uses_clocks": False,
            "uses_paid_currency": False,
        },
    }
    if local_auto_batch is not None:
        if [item["item_id"] for item in live_purchases] != local_auto_batch["selected_action_ids"]:
            raise ValueError("local_auto_execution_order_mismatch")
        evidence["local_auto_batch_plan"] = hooks.deepcopy(local_auto_batch)
        plan["execution_promotion"].update({
            "decision_source": "local_auto",
            "inventory_packet_sha256": local_auto_batch["inventory_packet_sha256"],
            "batch_plan_sha256": local_auto_batch["plan_sha256"],
        })
        if "single_page_confirmation" in local_auto_batch:
            plan["execution_promotion"]["confirmation_row_limit"] = 5
    return {"plan": plan, "review": review_packet, "evidence": evidence}
