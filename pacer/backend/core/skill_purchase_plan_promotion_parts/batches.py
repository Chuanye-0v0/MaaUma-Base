"""Rebuild and validate source-bound advisor and local purchase batches."""
from __future__ import annotations

from typing import Any, Mapping


def promote_planner_final_skill_plan(
    hooks,
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any], source_report_sha256: str,
    session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    return hooks._promote_planner_final_skill_plan(
        report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id,
    )


def promote_local_auto_skill_batch_plan(
    hooks,
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any], external_skill_db: Mapping[str, Any],
    source_report_sha256: str, session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    """Promote the exact existing local-auto set, without inventing a build."""
    hooks.validate_local_auto_skill_batch_inputs(report=report, build_context=build_context, batch_plan=batch_plan)
    return hooks._promote_planner_final_skill_plan(
        report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id, local_auto_batch=batch_plan,
    )


def promote_advisor_skill_batch_plan(
    hooks,
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any], advisor_response: Mapping[str, Any],
    external_skill_db: Mapping[str, Any], source_report_sha256: str,
    session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    """Promote only SHA-bound advisor actions already allowed by this inventory."""
    inventory = hooks._required_mapping(report, "inventory_packet")
    actions = hooks.project_ai_skill_actions(inventory, advisor_response)
    rebuilt = hooks.build_skill_batch_plan(
        inventory=inventory, selected_action_ids=actions,
        decision_source="ai_advisor",
    )
    if rebuilt != batch_plan:
        raise ValueError("advisor_batch_plan_mismatch")
    promoted = hooks._promote_planner_final_skill_plan(
        report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id, local_auto_batch=batch_plan,
    )
    promoted["plan"]["execution_promotion"].update(
        decision_source="ai_advisor", advisor_response=hooks.deepcopy(advisor_response),
    )
    promoted["evidence"]["advisor_batch_plan"] = promoted["evidence"].pop(
        "local_auto_batch_plan"
    )
    return promoted


def _source_auto_included_rows(
    hooks,
    report: Mapping[str, Any], candidate: Mapping[str, Any],
    *, legacy_source_policy: bool = False, source_policy: str = "live_name_bound_v3",
) -> list[dict[str, Any]]:
    """Use the existing trusted lower map and complete current source rows."""
    from core.skill_purchase_dialog import (
        _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS, _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V1,
        _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V2,
    )

    skill_id = candidate["skill_id"]
    if legacy_source_policy:
        lower_map = _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V1
    elif source_policy == "live_name_bound_v2":
        lower_map = _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V2
    elif source_policy == "live_name_bound_v3":
        lower_map = _ALLOWED_AUTO_INCLUDED_LOWER_SKILLS
    else:
        raise ValueError("single_page_source_policy_invalid")
    lower = lower_map.get(skill_id)
    if candidate.get("rarity") == "gold" and lower is None:
        raise ValueError("gold_lower_relation_unverified")
    if lower is None:
        if candidate.get("rarity") != "normal":
            raise ValueError("confirmation_rarity_unverified")
        return []
    if lower in report["inventory_packet"].get("owned_skill_ids", []):
        return []
    if skill_id in {"cn:耳边风", "cn:曲线行家"}:
        # These CN mappings are verified only for an already-owned lower skill.
        raise ValueError("cn_gold_lower_not_owned")
    observed_candidate = hooks._select_unique_planner_candidate(report["planner_observation"]["available_skills"], lower)
    hooks._validate_identity_binding(observed_candidate.get("identity_binding", {}), lower)
    _, observed = hooks._select_complete_source_row(observed_candidate, report["parser_manifest"]["skills"], lower)
    row = {"item_id": lower, "name": observed.get("name"),
           "description": observed.get("description"), "kind": "auto_included_lower", "parent_item_id": skill_id}
    # The full planned+lower list is validated by the existing closure builder.
    if not isinstance(row["name"], str) or not row["name"] or not isinstance(row["description"], str) or not row["description"]:
        raise ValueError("gold_lower_source_incomplete")
    return [row]


def build_single_page_local_auto_skill_batch(hooks, *, report: Mapping[str, Any]) -> dict[str, Any]:
    """Replan one <=5-row batch from this captured subset, not an all-skills claim."""
    return hooks._build_single_page_local_auto_skill_batch(report=report, source_policy="live_name_bound_v3")


def _build_single_page_local_auto_skill_batch(
    hooks,
    *, report: Mapping[str, Any], source_policy: str | None,
) -> dict[str, Any]:
    legacy_source_policy = source_policy is None
    inventory = hooks._required_mapping(report, "inventory_packet")
    row_costs, unconfirmable = {}, {}
    for candidate in inventory["candidates"]:
        skill_id = candidate["skill_id"]
        try:
            cost = 1 + len(hooks._source_auto_included_rows(report, candidate, legacy_source_policy=legacy_source_policy,
                source_policy=source_policy or "live_name_bound_v3"))
            if not legacy_source_policy:
                observed = hooks._select_unique_planner_candidate(report["planner_observation"]["available_skills"], skill_id)
                _, row = hooks._select_complete_source_row(observed, report["parser_manifest"]["skills"], skill_id)
                if hooks._live_name_binding_source(observed["identity_binding"], row) == "strong_identity_binding_fallback":
                    raise ValueError("live_name_binding_unverified")
            row_costs[skill_id] = cost
        except ValueError as exc:
            unconfirmable[skill_id] = str(exc)
    return hooks.build_skill_batch_plan(
        inventory=inventory,
        selected_action_ids=hooks.select_local_skill_action_ids(inventory, confirmation_row_costs=row_costs),
        decision_source="local_auto",
        skill_relations={item["skill_id"]: item.get("relations", {}).get("lower", []) for item in inventory["candidates"]},
        single_page_confirmation={"max_rows": 5, "row_costs": row_costs, "unconfirmable_actions": unconfirmable,
            **({} if legacy_source_policy else {"source_policy": source_policy})},
    )


def validate_local_auto_skill_batch_inputs(
    hooks,
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any],
) -> None:
    """Replay the existing inventory/local selector contract without actions."""
    inventory = hooks._required_mapping(report, "inventory_packet")
    profile = hooks._required_mapping(build_context, "race_profile")
    if (
        not isinstance(build_context.get("target_mode"), str)
        or build_context["target_mode"] in {"", "unknown"}
        or any(not isinstance(profile.get(key), str) or profile[key] in {"", "unknown"}
               for key in ("distance_type", "style"))
        or inventory.get("build_context") != build_context
    ):
        raise ValueError("local_auto_build_context_mismatch")
    binding = hooks._required_mapping(report, "capture_binding")
    inventory_binding = hooks._required_mapping(inventory, "capture_binding")
    if any(binding.get(key) != value for key, value in inventory_binding.items()):
        raise ValueError("local_auto_capture_binding_mismatch")
    rebuilt_inventory = hooks.build_skill_inventory_packet(
        capture_binding={**binding, "schema_version": "uma.skill_capture_binding.v1"},
        planner_observation=hooks._required_mapping(report, "planner_observation"),
        planner_plan=hooks._required_mapping(report, "planner_dry_run"),
        build_context=build_context,
    )
    if rebuilt_inventory != inventory:
        raise ValueError("local_auto_inventory_source_mismatch")
    valid, reason = hooks.validate_skill_batch_plan(batch_plan, inventory)
    if not valid:
        raise ValueError(f"local_auto_batch_invalid:{reason}")
    rebuilt = hooks._build_single_page_local_auto_skill_batch(report=report,
        source_policy=batch_plan["single_page_confirmation"].get("source_policy")
    ) if "single_page_confirmation" in batch_plan else hooks.build_skill_batch_plan(
        inventory=inventory, selected_action_ids=hooks.select_local_skill_action_ids(inventory),
        decision_source="local_auto",
        skill_relations={item["skill_id"]: item.get("relations", {}).get("lower", [])
                         for item in inventory["candidates"]},
    )
    if rebuilt != batch_plan:
        raise ValueError("local_auto_selection_mismatch")
    if not 2 <= len(batch_plan["selected_action_ids"]) <= 6:
        raise ValueError("local_auto_batch_supported_count_2_to_6_required")
