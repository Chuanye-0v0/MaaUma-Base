"""Control individual taps and record their verification frames."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence


def _perform_controlled_tap(
    hooks,
    self,
    *,
    adb: Any,
    tap: dict[str, Any],
    target: str,
    control_driver: CooperativeRunnerDriver | None,
    safety_screenshot_dir: str | Path | None,
    settle_seconds: float,
    structured_action_guard: Any | None = None,
) -> dict[str, Any] | None:
    structured_safety: dict[str, Any] | None = None
    pre_action_frame: dict[str, Any] | None = None
    if control_driver is not None:
        try:
            control_driver.reach("before_tap")
        except hooks.ControlledStop:
            return {
                "continue": False,
                "performed": False,
                "reason": "control_stop_before_tap",
            }

    if structured_action_guard is not None:
        try:
            frame_path = self._capture_safety_frame(
                adb,
                "structured_pre_tap",
                target,
                safety_screenshot_dir=safety_screenshot_dir,
            )
            frame_bytes = frame_path.read_bytes()
            if not frame_bytes:
                return {
                    "continue": False,
                    "performed": False,
                    "reason": "structured_execution_frame_empty",
                }
            structured_safety = structured_action_guard.authorize(
                frame_path=frame_path,
                coordinate_name=tap.get("coordinate_name"),
            )
            if (
                isinstance(structured_safety, dict)
                and structured_safety.get("allowed") is True
            ):
                pre_action_frame = {
                    "coordinate_name": tap.get("coordinate_name"),
                    "source_path": str(frame_path.resolve()),
                    "source_sha256": hooks.hashlib.sha256(frame_bytes).hexdigest(),
                }
        except Exception:
            structured_safety = {
                "allowed": False,
                "reason": "structured_execution_guard_failed",
            }
        if (
            not isinstance(structured_safety, dict)
            or structured_safety.get("allowed") is not True
        ):
            reason = (
                str(structured_safety.get("reason"))
                if isinstance(structured_safety, dict)
                and structured_safety.get("reason")
                else "structured_execution_guard_rejected"
            )
            return {
                "continue": False,
                "performed": False,
                "reason": reason,
                "structured_action_safety": structured_safety,
            }

    tap_ok = hooks.tap_without_settle(adb, tap["x"], tap["y"], scaled=tap.get("scaled", False))
    if tap_ok is not True:
        return {
            "continue": False,
            "performed": False,
            "reason": "adb_tap_outcome_unknown",
        }
    self.sleep_fn(settle_seconds)
    if control_driver is None and structured_safety is None:
        return None

    try:
        frame_path = self._capture_safety_frame(
            adb,
            "post_tap_fresh",
            target,
            safety_screenshot_dir=safety_screenshot_dir,
        )
        frame_bytes = frame_path.read_bytes()
    except Exception:
        return {
            "continue": False,
            "performed": True,
            "reason": "post_tap_fresh_frame_capture_failed",
        }
    if not frame_bytes:
        return {
            "continue": False,
            "performed": True,
            "reason": "post_tap_fresh_frame_empty",
        }
    evidence = hooks.FreshFrameEvidence(
        path=str(frame_path),
        sha256=hooks.hashlib.sha256(frame_bytes).hexdigest(),
        captured_at=self.wall_clock(),
    )
    if control_driver is not None:
        try:
            control_driver.after_fresh_frame(evidence)
        except hooks.ControlledStop:
            return {
                "continue": False,
                "performed": True,
                "reason": "control_stop_after_fresh_frame",
                "fresh_frame": evidence,
            }
    return {
        "continue": True,
        "performed": True,
        "fresh_frame": evidence,
        **(
            {"pre_action_frame": pre_action_frame}
            if pre_action_frame is not None
            else {}
        ),
        **(
            {"structured_action_safety": structured_safety}
            if structured_safety is not None
            else {}
        ),
    }


def _tap_outcome_result(
    hooks, /,
    cls,
    outcome: dict[str, Any],
    *,
    target: str | None,
    tap_plan: list[dict[str, Any]],
    fresh_frames: list[FreshFrameEvidence],
    **extra: Any,
) -> dict[str, Any]:
    all_frames = list(fresh_frames)
    latest = outcome.get("fresh_frame")
    if isinstance(latest, hooks.FreshFrameEvidence):
        all_frames.append(latest)
    result = {
        "performed": (
            False
            if outcome.get("reason") == "adb_tap_outcome_unknown"
            else bool(all_frames) or outcome.get("performed") is True
        ),
        "target": target,
        "reason": str(outcome["reason"]),
        "tap_plan": tap_plan,
        **extra,
    }
    structured_action_safety = outcome.get(
        "structured_action_safety"
    )
    if isinstance(structured_action_safety, dict):
        result["structured_action_safety"] = (
            structured_action_safety
        )
    if all_frames:
        result["fresh_frames"] = [cls._fresh_frame_record(item) for item in all_frames]
    return result


def _append_structured_action_safety(
    safety_checks: list[dict[str, Any]],
    outcome: dict[str, Any] | None,
) -> None:
    if not isinstance(outcome, dict):
        return
    structured = outcome.get("structured_action_safety")
    if isinstance(structured, dict):
        safety_checks.append(
            {
                "label": "structured_action_safety",
                **structured,
            }
        )


def _fresh_frame_record(evidence: FreshFrameEvidence) -> dict[str, Any]:
    return {
        "path": evidence.path,
        "sha256": evidence.sha256,
        "captured_at": evidence.captured_at,
    }


def _structured_post_action_frame_record(
    hooks,
    cls,
    outcome: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if not isinstance(outcome, dict):
        return None
    evidence = outcome.get("fresh_frame")
    safety = outcome.get("structured_action_safety")
    if (
        not isinstance(evidence, hooks.FreshFrameEvidence)
        or not isinstance(safety, dict)
    ):
        return None
    return {
        **cls._fresh_frame_record(evidence),
        "structured_action_safety": dict(safety),
    }


def _append_fresh_frame(
    hooks,
    fresh_frames: list[FreshFrameEvidence],
    outcome: dict[str, Any] | None,
) -> None:
    if outcome is None:
        return
    evidence = outcome.get("fresh_frame")
    if isinstance(evidence, hooks.FreshFrameEvidence) and outcome.get("continue") is True:
        fresh_frames.append(evidence)


def _fresh_frames_report(
    cls, fresh_frames: list[FreshFrameEvidence]
) -> dict[str, Any]:
    if not fresh_frames:
        return {}
    return {
        "fresh_frames": [cls._fresh_frame_record(item) for item in fresh_frames]
    }


def _capture_safety_frame(
    hooks,
    self,
    adb: Any,
    label: str,
    target: str,
    *,
    safety_screenshot_dir: str | Path | None,
) -> Path:
    screenshot_dir = (
        hooks.Path(safety_screenshot_dir)
        if safety_screenshot_dir is not None
        else self.screenshot_dir
    )
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(hooks.time.time() * 1000)
    stem = f"ug_parent_{stamp}_{target}_{label}"
    if len(str((screenshot_dir / f"{stem}.png").absolute())) >= 240:
        # Leave room for the verifier's normalized image suffix on Windows.
        # Target and phase remain recorded in the execution report.
        stem = f"{stamp:x}"
    path = screenshot_dir / f"{stem}.png"
    suffix = 1
    while path.exists():
        path = screenshot_dir / f"{stem}_{suffix}.png"
        suffix += 1
    adb.screenshot(str(path))
    return path


def _verification_record(label: str, result: Any, image_path: Path) -> dict[str, Any]:
    return {
        "label": label,
        "accepted": bool(getattr(result, "accepted", False)),
        "reason": str(getattr(result, "reason", "unknown")),
        "selected_tab": getattr(result, "selected_tab", None),
        "failures": list(getattr(result, "failures", []) or []),
        "image_path": str(image_path),
        "evidence": getattr(result, "evidence", {}) or {},
    }


def _main_menu_verification_record(self, image_path: Path) -> dict[str, Any]:
    try:
        observation = self.main_menu_analyzer(image_path.read_bytes())
    except (OSError, ValueError, TypeError):
        observation = {}
    fields = observation.get("fields", {}) if isinstance(observation, dict) else {}
    screen_field = fields.get("screen", {}) if isinstance(fields, dict) else {}
    screen = screen_field.get("value") if isinstance(screen_field, dict) else None
    valid_for_training = bool(
        observation.get("numeric_state_complete", observation.get("valid_for_training", False))
        if isinstance(observation, dict)
        else False
    )
    accepted = screen == "main_menu" and valid_for_training
    return {
        "label": "main_menu",
        "accepted": accepted,
        "reason": "main_menu_verified" if accepted else "main_menu_not_verified",
        "screen": screen,
        "valid_for_training": valid_for_training,
        "image_path": str(image_path),
        "evidence": observation if isinstance(observation, dict) else {},
    }


def _main_menu_vitality_percent(observation: Any) -> float | None:
    if not isinstance(observation, dict):
        return None
    fields = observation.get("fields")
    if not isinstance(fields, dict):
        return None
    vitality = fields.get("vitality")
    if not isinstance(vitality, dict) or vitality.get("abstained") is True:
        return None
    value = vitality.get("value")
    if isinstance(value, dict):
        percent = value.get("percent")
        if isinstance(percent, (int, float)) and not isinstance(percent, bool):
            value = float(percent)
        else:
            ratio = value.get("ratio")
            if isinstance(ratio, (int, float)) and not isinstance(ratio, bool):
                value = float(ratio) * 100.0
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    percent = float(value)
    if not 0.0 <= percent <= 100.0:
        return None
    return round(percent, 4)
