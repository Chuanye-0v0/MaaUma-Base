"""Observe the home state, screen stop conditions, and check the turn budget."""

from .state import TurnFlow


def read_home(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary
    page_retries = career.page_retries
    turn = turn_state.index

    if hooks.current() is not None:
        hooks.current().turn = turn
        epoch = hooks.current().epoch
        hooks.current().checkpoint("turn_start")
        if hooks.current().epoch != epoch:
            ctx.ss_sieve_player_takeover = True
            career.source, career.reason = hooks._route_to_menu(ctx, output / f"resume_{hooks.current().epoch}", summary, save_summary)
            if career.source is None:
                return TurnFlow.STOP
    turn_state.home_preparation_started = hooks.monotonic()
    turn_state.home_timing = career.home_preparation_pending.pop(turn, {
        "provider_seconds": 0., "cut_check_seconds": 0., "outing_prepare_seconds": 0.})
    turn_state.home_preparation_carried = turn_state.home_timing.pop("total_seconds", 0.)
    for attempt in range(2):
        turn_state.suffix = (f"_page{page_retries[turn]}" if page_retries.get(turn) else "") + ("_retry" if attempt else "")
        provider_started = hooks.monotonic()
        turn_state.provider = hooks.provide_main_menu_state(career.source, output / f"menu_{turn:03d}{turn_state.suffix}.json",
                                           turn_index=turn, scenario="larc")
        turn_state.home_timing["provider_seconds"] += hooks.monotonic() - provider_started
        turn_state.state = turn_state.provider.get("state_context", {})
        if (turn_state.provider.get("valid_for_training") is True
                and turn_state.state.get("scenario_state", {}).get("scenario") == "larc"
                and turn_state.provider.get("larc_period", {}).get("status") == "verified"):
            break
        if attempt == 0:
            # A newly entered home can still be fading in. Preserve the
            # failed provider report and re-read one fresh frame, no tap.
            hooks.sleep(1.0)
            from core.auto_trainer.transition_wait import entry_page_handoff
            import cv2
            image = cv2.imread(str(career.source)) if hooks.Path(career.source).is_file() else None
            changed_page = image is not None and entry_page_handoff(image, career.source) is not None
            if changed_page and ctx.expected is None:
                hooks._await_late_career_page(ctx, career.source)
            career.source, career.reason = hooks._route_to_menu(ctx, output / f"menu_{turn:03d}{turn_state.suffix}_retry",
                summary, save_summary, observe_only=ctx.expected is not None or not changed_page, post_action=True)
            if (career.source is None and career.reason == "race_day_main_menu"
                    and ctx.expected is None and ctx.allow_fixed_races):
                # A fresh read-only retry can reveal the next forced
                # race day. Resume its existing authorized owner rather
                # than treating that ordinary page handoff as terminal.
                career.source, career.reason = hooks._route_to_menu(ctx,
                    output / f"menu_{turn:03d}{turn_state.suffix}_race_handoff",
                    summary, save_summary, post_action=True)
            if career.source is None:
                break
    if career.source is None:
        return TurnFlow.STOP
    if (turn_state.provider.get("valid_for_training") is not True
            or turn_state.state.get("scenario_state", {}).get("scenario") != "larc"
            or turn_state.provider.get("larc_period", {}).get("status") != "verified"):
        career.reason = "main_menu_state_unverified"
        summary['recognition_failure_source'] = {
            'report_path': str(output / f"menu_{turn:03d}{turn_state.suffix}.json"),
            'turn_index': turn}
        return TurnFlow.STOP
    if ctx.expected is not None:
        if hooks._menu_identity(turn_state.state) != hooks._menu_identity(ctx.expected["state_context"]):
            career.reason = "expected_main_menu_state_mismatch"
            return TurnFlow.STOP
        ctx.expected = None
    if getattr(ctx, "live_takeover_year1_adapt_recheck", False):
        hooks._reconcile_live_takeover_career_continuity(ctx, turn_state.provider, summary, save_summary)
    from core.auto_trainer.larc_expectation_history import guard_menu_expectation
    guard_menu_expectation(turn_state.provider, ctx.root / "session", ctx.run_id, turn)
    ctx.event_state = hooks.deepcopy(turn_state.state)
    hooks._record_career_fingerprint(ctx, turn_state.provider)
    hooks._manual_home_checkpoint(ctx, turn_state.provider)


def screen_home(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary
    turn = turn_state.index
    provider = turn_state.provider
    home_timing = turn_state.home_timing

    if getattr(ctx,'cut_farming_hook',None) is not None:
        cut_check_started = hooks.monotonic()
        hooks._drain_passive_events(ctx, summary,settle_cut=True)
        cut_report = ctx.cut_farming_hook.before_training(ctx, career.source, provider,
            output / f'cut_status_{turn:03d}')
        home_timing["cut_check_seconds"] += hooks.monotonic() - cut_check_started
        summary.setdefault('cut_farming_checks', []).append(cut_report)
        if cut_report.get('stop_reason'):
            summary.update(status='cut_farming_checkpoint', stop_reason=cut_report['stop_reason'])
            career.reason = cut_report['stop_reason']
            return TurnFlow.STOP
        if cut_report.get('status') == 'probed':
            career.source = cut_report['source']
            home_timing["total_seconds"] = turn_state.home_preparation_carried + hooks.monotonic() - turn_state.home_preparation_started
            career.home_preparation_pending[turn] = home_timing
            save_summary()
            return TurnFlow.REOBSERVE
        if cut_report.get('status') == 'continuation_cutoff_ready':
            career.source = cut_report['source']
    else:
        from core.auto_trainer.larc_mei_unlock_policy import failed_mei_gamble, observe_mei_gamble_menu
        menu_check = observe_mei_gamble_menu(ctx, career.source, provider)
        if menu_check is not None:
            summary['mei_unlock_result_check'] = menu_check
            save_summary()
        mei_failure = failed_mei_gamble(ctx)
        if mei_failure is not None:
            summary.update(
                status='mei_unlock_failed',
                stop_reason='mei_unlock_failed',
                mei_unlock_failure=mei_failure,
            )
            career.reason = 'mei_unlock_failed'
            save_summary()
            return TurnFlow.STOP
        failure = hooks._training_failure_restart(ctx, provider, turn, summary, save_summary)
        if failure is not None:
            career.reason = failure
            return TurnFlow.STOP
        arc_loss_fn = getattr(hooks, '_classic_arc_loss_restart', None)
        if arc_loss_fn is not None:
            arc_loss = arc_loss_fn(ctx, provider, turn, summary, save_summary)
            if arc_loss is not None:
                career.reason = arc_loss
                return TurnFlow.STOP
    continuation = getattr(ctx, 'continuation_runtime', None)
    if continuation is not None:
        ctx.continuation_return_menu = lambda folder: hooks._route_to_menu(ctx, folder, summary, save_summary)
        for navigation in summary['route_reports']:
            path = navigation.get('path')
            if path and hooks.Path(path).is_file():
                continuation.observe_report(hooks._read(path))
        for race_rec in summary.get('race_reports') or []:
            path = race_rec.get('path')
            if path and hooks.Path(path).is_file():
                continuation.observe_report(hooks._read(path))
        continuation_result = continuation.before_home(career.source, provider,
            output / f'continuation_{turn:03d}')
        summary.setdefault('continuation_checks', []).append(continuation_result)
        save_summary()
        if continuation_result.get('stop_reason'):
            summary.update(status='handoff' if continuation_result['stop_reason']=='continuation_handoff' else 'continuation_checkpoint',
                stop_reason=continuation_result['stop_reason'])
            career.reason = continuation_result['stop_reason']
            return TurnFlow.STOP
        if continuation_result.get('status') in {'recollected', 'reobserve'}:
            if continuation_result.get('source'):
                career.source = continuation_result['source']
            else:
                career.source, career.reason = hooks._route_to_menu(ctx, output / f'continuation_return_{turn}', summary, save_summary)
            return TurnFlow.REOBSERVE


def check_home_targets(career, turn_state):
    hooks = career.hooks
    args = career.args
    ctx = career.ctx
    summary = career.summary
    source = career.source
    provider = turn_state.provider

    stop_year = getattr(args, "stop_after_year", None)
    observed_year = provider["larc_period"].get("value", {}).get("year_index")
    if stop_year is not None and type(observed_year) is int and observed_year > stop_year:
        summary.update(status="year_checkpoint", stop_reason="year_checkpoint",
                       checkpoint_period=provider["larc_period"]["value"],
                       checkpoint_state_path=str(career.output / f"menu_{turn_state.index:03d}{turn_state.suffix}.json"))
        return TurnFlow.STOP
    if summary["consumed_turns_this_run"] >= args.max_actions:
        summary.update(status="batch_limit_reached", stop_reason="batch_limit_reached")
        return TurnFlow.STOP
    hooks._record_missed_sieve_checkpoints(ctx, source, provider, summary)
    turn_state.sieve_config = hooks._ss_sieve_config(ctx, 'year1_end')
    turn_state.sieve_ready_evidence = None
    if turn_state.sieve_config is not None:
        sieve_evidence = hooks._ss_sieve_year1_home(ctx, source, provider)
        if sieve_evidence is not None:
            from core.auto_trainer.larc_ss_sieve import needs_ready_count
            if needs_ready_count('year1_end', sieve_evidence['full5_ss'], turn_state.sieve_config):
                turn_state.sieve_ready_evidence = sieve_evidence
            else:
                sieve_stop = hooks._ss_sieve_dispatch(ctx, sieve_evidence, summary)
                if sieve_stop:
                    summary.update(status='continuation_checkpoint', stop_reason=sieve_stop)
                    career.reason = sieve_stop
                    return TurnFlow.STOP
    from core.auto_trainer.larc_ai_nodes import expedition_checkpoint
    ai_checkpoint=expedition_checkpoint(ctx,provider)
    if ai_checkpoint is not None and not ai_checkpoint.get('cached'):
        summary.setdefault('ai_checkpoints',[]).append(ai_checkpoint);career.save_summary()
    hooks._manual_home_checkpoint(ctx, provider)
