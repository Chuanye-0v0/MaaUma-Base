"""Race day entry, race list selection, fan shortfall, and confirmation handlers."""
from __future__ import annotations

import hashlib
import re
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from core.frame_io import read_image_with_retry
from core.auto_trainer.action_table import ActionTable
from core.auto_trainer.career_goal_perception import is_goal_achievement_title
from core.auto_trainer.larc_pages import (
    LARC_SYSTEM_GOAL_IDS,
    annotate_larc_race_page,
    larc_race_transition_kind,
    plan_larc_explanation,
)
from core.auto_trainer.frame_safety import FormalActionSafetyGate
from core.auto_trainer.runtime_control import reobserving_step, controlled_sleep
from core.auto_trainer.race_clock_retry import _ordinary_result_blocked, retry_prompt_visible
from core.auto_trainer.route_handoff import handoff, is_route_handoff
from .._compat import (
    FrameSafetyAnalyzer,
    LocalRapidOCRScreenTextReader,
    Perception,
    RaceRouteExecutor,
    RaceRoutePlanner,
    SafeAdvancePlanner,
    TrainingMenuPrechecker,
    _current_clock_retry,
    analyze_screen_text,
    classify_landscape_race_screen,
    fuse_perception_with_text,
    match_main_menu_named_goal,
    rr_attr,
)
from ..models import (
    RACE_ENTRY_POST_OBSERVATION_RETRIES,
    RACE_LIST_GRADE_REOBSERVATION_RETRIES,
    RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS,
    RACE_ROUTE_CONFIRM_TOKEN,
    RACE_SCENE_WAIT_REASONS,
    RESULT_TRANSITION_RECAPTURE_DELAY_SECONDS,
    RESULT_TRANSITION_RECAPTURE_LIMIT,
    SUPPORTED_RACE_ROUTE_SCREEN_SIZES,
    RaceRoutePolicy,
    RaceRouteSession,
    _RACE_ACCOUNT_CONFLICT_TEXT,
    is_race_scene_wait_result,
    larc_exchange_entry_released,
)

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.racing.handlers.entry_and_list_parts import (
    race_cards as _race_cards,
    shortfall_cards as _shortfall_cards,
    fan_goal as _fan_goal,
)

_hooks = _ModuleHooks(globals())


class EntryAndListHandlerMixin:
    """Race list badge, fan goal shortfall, WBC/GUR, and confirmation handlers."""

    def _race_day_main_menu_decision(
        self,
        img: np.ndarray,
        policy: RaceRoutePolicy,
        evidence: dict[str, Any],
        *,
        scenario_final: bool = False,
    ) -> dict[str, Any]:
        if not policy.allow_enter_race:
            return self._stop("race_day:enter_not_allowed", evidence=evidence)
        height, width = img.shape[:2]
        decision = self._configured_decision(
            "race_day_main_menu",
            img,
            evidence,
        ) or self._tap(
            "enter_race_from_race_day",
            "race_day_main_menu",
            "race_day.practice",
            # The red strip above the card is a label, not the hit target.
            # Keep the tap in the center of the lower race card across the
            # reference 720x1280 portrait layout.
            (int(width * 0.50), int(height * 0.85)),
            evidence,
        )
        decision["post_tap_confirmation"] = "race_day_entry_race_list"
        if scenario_final:
            decision["scenario_final_verification"] = {
                "source": "grand_masters_final_race_day",
                "scenario": "grand_masters",
                "cup": "glory_goddess",
                "single_use": True,
            }
        elif policy.allow_locked_race_entry is True:
            image_path = Path(str(evidence.get("image", "")))
            if image_path.is_file():
                decision["locked_target_verification"] = {
                    "source": "race_day_main_menu.locked_target",
                    "action_id": "race_day.practice",
                    "source_image_sha256": hashlib.sha256(
                        image_path.read_bytes()
                    ).hexdigest(),
                    "single_use": True,
                }
                title = "".join(str(evidence.get("screen_text", {}).get("normalized_text", "")).split())
                if policy.scenario == "larc" and "代表交流赛" in title:
                    decision["locked_target_verification"]["race_kind"] = "larc_exchange"
        return decision

    @staticmethod
    def _looks_like_race_day_main_menu_action_layout(img: np.ndarray) -> bool:
        return _race_cards._looks_like_race_day_main_menu_action_layout(_hooks, img)

    @staticmethod
    def _selected_race_card_evidence(img: np.ndarray) -> dict[str, Any] | None:
        """Classify the grade badge on the currently selected race card only."""
        return _race_cards._selected_race_card_evidence(_hooks, img)

    @staticmethod
    def _looks_like_race_list_postcondition(img: np.ndarray, visible_text: str | None = None) -> bool:
        """Identify the list only; its colors/grade cannot authorize entry.

        This is the destination of an already-authorized navigation, also used
        by read-only inspection. Race selection and entry keep their separate
        target, eligibility, enabled-button and confirmation checks.
        """
        return _race_cards._looks_like_race_list_postcondition(_hooks, img, visible_text)

    @staticmethod
    def _visible_g1_race_candidate(img: np.ndarray) -> dict[str, Any] | None:
        """Return a unique visible G1 row badge without authorizing race entry."""
        return _race_cards._visible_g1_race_candidate(_hooks, img)

    @staticmethod
    def _race_list_viewport_sha256(img: np.ndarray) -> str:
        return _race_cards._race_list_viewport_sha256(_hooks, img)

    def _fan_goal_shortfall_candidate_evidence(
        self,
        img: np.ndarray,
        selected_race: dict[str, Any] | None,
    ) -> tuple[bool, dict[str, Any] | None]:
        """Return one card candidate from the ordinary fan-shortfall list.

        This is intentionally separate from the old, game-rendered 3000-fan
        recommendation card.  The page header first opts into the narrow path;
        all candidate facts then come from one positioned local OCR pass.
        """
        return _shortfall_cards._fan_goal_shortfall_candidate_evidence(_hooks, self, img, selected_race)

    @staticmethod
    def _fan_shortfall_card_grade(hsv: np.ndarray, row_top: float) -> str:
        return _shortfall_cards._fan_shortfall_card_grade(_hooks, hsv, row_top)

    @staticmethod
    def _surface_star_icon_evidence(
        img: np.ndarray,
        star_box: tuple[int, int, int, int],
    ) -> dict[str, Any] | None:
        """Verify only a low-confidence first-card ``★草地`` icon."""
        return _shortfall_cards._surface_star_icon_evidence(_hooks, img, star_box)

    def _fan_goal_recommended_race_evidence(
        self,
        evidence: dict[str, Any],
        img: np.ndarray,
    ) -> dict[str, Any] | None:
        return _fan_goal._fan_goal_recommended_race_evidence(_hooks, self, evidence, img)

    @staticmethod
    def _positive_rewards(text: str) -> list[int]:
        return _fan_goal._positive_rewards(_hooks, text)

    @staticmethod
    def _localized_fan_goal_texts(img: np.ndarray) -> tuple[str, str]:
        return _fan_goal._localized_fan_goal_texts(_hooks, img)

    @staticmethod
    def _has_pending_target_race(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> bool:
        verification = session.target_race_verification() if session is not None else None
        locked_verification = (
            session.locked_target_race_verification()
            if session is not None
            else None
        )
        if verification is not None and locked_verification is not None:
            evidence["ambiguous_target_race_verification"] = True
            return False
        if verification is None:
            verification = locked_verification
        if verification is None:
            return False
        evidence["prior_target_race_verification"] = verification
        return True

    @staticmethod
    def _pending_scenario_final_race(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        verification = (
            session.scenario_final_race_verification()
            if session is not None
            else None
        )
        if verification is not None:
            evidence["prior_scenario_final_verification"] = verification
        return verification

    @staticmethod
    def _pending_fan_goal_recommendation(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        verification = (
            session.fan_goal_recommendation_verification()
            if session is not None
            else None
        )
        if verification is not None:
            evidence["prior_fan_goal_recommendation_verification"] = verification
        return verification

    @staticmethod
    def _pending_fan_goal_shortfall_selected(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        verification = (
            session.fan_goal_shortfall_selected_verification()
            if session is not None
            else None
        )
        if verification is not None:
            evidence["prior_fan_goal_shortfall_selected_verification"] = verification
        return verification

    def _fan_goal_shortfall_confirmation(
        self,
        evidence: dict[str, Any],
        pending: dict[str, Any] | None,
        img: np.ndarray | None,
    ) -> dict[str, Any] | None:
        return _fan_goal._fan_goal_shortfall_confirmation(_hooks, self, evidence, pending, img)

    @staticmethod
    def _pending_wbc_hub_race(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        verification = (
            session.wbc_hub_race_verification()
            if session is not None
            else None
        )
        if verification is not None:
            evidence["prior_wbc_hub_verification"] = verification
        return verification

    @staticmethod
    def _pending_gur_race(
        session: RaceRouteSession | None,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        verification = (
            session.gur_race_verification()
            if session is not None
            else None
        )
        if verification is not None:
            evidence["prior_gur_race_verification"] = verification
        return verification

    @staticmethod
    def _wbc_race_confirmation(
        evidence: dict[str, Any],
        img: np.ndarray | None = None,
    ) -> dict[str, Any] | None:
        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return None
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        upper = normalized.upper()
        participation_prompt = (
            "是否参加比赛" in normalized
            or "参加比赛" in normalized
            or "瑕佸弬鍔犳瘮璧涘悧" in normalized
        )
        if "WBC" not in upper:
            return None
        if participation_prompt:
            return {
                "source": "race_detail_confirm.wbc_structured_text",
                "scenario": "grand_masters",
            }
        perception = evidence.get("perception")
        if (
            img is None
            or not isinstance(perception, dict)
            or perception.get("screen") != "race_detail_confirm"
            or "MILE" not in upper
            or not SafeAdvancePlanner._looks_like_unreadable_resource_modal(img)
        ):
            return None
        return {
            "source": "race_detail_confirm.wbc_bound_visual",
            "scenario": "grand_masters",
        }

    @staticmethod
    def _race_confirm_cancel_point(
        evidence: dict[str, Any],
        img: np.ndarray,
    ) -> tuple[int, int]:
        height, width = img.shape[:2]
        perception = evidence.get("perception")
        if isinstance(perception, dict):
            modal_buttons: list[tuple[float, int]] = []
            for button in perception.get("buttons", []):
                cx, cy = button.get("center", [0, 0])
                if not (width * 0.45 <= cx <= width * 0.93):
                    continue
                if not (height * 0.58 <= cy < height * 0.84):
                    continue
                modal_buttons.append((float(button.get("area", 0)), int(cy)))
            if modal_buttons:
                _, confirm_y = max(modal_buttons)
                return int(width * 0.28), confirm_y
        screen_text = evidence.get("screen_text")
        normalized = (
            str(screen_text.get("normalized_text", ""))
            if isinstance(screen_text, dict)
            else ""
        )
        compact_upper = "".join(normalized.upper().split())
        bottom_modal_action = (
            "WBC" in compact_upper
            or "GROWUP" in compact_upper
            or ("海外比赛难关" in compact_upper and "已攻克的难关" in compact_upper)
        )
        y_ratio = 0.922 if bottom_modal_action else 0.72
        return int(width * 0.28), int(height * y_ratio)

    @staticmethod
    def _grand_masters_final_selected_list(evidence: dict[str, Any], img: np.ndarray) -> dict[str, Any] | None:
        if img.shape[:2] != (1280, 720):
            return None
        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return None
        lines = {"".join(line.split()) for line in str(screen_text.get("normalized_text", "")).splitlines()}
        if not {"赛事一览", "比赛日", "目标", "特殊", "荣耀女神杯举办中",
                "荣耀女神杯中获得第1名", "参赛"}.issubset(lines):
            return None
        selected = RaceRoutePlanner._selected_race_card_evidence(img)
        if selected is None or selected.get("grade") != "OPEN":
            return None
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        green = ((hsv[:, :, 0] >= 38) & (hsv[:, :, 0] <= 92)
                 & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 80))
        # Existing selected-card corner regions and threshold, not another card's badge.
        corners = [float(np.mean(green[int(1280*y0):int(1280*y1), int(720*x0):int(720*x1)]))
                   for x0, x1, y0, y1 in ((.014, .090, .539, .590), (.903, .993, .539, .590),
                                         (.014, .090, .637, .680), (.903, .993, .637, .680))]
        if any(value <= .07 for value in corners):
            return None
        return {"source": "grand_masters_final.selected_special_card", "scenario": "grand_masters",
                "cup": "glory_goddess",
                "selected_corner_green": corners}

    @staticmethod
    def _grand_masters_final_confirmation(
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        screen_text = evidence.get("screen_text")
        if not isinstance(screen_text, dict):
            return None
        normalized = "".join(str(screen_text.get("normalized_text", "")).split())
        upper = normalized.upper()
        participant_evidence = (
            "满员16人" in normalized
            or ("1800" in normalized and "米" in normalized)
        )
        legacy_final = (
            "GRAND" in upper
            and "MASTERS" in upper
            and participant_evidence
            and "要参加比赛吗" in normalized
        )
        mile_final = (
            "GRAND" in upper
            and "ASTERS" in upper
            and "MILE" in upper
            and "要参加比赛吗" in normalized
        )
        if not (legacy_final or mile_final):
            return None
        return {
            "source": "race_detail_confirm.structured_text",
            "scenario": "grand_masters",
            "participant_count": 18 if mile_final else 16,
        }

    @staticmethod
    def _target_race_confirm_tap(
        state: str,
        button: tuple[int, int],
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        decision = RaceRoutePlanner._tap(
            "confirm_race_entry",
            state,
            "race_confirm.primary",
            button,
            evidence,
        )
        decision["consume_target_race_verification"] = True
        return decision
