"""Probe native transitions, then read the current page with safe advance."""

from .state import NEXT_HANDLER, REOBSERVE


def observe_page(routing, page):
    hooks = routing.hooks
    ctx = routing.ctx
    summary = routing.summary
    save_summary = routing.save_summary
    observe_only = routing.observe_only
    probe = routing.probe
    wait_budget = routing.wait_budget

    entry_route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
    bootstrap = entry_route.current_state is None
    preview_wakeup = False
    if probe is not None:
        skip_enabled = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id).to_dict()["state"] == "enabled"
        observation = probe.observe(action_turn=max(0, ctx.progress["next_turn"] - int(routing.post_action)),
                                    skip_enabled=skip_enabled)
        page.initial_frame = observation.pop("frame", None)
        page.progress_frame = observation.pop("progress_frame", None)
        summary.setdefault("transition_probes", []).append(observation)
        if not observation.get('surface') and page.progress_frame is not None:
            from core.auto_trainer.race_route import RaceRoutePlanner
            controls = RaceRoutePlanner._race_preview_action_points(page.progress_frame)
            if controls is not None and controls.get('view_result') is not None and not controls.get('view_result_locked'):
                # Readiness only. Give this already captured candidate to
                # the normal reader before an old unknown-page deadline;
                # no button or race ownership is authorized by this hint.
                page.initial_frame = page.progress_frame
                preview_wakeup = True
                observation['race_preview_wakeup'] = 'free_view_result_control_candidate'
        if observation.get('cut_sampling_error') and callable(getattr(getattr(ctx,'cut_farming_hook',None),'sampling_fault',None)):
            ctx.cut_farming_hook.sampling_fault(('capture',ctx.progress['next_turn'],observation['cut_sampling_error']))
        hooks._drain_passive_events(ctx, summary)
        if wait_budget.started is not None:
            wait_budget.observe(image=page.initial_frame if page.initial_frame is not None else page.progress_frame,
                key=observation.get("surface"),
                progressed=bool(observation.get("progressed") and observation.get("surface")))
        if observation.get("event_selection_pending") and not observation.get("surface"):
            wait_budget.observe(key="event_selection_pending")
            if wait_budget.expired:
                hooks._record_wait_stop(ctx, summary, wait_budget, 'event_selection_transition_timeout',
                    page.root / 'report.json', surface='event_selection_pending')
                save_summary()
                return None, "event_selection_transition_timeout"
            return REOBSERVE  # Do not let the generic fallback tap the unchanged options.
        if not observation.get("surface") and not observation.get("fallback") and not preview_wakeup and wait_budget.started is not None:
            now = hooks.monotonic()
            if wait_budget.expired:
                hooks._record_wait_stop(ctx, summary, wait_budget, 'career_transition_no_progress_timeout',
                    page.root / 'report.json', surface=observation.get('surface'))
                save_summary()
                return None, "career_transition_no_progress_timeout"
            if routing.last_unknown_read is not None and now - routing.last_unknown_read < 6:
                # Keep polling controls at native-frame speed. Only the
                # expensive fallback reader is throttled, never a ready UI.
                observation["full_reader_deferred"] = True
                return REOBSERVE
        if observation.get("surface") == "main_menu":
            home_started = hooks.monotonic()
            source = hooks._handoff_ready_home(ctx, page.initial_frame, page.root)
            if source is not None:
                summary["route_reports"].append({"path": str(page.root / "report.json"),
                    "reason": "ready_main_menu", "code": 0,
                    "handoff": ctx.menu_observation["result"]["decision"]["evidence"]["reader"],
                    "reader_seconds": hooks.monotonic() - home_started})
                hooks._atomic_write_json(page.root / "report.json", {"is_valid": True,
                    "stop_reason": "ready_main_menu", "source_screenshot_path": source,
                    "step_reports": [ctx.menu_observation]})
                save_summary()
                return source, "ready_main_menu"
            route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
            if not bootstrap and (route.current_state != "main_menu" or route.expected_next_states):
                routing.resync_main_menu = True
        page.direct_event = (observation.get("surface") == "event_choice" and page.initial_frame is not None
            and entry_route.status != "mismatch"
            and ("event_choice" in entry_route.expected_next_states
                 or not entry_route.expected_next_states and entry_route.current_state in {None,"event_choice"}))
        if observation.get("surface") == "event_choice" and page.initial_frame is not None and not page.direct_event:
            # The native probe recognizes controls, but does not persist a
            # page handoff. Let the ordinary current-page reader establish
            # it before the event executor's preflight; never bypass that
            # preflight or replay the preceding training input.
            observation['event_handoff']='route_observation_required'
    argv = ["--mode", "live", "--scenario", "larc", "--max-steps", "1" if observe_only or routing.resync_main_menu or probe is not None else "6",
            "--adb-port", str(ctx.port), "--run-session-id", ctx.run_id,
            "--transition-session-json", str(ctx.route), "--skip-session-json", str(ctx.skip),
            "--career-goal-ledger-json", str(ctx.ledger),
            "--career-goal-observed-turn", str(ctx.progress["next_turn"]),
            "--screenshot-dir", str(page.root), "--allow-return-main-menu-from-training"]
    if getattr(ctx, 'live_takeover', False):
        live_scope = 'live-career-opening' if (ctx.progress['next_turn']==1
            and getattr(ctx,'ordinary_career_opening',False)) else 'live-career'
        argv += ["--transition-resync", "--route-bootstrap-state", live_scope]
        if not observe_only:
            argv += ["--execute", "--confirm-token", "UG_PARENT_SAFE_ADVANCE_SANDBOX"]
    elif routing.resync_main_menu:
        argv += ["--transition-resync", "--route-bootstrap-state", "main-menu"]
        routing.resync_main_menu = False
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
    if page.initial_frame is not None:
        route_args._initial_frame = page.initial_frame
    reader_started = hooks.monotonic()
    if page.direct_event:
        # No input and no general OCR between probe and event executor.
        page.report, page.code = {"is_valid": True, "stop_reason": "event_choice", "step_reports": []}, 0
    else:
        page.report, page.code = hooks.advance(route_args)
    page.observed_at = hooks.monotonic()
    reader_seconds = hooks.monotonic() - reader_started
    hooks._atomic_write_json(page.root / "report.json", page.report)
    hooks._record_career_outcome(ctx, page.report, page.root / "report.json", summary)
    hooks._observe_events(ctx, page.report, page.root / "report.json", summary, post_action=routing.post_action)
    hooks.observe_mei_unlock(ctx, page.report)
    if getattr(ctx, 'cut_farming_hook', None) is None:
        from core.auto_trainer.larc_mei_unlock_policy import confound_mei_gamble
        confound_mei_gamble(page.report, ctx.root, ctx.run_id)
    page.reason = str(page.report.get("stop_reason", "route_stopped"))
    if page.reason == "no_progress_timeout":
        page.reason = "career_transition_no_progress_timeout"
        result = (page.report.get("step_reports") or [{}])[-1].get("result") or {}
        decision = result.get("decision") or {}
        inner_stop = decision.get("technical_wait_stop")
        gentle_wait = (decision.get("evidence") or {}).get("gentle_transition_wait")
        source = page.root / "report.json"
        if inner_stop is not None:
            stop = dict(inner_stop, owner="career", reason=page.reason,
                        run_session_id=ctx.run_id, turn_index=ctx.progress["next_turn"],
                        source_report_path=str(source), gentle_transition_wait=gentle_wait)
            hooks._adopt_wait_stops(summary, [stop], source)
        else:
            hooks._record_wait_stop(ctx, summary, wait_budget, page.reason, source,
                surface=decision.get("route_state") or result.get("screen"),
                gentle_transition_wait=gentle_wait)
    summary["route_reports"].append({"path": str(page.root / "report.json"), "reason": page.reason, "code": page.code,
                                     "reader_seconds": reader_seconds})
    save_summary()
    return NEXT_HANDLER
