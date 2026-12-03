"""Apply safe-advance, event-choice and race decisions to the run report."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..orchestrator import AutonomousOrchestratorPolicy, TrainingTurnState


def _run_safe_advance(
    self,
    report: dict[str, Any],
    *,
    image_path: Path,
    policy: AutonomousOrchestratorPolicy,
    mode: str,
    recovery: bool = False,
    career_state: TrainingTurnState | None = None,
) -> dict[str, Any]:
    safe_kwargs: dict[str, Any] = {
        "mode": mode,
        "execute": policy.execute_safe_advance,
        "confirm_token": policy.safe_advance_confirm_token,
        "allow_team_formation_confirm": (
            policy.allow_team_formation_confirm
        ),
        "skill_handoff_authorization": (
            policy.skill_handoff_authorization
        ),
        "skill_handoff_session": policy.skill_handoff_session,
        "visible_text": (
            policy.visible_text if mode == "dry-run" else None
        ),
        "transition_resync": policy.resync_route_transition,
    }
    if (
        career_state is not None
        and career_state.turn is not None
        and career_state.turn > 0
        and self.goal_ledger_store is not None
    ):
        safe_kwargs.update(
            {
                "career_goal_observed_turn": career_state.turn,
                "career_goal_ledger_path": self.career_goal_ledger_path,
                "career_goal_run_session_id": self.run_dir.name,
                "career_goal_ledger_store": self.goal_ledger_store,
            }
        )
    result = self.routes.run_safe_once(image_path, **safe_kwargs)
    reason = str(result.get("reason", "stopped"))
    if reason == "skill_acquisition_handoff" and isinstance(
        result.get("skill_handoff"), dict
    ):
        report["skill_handoff"] = result["skill_handoff"]
    self._append_tool_step(
        report,
        tool="safe_advance",
        screen="post_race_dialogue" if recovery else "main_menu",
        image_path=image_path,
        result=result,
        reason=reason,
    )
    recommendation = "rerun_after_safe_recovery" if recovery and self._planned_tap(result) else None
    return self._finish(
        report,
        status="stopped",
        stop_reason=reason,
        next_recommendation=recommendation or self._recommendation_for_stop(reason),
    )


def _run_event_choice(
    hooks,
    self,
    report: dict[str, Any],
    *,
    image_path: Path,
    policy: AutonomousOrchestratorPolicy,
    mode: str,
    recovery: bool = False,
) -> dict[str, Any]:
    result = self.routes.run_event_once(
        image_path,
        mode=mode,
        execute=policy.execute_event_choice,
        confirm_token=policy.event_choice_confirm_token,
        policy=hooks.EventChoicePolicy(
            allow_choose_event=policy.allow_choose_event,
            choice=policy.event_choice,
        ),
    )
    reason = str(result.get("reason", "stopped"))
    self._append_tool_step(
        report,
        tool="event_choice_route",
        screen="event_choice",
        image_path=image_path,
        result=result,
        reason=reason,
    )
    recommendation = "rerun_after_event_choice" if recovery and self._planned_tap(result) else None
    return self._finish(
        report,
        status="stopped",
        stop_reason=reason,
        next_recommendation=recommendation or self._recommendation_for_stop(reason),
    )


def _run_race_route(
    hooks,
    self,
    report: dict[str, Any],
    *,
    image_path: Path,
    policy: AutonomousOrchestratorPolicy,
    mode: str,
    max_route_steps: int,
    planned_race_ids: tuple[str, ...] = (),
    schedule_packet_sha256: str | None = None,
) -> dict[str, Any]:
    route_report = self.routes.run_race_route(
        image_path,
        mode=mode,
        execute=policy.execute_race_route,
        confirm_token=policy.race_route_confirm_token,
        policy=hooks.RaceRoutePolicy(
            allow_enter_race=policy.allow_enter_race,
            allow_enter_race_from_main_menu=policy.allow_enter_race_from_main_menu,
            allow_leave_race_list=policy.allow_leave_race_list,
            allow_select_visible_g1=policy.allow_select_visible_g1,
            allow_scan_race_list_for_g1=(
                policy.allow_scan_race_list_for_g1
            ),
            allow_confirm_race=policy.allow_confirm_race,
            allow_quick_result=policy.allow_quick_result,
            allow_skip_race_scene=policy.allow_skip_race_scene,
            allow_result_continue=policy.allow_result_continue,
            allow_locked_race_entry=policy.allow_locked_race_entry,
            visible_text=policy.visible_text,
        ),
        screenshot_dir=self.run_dir / "race_route",
        max_steps=max_route_steps,
        race_scene_wait_limit=policy.race_scene_wait_limit,
        planned_race_ids=planned_race_ids,
        schedule_packet_sha256=schedule_packet_sha256,
    )
    stop_reason = str(route_report.get("stop_reason", "stopped"))
    report["steps"].append(
        {
            "step": len(report["steps"]) + 1,
            "tool": "race_route",
            "screen": "race_route",
            "action": None,
            "reason": stop_reason,
            "screenshot_path": str(image_path),
            "result": route_report,
        }
    )
    if stop_reason == "max_steps_reached":
        recovery_screen = self._screen_for(
            initial_state=None,
            screenshot_path=image_path,
            screen_hint=None,
            visible_text=policy.visible_text,
        )
        if recovery_screen == "event_choice":
            self._run_event_choice(
                report,
                image_path=image_path,
                policy=policy,
                mode=mode,
                recovery=True,
            )
        else:
            recovery_report = self._run_safe_advance(
                report,
                image_path=image_path,
                policy=policy,
                mode=mode,
                recovery=True,
            )
            if recovery_report.get("stop_reason") == "skill_acquisition_handoff":
                return recovery_report
        return self._finish(
            report,
            status="stopped",
            stop_reason="race_route:max_steps_reached",
            next_recommendation=report.get("next_recommendation") or "manual_review_required",
        )
    return self._finish(
        report,
        status="stopped",
        stop_reason=stop_reason,
        next_recommendation=self._recommendation_for_stop(stop_reason),
    )
