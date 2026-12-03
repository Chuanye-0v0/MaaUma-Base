"""Read support, hint and vitality indicators from the training screen."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def _recognize_support_slots(
    hooks,
    self,
    image_path: Path,
    img: np.ndarray,
    result: TrainingData,
) -> bool:
    try:
        recognized = self._support_slot_recognizer.recognize_array(img, image_path=image_path)
    except Exception as exc:
        hooks.logger.debug("support slot recognition failed for %s: %s", image_path, exc)
        return False

    slots = recognized.get("support_slots")
    if not isinstance(slots, list):
        return False

    result.support_slots = slots
    result.support_slots_source = str(recognized.get("source") or "cv_heuristic")
    result.support_count = int(recognized.get("support_count", len(slots)))
    for field in (
        "visible_portrait_count",
        "effective_support_count",
        "non_support_npc_count",
        "unresolved_portrait_count",
    ):
        value = recognized.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6:
            setattr(result, field, value)
    result.hint_count = int(recognized.get("hint_count", sum(1 for slot in slots if slot.get("hint_badge"))))
    result.friendship = bool(recognized.get("friendship", False))
    if "hint_detection_unreliable" not in result.unknown_fields:
        result.unknown_fields.append("hint_detection_unreliable")
    return True


def _detect_support_count(hooks, self, img: np.ndarray, result: TrainingData) -> None:
    """通过圆形检测估算支援卡头像数量。"""
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.28), int(h * 0.52)
    roi = img[y0:y1, :, :]
    gray = hooks.cv2.cvtColor(roi, hooks.cv2.COLOR_BGR2GRAY)
    gray = hooks.cv2.GaussianBlur(gray, (5, 5), 0)

    circles = hooks.cv2.HoughCircles(
        gray, hooks.cv2.HOUGH_GRADIENT,
        dp=1, minDist=35,
        param1=60, param2=35,
        minRadius=14, maxRadius=45,
    )

    if circles is None:
        result.support_count = 0
        return

    valid = []
    for c in circles[0]:
        cx, cy, r = c
        if cx < w * 0.05 or cx > w * 0.95:
            continue
        if r < 14:
            continue
        valid.append(c)

    result.support_count = len(valid)


def _detect_vitality(hooks, self, img: np.ndarray, result: TrainingData) -> None:
    """检测体力条百分比。"""
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.15), int(h * 0.22)
    roi_hsv = hooks.cv2.cvtColor(img[y0:y1, :, :], hooks.cv2.COLOR_BGR2HSV)

    green_mask = (
        (roi_hsv[:, :, 0] >= 38)
        & (roi_hsv[:, :, 0] <= 92)
        & (roi_hsv[:, :, 1] > 60)
        & (roi_hsv[:, :, 2] > 80)
    )
    green_ratio = float(hooks.np.mean(green_mask))

    red_mask = (
        (roi_hsv[:, :, 0] <= 20)
        & (roi_hsv[:, :, 1] > 60)
        & (roi_hsv[:, :, 2] > 100)
    )
    red_ratio = float(hooks.np.mean(red_mask))

    if green_ratio > 0.05 or red_ratio > 0.05:
        total_color = green_ratio + red_ratio
        if total_color > 0:
            result.vitality_bar_percent = int(min(100, (green_ratio / max(total_color, 0.01)) * 100))


def _detect_hint_count(hooks, self, img: np.ndarray, result: TrainingData) -> None:
    """检测红点/技能启发数量（保守检测，高误报率时返回 None）。

        红点特征：亮红色小圆圈 + 白色感叹号，在支援卡头像附近。
        当前纯 OpenCV 难以可靠区分红点与其他红色 UI 元素，
        因此采用保守策略：只在明显匹配时输出，否则标记为不可靠。
        """
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.30), int(h * 0.52)
    roi = img[y0:y1, :, :]
    hsv = hooks.cv2.cvtColor(roi, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(roi, hooks.cv2.COLOR_BGR2GRAY)

    # 亮红色检测
    red = (
        ((hsv[:, :, 0] <= 15) | (hsv[:, :, 0] >= 165))
        & (hsv[:, :, 1] > 130)
        & (hsv[:, :, 2] > 180)
    )
    red_u8 = (red * 255).astype(hooks.np.uint8)

    # 腐蚀分离相邻红色区域
    kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_ELLIPSE, (3, 3))
    eroded = hooks.cv2.erode(red_u8, kernel, iterations=1)

    n_labels, _, stats, _ = hooks.cv2.connectedComponentsWithStats(eroded, 8)

    count = 0
    for i in range(1, n_labels):
        area = stats[i, hooks.cv2.CC_STAT_AREA]
        bw = stats[i, hooks.cv2.CC_STAT_WIDTH]
        bh = stats[i, hooks.cv2.CC_STAT_HEIGHT]
        if not (30 < area < 250 and 5 < bw < 35 and 7 < bh < 30):
            continue
        aspect = bw / max(bh, 1)
        if aspect > 1.5:
            continue
        bx = stats[i, hooks.cv2.CC_STAT_LEFT]
        by = stats[i, hooks.cv2.CC_STAT_TOP]
        blob_mean = float(hooks.np.mean(gray[by:by + bh, bx:bx + bw]))
        if blob_mean < 135:
            continue
        count += 1

    # 保守策略：检测结果标记为不可靠
    result.hint_count = count
    result.unknown_fields.append("hint_detection_unreliable")


def _detect_hint_count_conservative(hooks, self, img: np.ndarray, result: TrainingData) -> None:
    existing = result.hint_count
    probe = hooks.TrainingData()
    self._detect_hint_count(img, probe)

    candidates = [
        value
        for value in (existing, probe.hint_count)
        if self._hint_count_candidate_is_plausible(value, result.support_count)
    ]
    if candidates:
        result.hint_count = max(candidates)
    if "hint_detection_unreliable" not in result.unknown_fields:
        result.unknown_fields.append("hint_detection_unreliable")


def _hint_count_candidate_is_plausible(value: Any, support_count: int | None) -> bool:
    if not isinstance(value, int) or value < 0:
        return False
    if isinstance(support_count, int) and support_count >= 0 and value > support_count:
        return False
    return True
