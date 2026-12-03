"""Post-tap readiness, skip observation and result reporting."""
from __future__ import annotations


def _observe_tap_result(hooks, self, ctx, tap, is_skip_toggle, adaptation_tap):
    scenario = ctx.scenario
    post_tap_screenshot_path = ctx.post_tap_screenshot_path
    post_wait_freezes = ctx.post_wait_freezes
    post_wait_freeze_poll_seconds = ctx.post_wait_freeze_poll_seconds
    post_wait_freeze_timeout_seconds = ctx.post_wait_freeze_timeout_seconds
    post_wait_freeze_stable_frames = ctx.post_wait_freeze_stable_frames
    post_wait_freeze_max_frame_diff = ctx.post_wait_freeze_max_frame_diff
    skip_session = ctx.skip_session
    control_driver = ctx.control_driver
    allow_unbound_goal_summary_continue = ctx.allow_unbound_goal_summary_continue
    adb = ctx.adb
    packet = ctx.packet
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    control_frame_completed = False

    def complete_control_frame(*, capture: bool) -> None:
        nonlocal control_frame_completed
        if control_driver is None or control_frame_completed:
            return
        if capture:
            adb.screenshot(str(post_tap_screenshot_path))
        post_bytes = hooks.io_path(post_tap_screenshot_path).read_bytes()
        if not post_bytes:
            raise RuntimeError("safe_advance_post_frame_empty")
        control_driver.after_fresh_frame(hooks.FreshFrameEvidence(
            path=str(post_tap_screenshot_path),
            sha256=hooks.hashlib.sha256(post_bytes).hexdigest(),
            captured_at=hooks.time.time(),
        ))
        control_frame_completed = True

    def post_tap_frame_evidence() -> dict[str, str] | None:
        try:
            post_bytes = hooks.io_path(post_tap_screenshot_path).read_bytes()
        except OSError:
            return None
        if not post_bytes:
            return None
        return {
            "path": str(post_tap_screenshot_path),
            "sha256": hooks.hashlib.sha256(post_bytes).hexdigest(),
        }

    if skip_session is not None and is_skip_toggle:
        try:
            skip_session.mark_toggle_performed(
                source_sha256=packet.source_image_sha256,
            )
        except hooks.SkipSessionError as exc:
            complete_control_frame(capture=True)
            return {
                "performed": False,
                "tap_performed": True,
                "reason": f"skip_session_toggle_record:{exc}",
                "decision": decision,
                "skip_session": skip_session.to_dict(),
                **safety_evidence,
            }
    sleep_seconds, adaptation_ready = _post_tap_readiness(hooks, self, ctx, tap, is_skip_toggle, adaptation_tap)
    if sleep_seconds > 0:
        self.sleep_fn(sleep_seconds)
    try:
        post_wait_freeze = self._wait_for_post_tap_freeze(
            adb,
            post_tap_screenshot_path,
            enabled=post_wait_freezes,
            poll_seconds=post_wait_freeze_poll_seconds,
            timeout_seconds=post_wait_freeze_timeout_seconds,
            required_stable_frames=post_wait_freeze_stable_frames,
            max_frame_diff=post_wait_freeze_max_frame_diff,
            stop_on_home=scenario == "larc" and getattr(adb, "supports_in_memory_capture", False) is True,
            semantic_pages=scenario == 'larc',
            **({"ready_predicate": adaptation_ready} if adaptation_ready is not None else {}),
        )
    except Exception as exc:
        navigation=(tap.get('coordinate_name'),decision.get('reason')) in hooks._OPTIONAL_NAVIGATION_PAIRS
        if not navigation and not allow_unbound_goal_summary_continue and "larc_ss_execution_receipt" not in safety_evidence:
            raise
        if skip_session is not None and is_skip_toggle:skip_session.defer('post_wait_capture_unavailable')
        return {
            "performed": False,
            "tap_performed": True,
            "reason": f"post_wait_freeze_capture:{type(exc).__name__}",
            "decision": decision,
            "post_wait_freeze": {"status": "capture_error"},
            **safety_evidence,
        }
    complete_control_frame(capture=not post_wait_freezes)
    if post_wait_freeze["status"] not in {"stable", "disabled"}:
        if skip_session is not None and is_skip_toggle:skip_session.defer('post_wait_'+post_wait_freeze['status'])
        result = {
            "performed": False,
            "tap_performed": True,
            "reason": f"post_wait_freeze_{post_wait_freeze['status']}",
            "decision": decision,
            "post_wait_freeze": post_wait_freeze,
            **safety_evidence,
        }
        post_frame = post_tap_frame_evidence()
        if post_frame is not None:
            result["post_tap_frame"] = post_frame
        return result
    if skip_session is not None and is_skip_toggle:
        try:
            post_tap_bytes = hooks.io_path(post_tap_screenshot_path).read_bytes()
            post_tap_sha256 = hooks.hashlib.sha256(post_tap_bytes).hexdigest()
            post_tap_img = hooks.read_image_compat(post_tap_screenshot_path)
            if post_tap_img is None:
                raise hooks.SkipSessionError("post_tap_image_read")
            post_tap_level = hooks.SpeedTogglePlanner._bottom_skip_level(post_tap_img)
            skip_session.observe(
                post_tap_level,
                source_sha256=post_tap_sha256,
            )
        except (OSError, hooks.SkipSessionError) as exc:
            skip_session.defer('post_tap_level_unreadable')
            return {
                "performed": False,
                "tap_performed": True,
                "reason": "optional_skip_unconfirmed",
                "decision": decision,
                "post_wait_freeze": post_wait_freeze,
                "skip_session": skip_session.to_dict(),
                **safety_evidence,
            }
        if skip_session.state == hooks.SkipSessionState.ENABLED:
            reason = "enable_bottom_skip_toggle"
        elif skip_session.can_continue_operation:
            reason = "skip_session_progressed_pending"
        else:
            skip_session.defer('post_tap_level_unconfirmed')
            return {
                "performed": False,
                "tap_performed": True,
                "reason": "optional_skip_unconfirmed",
                "decision": decision,
                "post_wait_freeze": post_wait_freeze,
                "skip_session": skip_session.to_dict(),
                **safety_evidence,
            }
    post_tap_confirmation = decision.get("post_tap_confirmation")
    if post_tap_confirmation == "career_complete_global_home":
        adb.screenshot(str(post_tap_screenshot_path))
        post_tap_image = hooks.read_image_compat(post_tap_screenshot_path)
        reason = (
            "career_complete"
            if hooks.SafeAdvancePlanner.is_post_career_global_home(post_tap_image)
            else "terminal_confirmation_unknown"
        )
    elif not (skip_session is not None and is_skip_toggle):
        reason = str(decision["reason"])
    result = {
        "performed": True,
        "tap_performed": True,
        "reason": reason,
        "decision": decision,
        "post_wait_freeze": post_wait_freeze,
        **safety_evidence,
    }
    if skip_session is not None:
        result["skip_session"] = skip_session.to_dict()
    post_frame = post_tap_frame_evidence()
    if post_frame is not None:
        result["post_tap_frame"] = post_frame
    return result


def _post_tap_readiness(hooks, self, ctx, tap, is_skip_toggle, adaptation_tap):
    scenario = ctx.scenario
    adb = ctx.adb
    decision = ctx.decision
    screenshot_path = ctx.screenshot_path
    skip_session = ctx.skip_session
    sleep_seconds = self._settle_seconds_for_decision(decision, ctx.settle_seconds)
    adaptation_ready = None
    if adaptation_tap and getattr(adb, "supports_in_memory_capture", False) is True:
        from core.auto_trainer.larc_control_wait import adaptation_controls, controls_changed
        before_adaptation = hooks.read_image_compat(screenshot_path)
        is_return_tap = tap["coordinate_name"] == "safe_advance.larc_adaptation_return"
        require_leave_grid = tap["coordinate_name"] in {
            "safe_advance.larc_adaptation_return",
            "safe_advance.larc_adaptation_review",
        }
        adaptation_ready = lambda image: controls_changed(before_adaptation, image) and adaptation_controls(
            image, allow_home=is_return_tap, require_leave_grid=require_leave_grid)
        sleep_seconds = 0
    elif (scenario == "larc" and decision.get("reason") == "larc_ss_open"
            and getattr(adb, "supports_in_memory_capture", False) is True):
        from core.auto_trainer.larc_control_wait import ss_preview_controls
        adaptation_ready = ss_preview_controls
        sleep_seconds = 0
    elif (scenario=="larc" and decision.get("reason")=="skip_larc_opening_movie"
            and getattr(adb,"supports_in_memory_capture",False) is True):
        # One movie skip, followed only by fresh-frame observation.
        adaptation_ready=lambda image: hooks.SafeAdvancePlanner._career_opening_movie_skip_button(image) is None
        sleep_seconds=0
    elif (scenario == "larc" and skip_session is not None and is_skip_toggle
            and getattr(adb, "supports_in_memory_capture", False) is True):
        # Tap feedback/animation can temporarily hide the arrows. Reuse
        # the bounded control wait, accepting only observed advancement;
        # a stable absent frame or the old single level is not confirmation.
        advanced_levels=("single","double") if skip_session.operation_previous_level=="off" else ("double",)
        adaptation_ready=lambda image: hooks.SpeedTogglePlanner._bottom_skip_level(image) in advanced_levels
        sleep_seconds = 0
    elif (scenario == "larc" and decision.get("reason") in {"select_shorten_all_events","uncheck_do_not_shorten_unread"}
            and getattr(adb,"supports_in_memory_capture",False) is True):
        before_settings=hooks.SafeAdvancePlanner._shortened_event_settings_action(hooks.read_image_compat(screenshot_path))
        def settings_ready(image):
            after=hooks.SafeAdvancePlanner._shortened_event_settings_action(image)
            return after is not None and after[0]!=before_settings[0]
        adaptation_ready=settings_ready
        sleep_seconds=0
    return sleep_seconds, adaptation_ready
