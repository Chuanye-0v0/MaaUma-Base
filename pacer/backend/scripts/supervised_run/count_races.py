"""Inspect, reserve, execute, and persist count-goal races."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import secrets
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from core.auto_trainer.career_goal_ledger import CareerGoalLedgerError, CareerGoalLedgerStore
from core.auto_trainer.condition_context import load_explicit_condition_context
from core.auto_trainer.race_calendar import RaceCalendar
from core.auto_trainer.race_scheduler import (
    RaceSchedulerError,
    build_count_race_reservation,
    race_schedule_decision_to_dict,
)
from scripts import ug_parent_race_route as count_race_cli
from .career import (
    _career_goal_ledger_path,
    _route_transition_path,
    _write_canonical_json_atomic,
)
from .options import _race_route_argv, _safe_advance_argv
from .provider import _add_action_accounting
from .race_route import _load_race_owner_session, _record_race_owner_handoff
from .route_io import (
    _invoke_race_route,
    _invoke_safe_advance,
    _next_route_artifact_dir,
    _record_route_step,
    _run_explicit_condition_probe,
)


def _resume_count_reserved_race(args):
    from .count_resume import _load_count_race_resume

    entry = {"turn_index": args.start_turn_index, "turn_id": f"{args.run_session_id}_turn_{args.start_turn_index:03d}",
             "route_steps": [], "count_confirmation_preexisting": True}
    outer = {"run_session_id": args.run_session_id, "resumed_existing_race": True, "completed_action_turns": 0,
             "completed_training_turns": 0, "new_entry_actions": 0, "turn_reports": [entry]}
    try:
        permitted = {"allow_confirm_race", "allow_quick_result", "allow_result_continue", "allow_skip_race_scene"}
        if (not args.count_race_resume_report or not args.count_race_resume_report_sha256
            or args.mode != "live" or args.race_route_execute is not True or args.max_training_turns != 1
            or any(value for name, value in vars(args).items() if name.startswith("allow_") and name not in permitted)
            or args.capture_execute or args.execute_training_confirm or args.inspect_current_count_races):
            raise ValueError("count_resume:unrelated_capability_or_context")
        runtime = SimpleNamespace(ledger_path=_career_goal_ledger_path(args),
            orchestrator=SimpleNamespace(goal_ledger_store=CareerGoalLedgerStore(), race_calendar=RaceCalendar.load(args.race_calendar_json)))
        schedule_path, invocation, audit = _load_count_race_resume(args, runtime)
        turn_root = Path(args.output_root) / entry["turn_id"]
        attempt_kind = "count_race_restart_resume" if audit.get("restart") else "count_race_watch_resume" if audit.get("watching") else "count_race_resume"
        attempt = turn_root / f"{attempt_kind}_{invocation.race_route_session_id}.attempt.json"
        if audit.get("watch_chain"):
            attempt = turn_root / f"count_watch_{audit['source_report_sha256']}.attempt.json"
        if audit.get("result_pending"):
            attempt = turn_root / f"count_result_{audit['source_report_sha256']}.attempt.json"
        if audit.get("quick_result_pending"):
            attempt = turn_root / f"count_quick_{audit['source_report_sha256']}.attempt.json"
        attempt_claimed = False
        def pre_tap(source):
            nonlocal attempt_claimed
            if audit.get("quick_result_pending"):
                if source.get("action_id") != "race_result.continue":
                    raise ValueError("quick_result_resume_action_out_of_scope")
                if not invocation.result_persisted:
                    import cv2
                    from core.auto_trainer.race_route import RaceRoutePlanner
                    from core.perception import Perception
                    from core.screen_text import analyze_screen_text, fuse_perception_with_text

                    image = cv2.imread(source["source_path"])
                    perception = fuse_perception_with_text(Perception().analyze_image(image),
                        analyze_screen_text(source["frame_safety"]["visible_text"])) if image is not None else {}
                    if (image is None or RaceRoutePlanner._looks_like_ranking_list_result(image)
                        or not (
                            RaceRoutePlanner._looks_like_rank_overlay_result(perception, image)
                            or RaceRoutePlanner._looks_like_large_rank_result_animation(perception, image)
                        )
                        or hashlib.sha256(Path(source["source_path"]).read_bytes()).hexdigest() != source["source_sha256"]):
                        raise ValueError("quick_result_animation_unverified")
            if audit.get("result_pending") and not invocation.result_persisted:
                raise ValueError("result_not_persisted")
            if audit.get("result_pending") and source.get("action_id") != "race_result.continue":
                raise ValueError("result_resume_action_out_of_scope")
            if (not audit.get("result_pending") and not audit.get("quick_result_pending")
                and not audit.get("watching") and invocation.session.count_resume_preview_title is None):
                return
            if not attempt_claimed and _load_race_owner_session(args).to_dict() != audit["owner_baseline"]:
                raise ValueError("owner_baseline_changed")
            current = runtime.orchestrator.goal_ledger_store.load(runtime.ledger_path, expected_run_session_id=args.run_session_id)
            expected = entry.get("count_race_result") or json.loads(schedule_path.read_text(encoding="utf-8"))["count_reservation"]
            if current.revision != expected["ledger_revision"] or current.current_view_sha256 != expected["ledger_view_sha256"]:
                raise ValueError("ledger_changed")
            if attempt_claimed:
                return
            payload = {**audit, "race_route_session_id": invocation.race_route_session_id, "first_tap": source,
                       **({"recorded_result": entry["count_race_result"]} if entry.get("count_race_result") else {})}
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
            attempt.parent.mkdir(parents=True, exist_ok=True)
            with attempt.open("x", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            if attempt.read_text(encoding="utf-8") != encoded:
                raise ValueError("attempt_readback_mismatch")
            attempt_claimed = True
        invocation.pre_tap = pre_tap
        entry["count_resume"] = {**audit, "attempt_path": str(attempt)}
        ok, stop, code = _run_count_reserved_race(args, turn_root, entry, schedule_path=schedule_path,
            runtime=runtime, turn_index=args.start_turn_index, resume_invocation=invocation)
        outer.update(is_valid=ok, status="stopped", stop_reason=stop)
        return outer, code
    except (OSError, ValueError, KeyError, TypeError) as exc:
        outer.update(is_valid=False, status="stopped", stop_reason="count_resume:validation_failed", error=str(exc))
        return outer, 2


def _run_count_reserved_race(args, turn_root, turn_report, *, schedule_path, runtime, turn_index, resume_invocation=None):
    from core.auto_trainer.count_race_card_evidence import parse_count_race_card
    from core.auto_trainer.race_route import RaceRouteSession

    schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    reservation = schedule["count_reservation"]
    ledger = runtime.orchestrator.goal_ledger_store.load(runtime.ledger_path, expected_run_session_id=args.run_session_id)
    if (reservation["run_session_id"] != args.run_session_id or reservation["observed_runner_turn"] != turn_index
        or reservation["ledger_revision"] != ledger.revision or reservation["ledger_view_sha256"] != ledger.current_view_sha256):
        return False, "count_race:reservation_changed", 2
    race_dir = _next_route_artifact_dir(turn_root, turn_report, "count_reserved_race")
    def card_reader(path):
        card = parse_count_race_card(path, source_frame_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            calendar=runtime.orchestrator.race_calendar)
        if card["race_id"] != reservation["race_id"] or card["calendar_turn"] != reservation["calendar_turn"]:
            raise ValueError("reserved_card_mismatch")
        return card
    session = RaceRouteSession(planned_race_ids=(reservation["race_id"],),
        schedule_packet_sha256=schedule["decision"]["packet_sha256"])
    invocation = resume_invocation or count_race_cli.CountRaceInvocation(args.run_session_id, turn_index, session, card_reader)
    session = invocation.session
    argv = _race_route_argv(args, race_dir, planned_race_ids=session.planned_race_ids,
                           schedule_packet_sha256=session.schedule_packet_sha256,
                           count_reserved_only=True)
    child_args = count_race_cli.parse_args(argv)
    child_args.max_steps = 1
    owner_before = _load_race_owner_session(args)
    report = None
    dialogue_handoffs = 0
    try:
        for _ in range(args.race_route_max_steps):
            report, code = count_race_cli.run(child_args, count_invocation=invocation)
            snapshot = race_dir / f"report_{len(invocation.steps):03d}.json"
            _write_canonical_json_atomic(snapshot, report)
            turn_report["race_route"] = {"code": code, "report": report}
            turn_report["count_entry_confirmed"] = session.scheduled_entry_consumed
            if code != 0:
                return False, report.get("stop_reason", "count_race:owner_failed"), code
            last = report["step_reports"][-1]["result"]
            reason = last.get("reason")
            if reason == "race_result:continue_not_allowed" and session.scheduled_entry_consumed:
                turn_report["count_race_result"] = _persist_count_race_result(runtime, schedule_path=schedule_path,
                    report_path=race_dir / f"result_{len(invocation.steps):03d}.json", report=report, run_session_id=args.run_session_id)
                invocation.result_persisted = True
                continue
            if reason == "post_race_dialogue" or (invocation.result_persisted and reason in {
                "event_choice", "ready_main_menu", "ready_training_menu",
                "goal_achievement_loading", "goal_achievement_result",
            }):
                handoff = _record_race_owner_handoff(args, report, owner_before)
                turn_report.setdefault("count_owner_handoffs", []).append(handoff)
                if invocation.result_persisted:
                    return True, reason, 0
                if dialogue_handoffs >= args.route_max_cycles:
                    return False, "count_race:dialogue_cycle_limit", 2
                dialogue_handoffs += 1
                safe_dir = _next_route_artifact_dir(turn_root, turn_report, "count_race_dialogue")
                safe_report, safe_code = _invoke_safe_advance(_safe_advance_argv(
                    args, safe_dir, career_goal_observed_turn=turn_index, transition_resync=False))
                _record_route_step(turn_report, "advance", safe_code, safe_report)
                if safe_code != 0 or safe_report.get("is_valid") is not True:
                    return False, safe_report.get("stop_reason", "count_race:dialogue_failed"), 2
                owner_before = _load_race_owner_session(args)
                if (owner_before.current_state not in {"race_list", "race_scene"}
                    or safe_report.get("route_transition") != owner_before.to_dict()):
                    return False, "count_race:dialogue_race_handoff_required", 2
                continue
            if last.get("performed") is not True:
                return False, reason or "count_race:stopped", 2
            if report.get("stop_reason") != "max_steps_reached":
                return False, report["stop_reason"], 2
        return False, "count_race:step_limit_reached", 2
    except (OSError, ValueError) as exc:
        turn_report["count_race_error"] = str(exc)
        return False, f"count_race:{exc}", 2


def _run_current_count_race_inspection(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if (args.mode != "live" or args.max_training_turns != 1 or args.start_screen != "main-menu"
        or any(value for name, value in vars(args).items() if name.startswith("allow_"))
        or args.advance_execute or args.event_choice_execute or args.advance_after_final_action
        or args.recover_career_goal_from_main_menu):
        raise ValueError("race_inspection:unrelated_supervisor_capability")
    root = Path(args.output_root)
    turn_root = root / f"{args.run_session_id}_turn_{args.start_turn_index:03d}"
    report: dict[str, Any] = {"run_session_id": args.run_session_id, "route_steps": []}
    destination = _next_route_artifact_dir(turn_root, report, "count_race_inspection")
    argv = ["--mode", args.mode, "--inspection-only", "--max-steps", "6",
            "--screenshot-dir", str(destination),
            "--inspection-ledger-json", str(_career_goal_ledger_path(args)),
            "--inspection-calendar-json", str(args.race_calendar_json),
            "--inspection-runner-turn", str(args.start_turn_index),
            "--transition-session-json", str(_route_transition_path(args)),
            "--transition-run-session-id", args.run_session_id]
    if args.inspection_resume_report is not None:
        argv.extend(["--inspection-resume-report", args.inspection_resume_report])
    if args.inspection_resume_report_sha256 is not None:
        argv.extend(["--inspection-resume-report-sha256", args.inspection_resume_report_sha256])
    if args.adb_port is not None:
        argv.extend(["--adb-port", str(args.adb_port)])
    if args.race_route_execute:
        argv.append("--execute")
    if args.race_route_confirm_token is not None:
        argv.extend(["--confirm-token", args.race_route_confirm_token])
    child, code = _invoke_race_route(argv)
    _record_route_step(report, "count_race_inspection", code, child)
    report.update(is_valid=code == 0 and child.get("is_valid") is True,
                  status="stopped", stop_reason=child.get("stop_reason", child.get("error", "race_inspection_failed")),
                  completed_training_turns=0, completed_race_turns=0, turn_reports=[],
                  inspection=child)
    _add_action_accounting(report, requested=1, completed=0)
    return report, code


def _pending_career_goal_stop_reason(
    args: argparse.Namespace, *, allow_pending_count_for_wbc: bool = False,
) -> str | None:
    path = _career_goal_ledger_path(args)
    if not path.exists():
        return "career_goal_recovery_required" if args.recover_career_goal_from_main_menu else None
    try:
        ledger = CareerGoalLedgerStore().load(path, expected_run_session_id=args.run_session_id)
    except (CareerGoalLedgerError, OSError) as exc:
        return f"career_goal_ledger_invalid:{exc}"
    if any(goal.goal_kind == "graded_race_rank_count" and goal.progress_basis == "verified_lower_bound"
           and goal.deadline_turn is not None for goal in ledger.active_goals()):
        return "count_calendar_bound_reservation_pending"
    if ledger.pending_count_goals() and not allow_pending_count_for_wbc:
        return "career_goal_count_calendar_unbound"
    if ledger.pending_named_goals():
        return "career_goal_occurrence_unbound"
    if args.recover_career_goal_from_main_menu and not ledger.goals:
        return "career_goal_recovery_required"
    return None


def _count_policy_defer_decision(proof):
    from core.auto_trainer.race_scheduler import _candidate, _decision, _canonical_sha

    if proof["policy"]["action"] != "defer_to_local_policy":
        raise RaceSchedulerError("count_race:policy_defer_required")
    digest = _canonical_sha(proof)
    candidate = _candidate(input_sha=digest, action_kind="defer_to_local_policy", race_id=None,
        priority="none", source_goal_ids=(proof["goal_instance_id"],), reasons=("count_race_policy_defer",))
    return _decision(candidates=(candidate,), required_remaining={}, opportunities={},
        status="defer_to_local_policy", input_sha=digest)


def _count_race_previous_turn_root(args, turn_index):
    root = Path(args.output_root) / f"{args.run_session_id}_turn_{turn_index - 1:03d}"
    candidates = [root / "decision", *root.glob("route_steps/*_one_turn_attempt/decision")]
    required = (
        "turns/turn_000/state.json",
        "turns/turn_000/decision.json",
        "turns/turn_000/execution.json",
    )
    complete = [candidate for candidate in candidates if all((candidate / name).is_file() for name in required)]
    if (root / "race_schedule_state_context.json").is_file() and len(complete) == 1:
        return root
    return None


def _count_race_previous_entry_evidence(args, turn_index):
    root = Path(args.output_root) / f"{args.run_session_id}_turn_{turn_index - 1:03d}"
    verified = []
    for race_dir in root.glob("route_steps/*_one_turn_attempt/route_steps/*_count_reserved_race"):
        reports = sorted(
            race_dir.glob("report_*.json"),
            key=lambda path: int(path.stem.rsplit("_", 1)[-1]),
        )
        if not reports:
            continue
        report_path = reports[-1]
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        confirmations = [
            row["result"]
            for row in report.get("step_reports", [])
            if row.get("result", {}).get("performed") is True
            and row["result"].get("tap_performed") is True
            and row["result"].get("reason") == "confirm_race_entry"
            and row["result"].get("decision", {}).get("tap", {}).get("coordinate_name")
            == "race_confirm.primary"
        ]
        if (
            report.get("is_valid") is True
            and report.get("run_session_id") == args.run_session_id
            and report.get("observed_runner_turn") == turn_index - 1
            and len(report.get("planned_race_ids", [])) == 1
            and len(confirmations) == 1
        ):
            verified.append({
                "path": str(report_path.resolve()),
                "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                "race_id": report["planned_race_ids"][0],
            })
    return verified[0] if len(verified) == 1 else None


def _prepare_count_race_reservation(args, turn_root, runtime, *, turn_index,
                                    condition_report_path, condition_binding_key,
                                    previous_turn_root=None):
    from core.auto_trainer.count_race_card_evidence import (
        build_count_race_card_evidence, parse_count_race_card, validate_previous_count_race_history, _condition)
    from core.auto_trainer.count_race_policy import plan_count_race_continuation
    from core.auto_trainer.race_scheduler import CountRaceEligibilityEvidence
    from core.auto_trainer.orchestrator import _scenario_mandatory_race_ids

    if (args.mode != "live" or args.race_route_execute is not True
        or not args.count_race_history_json and previous_turn_root is None
        and not all(getattr(args, key) for key in (
            "count_race_previous_training_report", "count_race_previous_invocation",
            "count_race_zero_action_report", "count_race_inspection_report"))):
        raise RaceSchedulerError("count_race:current_evidence_paths_required")
    turn_id = f"{args.run_session_id}_turn_{turn_index:03d}"
    if condition_report_path is None:
        condition_binding_key = secrets.token_hex(32)
        condition_report_path, _, code = _run_explicit_condition_probe(args, turn_root,
            turn_id=turn_id, turn_index=turn_index, formal_condition_binding_key=condition_binding_key)
        if code != 0 or condition_report_path is None:
            raise RaceSchedulerError("count_race:condition_probe_failed")
    condition = load_explicit_condition_context(condition_report_path, required_turn_root=turn_root,
        formal_live=True, formal_binding_key=condition_binding_key, expected_turn_id=turn_id, expected_turn_index=turn_index)
    inspect_args = copy.copy(args)
    for name in vars(inspect_args):
        if name.startswith("allow_"):
            setattr(inspect_args, name, False)
    inspect_args.max_training_turns = 1
    inspect_args.advance_execute = inspect_args.event_choice_execute = inspect_args.advance_after_final_action = False
    inspect_args.recover_career_goal_from_main_menu = False
    inspect_args.inspection_resume_report = inspect_args.inspection_resume_report_sha256 = None
    inspected, code = _run_current_count_race_inspection(inspect_args)
    inspection_path = turn_root / "count_eligibility_inspection.json"
    if inspection_path.exists():
        try:
            latest = inspected["inspection"]["step_reports"][-1]["result"]
            inspection_root = Path(latest["decision"]["evidence"]["image"]).parent
            inspection_root.resolve().relative_to(turn_root.resolve())
        except (KeyError, IndexError, TypeError, ValueError):
            raise RaceSchedulerError("count_race:inspection_attempt_artifact_missing")
        inspection_path = inspection_root / "count_eligibility_inspection.json"
    _write_canonical_json_atomic(inspection_path, inspected)
    if code != 0 or inspected.get("is_valid") is not True:
        raise RaceSchedulerError("count_race:fresh_inspection_failed")
    child = inspected["inspection"]
    cards = [row["result"] for row in child["step_reports"]
             if row["result"].get("reason") == "leave_inspected_race_list" and row["result"].get("tap_performed") is True]
    if len(cards) != 1:
        raise RaceSchedulerError("count_race:unique_current_card_required")
    final = child["step_reports"][-1]["result"]
    main_path = Path(final["decision"]["evidence"]["image"])
    main_sha = hashlib.sha256(main_path.read_bytes()).hexdigest()
    observed = json.loads(main_path.with_suffix(".provider.json").read_text(encoding="utf-8"))
    anchor = observed["state_context"]["scenario_state"]["career_calendar_anchor"]
    if (observed.get("valid_for_training") is not True or main_sha != final["frame_safety"]["source_image_sha256"]
        or observed.get("source", {}).get("sha256") != main_sha or anchor.get("source_frame_sha256") != main_sha):
        raise RaceSchedulerError("count_race:fresh_main_required")
    calendar = runtime.orchestrator.race_calendar
    ledger = runtime.orchestrator.goal_ledger_store.load(runtime.ledger_path, expected_run_session_id=args.run_session_id)
    card = cards[0]
    if args.count_race_history_json:
        history = validate_previous_count_race_history(ledger, calendar=calendar, observed_runner_turn=turn_index,
            current_calendar_turn=child["calendar_turn"], paths=json.loads(Path(args.count_race_history_json).read_text(encoding="utf-8")))
        parsed = parse_count_race_card(card["decision"]["evidence"]["image"],
            source_frame_sha256=card["frame_safety"]["source_image_sha256"], calendar=calendar)
        active = ledger.active_goals()
        if (len(active) != 1 or active[0].goal_kind != "graded_race_rank_count"
            or active[0].progress_basis != "verified_lower_bound" or active[0].deadline_turn is None
            or parsed["calendar_turn"] != child["calendar_turn"]
            or parsed["calendar_turn"] != anchor["career_time"]["global_turn"]):
            raise RaceSchedulerError("count_race:policy_context_invalid")
        goal = active[0]
        binding = runtime.orchestrator.goal_ledger_store.bind_count_goal_deadline(ledger, anchor=anchor,
            observed_turn=turn_index, source_frame_sha256=main_sha, expected_run_session_id=args.run_session_id)
        if binding.status != "no_change":
            raise RaceSchedulerError("count_race:policy_context_invalid")
        if _scenario_mandatory_race_ids(observed["state_context"]["scenario_state"]):
            raise RaceSchedulerError("count_goal_other_race_obligation_pending")
        policy = plan_count_race_continuation(calendar=calendar, race_plan=runtime.orchestrator.race_plan,
            current_race_id=parsed["race_id"], current_turn=parsed["calendar_turn"], deadline_turn=goal.deadline_turn,
            required_upper_bound=goal.required_count - goal.completed_count,
            previous_action_kind=history["previous_action_kind"])
        facts = {"run_session_id": args.run_session_id, "observed_runner_turn": turn_index,
            "ledger_revision": ledger.revision, "ledger_view_sha256": ledger.current_view_sha256,
            "goal_instance_id": goal.goal_instance_id, "main_source": {"path": str(main_path), "sha256": main_sha},
            "card": parsed, "condition": _condition(condition, args.run_session_id, turn_index),
            "history": history, "policy": policy}
        if policy["action"] == "defer_to_local_policy":
            decision = _count_policy_defer_decision(facts)
            payload = {"schema_version": "race_schedule_decision.v1", "run_session_id": args.run_session_id,
                "turn_index": turn_index, "source_frame_sha256": main_sha, "ledger_path": str(runtime.ledger_path),
                "ledger_revision": ledger.revision, "ledger_view_sha256": ledger.current_view_sha256,
                "decision": race_schedule_decision_to_dict(decision), "count_race_policy": facts}
            destination = inspection_path.parent / "count_race_policy.json"
            _write_canonical_json_atomic(destination, payload)
            if json.loads(destination.read_text(encoding="utf-8")) != payload:
                raise RaceSchedulerError("count_race:policy_readback_failed")
            return decision, destination
        eligibility = CountRaceEligibilityEvidence(run_session_id=args.run_session_id,
            calendar_turn=parsed["calendar_turn"], race_id=parsed["race_id"], source_path=parsed["source_path"],
            source_frame_sha256=parsed["source_frame_sha256"], aptitude_ok=parsed["aptitude_ok"],
            entry_conditions_met=parsed["entry_conditions_met"], condition_ok=True,
            consecutive_race_ok=policy["action"] == "enter_race", evidence=facts)
    else:
        eligibility = build_count_race_card_evidence(card["decision"]["evidence"]["image"],
            source_frame_sha256=card["frame_safety"]["source_image_sha256"], run_session_id=args.run_session_id,
            observed_runner_turn=turn_index, expected_calendar_turn=child["calendar_turn"], calendar=calendar,
            validated_condition_context=condition, previous_training_report_path=args.count_race_previous_training_report,
            previous_invocation_path=args.count_race_previous_invocation, zero_action_report_path=args.count_race_zero_action_report,
            inspection_report_path=args.count_race_inspection_report,
            post_training_route_report_path=args.count_race_post_training_route_report,
            previous_turn_root=previous_turn_root)
    plan = build_count_race_reservation(ledger=ledger, calendar=calendar, main_anchor=anchor,
        main_source_path=main_path, observed_runner_turn=turn_index, eligibility=eligibility)
    destination = inspection_path.parent / "count_race_reservation.json"
    _write_canonical_json_atomic(destination, plan.to_dict())
    if json.loads(destination.read_text(encoding="utf-8")) != plan.to_dict():
        raise RaceSchedulerError("count_race:reservation_readback_failed")
    return plan.decision, destination


def _persist_count_race_result(runtime, *, schedule_path, report_path, report, run_session_id):
    from core.auto_trainer.race_result_rank_reader import RaceResultRankReader
    from core.auto_trainer.race_result_observation import build_count_race_result_receipt

    result = report["step_reports"][-1]["result"]
    source = result["decision"]["evidence"]["image"]
    source_sha = result["frame_safety"]["source_image_sha256"]
    rank = RaceResultRankReader().read(source, source_frame_sha256=source_sha)
    if rank.status != "accepted":
        raise RaceSchedulerError("count_race:rank_unverified")
    result["race_result"] = {"rank_evidence": rank.to_dict()}
    _write_canonical_json_atomic(report_path, report)
    calendar, store = runtime.orchestrator.race_calendar, runtime.orchestrator.goal_ledger_store
    receipt = build_count_race_result_receipt(source, source_frame_sha256=source_sha,
        schedule_path=schedule_path, race_report_path=report_path, calendar=calendar)
    ledger = store.load(runtime.ledger_path, expected_run_session_id=run_session_id)
    merged = store.record_count_race_result(ledger, receipt, calendar=calendar)
    if (merged.status, merged.reason) not in {("updated", "count_race_result_recorded"),
                                            ("no_change", "count_race_result_duplicate")}:
        raise RaceSchedulerError("count_race:result_not_recorded")
    store.write_atomic(runtime.ledger_path, merged.ledger)
    loaded = store.load(runtime.ledger_path, expected_run_session_id=run_session_id)
    if loaded.to_dict() != merged.ledger.to_dict():
        raise RaceSchedulerError("count_race:result_readback_failed")
    return {"status": merged.status, "reason": merged.reason, "receipt_sha256": receipt.receipt_sha256,
            "ledger_revision": loaded.revision, "ledger_view_sha256": loaded.current_view_sha256}
