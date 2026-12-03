"""Identify Grand Masters fragments, inventory and active effects."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def _detect_fragment_color(hooks, self, img: np.ndarray, result: TrainingData) -> None:
    """检测碎片颜色。"""
    inventory_state = self._detect_grand_masters_inventory(img)
    reward = hooks.recognize_grand_masters_training_fragment(img)
    grand_masters: dict[str, Any] = {
        "mechanic": "fragments",
        "inventory_state": inventory_state,
        # These scenario-specific fields keep the global table separate
        # from the selected training card's prospective reward.
        "fragment_inventory": {
            "filled_slots": inventory_state["filled_slots"],
            "capacity": inventory_state["capacity"],
            "free_slots": inventory_state["free_slots"],
            "slots": [],
            "status": inventory_state["state"],
            "evidence": inventory_state["evidence"],
        },
        "wisdom_effect_active": None,
        "consumed_effect": {"status": "unknown"},
    }
    effect_active = self._looks_like_grand_masters_effect_active(img)
    if effect_active:
        grand_masters["wisdom_effect_active"] = True
        grand_masters["consumed_effect"] = {"status": "active"}
    color = reward["color"]["value"]
    kind = reward["kind"]["value"]
    count = reward["count"]["value"]
    reward_abstained = color is None or kind is None or count is None
    if (
        reward_abstained
        and self._grand_masters_legacy_fragment_gate
        == hooks.GRAND_MASTERS_LEGACY_FRAGMENT_GATE_V1
        and self._detect_grand_masters_selected_fragment(img, result)
    ):
        legacy = result.scenario_mechanics["grand_masters"]
        fragment = result.fragments[0]
        legacy["inventory_state"] = {
            "state": "unknown",
            "filled_slots": None,
            "capacity": 8,
            "free_slots": None,
            "confidence": 0.0,
            "evidence": {
                "reason": "legacy_fixture_inventory_not_authoritative",
                "observed_inventory_state": inventory_state,
            },
        }
        legacy["training_reward"] = fragment
        legacy["production"] = "selected_training_reward_legacy_crop"
        legacy["legacy_gate"] = hooks.GRAND_MASTERS_LEGACY_FRAGMENT_GATE_V1
        return
    if inventory_state["state"] == "full":
        state = "full"
        result.fragment_color = None
        result.fragment_stat = None
        result.fragment_available = False
        result.fragment_state = state
        result.fragment_count = inventory_state["filled_slots"]
        result.fragments = []
        grand_masters.update(
            {
                "state": state,
                "fragments": [],
                "production": "no_new_fragment",
                "wisdom_effect_active": False,
                "consumed_effect": {"status": "inactive"},
                "prospective_fragment_output": {
                    "status": "abstain",
                    "reason": "inventory_full_no_observed_new_output",
                },
            }
        )
        result.scenario_mechanics["grand_masters"] = grand_masters
        return

    if (
        isinstance(count, int)
        and (color is None or kind is None)
        and (color is not None or kind is not None or not effect_active)
    ):
        accepted_confidences = [reward["count"]["confidence"]]
        if color is not None:
            accepted_confidences.append(reward["color"]["confidence"])
        if kind is not None:
            accepted_confidences.append(reward["kind"]["confidence"])
        confidence = min(accepted_confidences)
        fragment_color = color if color is not None else "unknown"
        fragment_kind = kind if kind is not None else "unknown"
        fragment = {
            "color": fragment_color,
            "stat": fragment_kind,
            "kind": fragment_kind,
            "count": count,
            "confidence": round(float(confidence), 3),
            "source_crop": {
                "source": "grand_masters_selected_training_fragment",
                "roi": reward["evidence"]["badge_roi"],
                "coordinate_space": reward["evidence"]["coordinate_space"],
            },
            "evidence": reward,
        }
        result.fragment_color = color
        result.fragment_stat = None
        result.fragment_available = True
        result.fragment_state = "available"
        result.fragment_count = count
        result.fragments = [fragment]
        grand_masters.update(
            {
                "state": "available",
                "fragments": [fragment],
                "production": "selected_training_reward_partial",
                "prospective_fragment_output": {
                    "status": "partial",
                    "color": fragment_color,
                    "kind": fragment_kind,
                    "count": count,
                    "evidence": fragment["source_crop"],
                },
            }
        )
        result.scenario_mechanics["grand_masters"] = grand_masters
        return

    if reward_abstained:
        if (
            inventory_state["state"] == "unknown"
            and effect_active
        ):
            result.fragment_color = None
            result.fragment_stat = None
            result.fragment_available = False
            result.fragment_state = "effect_active"
            result.fragment_count = None
            result.fragments = []
            grand_masters.update(
                {
                    "state": "effect_active",
                    "fragments": [],
                    "production": "effect_active_only",
                    "wisdom_effect_active": True,
                    "consumed_effect": {"status": "active"},
                    "prospective_fragment_output": {
                        "status": "abstain",
                        "reason": "effect_active_no_observed_new_output",
                    },
                }
            )
            result.scenario_mechanics["grand_masters"] = grand_masters
            return
        result.fragment_color = None
        result.fragment_stat = None
        result.fragment_available = False
        result.fragment_state = "unknown"
        result.fragment_count = None
        result.fragments = []
        grand_masters.update(
            {
                "state": "unknown",
                "fragments": [],
                "production": "reward_abstained",
                "reward_evidence": reward["evidence"],
                "prospective_fragment_output": {
                    "status": "abstain",
                    "reason": "selected_training_reward_abstained",
                },
            }
        )
        result.scenario_mechanics["grand_masters"] = grand_masters
        return

    confidence = min(
        reward["color"]["confidence"],
        reward["kind"]["confidence"],
        reward["count"]["confidence"],
    )
    fragment = {
        "color": color,
        "stat": kind,
        "kind": kind,
        "count": count,
        "confidence": round(float(confidence), 3),
        "source_crop": {
            "source": "grand_masters_selected_training_fragment",
            "roi": reward["evidence"]["badge_roi"],
            "coordinate_space": reward["evidence"]["coordinate_space"],
        },
        "evidence": reward,
    }
    result.fragment_color = color
    result.fragment_stat = kind
    result.fragment_available = True
    result.fragment_state = "available"
    result.fragment_count = count
    result.fragments = [fragment]
    grand_masters.update(
        {
            "state": "available",
            "fragments": [fragment],
            "training_reward": fragment,
            "production": "selected_training_reward",
            "prospective_fragment_output": {
                "status": "accepted",
                "color": color,
                "kind": kind,
                "count": count,
                "evidence": fragment["source_crop"],
            },
        }
    )
    result.scenario_mechanics["grand_masters"] = grand_masters
    return


def _detect_grand_masters_inventory(hooks, img: np.ndarray) -> dict[str, Any]:
    """Read the left knowledge table without treating it as a reward."""
    height, width = img.shape[:2]
    source = img
    if width * 16 == height * 9 and (width, height) != (720, 1280):
        source = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    recognized = hooks._analyze_fragments(source)
    capacity = 8
    if recognized.get("abstained") or not isinstance(recognized.get("value"), int):
        return {
            "state": "unknown",
            "filled_slots": None,
            "capacity": capacity,
            "free_slots": None,
            "confidence": 0.0,
            "evidence": recognized.get("evidence", {}),
        }
    filled_slots = int(recognized["value"])
    return {
        "state": "full" if filled_slots >= capacity else "available",
        "filled_slots": filled_slots,
        "capacity": capacity,
        "free_slots": max(0, capacity - filled_slots),
        "confidence": recognized.get("confidence", 0.0),
        "evidence": recognized.get("evidence", {}),
    }


def _detect_grand_masters_selected_fragment(
    hooks,
    self, img: np.ndarray, result: TrainingData
) -> bool:
    training_type = result.training_type
    if training_type not in hooks._GM_SELECTED_FRAGMENT_ROIS:
        return False

    h, w = img.shape[:2]
    roi_table = (
        hooks._GM_SELECTED_FRAGMENT_CARD_ROIS
        if w < 600
        else hooks._GM_SELECTED_FRAGMENT_ROIS
    )
    rx0, ry0, rx1, ry1 = roi_table[training_type]
    x0, y0 = int(w * rx0), int(h * ry0)
    x1, y1 = int(w * rx1), int(h * ry1)
    if x1 <= x0 or y1 <= y0:
        return False
    crop = img[y0:y1, x0:x1]
    if crop.size == 0:
        return False

    color, confidence = self._classify_grand_masters_fragment_color(crop)
    if color is None or confidence < 0.20:
        return False
    stat = self._classify_grand_masters_fragment_stat(
        crop,
        training_type=training_type,
        color=color,
    )
    if stat is None:
        return False

    count = (
        2
        if self._looks_like_double_grand_masters_fragment(
            crop,
            training_type=training_type,
            color=color,
        )
        else 1
    )
    fragment = {
        "color": color,
        "stat": stat,
        "kind": stat,
        "count": count,
        "confidence": round(float(confidence), 3),
        "source_crop": {
            "source": "grand_masters_selected_training_fragment",
            "roi": [x0, y0, x1, y1],
            "coordinate_space": "image_pixels",
        },
    }
    result.fragment_color = color
    result.fragment_stat = stat
    result.fragment_available = True
    result.fragment_state = "available"
    result.fragment_count = count
    result.fragments = [fragment]
    result.scenario_mechanics["grand_masters"] = {
        "mechanic": "fragments",
        "state": "available",
        "fragments": [fragment],
    }
    return True


def _classify_grand_masters_fragment_color(
    hooks,
    crop: np.ndarray,
) -> tuple[str | None, float]:
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    masks = {
        "yellow": (hue >= 18) & (hue <= 42) & (sat > 80) & (val > 110),
        "red": (((hue <= 12) | (hue >= 170)) & (sat > 80) & (val > 110)),
        "blue": (hue >= 88) & (hue <= 132) & (sat > 70) & (val > 100),
    }
    counts = {name: int(hooks.np.sum(mask)) for name, mask in masks.items()}
    best = max(counts, key=counts.get)
    best_count = counts[best]
    total = sum(counts.values())
    if best_count < 40 or total <= 0:
        return None, 0.0
    return best, best_count / total


def _classify_grand_masters_fragment_stat(
    hooks,
    crop: np.ndarray,
    *,
    training_type: str,
    color: str,
) -> str | None:
    if color == "blue":
        return "skill_pt"
    if color == "yellow" and training_type == "speed":
        return "speed"
    if color == "yellow" and training_type == "stamina":
        return "wisdom"
    if color == "red" and training_type == "power":
        return "stamina"
    if color == "red" and training_type == "wisdom":
        return "speed"

    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    green = int(hooks.np.sum((hue >= 40) & (hue <= 85) & (sat > 60) & (val > 90)))
    red = int(hooks.np.sum(((hue <= 12) | (hue >= 170)) & (sat > 70) & (val > 100)))
    purple = int(hooks.np.sum((hue >= 125) & (hue <= 165) & (sat > 40) & (val > 80)))
    if green > max(red, purple, 25):
        return "wisdom"
    if red > max(green, purple, 25):
        return "stamina"
    if purple > max(green, red, 25):
        return "speed"
    return None


def _looks_like_double_grand_masters_fragment(
    hooks,
    crop: np.ndarray,
    *,
    training_type: str,
    color: str,
) -> bool:
    if color == "blue" and training_type == "guts":
        return True
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    bright_text = int(hooks.np.sum((sat < 80) & (val > 190)))
    orange_shadow = int(hooks.np.sum((hue >= 8) & (hue <= 28) & (sat > 80) & (val > 120)))
    return bool(color == "blue" and bright_text > 120 and orange_shadow > 20)


def _looks_like_grand_masters_effect_active(hooks, img: np.ndarray) -> bool:
    h, w = img.shape[:2]
    if h <= 0 or w <= 0:
        return False

    grid = img[int(h * 0.31) : int(h * 0.50), int(w * 0.02) : int(w * 0.20)]
    button = img[int(h * 0.49) : int(h * 0.56), int(w * 0.015) : int(w * 0.22)]
    if grid.size == 0 or button.size == 0:
        return False

    button_hsv = hooks.cv2.cvtColor(button, hooks.cv2.COLOR_BGR2HSV)
    button_orange = (
        (button_hsv[:, :, 0] >= 5)
        & (button_hsv[:, :, 0] <= 42)
        & (button_hsv[:, :, 1] > 80)
        & (button_hsv[:, :, 2] > 120)
    )
    button_white = (
        (button_hsv[:, :, 1] < 70)
        & (button_hsv[:, :, 2] > 180)
    )
    if (
        float(hooks.np.mean(button_orange)) < 0.03
        and float(hooks.np.mean(button_white)) < 0.08
    ):
        return False

    grid_hsv = hooks.cv2.cvtColor(grid, hooks.cv2.COLOR_BGR2HSV)
    grid_color = (
        (grid_hsv[:, :, 1] > 80)
        & (grid_hsv[:, :, 2] > 100)
    )
    mask = (grid_color * 255).astype(hooks.np.uint8)
    mask = hooks.cv2.morphologyEx(
        mask,
        hooks.cv2.MORPH_OPEN,
        hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (3, 3)),
    )
    n_labels, _, stats, _ = hooks.cv2.connectedComponentsWithStats(mask, 8)
    min_area = max(80, int(h * w * 0.00015))
    fragment_like_components = 0
    for label in range(1, n_labels):
        area = int(stats[label, hooks.cv2.CC_STAT_AREA])
        width = int(stats[label, hooks.cv2.CC_STAT_WIDTH])
        height = int(stats[label, hooks.cv2.CC_STAT_HEIGHT])
        if (
            area >= min_area
            and width >= max(12, int(w * 0.025))
            and height >= max(12, int(h * 0.02))
        ):
            fragment_like_components += 1
    return fragment_like_components >= 8
