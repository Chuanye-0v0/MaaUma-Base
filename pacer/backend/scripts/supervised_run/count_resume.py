"""Count resume for the supervised UG parent runner."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from core.auto_trainer.race_scheduler import build_count_race_reservation
from scripts import ug_parent_race_route as count_race_cli
from .career import _route_transition_path
from .race_route import _load_race_owner_session


def _load_count_race_resume(args, runtime):
    from core.auto_trainer.race_route import RaceRouteSession
    from core.auto_trainer.race_scheduler import CountRaceEligibilityEvidence

    source = Path(args.count_race_resume_report)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    if source_sha != args.count_race_resume_report_sha256:
        raise ValueError("count_resume:report_sha_mismatch")
    outer = json.loads(source.read_text(encoding="utf-8"))
    if getattr(args, "count_race_restart_evidence", None) or getattr(args, "count_race_restart_evidence_sha256", None):
        return _load_count_restart_resume(args, runtime, outer, source_sha)
    if outer.get("resumed_existing_race") is True:
        return _load_count_watch_resume(args, runtime, outer, source_sha)
    turn = outer["turn_reports"][-1]
    report = turn["race_route"]["report"]
    quick_pending = report.get("stop_reason") == "unsupported_screen:portrait_ui"
    last_path = Path(report["step_reports"][-1]["result"]["decision"]["evidence"]["image"])
    original_snapshot = last_path.parent / f"report_{len(report['step_reports']):03d}.json"
    if json.loads(original_snapshot.read_text(encoding="utf-8")) != report:
        raise ValueError("count_resume:stored_child_report_mismatch")
    schedule_path = Path(turn["race_schedule"]["path"])
    schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
    reservation = schedule["count_reservation"]
    if (outer.get("run_session_id") != args.run_session_id or outer.get("status") != "stopped"
        or outer.get("is_valid") is not False or turn.get("code") != 2 or turn["race_route"].get("code") != 0
        or turn.get("turn_index") != args.start_turn_index or turn.get("count_entry_confirmed") is not True
        or report.get("run_session_id") != args.run_session_id
        or report.get("observed_runner_turn") != args.start_turn_index
        or report.get("stop_reason") not in {"race_preview:view_result_locked", "race_list:scheduled_session_consumed", "unsupported_screen:portrait_ui"}
        or report.get("is_valid") is not True or report.get("status") != "stopped"
        or report.get("planned_race_ids") != [reservation["race_id"]]
        or report.get("schedule_packet_sha256") != schedule["decision"]["packet_sha256"]
        or turn["race_schedule"].get("packet_sha256") != report["schedule_packet_sha256"]
        or "count_race_result" in turn or turn.get("count_owner_handoffs")):
        raise ValueError("count_resume:original_owner_invalid")
    child_id = report["race_route_session_id"]
    if not isinstance(child_id, str) or len(child_id) != 32 or any(c not in "0123456789abcdef" for c in child_id):
        raise ValueError("count_resume:child_identity_invalid")
    ledger = runtime.orchestrator.goal_ledger_store.load(runtime.ledger_path, expected_run_session_id=args.run_session_id)
    if reservation["ledger_revision"] != ledger.revision or reservation["ledger_view_sha256"] != ledger.current_view_sha256:
        raise ValueError("count_resume:ledger_changed_or_result_recorded")
    main = Path(reservation["source_path"])
    provider = json.loads(main.with_suffix(".provider.json").read_text(encoding="utf-8"))
    anchor = provider["state_context"]["scenario_state"]["career_calendar_anchor"]
    if provider["source"]["sha256"] != reservation["source_frame_sha256"]:
        raise ValueError("count_resume:main_source_mismatch")
    rebuilt = build_count_race_reservation(ledger=ledger, calendar=runtime.orchestrator.race_calendar,
        main_anchor=anchor, main_source_path=main, observed_runner_turn=args.start_turn_index,
        eligibility=CountRaceEligibilityEvidence(**reservation["eligibility"]))
    if rebuilt.to_dict() != schedule:
        raise ValueError("count_resume:reservation_changed")
    inspected = json.loads((schedule_path.parent / "count_eligibility_inspection.json").read_text(encoding="utf-8"))
    baseline = inspected["inspection"]["step_reports"][-1]["result"]["route_transition"]
    current = _load_race_owner_session(args)
    if (inspected.get("is_valid") is not True or inspected.get("run_session_id") != args.run_session_id
        or inspected["inspection"]["ledger_revision"] != ledger.revision
        or current.to_dict() != baseline or current.current_state != "main_menu"
        or current.observation_sha256 != reservation["source_frame_sha256"]):
        raise ValueError("count_resume:owner_baseline_changed")
    steps = report["step_reports"]
    if (not isinstance(steps, list) or len(steps) < (5 if quick_pending else 4)
        or [row.get("step") for row in steps] != list(range(1, len(steps) + 1))
        or type(report.get("performed_steps")) is not int
        or report["performed_steps"] != len(steps) - 1):
        raise ValueError("count_resume:step_sequence_invalid")
    identities = [("enter_race_from_main_menu", "ready_main_menu", "main_menu.race"),
                  ("enter_selected_target_race", "race_list", "race_list.primary_entry"),
                  ("confirm_race_entry", "race_detail_confirm", "race_confirm.primary")]
    for index, row in enumerate(steps):
        result = row["result"]
        decision, packet, gate = result["decision"], result["frame_safety"], result["safety_verdict"]
        path = Path(decision["evidence"]["image"])
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if (packet.get("source_image_sha256") != sha or gate.get("source_image_sha256") != sha
            or gate.get("allowed") is not True or packet.get("text_status") != "ok" or packet.get("errors")
            or packet.get("dangerous") is not False):
            raise ValueError("count_resume:source_or_gate_invalid")
        if index < 3:
            reason, state, action = identities[index]
            receipt = result.get("route_action_receipt_source") or {}
            expected_receipt = {"action_id": action, "coordinate_name": action, "action_state": state,
                                "source_sha256": sha}
            if (result.get("performed") is not True or result.get("tap_performed") is not True
                or result.get("reason") != reason or decision.get("action") != "tap"
                or decision.get("reason") != reason or decision.get("route_state") != state
                or decision.get("tap", {}).get("coordinate_name") != action or gate.get("action_id") != action
                or {key: receipt.get(key) for key in expected_receipt} != expected_receipt
                or Path(str(receipt.get("source_path", ""))).resolve() != path.resolve()):
                raise ValueError("count_resume:actual_entry_chain_invalid")
        elif quick_pending and index == len(steps) - 2:
            action = "race_detail.view_result"
            receipt = result.get("route_action_receipt_source") or {}
            expected_receipt = {"action_id": action, "coordinate_name": action,
                                "action_state": "race_preview", "source_sha256": sha}
            if (result.get("performed") is not True or result.get("tap_performed") is not True
                or result.get("reason") != "view_race_result" or decision.get("reason") != "view_race_result"
                or decision.get("action") != "tap" or decision.get("route_state") != "race_preview"
                or (decision.get("tap") or {}).get("coordinate_name") != action or gate.get("action_id") != action
                or decision.get("consume_target_race_verification") or decision.get("target_race_verification") is not None
                or {key: receipt.get(key) for key in expected_receipt} != expected_receipt
                or Path(str(receipt.get("source_path", ""))).resolve() != path.resolve()):
                raise ValueError("count_resume:actual_quick_result_invalid")
        elif index < len(steps) - 1:
            if (result.get("performed") is not True or result.get("tap_performed") is True
                or result.get("reason") != ("count_race_post_confirm_wait" if quick_pending else "loading")
                or decision.get("reason") != result.get("reason") or decision.get("action") != "wait"
                or decision.get("tap") is not None
                or decision.get("route_state") != ("race_list" if quick_pending else "loading") or gate.get("action_id") is not None):
                raise ValueError("count_resume:intervening_action_invalid")
        elif (result.get("performed") is not False or result.get("tap_performed") is True
              or result.get("reason") != report["stop_reason"] or decision.get("action") != "stop"
              or decision.get("reason") != report["stop_reason"] or gate.get("reason") != "non_executing_decision"
              or gate.get("action_id") is not None):
            raise ValueError("count_resume:terminal_invalid")
    session = RaceRouteSession(planned_race_ids=tuple(report["planned_race_ids"]),
        schedule_packet_sha256=report["schedule_packet_sha256"])
    entry = steps[1]["result"]["decision"]
    confirmation = steps[2]["result"]["decision"]
    if (entry["target_race_verification"]["source_image_sha256"] != steps[1]["result"]["frame_safety"]["source_image_sha256"]
        or confirmation.get("consume_target_race_verification") is not True
        or confirmation["evidence"].get("prior_target_race_verification") != entry["target_race_verification"]):
        raise ValueError("count_resume:confirmation_proof_mismatch")
    session.stage_target_race_entry(entry)
    session.consume_target_race_entry()
    session.count_phase = "confirmed"
    name = reservation["eligibility"]["evidence"]["card"]["race_name"]
    title = tuple("".join(line.split()) for line in steps[-1]["result"]["frame_safety"]["visible_text"].splitlines()[:2])
    if report["stop_reason"] == "race_preview:view_result_locked" and title != ("GI", name):
        raise ValueError("count_resume:preview_identity_invalid")
    if report["stop_reason"] == "race_list:scheduled_session_consumed" and steps[-1]["result"]["decision"].get("route_state") != "race_list":
        raise ValueError("count_resume:terminal_invalid")
    session.count_resume_preview_title = ("GI", name)
    if quick_pending:
        from core.auto_trainer.race_route import RaceRouteExecutor, RaceRoutePolicy

        session.count_resume_preview_title = None
        for row in steps[3:-2]:
            value = row["result"]
            if RaceRouteExecutor._count_scope_error(copy.deepcopy(value["decision"]), session,
                RaceRoutePolicy(count_reserved_only=True), value["frame_safety"]["source_image_sha256"]) is not None:
                raise ValueError("count_resume:post_confirm_wait_invalid")
        viewed = steps[-2]["result"]
        lines = tuple("".join(line.split()) for line in viewed["frame_safety"]["visible_text"].splitlines() if line.strip())
        # The recorded spring preview displays parentheses absent on its card.
        displayed_name = "天王奖（春）" if name == "天王奖春" else name
        session.count_resume_preview_title = ("GI", displayed_name)
        if (lines[:2] != ("GI", displayed_name) and lines[:1] != (displayed_name,)
            or RaceRouteExecutor._count_scope_error(copy.deepcopy(viewed["decision"]), session,
                RaceRoutePolicy(count_reserved_only=True, allow_quick_result=True,
                    visible_text=viewed["frame_safety"]["visible_text"]),
                viewed["frame_safety"]["source_image_sha256"]) is not None):
            raise ValueError("count_resume:recorded_quick_preview_invalid")
        session.count_resume_preview_title = None
    invocation = count_race_cli.CountRaceInvocation(args.run_session_id, args.start_turn_index, session,
        lambda _: (_ for _ in ()).throw(ValueError("count_resume:reentry_forbidden")), race_route_session_id=child_id)
    invocation.steps.extend(copy.deepcopy(steps))
    # Reconstruct the existing guards from actual performed history. A stop
    # does not erase tap signatures; intervening loading waits do.
    for row in steps:
        result = row["result"]
        if result.get("performed") is not True:
            continue
        signature = count_race_cli._tap_signature(result)
        if signature is None:
            invocation.previous_tap_signature, invocation.repeated_tap_count = None, 0
            invocation.recent_tap_signatures.clear()
        else:
            invocation.repeated_tap_count = invocation.repeated_tap_count + 1 if signature == invocation.previous_tap_signature else 1
            invocation.previous_tap_signature = signature
            invocation.recent_tap_signatures.append(signature)
            del invocation.recent_tap_signatures[:-18]
    return schedule_path, invocation, {"source_report": str(source.resolve()), "source_report_sha256": source_sha,
                                      "original_step_count": len(steps), "owner_baseline": baseline,
                                      **({"quick_result_pending": True} if quick_pending else {})}


def _load_count_watch_resume(args, runtime, outer, source_sha):
    import cv2
    from core.auto_trainer.race_route import RaceRouteExecutor, RaceRoutePlanner, RaceRoutePolicy

    turn = outer["turn_reports"][-1]
    report, prior = turn["race_route"]["report"], turn["count_resume"]
    origin = json.loads(Path(prior["source_report"]).read_text(encoding="utf-8"))
    if len(origin["turn_reports"][-1]["race_route"]["report"]["step_reports"]) >= len(report["step_reports"]):
        raise ValueError("count_watch_resume:parent_history_not_shorter")
    original_args = copy.copy(args)
    original_args.count_race_resume_report = prior["source_report"]
    original_args.count_race_resume_report_sha256 = prior["source_report_sha256"]
    restart = prior.get("restart_evidence", {}) if prior.get("restart") is True else {}
    original_args.count_race_restart_evidence = restart.get("path")
    original_args.count_race_restart_evidence_sha256 = restart.get("sha256")
    schedule_path, invocation, original_audit = _load_count_race_resume(original_args, runtime)
    steps, prefix = report["step_reports"], len(invocation.steps)
    continuing_watch = original_audit.get("watching") is True
    quick_continuation = original_audit.get("quick_result_pending") is True
    quick_denied = "count_race:preflight:quick_result_animation_unverified"
    result_pending = report.get("stop_reason") == "race_result:continue_not_allowed"
    expected_stop = "count_race:count_race:rank_unverified" if result_pending else report.get("stop_reason")
    if (outer.get("is_valid") is not False or outer.get("status") != "stopped"
        or outer.get("stop_reason") != expected_stop
        or (result_pending and turn.get("count_race_error") != "count_race:rank_unverified")
        or outer.get("run_session_id") != args.run_session_id or outer.get("new_entry_actions") != 0
        or turn.get("turn_index") != args.start_turn_index or turn.get("count_entry_confirmed") is not True
        or report.get("is_valid") is not True or report.get("status") != "stopped"
        or report.get("stop_reason") not in ({quick_denied} if quick_continuation else {
            "unsupported_screen:event_choice", "race_scene:wait_limit_reached", "race_result:continue_not_allowed"})
        or report.get("race_route_session_id") != invocation.race_route_session_id
        or report.get("run_session_id") != args.run_session_id or report.get("observed_runner_turn") != args.start_turn_index
        or report.get("planned_race_ids") != list(invocation.session.planned_race_ids)
        or report.get("schedule_packet_sha256") != invocation.session.schedule_packet_sha256
        or "count_race_result" in turn or turn.get("count_owner_handoffs")
        or (len(steps) != prefix + 2 if quick_continuation else len(steps) < prefix + (3 if result_pending else 1 if continuing_watch else 5))
        or steps[:prefix] != invocation.steps
        or prior.get("original_step_count") != prefix or prior.get("owner_baseline") != original_audit["owner_baseline"]
        or [row.get("step") for row in steps] != list(range(1, len(steps) + 1))
        or type(report.get("performed_steps")) is not int
        or report["performed_steps"] != sum(row["result"].get("performed") is True for row in steps)):
        raise ValueError("count_watch_resume:history_invalid")
    if report["stop_reason"] == "race_scene:wait_limit_reached" and not count_race_cli.is_race_scene_wait_result(steps[-1]["result"]):
        raise ValueError("count_watch_resume:terminal_invalid")
    final_path = Path(steps[-1]["result"]["decision"]["evidence"]["image"])
    if json.loads((final_path.parent / f"report_{len(steps):03d}.json").read_text(encoding="utf-8")) != report:
        raise ValueError("count_watch_resume:stored_report_mismatch")
    actual_taps = [row["result"] for row in (steps[prefix:-1] if quick_continuation else steps[prefix:])
                   if row["result"]["decision"].get("action") == "tap"]
    attempt = Path(prior["attempt_path"])
    if actual_taps:
        first_tap = actual_taps[0]
        expected_attempt = {**original_audit, "race_route_session_id": invocation.race_route_session_id,
            "first_tap": {"action_id": first_tap["decision"]["tap"]["coordinate_name"],
                "source_path": first_tap["decision"]["evidence"]["image"],
                "source_sha256": first_tap["frame_safety"]["source_image_sha256"],
                "frame_safety": first_tap["frame_safety"], "safety_verdict": first_tap["safety_verdict"]}}
        if json.loads(attempt.read_text(encoding="utf-8")) != expected_attempt:
            raise ValueError("count_watch_resume:first_go_attempt_mismatch")
        if (continuing_watch or result_pending) and RaceRouteExecutor._count_scope_error(copy.deepcopy(first_tap["decision"]), invocation.session,
            RaceRoutePolicy(count_reserved_only=True, allow_skip_race_scene=True, allow_quick_result=True,
                            visible_text=first_tap["frame_safety"]["visible_text"]),
            first_tap["frame_safety"]["source_image_sha256"]) is not None:
            raise ValueError("count_watch_resume:first_tap_scope_invalid")
    elif not continuing_watch or attempt.exists():
        raise ValueError("count_watch_resume:missing_actual_tap")
    if result_pending and (continuing_watch or len(actual_taps) != 2):
        raise ValueError("count_watch_resume:quick_result_chain_invalid")
    required = [("view_race_result", "race_preview", "race_detail.view_result")] if result_pending else [] if continuing_watch or quick_continuation else [("go_to_race_from_detail", "race_detail", "race_detail.go_to_race"),
                ("confirm_race_playback", "race_playback_confirm", "race_confirm.primary")]
    watch_actions = {("race_result_continue", "race_result", "race_result.continue")} if result_pending or quick_continuation else {("race_scene_start_or_continue", "race_scene", "race_scene.start_or_continue"),
                     ("skip_or_advance_race_scene", "race_scene", "race_scene.skip_or_advance")}
    seen = set()
    for offset, row in enumerate(steps[prefix:]):
        result = row["result"]
        decision, packet, gate = result["decision"], result["frame_safety"], result["safety_verdict"]
        path = Path(decision["evidence"]["image"])
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if (sha != packet.get("source_image_sha256") or sha != gate.get("source_image_sha256")
            or gate.get("allowed") is not True or packet.get("text_status") != "ok"
            or packet.get("errors") or packet.get("dangerous") is not False
            or decision.get("consume_target_race_verification") or decision.get("target_race_verification") is not None):
            raise ValueError("count_watch_resume:source_or_gate_invalid")
        if row is steps[-1] and report["stop_reason"] != "race_scene:wait_limit_reached":
            if quick_continuation:
                if (result.get("performed") is not False or result.get("tap_performed") is not None
                    or result.get("reason") != quick_denied or decision.get("action") != "tap"
                    or (decision.get("reason"), decision.get("route_state"), (decision.get("tap") or {}).get("coordinate_name"))
                        != ("race_result_continue", "race_result", "race_result.continue")
                    or gate.get("action_id") != "race_result.continue" or gate.get("reason") != "specific_action_allowed"
                    or result.get("route_action_receipt_source") is not None):
                    raise ValueError("count_watch_resume:preflight_denied_invalid")
                continue
            if (result.get("performed") is not False or decision.get("action") != "stop"
                or result.get("tap_performed") is True or decision.get("tap") is not None
                or result.get("reason") != report["stop_reason"] or decision.get("reason") != report["stop_reason"]
                or gate.get("action_id") is not None or gate.get("reason") != "non_executing_decision"):
                raise ValueError("count_watch_resume:terminal_invalid")
            if result_pending and not RaceRoutePlanner._looks_like_ranking_list_result(cv2.imread(str(path))):
                raise ValueError("count_watch_resume:rank_stop_layout_invalid")
            continue
        if result.get("performed") is not True:
            raise ValueError("count_watch_resume:unknown_outcome")
        if decision.get("action") == "wait" and offset >= len(required):
            if (result.get("tap_performed") is True or gate.get("action_id") is not None
                or (result.get("reason"), decision.get("route_state")) not in {("loading", "loading"), ("race_scene_running", "race_scene")}):
                raise ValueError("count_watch_resume:wait_invalid")
            continue
        action_id = (decision.get("tap") or {}).get("coordinate_name")
        identity = (decision.get("reason"), decision.get("route_state"), action_id)
        allowed = {required[offset]} if offset < len(required) else watch_actions
        receipt = result.get("route_action_receipt_source") or {}
        expected_receipt = {"action_id": action_id, "coordinate_name": action_id,
                            "action_state": decision["route_state"], "source_sha256": sha}
        if (decision.get("action") != "tap" or result.get("tap_performed") is not True
            or result.get("reason") != decision.get("reason") or identity not in allowed
            or gate.get("action_id") != action_id
            or {key: receipt.get(key) for key in expected_receipt} != expected_receipt
            or Path(str(receipt.get("source_path", ""))).resolve() != path.resolve()):
            raise ValueError("count_watch_resume:actual_watch_action_invalid")
        if (result_pending or quick_continuation) and offset >= len(required):
            img = cv2.imread(str(path))
            perception = decision["evidence"]["perception"]
            if (RaceRoutePlanner._looks_like_ranking_list_result(img)
                or not (
                    RaceRoutePlanner._looks_like_rank_overlay_result(perception, img)
                    or RaceRoutePlanner._looks_like_large_rank_result_animation(perception, img)
                )
                or (decision["tap"].get("x"), decision["tap"].get("y")) != RaceRoutePlanner._screen_continue_point(img)):
                raise ValueError("count_watch_resume:nonrank_animation_unverified")
        seen.add(identity)
    if not continuing_watch and not watch_actions.issubset(seen):
        raise ValueError("count_watch_resume:watch_chain_incomplete")
    invocation.steps[:] = copy.deepcopy(steps)
    invocation.session.count_phase = "confirmed" if result_pending or quick_continuation else "watching"
    invocation.session.count_resume_preview_title = None
    invocation.session.count_resume_restart_title = None
    invocation.session.count_resume_watch_pending = not (result_pending or quick_continuation)
    for row in steps[prefix:]:
        result = row["result"]
        invocation.race_scene_waits = invocation.race_scene_waits + 1 if count_race_cli.is_race_scene_wait_result(result) else 0
        if result.get("performed") is not True:
            continue
        signature = count_race_cli._tap_signature(result)
        if signature is None:
            invocation.previous_tap_signature, invocation.repeated_tap_count = None, 0
            invocation.recent_tap_signatures.clear()
        else:
            invocation.repeated_tap_count = invocation.repeated_tap_count + 1 if signature == invocation.previous_tap_signature else 1
            invocation.previous_tap_signature = signature
            invocation.recent_tap_signatures.append(signature)
            del invocation.recent_tap_signatures[:-18]
    return schedule_path, invocation, {"source_report": str(Path(args.count_race_resume_report).resolve()),
        "source_report_sha256": source_sha, "original_step_count": len(steps), "watching": not (result_pending or quick_continuation),
        **({"result_pending": True} if result_pending or quick_continuation else {}),
        **({"quick_result_pending": True} if quick_continuation else {}),
        "prior_attempt_path": str(attempt), "prior_attempt_sha256": hashlib.sha256(attempt.read_bytes()).hexdigest() if actual_taps else None,
        **({"watch_chain": True} if continuing_watch else {}),
        "owner_baseline": original_audit["owner_baseline"]}


def _load_count_restart_resume(args, runtime, outer, source_sha):
    turn = outer["turn_reports"][-1]
    report, prior = turn["race_route"]["report"], turn["count_resume"]
    parent = json.loads(Path(prior["source_report"]).read_text(encoding="utf-8"))
    if len(parent["turn_reports"][-1]["race_route"]["report"]["step_reports"]) >= len(report["step_reports"]):
        raise ValueError("count_restart:parent_history_not_shorter")
    previous_args = copy.copy(args)
    previous_args.count_race_restart_evidence = previous_args.count_race_restart_evidence_sha256 = None
    previous_args.count_race_resume_report = prior["source_report"]
    previous_args.count_race_resume_report_sha256 = prior["source_report_sha256"]
    schedule_path, invocation, previous_audit = _load_count_race_resume(previous_args, runtime)
    steps, prefix = report["step_reports"], len(invocation.steps)
    if (previous_audit.get("watching") is not True or previous_audit.get("restart")
        or outer.get("resumed_existing_race") is not True or outer.get("is_valid") is not False
        or outer.get("status") != "stopped" or outer.get("stop_reason") != "race_scene:wait_limit_reached"
        or outer.get("run_session_id") != args.run_session_id or outer.get("new_entry_actions") != 0
        or turn.get("turn_index") != args.start_turn_index or turn.get("count_entry_confirmed") is not True
        or turn["race_route"].get("code") != 0 or report.get("is_valid") is not True or report.get("status") != "stopped"
        or report.get("stop_reason") != outer["stop_reason"] or "count_race_result" in turn or turn.get("count_owner_handoffs")
        or report.get("race_route_session_id") != invocation.race_route_session_id
        or report.get("run_session_id") != args.run_session_id or report.get("observed_runner_turn") != args.start_turn_index
        or report.get("planned_race_ids") != list(invocation.session.planned_race_ids)
        or report.get("schedule_packet_sha256") != invocation.session.schedule_packet_sha256
        or steps[:prefix] != invocation.steps or len(steps) <= prefix
        or {key: value for key, value in prior.items() if key != "attempt_path"} != previous_audit
        or Path(prior["attempt_path"]).exists()
        or [row.get("step") for row in steps] != list(range(1, len(steps) + 1))
        or type(report.get("performed_steps")) is not int
        or report["performed_steps"] != sum(row["result"].get("performed") is True for row in steps)):
        raise ValueError("count_restart:wait_history_invalid")
    final_path = Path(steps[-1]["result"]["decision"]["evidence"]["image"])
    if json.loads((final_path.parent / f"report_{len(steps):03d}.json").read_text(encoding="utf-8")) != report:
        raise ValueError("count_restart:stored_report_mismatch")
    for row in steps[prefix:]:
        result = row["result"]
        decision, packet, gate = result["decision"], result["frame_safety"], result["safety_verdict"]
        sha = hashlib.sha256(Path(decision["evidence"]["image"]).read_bytes()).hexdigest()
        if (result.get("performed") is not True or result.get("tap_performed") is True
            or result.get("reason") != "race_scene_running" or decision.get("reason") != "race_scene_running"
            or decision.get("action") != "wait" or decision.get("route_state") != "race_scene" or decision.get("tap") is not None
            or result.get("route_action_receipt_source") is not None or decision.get("consume_target_race_verification")
            or sha != packet.get("source_image_sha256") or sha != gate.get("source_image_sha256")
            or packet.get("text_status") != "ok" or packet.get("dangerous") is not False or packet.get("errors")
            or gate.get("allowed") is not True or gate.get("action_id") is not None):
            raise ValueError("count_restart:wait_tail_unverified")
    evidence_path = Path(args.count_race_restart_evidence)
    if hashlib.sha256(evidence_path.read_bytes()).hexdigest() != args.count_race_restart_evidence_sha256:
        raise ValueError("count_restart:evidence_sha_mismatch")
    observed = json.loads(evidence_path.read_text(encoding="utf-8"))
    started_path, stopped_path = evidence_path.parent / "restart_started.json", evidence_path.parent / "restart.json"
    started = json.loads(started_path.read_text(encoding="utf-8"))
    stopped = json.loads(stopped_path.read_text(encoding="utf-8"))
    if (started.get("authorization") != "user_explicit_restart_long_stalled_game"
        or started.get("run_session_id") != args.run_session_id or started.get("device") != args.adb_port
        or started.get("package") != "com.bilibili.umamusu" or started.get("game_commands") != []
        or stopped != {**started, "game_commands": [{"command": "am force-stop", "ok": True, "returncode": 0}]}
        or observed.get("status") != "new_game_process_observed" or observed.get("device") != args.adb_port
        or type(observed.get("ui_taps")) is not int or observed["ui_taps"] != 0
        or observed.get("old_pid") != started.get("old_pid") or not str(started.get("old_pid", "")).isdigit()
        or not str(observed.get("new_pid", "")).isdigit() or observed["new_pid"] == observed["old_pid"]
        or hashlib.sha256(Path(observed["source_path"]).read_bytes()).hexdigest() != observed["frame_safety"]["source_image_sha256"]):
        raise ValueError("count_restart:process_evidence_invalid")
    for path in (runtime.ledger_path, _route_transition_path(args)):
        receipts = [value for key, value in observed["state_files"].items() if Path(key).name == path.name]
        if (len(receipts) != 1 or receipts[0].get("mtime_predates_restart") is not True
            or receipts[0].get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest()):
            raise ValueError("count_restart:state_changed")
    invocation.steps[:] = copy.deepcopy(steps)
    invocation.race_scene_waits += len(steps) - prefix
    invocation.previous_tap_signature, invocation.repeated_tap_count = None, 0
    invocation.recent_tap_signatures.clear()
    reservation = json.loads(schedule_path.read_text(encoding="utf-8"))["count_reservation"]
    invocation.session.count_resume_restart_title = (reservation["eligibility"]["evidence"]["card"]["race_name"], "GI")
    return schedule_path, invocation, {**previous_audit,
        "source_report": str(Path(args.count_race_resume_report).resolve()), "source_report_sha256": source_sha,
        "original_step_count": len(steps), "restart": True, "preserved_race_scene_waits": invocation.race_scene_waits,
        "restart_evidence": {"path": str(evidence_path.resolve()), "sha256": args.count_race_restart_evidence_sha256,
            "started_sha256": hashlib.sha256(started_path.read_bytes()).hexdigest(),
            "force_stop_sha256": hashlib.sha256(stopped_path.read_bytes()).hexdigest(),
            "old_pid": observed["old_pid"], "new_pid": observed["new_pid"]}}
