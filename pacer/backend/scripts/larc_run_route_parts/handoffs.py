"""Recognize reconnect, terminal, ready-menu, and out-of-scope handoffs."""

from .state import NEXT_HANDLER, REOBSERVE


def handle_reconnect(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    output = routing.output
    summary = routing.summary
    save_summary = routing.save_summary
    wait_budget = routing.wait_budget

    page.rows = page.report.get("step_reports", [])
    page.last_result = page.rows[-1].get("result", {}) if page.rows else {}
    # A fresh Start intentionally archives old navigation intentions. The
    # current title tap, not a historical date-notice checkpoint, owns this
    # cached-account -> existing-career tail (never a new career).
    if (page.last_result.get("performed") is True
            and page.last_result.get("decision", {}).get("reason") == "tap_title_start"):
        from scripts.larc_same_account_reconnect import reconnect_existing_career
        recovery = reconnect_existing_career(ctx, output / f"date_change_resume_{page.index:02d}",
            title_start_submitted=True, require_existing_career=True)
        summary.setdefault("date_change_recoveries", []).append(recovery)
        save_summary()
        if not recovery.get("ok"):
            return None, recovery.get("reason", "date_change_resume_failed")
        old_skip = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id)
        refreshed_skip = hooks.RunSkipSession.new(ctx.run_id)
        refreshed_skip.lifetime_toggle_tap_count = old_skip.lifetime_toggle_tap_count
        refreshed_skip.save(ctx.skip)
        routing.post_action = True
        wait_budget.reset()
        return REOBSERVE
    if page.reason == "connection_conflict" and getattr(ctx,"same_account_reconnect",False):
        from core.auto_trainer.advance.handlers.setup_and_home import is_account_login_conflict_text
        conflict_text = str(page.last_result.get("decision", {}).get("evidence", {}).get(
            "screen_text", {}).get("normalized_text", ""))
        if is_account_login_conflict_text(conflict_text):
            return None, "account_login_conflict"
        if ctx.reconnect_attempted:
            return None, "reconnect_repeated_account_conflict"
        ctx.reconnect_attempted = True
        from scripts.larc_same_account_reconnect import reconnect_existing_career
        recovery = reconnect_existing_career(ctx, output / f"reconnect_{page.index:02d}")
        summary.setdefault("connection_recoveries", []).append(recovery)
        save_summary()
        if not recovery.get("ok"):
            return None, recovery.get("reason", "reconnect_failed")
        # A new client login may reset the UI skip option. Its fresh page,
        # not an old enabled bit, drives setup; game progress is untouched.
        old_skip = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id)
        refreshed_skip = hooks.RunSkipSession.new(ctx.run_id)
        refreshed_skip.lifetime_toggle_tap_count = old_skip.lifetime_toggle_tap_count
        refreshed_skip.save(ctx.skip)
        routing.post_action = True
        wait_budget.reset()
        return REOBSERVE
    return NEXT_HANDLER


def handle_page_handoff(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    summary = routing.summary
    save_summary = routing.save_summary
    wait_budget = routing.wait_budget

    page.rows = page.report.get("step_reports", [])
    page.last_result = page.rows[-1].get("result", {}) if page.rows else {}
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    page.observed_frame = page.initial_frame if page.initial_frame is not None else page.progress_frame
    page.visible_text = str(page.last_result.get("decision", {}).get("evidence", {}).get(
        "screen_text", {}).get("normalized_text", ""))
    if page.observed_frame is None and hooks.transient_observation(page.last_result, reason=page.reason, allow_home_guess=routing.post_action):
        import cv2
        source = page.last_result.get("decision", {}).get("evidence", {}).get("image")
        if source and hooks.Path(source).is_file():
            page.observed_frame = cv2.imread(str(source))
    page.has_frame = getattr(page.observed_frame, "shape", None) is not None
    page.home_guess = (routing.post_action and (page.has_frame or "友情训练" in page.visible_text)
                  and not (page.has_frame and SafeAdvancePlanner.is_post_career_global_home(page.observed_frame)))
    if (page.code or page.report.get("is_valid") is not True) and not hooks.transient_observation(
            page.last_result, reason=page.reason, allow_home_guess=page.home_guess):
        return None, page.reason
    if any(row.get("result", {}).get("tap_performed") or (
            row.get("result", {}).get("performed")
            and row.get("result", {}).get("decision", {}).get("action") == "tap") for row in page.rows):
        wait_budget.reset()
        routing.last_unknown_read = None
        routing.preview_handoff_seen = False
        routing.skip_stall_nudges = 0
        routing.last_skip_nudge_at = None
    if page.reason == "terminal_rating_verified":
        page.rows = page.report.get("step_reports", [])
        evidence = page.rows[-1].get("result", {}).get("decision", {}).get("evidence", {}) if page.rows else {}
        if (evidence.get("terminal_rating", {}).get("verified") is True
                and evidence["terminal_rating"].get("completion_scope") == "training_rating"
                and hooks._terminal_finish_verified(ctx)):
            settlement, settlement_code = hooks.run_larc_terminal_settlement(run_root=ctx.root,
                output_dir=routing.output / "settlement", d1_root=ctx.d1_skill_root, adb_port=ctx.port)
            summary["terminal_settlement"] = settlement
            hooks._adopt_wait_stops(summary, settlement.get('technical_wait_stops', []),
                settlement.get('report_path', page.root / 'settlement/report.json'))
            save_summary()
            if settlement_code:
                return None, "terminal_settlement_stopped:" + str(settlement.get("reason"))
            summary.update(status="completed", career_complete=True, stop_reason=page.reason,
                           completion_scope="normal_settlement", terminal_rating_report=str(page.root / "report.json"))
            save_summary()
            return None, page.reason
        return None, "terminal_rating_without_finish_receipt"
    if page.reason == "ready_main_menu":
        # The generic reader can also see the home silhouette during a
        # training result or the remaining-turn bounce. Reuse the shared
        # UI-only readiness check before handing that frame to the provider.
        # This observation never taps, parses rewards, or reconciles state.
        import cv2
        from core.auto_trainer.safe_advance import SafeAdvanceExecutor
        menu_source = page.report.get("source_screenshot_path")
        menu_frame = cv2.imread(str(menu_source)) if menu_source and hooks.Path(menu_source).is_file() else None
        if menu_frame is not None and not SafeAdvanceExecutor._career_home_controls_ready(menu_frame):
            summary["route_reports"][-1]["main_menu_handoff_pending"] = True
            wait_budget.observe(image=menu_frame, key="main_menu_transition")
            save_summary()
            if wait_budget.expired:
                hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                    page.root / 'report.json', surface='main_menu_transition')
                save_summary()
                return None, "career_transition_no_progress_timeout"
            hooks.sleep(.15)
            return REOBSERVE
        page.rows = page.report.get("step_reports", [])
        ctx.menu_observation = page.rows[-1] if page.rows else {}
        return page.report.get("source_screenshot_path"), page.reason
    if routing.observe_only and not hooks.transient_observation(
            page.last_result, reason=page.reason, allow_home_guess=page.home_guess):
        return None, page.reason
    page.rows = page.report.get("step_reports", [])
    page.decision = page.rows[-1].get("result", {}).get("decision", {}) if page.rows else {}
    if (page.reason == "route_state_out_of_scope"
            and hooks.is_route_handoff(page.decision, reason="ready_main_menu")
            and page.decision.get("route_state") == "main_menu"
            and page.last_result.get("performed") is False
            and not page.last_result.get("tap_performed")
            and not page.last_result.get("input_receipts")
            and hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id).can_resume_skipped_event_to_home()):
        # Older sessions dropped a training/rest transition at an apparent
        # event that auto-skip removed. The verified home only needs a
        # non-executing resync, never another event or training input.
        routing.resync_main_menu = True
        summary["route_reports"][-1]["skipped_event_home_reobserve"] = True
        return REOBSERVE
    if (page.reason == "route_state_out_of_scope"
            and hooks.is_route_handoff(page.decision, reason="race_day_main_menu")
            and page.decision.get("evidence", {}).get("larc_race_day", {}).get("verified") is True
            and not page.rows[-1].get("result", {}).get("tap_performed")):
        # A skipped story may have been provisionally classified as an
        # event. The verified race home is a new observation, not a tap.
        routing.resync_main_menu = True
        summary["route_reports"][-1]["race_home_reobserve"] = True
        return REOBSERVE
    return NEXT_HANDLER
