"""Final-loss recovery, race results and award dialogs."""
from __future__ import annotations

from typing import Any

import numpy as np
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy


def _final_loss_result_next_button(
    hooks,
    img: np.ndarray, perception: dict[str, Any], screen_text: dict[str, Any] | None,
    route_policy: SafeAdvanceRoutePolicy | None,
) -> tuple[int, int] | None:
    if (not isinstance(screen_text, dict) or route_policy is None or route_policy.source != "pending"
        or route_policy.pending_action_id != "safe_advance.clock_retry_cancel"
        or not route_policy.action_source_sha256 or not route_policy.allows_observed_state("dialogue")
        or img.shape[:2] != (1280, 720)):
        return None
    lines = str(screen_text.get("normalized_text") or "").splitlines()
    if (not {"荣耀女神杯", "特殊", "下一页", "重新挑战"}.issubset(lines)
        or hooks.re.search(r"第(?:[2-9]|1[0-8])名", "".join(lines)) is None):
        return None
    from core.auto_trainer.race_route import RaceRoutePlanner

    if not RaceRoutePlanner._looks_like_ranking_list_result(img):
        return None
    point = RaceRoutePlanner._race_result_continue_button(perception, img, screen_text)
    if point is None or not (360 < point[0] < 684 and 1100 < point[1] < 1254):
        return None
    return point


def _clock_retry_cancel_decision(
    hooks,
    img: np.ndarray, screen_text: dict[str, Any] | None, evidence: dict[str, Any],
) -> dict[str, Any] | None:
    if not isinstance(screen_text, dict):
        return None
    text = str(screen_text.get("normalized_text") or "")
    if (screen_text.get("dangerous") is not True
        or "是否使用闹钟进行重新挑战" not in text or "取消" not in text.splitlines()):
        return None
    decision = hooks.SafeAdvancePlanner._final_loss_recovery_decision(img, evidence)
    return decision if decision is not None and decision.get("reason") == "cancel_clock_retry" else None


def _final_loss_recovery_decision(
    hooks,
    img: np.ndarray,
    evidence: dict[str, Any],
) -> dict[str, Any] | None:
    """Recognize the post-loss chain before generic green-button handling."""

    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        y0: float,
        y1: float,
        x0: float,
        x1: float,
        mask: np.ndarray,
    ) -> float:
        region = hsv[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]
        return float(hooks.np.mean(mask(region))) if region.size else 0.0

    def green(region: np.ndarray) -> np.ndarray:
        return (
            (region[:, :, 0] >= 38)
            & (region[:, :, 0] <= 92)
            & (region[:, :, 1] > 70)
            & (region[:, :, 2] > 80)
        )

    def white(region: np.ndarray) -> np.ndarray:
        return (region[:, :, 1] < 65) & (region[:, :, 2] > 175)

    def pink(region: np.ndarray) -> np.ndarray:
        return (
            (region[:, :, 0] >= 145)
            & (region[:, :, 0] <= 178)
            & (region[:, :, 1] > 35)
            & (region[:, :, 2] > 120)
        )

    if hooks.SafeAdvancePlanner._looks_like_unreadable_resource_modal(img):
        return hooks.SafeAdvancePlanner._stop("resource_prompt_unreadable", evidence=evidence)

    # Retry confirmation: green title + clock badge + paired cancel/retry actions.
    if (
        ratio(0.23, 0.30, 0.02, 0.98, green) > 0.45
        and ratio(0.31, 0.77, 0.02, 0.98, white) > 0.60
        and ratio(0.55, 0.65, 0.20, 0.42, pink) > 0.04
        and ratio(0.68, 0.77, 0.08, 0.48, white) > 0.55
        and ratio(0.68, 0.77, 0.52, 0.92, green) > 0.45
    ):
        return hooks.SafeAdvancePlanner._tap_decision(
            "cancel_clock_retry",
            "safe_advance.clock_retry_cancel",
            (round(width * 0.28), round(height * 0.717)),
            evidence,
        )

    # Without trusted text, a resource-spend modal is fail-closed.  This deliberately
    # requires a centered item card as well as the paired actions, so ordinary confirms
    # and skill dialogs retain their established routes.
    if (
        ratio(0.23, 0.30, 0.02, 0.98, green) > 0.45
        and ratio(0.31, 0.77, 0.02, 0.98, white) > 0.60
        and ratio(0.68, 0.77, 0.08, 0.48, white) > 0.55
        and ratio(0.68, 0.77, 0.52, 0.92, green) > 0.45
        and ratio(0.53, 0.66, 0.20, 0.42, pink) > 0.08
    ):
        return hooks.SafeAdvancePlanner._stop("resource_prompt_unreadable", evidence=evidence)

    # Trainee detail is a full record sheet: header, stat strip, tabs, then one close action.
    if (
        ratio(0.02, 0.08, 0.01, 0.99, green) > 0.40
        and ratio(0.24, 0.31, 0.02, 0.98, green) > 0.28
        and ratio(0.40, 0.45, 0.02, 0.98, white) > 0.65
        and ratio(0.89, 0.97, 0.25, 0.75, white) > 0.70
    ):
        return hooks.SafeAdvancePlanner._tap_decision(
            "close_trainee_detail",
            "safe_advance.trainee_detail_close",
            (int(width * 0.50), int(height * 0.927)),
            evidence,
        )

    # Scenario score refresh is a celebratory blue scene with two green ribbons and one continue.
    if (
        ratio(0.00, 0.23, 0.00, 1.00, lambda r: (r[:, :, 0] >= 90) & (r[:, :, 0] <= 125) & (r[:, :, 1] > 55) & (r[:, :, 2] > 120)) > 0.30
        and ratio(0.23, 0.34, 0.00, 1.00, green) > 0.18
        and ratio(0.54, 0.68, 0.00, 1.00, green) > 0.15
        and ratio(0.84, 0.92, 0.25, 0.75, green) > 0.45
        and hooks.SafeAdvancePlanner._career_opening_closeup_fast_forward_button(
            img
        )
        is None
    ):
        return hooks.SafeAdvancePlanner._tap_decision(
            "continue_scenario_score_record",
            "safe_advance.scenario_score_record_continue",
            (int(width * 0.50), int(height * 0.868)),
            evidence,
        )

    # Support rewards have five populated card slots, two named reward sections, and a bottom next page.
    support_card_slots = [
        ratio(0.20, 0.34, x0, x1, lambda r: (r[:, :, 1] > 90) & (r[:, :, 2] > 100))
        for x0, x1 in ((0.05, 0.21), (0.23, 0.39), (0.41, 0.57), (0.59, 0.75), (0.77, 0.93))
    ]
    if (
        ratio(0.02, 0.10, 0.20, 0.80, green) > 0.15
        and ratio(0.10, 0.15, 0.02, 0.98, green) > 0.30
        and ratio(0.38, 0.42, 0.02, 0.98, green) > 0.40
        and ratio(0.48, 0.52, 0.02, 0.98, green) > 0.25
        and min(support_card_slots) > 0.30
        and ratio(0.42, 0.48, 0.02, 0.98, white) > 0.25
        and ratio(0.52, 0.86, 0.02, 0.98, white) > 0.35
        and ratio(0.88, 0.97, 0.25, 0.75, green) > 0.45
    ):
        decision = hooks.SafeAdvancePlanner._tap_decision(
            "next_support_reward_page",
            "safe_advance.support_reward_next_page",
            (int(width * 0.50), int(height * 0.936)),
            evidence,
        )
        decision["post_tap_confirmation"] = "career_complete_global_home"
        return decision
    return None


def _race_result_summary_continue_button(
    hooks,
    img: np.ndarray,
    screen_text: dict[str, Any] | None,
) -> tuple[int, int] | None:
    """Race-result summary pages (prize/fan breakdown) are repeatedly
    misclassified as dialogue boxes.  Detect the summary layout and return
    the real bottom-right continue button."""
    if screen_text is None:
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if not any(marker in normalized for marker in ("粉丝数", "奖金", "获得奖励")):
        return None
    if any(
        marker in normalized
        for marker in ("参加比赛", "赛事一览", "参赛计划")
    ):
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    bottom = hsv[int(height * 0.875) : int(height * 0.985), :, :]
    if bottom.size == 0:
        return None
    green = (
        (bottom[:, :, 0] >= 35)
        & (bottom[:, :, 0] <= 90)
        & (bottom[:, :, 1] > 70)
        & (bottom[:, :, 2] > 80)
    ).astype(hooks.np.uint8)
    white = ((bottom[:, :, 1] < 60) & (bottom[:, :, 2] > 175)).astype(hooks.np.uint8)
    best_green: tuple[int, int, int] | None = None
    best_white: tuple[int, int, int] | None = None
    for mask, min_area, best in (
        (green, 1500, "green"),
        (white, 3000, "white"),
    ):
        count, _, stats, cents = hooks.cv2.connectedComponentsWithStats(
            mask, connectivity=8
        )
        for index in range(1, count):
            area = int(stats[index, hooks.cv2.CC_STAT_AREA])
            if area < min_area:
                continue
            point = (
                int(round(float(cents[index, 0]))),
                int(round(float(cents[index, 1]))) + int(height * 0.875),
            )
            candidate = (area, point[0], point[1])
            if best == "green":
                if best_green is None or area > best_green[0]:
                    best_green = candidate
            elif best_white is None or area > best_white[0]:
                best_white = candidate
    chosen = best_green or best_white
    if chosen is None:
        return None
    return (chosen[1], chosen[2])


def _trophy_reward_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.23) : int(height * 0.30), int(width * 0.01) : int(width * 0.99)]
    body = hsv[int(height * 0.30) : int(height * 0.76), int(width * 0.01) : int(width * 0.99)]
    close = hsv[int(height * 0.68) : int(height * 0.76), int(width * 0.25) : int(width * 0.75)]
    if header.size == 0 or body.size == 0 or close.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    body_white = hooks.np.mean((body[:, :, 1] < 65) & (body[:, :, 2] > 170))
    close_white = hooks.np.mean((close[:, :, 1] < 65) & (close[:, :, 2] > 170))
    close_brown = hooks.np.mean(
        (close[:, :, 0] >= 5)
        & (close[:, :, 0] <= 30)
        & (close[:, :, 1] > 50)
        & (close[:, :, 2] > 80)
    )
    if header_green > 0.45 and body_white > 0.80 and close_white > 0.85 and close_brown > 0.015:
        return int(width * 0.50), int(height * 0.72)
    return None


def _honor_title_confirm_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.02) : int(height * 0.08), int(width * 0.01) : int(width * 0.99)]
    title_list = hsv[int(height * 0.08) : int(height * 0.78), int(width * 0.01) : int(width * 0.99)]
    checkbox_text = hsv[int(height * 0.78) : int(height * 0.88), int(width * 0.20) : int(width * 0.80)]
    bottom = hsv[int(height * 0.86) : int(height * 0.98), int(width * 0.20) : int(width * 0.80)]
    if header.size == 0 or title_list.size == 0 or checkbox_text.size == 0 or bottom.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    list_green = hooks.np.mean(
        (title_list[:, :, 0] >= 38)
        & (title_list[:, :, 0] <= 92)
        & (title_list[:, :, 1] > 70)
        & (title_list[:, :, 2] > 80)
    )
    list_white = hooks.np.mean((title_list[:, :, 1] < 65) & (title_list[:, :, 2] > 170))
    checkbox_white = hooks.np.mean((checkbox_text[:, :, 1] < 65) & (checkbox_text[:, :, 2] > 170))
    checkbox_brown_or_orange = hooks.np.mean(
        (
            ((checkbox_text[:, :, 0] >= 5) & (checkbox_text[:, :, 0] <= 30))
            & (checkbox_text[:, :, 1] > 50)
            & (checkbox_text[:, :, 2] > 80)
        )
    )
    bottom_green = hooks.np.mean(
        (bottom[:, :, 0] >= 38)
        & (bottom[:, :, 0] <= 92)
        & (bottom[:, :, 1] > 70)
        & (bottom[:, :, 2] > 80)
    )
    if not (
        header_green > 0.65
        and list_green > 0.15
        and list_white > 0.55
        and checkbox_white > 0.65
        and checkbox_brown_or_orange > 0.05
        and bottom_green > 0.25
    ):
        return None

    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.25 <= cx <= width * 0.75):
            continue
        if cy < height * 0.86:
            continue
        if not (width * 0.25 <= w <= width * 0.55):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if not candidates:
        return None
    _area, x, y = max(candidates, key=lambda item: item[0])
    return x, y


def _record_modal_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.025) : int(height * 0.075), int(width * 0.01) : int(width * 0.99)]
    panel = hsv[int(height * 0.08) : int(height * 0.90), int(width * 0.02) : int(width * 0.98)]
    blue_tab = hsv[int(height * 0.09) : int(height * 0.16), int(width * 0.03) : int(width * 0.97)]
    close = hsv[int(height * 0.895) : int(height * 0.965), int(width * 0.25) : int(width * 0.75)]
    if header.size == 0 or panel.size == 0 or blue_tab.size == 0 or close.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    panel_white = hooks.np.mean((panel[:, :, 1] < 70) & (panel[:, :, 2] > 170))
    tab_blue = hooks.np.mean(
        (blue_tab[:, :, 0] >= 85)
        & (blue_tab[:, :, 0] <= 125)
        & (blue_tab[:, :, 1] > 50)
        & (blue_tab[:, :, 2] > 90)
    )
    close_white = hooks.np.mean((close[:, :, 1] < 70) & (close[:, :, 2] > 170))
    close_brown = hooks.np.mean(
        (close[:, :, 0] >= 5)
        & (close[:, :, 0] <= 30)
        & (close[:, :, 1] > 50)
        & (close[:, :, 2] > 70)
    )
    if header_green > 0.40 and panel_white > 0.80 and tab_blue > 0.25 and close_white > 0.75 and close_brown > 0.01:
        return int(width * 0.50), int(height * 0.925)
    return None
