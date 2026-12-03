"""Recover a pending race result or wait for a transient page."""

from .state import NEXT_HANDLER, REOBSERVE


def resume_race_result(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    output = routing.output
    summary = routing.summary
    save_summary = routing.save_summary
    probe = routing.probe
    wait_budget = routing.wait_budget

    current_preview = False
    if (ctx.allow_fixed_races and (page.reason in {"max_steps_reached", "common_career_page_unrecognized"}
            or page.reason == "route_state_out_of_scope"
            and page.decision.get("reason") == "common_career_page_unrecognized")):
        if (not routing.observe_only and getattr(ctx, 'ordinary_career_opening', False)
                and getattr(ctx, 'cut_farming_hook', None) is None
                and (page.last_result.get('performed') is False or page.decision.get('action') == 'wait')
                and not any(row.get('result', {}).get(key) for row in page.rows for key in
                    ('tap_performed', 'input_may_have_occurred', 'input_receipts'))
                and not any(row.get('result', {}).get('decision', {}).get(key)
                    for row in page.rows for key in ('tap', 'gesture'))
                and not any(row.get('result', {}).get('performed') is True
                    and row.get('result', {}).get('decision', {}).get('action') != 'wait' for row in page.rows)
                and not any(row.get('result', {}).get(key) not in (None, False, 'not_attempted', 'not_performed')
                    for row in page.rows for key in ('tap_outcome', 'input_outcome', 'outcome'))):
            # A free modal may uncover a current race result after a cold
            # attachment. Establish that owner from the current page only.
            from scripts.larc_live_takeover import observe_current
            scene = observe_current(ctx, output / f'race_result_observe_{page.index:02d}',
                adb=probe.adb if probe is not None else None, persist_route=False)
            current_preview = hooks._current_free_race_preview(ctx, scene)
            if current_preview and routing.preview_handoff_seen:
                # No intervening common input established a new phase.
                # Preserve the current case instead of cold-attaching it
                # over and over when the owner has not resolved this page.
                return None, 'race_preview_handoff_unresolved'
            preview_without_checkpoint = (current_preview
                and not (ctx.root / 'session/larc_race_checkpoint.json').exists())
            if (scene.get('owner') == 'race' and scene.get('entered') is True
                    and (scene.get('race_reason') in {'open_lost_race_retry', 'retry_lost_race',
                        'cancel_clock_retry', 'clock_retry_outcome_pending'}
                        or scene.get('current_result_proof', {}).get('kind') == 'larc_rank_points_overlay'
                        or preview_without_checkpoint)):
                # A speculative read must not erase the race owner's valid
                # dialogue/modal successors when its generic race guess is
                # rejected. Adopt only the current result proof used below.
                route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
                route.observe(scene['state'], source_sha256=scene['source_sha256'], resync=True)
                route.save(ctx.route)
                summary['route_reports'][-1]['current_result_handoff'] = scene
                if preview_without_checkpoint:
                    routing.preview_handoff_seen = True
                save_summary()
                ready, page.reason = hooks._run_fixed_race(ctx, output / f'race_result_{page.index:02d}',
                    summary, save_summary, live_source=scene)
                if not ready:
                    return None, page.reason
                routing.post_action = True
                wait_budget.reset()
                routing.last_unknown_read = None
                routing.skip_stall_nudges = 0
                routing.last_skip_nudge_at = None
                return REOBSERVE
        visible = "".join(str(page.decision.get("evidence", {}).get("screen_text", {}).get(
            "normalized_text", "")).split())
        checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"
        checkpoint = hooks._read(checkpoint_path) if checkpoint_path.is_file() else {}
        result_surface = (checkpoint.get("session", {}).get("result_transition_pending") is True
                          and ("第" in visible and "名" in visible
                               or hooks._current_owned_result_overlay(ctx, page.last_result)))
        if (("查看结果" in visible and "前往赛事" in visible or result_surface)
                and checkpoint.get("run_session_id") == ctx.run_id
                and checkpoint.get("turn_index") == ctx.progress["next_turn"]
                and checkpoint.get("status") == "handed_off"
                and checkpoint.get("stop_reason") == "post_race_dialogue"
                and hooks._fixed_race_entry_confirmed(checkpoint.get("steps") or [])):
            if current_preview:
                routing.preview_handoff_seen = True
            ready, page.reason = hooks._run_fixed_race(ctx, output / f"race_resume_{page.index:02d}",
                summary, save_summary, resume=True)
            if not ready:
                return None, page.reason
            routing.post_action = True
            # The race owner made progress; its execution time must not
            # exhaust the old common-route unknown-page timer.
            wait_budget.reset()
            routing.last_unknown_read = None
            routing.skip_stall_nudges = 0
            routing.last_skip_nudge_at = None
            return REOBSERVE
    return NEXT_HANDLER


def wait_for_transition(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    summary = routing.summary
    probe = routing.probe
    wait_budget = routing.wait_budget
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    if hooks.transient_observation(page.last_result, reason=page.reason, allow_home_guess=page.home_guess):
        # Unknown animation is not a new actionable page. Keep the existing
        # action receipt and let fresh frames establish where it landed.
        wait_key = "training_action_animation" if page.decision.get("reason") == "training_action_animation_wait" else page.decision.get("route_state")
        wait_budget.observe(image=page.observed_frame, key=wait_key,
            progress_token=page.last_result.get("acknowledged_inputs"))
        routing.last_unknown_read = hooks.monotonic()
        from core.auto_trainer.event_options import event_option_rows_ready
        snap = wait_budget.snapshot()
        nudge_now = hooks.monotonic()
        nudge_text = "".join(str((((page.decision.get("evidence") or {}).get("screen_text") or {}).get("normalized_text") or "")).split())
        if (not routing.observe_only
                and probe is not None
                and page.has_frame
                and page.decision.get("reason") == "bottom_skip_double_enabled"
                and snap["idle_elapsed_seconds"] >= 6.0
                and routing.skip_stall_nudges < 3
                and (routing.last_skip_nudge_at is None or nudge_now - routing.last_skip_nudge_at >= 4.0)
                and not page.last_result.get("frame_safety", {}).get("dangerous")
                and not page.decision.get("evidence", {}).get("screen_text", {}).get("dangerous")
                and not any(marker in nudge_text for marker in ("休息", "海外适应性", "能力详情", "参赛条件", "距离代表交流赛还剩"))
                and not SafeAdvancePlanner._looks_like_confirm_modal_panel(page.observed_frame)
                and not event_option_rows_ready(page.observed_frame)
                and not SafeAdvancePlanner._looks_like_training_home_controls(page.observed_frame)
                and SafeAdvancePlanner._looks_like_large_bottom_dialogue(page.observed_frame)):
            nudge_frame = page.observed_frame
            if callable(getattr(probe.adb, "read_frame", None)):
                try:
                    fresh = probe.adb.read_frame(deadline=hooks.monotonic() + 0.25)
                    if getattr(fresh, "ndim", None) == 3 and getattr(fresh, "size", 0):
                        nudge_frame = fresh
                except Exception:
                    pass
            still_dialogue = True
            if nudge_frame is not page.observed_frame:
                from core.auto_trainer.safe_advance import SafeAdvanceExecutor
                still_dialogue = (
                    not SafeAdvancePlanner._looks_like_confirm_modal_panel(nudge_frame)
                    and not event_option_rows_ready(nudge_frame)
                    and not SafeAdvancePlanner._looks_like_training_home_controls(nudge_frame)
                    and not SafeAdvanceExecutor._career_home_controls_ready(nudge_frame)
                    and SafeAdvancePlanner._looks_like_large_bottom_dialogue(nudge_frame)
                )
            if still_dialogue:
                h, w = nudge_frame.shape[:2]
                probe.adb.tap(int(w * 0.14), int(h * 0.45), scaled=False)
                routing.skip_stall_nudges += 1
                routing.last_skip_nudge_at = hooks.monotonic()
                routing.last_unknown_read = None
                summary["route_reports"][-1]["skip_stall_dialogue_nudge"] = routing.skip_stall_nudges
                wait_budget.observe(image=nudge_frame, key=wait_key, progressed=True)
                hooks.sleep(.35)
                return REOBSERVE
        if wait_budget.expired:
            hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                page.root / 'report.json', surface=page.decision.get('route_state'))
            routing.save_summary()
            return None, "career_transition_no_progress_timeout"
        summary["route_reports"][-1]["transient_wait"] = True
        hooks.sleep(.15)
        return REOBSERVE
    routing.last_unknown_read = None
    return NEXT_HANDLER
