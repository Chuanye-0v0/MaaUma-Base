"""Bind each planned purchase to its observed row and cumulative skill-point evidence."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass
class PlannerInputs:
    initial_points: int
    dry_run: Mapping[str, Any]
    candidates: list[Mapping[str, Any]]
    parser_rows: list[Mapping[str, Any]]
    batch_plan: Mapping[str, Any] | None
    planned: list[Mapping[str, Any]]


@dataclass
class PurchaseReview:
    reviewed_rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    live_purchases: list[dict[str, Any]] = field(default_factory=list)
    corroborations: list[dict[str, Any]] = field(default_factory=list)
    selected_total: int = 0
    seen_ids: set[str] = field(default_factory=set)
    seen_fingerprints: set[str] = field(default_factory=set)
    seen_sources: set[str] = field(default_factory=set)
    all_names_directly_observed: bool = True
    all_names_live_bindable: bool = True

    def add_purchase(
        self, hooks, inputs: PlannerInputs, order: int, purchase: Mapping[str, Any],
        external_skill_db: Mapping[str, Any], source_report_sha256: str,
    ) -> None:
        item_id = hooks._required_nonempty_string(purchase, "skill_id")
        name = hooks._required_nonempty_string(purchase, "name")
        skill_type = hooks._required_nonempty_string(purchase, "type")
        rarity = hooks._required_nonempty_string(purchase, "rarity")
        if rarity not in hooks.SUPPORTED_EXTERNAL_RARITIES:
            raise ValueError(f"unsupported_purchase_rarity:{item_id}")
        if purchase.get("risk_flags") != []:
            raise ValueError(f"purchase_risk_flags_present:{item_id}")
        if item_id in self.seen_ids:
            raise ValueError("planner_purchase_id_duplicate")
        self.seen_ids.add(item_id)
        cost = purchase.get("final_cost")
        if not hooks._is_positive_int(cost) or purchase.get("display_cost") != cost:
            raise ValueError(f"planner_purchase_cost_invalid:{item_id}")

        candidate, binding = _checked_candidate(hooks, inputs.candidates, item_id, cost)
        source_binding, row = hooks._select_complete_source_row(
            candidate, inputs.parser_rows, item_id,
            planned_source=hooks._batch_plan_source(inputs.batch_plan, item_id),
        )
        source_key = hooks._canonical_sha(source_binding)
        if source_key in self.seen_sources:
            raise ValueError("planner_purchase_source_duplicate")
        self.seen_sources.add(source_key)
        hooks._validate_generic_row(row, purchase, candidate)
        name_binding_source, observed_name, observed_name_aliases, current_run_multi_evidence = (
            _observed_name_binding(hooks, binding, row, name)
        )
        if name_binding_source != "direct_parser_name":
            self.all_names_directly_observed = False
        if name_binding_source == "strong_identity_binding_fallback":
            self.all_names_live_bindable = False
        fingerprint = hooks._required_nonempty_string(row, "row_fingerprint")
        if fingerprint in self.seen_fingerprints:
            raise ValueError("parser_row_fingerprint_duplicate")
        self.seen_fingerprints.add(fingerprint)
        description_token = hooks._description_binding_token(row, item_id)
        description = hooks._required_nonempty_string(row, "description")
        description_sha256 = hooks.hashlib.sha256(description.encode("utf-8")).hexdigest()
        corroboration = _corroborate_purchase(
            hooks, external_skill_db, item_id, name, rarity, name_binding_source, observed_name_aliases,
        )

        self.selected_total += int(cost)
        remaining = int(inputs.initial_points) - self.selected_total
        if remaining < 0:
            raise ValueError("planner_spend_exceeds_skill_points")
        observed_hint = candidate.get("observed_hint_level")
        observed_discount = candidate.get("observed_discount_percent")
        purchase_binding = {
            "item_id": item_id,
            "catalog_name": name,
            "observed_name": observed_name,
            "name_binding_source": name_binding_source,
            "observed_name_aliases": observed_name_aliases,
            "description_sha256": description_sha256,
            "source_binding": source_binding,
            "source_row_fingerprint": fingerprint,
            "source_report_sha256": source_report_sha256,
            "skill_type": skill_type,
            "rarity": rarity,
            "observed_final_cost": int(cost),
            "expected_selected_total_after": self.selected_total,
            "expected_skill_points_after": remaining,
        }
        purchase_binding_sha256 = hooks._canonical_sha(purchase_binding)
        must_satisfy_ocr = {
            "page_kind": "skill_acquisition",
            "screen_kind": "skill_acquisition",
            "row_complete": True,
            "name_resolution_status": "auto_confirmed",
            "name_resolution_confidence_min": _name_confidence_floor(hooks, name_binding_source),
            "observed_name": observed_name,
            "observed_final_cost": int(cost),
            "cost_confidence_min": 0.90,
            "hint_level": observed_hint,
            "discount_percent": observed_discount,
            "hint_confidence_min": 0.0,
            "plus_available": True,
            "skill_type": skill_type,
            "rarity_or_icon_type": rarity,
        }
        self.live_purchases.append(
            {
                "order": order,
                "item_id": item_id,
                "name": name,
                "type": skill_type,
                "rarity": rarity,
                "observed_final_cost": int(cost),
                "expected_skill_points_after": remaining,
                "expected_selected_total_after": self.selected_total,
                "hint": {
                    "level": observed_hint,
                    "discount_percent": observed_discount,
                },
                "must_satisfy_ocr": must_satisfy_ocr,
                "source_report_sha256": source_report_sha256,
                "source_row_fingerprint": fingerprint,
                "purchase_binding_sha256": purchase_binding_sha256,
                "purchase_binding": purchase_binding,
                "name_binding_source": name_binding_source,
                "observed_name_aliases": observed_name_aliases,
                "current_run_scope_only": True,
            }
        )
        self.reviewed_rows[fingerprint] = {
            "item_id": item_id,
            "observed_name": observed_name,
            "name_binding_source": name_binding_source,
            "observed_name_aliases": observed_name_aliases,
            "name_resolution_confidence": float(binding["confidence"]),
            "name_resolution_margin": float(binding["margin"]),
            "name_resolution_evidence_dimensions": int(
                binding["evidence_dimensions"]
            ),
            "name_resolution_evidence": hooks.deepcopy(binding.get("evidence", {})),
            **(
                {
                    "current_run_contract": hooks.deepcopy(
                        binding["current_run_contract"]
                    )
                }
                if current_run_multi_evidence
                else {}
            ),
            "rarity_or_icon_type": rarity,
            "skill_type": skill_type,
            "hint_level": observed_hint,
            "discount_percent": observed_discount,
            "hint_confidence": hooks._review_hint_confidence(row),
            "observed_final_cost": int(cost),
            "required_description_token": description_token,
            "observed_description": description,
            "description_sha256": description_sha256,
            "source_binding": source_binding,
            "source_row_fingerprint": fingerprint,
            "purchase_binding_sha256": purchase_binding_sha256,
            "expected_initial_skill_points": int(inputs.initial_points),
            "expected_remaining_skill_points": remaining,
            "expected_selected_total": self.selected_total,
            "current_run_scope_only": True,
            "source_report_sha256": source_report_sha256,
        }
        self.corroborations.append(
            {
                "item_id": item_id,
                **corroboration,
                "authority": "candidate_only",
            }
        )


def _checked_candidate(hooks, candidates, item_id, cost):
    candidate = hooks._select_unique_planner_candidate(candidates, item_id)
    if (
        candidate.get("display_cost") != cost
        or candidate.get("cost_basis") != "observed_final"
    ):
        raise ValueError(f"planner_candidate_cost_mismatch:{item_id}")
    binding = hooks._required_mapping(candidate, "identity_binding")
    hooks._validate_identity_binding(binding, item_id)
    candidate_confidence = candidate.get("recognition_confidence")
    standard_candidate_confidence = hooks._confidence_at_least(
        candidate_confidence,
        hooks.GENERIC_MIN_IDENTITY_CONFIDENCE,
    )
    high_margin_candidate_confidence = (
        hooks._confidence_at_least(
            candidate_confidence,
            hooks.GENERIC_HIGH_MARGIN_IDENTITY_CONFIDENCE,
        )
        and hooks._high_margin_identity_binding(binding)
    )
    if not (
        standard_candidate_confidence
        or high_margin_candidate_confidence
    ):
        raise ValueError(f"planner_candidate_confidence_low:{item_id}")
    return candidate, binding


def _observed_name_binding(hooks, binding, row, name):
    direct_name = row.get("name")
    observed_name_aliases = hooks._reviewed_name_aliases(row)
    catalog_aliases = hooks._reviewed_name_aliases(
        row,
        min_confidence=hooks.CATALOG_ALIAS_MIN_OCR_CONFIDENCE,
    )
    current_run_fuzzy_aliases = hooks._reviewed_name_aliases(
        row,
        min_confidence=hooks.CURRENT_RUN_FUZZY_MIN_OCR_CONFIDENCE,
    )
    current_run_multi_evidence = hooks._current_run_multi_evidence_identity_binding(
        binding
    )
    name_binding_source = hooks._live_name_binding_source(binding, row)
    if name_binding_source == "direct_parser_name":
        observed_name = direct_name
    else:
        observed_name = name
        if name_binding_source in {"current_run_multi_evidence", "current_run_fuzzy_name_description"}:
            observed_name_aliases = current_run_fuzzy_aliases
        elif name_binding_source == "catalog_corroborated_ocr_alias":
            observed_name_aliases = catalog_aliases
        elif name_binding_source != "unique_high_margin_resolver":
            name_binding_source = "strong_identity_binding_fallback"
    return name_binding_source, observed_name, observed_name_aliases, current_run_multi_evidence


def _corroborate_purchase(hooks, external_skill_db, item_id, name, rarity, name_binding_source, observed_name_aliases):
    corroboration = hooks._find_generic_corroboration(
        external_skill_db,
        name=name,
        rarity=rarity,
        allow_inherited_unique_rarity=item_id.endswith("_inherited"),
    )
    if (
        name_binding_source == "catalog_corroborated_ocr_alias"
        and corroboration.get("match_status")
        not in {
            "exact_unicode_name_and_rarity_candidate",
            "exact_unicode_name_and_inherited_rarity_candidate",
        }
    ):
        corroboration = hooks._find_generic_alias_corroboration(
            external_skill_db,
            aliases=[
                alias["text"]
                for alias in observed_name_aliases
                if isinstance(alias.get("text"), str)
            ],
            rarity=rarity,
        )
    if (
        name_binding_source
        in {
            "unique_high_margin_resolver",
            "catalog_corroborated_ocr_alias",
            "current_run_fuzzy_name_description",
            "current_run_multi_evidence",
        }
        and corroboration.get("match_status")
        not in {
            "exact_unicode_name_and_rarity_candidate",
            "exact_unicode_name_and_inherited_rarity_candidate",
            "exact_ocr_alias_and_rarity_candidate",
        }
    ):
        raise ValueError(f"resolver_external_corroboration_missing:{item_id}")
    return corroboration


def _name_confidence_floor(hooks, source):
    if source == "catalog_corroborated_ocr_alias":
        return hooks.CATALOG_ALIAS_MIN_OCR_CONFIDENCE
    if source in {"current_run_fuzzy_name_description", "current_run_multi_evidence"}:
        return hooks.CURRENT_RUN_FUZZY_MIN_OCR_CONFIDENCE
    if source == "unique_high_margin_resolver":
        return hooks.GENERIC_EXACT_NAME_REBIND_CONFIDENCE
    return hooks.GENERIC_MIN_IDENTITY_CONFIDENCE
