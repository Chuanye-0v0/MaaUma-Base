"""Execute ordinary training and the final-phase training policy."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..orchestrator import AutonomousOrchestratorPolicy, TrainingTurnState


def _run_training(
    self,
    report: dict[str, Any],
    *,
    state: TrainingTurnState,
    policy: AutonomousOrchestratorPolicy,
    mode: str,
    max_turns: int,
    min_decision_confidence: float,
    sidecar_path: str | Path | None,
    screen_label: str = "training_menu",
    completed_stop_reason: str = "turn_completed",
) -> dict[str, Any]:
    result = self.routes.run_training_turn(
        state,
        mode=mode,
        execute_training_confirm=policy.execute_training_confirm,
        confirm_token=policy.training_confirm_token,
        max_turns=max_turns,
        min_decision_confidence=min_decision_confidence,
    )
    execution = result.get("execution", {}) if isinstance(result, dict) else {}
    decision = result.get("decision", {}) if isinstance(result, dict) else {}
    reason = str(execution.get("reason") or decision.get("reason") or "turn_completed")
    performed = bool(execution.get("performed"))
    report["steps"].append(
        {
            "step": len(report["steps"]) + 1,
            "tool": "training_loop",
            "screen": screen_label,
            "action": decision.get("action"),
            "decision": decision,
            "execution": execution,
            "reason": reason,
            "sidecar_path": str(sidecar_path) if sidecar_path is not None else None,
        }
    )
    if performed:
        report["turns_completed"] = 1
        return self._finish(report, status="completed", stop_reason=completed_stop_reason)
    return self._finish(
        report,
        status="stopped",
        stop_reason=reason,
        next_recommendation=self._recommendation_for_stop(reason),
    )


def _run_final_phase_policy(
    self,
    report: dict[str, Any],
    *,
    screen: str,
    state: TrainingTurnState | None,
    screenshot_path: str | Path | None,
) -> dict[str, Any]:
    decision = self._final_phase_decision(screen=screen, state=state)
    report["steps"].append(
        {
            "step": len(report["steps"]) + 1,
            "tool": "final_phase_policy",
            "screen": screen,
            "action": decision["action"],
            "target": decision.get("target"),
            "reason": decision["reason"],
            "tap_plan": decision["tap_plan"],
            "screenshot_path": str(screenshot_path) if screenshot_path is not None else None,
            "evidence": decision["evidence"],
        }
    )
    return self._finish(
        report,
        status="stopped",
        stop_reason="final_phase_action_planned",
        next_recommendation="review_planned_final_phase_action",
    )


def _final_phase_decision(
    hooks,
    self,
    *,
    screen: str,
    state: TrainingTurnState | None,
) -> dict[str, Any]:
    vitality = state.vitality if state is not None else None
    if vitality is not None and vitality < 35:
        return {
            "action": "rest",
            "target": None,
            "reason": "final_phase_low_vitality_rest",
            "tap_plan": self._final_phase_rest_tap_plan(screen),
            "evidence": {"vitality": vitality},
        }

    if screen in hooks.FINAL_PHASE_MAIN_SCREENS:
        return {
            "action": "enter_training",
            "target": None,
            "reason": "final_phase_enter_training_from_main_menu",
            "tap_plan": [self._tap_record("main_menu", "training")],
            "evidence": {"vitality": vitality},
        }

    target = self._best_final_phase_target(state)
    return {
        "action": "train",
        "target": target,
        "reason": "final_phase_training_menu_conservative_train",
        "tap_plan": [
            self._tap_record("training_menu", target),
            self._tap_record("training_menu", f"{target}_decide"),
        ],
        "evidence": {"vitality": vitality, "fallback_target": target},
    }


def _final_phase_rest_tap_plan(hooks, self, screen: str) -> list[dict[str, Any]]:
    if screen in hooks.FINAL_PHASE_TRAINING_SCREENS:
        return [
            self._tap_record("training_menu", "back"),
            self._tap_record("main_menu", "rest"),
        ]
    return [self._tap_record("main_menu", "rest")]


def _best_final_phase_target(self, state: TrainingTurnState | None) -> str:
    if state is None or not state.training_options:
        return "wisdom"
    scored = [
        (candidate.total_gain(), candidate.confidence, candidate.training_type)
        for candidate in state.training_options
        if candidate.failure_rate is None or candidate.failure_rate <= 30
    ]
    if not scored:
        return "wisdom"
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return scored[0][2]


def _tap_record(hooks, section: str, name: str) -> dict[str, Any]:
    x, y = hooks.CoordinateConfig().point(section, name)
    return {
        "coordinate_name": f"{section}.{name}",
        "x": x,
        "y": y,
        "scaled": True,
    }
