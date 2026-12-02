"""Route the current owned page to a ready home or a bounded handoff.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _route_to_menu(hooks, ctx, output, summary, save_summary, *, observe_only=False, post_action=False):
    from core.auto_trainer.frame_safety import FrameSafetyAnalyzer
    if not observe_only and hooks._terminal_finish_verified(ctx):
        # A confirmed finish hands off to the result-only owner, including
        # its first call before a settlement checkpoint has been created.
        return hooks._settle_finished_career(ctx, output, summary, save_summary)
    if getattr(ctx, "screen_reader", None) is None:
        ctx.screen_reader = FrameSafetyAnalyzer()
    last_event = None
    resync_main_menu = False
    probe = getattr(ctx, "transition_probe", None) if not observe_only else None
    wait_budget = hooks._career_transition_budget()
    last_unknown_read = None
    preview_handoff_seen = False
    skip_stall_nudges = 0
    last_skip_nudge_at = None
    race_list_return_attempts = 0
    skill_back_attempts = 0
    for index in range(240 if probe is not None else 60):
        root = output / f"route_{index:02d}"
        entry_route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
        bootstrap = entry_route.current_state is None
        initial_frame = None
        progress_frame = None
        direct_event = False
        preview_wakeup = False
        if probe is not None:
            skip_enabled = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id).to_dict()["state"] == "enabled"
            observation = probe.observe(action_turn=max(0, ctx.progress["next_turn"] - int(post_action)),
                                        skip_enabled=skip_enabled)
            initial_frame = observation.pop("frame", None)
            progress_frame = observation.pop("progress_frame", None)
            summary.setdefault("transition_probes", []).append(observation)
            if not observation.get('surface') and progress_frame is not None:
                from core.auto_trainer.race_route import RaceRoutePlanner
                controls = RaceRoutePlanner._race_preview_action_points(progress_frame)
                if controls is not None and controls.get('view_result') is not None and not controls.get('view_result_locked'):
                    # Readiness only. Give this already captured candidate to
                    # the normal reader before an old unknown-page deadline;
                    # no button or race ownership is authorized by this hint.
                    initial_frame = progress_frame
                    preview_wakeup = True
                    observation['race_preview_wakeup'] = 'free_view_result_control_candidate'
            if observation.get('cut_sampling_error') and callable(getattr(getattr(ctx,'cut_farming_hook',None),'sampling_fault',None)):
                ctx.cut_farming_hook.sampling_fault(('capture',ctx.progress['next_turn'],observation['cut_sampling_error']))
            hooks._drain_passive_events(ctx, summary)
            if wait_budget.started is not None:
                wait_budget.observe(image=initial_frame if initial_frame is not None else progress_frame,
                    key=observation.get("surface"),
                    progressed=bool(observation.get("progressed") and observation.get("surface")))
            if observation.get("event_selection_pending") and not observation.get("surface"):
                wait_budget.observe(key="event_selection_pending")
                if wait_budget.expired:
                    hooks._record_wait_stop(ctx, summary, wait_budget, 'event_selection_transition_timeout',
                        root / 'report.json', surface='event_selection_pending')
                    save_summary()
                    return None, "event_selection_transition_timeout"
                continue  # Do not let the generic fallback tap the unchanged options.
            if not observation.get("surface") and not observation.get("fallback") and not preview_wakeup and wait_budget.started is not None:
                now = hooks.monotonic()
                if wait_budget.expired:
                    hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                        root / 'report.json', surface=observation.get('surface'))
                    save_summary()
                    return None, "career_transition_no_progress_timeout"
                if last_unknown_read is not None and now - last_unknown_read < 6:
                    # Keep polling controls at native-frame speed. Only the
                    # expensive fallback reader is throttled, never a ready UI.
                    observation["full_reader_deferred"] = True
                    continue
            if observation.get("surface") == "main_menu":
                home_started = hooks.monotonic()
                source = hooks._handoff_ready_home(ctx, initial_frame, root)
                if source is not None:
                    summary["route_reports"].append({"path": str(root / "report.json"),
                        "reason": "ready_main_menu", "code": 0,
                        "handoff": ctx.menu_observation["result"]["decision"]["evidence"]["reader"],
                        "reader_seconds": hooks.monotonic() - home_started})
                    hooks._atomic_write_json(root / "report.json", {"is_valid": True,
                        "stop_reason": "ready_main_menu", "source_screenshot_path": source,
                        "step_reports": [ctx.menu_observation]})
                    save_summary()
                    return source, "ready_main_menu"
                route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
                if not bootstrap and (route.current_state != "main_menu" or route.expected_next_states):
                    resync_main_menu = True
            direct_event = (observation.get("surface") == "event_choice" and initial_frame is not None
                and entry_route.status != "mismatch"
                and ("event_choice" in entry_route.expected_next_states
                     or not entry_route.expected_next_states and entry_route.current_state in {None,"event_choice"}))
            if observation.get("surface") == "event_choice" and initial_frame is not None and not direct_event:
                # The native probe recognizes controls, but does not persist a
                # page handoff. Let the ordinary current-page reader establish
                # it before the event executor's preflight; never bypass that
                # preflight or replay the preceding training input.
                observation['event_handoff']='route_observation_required'
        argv = ["--mode", "live", "--scenario", "larc", "--max-steps", "1" if observe_only or resync_main_menu or probe is not None else "6",
                "--adb-port", str(ctx.port), "--run-session-id", ctx.run_id,
                "--transition-session-json", str(ctx.route), "--skip-session-json", str(ctx.skip),
                "--career-goal-ledger-json", str(ctx.ledger),
                "--career-goal-observed-turn", str(ctx.progress["next_turn"]),
                "--screenshot-dir", str(root), "--allow-return-main-menu-from-training"]
        if getattr(ctx, 'live_takeover', False):
            live_scope = 'live-career-opening' if (ctx.progress['next_turn']==1
                and getattr(ctx,'ordinary_career_opening',False)) else 'live-career'
            argv += ["--transition-resync", "--route-bootstrap-state", live_scope]
            if not observe_only:
                argv += ["--execute", "--confirm-token", "UG_PARENT_SAFE_ADVANCE_SANDBOX"]
        elif resync_main_menu:
            argv += ["--transition-resync", "--route-bootstrap-state", "main-menu"]
            resync_main_menu = False
        elif not observe_only:
            argv += ["--execute", "--confirm-token", "UG_PARENT_SAFE_ADVANCE_SANDBOX"]
        opening_bootstrap=(ctx.progress['next_turn']==1 and (
            getattr(ctx,'cut_farming_hook',None) is not None or getattr(ctx,'ordinary_career_opening',False)))
        if (bootstrap or opening_bootstrap) and '--transition-resync' not in argv:
            argv += ["--route-bootstrap-state", "career-opening" if opening_bootstrap else "main-menu"]
        route_args = hooks.advance_args(argv)
        route_args._safety_analyzer = ctx.screen_reader
        if probe is not None:
            route_args._capture_adb = probe.adb
        if initial_frame is not None:
            route_args._initial_frame = initial_frame
        reader_started = hooks.monotonic()
        if direct_event:
            # No input and no general OCR between probe and event executor.
            report, code = {"is_valid": True, "stop_reason": "event_choice", "step_reports": []}, 0
        else:
            report, code = hooks.advance(route_args)
        observed_at = hooks.monotonic()
        reader_seconds = hooks.monotonic() - reader_started
        hooks._atomic_write_json(root / "report.json", report)
        hooks._record_career_outcome(ctx, report, root / "report.json", summary)
        hooks._observe_events(ctx, report, root / "report.json", summary, post_action=post_action)
        hooks.observe_mei_unlock(ctx, report)
        if getattr(ctx, 'cut_farming_hook', None) is None:
            from core.auto_trainer.larc_mei_unlock_policy import confound_mei_gamble
            confound_mei_gamble(report, ctx.root, ctx.run_id)
        reason = str(report.get("stop_reason", "route_stopped"))
        if reason == "no_progress_timeout":
            reason = "career_transition_no_progress_timeout"
            _step_res = ((report.get("step_reports") or [{}])[-1].get("result") or {})
            _gentle_dec = (_step_res.get("decision") or {})
            hooks._record_wait_stop(
                ctx,
                summary,
                wait_budget,
                reason,
                root / "report.json",
                surface=_gentle_dec.get("route_state") or _step_res.get("screen"),
                gentle_transition_wait=(_gentle_dec.get("evidence") or {}).get("gentle_transition_wait"),
            )
        summary["route_reports"].append({"path": str(root / "report.json"), "reason": reason, "code": code,
                                         "reader_seconds": reader_seconds})
        save_summary()
        rows = report.get("step_reports", [])
        last_result = rows[-1].get("result", {}) if rows else {}
        # A fresh Start intentionally archives old navigation intentions. The
        # current title tap, not a historical date-notice checkpoint, owns this
        # cached-account -> existing-career tail (never a new career).
        if (last_result.get("performed") is True
                and last_result.get("decision", {}).get("reason") == "tap_title_start"):
            from scripts.larc_same_account_reconnect import reconnect_existing_career
            recovery = reconnect_existing_career(ctx, output / f"date_change_resume_{index:02d}",
                title_start_submitted=True, require_existing_career=True)
            summary.setdefault("date_change_recoveries", []).append(recovery)
            save_summary()
            if not recovery.get("ok"):
                return None, recovery.get("reason", "date_change_resume_failed")
            old_skip = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id)
            refreshed_skip = hooks.RunSkipSession.new(ctx.run_id)
            refreshed_skip.lifetime_toggle_tap_count = old_skip.lifetime_toggle_tap_count
            refreshed_skip.save(ctx.skip)
            post_action = True
            wait_budget.reset()
            continue
        if reason == "connection_conflict" and getattr(ctx,"same_account_reconnect",False):
            from core.auto_trainer.advance.handlers.setup_and_home import is_account_login_conflict_text
            conflict_text = str(last_result.get("decision", {}).get("evidence", {}).get(
                "screen_text", {}).get("normalized_text", ""))
            if is_account_login_conflict_text(conflict_text):
                return None, "account_login_conflict"
            if ctx.reconnect_attempted:
                return None, "reconnect_repeated_account_conflict"
            ctx.reconnect_attempted = True
            from scripts.larc_same_account_reconnect import reconnect_existing_career
            recovery = reconnect_existing_career(ctx, output / f"reconnect_{index:02d}")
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
            post_action = True
            wait_budget.reset()
            continue
        rows = report.get("step_reports", [])
        last_result = rows[-1].get("result", {}) if rows else {}
        from core.auto_trainer.safe_advance import SafeAdvancePlanner
        observed_frame = initial_frame if initial_frame is not None else progress_frame
        visible_text = str(last_result.get("decision", {}).get("evidence", {}).get(
            "screen_text", {}).get("normalized_text", ""))
        if observed_frame is None and hooks.transient_observation(last_result, reason=reason, allow_home_guess=post_action):
            import cv2
            source = last_result.get("decision", {}).get("evidence", {}).get("image")
            if source and hooks.Path(source).is_file():
                observed_frame = cv2.imread(str(source))
        has_frame = getattr(observed_frame, "shape", None) is not None
        home_guess = (post_action and (has_frame or "友情训练" in visible_text)
                      and not (has_frame and SafeAdvancePlanner.is_post_career_global_home(observed_frame)))
        if (code or report.get("is_valid") is not True) and not hooks.transient_observation(
                last_result, reason=reason, allow_home_guess=home_guess):
            return None, reason
        if any(row.get("result", {}).get("tap_performed") or (
                row.get("result", {}).get("performed")
                and row.get("result", {}).get("decision", {}).get("action") == "tap") for row in rows):
            wait_budget.reset()
            last_unknown_read = None
            preview_handoff_seen = False
            skip_stall_nudges = 0
            last_skip_nudge_at = None
        if reason == "terminal_rating_verified":
            rows = report.get("step_reports", [])
            evidence = rows[-1].get("result", {}).get("decision", {}).get("evidence", {}) if rows else {}
            if (evidence.get("terminal_rating", {}).get("verified") is True
                    and evidence["terminal_rating"].get("completion_scope") == "training_rating"
                    and hooks._terminal_finish_verified(ctx)):
                settlement, settlement_code = hooks.run_larc_terminal_settlement(run_root=ctx.root,
                    output_dir=output / "settlement", d1_root=ctx.d1_skill_root, adb_port=ctx.port)
                summary["terminal_settlement"] = settlement
                hooks._adopt_wait_stops(summary, settlement.get('technical_wait_stops', []),
                    settlement.get('report_path', root / 'settlement/report.json'))
                save_summary()
                if settlement_code:
                    return None, "terminal_settlement_stopped:" + str(settlement.get("reason"))
                summary.update(status="completed", career_complete=True, stop_reason=reason,
                               completion_scope="normal_settlement", terminal_rating_report=str(root / "report.json"))
                save_summary()
                return None, reason
            return None, "terminal_rating_without_finish_receipt"
        if reason == "ready_main_menu":
            # The generic reader can also see the home silhouette during a
            # training result or the remaining-turn bounce. Reuse the shared
            # UI-only readiness check before handing that frame to the provider.
            # This observation never taps, parses rewards, or reconciles state.
            import cv2
            from core.auto_trainer.safe_advance import SafeAdvanceExecutor
            menu_source = report.get("source_screenshot_path")
            menu_frame = cv2.imread(str(menu_source)) if menu_source and hooks.Path(menu_source).is_file() else None
            if menu_frame is not None and not SafeAdvanceExecutor._career_home_controls_ready(menu_frame):
                summary["route_reports"][-1]["main_menu_handoff_pending"] = True
                wait_budget.observe(image=menu_frame, key="main_menu_transition")
                save_summary()
                if wait_budget.expired:
                    hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                        root / 'report.json', surface='main_menu_transition')
                    save_summary()
                    return None, "career_transition_no_progress_timeout"
                hooks.sleep(.15)
                continue
            rows = report.get("step_reports", [])
            ctx.menu_observation = rows[-1] if rows else {}
            return report.get("source_screenshot_path"), reason
        if observe_only and not hooks.transient_observation(
                last_result, reason=reason, allow_home_guess=home_guess):
            return None, reason
        rows = report.get("step_reports", [])
        decision = rows[-1].get("result", {}).get("decision", {}) if rows else {}
        if (reason == "route_state_out_of_scope"
                and hooks.is_route_handoff(decision, reason="ready_main_menu")
                and decision.get("route_state") == "main_menu"
                and last_result.get("performed") is False
                and not last_result.get("tap_performed")
                and not last_result.get("input_receipts")
                and hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id).can_resume_skipped_event_to_home()):
            # Older sessions dropped a training/rest transition at an apparent
            # event that auto-skip removed. The verified home only needs a
            # non-executing resync, never another event or training input.
            resync_main_menu = True
            summary["route_reports"][-1]["skipped_event_home_reobserve"] = True
            continue
        if (reason == "route_state_out_of_scope"
                and hooks.is_route_handoff(decision, reason="race_day_main_menu")
                and decision.get("evidence", {}).get("larc_race_day", {}).get("verified") is True
                and not rows[-1].get("result", {}).get("tap_performed")):
            # A skipped story may have been provisionally classified as an
            # event. The verified race home is a new observation, not a tap.
            resync_main_menu = True
            summary["route_reports"][-1]["race_home_reobserve"] = True
            continue
        current_preview = False
        if (ctx.allow_fixed_races and (reason in {"max_steps_reached", "common_career_page_unrecognized"}
                or reason == "route_state_out_of_scope"
                and decision.get("reason") == "common_career_page_unrecognized")):
            if (not observe_only and getattr(ctx, 'ordinary_career_opening', False)
                    and getattr(ctx, 'cut_farming_hook', None) is None
                    and (last_result.get('performed') is False or decision.get('action') == 'wait')
                    and not any(row.get('result', {}).get(key) for row in rows for key in
                        ('tap_performed', 'input_may_have_occurred', 'input_receipts'))
                    and not any(row.get('result', {}).get('decision', {}).get(key)
                        for row in rows for key in ('tap', 'gesture'))
                    and not any(row.get('result', {}).get('performed') is True
                        and row.get('result', {}).get('decision', {}).get('action') != 'wait' for row in rows)
                    and not any(row.get('result', {}).get(key) not in (None, False, 'not_attempted', 'not_performed')
                        for row in rows for key in ('tap_outcome', 'input_outcome', 'outcome'))):
                # A free modal may uncover a current race result after a cold
                # attachment. Establish that owner from the current page only.
                from scripts.larc_live_takeover import observe_current
                scene = observe_current(ctx, output / f'race_result_observe_{index:02d}',
                    adb=probe.adb if probe is not None else None, persist_route=False)
                current_preview = hooks._current_free_race_preview(ctx, scene)
                if current_preview and preview_handoff_seen:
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
                        preview_handoff_seen = True
                    save_summary()
                    ready, reason = hooks._run_fixed_race(ctx, output / f'race_result_{index:02d}',
                        summary, save_summary, live_source=scene)
                    if not ready:
                        return None, reason
                    post_action = True
                    wait_budget.reset()
                    last_unknown_read = None
                    skip_stall_nudges = 0
                    last_skip_nudge_at = None
                    continue
            visible = "".join(str(decision.get("evidence", {}).get("screen_text", {}).get(
                "normalized_text", "")).split())
            checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"
            checkpoint = hooks._read(checkpoint_path) if checkpoint_path.is_file() else {}
            result_surface = (checkpoint.get("session", {}).get("result_transition_pending") is True
                              and ("第" in visible and "名" in visible
                                   or hooks._current_owned_result_overlay(ctx, last_result)))
            if (("查看结果" in visible and "前往赛事" in visible or result_surface)
                    and checkpoint.get("run_session_id") == ctx.run_id
                    and checkpoint.get("turn_index") == ctx.progress["next_turn"]
                    and checkpoint.get("status") == "handed_off"
                    and checkpoint.get("stop_reason") == "post_race_dialogue"
                    and hooks._fixed_race_entry_confirmed(checkpoint.get("steps") or [])):
                if current_preview:
                    preview_handoff_seen = True
                ready, reason = hooks._run_fixed_race(ctx, output / f"race_resume_{index:02d}",
                    summary, save_summary, resume=True)
                if not ready:
                    return None, reason
                post_action = True
                # The race owner made progress; its execution time must not
                # exhaust the old common-route unknown-page timer.
                wait_budget.reset()
                last_unknown_read = None
                skip_stall_nudges = 0
                last_skip_nudge_at = None
                continue
        if hooks.transient_observation(last_result, reason=reason, allow_home_guess=home_guess):
            # Unknown animation is not a new actionable page. Keep the existing
            # action receipt and let fresh frames establish where it landed.
            wait_key = "training_action_animation" if decision.get("reason") == "training_action_animation_wait" else decision.get("route_state")
            wait_budget.observe(image=observed_frame, key=wait_key,
                progress_token=last_result.get("acknowledged_inputs"))
            last_unknown_read = hooks.monotonic()
            from core.auto_trainer.event_options import event_option_rows_ready
            snap = wait_budget.snapshot()
            nudge_now = hooks.monotonic()
            nudge_text = "".join(str((((decision.get("evidence") or {}).get("screen_text") or {}).get("normalized_text") or "")).split())
            if (not observe_only
                    and probe is not None
                    and has_frame
                    and decision.get("reason") == "bottom_skip_double_enabled"
                    and snap["idle_elapsed_seconds"] >= 6.0
                    and skip_stall_nudges < 3
                    and (last_skip_nudge_at is None or nudge_now - last_skip_nudge_at >= 4.0)
                    and not last_result.get("frame_safety", {}).get("dangerous")
                    and not decision.get("evidence", {}).get("screen_text", {}).get("dangerous")
                    and not any(marker in nudge_text for marker in ("休息", "海外适应性", "能力详情", "参赛条件", "距离代表交流赛还剩"))
                    and not SafeAdvancePlanner._looks_like_confirm_modal_panel(observed_frame)
                    and not event_option_rows_ready(observed_frame)
                    and not SafeAdvancePlanner._looks_like_training_home_controls(observed_frame)
                    and SafeAdvancePlanner._looks_like_large_bottom_dialogue(observed_frame)):
                nudge_frame = observed_frame
                if callable(getattr(probe.adb, "read_frame", None)):
                    try:
                        fresh = probe.adb.read_frame(deadline=hooks.monotonic() + 0.25)
                        if getattr(fresh, "ndim", None) == 3 and getattr(fresh, "size", 0):
                            nudge_frame = fresh
                    except Exception:
                        pass
                still_dialogue = True
                if nudge_frame is not observed_frame:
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
                    skip_stall_nudges += 1
                    last_skip_nudge_at = hooks.monotonic()
                    last_unknown_read = None
                    summary["route_reports"][-1]["skip_stall_dialogue_nudge"] = skip_stall_nudges
                    wait_budget.observe(image=nudge_frame, key=wait_key, progressed=True)
                    hooks.sleep(.35)
                    continue
            if wait_budget.expired:
                hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                    root / 'report.json', surface=decision.get('route_state'))
                save_summary()
                return None, "career_transition_no_progress_timeout"
            summary["route_reports"][-1]["transient_wait"] = True
            hooks.sleep(.15)
            continue
        last_unknown_read = None
        if reason == "larc_adaptation_session_required" and ctx.allow_adaptations:
            unfinished, ignored = hooks._adaptation_resume_candidates(ctx)
            summary["adaptation_resume_context"] = {
                "candidate_count": len(unfinished),
                "candidate_phases": [session.phase for session in unfinished],
                "ignored_transaction_free_or_returned": ignored,
                "turn_index": getattr(ctx, "progress", {}).get("next_turn")}
            save_summary()
            if not unfinished and not observe_only:
                returned = hooks._return_unowned_adaptation_grid(ctx, root / "unowned_grid")
                summary["adaptation_resume_context"].update(
                    inspection_only_return=returned.get("ok") is True,
                    return_reason=returned.get("reason"))
                save_summary()
                if returned.get("ok") is True:
                    resync_main_menu = True
                    wait_budget.reset()
                    continue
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
            ready, _, reason = hooks._ensure_adaptation(ctx, session.phase,
                output / f"adaptation_{session.phase}_resume", summary, save_summary)
            if not ready:
                return None, reason
            continue
        evidence = decision.get("evidence", {})
        compact_race_text = "".join(str(evidence.get("screen_text", {}).get("normalized_text", "")).split())
        exchange_hub = hooks._is_larc_exchange_hub(evidence)
        race_context = {}  # Never reuse a previous page's identity in AI context.
        if reason == 'race_day_main_menu' and getattr(ctx,'cut_farming_hook',None) is not None:
            rows=report.get('step_reports',[])
            if not rows:
                return None,'cut_race_date_source_missing'
            row=rows[-1];result=row.get('result',{})
            text=result.get('decision',{}).get('evidence',{}).get('screen_text',{}).get('normalized_text','')
            race_context=hooks.read_larc_race_day_context(row.get('screenshot_path',''),
                source_sha256=result.get('frame_safety',{}).get('source_image_sha256'),visible_text=text)
            hooks._drain_passive_events(ctx,summary,settle_cut=True)
            cut_report=ctx.cut_farming_hook.before_race(ctx,row.get('screenshot_path',''),
                race_context.get('period',{}),output/f'cut_race_status_{index:02d}')
            summary.setdefault('cut_farming_checks',[]).append(cut_report)
            save_summary()
            if cut_report.get('stop_reason'):
                summary.update(status='cut_farming_checkpoint',stop_reason=cut_report['stop_reason'])
                return None,cut_report['stop_reason']
            if cut_report.get('status')=='probed':
                continue
        if reason == "race_day_main_menu" and summary["consumed_turns_this_run"] >= ctx.batch_limit:
            return None, "batch_limit_reached"
        if reason == 'race_day_main_menu' and not exchange_hub and not hooks._cut_screening(ctx):
            race_context = hooks._manual_race_checkpoint(ctx, race_context, report)
        if (reason == 'race_day_main_menu' and getattr(ctx, 'cut_farming_hook', None) is None
                and hooks._ss_sieve_config(ctx, 'pre_debut_end') is not None):
            sieve_race = race_context
            rows = report.get('step_reports') or []
            if not sieve_race and rows:
                row = rows[-1]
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
        if reason == "race_day_main_menu" and ctx.allow_adaptations:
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
                rows = report.get("step_reports", [])
                if not rows:
                    return None, "larc_adaptation_race_day_source_missing"
                row = rows[-1]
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
                        output / f"growth_race_{index:02d}", summary, save_summary, race_day=True,
                        goal=hooks.load_goal_config(ctx.root / "goal.json"))
                    if growth is not None:
                        if not growth.get("ok"):
                            return None, growth.get("reason", "growth_adaptation_stopped")
                        if growth.get("visited", True):
                            continue
            if phase:
                ready, executed, reason = hooks._ensure_adaptation(ctx, phase, output / f"adaptation_{phase}", summary, save_summary)
                if not ready:
                    return None, reason
                if executed:
                    continue  # Re-read the actual race-day frame after upgrading.
            if not exchange_hub:
                if not hooks._cut_screening(ctx):
                    from core.auto_trainer.larc_manual_handoff import checkpoint as manual_checkpoint
                    manual_checkpoint(ctx, race_context)
                growth = hooks._prepare_growth(ctx, race_context["period"], text,
                    output / f"growth_race_{index:02d}", summary, save_summary, race_day=True)
                if growth is not None:
                    if not growth.get("ok"):
                        return None, growth.get("reason", "growth_adaptation_stopped")
                    if growth.get("visited", True):
                        continue
            reason = "race_day_main_menu"
        if reason == "race_day_main_menu" and ctx.allow_fixed_races:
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
            if (not exchange_hub and not hooks._cut_screening(ctx)
                    and hooks.load_goal_config(ctx.root / "goal.json").skill_timing.arc_policy.get("enabled")):
                row = (report.get("step_reports") or [{}])[-1]
                result = row.get("result", {})
                race_source = row.get("screenshot_path") or report.get("source_screenshot_path", "")
                skill_race_context = hooks.read_larc_race_day_context(race_source,
                    source_sha256=result.get("frame_safety", {}).get("source_image_sha256"),
                    visible_text=result.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", ""))
                from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
                from core.auto_trainer.larc_manual_handoff import checkpoint as manual_checkpoint
                manual_checkpoint(ctx, skill_race_context)
                race_context = skill_race_context
                manual = manual_handoff_snapshot(ctx.root)
                # Future plan edits cannot rewrite an acknowledged handoff's purpose.
                manual_first_done = (manual.get('acknowledged_intents', {}).get('first_arc_manual_skills') is True
                    and skill_race_context.get('target_id') == 'larc_arc_participation')
                skills = (None if manual_first_done else hooks.prepare_arc_skills(ctx, skill_race_context, race_source,
                    output / f"arc_skills_{index:02d}"))
                if skills is not None:
                    summary.setdefault("prerace_skills", []).append(skills)
                    save_summary()
                    if not skills.get("ok"):
                        return None, skills.get("reason", skills.get("status", "arc_skills_stopped"))
            race_root = output / f"race_{index:02d}"
            if not exchange_hub and not hooks._cut_screening(ctx):
                race_context = hooks._manual_race_checkpoint(ctx, race_context, report)
            ready, reason = hooks._run_fixed_race(ctx, race_root, summary, save_summary,
                new_exchange_after_race=exchange_hub)
            if not ready:
                return None, reason
            # The race handoff can first expose a transient loading frame.
            wait_budget.reset()
            post_action = True
            continue
        if reason == "race_list" and ctx.allow_fixed_races:
            from core.auto_trainer.larc_first_win import first_win_required
            if first_win_required(visible_text):
                ready, reason = hooks._run_fixed_race(ctx, output / f"first_win_{index:02d}",
                    summary, save_summary, first_win_rescue=True)
                if not ready:
                    return None, reason
                wait_budget.reset()
                post_action = True
                continue
            if not observe_only and race_list_return_attempts < 2:
                last_source = (
                    (rows[-1].get("screenshot_path") if rows else None)
                    or decision.get("evidence", {}).get("image")
                    or report.get("source_screenshot_path")
                    or ""
                )
                last_sha = str(last_result.get("frame_safety", {}).get("source_image_sha256", "") or "")
                if last_source and hooks.re.fullmatch(r"[0-9a-fA-F]{64}", last_sha):
                    race_list_return_attempts += 1
                    route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
                    route.observe("race_list", source_sha256=last_sha, resync=True)
                    route.save(ctx.route)
                    ready, reason = hooks._run_fixed_race(
                        ctx,
                        output / f"race_list_return_{index:02d}",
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
                        return None, reason
                    wait_budget.reset()
                    post_action = True
                    resync_main_menu = True
                    continue
        if reason == "max_steps_reached":
            continue
        terminal_skill_state = ctx.root / "session/larc_terminal_skills.json"
        terminal_return_handoff = (reason == "skill_acquisition_handoff" and terminal_skill_state.is_file())
        if (reason == "career_end_confirmation" or terminal_return_handoff) and getattr(ctx,"terminal_skill_enabled",ctx.d1_skill_root is not None):
            submitted, reason = hooks._finish_terminal(ctx, output / "terminal", summary, save_summary)
            if submitted:
                return hooks._settle_finished_career(ctx, output / "terminal", summary, save_summary)
            return None, reason
        if (
            reason == "skill_acquisition_handoff"
            and not terminal_skill_state.is_file()
            and not observe_only
            and getattr(ctx, "execute", False)
            and skill_back_attempts < 2
            and getattr(ctx, "cut_farming_hook", None) is None
        ):
            back_result = hooks._try_return_cold_start_skill_page(ctx, report, output / f"skill_return_{index:02d}")
            summary.setdefault("cold_start_skill_returns", []).append(back_result)
            save_summary()
            if back_result.get("ok") is True:
                skill_back_attempts += 1
                wait_budget.reset()
                post_action = True
                resync_main_menu = True
                continue
        if reason != "event_choice":
            return None, reason
        rows = report.get("step_reports", [])
        evidence = rows[-1].get("result", {}).get("decision", {}).get("evidence", {}) if rows else {}
        text = evidence.get("screen_text", {}).get("normalized_text")
        if text and text == last_event:
            return None, "repeated_event_screen"
        event_root = output / f"event_{index:02d}"
        choice_args = hooks.event_args([
            "--mode", "live", "--max-steps", "1", "--screenshot-dir", str(event_root),
            "--adb-port", str(ctx.port), "--transition-session-json", str(ctx.route),
            "--transition-run-session-id", ctx.run_id, "--allow-choose-event", "--execute",
            "--confirm-token", "UG_PARENT_EVENT_CHOICE_SANDBOX",
        ])
        choice_args._safety_analyzer = ctx.screen_reader
        if direct_event:
            choice_args._capture_adb = probe.adb
            choice_args._initial_frame = initial_frame
        from scripts.larc_event_selection import event_selector
        choice_args._choice_selector = event_selector(ctx)
        if rows:
            previous = rows[-1].get("result", {})
            choice_args._prior_observation = {"observed_at": observed_at,
                "path": evidence.get("image"), "frame_safety": previous.get("frame_safety", {})}
        event_started = hooks.monotonic()
        result, code = hooks.event(choice_args)
        event_seconds = hooks.monotonic() - event_started
        hooks._atomic_write_json(event_root / "report.json", result)
        hooks._observe_events(ctx, result, event_root / "report.json", summary, post_action=post_action)
        hooks.observe_mei_unlock(ctx, result)
        if getattr(ctx, 'cut_farming_hook', None) is None:
            from core.auto_trainer.larc_mei_unlock_policy import confound_mei_gamble
            confound_mei_gamble(result, ctx.root, ctx.run_id)
        reason = str(result.get("stop_reason", "event_stopped"))
        summary["route_reports"].append({"path": str(event_root / "report.json"), "reason": reason, "code": code,
                                         "reader_seconds": event_seconds})
        save_summary()
        if (hooks.transient_observation(
                (result.get("step_reports") or [{}])[-1].get("result", {}), reason=reason)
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
            post_action = True
            hooks.sleep(.15)
            continue
        if code or result.get("is_valid") is not True:
            return None, reason
        if result.get("performed_steps"):
            last_event = text
            wait_budget.reset()
        post_action = True
        if not result.get("performed_steps") and reason not in {"ready_main_menu", "ready_training_menu"}:
            return None, reason
        if not result.get("performed_steps") and reason == "ready_main_menu":
            event_rows = result.get("step_reports", [])
            event_decision = event_rows[-1].get("result", {}).get("decision", {}) if event_rows else {}
            if hooks.is_route_handoff(event_decision, reason="ready_main_menu"):
                resync_main_menu = True
        for row in result.get("step_reports", []):
            execution = row.get("result", {})
            decision = execution.get("decision", {})
            if (execution.get("performed") is True and decision.get("action") == "tap"
                    and str(decision.get("tap", {}).get("coordinate_name", "")).startswith("event_choice.")):
                if probe is not None:
                    import cv2
                    selected_frame = initial_frame if direct_event else cv2.imread(
                        str(decision.get("evidence", {}).get("image", "")))
                    probe.mark_event_selected(selected_frame)
                # A confirmed event selection starts a new transition, separate
                # from the already-consumed training animation observation.
                post_action = True
                break
    return None, "route_iteration_limit"
