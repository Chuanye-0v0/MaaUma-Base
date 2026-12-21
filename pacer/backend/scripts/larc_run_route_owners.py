"""Bounded fixed-race, fan-race and terminal-settlement delegation.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _terminal_finish_verified(hooks, ctx):
    path = ctx.root / "session/larc_terminal_finish.json"
    if not path.is_file():
        return False
    state = hooks._read(path)
    if (state.get("run_session_id") != ctx.run_id or state.get("device") != ctx.progress["device"]
            or state.get("turn_index") != ctx.progress["next_turn"] or state.get("status") != "submitted"):
        return False
    report = hooks._read(state["confirmation_report"])
    rows = report.get("step_reports", [])
    result = rows[-1].get("result", {}) if rows else {}
    return (result.get("performed") is True and result.get("tap_performed") is True
        and result.get("decision", {}).get("tap", {}).get("coordinate_name") == "safe_advance.finish_training"
        and bool(result.get("frame_safety", {}).get("source_image_sha256")))


def _finish_terminal(hooks, ctx, output, summary, save_summary):
    state_path = ctx.root / "session/larc_terminal_finish.json"
    if state_path.exists():
        return False, "terminal_finish_pending_or_submitted_requires_review"
    skills, code = hooks.run_larc_terminal_skills(run_root=ctx.root, output_dir=output / "skills",
        d1_root=ctx.d1_skill_root, external_skill_db_path=ctx.external_skill_db_path, adb_port=ctx.port)
    summary["terminal_skills"] = skills
    save_summary()
    if code or skills.get("ready_to_finish") is not True:
        return False, skills.get("stop_reason", "terminal_skills_stopped")
    points = skills["remaining_skill_points"]
    state = {"run_session_id": ctx.run_id, "device": ctx.progress["device"],
             "turn_index": ctx.progress["next_turn"], "status": "pending",
             "skills_report": skills["report_path"], "remaining_skill_points": points}
    for stage, action in (("entry", "career_end_finish"), ("confirmation", "finish_training")):
        report_path = output / stage / "report.json"
        state.update(stage=stage, pending_report=str(report_path))
        hooks._atomic_write_json(state_path, state)
        argv = ["--mode", "live", "--scenario", "larc", "--max-steps", "1",
            "--adb-port", str(ctx.port), "--run-session-id", ctx.run_id,
            "--transition-session-json", str(ctx.route), "--skip-session-json", str(ctx.skip),
            "--career-goal-ledger-json", str(ctx.ledger), "--career-goal-observed-turn", str(ctx.progress["next_turn"]),
            "--screenshot-dir", str(report_path.parent), "--expected-action-id", "safe_advance." + action,
            "--execute", "--confirm-token", "UG_PARENT_SAFE_ADVANCE_SANDBOX"]
        if stage == "entry":
            argv += ["--allow-career-end-finish-after-skill-handoff"]
            # Recheck the live finish-ready frame after a skip or D1 return.
            argv += ["--transition-resync", "--route-bootstrap-state", "live-career"]
        elif skills.get("status") == "skipped" or points > 0:
            argv += ["--allow-finish-training-with-unused-skill-points"]
        report, code = hooks.advance(hooks.advance_args(argv))
        hooks._atomic_write_json(report_path, report)
        summary["route_reports"].append({"path": str(report_path), "reason": report.get("stop_reason"), "code": code})
        save_summary()
        rows = report.get("step_reports", [])
        result = rows[-1].get("result", {}) if rows else {}
        if (code or result.get("performed") is not True or result.get("tap_performed") is not True
                or result.get("decision", {}).get("tap", {}).get("coordinate_name") != "safe_advance." + action
                or not result.get("frame_safety", {}).get("source_image_sha256")):
            return False, "terminal_finish_unverified:" + str(report.get("stop_reason"))
        state[stage + "_report"] = str(report_path)
    # Freeze this career's explicit choice only after both finish inputs were
    # verified. Old submitted receipts never gain a reroll on resume.
    if getattr(ctx, "terminal_skill_enabled", False) and getattr(ctx, "factor_plan", None):
        state["factor_plan"] = ctx.factor_plan
    state.update(status="submitted")
    hooks._atomic_write_json(state_path, state)
    return True, "terminal_finish_submitted"


def _race_owner_handoff_verified(hooks, ctx, report, race_output):
    """Verify the same-run owner receipt against the report and current route."""
    handoff_path = race_output / "owner_handoff.json"
    if report.get("owner_handoff_path") != str(handoff_path) or not handoff_path.is_file():
        return False
    handoff = hooks._read(handoff_path)
    if (handoff.get("before", {}).get("run_session_id") != ctx.run_id
            or handoff.get("report_sha256") != hooks._canonical_sha256(report)
            or handoff.get("after") != hooks.RouteTransitionSession.load(
                ctx.route, expected_run_session_id=ctx.run_id).to_dict()):
        return False
    return True


def _run_fixed_race(hooks, ctx, race_root, summary, save_summary, *, resume=False,
                    new_exchange_after_race=False, first_win_rescue=False, live_source=None):
    checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"
    checkpoint = hooks._read(checkpoint_path) if checkpoint_path.is_file() else {}
    previously_entered = (
        checkpoint.get("run_session_id") == ctx.run_id
        and checkpoint.get("turn_index") == ctx.progress["next_turn"]
        and hooks._fixed_race_entry_confirmed(checkpoint.get("steps") or [])
    )
    kwargs = {"resume": True} if resume else {}
    if live_source is not None:
        kwargs['live_source'] = live_source
        previously_entered = live_source.get('entered') is True
    if first_win_rescue:
        kwargs["first_win_rescue"] = True
    cut_hook=getattr(ctx,'cut_farming_hook',None)
    if cut_hook is not None and getattr(cut_hook,'session',None) is not None:
        kwargs['debut_clock_retry']=cut_hook.session.config.debut_clock_retry
    if new_exchange_after_race:
        kwargs["new_exchange_after_race"] = True
        previously_entered = False
    if ctx.incomplete_first_arc_turn == ctx.progress["next_turn"] and (
            ctx.incomplete_first_arc_accepted or resume):
        kwargs["incomplete_first_arc_turn"] = ctx.incomplete_first_arc_turn
    report, code = hooks.run_larc_race_route(
        run_root=ctx.root, output_dir=race_root, adb_port=ctx.port, max_steps=24,
        safety_analyzer=getattr(ctx, "screen_reader", None), **kwargs)
    reason = str(report.get("stop_reason", "race_stopped"))
    race_steps = report.get("step_reports") or []
    entered_here = not previously_entered and hooks._fixed_race_entry_confirmed(race_steps)
    first_text = str(race_steps[0].get("result", {}).get("frame_safety", {}).get(
        "visible_text", "")) if race_steps else ""
    # The representative exchange is inserted after the last December action;
    # unlike a dated race day, it does not consume another calendar slot.
    automatic_exchange = "".join(first_text.split()).startswith("凯旋门代表交流赛")
    calendar_consumed = entered_here and not automatic_exchange
    from scripts.larc_race_transport import race_timing_summary
    summary["race_reports"].append({"path": str(race_root / "report.json"), "code": code,
                                    "reason": reason, "entry_confirmed_here": entered_here,
                                    "calendar_turn_consumed": calendar_consumed,'race_turn':ctx.progress['next_turn'],
                                    'cut_debut_race':report.get('cut_debut_race',False),
                                    'clock_retries_used':report.get('clock_retries_used',0),
                                    'clock_items_committed':report.get('clock_items_committed',0),
                                    'clock_free_retries':report.get('clock_free_retries',0),
                                    'timing':race_timing_summary(report),
                                    'fan_shortfall_returned_to_home':report.get('fan_shortfall_returned_to_home')})
    hooks._adopt_wait_stops(summary, report.get('technical_wait_stops', []), race_root / 'report.json')
    hooks._record_race_executor_error(summary, report, code)
    if report.get("first_win_rescue"):
        summary["race_reports"][-1]["first_win_rescue"] = True
    if calendar_consumed:
        summary["fixed_races_consumed_this_run"] += 1
        summary["consumed_turns_this_run"] += 1
    save_summary()
    if code or report.get("is_valid") is not True:
        return False, reason
    if not _race_owner_handoff_verified(hooks, ctx, report, race_root):
        return False, "race_owner_handoff_unverified"
    ctx.incomplete_first_arc_accepted = False
    continuation = getattr(ctx, 'continuation_runtime', None)
    if continuation is not None:
        continuation.observe_report(report)
    return True, reason


def _settle_finished_career(hooks, ctx, output, summary, save_summary):
    probe = getattr(ctx, "transition_probe", None)
    if probe is not None:
        probe.close()
        ctx.transition_probe = None
    settlement, code = hooks.run_larc_terminal_settlement(run_root=ctx.root,
        output_dir=output / "settlement", d1_root=ctx.d1_skill_root, adb_port=ctx.port)
    summary["terminal_settlement"] = settlement
    hooks._adopt_wait_stops(summary, settlement.get('technical_wait_stops', []),
        settlement.get('report_path', output / 'settlement/report.json'))
    hooks._record_career_outcome(ctx, {}, hooks.Path(settlement.get("report_path", output / "settlement/report.json")), summary)
    if code:
        save_summary()
        return None, "terminal_settlement_stopped:" + str(settlement.get("reason"))
    summary.update(status="completed", career_complete=True, stop_reason="normal_settlement_complete",
        completion_scope="normal_settlement")
    save_summary()
    return None, "normal_settlement_complete"


def _run_fan_race(hooks, ctx, pending, race_output, summary, save_summary, commit_consumption, *, resume=False):
    if not resume:return False,'supplemental_fan_race_disabled'
    turn, goal = pending.get("turn_index"), pending.get("fan_goal")
    turn_root = hooks.Path(pending["output"]).resolve()
    if (pending.get("run_session_id") != ctx.run_id or pending.get("device") != ctx.progress["device"]
            or not hooks.fan_goal_due(goal) or goal["source"]["run_session_id"] != ctx.run_id
            or goal["source"]["turn_index"] != turn or turn not in {ctx.progress["next_turn"], ctx.progress["next_turn"] - 1}
            or turn_root == ctx.root or not turn_root.is_relative_to(ctx.root)):
        raise ValueError("fan_race_pending_context_mismatch")
    row = {"turn_index": turn, "output": str(turn_root), "kind": "fan_race", "fan_goal": goal,
           "turn_consumed": False, "resumed": resume}
    summary["turns"].append(row)
    checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"

    def account(value):
        receipt = hooks._fan_race_receipt(ctx, value, turn)
        if receipt is None:
            return False
        row["execution"] = receipt
        if ctx.progress["next_turn"] == turn:
            commit_consumption(row, receipt)
        elif hooks._read(turn_root / "action_receipt.json") != receipt:
            raise ValueError("fan_race_recorded_receipt_mismatch")
        else:
            row["turn_consumed"] = True
        return True

    def checkpoint():
        saved = hooks._read(checkpoint_path) if checkpoint_path.is_file() else {}
        if (saved.get("run_session_id") != ctx.run_id or saved.get("device") != ctx.progress["device"]
                or saved.get("turn_index") != turn or saved.get("fan_goal") != goal):
            return {}
        return saved

    saved = checkpoint()
    if not account(saved):
        return False,'fan_race_unsubmitted_not_resumed'
    if saved.get("status") != "stopped":
        return False, "fan_race_checkpoint_requires_review"
    save_summary()
    try:
        report, code = hooks.run_larc_race_route(run_root=ctx.root, output_dir=race_output,
            adb_port=ctx.port, max_steps=24, fan_goal=goal, resume=resume,
            safety_analyzer=getattr(ctx, "screen_reader", None))
    except Exception:
        account(checkpoint())  # The adapter persists confirmation before later route work.
        raise
    consumed = account(report)
    reason = str(report.get("stop_reason", "fan_race_stopped"))
    from scripts.larc_race_transport import race_timing_summary
    summary["race_reports"].append({"path": str(race_output / "report.json"), "code": code,
        "reason": reason, "fan_goal": goal,'timing':race_timing_summary(report)})
    hooks._record_race_executor_error(summary, report, code)
    save_summary()
    if code or report.get("is_valid") is not True:
        return False, reason
    if not consumed:
        return False, "fan_race_confirmation_unverified"
    if not _race_owner_handoff_verified(hooks, ctx, report, race_output):
        return False, "race_owner_handoff_unverified"
    ctx.pending.unlink()
    return True, reason
