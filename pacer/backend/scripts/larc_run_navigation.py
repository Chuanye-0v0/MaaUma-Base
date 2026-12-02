"""Page observation, transition probes, passive events and source validation.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _await_late_career_page(hooks, ctx, frame_path):
    """A read-only wait after a proved page change, retaining this career owner."""
    path = hooks.Path(frame_path).resolve(strict=True)
    if not path.is_relative_to(ctx.root):
        raise ValueError("page_handoff_source_outside_run")
    route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
    route.commit_action("wait:late_career_page", expected_next_states=(*hooks.POST_ACTION_ROUTE_SUCCESSORS, "training_menu"),
                        source_sha256=route.observation_sha256)
    route.save(ctx.route)


def _is_larc_exchange_hub(evidence):
    if not isinstance(evidence, dict) or evidence.get("larc_race_day", {}).get("verified") is not True:
        return False
    compact = "".join(str(evidence.get("screen_text", {}).get("normalized_text", "")).split())
    return "凯旋门代表交流赛" in compact and "比赛日" not in compact


def _observe_events(hooks, ctx, report, path, summary, *, post_action):
    continuation = getattr(ctx, 'continuation_runtime', None)
    if continuation is not None:
        continuation.observe_report(report)
    hook = getattr(ctx, 'cut_farming_hook', None)
    if hook is not None:
        hook.observe_event(report)
    # Consumption has already incremented next_turn on the after-action path.
    match = hooks.re.search(r"(?:^|[\\/])turn_(\d+)(?:[_\\/]|$)", str(path))
    action_turn = int(match[1]) if match else max(0, ctx.progress["next_turn"] - int(post_action))
    result = hooks.observe_event_report(ctx, report, path, action_turn, "after" if post_action else "before")
    if result.get("note"):
        summary.setdefault("event_progress_notes", []).append(result["note"])
    if result.get("new_observations"):
        summary["event_observations_recorded"] = summary.get("event_observations_recorded", 0) + result["new_observations"]
    return result


def _make_transition_probe(hooks, ctx):
    from core.cut_portable_runtime import portable_root, device_ports
    from scripts.larc_transition_probe import CareerTransitionProbe
    if portable_root() is not None:
        if ctx.port not in device_ports():
            raise ValueError("portable_transition_device_mismatch")
        from core.adb import ADB
        # The portable ADB owns native LD/MuMu selection and same-device
        # fallback. UI readiness does not depend on the local MuMu port map.
        # Keep passive title sampling unchanged in this portable speed fix.
        return CareerTransitionProbe(ADB(port=ctx.port))
    from core.native_capture_adb import native_instance_id
    if native_instance_id(ctx.port) is None:
        return None
    from core.native_capture_adb import NativeCaptureADB
    from scripts.larc_passive_events import PassiveEventJournal
    ctx.passive_events = PassiveEventJournal(ctx.root)
    return CareerTransitionProbe(NativeCaptureADB(port=ctx.port), journal=ctx.passive_events,
        cut_sampling=hooks._cut_screening(ctx))


def _drain_passive_events(hooks, ctx, summary, *, settle_cut=False):
    journal = getattr(ctx, "passive_events", None)
    if journal is None:
        return
    hook=getattr(ctx,'cut_farming_hook',None)
    def fault(key):
        if hook is not None and callable(getattr(hook,'sampling_fault',None)):hook.sampling_fault(key)
    try:
        if settle_cut and hook is not None and not journal.settle(timeout=1.0):
            # Only already-captured small titles; never wait for perfect OCR.
            fault(('pending_titles',journal.sequence))
            summary['passive_event_pending_at_cut_check']=len(journal.pending)
        rows=journal.drain(include_health=True) if hook is not None else journal.drain()
        for report, path, turn in rows:
            if hook is not None:
                hook.observe_event(report)
            if report.get('status') not in (None,'observed'):
                continue # Cut health/duplicates do not alter ordinary event progress.
            note = hooks.observe_event_report(ctx, report, path, turn, "passive_title")
            summary["passive_event_observations"] = summary.get("passive_event_observations", 0) + note.get("new_observations", 0)
        summary["passive_event_samples_dropped"] = journal.dropped
        if hook is not None and (journal.dropped or journal.last_error):
            fault(('journal_health',journal.dropped,journal.last_error))
        if journal.last_error:
            summary["passive_event_last_error"] = journal.last_error
    except Exception as exc:
        fault(('passive_drain',type(exc).__name__))
        summary.setdefault("event_progress_notes", []).append(f"passive_events:{type(exc).__name__}")


def _handoff_ready_home(hooks, ctx, frame, root):
    """Observe a ready home without dispatching the generic action planner.

    Read only the goal/expectation area; numerical state is read by the caller
    from this same saved frame. This observation never authorizes a tap.
    """
    from core.auto_trainer.speed_toggle import SpeedTogglePlanner
    from core.auto_trainer.career_goal_perception import _GOAL_REGION_READER
    from core.auto_trainer.frame_safety import _join_high_confidence_rapidocr_text
    from core.auto_trainer.larc_home_text import read_ready_home_text
    from scripts.larc_transition_probe import normalized_frame
    from core.auto_trainer.safe_advance import SafeAdvanceExecutor

    image = normalized_frame(frame)
    if (image is None or not SafeAdvanceExecutor._career_home_controls_ready(image)
            or SpeedTogglePlanner._bottom_skip_level(image) != "double"):
        return None
    if hooks.connecting_overlay_visible(image):
        return None
    skip = hooks.RunSkipSession.load(ctx.skip, expected_run_session_id=ctx.run_id)
    if skip.to_dict()["state"] == "conflict":
        return None
    try:
        text = read_ready_home_text(image, reader=_GOAL_REGION_READER.read_line)
        text_reader = "home_goal_fixed_lines" if text is not None else "home_goal_roi"
        if text is None:
            text = _join_high_confidence_rapidocr_text(_GOAL_REGION_READER.read_regions(image[:480]))
    except Exception:
        return None  # Existing reader remains the fallback, not a new retry loop.
    if not text.strip():
        return None
    if "连接中" in text or "CONNECTING" in text.upper():
        return None
    path = root / "home.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    ctx.transition_probe.adb.save_frame(str(path), image)
    digest = hooks.hashlib.sha256(path.read_bytes()).hexdigest()
    route = hooks.RouteTransitionSession.load(ctx.route, expected_run_session_id=ctx.run_id)
    route.observe("main_menu", source_sha256=digest, resync=True)
    route.save(ctx.route)
    skip.observe("double", source_sha256=digest)
    skip.save(ctx.skip)
    ctx.menu_observation = {"screenshot_path": str(path), "result": {
        "performed": False, "reason": "ready_main_menu",
        "frame_safety": {"source_image_sha256": digest},
        "decision": {"action": "stop", "reason": "ready_main_menu", "evidence": {
            "screen_text": {"normalized_text": text}, "reader": text_reader}}}}
    return str(path)


def _current_free_race_preview(hooks, ctx, scene):
    """A current same-run free preview may wake its existing race owner."""
    if (not isinstance(scene, dict) or scene.get('owner') != 'race'
            or scene.get('state') != 'race_scene' or scene.get('entered') is not True
            or scene.get('race_reason') != 'view_race_result'
            or scene.get('run_session_id', ctx.run_id) != ctx.run_id
            or scene.get('turn_index', ctx.progress['next_turn']) != ctx.progress['next_turn']):
        return False
    try:
        source = hooks.Path(scene.get('source', '')).resolve(strict=True)
        return (source.is_file() and source.is_relative_to(ctx.root.resolve())
            and hooks.hashlib.sha256(source.read_bytes()).hexdigest() == scene.get('source_sha256'))
    except (OSError, ValueError, TypeError):
        return False


def _current_owned_result_overlay(hooks, ctx, result):
    """Recognize a current free result page; this never proves a race outcome."""
    packet = result.get('frame_safety', {})
    decision = result.get('decision', {})
    if (packet.get('dangerous') or packet.get('resource_terms')
            or decision.get('action') not in {'stop', 'wait'}
            or decision.get('tap') or decision.get('gesture')
            or any(result.get(key) for key in ('tap_performed', 'input_may_have_occurred', 'input_receipts'))):
        return False
    try:
        source = hooks.Path(decision.get('evidence', {}).get('image', '')).resolve(strict=True)
        if (not source.is_file() or not source.is_relative_to(ctx.root.resolve())
                or hooks.hashlib.sha256(source.read_bytes()).hexdigest() != packet.get('source_image_sha256')):
            return False
        import cv2
        from core.auto_trainer.race_route import RaceRoutePlanner
        # The rank and Pt captions are optional page metadata. Only the
        # foreground layout wakes the already entered race's normal reader.
        return RaceRoutePlanner._larc_rank_points_overlay(
            cv2.imread(str(source)), packet.get('visible_text', '')) is not None
    except (OSError, ValueError, TypeError):
        return False


def _career_transition_budget(hooks, ):
    from core.auto_trainer.thresholds import UNKNOWN_TRANSITION_IDLE_SECONDS, UNKNOWN_TRANSITION_TOTAL_SECONDS
    return hooks.TransitionBudget(clock=lambda: hooks.monotonic(), idle_seconds=UNKNOWN_TRANSITION_IDLE_SECONDS,
                            unknown_total_seconds=UNKNOWN_TRANSITION_TOTAL_SECONDS)


def _try_return_cold_start_skill_page(hooks, ctx, report, output_dir, *, navigation_factory=None):
    import cv2
    from core.auto_trainer import larc_manual_handoff
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    from core.skill_acquisition_parser import inspect_skill_acquisition_page
    from scripts.larc_autonomy_arc_skills import ArcSkillNavigation
    from scripts.larc_skill_completion_frames import success_close_box

    handoff = larc_manual_handoff.snapshot(ctx.root)
    if handoff.get("status") == "waiting" or handoff.get("terminal") is True:
        return {"ok": False, "reason": "manual_handoff_active"}

    rows = report.get("step_reports", []) if isinstance(report, dict) else []
    last_row = rows[-1] if rows else {}
    last_result = last_row.get("result", {}) if isinstance(last_row, dict) else {}
    decision = last_result.get("decision", {}) if isinstance(last_result, dict) else {}
    source_candidate = (
        last_row.get("screenshot_path")
        or decision.get("evidence", {}).get("image")
        or (report.get("source_screenshot_path") if isinstance(report, dict) else None)
        or ""
    )
    source_path = hooks.Path(str(source_candidate)) if source_candidate else None
    if source_path is None or not source_path.is_file():
        return {"ok": False, "reason": "skill_source_missing"}
    frame = cv2.imread(str(source_path))
    if frame is None or getattr(frame, "ndim", None) != 3:
        return {"ok": False, "reason": "skill_source_unreadable"}
    page = inspect_skill_acquisition_page(frame)
    if page.get("accepted") is not True:
        return {"ok": False, "reason": "skill_page_not_accepted"}
    if SafeAdvancePlanner._looks_like_confirm_modal_panel(frame) or success_close_box(frame) is not None:
        return {"ok": False, "reason": "skill_page_modal_visible"}

    small = cv2.resize(frame, (720, 1280))
    hsv = cv2.cvtColor(small[1050:1115, 230:490], cv2.COLOR_BGR2HSV)
    cart_empty = float(
        ((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85)
         & (hsv[:, :, 1] >= 130) & (hsv[:, :, 2] >= 90) & (hsv[:, :, 2] < 165)).mean()
    ) > 0.7
    if not cart_empty:
        return {"ok": False, "reason": "skill_cart_not_empty"}

    point = SafeAdvancePlanner._skill_acquisition_back_button(frame) or SafeAdvancePlanner._skill_acquisition_back_control(frame)
    if point is None:
        return {"ok": False, "reason": "skill_back_control_missing"}

    try:
        out = hooks.Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        nav = (navigation_factory or ArcSkillNavigation)(ctx)
        nav.observe(source_path, "skill_acquisition", resync=True)
        nav.tap(source_path, point, "skill_acquisition", "arc.skills.back", ("main_menu", "modal", "loading"))
        for _ in range(10):
            next_path, next_frame = nav.capture(out)
            if next_frame is not None and not inspect_skill_acquisition_page(next_frame).get("accepted"):
                return {
                    "ok": True,
                    "source": str(source_path),
                    "after_frame": str(next_path),
                    "back_point": list(point),
                    "current_skill_points": page.get("current_skill_points"),
                }
            hooks.sleep(0.25)
        return {"ok": False, "reason": "skill_page_still_open"}
    except Exception as exc:
        return {"ok": False, "reason": f"skill_back_error:{exc}"}
