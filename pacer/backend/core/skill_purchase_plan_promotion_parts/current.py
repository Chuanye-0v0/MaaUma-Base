"""Promote the single reviewed tempo-up row for the current run."""
from __future__ import annotations

from typing import Any, Mapping


def promote_current_final_skill_plan(
    hooks,
    *,
    report: Mapping[str, Any],
    build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any],
    source_report_sha256: str,
    session_id: str,
    capture_batch_id: str,
) -> dict[str, Any]:
    """Return one fail-closed current-run plan plus reviewed-row binding."""

    hooks._require_mapping(report, "report")
    hooks._require_mapping(build_context, "build_context")
    hooks._require_mapping(external_skill_db, "external_skill_db")
    if not hooks.re.fullmatch(r"[0-9a-f]{64}", source_report_sha256):
        raise ValueError("source_report_sha256_invalid")
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id_missing")
    if not isinstance(capture_batch_id, str) or not capture_batch_id:
        raise ValueError("capture_batch_id_missing")

    race_profile = hooks._required_mapping(build_context, "race_profile")
    if build_context.get("target_mode") != "parent":
        raise ValueError("target_mode_mismatch")
    if race_profile.get("distance_type") != "middle":
        raise ValueError("build_distance_mismatch")
    if race_profile.get("style") != "betweener":
        raise ValueError("build_style_mismatch")

    verdict = hooks._required_mapping(report, "verdict")
    if verdict.get("parser_verdict") != "PARSER_READY":
        raise ValueError("parser_not_ready")
    if verdict.get("planner_verdict") != "PLANNER_READY":
        raise ValueError("planner_not_ready")
    if verdict.get("capture_binding_accepted") is not True:
        raise ValueError("capture_binding_not_accepted")

    corroboration, fingerprint, name_confidence = _review_current_target(hooks, report, external_skill_db)

    sample_id = f"current-final-skill-{source_report_sha256[:16]}"
    plan_seed = {
        "sample_id": sample_id,
        "source_report_sha256": source_report_sha256,
        "session_id": session_id,
        "capture_batch_id": capture_batch_id,
        "item_id": hooks.TARGET_SKILL_ID,
        "cost": hooks.TARGET_COST,
    }
    plan_id = "u1-final-skill-" + hooks._canonical_sha(plan_seed)[:20]
    must_satisfy_ocr = {
        "page_kind": "skill_acquisition",
        "screen_kind": "skill_acquisition",
        "row_complete": True,
        "name_resolution_status": "auto_confirmed",
        "name_resolution_confidence_min": hooks.MIN_IDENTITY_CONFIDENCE,
        "observed_name": hooks.TARGET_NAME,
        "observed_final_cost": hooks.TARGET_COST,
        "cost_confidence_min": 0.90,
        "hint_level": None,
        "discount_percent": 30,
        "hint_confidence_min": 0.0,
        "plus_available": True,
        "skill_type": "speed",
        "rarity_or_icon_type": "normal",
    }
    purchase = {
        "order": 1,
        "item_id": hooks.TARGET_SKILL_ID,
        "name": hooks.TARGET_NAME,
        "type": "speed",
        "rarity": "normal",
        "observed_final_cost": hooks.TARGET_COST,
        "expected_skill_points_after": hooks.EXPECTED_REMAINING,
        "expected_selected_total_after": hooks.TARGET_COST,
        "hint": {"level": None, "discount_percent": 30},
        "must_satisfy_ocr": must_satisfy_ocr,
        "source_report_sha256": source_report_sha256,
        "source_row_fingerprint": fingerprint,
        "current_run_scope_only": True,
    }
    plan = {
        "schema_version": "uma.skill_purchase_plan.v1",
        "mode": "live",
        "execution_allowed": True,
        "plan_id": plan_id,
        "input": {
            "sample_id": sample_id,
            "current_skill_points": hooks.INITIAL_SKILL_POINTS,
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
            "current_skill_points": hooks.INITIAL_SKILL_POINTS,
            "current_skill_points_confidence_min": 0.95,
            "planned_selection_count": 1,
        },
        "purchases": [purchase],
        "spent_skill_points": hooks.TARGET_COST,
        "expected_remaining_skill_points": hooks.EXPECTED_REMAINING,
        "execution_promotion": {
            "promoted_by": "U1",
            "plan_id": plan_id,
            "sample_id": sample_id,
            "session_id": session_id,
            "fresh_capture_id": capture_batch_id,
            "current_skill_points": hooks.INITIAL_SKILL_POINTS,
            "planned_selection_count": 1,
            "current_run_scope_only": True,
        },
    }
    review = {
        "schema_version": "uma.skill_purchase_current_run_review.v1",
        "plan_id": plan_id,
        "sample_id": sample_id,
        "session_id": session_id,
        "capture_batch_id": capture_batch_id,
        "reviewed_rows": {
            fingerprint: {
                "item_id": hooks.TARGET_SKILL_ID,
                "observed_name": hooks.TARGET_NAME,
                "name_resolution_confidence": float(name_confidence),
                "rarity_or_icon_type": "normal",
                "skill_type": "speed",
                "hint_level": None,
                "discount_percent": 30,
                "hint_confidence": 0.0,
                "observed_final_cost": hooks.TARGET_COST,
                "required_description_token": "中距离",
                "expected_initial_skill_points": hooks.INITIAL_SKILL_POINTS,
                "expected_remaining_skill_points": hooks.EXPECTED_REMAINING,
                "expected_selected_total": hooks.TARGET_COST,
                "current_run_scope_only": True,
                "source_report_sha256": source_report_sha256,
            }
        },
    }
    evidence = {
        "schema_version": "uma.skill_purchase_promotion_evidence.v1",
        "plan_id": plan_id,
        "source_report_sha256": source_report_sha256,
        "build_context": hooks.deepcopy(build_context),
        "external_corroboration": {
            "name": corroboration["name"],
            "rare": corroboration["rare"],
            "db_id": corroboration["db_id"],
            "icon_id": corroboration["icon_id"],
            "type": corroboration.get("type"),
            "authority": "corroborating_only",
        },
        "economics": {
            "initial_skill_points": hooks.INITIAL_SKILL_POINTS,
            "spend": hooks.TARGET_COST,
            "expected_remaining": hooks.EXPECTED_REMAINING,
            "cost_basis": "observed_final",
        },
        "resource_checks": {
            "uses_skill_points_only": True,
            "uses_carrots": False,
            "uses_clocks": False,
            "uses_paid_currency": False,
        },
    }
    return {"plan": plan, "review": review, "evidence": evidence}


def _review_current_target(hooks, report, external_skill_db):
    observation = hooks._required_mapping(report, "planner_observation")
    if observation.get("current_skill_pt") != hooks.INITIAL_SKILL_POINTS:
        raise ValueError("planner_skill_points_mismatch")
    if observation.get("pricing_contract") != (
        "display_cost_is_observed_final; do_not_apply_hint_discount_again"
    ):
        raise ValueError("pricing_contract_mismatch")
    candidates = observation.get("available_skills")
    if not isinstance(candidates, list):
        raise ValueError("available_skills_invalid")
    target_candidates = [
        item
        for item in candidates
        if isinstance(item, hooks.Mapping) and item.get("skill_id") == hooks.TARGET_SKILL_ID
    ]
    if len(target_candidates) != 1 or len(candidates) != 1:
        raise ValueError("target_candidate_not_unique")
    candidate = target_candidates[0]
    if candidate.get("display_cost") != hooks.TARGET_COST:
        raise ValueError("target_cost_mismatch")
    if candidate.get("cost_basis") != "observed_final":
        raise ValueError("target_cost_basis_mismatch")
    confidence = candidate.get("recognition_confidence")
    if not hooks._confidence_at_least(confidence, hooks.MIN_IDENTITY_CONFIDENCE):
        raise ValueError("target_identity_confidence_low")
    if candidate.get("observed_hint_level") is not None:
        raise ValueError("target_hint_level_must_remain_unknown")
    if candidate.get("observed_discount_percent") != 30:
        raise ValueError("target_discount_mismatch")
    candidate_source = hooks._unique_source(candidate)

    parser_manifest = hooks._required_mapping(report, "parser_manifest")
    if parser_manifest.get("current_skill_points") != hooks.INITIAL_SKILL_POINTS:
        raise ValueError("parser_skill_points_mismatch")
    parser_skills = parser_manifest.get("skills")
    if not isinstance(parser_skills, list):
        raise ValueError("parser_skills_invalid")
    matched_rows = [
        skill
        for skill in parser_skills
        if isinstance(skill, hooks.Mapping)
        and hooks._has_matching_unique_source(skill, candidate_source)
    ]
    if len(matched_rows) != 1:
        raise ValueError("parser_row_not_unique")
    row = matched_rows[0]
    hooks._validate_target_row(row)

    corroboration = hooks._find_corroboration(external_skill_db)
    fingerprint = row.get("row_fingerprint")
    if not isinstance(fingerprint, str) or not fingerprint:
        raise ValueError("row_fingerprint_missing")
    name_confidence = row.get("confidence")
    if not hooks._confidence_at_least(name_confidence, hooks.MIN_IDENTITY_CONFIDENCE):
        raise ValueError("row_identity_confidence_low")
    field_confidence = hooks._required_mapping(row, "field_confidence")
    if not hooks._confidence_at_least(field_confidence.get("cost"), 0.90):
        raise ValueError("row_cost_confidence_low")
    return corroboration, fingerprint, name_confidence
