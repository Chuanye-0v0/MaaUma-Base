"""Navigation overrides and argument validation before capture."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from core.auto_trainer.route_transition_session import RouteTransitionSession
from types import SimpleNamespace


def _expected_clinic_cancel_decision(
    hooks,
    screenshot_path: Path,
    *,
    expected_action_id: str | None,
) -> dict[str, Any] | None:
    if expected_action_id != "safe_advance.clinic_confirm_cancel":
        return None
    try:
        from core.auto_trainer.executor import (
            CLINIC_CONFIRM_TEMPLATE_SHA256,
            analyze_clinic_confirm_modal,
        )

        verification = analyze_clinic_confirm_modal(screenshot_path)
        if (
            verification.get("accepted") is not True
            or verification.get("reason")
            != "clinic_confirm_template_verified"
        ):
            return None
        coordinates = hooks.CoordinateConfig()
        cancel = coordinates.require_verified("clinic_confirm", "cancel")
        if (
            cancel["verification"].get("source_sha256")
            != CLINIC_CONFIRM_TEMPLATE_SHA256
        ):
            return None
        image = hooks.read_image_compat(screenshot_path)
        if image is None:
            return None
        point = hooks.CoordinateScaler(
            coordinates.reference_size,
            (image.shape[1], image.shape[0]),
        ).scale_point(int(cancel["x"]), int(cancel["y"]))
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return {
        "action": "tap",
        "reason": "cancel_clinic_confirmation",
        "route_state": "modal",
        "tap": {
            "coordinate_name": "safe_advance.clinic_confirm_cancel",
            "x": point[0],
            "y": point[1],
            "scaled": False,
        },
        "evidence": {"clinic_confirm": verification},
    }


def _scope_global_home_training_navigation_packet(
    hooks,
    packet: Any,
    decision: dict[str, Any],
    screenshot_path: Path,
    *,
    expected_action_id: str | None,
) -> Any:
    """Ignore only fixed global-home status and navigation labels.

    These labels are not resource prompts for the independently detected
    training button, but the raw full-frame OCR correctly remains
    dangerous.  Produce a same-frame scoped packet only when every route
    and geometry binding below is exact; all other resource terms keep the
    original fail-closed packet.
    """

    tap = decision.get("tap")
    if (
        expected_action_id != "safe_advance.home_training"
        or decision.get("action") != "tap"
        or decision.get("reason") != "enter_training_from_home"
        or not isinstance(tap, dict)
        or tap.get("coordinate_name") != "safe_advance.home_training"
        or packet.text_status != "ok"
        or packet.errors
        or not packet.resource_terms
        or not set(packet.resource_terms).issubset(
            hooks._GLOBAL_HOME_PASSIVE_RESOURCE_TERMS
        )
    ):
        return packet
    try:
        image_bytes = hooks.io_path(screenshot_path).read_bytes()
        if hooks.hashlib.sha256(image_bytes).hexdigest() != packet.source_image_sha256:
            return packet
        image = hooks.read_image_compat(screenshot_path)
        if image is None:
            return packet
        perception = hooks.Perception().analyze_image(image)
        training_point = hooks.SafeAdvancePlanner()._game_home_training_button(
            perception,
            image,
        )
        if training_point is None:
            return packet
        if (tap.get("x"), tap.get("y")) != training_point:
            return packet
    except (OSError, TypeError, ValueError):
        return packet
    return hooks.replace(packet, resource_terms=(), dangerous=False)


def _loading_wait_wisdom_resume(
    hooks,
    report_path: str | Path, report_sha256: str, session: RouteTransitionSession,
    decision: dict[str, Any], fresh_sha256: str,
) -> tuple[RouteTransitionSession, dict[str, Any]]:
    """Amend one recorded wait contract, never execute or synthesize a wait."""
    error = "loading_wait_resume_evidence_invalid"
    raw = hooks.io_path(report_path).read_bytes()
    if hooks.hashlib.sha256(raw).hexdigest() != report_sha256:
        raise hooks.RouteTransitionError(error)
    wrapper = hooks.json.loads(raw)
    report = wrapper["report"]
    steps = report["step_reports"]
    if wrapper.get("code") != 0 or len(steps) != 3 or report.get("stop_reason") != "route_state_out_of_scope":
        raise hooks.RouteTransitionError(error)
    wait, denied = steps[1]["result"], steps[2]["result"]
    legacy = ("dialogue", "event_choice", "loading", "main_menu", "race_list", "race_scene", "training_menu", "wbc_race_hub")
    before = session.to_dict()
    source = wait["frame_safety"]["source_image_sha256"]
    if (session.status != hooks.RouteTransitionStatus.TRACKING or session.current_state != "loading"
        or session.last_action_id != "wait:loading" or session.mismatch_state is not None
        or tuple(session.expected_next_states) != legacy
        or session.action_source_sha256 != source or session.observation_sha256 != source
        or any(value != before for value in (wait.get("route_transition"), denied.get("route_transition"), report.get("route_transition")))
        or wait.get("performed") is not True or wait.get("tap_performed") is True
        or wait.get("reason") != "loading" or wait["decision"].get("action") != "wait"
        or wait["decision"].get("reason") != "loading" or wait["decision"].get("tap") is not None
        or wait["frame_safety"].get("dangerous") or wait["frame_safety"].get("resource_terms")
        or wait["safety_verdict"] != {"action_id": None, "allowed": True, "reason": "wait", "source_image_sha256": source}
        or hooks.hashlib.sha256(hooks.io_path(steps[1]["screenshot_path"]).read_bytes()).hexdigest() != source
        or denied.get("performed") is not False or denied.get("reason") != "route_state_out_of_scope"
        or fresh_sha256 == source):
        raise hooks.RouteTransitionError(error)
    for candidate in (denied["decision"], decision):
        if (candidate.get("action") != "tap" or candidate.get("reason") != "confirm_wisdom_learning_prompt"
            or candidate.get("tap", {}).get("coordinate_name") != "safe_advance.wisdom_learning_prompt_confirm"
            or hooks.observed_route_state(candidate) != "modal" or not hooks.action_allowed_from_state("modal", candidate)):
            raise hooks.RouteTransitionError("loading_wait_resume_wisdom_required")
    candidate = hooks.copy.deepcopy(session)
    candidate.commit_action("wait:loading", source_sha256=source, expected_next_states=(*legacy, "modal"))
    return candidate, {"kind": "contract_amendment", "new_tap": False, "new_wait": False,
        "action_id": "wait:loading", "source_sha256": source,
        "source_report": str(hooks.Path(report_path).resolve()), "source_report_sha256": report_sha256,
        "old_version": session.transition_version, "new_version": candidate.transition_version,
        "old_expected_next_states": list(session.expected_next_states),
        "new_expected_next_states": list(candidate.expected_next_states)}


def _reread_unreadable_resource_prompt(hooks, self, path, packet, decision, planner_kwargs):
    readings = []
    initial_sha = packet.source_image_sha256
    for _ in range(2):
        try:
            fresh = self.safety_analyzer.analyze(path)
        except (OSError, ValueError):
            readings.append({'status': 'read_failed'})
            continue
        if fresh.source_image_sha256 != initial_sha:
            readings.append({'status': 'source_changed'})
            break
        if fresh.dangerous or fresh.resource_terms:
            readings.append({'status': 'resource_terms_observed'})
            break
        readings.append({'status': fresh.text_status})
        if (fresh.text_status != 'ok' or fresh.errors or fresh.visible_text == packet.visible_text):
            continue
        resolved = self.planner.plan(path, **{**planner_kwargs, 'visible_text': fresh.visible_text})
        # A reread can hand off a passive page. It cannot authorize any input.
        if ((resolved.get('action') in {'stop', 'wait'} or hooks.is_route_handoff(resolved)) and not resolved.get('tap')
                and resolved.get('reason') != 'resource_prompt_unreadable'):
            decision, packet = resolved, fresh
            break
    decision.setdefault('evidence', {})['resource_prompt_reread'] = readings
    return decision, packet


def _run_stage_validate_and_paths(hooks, self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
    mode = _ctx.mode
    scenario = _ctx.scenario
    screenshot_path = _ctx.screenshot_path
    post_wait_freezes = _ctx.post_wait_freezes
    post_wait_freeze_poll_seconds = _ctx.post_wait_freeze_poll_seconds
    post_wait_freeze_timeout_seconds = _ctx.post_wait_freeze_timeout_seconds
    post_wait_freeze_stable_frames = _ctx.post_wait_freeze_stable_frames
    post_wait_freeze_max_frame_diff = _ctx.post_wait_freeze_max_frame_diff
    larc_adaptation_session = _ctx.larc_adaptation_session
    larc_member_roster = _ctx.larc_member_roster
    larc_member_roster_path = _ctx.larc_member_roster_path
    larc_observed_turn = _ctx.larc_observed_turn
    allow_enter_training_from_global_home = _ctx.allow_enter_training_from_global_home
    allow_career_end_finish_after_skill_handoff = _ctx.allow_career_end_finish_after_skill_handoff
    expected_career_end_skill_points = _ctx.expected_career_end_skill_points
    expected_unused_skill_points = _ctx.expected_unused_skill_points
    allow_startup_promo_skip = _ctx.allow_startup_promo_skip
    expected_action_id = _ctx.expected_action_id
    skip_session = _ctx.skip_session
    transition_session = _ctx.transition_session
    route_bootstrap_state = _ctx.route_bootstrap_state
    transition_resync = _ctx.transition_resync
    loading_wait_resume_report = _ctx.loading_wait_resume_report
    loading_wait_resume_report_sha256 = _ctx.loading_wait_resume_report_sha256
    loading_wait_resume_session_path = _ctx.loading_wait_resume_session_path
    control_driver = _ctx.control_driver
    allow_unbound_goal_summary_continue = _ctx.allow_unbound_goal_summary_continue
    if any(value is not None for value in (
        larc_member_roster, larc_member_roster_path, larc_observed_turn,
    )) and (
        larc_member_roster is None or scenario != "larc"
        or type(larc_observed_turn) is not int or larc_observed_turn < 0
        or (mode == "live" and (
            larc_member_roster_path is None or transition_session is None
            or transition_session.run_session_id != larc_member_roster.run_session_id
        ))
    ):
        return {"performed": False, "reason": "larc_ss_observation_context_invalid", "decision": {}}
    if larc_adaptation_session is not None and (
        scenario != "larc" or transition_resync
        or (mode == "live" and (
            larc_adaptation_session.path is None or transition_session is None
            or transition_session.run_session_id != larc_adaptation_session.run_session_id
        ))
    ):
        return {"performed": False, "reason": "larc_adaptation_context_invalid", "decision": {}}
    if loading_wait_resume_report is not None or loading_wait_resume_report_sha256 is not None:
        if (not loading_wait_resume_report or not loading_wait_resume_report_sha256
            or transition_session is None or loading_wait_resume_session_path is None
            or transition_resync or route_bootstrap_state is not None):
            return {"performed": False, "reason": "loading_wait_resume_context_invalid", "decision": {}}
    self.validate_post_wait_freeze_options(
        poll_seconds=post_wait_freeze_poll_seconds,
        timeout_seconds=post_wait_freeze_timeout_seconds,
        stable_frames=post_wait_freeze_stable_frames,
        max_frame_diff=post_wait_freeze_max_frame_diff,
    )
    if (
        allow_career_end_finish_after_skill_handoff
        and expected_action_id != "safe_advance.career_end_finish"
    ):
        return {
            "performed": False,
            "reason": "career_end_finish_expected_action_required",
            "decision": {},
        }
    if expected_career_end_skill_points is not None and (
        type(expected_career_end_skill_points) is not int
        or expected_career_end_skill_points < 0
        or not allow_career_end_finish_after_skill_handoff
        or expected_action_id != "safe_advance.career_end_finish"
    ):
        return {
            "performed": False,
            "reason": "career_end_skill_points_context_invalid",
            "decision": {},
        }
    if expected_unused_skill_points is not None and (
        type(expected_unused_skill_points) is not int
        or expected_unused_skill_points <= 0
        or expected_action_id != "safe_advance.finish_training"
        or transition_session is None
        or transition_session.current_state != "modal"
        or transition_session.last_action_id != "safe_advance.career_end_finish"
        or "modal" not in transition_session.expected_next_states
        or transition_resync
        or route_bootstrap_state is not None
    ):
        return {
            "performed": False,
            "reason": "finish_training_unused_points_context_invalid",
            "decision": {},
        }
    if (
        allow_enter_training_from_global_home
        and expected_action_id != "safe_advance.home_training"
    ):
        return {
            "performed": False,
            "reason": "home_training_expected_action_required",
            "decision": {},
        }
    if (
        allow_startup_promo_skip
        and expected_action_id != "safe_advance.bottom_right_skip"
    ):
        return {
            "performed": False,
            "reason": "startup_promo_skip_expected_action_required",
            "decision": {},
        }
    if (
        allow_unbound_goal_summary_continue
        and expected_action_id not in hooks._UNBOUND_GOAL_SUMMARY_ACTION_IDS
    ):
        return {
            "performed": False,
            "reason": "unbound_goal_summary_expected_action_required",
            "decision": {},
        }
    if allow_unbound_goal_summary_continue and not post_wait_freezes:
        return {
            "performed": False,
            "reason": "unbound_goal_summary_post_wait_freeze_required",
            "decision": {},
        }
    if allow_unbound_goal_summary_continue and (
        skip_session is not None
        or transition_session is not None
        or transition_resync
    ):
        return {
            "performed": False,
            "reason": "unbound_goal_summary_state_forbidden",
            "decision": {},
        }
    screenshot_path = hooks.Path(screenshot_path) if screenshot_path is not None else (
        hooks.Path(hooks.tempfile.gettempdir()) / "uma_safe_advance" / "screen.png"
    )
    post_tap_screenshot_path = screenshot_path.with_name(
        f"{screenshot_path.stem}.post_tap{screenshot_path.suffix or '.png'}"
    )

    if control_driver is not None:
        control_driver.reach("before_capture")
    _ctx.screenshot_path = screenshot_path
    _ctx.post_tap_screenshot_path = post_tap_screenshot_path
    return None
