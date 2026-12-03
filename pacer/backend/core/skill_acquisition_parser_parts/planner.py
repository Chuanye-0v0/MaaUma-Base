"""Project a parsed manifest into a skill planner observation."""
from __future__ import annotations

from typing import Any


def _has_current_run_multi_evidence_binding(
    skill: dict[str, Any], resolution: Any
) -> bool:
    if not isinstance(resolution, dict):
        return False
    candidates = resolution.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return False
    top = candidates[0]
    if not isinstance(top, dict) or top.get("skill_id") != skill.get("skill_id"):
        return False
    evidence = top.get("evidence")
    contract = top.get("current_run_contract")
    if not isinstance(evidence, dict) or not isinstance(contract, dict):
        return False
    return (
        resolution.get("status") == "auto_confirmed"
        and resolution.get("binding_policy") == "current_run_multi_evidence"
        and float(resolution.get("confidence", 0.0) or 0.0) >= 0.70
        and int(resolution.get("evidence_dimensions", 0) or 0) >= 3
        and not resolution.get("unknown_reason")
        and not top.get("hard_conflicts")
        and evidence.get("cost") == 1.0
        and evidence.get("rarity") == 1.0
        and evidence.get("icon_color") == 1.0
        and contract.get("version") == "current_run_multi_evidence.v1"
        and isinstance(contract.get("local_db_id"), str)
        and contract["local_db_id"].isdigit()
        and contract.get("identity_status")
        in {"manual_verified", "exact_local_db_id_join"}
        and contract.get("metadata_status")
        in {"manual_verified", "external_cross_checked"}
        and (
            contract.get("description_anchor_exact") is True
            or contract.get("name_score_threshold_met") is True
        )
        and "row_partially_visible" not in set(skill.get("unknown_reason") or [])
    )


def build_skill_planner_observation(
    facade,
    manifest: dict[str, Any],
    *,
    name_to_skill_id: dict[str, str],
    min_confidence: float = 0.75,
) -> dict[str, Any]:
    available_skills: list[dict[str, Any]] = []
    owned_skills: list[str] = []
    observed_hint_levels: dict[str, int] = {}
    skipped: list[dict[str, Any]] = []
    for skill in manifest.get("skills", []):
        name = skill.get("name")
        evidence = skill.get("source_evidence", [])
        if not name:
            skipped.append({"name": None, "reason": "name_unknown", "source_evidence": evidence})
            continue
        resolution = skill.get("name_resolution")
        if (
            skill.get("acquired") is True
            and skill.get("skill_id")
            and isinstance(resolution, dict)
            and resolution.get("status") == "auto_confirmed"
        ):
            skill_id = str(skill["skill_id"])
        else:
            skill_id = name_to_skill_id.get(str(name))
        if not skill_id:
            skipped.append(
                {"name": name, "reason": "skill_id_unmapped", "source_evidence": evidence}
            )
            continue
        field_confidence = dict(skill.get("field_confidence", {}))
        name_confidence = float(field_confidence.get("name", 0.0) or 0.0)
        strong_resolution = (
            isinstance(resolution, dict)
            and resolution.get("status") == "auto_confirmed"
            and float(resolution.get("confidence", 0.0) or 0.0) >= min_confidence
            and float(resolution.get("margin", 0.0) or 0.0) >= 0.10
            and int(resolution.get("evidence_dimensions", 0) or 0) >= 3
        )
        current_run_resolution = facade._has_current_run_multi_evidence_binding(
            skill, resolution
        )
        acquired_twin_resolution = (
            skill.get("acquired") is True
            and isinstance(resolution, dict)
            and resolution.get("status") == "auto_confirmed"
            and resolution.get("binding_policy") == "acquired_unique_twin"
            and float(resolution.get("confidence", 0.0) or 0.0) >= min_confidence
        )
        trusted_resolution = (
            strong_resolution or current_run_resolution or acquired_twin_resolution
        )
        if not trusted_resolution and name_confidence < min_confidence:
            skipped.append(
                {
                    "name": name,
                    "skill_id": skill_id,
                    "reason": "name_confidence_low",
                    "source_evidence": evidence,
                }
            )
            continue
        if "row_partially_visible" in skill.get("unknown_reason", []):
            skipped.append(
                {
                    "name": name,
                    "skill_id": skill_id,
                    "reason": "partial_row_not_planner_safe",
                    "source_evidence": evidence,
                }
            )
            continue
        if trusted_resolution:
            structure_confidence = float(
                field_confidence.get("structure", 1.0) or 0.0
            )
            cost_confidence = float(field_confidence.get("cost", 0.0) or 0.0)
            confidence = min(structure_confidence, cost_confidence)
            if not current_run_resolution:
                confidence = min(float(resolution["confidence"]), confidence)
        else:
            confidence = float(skill.get("confidence", 0.0))
        if confidence < min_confidence:
            skipped.append(
                {
                    "name": name,
                    "skill_id": skill_id,
                    "reason": "recognition_confidence_low",
                    "source_evidence": evidence,
                }
            )
            continue
        if skill.get("acquired"):
            if skill_id not in owned_skills:
                owned_skills.append(skill_id)
            continue
        cost = skill.get("cost")
        if cost is None:
            skipped.append(
                {
                    "name": name,
                    "skill_id": skill_id,
                    "reason": "display_cost_unknown",
                    "source_evidence": evidence,
                }
            )
            continue
        hint_level = skill.get("hint_level")
        available_skills.append(
            {
                "skill_id": skill_id,
                "display_cost": int(cost),
                "recognition_confidence": confidence,
                "cost_basis": "observed_final",
                "observed_hint_level": hint_level,
                "observed_discount_percent": skill.get("discount_percent"),
                "source_evidence": evidence,
                **(
                    {
                        "identity_binding": {
                            "status": resolution["status"],
                            "confidence": float(resolution["confidence"]),
                            "margin": float(resolution["margin"]),
                            "evidence_dimensions": int(
                                resolution["evidence_dimensions"]
                            ),
                            "binding_policy": resolution.get("binding_policy"),
                            **(
                                {
                                    "evidence": dict(
                                        resolution["candidates"][0]["evidence"]
                                    )
                                }
                                if (
                                    isinstance(resolution.get("candidates"), list)
                                    and resolution["candidates"]
                                    and isinstance(
                                        resolution["candidates"][0], dict
                                    )
                                    and isinstance(
                                        resolution["candidates"][0].get(
                                            "evidence"
                                        ),
                                        dict,
                                    )
                                )
                                else {}
                            ),
                            **(
                                {
                                    "current_run_contract": dict(
                                        resolution["candidates"][0][
                                            "current_run_contract"
                                        ]
                                    )
                                }
                                if current_run_resolution
                                else {}
                            ),
                        }
                    }
                    if trusted_resolution
                    else {}
                ),
            }
        )
        if hint_level is not None:
            observed_hint_levels[skill_id] = int(hint_level)
    return {
        "schema_version": "uma.skill_planner_observation.v1",
        "current_skill_pt": manifest.get("current_skill_points"),
        "owned_skills": owned_skills,
        "available_skills": available_skills,
        "hint_levels": {},
        "observed_hint_levels": observed_hint_levels,
        "pricing_contract": "display_cost_is_observed_final; do_not_apply_hint_discount_again",
        "skipped": skipped,
        "purchase_execution_allowed": False,
    }
