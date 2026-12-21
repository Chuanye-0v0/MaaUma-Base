"""Resume adaptation ownership and service race-day or race-list pages."""

from .state import NEXT_HANDLER, REOBSERVE


def resume_adaptation(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    summary = routing.summary
    save_summary = routing.save_summary

    if page.reason == "larc_adaptation_session_required" and ctx.allow_adaptations:
        unfinished, ignored = hooks._adaptation_resume_candidates(ctx)
        summary["adaptation_resume_context"] = {
            "candidate_count": len(unfinished),
            "candidate_phases": [session.phase for session in unfinished],
            "ignored_transaction_free_or_returned": ignored,
            "turn_index": getattr(ctx, "progress", {}).get("next_turn")}
        save_summary()
        if not unfinished and not routing.observe_only:
            returned = hooks._return_unowned_adaptation_grid(ctx, page.root / "unowned_grid")
            summary["adaptation_resume_context"].update(
                inspection_only_return=returned.get("ok") is True,
                return_reason=returned.get("reason"))
            save_summary()
            if returned.get("ok") is True:
                routing.resync_main_menu = True
                routing.wait_budget.reset()
                return REOBSERVE
            return None, str(returned.get("reason") or "larc_adaptation_resume_requires_unique_session")
        if len(unfinished) != 1:
            summary["error_type"] = "AdaptationResumeContext"
            summary["error"] = "larc_adaptation_resume_requires_unique_session:count=" + str(len(unfinished))
            save_summary()
            return None, "larc_adaptation_resume_requires_unique_session"
        session = unfinished[0]
        resumable_selection = hooks._resumable_adaptation_selection(session) and session.plan is not None
        resumable_result = (session.stage == "awaiting_result"
            and session.submitted_source_sha256 is not None and session.receipt is None)
        if session.inspect_only or not (resumable_selection or resumable_result):
            return None, "larc_adaptation_resume_submission_not_safe"
        ready, _, page.reason = hooks._ensure_adaptation(ctx, session.phase,
            routing.output / f"adaptation_{session.phase}_resume", summary, save_summary)
        if not ready:
            return None, page.reason
        return REOBSERVE
    return NEXT_HANDLER


def handle_race_day(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    output = routing.output
    summary = routing.summary
    save_summary = routing.save_summary

    evidence = page.decision.get("evidence", {})
    compact_race_text = "".join(str(evidence.get("screen_text", {}).get("normalized_text", "")).split())
    exchange_hub = hooks._is_larc_exchange_hub(evidence)
    race_context = {}  # Never reuse a previous page's identity in AI context.
    if page.reason == 'race_day_main_menu' and getattr(ctx,'cut_farming_hook',None) is not None:
        page.rows=page.report.get('step_reports',[])
        if not page.rows:
            return None,'cut_race_date_source_missing'
        row=page.rows[-1];result=row.get('result',{})
        text=result.get('decision',{}).get('evidence',{}).get('screen_text',{}).get('normalized_text','')
        race_context=hooks.read_larc_race_day_context(row.get('screenshot_path',''),
            source_sha256=result.get('frame_safety',{}).get('source_image_sha256'),visible_text=text)
        hooks._drain_passive_events(ctx,summary,settle_cut=True)
        cut_report=ctx.cut_farming_hook.before_race(ctx,row.get('screenshot_path',''),
            race_context.get('period',{}),output/f'cut_race_status_{page.index:02d}')
        summary.setdefault('cut_farming_checks',[]).append(cut_report)
        save_summary()
        if cut_report.get('stop_reason'):
            summary.update(status='cut_farming_checkpoint',stop_reason=cut_report['stop_reason'])
            return None,cut_report['stop_reason']
        if cut_report.get('status')=='probed':
            return REOBSERVE
    if page.reason == "race_day_main_menu" and summary["consumed_turns_this_run"] >= ctx.batch_limit:
        return None, "batch_limit_reached"
    if page.reason == 'race_day_main_menu' and not exchange_hub and not hooks._cut_screening(ctx):
        race_context = hooks._manual_race_checkpoint(ctx, race_context, page.report)
    if (page.reason == 'race_day_main_menu' and getattr(ctx, 'cut_farming_hook', None) is None
            and hooks._ss_sieve_config(ctx, 'pre_debut_end') is not None):
        sieve_race = race_context
        page.rows = page.report.get('step_reports') or []
        if not sieve_race and page.rows:
            row = page.rows[-1]
            result = row.get('result', {})
            text = result.get('decision', {}).get('evidence', {}).get('screen_text', {}).get('normalized_text', '')
            sieve_race = hooks.read_larc_race_day_context(row.get('screenshot_path', ''),
                source_sha256=result.get('frame_safety', {}).get('source_image_sha256'), visible_text=text)
        sieve_stop = hooks._ss_sieve_before_debut(ctx, sieve_race, summary)
        if sieve_stop:
            summary.update(status='continuation_checkpoint', stop_reason=sieve_stop)
            save_summary()
            return None, sieve_stop
        if race_context:
            summary['route_reports'][-1]['race_day_context'] = race_context
            save_summary()
    if page.reason == 'race_day_main_menu' and getattr(ctx, 'cut_farming_hook', None) is None:
        binding_path = ctx.root / 'session/ace_cycle_binding.json'
        binding_cfg = hooks._read(binding_path) if binding_path.is_file() else None
        tf_cfg = binding_cfg.get('training_failure_restart') if isinstance(binding_cfg, dict) else None
        if (isinstance(binding_cfg, dict)
                and binding_cfg.get('run_session_id') == ctx.run_id
                and isinstance(tf_cfg, dict) and tf_cfg.get('enabled') is True):
            if not race_context:
                page.rows = page.report.get('step_reports') or []
                if page.rows:
                    row = page.rows[-1]
                    result = row.get('result', {})
                    text = result.get('decision', {}).get('evidence', {}).get('screen_text', {}).get('normalized_text', '')
                    race_context = hooks.read_larc_race_day_context(
                        row.get('screenshot_path', ''),
                        source_sha256=result.get('frame_safety', {}).get('source_image_sha256'),
                        visible_text=text,
                    )
                    summary['route_reports'][-1]['race_day_context'] = race_context
                    save_summary()
            tf_reason = hooks._training_failure_restart(
                ctx, {'larc_period': race_context.get('period') or {}},
                ctx.progress['next_turn'], summary, save_summary,
            )
            if tf_reason is not None:
                return None, tf_reason
    if page.reason == "race_day_main_menu" and ctx.allow_adaptations:
        if exchange_hub:
            if getattr(ctx, "live_takeover_year1_adapt_recheck", False):
                if "白银级" not in compact_race_text and "黄金级" not in compact_race_text:
                    hooks._clear_stale_adaptations_for_year1_takeover(
                        ctx, summary, save_summary, phases=("first_exchange",))
                else:
                    ctx.live_takeover_year1_adapt_recheck = False
            # Keep the normal two-essential preparation. A later exchange
            # may list extra hazards; those are advice, not an entry ban.
            phase = "first_exchange"
            summary.setdefault("race_preparation_advice", []).append({
                "turn_index": ctx.progress["next_turn"], "race_kind": "larc_exchange",
                "phase": phase, "perfect_adaptation_required": False,
                "reason": "普通代表交流赛保留适应性准备，额外未克服难关不阻断参赛。"})
            save_summary()
        else:
            page.rows = page.report.get("step_reports", [])
            if not page.rows:
                return None, "larc_adaptation_race_day_source_missing"
            row = page.rows[-1]
            result = row.get("result", {})
            text = result.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
            if not race_context:
                race_context = hooks.read_larc_race_day_context(row.get("screenshot_path", ""),
                    source_sha256=result.get("frame_safety", {}).get("source_image_sha256"), visible_text=text)
                summary["route_reports"][-1]["race_day_context"] = race_context
                save_summary()
            period = race_context.get("period", {})
            date = period.get("value", {}) or {}
            ordinary_date = (period.get("status") == "verified"
                and (date.get("pre_debut") is True or date.get("year_index") == 1
                     or date.get("month") not in {9, 10}))
            if race_context.get("status") != "verified" and not ordinary_date:
                return None, "larc_adaptation_race_day_context:" + str(race_context.get("reason", "unverified"))
            phase = (None if ordinary_date else hooks.select_larc_adaptation_phase(period,
                race_target_id=race_context["target_id"], race_day=True))
        if phase in {"first_overseas_race", "first_arc"}:
            from core.auto_trainer.larc_policy import overseas_purchase_v3_enabled
            if overseas_purchase_v3_enabled(hooks.load_goal_config(ctx.root / "goal.json")):
                # Decide the explicit language reserve from the existing
                # current-grid purchase planner before fixed Lv2 prep.
                growth = hooks._prepare_growth(ctx, race_context["period"], text,
                    output / f"growth_race_{page.index:02d}", summary, save_summary, race_day=True,
                    goal=hooks.load_goal_config(ctx.root / "goal.json"))
                if growth is not None:
                    if not growth.get("ok"):
                        return None, growth.get("reason", "growth_adaptation_stopped")
                    if growth.get("visited", True):
                        return REOBSERVE
        if phase:
            ready, executed, page.reason = hooks._ensure_adaptation(ctx, phase, output / f"adaptation_{phase}", summary, save_summary)
            if not ready:
                return None, page.reason
            if executed:
                return REOBSERVE  # Re-read the actual race-day frame after upgrading.
        if not exchange_hub:
            if not hooks._cut_screening(ctx):
                from core.auto_trainer.larc_manual_handoff import checkpoint as manual_checkpoint
                manual_checkpoint(ctx, race_context)
            growth = hooks._prepare_growth(ctx, race_context["period"], text,
                output / f"growth_race_{page.index:02d}", summary, save_summary, race_day=True)
            if growth is not None:
                if not growth.get("ok"):
                    return None, growth.get("reason", "growth_adaptation_stopped")
                if growth.get("visited", True):
                    return REOBSERVE
        page.reason = "race_day_main_menu"
    if page.reason == "race_day_main_menu" and ctx.allow_fixed_races:
        if summary["consumed_turns_this_run"] >= ctx.batch_limit:
            return None, "batch_limit_reached"
        from core.auto_trainer.larc_ai_nodes import checkpoint_choice,current_larc_ai
        ai_runtime=current_larc_ai()
        if ai_runtime is not None and ai_runtime.mode!='local':
            ai_check=checkpoint_choice(ctx,'prerace',{
                'race':race_context,
                'configured_skill_policy':hooks.load_goal_config(ctx.root/'goal.json').skill_timing.arc_policy,
                'exchange_race':exchange_hub},reason='important_race_preparation')
            if ai_check is not None and not ai_check.get('cached'):
                summary.setdefault('ai_checkpoints',[]).append(ai_check);save_summary()
        can_prepare = not exchange_hub and not hooks._cut_screening(ctx)
        goal = hooks.load_goal_config(ctx.root / "goal.json") if can_prepare else None
        timing = goal.skill_timing if goal is not None else None
        mid = getattr(timing, "mid_skill_learning", None) or {}
        schedule = mid.get("enabled") and (mid.get("before_race", {}).get("enabled") or mid.get("dates"))
        if timing is not None and (timing.arc_policy.get("enabled") or schedule):
            row = (page.report.get("step_reports") or [{}])[-1]
            result = row.get("result", {})
            race_source = row.get("screenshot_path") or page.report.get("source_screenshot_path", "")
            skill_race_context = hooks.read_larc_race_day_context(race_source,
                source_sha256=result.get("frame_safety", {}).get("source_image_sha256"),
                visible_text=result.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", ""))
            from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
            from core.auto_trainer.larc_manual_handoff import checkpoint as manual_checkpoint
            from core.auto_trainer.skill_schedule import date_skill_owner
            manual_checkpoint(ctx, skill_race_context)
            race_context = skill_race_context
            manual = manual_handoff_snapshot(ctx.root)
            owner = date_skill_owner(mid, (race_context.get("period") or {}).get("value"), manual)
            # Future plan edits cannot rewrite an acknowledged handoff's purpose.
            manual_first_done = (manual.get('acknowledged_intents', {}).get('first_arc_manual_skills') is True
                and skill_race_context.get('target_id') == 'larc_arc_participation')
            if schedule and not manual_first_done and owner != "manual_handoff":
                from scripts.larc_autonomy_support_skills import prepare_race_day_skills
                visit=prepare_race_day_skills(ctx,goal,race_source,skill_race_context,
                    output/f"race_day_skills_{page.index:02d}")
                if visit is not None:
                    summary.setdefault("support_skill_startup",[]).append({"turn_index":ctx.progress["next_turn"],**visit})
                    save_summary()
                    if visit.get("visited") or visit.get("confirmed_learning_recovery"):
                        return REOBSERVE
            # A skipped or completed dated visit never grants a second purchase
            # through the legacy Arc policy on the next observation.
            skills = (None if owner or manual_first_done or not timing.arc_policy.get("enabled") else
                hooks.prepare_arc_skills(ctx, skill_race_context, race_source, output / f"arc_skills_{page.index:02d}"))
            if skills is not None:
                summary.setdefault("prerace_skills", []).append(skills)
                save_summary()
                if not skills.get("ok"):
                    return None, skills.get("reason", skills.get("status", "arc_skills_stopped"))
        race_root = output / f"race_{page.index:02d}"
        if not exchange_hub and not hooks._cut_screening(ctx):
            race_context = hooks._manual_race_checkpoint(ctx, race_context, page.report)
        ready, page.reason = hooks._run_fixed_race(ctx, race_root, summary, save_summary,
            new_exchange_after_race=exchange_hub)
        if not ready:
            return None, page.reason
        # The race handoff can first expose a transient loading frame.
        routing.wait_budget.reset()
        routing.post_action = True
        return REOBSERVE
    return NEXT_HANDLER


def handle_race_list(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    output = routing.output
    summary = routing.summary
    save_summary = routing.save_summary
    wait_budget = routing.wait_budget

    if page.reason == "race_list" and ctx.allow_fixed_races:
        from core.auto_trainer.larc_first_win import first_win_required
        if first_win_required(page.visible_text):
            ready, page.reason = hooks._run_fixed_race(ctx, output / f"first_win_{page.index:02d}",
                summary, save_summary, first_win_rescue=True)
            if not ready:
                return None, page.reason
            wait_budget.reset()
            routing.post_action = True
            return REOBSERVE
        if not routing.observe_only and routing.race_list_return_attempts < 2:
            last_source = (
                (page.rows[-1].get("screenshot_path") if page.rows else None)
                or page.decision.get("evidence", {}).get("image")
                or page.report.get("source_screenshot_path")
                or ""
            )
            last_sha = str(page.last_result.get("frame_safety", {}).get("source_image_sha256", "") or "")
            if last_source and hooks.re.fullmatch(r"[0-9a-fA-F]{64}", last_sha):
                routing.race_list_return_attempts += 1
                route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
                route.observe("race_list", source_sha256=last_sha, resync=True)
                route.save(ctx.route)
                ready, page.reason = hooks._run_fixed_race(
                    ctx,
                    output / f"race_list_return_{page.index:02d}",
                    summary,
                    save_summary,
                    live_source={
                        "owner": "race",
                        "state": "race_list",
                        "entered": False,
                        "source": str(last_source),
                        "source_sha256": last_sha,
                    },
                )
                if not ready:
                    return None, page.reason
                wait_budget.reset()
                routing.post_action = True
                routing.resync_main_menu = True
                return REOBSERVE
    return NEXT_HANDLER
