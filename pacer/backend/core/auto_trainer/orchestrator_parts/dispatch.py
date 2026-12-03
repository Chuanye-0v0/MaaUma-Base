"""Dispatch an observed screen through the autonomous turn policy."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

from .reporting import stop_for_resource_prompt

if TYPE_CHECKING:
    from ..orchestrator import AutonomousOrchestratorPolicy, TrainingTurnState


def run(
    hooks,
    self,
    *,
    initial_state: TrainingTurnState | None = None,
    screenshot_path: str | Path | None = None,
    screen_hint: str | None = None,
    sidecar_path: str | Path | None = None,
    policy: AutonomousOrchestratorPolicy | None = None,
    mode: str = "dry-run",
    max_turns: int = 1,
    max_route_steps: int = 1,
    min_decision_confidence: float = 0.80,
) -> dict[str, Any]:
    policy = policy or hooks.AutonomousOrchestratorPolicy()
    report = self._base_report(
        mode=mode,
        max_turns=max_turns,
        min_decision_confidence=min_decision_confidence,
        screenshot_path=screenshot_path,
        sidecar_path=sidecar_path,
    )
    if max_turns <= 0:
        return self._finish(report, status="stopped", stop_reason="max_turns_must_be_positive")

    if policy.visible_text is not None:
        screen_text = hooks.analyze_screen_text(policy.visible_text)
        if screen_text.get("dangerous"):
            return stop_for_resource_prompt(self, report, screen_text, screenshot_path)

    screen = self._screen_for(
        initial_state=initial_state,
        screenshot_path=screenshot_path,
        screen_hint=screen_hint,
        visible_text=policy.visible_text,
    )
    if self._is_dangerous_screen(screen):
        return self._finish(report, status="stopped", stop_reason=screen)

    if screen in hooks.FINAL_PHASE_TRAINING_SCREENS:
        if initial_state is not None and initial_state.training_options:
            return self._run_training(
                report,
                state=hooks.replace(initial_state, screen="training_menu"),
                policy=policy,
                mode=mode,
                max_turns=max_turns,
                min_decision_confidence=min_decision_confidence,
                sidecar_path=sidecar_path,
                screen_label="final_phase_training_menu",
                completed_stop_reason="final_phase_turn_completed",
            )
        return self._run_final_phase_policy(
            report,
            screen=screen,
            state=initial_state,
            screenshot_path=screenshot_path,
        )

    if screen in hooks.FINAL_PHASE_MAIN_SCREENS:
        return self._run_final_phase_policy(
            report,
            screen=screen,
            state=initial_state,
            screenshot_path=screenshot_path,
        )

    if screen == "training_menu":
        if initial_state is None:
            return self._finish(
                report,
                status="stopped",
                stop_reason="training_state_required",
                next_recommendation="capture_five_training_tabs",
            )
        return self._run_training(
            report,
            state=initial_state,
            policy=policy,
            mode=mode,
            max_turns=max_turns,
            min_decision_confidence=min_decision_confidence,
            sidecar_path=sidecar_path,
        )

    if (
        screen == "ready_main_menu"
        and initial_state is not None
        and self.race_scheduling_enabled
    ):
        if screenshot_path is None:
            return self._finish(
                report,
                status="stopped",
                stop_reason="screenshot_required",
            )
        image_path = hooks.Path(screenshot_path)
        try:
            source_frame_sha256 = hooks.hashlib.sha256(
                image_path.read_bytes()
            ).hexdigest()
            schedule = (
                self.plan_ready_main_menu(
                    career_state=initial_state, source_frame_sha256=source_frame_sha256,
                )
                if self.requires_main_menu_schedule(career_state=initial_state) else None
            )
        except hooks.CareerGoalLedgerError:
            return self._finish(
                report,
                status="stopped",
                stop_reason="career_goal_ledger_invalid",
            )
        except (OSError, hooks.RaceSchedulerError) as exc:
            return self._finish(
                report,
                status="stopped",
                stop_reason=str(exc),
            )
        if schedule is None:
            return self._run_safe_advance(
                report, image_path=image_path, policy=policy, mode=mode,
                career_state=initial_state,
            )
        schedule_payload = hooks.race_schedule_decision_to_dict(schedule)
        report["race_schedule"] = schedule_payload
        report["steps"].append(
            {
                "step": len(report["steps"]) + 1,
                "tool": "race_schedule",
                "screen": "ready_main_menu",
                "action": (
                    schedule.candidates[0].action_kind
                    if schedule.candidates
                    else None
                ),
                "reason": schedule.status,
                "screenshot_path": str(image_path),
                "source_frame_sha256": source_frame_sha256,
                "result": schedule_payload,
            }
        )
        if schedule.status == "career_goal_schedule_unfulfillable":
            return self._finish(
                report,
                status="stopped",
                stop_reason=schedule.status,
            )
        scheduled_races = tuple(
            candidate.race_id
            for candidate in schedule.candidates
            if candidate.action_kind == "enter_race"
            and candidate.priority in {"hard", "must"}
            and candidate.race_id is not None
        )
        if scheduled_races:
            return self._run_race_route(
                report,
                image_path=image_path,
                policy=policy,
                mode=mode,
                max_route_steps=max_route_steps,
                planned_race_ids=scheduled_races,
                schedule_packet_sha256=schedule.packet_sha256,
            )

    if screenshot_path is None:
        return self._finish(report, status="stopped", stop_reason="screenshot_required")

    image_path = hooks.Path(screenshot_path)
    if screen in {
        "ready_main_menu",
        "main_menu",
        "post_race_dialogue",
        "skill_acquisition",
        "story",
    }:
        return self._run_safe_advance(
            report,
            image_path=image_path,
            policy=policy,
            mode=mode,
            career_state=initial_state,
        )

    if screen == "event_choice":
        return self._run_event_choice(report, image_path=image_path, policy=policy, mode=mode)

    if screen in {"race_list", "race_detail", "race_scene", "race_result"}:
        return self._run_race_route(
            report,
            image_path=image_path,
            policy=policy,
            mode=mode,
            max_route_steps=max_route_steps,
        )

    return self._finish(
        report,
        status="stopped",
        stop_reason="unknown_screen",
        next_recommendation="manual_review_required",
    )
