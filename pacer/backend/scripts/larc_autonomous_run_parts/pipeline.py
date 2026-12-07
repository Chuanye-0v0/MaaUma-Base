"""Execute one turn, recover a confirmed receipt, and route its outcome."""

from .state import TurnFlow


def execute_pipeline(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    summary = career.summary
    save_summary = career.save_summary
    commit_consumption = career.commit_consumption
    control_reobservations = career.control_reobservations
    turn = turn_state.index
    provider = turn_state.provider
    sieve_ready_evidence = turn_state.sieve_ready_evidence
    turn_root = turn_state.turn_root
    fan_ss_plan = turn_state.fan_ss_plan
    outing = turn_state.outing
    row = turn_state.row
    supporter_goal = turn_state.supporter_goal

    before_ss = set(hooks._read(ctx.roster).get("ss_executions", []))
    outing_session_path = ctx.root / "session/larc_friend_outing.json"
    turn_state.before_outing = hooks._read(outing_session_path).get("receipts", []) if outing_session_path.is_file() else []
    hooks._manual_home_checkpoint(ctx, provider)
    hooks._atomic_write_json(ctx.pending, {"run_session_id": ctx.run_id, "turn_index": turn,
                                     "output": str(turn_root)})
    save_summary()
    argv = ["--goal-config", str(ctx.root / "goal.json"), "--output-root", str(turn_root / "capture"),
            "--actual-group-id", f"t{turn:03d}_{hooks.uuid.uuid4().hex[:6]}", "--run-session-id", ctx.run_id,
            "--turn-index", str(turn), "--source-state-key", f"{ctx.run_id}_turn{turn:03d}",
            "--operator-id", "larc-autonomy", "--state-context-provider", "main-menu-png",
            "--main-menu-screenshot-path", str(career.source), "--start-screen", "main-menu",
            "--settle-seconds", "0.25",
            "--adb-port", str(ctx.port), "--transition-session-json", str(ctx.route),
            "--skip-session-json", str(ctx.skip), "--capture-live", "--capture-execute",
            "--capture-confirm-token", "CAPTURE_UG_PARENT_LIVE_TABS",
            "--prefer-larc-ss", "--allow-partial-live-sidecar",
            "--initialize-larc-reward-cycles",
            "--run-dir", str(turn_root / "decision"), "--mode", "live",
            "--max-turns", "1", "--execute-training-confirm", "--training-confirm-token", "UG_PARENT_AUTOTRAINER_SANDBOX"]
    try:
        turn_args = hooks.pipeline_args(argv)
        turn_args._main_menu_provider_report = provider
        turn_args._larc_history_owner = 'autonomous'
        turn_args._safety_analyzer = ctx.screen_reader
        last_purchase = getattr(ctx, "last_training_purchase", None)
        if isinstance(last_purchase, dict) and last_purchase.get("turn") == turn:
            turn_args._larc_last_training_purchase = dict(last_purchase)
        from core.auto_trainer.larc_joint_career.session import current_marker
        career_main = current_marker(ctx, turn)
        if career_main is not None:
            turn_args._larc_career_joint_main = career_main
        sieve_capture = {}
        if sieve_ready_evidence is not None:
            sieve_capture['larc_ss_sieve_pre_action'] = lambda capture: hooks._ss_sieve_from_capture(
                ctx, turn_args, capture, turn_state.sieve_config, sieve_ready_evidence, summary)
        turn_state.report, turn_state.code = hooks.run_pipeline(turn_args, training_parser=career.parser,
            **sieve_capture,
            **({"larc_fan_plan": fan_ss_plan} if fan_ss_plan is not None else {}),
            **({"larc_friend_outing": outing} if outing is not None else {}),
            **({"larc_supporter_goal": supporter_goal} if supporter_goal is not None else {}),
            **({"larc_pre_action": lambda captured: hooks._training_growth(ctx, captured, turn_state.menu_text,
                turn_root / "growth", summary, save_summary)} if ctx.allow_adaptations else {}))
    except hooks.ReplanTurn:
        # The action executor has sent no consuming input. Discard its
        # old choice and re-enter normal capture/decision from the UI.
        row["control_interrupted_before_action"] = True
        control_reobservations[turn] = control_reobservations.get(turn, 0) + 1
        ctx.pending.unlink(missing_ok=True)
        career.source, career.reason = hooks._route_to_menu(ctx, turn_root / "control_resume", summary, save_summary)
        return TurnFlow.REOBSERVE
    except Exception as exc:
        hooks._atomic_write_json(turn_root / "pipeline_exception.json", {
            "error": f"{type(exc).__name__}:{exc}", "turn_index": turn,
            "run_session_id": ctx.run_id,
        })
        # SS is persisted immediately by its executor, before later route work.
        # Recover only that explicit receipt; never infer a training action.
        new_ss = [entry["receipt"] for entry in hooks._read(ctx.roster).get("ss_execution_participants", [])
                  if entry.get("source_sha256") not in before_ss
                  and hooks._valid_ss_receipt(entry.get("receipt", {}), ctx, turn)]
        recovered_outing = hooks._new_persisted_outing(ctx, turn, turn_state.before_outing)
        if new_ss and recovered_outing is not None:
            raise ValueError("multiple_consuming_action_receipts") from exc
        if recovered_outing is not None:
            row.update(kind="outing", execution=recovered_outing)
            commit_consumption(row, recovered_outing)
        elif len(new_ss) == 1:
            row["kind"] = "ss"
            commit_consumption(row, new_ss[0])
        if recovered_outing is not None or len(new_ss) == 1:
            row["post_action_exception_warning"] = f"{type(exc).__name__}:{exc}"
            ctx.pending.unlink(missing_ok=True)
            save_summary()
            career.source, career.reason = hooks._route_to_menu(ctx, turn_root / "after_observation_error",
                summary, save_summary, post_action=True)
            return TurnFlow.REOBSERVE
        raise


def resolve_pipeline(career, turn_state):
    hooks = career.hooks
    args = career.args
    ctx = career.ctx
    summary = career.summary
    save_summary = career.save_summary
    page_retries = career.page_retries
    control_reobservations = career.control_reobservations
    turn = turn_state.index
    turn_root = turn_state.turn_root
    row = turn_state.row
    report = turn_state.report
    code = turn_state.code

    hooks._atomic_write_json(turn_root / "pipeline_report.json", {"code": code, "report": report}, buffered_diagnostic=True)
    row.update(pipeline_status=report.get("status"), pipeline_code=code)
    hooks._record_pipeline_growth_failure(summary, row, report, turn)
    if report.get("status") == "primary_gain_occluded_suspected" and report.get("turn_consumed") is False:
        row["primary_gain_occlusion"] = summary["primary_gain_occlusion"] = report["primary_gain_occlusion"]
        summary["error"] = report.get("operator_alert")
        career.reason = "primary_gain_occluded_suspected"
        ctx.pending.unlink(missing_ok=True)
        hooks._stop(summary, career.reason)
        save_summary()
        return TurnFlow.STOP
    if code == 0 and report.get('status') == 'ss_sieve_return_home' and report.get('turn_consumed') is False:
        career.source, career.reason = hooks._ss_sieve_return_home(ctx, turn_root, report['ss_sieve_evidence'],
            summary, save_summary)
        if career.source is None:
            return TurnFlow.STOP
        return TurnFlow.REOBSERVE
    if (report.get('control_boundary')=='larc_ai_pause'
            or (report.get('stages',{}).get('live_loop') or {}).get('control_boundary')=='larc_ai_pause'):
        raise hooks.LarcAIPause({'reason':'training_ai_unavailable'})
    if code == 0 and report.get("status") in {"larc_growth_recollect", "larc_ss_information_recollect"}:
        ctx.pending.unlink()
        if report.get("status") == "larc_growth_recollect":
            ctx.growth_recollections[turn] = turn_state.retry + 1
            recollect_dir = "growth_after"
        else:
            row["ss_information_recollect"] = True
            recollect_dir = "ss_information_after"
        career.source, career.reason = hooks._route_to_menu(ctx, turn_root / recollect_dir, summary, save_summary)
        return TurnFlow.REOBSERVE  # Collect fresh previews after purchases or page recovery.
    kind, receipt, failure = hooks._action_result(report, ctx, turn)
    if kind is None:
        recovered_outing = hooks._new_persisted_outing(ctx, turn, turn_state.before_outing)
        if recovered_outing is not None:
            kind, receipt, failure = "outing", recovered_outing, "mei_outing_post_action_failed"
    if kind is None:
        cut_hook=getattr(ctx,'cut_farming_hook',None)
        if (cut_hook is not None and code==0
                and callable(getattr(cut_hook,'observe_supporter_deadline',None))
                and cut_hook.observe_supporter_deadline(ctx,report)):
            # No consuming action was selected. Return through the
            # normal page owner, then check cut before authorizing the
            # existing discard route; never abandon on the SS preview.
            row['supporter_deadline']=report['goal_deadline']
            ctx.pending.unlink(missing_ok=True)
            save_summary()
            career.source,career.reason=hooks._route_to_menu(ctx,turn_root/'supporter_deadline_home',summary,save_summary)
            return TurnFlow.REOBSERVE
        handoff = hooks.pipeline_page_handoff(report)
        if handoff is not None:
            if hooks.outing_replan_handoff(report):
                replan=hooks.accept_outing_replan(ctx,report)
                if replan is None:
                    career.reason='mei_outing_replan_unverified'
                    hooks._record_terminal_pipeline_failure(summary,row,report,code)
                    return TurnFlow.STOP
                row['execution_reason']=replan
                ctx.pending.unlink(missing_ok=True)
                save_summary()
                # Re-enter the original home/identity owner. This is not
                # a training-entry attempt and spends no 30s page budget.
                career.source,career.reason=hooks._route_to_menu(ctx,turn_root/'outing_replan',summary,save_summary)
                control_reobservations[turn]=control_reobservations.get(turn,0)+1
                return TurnFlow.REOBSERVE
            import cv2
            row["page_handoff"] = handoff
            ctx.pending.unlink(missing_ok=True)
            budget = career.handoff_budgets.setdefault(turn, hooks._career_transition_budget())
            frame_path = handoff.get("source_path")
            frame = cv2.imread(str(frame_path)) if frame_path and hooks.Path(frame_path).is_file() else None
            budget.observe(image=frame)
            budget_exhausted = budget.expired
            if budget_exhausted or page_retries.get(turn, 0) >= 30:
                career.reason = "training_entry_no_progress_timeout"
                hooks._record_wait_stop(ctx, summary, budget, career.reason, turn_root / 'pipeline.json',
                    surface=handoff.get('surface'), owner='training_entry',
                    trigger='budget_expired' if budget_exhausted else 'retry_limit',
                    retry_count=page_retries.get(turn, 0))
                return TurnFlow.STOP
            page_retries[turn] = page_retries.get(turn, 0) + 1
            if frame_path and hooks.Path(frame_path).is_file():
                hooks._await_late_career_page(ctx, frame_path)
            career.source, career.reason = hooks._route_to_menu(ctx, turn_root / "page_changed", summary, save_summary, post_action=True)
            return TurnFlow.REOBSERVE  # Discard the old state and training choice; read the actual home again.
        ctx.pending.unlink()
        execution = report.get("stages", {}).get("live_loop", {}).get("execution", {})
        retry_reason = hooks._pre_action_reading_retry_reason(report, page_retries.get(turn, 0))
        if retry_reason is not None:
            # These stages precede every consuming action. A single
            # bad capture/reading does not terminate the whole career;
            # return through the normal UI owner and try a fresh read.
            page_retries[turn] = page_retries.get(turn, 0) + 1
            row["pre_action_reading_retry"] = retry_reason
            career.source, career.reason = hooks._route_to_menu(ctx, turn_root / "reading_retry",
                summary, save_summary)
            return TurnFlow.REOBSERVE
        career.reason = str(execution.get("reason") or report.get("status", "pipeline_did_not_execute"))
        hooks._record_terminal_pipeline_failure(summary, row, report, code)
        return TurnFlow.STOP
    row.update(kind=kind, execution=receipt)
    # Keep the raw execution even if persisting its route receipt fails.
    hooks._atomic_write_json(turn_root / "execution.json", receipt)
    if kind in {"train", "rest", "normal_outing"}:
        recorder = hooks._record_training_route_receipt if kind == "train" else hooks._record_rest_route_receipt
        route_receipt = recorder(args=hooks.SimpleNamespace(route_transition_json=str(ctx.route),
                                                      run_session_id=ctx.run_id), execution=receipt)
        hooks._atomic_write_json(turn_root / "route_receipt.json", route_receipt)
    career.commit_consumption(row, receipt)
    if getattr(args, "training_records", None) == "keep":
        from core.auto_trainer.training_review import archive_training_turn
        try:
            row["training_review"] = archive_training_turn(ctx.root, row, report)
        except (OSError, ValueError, KeyError) as exc:
            row["training_review_warning"] = str(exc)
    if failure and failure not in {"ss_post_action_failed", "mei_outing_post_action_failed"}:
        career.reason = failure
        return TurnFlow.STOP
    ctx.pending.unlink()
    if failure or code or report.get("is_valid") is not True:
        # The confirmed consuming receipt is already persisted above.
        # A failed post-animation observation is not permission to
        # replay it, nor a reason to kill the whole run. Observe the
        # next actual page through the existing bounded route owner.
        row["post_action_observation_warning"] = failure or str(report.get("status"))
        save_summary()
    career.source, career.reason = hooks._route_to_menu(ctx, turn_root / "after", summary, save_summary,
                                    post_action=kind in {"train", "rest", "ss", "outing", "normal_outing"})
    if args.training_records == "discard" and career.source is not None and career.reason == "ready_main_menu":
        try:
            from core.auto_trainer.training_review import discard_consumed_training_images
            row["training_image_cleanup"]=discard_consumed_training_images(ctx.root,row)
            if row["training_image_cleanup"].get("removed",0)>0:
                career.parser.refresh_larc_roster(ctx.run_id)
        except Exception as exc:
            row["training_image_cleanup_warning"]=type(exc).__name__
        save_summary()
    if (summary["status"] == "running" and summary["consumed_turns_this_run"] >= args.max_actions
            and career.reason in {"race_day_main_menu", "batch_limit_reached"}):
        summary.update(status="batch_limit_reached", stop_reason="batch_limit_reached")
        return TurnFlow.STOP
