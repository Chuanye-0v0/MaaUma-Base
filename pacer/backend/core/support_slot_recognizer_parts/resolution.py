"""Recognize native slots and reconcile them with scaled template geometry."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.support_slot_recognizer import _CircleCandidate


def recognize_array(
    hooks,
    self,
    image: np.ndarray,
    *,
    image_path: str | Path | None = None,
    debug_output_dir: str | Path | None = None,
) -> dict[str, Any]:
    if image is None or image.size == 0:
        raise ValueError("empty_image")

    height, width = image.shape[:2]
    if (width, height) == (hooks.REF_W, hooks.REF_H):
        canonical = hooks.cv2.resize(image, (hooks.REF_W // 2, hooks.REF_H // 2), interpolation=hooks.cv2.INTER_AREA)
        result = self.recognize_array(canonical, image_path=image_path)
        native_result = self._recognize_native_resolution(image, image_path=image_path)
        if self._prefer_native_single_slot_result(result, native_result):
            return native_result
        self._reconcile_exact_template_slots(canonical, result, image_path=image_path)
        for slot in result.get("support_slots", []):
            for key in ("bbox", "hint_badge_bbox"):
                bbox = slot.get(key)
                if isinstance(bbox, list) and len(bbox) == 4:
                    slot[key] = [int(value * 2) for value in bbox]
            evidence = slot.get("hint_badge_evidence")
            if isinstance(evidence, dict):
                bbox = evidence.get("bbox")
                if isinstance(bbox, list) and len(bbox) == 4:
                    evidence["bbox"] = [int(value * 2) for value in bbox]
        result["image"] = str(image_path) if image_path is not None else ""
        result["image_size"] = [width, height]
        result["roi"] = list(self.compute_roi(width, height))
        return result

    roi = self.compute_roi(width, height)
    x1, y1, x2, y2 = roi
    roi_image = image[y1:y2, x1:x2]
    circles = self._detect_avatar_candidates(roi_image)
    bars = self._detect_bond_bars(roi_image)
    slots = self._build_slots(roi_image, circles, bars, roi)

    hint_count = sum(1 for slot in slots if slot["hint_badge"])
    identity_candidates = self._collect_identity_candidates(slots)
    friendship = self._legacy_friendship_from_slots(slots)
    entity_counts = self._summarize_entity_counts(slots)
    result = {
        "image": str(image_path) if image_path is not None else "",
        "image_size": [width, height],
        "roi": list(roi),
        "source": "cv_heuristic",
        "support_slots": slots,
        "support_count": len(slots),
        **entity_counts,
        "hint_count": hint_count,
        "red_dot_count": hint_count,
        "identity_candidates": identity_candidates,
        "support_slot_summary": {
            "count": len(slots),
            **entity_counts,
            "red_dot_count": hint_count,
            "identity_candidates": identity_candidates,
        },
        "friendship": friendship,
    }
    if self._reconcile_scaled_template_geometry_slots(image, result):
        return result
    if debug_output_dir is not None:
        self._write_debug_artifacts(
            image=image,
            roi=roi,
            roi_image=roi_image,
            circles=circles,
            bars=bars,
            result=result,
            debug_output_dir=hooks.Path(debug_output_dir),
        )
    return result


def _recognize_native_resolution(
    self,
    image: np.ndarray,
    *,
    image_path: str | Path | None,
) -> dict[str, Any]:
    height, width = image.shape[:2]
    roi = self.compute_roi(width, height)
    x1, y1, x2, y2 = roi
    roi_image = image[y1:y2, x1:x2]
    circles = self._detect_avatar_candidates(roi_image)
    bars = self._detect_bond_bars(roi_image)
    slots = self._build_slots(roi_image, circles, bars, roi)
    hint_count = sum(1 for slot in slots if slot["hint_badge"])
    entity_counts = self._summarize_entity_counts(slots)
    identity_candidates = self._collect_identity_candidates(slots)
    return {
        "image": str(image_path) if image_path is not None else "",
        "image_size": [width, height],
        "roi": list(roi),
        "source": "cv_heuristic",
        "support_slots": slots,
        "support_count": len(slots),
        **entity_counts,
        "hint_count": hint_count,
        "red_dot_count": hint_count,
        "identity_candidates": identity_candidates,
        "support_slot_summary": {
            "count": len(slots),
            **entity_counts,
            "red_dot_count": hint_count,
            "identity_candidates": identity_candidates,
        },
        "friendship": self._legacy_friendship_from_slots(slots),
    }


def _prefer_native_single_slot_result(
    hooks,
    canonical: dict[str, Any],
    native: dict[str, Any],
) -> bool:
    # A canonical frame with verified template evidence has more precise
    # identity/portrait geometry than the native heuristic.  Do not let a
    # coarser native pass replace it just because it found an extra circle.
    if canonical.get("source") == "template_geometry_fusion":
        return False
    canonical_count = int(canonical.get("support_count", 0))
    native_count = int(native.get("support_count", 0))
    if canonical_count == 0 and native_count == 1:
        native_slots = native.get("support_slots")
        # Synthetic callers exercise the count-level contract only.  A
        # real native singleton without a hint must also sit in the upper
        # avatar band; this rejects lower-panel circular controls.
        if not isinstance(native_slots, list):
            return True
        if any(slot.get("hint_badge") for slot in native_slots if isinstance(slot, dict)):
            return True
        roi = native.get("roi")
        if not isinstance(roi, list) or len(roi) != 4 or not native_slots:
            return False
        bbox = native_slots[0].get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            return False
        return (
            bbox[1] < roi[1] + ((roi[3] - roi[1]) * 0.25)
            and not hooks.SupportSlotRecognizer._is_unsupported_inferred_slot(native_slots[0])
        )
    if (
        canonical_count > 0
        and native_count > canonical_count
        and not any(
            hooks.SupportSlotRecognizer._is_unsupported_inferred_slot(slot)
            for slot in native.get("support_slots", [])
            if isinstance(slot, dict)
        )
        and all(
            slot.get("badge_kind") != "bond_heart"
            for slot in native.get("support_slots", [])
            if isinstance(slot, dict)
        )
    ):
        return True
    if canonical_count != 1 or native_count != 1:
        return False
    canonical_slot = canonical.get("support_slots", [{}])[0]
    native_slot = native.get("support_slots", [{}])[0]
    if canonical_slot.get("template_match_confidence"):
        return False
    return canonical_slot.get("badge_kind") != native_slot.get("badge_kind")


def _is_unsupported_inferred_slot(slot: dict[str, Any]) -> bool:
    if slot.get("bond_bar_source") != "inferred":
        return False
    return not (
        slot.get("hint_badge") is True
        or slot.get("badge_kind") == "bond_heart"
        or bool(slot.get("matched_card_id"))
        or bool(slot.get("template_match_confidence"))
        or bool((slot.get("portrait_visual_evidence") or {}).get("accepted"))
    )


def _reconcile_scaled_template_geometry_slots(
    self,
    image: np.ndarray,
    result: dict[str, Any],
) -> bool:
    """Associate scaled template evidence without replacing detector slots.

        Verified templates can name an already-detected portrait.  They may
        create slots only when the detector produced no slots at all and each
        added slot also overlaps independent circle geometry.  This keeps
        portrait counting separate from identity matching.
        """
    roi = self.compute_roi(image.shape[1], image.shape[0])
    find_matches = getattr(self._identity_matcher, "find_scaled_template_matches", None)
    if not callable(find_matches):
        return False
    matches = find_matches(
        image,
        # Template localization is an identity override, not a loose
        # candidate search.  Keep it above the 0.95 verified threshold;
        # lower scores remain dashboard candidates and never become
        # effective support identities.
        minimum_score=0.95,
        search_bbox=list(roi),
    )
    if not matches:
        return False

    roi_image = image[roi[1]:roi[3], roi[0]:roi[2]]
    geometry_candidates = self._detect_template_geometry_candidates(roi_image)
    existing_slots = result.get("support_slots")
    if isinstance(existing_slots, list) and existing_slots:
        self._apply_scaled_template_identity_overlays(
            roi_image,
            roi,
            existing_slots,
            matches,
            geometry_candidates,
        )
        self._refresh_result_slots(result, existing_slots)
        return False

    slots: list[dict[str, Any]] = []
    used_geometry: set[int] = set()
    used_entities: set[tuple[str, str]] = set()
    for match in sorted(matches, key=lambda item: item["template_match_confidence"], reverse=True):
        identity = match["identity"]
        entity_key = self._identity_entity_key(identity)
        if entity_key is None or entity_key in used_entities:
            continue
        geometry_index, geometry = self._find_overlapping_template_geometry(
            geometry_candidates,
            roi,
            match["bbox"],
            used_geometry,
        )
        if geometry is None:
            continue
        slot = self._make_slot(
            roi_image,
            geometry,
            self._infer_bond_bar(roi_image, geometry),
            roi,
            bond_bar_source="inferred",
        )
        slot["bbox"] = list(match["bbox"])
        slot["bbox_roi"] = [
            match["bbox"][0] - roi[0],
            match["bbox"][1] - roi[1],
            match["bbox"][2] - roi[0],
            match["bbox"][3] - roi[1],
        ]
        self._apply_identity_match(slot, identity)
        slot["source"] = "template_geometry_fusion"
        slot["template_match_confidence"] = match["template_match_confidence"]
        slot["template_match_path"] = match["template_path"]
        slot["template_scale"] = match["template_scale"]
        slot["identity_template_bbox"] = list(match["bbox"])
        slot["avatar_geometry"] = {
            "kind": "hough_circle",
            "center": [geometry.cx + roi[0], geometry.cy + roi[1]],
            "radius": geometry.r,
            "band_score": round(float(geometry.band_score), 3),
        }
        slots.append(slot)
        used_geometry.add(geometry_index)
        used_entities.add(entity_key)

    if not slots:
        return False
    self._apply_full_roi_hint_badges(roi_image, slots, roi)
    self._refresh_result_slots(result, slots)
    result["source"] = "template_geometry_fusion"
    return True


def _apply_scaled_template_identity_overlays(
    self,
    roi_image: np.ndarray,
    roi: tuple[int, int, int, int],
    slots: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    geometry_candidates: list[_CircleCandidate],
) -> None:
    """Write verified identities onto existing slots using one-to-one geometry."""
    used_slots: set[int] = set()
    used_entities: set[tuple[str, str]] = set()
    matched_slots: list[dict[str, Any]] = []
    for match in sorted(matches, key=lambda item: item["template_match_confidence"], reverse=True):
        identity = match["identity"]
        entity_key = self._identity_entity_key(identity)
        if entity_key is None or entity_key in used_entities:
            continue
        geometry_index, geometry = self._find_overlapping_template_geometry(
            geometry_candidates,
            roi,
            match["bbox"],
            set(),
        )
        if geometry_index < 0 or geometry is None:
            continue
        candidates = [
            (index, slot)
            for index, slot in enumerate(slots)
            if index not in used_slots
            and (
                self._slot_overlaps_template_geometry(slot, match["bbox"])
                or self._slot_is_near_circle_geometry(slot, geometry, roi)
            )
        ]
        if not candidates:
            continue
        slot_index, slot = max(
            candidates,
            key=lambda item: self._slot_template_overlap_score(item[1], match["bbox"]),
        )
        self._apply_identity_match(slot, identity)
        slot["template_match_confidence"] = match["template_match_confidence"]
        slot["template_match_path"] = match["template_path"]
        slot["template_scale"] = match["template_scale"]
        slot["identity_template_bbox"] = list(match["bbox"])
        slot["avatar_geometry"] = {
            "kind": "hough_circle",
            "center": [geometry.cx + roi[0], geometry.cy + roi[1]],
            "radius": geometry.r,
            "band_score": round(float(geometry.band_score), 3),
        }
        used_slots.add(slot_index)
        used_entities.add(entity_key)
        matched_slots.append(slot)

    if matched_slots:
        self._correct_verified_template_hint_badges(roi_image, matched_slots, roi)


def _detect_template_geometry_candidates(hooks, self, roi_image: np.ndarray) -> list[_CircleCandidate]:
    gray = hooks.cv2.medianBlur(hooks.cv2.cvtColor(roi_image, hooks.cv2.COLOR_BGR2GRAY), 5)
    scale = roi_image.shape[1] / 320.0
    circles = hooks.cv2.HoughCircles(
        gray,
        hooks.cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(26, int(52 * scale)),
        param1=80,
        param2=24,
        minRadius=max(14, int(36 * scale)),
        maxRadius=max(24, int(76 * scale)),
    )
    if circles is None:
        return []
    max_y = int(roi_image.shape[0] * 0.65)
    candidates: list[_CircleCandidate] = []
    for raw in hooks.np.round(circles[0]).astype(int):
        cx, cy, radius = (int(raw[0]), int(raw[1]), int(raw[2]))
        if cx < int(roi_image.shape[1] * 0.2):
            continue
        if cy < int(max(36, 44 * scale)) or cy > max_y:
            continue
        candidates.append(
            hooks._CircleCandidate(
                cx=cx,
                cy=cy,
                r=radius,
                band_score=self._band_score(roi_image, cx, cy, radius),
            )
        )
    return candidates


def _find_overlapping_template_geometry(
    candidates: list[_CircleCandidate],
    roi: tuple[int, int, int, int],
    template_bbox: list[int],
    used_indices: set[int],
) -> tuple[int, _CircleCandidate | None]:
    best_index = -1
    best_candidate: _CircleCandidate | None = None
    best_score = 0.0
    template_area = max(1, (template_bbox[2] - template_bbox[0]) * (template_bbox[3] - template_bbox[1]))
    for index, circle in enumerate(candidates):
        if index in used_indices:
            continue
        circle_bbox = [
            roi[0] + circle.cx - circle.r,
            roi[1] + circle.cy - circle.r,
            roi[0] + circle.cx + circle.r,
            roi[1] + circle.cy + circle.r,
        ]
        intersection_width = max(0, min(circle_bbox[2], template_bbox[2]) - max(circle_bbox[0], template_bbox[0]))
        intersection_height = max(0, min(circle_bbox[3], template_bbox[3]) - max(circle_bbox[1], template_bbox[1]))
        overlap = (intersection_width * intersection_height) / template_area
        if overlap >= 0.35 and overlap > best_score:
            best_index = index
            best_candidate = circle
            best_score = overlap
    return best_index, best_candidate


def _reconcile_exact_template_slots(
    self,
    image: np.ndarray,
    result: dict[str, Any],
    *,
    image_path: str | Path | None,
) -> None:
    roi = self.compute_roi(image.shape[1], image.shape[0])
    matches = self._identity_matcher.find_exact_template_matches(
        image,
        minimum_score=0.98,
        search_bbox=list(roi),
    )
    if not matches:
        return

    slots = result.get("support_slots", [])
    if not isinstance(slots, list):
        return
    roi_image = image[roi[1]:roi[3], roi[0]:roi[2]]
    circles = self._detect_avatar_candidates(roi_image)
    assignments: list[tuple[float, float, dict[str, Any], dict[str, Any], _CircleCandidate | None]] = []
    for match in matches:
        candidate_slots = [
            slot for slot in slots if self._slot_overlaps_template_geometry(slot, match["bbox"])
        ]
        geometry_circle = self._circle_overlapping_template(circles, roi, match["bbox"])
        if not candidate_slots and geometry_circle is not None:
            candidate_slots = [
                slot
                for slot in slots
                if self._slot_is_near_circle_geometry(slot, geometry_circle, roi)
            ]
        if not candidate_slots and geometry_circle is None:
            continue
        slot = (
            max(
                candidate_slots,
                key=lambda item: self._slot_template_overlap_score(item, match["bbox"]),
            )
            if candidate_slots
            else None
        )
        geometry_score = (
            self._slot_template_overlap_score(slot, match["bbox"])
            if slot is not None
            else 0.35
        )
        assignments.append(
            (
                float(match["template_match_confidence"]) + geometry_score,
                geometry_score,
                match,
                slot,
                geometry_circle,
            )
        )

    assigned_entity_keys: set[tuple[str, str]] = set()
    assigned_slot_ids: set[int] = set()
    for _, _, match, slot, geometry_circle in sorted(assignments, key=lambda item: (item[0], item[1]), reverse=True):
        identity = match["identity"]
        entity_key = self._identity_entity_key(identity)
        if entity_key is not None and entity_key in assigned_entity_keys:
            if slot is not None and id(slot) not in assigned_slot_ids:
                self._mark_slot_unresolved_duplicate_entity(slot, match)
            continue
        if slot is not None and id(slot) in assigned_slot_ids:
            continue
        if slot is None:
            if geometry_circle is None:
                continue
            slot = self._make_slot(
                roi_image,
                geometry_circle,
                self._infer_bond_bar(roi_image, geometry_circle),
                roi,
                bond_bar_source="inferred",
            )
            slots.append(slot)
        self._apply_identity_match(slot, identity)
        slot["template_match_confidence"] = match["template_match_confidence"]
        slot["template_match_path"] = match["template_path"]
        slot["identity_template_bbox"] = list(match["bbox"])
        assigned_slot_ids.add(id(slot))
        if entity_key is not None:
            assigned_entity_keys.add(entity_key)

    self._refresh_result_slots(result, slots)
