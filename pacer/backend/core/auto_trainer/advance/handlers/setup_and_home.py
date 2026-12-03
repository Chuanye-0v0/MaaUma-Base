"""Global home, title screen, login rewards, and career setup handlers."""
from __future__ import annotations
from core.auto_trainer.runtime_control import reobserving_step, controlled_sleep

import hashlib
import inspect
import json
import math
import re
import copy
import tempfile
import time
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping

import cv2
import numpy as np

from core.frame_io import read_image_with_retry
from core.auto_trainer.action_table import ActionTable
from core.auto_trainer.career_start_perception import CareerStartPerceptor
from core.auto_trainer.global_home_layout import is_global_home, global_home_portal_point
from core.auto_trainer.career_goal_perception import (
    CareerGoalPerceptionError,
    career_goal_observation_to_dict,
    is_goal_achievement_title,
    match_main_menu_count_goal,
    match_main_menu_named_goal,
)
from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
    build_count_goal_completion_receipt,
    build_named_goal_completion_receipt,
)
from core.auto_trainer.main_menu_state_provider import TARGET_IDS, _CALENDAR_REGION_READER
from core.auto_trainer.larc_pages import (
    LARC_SYSTEM_GOAL_IDS,
    annotate_larc_page,
    plan_larc_explanation,
    plan_larc_ss_entry,
    plan_larc_ss_preview,
)
from core.auto_trainer.larc_race_day_context import read_larc_race_day_context
from core.auto_trainer.larc_adaptation import (
    LarcAdaptationSession,
    plan_larc_adaptation,
    plan_larc_adaptation_entry,
    plan_larc_adaptation_return,
)
from core.auto_trainer.career_start_route import _post_binding_valid
from core.auto_trainer.event_options import (
    event_option_rows_ready,
    single_story_event_option_point,
    is_carrot_event_narrative,
)
from core.auto_trainer.career_result_layouts import (
    diagonal_goal_band,
    exchange_history_continue_point,
)
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence
from core.auto_trainer.frame_safety import FormalActionSafetyGate
from core.auto_trainer.screen_graph import ScreenGraph, classify_landscape_race_screen
from core.auto_trainer.skip_session import RunSkipSession, SkipSessionError, SkipSessionState
from core.auto_trainer.route_transition_session import (
    POST_ACTION_ROUTE_SUCCESSORS,
    RouteTransitionError,
    RouteTransitionSession,
    RouteTransitionStatus,
)
from core.auto_trainer.route_handoff import handoff, is_route_handoff
from core.auto_trainer.safe_advance_transition import (
    SafeAdvanceRoutePolicy,
    action_allowed_from_state,
    expected_next_states_for_decision,
    is_global_route_interrupt,
    observed_route_state,
)
from core.auto_trainer.skill_handoff import (
    SkillAcquisitionHandoffSafetyError,
    SkillHandoffResumeAuthorization,
    SkillHandoffSession,
    validate_resume_authorization,
    validate_resume_session,
)
from core.coordinates import CoordinateConfig, CoordinateScaler
from core.grand_masters_overlay import detect_grand_masters_crystal_reward_overlay
from core.main_menu_state import HIGH_CONFIDENCE
from core.training_menu_precheck import TrainingMenuPrecheckResult
from .._compat import (
    FrameSafetyAnalyzer,
    Perception,
    RaceRoutePlanner,
    SafeAdvanceExecutor,
    SafeAdvancePlanner,
    SpeedTogglePlanner,
    TesseractTsvTokenReader,
    TrainingMenuPrechecker,
    analyze_main_menu_state,
    analyze_screen_text,
    detect_event_option_layout,
    fuse_perception_with_text,
    inspect_skill_acquisition_page,
    is_larc_race_day,
    perceive_goal_page,
    rating_continue_point,
    sa_attr,
)
from ..constants import (
    ADVANCE_CONFIRM_TOKEN,
    DIALOGUE_NEXT_POINT,
    LONG_SETTLE_REASONS,
    POST_WAIT_FREEZE_DIFF_HISTORY_LIMIT,
    POST_WAIT_FREEZE_MAX_FRAME_DIFF,
    POST_WAIT_FREEZE_POLL_SECONDS,
    POST_WAIT_FREEZE_STABLE_FRAMES,
    POST_WAIT_FREEZE_TIMEOUT_SECONDS,
    POST_WAIT_TRAINING_HUD_REFERENCE_SIZE,
    POST_WAIT_TRAINING_HUD_STABILITY_ROIS,
    RECRUIT_HOME_NAV_REFERENCE_PATH,
    RECRUIT_HOME_NAV_REFERENCE_SHA256,
    SPECIAL_PAGE_WAIT_DEFAULT_LIMIT,
    SPECIAL_PAGE_WAIT_MAX_LIMIT,
    SPECIAL_PAGE_WAIT_REASONS,
    START_TRAINING_SETTLE_SECONDS,
    SUPPORTED_ADVANCE_SCREEN_SIZES,
    WISDOM_FRAGMENT_DIALOG_ANCHORS,
    WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH,
    WISDOM_FRAGMENT_DIALOG_ROI,
    WISDOM_FRAGMENT_DIALOG_SOURCE_PATH,
    WISDOM_FRAGMENT_DIALOG_SOURCE_SHA256,
    WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH,
    WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256,
    SpecialPageWaitBudget,
    WisdomFragmentDialogResult,
    WisdomFragmentDialogState,
    _GLOBAL_HOME_PASSIVE_RESOURCE_TERMS,
    _OPTIONAL_NAVIGATION_PAIRS,
    _UNBOUND_GOAL_SUMMARY_ACTION_IDS,
    _UNBOUND_GOAL_SUMMARY_ACTION_PAIRS,
    _WisdomFragmentTemplateLoad,
    _career_end_skill_points_from_visible_text,
    _unused_skill_points_from_visible_text,
    post_wait_navigation_reobserve,
)

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from . import setup_and_home_trainees as _trainees
from . import setup_and_home_support_deck as _support_deck
from . import setup_and_home_title as _title
from . import setup_and_home_login_rewards as _login_rewards
from . import setup_and_home_overlays as _overlays

# Resolve dependencies from this facade on every call, including during patched replays.
_hooks = _ModuleHooks(globals())


_ACCOUNT_LOGIN_CONFLICT_TERMS = (
    "连接冲突",
    "已在其他设备登录",
    "其他设备登录",
    "其他终端登录",
    "别的设备登录",
    "别处登录",
    "账号在其他",
    "账户在其他",
)


def is_account_login_conflict_text(text: str | None) -> bool:
    """Return True when OCR text indicates multi-device/account login conflict."""
    compact = "".join(str(text or "").split())
    return any(term in compact for term in _ACCOUNT_LOGIN_CONFLICT_TERMS)


class SetupAndHomeHandlerMixin:
    """Global home, title start, announcements, and trainee/deck setup handlers."""
    _is_account_login_conflict_text = staticmethod(is_account_login_conflict_text)

    @staticmethod
    def is_post_career_global_home(img: np.ndarray | None) -> bool:
        """Confirm the unobscured home, shared with entry and settlement."""
        return is_global_home(img)

    @staticmethod
    def _recruit_return_home_point(
        image_path: Path,
        img: np.ndarray,
        screen_text: dict[str, Any],
    ) -> tuple[int, int] | None:
        height, width = img.shape[:2]
        if (width, height) != (720, 1280):
            return None
        if set(screen_text.get("resource_terms", ())) != {"招募"}:
            return None
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        if not all(
            phrase in normalized
            for phrase in (
                "招募1次",
                "招募10次",
            )
        ):
            return None
        try:
            tokens = tuple(TesseractTsvTokenReader().read(image_path.read_bytes()))
        except Exception:
            return None
        joined_tokens = "".join(token.text for token in tokens)
        if not all(
            phrase in joined_tokens
            for phrase in ("今日仍余招募机会", "招募10次")
        ):
            return None
        nav_terms_complete = all(
            term in {token.text for token in tokens}
            for term in ("强化", "剧情", "赛事")
        )
        home_tokens = [token for token in tokens if token.text == "主页"]
        if len(home_tokens) > 1:
            return None
        if not home_tokens:
            if not SafeAdvancePlanner._frozen_recruit_home_nav_matches(img):
                return None
            return (360, 1250)
        if not nav_terms_complete:
            return None
        if home_tokens[0].bbox is None:
            return None
        x, y, box_width, box_height = home_tokens[0].bbox
        if not (
            box_width > 0
            and box_height > 0
            and 320 <= x
            and 1180 <= y
            and x + box_width <= 410
            and y + box_height <= 1275
        ):
            return None
        center = (x + box_width // 2, y + box_height // 2)
        if not (330 <= center[0] <= 390 and 1230 <= center[1] <= 1270):
            return None
        return center

    @staticmethod
    def _frozen_recruit_home_nav_matches(img: np.ndarray) -> bool:
        path = sa_attr('RECRUIT_HOME_NAV_REFERENCE_PATH', RECRUIT_HOME_NAV_REFERENCE_PATH)
        try:
            payload = path.read_bytes()
        except OSError:
            return False
        if hashlib.sha256(payload).hexdigest() != sa_attr('RECRUIT_HOME_NAV_REFERENCE_SHA256', RECRUIT_HOME_NAV_REFERENCE_SHA256):
            return False
        reference = cv2.imdecode(
            np.frombuffer(payload, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )
        if reference is None or reference.shape != img.shape:
            return False

        def similarity(box: tuple[int, int, int, int]) -> tuple[float, float]:
            x0, y0, x1, y1 = box
            current_roi = img[y0:y1, x0:x1]
            reference_roi = reference[y0:y1, x0:x1]
            expected_shape = (y1 - y0, x1 - x0, 3)
            if (
                current_roi.shape != expected_shape
                or reference_roi.shape != expected_shape
            ):
                return (-1.0, 0.0)
            correlation = float(
                cv2.matchTemplate(
                    cv2.cvtColor(current_roi, cv2.COLOR_BGR2GRAY),
                    cv2.cvtColor(reference_roi, cv2.COLOR_BGR2GRAY),
                    cv2.TM_CCOEFF_NORMED,
                )[0, 0]
            )
            exact_ratio = float(
                np.mean(np.all(current_roi == reference_roi, axis=2))
            )
            return correlation, exact_ratio

        home = similarity((285, 1195, 435, 1270))
        if not (home[0] >= 0.99 and home[1] >= 0.90):
            return False

        recruit_roi = img[1195:1270, 580:710]
        recruit_hsv = cv2.cvtColor(recruit_roi, cv2.COLOR_BGR2HSV)
        recruit_selected_ratio = float(
            np.mean(
                (recruit_hsv[:, :, 0] >= 140)
                & (recruit_hsv[:, :, 0] <= 175)
                & (recruit_hsv[:, :, 1] >= 100)
                & (recruit_hsv[:, :, 2] >= 120)
            )
        )
        if not (0.25 <= recruit_selected_ratio <= 0.38):
            return False

        story = similarity((140, 1195, 285, 1270))
        race = similarity((435, 1195, 580, 1270))
        aggregate = similarity((140, 1195, 580, 1270))
        secondary_matches = sum(
            (
                story[0] >= 0.93 and story[1] >= 0.85,
                race[0] >= 0.93 and race[1] >= 0.90,
                aggregate[0] >= 0.93 and aggregate[1] >= 0.90,
            )
        )
        return secondary_matches >= 2

    @staticmethod
    def _trainee_select_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _trainees._trainee_select_continue_button(_hooks, perception, img)

    @staticmethod
    def _inheritance_select_continue_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _trainees._inheritance_select_continue_button(_hooks, perception, img)

    @staticmethod
    def _looks_like_partial_inheritance_select_page(img: np.ndarray) -> bool:
        return _trainees._looks_like_partial_inheritance_select_page(_hooks, img)

    @staticmethod
    def _inheritance_auto_select_button(img: np.ndarray) -> tuple[int, int] | None:
        return _trainees._inheritance_auto_select_button(_hooks, img)

    @staticmethod
    def _empty_inheritance_slot_score(region: np.ndarray) -> float:
        return _trainees._empty_inheritance_slot_score(_hooks, region)

    @staticmethod
    def _friend_support_first_card_button(img: np.ndarray) -> tuple[int, int] | None:
        return _support_deck._friend_support_first_card_button(_hooks, img)

    @staticmethod
    def _support_deck_empty_friend_slot_button(img: np.ndarray) -> tuple[int, int] | None:
        return _support_deck._support_deck_empty_friend_slot_button(_hooks, img)

    @staticmethod
    def _support_deck_start_confirm_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _support_deck._support_deck_start_confirm_button(_hooks, perception, img)

    @staticmethod
    def _looks_like_support_deck_page(img: np.ndarray) -> bool:
        return _support_deck._looks_like_support_deck_page(_hooks, img)

    @staticmethod
    def _looks_like_scenario_select_page(img: np.ndarray) -> bool:
        return _support_deck._looks_like_scenario_select_page(_hooks, img)

    @staticmethod
    def _title_start_point(img: np.ndarray) -> tuple[int, int] | None:
        return _title._title_start_point(_hooks, img)

    @staticmethod
    def _cn_title_start_point(img: np.ndarray) -> tuple[int, int] | None:
        return _title._cn_title_start_point(_hooks, img)

    @staticmethod
    def _current_cn_title_start_point(img: np.ndarray) -> tuple[int, int] | None:
        return _title._current_cn_title_start_point(_hooks, img)

    @staticmethod
    def _looks_like_startup_progress(img: np.ndarray) -> bool:
        return _title._looks_like_startup_progress(_hooks, img)

    @staticmethod
    def _has_received_login_reward_text(text: str) -> bool:
        return _login_rewards._has_received_login_reward_text(_hooks, text)

    @staticmethod
    def _received_login_reward_skip_point(
        img: np.ndarray,
        perception: dict[str, Any],
        screen_text: dict[str, Any],
    ) -> tuple[int, int] | None:
        return _login_rewards._received_login_reward_skip_point(_hooks, img, perception, screen_text)

    @staticmethod
    def _training_pass_reset_close_button(
        screen_text: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _login_rewards._training_pass_reset_close_button(_hooks, screen_text, img)

    @staticmethod
    def _pass_renewal_cancel_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        """Locate only the safe white Cancel/Close button on factor/training pass renewal popups."""
        return _login_rewards._pass_renewal_cancel_button(_hooks, screen_text, img)

    @staticmethod
    def _login_walk_reward_continue_point(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _login_rewards._login_walk_reward_continue_point(_hooks, screen_text, img)

    @staticmethod
    def _startup_promo_skip_button(img: np.ndarray) -> tuple[int, int] | None:
        return _overlays._startup_promo_skip_button(_hooks, img)

    @staticmethod
    def _menu_panel_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _overlays._menu_panel_close_button(_hooks, img)

    @staticmethod
    def _announcement_close_button(img: np.ndarray) -> tuple[int, int] | None:
        return _overlays._announcement_close_button(_hooks, img)

    @staticmethod
    def _trainee_detail_close_button(
        screen_text: dict[str, Any] | None,
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return _overlays._trainee_detail_close_button(_hooks, screen_text, img)

    @staticmethod
    def _connection_conflict_return_title_button(img: np.ndarray) -> tuple[int, int] | None:
        return _overlays._connection_conflict_return_title_button(_hooks, img)

    @staticmethod
    def _game_home_training_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        return global_home_portal_point(img)

    @staticmethod
    def _continue_training_modal_button(
        perception: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int] | None:
        if perception.get("screen") != "game_home":
            return None
        height, width = img.shape[:2]
        if width > height:
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        header = hsv[int(height * 0.23) : int(height * 0.31), int(width * 0.01) : int(width * 0.99)]
        body = hsv[int(height * 0.31) : int(height * 0.78), int(width * 0.01) : int(width * 0.99)]
        if header.size == 0 or body.size == 0:
            return None
        header_green = np.mean(
            (header[:, :, 0] >= 38)
            & (header[:, :, 0] <= 92)
            & (header[:, :, 1] > 70)
            & (header[:, :, 2] > 80)
        )
        body_graywhite = np.mean((body[:, :, 1] < 90) & (body[:, :, 2] > 120))
        candidates: list[tuple[float, int, int]] = []
        for button in perception.get("buttons", []):
            cx, cy = button.get("center", [0, 0])
            _x, _y, w, h = button.get("bbox", [0, 0, 0, 0])
            if button.get("kind") != "primary_green":
                continue
            if not (width * 0.45 <= cx <= width * 0.85):
                continue
            if not (height * 0.66 <= cy <= height * 0.76):
                continue
            if not (width * 0.30 <= w <= width * 0.55):
                continue
            if not (height * 0.04 <= h <= height * 0.09):
                continue
            candidates.append((float(button.get("area", 0)), int(cx), int(cy)))
        if header_green > 0.30 and body_graywhite > 0.55 and len(candidates) == 1:
            _area, x, y = candidates[0]
            return x, y
        return None

    @staticmethod
    def _continue_training_modal_text_verified(
        screen_text: dict[str, Any] | None,
    ) -> bool:
        if not isinstance(screen_text, dict):
            return False
        normalized = str(screen_text.get("normalized_text", ""))
        lines = {line.strip() for line in normalized.splitlines() if line.strip()}
        return (
            "继续养成" in normalized
            and "删除数据" in normalized
            and "取消" in lines
            and "继续" in lines
        )
