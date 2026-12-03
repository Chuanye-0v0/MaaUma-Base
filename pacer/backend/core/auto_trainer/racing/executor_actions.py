"""Execution gates, inspection navigation and verified race-list swipes."""
from __future__ import annotations


def execution_guard(hooks, self, ctx):
    mode = ctx.mode
    execute = ctx.execute
    confirm_token = ctx.confirm_token
    session = ctx.session
    screenshot_path = ctx.screenshot_path
    wait_seconds = ctx.wait_seconds
    packet = ctx.packet
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    if decision.get("action") == "wait":
        if mode == "dry-run":
            return {
                "performed": False,
                "reason": "dry_run",
                "decision": decision,
                **safety_evidence,
            }
        self.sleep_fn(max(0.0, float(wait_seconds)))
        return {
            "performed": True,
            "reason": str(decision.get("reason", "wait")),
            "decision": decision,
            **safety_evidence,
        }
    if decision.get("action") == "handoff":
        if (not hooks.is_route_handoff(decision) or packet.dangerous
                or hooks.hashlib.sha256(screenshot_path.read_bytes()).hexdigest() != packet.source_image_sha256):
            return {"performed": False, "reason": "race_handoff_unverified",
                    "decision": decision, **safety_evidence}
        return {"performed": False, "reason": decision["reason"], "decision": decision,
                **safety_evidence}
    if decision.get("action") not in {"tap", "swipe"}:
        return {
            "performed": False,
            "reason": str(decision.get("reason", "stop")),
            "decision": decision,
            **safety_evidence,
        }
    if mode == "dry-run":
        return {
            "performed": False,
            "reason": "dry_run",
            "decision": decision,
            **safety_evidence,
        }
    if not execute:
        return {
            "performed": False,
            "reason": "execute",
            "decision": decision,
            **safety_evidence,
        }
    if confirm_token != hooks.RACE_ROUTE_CONFIRM_TOKEN:
        return {
            "performed": False,
            "reason": "confirm_token",
            "decision": decision,
            **safety_evidence,
        }
    if (
        decision.get("larc_exchange_verification") is not None
        or decision.get("target_race_verification") is not None
        or decision.get("locked_target_verification") is not None
        or decision.get("consume_target_race_verification")
        or decision.get("scenario_final_verification") is not None
        or decision.get("consume_scenario_final_verification")
        or decision.get("fan_goal_recommendation_verification") is not None
        or decision.get("consume_fan_goal_recommendation_verification")
        or decision.get("fan_goal_shortfall_selected_verification") is not None
        or decision.get("consume_fan_goal_shortfall_selected_verification")
        or decision.get("wbc_hub_verification") is not None
        or decision.get("consume_wbc_hub_verification")
        or decision.get("gur_race_verification") is not None
        or decision.get("consume_gur_race_verification")
    ) and session is None:
        return {
            "performed": False,
            "reason": "race_session_required",
            "decision": decision,
            **safety_evidence,
        }
    if decision.get("consume_fan_goal_shortfall_selected_verification"):
        assert session is not None
        if session.fan_goal_shortfall_selected_verification() is None:
            return {
                "performed": False,
                "reason": "fan_goal_shortfall_selected_verification_required",
                "decision": decision,
                **safety_evidence,
            }

    if hooks.hashlib.sha256(screenshot_path.read_bytes()).hexdigest() != packet.source_image_sha256:
        return {
            "performed": False,
            "reason": "frame_safety_sha_mismatch",
            "decision": decision,
            **safety_evidence,
        }
    return None


def execute_inspection(self, ctx):
    session = ctx.session
    screenshot_path = ctx.screenshot_path
    settle_seconds = ctx.settle_seconds
    transition_preflight = ctx.transition_preflight
    adb = ctx.adb
    packet = ctx.packet
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    tap = decision["tap"]
    source = {"action_id": tap["coordinate_name"], "coordinate_name": tap["coordinate_name"],
              "action_state": ("main_menu" if session.inspection_phase == "new" else
                               "modal" if tap["coordinate_name"] == "safe_advance.race_recommendation_top_confirm" else "race_list"),
              "source_path": str(screenshot_path.resolve(strict=True)),
              "source_sha256": packet.source_image_sha256}
    try:
        if transition_preflight is None:
            raise ValueError("transition_preflight_required")
        transition_preflight(source)
    except Exception as exc:
        return {"performed": False, "reason": f"race_inspection:preflight:{exc}",
                "decision": decision, **safety_evidence}
    try:
        outcome = adb.tap(tap["x"], tap["y"], scaled=bool(tap.get("scaled", False)))
    except Exception as exc:
        return {"performed": False, "reason": "race_inspection:tap_outcome_unknown",
                "error": f"{type(exc).__name__}: {exc}", "decision": decision, **safety_evidence}
    if outcome is not True:
        return {"performed": False, "reason": "race_inspection:tap_outcome_failed" if outcome is False else "race_inspection:tap_outcome_unknown",
                "decision": decision, **safety_evidence}
    session.inspection_phase = ("opened" if session.inspection_phase == "new" else
                                "confirmed" if tap["coordinate_name"] == "safe_advance.race_recommendation_top_confirm" else "returned")
    session.inspection_source_sha256 = packet.source_image_sha256
    self.sleep_fn(max(0.0, float(settle_seconds)))
    return {"performed": True, "tap_performed": True, "reason": decision["reason"],
            "decision": decision, "route_action_receipt_source": source, **safety_evidence}


def execute_scan(hooks, self, ctx):
    session = ctx.session
    screenshot_path = ctx.screenshot_path
    settle_seconds = ctx.settle_seconds
    adb = ctx.adb
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    if session is None:
        return {
            "performed": False,
            "reason": "race_session_required",
            "decision": decision,
            **safety_evidence,
        }
    gesture = decision.get("gesture")
    if not isinstance(gesture, dict):
        return {
            "performed": False,
            "reason": "race_list_scan_gesture_required",
            "decision": decision,
            **safety_evidence,
        }
    scan_image = hooks.cv2.imread(str(screenshot_path), hooks.cv2.IMREAD_COLOR)
    expected_gesture = (
        {
            "x1": int(round(scan_image.shape[1] * 0.50)),
            "y1": int(round(scan_image.shape[0] * 0.76)),
            "x2": int(round(scan_image.shape[1] * 0.50)),
            "y2": int(round(scan_image.shape[0] * 0.55)),
            "duration_ms": 450,
        }
        if scan_image is not None
        else None
    )
    if (
        expected_gesture is None
        or gesture.get("coordinate_name")
        != "race_list.scan_for_visible_g1"
        or gesture.get("direction") != "up"
        or gesture.get("scaled") is not False
        or any(
            type(gesture.get(key)) is not int
            or gesture.get(key) != value
            for key, value in expected_gesture.items()
        )
    ):
        return {
            "performed": False,
            "reason": "race_list_scan_gesture_invalid",
            "decision": decision,
            **safety_evidence,
        }
    scan_evidence = (
        decision.get("evidence", {}).get("race_list_scan")
        if isinstance(decision.get("evidence"), dict)
        else None
    )
    if (
        not isinstance(scan_evidence, dict)
        or scan_evidence.get("source")
        != "race_list.viewport_pixels"
        or scan_evidence.get("max_scans") != 2
        or scan_evidence.get("viewport_sha256")
        != hooks.RaceRoutePlanner._race_list_viewport_sha256(scan_image)
    ):
        return {
            "performed": False,
            "reason": "race_list_scan_viewport_sha_mismatch",
            "decision": decision,
            **safety_evidence,
        }
    try:
        session.stage_race_list_scan(decision)
    except ValueError as exc:
        return {
            "performed": False,
            "reason": str(exc),
            "decision": decision,
            **safety_evidence,
        }
    adb.swipe(
        int(gesture["x1"]),
        int(gesture["y1"]),
        int(gesture["x2"]),
        int(gesture["y2"]),
        duration_ms=int(gesture["duration_ms"]),
        scaled=bool(gesture.get("scaled", False)),
    )
    if settle_seconds > 0:
        self.sleep_fn(max(0.0, float(settle_seconds)))
    return {
        "performed": True,
        "reason": str(decision["reason"]),
        "decision": decision,
        **safety_evidence,
    }
