"""RaceRouteExecutor with staged capture, scope checks, swipe/tap execution, and postconditions."""
from __future__ import annotations

from copy import copy as _copy
import hashlib
import re
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from core.adb import resolve_screen_size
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
from types import SimpleNamespace
from core.auto_trainer.transition_wait import TransitionBudget
from ._compat import (
    FrameSafetyAnalyzer,
    LocalRapidOCRScreenTextReader,
    Perception,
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

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from . import executor_actions as _actions
from . import executor_scope as _scope
from . import executor_tap as _tap

# Resolve dependencies from this facade on every call, including during patched replays.
_hooks = _ModuleHooks(globals())


RACE_ENTRY_LOADING_EXTRA_RETRIES = 8
RACE_ENTRY_LOADING_REOBSERVATION_DELAY_SECONDS = 0.6
_RACE_ENTRY_LOADING_TEXT = ("连接中", "通信中", "加载中", "读取中", "nowloading")
_RACE_ENTRY_STILL_ON_HUB_TEXT = ("代表交流赛", "目标赛事", "凯旋门代表交流赛")


class RaceRouteExecutor:
    def __init__(
        self,
        *,
        adb_factory: Callable[[], Any] | None = None,
        planner: RaceRoutePlanner | None = None,
        safety_analyzer: FrameSafetyAnalyzer | None = None,
        safety_gate: FormalActionSafetyGate | None = None,
        sleep_fn: Callable[[float], None] = controlled_sleep,
    ) -> None:
        self.adb_factory = adb_factory or self._default_adb_factory
        self.planner = planner or RaceRoutePlanner()
        self.safety_analyzer = safety_analyzer or FrameSafetyAnalyzer()
        self.safety_gate = safety_gate or FormalActionSafetyGate()
        self.sleep_fn = sleep_fn
        self._default_gentle_budget = TransitionBudget()

    def _observe_race_day_entry(self,adb,source_path,*,pre_sha256,decision,policy,session):
        """Observe the submitted navigation once, then bounded retry reads.

        Pre-frame text proves the entry input only. Destination identity always
        uses a separately analyzed current post frame; this method never taps.
        When transient loading text (e.g. 连接中) or the unchanged hub screen
        appears, extend read-only re-observations up to RACE_ENTRY_LOADING_EXTRA_RETRIES.
        """
        observations=[]
        final={'path':'','sha256':None,'screen':'unknown'}
        normal_used=0
        extra_loading_used=0
        max_normal=RACE_ENTRY_POST_OBSERVATION_RETRIES+1
        index=0
        while normal_used<max_normal:
            if index:
                prev_reason=(observations[-1] or {}).get('reason')
                delay=(RACE_ENTRY_LOADING_REOBSERVATION_DELAY_SECONDS
                    if prev_reason in {'entry_frame_unchanged','entry_transition_loading'}
                    else RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS)
                self.sleep_fn(delay)
            suffix='.post_tap' if index==0 else f'.post_tap_read_{index:03d}'
            index+=1
            path=source_path.with_name(f'{source_path.stem}{suffix}{source_path.suffix or ".png"}')
            current={'path':str(path),'sha256':None,'screen':'unknown','input_performed':False}
            observations.append(current);final=current
            try:
                captured=adb.screenshot(str(path))
                if captured is None or not path.is_file():raise ValueError('capture_unavailable')
                image=cv2.imread(str(path),cv2.IMREAD_COLOR)
                if image is None:raise ValueError('image_unreadable')
                sha=hashlib.sha256(path.read_bytes()).hexdigest();current['sha256']=sha
                post_packet=self.safety_analyzer.analyze(path)
                current.update(text_status=post_packet.text_status,text_source=post_packet.text_source,
                    source_image_sha256=post_packet.source_image_sha256)
                if (post_packet.source_image_sha256!=sha
                        or hashlib.sha256(path.read_bytes()).hexdigest()!=sha):
                    current['reason']='post_source_mismatch';break
                if post_packet.dangerous or any(term in ''.join(post_packet.visible_text.split()) for term in _RACE_ACCOUNT_CONFLICT_TEXT):
                    current['reason']='unsafe_post_page';break
                if post_packet.text_status!='ok' or post_packet.errors:
                    current['reason']='post_text_unreadable';normal_used+=1;continue
                if sha==pre_sha256:
                    current['reason']='entry_frame_unchanged'
                    if extra_loading_used<RACE_ENTRY_LOADING_EXTRA_RETRIES:
                        extra_loading_used+=1;continue
                    normal_used+=1;continue
                if RaceRoutePlanner._looks_like_race_list_postcondition(image,post_packet.visible_text):
                    current['screen']='race_list';current['reason']='current_post_list_verified';break
                if policy.scenario=='larc' and session is not None:
                    successor=RaceRoutePlanner().larc_exchange_entry_postcondition(path,
                        entry_decision=decision,session=session,visible_text=post_packet.visible_text)
                    if successor is not None:
                        current['screen']=str(successor['route_state']);current['reason']='current_exchange_successor_verified';break
                compact=''.join(post_packet.visible_text.split()).lower()
                loading_transition=(
                    any(marker in compact for marker in _RACE_ENTRY_LOADING_TEXT)
                    or (decision.get('route_state')=='race_day_main_menu'
                        and any(marker in compact for marker in _RACE_ENTRY_STILL_ON_HUB_TEXT)
                        and '是否参加比赛' not in compact)
                )
                if loading_transition:
                    current['reason']='entry_transition_loading'
                    if extra_loading_used<RACE_ENTRY_LOADING_EXTRA_RETRIES:
                        extra_loading_used+=1;continue
                else:
                    current['reason']='post_page_unrecognized'
            except (OSError,ValueError,RuntimeError,cv2.error) as exc:
                current['reason']='post_read_unavailable:'+type(exc).__name__
            normal_used+=1
        return dict(final),observations

    @reobserving_step
    def run_once(
        self,
        *,
        mode: str,
        execute: bool,
        confirm_token: str | None,
        policy: RaceRoutePolicy | None = None,
        session: RaceRouteSession | None = None,
        screenshot_path: str | Path | None = None,
        wait_seconds: float = 0.0,
        settle_seconds: float = 0.0,
        transition_preflight: Callable[[dict[str, Any]], None] | None = None,
        allow_gentle_transition_wait: bool = False,
        gentle_transition_budget: TransitionBudget | None = None,
    ) -> dict[str, Any]:
        _ctx = SimpleNamespace(**{k: v for k, v in locals().items() if k != 'self'})
        for step in (
            self._run_stage_capture,
            self._run_stage_read_and_plan,
            self._run_stage_safety_and_scope_checks,
        ):
            early = step(_ctx)
            if early is not None:
                return early
        return self._run_stage_execute_and_postconditions(_ctx)

    def _run_stage_capture(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        mode = _ctx.mode
        execute = _ctx.execute
        confirm_token = _ctx.confirm_token
        policy = _ctx.policy
        screenshot_path = _ctx.screenshot_path
        screenshot_path = Path(screenshot_path) if screenshot_path is not None else (
            Path(tempfile.gettempdir()) / "uma_race_route" / "screen.png"
        )

        capture_started=time.monotonic()
        timings={}
        adb = self.adb_factory()
        if mode == "live":
            if not adb.connect():
                return {"performed": False, "reason": "adb_connect_failed", "decision": {}}
            size = resolve_screen_size(adb, supported=SUPPORTED_RACE_ROUTE_SCREEN_SIZES)
            if size not in SUPPORTED_RACE_ROUTE_SCREEN_SIZES:
                return {"performed": False, "reason": f"unsupported_screen_size:{size}", "decision": {}}
            timings['connection_size_seconds']=round(time.monotonic()-capture_started,4)
            capture_started=time.monotonic()
            screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            adb.screenshot(str(screenshot_path))
        elif mode != "dry-run":
            return {"performed": False, "reason": "mode", "decision": {}}

        timings['capture_seconds']=round(time.monotonic()-capture_started,4) if mode=='live' else 0.
        requested_policy = policy or RaceRoutePolicy()
        base_policy = requested_policy.for_authorized_continuation(
            mode=mode, execute=execute, confirm_token=confirm_token)
        _ctx.screenshot_path = screenshot_path
        _ctx.timings = timings
        _ctx.adb = adb
        _ctx.requested_policy = requested_policy
        _ctx.base_policy = base_policy
        return None

    def _run_stage_read_and_plan(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        mode = _ctx.mode
        session = _ctx.session
        screenshot_path = _ctx.screenshot_path
        timings = _ctx.timings
        adb = _ctx.adb
        requested_policy = _ctx.requested_policy
        base_policy = _ctx.base_policy
        read_started=time.monotonic()
        preview_text=None
        regional_source=None
        decoded_frame=None
        if mode=='live':
            from core.auto_trainer.larc_preview_text import default_local_reader,race_preview_text,race_navigation_text
            if default_local_reader(self.safety_analyzer):
                # This local observation cannot survive another run_once/frame.
                try:
                    frame_bytes=screenshot_path.read_bytes()
                    current_frame=cv2.imdecode(np.frombuffer(frame_bytes,dtype=np.uint8),cv2.IMREAD_COLOR)
                except OSError:
                    frame_bytes=None
                    current_frame=cv2.imread(str(screenshot_path))
                if frame_bytes is not None and current_frame is not None:
                    decoded_frame=(frame_bytes,current_frame)
                full_frame_observation={}
                preview_text=race_preview_text(current_frame,base_policy)
                if preview_text is not None:
                    regional_source='larc_race_preview_regions'
                else:
                    local_reader=getattr(self.safety_analyzer.rapidocr_reader,'__self__',None)
                    reusable_reader=getattr(local_reader,'_engine_factory',None) is None
                    navigation_text=race_navigation_text(current_frame,base_policy,session,
                        _full_frame_observation=full_frame_observation if reusable_reader else None)
                    if navigation_text is not None:
                        preview_text,regional_source=navigation_text
                    elif (frame_bytes is not None and full_frame_observation.get('image') is current_frame
                            and full_frame_observation.get('text') and
                            hashlib.sha256(screenshot_path.read_bytes()).digest()==hashlib.sha256(frame_bytes).digest()):
                        # Exactly the default full-reader join from these bytes;
                        # the analyzer still computes the normal safety flags.
                        preview_text=full_frame_observation['text']
                        regional_source='local_rapidocr'
                    elif (current_frame is not None
                            and (base_policy.post_entry_only or (session is not None and session.result_transition_pending))
                            and (RaceRoutePlanner._looks_like_blue_white_transition(current_frame)
                                 or (float(np.std(current_frame)) < 8.0 and RaceRoutePlanner._looks_like_loading(current_frame)))):
                        # Blank uniform fade or blue-white wipe cannot contain a
                        # prompt or control; skip full-frame OCR and wait safely.
                        preview_text = ''
                        regional_source = 'fast_loading_visual'
        packet = self.safety_analyzer.analyze(
            screenshot_path,
            supplied_text=(
                base_policy.visible_text if mode == "dry-run" else preview_text
            ),
            **({"_decoded_frame": decoded_frame} if preview_text is None and decoded_frame is not None else {}),
        )
        if preview_text is not None:packet=replace(packet,text_source=regional_source)
        timings['text_source']=packet.text_source
        effective_policy = replace(
            base_policy, visible_text=packet.visible_text,
            allow_locked_race_entry=(base_policy.allow_locked_race_entry is True and (
                not base_policy.wbc_only
                or (session is not None and session.wbc_entry_confirmed is True)
            )),
        )
        timings['text_seconds']=round(time.monotonic()-read_started,4)
        plan_started=time.monotonic()
        _extra_plan_kwargs: dict[str, Any] = {}
        if not packet.dangerous and not packet.resource_terms and (_ctx.allow_gentle_transition_wait or _ctx.gentle_transition_budget is not None):
            _extra_plan_kwargs['allow_gentle_transition_wait'] = True
            _extra_plan_kwargs['gentle_transition_budget'] = (
                _ctx.gentle_transition_budget
                if _ctx.gentle_transition_budget is not None
                else self._default_gentle_budget
            )
        decision = self.planner.plan(
            screenshot_path,
            policy=effective_policy,
            session=session,
            **_extra_plan_kwargs,
        )
        if (
            _ctx.gentle_transition_budget is None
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
        timings['planning_seconds']=round(time.monotonic()-plan_started,4)
        if base_policy != requested_policy:
            decision.setdefault("evidence", {})["ordinary_race_continuation"] = {
                "basis": "authorized_live_race_route", "entry_authority_added": False,
                "resource_authority_added": False,
            }
        grade_observations=[]
        if (mode=='live' and decision.get('reason')=='race_list:selected_grade_not_g1'
                and (decision.get('evidence',{}).get('selected_race') or {}).get('grade') in (None,'unknown')
                and packet.text_status=='ok' and not packet.dangerous
                and RaceRoutePlanner._looks_like_race_list_postcondition(cv2.imread(str(screenshot_path)),packet.visible_text)):
            # Missing grade is a read failure, not G1 authorization. Re-read a
            # currently identified list; never enter a race on an unknown grade.
            original_path=screenshot_path
            for index in range(1,RACE_LIST_GRADE_REOBSERVATION_RETRIES+1):
                self.sleep_fn(RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS)
                fresh=original_path.with_name(f'{original_path.stem}.grade_read_{index:03d}{original_path.suffix or ".png"}')
                observation={'path':str(fresh),'input_performed':False}
                grade_observations.append(observation)
                try:
                    captured=adb.screenshot(str(fresh))
                    if captured is None or not fresh.is_file():raise ValueError('capture_unavailable')
                    fresh_sha=hashlib.sha256(fresh.read_bytes()).hexdigest()
                    fresh_packet=self.safety_analyzer.analyze(fresh)
                    observation.update(sha256=fresh_sha,text_source=fresh_packet.text_source,
                        text_status=fresh_packet.text_status)
                    if (fresh_packet.source_image_sha256!=fresh_sha
                            or hashlib.sha256(fresh.read_bytes()).hexdigest()!=fresh_sha):
                        observation['reason']='source_mismatch';break
                    if fresh_packet.dangerous or any(term in ''.join(fresh_packet.visible_text.split()) for term in _RACE_ACCOUNT_CONFLICT_TEXT):
                        observation['reason']='unsafe_current_page';break
                    if (fresh_packet.text_status!='ok' or not RaceRoutePlanner._looks_like_race_list_postcondition(
                            cv2.imread(str(fresh)),fresh_packet.visible_text)):
                        observation['reason']='current_list_unreadable';continue
                    fresh_policy=replace(effective_policy,visible_text=fresh_packet.visible_text)
                    fresh_decision=self.planner.plan(fresh,policy=fresh_policy,session=session)
                    screenshot_path,packet,effective_policy,decision=fresh,fresh_packet,fresh_policy,fresh_decision
                    observation['reason']=decision.get('reason')
                    if (decision.get('reason')!='race_list:selected_grade_not_g1'
                            or (decision.get('evidence',{}).get('selected_race') or {}).get('grade') not in (None,'unknown')):break
                except (OSError,ValueError,RuntimeError,cv2.error) as exc:
                    observation['reason']='read_unavailable:'+type(exc).__name__
        if grade_observations:timings['grade_observations']=grade_observations
        # A result page can briefly expose a blank/blurred transition frame.
        # Do not weaken the same-frame Safety Gate; recapture a bounded number
        # of times before deciding whether the already-planned result tap is
        # safe.  No tap is issued during this recovery window.
        _ctx.screenshot_path = screenshot_path
        _ctx.packet = packet
        _ctx.effective_policy = effective_policy
        _ctx.decision = decision
        return None

    def _run_stage_safety_and_scope_checks(self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
        return _scope._run_stage_safety_and_scope_checks(_hooks, self, _ctx)

    def _run_stage_execute_and_postconditions(self, _ctx: SimpleNamespace) -> dict[str, Any]:
        # Bind this action to the source frame and session selected before input callbacks run.
        action = _copy(_ctx)
        early = _actions.execution_guard(_hooks, self, action)
        if early is not None:
            return early
        if action.base_policy.inspection_only:
            return _actions.execute_inspection(self, action)
        if action.decision.get("action") == "swipe":
            return _actions.execute_scan(_hooks, self, action)
        return _tap.execute_tap(_hooks, self, action)

    @staticmethod
    def _count_scope_error(decision, session, policy, source_sha):
        return _scope._count_scope_error(_hooks, decision, session, policy, source_sha)

    @staticmethod
    def _wbc_scope_error(
        decision: dict[str, Any], session: RaceRouteSession | None,
        policy: RaceRoutePolicy, source_path: Path, visible_text: str | None,
    ) -> str | None:
        return _scope._wbc_scope_error(_hooks, decision, session, policy, source_path, visible_text)

    @staticmethod
    def _default_adb_factory() -> Any:
        from core.adb import ADB

        return ADB()
