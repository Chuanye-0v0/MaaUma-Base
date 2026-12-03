"""训练页结构化提取模块

从训练页截图中提取结构化数据，采用 mimo 视觉模型 + OpenCV 混合方案：
- mimo: 数值增益、失败率、训练类型
- OpenCV: 支援卡数量、碎片颜色、体力条

⚠ LEGACY/OFFLINE-ONLY：Mimo 路径仅用于离线评测与调试，严禁接入 live 感知链路；
live 识别必须走本地 OCR/模板/几何，外部多模态不得参与按钮/界面识别。

列裁剪方案（column-based）：
- 按固定 x 坐标裁剪 6 个训练增益栏位
- 每栏独立发送 MIMO 识别 +N 数字
- 避免整图列错位问题
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.frame_io import io_path, read_image_compat
from core.support_slot_recognizer import SupportSlotRecognizer
from core.grand_masters_fragment_recognizer import (
    recognize_grand_masters_training_fragment,
)
from core.main_menu_state import _analyze_fragments
from core.training_gain_reliability import (
    classify_reliable_exact_gain,
    validate_dynamic_gain_column,
)
from core.auto_trainer.numeric_ocr_shadow import PpOcrV5NumericReader
from core.failure_rate_glyph_kernel import (
    classify_failure_digit_glyph,
    extract_glow_resistant_foreground,
    find_failure_percent_start_glyph,
    split_touching_failure_digits,
)

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.training_parser_parts import (
    failure_bubble as _failure_bubble,
    failure_digits as _failure_digits,
    field_reliability as _field_reliability,
    fragments as _fragments,
    gain_readers as _gain_readers,
    gain_validation as _gain_validation,
    indicators as _indicators,
    layout as _layout,
    offline_mimo as _offline_mimo,
    scenario as _scenario,
)
from core.training_parser_parts.layout import (
    _FILENAME_TYPE_RE,
    _GAIN_Y_BOTTOM,
    _GAIN_Y_TOP,
    _MAX_LAYERED_STAT_GAIN,
    _MAX_SKILL_PT_GAIN,
    _MAX_STAT_GAIN,
)
from core.training_parser_parts.gain_validation import (
    _safe_gain_int,
    _dynamic_candidate_rows,
    _is_vetted_power_five_plus_three_recovery,
)


# Keep late-bound dependencies local to this facade, including filename-loaded bridge copies.
_hooks = _ModuleHooks(globals())

logger = logging.getLogger(__name__)
_FAILURE_CTX = threading.local()


# ---------- 数据结构 ----------

@dataclass
class StatsGain:
    speed: int | None = None
    stamina: int | None = None
    power: int | None = None
    guts: int | None = None
    wisdom: int | None = None
    skill_pt: int | None = None


def _stats_gain_from_mapping(values: dict[str, Any] | None) -> StatsGain | None:
    return _gain_validation._stats_gain_from_mapping(_hooks, values)


def _accepted_row_values(column: dict[str, Any]) -> list[dict[str, Any]]:
    return _gain_validation._accepted_row_values(_hooks, column)


def _column_canonical_is_decision_safe(
    attr: str,
    column: dict[str, Any],
) -> int | None:
    return _gain_validation._column_canonical_is_decision_safe(_hooks, attr, column)


def _conservative_stats_gain_from_ocr(
    stats_gain_ocr: dict[str, Any] | None,
) -> dict[str, int]:
    return _gain_validation._conservative_stats_gain_from_ocr(_hooks, stats_gain_ocr)


@dataclass
class TrainingData:
    screen: str = "training_menu"
    training_type: str = "unknown"
    stats_gain: StatsGain = field(default_factory=StatsGain)
    base_gain: StatsGain | None = None
    bonus_gain: StatsGain | None = None
    stats_gain_total: StatsGain | None = None
    failure_rate: int | None = None
    failure_rate_ocr: dict | None = None
    support_count: int | None = None
    visible_portrait_count: int | None = None
    effective_support_count: int | None = None
    non_support_npc_count: int | None = None
    unresolved_portrait_count: int | None = None
    hint_count: int | None = None
    friendship: bool | None = None
    fragment_color: str | None = None
    fragment_stat: str | None = None
    fragment_available: bool | None = None
    fragment_state: str | None = None
    fragment_count: int | None = None
    fragments: list[dict[str, Any]] = field(default_factory=list)
    scenario_mechanics: dict[str, Any] = field(default_factory=dict)
    vitality_bar_percent: int | None = None
    confidence: float = 0.0
    unknown_fields: list[str] = field(default_factory=list)
    field_reliability: dict[str, Any] = field(default_factory=dict)
    raw_mimo: dict | None = None
    stats_gain_ocr: dict | None = None
    support_slots: list[dict[str, Any]] = field(default_factory=list)
    support_slots_source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["stats_gain"] = asdict(self.stats_gain)
        d["base_gain"] = asdict(self.base_gain) if self.base_gain is not None else None
        d["bonus_gain"] = asdict(self.bonus_gain) if self.bonus_gain is not None else None
        d["stats_gain_total"] = asdict(self.stats_gain_total) if self.stats_gain_total is not None else None
        return d

    def to_json(self, pretty: bool = False) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2 if pretty else None)


# Each loaded parser owns its mutable tables. A detached parser may tune its own ROIs.
TYPE_MAP = _layout.TYPE_MAP.copy()
_FAILURE_RATE_ROIS: dict[str, tuple[float, float, float, float]] = _layout._FAILURE_RATE_ROIS.copy()
_LARC_FAILURE_RATE_ROIS: dict[str, tuple[float, float, float, float]] = _layout._LARC_FAILURE_RATE_ROIS.copy()
_GM_SELECTED_FRAGMENT_ROIS: dict[str, tuple[float, float, float, float]] = _layout._GM_SELECTED_FRAGMENT_ROIS.copy()
_GM_SELECTED_FRAGMENT_CARD_ROIS: dict[str, tuple[float, float, float, float]] = (
    _layout._GM_SELECTED_FRAGMENT_CARD_ROIS.copy()
)
COLUMN_REGIONS: dict[str, tuple[int, int]] = _layout.COLUMN_REGIONS.copy()


@dataclass(frozen=True)
class _FailureRateRead:
    value: int | None = None
    digit_count: int = 0
    incomplete: bool = False


def infer_training_type_from_filename(image_path: str | Path) -> str | None:
    """从文件名推断训练类型，如 training_speed.png -> 'speed'。"""
    m = _FILENAME_TYPE_RE.search(Path(image_path).stem)
    return m.group(1).lower() if m else None


GRAND_MASTERS_LEGACY_FRAGMENT_GATE_V1 = "legacy_v1_reviewed_crop"


class TrainingParser:
    """解析训练页截图，返回 TrainingData。"""

    _CACHE_VERSION = "training_parser_mimo_v2"

    def __init__(
        self,
        use_mimo: bool = False,
        cache_dir: str | Path | None = "logs/cache/training_parser",
        cache_enabled: bool = True,
        recognition_mode: str = "template",  # "template" | "dynamic" | "lightweight" | "mimo" | "auto" | "local"
        grand_masters_legacy_fragment_gate: str | None = None,
        numeric_reader: Any | None = None,
        larc_roster_path: str | Path | None = None,
    ):
        if grand_masters_legacy_fragment_gate not in {
            None,
            GRAND_MASTERS_LEGACY_FRAGMENT_GATE_V1,
        }:
            raise ValueError(
                "unsupported grand_masters_legacy_fragment_gate: "
                f"{grand_masters_legacy_fragment_gate}"
            )
        self._use_mimo = use_mimo
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._cache_enabled = cache_enabled and self._cache_dir is not None
        self._recognition_mode = recognition_mode
        self._grand_masters_legacy_fragment_gate = (
            grand_masters_legacy_fragment_gate
        )
        self._numeric_reader = numeric_reader
        self._numeric_reader_init_attempted = numeric_reader is not None
        self._lightweight_reader = None
        self._lightweight_reader_init_attempted = False
        self._support_slot_recognizer = SupportSlotRecognizer()
        self._larc_support_reader = None
        self._larc_roster = None
        self._larc_roster_path = Path(larc_roster_path) if larc_roster_path is not None else None
        self._larc_capture_source = None

    def bind_larc_capture(self, source: dict[str, Any]) -> None:
        """Called with the capture manifest's run, turn and raw-frame binding."""
        return _scenario.bind_larc_capture(self, source)

    @property
    def larc_roster_path(self):
        return self._larc_roster_path

    def get_larc_roster(self, run_session_id: str):
        return _scenario.get_larc_roster(_hooks, self, run_session_id)

    def refresh_larc_roster(self, run_session_id: str) -> bool:
        """Observe an explicit same-run portrait relocation by image cleanup."""
        return _scenario.refresh_larc_roster(self, run_session_id)

    def record_larc_ss_execution(self, receipt: dict[str, Any]) -> bool:
        return _scenario.record_larc_ss_execution(self, receipt)

    def parse(self, image_path: str | Path) -> TrainingData:
        """Legacy Grand Masters entry point; formal callers pass a scenario."""
        return self.parse_for_scenario(image_path, scenario="grand_masters")

    def parse_for_scenario(self, image_path: str | Path, *, scenario: str | None) -> TrainingData:
        return _scenario.parse_for_scenario(_hooks, self, image_path, scenario=scenario)

    # ========== OpenCV 检测 ==========

    def _recognize_support_slots(
        self,
        image_path: Path,
        img: np.ndarray,
        result: TrainingData,
    ) -> bool:
        return _indicators._recognize_support_slots(_hooks, self, image_path, img, result)

    def _detect_support_count(self, img: np.ndarray, result: TrainingData) -> None:
        """通过圆形检测估算支援卡头像数量。"""
        return _indicators._detect_support_count(_hooks, self, img, result)

    def _detect_fragment_color(self, img: np.ndarray, result: TrainingData) -> None:
        """检测碎片颜色。"""
        return _fragments._detect_fragment_color(_hooks, self, img, result)

    @staticmethod
    def _detect_grand_masters_inventory(img: np.ndarray) -> dict[str, Any]:
        """Read the left knowledge table without treating it as a reward."""
        return _fragments._detect_grand_masters_inventory(_hooks, img)

    def _detect_grand_masters_selected_fragment(
        self, img: np.ndarray, result: TrainingData
    ) -> bool:
        return _fragments._detect_grand_masters_selected_fragment(_hooks, self, img, result)

    @staticmethod
    def _classify_grand_masters_fragment_color(
        crop: np.ndarray,
    ) -> tuple[str | None, float]:
        return _fragments._classify_grand_masters_fragment_color(_hooks, crop)

    @staticmethod
    def _classify_grand_masters_fragment_stat(
        crop: np.ndarray,
        *,
        training_type: str,
        color: str,
    ) -> str | None:
        return _fragments._classify_grand_masters_fragment_stat(
            _hooks, crop, training_type=training_type, color=color,
        )

    @staticmethod
    def _looks_like_double_grand_masters_fragment(
        crop: np.ndarray,
        *,
        training_type: str,
        color: str,
    ) -> bool:
        return _fragments._looks_like_double_grand_masters_fragment(
            _hooks, crop, training_type=training_type, color=color,
        )

    @staticmethod
    def _looks_like_grand_masters_effect_active(img: np.ndarray) -> bool:
        return _fragments._looks_like_grand_masters_effect_active(_hooks, img)

    def _detect_failure_rate(
        self,
        img: np.ndarray,
        result: TrainingData,
        *,
        scenario: str | None = None,
        _canonical_720: np.ndarray | None = None,
    ) -> None:
        """检测失败率（蓝色文字区域存在性）。"""
        return _failure_bubble._detect_failure_rate(
            self, img, result, scenario=scenario, _canonical_720=_canonical_720,
        )

    def _detect_failure_rate_bubble(
        self,
        img: np.ndarray,
        training_type: str,
        *,
        scenario: str | None = None,
        _canonical_720: np.ndarray | None = None,
    ) -> tuple[int | None, bool, dict[str, Any]]:
        return _failure_bubble._detect_failure_rate_bubble(
            _hooks, self, img, training_type, scenario=scenario, _canonical_720=_canonical_720,
        )

    @staticmethod
    def _crop_failure_rate_roi(img: np.ndarray, tab: str) -> np.ndarray | None:
        return _failure_bubble._crop_failure_rate_roi(_hooks, img, tab)

    @staticmethod
    def _crop_failure_rate_roi_with_bbox(
        img: np.ndarray,
        tab: str,
        *,
        rois: dict[str, tuple[float, float, float, float]] | None = None,
    ) -> tuple[np.ndarray | None, list[int] | None]:
        return _failure_bubble._crop_failure_rate_roi_with_bbox(_hooks, img, tab, rois=rois)

    def _read_failure_rate_from_tab_roi(
        self,
        roi: np.ndarray,
        *,
        dense_blue: bool = False,
    ) -> tuple[int | None, bool, dict[str, Any]]:
        return _failure_bubble._read_failure_rate_from_tab_roi(_hooks, self, roi, dense_blue=dense_blue)

    def _crop_failure_rate_bubble_from_mask(
        self,
        roi: np.ndarray,
        mask: np.ndarray,
        *,
        row_fill_ratio: float = 0.20,
    ) -> tuple[np.ndarray | None, int | None, list[int] | None]:
        return _failure_bubble._crop_failure_rate_bubble_from_mask(
            _hooks, self, roi, mask, row_fill_ratio=row_fill_ratio,
        )

    def _read_failure_rate_digits(self, bubble: np.ndarray) -> _FailureRateRead:
        return _failure_digits._read_failure_rate_digits(_hooks, self, bubble)

    def _read_failure_rate_digits_from_masks(
        self,
        white: np.ndarray,
        yellow: np.ndarray,
    ) -> _FailureRateRead:
        return _failure_digits._read_failure_rate_digits_from_masks(_hooks, self, white, yellow)

    def _failure_digits_to_value(self, digits: list[str]) -> int | None:
        return _failure_digits._failure_digits_to_value(self, digits)

    def _digits_from_failure_mask(self, mask: np.ndarray) -> list[str] | None:
        return _failure_digits._digits_from_failure_mask(_hooks, self, mask)

    @staticmethod
    def _failure_percent_start(mask: np.ndarray) -> int | None:
        """Find the percent delimiter by two diagonal rings and its slash."""
        return _failure_digits._failure_percent_start(_hooks, mask)

    @staticmethod
    def _filter_failure_digit_components(
        components: list[tuple[int, int, int, int, int, int]],
    ) -> list[tuple[int, int, int, int, int, int]]:
        return _failure_digits._filter_failure_digit_components(components)

    @staticmethod
    def _classify_failure_digit(
        labels: np.ndarray,
        label: int,
        x: int,
        y: int,
        w: int,
        h: int,
        area: int,
    ) -> str | None:
        return _failure_digits._classify_failure_digit(_hooks, labels, label, x, y, w, h, area)

    @staticmethod
    def _failure_digit_segments(crop: np.ndarray) -> dict[str, float]:
        return _failure_digits._failure_digit_segments(_hooks, crop)

    @staticmethod
    def _merge_index_ranges(indices: np.ndarray) -> list[tuple[int, int]]:
        return _failure_digits._merge_index_ranges(indices)

    def _detect_vitality(self, img: np.ndarray, result: TrainingData) -> None:
        """检测体力条百分比。"""
        return _indicators._detect_vitality(_hooks, self, img, result)

    def _detect_hint_count(self, img: np.ndarray, result: TrainingData) -> None:
        """检测红点/技能启发数量（保守检测，高误报率时返回 None）。

        红点特征：亮红色小圆圈 + 白色感叹号，在支援卡头像附近。
        当前纯 OpenCV 难以可靠区分红点与其他红色 UI 元素，
        因此采用保守策略：只在明显匹配时输出，否则标记为不可靠。
        """
        return _indicators._detect_hint_count(_hooks, self, img, result)

    def _detect_hint_count_conservative(self, img: np.ndarray, result: TrainingData) -> None:
        return _indicators._detect_hint_count_conservative(_hooks, self, img, result)

    @staticmethod
    def _hint_count_candidate_is_plausible(value: Any, support_count: int | None) -> bool:
        return _indicators._hint_count_candidate_is_plausible(value, support_count)

    # ========== 本地模板 OCR 提取 ==========

    def _extract_via_dynamic_ocr(
        self, img: np.ndarray, result: TrainingData, *, lightweight: bool = False,
        scenario: str | None = None,
    ) -> bool:
        """Adapt either local reader to the same verified two-row gain contract."""
        return _gain_readers._extract_via_dynamic_ocr(
            _hooks, self, img, result, lightweight=lightweight, scenario=scenario,
        )

    def _extract_via_local_template(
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
        return _gain_readers._extract_via_local_template(_hooks, self, image_path, result, image=image)

    # ========== 本地 OCR 提取 ==========

    def _extract_via_local_ocr(
        self,
        image_path: str,
        result: TrainingData,
        *,
        image: np.ndarray | None = None,
    ) -> bool:
        """用本地 OpenCV OCR（模板安全模式）识别增益数字。"""
        return _gain_readers._extract_via_local_ocr(_hooks, self, image_path, result, image=image)

    def _assign_gains_to_columns(
        self, gains_list: list[dict]
    ) -> tuple[dict[str, int], dict[str, list[int]]]:
        """将增益列表按 x 位置归档到列（最近中心点 + 偏移修正）。

        MIMO 的 x 位置有系统性左偏约 -0.06，修正后归档更准确。
        """
        return _gain_readers._assign_gains_to_columns(_hooks, self, gains_list)

    # ========== mimo 远程提取 ==========

    def _extract_via_mimo(self, image_path: str, result: TrainingData) -> None:
        """用 mimo2.5 提取数值增益和训练类型。

        优先使用列裁剪方案（column-based），每栏独立识别 +N。
        如果列裁剪结果不足，回退到整图方案。
        """
        return _offline_mimo._extract_via_mimo(_hooks, self, image_path, result)

    def _extract_via_columns(
        self, image_path: str, client: Any, result: TrainingData
    ) -> bool:
        """列裁剪方案：裁剪增益条，单次 MIMO 调用识别所有 +N 及其 x 位置。

        Returns:
            True if enough data was extracted (>=3 non-zero gains).
        """
        return _offline_mimo._extract_via_columns(_hooks, self, image_path, client, result)

    def _extract_via_whole_image(
        self, image_path: str, client: Any, result: TrainingData
    ) -> None:
        """整图 fallback 方案（原有逻辑）。"""
        return _offline_mimo._extract_via_whole_image(_hooks, self, image_path, client, result)

    def _apply_gains_from_mimo(self, parsed: dict, sg: StatsGain) -> None:
        """Legacy MIMO helper: external candidates never populate decision gains."""
        return _offline_mimo._apply_gains_from_mimo(self, parsed, sg)

    @staticmethod
    def _check_pt_misassign(parsed: dict, result: TrainingData) -> None:
        """检测 pt 点是否被误分配到非 sk 字段。

        如果 sk_c（技能点组件）有值，但 sk=0 或 None，
        同时 pw/gt/ws 有值疑似来自 pt 点区域，标记 warning。
        """
        return _offline_mimo._check_pt_misassign(parsed, result)
    @staticmethod
    def _safe_int(value) -> int | None:
        return _offline_mimo._safe_int(value)

    def _call_mimo_cached(
        self,
        mode: str,
        image_bytes: bytes,
        prompt: str,
        call,
    ) -> Any:
        """Call MIMO with a disk cache keyed by image content and prompt."""
        return _offline_mimo._call_mimo_cached(_hooks, self, mode, image_bytes, prompt, call)

    @staticmethod
    def _is_verified_layered_stat_gain(
        attr: str,
        value: int,
        result: TrainingData,
    ) -> bool:
        return _gain_validation._is_verified_layered_stat_gain(_hooks, attr, value, result)

    @staticmethod
    def _validate_gains(sg: StatsGain, result: TrainingData) -> None:
        """校验增益数值合理性，异常值置 None 并标记。"""
        return _gain_validation._validate_gains(_hooks, sg, result)

    def _extract_json_from_mimo(self, text: str) -> dict | None:
        """从 mimo 返回文本中提取 JSON。

        支持三种格式：
        1. 纯 JSON：{"t":"speed",...}
        2. Markdown fenced JSON：```json\n{...}\n```
        3. 普通文本夹 JSON：识别结果如下：{...}
        """
        return _offline_mimo._extract_json_from_mimo(_hooks, self, text)

    def _populate_field_reliability(self, result: TrainingData) -> None:
        return _field_reliability._populate_field_reliability(_hooks, self, result)

    @staticmethod
    def _column_field_reliability(column: dict[str, Any]) -> str:
        return _field_reliability._column_field_reliability(_hooks, column)

    @staticmethod
    def _scalar_field_reliability(value: Any, debug: dict | None) -> str:
        return _field_reliability._scalar_field_reliability(value, debug)

    @staticmethod
    def _fragment_field_reliability(fragments: list[dict[str, Any]]) -> str:
        return _field_reliability._fragment_field_reliability(fragments)

    # ========== 置信度 ==========

    def _calc_confidence(self, result: TrainingData) -> float:
        return _field_reliability._calc_confidence(self, result)

    def _collect_unknowns(self, result: TrainingData) -> list[str]:
        return _field_reliability._collect_unknowns(self, result)


# ---------- 便捷函数 ----------

def parse_training_screenshot(
    image_path: str | Path,
    use_mimo: bool = True,
) -> dict[str, Any]:
    """一次性解析训练截图，返回结构化 dict。"""
    parser = TrainingParser(use_mimo=use_mimo)
    data = parser.parse(image_path)
    return data.to_dict()


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python -m core.training_parser <image_path> [--no-mimo] [--pretty]")
        sys.exit(1)

    image = sys.argv[1]
    use_mimo = "--no-mimo" not in sys.argv
    pretty = "--pretty" in sys.argv

    result = parse_training_screenshot(image, use_mimo=use_mimo)
    print(json.dumps(result, ensure_ascii=False, indent=2 if pretty else None))
