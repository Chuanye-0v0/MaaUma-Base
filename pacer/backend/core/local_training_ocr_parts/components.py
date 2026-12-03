"""Locate orange glyphs, group their components and run gain recognition."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np


def is_glyph_like(hooks, comp: dict) -> bool:
    """判断组件是否像数字/glyph（排除横线、背景噪声）。

    Args:
        comp: 组件字典，需包含 w, h, area 字段。

    Returns:
        True if 组件尺寸符合数字特征。
    """
    w, h = int(comp["w"]), int(comp["h"])
    if h == 0 or w == 0:
        return False

    aspect = w / h

    # 过矮 → 横线/背景
    if h < hooks._GLYPH_MIN_HEIGHT:
        return False

    # 宽高比过大 → 横线
    if aspect > hooks._GLYPH_MAX_ASPECT:
        return False

    # 宽高比过小 → 竖线/噪声
    if aspect < hooks._GLYPH_MIN_ASPECT:
        return False

    # 过宽且矮 → 横线
    if w > hooks._GLYPH_MAX_WIDTH and h < 15:
        return False

    return True


def recognize_gains(
    hooks,
    image_path: str | Path,
    mode: str = "template",
    *,
    image: np.ndarray | None = None,
) -> dict[str, Any]:
    """从训练页截图识别增益数字。

    Args:
        image_path: 训练页截图路径。
        mode: "template" (默认，正式) / "heuristic" / "debug" (保守模板模式，不启用旧面积猜测)
        image: 可选已加载 BGR 图像，避免重复磁盘读取。

    Returns:
        {"gains": [...], "confidence": float, "source": "local_template", ...}
    """
    img = image if image is not None else hooks.cv2.imread(str(image_path))
    if img is None:
        return hooks._empty_result("无法读取图片")

    original_h, original_w = img.shape[:2]
    normalized_from = None
    if original_w != hooks._REFERENCE_WIDTH or original_h != hooks._REFERENCE_HEIGHT:
        normalized_from = [original_w, original_h]
        img = hooks.cv2.resize(
            img,
            (hooks._REFERENCE_WIDTH, hooks._REFERENCE_HEIGHT),
            interpolation=hooks.cv2.INTER_CUBIC,
        )

    # 裁剪增益条
    strip = img[hooks._GAIN_Y_TOP:hooks._GAIN_Y_BOTTOM, 0:1440]
    strip_h, strip_w = strip.shape[:2]

    # 提取橙色像素
    hsv = hooks.cv2.cvtColor(strip, hooks.cv2.COLOR_BGR2HSV)
    orange_mask = (
        (hsv[:, :, 0] >= hooks._ORANGE_H_LOW) & (hsv[:, :, 0] <= hooks._ORANGE_H_HIGH)
        & (hsv[:, :, 1] > hooks._ORANGE_S_MIN) & (hsv[:, :, 2] > hooks._ORANGE_V_MIN)
    )
    orange_uint8 = (orange_mask * 255).astype(hooks.np.uint8)

    # 形态学操作
    kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (3, 3))
    orange_clean = hooks.cv2.dilate(orange_uint8, kernel, iterations=1)
    orange_clean = hooks.cv2.erode(orange_clean, kernel, iterations=1)

    # 连通域分析
    num_labels, labels, stats, centroids = hooks.cv2.connectedComponentsWithStats(
        orange_clean, connectivity=8
    )

    # 收集有效组件（应用 glyph 过滤）
    components = []
    for i in range(1, num_labels):
        area = stats[i, hooks.cv2.CC_STAT_AREA]
        if area < hooks._MIN_COMPONENT_AREA or area > hooks._MAX_COMPONENT_AREA:
            continue
        comp = {
            "x": stats[i, hooks.cv2.CC_STAT_LEFT],
            "y": stats[i, hooks.cv2.CC_STAT_TOP],
            "w": stats[i, hooks.cv2.CC_STAT_WIDTH],
            "h": stats[i, hooks.cv2.CC_STAT_HEIGHT],
            "cx": float(centroids[i][0]),
            "cy": float(centroids[i][1]),
            "area": int(area),
        }
        if hooks.is_glyph_like(comp):
            components.append(comp)

    if not components:
        return hooks._empty_result("未检测到橙色数字区域")

    components.sort(key=lambda c: c["cx"])
    groups = hooks._group_components(components)

    # --- 模板匹配（正式模式） ---
    if mode == "template":
        return hooks._recognize_template_production(
            strip,
            groups,
            strip_w,
            components,
            image_size=[original_w, original_h],
            normalized_from=normalized_from,
        )

    # --- 保守模板匹配（非正式模式统一走真实模板，移除旧 1440p 像素面积猜数字） ---
    return hooks._recognize_with_templates(strip, groups, strip_w, components)


def _keep_column_component(col_key: str, comp: dict[str, Any]) -> bool:
    fill = float(comp.get("fill", 0.0))
    width = int(comp.get("w", 0))
    y = int(comp.get("y", 0))
    if fill < 0.15 and width >= 80:
        return False
    if y < 25 and width >= 100:
        return False
    if width >= 95 and fill < 0.35:
        return False
    if y >= 90 and width >= 60:
        return False
    if col_key == "skill_pt" and y >= 90 and width >= 45 and fill < 0.5:
        return False
    return True


def _crop_group_members(
    col_strip: np.ndarray,
    members: list[dict[str, Any]],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> list[np.ndarray]:
    crops: list[np.ndarray] = []
    for comp in members:
        cx0 = max(0, int(comp["x"]) - pad)
        cy0 = max(0, int(comp["y"]) - pad)
        cx1 = min(col_w, int(comp["x"] + comp["w"]) + pad)
        cy1 = min(strip_h, int(comp["y"] + comp["h"]) + pad)
        crop = col_strip[cy0:cy1, cx0:cx1]
        if crop.size > 0:
            crops.append(crop)
    return crops


def _assign_column_local(hooks, x_px: float) -> str:
    """本地列归档：根据 x 像素位置分配到最近的列中心。"""
    col_centers = {k: (x0 + x1) / 2 for k, (x0, x1) in hooks.COLUMN_REGIONS.items()}
    return min(col_centers, key=lambda k: abs(x_px - col_centers[k]))


def _recognize_with_templates(
    hooks,
    strip: np.ndarray,
    groups: list[dict],
    strip_w: int,
    components: list[dict],
) -> dict[str, Any]:
    """用模板匹配识别增益数字（debug 用，value_unreliable 始终 True）。"""
    from core.gain_template_matcher import GainTemplateMatcher

    matcher = GainTemplateMatcher()
    if not matcher.available:
        hooks.logger.debug("模板不可用，保守弃权（已移除像素面积猜数回退）")
        return {
            "gains": [],
            "confidence": 0.0,
            "position_confidence": 0.0,
            "value_confidence": 0.0,
            "method": "template_unavailable",
            "value_unreliable": True,
            "source": "local_ocr",
            "template_available": False,
        }

    pad = 5
    gains = []
    partial = []
    template_matches = []

    for gi, group in enumerate(groups):
        # 裁剪组内每个组件
        comp_crops = []
        for comp in group.get("members", [group]):
            x0 = max(0, int(comp["x"]) - pad)
            y0 = max(0, int(comp["y"]) - pad)
            x1 = int(comp["x"] + comp["w"]) + pad
            y1 = int(comp["y"] + comp["h"]) + pad
            crop = strip[y0:y1, x0:x1]
            if crop.size > 0:
                comp_crops.append(crop)

        if not comp_crops:
            continue

        result = matcher.match_components(comp_crops)
        x_frac = group["cx"] / strip_w

        match_info = {
            "group_index": gi,
            "x_frac": round(x_frac, 3),
            "n_components": len(comp_crops),
            "tokens": result["tokens"],
            "scores": result["scores"],
            "value": result["value"],
            "reliable": result["reliable"],
            "reason": result["reason"],
        }
        template_matches.append(match_info)

        if result["reliable"] and result["value"] is not None:
            gains.append({"x": round(x_frac, 3), "n": result["value"]})
        elif result["value"] is not None:
            # partial：识别出值但不可靠（如缺 plus 的单数字）
            partial.append({
                "x": round(x_frac, 3),
                "n": result["value"],
                "tokens": result["tokens"],
                "reason": result["reason"],
            })

    position_conf = hooks._calc_position_confidence(gains, components)
    # 模板匹配 debug 模式：confidence 仍受 cap 限制
    overall_conf = round(min(position_conf, hooks._VALUE_CONFIDENCE_CAP), 2)

    return {
        "gains": gains,
        "partial": partial,
        "template_matches": template_matches,
        "confidence": overall_conf,
        "position_confidence": position_conf,
        "value_confidence": hooks._VALUE_CONFIDENCE_CAP,
        "method": "template_match_debug",
        "value_unreliable": True,  # 始终 True，不进入 auto 决策
        "source": "local_ocr",
        "template_available": True,
    }


def _empty_result(hooks, reason: str) -> dict[str, Any]:
    hooks.logger.debug(f"local_ocr: {reason}")
    return {
        "gains": [], "confidence": 0.0,
        "position_confidence": 0.0, "value_confidence": 0.0,
        "method": "template_abstained", "value_unreliable": True,
        "source": "local_ocr",
        "base_gain": {},
        "bonus_gain": {},
        "stats_gain_total": {},
    }


def _group_components(hooks, components: list[dict]) -> list[dict]:
    """Group adjacent glyph components without merging stacked gain rows."""
    if not components:
        return []

    row_threshold = hooks._component_row_threshold(components)
    rows: list[list[dict]] = []
    row_centers: list[float] = []

    for comp in sorted(components, key=lambda item: item["cy"]):
        placed = False
        for index, center in enumerate(row_centers):
            if abs(float(comp["cy"]) - center) <= row_threshold:
                rows[index].append(comp)
                total_area = sum(max(1, int(item["area"])) for item in rows[index])
                row_centers[index] = sum(
                    float(item["cy"]) * max(1, int(item["area"]))
                    for item in rows[index]
                ) / total_area
                placed = True
                break
        if not placed:
            rows.append([comp])
            row_centers.append(float(comp["cy"]))

    groups: list[dict] = []
    for row in rows:
        row.sort(key=lambda item: item["x"])
        current = [row[0]]
        for comp in row[1:]:
            gap = comp["x"] - (current[-1]["x"] + current[-1]["w"])
            if gap <= hooks._GROUP_GAP:
                current.append(comp)
            else:
                groups.append(hooks._merge_group(current))
                current = [comp]
        groups.append(hooks._merge_group(current))

    groups.sort(key=lambda item: (item["y"], item["x"]))
    return groups


def _component_row_threshold(components: list[dict]) -> int:
    heights = sorted(int(comp["h"]) for comp in components if int(comp["h"]) > 0)
    if not heights:
        return 28
    median_height = heights[len(heights) // 2]
    return max(24, int(median_height * 0.75))


def _merge_group(members: list[dict]) -> dict:
    """合并一组组件为单个数字描述。"""
    x_min = min(m["x"] for m in members)
    y_min = min(m["y"] for m in members)
    x_max = max(m["x"] + m["w"] for m in members)
    y_max = max(m["y"] + m["h"] for m in members)
    total_area = sum(m["area"] for m in members)
    cx = sum(m["cx"] * m["area"] for m in members) / max(total_area, 1)
    cy = sum(m["cy"] * m["area"] for m in members) / max(total_area, 1)

    return {
        "x": x_min, "y": y_min,
        "w": x_max - x_min, "h": y_max - y_min,
        "cx": cx, "cy": cy,
        "area": total_area,
        "count": len(members),
        "members": members,
    }


def _calc_position_confidence(hooks, gains: list[dict], components: list[dict]) -> float:
    """计算位置置信度（不含数值可靠性）。"""
    if not gains:
        return 0.0

    score = 0.0

    # 检测到的增益数量合理性
    n_gains = len(gains)
    if hooks._EXPECTED_GAIN_COUNT[0] <= n_gains <= hooks._EXPECTED_GAIN_COUNT[1]:
        score += 0.3
    elif n_gains > 0:
        score += 0.1

    # 值合理性（非零且非异常大）
    valid_values = [g["n"] for g in gains if 0 < g["n"] <= 30]
    score += 0.3 * min(1.0, len(valid_values) / max(n_gains, 1))

    # x 位置分布合理性（应在 0.0~1.0 范围内分散）
    if n_gains >= 2:
        x_positions = [g["x"] for g in gains]
        x_range = max(x_positions) - min(x_positions)
        if x_range > 0.3:
            score += 0.2

    # 组件数量合理性
    if len(components) >= 3:
        score += 0.2

    return round(min(1.0, score), 2)
