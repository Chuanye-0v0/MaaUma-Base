"""L'Arc-specific and common career-page planning.

The planner supplies its live dependency namespace as hooks so legacy
patches of planner globals and the safe_advance facade remain effective.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import numpy as np
from core.auto_trainer.larc_adaptation import LarcAdaptationSession
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy

from .plan_stage_checks import _verified_continue_training_point


def _plan_stage_larc_and_common_career(
    hooks,
    self,
    *,
    path: Path,
    img: np.ndarray,
    image_perception: dict[str, Any],
    perception: dict[str, Any],
    screen_text: dict[str, Any] | None,
    evidence: dict[str, Any],
    scenario: str | None,
    route_policy: SafeAdvanceRoutePolicy | None,
    allow_return_main_menu_from_training: bool,
    allow_larc_ss: bool,
    allow_larc_first_arc_skill_inspection: bool,
    allow_larc_final_arc_skill_inspection: bool,
    larc_ss_preview_only: bool,
    larc_ss_preview_decider: Callable[[dict[str, Any]], dict[str, Any]] | None,
    larc_supporter_goal: dict[str, Any] | None,
    larc_adaptation_session: LarcAdaptationSession | None,
    allow_enter_training_from_global_home: bool,
    allow_career_end_finish_after_skill_handoff: bool,
    allow_finish_training_with_unused_skill_points: bool,
) -> dict[str, Any] | None:
    if scenario == "larc":
        if hooks.home_connecting_loading_visible(img, screen_text, image_perception):
            evidence["loading_source"] = "home_connecting_navigation"
            return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
        from core.auto_trainer.transition_wait import career_comic_loading_visible
        if career_comic_loading_visible(img):
            evidence["loading_source"] = "career_comic_visual"
            return {"action":"wait", "reason":"loading", "route_state":"loading", "evidence":evidence}
    if larc_adaptation_session is not None and scenario != "larc":
        return self._stop("larc_adaptation_scenario_mismatch", evidence=evidence)
    if scenario == "larc" and screen_text is not None:
        lines = str(screen_text.get("normalized_text", "")).strip().splitlines()
        if lines and lines[0] == "公告" and lines[-1] == "关闭":
            point = self._announcement_close_button(img)
            if point is not None:
                return self._tap_decision("close_announcement", "safe_advance.announcement_close", point, evidence)
        reward = self._received_login_reward_skip_point(img, perception, screen_text)
        if reward is not None:
            return self._tap_decision("skip_received_login_reward", "safe_advance.bottom_right_skip", reward, evidence)
    if scenario == "larc" and screen_text is not None and not screen_text.get("dangerous"):
        text = "".join(str(screen_text.get("normalized_text", "")).split())
        disconnect = self._connection_conflict_return_title_button(img)
        if disconnect is not None:
            if self._is_account_login_conflict_text(text):
                return self._stop("account_login_conflict", evidence=evidence)
            if ("连接已断开" in text and "返回标题页面" in text
                    and "长时间内未进行操作" in text and "与服务器的连接发生中断" in text
                    and not any(term in text for term in ("其他设备", "别的设备", "其他终端", "账号"))):
                return self._tap_decision("return_title_from_connection_conflict",
                    "safe_advance.return_title", disconnect, evidence)
            return self._stop("connection_conflict", evidence=evidence)
        if self._is_account_login_conflict_text(text):
            return self._stop("account_login_conflict", evidence=evidence)
        title = self._current_cn_title_start_point(img)
        if title is None and (screen_text.get("primary_hint") or {}).get("screen") == "title_screen":
            title = self._cn_title_start_point(img)
        if title is not None:
            return self._tap_decision("tap_title_start", "safe_advance.title_start", title, evidence)
        point = _verified_continue_training_point(self, screen_text, image_perception, img)
        if point is not None:
            return self._tap_decision("continue_training_modal", "safe_advance.continue_training", point, evidence)
    larc_career_home = bool(
        scenario == "larc"
        and self._looks_like_training_home_controls(img)
        and screen_text is not None
        and ("训练/群星赛" in str(screen_text.get("normalized_text", ""))
             or all(term in str(screen_text.get("normalized_text", ""))
                    for term in ("海外远征中", "海外适应性", "训练")))
    )
    career_text = str((screen_text or {}).get("normalized_text", ""))
    if scenario == "larc" and not (screen_text or {}).get("dangerous"):
        if (larc_adaptation_session is not None
                and larc_adaptation_session.stage == "awaiting_result"
                and larc_adaptation_session.submitted_source_sha256 is not None
                and "海外适应性等级提升" in career_text):
            # This is the already submitted upgrade's animation, not a
            # goal result. Keep it with its transaction owner, read-only.
            decision = hooks.plan_larc_adaptation(img, evidence, session=larc_adaptation_session)
            if decision is not None:
                return hooks.annotate_larc_page(decision, route_policy)
        from core.auto_trainer.transition_wait import connecting_overlay_visible
        if connecting_overlay_visible(img):
            evidence["loading_source"] = "career_connecting"
            return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
        skip_lines = set(str((screen_text or {}).get("normalized_text", "")).splitlines())
        if ({"跳过确认", "跳过该场景", "取消", "跳过"}.issubset(skip_lines)
                and not (screen_text or {}).get("dangerous")):
            confirm = self._safe_green_confirm_button(perception, img, allow_obscured_background=True)
            if confirm is not None:
                decision = self._tap_decision("confirm_larc_opening_skip",
                    "safe_advance.larc_opening_skip_confirm", confirm, evidence)
                decision["route_state"] = "modal"
                return hooks.annotate_larc_page(decision, route_policy)
        if (route_policy is not None and (route_policy.opening_context
                or route_policy.pending_action_id in {"safe_advance.larc_opening_movie_skip","wait:larc_opening_movie_pending"})):
            movie=self._career_opening_movie_skip_button(img)
            if movie is not None:
                if route_policy.pending_action_id in {"safe_advance.larc_opening_movie_skip","wait:larc_opening_movie_pending"}:
                    return {"action":"wait","reason":"larc_opening_movie_pending","route_state":"dialogue","evidence":evidence}
                return self._tap_decision("skip_larc_opening_movie","safe_advance.larc_opening_movie_skip",movie,evidence)
    if (scenario == "larc" and route_policy is not None
            and route_policy.source == "pending" and route_policy.pending_action_id == "training.execute"
            and route_policy.action_source_sha256 and route_policy.allows_observed_state("loading")
            and all(label in career_text for label in ("训练", "还剩", "触发"))
            and not (screen_text or {}).get("dangerous")):
        return {"action": "wait", "reason": "training_action_animation_wait",
                "route_state": "loading", "evidence": evidence}
    # The blue/white home-nav heuristic also matches career animations and
    # costumes. Shared career HUD evidence outranks that coarse colour guess;
    # do not enumerate event/result types here. The common planner still
    # decides the actual page/action, so this is not a main-menu shortcut.
    larc_career_hud = (scenario == "larc"
        and all(label in career_text for label in ("目标", "体力"))
        and any(label in career_text for label in ("还剩", "比赛日")))
    passive_home_resource_text = bool(
        screen_text and screen_text.get("resource_terms")
        and set(screen_text["resource_terms"]).issubset(hooks._GLOBAL_HOME_PASSIVE_RESOURCE_TERMS)
    )
    if (scenario == "larc" and (screen_text is None or not screen_text.get("dangerous")
                                or passive_home_resource_text)
            and not larc_career_home and not larc_career_hud
            and self.is_post_career_global_home(img)
            and self._goal_achieved_continue_button(perception, img, goal_layout_only=True) is None
            and not self._looks_like_goal_achievement_animation(perception, img, goal_layout_only=True)
            and hooks.rating_continue_point(img) is None):
        if allow_enter_training_from_global_home:
            point = self._game_home_training_button(perception, img)
            if point is not None:
                return self._tap_decision("enter_training_from_home", "safe_advance.home_training", point, evidence)
        return self._stop("global_home", evidence=evidence)
    if scenario != "grand_masters":
        decision = self._plan_common_career_page(
            path, img, evidence, route_policy=route_policy,
            scenario=scenario,
            allow_return_main_menu_from_training=allow_return_main_menu_from_training,
            allow_larc_ss=allow_larc_ss,
            allow_larc_first_arc_skill_inspection=allow_larc_first_arc_skill_inspection,
            allow_larc_final_arc_skill_inspection=allow_larc_final_arc_skill_inspection,
            larc_ss_preview_only=larc_ss_preview_only,
            larc_ss_preview_decider=larc_ss_preview_decider,
            larc_supporter_goal=larc_supporter_goal,
            larc_adaptation_session=larc_adaptation_session,
            allow_career_end_finish_after_skill_handoff=allow_career_end_finish_after_skill_handoff,
            allow_finish_training_with_unused_skill_points=allow_finish_training_with_unused_skill_points,
        )
        return hooks.annotate_larc_page(decision, route_policy) if scenario == "larc" else decision
    return None
