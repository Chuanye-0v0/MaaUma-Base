"""Race, rest, download and fullscreen modal controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _looks_like_gur_race_confirmation_text(
    hooks,
    screen_text: dict[str, Any] | None,
) -> bool:
    if not isinstance(screen_text, dict) or screen_text.get("dangerous") is True:
        return False
    lines = {
        line.strip()
        for line in str(screen_text.get("normalized_text", "")).splitlines()
        if line.strip()
    }
    normalized = "".join(
        str(screen_text.get("normalized_text", "")).split()
    )
    upper = normalized.upper()
    return bool(
        "赛事详情" in normalized
        and "GROWUPRACE" in upper
        and "是否参加比赛" in normalized
        and "取消" in lines
        and "参赛" in lines
        and hooks.re.search(r"举办(?:初级|经典级|高级)12月下半月", normalized)
    )


def _looks_like_wbc_race_confirmation(
    hooks,
    screen_text: dict[str, Any] | None,
    img: np.ndarray,
) -> bool:
    if not isinstance(screen_text, dict) or screen_text.get("dangerous") is True:
        return False
    upper = "".join(
        str(screen_text.get("normalized_text", "")).upper().split()
    )
    return bool(
        "WBC" in upper
        and "MILE" in upper
        and hooks.SafeAdvancePlanner._looks_like_unreadable_resource_modal(img)
    )


def _race_reservation_list_close_button(hooks, img: np.ndarray) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.02) : int(height * 0.10), int(width * 0.01) : int(width * 0.99)]
    tabs = hsv[int(height * 0.09) : int(height * 0.15), int(width * 0.01) : int(width * 0.99)]
    grid = hsv[int(height * 0.16) : int(height * 0.86), int(width * 0.02) : int(width * 0.98)]
    close = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.25) : int(width * 0.75)]
    if header.size == 0 or tabs.size == 0 or grid.size == 0 or close.size == 0:
        return None
    header_green = hooks.np.mean(
        (header[:, :, 0] >= 38)
        & (header[:, :, 0] <= 92)
        & (header[:, :, 1] > 70)
        & (header[:, :, 2] > 80)
    )
    tabs_white = hooks.np.mean((tabs[:, :, 1] < 70) & (tabs[:, :, 2] > 170))
    grid_gray = hooks.np.mean((grid[:, :, 1] < 55) & (grid[:, :, 2] > 95) & (grid[:, :, 2] < 195))
    grid_green = hooks.np.mean(
        (grid[:, :, 0] >= 38)
        & (grid[:, :, 0] <= 92)
        & (grid[:, :, 1] > 70)
        & (grid[:, :, 2] > 80)
    )
    close_white = hooks.np.mean((close[:, :, 1] < 65) & (close[:, :, 2] > 170))
    close_green = hooks.np.mean(
        (close[:, :, 0] >= 38)
        & (close[:, :, 0] <= 92)
        & (close[:, :, 1] > 70)
        & (close[:, :, 2] > 80)
    )
    if (
        header_green > 0.30
        and tabs_white > 0.45
        and grid_gray > 0.24
        and grid_green > 0.012
        and close_white > 0.82
        and close_green < 0.08
    ):
        return int(width * 0.50), int(height * 0.923)
    return None


def _rest_outing_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if "休息&外出确认" not in normalized:
        return None
    return hooks.SafeAdvancePlanner._safe_green_confirm_button(perception, img)


def _rest_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if "休息确认" not in normalized:
        return None
    return hooks.SafeAdvancePlanner._safe_green_confirm_button(
        perception, img, allow_obscured_background=True,
    )


def _additional_data_download_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict) or screen_text.get("dangerous"):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    if not (
        "数据下载" in normalized
        and "下载附加数据" in normalized
        and hooks.re.search(r"\d+(?:\.\d+)?MB", normalized, flags=hooks.re.IGNORECASE)
    ):
        return None
    return hooks.SafeAdvancePlanner._safe_green_confirm_button(perception, img)


def _safe_green_confirm_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
    *,
    allow_obscured_background: bool = False,
) -> tuple[int, int] | None:
    allowed_screens = {"modal_confirm"}
    if allow_obscured_background:
        allowed_screens.update({"game_home", "portrait_ui", "unknown"})
    if perception.get("screen") not in allowed_screens:
        return None
    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    header = hsv[int(height * 0.29) : int(height * 0.36), int(width * 0.02) : int(width * 0.98)]
    # The 720x1280 goddess confirmation is vertically higher than the
    # legacy modal layout.  Keep the legacy band, but accept the narrow
    # upper band only as a second visual proof; button geometry remains
    # the decisive foreground guard.
    alternate_header = hsv[int(height * 0.18) : int(height * 0.33), int(width * 0.02) : int(width * 0.98)]
    body = hsv[int(height * 0.34) : int(height * 0.70), int(width * 0.02) : int(width * 0.98)]
    if header.size == 0 or body.size == 0:
        return None
    header_green = max(
        hooks.np.mean(
            (header[:, :, 0] >= 38)
            & (header[:, :, 0] <= 92)
            & (header[:, :, 1] > 70)
            & (header[:, :, 2] > 80)
        ),
        hooks.np.mean(
            (alternate_header[:, :, 0] >= 38)
            & (alternate_header[:, :, 0] <= 92)
            & (alternate_header[:, :, 1] > 70)
            & (alternate_header[:, :, 2] > 80)
        ),
    )
    body_white = hooks.np.mean((body[:, :, 1] < 70) & (body[:, :, 2] > 175))
    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if button.get("kind") != "primary_green":
            continue
        if not (width * 0.28 <= cx <= width * 0.72):
            continue
        if not (height * 0.58 <= cy <= height * 0.74):
            continue
        if not (width * 0.30 <= w <= width * 0.55):
            continue
        if not (height * 0.04 <= h <= height * 0.09):
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if header_green <= 0.25 or body_white <= 0.55 or len(candidates) != 1:
        return None
    _area, x, y = candidates[0]
    return x, y


def _fullscreen_continue_button(
    hooks,
    perception: dict[str, Any],
    img: np.ndarray,
) -> tuple[int, int] | None:
    height, width = img.shape[:2]
    x0, x1 = int(width * 0.15), int(width * 0.85)
    y0, y1 = int(height * 0.84), int(height * 0.98)
    crop = img[y0:y1, x0:x1]
    if crop.size:
        hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
        mask = hooks.cv2.inRange(
            hsv,
            hooks.np.array([38, 70, 80], dtype=hooks.np.uint8),
            hooks.np.array([92, 255, 255], dtype=hooks.np.uint8),
        )
        kernel = hooks.cv2.getStructuringElement(hooks.cv2.MORPH_RECT, (9, 9))
        mask = hooks.cv2.morphologyEx(mask, hooks.cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = hooks.cv2.findContours(mask, hooks.cv2.RETR_EXTERNAL, hooks.cv2.CHAIN_APPROX_SIMPLE)
        contour_candidates: list[tuple[float, int, int]] = []
        for contour in contours:
            x, y, w, h = hooks.cv2.boundingRect(contour)
            area = hooks.cv2.contourArea(contour)
            if not (width * 0.25 <= w <= width * 0.65):
                continue
            if not (height * 0.035 <= h <= height * 0.12):
                continue
            contour_candidates.append((float(area), x0 + x + w // 2, y0 + y + h // 2))
        if contour_candidates:
            _score, x, y = max(contour_candidates, key=lambda item: item[0])
            return int(x), int(y)

    candidates: list[tuple[float, int, int]] = []
    for button in perception.get("buttons", []):
        cx, cy = button.get("center", [0, 0])
        _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
        if cy < height * 0.78:
            continue
        if not (width * 0.28 <= cx <= width * 0.72):
            continue
        if w < width * 0.25 or h < height * 0.04:
            continue
        candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
    if not candidates:
        return None
    _score, x, y = max(candidates, key=lambda item: item[0])
    return x, y


def _race_recommendation_top_confirm_button(
    hooks,
    evidence: dict[str, Any],
    perception: dict[str, Any],
    img: np.ndarray,
    *, current_setting_only: bool = False,
) -> tuple[int, int] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None
    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    required_text = ("赛事推荐功能", "定位舞台中心路线", "知名优俊少女路线",
                     "孤高自我之旅路线", "今后不再弹出该提示")
    if not ("赛事推荐" in normalized if current_setting_only else
            all(marker in normalized for marker in required_text)):
        return None

    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    if current_setting_only:
        white = (hsv[:, :, 1] < 75) & (hsv[:, :, 2] > 170)
        if any(float(hooks.np.mean(white[int(height*a):int(height*b),int(width*.05):int(width*.95)])) < .65
                for a,b in ((.20,.36),(.40,.55),(.59,.74))):
            return None
        confirm = hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
        return confirm if confirm is not None and confirm[1] >= int(height*.88) else None
    corner_rois = (
        (0.021, 0.184, 0.090, 0.230),
        (0.910, 0.184, 0.979, 0.230),
        (0.021, 0.340, 0.090, 0.391),
        (0.910, 0.340, 0.979, 0.391),
    )
    corner_green: list[float] = []
    for x0, y0, x1, y1 in corner_rois:
        roi = hsv[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        if roi.size == 0:
            return None
        corner_green.append(
            float(
                hooks.np.mean(
                    (roi[:, :, 0] >= 38)
                    & (roi[:, :, 0] <= 92)
                    & (roi[:, :, 1] > 70)
                    & (roi[:, :, 2] > 80)
                )
            )
        )
    if any(ratio <= 0.07 for ratio in corner_green):
        return None

    confirm = hooks.SafeAdvancePlanner._fullscreen_continue_button(perception, img)
    if confirm is None or confirm[1] < int(height * 0.88):
        return None
    return confirm
