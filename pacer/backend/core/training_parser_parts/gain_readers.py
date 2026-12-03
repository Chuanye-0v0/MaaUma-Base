"""Adapt local gain readers to the training data contract."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def _extract_via_dynamic_ocr(
    hooks,
    self, img: np.ndarray, result: TrainingData, *, lightweight: bool = False,
    scenario: str | None = None,
) -> bool:
    """Adapt either local reader to the same verified two-row gain contract."""
    source = "own_template_v4" if lightweight else "ppocrv5_dynamic"
    strategy = "lightweight" if lightweight else "dynamic"
    unavailable = "lightweight_ocr_unavailable" if lightweight else "dynamic_ocr_unavailable"
    if img is None:
        result.unknown_fields.append(unavailable)
        return False
    height, width = img.shape[:2]
    if (width, height) == (1440, 2560):
        img = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    elif (width, height) != (720, 1280):
        result.unknown_fields.append(unavailable)
        return False

    if lightweight and not self._lightweight_reader_init_attempted:
        self._lightweight_reader_init_attempted = True
        try:
            from core.lightweight_gain_reader import LightweightGainReader

            self._lightweight_reader = LightweightGainReader()
        except Exception:
            result.unknown_fields.append(unavailable)
            return False
    if not lightweight and self._numeric_reader is None and not self._numeric_reader_init_attempted:
        self._numeric_reader_init_attempted = True
        try:
            self._numeric_reader = hooks.PpOcrV5NumericReader()
        except Exception:
            result.unknown_fields.append("dynamic_ocr_unavailable")
            return False
    reader = self._lightweight_reader if lightweight else self._numeric_reader
    if reader is None:
        result.unknown_fields.append(unavailable)
        return False

    try:
        if lightweight and scenario == "larc":
            values = reader.read_gains(img, strategy=strategy, scenario=scenario)
        else:
            values = reader.read_gains(img, strategy=strategy)
    except Exception:
        result.unknown_fields.append(unavailable)
        return False
    if not isinstance(values, dict):
        result.unknown_fields.append(unavailable)
        return False

    gain_values: dict[str, int] = {}
    columns: list[dict[str, Any]] = []
    reader_name = getattr(reader, "engine_name", "ppocrv5_mobile")
    for attr in hooks.COLUMN_REGIONS:
        candidate = values.get(attr)
        value = (
            candidate.get("value")
            if isinstance(candidate, dict)
            else getattr(candidate, "value", None)
        )
        engine = (
            candidate.get("engine")
            if isinstance(candidate, dict)
            else getattr(candidate, "engine", None)
        )
        raw_text = (
            candidate.get("raw_text", "")
            if isinstance(candidate, dict)
            else getattr(candidate, "raw_text", "")
        )
        reason = (
            candidate.get("reason", "")
            if isinstance(candidate, dict)
            else getattr(candidate, "reason", "")
        )
        candidate_shape_valid = (
            type(value) is int
            and value > 0
            and reason == "gain_rows_verified"
        )
        column = {
            "attribute_id": attr,
            "status": "accepted" if candidate_shape_valid else "abstained",
            "canonical_status": "accepted" if candidate_shape_valid else "abstained",
            "canonical_value": value if candidate_shape_valid else None,
            "engine": engine if isinstance(engine, str) else "",
            "raw_text": str(raw_text or ""),
            "reason": str(reason or ""),
            "rows": hooks._dynamic_candidate_rows(candidate),
        }
        secondary_scores = [row['confidence'] for row in column['rows']
            if row.get('recognition_route') == 'secondary' and type(row.get('confidence')) in (int, float)]
        if secondary_scores:
            column['confidence'] = min(secondary_scores)
            column['confidence_basis'] = 'secondary_recognition_confidence'
        accepted = candidate_shape_valid and hooks.validate_dynamic_gain_column(
            {
                "source": source,
                "reader": reader_name,
            },
            column,
            attribute=attr,
            value=value,
        )
        if accepted:
            gain_values[attr] = value
        else:
            column["status"] = "abstained"
            column["canonical_status"] = "abstained"
            column["canonical_value"] = None
        columns.append(column)

    if not gain_values:
        result.stats_gain_ocr = {
            "schema_version": "training_stats_gain_ocr_rows.v1" if lightweight else "training_stats_gain_ocr_dynamic.v1",
            "source": source,
            "strategy": strategy,
            "reader": reader_name,
            "columns": columns,
        }
        result.unknown_fields.append("lightweight_gain_not_verified" if lightweight else "dynamic_gain_not_verified")
        return False

    result.stats_gain = hooks._stats_gain_from_mapping(gain_values) or hooks.StatsGain()
    result.stats_gain_total = hooks._stats_gain_from_mapping(gain_values) or hooks.StatsGain()
    result.stats_gain_ocr = {
        "schema_version": "training_stats_gain_ocr_rows.v1" if lightweight else "training_stats_gain_ocr_dynamic.v1",
        "source": source,
        "strategy": strategy,
        "reader": reader_name,
        "columns": columns,
    }
    self._validate_gains(result.stats_gain, result)
    return True


def _extract_via_local_template(
    hooks,
    self,
    image_path: str,
    result: TrainingData,
    *,
    image: np.ndarray | None = None,
) -> bool:
    """用本地模板 OCR 识别增益数字（默认路径，不依赖 MIMO）。

        Returns:
            True if 识别成功（>=3 reliable gains 且 value_unreliable=False）。
        """
    from core.local_training_ocr import recognize_gains

    ocr_result = recognize_gains(image_path, mode="template", image=image)
    result.stats_gain_ocr = ocr_result.get("stats_gain_ocr")
    result.base_gain = hooks._stats_gain_from_mapping(ocr_result.get("base_gain"))
    result.bonus_gain = hooks._stats_gain_from_mapping(ocr_result.get("bonus_gain"))
    result.stats_gain_total = hooks._stats_gain_from_mapping(ocr_result.get("stats_gain_total"))
    gains_list = ocr_result.get("gains", [])
    partials = ocr_result.get("partials", [])
    value_unreliable = ocr_result.get("value_unreliable", True)
    n_reliable = ocr_result.get("n_reliable", 0)
    n_total = ocr_result.get("n_total", 0)

    # 用 col 字段归档（本地模板已按列归档）
    sg = result.stats_gain
    gains_dict = {k: 0 for k in hooks.COLUMN_REGIONS}
    components = {k: [] for k in hooks.COLUMN_REGIONS}

    for g in gains_list:
        col = g.get("col")
        if col and col in gains_dict:
            gains_dict[col] += g["n"]
            components[col].append(g["n"])

    conservative_gains = hooks._conservative_stats_gain_from_ocr(result.stats_gain_ocr)

    sg.speed = conservative_gains.get("speed")
    sg.stamina = conservative_gains.get("stamina")
    sg.power = conservative_gains.get("power")
    sg.guts = conservative_gains.get("guts")
    sg.wisdom = conservative_gains.get("wisdom")
    sg.skill_pt = conservative_gains.get("skill_pt")

    result.raw_mimo = {
        "source": "local_template",
        "gains": gains_dict,
        "components": components,
        "raw_positions": gains_list,
        "partials": partials,
        "template_matches": ocr_result.get("template_matches", []),
        "n_reliable": n_reliable,
        "n_total": n_total,
        "value_unreliable": value_unreliable,
        "stats_gain_ocr": result.stats_gain_ocr,
        "base_gain": ocr_result.get("base_gain"),
        "bonus_gain": ocr_result.get("bonus_gain"),
        "stats_gain_total": ocr_result.get("stats_gain_total"),
    }

    self._validate_gains(sg, result)

    # 判断是否足够可靠
    non_zero = sum(1 for v in gains_dict.values() if v and v > 0)
    if value_unreliable or non_zero < 3:
        result.unknown_fields.append("local_template_incomplete")
        return False

    return True


def _extract_via_local_ocr(
    hooks,
    self,
    image_path: str,
    result: TrainingData,
    *,
    image: np.ndarray | None = None,
) -> bool:
    """用本地 OpenCV OCR（模板安全模式）识别增益数字。"""
    from core.local_training_ocr import recognize_gains

    ocr_result = recognize_gains(image_path, mode="heuristic", image=image)
    result.stats_gain_ocr = ocr_result.get("stats_gain_ocr")
    result.base_gain = hooks._stats_gain_from_mapping(ocr_result.get("base_gain"))
    result.bonus_gain = hooks._stats_gain_from_mapping(ocr_result.get("bonus_gain"))
    result.stats_gain_total = hooks._stats_gain_from_mapping(ocr_result.get("stats_gain_total"))
    gains_list = ocr_result.get("gains", [])
    confidence = ocr_result.get("confidence", 0.0)
    value_unreliable = ocr_result.get("value_unreliable", True)

    if not gains_list or confidence < 0.3:
        hooks.logger.debug(f"本地 OCR 结果不足: gains={len(gains_list)}, conf={confidence}")
        return False

    # 按 x 位置归档到列
    sg = result.stats_gain
    gains_dict, components = self._assign_gains_to_columns(gains_list)

    conservative_gains = hooks._conservative_stats_gain_from_ocr(result.stats_gain_ocr)

    sg.speed = conservative_gains.get("speed")
    sg.stamina = conservative_gains.get("stamina")
    sg.power = conservative_gains.get("power")
    sg.guts = conservative_gains.get("guts")
    sg.wisdom = conservative_gains.get("wisdom")
    sg.skill_pt = conservative_gains.get("skill_pt")

    result.raw_mimo = {
        "source": "local_ocr",
        "gains": gains_dict,
        "components": components,
        "raw_positions": gains_list,
        "ocr_confidence": confidence,
        "value_unreliable": value_unreliable,
        "stats_gain_ocr": result.stats_gain_ocr,
        "base_gain": ocr_result.get("base_gain"),
        "bonus_gain": ocr_result.get("bonus_gain"),
        "stats_gain_total": ocr_result.get("stats_gain_total"),
    }

    self._validate_gains(sg, result)

    # 标记不可靠
    if value_unreliable:
        result.unknown_fields.append("local_ocr_value_unreliable")

    non_zero = sum(1 for v in gains_dict.values() if v and v > 0)
    # 数值不可靠时返回 False，让 auto 模式 fallback 到 MIMO
    if value_unreliable:
        return False
    return non_zero >= 1 and confidence >= 0.4


def _assign_gains_to_columns(
    hooks,
    self, gains_list: list[dict]
) -> tuple[dict[str, int], dict[str, list[int]]]:
    """将增益列表按 x 位置归档到列（最近中心点 + 偏移修正）。

        MIMO 的 x 位置有系统性左偏约 -0.06，修正后归档更准确。
        """
    gains: dict[str, int] = {k: 0 for k in hooks.COLUMN_REGIONS}
    components: dict[str, list[int]] = {k: [] for k in hooks.COLUMN_REGIONS}

    col_centers = {k: (x0 + x1) / 2 for k, (x0, x1) in hooks.COLUMN_REGIONS.items()}
    # MIMO x 位置系统性左偏修正
    _X_BIAS_CORRECTION = 0.05

    for item in gains_list:
        x_frac = float(item.get("x", 0)) + _X_BIAS_CORRECTION
        val = abs(int(item.get("n", 0)))
        if val <= 0 or val > 40:
            continue

        x_px = x_frac * 1440
        col = min(col_centers, key=lambda k: abs(x_px - col_centers[k]))

        gains[col] += val
        components[col].append(val)

    return gains, components
