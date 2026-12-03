"""Race modals, portrait scenes and transitions."""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from . import classifier
from .models import RaceRoutePolicy


class RaceSceneClassifiers:
    @staticmethod
    def _looks_like_race_modal(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        modal = hsv[int(height * 0.25) : int(height * 0.88), int(width * 0.02) : int(width * 0.98)]
        if modal.size == 0:
            return False
        header = hsv[int(height * 0.22) : int(height * 0.30), int(width * 0.02) : int(width * 0.98)]
        confirm_zone = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.50) : int(width * 0.95)]
        cancel_zone = hsv[int(height * 0.66) : int(height * 0.78), int(width * 0.05) : int(width * 0.50)]
        green = np.mean(
            (modal[:, :, 0] >= 38)
            & (modal[:, :, 0] <= 92)
            & (modal[:, :, 1] > 70)
            & (modal[:, :, 2] > 80)
        )
        white = np.mean((modal[:, :, 1] < 60) & (modal[:, :, 2] > 175))
        header_green = np.mean(
            (header[:, :, 0] >= 38)
            & (header[:, :, 0] <= 92)
            & (header[:, :, 1] > 70)
            & (header[:, :, 2] > 80)
        )
        confirm_green = np.mean(
            (confirm_zone[:, :, 0] >= 38)
            & (confirm_zone[:, :, 0] <= 92)
            & (confirm_zone[:, :, 1] > 70)
            & (confirm_zone[:, :, 2] > 80)
        )
        cancel_white = np.mean((cancel_zone[:, :, 1] < 60) & (cancel_zone[:, :, 2] > 175))
        old_layout = (
            green > 0.06
            and white > 0.22
            and header_green > 0.35
            and confirm_green > 0.25
            and cancel_white > 0.65
        )
        if old_layout:
            return True

        top_header = hsv[int(height * 0.02) : int(height * 0.08), int(width * 0.02) : int(width * 0.98)]
        large_panel = hsv[int(height * 0.08) : int(height * 0.98), int(width * 0.02) : int(width * 0.98)]
        bottom_confirm = hsv[int(height * 0.88) : int(height * 0.96), int(width * 0.50) : int(width * 0.95)]
        bottom_cancel = hsv[int(height * 0.88) : int(height * 0.96), int(width * 0.05) : int(width * 0.50)]
        if (
            top_header.size == 0
            or large_panel.size == 0
            or bottom_confirm.size == 0
            or bottom_cancel.size == 0
        ):
            return False
        top_header_green = np.mean(
            (top_header[:, :, 0] >= 38)
            & (top_header[:, :, 0] <= 92)
            & (top_header[:, :, 1] > 70)
            & (top_header[:, :, 2] > 80)
        )
        panel_white = np.mean((large_panel[:, :, 1] < 60) & (large_panel[:, :, 2] > 175))
        bottom_confirm_green = np.mean(
            (bottom_confirm[:, :, 0] >= 38)
            & (bottom_confirm[:, :, 0] <= 92)
            & (bottom_confirm[:, :, 1] > 70)
            & (bottom_confirm[:, :, 2] > 80)
        )
        bottom_cancel_white = np.mean((bottom_cancel[:, :, 1] < 60) & (bottom_cancel[:, :, 2] > 175))
        return bool(
            top_header_green > 0.55
            and panel_white > 0.50
            and bottom_confirm_green > 0.35
            and bottom_cancel_white > 0.70
        )

    @staticmethod
    def _looks_like_race_playback_modal(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        header = hsv[int(height * 0.295) : int(height * 0.345), int(width * 0.01) : int(width * 0.99)]
        song_section = hsv[int(height * 0.36) : int(height * 0.51), int(width * 0.02) : int(width * 0.98)]
        settings = hsv[int(height * 0.51) : int(height * 0.65), int(width * 0.02) : int(width * 0.98)]
        confirm_zone = hsv[int(height * 0.62) : int(height * 0.70), int(width * 0.50) : int(width * 0.95)]
        cancel_zone = hsv[int(height * 0.62) : int(height * 0.70), int(width * 0.05) : int(width * 0.50)]
        if (
            header.size == 0
            or song_section.size == 0
            or settings.size == 0
            or confirm_zone.size == 0
            or cancel_zone.size == 0
        ):
            return False
        header_green = np.mean(
            (header[:, :, 0] >= 38)
            & (header[:, :, 0] <= 92)
            & (header[:, :, 1] > 70)
            & (header[:, :, 2] > 80)
        )
        song_white = np.mean((song_section[:, :, 1] < 60) & (song_section[:, :, 2] > 175))
        settings_white = np.mean((settings[:, :, 1] < 60) & (settings[:, :, 2] > 175))
        confirm_green = np.mean(
            (confirm_zone[:, :, 0] >= 38)
            & (confirm_zone[:, :, 0] <= 92)
            & (confirm_zone[:, :, 1] > 70)
            & (confirm_zone[:, :, 2] > 80)
        )
        cancel_white = np.mean((cancel_zone[:, :, 1] < 60) & (cancel_zone[:, :, 2] > 175))
        return bool(
            header_green > 0.70
            and song_white > 0.65
            and settings_white > 0.55
            and confirm_green > 0.45
            and cancel_white > 0.75
        )

    @staticmethod
    def _looks_like_portrait_race_title(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "unknown":
            return False
        if perception.get("buttons"):
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        controls = hsv[int(height * 0.90) : height, int(width * 0.52) : width]
        if controls.size == 0:
            return False
        title = hsv[
            int(height * 0.32) : int(height * 0.62),
            int(width * 0.15) : int(width * 0.85),
        ]
        white = np.mean((controls[:, :, 1] < 60) & (controls[:, :, 2] > 175))
        orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        blue = np.mean(
            (title[:, :, 0] >= 85)
            & (title[:, :, 0] <= 125)
            & (title[:, :, 1] > 45)
            & (title[:, :, 2] > 80)
        )
        return bool(white > 0.08 and orange > 0.01 and blue > 0.12)

    @staticmethod
    def _portrait_race_title_skip_button(img: np.ndarray) -> tuple[int, int]:
        height, width = img.shape[:2]
        return int(width * 0.775), int(height * 0.96)

    @staticmethod
    def _looks_like_portrait_race_intro_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "portrait_ui":
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        lower = hsv[int(height * 0.80) : height, :]
        controls = hsv[int(height * 0.88) : int(height * 0.99), int(width * 0.55) : int(width * 0.99)]
        if lower.size == 0 or controls.size == 0:
            return False
        lower_green = np.mean(
            (lower[:, :, 0] >= 38)
            & (lower[:, :, 0] <= 92)
            & (lower[:, :, 1] > 70)
            & (lower[:, :, 2] > 80)
        )
        controls_white = np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
        controls_orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        return bool(lower_green > 0.45 and controls_white > 0.18 and controls_orange > 0.04)

    @staticmethod
    def _looks_like_portrait_race_scene_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        if classifier.RaceRoutePlanner._looks_like_portrait_race_scene_bottom_controls(perception, img):
            return True
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "portrait_ui":
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        top = hsv[0 : int(height * 0.20), :]
        controls = hsv[int(height * 0.90) : int(height * 0.995), int(width * 0.55) : int(width * 0.99)]
        if top.size == 0 or controls.size == 0:
            return False
        top_saturated = np.mean((top[:, :, 1] > 80) & (top[:, :, 2] > 100))
        controls_white = np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
        controls_orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        controls_green = np.mean(
            (controls[:, :, 0] >= 38)
            & (controls[:, :, 0] <= 92)
            & (controls[:, :, 1] > 70)
            & (controls[:, :, 2] > 80)
        )
        return bool(
            top_saturated < 0.08
            and 0.18 < controls_white < 0.45
            and controls_orange > 0.04
            and controls_green < 0.12
        )

    @staticmethod
    def _looks_like_portrait_race_scene_bottom_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) not in {"portrait_ui", "modal_confirm", "unknown", "bottom_action"}:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        top = hsv[0 : int(height * 0.20), :]
        controls = hsv[int(height * 0.90) : int(height * 0.995), int(width * 0.55) : int(width * 0.99)]
        if top.size == 0 or controls.size == 0:
            return False
        top_saturated = np.mean((top[:, :, 1] > 80) & (top[:, :, 2] > 100))
        top_track_green = np.mean(
            (top[:, :, 0] >= 35)
            & (top[:, :, 0] <= 95)
            & (top[:, :, 1] > 35)
            & (top[:, :, 2] > 40)
        )
        controls_white = np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
        controls_orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        controls_green = np.mean(
            (controls[:, :, 0] >= 38)
            & (controls[:, :, 0] <= 92)
            & (controls[:, :, 1] > 70)
            & (controls[:, :, 2] > 80)
        )
        bottom_action_race_controls = (
            str(perception.get("screen")) == "bottom_action"
            and controls_white > 0.14
            and controls_orange > 0.10
            and controls_green < 0.03
        )
        race_scene_top = top_saturated < 0.08 or top_track_green > 0.45
        return bool(
            (race_scene_top and 0.18 < controls_white < 0.45 and controls_orange > 0.04)
            or (controls_white > 0.22 and controls_orange > 0.18 and controls_green < 0.10)
            or bottom_action_race_controls
        )

    @staticmethod
    def _looks_like_gold_race_transition_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) not in {"event_choice", "unknown", "portrait_ui", "bottom_action"}:
            return False
        if perception.get("buttons"):
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        top_left = hsv[0 : int(height * 0.18), 0 : int(width * 0.25)]
        scan = hsv[int(height * 0.20) : int(height * 0.88), :]
        controls = hsv[int(height * 0.88) : int(height * 0.995), int(width * 0.55) : int(width * 0.99)]
        if top_left.size == 0 or scan.size == 0 or controls.size == 0:
            return False
        top_left_red = np.mean(
            ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
            & (top_left[:, :, 1] > 70)
            & (top_left[:, :, 2] > 100)
        )
        scan_orange = np.mean(
            (scan[:, :, 0] >= 5)
            & (scan[:, :, 0] <= 30)
            & (scan[:, :, 1] > 30)
            & (scan[:, :, 2] > 80)
        )
        scan_white = np.mean((scan[:, :, 1] < 60) & (scan[:, :, 2] > 175))
        scan_green = np.mean(
            (scan[:, :, 0] >= 38)
            & (scan[:, :, 0] <= 92)
            & (scan[:, :, 1] > 70)
            & (scan[:, :, 2] > 80)
        )
        controls_white = np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
        controls_orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        controls_green = np.mean(
            (controls[:, :, 0] >= 38)
            & (controls[:, :, 0] <= 92)
            & (controls[:, :, 1] > 70)
            & (controls[:, :, 2] > 80)
        )
        return bool(
            top_left_red < 0.04
            and scan_orange > 0.82
            and scan_white < 0.04
            and scan_green < 0.03
            and controls_white > 0.16
            and controls_orange > 0.18
            and controls_green < 0.08
        )

    @staticmethod
    def _looks_like_post_race_victory_controls(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) not in {"portrait_ui", "bottom_action", "unknown"}:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        controls = hsv[int(height * 0.90) : int(height * 0.995), int(width * 0.55) : int(width * 0.99)]
        rank_fx = hsv[int(height * 0.45) : int(height * 0.85), 0 : int(width * 0.58)]
        if controls.size == 0 or rank_fx.size == 0:
            return False
        controls_white = np.mean((controls[:, :, 1] < 65) & (controls[:, :, 2] > 170))
        controls_orange = np.mean(
            (controls[:, :, 0] >= 5)
            & (controls[:, :, 0] <= 30)
            & (controls[:, :, 1] > 60)
            & (controls[:, :, 2] > 90)
        )
        controls_green = np.mean(
            (controls[:, :, 0] >= 38)
            & (controls[:, :, 0] <= 92)
            & (controls[:, :, 1] > 70)
            & (controls[:, :, 2] > 80)
        )
        gold_rank = np.mean(
            (rank_fx[:, :, 0] >= 12)
            & (rank_fx[:, :, 0] <= 38)
            & (rank_fx[:, :, 1] > 60)
            & (rank_fx[:, :, 2] > 120)
        )
        return bool(
            controls_white > 0.20
            and controls_orange > 0.10
            and controls_green < 0.14
            and gold_rank > 0.12
        )

    @staticmethod
    def _looks_like_training_story_dialogue(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        dialogue = hsv[
            int(height * 0.70) : int(height * 0.90),
            int(width * 0.02) : int(width * 0.98),
        ]
        bottom = hsv[int(height * 0.88) : height, :]
        top_left = hsv[0 : int(height * 0.20), 0 : int(width * 0.30)]
        if dialogue.size == 0 or bottom.size == 0 or top_left.size == 0:
            return False
        dialogue_white = np.mean(
            (dialogue[:, :, 1] < 65) & (dialogue[:, :, 2] > 170)
        )
        bottom_white = np.mean((bottom[:, :, 1] < 65) & (bottom[:, :, 2] > 170))
        hud_red = np.mean(
            ((top_left[:, :, 0] <= 8) | (top_left[:, :, 0] >= 170))
            & (top_left[:, :, 1] > 70)
            & (top_left[:, :, 2] > 120)
        )
        return bool(dialogue_white > 0.48 and bottom_white < 0.35 and hud_red > 0.08)

    @staticmethod
    def _portrait_race_intro_skip_button(img: np.ndarray) -> tuple[int, int]:
        height, width = img.shape[:2]
        return int(width * 0.77), int(height * 0.94)

    @staticmethod
    def _looks_like_portrait_race_scene(
        perception: dict[str, Any],
        img: np.ndarray,
        policy: RaceRoutePolicy,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        # This detector only returns a wait. Keep the prior authorized
        # live observation without enabling any scene tap or confirmation.
        if not (policy.allow_skip_race_scene or policy._confirmed_live_ordinary_route):
            return False
        screen = str(perception.get("screen"))
        if screen == "unknown" and not perception.get("buttons"):
            return True
        if screen not in {"portrait_ui", "bottom_action", "unknown"}:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        middle = hsv[int(height * 0.18) : int(height * 0.85), :]
        lower = hsv[int(height * 0.65) : int(height * 0.95), :]
        if middle.size == 0 or lower.size == 0:
            return False
        middle_green = np.mean(
            (middle[:, :, 0] >= 35)
            & (middle[:, :, 0] <= 95)
            & (middle[:, :, 1] > 35)
            & (middle[:, :, 2] > 40)
        )
        middle_white = np.mean((middle[:, :, 1] < 65) & (middle[:, :, 2] > 170))
        lower_green = np.mean(
            (lower[:, :, 0] >= 35)
            & (lower[:, :, 0] <= 95)
            & (lower[:, :, 1] > 35)
            & (lower[:, :, 2] > 40)
        )
        lower_white = np.mean((lower[:, :, 1] < 65) & (lower[:, :, 2] > 170))
        return bool(
            middle_green > 0.45
            and middle_white < 0.12
            and lower_green > 0.55
            and lower_white < 0.12
        )

    @staticmethod
    def _looks_like_portrait_race_start(
        perception: dict[str, Any],
        img: np.ndarray,
        policy: RaceRoutePolicy,
    ) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        if str(perception.get("screen")) != "portrait_ui":
            return False
        if not policy.allow_skip_race_scene:
            return False
        if classifier.RaceRoutePlanner._bottom_center_green_region(img, min_y_ratio=0.86) is None:
            return False
        crop = img[int(height * 0.86) : int(height * 0.98), int(width * 0.18) : int(width * 0.82)]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        green = np.mean(
            (hsv[:, :, 0] >= 38)
            & (hsv[:, :, 0] <= 92)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 80)
        )
        bright = np.mean(hsv[:, :, 2] > 170)
        dark = np.mean(hsv[:, :, 2] < 80)
        return bool(green > 0.25 and bright > 0.15 and dark < 0.03)

    @staticmethod
    def _looks_like_blue_white_transition(img: np.ndarray) -> bool:
        return bool(classifier.blue_white_transition_visible(img))

    @staticmethod
    def _looks_like_loading(img: np.ndarray) -> bool:
        height, width = img.shape[:2]
        if width > height:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        white = np.mean((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 210))
        lower = hsv[int(height * 0.70) : height, :]
        saturated_lower = np.mean((lower[:, :, 1] > 80) & (lower[:, :, 2] > 100))
        return bool(white > 0.62 and saturated_lower < 0.08)

    @staticmethod
    def _looks_like_race_detail_loading(img: np.ndarray) -> bool:
        """Recognize the transient race-detail overlay before its result buttons render."""

        height, width = img.shape[:2]
        if (width, height) not in {(720, 1280), (1440, 2560)}:
            return False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        def crop(x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
            return hsv[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)]

        title = crop(0.32, 0.68, 0.02, 0.07)
        tabs = crop(0.50, 0.98, 0.10, 0.15)
        attributes = crop(0.52, 0.98, 0.16, 0.42)
        loading = crop(0.67, 0.88, 0.91, 0.99)
        if any(region.size == 0 for region in (title, tabs, attributes, loading)):
            return False

        def ratio(region: np.ndarray, mask: np.ndarray) -> float:
            return float(np.mean(mask))

        title_white = ratio(title, (title[:, :, 1] < 55) & (title[:, :, 2] > 175))
        title_pink = ratio(
            title,
            (title[:, :, 0] >= 155) & (title[:, :, 0] <= 179) & (title[:, :, 1] > 35) & (title[:, :, 2] > 85),
        )
        tab_gold = ratio(
            tabs,
            (tabs[:, :, 0] >= 15) & (tabs[:, :, 0] <= 45) & (tabs[:, :, 1] > 65) & (tabs[:, :, 2] > 80),
        )
        tab_pink = ratio(
            tabs,
            (tabs[:, :, 0] >= 155) & (tabs[:, :, 0] <= 179) & (tabs[:, :, 1] > 35) & (tabs[:, :, 2] > 85),
        )
        tab_green = ratio(
            tabs,
            (tabs[:, :, 0] >= 35) & (tabs[:, :, 0] <= 90) & (tabs[:, :, 1] > 60) & (tabs[:, :, 2] > 90),
        )
        tab_white = ratio(tabs, (tabs[:, :, 1] < 55) & (tabs[:, :, 2] > 175))
        attributes_dark = ratio(attributes, attributes[:, :, 2] < 105)
        attributes_dark_135 = ratio(attributes, attributes[:, :, 2] < 135)
        attributes_pink = ratio(
            attributes,
            (attributes[:, :, 0] >= 155)
            & (attributes[:, :, 0] <= 179)
            & (attributes[:, :, 1] > 35)
            & (attributes[:, :, 2] > 85),
        )
        loading_background = ratio(
            loading,
            (loading[:, :, 0] >= 45)
            & (loading[:, :, 0] <= 90)
            & (loading[:, :, 1] > 60)
            & (loading[:, :, 2] > 60)
            & (loading[:, :, 2] < 180),
        )
        loading_glyphs = ratio(loading, (loading[:, :, 1] < 55) & (loading[:, :, 2] > 175))
        g1_loading = (
            title_white > 0.45
            and 0.20 < title_pink < 0.45
            and tab_gold > 0.20
            and tab_pink > 0.45
            and attributes_dark > 0.45
            and attributes_pink > 0.45
            and loading_background > 0.65
            and loading_glyphs > 0.06
        )
        debut_loading = (
            tab_green > 0.18
            and tab_white > 0.18
            and attributes_dark_135 > 0.55
            and loading_background > 0.65
            and loading_glyphs > 0.04
            and classifier.RaceClassifierMixin._has_pre_race_commentary_menu_icon(img)
        )
        return bool(g1_loading or debut_loading)

    @staticmethod
    def _looks_like_transition_wipe(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> bool:
        if perception.get('buttons'):
            return False
        return bool(classifier.orange_wipe_visible(img))
