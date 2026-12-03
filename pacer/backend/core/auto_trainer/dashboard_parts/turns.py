"""Assemble turn summaries and their action, decision and execution steps."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def summarize_turn(hooks, turn_dir: str | Path, *, workspace_root: str | Path) -> dict[str, Any]:
    path = hooks.Path(turn_dir)
    workspace = hooks.Path(workspace_root)
    game_state = hooks._summarize_game_state(path)
    display_title = hooks._calendar_display_title(game_state) or path.name
    return {
        "turn_id": path.name,
        "display_title": display_title,
        "display_subtitle": path.name,
        "path": hooks._rel(path, workspace),
        "game_state": game_state,
        "capture": hooks._summarize_capture(path, workspace),
        "decision": hooks._summarize_decision(path),
        "execution": hooks._summarize_execution(path),
        "routes": {name: hooks._summarize_route(path / name, workspace) for name in hooks.ROUTE_DIRS},
        "current_screenshot": hooks._current_screenshot(path, workspace),
        "task_steps": hooks._task_steps(path, workspace),
    }


def _summarize_game_state(hooks, turn_dir: Path) -> dict[str, Any]:
    state = hooks._load_json(turn_dir / "capture" / "state_context.json")
    if not isinstance(state, dict):
        state = {}
    sidecar = hooks._load_json(turn_dir / "capture" / "training_options.generated.json")
    if not isinstance(sidecar, dict):
        sidecar = {}
    manifest = hooks._load_json(turn_dir / "capture" / "execution_manifest.json")
    if not isinstance(manifest, dict):
        manifest = {}
    manifest_group = hooks._first_manifest_group(manifest)
    scenario = state.get("scenario_state") if isinstance(state.get("scenario_state"), dict) else {}
    current_stats = state.get("current_stats") if isinstance(state.get("current_stats"), dict) else {}
    turn_index = hooks._int_or_none(state.get("turn_index"))
    if turn_index is None:
        turn_index = hooks._int_or_none(state.get("current_turn"))
    if turn_index is None:
        turn_index = hooks._int_or_none(state.get("turn"))
    if turn_index is None:
        turn_index = hooks._int_or_none(sidecar.get("turn_index"))
    if turn_index is None:
        turn_index = hooks._int_or_none(hooks._get(sidecar, "state_context", "turn_index"))
    if turn_index is None:
        turn_index = hooks._int_or_none(manifest_group.get("turn_index"))
    if turn_index is None:
        turn_index = hooks._turn_index_from_name(turn_dir.name)
    game_calendar = (
        state.get("game_calendar")
        or state.get("calendar")
        or scenario.get("game_calendar")
        or sidecar.get("game_calendar")
        or hooks._get(sidecar, "state_context", "game_calendar")
        or manifest_group.get("game_calendar")
    )
    period_text = (
        hooks._calendar_period_text(game_calendar)
        or hooks._calendar_period_text(state.get("period_text") or state.get("period"))
        or hooks._calendar_period_text(scenario.get("period_text") or scenario.get("period"))
        or hooks._calendar_period_text(sidecar.get("period_text") or sidecar.get("period"))
        or hooks._calendar_period_text(hooks._get(sidecar, "state_context", "period_text"))
        or hooks._calendar_period_text(manifest_group.get("period_text") or manifest_group.get("period"))
    )
    return {
        "screen": state.get("screen"),
        "turn": hooks._int_or_none(state.get("turn")),
        "turn_index": turn_index,
        "period_text": period_text,
        "game_calendar": game_calendar,
        "action": (
            state.get("action")
            or sidecar.get("action")
            or hooks._get(sidecar, "decision", "action")
            or manifest_group.get("action")
        ),
        "vitality": hooks._int_or_none(state.get("vitality")),
        "mood": scenario.get("mood"),
        "fragment_count": hooks._int_or_none(scenario.get("fragment_count")),
        "fragment_state": scenario.get("fragment_state"),
        "current_stats": dict(current_stats),
    }


def _summarize_decision(hooks, turn_dir: Path) -> dict[str, Any]:
    data = hooks._load_first_json(
        turn_dir / "decision" / "turns" / "turn_000" / "decision.json",
        turn_dir / "decision.json",
    )
    if not isinstance(data, dict):
        return {}
    candidates = []
    for item in data.get("scored_candidates", [])[:10]:
        if not isinstance(item, dict):
            continue
        raw = item.get("raw_candidate") if isinstance(item.get("raw_candidate"), dict) else {}
        candidates.append(
            {
                "action_id": item.get("action_id"),
                "training_type": item.get("training_type") or raw.get("training_type"),
                "action": item.get("action") or raw.get("action"),
                "target": item.get("target"),
                "score": item.get("score"),
                "rejected": item.get("rejected"),
                "rejected_reason": hooks._candidate_rejected_reason(item),
                "risk_flags": item.get("risk_flags") or [],
                "failure_rate": raw.get("failure_rate"),
            }
        )
    return {
        "action": data.get("action"),
        "target": data.get("target"),
        "confidence": data.get("confidence"),
        "reason": data.get("reason"),
        "risk_flags": data.get("risk_flags") or [],
        "scored_candidates": candidates,
    }


def _summarize_execution(hooks, turn_dir: Path) -> dict[str, Any]:
    data = hooks._load_first_json(
        turn_dir / "decision" / "turns" / "turn_000" / "execution.json",
        turn_dir / "execution.json",
    )
    if not isinstance(data, dict):
        return {}
    return {
        "performed": data.get("performed"),
        "target": data.get("target"),
        "reason": data.get("reason"),
        "tap_plan": data.get("tap_plan") or [],
        "screen_size": data.get("screen_size"),
        "coordinate_reference_size": data.get("coordinate_reference_size"),
        "safety_checks": hooks._summarize_safety_checks(data.get("safety_checks") or [], workspace=None),
        "safety_check_count": len(data.get("safety_checks") or []),
    }


def _summarize_route(hooks, route_dir: Path, workspace: Path) -> dict[str, Any]:
    if not route_dir.exists():
        return {"screenshot_count": 0, "last_screenshot": None}
    screenshots = sorted(route_dir.glob("*.png"))
    return {
        "screenshot_count": len(screenshots),
        "last_screenshot": hooks._rel(screenshots[-1], workspace) if screenshots else None,
        "screenshots": [hooks._rel(path, workspace) for path in screenshots[-8:]],
    }


def _current_screenshot(hooks, turn_dir: Path, workspace: Path) -> str | None:
    for route_name in reversed(hooks.ROUTE_DIRS):
        route = hooks._summarize_route(turn_dir / route_name, workspace)
        if route.get("last_screenshot"):
            return route["last_screenshot"]
    execution = hooks._load_first_json(
        turn_dir / "decision" / "turns" / "turn_000" / "execution.json",
        turn_dir / "execution.json",
    )
    if isinstance(execution, dict):
        checks = execution.get("safety_checks") or []
        for check in reversed(checks):
            image = check.get("image_path") if isinstance(check, dict) else None
            if image and hooks.Path(image).exists():
                return hooks._rel(hooks.Path(image), workspace)
    montage = turn_dir / "capture" / "five_tabs_montage.jpg"
    if montage.exists():
        return hooks._rel(montage, workspace)
    capture = hooks._summarize_capture(turn_dir, workspace)
    if capture.get("last_screenshot"):
        return capture["last_screenshot"]
    return None


def _task_steps(hooks, turn_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    capture = hooks._summarize_capture(turn_dir, workspace)
    decision = hooks._summarize_decision(turn_dir)
    execution = hooks._summarize_execution(turn_dir)
    routes = {name: hooks._summarize_route(turn_dir / name, workspace) for name in hooks.ROUTE_DIRS}
    steps: list[dict[str, Any]] = [
        {
            "phase": "capture",
            "label": "采集训练 Tab",
            "status": "ok" if capture.get("status") == "ok" else "warn",
            "reason": hooks._capture_step_reason(capture),
            "screenshot": capture.get("montage") or capture.get("last_screenshot"),
        },
        {
            "phase": "recognize",
            "label": "识别训练收益",
            "status": "ok" if capture.get("option_count") else "warn",
            "reason": f"{capture.get('option_count', 0)} 个候选",
            "screenshot": capture.get("montage") or capture.get("last_screenshot"),
        },
        {
            "phase": "decide",
            "label": "AI 决策",
            "status": "ok" if decision.get("action") else "pending",
            "reason": decision.get("reason") or "-",
            "next_action": {
                "action": decision.get("action"),
                "target": decision.get("target"),
                "confidence": decision.get("confidence"),
            },
        },
        {
            "phase": "execute",
            "label": "点击执行",
            "status": "ok" if execution.get("performed") else "pending",
            "reason": execution.get("reason") or "-",
            "next_action": hooks._first_tap(execution.get("tap_plan") or []),
            "recognition": hooks._last_safety_check(execution.get("safety_checks") or []),
        },
    ]
    for name, route in routes.items():
        if route.get("screenshot_count"):
            steps.append(
                {
                    "phase": name,
                    "label": hooks._route_label(name),
                    "status": "ok",
                    "reason": f"{route.get('screenshot_count', 0)} 张截图",
                    "screenshot": route.get("last_screenshot"),
                }
            )
    return steps


def _capture_step_reason(capture: dict[str, Any]) -> str:
    reason = capture.get("status_reason") or f"{capture.get('option_count', 0)} training options"
    screenshot_count = capture.get("screenshot_count") or 0
    if screenshot_count:
        return f"{reason} · {screenshot_count}张截图"
    return reason


def _summarize_safety_checks(hooks, checks: Any, workspace: Path | None) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    if not isinstance(checks, list):
        return summaries
    for check in checks:
        if not isinstance(check, dict):
            continue
        evidence = check.get("evidence") if isinstance(check.get("evidence"), dict) else {}
        image = check.get("image_path")
        if workspace is not None and image and hooks.Path(str(image)).exists():
            image = hooks._rel(hooks.Path(str(image)), workspace)
        summaries.append(
            {
                "label": check.get("label"),
                "accepted": check.get("accepted"),
                "reason": check.get("reason"),
                "selected_tab": check.get("selected_tab"),
                "failures": check.get("failures") or [],
                "image_path": image,
                "perception": evidence.get("perception") if isinstance(evidence, dict) else None,
                "selected_tab_detection": (
                    evidence.get("selected_tab_detection") if isinstance(evidence, dict) else None
                ),
            }
        )
    return summaries


def _first_tap(tap_plan: Any) -> dict[str, Any] | None:
    if not isinstance(tap_plan, list) or not tap_plan:
        return None
    tap = tap_plan[0]
    return tap if isinstance(tap, dict) else None


def _last_safety_check(checks: Any) -> dict[str, Any] | None:
    if not isinstance(checks, list) or not checks:
        return None
    check = checks[-1]
    return check if isinstance(check, dict) else None


def _route_label(name: str) -> str:
    return {
        "advance": "安全推进",
        "race_route": "比赛路线",
        "event_choice": "事件选择",
        "speed_toggle": "加速确认",
    }.get(name, name)
