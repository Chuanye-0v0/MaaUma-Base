"""Skill evolution and acquisition navigation."""
from __future__ import annotations

from typing import Any

import numpy as np


def _skill_evolution_action(
    self,
    img: np.ndarray,
    screen_text: dict[str, Any] | None,
) -> tuple[str, tuple[int, int]] | None:
    """Drive the post-career skill-evolution selection page.

    The selection page (技能进化选择) offers 不进化 / 进化 for each
    evolvable skill, then a confirm dialog (技能进化确认).  Points were
    recorded from the 2026-08-10 run; the evolve path is verified live,
    the no-evolve radio position is provisional.
    """

    normalized = ""
    if isinstance(screen_text, dict):
        normalized = "".join(
            str(screen_text.get("normalized_text", "")).split()
        )
    height, width = img.shape[:2]
    if width > height:
        return None
    scale_x = width / 720.0
    scale_y = height / 1280.0
    if "技能进化选择" in normalized and "请选择进化技能" in normalized:
        if not self._pending_skill_evolution_confirm:
            point = (
                (174, 604)
                if self.skill_evolution_choice == "evolve"
                else (167, 468)
            )
            self._pending_skill_evolution_confirm = True
            return (
                "select",
                (
                    int(round(point[0] * scale_x)),
                    int(round(point[1] * scale_y)),
                ),
            )
        self._pending_skill_evolution_confirm = False
        return (
            "confirm_selection",
            (
                int(round(518 * scale_x)),
                int(round(1181 * scale_y)),
            ),
        )
    if "技能进化确认" in normalized and "是否确定进化技能" in normalized:
        self._pending_skill_evolution_confirm = False
        return (
            "confirm_dialog",
            (
                int(round(518 * scale_x)),
                int(round(1182 * scale_y)),
            ),
        )
    self._pending_skill_evolution_confirm = False
    return None


def _skill_acquisition_back_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def crop_ratio(
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        mask: np.ndarray,
    ) -> float:
        x_start, x_end = int(width * x0), int(width * x1)
        y_start, y_end = int(height * y0), int(height * y1)
        roi = mask[y_start:y_end, x_start:x_end]
        if roi.size == 0:
            return 0.0
        return float(hooks.np.mean(roi))

    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    orange = (
        (hsv[:, :, 0] >= 5)
        & (hsv[:, :, 0] <= 35)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 100)
    )
    white = (hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 170)
    gray = (hsv[:, :, 1] < 50) & (hsv[:, :, 2] > 80) & (hsv[:, :, 2] < 220)
    purple = (
        (hsv[:, :, 0] >= 125)
        & (hsv[:, :, 0] <= 165)
        & (hsv[:, :, 1] > 20)
        & (hsv[:, :, 2] > 40)
    )

    skill_bar_green = crop_ratio(0.28, 0.97, 0.31, 0.39, green)
    skill_bar_white = crop_ratio(0.28, 0.97, 0.31, 0.39, white)
    list_white = crop_ratio(0.02, 0.98, 0.40, 0.80, white)
    list_purple = crop_ratio(0.02, 0.98, 0.40, 0.80, purple)
    plus_column_orange = crop_ratio(0.70, 0.96, 0.52, 0.80, orange)
    plus_column_gray = crop_ratio(0.70, 0.96, 0.52, 0.80, gray)
    confirm_green = crop_ratio(0.25, 0.75, 0.80, 0.92, green)
    back_white = crop_ratio(0.00, 0.25, 0.90, 1.00, white)

    if (
        skill_bar_green > 0.04
        and skill_bar_white > 0.45
        and list_white > 0.55
        and list_purple > 0.04
        and plus_column_orange > 0.10
        and plus_column_gray > 0.18
        and confirm_green > 0.25
        and back_white > 0.60
    ):
        return hooks.SafeAdvancePlanner._skill_acquisition_back_control(img)
    return None


def _skill_acquisition_back_control(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    x0, x1 = 0, int(width * 0.25)
    y0, y1 = int(height * 0.86), int(height * 0.98)
    roi = hsv[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    white = ((roi[:, :, 1] < 45) & (roi[:, :, 2] > 190)).astype(hooks.np.uint8)
    count, _labels, stats, _centroids = hooks.cv2.connectedComponentsWithStats(white)
    candidates: list[tuple[int, int, int]] = []
    for index in range(1, count):
        x, y, box_width, box_height, area = (
            int(value) for value in stats[index]
        )
        absolute_x = x0 + x
        absolute_y = y0 + y
        if not int(width * 0.01) <= absolute_x <= int(width * 0.08):
            continue
        if not int(width * 0.12) <= box_width <= int(width * 0.20):
            continue
        if not int(height * 0.04) <= box_height <= int(height * 0.07):
            continue
        if not int(height * 0.88) <= absolute_y <= int(height * 0.94):
            continue
        if area < int(width * height * 0.005):
            continue
        candidates.append(
            (
                area,
                absolute_x + box_width // 2,
                absolute_y + box_height // 2,
            )
        )
    if len(candidates) != 1:
        return None
    _area, center_x, center_y = candidates[0]
    return center_x, center_y
