"""Live action authorization, transition handoff and tap submission."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from .executor_post_tap import _observe_tap_result


def _run_stage_execute_and_post_freeze(hooks, self, ctx: SimpleNamespace) -> dict[str, Any]:
    result = _handle_wait_or_stop(hooks, self, ctx)
    if result is not None:
        return result
    result = _authorize_live_tap(hooks, ctx)
    if result is not None:
        return result
    tap = ctx.decision["tap"]
    is_skip_toggle = (
        ctx.decision.get("reason") == "enable_bottom_skip_toggle"
        or tap.get("coordinate_name") == "safe_advance.bottom_skip_toggle"
    )
    result = _prepare_tap(hooks, ctx, tap, is_skip_toggle)
    if result is not None:
        return result
    adaptation_tap = str(tap.get("coordinate_name", "")).startswith("safe_advance.larc_adaptation_")
    result = _submit_tap(ctx, tap, adaptation_tap)
    if result is not None:
        return result
    return _observe_tap_result(hooks, self, ctx, tap, is_skip_toggle, adaptation_tap)


def _handle_wait_or_stop(hooks, self, ctx):
    mode = ctx.mode
    execute = ctx.execute
    scenario = ctx.scenario
    screenshot_path = ctx.screenshot_path
    wait_seconds = ctx.wait_seconds
    larc_adaptation_session = ctx.larc_adaptation_session
    adb = ctx.adb
    packet = ctx.packet
    decision = ctx.decision
    global_route_interrupt = ctx.global_route_interrupt
    larc_read_only_wait = ctx.larc_read_only_wait
    transition_view = ctx.transition_view
    transition_expected_states = ctx.transition_expected_states
    record_global_transition = ctx.record_global_transition
    safety_evidence = ctx.safety_evidence
    if decision.get("action") == "wait":
        if mode == "dry-run":
            return {
                "performed": False,
                "reason": "dry_run",
                "decision": decision,
                **safety_evidence,
            }
        if transition_view is not None and (
            not global_route_interrupt or record_global_transition
        ) and not larc_read_only_wait:
            transition_action_id = f"wait:{decision.get('reason', 'wait')}"
            if (
                decision.get("reason") == "training_action_animation_wait"
                and (transition_view.last_action_id
                    in {"training.execute", "safe_advance.rest_confirm", "safe_advance.rest_outing_confirm"}
                    or (scenario == "larc" and transition_view.last_action_id in {
                        "safe_advance.larc_ss_confirm", "wait:bottom_skip_double_enabled"}))
            ):
                transition_action_id = transition_view.last_action_id
            if (scenario == "larc" and decision.get("reason") in {"loading", "training_action_animation_wait"}
                    and transition_view.last_action_id in {
                        "safe_advance.larc_ss_confirm", "wait:larc_ss_animation"}):
                # The owner is still SS, but this is a wait, not another
                # confirmation input. Identical loading frames are normal.
                transition_action_id = "wait:larc_ss_animation"
            try:
                transition_view.commit_action(
                    transition_action_id,
                    expected_next_states=transition_expected_states,
                    source_sha256=packet.source_image_sha256,
                )
            except hooks.RouteTransitionError as exc:
                return {
                    "performed": False,
                    "reason": f"route_transition_commit:{exc}",
                    "decision": decision,
                    **safety_evidence,
                }
            safety_evidence["route_transition"] = transition_view.to_dict()
        if scenario == "larc" and getattr(adb, "supports_in_memory_capture", False) is True:
            safety_evidence["home_readiness_wait"] = self._wait_for_career_home(adb, wait_seconds)
        else:
            self.sleep_fn(max(0.0, float(wait_seconds)))
        return {
            "performed": True,
            "reason": str(decision.get("reason", "wait")),
            "decision": decision,
            **safety_evidence,
        }
    if decision.get("action") != "tap":
        result = {
            "performed": False,
            "reason": str(decision.get("reason", "stop")),
            "decision": decision,
            **safety_evidence,
        }
        if decision.get("reason") == "larc_adaptation_verified" and larc_adaptation_session is not None:
            result["larc_adaptation_receipt"] = decision["evidence"]["larc_adaptation"]["receipt"]
            if mode == "live" and execute:
                larc_adaptation_session.save()
        if decision.get("reason") == "skill_acquisition_handoff":
            result["skill_handoff"] = {
                "schema_version": "uma.skill_acquisition_handoff.v1",
                "page_state": "skill_acquisition",
                "source_image_path": str(screenshot_path),
                "source_image_sha256": packet.source_image_sha256,
                "frame_safety": packet.to_dict(),
                "purchase_executed": False,
            }
        return result


def _authorize_live_tap(hooks, ctx):
    mode = ctx.mode
    execute = ctx.execute
    confirm_token = ctx.confirm_token
    screenshot_path = ctx.screenshot_path
    skill_handoff_authorization = ctx.skill_handoff_authorization
    skill_handoff_session = ctx.skill_handoff_session
    packet = ctx.packet
    decision = ctx.decision
    resume_requested = ctx.resume_requested
    safety_evidence = ctx.safety_evidence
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
    if confirm_token != hooks.ADVANCE_CONFIRM_TOKEN:
        return {
            "performed": False,
            "reason": "confirm_token",
            "decision": decision,
            **safety_evidence,
        }

    if hooks.hashlib.sha256(hooks.io_path(screenshot_path).read_bytes()).hexdigest() != packet.source_image_sha256:
        return {
            "performed": False,
            "reason": "frame_safety_sha_mismatch",
            "decision": decision,
            **safety_evidence,
        }

    if resume_requested and not skill_handoff_session.consume(skill_handoff_authorization):
        return {
            "performed": False,
            "reason": "skill_handoff_resume_already_consumed",
            "decision": decision,
            **safety_evidence,
        }


def _prepare_tap(hooks, ctx, tap, is_skip_toggle):
    skip_session = ctx.skip_session
    transition_session = ctx.transition_session
    loading_wait_resume_report = ctx.loading_wait_resume_report
    loading_wait_resume_report_sha256 = ctx.loading_wait_resume_report_sha256
    loading_wait_resume_session_path = ctx.loading_wait_resume_session_path
    capture_observation_report_sha256 = ctx.capture_observation_report_sha256
    capture_observation_session_path = ctx.capture_observation_session_path
    control_driver = ctx.control_driver
    packet = ctx.packet
    decision = ctx.decision
    capture_handoff = ctx.capture_handoff
    loading_contract_amendment = ctx.loading_contract_amendment
    global_route_interrupt = ctx.global_route_interrupt
    transition_view = ctx.transition_view
    transition_expected_states = ctx.transition_expected_states
    record_global_transition = ctx.record_global_transition
    staged_live_tap = ctx.staged_live_tap
    safety_verdict = ctx.safety_verdict
    safety_evidence = ctx.safety_evidence
    if is_skip_toggle and skip_session is None:
        return {
            "performed": False,
            "reason": "skip_session_required_for_toggle",
            "decision": decision,
            **safety_evidence,
        }
    if skip_session is not None and is_skip_toggle:
        observed_level = str(skip_session.last_observed_level or "absent")
        if not skip_session.may_toggle(observed_level):
            return {
                "performed": False,
                "reason": "skip_session_toggle_not_allowed",
                "decision": decision,
                "skip_session": skip_session.to_dict(),
                **safety_evidence,
            }
    if transition_view is not None and (
        not global_route_interrupt or record_global_transition
    ):
        try:
            transition_view.commit_action(
                str(tap.get("coordinate_name") or decision.get("reason") or "tap"),
                expected_next_states=transition_expected_states,
                source_sha256=packet.source_image_sha256,
            )
        except hooks.RouteTransitionError as exc:
            return {
                "performed": False,
                "reason": f"route_transition_commit:{exc}",
                "decision": decision,
                **safety_evidence,
            }
        if not staged_live_tap:
            safety_evidence["route_transition"] = transition_view.to_dict()
    if control_driver is not None:
        control_driver.reach("before_tap")
    if capture_handoff is not None:
        try:
            if (decision.get("reason") != "return_main_menu_from_training"
                or tap.get("coordinate_name") != "safe_advance.training_menu_back"
                or hooks.RouteTransitionSession.load(capture_observation_session_path,
                    expected_run_session_id=transition_session.run_session_id).to_dict() != capture_handoff["old_session"]
                or any(hooks.hashlib.sha256(hooks.io_path(path).read_bytes()).hexdigest() != sha
                    for path, sha in capture_handoff["source_files"].items())):
                raise hooks.RouteTransitionError("capture_handoff_preflight_changed")
            attempt = hooks.Path(capture_observation_session_path).parent / (
                f"{transition_session.run_session_id}.capture_observation_{capture_observation_report_sha256}.attempt.json")
            with attempt.open("x", encoding="utf-8") as stream:
                hooks.json.dump({"kind": "capture_observation_return_attempt", "handoff": capture_handoff,
                    "decision": decision, "safety_verdict": safety_verdict.to_dict()}, stream, ensure_ascii=False)
            capture_handoff["attempt_path"] = str(attempt)
            safety_evidence["capture_observation_attempt"] = str(attempt)
        except (OSError, hooks.RouteTransitionError) as exc:
            return {"performed": False, "reason": f"capture_observation_handoff:{exc}",
                    "decision": decision, **safety_evidence}
    if loading_contract_amendment is not None:
        try:
            latest = hooks.RouteTransitionSession.load(loading_wait_resume_session_path,
                expected_run_session_id=transition_session.run_session_id)
            if (latest.to_dict() != transition_session.to_dict()
                or hooks.hashlib.sha256(hooks.io_path(loading_wait_resume_report).read_bytes()).hexdigest() != loading_wait_resume_report_sha256):
                raise hooks.RouteTransitionError("loading_wait_resume_source_changed")
        except (OSError, hooks.RouteTransitionError) as exc:
            return {"performed": False, "reason": str(exc), "decision": decision, **safety_evidence}


def _submit_tap(ctx, tap, adaptation_tap):
    larc_adaptation_session = ctx.larc_adaptation_session
    larc_member_roster = ctx.larc_member_roster
    larc_member_roster_path = ctx.larc_member_roster_path
    larc_observed_turn = ctx.larc_observed_turn
    transition_session = ctx.transition_session
    adb = ctx.adb
    packet = ctx.packet
    decision = ctx.decision
    capture_handoff = ctx.capture_handoff
    loading_contract_amendment = ctx.loading_contract_amendment
    transition_view = ctx.transition_view
    staged_live_tap = ctx.staged_live_tap
    safety_evidence = ctx.safety_evidence
    if adaptation_tap:
        result_close = (
            decision.get("reason") == "larc_adaptation_result_close"
            and tap.get("coordinate_name") == "safe_advance.larc_adaptation_result_close"
        )
        # Closing the current result notice spends no points and does not
        # need a historical purchase. Selection/submission still has an owner.
        if larc_adaptation_session is None and not result_close:
            return {"performed": False, "reason": "larc_adaptation_session_required", "decision": decision,
                    **safety_evidence}
        if tap["coordinate_name"] == "safe_advance.larc_adaptation_upgrade":
            # Save the attempt before the point-spend tap; an unknown outcome must not repeat it.
            larc_adaptation_session.stage = "submission_pending"
            larc_adaptation_session.submitted_source_sha256 = packet.source_image_sha256
        if larc_adaptation_session is not None:
            larc_adaptation_session.save()
    try:
        from core.execution_frames import tap_without_settle
        tap_succeeded = tap_without_settle(adb,
            tap["x"], tap["y"], scaled=bool(tap.get("scaled", True)),
        )
    except Exception:
        if loading_contract_amendment is None and capture_handoff is None:
            raise
        return {"performed": False, "reason": "adb_tap_outcome_unknown",
            "decision": decision, **safety_evidence}
    if tap_succeeded is not True:
        return {
            "performed": False,
            "reason": "adb_tap_failed",
            "decision": decision,
            **safety_evidence,
        }
    if adaptation_tap and tap["coordinate_name"] == "safe_advance.larc_adaptation_level_up":
        larc_adaptation_session.note_level_up(decision["evidence"]["larc_adaptation"])
        larc_adaptation_session.save()
    if (adaptation_tap and tap["coordinate_name"] == "safe_advance.larc_adaptation_open"
            and larc_adaptation_session.requested_levels is not None
            and larc_adaptation_session.stage == "selecting"):
        # A successful entry from the home page opens a new preview. Merely
        # changing the selected slot, waiting, or loading a session does not.
        larc_adaptation_session.requested_levels = None
        larc_adaptation_session.selection_ready = False
        larc_adaptation_session.save()
    if adaptation_tap and tap["coordinate_name"] == "safe_advance.larc_adaptation_upgrade":
        larc_adaptation_session.mark_submitted(packet.source_image_sha256)
        larc_adaptation_session.save()
    if adaptation_tap and tap["coordinate_name"] == "safe_advance.larc_adaptation_return":
        larc_adaptation_session.returned = True
        larc_adaptation_session.save()
    if staged_live_tap and transition_session is not None:
        (
            transition_session.status,
            transition_session.current_state,
            transition_session.last_action_id,
            transition_session.expected_next_states,
            transition_session.observation_sha256,
            transition_session.action_source_sha256,
            transition_session.mismatch_state,
            transition_session.transition_version,
        ) = (
            transition_view.status,
            transition_view.current_state,
            transition_view.last_action_id,
            transition_view.expected_next_states,
            transition_view.observation_sha256,
            transition_view.action_source_sha256,
            transition_view.mismatch_state,
            transition_view.transition_version,
        )
        safety_evidence["route_transition"] = transition_session.to_dict()
        if loading_contract_amendment is not None:
            safety_evidence["contract_amendment"] = loading_contract_amendment
        if capture_handoff is not None:
            safety_evidence["capture_observation_handoff"] = capture_handoff

    if larc_member_roster is not None and tap.get("coordinate_name") == "safe_advance.larc_ss_confirm":
        receipt = {
            "run_session_id": larc_member_roster.run_session_id,
            "turn_index": larc_observed_turn, "action_id": tap["coordinate_name"],
            "tap_performed": True, "source_sha256": packet.source_image_sha256,
        }
        try:
            larc_member_roster.record_ss_execution(receipt)
            larc_member_roster.save(larc_member_roster_path)
            safety_evidence["larc_ss_execution_receipt"] = {"status": "persisted", "receipt": receipt}
        except (ValueError, OSError) as exc:
            return {"performed": False, "tap_performed": True,
                    "reason": "larc_ss_receipt_persistence_failed", "decision": decision,
                    "larc_ss_execution_receipt": {"status": "persistence_failed", "receipt": receipt,
                                                   "error": str(exc)}, **safety_evidence}
