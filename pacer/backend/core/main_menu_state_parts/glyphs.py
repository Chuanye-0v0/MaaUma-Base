"""Segment, normalize and rank numeric glyphs."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..main_menu_state import ImageTemplate


def _digit_mask(facade, crop: np.ndarray, style: str) -> np.ndarray:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    if style == "remaining_blue":
        selected = (
            (hsv[:, :, 0] > 90)
            & (hsv[:, :, 0] < 125)
            & (hsv[:, :, 1] > 100)
            & (hsv[:, :, 2] > 120)
        )
    elif style == "remaining":
        selected = (
            ((hsv[:, :, 0] < 10) | (hsv[:, :, 0] > 170))
            & (hsv[:, :, 1] > 100)
            & (hsv[:, :, 2] > 120)
        )
    else:
        selected = (
            (hsv[:, :, 0] >= 5)
            & (hsv[:, :, 0] <= 30)
            & (hsv[:, :, 1] > 80)
            & (hsv[:, :, 2] < (240 if style == "small_gold" else 210))
        )
    return selected.astype(facade.np.uint8) * 255


def _segment_glyphs(
    facade,
    mask: np.ndarray, style: str, *, split_touching_gold: bool = False,
) -> list[dict[str, Any]]:
    count, _, stats, _ = facade.cv2.connectedComponentsWithStats(
        (mask > 0).astype(facade.np.uint8), 8
    )
    max_width = 45 if style == "remaining" else 23
    components = []
    for index in range(1, count):
        x, y, width, height, area = [int(value) for value in stats[index]]
        if height < 15 or area < 45:
            continue
        components.append(
            {
                "bbox": (x, y, width, height),
                "mask": mask[y : y + height, x : x + width],
            }
        )
    if split_touching_gold and style == "small":
        components = facade._split_touching_gold_stat(components)
    return sorted(
        (component for component in components if component["bbox"][2] <= max_width),
        key=lambda component: component["bbox"][0],
    )


def _split_touching_gold_stat(facade, components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Gold antialiasing can join two neighboring digits by a one-pixel bridge.
    # Only propose a split for the complete four-slot shape (two single glyphs
    # plus one double-width glyph). The caller still verifies the extended
    # four-digit geometry and every original template/confidence threshold.
    wide = [component for component in components if component["bbox"][2] > 23]
    if len(components) != 3 or len(wide) != 1:
        return components
    joined = wide[0]
    x, y, width, height = joined["bbox"]
    if not 24 <= width <= 40 or any(
        abs(component["bbox"][1] - y) > 2
        or abs(component["bbox"][3] - height) > 2
        for component in components
    ):
        return components
    columns = facade.np.count_nonzero(joined["mask"], axis=0)
    cuts = list(range(width // 2 - 2, width // 2 + 3))
    minimum = min(int(columns[cut]) for cut in cuts)
    best_cuts = [cut for cut in cuts if columns[cut] == minimum]
    if len(best_cuts) != 1 or minimum > max(1, height // 10):
        return components
    cut = best_cuts[0]
    pieces = []
    for left, right in ((0, cut), (cut, width)):
        piece = joined["mask"][:, left:right]
        ys, xs = facade.np.where(piece > 0)
        if not xs.size:
            return components
        x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        glyph = piece[y1:y2, x1:x2]
        if y2 - y1 < 15 or facade.np.count_nonzero(glyph) < 45 or x2 - x1 > 23:
            return components
        pieces.append({
            "bbox": (x + left + x1, y + y1, x2 - x1, y2 - y1),
            "mask": glyph,
            "split_from": joined["bbox"],
            "split_x": x + cut,
        })
    return [component for component in components if component is not joined] + pieces


def _normalize_binary_glyph(facade, mask: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    width, height = size
    foreground_y, foreground_x = facade.np.where(mask > 0)
    if foreground_x.size == 0:
        return facade.np.zeros((height, width), dtype=facade.np.uint8)
    cropped = mask[
        foreground_y.min() : foreground_y.max() + 1,
        foreground_x.min() : foreground_x.max() + 1,
    ]
    scale = min((width - 4) / cropped.shape[1], (height - 4) / cropped.shape[0])
    new_width = max(1, round(cropped.shape[1] * scale))
    new_height = max(1, round(cropped.shape[0] * scale))
    resized = facade.cv2.resize(
        cropped, (new_width, new_height), interpolation=facade.cv2.INTER_NEAREST
    )
    normalized = facade.np.zeros((height, width), dtype=facade.np.uint8)
    left = (width - new_width) // 2
    top = (height - new_height) // 2
    normalized[top : top + new_height, left : left + new_width] = resized
    return normalized


def _rank_glyph_digits(
    facade,
    query: np.ndarray, templates: list[ImageTemplate]
) -> list[dict[str, Any]]:
    best_by_digit: dict[int, dict[str, Any]] = {}
    for template in templates:
        score, coverage = facade._binary_metrics(query, template.image)
        candidate = {
            "digit": int(template.label),
            "score": score,
            "coverage": coverage,
            "template": template.path,
        }
        previous = best_by_digit.get(int(template.label))
        improves_enough = (
            previous is None
            or previous["score"] - score >= template.min_prior_improvement
        )
        if (previous is None or score < previous["score"]) and improves_enough:
            best_by_digit[int(template.label)] = candidate
    return sorted(best_by_digit.values(), key=lambda candidate: candidate["score"])


def _recognition_confidence(
    best_score: float, margin: float, coverage: float, minimum_margin: float
) -> float:
    margin_confidence = min(0.99, 0.8 + max(0.0, margin - minimum_margin) * 1.5)
    return max(0.0, min(0.99, 1.0 - best_score, coverage, margin_confidence))
