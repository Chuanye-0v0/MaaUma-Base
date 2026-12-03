"""RaceRoutePlanner orchestrator composed from classifier and handler mixins."""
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
from core.auto_trainer.speed_toggle import SpeedTogglePlanner
from core.auto_trainer.transition_wait import (
    TransitionBudget,
    career_comic_loading_visible,
    home_connecting_loading_visible,
    evaluate_gentle_transition_wait,
)
from ._compat import (
    FrameSafetyAnalyzer,
    LocalRapidOCRScreenTextReader,
    Perception,
    SafeAdvancePlanner,
    TrainingMenuPrechecker,
    _current_clock_retry,
    analyze_screen_text,
    classify_landscape_race_screen,
    fuse_perception_with_text,
    match_main_menu_named_goal,
    rr_attr,
)
from .models import (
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
from .classifier import RaceClassifierMixin
from .handlers import (
    ClockRetryHandlerMixin,
    EntryAndListHandlerMixin,
    LarcExpeditionHandlerMixin,
    SceneAndResultHandlerMixin,
)
from .handlers.larc_expedition import _LARC_OVERLAY_EXCLUDED_CAREER_TERMS
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from .stage_frame import RaceFrame as _RaceFrame
from . import stage_expedition as _stage_expedition
from . import stage_preview as _stage_preview
from . import stage_results as _stage_results
from . import stage_race_list as _stage_race_list
from . import stage_scene as _stage_scene

_stage_hooks = _ModuleHooks(globals())


@dataclass
class _RacePlanState:
    early_preview_actions: dict[str, Any] | None = None
    safe_planner: Any = None
    training_check: Any = None
    is_visual_race_list: bool = False
    early_selected_race_card: dict[str, Any] | None = None
    early_race_list_title: bool = False
    early_text_verified_race_list: bool = False


class RaceRoutePlanner(
    RaceClassifierMixin,
    ClockRetryHandlerMixin,
    LarcExpeditionHandlerMixin,
    EntryAndListHandlerMixin,
    SceneAndResultHandlerMixin,
):
    """Plan one guarded race-route action from a screenshot."""

    def __init__(
        self,
        action_table: ActionTable | None = None,
        *,
        fan_goal_text_reader: Callable[[np.ndarray], tuple[str, str]] | None = None,
        count_card_reader: Callable[[Path], dict[str, Any]] | None = None,
    ):
        self.action_table = action_table or ActionTable()
        self.count_card_reader = count_card_reader
        self.fan_goal_text_reader = (
            fan_goal_text_reader or self._localized_fan_goal_texts
        )
        self._fan_shortfall_regions_reader = LocalRapidOCRScreenTextReader()
        self._default_gentle_budget = TransitionBudget()
        self._last_plan_image: np.ndarray | None = None

    def plan(
        self,
        image_path: str | Path,
        *,
        policy: RaceRoutePolicy | None = None,
        session: RaceRouteSession | None = None,
        allow_gentle_transition_wait: bool = False,
        gentle_transition_budget: TransitionBudget | None = None,
    ) -> dict[str, Any]:
        policy = policy or RaceRoutePolicy()
        self._last_plan_image = None
        decision = self._plan(image_path, policy=policy, session=session)
        if allow_gentle_transition_wait or gentle_transition_budget is not None:
            effective_budget = (
                gentle_transition_budget
                if gentle_transition_budget is not None
                else self._default_gentle_budget
            )
            img = (
                self._last_plan_image
                if self._last_plan_image is not None
                else (
                    None
                    if decision.get("reason") == "image_read"
                    else read_image_with_retry(Path(image_path))
                )
            )
            if img is not None:
                decision = evaluate_gentle_transition_wait(
                    decision,
                    img,
                    budget=effective_budget,
                    visible_text=policy.visible_text,
                    owner='race_route',
                )
        if (
            gentle_transition_budget is None
            and (
                decision.get("action") in {"tap", "swipe", "handoff"}
                or decision.get("handoff") is True
                or (
                    decision.get("action") == "stop"
                    and decision.get("reason")
                    in {
                        "ready_main_menu",
                        "ready_training_menu",
                        "ready_larc_ss_preview",
                        "race_day_main_menu",
                        "global_home",
                        "race_inspection_complete",
                    }
                )
            )
        ):
            self._default_gentle_budget.reset()
        self._last_plan_image = None
        self.last_decision = annotate_larc_race_page(decision) if policy.scenario == 'larc' else decision
        return self.last_decision

    @staticmethod
    def _is_career_dialogue_result_bar_text(compact_text: str) -> bool:
        """Return True for career post-race reward dialogue bars without race controls."""
        return (
            "缩短版" in compact_text
            and "记录" in compact_text
            and any(cue in compact_text for cue in ("提升了", "启发等级", "获得了", "体力"))
            and not any(
                excl in compact_text
                for excl in ("赛事一览", "赛事详情", "参赛", "前往赛事", "查看结果", "拍摄", "下一步", "下一页", "关闭")
            )
        )

    def _plan(
        self,
        image_path: str | Path,
        *,
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
    ) -> dict[str, Any]:
        path = Path(image_path)
        img = read_image_with_retry(path)
        self._last_plan_image = img
        if img is None:
            return self._stop("image_read", image_path=str(path))

        perception = Perception().analyze_image(img)
        landscape_kind = classify_landscape_race_screen(img)
        if landscape_kind is not None:
            perception["landscape_race_kind"] = landscape_kind
        screen_text = analyze_screen_text(policy.visible_text) if policy.visible_text is not None else None
        if screen_text is not None:
            perception = fuse_perception_with_text(perception, screen_text)
        screen = str(perception.get("screen", "unknown"))
        # A white costume can resemble a dialogue panel. While a requested
        # result is still pending, require career chrome before giving up
        # ownership; generic page labels alone are not a handoff signal.
        can_handoff_dialogue = True
        if (policy.scenario == "larc" and session is not None
                and (policy.post_entry_only or session.result_transition_pending)):
            from core.auto_trainer.speed_toggle import SpeedTogglePlanner
            text = str((screen_text or {}).get("normalized_text", ""))
            can_handoff_dialogue = (
                (SpeedTogglePlanner._bottom_skip_level(img) in {"off", "single", "double"}
                    and any(term in text for term in ('跳过','记录','主线事件','养成优俊少女事件','协助卡事件')))
                or all(term in text for term in ("还剩", "目标", "体力"))
                or self._is_career_dialogue_result_bar_text("".join(text.split()))
            )
        evidence: dict[str, Any] = {"image": str(path), "perception": perception}
        current_text = "".join(str((screen_text or {}).get("normalized_text", "")).split())
        observed_free_control = (policy.ordinary_observed_control_scope()
            and not policy.clock_retry_unresolved
            and not (session is not None and session.clock_retry_entry_pending)
            and not _ordinary_result_blocked(policy.visible_text)
            and not any(label in current_text for label in ("参赛!", "要参加比赛", "播放设置")))
        result_owner = (policy.post_entry_only or session is not None and session.result_transition_pending)
        state = _RacePlanState()
        for step in (
            lambda: self._plan_stage_larc_clock_and_expedition(
                path=path,
                img=img,
                perception=perception,
                screen_text=screen_text,
                evidence=evidence,
                policy=policy,
                session=session,
                can_handoff_dialogue=can_handoff_dialogue,
                observed_free_control=observed_free_control,
            ),
            lambda: self._plan_stage_preview_home_and_detail_confirm(
                state=state,
                path=path,
                img=img,
                perception=perception,
                screen_text=screen_text,
                screen=screen,
                evidence=evidence,
                current_text=current_text,
                policy=policy,
                session=session,
                observed_free_control=observed_free_control,
                result_owner=result_owner,
            ),
            lambda: self._plan_stage_landscape_and_portrait_results(
                state=state,
                path=path,
                img=img,
                perception=perception,
                landscape_kind=landscape_kind,
                screen_text=screen_text,
                screen=screen,
                evidence=evidence,
                policy=policy,
                session=session,
                can_handoff_dialogue=can_handoff_dialogue,
                observed_free_control=observed_free_control,
                result_owner=result_owner,
            ),
            lambda: self._plan_stage_race_list_and_modals(
                state=state,
                path=path,
                img=img,
                perception=perception,
                screen_text=screen_text,
                screen=screen,
                evidence=evidence,
                current_text=current_text,
                policy=policy,
                session=session,
                observed_free_control=observed_free_control,
                result_owner=result_owner,
            ),
        ):
            res = step()
            if res is not None:
                return res
        return self._plan_stage_preview_scene_and_fallbacks(
            state=state,
            img=img,
            perception=perception,
            screen=screen,
            evidence=evidence,
            policy=policy,
            session=session,
            can_handoff_dialogue=can_handoff_dialogue,
            observed_free_control=observed_free_control,
            result_owner=result_owner,
        )

    def _plan_stage_larc_clock_and_expedition(
        self,
        *,
        path: Path,
        img: np.ndarray,
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        evidence: dict[str, Any],
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
        can_handoff_dialogue: bool,
        observed_free_control: bool,
    ) -> dict[str, Any] | None:
        frame = _RaceFrame(
            _stage_hooks, path=path, img=img, perception=perception, screen_text=screen_text,
            evidence=evidence, policy=policy, session=session,
            can_handoff_dialogue=can_handoff_dialogue, observed_free_control=observed_free_control,
        )
        return _stage_expedition.plan(self, frame)

    def _plan_stage_preview_home_and_detail_confirm(
        self,
        *,
        state: _RacePlanState,
        path: Path,
        img: np.ndarray,
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        screen: str,
        evidence: dict[str, Any],
        current_text: str,
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
        observed_free_control: bool,
        result_owner: bool,
    ) -> dict[str, Any] | None:
        frame = _RaceFrame(
            _stage_hooks, path=path, img=img, perception=perception, screen_text=screen_text,
            screen=screen, evidence=evidence, current_text=current_text, policy=policy,
            session=session, observed_free_control=observed_free_control, result_owner=result_owner,
        )
        return _stage_preview.plan(self, frame, state)

    def _plan_stage_landscape_and_portrait_results(
        self,
        *,
        state: _RacePlanState,
        path: Path,
        img: np.ndarray,
        perception: dict[str, Any],
        landscape_kind: str | None,
        screen_text: dict[str, Any] | None,
        screen: str,
        evidence: dict[str, Any],
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
        can_handoff_dialogue: bool,
        observed_free_control: bool,
        result_owner: bool,
    ) -> dict[str, Any] | None:
        frame = _RaceFrame(
            _stage_hooks, path=path, img=img, perception=perception, landscape_kind=landscape_kind,
            screen_text=screen_text, screen=screen, evidence=evidence, policy=policy,
            session=session, can_handoff_dialogue=can_handoff_dialogue,
            observed_free_control=observed_free_control, result_owner=result_owner,
        )
        return _stage_results.plan(self, frame, state)

    def _plan_stage_race_list_and_modals(
        self,
        *,
        state: _RacePlanState,
        path: Path,
        img: np.ndarray,
        perception: dict[str, Any],
        screen_text: dict[str, Any] | None,
        screen: str,
        evidence: dict[str, Any],
        current_text: str,
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
        observed_free_control: bool,
        result_owner: bool,
    ) -> dict[str, Any] | None:
        frame = _RaceFrame(
            _stage_hooks, path=path, img=img, perception=perception, screen_text=screen_text,
            screen=screen, evidence=evidence, current_text=current_text, policy=policy,
            session=session, observed_free_control=observed_free_control, result_owner=result_owner,
        )
        return _stage_race_list.plan(self, frame, state)

    def _plan_stage_preview_scene_and_fallbacks(
        self,
        *,
        state: _RacePlanState,
        img: np.ndarray,
        perception: dict[str, Any],
        screen: str,
        evidence: dict[str, Any],
        policy: RaceRoutePolicy,
        session: RaceRouteSession | None,
        can_handoff_dialogue: bool,
        observed_free_control: bool,
        result_owner: bool,
    ) -> dict[str, Any]:
        frame = _RaceFrame(
            _stage_hooks, img=img, perception=perception, screen=screen, evidence=evidence,
            policy=policy, session=session, can_handoff_dialogue=can_handoff_dialogue,
            observed_free_control=observed_free_control, result_owner=result_owner,
        )
        return _stage_scene.plan(self, frame, state)
