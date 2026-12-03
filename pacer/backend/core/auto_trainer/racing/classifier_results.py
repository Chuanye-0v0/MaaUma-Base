"""Finish order, rewards, rank overlays and result continuation."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any

import cv2
import numpy as np

from . import classifier


class RaceResultClassifiers:
    @staticmethod
    def _looks_like_result_continue(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if classifier.RaceRoutePlanner._looks_like_target_race_list(img):
            return False
        return classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.72,
        ) is not None

    @staticmethod
    def _looks_like_rank_overlay_result(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "portrait_ui":
            return False
        if classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.72,
        ) is not None:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        center = hsv[int(height * 0.45) : int(height * 0.72), int(width * 0.20) : int(width * 0.80)]
        if center.size == 0:
            return False
        white = np.mean((center[:, :, 1] < 60) & (center[:, :, 2] > 175))
        brown = np.mean(
            (center[:, :, 0] >= 5)
            & (center[:, :, 0] <= 25)
            & (center[:, :, 1] > 50)
            & (center[:, :, 2] > 80)
        )
        dark = np.mean(hsv[:, :, 2] < 95)
        return bool(dark > 0.35 and white > 0.18 and brown > 0.10)

    @staticmethod
    def _looks_like_large_rank_result_animation(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "portrait_ui":
            return False
        if classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.72,
        ) is not None:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        center = hsv[int(height * 0.45) : int(height * 0.72), int(width * 0.20) : int(width * 0.80)]
        rank_text = hsv[int(height * 0.52) : int(height * 0.72), int(width * 0.18) : int(width * 0.82)]
        if center.size == 0 or rank_text.size == 0:
            return False
        dark = np.mean(hsv[:, :, 2] < 95)
        center_gray = np.mean((center[:, :, 1] < 55) & (center[:, :, 2] > 70) & (center[:, :, 2] < 180))
        full_gray = np.mean((hsv[:, :, 1] < 65) & (hsv[:, :, 2] > 60) & (hsv[:, :, 2] < 190))
        rank_text_white = np.mean((rank_text[:, :, 1] < 70) & (rank_text[:, :, 2] > 165))
        rank_text_bluegray = np.mean(
            (rank_text[:, :, 0] >= 95)
            & (rank_text[:, :, 0] <= 130)
            & (rank_text[:, :, 1] > 20)
            & (rank_text[:, :, 1] < 120)
            & (rank_text[:, :, 2] > 80)
            & (rank_text[:, :, 2] < 220)
        )
        giant_gray_digit = center_gray > 0.45 and full_gray > 0.38
        silver_rank_text = rank_text_white > 0.50 and rank_text_bluegray > 0.20
        center_gold = np.mean(
            (center[:, :, 0] <= 40)
            & (center[:, :, 1] > 80)
            & (center[:, :, 2] > 120)
        )
        full_gold = np.mean(
            (hsv[:, :, 0] <= 40)
            & (hsv[:, :, 1] > 80)
            & (hsv[:, :, 2] > 120)
        )
        giant_gold_rank = (
            (center_gold > 0.35 and full_gold > 0.20)
            or (dark > 0.30 and center_gold > 0.25 and full_gold > 0.045)
        )
        return bool(
            (dark > 0.35 and giant_gray_digit)
            or (dark > 0.20 and silver_rank_text)
            or (dark > 0.20 and giant_gold_rank)
        )

    @staticmethod
    def _looks_like_rank_points_result(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        panel = hsv[int(height * 0.46) : int(height * 0.90), :]
        if panel.size == 0:
            return False
        white = np.mean((panel[:, :, 1] < 60) & (panel[:, :, 2] > 175))
        green = np.mean(
            (panel[:, :, 0] >= 38)
            & (panel[:, :, 0] <= 92)
            & (panel[:, :, 1] > 70)
            & (panel[:, :, 2] > 80)
        )
        gray = np.mean((panel[:, :, 1] < 45) & (panel[:, :, 2] > 80) & (panel[:, :, 2] < 190))
        return bool(white > 0.70 and 0.015 < green < 0.08 and gray < 0.05)

    @staticmethod
    def _looks_like_fan_rank_result(img: np.ndarray) -> bool:
        if not classifier.RaceRoutePlanner._looks_like_rank_points_result(img):
            return False
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        race_summary = hsv[
            int(height * 0.39) : int(height * 0.48),
            :,
        ]
        grade_badge = hsv[
            int(height * 0.39) : int(height * 0.45),
            int(width * 0.03) : int(width * 0.22),
        ]
        rank_header = hsv[
            int(height * 0.48) : int(height * 0.54),
            int(width * 0.01) : int(width * 0.99),
        ]
        if race_summary.size == 0 or grade_badge.size == 0 or rank_header.size == 0:
            return False
        summary_white = np.mean(
            (race_summary[:, :, 1] < 60) & (race_summary[:, :, 2] > 175)
        )
        badge_saturated = np.mean(
            (grade_badge[:, :, 1] > 90) & (grade_badge[:, :, 2] > 100)
        )
        header_green = np.mean(
            (rank_header[:, :, 0] >= 38)
            & (rank_header[:, :, 0] <= 92)
            & (rank_header[:, :, 1] > 70)
            & (rank_header[:, :, 2] > 80)
        )
        return bool(
            summary_white > 0.65
            and badge_saturated > 0.20
            and header_green > 0.20
        )

    @staticmethod
    def _looks_like_ranking_list_result(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        panel = hsv[int(height * 0.45) : int(height * 0.88), int(width * 0.02) : int(width * 0.98)]
        bottom_right = hsv[int(height * 0.86) : int(height * 0.96), int(width * 0.50) : int(width * 0.95)]
        if panel.size == 0 or bottom_right.size == 0:
            return False
        panel_white = np.mean((panel[:, :, 1] < 60) & (panel[:, :, 2] > 175))
        panel_brown = np.mean(
            (panel[:, :, 0] >= 5)
            & (panel[:, :, 0] <= 25)
            & (panel[:, :, 1] > 50)
            & (panel[:, :, 2] > 80)
        )
        button_green = np.mean(
            (bottom_right[:, :, 0] >= 38)
            & (bottom_right[:, :, 0] <= 92)
            & (bottom_right[:, :, 1] > 70)
            & (bottom_right[:, :, 2] > 80)
        )
        return bool(panel_white > 0.80 and panel_brown > 0.14 and button_green > 0.20)

    @staticmethod
    def _screen_continue_point(img: np.ndarray) -> tuple[int, int]:
        height, width = img.shape[:2]
        return int(width * 0.50), int(height * 0.88)

    @staticmethod
    def _rank_points_next_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        candidates: list[tuple[float, int, int]] = []
        for button in perception.get("buttons", []):
            cx, cy = button.get("center", [0, 0])
            _x, _y, w, _h = button.get("bbox", [0, 0, 0, 0])
            if cx < width * 0.45:
                continue
            if cy < height * 0.82:
                continue
            candidates.append((float(w), int(cx), int(cy)))
        if not candidates:
            return None
        _, x, y = max(candidates, key=lambda item: item[0])
        return x, y

    @staticmethod
    def _looks_like_race_reward_next_page(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "bottom_action":
            return False
        button = classifier.RaceRoutePlanner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.80,
        )
        if button is None or button[0] < width * 0.50:
            return False
        if classifier.RaceRoutePlanner._race_preview_action_points(img) is not None:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        panel = hsv[int(height * 0.48) : int(height * 0.88), int(width * 0.02) : int(width * 0.98)]
        bottom_left = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.02) : int(width * 0.48)]
        bottom_right = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.50) : int(width * 0.98)]
        if panel.size == 0 or bottom_left.size == 0 or bottom_right.size == 0:
            return False
        panel_white = np.mean((panel[:, :, 1] < 60) & (panel[:, :, 2] > 175))
        panel_green = np.mean(
            (panel[:, :, 0] >= 38)
            & (panel[:, :, 0] <= 92)
            & (panel[:, :, 1] > 70)
            & (panel[:, :, 2] > 80)
        )
        bottom_left_pink = np.mean(
            (
                (bottom_left[:, :, 0] >= 150)
                & (bottom_left[:, :, 0] <= 175)
                & (bottom_left[:, :, 1] > 70)
                & (bottom_left[:, :, 2] > 100)
            )
            | (
                (bottom_left[:, :, 0] <= 5)
                & (bottom_left[:, :, 1] > 70)
                & (bottom_left[:, :, 2] > 100)
            )
        )
        bottom_right_green = np.mean(
            (bottom_right[:, :, 0] >= 38)
            & (bottom_right[:, :, 0] <= 92)
            & (bottom_right[:, :, 1] > 70)
            & (bottom_right[:, :, 2] > 80)
        )
        return bool(
            panel_white > 0.62
            and panel_green > 0.06
            and bottom_left_pink > 0.10
            and bottom_right_green > 0.16
        )

    @staticmethod
    def _race_result_next_button_from_image(img: np.ndarray) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if width > height:
            return None
        if classifier.RaceRoutePlanner._looks_like_target_race_list(img):
            return None
        if classifier.RaceRoutePlanner._race_preview_action_points(img) is not None:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        panel = hsv[int(height * 0.48) : int(height * 0.88), int(width * 0.02) : int(width * 0.98)]
        bottom_left = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.02) : int(width * 0.48)]
        bottom_right = hsv[int(height * 0.88) : int(height * 0.98), int(width * 0.50) : int(width * 0.98)]
        top_bubble = hsv[int(height * 0.02) : int(height * 0.12), int(width * 0.15) : int(width * 0.96)]
        rank_fx = hsv[int(height * 0.16) : int(height * 0.45), 0 : int(width * 0.55)]
        if (
            panel.size == 0
            or bottom_left.size == 0
            or bottom_right.size == 0
            or top_bubble.size == 0
            or rank_fx.size == 0
        ):
            return None
        panel_white = np.mean((panel[:, :, 1] < 60) & (panel[:, :, 2] > 175))
        bottom_left_pink = np.mean(
            (
                (bottom_left[:, :, 0] >= 150)
                & (bottom_left[:, :, 0] <= 175)
                & (bottom_left[:, :, 1] > 70)
                & (bottom_left[:, :, 2] > 100)
            )
            | (
                (bottom_left[:, :, 0] <= 5)
                & (bottom_left[:, :, 1] > 70)
                & (bottom_left[:, :, 2] > 100)
            )
        )
        bottom_right_green = np.mean(
            (bottom_right[:, :, 0] >= 38)
            & (bottom_right[:, :, 0] <= 92)
            & (bottom_right[:, :, 1] > 70)
            & (bottom_right[:, :, 2] > 80)
        )
        top_bubble_white = np.mean((top_bubble[:, :, 1] < 60) & (top_bubble[:, :, 2] > 175))
        rank_gold = np.mean(
            (rank_fx[:, :, 0] >= 15)
            & (rank_fx[:, :, 0] <= 40)
            & (rank_fx[:, :, 1] > 60)
            & (rank_fx[:, :, 2] > 120)
        )
        if not (
            panel_white > 0.58
            and bottom_left_pink > 0.16
            and bottom_right_green > 0.16
            and (top_bubble_white > 0.45 or rank_gold > 0.08)
        ):
            return None

        mask = cv2.inRange(
            bottom_right,
            np.array([38, 70, 80], dtype=np.uint8),
            np.array([92, 255, 255], dtype=np.uint8),
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates: list[tuple[float, int, int]] = []
        x_offset = int(width * 0.50)
        y_offset = int(height * 0.88)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = float(cv2.contourArea(contour))
            if area < width * height * 0.004:
                continue
            candidates.append((area, x_offset + x + w // 2, y_offset + y + h // 2))
        if not candidates:
            return int(width * 0.72), int(height * 0.925)
        _area, cx, cy = max(candidates, key=lambda item: item[0])
        return int(cx), int(cy)

    @staticmethod
    def _portrait_race_result_click_point(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        """Recognize the portrait race-result ``点击`` overlay.

        This is intentionally narrower than the generic portrait-race
        detector: a large gold placement overlay and a dark foreground click
        strip must coexist.  Without both visual proofs we abstain, since a
        character/story page can also be portrait-oriented.
        """

        if str(perception.get("screen")) != "portrait_ui":
            return None
        height, width = img.shape[:2]
        if width > height:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        rank = hsv[
            int(height * 0.38) : int(height * 0.74),
            int(width * 0.08) : int(width * 0.92),
        ]
        click_strip = hsv[
            int(height * 0.74) : int(height * 0.90),
            int(width * 0.04) : int(width * 0.96),
        ]
        if rank.size == 0 or click_strip.size == 0:
            return None
        gold_ratio = float(
            np.mean(
                (rank[:, :, 0] <= 40)
                & (rank[:, :, 1] > 80)
                & (rank[:, :, 2] > 120)
            )
        )
        dark_ratio = float(np.mean(click_strip[:, :, 2] < 100))
        bright_ratio = float(np.mean(click_strip[:, :, 2] > 180))
        if gold_ratio < 0.28 or dark_ratio < 0.50 or bright_ratio > 0.25:
            # The compact award uses a smaller foreground badge. Its narrow
            # center-rank and lower click-strip geometry is sufficient even
            # when the lightweight perception pass has no OCR text attached.
            if classifier.RaceRoutePlanner._compact_gold_result_layout(perception, img):
                return int(width * 0.50), int(height * 0.83)
            # WBC uses a second result layout: the large gold placement is
            # higher on the page and the lower half is a bright, white-backed
            # ranking list rather than the dark translucent advance strip.
            # Keep this proof deliberately narrow so ordinary portrait/story
            # pages do not become implicit taps.
            upper = hsv[
                int(height * 0.12) : int(height * 0.52),
                int(width * 0.08) : int(width * 0.92),
            ]
            result_list = hsv[
                int(height * 0.56) : int(height * 0.92),
                int(width * 0.04) : int(width * 0.96),
            ]
            if upper.size == 0 or result_list.size == 0:
                return None
            upper_gold_ratio = float(
                np.mean(
                    (upper[:, :, 0] <= 40)
                    & (upper[:, :, 1] > 80)
                    & (upper[:, :, 2] > 120)
                )
            )
            result_list_white_ratio = float(
                np.mean(
                    (result_list[:, :, 1] < 70)
                    & (result_list[:, :, 2] > 180)
                )
            )
            if upper_gold_ratio < 0.08 or result_list_white_ratio < 0.72:
                return None
        return int(width * 0.50), int(height * 0.83)

    @staticmethod
    def _compact_brown_result_overlay(perception: dict[str, Any], img: np.ndarray,
                                      *, result_owned: bool = False) -> dict[str, Any] | None:
        """Overlay navigation proof only; never a race-result ledger receipt."""
        if img.shape[:2] != (1280, 720) or perception.get("screen") != "portrait_ui":
            return None
        text = "".join(str(perception.get("screen_text", {}).get("normalized_text", "")).split())
        caption = re.fullmatch(r"(?:第([2-9]|[1-9][0-9]+)名|([2-9]|[1-9][0-9]+)第名)点击", text)
        if caption is None and not result_owned:
            return None
        if classifier.RaceRoutePlanner._bottom_center_green_button(perception, img, min_y_ratio=.72) is not None:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        strip = hsv[int(1280*.80):int(1280*.855), int(720*.04):int(720*.96)]
        dark, bright = float(np.mean(strip[:, :, 2] < 100)), float(np.mean(strip[:, :, 2] > 180))
        if dark < .50 or bright > .25:
            return None
        # Same local ROI and side-anchor bounds as the existing compact rank reader.
        rank = hsv[720:905, 205:505]
        brown = ((rank[:, :, 0] >= 5) & (rank[:, :, 0] <= 30) & (rank[:, :, 1] > 80)
                 & (rank[:, :, 2] >= 80) & (rank[:, :, 2] <= 210)).astype(np.uint8)
        white = (rank[:, :, 1] < 50) & (rank[:, :, 2] > 215)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(brown, 8)
        left, right = [], []
        for i in range(1, count):
            x, y, width, height, area = map(int, stats[i])
            if not (50 <= height <= 110 and area >= .25 * width * height):
                continue
            if x + width <= 120: left.append(i)
            if x >= 180 and x + width <= 300: right.append(i)
        if len(left) != 1 or len(right) != 1:
            return None
        lx, ly, lw, lh, _ = map(int, stats[left[0]])
        rx, ry, rw, rh, _ = map(int, stats[right[0]])
        if min(ly+lh, ry+rh) - max(ly, ry) < .70 * min(lh, rh) or not 30 <= rx-(lx+lw) <= 160:
            return None
        digits = []
        for i in range(1, count):
            x, y, width, height, area = map(int, stats[i])
            if (x >= lx+lw and x+width <= rx and 90 <= height <= 160
                and y <= min(ly, ry) - .25*height
                and abs(y+height - max(ly+lh, ry+rh)) <= .20*min(lh, rh)
                and area >= .25*width*height):
                digits.append(i)
        if not digits or (not result_owned and len(digits) != len(caption.group(1) or caption.group(2))):
            return None
        outlines = []
        for i in left + digits + right:
            component = (labels == i).astype(np.uint8)
            ring = (cv2.dilate(component, np.ones((3, 3), np.uint8)) > 0) & (component == 0)
            ratio = float(np.mean(white[ring]))
            if ratio < .45:
                return None
            outlines.append(ratio)
        return {"source": "compact_brown_overlay.local_components_and_strip", "caption": text,
                "region_roi": [205, 720, 505, 905],
                "component_bboxes": [list(map(int, stats[i][:4])) for i in left + digits + right],
                "white_outline_ratios": outlines, "strip_dark": dark, "strip_bright": bright}

    @staticmethod
    def _pending_rank_overlay_point(img: np.ndarray, text: str,
                                    *, result_owned: bool = False) -> tuple[int, int] | None:
        """Result-owned rank badge; caption order varies with the animated digit.

        This only advances an already requested result, not a rank ledger read.
        Do not require the blinking click strip or the background page label.
        """
        if img.shape[0] <= img.shape[1]:
            return None
        caption = re.sub(r"[\s!！]", "", text).replace("点击", "").strip(".,，。")
        if ((not result_owned and not any(anchor in caption for anchor in ("第", "名")))
                or re.sub(r"第|名|\d", "", caption)):
            return None
        height, width = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        badge = hsv[int(height*.52):int(height*.72), int(width*.28):int(width*.72)]
        gold = (badge[:,:,0] <= 40) & (badge[:,:,1] > 80) & (badge[:,:,2] > 120)
        if float(gold.mean()) >= .28:
            return int(width*.5), int(height*.83)
        # 2nd/3rd place badges are silver (low-sat bright / cool grey-blue) or bronze over a dark overlay.
        bg_top = hsv[:int(height*.25), :]
        dark_backdrop = float((bg_top[:,:,2] < 130).mean())
        silver = (badge[:,:,1] <= 75) & (badge[:,:,2] > 160)
        bronze = (badge[:,:,0] <= 35) & (badge[:,:,1] >= 45) & (badge[:,:,2] >= 95)
        has_rank_cue = ("点击" in text) or any(anchor in caption for anchor in ("第", "名"))
        if has_rank_cue and dark_backdrop >= .25 and (float(silver.mean()) >= .30 or float(bronze.mean()) >= .28):
            return int(width*.5), int(height*.83)
        return None

    @staticmethod
    def _compact_gold_result_layout(perception: dict[str, Any], img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if str(perception.get("screen")) != "portrait_ui" or width > height:
            return False
        if classifier.RaceRoutePlanner._bottom_center_green_button(perception, img, min_y_ratio=0.72) is not None:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        rank = hsv[int(height * 0.52):int(height * 0.72), int(width * 0.28):int(width * 0.72)]
        strip = hsv[int(height * 0.80):int(height * 0.855), int(width * 0.04):int(width * 0.96)]
        if not rank.size or not strip.size:
            return False
        gold = float(np.mean((rank[:, :, 0] <= 40) & (rank[:, :, 1] > 80) & (rank[:, :, 2] > 120)))
        dark = float(np.mean(strip[:, :, 2] < 100))
        bright = float(np.mean(strip[:, :, 2] > 180))
        return gold >= 0.28 and dark >= 0.50 and bright <= 0.27

    def _read_compact_result_rank(self, path: Path, img: np.ndarray) -> dict[str, Any] | None:
        # This is an overlay continuation proof, not a race-result ledger receipt.
        # Reuse the existing region reader; construct rec-only PP lazily once.
        if img.shape[:2] != (1280, 720):
            return None
        from core.auto_trainer.race_result_rank_reader import PpOcrV5NumericReader, _parse_regions, _recognize

        try:
            encoded = path.read_bytes()
            source_sha = hashlib.sha256(encoded).hexdigest()
            if not np.array_equal(img, cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)):
                return None
            crop = cv2.resize(img[720:905, 205:505], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            raw = self._fan_shortfall_regions_reader.read_regions(crop)
            regions = _parse_regions(raw)
            if len(regions) != 2 or {r.text.strip() for r in regions} != {"第", "名"}:
                return None
            left = next(r for r in regions if r.text.strip() == "第")
            right = next(r for r in regions if r.text.strip() == "名")
            lx1, ly1, lx2, ly2 = left.bounds
            rx1, ry1, rx2, ry2 = right.bounds
            if not (
                min(left.confidence, right.confidence) >= 0.90
                and 0 <= lx1 < lx2 <= 240 and 360 <= rx1 < rx2 <= 600
                and 0 <= ly1 < ly2 <= 370 and 0 <= ry1 < ry2 <= 370
                and 100 <= ly2 - ly1 <= 220 and 100 <= ry2 - ry1 <= 220
                and min(ly2, ry2) - max(ly1, ry1) >= 0.70 * min(ly2 - ly1, ry2 - ry1)
            ):
                return None
            # Full space between both real anchors, not a one-digit crop.
            x1 = int(np.floor(lx2 / 2 + 205)) - 8
            x2 = int(np.ceil(rx1 / 2 + 205)) + 8
            if not 30 <= x2 - x1 <= 160:
                return None
            if getattr(self, "_compact_rank_engine", None) is None:
                self._compact_rank_engine = PpOcrV5NumericReader._build_gain_engine()
            text, score = _recognize(self._compact_rank_engine, img[720:905, x1:x2].copy())
            if score < 0.90 or re.fullmatch(r"[1-9][0-9]*", text.strip()) is None:
                return None
            if hashlib.sha256(path.read_bytes()).hexdigest() != source_sha:
                return None
            return {"source": "compact_gold_overlay.local_rank", "source_image_sha256": source_sha,
                    "rank": int(text.strip()), "rank_text": text, "rank_confidence": score,
                    "confidence": min(left.confidence, right.confidence, score),
                    "region_roi": [205, 720, 505, 905], "region_scale": 2, "raw_regions": raw,
                    "rank_roi": [x1, 720, x2, 905]}
        except Exception:
            return None
