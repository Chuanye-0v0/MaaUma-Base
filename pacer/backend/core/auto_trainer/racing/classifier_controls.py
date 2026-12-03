"""Race action buttons, skip toggles and playback controls."""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from . import classifier


class RaceControlClassifiers:
    @staticmethod
    def _is_landscape(perception: dict[str, Any]) -> bool:
        return str(perception.get("orientation")) == "landscape"

    @staticmethod
    def _bottom_center_green_button(
        perception: dict[str, Any],
        img: np.ndarray,
        *,
        min_y_ratio: float,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        candidates: list[tuple[float, int, int]] = []
        for button in perception.get("buttons", []):
            cx, cy = button.get("center", [0, 0])
            x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
            if cy / max(height, 1) < min_y_ratio or cy / max(height, 1) > 0.94:
                continue
            if not (width * 0.22 <= cx <= width * 0.78):
                continue
            if w / max(width, 1) < 0.18:
                continue
            if w / max(width, 1) > 0.82 and h / max(height, 1) > 0.08:
                continue
            center_bias = abs(cx - width / 2) / max(width, 1)
            score = float(button.get("area", 0)) - center_bias * width * 40
            candidates.append((score, int(cx), int(cy)))
        if not candidates:
            return None
        _, x, y = max(candidates, key=lambda item: item[0])
        return x, y

    @staticmethod
    def _race_result_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
        screen_text: dict[str, Any] | None,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        text = ""
        if isinstance(screen_text, dict):
            text = "\n".join(
                str(screen_text.get(key, ""))
                for key in ("visible_text", "normalized_text")
                if screen_text.get(key)
            )
        has_result_continue_text = any(
            term in text
            for term in (
                "下一步",
                "继续",
                "结果",
                "缁х画",
                "缁撴灉",
                "绲愭灉",
            )
        )
        min_y_ratio = 0.80 if has_result_continue_text else 0.86
        candidates: list[tuple[float, int, int]] = []
        for button in perception.get("buttons", []):
            if str(button.get("kind", "")) != "primary_green":
                continue
            cx, cy = button.get("center", [0, 0])
            _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
            cy_ratio = cy / max(height, 1)
            if cy_ratio < min_y_ratio or cy_ratio > 0.965:
                continue
            if not (width * 0.22 <= cx <= width * 0.88):
                continue
            width_ratio = w / max(width, 1)
            height_ratio = h / max(height, 1)
            if not (0.18 <= width_ratio <= 0.65):
                continue
            if cy_ratio > 0.94 and not (
                0.24 <= width_ratio <= 0.65 and width * 0.28 <= cx <= width * 0.72
            ):
                continue
            if not (0.02 <= height_ratio <= 0.09):
                continue
            center_bias = abs(cx - width / 2) / max(width, 1)
            score = float(button.get("area", 0)) - center_bias * width * 20 + cy
            candidates.append((score, int(cx), int(cy)))
        if not candidates:
            return None
        _, x, y = max(candidates, key=lambda item: item[0])
        return x, y

    @staticmethod
    def _playback_cancel_button(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        return int(width * 0.279), int(height * 0.652)

    @staticmethod
    def _goal_achieved_continue_button(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        if classifier.RaceRoutePlanner._looks_like_target_race_list(img):
            return None
        if classifier.RaceRoutePlanner._race_preview_action_points(img) is not None:
            return None

        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        top_band = hsv[0 : int(height * 0.12), :]
        center = hsv[int(height * 0.18) : int(height * 0.80), int(width * 0.02) : int(width * 0.98)]
        coach_bubble = hsv[int(height * 0.10) : int(height * 0.24), int(width * 0.12) : int(width * 0.98)]
        bottom_band = hsv[int(height * 0.76) : int(height * 0.94), :]
        button = hsv[int(height * 0.80) : int(height * 0.92), int(width * 0.20) : int(width * 0.80)]
        if top_band.size == 0 or center.size == 0 or coach_bubble.size == 0 or bottom_band.size == 0 or button.size == 0:
            return None

        top_green = np.mean(
            (top_band[:, :, 0] >= 38)
            & (top_band[:, :, 0] <= 92)
            & (top_band[:, :, 1] > 70)
            & (top_band[:, :, 2] > 80)
        )
        center_white = np.mean((center[:, :, 1] < 70) & (center[:, :, 2] > 165))
        center_gray = np.mean((center[:, :, 1] < 55) & (center[:, :, 2] > 95) & (center[:, :, 2] < 195))
        coach_white = np.mean((coach_bubble[:, :, 1] < 70) & (coach_bubble[:, :, 2] > 165))
        bottom_green = np.mean(
            (bottom_band[:, :, 0] >= 38)
            & (bottom_band[:, :, 0] <= 92)
            & (bottom_band[:, :, 1] > 70)
            & (bottom_band[:, :, 2] > 80)
        )
        button_green = np.mean(
            (button[:, :, 0] >= 38)
            & (button[:, :, 0] <= 92)
            & (button[:, :, 1] > 70)
            & (button[:, :, 2] > 80)
        )
        progress_layout = (
            top_green > 0.16
            and coach_white > 0.45
            and center_white > 0.42
            and center_gray > 0.22
            and bottom_green > 0.18
            and button_green > 0.30
        )
        achieved_layout = (
            top_green > 0.14
            and center_white > 0.62
            and coach_white > 0.40
            and bottom_green > 0.16
            and button_green > 0.24
            and center_gray < 0.08
        )
        if not (progress_layout or achieved_layout):
            return None
        return int(width * 0.50), int(height * 0.868)

    @staticmethod
    def _race_reward_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        if classifier.RaceRoutePlanner._looks_like_target_race_list(img):
            return None
        if classifier.RaceRoutePlanner._race_preview_action_points(img) is not None:
            return None
        button = classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.80,
        )
        if button is None or button[0] < width * 0.50:
            return None

        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        panel = hsv[int(height * 0.48) : int(height * 0.88), int(width * 0.02) : int(width * 0.98)]
        if panel.size == 0:
            return None
        panel_white = np.mean((panel[:, :, 1] < 60) & (panel[:, :, 2] > 175))
        panel_yellow = np.mean(
            (panel[:, :, 0] >= 15)
            & (panel[:, :, 0] <= 45)
            & (panel[:, :, 1] > 70)
            & (panel[:, :, 2] > 110)
        )
        panel_orange = np.mean(
            (panel[:, :, 0] >= 5)
            & (panel[:, :, 0] <= 30)
            & (panel[:, :, 1] > 70)
            & (panel[:, :, 2] > 100)
        )
        if panel_white > 0.60 and (panel_yellow > 0.18 or panel_orange > 0.18):
            return button
        return None

    @staticmethod
    def _primary_confirm_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        candidates: list[tuple[float, int, int]] = []
        for button in perception.get("buttons", []):
            cx, cy = button.get("center", [0, 0])
            _x, _y, w, _h = button.get("bbox", [0, 0, 0, 0])
            if not (width * 0.45 <= cx <= width * 0.93):
                continue
            if not (height * 0.58 <= cy <= height * 0.96):
                continue
            score = float(button.get("area", 0)) + w
            candidates.append((score, int(cx), int(cy)))
        if not candidates:
            return None
        _, x, y = max(candidates, key=lambda item: item[0])
        return x, y

    @staticmethod
    def _landscape_race_skip_toggle_state(img: np.ndarray) -> str | None:
        height, width = img.shape[:2]
        if width <= height:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        control = hsv[
            int(height * 0.84) : int(height * 0.99),
            int(width * 0.015) : int(width * 0.16),
        ]
        if control.size == 0:
            return None
        white = np.mean((control[:, :, 1] < 70) & (control[:, :, 2] > 170))
        green = np.mean(
            (control[:, :, 0] >= 38)
            & (control[:, :, 0] <= 92)
            & (control[:, :, 1] > 70)
            & (control[:, :, 2] > 80)
        )
        orange = np.mean(
            (control[:, :, 0] >= 5)
            & (control[:, :, 0] <= 30)
            & (control[:, :, 1] > 50)
            & (control[:, :, 2] > 80)
        )
        dark = np.mean(control[:, :, 2] < 80)
        green_mask = cv2.inRange(
            control,
            np.array([38, 70, 80], dtype=np.uint8),
            np.array([92, 255, 255], dtype=np.uint8),
        )
        contours, _ = cv2.findContours(
            green_mask,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        control_height, control_width = control.shape[:2]
        inset_green_button = any(
            x > 2
            and y > 2
            and control_width * 0.60 <= w <= control_width * 0.95
            and control_height * 0.25 <= h <= control_height * 0.85
            and cv2.contourArea(contour) >= control_width * control_height * 0.15
            for contour in contours
            for x, y, w, h in [cv2.boundingRect(contour)]
        )
        if inset_green_button and green > 0.15 and white < 0.12:
            return "on"
        if dark > 0.30 and white > 0.18 and orange > 0.012 and green < 0.05:
            return "off"
        return None

    @staticmethod
    def _count_portrait_watch_controls(img: np.ndarray, visible_text: str | None,
                                      *, require_camera_label: bool = True) -> dict[str, Any] | None:
        if img.shape[:2] != (1280, 720) or (require_camera_label and
                "拍摄" not in {line.strip() for line in (visible_text or "").splitlines()}):
            return None
        height, width = img.shape[:2]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Same circle and arrow detectors as the existing landscape skip helper.
        radius_min, radius_max = int(width * 0.035), int(width * 0.065)
        circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=1.2, minDist=radius_min * 2,
            param1=100, param2=30, minRadius=radius_min, maxRadius=radius_max)
        if circles is None:
            return None
        controls = sorted((tuple(int(round(v)) for v in circle) for circle in circles[0]
            if circle[0] >= width * 0.60 and height * 0.93 <= circle[1] <= height * 0.97), key=lambda item: item[0])
        if len(controls) not in {2, 3}:
            return None
        left, right = controls[0], controls[-1]
        if not (width * 0.62 <= left[0] <= width * 0.70 and width * 0.87 <= right[0] <= width * 0.94):
            return None
        if any(abs(circle[1] - left[1]) > left[2] * 0.35 or abs(circle[2] - left[2]) > left[2] * 0.20 for circle in controls):
            return None
        arrows = [circle for circle in controls if classifier.RaceRoutePlanner._has_double_arrow(gray, circle)]
        if len(controls) == 3:
            middle = controls[1]
            if ((arrows and arrows != [middle]) or not left[2] + middle[2] < middle[0] - left[0] <= middle[2] * 3.5
                or not middle[2] + right[2] < right[0] - middle[0] <= middle[2] * 3.5):
                return None
        elif arrows:
            return None
        return {"source": "count_watch.portrait_camera_controls", "circles": [list(circle) for circle in controls],
                "skip_point": list(arrows[0][:2]) if arrows else None}

    @staticmethod
    def _right_bottom_race_skip_to_end_point(
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width <= height:
            return None
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        radius_min = max(16, int(min(width, height) * 0.035))
        radius_max = max(radius_min + 1, int(min(width, height) * 0.065))
        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=radius_min * 2,
            param1=100,
            param2=30,
            minRadius=radius_min,
            maxRadius=radius_max,
        )
        if circles is None:
            return None
        candidates = sorted(
            (
                (int(round(x)), int(round(y)), int(round(radius)))
                for x, y, radius in circles[0]
                if x >= width * 0.65 and y >= height * 0.55
            ),
            key=lambda item: item[0],
        )
        for left_index, left in enumerate(candidates):
            left_x, left_y, left_radius = left
            for right_x, right_y, right_radius in candidates[left_index + 1 :]:
                if abs(left_radius - right_radius) > max(left_radius, right_radius) * 0.20:
                    continue
                distance_x = right_x - left_x
                if not (
                    left_radius + right_radius < distance_x
                    <= max(left_radius, right_radius) * 3.5
                ):
                    continue
                if abs(left_y - right_y) > max(left_radius, right_radius) * 0.35:
                    continue
                if classifier.RaceRoutePlanner._has_double_arrow(gray, left):
                    return left_x, left_y
        return None

    @staticmethod
    def _has_double_arrow(gray: np.ndarray, circle: tuple[int, int, int]) -> bool:
        center_x, center_y, radius = circle
        inset = max(8, int(radius * 0.60))
        y0, y1 = center_y - inset, center_y + inset + 1
        x0, x1 = center_x - inset, center_x + inset + 1
        if y0 < 0 or x0 < 0 or y1 > gray.shape[0] or x1 > gray.shape[1]:
            return False
        crop = gray[y0:y1, x0:x1]
        axis = np.arange(-inset, inset + 1)
        grid_x, grid_y = np.meshgrid(axis, axis)
        inner = (grid_x * grid_x + grid_y * grid_y) <= inset * inset
        mask = ((crop < 100) & inner).astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        def is_right_pointing_triangle(contour: np.ndarray) -> tuple[float, float] | None:
            x, y, width, height = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if not (
                area >= radius * radius * 0.04
                and radius * 0.35 <= width <= radius * 1.10
                and radius * 0.35 <= height <= radius * 1.10
                and 0.35 <= width / height <= 1.50
                and area / (width * height) <= 0.70
            ):
                return None
            perimeter = cv2.arcLength(contour, True)
            vertices = cv2.approxPolyDP(contour, 0.08 * perimeter, True)
            if len(vertices) != 3:
                return None
            moments = cv2.moments(contour)
            if moments["m00"] == 0:
                return None
            centroid_x = moments["m10"] / moments["m00"]
            if centroid_x > x + width * 0.43:
                return None
            points = vertices.reshape(-1, 2)
            rightmost = points[np.argmax(points[:, 0])]
            if not (
                rightmost[1] >= y + height * 0.25
                and rightmost[1] <= y + height * 0.75
            ):
                return None
            return x + width / 2, y + height / 2

        def is_fused_double_arrow(contour: np.ndarray) -> tuple[int, int, int, int] | None:
            x, y, width, height = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if not (
                area >= radius * radius * 0.08
                and radius * 0.50 <= width <= radius * 0.85
                and radius * 0.25 <= height <= radius * 0.55
                and 1.50 <= width / height <= 2.25
                and 0.25 <= area / (width * height) <= 0.65
            ):
                return None
            perimeter = cv2.arcLength(contour, True)
            vertices = cv2.approxPolyDP(contour, 0.05 * perimeter, True)
            if len(vertices) != 5:
                return None
            moments = cv2.moments(contour)
            if moments["m00"] == 0:
                return None
            centroid_x = moments["m10"] / moments["m00"]
            if not (x + width * 0.25 <= centroid_x <= x + width * 0.48):
                return None
            return x, y, width, height

        def is_terminal_bar(contour: np.ndarray) -> tuple[int, int, int, int] | None:
            x, y, width, height = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if not (
                area >= radius * radius * 0.04
                and width <= radius * 0.30
                and height >= radius * 0.25
                and area / (width * height) >= 0.65
            ):
                return None
            return x, y, width, height

        fused_double_arrows = [
            candidate
            for contour in contours
            for candidate in [is_fused_double_arrow(contour)]
            if candidate is not None
        ]
        terminal_bars = [
            candidate
            for contour in contours
            for candidate in [is_terminal_bar(contour)]
            if candidate is not None
        ]
        for arrow_x, arrow_y, arrow_width, arrow_height in fused_double_arrows:
            for bar_x, bar_y, _bar_width, bar_height in terminal_bars:
                if (
                    0 <= bar_x - (arrow_x + arrow_width) <= radius * 0.25
                    and abs((bar_y + bar_height / 2) - (arrow_y + arrow_height / 2))
                    <= radius * 0.35
                ):
                    return True

        components = sorted(
            (
                candidate
                for contour in contours
                for candidate in [is_right_pointing_triangle(contour)]
                if candidate is not None
            ),
            key=lambda item: item[0],
        )
        return any(
            0 < right_x - left_x <= radius * 0.90
            and abs(right_y - left_y) <= radius * 0.35
            for (left_x, left_y), (right_x, right_y) in zip(components, components[1:])
        )

    @staticmethod
    def _landscape_bottom_center_green_action_button(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width <= height:
            return None
        x0, x1 = int(width * 0.18), int(width * 0.82)
        y0, y1 = int(height * 0.82), int(height * 0.98)
        crop = img[y0:y1, x0:x1]
        if crop.size == 0:
            return None
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array([38, 90, 110], dtype=np.uint8),
            np.array([92, 255, 255], dtype=np.uint8),
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates: list[tuple[float, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if area < width * height * 0.002:
                continue
            cx = x0 + x + w // 2
            cy = y0 + y + h // 2
            if not (width * 0.24 <= cx <= width * 0.76):
                continue
            center_bias = abs(cx - width / 2) / max(width, 1)
            candidates.append((area - center_bias * width * 10, int(cx), int(cy)))
        if not candidates:
            return None
        _score, cx, cy = max(candidates, key=lambda item: item[0])
        return cx, cy

    @staticmethod
    def _view_result_button(
        img: np.ndarray,
        go_to_race_button: tuple[int, int],
    ) -> tuple[int, int]:
        height, width = img.shape[:2]
        _go_x, go_y = go_to_race_button
        return int(width * 0.347), min(max(int(go_y), int(height * 0.86)), int(height * 0.96))

    @staticmethod
    def _bottom_center_green_region(
        img: np.ndarray,
        *,
        min_y_ratio: float,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        x0, x1 = int(width * 0.18), int(width * 0.82)
        y0, y1 = int(height * min_y_ratio), int(height * 0.98)
        crop = img[y0:y1, x0:x1]
        if crop.size == 0:
            return None
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array([38, 70, 80], dtype=np.uint8),
            np.array([92, 255, 255], dtype=np.uint8),
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates: list[tuple[int, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = int(cv2.contourArea(contour))
            if area < width * height * 0.002:
                continue
            cx = x0 + x + w // 2
            cy = y0 + y + h // 2
            if not (width * 0.24 <= cx <= width * 0.76):
                continue
            candidates.append((area, int(cx), int(cy)))
        if not candidates:
            return None
        _, cx, cy = max(candidates, key=lambda item: item[0])
        return cx, cy
