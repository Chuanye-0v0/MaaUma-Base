"""Login rewards and training pass dialogs."""
from __future__ import annotations

from typing import Any

import numpy as np


def _has_received_login_reward_text(hooks, text: str) -> bool:
    normalized = "".join(text.split())
    return "获得了" in normalized or bool(hooks.re.search(
        r"已(?:经)?领取(?:了|的)?(?:宝石|胡萝卜|萝卜|ジュエル)", normalized,
    ))


def _received_login_reward_skip_point(
    hooks,
    img: np.ndarray,
    perception: dict[str, Any],
    screen_text: dict[str, Any],
) -> tuple[int, int] | None:
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    received_text_present = hooks.SafeAdvancePlanner._has_received_login_reward_text(normalized)
    if not screen_text.get("resource_terms") and not received_text_present:
        return None
    forbidden_terms = (
        "购买",
        "使用",
        "消费",
        "消耗",
        "支付",
        "补充",
        "恢复",
        "不足",
        "商店",
        "招募",
        "重试",
        "继续吗",
    )
    if any(term in normalized for term in forbidden_terms):
        return None
    if received_text_present and "获得了" not in normalized:
        lines = {"".join(line.split()) for line in str(screen_text.get("normalized_text", "")).splitlines()}
        if (any(term in normalized for term in ("购入", "充值", "付费", "有偿", "花费", "售价", "付款"))
                or "兑换" in lines
                or hooks.re.search(r"(?:所需|兑换)(?:的)?(?:宝石|胡萝卜|萝卜|ジュエル)", normalized)):
            return None
    if perception.get("buttons"):
        return None
    skip = hooks.SafeAdvancePlanner._bottom_right_skip_button(img)
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[
        int(height * 0.03) : int(height * 0.18),
        int(width * 0.12) : int(width * 0.88),
    ]
    if header.size == 0:
        return None
    header_gold = hooks.np.mean(
        (header[:, :, 0] >= 10)
        & (header[:, :, 0] <= 38)
        & (header[:, :, 1] > 80)
        & (header[:, :, 2] > 140)
    )
    header_blue = hooks.np.mean(
        (header[:, :, 0] >= 85)
        & (header[:, :, 0] <= 125)
        & (header[:, :, 1] > 40)
        & (header[:, :, 2] > 100)
    )
    header_washed_out = hooks.np.mean(
        (header[:, :, 1] < 65) & (header[:, :, 2] > 170)
    )
    header_saturated = hooks.np.mean(
        (header[:, :, 1] > 80) & (header[:, :, 2] > 100)
    )
    anniversary_reward_animation = bool(
        received_text_present
        and skip is not None
        and header_washed_out > 0.75
        and header_saturated < 0.12
    )
    banner = hsv[
        int(height * 0.50) : int(height * 0.60),
        int(width * 0.08) : int(width * 0.92),
    ]
    banner_white = (
        float(hooks.np.mean((banner[:, :, 1] < 40) & (banner[:, :, 2] > 200)))
        if banner.size
        else 0.0
    )
    centered_reward_banner = bool(
        received_text_present
        and skip is not None
        and banner_white > 0.55
    )
    if (header_gold < 0.12 or header_blue < 0.35) and not anniversary_reward_animation and not centered_reward_banner:
        return None
    if skip is None and received_text_present:
        region = hsv[
            int(height * 0.88) : int(height * 0.985),
            int(width * 0.82) : int(width * 0.99),
        ]
        core = hsv[
            int(height * 0.91) : int(height * 0.975),
            int(width * 0.86) : int(width * 0.97),
        ]
        compact_white = hooks.np.mean(
            (region[:, :, 1] < 65) & (region[:, :, 2] > 170)
        )
        core_orange = hooks.np.mean(
            (core[:, :, 0] >= 5)
            & (core[:, :, 0] <= 25)
            & (core[:, :, 1] > 80)
            & (core[:, :, 2] > 120)
        )
        if compact_white > 0.15 and core_orange > 0.06:
            skip = (int(width * 0.91), int(height * 0.95))
    if skip is None:
        return None
    if not received_text_present:
        reward_panel = hsv[
            int(height * 0.45) : int(height * 0.76),
            int(width * 0.20) : int(width * 0.80),
        ]
        if reward_panel.size == 0:
            return None
        panel_white = hooks.np.mean(
            (reward_panel[:, :, 1] < 65)
            & (reward_panel[:, :, 2] > 175)
        )
        panel_color = hooks.np.mean(
            (reward_panel[:, :, 1] > 80)
            & (reward_panel[:, :, 2] > 100)
        )
        if panel_white < 0.55 or panel_color < 0.15:
            return None
    return skip


def _training_pass_reset_close_button(
    hooks,
    screen_text: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    required_terms = (
        "训练通行证",
        "统计期间即将重置",
        "高级通行证",
        "购买",
        "关闭",
        "前往训练通行证",
    )
    if not all(term in normalized for term in required_terms):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[
        int(height * 0.30) : int(height * 0.35),
        int(width * 0.02) : int(width * 0.98),
    ]
    panel = hsv[
        int(height * 0.35) : int(height * 0.70),
        int(width * 0.02) : int(width * 0.98),
    ]
    left = hsv[
        int(height * 0.62) : int(height * 0.69),
        int(width * 0.08) : int(width * 0.48),
    ]
    right = hsv[
        int(height * 0.62) : int(height * 0.69),
        int(width * 0.52) : int(width * 0.92),
    ]
    if any(region.size == 0 for region in (header, panel, left, right)):
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    panel_white = hooks.np.mean((panel[:, :, 1] < 70) & (panel[:, :, 2] > 170))
    left_white = hooks.np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 170))
    left_brown = hooks.np.mean(
        (left[:, :, 0] >= 5)
        & (left[:, :, 0] <= 30)
        & (left[:, :, 1] > 50)
        & (left[:, :, 2] > 70)
    )
    right_green = hooks.np.mean(
        (right[:, :, 0] >= 38)
        & (right[:, :, 0] <= 92)
        & (right[:, :, 1] > 70)
        & (right[:, :, 2] > 80)
    )
    if not (
        header_green > 0.65
        and panel_white > 0.75
        and left_white > 0.75
        and left_brown > 0.01
        and right_green > 0.55
    ):
        return None
    return int(width * 0.27), int(height * 0.655)


def _pass_renewal_cancel_button(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    """Locate only the safe white Cancel/Close button on factor/training pass renewal popups."""
    if not isinstance(screen_text, dict) or img is None:
        return None
    raw = str(screen_text.get("normalized_text", ""))
    compact = "".join(raw.split())
    lines = {line.strip() for line in raw.splitlines() if line.strip()}
    is_pass = (
        "因子通行证" in compact
        or "训练通行证" in compact
        or ("通行证" in compact and any(k in compact for k in ("续费", "到期", "过期", "购买", "高级通行证", "特权")))
    )
    if not is_pass or not ("取消" in lines or "关闭" in lines):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header_found = False
    for hy in (0.18, 0.22, 0.26, 0.30, 0.34):
        header = hsv[
            int(height * hy) : int(height * (hy + 0.05)),
            int(width * 0.04) : int(width * 0.96),
        ]
        if header.size == 0:
            continue
        header_green = float(hooks.np.mean(
            (header[:, :, 0] >= 38)
            & (header[:, :, 0] <= 92)
            & (header[:, :, 1] > 70)
            & (header[:, :, 2] > 80)
        ))
        if header_green > 0.55:
            header_found = True
            break
    if not header_found:
        return None
    panel = hsv[int(height * 0.32) : int(height * 0.72), int(width * 0.04) : int(width * 0.96)]
    if panel.size == 0 or float(hooks.np.mean((panel[:, :, 1] < 70) & (panel[:, :, 2] > 170))) < 0.60:
        return None
    for yc in (0.655, 0.720, 0.785, 0.875):
        y1, y2 = int(height * (yc - 0.035)), int(height * (yc + 0.035))
        left = hsv[y1:y2, int(width * 0.08) : int(width * 0.48)]
        right = hsv[y1:y2, int(width * 0.52) : int(width * 0.92)]
        if left.size == 0 or right.size == 0:
            continue
        left_white = float(hooks.np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 170)))
        left_brown = float(hooks.np.mean(
            (left[:, :, 0] >= 5) & (left[:, :, 0] <= 30) & (left[:, :, 1] > 50) & (left[:, :, 2] > 70)
        ))
        right_green = float(hooks.np.mean(
            (right[:, :, 0] >= 38) & (right[:, :, 0] <= 92) & (right[:, :, 1] > 70) & (right[:, :, 2] > 80)
        ))
        if left_white > 0.70 and left_brown > 0.01 and right_green > 0.45:
            return int(width * 0.27), int(height * yc)
        if "关闭" in lines and not any(k in compact for k in ("购买", "续费")):
            mid = hsv[y1:y2, int(width * 0.25) : int(width * 0.75)]
            mid_white = float(hooks.np.mean((mid[:, :, 1] < 70) & (mid[:, :, 2] > 170)))
            mid_brown = float(hooks.np.mean(
                (mid[:, :, 0] >= 5) & (mid[:, :, 0] <= 30) & (mid[:, :, 1] > 50) & (mid[:, :, 2] > 70)
            ))
            mid_green = float(hooks.np.mean(
                (mid[:, :, 0] >= 38) & (mid[:, :, 0] <= 92) & (mid[:, :, 1] > 70) & (mid[:, :, 2] > 80)
            ))
            if mid_white > 0.70 and mid_brown > 0.01 and mid_green < 0.05:
                return int(width * 0.50), int(height * yc)
    return None


def _login_walk_reward_continue_point(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict) or screen_text.get("dangerous"):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    required_terms = (
        "活动",
        "登录散步奖励",
        "可以立刻和优俊少女外出散步了",
        "每天可通过登录散步奖励积蓄1次散步槽",
        "点击",
    )
    if not all(term in normalized for term in required_terms):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    center = hsv[
        int(height * 0.35) : int(height * 0.60),
        int(width * 0.25) : int(width * 0.75),
    ]
    bottom = hsv[
        int(height * 0.78) : int(height * 0.88),
        int(width * 0.25) : int(width * 0.75),
    ]
    if center.size == 0 or bottom.size == 0:
        return None
    center_cyan = hooks.np.mean(
        (center[:, :, 0] >= 85)
        & (center[:, :, 0] <= 110)
        & (center[:, :, 1] > 80)
        & (center[:, :, 2] > 120)
    )
    center_gold = hooks.np.mean(
        (center[:, :, 0] >= 10)
        & (center[:, :, 0] <= 35)
        & (center[:, :, 1] > 80)
        & (center[:, :, 2] > 120)
    )
    bottom_dark = hooks.np.mean(bottom[:, :, 2] < 100)
    if center_cyan < 0.03 or center_gold < 0.12 or bottom_dark < 0.45:
        return None
    return int(width * 0.50), int(height * 0.83)
