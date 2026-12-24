"""Own a bounded career segment and persist its confirmed consumption receipts."""

from .finalization import finish
from .resume import attach, resume_owners
from .state import CareerRun
from .turns import run_turns


def run_segment(hooks, args):
    started_at = hooks.monotonic()
    from scripts.larc_live_takeover import enabled as live_takeover_enabled, reset_live_contexts
    live_takeover = live_takeover_enabled(args)
    attachment = (reset_live_contexts(args.run_root, f'127.0.0.1:{args.adb_port}')
                  if live_takeover else None)
    ctx = hooks._context(args)
    if args.execute and getattr(args, "training_records", None) in {"keep", "discard"}:
        try:
            from core.auto_trainer.pacer_storage import record_retention
            record_retention(ctx.root, ctx.progress["device"], args.training_records)
        except Exception as error:
            import logging
            logging.getLogger(hooks.__name__).warning("截图保留设置未记录：%s", type(error).__name__)
    ctx.notify_manual_handoff = hooks._notify_manual_handoff
    hooks._attach_continuation_runtime(ctx, args)
    ctx.live_takeover = live_takeover
    ctx.live_takeover_year1_adapt_recheck = bool(live_takeover)
    ctx.ss_sieve_player_takeover = getattr(args, '_player_live_takeover', False) is True
    output = ctx.root / ("autonomous_" + hooks.datetime.now().strftime("%y%m%d%H%M%S_") + hooks.uuid.uuid4().hex[:4])
    output.mkdir()
    ctx.segment_root = output
    summary = {"run_session_id": ctx.run_id, "device": ctx.progress["device"], "output": str(output),
               "policy_version": hooks.policy_version(hooks.load_goal_config(ctx.root / "goal.json")),
                   "policy_branch": hooks.policy_branch(hooks.load_goal_config(ctx.root / "goal.json")),
               "status": "running" if args.execute else "dry_run", "career_complete": False,
               "max_actions": args.max_actions, "actions_completed_this_run": 0,
               "consumed_turns_this_run": 0, "fixed_races_consumed_this_run": 0,
               "start_progress": hooks.deepcopy(ctx.progress), "turns": [], "route_reports": [], "race_reports": [],
               "adaptation_reports": []}
    if getattr(args, '_panel_player_resume_history', None):
        summary['player_resume_history'] = hooks.deepcopy(args._panel_player_resume_history)

    pause_baseline = hooks.current().snapshot()['paused_seconds'] if hooks.current() is not None else 0.

    def save_summary(*, final=False):
        summary["elapsed_seconds"] = hooks.monotonic() - started_at
        if hooks.current() is not None:
            summary["control_timing"] = hooks.current().snapshot()
            if getattr(ctx, 'continuation_runtime', None) is not None:
                summary['wall_elapsed_seconds'] = summary['elapsed_seconds']
                summary['human_wait_seconds'] = max(0., summary['control_timing']['paused_seconds'] - pause_baseline)
                summary['elapsed_seconds'] = max(0., summary['elapsed_seconds'] - summary['human_wait_seconds'])
        summary["final_progress"] = hooks.deepcopy(ctx.progress)
        from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
        summary['manual_handoff'] = manual_handoff_snapshot(ctx.root)
        summary['technical_wait_stop_counts'] = hooks._wait_stop_counts(summary.get('technical_wait_stops', []))
        try:
            hooks._atomic_write_json(output / "summary.json", summary, buffered_diagnostic=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33}:
                raise
            # This is display telemetry, not an action receipt or progress
            # ledger. A busy reader must not terminate or replay game actions.
            summary["summary_write_failures"] = summary.get("summary_write_failures", 0) + 1
            summary["summary_write_warning"] = f"{type(exc).__name__}:{exc}"
            if summary["summary_write_failures"] == 1:
                print("[pacer] summary file busy; continuing with persisted action progress", file=hooks.sys.stderr)
            if final:
                hooks._atomic_write_json(output / "summary.final.json", summary, buffered_diagnostic=True)

    def commit_consumption(row, receipt):
        from core.career_runtime.flow import save_consumption
        updated = save_consumption(
            turn=row.get("turn_index",ctx.progress["next_turn"]), receipt=receipt,
            receipt_path=hooks.Path(row["output"]) / "action_receipt.json",
            progress=ctx.progress, progress_path=ctx.root / "progress.json",
            write=hooks._atomic_write_json)
        ctx.progress = updated
        row["turn_consumed"] = True
        try:
            from core.auto_trainer.larc_strategy_params import unified_larc_enabled
            if (unified_larc_enabled(hooks.load_goal_config(ctx.root/'goal.json'))
                    or hooks._ss_sieve_config(ctx, 'year1_end') is not None
                    or hooks._ss_sieve_config(ctx, 'pre_debut_end') is not None):
                from core.auto_trainer.larc_action_history import record_confirmed_action
                record_confirmed_action(ctx.root/'session', ctx.run_id, row['turn_index'],
                                        row.get('kind'), hooks.Path(row['output'])/'action_receipt.json')
        except (OSError, ValueError, TypeError, KeyError) as error:
            row['strategy_history_note'] = type(error).__name__
        target = receipt.get('target')
        ctx.event_training_action = ({
            'status':'accepted', 'run_session_id':ctx.run_id,
            'turn_index':row['turn_index'], 'training_type':target,
            'basis':'executed_training_action',
        } if row.get('kind') == 'train' and target in {'speed','stamina','power','guts','wisdom'} else None)
        if ctx.event_training_action is not None:
            from core.auto_trainer.larc_mei_contact import record_contact
            try:
                contact=record_contact(ctx.root/'session',ctx.run_id,row['turn_index'],
                    hooks.Path(row['output'])/'decision/turns/turn_000/state.json',receipt)
                if contact is not None:row['mei_contact']=contact
            except (OSError,ValueError,TypeError) as error:
                row['mei_contact_note']=type(error).__name__  # Optional strategy history, not an action retry.
        summary["actions_completed_this_run"] += 1
        summary["consumed_turns_this_run"] += 1
        save_summary()

    save_summary()
    ctx.batch_limit = args.max_actions
    if not args.execute:
        return summary, 0
    continuation = getattr(ctx, 'continuation_runtime', None)
    if continuation is not None:
        resumed = continuation._resume_pending()
        if resumed and resumed.get('stop_reason') == 'continuation_handoff':
            summary.update(status='handoff', stop_reason='continuation_handoff',
                           within_scope_complete=True, normal_settlement_complete=False)
            save_summary(final=True)
            return summary, 0
    from core.auto_trainer.stop_frame_observer import StopFrameObserver
    stop_frames = StopFrameObserver(ctx).bind() if getattr(ctx,'cut_farming_hook',None) is None else None
    try:
        career = CareerRun(hooks, args, ctx, output, summary, save_summary, commit_consumption)
        result = attach(career, live_takeover, attachment)
        if result is not None:
            return result
        result = resume_owners(career)
        if result is not None:
            return result
        result = run_turns(career)
        if result is not None:
            return result
    except hooks.LarcAIPause as exc:
        from core.auto_trainer.larc_ai_nodes import pause_summary
        ctx.pending.unlink(missing_ok=True)
        pause_summary(hooks.current(),summary,exc,save_summary)
    except hooks.ResumeFromCurrentPage:
        summary.update(status="reattach", stop_reason="player_resume_current_page")
    except hooks.RunStopped as exc:
        summary.update(status="stopped", stop_reason=exc.reason, stopped_by_control=True)
        if exc.reason == "manual_final_arc_finish_handoff":
            from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
            handoff = manual_handoff_snapshot(ctx.root)
            if (handoff.get("status") == "handed_off" and handoff.get("terminal") is True
                    and handoff.get("reason") == exc.reason):
                # The configured final-Arc handoff ends script ownership, not
                # the career itself. Keep actual control stops as failures.
                summary.update(status="handoff", handoff="manual", stopped_by_control=False)
    except hooks.MeiOutingInspectionError as exc:
        hooks._record_outing_inspection_failure(summary, exc)
    except Exception as exc:
        from core.auto_trainer.stop_screenshot_evidence import safe_capture_failure
        failure=safe_capture_failure(getattr(exc,'capture_failure',None)or getattr(ctx,'capture_failure',None))
        stop_reason = (
            "capture_failed"
            if failure and str(exc) in {"live_takeover_capture_failed", "live_takeover_adb_connect_failed"}
            else "execution_exception"
        )
        hooks._stop(summary, stop_reason)
        err_payload = None
        try:
            from core.auto_trainer.runner_error_diagnostics import record_runner_error
            err_payload = record_runner_error(
                ctx.root,
                exc,
                reason=stop_reason,
                mode="career" if getattr(ctx, "cut_farming_hook", None) is None else "cut",
                run_id=ctx.run_id,
            )
        except Exception:
            err_payload = None
        safe_msg = hooks._sanitize_error_message(exc, ctx)
        if err_payload and err_payload.get("location") and err_payload.get("line"):
            summary["error"] = f"{type(exc).__name__}@{err_payload['location']}:{err_payload['line']}:{safe_msg}"
        else:
            summary["error"] = f"{type(exc).__name__}:{safe_msg}"
        if failure:summary['capture_failure']=failure
    finally:
        finish(hooks, args, ctx, output, summary, save_summary, stop_frames)
    return summary, 0 if summary["status"] in {"batch_limit_reached", "completed", "year_checkpoint", "handoff"} else 2
