"""Record autonomous steps, stop reasons and recommendations."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def stop_for_resource_prompt(
    orchestrator,
    report: dict[str, Any],
    screen_text: dict[str, Any],
    screenshot_path: str | Path | None,
) -> dict[str, Any]:
    report["steps"].append(
        {
            "step": 1,
            "tool": "screen_text_safety",
            "screen": "resource_prompt",
            "action": None,
            "reason": "resource_prompt",
            "screenshot_path": str(screenshot_path) if screenshot_path is not None else None,
            "result": {"screen_text": screen_text},
        }
    )
    return orchestrator._finish(
        report,
        status="stopped",
        stop_reason="resource_prompt",
        next_recommendation="manual_review_required",
    )


def _append_tool_step(
    self,
    report: dict[str, Any],
    *,
    tool: str,
    screen: str,
    image_path: Path,
    result: dict[str, Any],
    reason: str,
) -> None:
    decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
    report["steps"].append(
        {
            "step": len(report["steps"]) + 1,
            "tool": tool,
            "screen": screen,
            "action": decision.get("action"),
            "reason": reason,
            "screenshot_path": str(image_path),
            "decision": decision,
            "result": result,
        }
    )


def _base_report(
    self,
    *,
    mode: str,
    max_turns: int,
    min_decision_confidence: float,
    screenshot_path: str | Path | None,
    sidecar_path: str | Path | None,
) -> dict[str, Any]:
    return {
        "is_valid": True,
        "status": "running",
        "run_dir": str(self.run_dir),
        "mode": mode,
        "turns_requested": int(max_turns),
        "turns_completed": 0,
        "min_decision_confidence": float(min_decision_confidence),
        "screenshot_path": str(screenshot_path) if screenshot_path is not None else None,
        "sidecar_path": str(sidecar_path) if sidecar_path is not None else None,
        "steps": [],
        "stop_reason": None,
        "next_recommendation": None,
    }


def _finish(
    hooks,
    self,
    report: dict[str, Any],
    *,
    status: str,
    stop_reason: str,
    next_recommendation: str | None = None,
) -> dict[str, Any]:
    report["status"] = status
    report["stop_reason"] = stop_reason
    if next_recommendation is not None:
        report["next_recommendation"] = next_recommendation
    elif report.get("next_recommendation") is None:
        report["next_recommendation"] = self._recommendation_for_stop(stop_reason)
    self.run_dir.mkdir(parents=True, exist_ok=True)
    (self.run_dir / "autonomous_run_report.json").write_text(
        hooks.json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report


def _recommendation_for_stop(reason: str) -> str:
    if reason in {"turn_completed"}:
        return "rerun_next_turn"
    if reason == "skill_acquisition_handoff":
        return "run_skill_acquisition_handoff"
    if reason == "final_phase_turn_completed":
        return "rerun_final_phase_until_ending"
    if reason == "final_phase_action_planned":
        return "review_planned_final_phase_action"
    if reason in {"dry_run", "execute", "confirm_token"}:
        return "review_planned_action_before_live_execute"
    if "confidence" in reason:
        return "manual_review_training_decision"
    if "choose_not_allowed" in reason:
        return "rerun_with_allow_choose_event_if_intended"
    if "not_allowed" in reason or "confirm_not_allowed" in reason:
        return "rerun_with_explicit_allow_flag_if_intended"
    return "manual_review_required"
