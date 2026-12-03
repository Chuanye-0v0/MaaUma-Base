"""Execute verified training and the Mei outing handoff."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence


def execute_training(
    hooks,
    self,
    *,
    target: str,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
    post_action_skip_taps: int = 0,
    settle_seconds: float = 0.7,
    safety_screenshot_dir: str | Path | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    structured_action_guard: Any | None = None,
) -> dict[str, Any]:
    if target not in hooks.TRAINING_TYPES:
        return {
            "performed": False,
            "target": target,
            "reason": "invalid_training_target",
            "tap_plan": [],
        }

    tap_plan = self._tap_plan(target, post_action_skip_taps)
    ok, reason = hooks.validate_training_execution_gate(
        mode=mode,
        execute_training_confirm=execute_training_confirm,
        confirm_token=confirm_token,
        max_turns=max_turns,
    )
    if not ok:
        return {
            "performed": False,
            "target": target,
            "reason": reason,
            "tap_plan": tap_plan,
        }
    if mode == "dry-run":
        return {
            "performed": False,
            "target": target,
            "reason": "dry_run",
            "tap_plan": tap_plan,
        }

    adb = self.adb_factory()
    if not adb.connect():
        return {
            "performed": False,
            "target": target,
            "reason": "adb_connect_failed",
            "tap_plan": tap_plan,
        }
    screen_size = self._resolve_screen_size(adb)
    if screen_size not in hooks.SUPPORTED_EXECUTION_SCREEN_SIZES:
        return {
            "performed": False,
            "target": target,
            "reason": f"unsupported_screen_size:{screen_size}",
            "tap_plan": tap_plan,
            **self._execution_context(screen_size),
        }
    tap_plan = self._tap_plan_with_device_points(tap_plan, screen_size)

    safety_checks: list[dict[str, Any]] = []
    fresh_frames: list[FreshFrameEvidence] = []
    structured_post_action_frame: dict[str, Any] | None = None
    precheck_path = self._capture_safety_frame(
        adb,
        "precheck",
        target,
        safety_screenshot_dir=safety_screenshot_dir,
    )
    precheck = self.execution_verifier.precheck(precheck_path)
    ordinary_larc = (self.scenario == 'larc'
                     and type(self.execution_verifier) is hooks.DefaultTrainingExecutionVerifier)
    if ordinary_larc:
        precheck = hooks._ordinary_larc_training_visual_check(precheck)
    safety_checks.append(self._verification_record("precheck", precheck, precheck_path))
    if not getattr(precheck, "accepted", False):
        return {
            "performed": False,
            "target": target,
            "reason": f"precheck_rejected:{getattr(precheck, 'reason', 'unknown')}",
            **hooks.precheck_page_handoff(precheck, precheck_path),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    target_path = precheck_path
    if (
        getattr(precheck, "selected_tab", None) != target
        or hooks._precheck_requires_target_tab_normalization(
            precheck,
            target=target,
        )
    ):
        tab_tap = tap_plan[0]
        outcome = self._perform_controlled_tap(
            adb=adb,
            tap=tab_tap,
            target=target,
            control_driver=control_driver,
            safety_screenshot_dir=safety_screenshot_dir,
            settle_seconds=settle_seconds,
        )
        if outcome is not None and outcome.get("continue") is not True:
            return self._tap_outcome_result(
                outcome,
                target=target,
                tap_plan=tap_plan,
                fresh_frames=fresh_frames,
                safety_checks=safety_checks,
                **self._execution_context(screen_size),
            )
        self._append_fresh_frame(fresh_frames, outcome)
        self._append_structured_action_safety(
            safety_checks,
            outcome,
        )
        target_path = self._capture_safety_frame(
            adb,
            "target_tab",
            target,
            safety_screenshot_dir=safety_screenshot_dir,
        )
    target_check = self.execution_verifier.verify_target_tab(target, target_path)
    if ordinary_larc:
        target_check = hooks._ordinary_larc_training_visual_check(target_check, expected_tab=target)
    safety_checks.append(
        self._verification_record("target_tab", target_check, target_path)
    )
    if not getattr(target_check, "accepted", False):
        return {
            "performed": False,
            "target": target,
            "reason": (
            "target_tab_precheck_rejected:"
                f"{getattr(target_check, 'reason', 'unknown')}"
            ),
            **hooks.precheck_page_handoff(target_check, target_path, navigation_attempted=bool(fresh_frames)),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    target_bytes = target_path.read_bytes()
    if not target_bytes:
        return {
            "performed": False,
            "target": target,
            "reason": "target_tab_source_empty",
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }
    decide_receipt_source = {
        "action_id": "training.execute",
        "action_state": "training_menu",
        "coordinate_name": f"training_menu.{target}_decide",
        "source_path": str(target_path.resolve()),
        "source_sha256": hooks.hashlib.sha256(target_bytes).hexdigest(),
    }

    for tap_index, tap in enumerate(tap_plan[1:], start=1):
        outcome = self._perform_controlled_tap(
            adb=adb,
            tap=tap,
            target=target,
            control_driver=control_driver,
            safety_screenshot_dir=safety_screenshot_dir,
            settle_seconds=settle_seconds,
            structured_action_guard=(
                structured_action_guard
                if tap_index == 1
                else None
            ),
        )
        if outcome is not None and outcome.get("continue") is not True:
            return self._tap_outcome_result(
                outcome,
                target=target,
                tap_plan=tap_plan,
                fresh_frames=fresh_frames,
                safety_checks=safety_checks,
                **self._execution_context(screen_size),
            )
        self._append_fresh_frame(fresh_frames, outcome)
        self._append_structured_action_safety(
            safety_checks,
            outcome,
        )
        if tap_index == 1 and isinstance(outcome, dict):
            _bind_decision_source(decide_receipt_source, outcome, target)
        if structured_action_guard is not None and tap_index == 1:
            structured_post_action_frame = (
                self._structured_post_action_frame_record(outcome)
            )
    return {
        "performed": True,
        "target": target,
        "reason": "executed",
        "tap_plan": tap_plan,
        "safety_checks": safety_checks,
        "route_action_receipt_source": decide_receipt_source,
        **self._fresh_frames_report(fresh_frames),
        **(
            {
                "structured_post_action_frame": (
                    structured_post_action_frame
                )
            }
            if structured_post_action_frame is not None
            else {}
        ),
        **self._execution_context(screen_size),
    }


def _bind_decision_source(receipt, outcome, target):
    pre_action = outcome.get("pre_action_frame")
    if isinstance(pre_action, dict) and pre_action.get("coordinate_name") == f"training_menu.{target}_decide":
        receipt["source_path"] = pre_action["source_path"]
        receipt["source_sha256"] = pre_action["source_sha256"]


def execute_mei_outing(self, *, packet, mode, execute_training_confirm, confirm_token,
                       max_turns, safety_screenshot_dir, control_driver=None,
                       structured_action_guard=None):
    if self.scenario != "larc" or structured_action_guard is not None:
        return {"performed": False, "reason": "mei_outing_requires_larc_local_policy", "tap_plan": []}
    from core.auto_trainer.larc_outing_route import MeiOutingRoute
    adb = (self.outing_adb_factory or self.adb_factory)()
    try:
        return MeiOutingRoute(adb=adb, safety=self.frame_safety_analyzer,
            gate=self.action_safety_gate, sleep_fn=self.sleep_fn, control_driver=control_driver).run(
                run_id=packet["source"]["run_session_id"], turn=packet["source"]["turn_index"],
                session_path=packet["session_path"], transition_path=packet["transition_session_path"],
                output_dir=safety_screenshot_dir, mode=mode, execute_training_confirm=execute_training_confirm,
                confirm_token=confirm_token, max_turns=max_turns, candidate=packet)
    finally:
        if self.outing_adb_factory is not None and getattr(adb, "supports_in_memory_capture", False) is True:
            adb.close()
