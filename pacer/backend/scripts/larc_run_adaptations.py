"""Owned adaptation resumption and optional growth preparation.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _resumable_adaptation_selection(session):
    return (session.stage == "selecting" and not session.inspect_only
        and session.receipt is None
        and (session.submitted_source_sha256 is None or session.pending_retry_used))


def _adaptation_resume_candidates(hooks, ctx):
    """Read this run's purchase owners, excluding transaction-free inspections."""
    candidates, ignored = [], []
    for phase in hooks.PHASE_SLOT_COUNTS:
        path = ctx.root / "session" / f"larc_adaptation_{phase}.json"
        if not path.exists():
            continue
        session = hooks.LarcAdaptationSession.load(path, ctx.run_id)
        row = {"phase": session.phase, "stage": session.stage,
            "inspect_only": session.inspect_only, "returned": session.returned,
            "has_plan": session.plan is not None,
            "has_submission": session.submitted_source_sha256 is not None,
            "has_receipt": session.receipt is not None}
        transaction_free = (session.stage == "selecting"
            and (session.inspect_only or session.plan is None)
            and session.submitted_source_sha256 is None and session.receipt is None)
        if session.returned or transaction_free:
            # Keep the file unchanged. An inspection/empty preparation is not
            # a second purchase owner and cannot authorize any purchase.
            ignored.append(row)
        else:
            candidates.append(session)
    return candidates, ignored


def _return_unowned_adaptation_grid(hooks, ctx, output):
    """Only inspect and return from a currently proved zero-pending grid."""
    route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
    if route.last_action_id in {
            "safe_advance.larc_adaptation_review", "safe_advance.larc_adaptation_upgrade",
            "safe_advance.larc_adaptation_level_up"}:
        # No matching ledger is not evidence that a preceding input failed.
        return {"ok": False, "reason": "larc_adaptation_resume_submission_not_safe"}
    output = hooks.Path(output)
    output.mkdir(parents=True, exist_ok=True)
    session_path = output / "inspection_session.json"
    hooks.LarcAdaptationSession(ctx.run_id, path=session_path, inspect_only=True,
                          inspect_grid_only=True).save()
    # The existing inspection planner cannot select, review or buy. It only
    # returns after the current grid proves pending_cost == 0; a confirmation,
    # selected-cost grid or unreadable return stays with its original reason.
    result = hooks.return_from_growth_inspection(ctx, session_path, output / "return")
    return {**result, "inspection_only": True, "purchase_phase_adopted": False}


def _resume_submitted_adaptation(hooks, ctx, output, summary, save_summary):
    """Restore an owned selection or unfinished purchase before generic routing."""
    if not ctx.allow_adaptations or ctx.expected is not None:
        return None
    pending = []
    selection_owner = False
    route_path = getattr(ctx, "route", None)
    if route_path is not None and hooks.Path(route_path).is_file():
        route = hooks.RouteTransitionSession.load(route_path, expected_run_session_id=ctx.run_id)
        if (tuple(route.expected_next_states) == ("modal",)
                and isinstance(route.last_action_id, str)
                and route.last_action_id.startswith("safe_advance.larc_adaptation_")):
            from core.auto_trainer.safe_advance_transition import expected_next_states_for_decision
            successors = expected_next_states_for_decision({"action":"tap",
                "reason":route.last_action_id.removeprefix("safe_advance."),
                "tap":{"coordinate_name":route.last_action_id}})
            if set(successors) == {"modal", "loading"}:
                # Upgrade only the old observation contract, not the recorded
                # action, source, position, purchase receipt or game progress.
                route.expected_next_states = tuple(successors)
                route.transition_version += 1
                route.save(route_path)
        selection_owner = (route.current_state in {"modal", "loading"}
            and route.last_action_id in {
                "safe_advance.larc_adaptation_open", "safe_advance.larc_adaptation_select",
                "safe_advance.larc_adaptation_level_up", "safe_advance.larc_adaptation_review",
                "wait:larc_adaptation_selected_level_loading", "wait:larc_adaptation_modal_loading",
                "wait:larc_adaptation_grid_loading"})
    for phase in hooks.PHASE_SLOT_COUNTS:
        path = ctx.root / "session" / f"larc_adaptation_{phase}.json"
        if not path.exists():
            continue
        session = hooks.LarcAdaptationSession.load(path, ctx.run_id)
        if (not session.returned and not session.inspect_only
                and (session.stage in {"submission_pending", "awaiting_result", "complete"}
                     or (hooks._resumable_adaptation_selection(session) and session.plan is not None
                         and (selection_owner or (session.pending_retry_used
                             and session.submitted_source_sha256 is not None))))):
            pending.append(session)
    if not pending:
        return None
    if len(pending) != 1:
        return False, "larc_adaptation_resume_requires_unique_session"
    session = pending[0]
    if session.stage == "selecting":
        ready, _, reason = hooks._ensure_adaptation(ctx, session.phase, output, summary, save_summary)
        return ready, reason
    # A saved pending attempt may now show a harmless result notice. Let its
    # existing owner observe/close it; the planner still forbids re-submission.
    if session.submitted_source_sha256 is None:
        return False, "larc_adaptation_submission_outcome_unknown"
    if session.stage == "complete" and session.receipt is None:
        return False, "larc_adaptation_resume_receipt_missing"
    ready, _, reason = hooks._ensure_adaptation(ctx, session.phase, output, summary, save_summary)
    return ready, reason


def _partial_first_arc_race_ready(report):
    """A settled Pt shortfall is a weaker race state, not a broken transaction."""
    session = report.get("session") or {}
    receipt = session.get("receipt") or {}
    plan = session.get("plan") or {}
    phase = report.get("phase")
    if (report.get("stop_reason") != "larc_adaptation_phase_incomplete"
            or phase != session.get("phase")
            or phase not in {"first_arc", "first_arc_defer_language"}
            or session.get("returned") is not True):
        return False
    deferred = plan.get("deferred_slots") or []
    if not deferred or not set(deferred).issubset({6, 7}):
        return False
    required_early = (0, 1, 2, 3, 5) if phase == "first_arc_defer_language" else (0, 1, 2, 3, 4, 5)
    if session.get("stage") == "complete":
        levels = receipt.get("levels") or []
        after_points = receipt.get("after_points")
        return bool(
            receipt.get("pending_cost") == 0
            and len(levels) == 10 and all(type(v) is int for v in levels)
            and all(levels[i] >= 2 for i in required_early) and min(levels[6:8]) >= 1
            and levels == plan.get("targets")
            and type(after_points) is int and 0 <= after_points < 200
        )
    if (session.get("stage") == "selecting"
            and session.get("submitted_source_sha256") is None
            and session.get("receipt") is None
            and plan.get("cost") == 0):
        levels = plan.get("targets") or []
        baseline_points = plan.get("baseline_points")
        return bool(
            plan.get("baseline_levels") == levels
            and len(levels) == 10 and all(type(v) is int for v in levels)
            and all(levels[i] >= 2 for i in required_early) and min(levels[6:8]) >= 1
            and type(baseline_points) is int and 0 <= baseline_points < 200
        )
    return False


def _locked_hope_final_race_ready(report):
    """A locked game bonus with no possible purchase is not a broken workflow."""
    session = report.get('session') or {}
    plan = session.get('plan') or {}
    levels = plan.get('targets') or []
    return bool(report.get('stop_reason') == 'larc_adaptation_phase_incomplete'
        and report.get('phase') == session.get('phase') == 'final_arc'
        and session.get('stage') == 'selecting' and session.get('returned') is True
        and session.get('submitted_source_sha256') is None and session.get('receipt') is None
        and plan.get('cost') == 0 and plan.get('baseline_levels') == levels
        and len(levels) == 10 and all(type(value) is int for value in levels)
        and min(levels[:8]) >= 2 and levels[8] == 0
        and plan.get('deferred_slots') == [8])


def _ensure_adaptation(hooks, ctx, phase, output, summary, save_summary):
    """Reuse a proven report, or delegate one bounded phase without replacing its session."""
    if phase in {"first_overseas_race", "first_arc"}:
        from core.auto_trainer.larc_language_deferral import selected_language_deferred_phase
        selected_phase = selected_language_deferred_phase(ctx.root, phase, ctx.progress["next_turn"],
                                                          hooks.load_goal_config(ctx.root / "goal.json"))
        if selected_phase != phase:
            if hooks.Path(output).name == f"adaptation_{phase}":
                output = hooks.Path(output).with_name(f"adaptation_{selected_phase}")
            phase = selected_phase
    if phase == "first_arc" and ctx.incomplete_first_arc_turn == ctx.progress["next_turn"]:
        path = ctx.root / "session/larc_adaptation_first_arc.json"
        session = hooks.LarcAdaptationSession.load(path, ctx.run_id)
        plan = session.plan or {}
        targets = plan.get("targets", [])
        settled = session.stage == "complete" or (
            session.stage == "selecting" and plan.get("cost") == 0
            and plan.get("baseline_levels") == targets)
        if (session.phase != phase or session.inspect_only or not session.returned
                or not settled or len(targets) < 8
                or any(level < 2 for level in targets[:6]) or targets[6:8] != [0, 0]
                or plan.get("deferred_slots") != [6, 7]):
            raise ValueError("first_arc_exception_context_mismatch")
        ctx.incomplete_first_arc_accepted = True
        summary.setdefault("adaptation_exceptions", []).append({
            "run_session_id": ctx.run_id, "device": ctx.progress["device"],
            "turn_index": ctx.progress["next_turn"], "phase": phase, "phase_complete": False,
            "reason": "user_approved_locked_adaptations_entry", "session_path": str(path),
            "deferred_slots": list(session.plan["deferred_slots"])})
        save_summary()
        return True, False, "user_approved_incomplete_first_arc"
    if phase in ctx.ready_adaptations:
        return True, False, ctx.ready_adaptations[phase]
    if phase in {'first_overseas_race','first_arc','foy_prelude','final_arc'}:
        from core.auto_trainer.larc_ai_nodes import checkpoint_choice
        choice=checkpoint_choice(ctx,'adaptation_checkpoint',{'phase':phase},reason='expedition_or_required_adaptation')
        if choice is not None and not choice.get('cached'):
            summary.setdefault('ai_checkpoints',[]).append(choice);save_summary()
    index_path = ctx.root / "session/larc_adaptation_ready.json"
    index = hooks._read(index_path) if index_path.exists() else {
        "run_session_id": ctx.run_id, "device": ctx.progress["device"], "phases": {},
    }
    if index.get("run_session_id") != ctx.run_id or index.get("device") != ctx.progress["device"]:
        raise ValueError("larc_adaptation_ready_index_context_mismatch")
    reference = index["phases"].get(phase) or index.get("partial_phases", {}).get(phase)
    reused = reference is not None
    if reused:
        report_path = hooks.Path(reference).resolve(strict=True)
        if not report_path.is_relative_to(ctx.root):
            raise ValueError("larc_adaptation_ready_report_outside_run")
        report, code = hooks._read(report_path), 0
        session_path = ctx.root / "session" / f"larc_adaptation_{phase}.json"
        session = hooks.LarcAdaptationSession.load(session_path, ctx.run_id)
        if (report.get("run_session_id") != ctx.run_id or report.get("device") != ctx.progress["device"]
                or report.get("phase") != phase or report.get("phase_session_path") != str(session_path)
                or session.phase != phase or not session.returned or session.inspect_only
                or report.get("session") != session.to_dict()):
            raise ValueError("larc_adaptation_ready_report_session_mismatch")
    else:
        report_path = output / "report.json"
        report, code = hooks.run_larc_adaptation(run_root=ctx.root, output_dir=output, adb_port=ctx.port,
            phase=phase, max_steps=48, safety_analyzer=getattr(ctx, "screen_reader", None))
    reason = str(report.get("stop_reason", "larc_adaptation_stopped"))
    summary["adaptation_reports"].append({"phase": phase, "path": str(report_path),
        "code": code, "reason": reason, "reused": reused})
    save_summary()
    locked_hope = hooks._locked_hope_final_race_ready(report)
    if code in {0, 2} and (hooks._partial_first_arc_race_ready(report) or locked_hope):
        # Keep the policy's desired levels and original partial report intact.
        # The forced race can use the actual committed levels, without another
        # shop visit or claiming that every planned bonus was purchased.
        reason = "larc_adaptation_partial_race_ready"
        summary["adaptation_reports"][-1].update(partial_phase_accepted=True,
            deferred_slots=list(report["session"]["plan"]["deferred_slots"]))
        if locked_hope:
            summary['adaptation_reports'][-1].update(locked_condition='凯旋门的希望未获得',
                phase_complete=False, additional_purchase_submitted=False)
        if not reused:
            index.setdefault("partial_phases", {})[phase] = str(report_path)
            hooks._atomic_write_json(index_path, index)
        ctx.ready_adaptations[phase] = reason
        save_summary()
        return True, not reused, reason
    if (code or report.get("is_valid") is not True or report.get("phase_complete") is not True
            or report.get("status") != "ready"
            or reason not in {"larc_adaptation_verified", "larc_adaptation_already_ready"}):
        return False, False, reason if not reused else "larc_adaptation_ready_report_unverified"
    if not reused:
        index["phases"][phase] = str(report_path)
        hooks._atomic_write_json(index_path, index)
    ctx.ready_adaptations[phase] = reason
    return True, not reused, reason


def _safe_recover_optional_growth(hooks, ctx, result, output, turn, key, phase, race_day, from_training, summary, save_summary):
    """For non-mandatory training-turn growth checks, safely exit an unsubmitted grid instead of killing the run."""
    if race_day or result.get("ok"):
        return result
    if result.get("reason") == "larc_adaptation_submission_outcome_unknown":
        return hooks._record_growth_failure(summary, {**result, "recovery_blocked": "submission_outcome_unknown"}, turn, output, save_summary)
    for session_file in (ctx.root / "session").glob("larc_adaptation_*.json"):
        try:
            saved = hooks._read(session_file)
        except Exception:
            continue
        if saved.get("run_session_id") == ctx.run_id and saved.get("stage") in {"submission_pending", "awaiting_result"}:
            return hooks._record_growth_failure(
                summary,
                {**result, "recovery_blocked": "submission_in_flight", "blocking_session": str(session_file)},
                turn,
                output,
                save_summary,
            )
    recovered = hooks.timed_call("growth_safe_recovery_return", hooks._return_unowned_adaptation_grid, ctx, output / "safe_recovery_return")
    if recovered.get("ok") is True:
        original_reason = result.get("reason")
        if key is not None:
            ctx.growth_checks.add(key)
        diagnostic = {
            **result,
            "turn_index": turn,
            "path": str(output),
            "recommended_phase": phase,
            "original_reason": original_reason,
            "degraded_growth_skipped": True,
            "recovery_result": recovered,
        }
        summary.setdefault("growth_adaptations", []).append(diagnostic)
        save_summary()
        return {
            **result,
            "ok": True,
            "upgraded": False,
            "degraded_growth_skipped": True,
            "degraded_reason": original_reason,
            "reason": "growth_degraded_returned_home",
            "recovery_result": recovered,
            "requires_recollection": bool(from_training),
        }
    return hooks._record_growth_failure(
        summary,
        {**result, "recommended_phase": phase, "recovery_attempt": recovered},
        turn,
        output,
        save_summary,
    )


def _prepare_growth(hooks, ctx, period, text, output, summary, save_summary,
                    *, preferred_training=None, race_day=False, from_training=False, state=None, goal=None):
    turn = ctx.progress["next_turn"]
    if from_training and getattr(ctx, "growth_purchase_turn", None) == turn:
        return None  # Refreshed previews go straight to action comparison.
    key = hooks.growth_check_key(ctx.root, period, text,
        preferred_training=preferred_training, race_day=race_day, state=state, goal=goal)
    kwargs = dict(preferred_training=preferred_training, race_day=race_day, state=state, goal=goal)
    cached_key=key is not None and key in ctx.growth_checks
    if key is None or cached_key:
        # Only explicit193 can quote known current facts below the old shop
        # floor or reattach after an old cache hit. Never inspect unknowns.
        from core.auto_trainer.larc_joint_career.dispatch import enabled as career_enabled
        from core.auto_trainer.larc_joint_career.binding import source as career_source
        from core.auto_trainer.larc_calendar import period_ordinal
        bound=career_source(state) if state is not None else None
        growth=(state.scenario_state or{}).get('larc_growth_observation')or{} if state is not None else{}
        observed_source=growth.get('source')or{} if isinstance(growth,dict)else{}
        frame=growth.get('source_frame_sha256')if isinstance(growth,dict)else None
        points=growth.get('adaptation_points')if isinstance(growth,dict)else None
        cached=getattr(ctx,'growth_grid',None)
        cached_grid=cached.get('grid')if isinstance(cached,dict)else None
        day=period_ordinal(period.get('value')or{})if isinstance(period,dict)and period.get('status')=='verified'else None
        actual_period=(state.scenario_state or{}).get('larc_period')or{} if state is not None else{}
        actual_day=period_ordinal(actual_period.get('value')or{})if isinstance(actual_period,dict)and actual_period.get('status')=='verified'and isinstance(actual_period.get('value'),dict)else None
        if (not from_training or race_day or not career_enabled(goal)or day not in(36,37,38,39,41)
                or actual_day!=day or bound is None or bound['run_session_id']!=ctx.run_id or state.turn!=turn
                or getattr(getattr(ctx,'args',None),'allow_adaptations',True)is not True
                or not isinstance(cached_grid,dict)or cached_grid.get('pending_cost')!=0 or cached_grid.get('errors')
                or not isinstance(cached.get('period'),dict)or not isinstance(growth,dict)
                or growth.get('status')!='accepted'or growth.get('turn_index')!=turn
                or not isinstance(observed_source,dict)or observed_source.get('run_session_id')!=ctx.run_id
                or observed_source.get('turn_index')!=turn or not isinstance(frame,str)or not frame
                or observed_source.get('sha256')!=frame or type(points)is not int or points<0
                or(not cached_key and points>=200)):
            return None
        result=hooks.timed_call("growth_quote_cached", hooks.cached_growth_recommendation, ctx, period, text, **kwargs)
        if (not isinstance(result,dict)or not result.get('ok')
                or(result.get('recommendation',{}).get('career_joint')or{}).get('applied')is not True):
            return None
        # A pure NoBuy quote must be reattached even after an earlier check
        # of this capture. The existing purchased-turn guard still runs first.
        key=('career193_known_low_wallet',ctx.run_id,turn,day,points,
             tuple(sorted(bound['page_sha256'].items())))
    else:
        if key in ctx.growth_checks:return None
        result = hooks.timed_call("growth_quote_cached", hooks.cached_growth_recommendation, ctx, period, text, **kwargs)
    if result is not None:
        from core.auto_trainer.larc_ai_nodes import growth_choice
        result=growth_choice(ctx,period,result,state=state,goal=goal,race_day=race_day)
        from core.auto_trainer.larc_language_deferral import record_purchase_plan
        record_purchase_plan(ctx.root, turn, result["recommendation"],
            goal or hooks.load_goal_config(ctx.root / "goal.json"), grid=result.get("grid"))
    if result is not None and not result["recommendation"].get("phase"):
        ctx.growth_checks.add(key)
        result.update(requires_recollection=False, visited=False)
        summary.setdefault("growth_adaptations", []).append({"turn_index": turn, **result})
        save_summary()
        return result
    source = None
    if from_training:
        source, reason = hooks.timed_call("growth_exit_training", hooks._route_to_menu,
                                    ctx, output / "to_menu", summary, save_summary)
        if source is None:
            return hooks._record_growth_failure(summary, {"ok": False, "reason": reason},
                                          turn, output, save_summary)
    if result is None:
        result = hooks.timed_call("growth_grid_inspect_and_quote", hooks.inspect_growth_adaptation,
                            ctx, output / "grid", period, stay_on_grid=True, **kwargs)
    if not result.get("ok"):
        return hooks._safe_recover_optional_growth(
            ctx, result, output, turn, key, (result.get("recommendation") or {}).get("phase"),
            race_day, from_training, summary, save_summary,
        )
    from core.auto_trainer.larc_ai_nodes import growth_choice
    result=growth_choice(ctx,period,result,state=state,goal=goal,race_day=race_day)
    from core.auto_trainer.larc_language_deferral import record_purchase_plan
    record_purchase_plan(ctx.root, turn, result["recommendation"],
        goal or hooks.load_goal_config(ctx.root / "goal.json"), grid=result.get("grid"))
    result["visited"] = True
    if result.get("grid"):
        ctx.growth_grid = {"period": period.get("value"), "grid": result["grid"]}
    phase = result["recommendation"].get("phase")
    if phase:
        ready, executed, reason = hooks.timed_call("growth_purchase_and_verify", hooks._ensure_adaptation,
                                             ctx, phase, output / phase, summary, save_summary)
        purchased = ready and executed and reason == "larc_adaptation_verified"
        result.update(ok=ready, upgraded=purchased, reason=reason,
                      requires_recollection=purchased and from_training)
        if ready:
            phase_path = ctx.root / "session" / f"larc_adaptation_{phase}.json"
            if phase_path.exists():
                purchased_session = hooks.LarcAdaptationSession.load(phase_path, ctx.run_id)
                receipt = purchased_session.receipt or {}
                from core.auto_trainer.larc_joint_career.session import remember_verified
                remember_verified(ctx, result["recommendation"], receipt, phase_path,
                    verified=purchased)
                if receipt.get("levels") is not None:
                    ctx.growth_grid = {"period": period.get("value"), "grid": {
                        "levels": receipt["levels"], "points": receipt["after_points"],
                        "pending_cost": 0, "errors": []}}
        if purchased and from_training:
            ctx.growth_purchase_turn = turn
            before_levels = (result.get("grid") or {}).get("levels")
            after_levels = (getattr(ctx, "growth_grid", {}) or {}).get("grid", {}).get("levels")
            if (isinstance(before_levels, list) and isinstance(after_levels, list)
                    and len(before_levels) == len(after_levels) == 10):
                slots = ("guts", "stamina", "power", "speed", "wisdom")
                changed = [name for index, name in enumerate(slots)
                    if type(before_levels[index]) is int and type(after_levels[index]) is int
                    and after_levels[index] > before_levels[index]]
                if changed:
                    ctx.last_training_purchase = {"turn": turn, "training_type": changed[0],
                        "training_types": changed, "basis": "verified_same_turn_level_receipt"}
    else:
        returned = hooks.timed_call("growth_return_home", hooks.return_from_growth_inspection,
                              ctx, result["inspection_session_path"], output / "return")
        result.update(ok=returned["ok"], reason=returned["reason"], requires_recollection=False)
        source = returned.get("menu_source")
    if result.get("ok") and from_training and not result.get("requires_recollection"):
        if phase:  # A live visit can find the requested upgrade already acquired.
            source, reason = hooks.timed_call("growth_return_home", hooks._route_to_menu,
                                        ctx, output / "return_home", summary, save_summary)
        restored = hooks.timed_call("growth_restore_training", hooks.restore_training_menu,
                              ctx, source, output / "restore_training")
        result.update(ok=restored["ok"], reason=restored["reason"])
    if not result.get("ok") and not race_day:
        return hooks._safe_recover_optional_growth(
            ctx, result, output, turn, key, phase, race_day, from_training, summary, save_summary,
        )
    if result.get("ok"):
        ctx.growth_checks.add(key)
    summary.setdefault("growth_adaptations", []).append({"turn_index": turn,
        "path": str(output), **result})
    save_summary()
    return result


def _training_growth(hooks, ctx, state, text, output, summary, save_summary):
    return hooks._prepare_growth(ctx, state.scenario_state.get("larc_period", {}), text,
        output, summary, save_summary,
        from_training=True, state=state, goal=hooks.load_goal_config(ctx.root / "goal.json"))
