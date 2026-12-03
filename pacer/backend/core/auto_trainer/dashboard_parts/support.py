"""Summarize visible support slots, bond bars and identity evidence."""
from __future__ import annotations

from typing import Any


def _summarize_support_slots(hooks, value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    summarized: list[dict[str, Any]] = []
    for slot in value:
        if not isinstance(slot, dict):
            continue
        bond_bar = slot.get("bond_bar")
        bond_status = bond_bar.get("status") if isinstance(bond_bar, dict) else None
        identity = hooks._summarize_support_identity(slot)
        identity_status = slot.get("identity_status")
        display_name = slot.get("identity_display_name")
        card_id = slot.get("card_id")
        candidate_name = hooks._support_identity_candidate_name(slot)
        annotation_status = hooks._support_identity_annotation_status(slot)
        summarized.append(
            {
                "slot": slot.get("slot"),
                "hint_badge": bool(slot.get("hint_badge")),
                "bond_status": bond_status,
                "bond_bar": hooks._summarize_support_bond_bar(bond_bar),
                "character_id": slot.get("character_id"),
                "card_id": slot.get("card_id"),
                "matched_card_id": slot.get("matched_card_id"),
                "entity_kind": slot.get("entity_kind"),
                "is_effective_support": slot.get("is_effective_support"),
                "identity": identity,
                "identity_status": identity_status,
                "identity_state": slot.get("identity_state"),
                "identity_display_name": display_name,
                "identity_card_type": slot.get("identity_card_type"),
                "identity_candidate_name": candidate_name,
                "identity_annotation_status": annotation_status,
                "identity_annotation_label": hooks._support_identity_annotation_label(
                    candidate_name=candidate_name,
                    annotation_status=annotation_status,
                    card_id=card_id,
                ),
                "identity_candidates": slot.get("identity_candidates") if isinstance(slot.get("identity_candidates"), list) else [],
                "confidence": slot.get("confidence"),
                "source": slot.get("source"),
            }
        )
    return summarized


def _summarize_support_identity(slot: dict[str, Any]) -> dict[str, Any]:
    raw_identity = slot.get("identity")
    identity = raw_identity if isinstance(raw_identity, dict) else {}
    values = {
        "matched_card_id": identity.get("matched_card_id", slot.get("matched_card_id")),
        "display_name": identity.get("display_name", slot.get("identity_display_name")),
        "status": identity.get("status", slot.get("identity_status")),
        "confidence": identity.get("confidence", slot.get("identity_confidence")),
    }
    return {key: value for key, value in values.items() if value is not None and value != ""}


def _summarize_support_bond_bar(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    if value.get("schema_version") != "bond_bar_measurement.v1":
        return {}
    summarized = {
        key: value[key]
        for key in (
            "schema_version",
            "measurement_status",
            "source",
            "fill_ratio_estimate",
            "bond_band",
            "friendship_ready",
            "confidence",
            "colored_area_ratio_shadow",
        )
        if key in value
    }
    evidence = value.get("evidence")
    if isinstance(evidence, dict):
        rejection_reasons = evidence.get("rejection_reasons")
        if isinstance(rejection_reasons, list):
            summarized["evidence"] = {
                "rejection_reasons": [
                    reason for reason in rejection_reasons if isinstance(reason, str)
                ]
            }
    return summarized


def _support_identity_summary(support_slots: list[dict[str, Any]]) -> dict[str, Any]:
    pending = [slot for slot in support_slots if slot.get("identity_annotation_status") == "pending"]
    known = [slot for slot in support_slots if slot.get("identity_annotation_status") == "known"]
    labels = [
        str(slot.get("identity_annotation_label"))
        for slot in support_slots
        if slot.get("identity_annotation_label")
    ]
    return {
        "slot_count": len(support_slots),
        "known_count": len(known),
        "pending_annotation_count": len(pending),
        "labels": labels,
    }


def _support_identity_annotation_status(hooks, slot: dict[str, Any]) -> str:
    if slot.get("identity_status") == "known" or slot.get("matched_card_id"):
        return "known"
    candidate_name = hooks._support_identity_candidate_name(slot)
    return "pending" if candidate_name else "unknown"


def _support_identity_candidate_name(slot: dict[str, Any]) -> str:
    name = slot.get("identity_display_name")
    if isinstance(name, str) and name:
        return name
    candidates = slot.get("identity_candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            candidate_name = candidate.get("display_name") or candidate.get("card_name")
            if candidate_name:
                return str(candidate_name)
            candidate_id = candidate.get("card_id")
            if candidate_id:
                return str(candidate_id)
    card_id = slot.get("card_id")
    return str(card_id) if card_id else ""


def _support_identity_annotation_label(
    *,
    candidate_name: str,
    annotation_status: str,
    card_id: Any,
) -> str:
    if annotation_status == "known":
        return f"候选身份: {candidate_name or card_id or '-'}"
    if annotation_status == "pending":
        return f"候选身份: {candidate_name or card_id or '-'} / 待标注"
    return "候选身份: 未识别 / 待标注"


def _collect_identity_candidates(hooks, support_slots: Any) -> list[dict[str, Any]]:
    if not isinstance(support_slots, list):
        return []
    candidates: list[dict[str, Any]] = []
    for slot_index, slot in enumerate(support_slots):
        if not isinstance(slot, dict):
            continue
        slot_number = hooks._int_or_none(slot.get("slot"))
        if slot_number is None:
            slot_number = slot_index
        raw_candidates = slot.get("identity_candidates")
        if isinstance(raw_candidates, list) and raw_candidates:
            for raw_candidate in raw_candidates:
                if not isinstance(raw_candidate, dict):
                    continue
                candidate = dict(raw_candidate)
                candidate["slot"] = slot_number
                candidates.append(candidate)
            continue

        identity = slot.get("identity")
        if not isinstance(identity, dict):
            identity = {}
        candidates.append(
            {
                "slot": slot_number,
                "card_id": slot.get("card_id"),
                "matched_card_id": slot.get("matched_card_id"),
                "character_id": slot.get("character_id", "unknown"),
                "display_name": slot.get("identity_display_name", ""),
                "type": slot.get("identity_card_type", "unknown"),
                "confidence": identity.get("confidence", slot.get("confidence", 0.0)),
                "status": identity.get("status", slot.get("identity_status", "unknown")),
                "identity_state": identity.get("identity_state", slot.get("identity_state", "unknown_identity")),
            }
        )
    return candidates
