"""Navigate from a verified entry page and collect each requested training tab."""
from core.auto_trainer.pacer_storage import _io


class TrainingMenuCapture:
    def __init__(self, hooks, args, scenario, adb, session, session_path, events):
        self.hooks = hooks
        self.args = args
        self.scenario = scenario
        self.adb = adb
        self.session = session
        self.session_path = session_path
        self.events = events
        self.coords = hooks.CoordinateConfig()
        self.entry_precheck = None
        self.page_handoff = None
        self.timings = []
        self.warning_tabs = set()
        self.gain_reader = None
        self.participant_reader = None
        self.gain_roi = (32, 1500, 1396, 1660) if scenario == "larc" else None

    @property
    def native(self):
        return self.args.capture_transport in {"mumu-ipc", "adb-png"}

    def tap(self, point, *, action_id, coordinate, source, state, allow_direct):
        source_sha = None
        if self.session is not None:
            source_sha = self.hooks._transition_preflight(
                self.session, source_path=source, observed_state=state,
                action_id=action_id, coordinate_name=coordinate, events=self.events,
            )
        try:
            direct = getattr(type(self.adb), "tap_no_wait", None)
            tap_result = (direct(self.adb, point[0], point[1], scaled=True)
                          if allow_direct and direct is not None else self.adb.tap(point[0], point[1], scaled=True))
        except Exception as exc:
            if self.session is not None:
                self.events.append({
                    "phase": "tap_error", "action_id": action_id, "coordinate_name": coordinate,
                    "error": f"{type(exc).__name__}: {exc}", "tap_succeeded": False,
                })
            raise
        if self.session is not None:
            if tap_result is not True:
                self.events.append({
                    "phase": "tap_failed", "action_id": action_id, "coordinate_name": coordinate,
                    "tap_return": tap_result, "tap_succeeded": False,
                })
                raise RuntimeError(f"transition_tap_failed:{coordinate}:{tap_result!r}")
            self.hooks._transition_persist_pending(
                self.session, session_path=self.session_path, action_id=action_id,
                coordinate_name=coordinate, events=self.events,
            )
        return source_sha

    def enter(self, work_root, stream):
        if self.args.start_screen != "main-menu":
            return None
        before_path = work_root / "main_menu_before.png"
        if self.session is not None or self.scenario == "larc":
            device = stream if self.native else self.adb
            image = device.screenshot(str(before_path))
            if image is None:
                raise RuntimeError("main_menu_entry_screenshot_failed")
            if self.scenario == "larc":
                from core.auto_trainer.transition_wait import entry_page_handoff
                self.page_handoff = entry_page_handoff(image, before_path)
                if self.page_handoff is not None:
                    surface = self.page_handoff["surface"]
                    self.entry_precheck = {"accepted": False, "reason": "entry_page_handoff", "surface": surface}
                    raise RuntimeError("main_menu_entry_precheck_rejected:entry_page_handoff:" + surface)
            self.entry_precheck = self.hooks._main_menu_entry_check(
                _io(before_path).read_bytes(), image, scenario=self.scenario,
            )
            if not self.entry_precheck["accepted"]:
                raise RuntimeError("main_menu_entry_precheck_rejected:" + self.entry_precheck["reason"])
        return self.tap(
            self.coords.point("main_menu", "training"), action_id="main_menu.training",
            coordinate="main_menu.training", source=before_path, state="main_menu", allow_direct=self.native,
        )

    def observe(self, result):
        return self.hooks._observation_precheck_result(result, scenario=self.scenario)

    def record_check(self, result, *, timing=True):
        evidence = getattr(result, "evidence", {})
        if evidence.get("observation_warning") == "failure_rate_region":
            self.warning_tabs.add(result.selected_tab)
        if timing and isinstance(evidence.get("capture_timing"), dict):
            self.timings.append(evidence["capture_timing"])

    def wait_stable(self, path, verify, allowed, *, delay=None, **options):
        self.gain_reader, self.participant_reader = self.hooks._stable_capture_readers(
            self.scenario, self.gain_reader, self.participant_reader,
        )
        return self.hooks._wait_for_stable_capture(
            adb=self.adb, final_path=path, verify=lambda path: self.observe(verify(path)),
            sleep_seconds=self.args.settle_seconds if delay is None else delay,
            allowed_selected=allowed, max_attempts=self.hooks.FORMAL_STABLE_CAPTURE_MAX_ATTEMPTS,
            gain_stability_roi=self.gain_roi, gain_reader=self.gain_reader, participant_reader=self.participant_reader,
            capture_image=self.stream.screenshot if self.stream is not None else None, **options,
        )

    def precheck(self, work_root):
        path = work_root / "precheck" / "training_menu.png"
        _io(path.parent).mkdir(parents=True, exist_ok=True)
        self.verifier = self.hooks.DefaultTrainingExecutionVerifier(scenario=self.scenario)
        native_verifier = self.hooks.TrainingMenuPrechecker(scenario="larc") if self.native else None
        allowed = set(self.hooks.TRAINING_TYPES)
        try:
            if self.native:
                path, result = self.hooks._wait_for_native_capture(
                    frame_stream=self.stream, final_path=path,
                    verify=lambda p: self.observe(native_verifier.check(p)), allowed_selected=allowed | {"ss"},
                    gain_reader=None, participant_reader=None, reject_conflicting_accepted_selected=True,
                )
            else:
                path, result = self.wait_stable(
                    path, self.verifier.precheck, allowed | ({"ss"} if self.scenario == "larc" else set()),
                    reject_conflicting_accepted_selected=True,
                    tolerate_conflicting_trailing_selected=None if self.scenario == "larc" else allowed,
                )
        except RuntimeError as exc:
            if str(exc).startswith(("precheck_unstable_selected_tab:", "precheck_conflicting_selected_tab:",
                                    "precheck_gain_display_unstable:", "precheck_charge_preview_not_ready:")):
                raise RuntimeError(str(exc)) from exc
            raise RuntimeError(f"precheck_rejected:{exc}") from exc
        if not getattr(result, "accepted", False):
            raise RuntimeError(f"precheck_rejected:{getattr(result, 'reason', 'unknown')}")
        self.record_check(result)
        selected = getattr(result, "selected_tab", None)
        if selected not in allowed and not (self.scenario == "larc" and selected == "ss"):
            raise RuntimeError(f"precheck_selected_tab_unknown:{selected}")
        return path, str(selected)

    def record_entry(self, path, entry_source):
        if self.session is None:
            return
        if self.args.start_screen == "main-menu":
            self.hooks._transition_postcheck(
                self.session, session_path=self.session_path, source_path=path, action_id="main_menu.training",
                coordinate_name="main_menu.training", source_sha=entry_source, events=self.events,
            )
        else:
            source_sha = self.hooks._transition_source(path)
            self.session.observe("training_menu", source_sha256=source_sha)
            self.session.save(self.session_path)
            self.events.append({
                "phase": "observe", "observed_state": "training_menu", "action_id": None, "coordinate_name": None,
                "source_path": str(path.resolve()), "source_sha256": source_sha, "tap_succeeded": False,
            })

    def capture_tab(self, tab, source, raw_dir, refresh):
        section = "larc_training_menu" if self.scenario == "larc" else "training_menu"
        action_id = f"capture.training_tab.{tab}"
        coordinate = f"{section}.{tab}"
        source_sha = self.tap(
            self.coords.point(section, tab), action_id=action_id, coordinate=coordinate,
            source=source, state="training_menu", allow_direct=True,
        )
        path = raw_dir / f"{tab}.png"
        try:
            if self.native and not refresh:
                path, result = self.hooks._wait_for_native_capture(
                    frame_stream=self.stream, final_path=path, verify=None, allowed_selected={tab},
                    gain_reader=self.gain_reader, participant_reader=self.participant_reader,
                )
            else:
                path, result = self.wait_stable(path, lambda p: self.verifier.verify_target_tab(tab, p), {tab})
        except RuntimeError as exc:
            raise RuntimeError(f"tab_verification_rejected:{tab}:{exc}") from exc
        if not getattr(result, "accepted", False):
            raise RuntimeError(f"tab_verification_rejected:{tab}:{getattr(result, 'reason', 'unknown')}")
        self.record_check(result)
        if self.session is not None:
            self.hooks._transition_postcheck(
                self.session, session_path=self.session_path, source_path=path, action_id=action_id,
                coordinate_name=coordinate, source_sha=source_sha, events=self.events,
            )
        return path

    def capture_tabs(self, work_root, raw_dir, source_images, stream, entry_source):
        self.stream = stream
        path, selected = self.precheck(work_root)
        self.record_entry(path, entry_source)
        refresh = set(self.args.refresh_tabs or [])
        refreshed = set()
        if selected in refresh:
            # A second tap on the selected training would consume it.
            path, result = self.wait_stable(
                raw_dir / f"{selected}.png", lambda p: self.verifier.verify_target_tab(selected, p), {selected},
                delay=max(.2, self.args.settle_seconds),
            )
            if not result.accepted:
                raise RuntimeError("candidate_refresh_current_tab_not_stable")
            self.record_check(result, timing=False)
            source_images[selected] = path
            refreshed.add(selected)
        elif selected in self.hooks.TRAINING_TYPES and not refresh:
            source_images[selected] = path
            self.hooks._publish_initial_precheck_attempts(precheck_path=path, raw_dir=raw_dir, selected_tab=selected)
        for tab in self.hooks.TRAINING_TYPES:
            if refresh and (tab not in refresh or tab in refreshed):
                continue
            if tab not in source_images or tab in refresh:
                path = self.capture_tab(tab, path, raw_dir, refresh)
                source_images[tab] = path
                refreshed.add(tab)
        return refreshed
