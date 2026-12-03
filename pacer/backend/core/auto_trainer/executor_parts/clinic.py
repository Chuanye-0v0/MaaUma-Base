"""Run the clinic route and verify the return to the main menu."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence


def execute_clinic(
    hooks,
    self,
    *,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
    allow_clinic: bool,
    settle_seconds: float = 0.7,
    safety_screenshot_dir: str | Path | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    structured_action_guard: Any | None = None,
) -> dict[str, Any]:
    tap_plan = self._clinic_tap_plan()
    ok, reason = hooks.validate_training_execution_gate(
        mode=mode,
        execute_training_confirm=execute_training_confirm,
        confirm_token=confirm_token,
        max_turns=max_turns,
    )
    if not ok:
        return {
            "performed": False,
            "target": None,
            "reason": reason,
            "tap_plan": tap_plan,
        }
    if mode == "dry-run":
        return {
            "performed": False,
            "target": None,
            "reason": "dry_run",
            "tap_plan": tap_plan,
        }
    if not allow_clinic:
        return {
            "performed": False,
            "target": None,
            "reason": "goal_disallows_clinic",
            "tap_plan": tap_plan,
        }

    try:
        tap_plan = self._clinic_tap_plan(verified=True)
    except ValueError as exc:
        return {
            "performed": False,
            "target": None,
            "reason": str(exc),
            "tap_plan": tap_plan,
        }

    adb = self.adb_factory()
    if not adb.connect():
        return {
            "performed": False,
            "target": None,
            "reason": "adb_connect_failed",
            "tap_plan": tap_plan,
        }
    screen_size = self._resolve_screen_size(adb)
    if screen_size not in hooks.SUPPORTED_EXECUTION_SCREEN_SIZES:
        return {
            "performed": False,
            "target": None,
            "reason": f"unsupported_screen_size:{screen_size}",
            "tap_plan": tap_plan,
            **self._execution_context(screen_size),
        }
    tap_plan = self._tap_plan_with_device_points(tap_plan, screen_size)

    safety_checks: list[dict[str, Any]] = []
    fresh_frames: list[FreshFrameEvidence] = []
    precheck_path = self._capture_safety_frame(
        adb,
        "precheck",
        "clinic",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    precheck = self.execution_verifier.precheck(precheck_path)
    safety_checks.append(
        {
            **self._verification_record("precheck", precheck, precheck_path),
            "screen": "training_menu",
        }
    )
    if not getattr(precheck, "accepted", False):
        return {
            "performed": False,
            "target": None,
            "reason": f"precheck_rejected:{getattr(precheck, 'reason', 'unknown')}",
            **hooks.precheck_page_handoff(precheck, precheck_path),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    back_tap = tap_plan[0]
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap=back_tap,
        target="clinic",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=fresh_frames,
            safety_checks=safety_checks,
            **self._execution_context(screen_size),
        )
    self._append_fresh_frame(fresh_frames, outcome)

    main_menu_path = self._capture_safety_frame(
        adb,
        "main_menu",
        "clinic",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    main_menu_check = self._main_menu_verification_record(main_menu_path)
    safety_checks.append(main_menu_check)
    if not main_menu_check["accepted"]:
        return {
            "performed": False,
            "target": None,
            "reason": "main_menu_verification_rejected",
            **hooks.main_menu_page_handoff(main_menu_path),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    clinic_tap = tap_plan[1]
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap=clinic_tap,
        target="clinic",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
        structured_action_guard=structured_action_guard,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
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

    return _confirm_clinic(
        hooks, self, adb, screen_size, tap_plan, safety_checks, fresh_frames,
        safety_screenshot_dir, control_driver, settle_seconds,
    )


def _confirm_clinic(
    hooks, self, adb, screen_size, tap_plan, safety_checks, fresh_frames,
    safety_screenshot_dir, control_driver, settle_seconds,
):
    confirm_path = self._capture_safety_frame(
        adb,
        "confirm_modal",
        "clinic",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    confirm_verified, confirm_decision = self._verified_clinic_confirm(confirm_path)
    safety_checks.append(
        {
            "label": "clinic_confirm",
            "accepted": confirm_verified,
            "reason": (
                "clinic_confirm_verified"
                if confirm_verified
                else "clinic_confirm_modal_unverified"
            ),
            "image_path": str(confirm_path),
            "decision": confirm_decision,
        }
    )
    if not confirm_verified:
        return {
            "performed": False,
            "target": None,
            "reason": "clinic_confirm_modal_unverified",
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    try:
        clinic_confirm_coordinate = self.coordinates.require_verified(
            "clinic_confirm", "confirm"
        )
        if (
            clinic_confirm_coordinate["verification"].get("source_sha256")
            != hooks.CLINIC_CONFIRM_TEMPLATE_SHA256
        ):
            raise ValueError("clinic_confirm_fixture_sha_mismatch")
        confirm_x = int(clinic_confirm_coordinate["x"])
        confirm_y = int(clinic_confirm_coordinate["y"])
    except ValueError as exc:
        return {
            "performed": False,
            "target": None,
            "reason": str(exc),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._fresh_frames_report(fresh_frames),
            **self._execution_context(screen_size),
        }
    annotated_confirm_tap = self._tap_plan_with_device_points(
        [
            {
                "coordinate_name": "clinic_confirm.confirm",
                "x": confirm_x,
                "y": confirm_y,
                "scaled": True,
            }
        ],
        screen_size,
    )[0]
    tap_plan.append(annotated_confirm_tap)
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap={
            **annotated_confirm_tap,
            "x": annotated_confirm_tap["device_x"],
            "y": annotated_confirm_tap["device_y"],
            "scaled": False,
        },
        target="clinic",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=fresh_frames,
            safety_checks=safety_checks,
            **self._execution_context(screen_size),
        )
    self._append_fresh_frame(fresh_frames, outcome)

    for attempt in range(hooks.CLINIC_POST_VERIFY_ATTEMPTS):
        post_path = self._capture_safety_frame(
            adb,
            f"post_clinic_{attempt + 1}",
            "clinic",
            safety_screenshot_dir=safety_screenshot_dir,
        )
        post_check = self._main_menu_verification_record(post_path)
        post_check["label"] = "clinic_post_main_menu"
        post_check["attempt"] = attempt + 1
        safety_checks.append(post_check)
        if post_check["accepted"]:
            return {
                "performed": True,
                "target": None,
                "reason": "executed",
                "tap_plan": tap_plan,
                "safety_checks": safety_checks,
                **self._fresh_frames_report(fresh_frames),
                **self._execution_context(screen_size),
            }
        if attempt + 1 < hooks.CLINIC_POST_VERIFY_ATTEMPTS:
            self.sleep_fn(settle_seconds)
    return {
        "performed": False,
        "target": None,
        "reason": "clinic_post_verification_rejected",
        "tap_plan": tap_plan,
        "safety_checks": safety_checks,
        **self._execution_context(screen_size),
    }
