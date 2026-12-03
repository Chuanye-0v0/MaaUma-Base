"""Locate and verify hint badges on recognized support portraits."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.support_slot_recognizer import _CircleCandidate


def _correct_verified_template_hint_badges(
    self,
    roi_image: np.ndarray,
    slots: list[dict[str, Any]],
    roi: tuple[int, int, int, int],
) -> None:
    """Confirm red exclamation evidence without discarding other hint icons."""
    badges = self._detect_full_roi_hint_badges(roi_image)
    for slot in slots:
        matched_badge = self._full_roi_badge_for_slot(slot, badges, roi)
        if matched_badge is not None:
            self._set_full_roi_hint_badge(slot, matched_badge, roi)
            continue
        if slot.get("badge_kind") == "hint_exclamation" and self._legacy_hint_bbox_is_red(roi_image, slot, roi):
            slot["hint_badge"] = False
            slot["event_or_skill_hint_possible"] = False
            slot["hint_badge_bbox"] = None
            slot["hint_badge_bbox_roi"] = None
            slot["hint_badge_evidence"] = None
            slot["badge_kind"] = "none"
            slot["badge_reason"] = "unverified_red_exclamation_geometry"


def _legacy_hint_bbox_is_red(
    hooks,
    roi_image: np.ndarray,
    slot: dict[str, Any],
    roi: tuple[int, int, int, int],
) -> bool:
    bbox = slot.get("hint_badge_bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        return False
    x1 = max(0, int(bbox[0] - roi[0]))
    y1 = max(0, int(bbox[1] - roi[1]))
    x2 = min(roi_image.shape[1], int(bbox[2] - roi[0]))
    y2 = min(roi_image.shape[0], int(bbox[3] - roi[1]))
    if x2 <= x1 or y2 <= y1:
        return False
    hsv = hooks.cv2.cvtColor(roi_image[y1:y2, x1:x2], hooks.cv2.COLOR_BGR2HSV)
    saturated = (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 100)
    red_or_pink = (hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 160)
    return bool(hooks.np.count_nonzero(saturated & red_or_pink) >= 80)


def _apply_full_roi_hint_badges(
    self,
    roi_image: np.ndarray,
    slots: list[dict[str, Any]],
    roi: tuple[int, int, int, int],
) -> None:
    badges = self._detect_full_roi_hint_badges(roi_image)
    for slot in slots:
        slot["hint_badge"] = False
        slot["event_or_skill_hint_possible"] = False
        slot["hint_badge_bbox"] = None
        slot["hint_badge_bbox_roi"] = None
        slot["hint_badge_evidence"] = None
        slot["badge_kind"] = "none"
        slot["badge_reason"] = "no_full_roi_hint_badge"
        badge = self._full_roi_badge_for_slot(slot, badges, roi)
        if badge is not None:
            self._set_full_roi_hint_badge(slot, badge, roi)


def _confirm_legacy_hint_badges(
    self,
    roi_image: np.ndarray,
    slots: list[dict[str, Any]],
    roi: tuple[int, int, int, int],
) -> None:
    """Require full red-exclamation evidence before promoting legacy candidates."""
    badges = self._detect_full_roi_hint_badges(roi_image)
    for slot in slots:
        if not slot.get("hint_badge") or slot.get("badge_kind") not in {
            "hint_icon",
            "hint_exclamation",
        }:
            continue
        badge = self._full_roi_badge_for_slot(slot, badges, roi)
        if badge is not None:
            self._set_full_roi_hint_badge(slot, badge, roi)
            continue
        slot["hint_badge"] = False
        slot["event_or_skill_hint_possible"] = False
        slot["hint_badge_bbox"] = None
        slot["hint_badge_bbox_roi"] = None
        slot["hint_badge_evidence"] = None
        slot["badge_kind"] = "unverified_colored_icon"
        slot["badge_reason"] = "legacy_candidate_missing_red_exclamation_geometry"


def _full_roi_badge_for_slot(
    slot: dict[str, Any],
    badges: list[dict[str, Any]],
    roi: tuple[int, int, int, int],
) -> dict[str, Any] | None:
    template_bbox = slot.get("identity_template_bbox")
    if isinstance(template_bbox, list) and len(template_bbox) == 4:
        slot_bbox = [
            template_bbox[0] - roi[0],
            template_bbox[1] - roi[1],
            template_bbox[2] - roi[0],
            template_bbox[3] - roi[1],
        ]
    else:
        slot_bbox = slot.get("bbox_roi")
    if not isinstance(slot_bbox, list) or len(slot_bbox) != 4:
        bbox = slot.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            return None
        slot_bbox = [
            bbox[0] - roi[0],
            bbox[1] - roi[1],
            bbox[2] - roi[0],
            bbox[3] - roi[1],
        ]
    center_x = (slot_bbox[0] + slot_bbox[2]) / 2.0
    width = slot_bbox[2] - slot_bbox[0]
    height = slot_bbox[3] - slot_bbox[1]
    for badge in badges:
        bbox = badge["bbox_roi"]
        badge_center_x = (bbox[0] + bbox[2]) / 2.0
        badge_center_y = (bbox[1] + bbox[3]) / 2.0
        if badge_center_x < center_x + (width * 0.25):
            continue
        if badge_center_y < slot_bbox[1] - (height * 0.35):
            continue
        if badge_center_y > slot_bbox[1] + (height * 0.6):
            continue
        return badge
    return None


def _set_full_roi_hint_badge(
    self,
    slot: dict[str, Any],
    badge: dict[str, Any],
    roi: tuple[int, int, int, int],
) -> None:
    bbox = badge["bbox_roi"]
    absolute_bbox = self._map_bbox_to_original(bbox, roi)
    slot["hint_badge"] = True
    slot["event_or_skill_hint_possible"] = True
    slot["hint_badge_bbox"] = absolute_bbox
    slot["hint_badge_bbox_roi"] = bbox
    slot["hint_badge_evidence"] = {
        "bbox": absolute_bbox,
        "bbox_roi": bbox,
        "crop_path": None,
        "kind": "hint_exclamation",
        "reason": "full_roi_red_exclamation_geometry",
    }
    slot["badge_kind"] = "hint_exclamation"
    slot["badge_reason"] = "full_roi_red_exclamation_geometry"


def _detect_full_roi_hint_badges(hooks, roi_image: np.ndarray) -> list[dict[str, Any]]:
    hsv = hooks.cv2.cvtColor(roi_image, hooks.cv2.COLOR_BGR2HSV)
    scale = roi_image.shape[1] / 320.0
    red_mask = (
        (((hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 160))
        & (hsv[:, :, 1] >= 120)
        & (hsv[:, :, 2] >= 100))
        .astype(hooks.np.uint8)
        * 255
    )
    count, _, stats, _ = hooks.cv2.connectedComponentsWithStats(red_mask, 8)
    badges: list[dict[str, Any]] = []
    for index in range(1, count):
        x, y, width, height, area = [int(value) for value in stats[index]]
        if (
            area < int(500 * scale * scale)
            or width < int(30 * scale)
            or height < int(30 * scale)
        ):
            continue
        aspect = width / max(float(height), 1.0)
        if aspect < 0.8 or aspect > 1.2:
            continue
        patch_hsv = hsv[y:y + height, x:x + width]
        white_mask = (
            ((patch_hsv[:, :, 1] <= 65) & (patch_hsv[:, :, 2] >= 190)).astype(hooks.np.uint8) * 255
        )
        white_count, _, white_stats, _ = hooks.cv2.connectedComponentsWithStats(white_mask, 8)
        stems: list[tuple[int, int, int, int]] = []
        dots: list[tuple[int, int, int, int]] = []
        for white_index in range(1, white_count):
            white_x, white_y, white_width, white_height, white_area = [
                int(value) for value in white_stats[white_index]
            ]
            if (
                int(8 * scale) <= white_width <= int(23 * scale)
                and white_height >= int(18 * scale)
                and white_height >= int(white_width * 1.35)
                and white_area >= int(120 * scale * scale)
            ):
                stems.append((white_x, white_y, white_width, white_height))
            elif (
                max(2, int(4 * scale)) <= white_width <= int(18 * scale)
                and max(2, int(3 * scale)) <= white_height <= int(14 * scale)
                and white_area >= max(6, int(15 * scale * scale))
            ):
                dots.append((white_x, white_y, white_width, white_height))

        has_exclamation_topology = any(
            abs((dot_x + (dot_width / 2.0)) - (stem_x + (stem_width / 2.0)))
            <= max(5 * scale, stem_width * 0.8)
            and stem_y + stem_height - max(2, int(3 * scale))
            <= dot_y
            <= stem_y + stem_height + int(12 * scale)
            for stem_x, stem_y, stem_width, stem_height in stems
            for dot_x, dot_y, dot_width, dot_height in dots
        )
        if has_exclamation_topology:
            badges.append(
                {
                    "bbox_roi": [x, y, x + width, y + height],
                    "confidence": round(min(0.99, 0.7 + (area / 10000.0)), 3),
                }
            )
    return sorted(badges, key=lambda badge: (badge["bbox_roi"][1], badge["bbox_roi"][0]))


def _detect_badge(self, roi_image: np.ndarray, circle: _CircleCandidate) -> dict[str, Any]:
    left_badge = self._detect_badge_region(roi_image, circle, side="left")
    right_badge = self._detect_badge_region(roi_image, circle, side="right")

    split_like_same_badge = (
        left_badge["badge_kind"] == "hint_icon"
        and right_badge["badge_kind"] == "hint_exclamation"
        and left_badge.get("_dominant_hue") is not None
        and right_badge.get("_dominant_hue") is not None
        and abs(int(left_badge["_dominant_hue"]) - int(right_badge["_dominant_hue"])) <= 6
        and left_badge.get("_component_top") is not None
        and right_badge.get("_component_top") is not None
        and abs(int(left_badge["_component_top"]) - int(right_badge["_component_top"])) <= max(10, int(circle.r * 0.18))
        and int(left_badge["_component_top"]) <= (circle.cy - circle.r - max(12, int(circle.r * 0.2)))
        and int(right_badge["_component_top"]) <= (circle.cy - circle.r - max(12, int(circle.r * 0.2)))
        and self._is_header_band_circle(roi_image, circle)
        and right_badge.get("_component_left") is not None
    )
    if split_like_same_badge:
        large_header_artifact = (circle.r / max(float(roi_image.shape[1]), 1.0)) >= 0.18
        if (
            large_header_artifact
            and int(right_badge["_component_left"]) <= circle.cx + max(8, int(circle.r * 0.25))
        ):
            return {
                "hint_badge": False,
                "badge_kind": "none",
                "badge_reason": "split_header_badge_false_positive",
            }
        return left_badge

    if right_badge["badge_kind"] == "hint_exclamation":
        reason_parts = [right_badge["badge_reason"]]
        if left_badge["badge_kind"] != "none":
            reason_parts.append(left_badge["badge_reason"])
        return {
            "hint_badge": True,
            "badge_kind": "hint_exclamation",
            "badge_reason": ";".join(part for part in reason_parts if part),
            "badge_bbox_roi": right_badge.get("badge_bbox_roi"),
        }
    if left_badge["badge_kind"] != "none":
        if (
            left_badge["badge_kind"] == "hint_icon"
            and left_badge.get("_component_top") is not None
            and left_badge.get("_dominant_hue") is not None
            and 120 <= int(left_badge["_dominant_hue"]) <= 155
            and self._is_header_band_circle(roi_image, circle)
            and int(left_badge["_component_top"]) < circle.cy - circle.r - max(12, int(circle.r * 0.2))
        ):
            return {
                "hint_badge": False,
                "badge_kind": "none",
                "badge_reason": "top_header_badge_false_positive",
            }
        return left_badge
    if right_badge["badge_kind"] != "none":
        return right_badge
    return {
        "hint_badge": False,
        "badge_kind": "none",
        "badge_reason": "no_badge_detected",
    }


def _detect_badge_region(
    hooks,
    self,
    roi_image: np.ndarray,
    circle: _CircleCandidate,
    *,
    side: str,
) -> dict[str, Any]:
    scale = roi_image.shape[1] / 320.0
    if side == "left":
        x1 = max(0, circle.cx - circle.r - int(24 * scale))
        x2 = min(roi_image.shape[1], circle.cx + circle.r // 3)
        y1 = max(0, circle.cy - circle.r - int(20 * scale))
        y2 = min(roi_image.shape[0], circle.cy + circle.r // 3)
    else:
        x1 = max(0, circle.cx - circle.r // 3)
        x2 = min(roi_image.shape[1], circle.cx + circle.r + int(28 * scale))
        y1 = max(0, circle.cy - circle.r - int(24 * scale))
        y2 = min(roi_image.shape[0], circle.cy + circle.r // 4)

    patch = roi_image[y1:y2, x1:x2]
    if patch.size == 0:
        return {
            "hint_badge": False,
            "badge_kind": "none",
            "badge_reason": f"{side}_empty_patch",
        }

    hsv = hooks.cv2.cvtColor(patch, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(patch, hooks.cv2.COLOR_BGR2GRAY)
    yy, xx = hooks.np.mgrid[y1:y2, x1:x2]
    dist = hooks.np.sqrt((xx - circle.cx) ** 2 + (yy - circle.cy) ** 2)
    outside_circle = dist >= (circle.r * 0.82)
    side_mask = (xx <= circle.cx) & (yy <= circle.cy) if side == "left" else (xx >= circle.cx) & (yy <= circle.cy)
    mask = (
        (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 110)
        & (gray < 245)
        & outside_circle
        & side_mask
    ).astype(hooks.np.uint8) * 255
    count, labels, stats, _ = hooks.cv2.connectedComponentsWithStats(mask, 8)
    largest = 0
    largest_index = -1
    for index in range(1, count):
        area = int(stats[index, hooks.cv2.CC_STAT_AREA])
        if area > largest:
            largest = area
            largest_index = index
    area_threshold = max(60, int(1200 * scale * scale))
    if largest < area_threshold or largest_index < 0:
        return {
            "hint_badge": False,
            "badge_kind": "none",
            "badge_reason": f"{side}_below_area_threshold:{largest}",
        }

    component = labels == largest_index
    hue_mask = component & (hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 120)
    if not hooks.np.any(hue_mask):
        return {
            "hint_badge": False,
            "badge_kind": "none",
            "badge_reason": f"{side}_no_colored_component",
            "_dominant_hue": None,
            "_component_top": None,
            "_component_left": None,
        }

    dominant_hue = int(hooks.np.bincount(hsv[:, :, 0][hue_mask], minlength=180).argmax())
    component_top = int(y1 + stats[largest_index, hooks.cv2.CC_STAT_TOP])
    component_left = int(x1 + stats[largest_index, hooks.cv2.CC_STAT_LEFT])
    component_bbox_roi = [
        int(x1 + stats[largest_index, hooks.cv2.CC_STAT_LEFT]),
        int(y1 + stats[largest_index, hooks.cv2.CC_STAT_TOP]),
        int(x1 + stats[largest_index, hooks.cv2.CC_STAT_LEFT] + stats[largest_index, hooks.cv2.CC_STAT_WIDTH]),
        int(y1 + stats[largest_index, hooks.cv2.CC_STAT_TOP] + stats[largest_index, hooks.cv2.CC_STAT_HEIGHT]),
    ]
    if side == "left":
        if dominant_hue <= 6:
            return {
                "hint_badge": False,
                "badge_kind": "bond_heart",
                "badge_reason": f"left_top_warm_heart_like:h{dominant_hue}",
                "badge_bbox_roi": component_bbox_roi,
                "_dominant_hue": dominant_hue,
                "_component_top": component_top,
                "_component_left": component_left,
            }
        return {
            "hint_badge": True,
            "badge_kind": "hint_icon",
            "badge_reason": f"left_top_colored_hint_like:h{dominant_hue}",
            "badge_bbox_roi": component_bbox_roi,
            "_dominant_hue": dominant_hue,
            "_component_top": component_top,
            "_component_left": component_left,
        }

    return {
        "hint_badge": True,
        "badge_kind": "hint_exclamation",
        "badge_reason": f"right_top_hint_like:h{dominant_hue}",
        "badge_bbox_roi": component_bbox_roi,
        "_dominant_hue": dominant_hue,
        "_component_top": component_top,
        "_component_left": component_left,
    }


def _normalize_badge_bbox(raw_bbox: Any, width: int, height: int) -> list[int] | None:
    if not isinstance(raw_bbox, list) or len(raw_bbox) != 4:
        return None
    try:
        x1, y1, x2, y2 = [int(value) for value in raw_bbox]
    except (TypeError, ValueError):
        return None
    x1 = max(0, min(width, x1))
    x2 = max(0, min(width, x2))
    y1 = max(0, min(height, y1))
    y2 = max(0, min(height, y2))
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]
