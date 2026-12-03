"""Race route for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import copy
import hashlib
from pathlib import Path
from typing import Any
from core.auto_trainer.route_handoff import is_route_handoff, is_route_handoff_result
from core.auto_trainer.route_transition_session import (
    POST_ACTION_ROUTE_SUCCESSORS,
    RouteTransitionError,
    RouteTransitionSession,
    RouteTransitionStatus,
)
from .career import _route_transition_path
from .conditions import _is_race_day_main_menu
from .options import _race_route_argv
from .receipts import _canonical_sha256
from .route_io import _invoke_race_route, _next_route_artifact_dir, _record_route_step


def _advance_report_is_wbc_confirmation_handoff(
    report: dict[str, Any],
) -> bool:
    steps = report.get("step_reports")
    if not isinstance(steps, list) or not steps or not isinstance(steps[-1], dict):
        return False
    result = steps[-1].get("result")
    decision = result.get("decision") if isinstance(result, dict) else None
    if not isinstance(decision, dict) or (
        decision.get("action") != "stop"
        or decision.get("reason") != "race_detail"
        or decision.get("route_state") != "race_detail_confirm"
        or decision.get("tap") is not None
    ):
        return False
    evidence = decision.get("evidence")
    perception = evidence.get("perception") if isinstance(evidence, dict) else None
    screen_text = evidence.get("screen_text") if isinstance(evidence, dict) else None
    if (
        not isinstance(perception, dict)
        or perception.get("screen") != "race_detail_confirm"
        or not isinstance(screen_text, dict)
        or screen_text.get("dangerous") is not False
    ):
        return False
    normalized = "".join(str(screen_text.get("normalized_text", "")).upper().split())
    return "WBC" in normalized and "MILE" in normalized


def _run_race_route_step(
    args: argparse.Namespace,
    turn_root: Path,
    turn_report: dict[str, Any],
    *,
    planned_race_ids: tuple[str, ...] = (),
    schedule_packet_sha256: str | None = None,
    suppress_result_continue: bool = False,
    wbc_only: bool = False,
    fan_shortfall_only: bool = False,
    force_return_only: bool = False,
    allow_wbc_confirmation_recovery: bool = False,
) -> tuple[bool, str, int]:
    from .count_races import _pending_career_goal_stop_reason

    if fan_shortfall_only and (wbc_only or planned_race_ids or schedule_packet_sha256 is not None):
        return False, "fan_shortfall_dispatch:conflicting_binding", 2
    if force_return_only and (
        wbc_only
        or fan_shortfall_only
        or planned_race_ids
        or schedule_packet_sha256 is not None
        or allow_wbc_confirmation_recovery
    ):
        return False, "race_list_return:conflicting_binding", 2
    if allow_wbc_confirmation_recovery:
        route_steps = turn_report.get("route_steps")
        latest_report = (
            route_steps[-1].get("report")
            if isinstance(route_steps, list)
            and route_steps
            and isinstance(route_steps[-1], dict)
            else None
        )
        if (
            wbc_only
            or fan_shortfall_only
            or planned_race_ids
            or schedule_packet_sha256 is not None
            or not isinstance(latest_report, dict)
            or not _advance_report_is_wbc_confirmation_handoff(latest_report)
        ):
            return False, "wbc_confirmation_recovery:invalid_binding", 2
    wbc_owner = None
    if wbc_only:
        if args.recover_career_goal_from_main_menu or planned_race_ids or schedule_packet_sha256 is not None:
            return False, "wbc_dispatch:unrelated_binding_or_recovery", 2
        try:
            wbc_owner = _load_wbc_dispatch_session(args, turn_report)
        except (OSError, RouteTransitionError) as exc:
            return False, f"wbc_dispatch:{exc}", 2
    return_only = (
        force_return_only
        or (
            not wbc_only
            and args.allow_leave_race_list is True
            and args.allow_enter_race is False
            and args.allow_confirm_race is False
        )
    )
    pending_reason = _pending_career_goal_stop_reason(
        args,
        allow_pending_count_for_wbc=(
            wbc_only or allow_wbc_confirmation_recovery
        ),
    )
    if pending_reason is not None and not return_only:
        return False, pending_reason, 2
    if return_only:
        if args.allow_leave_race_list is not True:
            return False, "race_list_return_not_allowed", 2
        if args.mode != "live" or args.race_route_execute is not True:
            return False, "race_list_return_execution_required", 2
        if planned_race_ids or schedule_packet_sha256 is not None:
            return False, "race_list_return_planned_binding_forbidden", 2
        try:
            _load_race_list_return_session(args)
        except (OSError, RouteTransitionError) as exc:
            return False, f"race_list_return_preflight:{exc}", 2
    owner_before = None
    if not return_only and args.mode == "live" and args.race_route_execute is True:
        try:
            owner_before = wbc_owner or _load_race_owner_session(args)
        except (OSError, RouteTransitionError) as exc:
            return False, f"race_owner_preflight:{exc}", 2
    race_dir = _next_route_artifact_dir(turn_root, turn_report, "race_route")
    race_report, race_code = _invoke_race_route(
        _race_route_argv(
            args,
            race_dir,
            planned_race_ids=planned_race_ids,
            schedule_packet_sha256=schedule_packet_sha256,
            suppress_result_continue=suppress_result_continue,
            wbc_only=wbc_only,
            fan_shortfall_only=fan_shortfall_only,
            return_only=return_only,
        )
    )
    _record_route_step(turn_report, "race_route", race_code, race_report)
    if "race_route" not in turn_report:
        turn_report["race_route"] = {"code": race_code, "report": race_report}
    if race_code != 0 or not race_report.get("is_valid", False):
        return False, str(race_report.get("status", "race_route_failed")), 2
    if return_only:
        steps = race_report.get("step_reports")
        if (
            race_report.get("performed_steps") != 1
            or not isinstance(steps, list) or len(steps) != 1
            or not isinstance(steps[0], dict)
        ):
            return False, "race_list_return_single_step_required", 2
        try:
            receipt = _record_race_list_return_receipt(args, steps[0].get("result"))
        except (OSError, RouteTransitionError) as exc:
            return False, f"race_list_return_receipt:{exc}", 2
        turn_report["race_list_return_receipt"] = receipt
        return True, "race_list_return_receipt_persisted", 0
    if owner_before is not None and race_report.get("stop_reason") in {
        "post_race_dialogue", "event_choice", "ready_main_menu", "ready_training_menu",
        "goal_achievement_loading", "goal_achievement_result", "resource_prompt",
    }:
        try:
            turn_report["race_owner_handoff"] = _record_race_owner_handoff(args, race_report, owner_before)
        except (OSError, RouteTransitionError) as exc:
            return False, f"race_owner_handoff:{exc}", 2
    return True, str(race_report.get("stop_reason")), 0


def _load_wbc_dispatch_session(args: argparse.Namespace, turn_report: dict[str, Any]) -> RouteTransitionSession:
    route_steps = turn_report.get("route_steps")
    last = route_steps[-1] if isinstance(route_steps, list) and route_steps else None
    if (not isinstance(last, dict) or last.get("kind") not in {
            "advance", "advance_ready_verify", "advance_wbc_resync"}
        or last.get("code") != 0 or last.get("success") is not True):
        raise RouteTransitionError("safe_report_required")
    report = last.get("report")
    if (not isinstance(report, dict) or report.get("is_valid") is not True
        or report.get("status") != "stopped" or report.get("stop_reason") != "wbc_race_hub"):
        raise RouteTransitionError("safe_report_invalid")
    steps = report.get("step_reports")
    result = steps[-1].get("result") if isinstance(steps, list) and steps and isinstance(steps[-1], dict) else None
    if (not isinstance(result, dict) or result.get("performed") is not False
        or result.get("reason") != "wbc_race_hub" or result.get("tap_performed") is True):
        raise RouteTransitionError("safe_stop_required")
    decision, packet, gate = result.get("decision"), result.get("frame_safety"), result.get("safety_verdict")
    if (not isinstance(decision, dict) or decision.get("action") != "stop"
        or decision.get("reason") != "wbc_race_hub" or decision.get("tap") is not None
        or not isinstance(decision.get("evidence"), dict) or not isinstance(packet, dict)
        or not isinstance(gate, dict) or gate.get("allowed") is not True
        or gate.get("reason") != "non_executing_decision" or gate.get("action_id") is not None):
        raise RouteTransitionError("safe_gate_invalid")
    source = decision["evidence"].get("image")
    if not isinstance(source, (str, Path)) or not str(source):
        raise RouteTransitionError("safe_source_missing")
    raw = Path(source).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if not raw or packet.get("source_image_sha256") != sha or gate.get("source_image_sha256") != sha:
        raise RouteTransitionError("safe_source_sha_mismatch")
    session = _load_race_owner_session(args)
    policy = result.get("route_policy")
    pending_policy = (
        isinstance(policy, dict)
        and policy.get("source") == "pending"
        and isinstance(policy.get("allowed_observed_states"), (list, tuple))
        and "race_list" in policy.get("allowed_observed_states", [])
        and bool(policy.get("pending_action_id"))
        and policy.get("pending_action_id") == session.last_action_id
        and bool(policy.get("action_source_sha256"))
        and policy.get("action_source_sha256") != sha
    )
    explicit_resync_policy = (
        last.get("kind") == "advance_wbc_resync"
        and isinstance(policy, dict)
        and policy.get("source") == "bootstrap"
        and policy.get("allowed_observed_states") == ["race_list"]
        and policy.get("pending_action_id") is None
        and policy.get("action_source_sha256") is None
    )
    if (session.current_state != "race_list" or session.observation_sha256 != sha
        or report.get("route_transition") != session.to_dict()
        or result.get("route_transition") != session.to_dict()
        or not isinstance(policy, dict)
        or policy.get("observed_state") != "race_list" or policy.get("source_image_sha256") != sha
        or not (pending_policy or explicit_resync_policy)):
        raise RouteTransitionError("safe_observation_contract_invalid")
    return session


def _load_race_owner_session(args: argparse.Namespace) -> RouteTransitionSession:
    path = _route_transition_path(args)
    session = RouteTransitionSession.load(path, expected_run_session_id=args.run_session_id)
    if (session.status == RouteTransitionStatus.TRACKING and session.mismatch_state is None
            and session.to_dict() == getattr(args, "verified_race_dialogue_handoff_owner", None)):
        return session
    if (session.status != RouteTransitionStatus.TRACKING or session.mismatch_state is not None
        or session.expected_next_states or session.action_source_sha256 is not None):
        raise RouteTransitionError("race_owner_session_not_idle")
    return session


def _settle_race_day_owner_preflight(
    args: argparse.Namespace,
    report: dict[str, Any],
) -> dict[str, Any]:
    """Consume only a verified delayed post-action contract at a race-day menu."""

    path = _route_transition_path(args)
    before = RouteTransitionSession.load(
        path,
        expected_run_session_id=args.run_session_id,
    )
    idle = (
        before.status == RouteTransitionStatus.TRACKING
        and before.mismatch_state is None
        and not before.expected_next_states
        and before.action_source_sha256 is None
    )
    if idle:
        if before.current_state != "main_menu":
            raise RouteTransitionError("race_day_idle_state_invalid")
        return {
            "status": "already_idle",
            "before": before.to_dict(),
            "after": before.to_dict(),
        }

    if (
        before.status != RouteTransitionStatus.TRACKING
        or before.mismatch_state is not None
        or before.current_state != "main_menu"
    ):
        raise RouteTransitionError("race_day_pending_session_invalid")
    if before.last_action_id not in {
        "training.execute",
        "safe_advance.rest_confirm",
        "safe_advance.rest_outing_confirm",
    } | {f"outing.satake_mei.{stage}" for stage in range(1, 6)}:
        raise RouteTransitionError("race_day_pending_action_invalid")
    if (
        before.expected_next_states != POST_ACTION_ROUTE_SUCCESSORS
        or before.action_source_sha256 is None
    ):
        raise RouteTransitionError("race_day_pending_contract_invalid")

    steps = report.get("step_reports")
    if (
        report.get("is_valid") is not True
        or report.get("status") != "stopped"
        or report.get("stop_reason") != "race_day_main_menu"
        or not isinstance(steps, list)
        or not steps
        or not isinstance(steps[-1], dict)
    ):
        raise RouteTransitionError("race_day_safe_report_invalid")
    performed = report.get("performed_steps")
    if (
        type(performed) is not int
        or performed < 0
        or performed
        != sum(
            isinstance(step, dict)
            and isinstance(step.get("result"), dict)
            and step["result"].get("performed") is True
            for step in steps
        )
    ):
        raise RouteTransitionError("race_day_safe_performed_count_invalid")

    last = steps[-1]
    result = last.get("result")
    if (
        not isinstance(result, dict)
        or result.get("performed") is not False
        or result.get("tap_performed") is True
        or result.get("reason") != "race_day_main_menu"
    ):
        raise RouteTransitionError("race_day_safe_stop_invalid")
    decision = result.get("decision")
    packet = result.get("frame_safety")
    verdict = result.get("safety_verdict")
    policy = result.get("route_policy")
    if (
        not isinstance(decision, dict)
        or not is_route_handoff(decision, reason="race_day_main_menu")
        or not isinstance(decision.get("evidence"), dict)
        or not isinstance(packet, dict)
        or packet.get("dangerous") is not False
        or packet.get("errors") not in ([], ())
        or not isinstance(verdict, dict)
        or verdict.get("allowed") is not True
        or verdict.get("reason") != "non_executing_decision"
        or verdict.get("action_id") is not None
    ):
        raise RouteTransitionError("race_day_safe_gate_invalid")
    source_value = decision["evidence"].get("image")
    if not isinstance(source_value, (str, Path)) or not str(source_value):
        raise RouteTransitionError("race_day_safe_source_missing")
    try:
        source = Path(source_value).resolve(strict=True)
        source_bytes = source.read_bytes()
    except OSError as exc:
        raise RouteTransitionError(f"race_day_safe_source:{exc}") from exc
    if not source_bytes:
        raise RouteTransitionError("race_day_safe_source_empty")
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    screenshot_value = last.get("screenshot_path")
    try:
        screenshot = Path(screenshot_value).resolve(strict=True)
    except (OSError, TypeError) as exc:
        raise RouteTransitionError("race_day_safe_screenshot_invalid") from exc
    if (
        screenshot != source
        or packet.get("source_image_sha256") != source_sha
        or verdict.get("source_image_sha256") != source_sha
        or before.observation_sha256 != source_sha
        or before.action_source_sha256 == source_sha
    ):
        raise RouteTransitionError("race_day_safe_source_sha_mismatch")
    if not _is_race_day_main_menu(str(source)):
        from core.auto_trainer.safe_advance import SafeAdvancePlanner

        larc_page = SafeAdvancePlanner().plan(
            source, scenario="larc", visible_text=packet.get("visible_text"),
        )
        if not is_route_handoff(larc_page, reason="race_day_main_menu"):
            raise RouteTransitionError("race_day_safe_layout_invalid")
    if (
        not isinstance(policy, dict)
        or policy.get("source") != "pending"
        or policy.get("observed_state") != "main_menu"
        or policy.get("source_image_sha256") != source_sha
        or policy.get("allowed_observed_states")
        != list(POST_ACTION_ROUTE_SUCCESSORS)
        or policy.get("pending_action_id") != before.last_action_id
        or policy.get("action_source_sha256") != before.action_source_sha256
    ):
        raise RouteTransitionError("race_day_safe_policy_invalid")
    before_payload = before.to_dict()
    if (
        report.get("route_transition") != before_payload
        or result.get("route_transition") != before_payload
    ):
        raise RouteTransitionError("race_day_transition_evidence_mismatch")

    current = RouteTransitionSession.load(
        path,
        expected_run_session_id=args.run_session_id,
    )
    if current.to_dict() != before_payload:
        raise RouteTransitionError("race_day_owner_session_changed")
    candidate = copy.deepcopy(before)
    candidate.observe("main_menu", source_sha256=source_sha, resync=True)
    candidate.save(path)
    persisted = RouteTransitionSession.load(
        path,
        expected_run_session_id=args.run_session_id,
    )
    if persisted.to_dict() != candidate.to_dict():
        raise RouteTransitionError("race_day_owner_preflight_readback_mismatch")
    return {
        "status": "settled",
        "before": before_payload,
        "after": persisted.to_dict(),
        "report_sha256": _canonical_sha256(report),
        "source_image_sha256": source_sha,
    }


def _record_race_owner_handoff(
    args: argparse.Namespace, report: dict[str, Any], before: RouteTransitionSession,
) -> dict[str, Any]:
    stop = report.get("stop_reason")
    states = {"post_race_dialogue": "dialogue", "event_choice": "event_choice",
              "ready_main_menu": "main_menu", "ready_training_menu": "training_menu",
              "goal_achievement_loading": "loading", "goal_achievement_result": "dialogue",
              "race_day:enter_not_allowed": "main_menu", "resource_prompt": "resource_prompt"}
    steps = report.get("step_reports")
    if (report.get("is_valid") is not True or report.get("status") not in {"stopped", "handoff"} or stop not in states
        or not isinstance(steps, list) or not steps or not isinstance(steps[-1], dict)):
        raise RouteTransitionError("race_owner_terminal_report_invalid")
    performed = report.get("performed_steps")
    if (type(performed) is not int or performed < (0 if report.get('live_takeover') is True else 1)
        or performed != sum(isinstance(step, dict) and isinstance(step.get("result"), dict)
                            and step["result"].get("performed") is True for step in steps)):
        raise RouteTransitionError("race_owner_performed_count_invalid")
    result = steps[-1].get("result")
    if not isinstance(result, dict) or result.get("performed") is not False or result.get("reason") != stop:
        raise RouteTransitionError("race_owner_terminal_result_invalid")
    decision, packet, verdict = result.get("decision"), result.get("frame_safety"), result.get("safety_verdict")
    typed = report["status"] == "handoff"
    if typed:
        terminal = is_route_handoff_result(result) and report.get("handoff_target") == states[stop]
    else:
        terminal = (isinstance(decision, dict) and decision.get("action") == "stop"
                    and decision.get("reason") == stop)
    if (not terminal or not isinstance(decision.get("evidence"), dict) or not isinstance(packet, dict)
        or not isinstance(verdict, dict) or verdict.get("allowed") is not True
        or verdict.get("reason") != "non_executing_decision" or verdict.get("action_id") is not None
        or typed and (packet.get("dangerous") is True or packet.get("resource_terms"))):
        raise RouteTransitionError("race_owner_terminal_gate_invalid")
    source = decision["evidence"].get("image")
    if not isinstance(source, (str, Path)) or not str(source):
        raise RouteTransitionError("race_owner_terminal_source_missing")
    raw = Path(source).read_bytes()
    source_sha = hashlib.sha256(raw).hexdigest()
    if (not raw or packet.get("source_image_sha256") != source_sha
        or verdict.get("source_image_sha256") != source_sha):
        raise RouteTransitionError("race_owner_terminal_source_sha_mismatch")
    if stop == "resource_prompt":
        import cv2
        from core.auto_trainer.race_route import RaceRoutePlanner
        from core.auto_trainer.safe_advance import SafeAdvancePlanner
        from core.perception import Perception
        from core.screen_text import analyze_screen_text, fuse_perception_with_text

        image = cv2.imread(str(source))
        if (before.current_state != "main_menu" or len(steps) != 2 or performed != 1
            or decision.get("tap") is not None or packet.get("dangerous") is not True
            or image is None or SafeAdvancePlanner._clock_retry_cancel_decision(
                image, analyze_screen_text(packet.get("visible_text", "")), {}) is None):
            raise RouteTransitionError("race_owner_clock_cancel_terminal_invalid")
        prior = steps[0].get("result", {})
        prior_decision, prior_packet, prior_gate = (prior.get(key, {}) for key in ("decision", "frame_safety", "safety_verdict"))
        prior_source = prior_decision.get("evidence", {}).get("image")
        if (prior.get("performed") is not True or prior.get("tap_performed") is not True
            or prior.get("reason") != "race_result_continue"
            or prior_decision.get("action") != "tap" or prior_decision.get("reason") != "race_result_continue"
            or prior_decision.get("route_state") != "race_result"
            or prior_decision.get("tap") != {"coordinate_name": "race_result.continue", "x": 360, "y": 1062, "scaled": False}
            or not isinstance(prior_source, (str, Path))
            or prior_gate.get("allowed") is not True or prior_gate.get("action_id") != "race_result.continue"
            or prior_gate.get("reason") != "specific_action_allowed" or prior_packet.get("dangerous") is not False):
            raise RouteTransitionError("race_owner_clock_cancel_prior_invalid")
        prior_sha = hashlib.sha256(Path(prior_source).read_bytes()).hexdigest()
        prior_image = cv2.imread(str(prior_source))
        if (prior_sha == source_sha or prior_packet.get("source_image_sha256") != prior_sha
            or prior_gate.get("source_image_sha256") != prior_sha or prior_image is None):
            raise RouteTransitionError("race_owner_clock_cancel_prior_source_invalid")
        perception = fuse_perception_with_text(Perception().analyze_image(prior_image),
            analyze_screen_text(prior_packet.get("visible_text", "")))
        brown = RaceRoutePlanner._compact_brown_result_overlay(perception, prior_image)
        proof = prior_decision.get("evidence", {}).get("compact_brown_overlay_evidence")
        if brown is None or proof != {**brown, "source_image_sha256": prior_sha}:
            raise RouteTransitionError("race_owner_clock_cancel_prior_layout_invalid")
    if stop == "race_day:enter_not_allowed":
        import cv2
        from core.auto_trainer.safe_advance import SafeAdvancePlanner

        return_verified = SafeAdvancePlanner._looks_like_grand_masters_final_race_day_main_menu(cv2.imread(str(source)))
        if not return_verified:
            larc_return = SafeAdvancePlanner().plan(source, scenario="larc", visible_text=packet.get("visible_text", ""))
            return_verified = is_route_handoff(larc_return, reason="race_day_main_menu")
        if (before.current_state != "main_menu" or len(steps) != 2 or performed != 1
            or decision.get("tap") is not None
            or not return_verified):
            raise RouteTransitionError("race_owner_final_return_invalid")
        back = steps[0].get("result", {})
        back_decision, receipt = back.get("decision", {}), back.get("route_action_receipt_source", {})
        back_packet, back_gate = back.get("frame_safety", {}), back.get("safety_verdict", {})
        if (back.get("performed") is not True or back.get("tap_performed") is not True
            or back.get("reason") not in {"leave_selected_non_g1_race_list", "leave_unverified_g1_race_list"}
            or back_decision.get("action") != "tap" or back_decision.get("reason") != back.get("reason")
            or back_decision.get("route_state") != "race_list"
            or (back_decision.get("tap") or {}).get("coordinate_name") != "race_list.back"
            or receipt.get("action_id") != "race_list.back" or receipt.get("action_state") != "race_list"
            or receipt.get("coordinate_name") != "race_list.back"
            or not isinstance(receipt.get("source_path"), (str, Path))
            or not isinstance(back_decision.get("evidence", {}).get("image"), (str, Path))
            or Path(receipt["source_path"]).resolve() != Path(back_decision["evidence"]["image"]).resolve()
            or back_gate.get("allowed") is not True or back_gate.get("action_id") != "race_list.back"):
            raise RouteTransitionError("race_owner_final_return_receipt_invalid")
        back_sha = hashlib.sha256(Path(receipt["source_path"]).read_bytes()).hexdigest()
        if (back_sha == source_sha or receipt.get("source_sha256") != back_sha
            or back_packet.get("source_image_sha256") != back_sha or back_gate.get("source_image_sha256") != back_sha):
            raise RouteTransitionError("race_owner_final_return_source_mismatch")
    if _load_race_owner_session(args).to_dict() != before.to_dict():
        raise RouteTransitionError("race_owner_session_changed")
    candidate = copy.deepcopy(before)
    if stop == "resource_prompt":
        from dataclasses import replace
        candidate = replace(before, current_state="resource_prompt", observation_sha256=source_sha,
            transition_version=before.transition_version + 1)
        candidate._validate_invariants()
    else:
        candidate.observe(states[stop], source_sha256=source_sha, resync=True)
    if stop in {"post_race_dialogue", "goal_achievement_loading"}:
        candidate.commit_action("wait:race_route_owner_handoff",
            expected_next_states=("dialogue", "event_choice", "loading", "main_menu", "modal", "training_menu"),
            source_sha256=source_sha)
    path = _route_transition_path(args)
    candidate.save(path)
    persisted = RouteTransitionSession.load(path, expected_run_session_id=args.run_session_id)
    if persisted.to_dict() != candidate.to_dict():
        raise RouteTransitionError("race_owner_handoff_readback_mismatch")
    return {"before": before.to_dict(), "after": persisted.to_dict(),
            "report_sha256": _canonical_sha256(report), "terminal_source_sha256": source_sha,
            **({"observation_handoff": {"kind": "race_result_clock_cancel", "new_tap": False, "new_wait": False}}
               if stop == "resource_prompt" else {})}


def _load_race_list_return_session(args: argparse.Namespace) -> tuple[Path, RouteTransitionSession]:
    path = _route_transition_path(args)
    session = RouteTransitionSession.load(path, expected_run_session_id=args.run_session_id)
    if (
        session.status != RouteTransitionStatus.TRACKING
        or session.current_state != "race_list"
        or session.expected_next_states
        or session.action_source_sha256 is not None
        or session.mismatch_state is not None
    ):
        raise RouteTransitionError("race_list_return_session_not_idle")
    return path, session


def _record_race_list_return_receipt(args: argparse.Namespace, result: Any) -> dict[str, Any]:
    if not isinstance(result, dict) or result.get("performed") is not True or result.get("tap_performed") is not True:
        raise RouteTransitionError("race_list_return_not_performed")
    decision = result.get("decision")
    source = result.get("route_action_receipt_source")
    if (
        result.get("reason") not in {
            "leave_selected_non_g1_race_list",
            "leave_unverified_g1_race_list",
        }
        or not isinstance(decision, dict) or decision.get("action") != "tap"
        or decision.get("reason") != result["reason"] or decision.get("route_state") != "race_list"
        or not isinstance(decision.get("tap"), dict)
        or decision["tap"].get("coordinate_name") != "race_list.back"
        or not isinstance(source, dict)
        or source.get("action_id") != "race_list.back" or source.get("action_state") != "race_list"
        or source.get("coordinate_name") != "race_list.back"
        or not isinstance(source.get("source_path"), (str, Path))
    ):
        raise RouteTransitionError("race_list_return_source_invalid")
    packet, verdict = result.get("frame_safety"), result.get("safety_verdict")
    actual_sha = hashlib.sha256(Path(source["source_path"]).read_bytes()).hexdigest()
    if (
        source.get("source_sha256") != actual_sha
        or not isinstance(packet, dict) or packet.get("source_image_sha256") != actual_sha
        or not isinstance(verdict, dict) or verdict.get("allowed") is not True
        or verdict.get("action_id") != "race_list.back"
        or verdict.get("source_image_sha256") != actual_sha
    ):
        raise RouteTransitionError("race_list_return_source_sha_mismatch")
    path, session = _load_race_list_return_session(args)
    session.observe("race_list", source_sha256=actual_sha)
    session.commit_action("race_list.back", expected_next_states=("loading", "main_menu"), source_sha256=actual_sha)
    session.save(path)
    return session.to_dict()
