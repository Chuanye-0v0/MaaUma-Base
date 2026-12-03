"""Dispatch the terminal and event-choice owners."""

from .state import REOBSERVE


def handle_event_or_terminal(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    output = routing.output
    summary = routing.summary
    save_summary = routing.save_summary
    probe = routing.probe
    wait_budget = routing.wait_budget

    if page.reason == "max_steps_reached":
        return REOBSERVE
    terminal_skill_state = ctx.root / "session/larc_terminal_skills.json"
    terminal_return_handoff = (page.reason == "skill_acquisition_handoff" and terminal_skill_state.is_file())
    if (page.reason == "career_end_confirmation" or terminal_return_handoff) and getattr(ctx,"terminal_skill_enabled",ctx.d1_skill_root is not None):
        submitted, page.reason = hooks._finish_terminal(ctx, output / "terminal", summary, save_summary)
        if submitted:
            return hooks._settle_finished_career(ctx, output / "terminal", summary, save_summary)
        return None, page.reason
    if (
        page.reason == "skill_acquisition_handoff"
        and not terminal_skill_state.is_file()
        and not routing.observe_only
        and getattr(ctx, "execute", False)
        and routing.skill_back_attempts < 2
        and getattr(ctx, "cut_farming_hook", None) is None
    ):
        back_result = hooks._try_return_cold_start_skill_page(ctx, page.report, output / f"skill_return_{page.index:02d}")
        summary.setdefault("cold_start_skill_returns", []).append(back_result)
        save_summary()
        if back_result.get("ok") is True:
            routing.skill_back_attempts += 1
            wait_budget.reset()
            routing.post_action = True
            routing.resync_main_menu = True
            return REOBSERVE
    if page.reason != "event_choice":
        return None, page.reason
    page.rows = page.report.get("step_reports", [])
    evidence = page.rows[-1].get("result", {}).get("decision", {}).get("evidence", {}) if page.rows else {}
    text = evidence.get("screen_text", {}).get("normalized_text")
    if text and text == routing.last_event:
        return None, "repeated_event_screen"
    event_root = output / f"event_{page.index:02d}"
    choice_args = hooks.event_args([
        "--mode", "live", "--max-steps", "1", "--screenshot-dir", str(event_root),
        "--adb-port", str(ctx.port), "--transition-session-json", str(ctx.route),
        "--transition-run-session-id", ctx.run_id, "--allow-choose-event", "--execute",
        "--confirm-token", "UG_PARENT_EVENT_CHOICE_SANDBOX",
    ])
    choice_args._safety_analyzer = ctx.screen_reader
    if page.direct_event:
        choice_args._capture_adb = probe.adb
        choice_args._initial_frame = page.initial_frame
    from scripts.larc_event_selection import event_selector
    choice_args._choice_selector = event_selector(ctx)
    if page.rows:
        previous = page.rows[-1].get("result", {})
        choice_args._prior_observation = {"observed_at": page.observed_at,
            "path": evidence.get("image"), "frame_safety": previous.get("frame_safety", {})}
    event_started = hooks.monotonic()
    result, page.code = hooks.event(choice_args)
    event_seconds = hooks.monotonic() - event_started
    hooks._atomic_write_json(event_root / "report.json", result)
    hooks._observe_events(ctx, result, event_root / "report.json", summary, post_action=routing.post_action)
    hooks.observe_mei_unlock(ctx, result)
    if getattr(ctx, 'cut_farming_hook', None) is None:
        from core.auto_trainer.larc_mei_unlock_policy import confound_mei_gamble
        confound_mei_gamble(result, ctx.root, ctx.run_id)
    page.reason = str(result.get("stop_reason", "event_stopped"))
    summary["route_reports"].append({"path": str(event_root / "report.json"), "reason": page.reason, "code": page.code,
                                     "reader_seconds": event_seconds})
    save_summary()
    if (hooks.transient_observation(
            (result.get("step_reports") or [{}])[-1].get("result", {}), reason=page.reason)
            and not result.get("performed_steps")
            and not any(row.get("result", {}).get("performed") for row in result.get("step_reports", []))):
        # Auto-skip can remove the apparent event before its handler reads.
        # No input happened: observe the new surface, never click the
        # old option coordinates or count another consumed action.
        if wait_budget.expired:
            hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                event_root / 'report.json', surface='event_choice', owner='event_handoff')
            save_summary()
            return None, "career_transition_no_progress_timeout"
        summary["route_reports"][-1]["transient_event_handoff"] = True
        routing.post_action = True
        hooks.sleep(.15)
        return REOBSERVE
    if page.code or result.get("is_valid") is not True:
        return None, page.reason
    if result.get("performed_steps"):
        routing.last_event = text
        wait_budget.reset()
    routing.post_action = True
    if not result.get("performed_steps") and page.reason not in {"ready_main_menu", "ready_training_menu"}:
        return None, page.reason
    if not result.get("performed_steps") and page.reason == "ready_main_menu":
        event_rows = result.get("step_reports", [])
        event_decision = event_rows[-1].get("result", {}).get("decision", {}) if event_rows else {}
        if hooks.is_route_handoff(event_decision, reason="ready_main_menu"):
            routing.resync_main_menu = True
    for row in result.get("step_reports", []):
        execution = row.get("result", {})
        page.decision = execution.get("decision", {})
        if (execution.get("performed") is True and page.decision.get("action") == "tap"
                and str(page.decision.get("tap", {}).get("coordinate_name", "")).startswith("event_choice.")):
            if probe is not None:
                import cv2
                selected_frame = page.initial_frame if page.direct_event else cv2.imread(
                    str(page.decision.get("evidence", {}).get("image", "")))
                probe.mark_event_selected(selected_frame)
            # A confirmed event selection starts a new transition, separate
            # from the already-consumed training animation observation.
            routing.post_action = True
            break
    return REOBSERVE
