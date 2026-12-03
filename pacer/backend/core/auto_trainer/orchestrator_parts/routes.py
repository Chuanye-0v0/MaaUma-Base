"""Run the default training, safe-advance, event and race tools."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..orchestrator import TrainingTurnState


def run_training_turn(self, state: TrainingTurnState, **kwargs: Any) -> dict[str, Any]:
    return self.training_loop.run_turn(state, **kwargs)


def run_safe_once(self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
    kwargs["skip_session"] = self.skip_session
    kwargs["transition_session"] = self.transition_session
    result = self.safe_executor.run_once(screenshot_path=image_path, **kwargs)
    result["skip_session"] = self.skip_session.to_dict()
    if kwargs.get("mode") == "live":
        result["route_transition"] = self.transition_session.to_dict()
        self.skip_session.save(self.skip_session_path)
        self.transition_session.save(self.transition_session_path)
    else:
        result.setdefault("route_transition", self.transition_session.to_dict())
    return result


def run_event_once(self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
    return self.event_executor.run_once(screenshot_path=image_path, **kwargs)


def run_race_route(hooks, /, self, image_path: str | Path, **kwargs: Any) -> dict[str, Any]:
    max_steps = int(kwargs.pop("max_steps", 1) or 1)
    race_scene_wait_limit = int(kwargs.pop("race_scene_wait_limit", 25) or 0)
    screenshot_dir = hooks.Path(kwargs.pop("screenshot_dir"))
    mode = str(kwargs.get("mode", "dry-run"))
    planned_race_ids = kwargs.pop("planned_race_ids", ())
    schedule_packet_sha256 = kwargs.pop("schedule_packet_sha256", None)
    step_reports: list[dict[str, Any]] = []
    performed = 0
    stop_reason = "max_steps_reached"
    race_scene_waits = 0
    session = hooks.RaceRouteSession(
        planned_race_ids=planned_race_ids,
        schedule_packet_sha256=schedule_packet_sha256,
    )

    for step in range(1, max_steps + 1):
        step_path = (
            hooks.Path(image_path)
            if step == 1 and image_path is not None
            else screenshot_dir / f"race_route_step_{step:03d}.png"
        )
        result = self.race_executor.run_once(
            screenshot_path=step_path,
            session=session,
            **kwargs,
        )
        step_reports.append({"step": step, "result": result})
        if hooks.is_race_scene_wait_result(result):
            race_scene_waits += 1
        else:
            race_scene_waits = 0
        if result.get("performed"):
            performed += 1
            if race_scene_wait_limit > 0 and race_scene_waits >= race_scene_wait_limit:
                stop_reason = "race_scene:wait_limit_reached"
                break
            continue
        stop_reason = str(result.get("reason", "stopped"))
        break
        # In dry-run, tap plans return performed=False/dry_run, so the route
        # stops after planning one safe action instead of looping on a static image.
    else:
        stop_reason = "max_steps_reached"

    return {
        "status": "completed" if stop_reason == "max_steps_reached" else "stopped",
        "performed_steps": performed,
        "requested_steps": max_steps,
        "stop_reason": stop_reason,
        "step_reports": step_reports,
        "mode": mode,
    }
