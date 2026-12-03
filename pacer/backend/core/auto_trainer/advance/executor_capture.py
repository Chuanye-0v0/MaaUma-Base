"""Frame capture, text evidence and planner inputs."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any


def _run_stage_capture_and_safety_read(hooks, self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
    mode = _ctx.mode
    scenario = _ctx.scenario
    screenshot_path = _ctx.screenshot_path
    initial_frame = _ctx.initial_frame
    allow_enter_training_from_global_home = _ctx.allow_enter_training_from_global_home
    expected_action_id = _ctx.expected_action_id
    skip_session = _ctx.skip_session
    career_goal_observed_turn = _ctx.career_goal_observed_turn
    career_goal_ledger_path = _ctx.career_goal_ledger_path
    career_goal_run_session_id = _ctx.career_goal_run_session_id
    career_goal_ledger_store = _ctx.career_goal_ledger_store
    allow_unbound_goal_summary_continue = _ctx.allow_unbound_goal_summary_continue
    reader_started = hooks.time.monotonic()
    reader_timings = {}
    adb = self.adb_factory()
    if mode == "live":
        if not adb.connect():
            return {"performed": False, "reason": "adb_connect_failed", "decision": {}}
        size = hooks.resolve_screen_size(adb, supported=hooks.SUPPORTED_ADVANCE_SCREEN_SIZES)
        if size not in hooks.SUPPORTED_ADVANCE_SCREEN_SIZES:
            return {"performed": False, "reason": f"unsupported_screen_size:{size}", "decision": {}}
        reader_timings['connection_size_seconds']=round(hooks.time.monotonic()-reader_started,4)
        reader_started = hooks.time.monotonic()
        hooks.io_path(screenshot_path.parent).mkdir(parents=True, exist_ok=True)
        if initial_frame is not None:
            adb.save_frame(str(screenshot_path), initial_frame)
        else:
            adb.screenshot(str(screenshot_path))
    elif mode != "dry-run":
        return {"performed": False, "reason": "mode", "decision": {}}

    reader_timings['capture_seconds']=round(hooks.time.monotonic()-reader_started,4) if mode=='live' else 0.
    reader_started = hooks.time.monotonic()
    raw_packet = _read_safety_packet(hooks, self, _ctx)
    reader_timings['text_seconds']=round(hooks.time.monotonic()-reader_started,4)
    reader_timings['text_source']=raw_packet.text_source
    skip_level: str | None = None
    if skip_session is not None:
        skip_frame = hooks.read_image_compat(screenshot_path)
        if skip_frame is None:
            return {
                "performed": False,
                "reason": "skip_session_observation:image_read",
                "decision": {},
                "frame_safety": raw_packet.to_dict(),
                "skip_session": skip_session.to_dict(),
            }
        skip_level = hooks.SpeedTogglePlanner._bottom_skip_level(skip_frame)
        try:
            skip_session.observe(
                skip_level,
                source_sha256=raw_packet.source_image_sha256,
            )
        except hooks.SkipSessionError as exc:
            return {
                "performed": False,
                "reason": f"skip_session_observation:{exc}",
                "decision": {},
                "frame_safety": raw_packet.to_dict(),
                "skip_session": skip_session.to_dict(),
            }
    packet = raw_packet
    career_start_destination = None
    passive_route_terms = {"TP", "RP", "招募"}
    if (
        raw_packet.text_status == "ok"
        and not raw_packet.errors
        and set(raw_packet.resource_terms).issubset(passive_route_terms)
        and expected_action_id == "safe_advance.scenario_continue"
    ):
        try:
            image_bytes = hooks.io_path(screenshot_path).read_bytes()
            destination, destination_safety = (
                hooks.CareerStartPerceptor().analyze_destination(image_bytes)
            )
            actual_sha256 = hooks.hashlib.sha256(image_bytes).hexdigest()
            if (
                raw_packet.source_image_sha256 == actual_sha256
                and destination.page_state == "scenario_select_ready"
                and destination.scenario_id == "grand_masters"
                and destination.selected
                and hooks._post_binding_valid(
                    destination,
                    destination_safety,
                    actual_sha256,
                )
            ):
                packet = destination_safety.scoped_packet
                career_start_destination = destination
        except Exception:
            packet = raw_packet
            career_start_destination = None
    # OCR box ordering alone does not bind the remaining-turns banner to a
    # particular goal card.  Keep goal persistence shadow-only until a
    # card/line binding proof exists.
    goal_text_order_verified = False
    planner_visible_text = packet.visible_text
    if (
        allow_enter_training_from_global_home
        and expected_action_id == "safe_advance.home_training"
        and packet.text_status == "ok"
        and not packet.errors
        and packet.resource_terms
        and set(packet.resource_terms).issubset(
            hooks._GLOBAL_HOME_PASSIVE_RESOURCE_TERMS
        )
    ):
        planner_visible_text = None
    planner_kwargs: dict[str, hooks.Any] = {"visible_text": planner_visible_text}
    if scenario != "grand_masters":
        planner_kwargs["scenario"] = scenario
    if career_start_destination is not None:
        planner_kwargs["authenticated_scenario_select"] = True
    goal_config_values = (
        career_goal_observed_turn,
        career_goal_ledger_path,
        career_goal_run_session_id,
        career_goal_ledger_store,
    )
    goal_config_supplied = any(value is not None for value in goal_config_values)
    if allow_unbound_goal_summary_continue and goal_config_supplied:
        return {
            "performed": False,
            "reason": "unbound_goal_summary_goal_config_forbidden",
            "decision": {},
            "frame_safety": packet.to_dict(),
        }
    if goal_config_supplied:
        planner_kwargs["career_goal_text_order_verified"] = (
            goal_text_order_verified
        )
    if goal_config_supplied and (
        type(career_goal_observed_turn) is not int
        or career_goal_observed_turn <= 0
        or career_goal_ledger_path is None
        or type(career_goal_run_session_id) is not str
        or not career_goal_run_session_id
        or not isinstance(career_goal_ledger_store, hooks.CareerGoalLedgerStore)
    ):
        return {
            "performed": False,
            "reason": "career_goal_persistence_config_invalid",
            "decision": {},
            "frame_safety": packet.to_dict(),
        }
    _ctx.adb = adb
    _ctx.reader_timings = reader_timings
    _ctx.raw_packet = raw_packet
    _ctx.packet = packet
    _ctx.skip_level = skip_level
    _ctx.career_start_destination = career_start_destination
    _ctx.goal_text_order_verified = goal_text_order_verified
    _ctx.planner_kwargs = planner_kwargs
    _ctx.goal_config_supplied = goal_config_supplied
    return None


def _read_safety_packet(hooks, self, ctx):
    mode = ctx.mode
    scenario = ctx.scenario
    screenshot_path = ctx.screenshot_path
    allow_larc_ss = ctx.allow_larc_ss
    larc_ss_preview_only = ctx.larc_ss_preview_only
    larc_adaptation_session = ctx.larc_adaptation_session
    visible_text = ctx.visible_text
    skip_session = ctx.skip_session
    transition_session = ctx.transition_session
    route_bootstrap_state = ctx.route_bootstrap_state
    settings_frame=hooks.read_image_compat(screenshot_path) if scenario=="larc" and skip_session is not None else None
    settings_verified=settings_frame is not None and hooks.SafeAdvancePlanner._shortened_event_settings_action(settings_frame) is not None
    cache=getattr(self.safety_analyzer,"_larc_shorten_text_cache",None)
    settings_text=(cache[1] if settings_verified and cache and cache[0]==skip_session.run_session_id
        and transition_session is not None and transition_session.current_state=="modal"
        and transition_session.last_action_id in {"safe_advance.bottom_skip_toggle","safe_advance.shorten_all_events",
            "safe_advance.shorten_unread_toggle","wait:shorten_settings_skip_loading"} else None)
    movie_frame=hooks.read_image_compat(screenshot_path) if scenario=="larc" and transition_session is not None else None
    movie_bound=(movie_frame is not None and hooks.SafeAdvancePlanner._career_opening_movie_skip_button(movie_frame) is not None
        and ((route_bootstrap_state=="career-opening")
            or transition_session.last_action_id in {"safe_advance.larc_opening_movie_skip","wait:larc_opening_movie_pending"}))
    ss_text=None
    ss_frame=None
    ss_text_source=None
    if scenario=='larc' and mode=='live' and transition_session is not None and (allow_larc_ss or larc_ss_preview_only):
        from core.auto_trainer.larc_ss_text_cache import cached_text
        ss_frame=movie_frame if movie_frame is not None else hooks.read_image_compat(screenshot_path)
        ss_text=cached_text(self.safety_analyzer,ss_frame,transition_session.run_session_id)
        if ss_text is not None:ss_text_source='larc_ss_unchanged_ui_cache'
        else:
            from core.auto_trainer.larc_preview_text import default_local_reader,ss_preview_text,ss_entry_text
            if default_local_reader(self.safety_analyzer):
                ss_text=ss_preview_text(ss_frame)
                if ss_text is not None:ss_text_source='larc_ss_preview_regions'
                else:
                    ss_text=ss_entry_text(ss_frame)
                    if ss_text is not None:ss_text_source='larc_ss_entry_regions'
    adapt_text = None
    adapt_text_source = None
    if (scenario == 'larc' and mode == 'live' and larc_adaptation_session is not None
            and getattr(larc_adaptation_session, 'stage', None) != 'awaiting_result'
            and ss_text is None and settings_text is None and not movie_bound):
        from core.auto_trainer.larc_preview_text import default_local_reader, adaptation_grid_text
        if default_local_reader(self.safety_analyzer):
            adapt_frame = ss_frame if ss_frame is not None else (
                movie_frame if movie_frame is not None else (
                    settings_frame if settings_frame is not None else hooks.read_image_compat(screenshot_path)))
            adapt_text = adaptation_grid_text(adapt_frame)
            if adapt_text is not None:
                adapt_text_source = 'larc_adaptation_grid_regions'
    raw_packet = self.safety_analyzer.analyze(
        screenshot_path,
        supplied_text=visible_text if mode == "dry-run" else "" if movie_bound else settings_text if settings_text is not None else ss_text if ss_text is not None else adapt_text,
    )
    if adapt_text is not None and adapt_text_source is not None:
        raw_packet = hooks.replace(raw_packet, text_source=adapt_text_source)
    if ss_frame is not None:
        from core.auto_trainer.larc_ss_text_cache import remember_text
        if ss_text is not None:
            raw_packet=hooks.replace(raw_packet,text_source=ss_text_source)
        remember_text(self.safety_analyzer,ss_frame,transition_session.run_session_id,raw_packet)
    if mode=="live" and movie_bound:
        raw_packet=hooks.replace(raw_packet,text_source="larc_opening_movie_visual")
    if mode=="live" and settings_text is not None:
        raw_packet=hooks.replace(raw_packet,text_source="larc_shorten_settings_cache")
    if scenario=="larc" and skip_session is not None:
        if (settings_verified and raw_packet.text_status=="ok" and not raw_packet.errors
                and not raw_packet.dangerous and not raw_packet.resource_terms and "缩短事件设置" in raw_packet.visible_text):
            self.safety_analyzer._larc_shorten_text_cache=(skip_session.run_session_id,raw_packet.visible_text)
        else:self.safety_analyzer._larc_shorten_text_cache=None
    return raw_packet
