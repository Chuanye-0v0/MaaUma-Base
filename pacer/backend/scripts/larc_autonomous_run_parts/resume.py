"""Reconnect to live takeover and resume persisted race or adaptation owners."""


def attach(career, live_takeover, attachment):
    hooks = career.hooks
    args = career.args
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary

    if hooks.current() is not None:
        hooks.current().checkpoint("starting")
    from core.auto_trainer.larc_manual_handoff import checkpoint as manual_handoff_checkpoint
    if not hooks._cut_screening(ctx):
        manual_handoff_checkpoint(ctx)
    ctx.transition_probe = hooks._make_transition_probe(ctx)
    if live_takeover and not hooks._terminal_finish_verified(ctx):
        from scripts.larc_live_takeover import observe_current
        if getattr(args, '_player_live_takeover', False):
            from core.auto_trainer.inspection_resume import return_from_inspection
            inspection = return_from_inspection(ctx, None, output/'player_inspection',
                allow_handoff=True)
            summary['player_inspection'] = inspection
            if not inspection.get('ok'):
                hooks._stop(summary, inspection['reason'])
                return summary, 2
        scene = observe_current(ctx, output/'live_takeover',
            adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
        if scene.get('received_login_reward') is True:
            from scripts.larc_same_account_reconnect import reconnect_existing_career
            recovery = reconnect_existing_career(ctx, output/'live_takeover_reward_continue',
                title_start_submitted=True, require_existing_career=True,
                adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
            summary.setdefault('date_change_recoveries', []).append(recovery)
            save_summary()
            if not recovery.get('ok'):
                hooks._stop(summary,recovery.get('reason','date_change_resume_failed'))
                return summary,2
            scene = observe_current(ctx, output/'live_takeover_reward_resumed',
                adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
        if (ctx.root/'session/ordinary_setup.json').is_file() and scene.get('source'):
            from scripts.larc_ordinary_entry import prepare_ordinary_entry
            entry=prepare_ordinary_entry(ctx,scene,output/'ordinary_entry')
            summary['ordinary_entry']=entry
            save_summary()
            if not entry.get('ok'):
                if entry.get('normal_stop') is True:
                    summary.update(normal_stop=True,resource_status=entry.get('resource_status'),stop_message=entry.get('message'))
                    hooks._stop(summary,entry['reason']);return summary,0
                hooks._stop(summary,entry['reason']);return summary,2
            if entry.get('changed'):
                ctx.ordinary_career_opening = (ctx.ordinary_career_opening
                    or entry.get('new_career_started') is True)
                scene=observe_current(ctx,output/'ordinary_entry_takeover',
                    adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
        if (scene.get('cut_debut_race') or scene.get('ordinary_clock_retry')) and attachment.get('clock_retry_state'):
            scene['clock_retry_state'] = attachment['clock_retry_state']
        summary['live_takeover'] = dict(attachment, current_scene=scene)
        save_summary()
        if getattr(args,'_new_cycle_live_takeover',False) and scene.get('owner')=='unknown':
            summary['entry_message']='当前页面不能安全接手。请先进入与配置角色一致的凯旋门育成；资源确认页面请自行处理后再开始新一轮。'
            hooks._stop(summary,'new_cycle_current_scene_unverified')
            save_summary()
            return summary,2
        if scene['owner'] == 'race' and ctx.allow_fixed_races:
            ready, career.reason = hooks._run_fixed_race(ctx, output/'live_race', summary, save_summary,
                                           live_source=scene)
            if not ready:
                hooks._stop(summary, career.reason)
                return summary, 2


def resume_owners(career):
    hooks = career.hooks
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary

    ledger_store = hooks.CareerGoalLedgerStore()
    if not ctx.ledger.exists():
        ledger_store.write_atomic(ctx.ledger, hooks.CareerGoalLedger.empty(ctx.run_id))
    ledger_store.load(ctx.ledger, expected_run_session_id=ctx.run_id)
    if ctx.recovery is not None:
        hooks._atomic_write_json(output / "recovery.json", ctx.recovery)
        ctx.pending.unlink()
        summary["recovery_path"] = str(output / "recovery.json")
        save_summary()
    if ctx.fan_pending is not None:
        checkpoint_path=ctx.root/'session/larc_race_checkpoint.json'
        old_checkpoint=hooks._read(checkpoint_path) if checkpoint_path.is_file() else {}
        receipt=hooks._fan_race_receipt(ctx,old_checkpoint,ctx.fan_pending.get('turn_index'))
        if receipt is not None:
            ready, career.reason = hooks._run_fan_race(ctx, ctx.fan_pending, output / "fan_race_resume",
                summary, save_summary, career.commit_consumption, resume=True)
            if not ready:
                hooks._stop(summary, career.reason)
                return summary, 2
        else:
            if old_checkpoint.get('entry_consumed') is True:
                hooks._stop(summary,'fan_race_confirmed_receipt_missing');return summary,2
            if (ctx.fan_pending.get('run_session_id')!=ctx.run_id or ctx.fan_pending.get('device')!=ctx.progress['device']
                    or ctx.fan_pending.get('turn_index')!=ctx.progress['next_turn']):
                hooks._stop(summary,'fan_race_pending_context_mismatch');return summary,2
            career.source,career.reason=hooks._route_to_menu(ctx,output/'unsubmitted_fan_observation',summary,save_summary,observe_only=True)
            if career.reason!='ready_main_menu' or career.source is None:
                hooks._stop(summary,'fan_race_unsubmitted_handoff');return summary,2
            # Fresh main menu proves no supplemental race owns the page.
            # Retain the old checkpoint/report as evidence; remove only the intent.
            summary['unsubmitted_fan_pending']={'status':'cancelled_at_main_menu','pending':ctx.fan_pending,'source':career.source}
            ctx.pending.unlink();ctx.fan_pending=None;save_summary()
    checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"
    checkpoint = hooks._read(checkpoint_path) if checkpoint_path.exists() else None
    dialogue_race_resume=False
    if (checkpoint is not None and checkpoint.get('status')=='handed_off'
            and checkpoint.get('stop_reason')=='post_race_dialogue' and ctx.transition_probe is not None):
        from core.auto_trainer.race_route import RaceRoutePlanner
        try:
            image=ctx.transition_probe.adb.read_frame(deadline=hooks.monotonic()+1.)
            dialogue_race_resume=image is not None and RaceRoutePlanner._race_preview_action_points(image) is not None
        except (OSError,RuntimeError,AttributeError,TypeError):
            pass
    if checkpoint and checkpoint.get("fan_goal") is None and (checkpoint.get("status") != "handed_off" or dialogue_race_resume):
        exchange_entry_recovery=(checkpoint.get('status')=='blocked'
            and checkpoint.get('stop_reason')=='race_day_entry_postcondition_failed')
        checkpoint_steps = checkpoint.get("steps") or []
        catalog_error_resume = hooks._catalog_read_error_resume(checkpoint,
            checkpoint_steps[-1].get("result", {}) if checkpoint_steps else {})
        fan_list_resume = hooks._fan_shortfall_list_resume(checkpoint,
            checkpoint_steps[-1].get("result", {}) if checkpoint_steps else {})
        if (not ctx.allow_fixed_races or ctx.expected is not None
                or not (fan_list_resume or catalog_error_resume or exchange_entry_recovery or dialogue_race_resume or hooks._confirmed_result_repeat_resume(checkpoint) or (checkpoint.get("status") == "stopped"
                and checkpoint.get("stop_reason") in {"max_steps_reached", "race_transition_no_progress_timeout", "no_progress_timeout", "action_safety_gate", "modal_confirm:unsupported",
                    "larc_adaptation_warning:confirmation_not_allowed", "race_list:selected_grade_not_g1",
                    "resource_prompt", "unsupported_screen:training_menu", "unsupported_screen:portrait_ui", "unsupported_screen:game_home", "race_list:enter_not_allowed", "race_day:enter_not_allowed", "wbc_hub:enter_not_allowed", "gur_race:enter_not_allowed", "goal_achievement_unverified"}))):
            hooks._stop(summary, "race_checkpoint_requires_review")
            return summary, 2
        ready, career.reason = hooks._run_fixed_race(ctx, output / "fixed_race_resume", summary, save_summary, resume=True)
        if not ready:
            hooks._stop(summary, career.reason)
            return summary, 2
    adaptation_resume = hooks._resume_submitted_adaptation(
        ctx, output / "submitted_adaptation_resume", summary, save_summary)
    if adaptation_resume is not None:
        ready, career.reason = adaptation_resume
        if not ready:
            hooks._stop(summary, career.reason)
            return summary, 2
