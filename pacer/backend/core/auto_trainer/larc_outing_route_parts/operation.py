"""Frame capture, session persistence, and verified taps for one outing."""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class OutingOperation:
    """State owned by one invocation, including its durable route and outing sessions."""

    hooks: object
    router: object
    run_id: str
    turn: int
    root: Path
    frames: object
    route: object
    transition_path: Path
    candidate: dict | None
    report: dict
    session: object
    session_path: Path
    pending_at_start: bool
    sequence: int = 0
    menu: dict | None = None
    chooser_frame: tuple | None = None

    def capture(self):
        self.report["last_source"] = None
        if self.router.control is not None:
            self.router.control.reach("before_capture")
        path = self.root / f"frame_{self.sequence:02d}.png"
        self.sequence += 1
        image = self.frames.screenshot(str(path))
        if image is None or not path.is_file():
            raise ValueError("mei_outing_capture_failed")
        source = {"run_session_id": self.run_id, "turn_index": self.turn, "path": str(path.resolve()),
                  "sha256": self.hooks.hashlib.sha256(path.read_bytes()).hexdigest()}
        self.report["last_source"] = source
        if image is None or (image.shape[1], image.shape[0]) not in {(720, 1280), (1440, 2560)}:
            raise ValueError("mei_outing_capture_size")
        return path, image, source

    def observe(self, screen, source, *, resync=False):
        try:
            self.route.observe(screen, source_sha256=source["sha256"], resync=resync)
        finally:
            self.route.save(self.transition_path)

    def handoff_event(self, stage, image, source):
        # Inspection has not selected an outing. A new character event
        # belongs to the normal event owner, never to this chooser reader.
        if self.candidate is not None or self.session.data["pending"] is not None:
            return False
        from scripts.larc_transition_probe import actionable_surface
        if actionable_surface(image) != "event_choice":
            return False
        if stage == "before_open" and self.route.current_state == "main_menu" and not self.route.expected_next_states:
            self.route.commit_action("wait:mei_outing_event", expected_next_states=("event_choice",),
                                source_sha256=self.route.observation_sha256)
        self.observe("event_choice", source)
        self.report.update(reason="mei_outing_event_handoff", page_handoff="event_choice",
                      handoff_stage=stage, handoff_source=source)
        return True

    def tap(self, action_id, point, screen, successors, path, source, *, reserve=False, consume=False, resync=False, supplied_text=None):
        if point is None:
            raise ValueError("mei_outing_control_unverified")
        decision = {"action": "tap", "reason": action_id, "route_state": screen,
                    "tap": {"coordinate_name": action_id, "x": point[0], "y": point[1], "scaled": False}}
        safety = self.router.safety.analyze(path, supplied_text=supplied_text) if supplied_text is not None else self.router.safety.analyze(path)
        verdict = self.router.gate.evaluate(safety, decision)
        step = {"source": source, "decision": decision, "safety": verdict.to_dict(), "tap_performed": False}
        self.report["steps"].append(step)
        if not verdict.allowed or safety.source_image_sha256 != source["sha256"]:
            raise ValueError("mei_outing_safety:" + verdict.reason)
        if not self.hooks.verified_source(source, run_id=self.run_id, turn=self.turn):
            raise ValueError("mei_outing_source_changed")
        if self.router.control is not None:
            self.router.control.reach("before_tap")
        self.observe(screen, source, resync=resync)
        if reserve:
            self.report["selection_reserved"] = True
            self.session.reserve(self.candidate["completed"] + 1, source, menu_snapshot=self.menu)
            self.session.save(self.session_path)  # Reserve before the possibly consuming input.
        step["input_attempted"] = True
        ok = self.frames.tap(*point, scaled=False)
        if consume:
            receipt = self.session.record_tap(ok is True)
            if receipt is not None:
                self.report.update(performed=True, tap_performed=True, turn_consumed=True,
                    reason="executed_mei_outing", target=f"satake_mei:{receipt['stage']}",
                    outing_receipt=receipt, required_event_choice="top" if receipt["stage"] == 3 else None)
            self.session.save(self.session_path)
        if ok is not True:
            raise ValueError("mei_outing_input_unconfirmed")
        step["tap_performed"] = True
        self.report["tap_plan"].append(decision["tap"])
        self.route.commit_action(action_id, expected_next_states=successors, source_sha256=source["sha256"])
        self.route.save(self.transition_path)
        if getattr(self.router.adb, "supports_in_memory_capture", False) is True and action_id != "mei_outing.close_ss_info":
            if not consume:
                from core.auto_trainer.larc_control_wait import wait_outing_controls
                self.frames.pending_frame = wait_outing_controls(self.router.adb, self.frames.last_frame,
                    home="main_menu" in successors, confirm=action_id == "mei_outing.select", sleep=self.router.sleep,
                    event_handoff=action_id == "mei_outing.open" and self.candidate is None and self.session.data["pending"] is None)
        else:
            self.router.sleep(.35)

    def read_menu(self, path, *, badge_recheck=False):
        context = self.router.menu_reader(path, path.with_suffix(".state.json"), turn_index=self.turn, scenario="larc")
        state = context.get("state_context") if isinstance(context, dict) else None
        if isinstance(state, dict) and context.get("valid_for_training") is True:
            period = state.get("scenario_state", {}).get("larc_period", {})
            if period.get("status") == "unverified" and period.get("reason") == "anchor_date_unverified":
                # The wide calendar crop can append a low-confidence extra
                # glyph after the short pre-debut label. Read its existing
                # tight ROI; never fill the date from the earlier snapshot.
                from core.auto_trainer.main_menu_state_provider import _CALENDAR_REGION_READER
                image = self.hooks.cv2.imread(str(path))
                if image is not None and image.shape[:2] == (1280, 720):
                    text, confidence = _CALENDAR_REGION_READER.read_line(image[36:72, 155:280])
                    if "".join(str(text).split()) == "初级出道前" and confidence >= .95:
                        state["scenario_state"]["larc_period"] = {
                            "status": "verified", "value": {"pre_debut": True, "stage": "junior", "year_index": 1},
                            "source_frame_sha256": self.hooks.hashlib.sha256(path.read_bytes()).hexdigest()}
                        self.report.setdefault("date_rechecks", []).append({"path": str(path),
                            "text": text, "confidence": confidence, "roi": [155, 36, 280, 72]})
        if not isinstance(state, dict) or context.get("valid_for_training") is not True:
            raise ValueError("mei_outing_main_menu_unverified_or_overseas")
        period = state.get("scenario_state", {}).get("larc_period")
        if not self.hooks.domestic_period(period):
            if badge_recheck and isinstance(period, dict) and period.get("status") == "verified":
                raise ValueError("mei_outing_main_menu_changed")
            raise ValueError("mei_outing_main_menu_unverified_or_overseas")
        return self.hooks.menu_identity(state)

    def read_nav(self, image):
        nav = self.router.reader.read(image)
        if not isinstance(nav, dict) or nav.get('screen') != 'main_menu':
            raise ValueError('mei_outing_main_menu_unverified')
        return nav

    def recollect(self, reason, menu, path, source, *, unavailable=False):
        opened=any(s.get('decision',{}).get('reason')=='mei_outing.open' for s in self.report['steps'])
        if (not self.hooks.menu_recollection_allowed(self.report,self.session,pending_at_start=self.pending_at_start,
                friend_navigation=opened)
                or self.hooks.MeiOutingSession.load(self.session_path,self.run_id).data != self.session.data):
            raise ValueError('mei_outing_replan_input_unverified')
        return self.handoff_menu(reason, menu, path, source, unavailable=unavailable)

    def handoff_menu(self, reason, menu, path, source, *, unavailable=False):
        self.observe('main_menu', source)
        self.report.update(reason=reason, execution_reason=reason, optional_outing_replan=True,
            candidate_unavailable=unavailable, returned_main_menu_confirmed=True,
            returned_main_menu_identity=menu, stage='main_menu_recollect',
            menu_recollect_required=True, returned_main_menu_path=str(path),
            returned_source=source, inspection_status='unknown')
        if self.candidate is None:
            self.report.update(is_valid=True,packet=None)
        else:
            self.report['page_handoff']={'phase':'execution_precheck','before_consuming_input':True,
                'consuming_input_attempted':False,'input_attempted':bool(self.report['steps']),
                'surface':'main_menu','source_path':str(path)}
        return self.report
