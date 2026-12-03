"""Validate observed skill identities and corroborate catalog aliases."""
from __future__ import annotations

from typing import Any, Mapping


def _validate_identity_binding(hooks, binding: Mapping[str, Any], item_id: str) -> None:
    if binding.get("status") != "auto_confirmed":
        raise ValueError(f"identity_binding_status_invalid:{item_id}")
    standard_binding = (
        hooks._confidence_at_least(
            binding.get("confidence"),
            hooks.GENERIC_MIN_IDENTITY_CONFIDENCE,
        )
        and hooks._confidence_at_least(
            binding.get("margin"),
            hooks.GENERIC_MIN_IDENTITY_MARGIN,
        )
    )
    if not (
        standard_binding
        or hooks._high_margin_identity_binding(binding)
        or hooks._current_run_multi_evidence_identity_binding(binding)
    ):
        raise ValueError(f"identity_binding_confidence_low:{item_id}")
    dimensions = binding.get("evidence_dimensions")
    if not isinstance(dimensions, int) or isinstance(dimensions, bool) or dimensions < hooks.GENERIC_MIN_IDENTITY_DIMENSIONS:
        raise ValueError(f"identity_binding_dimensions_low:{item_id}")


def _live_name_binding_source(hooks, binding: Mapping[str, Any], row: Mapping[str, Any]) -> str:
    """The same existing name contract gates selection and final promotion."""
    if hooks._current_run_multi_evidence_identity_binding(binding):
        return "current_run_multi_evidence"
    if isinstance(row.get("name"), str) and row["name"]:
        return "direct_parser_name"
    if (hooks._catalog_corroborated_alias_binding(binding)
            and hooks._reviewed_name_aliases(row, min_confidence=hooks.CATALOG_ALIAS_MIN_OCR_CONFIDENCE)):
        return "catalog_corroborated_ocr_alias"
    if hooks._high_margin_identity_binding(binding) and hooks._reviewed_name_aliases(row):
        return "unique_high_margin_resolver"
    if (hooks._current_run_fuzzy_identity_binding(binding)
            and hooks._reviewed_name_aliases(row, min_confidence=hooks.CURRENT_RUN_FUZZY_MIN_OCR_CONFIDENCE)):
        return "current_run_fuzzy_name_description"
    return "strong_identity_binding_fallback"


def _high_margin_identity_binding(hooks, binding: Mapping[str, Any]) -> bool:
    dimensions = binding.get("evidence_dimensions")
    return (
        binding.get("status") == "auto_confirmed"
        and hooks._confidence_at_least(
            binding.get("confidence"),
            hooks.GENERIC_HIGH_MARGIN_IDENTITY_CONFIDENCE,
        )
        and hooks._confidence_at_least(
            binding.get("margin"),
            hooks.GENERIC_HIGH_MARGIN_IDENTITY_MARGIN,
        )
        and isinstance(dimensions, int)
        and not isinstance(dimensions, bool)
        and dimensions >= hooks.GENERIC_MIN_IDENTITY_DIMENSIONS
    )


def _catalog_corroborated_alias_binding(hooks, binding: Mapping[str, Any]) -> bool:
    evidence = binding.get("evidence")
    return (
        binding.get("status") == "auto_confirmed"
        and hooks._confidence_at_least(binding.get("confidence"), 0.95)
        and hooks._confidence_at_least(
            binding.get("margin"),
            hooks.CATALOG_ALIAS_MIN_IDENTITY_MARGIN,
        )
        and isinstance(binding.get("evidence_dimensions"), int)
        and not isinstance(binding.get("evidence_dimensions"), bool)
        and int(binding["evidence_dimensions"]) >= len(
            hooks.CATALOG_ALIAS_REQUIRED_EVIDENCE
        )
        and isinstance(evidence, hooks.Mapping)
        and all(
            hooks._confidence_at_least(evidence.get(key), 0.95)
            for key in hooks.CATALOG_ALIAS_REQUIRED_EVIDENCE
        )
    )


def _current_run_fuzzy_identity_binding(hooks, binding: Mapping[str, Any]) -> bool:
    evidence = binding.get("evidence")
    return (
        binding.get("status") == "auto_confirmed"
        and hooks._confidence_at_least(binding.get("confidence"), 0.95)
        and hooks._confidence_at_least(binding.get("margin"), 0.25)
        and isinstance(binding.get("evidence_dimensions"), int)
        and not isinstance(binding.get("evidence_dimensions"), bool)
        and int(binding["evidence_dimensions"])
        >= len(hooks.CURRENT_RUN_FUZZY_REQUIRED_EVIDENCE)
        and isinstance(evidence, hooks.Mapping)
        and all(
            hooks._confidence_at_least(evidence.get(key), 0.94)
            for key in hooks.CURRENT_RUN_FUZZY_REQUIRED_EVIDENCE
        )
    )


def _current_run_multi_evidence_identity_binding(
    hooks,
    binding: Mapping[str, Any],
) -> bool:
    evidence = binding.get("evidence")
    contract = binding.get("current_run_contract")
    local_db_id = contract.get("local_db_id") if isinstance(contract, hooks.Mapping) else None
    dimensions = binding.get("evidence_dimensions")
    return (
        binding.get("status") == "auto_confirmed"
        and binding.get("binding_policy") == "current_run_multi_evidence"
        and hooks._confidence_at_least(binding.get("confidence"), 0.70)
        and isinstance(dimensions, int)
        and not isinstance(dimensions, bool)
        and dimensions in {3, 4, 5}
        and isinstance(evidence, hooks.Mapping)
        and evidence.get("cost") == 1.0
        and evidence.get("rarity") == 1.0
        and evidence.get("icon_color") == 1.0
        and isinstance(contract, hooks.Mapping)
        and contract.get("version") == "current_run_multi_evidence.v1"
        and isinstance(local_db_id, str)
        and local_db_id.isdigit()
        and contract.get("identity_status")
        in {"manual_verified", "exact_local_db_id_join"}
        and contract.get("metadata_status")
        in {"manual_verified", "external_cross_checked"}
        and (
            contract.get("description_anchor_exact") is True
            or contract.get("name_score_threshold_met") is True
        )
    )


def _validate_generic_row(
    hooks,
    row: Mapping[str, Any], purchase: Mapping[str, Any], candidate: Mapping[str, Any]
) -> None:
    item_id = str(purchase.get("skill_id"))
    exact = {
        "rarity": purchase.get("rarity"),
        "acquired": False,
        "hint_level": candidate.get("observed_hint_level"),
        "discount_percent": candidate.get("observed_discount_percent"),
        "cost": purchase.get("final_cost"),
        "plus_available": True,
        "minus_state": "disabled",
    }
    for field, expected in exact.items():
        if row.get(field) != expected:
            raise ValueError(f"parser_row_{field}_mismatch:{item_id}")
    unknown = row.get("unknown_reason")
    allowed_unknown = {"name_low_confidence_requires_review"}
    if not isinstance(unknown, list) or any(reason not in allowed_unknown for reason in unknown):
        raise ValueError(f"parser_row_has_unsafe_unknown:{item_id}")
    field_confidence = hooks._required_mapping(row, "field_confidence")
    if not hooks._confidence_at_least(field_confidence.get("structure"), 0.90):
        raise ValueError(f"parser_row_structure_confidence_low:{item_id}")
    if not hooks._confidence_at_least(field_confidence.get("cost"), 0.90):
        raise ValueError(f"parser_row_cost_confidence_low:{item_id}")


def _description_binding_token(hooks, row: Mapping[str, Any], item_id: str) -> str:
    description = row.get("description")
    if not isinstance(description, str):
        raise ValueError(f"parser_row_description_missing:{item_id}")
    compact = hooks.re.sub(r"\s+", "", description)
    matches = hooks.re.findall(r"<([^<>]{2,40})>", compact)
    if matches:
        return matches[-1]
    semantic = hooks.re.sub(r"[\s，,。．.!！?？:：;；]+", "", description)
    if (
        not 4 <= len(semantic) <= 80
        or not hooks.re.search(r"[\u4e00-\u9fff]", semantic)
    ):
        raise ValueError(f"parser_row_description_token_missing:{item_id}")
    return semantic


def _review_hint_confidence(hooks, row: Mapping[str, Any]) -> float:
    value = hooks._required_mapping(row, "field_confidence").get("hint")
    return float(value) if hooks._confidence_at_least(value, 0.0) else 0.0


def _reviewed_name_aliases(
    hooks,
    row: Mapping[str, Any],
    *,
    min_confidence: float = 0.60,
) -> list[dict[str, Any]]:
    ocr_raw = row.get("ocr_raw")
    candidates = (
        ocr_raw.get("name_candidates")
        if isinstance(ocr_raw, hooks.Mapping)
        else None
    )
    if not isinstance(candidates, list):
        return []
    aliases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, hooks.Mapping):
            continue
        text = candidate.get("text")
        confidence = candidate.get("confidence")
        if (
            not isinstance(text, str)
            or not text
            or text in seen
            or not hooks._confidence_at_least(confidence, min_confidence)
        ):
            continue
        seen.add(text)
        aliases.append(
            {
                "text": text,
                "confidence": round(float(confidence), 4),
            }
        )
    return aliases


def _find_generic_corroboration(
    hooks,
    database: Mapping[str, Any],
    *,
    name: str,
    rarity: str,
    allow_inherited_unique_rarity: bool = False,
) -> Mapping[str, Any]:
    skills = database.get("skills")
    if not isinstance(skills, list):
        raise ValueError("external_skills_invalid")
    exact_name = [
        item
        for item in skills
        if isinstance(item, hooks.Mapping)
        and (
            item.get("name") == name
            or (
                allow_inherited_unique_rarity
                and item.get("name_zh_cn") == name
                and item.get("identity_status") == "manual_verified"
                and item.get("metadata_status") == "manual_verified"
            )
        )
    ]
    expected_external_rarity = hooks.SUPPORTED_EXTERNAL_RARITIES.get(rarity)
    if expected_external_rarity is None:
        raise ValueError(f"unsupported_external_rarity:{rarity}")
    matching_rarity = [
        item
        for item in exact_name
        if item.get("rare") == expected_external_rarity
        or (
            item.get("rarity") == rarity
            and item.get("identity_status") == "exact_local_db_id_join"
            and item.get("metadata_status") == "external_cross_checked"
            and item.get("requires_manual_verification") is False
        )
        or (
            allow_inherited_unique_rarity
            and item.get("rarity") == rarity
            and item.get("identity_status") == "manual_verified"
            and item.get("metadata_status") == "manual_verified"
        )
    ]
    if len(matching_rarity) == 1:
        match = matching_rarity[0]
        return {
            "match_status": "exact_unicode_name_and_rarity_candidate",
            "name": match.get("name"),
            "rare": match.get("rare", match.get("rarity")),
            "db_id": match.get("db_id")
            or (
                match.get("external_truth", {}).get("local_db_id")
                if isinstance(match.get("external_truth"), hooks.Mapping)
                else None
            )
            or match.get("skill_id"),
            "icon_id": match.get("icon_id"),
            "opaque_type": match.get("type"),
            "candidate_count": 1,
        }
    if len(matching_rarity) > 1:
        return {
            "match_status": "ambiguous_exact_unicode_name",
            "name": name,
            "candidate_count": len(matching_rarity),
        }
    if (
        allow_inherited_unique_rarity
        and rarity == "normal"
        and len(exact_name) == 1
        and exact_name[0].get("rare") == "固有"
    ):
        match = exact_name[0]
        return {
            "match_status": "exact_unicode_name_and_inherited_rarity_candidate",
            "name": match.get("name"),
            "rare": match.get("rare"),
            "db_id": match.get("db_id"),
            "icon_id": match.get("icon_id"),
            "opaque_type": match.get("type"),
            "candidate_count": 1,
        }
    if exact_name:
        return {
            "match_status": "rarity_conflict",
            "name": name,
            "candidate_count": len(exact_name),
        }
    return {
        "match_status": "no_exact_unicode_name",
        "name": name,
        "candidate_count": 0,
    }


def _find_generic_alias_corroboration(
    hooks,
    database: Mapping[str, Any],
    *,
    aliases: list[str],
    rarity: str,
) -> Mapping[str, Any]:
    skills = database.get("skills")
    if not isinstance(skills, list):
        raise ValueError("external_skills_invalid")
    expected_external_rarity = hooks.SUPPORTED_EXTERNAL_RARITIES.get(rarity)
    if expected_external_rarity is None:
        raise ValueError(f"unsupported_external_rarity:{rarity}")
    unique_aliases = {alias for alias in aliases if alias}
    matching = [
        item
        for item in skills
        if isinstance(item, hooks.Mapping)
        and item.get("name") in unique_aliases
        and item.get("rare") == expected_external_rarity
    ]
    if len(matching) == 1:
        match = matching[0]
        return {
            "match_status": "exact_ocr_alias_and_rarity_candidate",
            "name": match.get("name"),
            "rare": match.get("rare"),
            "db_id": match.get("db_id"),
            "icon_id": match.get("icon_id"),
            "opaque_type": match.get("type"),
            "candidate_count": 1,
        }
    return {
        "match_status": (
            "ambiguous_exact_ocr_alias"
            if len(matching) > 1
            else "no_exact_ocr_alias"
        ),
        "candidate_count": len(matching),
    }
