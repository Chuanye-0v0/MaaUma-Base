"""Identify screens and validate screen hints and training prechecks."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..orchestrator import TrainingTurnState


def _screen_for(
    self,
    *,
    initial_state: TrainingTurnState | None,
    screenshot_path: str | Path | None,
    screen_hint: str | None,
    visible_text: str | None,
) -> str:
    if initial_state is not None:
        return self._normalize_screen(initial_state.screen)
    if screen_hint:
        return self._normalize_screen(screen_hint)
    return self._normalize_screen(
        self.screen_detector(
            screenshot_path=screenshot_path,
            visible_text=visible_text,
        )
    )


def _detect_screen(hooks, /, **kwargs: Any) -> str:
    screenshot_path = kwargs.get("screenshot_path")
    if screenshot_path is None:
        return "unknown"
    decision = hooks.RaceRoutePlanner().plan(
        screenshot_path,
        policy=hooks.RaceRoutePolicy(visible_text=kwargs.get("visible_text")),
    )
    reason = str(decision.get("reason", "unknown"))
    route_state = str(decision.get("route_state", ""))
    if reason == "skill_acquisition_handoff" or route_state == "skill_acquisition":
        return "skill_acquisition"
    if reason == "ready_training_menu":
        return (
            "final_phase_training_menu"
            if hooks.UGParentAutonomousOrchestrator._visible_text_is_final_phase(
                kwargs.get("visible_text")
            )
            else "training_menu"
        )
    if reason == "ready_main_menu":
        return (
            "final_phase_main_menu"
            if hooks.UGParentAutonomousOrchestrator._visible_text_is_final_phase(
                kwargs.get("visible_text")
            )
            else "ready_main_menu"
        )
    if reason in {"event_choice", "event_choice:choose_not_allowed"}:
        if hooks.UGParentAutonomousOrchestrator._training_menu_precheck_accepts(
            screenshot_path
        ):
            return (
                "final_phase_training_menu"
                if hooks.UGParentAutonomousOrchestrator._visible_text_is_final_phase(
                    kwargs.get("visible_text")
                )
                else "training_menu"
            )
        return "event_choice"
    if reason in {"post_race_dialogue", "advance_dialogue"}:
        return "post_race_dialogue"
    if "resource_prompt" in reason:
        return "resource_prompt"
    if route_state in {"race_list", "race_detail", "race_scene", "race_result"}:
        return route_state
    if reason.startswith("race_list"):
        return "race_list"
    if reason.startswith("race_detail"):
        return "race_detail"
    if reason.startswith("race_scene"):
        return "race_scene"
    if reason.startswith("race_result"):
        return "race_result"
    return "unknown"


def _normalize_screen(screen: str | None) -> str:
    value = str(screen or "unknown").strip().lower()
    aliases = {
        "main": "main_menu",
        "ready": "ready_main_menu",
        "ready_training_menu": "training_menu",
        "final-training-menu": "final_phase_training_menu",
        "final_training_menu": "final_phase_training_menu",
        "final_phase_training": "final_phase_training_menu",
        "final_phase_tab": "final_phase_training_tab",
        "final-main-menu": "final_phase_main_menu",
        "final_main_menu": "final_phase_main_menu",
        "race_day": "race_list",
        "race_day_main_menu": "race_list",
        "goal_route": "race_list",
        "story_dialogue": "post_race_dialogue",
        "race_story": "post_race_dialogue",
    }
    return aliases.get(value, value)


def _is_dangerous_screen(screen: str) -> bool:
    danger_tokens = (
        "resource",
        "shop",
        "gacha",
        "payment",
        "purchase",
        "clock",
        "jewel",
        "tp",
        "rp",
        "carrot",
        "paid",
    )
    return any(token in screen for token in danger_tokens)


def _planned_tap(result: dict[str, Any]) -> bool:
    decision = result.get("decision")
    return isinstance(decision, dict) and decision.get("action") == "tap"


def _visible_text_is_final_phase(visible_text: Any) -> bool:
    text = str(visible_text or "")
    return any(token in text for token in ("还剩", "结束", "荣耀女神杯"))


def _training_menu_precheck_accepts(screenshot_path: Any) -> bool:
    if screenshot_path is None:
        return False
    try:
        from core.training_menu_precheck import TrainingMenuPrechecker

        return bool(TrainingMenuPrechecker().check(screenshot_path).accepted)
    except Exception:
        return False
