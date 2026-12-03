"""Reference-image geometry, training type aliases and gain limits."""
from __future__ import annotations

import re


# ---------- 训练类型映射 ----------

TYPE_MAP = {
    # 中文
    "速度": "speed",
    "耐力": "stamina",
    "力量": "power",
    "毅力": "guts",
    "根性": "guts",
    "智力": "wisdom",
    # 英文
    "speed": "speed",
    "stamina": "stamina",
    "power": "power",
    "guts": "guts",
    "wisdom": "wisdom",
}

# ---------- 文件名推断训练类型 ----------

_FILENAME_TYPE_RE = re.compile(
    r"(?:^|[_-])(?:training[_-])?(speed|stamina|power|guts|wisdom)(?:$|[_-])",
    re.IGNORECASE,
)

_FAILURE_RATE_ROIS: dict[str, tuple[float, float, float, float]] = {
    "speed": (0.00, 0.69, 0.34, 0.82),
    "stamina": (0.20, 0.69, 0.45, 0.82),
    "power": (0.36, 0.69, 0.65, 0.82),
    "guts": (0.52, 0.69, 0.84, 0.82),
    "wisdom": (0.70, 0.69, 1.00, 0.82),
}

# L'Arc's first-turn card is narrower than the legacy five-tab card.  Keep
# this explicit to the L'Arc path; the legacy ROI geometry remains unchanged.
_LARC_FAILURE_RATE_ROIS: dict[str, tuple[float, float, float, float]] = {
    "speed": (0.00, 0.69, 0.23, 0.82),
    "stamina": (0.14, 0.69, 0.39, 0.82),
    "power": (0.31, 0.69, 0.56, 0.82),
    "guts": (0.47, 0.69, 0.72, 0.82),
    "wisdom": (0.63, 0.69, 0.88, 0.82),
}


_GM_SELECTED_FRAGMENT_ROIS: dict[str, tuple[float, float, float, float]] = {
    "speed": (0.0486, 0.7344, 0.1319, 0.7891),
    "stamina": (0.2222, 0.7344, 0.3056, 0.7891),
    "power": (0.4583, 0.7422, 0.5486, 0.7930),
    "guts": (0.5833, 0.7188, 0.7500, 0.7930),
    "wisdom": (0.8125, 0.7422, 0.9028, 0.7891),
}

_GM_SELECTED_FRAGMENT_CARD_ROIS: dict[str, tuple[float, float, float, float]] = {
    "speed": (0.0600, 0.7800, 0.1600, 0.8400),
    "stamina": (0.3050, 0.7900, 0.3750, 0.8300),
    "power": (0.3800, 0.7500, 0.6200, 0.8600),
    "guts": (0.7600, 0.7400, 1.0000, 0.8400),
    "wisdom": (0.7200, 0.8200, 0.8300, 0.9000),
}


# ---------- 列裁剪区域定义 ----------

# 1440x2560 竖屏训练页，训练增益栏位的固定坐标范围
# 增益数字（橙色 +N）分布在 y=1490-1660 区域
# 技能点可能有两行（+4 和 +7 分开显示）
_GAIN_Y_TOP = 1490
_GAIN_Y_BOTTOM = 1660

COLUMN_REGIONS: dict[str, tuple[int, int]] = {
    "speed":   (30, 260),
    "stamina": (260, 490),
    "power":   (490, 720),
    "guts":    (720, 950),
    "wisdom":  (950, 1150),
    "skill_pt": (1150, 1410),
}


# ---------- 增益合理性校验 ----------

# 单次训练的属性增益不太可能超过这些值
_MAX_STAT_GAIN = 40    # sp/st/pw/gt/ws 的合理上限
_MAX_LAYERED_STAT_GAIN = 199
_MAX_SKILL_PT_GAIN = 60  # Legacy fallback only; verified gain rows are not capped here.
