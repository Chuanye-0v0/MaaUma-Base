"""Associate portraits, bond bars and identity matches into support slots."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.support_slot_recognizer import _BarCandidate, _CircleCandidate


def _build_slots(
    self,
    roi_image: np.ndarray,
    circles: list[_CircleCandidate],
    bars: list[_BarCandidate],
    roi: tuple[int, int, int, int],
) -> list[dict[str, Any]]:
    if not circles:
        return []

    slots: list[dict[str, Any]] = []
    used_circles: set[int] = set()
    slot_scale = roi_image.shape[1] / 160.0
    min_dy = int(max(22, 22 * slot_scale))
    max_dy = int(max(88, 88 * slot_scale))

    for bar in sorted(bars, key=lambda item: item.y1):
        best_index = -1
        best_score = None
        bar_mid_y = (bar.y1 + bar.y2) // 2
        bar_mid_x = (bar.x1 + bar.x2) // 2
        for index, circle in enumerate(circles):
            if index in used_circles:
                continue
            gap = bar_mid_y - circle.cy
            if gap < min_dy or gap > max_dy:
                continue
            if (
                roi_image.shape[1] <= 200
                and abs(circle.cx - bar_mid_x) > max(20, int(circle.r * 1.2))
            ):
                continue
            score = (circle.r * 3) - gap + (circle.band_score * 10.0)
            if best_score is None or score > best_score:
                best_score = score
                best_index = index
        if best_index >= 0:
            used_circles.add(best_index)
            slot = self._make_slot(
                roi_image,
                circles[best_index],
                bar,
                roi,
                bond_bar_source="detected",
            )
            slot["bond_bar_source"] = "detected"
            slots.append(slot)

    # A missing bar can happen on normalized legacy captures, but lower
    # panel controls also form convincing circles. Restrict barless
    # inference to the upper support-avatar band.
    allow_inferred_slots = len(bars) >= 2 or (
        not bars
        and any(circle.cy < int(roi_image.shape[0] * 0.4) for circle in circles)
    )
    spacing_threshold = int(max(90, 90 * slot_scale))
    if allow_inferred_slots:
        for circle_index, circle in sorted(enumerate(circles), key=lambda item: item[1].cy):
            if circle_index in used_circles:
                continue
            if circle.band_score < 0.42:
                continue
            if any(abs(slot["bbox"][1] - (circle.cy + roi[1] - circle.r)) < spacing_threshold for slot in slots):
                continue
            inferred_bar = self._infer_bond_bar(roi_image, circle)
            slot = self._make_slot(
                roi_image,
                circle,
                inferred_bar,
                roi,
                bond_bar_source="inferred",
            )
            slot["bond_bar_source"] = "inferred"
            slots.append(slot)

    slots.sort(key=lambda slot: slot["bbox"][1])
    self._confirm_legacy_hint_badges(roi_image, slots, roi)
    normalized: list[dict[str, Any]] = []
    for slot_index, slot in enumerate(slots):
        slot["slot"] = slot_index
        identity = self._identity_matcher.match_slot(
            image=roi_image,
            bbox=slot["bbox_roi"],
            slot_index=slot_index,
            slot_payload=slot,
        ).to_dict()
        identity_payload = {
            "status": identity.get("status", "unknown"),
            "identity_state": identity.get("identity_state", "unknown_identity"),
            "matched_card_id": identity.get("matched_card_id"),
            "confidence": identity.get("confidence", 0.0),
            "identity_confidence": identity.get("identity_confidence", identity.get("confidence", 0.0)),
            "display_name": identity.get("display_name", ""),
            "card_name": identity.get("card_name", identity.get("display_name", "")),
            "type": identity.get("type", identity.get("card_type", "unknown")),
            "card_type": identity.get("card_type", identity.get("type", "unknown")),
            "character_name": identity.get("character_name", "unknown"),
            "source": identity.get("source"),
            "reason": identity.get("reason"),
            "unknown_reason": identity.get(
                "unknown_reason",
                "" if identity.get("status") == "known" else identity.get("reason"),
            ),
            "manual_status": identity.get("manual_status", "unknown"),
            "event_skill_notes": identity.get("event_skill_notes", ""),
            "needs_manual_label": bool(identity.get("needs_manual_label")),
            "evidence_sources": identity.get("evidence_sources", []),
            "data_links": identity.get("data_links", {"events": [], "skills": [], "hints": []}),
        }
        support_card = identity.get("support_card")
        if not isinstance(support_card, dict):
            support_card = {
                "slot": identity.get("slot"),
                "card_id": identity.get("card_id"),
                "matched_card_id": identity.get("matched_card_id"),
                "character_id": identity.get("character_id", "unknown"),
                "character_name": identity_payload["character_name"],
                "display_name": identity.get("display_name", ""),
                "card_name": identity_payload["card_name"],
                "type": identity_payload["type"],
                "card_type": identity_payload["card_type"],
                "confidence": identity_payload["confidence"],
                "identity_confidence": identity_payload["identity_confidence"],
                "status": identity_payload["status"],
                "identity_state": identity_payload["identity_state"],
                "reason": identity_payload["reason"],
                "unknown_reason": identity_payload["unknown_reason"],
                "source": identity_payload["source"],
                "evidence_sources": identity_payload["evidence_sources"],
                "matched_template_path": identity.get("matched_template_path"),
                "template_path": identity.get("template_path"),
                "avatar_template_path": identity.get("avatar_template_path"),
                "support_bonus_summary": identity.get("support_bonus_summary", {}),
                "training_bonus_summary": identity.get("training_bonus_summary", {}),
                "stat_bonuses": identity.get("stat_bonuses", identity.get("support_bonus_summary", {})),
                "event_hooks": identity.get("event_hooks", []),
                "event_names": identity.get("event_names", identity.get("event_hooks", [])),
                "skill_hint_tags": identity.get("skill_hint_tags", []),
                "skill_hints": identity.get("skill_hints", identity.get("skill_hint_tags", [])),
                "data_links": identity_payload["data_links"],
                "event_skill_notes": identity_payload["event_skill_notes"],
                "manual_status": identity_payload["manual_status"],
                "needs_manual_label": identity_payload["needs_manual_label"],
            }
        slot["identity"] = identity_payload
        slot["identity_status"] = identity_payload["status"]
        slot["identity_state"] = identity_payload["identity_state"]
        slot["identity_confidence"] = identity_payload["identity_confidence"]
        slot["identity_unknown_reason"] = identity_payload["unknown_reason"]
        slot["matched_card_id"] = identity_payload["matched_card_id"]
        slot["identity_candidates"] = identity.get("identity_candidates", [])
        slot["character_id"] = identity["character_id"]
        slot["character_name"] = identity_payload["character_name"]
        slot["card_id"] = identity["card_id"]
        slot["display_name"] = identity.get("display_name", "")
        slot["card_name"] = identity_payload["card_name"]
        slot["identity_display_name"] = identity.get("display_name", "")
        slot["identity_card_type"] = identity_payload["card_type"]
        slot["identity_source"] = identity.get("source")
        slot["identity_reason"] = identity.get("reason")
        slot["support_card"] = support_card
        slot["matched_template_path"] = identity.get("matched_template_path")
        slot["support_bonus_summary"] = identity.get("support_bonus_summary", {})
        slot["training_bonus_summary"] = identity.get("training_bonus_summary", {})
        slot["event_hooks"] = identity.get("event_hooks", [])
        slot["skill_hint_tags"] = identity.get("skill_hint_tags", [])
        slot["template_path"] = identity.get("template_path")
        slot["avatar_template_path"] = identity.get("avatar_template_path")
        slot["manual_status"] = identity_payload["manual_status"]
        slot["event_skill_notes"] = identity_payload["event_skill_notes"]
        slot["needs_manual_label"] = identity_payload["needs_manual_label"]
        slot["evidence_sources"] = identity_payload["evidence_sources"]
        slot["data_links"] = identity_payload["data_links"]
        entity_kind = str(identity.get("entity_kind") or "")
        if not entity_kind:
            entity_kind = (
                "support_card"
                if identity_payload["status"] == "known" and identity_payload["matched_card_id"]
                else "unknown_portrait"
            )
        slot["entity_kind"] = entity_kind
        slot["is_effective_support"] = bool(identity.get("is_effective_support")) and (
            identity_payload["status"] == "known"
            and bool(identity_payload["matched_card_id"])
        )
        slot["confidence"] = round(max(slot["confidence"], identity["confidence"]), 3)
        slot["source"] = "cv_heuristic"
        if self._is_unsupported_inferred_slot(slot):
            continue
        slot.pop("bbox_roi", None)
        normalized.append(slot)
    for slot_index, slot in enumerate(normalized):
        slot["slot"] = slot_index
        support_card = slot.get("support_card")
        if isinstance(support_card, dict):
            support_card["slot"] = slot_index
        for candidate in slot.get("identity_candidates", []):
            if isinstance(candidate, dict):
                candidate["slot"] = slot_index
    return normalized


def _circle_overlapping_template(
    circles: list[_CircleCandidate],
    roi: tuple[int, int, int, int],
    template_bbox: list[int],
) -> _CircleCandidate | None:
    roi_x1, roi_y1, _, _ = roi
    best_circle: _CircleCandidate | None = None
    best_score = 0.0
    for circle in circles:
        circle_bbox = [
            roi_x1 + circle.cx - circle.r,
            roi_y1 + circle.cy - circle.r,
            roi_x1 + circle.cx + circle.r,
            roi_y1 + circle.cy + circle.r,
        ]
        intersection_width = max(0, min(circle_bbox[2], template_bbox[2]) - max(circle_bbox[0], template_bbox[0]))
        intersection_height = max(0, min(circle_bbox[3], template_bbox[3]) - max(circle_bbox[1], template_bbox[1]))
        overlap = intersection_width * intersection_height
        template_area = max(1, (template_bbox[2] - template_bbox[0]) * (template_bbox[3] - template_bbox[1]))
        score = overlap / template_area
        if score >= 0.35 and score > best_score:
            best_circle = circle
            best_score = score
    return best_circle


def _slot_is_near_circle_geometry(
    slot: dict[str, Any],
    circle: _CircleCandidate,
    roi: tuple[int, int, int, int],
) -> bool:
    bbox = slot.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        return False
    center_x = roi[0] + circle.cx
    center_y = roi[1] + circle.cy
    slot_center_x = (bbox[0] + bbox[2]) // 2
    slot_center_y = (bbox[1] + bbox[3]) // 2
    return (
        abs(slot_center_x - center_x) <= max(24, int(circle.r * 1.2))
        and abs(slot_center_y - center_y) <= max(48, int(circle.r * 1.8))
    )


def _apply_identity_match(slot: dict[str, Any], match: Any) -> None:
    identity = match.to_dict()
    identity_payload = {
        "status": identity.get("status", "unknown"),
        "identity_state": identity.get("identity_state", "unknown_identity"),
        "matched_card_id": identity.get("matched_card_id"),
        "confidence": identity.get("confidence", 0.0),
        "identity_confidence": identity.get("identity_confidence", identity.get("confidence", 0.0)),
        "display_name": identity.get("display_name", ""),
        "card_name": identity.get("card_name", identity.get("display_name", "")),
        "type": identity.get("type", identity.get("card_type", "unknown")),
        "card_type": identity.get("card_type", identity.get("type", "unknown")),
        "character_name": identity.get("character_name", "unknown"),
        "source": identity.get("source"),
        "reason": identity.get("reason"),
        "unknown_reason": identity.get("unknown_reason", ""),
        "manual_status": identity.get("manual_status", "unknown"),
        "event_skill_notes": identity.get("event_skill_notes", ""),
        "needs_manual_label": bool(identity.get("needs_manual_label")),
        "evidence_sources": identity.get("evidence_sources", []),
        "data_links": identity.get("data_links", {"events": [], "skills": [], "hints": []}),
    }
    slot["identity"] = identity_payload
    slot["identity_status"] = identity_payload["status"]
    slot["identity_state"] = identity_payload["identity_state"]
    slot["identity_confidence"] = identity_payload["identity_confidence"]
    slot["identity_unknown_reason"] = identity_payload["unknown_reason"]
    slot["matched_card_id"] = identity_payload["matched_card_id"]
    slot["identity_candidates"] = identity.get("identity_candidates", [])
    slot["character_id"] = identity.get("character_id", "unknown")
    slot["character_name"] = identity_payload["character_name"]
    slot["card_id"] = identity.get("card_id")
    slot["display_name"] = identity.get("display_name", "")
    slot["card_name"] = identity_payload["card_name"]
    slot["identity_display_name"] = identity.get("display_name", "")
    slot["identity_card_type"] = identity_payload["card_type"]
    slot["identity_source"] = identity.get("source")
    slot["identity_reason"] = identity.get("reason")
    slot["support_card"] = identity.get("support_card", {})
    slot["matched_template_path"] = identity.get("matched_template_path")
    slot["support_bonus_summary"] = identity.get("support_bonus_summary", {})
    slot["training_bonus_summary"] = identity.get("training_bonus_summary", {})
    slot["event_hooks"] = identity.get("event_hooks", [])
    slot["skill_hint_tags"] = identity.get("skill_hint_tags", [])
    slot["template_path"] = identity.get("template_path")
    slot["avatar_template_path"] = identity.get("avatar_template_path")
    slot["manual_status"] = identity_payload["manual_status"]
    slot["event_skill_notes"] = identity_payload["event_skill_notes"]
    slot["needs_manual_label"] = identity_payload["needs_manual_label"]
    slot["evidence_sources"] = identity_payload["evidence_sources"]
    slot["data_links"] = identity_payload["data_links"]
    slot["entity_kind"] = identity.get("entity_kind", "unknown_portrait")
    slot["is_effective_support"] = bool(identity.get("is_effective_support")) and (
        identity_payload["status"] == "known" and bool(identity_payload["matched_card_id"])
    )
    slot["confidence"] = round(max(slot.get("confidence", 0.0), identity_payload["confidence"]), 3)


def _make_slot(
    hooks,
    self,
    roi_image: np.ndarray,
    circle: _CircleCandidate,
    bar: _BarCandidate,
    roi: tuple[int, int, int, int],
    *,
    bond_bar_source: str,
) -> dict[str, Any]:
    avatar_bbox_roi = [
        max(0, circle.cx - circle.r),
        max(0, circle.cy - circle.r),
        min(roi_image.shape[1], circle.cx + circle.r),
        min(roi_image.shape[0], circle.cy + circle.r),
    ]
    badge = self._detect_badge(roi_image, circle)
    legacy_bond_bar_visual = self._summarize_bond_bar(roi_image, bar)
    bond_bar = hooks.measure_bond_bar(
        roi_image,
        (bar.x1, bar.y1, bar.x2, bar.y2),
        source=bond_bar_source,
    )
    confidence = 0.55
    if legacy_bond_bar_visual:
        confidence += 0.2
    if badge["badge_kind"] != "none":
        confidence += 0.1
    if circle.band_score > 0.55:
        confidence += 0.1
    avatar_bbox = self._map_bbox_to_original(avatar_bbox_roi, roi)
    hint_badge_bbox_roi = self._normalize_badge_bbox(
        badge.get("badge_bbox_roi"),
        roi_image.shape[1],
        roi_image.shape[0],
    )
    hint_badge_bbox = (
        self._map_bbox_to_original(hint_badge_bbox_roi, roi)
        if badge["hint_badge"] and hint_badge_bbox_roi is not None
        else None
    )
    hint_badge_evidence = (
        {
            "bbox": hint_badge_bbox,
            "bbox_roi": hint_badge_bbox_roi,
            "crop_path": None,
            "kind": badge["badge_kind"],
            "reason": badge["badge_reason"],
        }
        if badge["hint_badge"] and hint_badge_bbox_roi is not None
        else None
    )
    portrait_visual_evidence = self._portrait_visual_evidence(
        roi_image,
        avatar_bbox_roi,
    )
    return {
        "slot": 0,
        "bbox": avatar_bbox,
        "bbox_roi": avatar_bbox_roi,
        "character_id": "unknown",
        "character_name": "unknown",
        "card_id": None,
        "identity": {"status": "unknown", "matched_card_id": None, "confidence": 0.0},
        "identity_status": "unknown",
        "identity_state": "unknown_identity",
        "matched_card_id": None,
        "identity_candidates": [],
        "identity_display_name": "",
        "identity_card_type": "unknown",
        "evidence_sources": [],
        "data_links": {"events": [], "skills": [], "hints": []},
        "support_bonus_summary": {},
        "training_bonus_summary": {},
        "event_hooks": [],
        "skill_hint_tags": [],
        "template_path": None,
        "avatar_template_path": None,
        "confidence": round(min(confidence, 0.98), 3),
        "bond_bar": bond_bar,
        "bond_bar_source": bond_bar_source,
        "legacy_bond_bar_visual": legacy_bond_bar_visual,
        "hint_badge": badge["hint_badge"],
        "event_or_skill_hint_possible": badge["hint_badge"],
        "hint_badge_bbox": hint_badge_bbox,
        "hint_badge_bbox_roi": hint_badge_bbox_roi if badge["hint_badge"] else None,
        "hint_badge_crop_path": None,
        "hint_badge_evidence": hint_badge_evidence,
        "badge_kind": badge["badge_kind"],
        "badge_reason": badge["badge_reason"],
        "portrait_visual_evidence": portrait_visual_evidence,
        "source": "cv_heuristic",
    }


def _portrait_visual_evidence(
    hooks,
    roi_image: np.ndarray,
    bbox: list[int],
) -> dict[str, Any]:
    x1, y1, x2, y2 = bbox
    crop = roi_image[y1:y2, x1:x2]
    if crop.size == 0:
        return {
            "accepted": False,
            "diameter_ratio": 0.0,
            "skin_fraction": 0.0,
            "luminance_std": 0.0,
        }
    height, width = crop.shape[:2]
    roi_width = roi_image.shape[1]
    diameter_ratio = min(height, width) / roi_width if roi_width > 0 else 0.0
    yy, xx = hooks.np.ogrid[:height, :width]
    radius = min(height, width) * 0.37
    mask = (
        (xx - ((width - 1) / 2.0)) ** 2
        + (yy - ((height - 1) / 2.0)) ** 2
        <= radius ** 2
    )
    if int(mask.sum()) < 16:
        return {
            "accepted": False,
            "diameter_ratio": 0.0,
            "skin_fraction": 0.0,
            "luminance_std": 0.0,
        }
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2GRAY)
    skin = (
        (hsv[:, :, 0] <= 25)
        & (hsv[:, :, 1] >= 25)
        & (hsv[:, :, 1] <= 190)
        & (hsv[:, :, 2] >= 100)
        & mask
    )
    skin_fraction = float(skin.sum() / mask.sum())
    luminance_std = float(gray[mask].std())
    accepted = diameter_ratio >= 0.4 and (
        skin_fraction >= 0.18
        or (skin_fraction >= 0.09 and luminance_std >= 50.0)
    )
    return {
        "accepted": bool(accepted),
        "diameter_ratio": round(diameter_ratio, 3),
        "skin_fraction": round(skin_fraction, 3),
        "luminance_std": round(luminance_std, 3),
    }
