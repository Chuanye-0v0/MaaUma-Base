"""Finish-training confirmations, training summaries and final ratings."""
from __future__ import annotations

from typing import Any

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy


def _finish_training_cancel_for_unused_points(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
    *,
    unused_points: int | None = None,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    match = hooks.re.search(r"剩余技能点数(\d+)", normalized)
    fallback_values = [
        int(value)
        for value in hooks.re.findall(r"(?<!\d)(\d{1,5})(?!\d)", normalized)
    ]
    if unused_points is None:
        unused_points = (
            int(match.group(1))
            if match is not None
            else max(fallback_values, default=0)
        )
    if (
        "养成结束确认" not in normalized
        or unused_points <= 0
        or "未使用的技能点数将作废" not in normalized
    ):
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    return round(width * 0.279), round(height * 0.718)


def _plan_finish_training_confirmation(
    hooks,
    self,
    finish_button: tuple[int, int],
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
    evidence: dict[str, Any],
    *,
    allow_finish_training_with_unused_skill_points: bool,
    visual_fallback: bool = False,
) -> dict[str, Any]:
    text = str((screen_text or {}).get("normalized_text", ""))
    unused_points = hooks._unused_skill_points_from_visible_text(text)
    compact = "".join(text.split())
    unused_warning = "剩余技能点数" in compact or "未使用的技能点数将作废" in compact
    if (
        unused_points is None
        and not allow_finish_training_with_unused_skill_points
        and "养成结束确认" in compact
        and "剩余技能点数" in compact
        and "未使用的技能点数将作废" in compact
    ):
        height, width = img.shape[:2]
        roi = img[round(height * 0.574):round(height * 0.617),
                  round(width * 0.55):round(width * 0.95)]
        if roi.size:
            hsv = hooks.cv2.cvtColor(roi, hooks.cv2.COLOR_BGR2HSV)
            mask = hooks.cv2.inRange(hsv, (8, 100, 120), (40, 255, 255))
            x, y, w, h = hooks.cv2.boundingRect(mask)
            if w and h and x > 2 and y > 2 and x + w + 2 < roi.shape[1] and y + h + 2 < roi.shape[0]:
                from core.numeric_ocr_crosscheck import read_number

                digit_crop = roi[y - 3:y + h + 3, x - 3:x + w + 3]
                digit_crop = hooks.cv2.resize(digit_crop, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC)
                result = read_number(digit_crop, maximum=9999, prefixes=("",))
                evidence["finish_training_remaining_points_ocr"] = result
                if result["status"] == "accepted":
                    unused_points = result["value"]
    if allow_finish_training_with_unused_skill_points or unused_points == 0:
        return self._tap_decision(
            "finish_training_confirm", "safe_advance.finish_training", finish_button, evidence,
        )
    if visual_fallback and not unused_warning:
        return self._configured_decision("finish_training_confirm", img, evidence) or self._tap_decision(
            "finish_training_confirm", "safe_advance.finish_training", finish_button, evidence,
        )
    cancel = self._finish_training_cancel_for_unused_points(screen_text, img, unused_points=unused_points)
    if cancel is not None:
        return self._tap_decision(
            "cancel_career_end_finish", "safe_advance.career_end_finish_cancel", cancel, evidence,
        )
    return self._stop("finish_training_unused_points_unverified", evidence=evidence)


def _finish_training_confirm_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    if perception.get("screen") != "modal_confirm":
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.22) : int(height * 0.30), int(width * 0.02) : int(width * 0.98)]
    body = hsv[int(height * 0.31) : int(height * 0.78), int(width * 0.02) : int(width * 0.98)]
    warning = hsv[int(height * 0.60) : int(height * 0.68), int(width * 0.02) : int(width * 0.98)]
    confirm_zone = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.50) : int(width * 0.95)]
    cancel_zone = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.05) : int(width * 0.50)]
    if (
        header.size == 0
        or body.size == 0
        or warning.size == 0
        or confirm_zone.size == 0
        or cancel_zone.size == 0
    ):
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_graywhite = hooks.np.mean((body[:, :, 1] < 90) & (body[:, :, 2] > 120))
    warning_red_orange = hooks.np.mean(
        (
            ((warning[:, :, 0] <= 12) | ((warning[:, :, 0] >= 170) & (warning[:, :, 0] <= 179)))
            | ((warning[:, :, 0] >= 5) & (warning[:, :, 0] <= 30))
        )
        & (warning[:, :, 1] > 70)
        & (warning[:, :, 2] > 100)
    )
    confirm_green = hooks.np.mean(
        (confirm_zone[:, :, 0] >= 38)
        & (confirm_zone[:, :, 0] <= 92)
        & (confirm_zone[:, :, 1] > 70)
        & (confirm_zone[:, :, 2] > 80)
    )
    cancel_white = hooks.np.mean((cancel_zone[:, :, 1] < 70) & (cancel_zone[:, :, 2] > 175))

    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.50 <= cx <= width * 0.95):
            continue
        if not (height * 0.66 <= cy <= height * 0.78):
            continue
        if not (width * 0.30 <= w <= width * 0.55):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if (
        header_green > 0.45
        and body_graywhite > 0.75
        and warning_red_orange > 0.045
        and confirm_green > 0.25
        and cancel_white > 0.80
        and len(candidates) == 1
    ):
        _area, x, y = candidates[0]
        return x, y
    return None


def _finish_training_unused_points_confirm_button(
    hooks,
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> tuple[int, int] | None:
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if not all(
        token in normalized
        for token in (
            "养成结束确认",
            "即将完成养成",
            "是否确认执行",
            "剩余技能点数",
            "未使用的技能点数将作废",
            "取消",
            "完成",
        )
    ):
        return None
    if perception.get("screen") != "modal_confirm" and not hooks.SafeAdvancePlanner._looks_like_confirm_modal_panel(img):
        return None
    height, width = img.shape[:2]
    if (width, height) != (720, 1280):
        return None
    candidates: list[tuple[int, int]] = []
    for button in perception.get("buttons", []):
        if not isinstance(button, dict) or button.get("kind") != "primary_green":
            continue
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if (
            width * 0.50 <= cx <= width * 0.95
            and height * 0.66 <= cy <= height * 0.78
            and width * 0.30 <= w <= width * 0.55
            and height * 0.04 <= h <= height * 0.09
        ):
            candidates.append((int(cx), int(cy)))
    return candidates[0] if len(candidates) == 1 else None


def _looks_like_pending_training_result_log(
    hooks,
    cls,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
    *,
    route_policy: SafeAdvanceRoutePolicy | None,
) -> bool:
    if (
        route_policy is None
        or not route_policy.constrained
        or route_policy.source != "pending"
        or route_policy.pending_action_id not in {
            "training.execute", "safe_advance.rest_confirm",
            "safe_advance.rest_outing_confirm", "safe_advance.bottom_skip_toggle",
            "wait:bottom_skip_double_enabled",
        }
        or hooks.re.fullmatch(r"[0-9a-fA-F]{64}", str(route_policy.action_source_sha256 or "")) is None
        or not route_policy.allows_observed_state("dialogue")
    ):
        return False
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return False
    lines = str(screen_text.get("normalized_text", "")).splitlines()
    if lines[:1] != ["训练"] or not any(
        hooks.re.fullmatch(r"获得了.+的碎片", line) for line in lines
    ):
        return False
    # A result log, not the shortened-version button or an ordinary cut-in.
    # Keep the real skip/wait pending identity after each successful step.
    return bool(
        cls._looks_like_training_top_hud(img)
        and cls._looks_like_training_result_dialogue(img)
        and cls._looks_like_large_bottom_dialogue(img)
        and cls._looks_like_training_animation_controls(img)
        and not cls._looks_like_training_home_controls(img)
        and not cls._looks_like_confirm_modal_panel(img)
        and not hooks.detect_event_option_layout(img)["points"]
        and perception.get("screen") not in {"modal_confirm", "event_choice", "training_menu"}
        and not hooks.TrainingMenuPrechecker().check(evidence["image"]).accepted
    )


def _training_result_summary_continue_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    date_text = "月上半月" in normalized or "月下半月" in normalized
    if not (
        "高级" in normalized
        and date_text
        and "知识的碎片" in normalized
        and "跳过" in normalized
        and "缩短版" in normalized
    ):
        return None
    return (
        hooks.SafeAdvancePlanner._goal_achieved_continue_button(perception, img)
        or hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    )


def _swbc_skill_shortage_result_continue_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    upper = normalized.upper()
    common_result = (
        any(marker in upper for marker in ("SWBC", "SWEC", "SWSC"))
        and "技能" in normalized
        and "中山" in normalized
        and "草地" in normalized
        and "1600" in normalized
    )
    shortage_intro = "获得技能" in normalized and "人气第" in normalized
    ranked_reward = all(
        term in normalized
        for term in ("第1名", "粉丝数", "下一步")
    )
    if not (common_result and (shortage_intro or ranked_reward)):
        return None
    return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)


def _swbc_ranked_reward_continue_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    upper = normalized.upper()
    if not (
        any(marker in upper for marker in ("SWBC", "SWEC", "SWSC"))
        and (
            "\u7c89\u4e1d\u6570" in normalized
            or any(
                term in normalized
                for term in ("\u4e0b\u4e00\u6b65", "\u4e0b=\u6b65")
            )
        )
        and "\u8349\u5730" in normalized
        and hooks.re.search(r"(?:1|2|3)\d{3}", normalized) is not None
    ):
        return None
    return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)


def _swbc_growth_summary_continue_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    upper = normalized.upper()
    schedule_overview_variant = (
        "GROWUPRACE" in upper
        and ("SUPERW" in upper or "SWBC" in upper)
    )
    if schedule_overview_variant:
        return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    obscured_header_variant = (
        "GROWUPRACE" in upper
        and ("SWBC" in upper or "\u521d\u7ea7" in normalized)
        and "\u7ecf\u5178\u7ea7" in normalized
        and "\u9ad8\u7ea7" in normalized
        and "12\u6708\u4e0b\u534a\u6708\u7ed3\u675f\u65f6" in normalized
        and "\u80dc\u5229" in normalized
    )
    if obscured_header_variant:
        return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    current_variant = all(
        marker in normalized
        for marker in (
            "初级",
            "经典级",
            "高级",
            "12月下半月结束时",
        )
    )
    if "SUPERWBC" in upper and current_variant:
        return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    if not (
        "SUPERWBC" in upper
        and "GROWUPRACE" in upper
        and "初级" in normalized
        and "经典级" in normalized
        and "高级" in normalized
        and "12月下半月结束时" in normalized
        and "胜利" in normalized
    ):
        return None
    return hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)


def _looks_like_final_training_rating(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
    *, rating_layout_only: bool = False,
) -> bool:
    if hooks.SafeAdvancePlanner._looks_like_training_top_hud(img):
        return False
    normalized = "".join(str(screen_text.get("normalized_text", "")).split()) if isinstance(screen_text, dict) else ""
    # A still-active career can resemble the rating button/badge during
    # training animation. Layout-only must not bypass its own HUD evidence.
    if ("体力" in normalized and "回合" in normalized
            and any(term in normalized for term in ("还剩", "剩余"))
            and hooks.re.search(r"(?:初级|经典级?|高级|资深级?)(?:\d{1,2}月|出道前)", normalized)):
        return False
    # An event's green scenery/buttons can satisfy the rating palette.
    # Use its actual controls/header, independently of the character art.
    from core.auto_trainer.event_options import event_option_rows_ready
    if ("选项效果" in normalized and any(header in normalized for header in
            ("养成优俊少女事件","养成赛马娘事件","协助卡事件","支援卡事件","剧本事件","主线事件"))):
        return False
    if "缩短版" in normalized and "跳过" in normalized and "记录" in normalized:
        return False
    if rating_layout_only:
        return hooks.rating_continue_point(img) is not None and not event_option_rows_ready(img)
    if not isinstance(screen_text, dict):
        return False
    has_rating_terms = "等级" in normalized and "评分" in normalized
    has_score = hooks.re.search(r"\d{1,3}[,，]\d{3}", normalized) is not None
    if not (has_rating_terms or has_score) and not rating_layout_only:
        return False
    if event_option_rows_ready(img):
        return False
    height, width = img.shape[:2]
    if width > height:
        return False
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    center = hsv[
        int(height * 0.14) : int(height * 0.53),
        int(width * 0.16) : int(width * 0.84),
    ]
    bottom = hsv[
        int(height * 0.86) : int(height * 0.97),
        int(width * 0.24) : int(width * 0.76),
    ]
    if center.size == 0 or bottom.size == 0:
        return False
    pink = float(
        hooks.np.mean(
            (center[:, :, 0] >= 160)
            & (center[:, :, 0] <= 179)
            & (center[:, :, 1] > 65)
            & (center[:, :, 2] > 120)
        )
    )
    bronze_or_orange = float(
        hooks.np.mean(
            (center[:, :, 0] >= 5)
            & (center[:, :, 0] <= 35)
            & (center[:, :, 1] > 65)
            & (center[:, :, 2] > 100)
        )
    )
    green = float(
        hooks.np.mean(
            (bottom[:, :, 0] >= 35)
            & (bottom[:, :, 0] <= 95)
            & (bottom[:, :, 1] > 75)
            & (bottom[:, :, 2] > 95)
        )
    )
    legacy_rating = pink > 0.035 and (has_rating_terms or has_score)
    a_grade_rating = bronze_or_orange > 0.15 and has_rating_terms
    # The badge palette changes at higher tiers (UF is purple/cyan).
    # Its letters, numeric score and colour are descriptive, not gates.
    rating_page = (has_rating_terms and "养成等级" in normalized and "下一页" in normalized
        and float(hooks.np.mean((center[:, :, 1] > 65) & (center[:, :, 2] > 100))) > .25)
    return (legacy_rating or a_grade_rating or rating_page) and green > 0.10
