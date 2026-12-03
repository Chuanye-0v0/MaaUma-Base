"""Race selection lists, entry details, preview and championship hubs."""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from . import classifier
from ._compat import SafeAdvancePlanner


class RaceEntryClassifiers:
    @staticmethod
    def _screen_text_has_race_list_title(evidence: dict[str, Any]) -> bool:
        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return False
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        # The persistent goal banner can remain above an event's +stat reward.
        # Neither proves a list title; title-missing lists keep their separate
        # visual-list and target-card paths in the caller.
        return "赛事一览" in normalized

    @staticmethod
    def _screen_text_has_fan_count_result(evidence: dict[str, Any]) -> bool:
        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return False
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        return "\u7c89\u4e1d\u6570" in normalized

    @staticmethod
    def _has_fan_goal_shortfall_warning_text(evidence: dict[str, Any]) -> bool:
        """Accept the distinct fan-shortfall warning, never a race confirmation."""

        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return False
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        return (
            (
                "粉丝数未达到目标赛事要求" in normalized
                or "目标粉丝数不足" in normalized
            )
            and (
                "距离目标赛事剩余" in normalized
                or (
                    "距离目标期限还剩" in normalized
                    and "回合" in normalized
                )
            )
            and "通过参赛获得粉丝吧" in normalized
            and "前往赛事" in normalized
            and "赛事详情" not in normalized
            and "要参加比赛吗" not in normalized
        )

    @staticmethod
    def _looks_like_target_race_list(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        title_top = hsv[0 : int(height * 0.08), 0 : int(width * 0.35)]
        goal_card = hsv[int(height * 0.54) : int(height * 0.80), int(width * 0.02) : int(width * 0.98)]
        selected_row = hsv[int(height * 0.54) : int(height * 0.67), int(width * 0.02) : int(width * 0.98)]
        disabled_row = hsv[int(height * 0.67) : int(height * 0.82), int(width * 0.02) : int(width * 0.98)]
        bottom_actions = hsv[int(height * 0.82) : int(height * 0.94), :]
        goal_header = hsv[int(height * 0.05) : int(height * 0.13), int(width * 0.20) : int(width * 0.96)]
        grade_badge = hsv[int(height * 0.54) : int(height * 0.61), int(width * 0.35) : int(width * 0.48)]
        target_label = hsv[int(height * 0.545) : int(height * 0.59), int(width * 0.02) : int(width * 0.36)]
        if (
            title_top.size == 0
            or goal_card.size == 0
            or selected_row.size == 0
            or disabled_row.size == 0
            or bottom_actions.size == 0
            or goal_header.size == 0
            or grade_badge.size == 0
            or target_label.size == 0
        ):
            return False
        title_red = np.mean(
            ((title_top[:, :, 0] <= 8) | (title_top[:, :, 0] >= 170))
            & (title_top[:, :, 1] > 70)
            & (title_top[:, :, 2] > 100)
        )
        goal_blue = np.mean(
            (goal_card[:, :, 0] >= 85)
            & (goal_card[:, :, 0] <= 125)
            & (goal_card[:, :, 1] > 60)
            & (goal_card[:, :, 2] > 90)
        )
        selected_green = np.mean(
            (selected_row[:, :, 0] >= 38)
            & (selected_row[:, :, 0] <= 92)
            & (selected_row[:, :, 1] > 70)
            & (selected_row[:, :, 2] > 80)
        )
        disabled_blue = np.mean(
            (disabled_row[:, :, 0] >= 85)
            & (disabled_row[:, :, 0] <= 125)
            & (disabled_row[:, :, 1] > 60)
            & (disabled_row[:, :, 2] > 90)
        )
        bottom_green = np.mean(
            (bottom_actions[:, :, 0] >= 38)
            & (bottom_actions[:, :, 0] <= 92)
            & (bottom_actions[:, :, 1] > 70)
            & (bottom_actions[:, :, 2] > 80)
        )
        selected_white = np.mean((selected_row[:, :, 1] < 60) & (selected_row[:, :, 2] > 175))
        selected_orange = np.mean(
            (selected_row[:, :, 0] >= 5)
            & (selected_row[:, :, 0] <= 35)
            & (selected_row[:, :, 1] > 60)
            & (selected_row[:, :, 2] > 100)
        )
        header_white = np.mean((goal_header[:, :, 1] < 60) & (goal_header[:, :, 2] > 170))
        header_orange = np.mean(
            (goal_header[:, :, 0] >= 5)
            & (goal_header[:, :, 0] <= 35)
            & (goal_header[:, :, 1] > 60)
            & (goal_header[:, :, 2] > 100)
        )
        header_blue = np.mean(
            (goal_header[:, :, 0] >= 85)
            & (goal_header[:, :, 0] <= 125)
            & (goal_header[:, :, 1] > 60)
            & (goal_header[:, :, 2] > 90)
        )
        badge_blue = np.mean(
            (grade_badge[:, :, 0] >= 85)
            & (grade_badge[:, :, 0] <= 125)
            & (grade_badge[:, :, 1] > 60)
            & (grade_badge[:, :, 2] > 90)
        )
        badge_orange = np.mean(
            (grade_badge[:, :, 0] >= 5)
            & (grade_badge[:, :, 0] <= 35)
            & (grade_badge[:, :, 1] > 60)
            & (grade_badge[:, :, 2] > 100)
        )
        target_label_red = np.mean(
            ((target_label[:, :, 0] <= 8) | (target_label[:, :, 0] >= 170))
            & (target_label[:, :, 1] > 70)
            & (target_label[:, :, 2] > 100)
        )
        legacy_goal_list = (
            title_red > 0.10
            and goal_blue > 0.08
            and selected_green > 0.005
            and disabled_blue > 0.12
            and bottom_green > 0.12
        )
        selected_g1_goal_list = (
            title_red > 0.10
            and header_white > 0.45
            and (header_orange > 0.06 or header_blue > 0.14)
            and selected_white > 0.50
            and selected_orange > 0.09
            and badge_blue > 0.08
            and bottom_green > 0.12
        )
        current_target_list = (
            title_red > 0.10
            and header_white > 0.45
            and target_label_red > 0.25
            and selected_white > 0.50
            and selected_green > 0.05
            and bottom_green > 0.12
        )
        return bool(legacy_goal_list or selected_g1_goal_list or current_target_list)

    @staticmethod
    def _looks_like_non_goal_graded_selected_race(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        top_goal = hsv[int(height * 0.055) : int(height * 0.125), int(width * 0.30) : int(width * 0.72)]
        remaining_goal = hsv[int(height * 0.085) : int(height * 0.125), int(width * 0.56) : int(width * 0.84)]
        row_label = hsv[int(height * 0.535) : int(height * 0.665), int(width * 0.02) : int(width * 0.38)]
        grade_badge = hsv[int(height * 0.545) : int(height * 0.605), int(width * 0.35) : int(width * 0.48)]
        if top_goal.size == 0 or remaining_goal.size == 0 or row_label.size == 0 or grade_badge.size == 0:
            return False
        top_white = np.mean((top_goal[:, :, 1] < 60) & (top_goal[:, :, 2] > 170))
        top_orange = np.mean(
            (top_goal[:, :, 0] >= 5)
            & (top_goal[:, :, 0] <= 35)
            & (top_goal[:, :, 1] > 60)
            & (top_goal[:, :, 2] > 100)
        )
        remaining_orange = np.mean(
            (remaining_goal[:, :, 0] >= 5)
            & (remaining_goal[:, :, 0] <= 35)
            & (remaining_goal[:, :, 1] > 60)
            & (remaining_goal[:, :, 2] > 100)
        )
        row_blue = np.mean(
            (row_label[:, :, 0] >= 85)
            & (row_label[:, :, 0] <= 125)
            & (row_label[:, :, 1] > 40)
            & (row_label[:, :, 2] > 80)
        )
        row_target_green = np.mean(
            (row_label[:, :, 0] >= 38)
            & (row_label[:, :, 0] <= 92)
            & (row_label[:, :, 1] > 70)
            & (row_label[:, :, 2] > 80)
        )
        row_target_red = np.mean(
            ((row_label[:, :, 0] <= 8) | (row_label[:, :, 0] >= 170))
            & (row_label[:, :, 1] > 70)
            & (row_label[:, :, 2] > 120)
        )
        badge_pink = np.mean(
            ((grade_badge[:, :, 0] <= 8) | (grade_badge[:, :, 0] >= 165))
            & (grade_badge[:, :, 1] > 55)
            & (grade_badge[:, :, 2] > 130)
        )
        badge_orange = np.mean(
            (grade_badge[:, :, 0] >= 5)
            & (grade_badge[:, :, 0] <= 35)
            & (grade_badge[:, :, 1] > 60)
            & (grade_badge[:, :, 2] > 100)
        )
        return bool(
            top_white > 0.45
            and top_orange > 0.14
            and remaining_orange > 0.20
            and row_blue > 0.25
            and row_target_green < 0.08
            and row_target_red < 0.08
            and badge_pink > 0.10
            and badge_orange > 0.10
        )

    @staticmethod
    def _looks_like_event_choice_layout(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        crop = img[
            int(height * 0.48) : int(height * 0.72),
            int(width * 0.02) : int(width * 0.98),
        ]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 170)).astype("uint8") * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (21, 7))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[tuple[int, int, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w > width * 0.65 and h > height * 0.02:
                boxes.append((x, y, w, h))
        boxes.sort(key=lambda item: item[1])
        if len(boxes) < 2:
            return False
        for first, second in zip(boxes, boxes[1:]):
            gap = second[1] - (first[1] + first[3])
            if gap > height * 0.015:
                return True
        return False

    @staticmethod
    def _race_preview_action_points(img: np.ndarray) -> dict[str, Any] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        left = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.18) : int(width * 0.50)]
        right = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.50) : int(width * 0.82)]
        gap = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.47) : int(width * 0.53)]
        if left.size == 0 or right.size == 0:
            return None
        left_green = np.mean(
            (left[:, :, 0] >= 38)
            & (left[:, :, 0] <= 92)
            & (left[:, :, 1] > 70)
            & (left[:, :, 2] > 80)
        )
        left_white = np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 170))
        left_brown = np.mean(
            (left[:, :, 0] >= 5)
            & (left[:, :, 0] <= 30)
            & (left[:, :, 1] > 50)
            & (left[:, :, 2] > 70)
        )
        right_green = np.mean(
            (right[:, :, 0] >= 38)
            & (right[:, :, 0] <= 92)
            & (right[:, :, 1] > 70)
            & (right[:, :, 2] > 80)
        )
        right_bright_green = np.mean(
            (right[:, :, 0] >= 38)
            & (right[:, :, 0] <= 92)
            & (right[:, :, 1] > 120)
            & (right[:, :, 2] > 170)
        )
        right_white = np.mean((right[:, :, 1] < 70) & (right[:, :, 2] > 170))
        lock_icon = hsv[int(height * 0.83) : int(height * 0.90), int(width * 0.18) : int(width * 0.30)]
        lock_gold = 0.0
        if lock_icon.size:
            lock_gold = np.mean(
                (lock_icon[:, :, 0] >= 15)
                & (lock_icon[:, :, 0] <= 35)
                & (lock_icon[:, :, 1] > 60)
                & (lock_icon[:, :, 2] > 120)
            )
        gap_green = 0.0
        if gap.size:
            gap_green = np.mean(
                (gap[:, :, 0] >= 38)
                & (gap[:, :, 0] <= 92)
                & (gap[:, :, 1] > 70)
                & (gap[:, :, 2] > 80)
            )
        if not (left_white > 0.42 and left_brown > 0.04 and right_green > 0.35 and right_white < 0.20):
            left_gray = np.mean((left[:, :, 1] < 60) & (left[:, :, 2] > 80) & (left[:, :, 2] < 210))
            left_locked = (
                (
                    left_gray > 0.45
                    and left_white < 0.10
                    and left_green < 0.10
                    and right_green > 0.35
                    and right_bright_green > 0.25
                    and gap_green < 0.35
                )
                or (
                    lock_gold > 0.04
                    and left_gray > 0.35
                    and left_green < 0.20
                    and right_green > 0.35
                    and right_bright_green > 0.25
                )
            )
            if not left_locked:
                return None
        else:
            left_gray = np.mean((left[:, :, 1] < 60) & (left[:, :, 2] > 80) & (left[:, :, 2] < 210))
            left_locked = False

        left_locked = bool(
            left_locked
            or (
                lock_gold > 0.04
                and left_gray > 0.35
                and left_green < 0.20
                and right_green > 0.35
                and right_bright_green > 0.25
                and gap_green < 0.35
            )
        )
        return {
            "view_result": (int(width * 0.351), int(height * 0.919)),
            "go_to_race": classifier.RaceRoutePlanner._bottom_center_green_region(img, min_y_ratio=0.86)
            or (int(width * 0.65), int(height * 0.919)),
            "view_result_locked": left_locked,
        }

    @staticmethod
    def _looks_like_unknown_race_preview_action_layout(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        left = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.18) : int(width * 0.50)]
        right = hsv[int(height * 0.875) : int(height * 0.955), int(width * 0.50) : int(width * 0.82)]
        if left.size == 0 or right.size == 0:
            return False
        left_button_color = np.mean((left[:, :, 1] > 80) & (left[:, :, 2] > 80))
        right_green = np.mean(
            (right[:, :, 0] >= 38) & (right[:, :, 0] <= 92) & (right[:, :, 1] > 70) & (right[:, :, 2] > 80)
        )
        return bool(left_button_color > 0.10 and right_green > 0.35)

    @staticmethod
    def _looks_like_wbc_race_hub(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        def ratio(mask: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> float:
            crop = mask[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]
            if crop.size == 0:
                return 0.0
            return float(np.mean(crop))

        blue = (
            (hsv[:, :, 0] >= 85)
            & (hsv[:, :, 0] <= 130)
            & (hsv[:, :, 1] > 40)
            & (hsv[:, :, 2] > 80)
        )
        gold = (
            (hsv[:, :, 0] >= 15)
            & (hsv[:, :, 0] <= 35)
            & (hsv[:, :, 1] > 60)
            & (hsv[:, :, 2] > 120)
        )
        green = (
            (hsv[:, :, 0] >= 38)
            & (hsv[:, :, 0] <= 92)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 80)
        )
        pink = (
            (hsv[:, :, 0] >= 140)
            & (hsv[:, :, 0] <= 175)
            & (hsv[:, :, 1] > 60)
            & (hsv[:, :, 2] > 100)
        )
        white = (hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 175)

        title_blue = ratio(blue, 0.15, 0.90, 0.08, 0.30)
        title_gold = ratio(gold, 0.15, 0.90, 0.08, 0.30)
        title_white = ratio(white, 0.15, 0.90, 0.08, 0.30)
        left_white = ratio(white, 0.04, 0.48, 0.78, 0.90)
        left_green = ratio(green, 0.04, 0.48, 0.78, 0.90)
        right_pink = ratio(pink, 0.48, 0.96, 0.76, 0.91)
        right_gold = ratio(gold, 0.48, 0.96, 0.76, 0.91)
        legacy_hub = bool(
            title_blue > 0.45
            and title_gold > 0.04
            and title_white < 0.25
            and (
                (left_white > 0.35 and left_green > 0.08)
                or (right_pink + right_gold > 0.30)
            )
        )
        return legacy_hub or classifier.SafeAdvancePlanner._looks_like_wbc_entry_splash(img)

    @staticmethod
    def _has_pre_race_commentary_menu_icon(img: np.ndarray) -> bool:
        """Detect the bottom-right 三 menu icon paired with the race-detail loading bar."""
        height, width = img.shape[:2]
        if width >= height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        def crop(x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
            return hsv[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]

        menu = crop(0.85, 0.97, 0.89, 0.95)
        loading = crop(0.67, 0.88, 0.91, 0.99)
        if menu.size == 0 or loading.size == 0:
            return False
        menu_white = float(np.mean((menu[:, :, 1] < 70) & (menu[:, :, 2] > 170)))
        menu_brown = float(
            np.mean(
                (menu[:, :, 0] >= 5)
                & (menu[:, :, 0] <= 30)
                & (menu[:, :, 1] > 50)
                & (menu[:, :, 2] > 70)
            )
        )
        loading_bg = float(
            np.mean(
                (loading[:, :, 0] >= 45)
                & (loading[:, :, 0] <= 90)
                & (loading[:, :, 1] > 60)
                & (loading[:, :, 2] > 60)
                & (loading[:, :, 2] < 180)
            )
        )
        return bool(menu_white > 0.35 and menu_brown > 0.08 and loading_bg > 0.65)

    @staticmethod
    def _swbc_special_entry_go_to_race_button(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        if (
            classifier.RaceClassifierMixin._has_pre_race_commentary_menu_icon(img)
            or classifier.RaceClassifierMixin._looks_like_race_detail_loading(img)
        ):
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        yellow = (
            (hsv[:, :, 0] >= 15)
            & (hsv[:, :, 0] <= 40)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 120)
        )
        white = (hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 170)
        brown = (
            (hsv[:, :, 0] >= 5)
            & (hsv[:, :, 0] <= 30)
            & (hsv[:, :, 1] > 50)
            & (hsv[:, :, 2] > 70)
        )
        green = (
            (hsv[:, :, 0] >= 38)
            & (hsv[:, :, 0] <= 92)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 80)
        )

        def ratio(mask: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> float:
            crop = mask[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]
            if crop.size == 0:
                return 0.0
            return float(np.mean(crop))

        if not (
            ratio(yellow, 0.04, 0.16, 0.02, 0.08) > 0.10
            and ratio(white, 0.20, 0.82, 0.02, 0.08) > 0.35
            and ratio(green, 0.45, 0.84, 0.86, 0.96) > 0.70
            and ratio(brown, 0.16, 0.50, 0.86, 0.96) > 0.05
        ):
            return None

        x0, x1 = int(width * 0.45), int(width * 0.84)
        y0, y1 = int(height * 0.86), int(height * 0.96)
        roi = green[y0:y1, x0:x1].astype(np.uint8) * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        roi = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(roi, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates: list[tuple[float, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if w < width * 0.20 or h < height * 0.04:
                continue
            cx = x0 + x + w // 2
            cy = y0 + y + h // 2
            candidates.append((area, int(cx), int(cy)))
        if not candidates:
            return None
        _, x, y = max(candidates, key=lambda item: item[0])
        return x, y

    @staticmethod
    def _looks_like_race_detail_go_to_race(
        perception: dict[str, Any],
        img: np.ndarray,
        screen: str,
    ) -> bool:
        if screen != "bottom_action":
            return False
        button = classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.80,
        )
        if button is None:
            return False
        _height, width = img.shape[:2]
        return bool(button[0] >= width * 0.58 or classifier.RaceRoutePlanner._looks_like_center_race_detail_action_layout(img))

    @staticmethod
    def _race_detail_back_button(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        roi = hsv[
            int(height * 0.91) : int(height * 0.995),
            int(width * 0.01) : int(width * 0.22),
        ]
        if roi.size == 0:
            return None
        white = float(np.mean((roi[:, :, 1] < 70) & (roi[:, :, 2] > 165)))
        if white < 0.35:
            return None
        return int(width * 0.115), int(height * 0.963)

    @staticmethod
    def _looks_like_center_race_detail_action_layout(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        left = hsv[int(height * 0.81) : int(height * 0.89), int(width * 0.02) : int(width * 0.30)]
        center = hsv[int(height * 0.81) : int(height * 0.89), int(width * 0.30) : int(width * 0.70)]
        right = hsv[int(height * 0.81) : int(height * 0.89), int(width * 0.70) : int(width * 0.98)]
        if left.size == 0 or center.size == 0 or right.size == 0:
            return False
        left_green = np.mean(
            (left[:, :, 0] >= 38)
            & (left[:, :, 0] <= 92)
            & (left[:, :, 1] > 70)
            & (left[:, :, 2] > 80)
        )
        left_white = np.mean((left[:, :, 1] < 70) & (left[:, :, 2] > 170))
        center_green = np.mean(
            (center[:, :, 0] >= 38)
            & (center[:, :, 0] <= 92)
            & (center[:, :, 1] > 70)
            & (center[:, :, 2] > 80)
        )
        right_gray = np.mean((right[:, :, 1] < 60) & (right[:, :, 2] > 80) & (right[:, :, 2] < 220))
        return bool(left_white > 0.55 and left_green < 0.10 and center_green > 0.45 and right_gray > 0.30)

    @staticmethod
    def _looks_like_training_home_ready_for_race_entry(
        perception: dict[str, Any],
        img: np.ndarray,
        safe_planner: SafeAdvancePlanner,
    ) -> bool:
        story_dialogue = safe_planner._looks_like_training_story_dialogue(img)
        if story_dialogue and img.shape[:2] == (1280, 720):
            from core.main_menu_state import _detect_main_menu

            # Idle speech can hit the broad white-panel test; require every
            # existing home anchor, while retaining all foreground vetoes below.
            anchors = _detect_main_menu(img)["evidence"]["anchors"]
            story_dialogue = not all(anchor["passed"] for anchor in anchors)
        return bool(
            safe_planner._looks_like_training_home_controls(img)
            and safe_planner._go_to_race_modal_button(perception, img) is None
            and safe_planner._safe_green_confirm_button(perception, img) is None
            and not safe_planner._looks_like_confirm_modal_panel(img)
            and not story_dialogue
            and not safe_planner._looks_like_blocking_bottom_dialogue(img)
        )
