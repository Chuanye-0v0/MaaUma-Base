"""本地训练增益 OCR 模块。

用纯 OpenCV 识别训练增益条上的 +N 数字，无需外部 OCR 引擎。
方法：HSV 颜色阈值 → 连通域分析 → 数字区域分组 → 位数/面积推断数值。

输出格式与 MIMO column_crop 一致：
{"gains": [{"x": 0.08, "n": 18}, ...], "confidence": 0.0-1.0, "source": "local_ocr"}
"""

from __future__ import annotations

from itertools import combinations
import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np


def _load_parts():
    """Resolve sibling implementations even when a filename loader selected another backend."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        # The public backend can own core. Give relative imports a private root
        # pointing at this checkout without changing sys.path or the public core.
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    parts = import_module(f"{root}.local_training_ocr_parts")
    hooks = import_module(f"{root}.auto_trainer._split_hooks").ModuleHooks(globals())
    return parts, hooks


_parts, _hooks = _load_parts()

_has_strong_accepted_candidate = _parts.acceptance._has_strong_accepted_candidate

_keep_column_component = _parts.components._keep_column_component
_crop_group_members = _parts.components._crop_group_members
_component_row_threshold = _parts.components._component_row_threshold
_merge_group = _parts.components._merge_group

_recover_ambiguous_twenty_three = _parts.digit_recovery._recover_ambiguous_twenty_three
_recover_ambiguous_single_three = _parts.digit_recovery._recover_ambiguous_single_three
_recover_ambiguous_single_three_from_six = _parts.digit_recovery._recover_ambiguous_single_three_from_six
_component_score_for_digit = _parts.digit_recovery._component_score_for_digit
_recover_short_tail_eight = _parts.digit_recovery._recover_short_tail_eight
_recover_ambiguous_single_four = _parts.digit_recovery._recover_ambiguous_single_four
_recover_current_total_value = _parts.digit_recovery._recover_current_total_value
_looks_like_row_fragment_only = _parts.digit_recovery._looks_like_row_fragment_only

_digit_margins = _parts.rescue_templates._digit_margins
_is_recoverable_primary_sixty_with_rescue_one_x = _parts.rescue_templates._is_recoverable_primary_sixty_with_rescue_one_x

_looks_like_skill_pt_top_row_result = _parts.row_evidence._looks_like_skill_pt_top_row_result
_looks_like_supporting_plus_one = _parts.row_evidence._looks_like_supporting_plus_one
_looks_like_low_score_plus_one = _parts.row_evidence._looks_like_low_score_plus_one
_looks_like_recovered_noisy_fourteen = _parts.row_evidence._looks_like_recovered_noisy_fourteen
_looks_like_skill_pt_top_row_eight = _parts.row_evidence._looks_like_skill_pt_top_row_eight
_recover_ambiguous_skill_pt_six = _parts.row_evidence._recover_ambiguous_skill_pt_six
_recover_ambiguous_single_nine = _parts.row_evidence._recover_ambiguous_single_nine
_looks_like_low_confidence_top_row_five = _parts.row_evidence._looks_like_low_confidence_top_row_five
_recover_top_highlighted_eight = _parts.row_evidence._recover_top_highlighted_eight
_looks_like_current_total_contaminant = _parts.row_evidence._looks_like_current_total_contaminant
_looks_like_tail_digit_contaminant = _parts.row_evidence._looks_like_tail_digit_contaminant

_decision_safe_gain_mappings = _parts.rows._decision_safe_gain_mappings
_gain_limit = _parts.rows._gain_limit
_parse_gain_limit = _parts.rows._parse_gain_limit
_min_score = _parts.rows._min_score
_column_score = _parts.rows._column_score
_row_kind_for_candidate = _parts.rows._row_kind_for_candidate
_tokens_for_gain_value = _parts.rows._tokens_for_gain_value
_row_buckets = _parts.rows._row_buckets
_canonical_column_value = _parts.rows._canonical_column_value

_looks_like_coherent_two_digit_match = _parts.template_matching._looks_like_coherent_two_digit_match

logger = logging.getLogger(__name__)

# 列区域定义（与 training_parser.py 一致）
COLUMN_REGIONS: dict[str, tuple[int, int]] = {
    "speed":   (30, 260),
    "stamina": (260, 490),
    "power":   (490, 720),
    "guts":    (720, 950),
    "wisdom":  (950, 1150),
    "skill_pt": (1150, 1410),
}

_REFERENCE_WIDTH = 1440
_REFERENCE_HEIGHT = 2560
_RESCUE_TEMPLATE_DIR = Path("assets/digit_templates_live_rescue")
_RESCUE_MATCHER: Any | None = None
_ZERO_RESCUE_TEMPLATE_DIR = Path("assets/digit_templates_zero_rescue")
_ZERO_RESCUE_MATCHER: Any | None = None

# ---------- 常量 ----------

# 增益条 y 范围（与 training_parser.py 一致）
_GAIN_Y_TOP = 1490
_GAIN_Y_BOTTOM = 1660

# 橙色文字 HSV 范围
_ORANGE_H_LOW = 10
_ORANGE_H_HIGH = 35
_ORANGE_S_MIN = 100
_ORANGE_V_MIN = 150

# 连通域面积过滤
_MIN_COMPONENT_AREA = 20
_MAX_COMPONENT_AREA = 3000

# Glyph 过滤规则（排除横线/背景噪声）
_GLYPH_MIN_HEIGHT = 20       # 过矮组件（h < 20）→ 非数字
_GLYPH_MAX_ASPECT = 5.0      # 宽高比过大（w/h > 5）→ 横线
_GLYPH_MIN_ASPECT = 0.15     # 宽高比过小（w/h < 0.15）→ 竖线/噪声
_GLYPH_MAX_WIDTH = 80        # 过宽组件（w > 80 且 h < 15）→ 横线
_GLYPH_TYPIAL_MIN_W = 20     # 正常数字最小宽度
_GLYPH_TYPIAL_MAX_W = 60     # 正常数字最大宽度
_GLYPH_TYPIAL_MIN_H = 30     # 正常数字最小高度
_GLYPH_TYPIAL_MAX_H = 70     # 正常数字最大高度

# 数字分组间距阈值（像素）
_GROUP_GAP = 28

# 预期 +N 数量范围
_EXPECTED_GAIN_COUNT = (2, 6)  # 最少 2 个（主增益 + skill_pt），最多 6 个


# 数值置信度上限（面积推断法始终不可靠）
_VALUE_CONFIDENCE_CAP = 0.35


def is_glyph_like(comp: dict) -> bool:
    """判断组件是否像数字/glyph（排除横线、背景噪声）。

    Args:
        comp: 组件字典，需包含 w, h, area 字段。

    Returns:
        True if 组件尺寸符合数字特征。
    """
    return _parts.components.is_glyph_like(_hooks, comp)


def recognize_gains(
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
    return _parts.components.recognize_gains(_hooks, image_path, mode, image=image)


def _recognize_template_production(
    strip: np.ndarray,
    groups: list[dict],
    strip_w: int,
    components: list[dict],
    *,
    image_size: list[int] | None = None,
    normalized_from: list[int] | None = None,
) -> dict[str, Any]:
    """按列裁剪模板匹配：每列独立识别，避免跨列干扰。"""
    return _parts.columns._recognize_template_production(
        _hooks, strip, groups, strip_w, components, image_size=image_size,
        normalized_from=normalized_from,
    )


def _new_column_debug(col_key: str, x0: int, x1: int, image_size: list[int]) -> dict[str, Any]:
    return _parts.rows._new_column_debug(_hooks, col_key, x0, x1, image_size)


def _group_bbox(column_x0: int, group: dict) -> list[int]:
    return _parts.rows._group_bbox(_hooks, column_x0, group)


def _scale_bbox(bbox: list[int], image_size: list[int]) -> list[int]:
    return _parts.rows._scale_bbox(_hooks, bbox, image_size)


def _candidate_status(
    col_key: str,
    value: Any,
    reliable: bool,
    matcher_reason: str,
) -> tuple[str, str]:
    return _parts.rows._candidate_status(_hooks, col_key, value, reliable, matcher_reason)


def _is_wide_layered_gain_value(col_key: str, value: int) -> bool:
    return _parts.rows._is_wide_layered_gain_value(_hooks, col_key, value)


def _is_decision_safe_gain_value(col_key: str, value: Any) -> bool:
    return _parts.rows._is_decision_safe_gain_value(_hooks, col_key, value)


def _is_decision_safe_total_gain_value(col_key: str, value: Any) -> bool:
    return _parts.rows._is_decision_safe_total_gain_value(_hooks, col_key, value)


def _is_parse_preserved_gain_value(col_key: str, value: Any) -> bool:
    return _parts.rows._is_parse_preserved_gain_value(_hooks, col_key, value)


def _build_stats_gain_ocr_debug(
    columns: list[dict[str, Any]],
    *,
    image_size: list[int],
    normalized_from: list[int] | None,
    status: str,
) -> dict[str, Any]:
    return _parts.rows._build_stats_gain_ocr_debug(
        _hooks, columns, image_size=image_size, normalized_from=normalized_from, status=status,
    )


def _candidate_has_plus_digit_signature(candidate: dict[str, Any]) -> bool:
    return _parts.rows._candidate_has_plus_digit_signature(_hooks, candidate)


def _normalize_accepted_candidate_tokens(candidate: dict[str, Any]) -> None:
    return _parts.rows._normalize_accepted_candidate_tokens(_hooks, candidate)


def _row_value_for_candidate(col_key: str, candidate: dict[str, Any]) -> int | None:
    return _parts.rows._row_value_for_candidate(_hooks, col_key, candidate)


def _summarize_column_rows(
    col_key: str,
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    return _parts.rows._summarize_column_rows(_hooks, col_key, candidates)


def _detect_highlighted_top_single_digit(
    col_strip: np.ndarray,
    col_key: str,
    column_x0: int,
    image_size: list[int],
) -> dict[str, Any] | None:
    """Read a top-layer red-highlighted single digit from glyph topology.

    The guts-column ``+4`` uses the same highlighted shell as the existing
    +6/+8/+9 cases, but its single inner red component sits on the exact
    boundary between the historical 9/6 offset buckets.  Keep that evidence
    column-scoped: applying the offset to every column confuses a known +1
    sample with +4.
    """
    return _parts.template_matching._detect_highlighted_top_single_digit(
        _hooks, col_strip, col_key, column_x0, image_size,
    )


def _match_quality(
    col_key: str,
    match_result: dict[str, Any],
    *,
    subset_count: int,
    strong: bool = False,
) -> tuple[Any, ...] | None:
    return _parts.template_matching._match_quality(
        _hooks, col_key, match_result, subset_count=subset_count, strong=strong,
    )


def _get_rescue_template_matcher() -> Any | None:
    global _RESCUE_MATCHER
    if _RESCUE_MATCHER is None:
        from core.gain_template_matcher import GainTemplateMatcher

        _RESCUE_MATCHER = GainTemplateMatcher(_RESCUE_TEMPLATE_DIR)
    return _RESCUE_MATCHER


def _get_zero_rescue_template_matcher() -> Any | None:
    global _ZERO_RESCUE_MATCHER
    if _ZERO_RESCUE_MATCHER is None:
        from core.gain_template_matcher import GainTemplateMatcher

        _ZERO_RESCUE_MATCHER = GainTemplateMatcher(_ZERO_RESCUE_TEMPLATE_DIR)
    return _ZERO_RESCUE_MATCHER


def _should_keep_base_match(
    col_key: str,
    match_result: dict[str, Any],
) -> bool:
    return _parts.template_matching._should_keep_base_match(_hooks, col_key, match_result)


def _match_best_group_variant(
    matcher: Any,
    col_strip: np.ndarray,
    col_key: str,
    group: dict[str, Any],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    return _parts.template_matching._match_best_group_variant(
        _hooks, matcher, col_strip, col_key, group, col_w=col_w, strip_h=strip_h, pad=pad,
    )


def _recover_ten_with_isolated_zero_templates(
    col_strip: np.ndarray,
    members: list[dict[str, Any]],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    return _parts.rescue_templates._recover_ten_with_isolated_zero_templates(
        _hooks, col_strip, members, col_w=col_w, strip_h=strip_h, pad=pad,
    )


def _recover_noisy_top_row_fourteen(
    matcher: Any,
    rescue_matcher: Any,
    col_strip: np.ndarray,
    col_key: str,
    group: dict[str, Any],
    members: list[dict[str, Any]],
    *,
    col_w: int,
    strip_h: int,
    pad: int,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    return _parts.rescue_templates._recover_noisy_top_row_fourteen(
        _hooks, matcher, rescue_matcher, col_strip, col_key, group, members, col_w=col_w,
        strip_h=strip_h, pad=pad,
    )


def _should_prefer_rescue_full_result(
    col_key: str,
    group: dict[str, Any],
    primary_result: dict[str, Any],
    rescue_result: dict[str, Any],
) -> bool:
    return _parts.rescue_templates._should_prefer_rescue_full_result(
        _hooks, col_key, group, primary_result, rescue_result,
    )


def _compose_rescue_prefix_with_primary_suffix(
    col_key: str,
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    member_count: int,
) -> dict[str, Any] | None:
    return _parts.rescue_templates._compose_rescue_prefix_with_primary_suffix(
        _hooks, col_key, primary_result, rescue_prefix_result, member_count,
    )


def _compose_rescue_prefix_with_two_hole_eight(
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    component_crops: list[np.ndarray],
) -> dict[str, Any] | None:
    return _parts.rescue_templates._compose_rescue_prefix_with_two_hole_eight(
        _hooks, primary_result, rescue_prefix_result, component_crops,
    )


def _tail_is_unambiguous_three_not_zero(crop: np.ndarray) -> bool:
    """Accept a three tail only when its orange topology excludes zero."""
    return _parts.rescue_templates._tail_is_unambiguous_three_not_zero(_hooks, crop)


def _compose_rescue_prefix_with_tail_three_topology(
    primary_result: dict[str, Any],
    rescue_prefix_result: dict[str, Any] | None,
    component_crops: list[np.ndarray],
) -> dict[str, Any] | None:
    """Use independent prefix and topology evidence for a 3/0 tail tie."""
    return _parts.rescue_templates._compose_rescue_prefix_with_tail_three_topology(
        _hooks, primary_result, rescue_prefix_result, component_crops,
    )


def _orange_glyph_large_hole_count(crop: np.ndarray) -> int:
    return _parts.rescue_templates._orange_glyph_large_hole_count(_hooks, crop)


def _build_candidate(
    col_key: str,
    column_x0: int,
    group: dict[str, Any],
    match_result: dict[str, Any],
    image_size: list[int],
) -> dict[str, Any]:
    return _parts.acceptance._build_candidate(_hooks, col_key, column_x0, group, match_result, image_size)


def _apply_column_acceptance_rules(
    col_key: str,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return _parts.acceptance._apply_column_acceptance_rules(_hooks, col_key, candidates)


def _candidate_contributes_to_column_value(
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    return _parts.acceptance._candidate_contributes_to_column_value(_hooks, col_key, candidate)


def _candidate_blocks_column_acceptance(
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    return _parts.acceptance._candidate_blocks_column_acceptance(_hooks, col_key, candidate)


def _candidate_blocks_overall_reliability(
    col_key: str,
    candidate: dict[str, Any],
) -> bool:
    return _parts.acceptance._candidate_blocks_overall_reliability(_hooks, col_key, candidate)


def _looks_like_low_risk_row(col_key: str, candidate: dict[str, Any]) -> bool:
    return _parts.row_evidence._looks_like_low_risk_row(_hooks, col_key, candidate)


def _looks_like_skill_pt_top_row(col_key: str, candidate: dict[str, Any]) -> bool:
    return _parts.row_evidence._looks_like_skill_pt_top_row(_hooks, col_key, candidate)


def _recover_narrow_one_teen_value(
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    return _parts.digit_recovery._recover_narrow_one_teen_value(_hooks, col_key, candidate)


def _recover_teen_value(col_key: str, candidate: dict[str, Any]) -> int | None:
    return _parts.digit_recovery._recover_teen_value(_hooks, col_key, candidate)


def _recover_narrow_leading_one_multidigit_value(
    col_key: str,
    candidate: dict[str, Any],
) -> int | None:
    """Recover a bottom-row +1x/+1xx with a narrow leading glyph."""
    return _parts.digit_recovery._recover_narrow_leading_one_multidigit_value(_hooks, col_key, candidate)


def _assign_column_local(x_px: float) -> str:
    """本地列归档：根据 x 像素位置分配到最近的列中心。"""
    return _parts.components._assign_column_local(_hooks, x_px)


def _recognize_with_templates(
    strip: np.ndarray,
    groups: list[dict],
    strip_w: int,
    components: list[dict],
) -> dict[str, Any]:
    """用模板匹配识别增益数字（debug 用，value_unreliable 始终 True）。"""
    return _parts.components._recognize_with_templates(_hooks, strip, groups, strip_w, components)


# ---------- 内部函数 ----------

def _empty_result(reason: str) -> dict[str, Any]:
    return _parts.components._empty_result(_hooks, reason)


def _group_components(components: list[dict]) -> list[dict]:
    """Group adjacent glyph components without merging stacked gain rows."""
    return _parts.components._group_components(_hooks, components)


def _calc_position_confidence(gains: list[dict], components: list[dict]) -> float:
    """计算位置置信度（不含数值可靠性）。"""
    return _parts.components._calc_position_confidence(_hooks, gains, components)
