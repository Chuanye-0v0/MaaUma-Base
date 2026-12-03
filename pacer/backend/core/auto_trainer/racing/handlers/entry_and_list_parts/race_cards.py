"""Recognize race list layouts, selected cards, and visible G1 candidates."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.racing.handlers.entry_and_list import (
        Any,
        np,
    )


def _looks_like_race_day_main_menu_action_layout(hooks, img: np.ndarray) -> bool:
    height, width = img.shape[:2]
    if width > height:
        return False
    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    cyan = (
        (hsv[:, :, 0] >= 80)
        & (hsv[:, :, 0] <= 105)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 100)
    )
    red = (
        ((hsv[:, :, 0] <= 8) | (hsv[:, :, 0] >= 175))
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 100)
    )
    purple = (
        (hsv[:, :, 0] >= 125)
        & (hsv[:, :, 0] <= 150)
        & (hsv[:, :, 1] > 60)
        & (hsv[:, :, 2] > 80)
    )

    def ratio(
        mask: hooks.np.ndarray,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
    ) -> float:
        crop = mask[
            int(1280 * y0) : int(1280 * y1),
            int(720 * x0) : int(720 * x1),
        ]
        return float(hooks.np.mean(crop)) if crop.size else 0.0

    left_cyan = ratio(cyan, 0.02, 0.30, 0.77, 0.91)
    center_red = ratio(red, 0.25, 0.75, 0.77, 0.91)
    right_red = ratio(red, 0.70, 0.98, 0.77, 0.91)
    center_purple = ratio(purple, 0.25, 0.75, 0.77, 0.91)
    return bool(
        left_cyan > 0.10
        and center_red > 0.12
        and right_red > 0.15
        and center_purple < 0.06
    )


def _selected_race_card_evidence(hooks, img: np.ndarray) -> dict[str, Any] | None:
    """Classify the grade badge on the currently selected race card only."""

    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    badge = hsv[
        int(height * 0.545) : int(height * 0.605),
        int(width * 0.35) : int(width * 0.48),
    ]
    if badge.size == 0:
        return None
    blue = float(
        hooks.np.mean(
            (badge[:, :, 0] >= 85)
            & (badge[:, :, 0] <= 125)
            & (badge[:, :, 1] > 60)
            & (badge[:, :, 2] > 90)
        )
    )
    pink = float(
        hooks.np.mean(
            ((badge[:, :, 0] <= 8) | (badge[:, :, 0] >= 165))
            & (badge[:, :, 1] > 55)
            & (badge[:, :, 2] > 130)
        )
    )
    orange = float(
        hooks.np.mean(
            (badge[:, :, 0] >= 5)
            & (badge[:, :, 0] <= 35)
            & (badge[:, :, 1] > 60)
            & (badge[:, :, 2] > 100)
        )
    )
    green = float(
        hooks.np.mean(
            (badge[:, :, 0] >= 38)
            & (badge[:, :, 0] <= 92)
            & (badge[:, :, 1] > 70)
            & (badge[:, :, 2] > 80)
        )
    )
    if blue > 0.08 and pink < 0.10:
        grade = "G1"
    elif pink > 0.10:
        grade = "G2"
    elif green > 0.08:
        grade = "G3"
    elif orange > 0.10 and blue < 0.05 and pink < 0.05 and green < 0.05:
        grade = "OPEN"
    else:
        grade = "unknown"
    return {
        "source": "selected_race_card.grade_badge",
        "grade": grade,
        "grade_scores": {
            "blue": round(blue, 4),
            "pink": round(pink, 4),
            "orange": round(orange, 4),
            "green": round(green, 4),
        },
    }


def _looks_like_race_list_postcondition(hooks, img: np.ndarray, visible_text: str | None = None) -> bool:
    """Identify the list only; its colors/grade cannot authorize entry.

    This is the destination of an already-authorized navigation, also used
    by read-only inspection. Race selection and entry keep their separate
    target, eligibility, enabled-button and confirmation checks.
    """
    if img is None or img.shape[1] > img.shape[0]:return False
    if visible_text is None:
        try:
            rows=hooks.LocalRapidOCRScreenTextReader().read_regions(img)
            visible_text='\n'.join(str(row[1]) for row in rows if len(row)>1)
        except Exception:return False
    text=''.join(str(visible_text).split())
    if '赛事一览' not in text:return False
    if any(term in text for term in ('参赛确认','是否参赛','是否使用','回复训练值','恢复训练值',
            '购买宝石','购买萝卜','支付','其他设备登录','别处登录')):return False
    navigation='返回' in text and any(term in text for term in ('参赛计划','预测'))
    race_card=(any(term in text for term in ('草地','泥地')) and
               hooks.re.search(r'[0-9]{3,4}(?:米|m)',text,hooks.re.IGNORECASE) is not None)
    return bool(navigation and race_card)


def _visible_g1_race_candidate(hooks, img: np.ndarray) -> dict[str, Any] | None:
    """Return a unique visible G1 row badge without authorizing race entry."""

    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    x1 = int(width * 0.34)
    x2 = int(width * 0.50)
    y1 = int(height * 0.52)
    y2 = int(height * 0.82)
    roi = hsv[y1:y2, x1:x2]
    if roi.size == 0:
        return None
    blue = (
        (roi[:, :, 0] >= 85)
        & (roi[:, :, 0] <= 125)
        & (roi[:, :, 1] > 60)
        & (roi[:, :, 2] > 90)
    ).astype(hooks.np.uint8)
    count, _, stats, centers = hooks.cv2.connectedComponentsWithStats(
        blue,
        connectivity=8,
    )
    candidates: list[dict[str, hooks.Any]] = []
    scale_x = width / 720.0
    scale_y = height / 1280.0
    for index in range(1, count):
        local_x, local_y, candidate_width, candidate_height, area = (
            int(value) for value in stats[index]
        )
        if not (
            candidate_width >= int(round(40 * scale_x))
            and candidate_height >= int(round(16 * scale_y))
            and area >= int(round(500 * scale_x * scale_y))
        ):
            continue
        center_x = int(round(float(centers[index][0]) + x1))
        center_y = int(round(float(centers[index][1]) + y1))
        candidates.append(
            {
                "bbox": [
                    local_x + x1,
                    local_y + y1,
                    candidate_width,
                    candidate_height,
                ],
                "center": [center_x, center_y],
                "blue_area": area,
            }
        )
    if len(candidates) != 1:
        return None
    return {
        "source": "race_list.visible_grade_badge",
        "grade": "G1",
        "candidate_count": 1,
        **candidates[0],
    }


def _race_list_viewport_sha256(hooks, img: np.ndarray) -> str:
    height, width = img.shape[:2]
    viewport = img[
        int(height * 0.52) : int(height * 0.82),
        int(width * 0.18) : int(width * 0.95),
    ]
    return hooks.hashlib.sha256(viewport.tobytes()).hexdigest()
