"""Summarize slot identity, friendship and unresolved entities."""
from __future__ import annotations

from typing import Any

import numpy as np


def _summarize_entity_counts(slots: list[dict[str, Any]]) -> dict[str, int]:
    visible_portrait_count = len(slots)
    effective_support_count = sum(1 for slot in slots if slot.get("is_effective_support"))
    non_support_npc_count = sum(1 for slot in slots if slot.get("entity_kind") == "non_support_npc")
    return {
        "visible_portrait_count": visible_portrait_count,
        "effective_support_count": effective_support_count,
        "non_support_npc_count": non_support_npc_count,
        "unresolved_portrait_count": visible_portrait_count - effective_support_count - non_support_npc_count,
    }


def _refresh_result_slots(self, result: dict[str, Any], slots: list[dict[str, Any]]) -> None:
    slots.sort(key=lambda slot: slot["bbox"][1])
    for slot_index, slot in enumerate(slots):
        slot["slot"] = slot_index
    entity_counts = self._summarize_entity_counts(slots)
    hint_count = sum(1 for slot in slots if slot.get("hint_badge"))
    identity_candidates = self._collect_identity_candidates(slots)
    result["support_slots"] = slots
    result["support_count"] = len(slots)
    result.update(entity_counts)
    result["hint_count"] = hint_count
    result["red_dot_count"] = hint_count
    result["identity_candidates"] = identity_candidates
    result["support_slot_summary"] = {
        "count": len(slots),
        **entity_counts,
        "red_dot_count": hint_count,
        "identity_candidates": identity_candidates,
    }
    result["friendship"] = self._legacy_friendship_from_slots(slots)


def _legacy_friendship_from_slots(slots: list[dict[str, Any]]) -> bool:
    for slot in slots:
        measured = slot.get("bond_bar")
        if (
            isinstance(measured, dict)
            and measured.get("schema_version") == "bond_bar_measurement.v1"
        ):
            if (
                measured.get("measurement_status") == "accepted"
                and measured.get("friendship_ready") is True
                and measured.get("decision_safe") is True
            ):
                return True
            # A v1 abstention must not be bypassed by the older broad
            # color-area heuristic stored beside it.
            continue
        legacy = slot.get("legacy_bond_bar_visual")
        if not isinstance(legacy, dict):
            candidate = measured
            if (
                isinstance(candidate, dict)
                and candidate.get("schema_version") != "bond_bar_measurement.v1"
            ):
                legacy = candidate
        if isinstance(legacy, dict) and legacy.get("status") == "friendship":
            return True
    return False


def _identity_entity_key(identity: Any) -> tuple[str, str] | None:
    entity_kind = str(getattr(identity, "entity_kind", ""))
    if entity_kind == "support_card":
        card_id = getattr(identity, "matched_card_id", None)
        return (entity_kind, str(card_id)) if card_id else None
    if entity_kind == "non_support_npc":
        entity_id = getattr(identity, "card_id", None) or getattr(identity, "character_id", None)
        return (entity_kind, str(entity_id)) if entity_id else None
    return None


def _mark_slot_unresolved_duplicate_entity(slot: dict[str, Any], match: dict[str, Any]) -> None:
    identity = match["identity"]
    candidate = {
        "card_id": getattr(identity, "card_id", None),
        "matched_card_id": None,
        "character_id": getattr(identity, "character_id", "unknown"),
        "character_name": getattr(identity, "character_name", "unknown"),
        "display_name": getattr(identity, "display_name", ""),
        "confidence": match["template_match_confidence"],
        "identity_confidence": match["template_match_confidence"],
        "status": "ambiguous",
        "reason": "duplicate_entity_candidate",
        "source": "exact_template_spatial_candidate",
    }
    candidates = slot.get("identity_candidates")
    slot["identity_candidates"] = [*candidates, candidate] if isinstance(candidates, list) else [candidate]
    slot["identity"] = {
        "status": "ambiguous",
        "identity_state": "unknown_identity",
        "matched_card_id": None,
        "confidence": match["template_match_confidence"],
        "identity_confidence": match["template_match_confidence"],
        "unknown_reason": "duplicate_entity_candidate",
    }
    slot["identity_status"] = "ambiguous"
    slot["identity_state"] = "unknown_identity"
    slot["identity_confidence"] = match["template_match_confidence"]
    slot["identity_unknown_reason"] = "duplicate_entity_candidate"
    slot["matched_card_id"] = None
    slot["is_effective_support"] = False
    slot["entity_kind"] = "unknown_portrait"


def _slot_template_overlap_score(slot: dict[str, Any], template_bbox: list[int]) -> float:
    slot_bbox = slot.get("bbox")
    if not (
        isinstance(slot_bbox, list)
        and len(slot_bbox) == 4
        and isinstance(template_bbox, list)
        and len(template_bbox) == 4
    ):
        return 0.0
    intersection_width = max(0, min(slot_bbox[2], template_bbox[2]) - max(slot_bbox[0], template_bbox[0]))
    intersection_height = max(0, min(slot_bbox[3], template_bbox[3]) - max(slot_bbox[1], template_bbox[1]))
    intersection_area = intersection_width * intersection_height
    slot_area = max(1, (slot_bbox[2] - slot_bbox[0]) * (slot_bbox[3] - slot_bbox[1]))
    template_area = max(1, (template_bbox[2] - template_bbox[0]) * (template_bbox[3] - template_bbox[1]))
    return intersection_area / min(slot_area, template_area)


def _slot_overlaps_template_geometry(cls, slot: dict[str, Any], template_bbox: list[int]) -> bool:
    return cls._slot_template_overlap_score(slot, template_bbox) >= 0.35


def _collect_identity_candidates(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for slot_index, slot in enumerate(slots):
        slot_number = slot.get("slot", slot_index)
        raw_candidates = slot.get("identity_candidates")
        if isinstance(raw_candidates, list) and raw_candidates:
            for raw_candidate in raw_candidates:
                if not isinstance(raw_candidate, dict):
                    continue
                candidate = dict(raw_candidate)
                candidate["slot"] = slot_number
                if "identity_confidence" not in candidate:
                    candidate["identity_confidence"] = candidate.get("confidence", 0.0)
                if "evidence_sources" not in candidate:
                    candidate["evidence_sources"] = slot.get("evidence_sources", [])
                if "data_links" not in candidate:
                    candidate["data_links"] = slot.get("data_links", {"events": [], "skills": [], "hints": []})
                if "character_name" not in candidate:
                    candidate["character_name"] = slot.get("character_name", "unknown")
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
                "character_name": slot.get("character_name", "unknown"),
                "display_name": slot.get("identity_display_name", ""),
                "type": slot.get("identity_card_type", "unknown"),
                "card_type": slot.get("identity_card_type", "unknown"),
                "confidence": identity.get("confidence", slot.get("confidence", 0.0)),
                "identity_confidence": identity.get("identity_confidence", slot.get("identity_confidence", 0.0)),
                "status": identity.get("status", slot.get("identity_status", "unknown")),
                "identity_state": identity.get("identity_state", slot.get("identity_state", "unknown_identity")),
                "reason": identity.get("reason", slot.get("identity_reason")),
                "unknown_reason": identity.get("unknown_reason", slot.get("identity_unknown_reason")),
                "source": identity.get("source", slot.get("identity_source")),
                "evidence_sources": identity.get("evidence_sources", slot.get("evidence_sources", [])),
                "data_links": identity.get("data_links", slot.get("data_links", {"events": [], "skills": [], "hints": []})),
                "manual_status": identity.get("manual_status", slot.get("manual_status", "unknown")),
                "event_skill_notes": identity.get("event_skill_notes", slot.get("event_skill_notes", "")),
                "needs_manual_label": bool(identity.get("needs_manual_label", slot.get("needs_manual_label", False))),
            }
        )
    return candidates


def _band_score(hooks, roi_image: np.ndarray, cx: int, cy: int, r: int) -> float:
    y1 = min(roi_image.shape[0], cy + r + 2)
    y2 = min(roi_image.shape[0], y1 + max(12, int(r * 0.55)))
    x1 = max(0, cx - r - 10)
    x2 = min(roi_image.shape[1], cx + r + 24)
    band = roi_image[y1:y2, x1:x2]
    if band.size == 0:
        return 0.0
    hsv = hooks.cv2.cvtColor(band, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(band, hooks.cv2.COLOR_BGR2GRAY)
    mask = (((hsv[:, :, 1] > 30) & (gray < 230)) | (gray < 160)).astype(hooks.np.uint8)
    return float(mask.mean())
