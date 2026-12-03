"""Resolve classifier results, terminal stops, and interrupted advances."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path
from core.auto_trainer.route_handoff import is_route_handoff
from core.auto_trainer.terminal_skill_handoff import (
    TerminalSkillHandoffError,
    inspect_terminal_skill_handoff,
)
from .career import _write_canonical_json_atomic
from .options import _safe_advance_argv, _unbound_goal_summary_argv
from .route import TERMINAL_HANDOFF_ROUTE_STOPS, TERMINAL_ROUTE_STOPS
from .route_io import (
    _invoke_safe_advance,
    _next_route_artifact_dir,
    _record_route_step,
    _safe_advance_failure_reason,
)
from .route_state import BetweenTurns, RouteFlow


def _check_terminal_or_interrupt(route: BetweenTurns):
    advance_report = route.advance_report
    advance_stop = route.advance_stop
    turn_root = route.turn_root
    if advance_stop == "career_complete":
        steps = advance_report.get("step_reports")
        result = steps[-1].get("result", {}) if isinstance(steps, list) and steps and isinstance(steps[-1], dict) else {}
        decision = result.get("decision", {})
        gate = result.get("safety_verdict", {})
        packet = result.get("frame_safety", {})
        post = result.get("post_tap_frame", {})
        transition = advance_report.get("route_transition", {})
        try:
            action_id = "safe_advance.support_reward_next_page"
            source = Path(decision["evidence"]["image"])
            source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
            post_sha = hashlib.sha256(Path(post["path"]).read_bytes()).hexdigest()
            verified = (
                advance_report.get("status") == "stopped"
                and result.get("performed") is True and result.get("tap_performed") is True
                and result.get("reason") == "career_complete"
                and decision.get("action") == "tap" and decision.get("reason") == "next_support_reward_page"
                and decision["tap"].get("coordinate_name") == action_id
                and decision.get("post_tap_confirmation") == "career_complete_global_home"
                and gate.get("allowed") is True and gate.get("action_id") == action_id
                and gate.get("source_image_sha256") == packet.get("source_image_sha256") == source_sha
                and post.get("sha256") == post_sha and post_sha != source_sha
                and transition.get("run_session_id") == route.args.run_session_id
                and transition.get("last_action_id") == action_id
                and transition.get("action_source_sha256") == source_sha
            )
        except (OSError, KeyError, TypeError, AttributeError):
            verified = False
        if not verified:
            return False, "career_complete_receipt_unverified", 2
        return True, "career_complete", 0
    if advance_stop in TERMINAL_ROUTE_STOPS:
        return True, advance_stop, 0
    if advance_stop in TERMINAL_HANDOFF_ROUTE_STOPS:
        try:
            handoff = inspect_terminal_skill_handoff(
                advance_report,
                allowed_root=turn_root,
            )
        except TerminalSkillHandoffError as exc:
            return False, f"terminal_skill_handoff:{exc.code}", 2
        handoff_payload = handoff.to_dict()
        handoff_path = turn_root / "terminal_skill_handoff.json"
        try:
            _write_canonical_json_atomic(handoff_path, handoff_payload)
        except OSError:
            return False, "terminal_skill_handoff:artifact_conflict", 2
        route.turn_report["terminal_skill_handoff"] = {
            **handoff_payload,
            "artifact_path": str(handoff_path.resolve()),
            "artifact_sha256": hashlib.sha256(
                handoff_path.read_bytes()
            ).hexdigest(),
        }
        return True, advance_stop, 0
    if (
        advance_stop == "global_route_interrupt_performed"
        and int(advance_report.get("performed_steps") or 0) > 0
    ):
        transition = advance_report.get("route_transition")
        if not isinstance(transition, dict) or not isinstance(
            transition.get("last_action_id"), str
        ):
            return False, "global_route_interrupt_receipt_missing", 2
        step_reports = advance_report.get("step_reports")
        last_result = (
            step_reports[-1].get("result")
            if isinstance(step_reports, list)
            and step_reports
            and isinstance(step_reports[-1], dict)
            else None
        )
        decision = (
            last_result.get("decision")
            if isinstance(last_result, dict)
            and last_result.get("performed") is True
            else None
        )
        if not isinstance(decision, dict) or decision.get("action") not in {
            "tap",
            "wait",
        }:
            return False, "global_route_interrupt_receipt_missing", 2
        if decision.get("action") == "tap":
            tap = decision.get("tap")
            action_id = (
                tap.get("coordinate_name") if isinstance(tap, dict) else None
            )
            if (
                not isinstance(action_id, str)
                or transition.get("last_action_id") != action_id
            ):
                return False, "global_route_interrupt_receipt_mismatch", 2
            frame_safety = last_result.get("frame_safety")
            source_sha256 = (
                frame_safety.get("source_image_sha256")
                if isinstance(frame_safety, dict)
                else None
            )
            if (
                not isinstance(source_sha256, str)
                or transition.get("action_source_sha256") != source_sha256
            ):
                return False, "global_route_interrupt_receipt_sha_mismatch", 2
        else:
            route_policy = last_result.get("route_policy")
            preserved_pending = (
                isinstance(route_policy, dict)
                and route_policy.get("source") == "pending"
                and decision.get("reason") == "loading"
                and decision.get("state") == "connection_overlay_wait"
                and decision.get("route_state") == "connection_overlay"
                and transition.get("last_action_id")
                == route_policy.get("pending_action_id")
                and transition.get("action_source_sha256")
                == route_policy.get("action_source_sha256")
                and transition.get("expected_next_states")
                == route_policy.get("allowed_observed_states")
            )
            if not preserved_pending:
                return False, "global_route_interrupt_pending_mismatch", 2
        return RouteFlow.RETRY
    if advance_stop == "max_steps_reached" and int(advance_report.get("performed_steps") or 0) > 0:
        return RouteFlow.RETRY


def _resolve_classifier_stop(route: BetweenTurns):
    args = route.args
    control_driver = route.control_driver
    turn_report = route.turn_report
    turn_root = route.turn_root
    # SafeAdvance may preserve its classifier namespace in the stop reason
    # (``unsupported_screen:event_choice``).  The route controller owns
    # the event-choice handoff, so normalize that equivalent reason before
    # dispatching instead of bouncing back to the training loop.
    if route.advance_stop == "unsupported_screen:event_choice":
        route.advance_stop = "event_choice"
    elif route.advance_stop == "unsupported_screen:race_participant_list":
        route.advance_stop = "race_list"
    elif route.advance_stop in {
        "route_state_out_of_scope",
        "route_action_out_of_scope",
    }:
        step_reports = route.advance_report.get("step_reports")
        last_result = (
            step_reports[-1].get("result")
            if isinstance(step_reports, list)
            and step_reports
            and isinstance(step_reports[-1], dict)
            else None
        )
        decision = (
            last_result.get("decision")
            if isinstance(last_result, dict)
            and last_result.get("reason") == route.advance_stop
            else None
        )
        tap = decision.get("tap") if isinstance(decision, dict) else None
        action_id = (
            tap.get("coordinate_name") if isinstance(tap, dict) else None
        )
        if (
            isinstance(decision, dict)
            and decision.get("route_state") == "event_choice"
        ):
            route.advance_stop = "event_choice"
        elif (
            isinstance(decision, dict)
            and decision.get("action") == "tap"
            and decision.get("reason") == "continue_race_result"
            and action_id == "safe_advance.race_result_continue"
            and isinstance(decision.get("evidence"), dict)
            and isinstance(
                decision["evidence"].get("perception"),
                dict,
            )
            and decision["evidence"]["perception"].get("screen")
            == "race_result_ready"
        ):
            route.advance_stop = "race_scene"
        elif (
            isinstance(decision, dict)
            and decision.get("action") == "stop"
            and decision.get("reason") == "wbc_race_hub"
            and decision.get("tap") is None
        ):
            # A restarted supervisor may bootstrap from the expected main
            # menu while the device is already at the WBC hub.  Use the
            # out-of-scope stop only to request one non-executing,
            # race-list-scoped recapture; dispatch still requires that
            # fresh report and its persisted same-frame route receipt.
            resync_dir = _next_route_artifact_dir(
                turn_root,
                turn_report,
                "advance_wbc_resync",
            )
            resync_argv = _safe_advance_argv(
                args,
                resync_dir,
                career_goal_observed_turn=route.current_turn_index,
                transition_resync=True,
                bootstrap_state="race-list",
            )
            resync_argv[resync_argv.index("--max-steps") + 1] = "1"
            if "--execute" in resync_argv:
                resync_argv.remove("--execute")
            if "--confirm-token" in resync_argv:
                token_index = resync_argv.index("--confirm-token")
                del resync_argv[token_index : token_index + 2]
            resync_report, resync_code = (
                _invoke_safe_advance(resync_argv)
                if control_driver is None
                else _invoke_safe_advance(
                    resync_argv,
                    control_driver=control_driver,
                )
            )
            _record_route_step(
                turn_report,
                "advance_wbc_resync",
                resync_code,
                resync_report,
            )
            if resync_code != 0 or not resync_report.get("is_valid", False):
                return False, _safe_advance_failure_reason(resync_report), 2
            if str(resync_report.get("stop_reason")) != "wbc_race_hub":
                return False, "wbc_resync:page_mismatch", 2
            route.advance_report = resync_report
            route.advance_stop = "wbc_race_hub"
            route.wbc_resync_handoff = True
        elif (
            isinstance(decision, dict)
            and (is_route_handoff(decision, reason="race_list")
                 or (decision.get("action") == "stop" and decision.get("reason") == "race_detail"))
            and decision.get("tap") is None
            and isinstance(decision.get("evidence"), dict)
            and isinstance(
                decision["evidence"].get("perception"),
                dict,
            )
            and decision["evidence"]["perception"].get("screen")
            == "race_participant_list"
        ):
            route.advance_stop = "race_list"
        elif (
            isinstance(decision, dict)
            and (
                decision.get("route_state")
                in {
                    "race_list",
                    "race_detail",
                    "race_detail_confirm",
                    "race_menu",
                    "race_participant_list",
                }
                or (
                    decision.get("reason") == "go_to_race_modal"
                    and action_id == "safe_advance.go_to_race"
                )
            )
        ):
            route.advance_stop = "race_list"
        elif (
            isinstance(decision, dict)
            and decision.get("action") == "wait"
            and decision.get("reason") == "bottom_skip_double_enabled"
            and decision.get("route_state") == "auto_skip_wait"
        ):
            time.sleep(max(0.0, float(args.settle_seconds)))
            return RouteFlow.RETRY
        elif (
            args.allow_unbound_goal_summary_continue
            and isinstance(decision, dict)
            and decision.get("action") == "stop"
            and decision.get("reason")
            == "career_goal_observation_required"
        ):
            exception_dir = _next_route_artifact_dir(
                turn_root,
                turn_report,
                "unbound_goal_summary",
            )
            exception_argv = _unbound_goal_summary_argv(
                args,
                exception_dir,
            )
            exception_report, exception_code = (
                _invoke_safe_advance(exception_argv)
                if control_driver is None
                else _invoke_safe_advance(
                    exception_argv,
                    control_driver=control_driver,
                )
            )
            _record_route_step(
                turn_report,
                "unbound_goal_summary",
                exception_code,
                exception_report,
            )
            exception_steps = exception_report.get("step_reports")
            exception_result = (
                exception_steps[-1].get("result")
                if isinstance(exception_steps, list)
                and exception_steps
                and isinstance(exception_steps[-1], dict)
                else None
            )
            exception_receipt = (
                exception_result.get("goal_summary_exception")
                if isinstance(exception_result, dict)
                else None
            )
            if not (
                exception_code == 0
                and exception_report.get("is_valid") is True
                and exception_report.get("stop_reason")
                == "max_steps_reached"
                and exception_report.get("performed_steps") == 1
                and isinstance(exception_result, dict)
                and exception_result.get("performed") is True
                and isinstance(exception_receipt, dict)
                and exception_receipt.get("matched_reason")
                in {
                    "goal_text_order_unverified",
                    "goal_remaining_unbound_multi_goal_summary",
                }
                and exception_receipt.get("ledger_written") is False
            ):
                return False, "unbound_goal_summary_exception_failed", 2
            route.resync_next_advance = True
            route.bootstrap_next_advance = "dialogue"
            return RouteFlow.RETRY
