"""Read-only game navigation: information, bounded scroll, close, same tab.

No training/SS confirmation or Android BACK action exists in this executor.
The existing route session and formal frame-safety gate retain authority.
"""
from dataclasses import asdict, replace
import hashlib
from pathlib import Path
import json
import re
import time

import cv2
import numpy as np

from core.auto_trainer.frame_safety import FrameSafetyAnalyzer, FormalActionSafetyGate
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.larc_ss_information import LarcSSInformationReader, _runs
from core.training_menu_precheck import TrainingMenuPrechecker
from core.execution_frames import tap_without_settle
from core.auto_trainer.larc_ss_information_probe_parts.recognition import (
    _read_locked_ss_slot, _read_overseas_ss_unavailable, _training_hud_comparison,
    verify_information_close as _verify_information_close,
)


PROBE_CONFIRM_TOKEN = "CAPTURE_LARC_SS_INFORMATION"
MAX_SCROLLS = 6
ASSETS = Path(__file__).resolve().parents[2] / "assets/larc_support"


def _navigation_template(kind):
    """Decode the existing tiny control assets without Windows narrow paths."""
    path = ASSETS / f"ss_information_{kind}.png"
    try:
        raw = path.read_bytes()
        template = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    except (OSError, cv2.error) as error:
        raise ValueError("information_template_unavailable") from error
    if template is None:
        raise ValueError("information_template_unavailable")
    return template


def _close_only_navigation(image, *, reader=None):
    return _verify_information_close(image, reader, _navigation_template)


def _same_training_hud(before, after):
    return _training_hud_comparison(before, after)["same"]


def read_navigation(image, *, reader=None):
    reader = reader or LarcSSInformationReader()
    info = reader.read(image)
    result = {"page_verified": info["page_verified"], "open": None, "close": None,
              "scroll": None, "information": info, "ss_locked": None,
              "ss_overseas_unavailable": None}
    h, w = image.shape[:2]
    if not 0.55 <= w / h <= 0.575:
        return result
    canonical = cv2.resize(image, (720, 1280), interpolation=cv2.INTER_AREA)
    grey = cv2.cvtColor(canonical, cv2.COLOR_BGR2GRAY)
    kind = "close" if info["page_verified"] else "open"
    roi = (215, 1138, 510, 1234) if kind == "close" else (10, 295, 185, 389)
    template = _navigation_template(kind)
    x1, y1, x2, y2 = roi
    scores = cv2.matchTemplate(grey[y1:y2, x1:x2], template, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(scores)
    if score >= 0.85:
        result[kind] = [round((x1 + loc[0] + template.shape[1]/2)*w/720),
                        round((y1 + loc[1] + template.shape[0]/2)*h/1280)]
    if not info["page_verified"] and result["open"] is None:
        result["ss_locked"] = _read_locked_ss_slot(canonical, w, h)
        if result["ss_locked"] is None:
            result["ss_overseas_unavailable"] = _read_overseas_ss_unavailable(canonical, w, h)
    if info["page_verified"]:
        hsv = cv2.cvtColor(canonical, cv2.COLOR_BGR2HSV)
        # The grey thumb is inside a fixed narrow track, not a person/card edge.
        candidates = []
        for x in range(690, 699):
            stripe = hsv[160:1110, x]
            for start, end in _runs((stripe[:, 1] < 50) & (stripe[:, 2] > 65) & (stripe[:, 2] < 190)):
                if 150 <= end-start <= 750:
                    candidates.append((start, end))
        if len(candidates) >= 3:
            start, end = np.median(candidates, axis=0).astype(int).tolist()
            agreeing = sum(abs(a-start) <= 4 and abs(b-end) <= 4 for a,b in candidates)
            if agreeing >= 3:
                result["scroll"] = {"at_top": start <= 12, "at_bottom": end >= 930,
                                    "thumb": [start+160, end+160]}
    return result


class LarcSSInformationProbe:
    def __init__(self, *, adb, safety_analyzer=None, sleep_fn=time.sleep):
        self.adb = adb
        self.safety = safety_analyzer or FrameSafetyAnalyzer()
        self.gate = FormalActionSafetyGate()
        self.sleep = sleep_fn
        self.reader = LarcSSInformationReader()
        self.prechecker = TrainingMenuPrechecker(scenario="larc")

    def run(self, *, run_session_id, turn_index, roster, roster_path,
            transition_session_path, output_dir, execute, confirm_token):
        report = {"schema_version": "larc_ss_information_probe.v1", "status": "stopped",
                  "run_session_id": run_session_id, "turn_index": turn_index,
                  "stage": "entry",
                  "returned_to_training": False, "turn_consumed": None,
                  "turn_consuming_action_executed": False,
                  "steps": [], "observations": [], "decision_safe": False}
        if not execute or confirm_token != PROBE_CONFIRM_TOKEN:
            return dict(report, reason="execution_gate_required")
        route = RouteTransitionSession.load(transition_session_path, expected_run_session_id=run_session_id)
        roster._check_source({"run_session_id": run_session_id, "turn_index": turn_index})
        root = Path(output_dir)
        root.mkdir(parents=True, exist_ok=False)  # Never overwrite earlier evidence.
        scan = _InformationScan(self, report, root, route, transition_session_path)
        return scan.execute(roster, roster_path)


class _InformationScan:
    """Capture evidence, route state and cleanup flags for a single run."""

    def __init__(self, probe, report, root, route, route_save_path):
        self.probe = probe
        self.report = report
        self.root = root
        self.route = route
        self.route_save_path = route_save_path
        self.run_session_id = report["run_session_id"]
        self.turn_index = report["turn_index"]
        self.sequence = 0
        self.safety_cache = {}
        self.before = self.initial = None
        self.close_attempted = self.close_confirmed = False
        self.timings = dict.fromkeys((
            "capture_seconds", "information_read_seconds", "safety_text_seconds",
            "input_seconds", "wait_seconds",
        ), 0.0)
        report["timings"] = self.timings
        report["navigation_recoveries"] = []

    def wait(self, seconds):
        started = time.monotonic()
        self.probe.sleep(seconds)
        self.timings['wait_seconds']+=time.monotonic()-started

    def safety_packet(self, path, image, nav=None, *, close_only_text=None):
        report = self.report
        started=time.monotonic()
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        if close_only_text is not None:
            digest += ':verified_information_close_only'
        if digest in self.safety_cache:
            report['safety_cache_hits']=report.get('safety_cache_hits',0)+1
            return self.safety_cache[digest]
        from core.auto_trainer.larc_preview_text import default_local_reader
        from core.auto_trainer.larc_ss_information_text import information_text
        text=(close_only_text or information_text(image,nav or {})) if default_local_reader(self.probe.safety) else None
        packet=self.probe.safety.analyze(path, supplied_text=text) if text else self.probe.safety.analyze(path)
        if text:packet=replace(packet,text_source='larc_ss_information_regions')
        self.safety_cache[digest]=packet
        self.timings['safety_text_seconds']+=time.monotonic()-started
        return packet

    def capture_frame(self):
        report = self.report
        # An unsuccessful new capture does not own the preceding frame.
        report["last_source"]=None
        path = self.root / f"frame_{self.sequence:02d}.png"
        self.sequence += 1
        started=time.monotonic()
        captured=self.probe.adb.screenshot(str(path))
        if captured is None or not path.is_file():
            raise ValueError("capture_failed")
        image = captured if isinstance(captured,np.ndarray) else cv2.imdecode(
            np.frombuffer(path.read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
        self.timings['capture_seconds']+=time.monotonic()-started
        if image is None or (image.shape[1], image.shape[0]) not in {(720,1280), (1440,2560)}:
            raise ValueError("unsupported_capture")
        report["last_source"]={"run_session_id":self.run_session_id,"turn_index":self.turn_index,
            "path":str(path.resolve()),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
        return path, image

    def capture(self):
        report = self.report
        path,image = self.capture_frame()
        started=time.monotonic()
        try:
            nav=read_navigation(image, reader=self.probe.reader)
        except (ValueError,OSError,RuntimeError,cv2.error) as read_error:
            # Reward rows are optional, but the current title and exact
            # free Close control must still be recognized independently.
            close_only=_close_only_navigation(image)
            if close_only is None:
                raise
            report.setdefault("read_failures",[]).append({
                "reason":str(read_error),"source":dict(report["last_source"]),
                "verification_scope":"current_frame_title_and_close_only"})
            nav={**close_only,"open":None,"scroll":None,"ss_locked":None,
                "information":{"page_verified":True,"status":"abstained",
                    "reason":"reward_rows_unavailable","members":[],"decision_safe":False}}
        self.timings['information_read_seconds']+=time.monotonic()-started
        return path, image, nav

    def source(self, path):
        return {"run_session_id": self.run_session_id, "turn_index": self.turn_index,
                "absolute_path": str(path.resolve())}

    def observe_route(self, state, path, *, resync=False):
        # Reuse the established provenance hash, required by the route gate.
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        try:
            self.route.observe(state, source_sha256=sha, resync=resync)
        finally:
            self.route.save(self.route_save_path)
        return sha

    def act(self, kind, point, path, state, next_state, image, nav=None, *, close_only_text=None, cleanup=False):
        report = self.report
        report["stage"]=kind
        action_id = f"larc_ss_information.{kind}"
        decision = {"action": "swipe" if kind.startswith("scroll") else "tap",
                    "reason": action_id, "route_state": state}
        if decision["action"] == "tap":
            decision["tap"] = {"coordinate_name": action_id, "x": point[0], "y": point[1], "scaled": False}
        else:
            w,h = image.shape[1],image.shape[0]
            y1,y2 = (950,410) if kind == "scroll_down" else (410,950)
            point = [round(580*w/720),round(y1*h/1280),round(580*w/720),round(y2*h/1280)]
            decision["gesture"] = {"coordinate_name": action_id, "points": point, "duration_ms": 450}
        packet = self.safety_packet(path,image,nav,close_only_text=close_only_text)
        verdict = self.probe.gate.evaluate(packet, decision)
        step = {"source": self.source(path), "source_sha256": packet.source_image_sha256,
                "decision": decision, "safety_verdict": verdict.to_dict(), "input_performed": False}
        report["steps"].append(step)
        step['text_source']=packet.text_source
        if not verdict.allowed:
            raise ValueError(verdict.reason)
        sha = self.observe_route(state, path, resync=cleanup)
        if sha != packet.source_image_sha256:
            raise ValueError("action_source_changed")
        started=time.monotonic()
        if decision["action"] == "tap":
            if kind == "close":
                self.close_attempted = True
            if cleanup:
                from core.auto_trainer.runtime_control import input_guard
                with input_guard(self.probe.adb):
                    ok = tap_without_settle(self.probe.adb,*point,scaled=False)
            else:
                ok = tap_without_settle(self.probe.adb,*point,scaled=False)
        else:
            ok = self.probe.adb.swipe(*point, duration_ms=450, scaled=False)
        self.timings['input_seconds']+=time.monotonic()-started
        if ok is not True:
            step['input_error']='input_not_confirmed'
            if kind.startswith('scroll') and len(report['navigation_recoveries'])<1:
                # A swipe may have happened even when its transport failed.
                # Observe the current information page before choosing a new
                # direction; never replay training/SS/resource confirmation.
                fresh_path,fresh_image,fresh_nav=self.capture()
                fresh_packet=self.safety_packet(fresh_path,fresh_image,fresh_nav)
                if (fresh_nav['page_verified'] and fresh_nav['close'] is not None
                        and fresh_packet.text_status=='ok' and not fresh_packet.dangerous):
                    self.observe_route('larc_ss_information',fresh_path,resync=True)
                    recovery={'reason':'scroll_reobserved_after_unconfirmed_input','step':len(report['steps']),
                              'source':self.source(fresh_path),'input_replayed':False}
                    report['navigation_recoveries'].append(recovery)
                    step['reobserved']=True
                    return fresh_path,fresh_image,fresh_nav
            raise ValueError("input_not_confirmed")
        step["input_performed"] = True
        if kind == "close":
            self.close_confirmed = True
        self.route.commit_action(action_id, expected_next_states=(next_state,), source_sha256=sha)
        self.route.save(self.route_save_path)
        # adb.swipe already settles for SWIPE_DELAY. Do not add a second
        # fixed delay; tap transitions retain their observed readiness wait.
        if decision['action']=='tap':self.wait(0.15)

    def wait_for_training_return(self, path, image, *, close_recovery=True):
        report = self.report
        started=time.monotonic()
        returned=self.probe.prechecker.check(path,expected_tab=self.before.selected_tab)
        comparison=_training_hud_comparison(self.initial,image) if returned.accepted and self.initial is not None else None
        reads=1
        for _ in range(20):
            if ((returned.accepted and (self.initial is None or comparison["same"]))
                    or (comparison is not None and comparison["conflict_fields"])
                    or time.monotonic()-started>=4.):
                break
            # A structurally ready tab can still be fading its number row.
            # Read only; neither the successful nor uncertain Close is sent
            # again. A confidently changed number retains the old stop.
            self.wait(.15)
            path,image=self.capture_frame()
            reads+=1
            returned=self.probe.prechecker.check(path,expected_tab=self.before.selected_tab)
            comparison=_training_hud_comparison(self.initial,image) if returned.accepted and self.initial is not None else None
        readiness={"reads":reads,"seconds":round(time.monotonic()-started,3)}
        if not returned.accepted and self.close_confirmed and close_recovery:
            # A confirmed transport tap can land during the final scroll
            # animation and leave this free information card open. After
            # the normal return wait, verify the current title and exact
            # Close again before one bounded retry. An uncertain input,
            # another page or a changed HUD never enters this branch.
            navigation=_close_only_navigation(image)
            if navigation is not None:
                recovery={"reason":"confirmed_close_left_information_open",
                    "source":self.source(path),"source_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                    "previous_close_input_confirmed":True,"retry_limit":1}
                report.setdefault("close_recoveries",[]).append(recovery)
                self.act("close",navigation["close"],path,"larc_ss_information","training_menu",
                    image,close_only_text=navigation["verified_text"],cleanup=True)
                report["stage"]="return"
                path,image=self.capture_frame()
                path,image,returned,comparison,retry_ready=self.wait_for_training_return(
                    path,image,close_recovery=False)
                recovery["return_readiness"]=retry_ready
                readiness["reads"]+=retry_ready["reads"]
                readiness["seconds"]=round(time.monotonic()-started,3)
                readiness["confirmed_close_retry"]=True
        return path,image,returned,comparison,readiness

    def return_after_read_failure(self):
        report = self.report
        from core.auto_trainer.runtime_control import device_control, current, RunStopped
        control = device_control(self.probe.adb) or current()
        if control is not None and control.stopping:
            raise RunStopped()
        report["stage"]="cleanup"
        path,image = self.capture_frame()  # No reward-row reader for cleanup.
        returned = self.probe.prechecker.check(path,expected_tab=self.before.selected_tab)
        cleanup_report = report["failure_cleanup"]
        if not returned.accepted:
            navigation = _close_only_navigation(image)
            if navigation is None:
                raise ValueError("information_cleanup_page_unverified")
            if self.close_attempted:
                # An uncertain close is not replayed. The fresh training
                # check above may confirm it; otherwise retain the stop.
                raise ValueError("information_cleanup_close_already_attempted")
            self.act("close",navigation["close"],path,"larc_ss_information","training_menu",
                image,close_only_text=navigation["verified_text"],cleanup=True)
            cleanup_report["close_input_performed"] = True
            path,image = self.capture_frame()
        report["stage"]="return"
        path,image,returned,comparison,readiness=self.wait_for_training_return(path,image)
        cleanup_report["return_readiness"]=readiness
        cleanup_report["return_precheck"] = asdict(returned)
        if not returned.accepted:
            raise ValueError("return_training_unverified")
        same_hud = comparison["same"]
        report["hud_comparison"]=comparison
        cleanup_report["same_training_hud"] = same_hud
        if not same_hud:
            raise ValueError("training_hud_changed")
        self.observe_route("training_menu",path,resync=True)
        report.update(returned_to_training=True,turn_consumed=False,same_training_hud=True)
        report["return_source"]=dict(report["last_source"])
        cleanup_report.update(status="returned_to_training",source=self.source(path),
            information_scan_completed=False)

    def execute(self, roster, roster_path):
        report = self.report
        try:
            self.scan(roster)
        except (ValueError, OSError, RuntimeError, cv2.error) as exc:
            report["reason"] = str(exc)
            report["failure_source"]=(dict(report["last_source"])
                if report.get("last_source") else None)
            report["failure_stage"]=report["stage"]
            if self.initial is not None and self.before is not None and not report["returned_to_training"]:
                report["failure_cleanup"] = {"status":"not_returned",
                    "original_reason":str(exc),"close_input_performed":False}
                try:
                    self.return_after_read_failure()
                except (ValueError,OSError,RuntimeError) as cleanup_error:
                    report["failure_cleanup"]["reason"] = str(cleanup_error)
            # Keep the original failure/status. Only the existing caller may
            # downgrade optional initialization after a verified safe return.

        finally:
            roster.save(roster_path)
            (self.root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    def scan(self, roster):
        report = self.report
        if not self.probe.adb.connect():
            raise ValueError("adb_connect_failed")
        path, image, nav = self.capture()
        self.before = self.probe.prechecker.check(path)
        entry_started=time.monotonic()
        entry_reads=1
        for _ in range(20):
            if nav["page_verified"] or time.monotonic() - entry_started >= 4.0:
                break
            if self.before.accepted and self.before.selected_tab != "ss" and (
                nav["open"] is not None or nav["ss_locked"] is not None
                or nav.get("ss_overseas_unavailable") is not None
            ):
                break
            self.wait(.15)
            path,image,nav=self.capture()
            entry_reads+=1
            self.before=self.probe.prechecker.check(path)
        report["entry_readiness"]={"reads":entry_reads,
            "seconds":round(time.monotonic()-entry_started,3)}
        report["entry_precheck"] = asdict(self.before)
        if nav["page_verified"] and nav["close"] is not None:
            # A prior interrupted scan (or manual opening) can leave this
            # free information card visible. Closing it needs no old HUD.
            # Keep the main route and any unresolved consuming action
            # intact; the caller must collect fresh training state next.
            navigation=_close_only_navigation(image)
            if navigation is None:
                raise ValueError("information_cleanup_page_unverified")
            report["recovered_existing_information"]=True
            self.route=RouteTransitionSession.new(self.run_session_id)
            self.route_save_path=self.root/"close_only_navigation.json"
            self.act("close",navigation["close"],path,"larc_ss_information","training_menu",
                image,close_only_text=navigation["verified_text"],cleanup=True)
            report["stage"]="return"
            path,image=self.capture_frame()
            path,image,returned,comparison,readiness=self.wait_for_training_return(path,image)
            report["return_readiness"]=readiness
            report["return_precheck"]=asdict(returned)
            if not returned.accepted:
                raise ValueError("return_training_unverified")
            self.observe_route("training_menu",path)
            report.update(status="partial",reason="existing_information_closed",
                returned_to_training=True,turn_consumed=False,
                fresh_training_capture_required=True,main_transition_session_preserved=True)
            report["return_source"]=dict(report["last_source"])
            return
        if not self.before.accepted or self.before.selected_tab == "ss":
            raise ValueError("information_entry_unverified")
        if nav["open"] is None and nav["ss_locked"] is not None:
            sha = self.observe_route("training_menu", path)
            report.update(status="completed", reason="ss_not_unlocked",
                          returned_to_training=True, turn_consumed=False,
                          ss_availability={"status": "locked", "source": dict(self.source(path), sha256=sha),
                                           "evidence": nav["ss_locked"]})
            # No navigation occurred. Do not cache an information scan:
            # a later unlocked frame must still be collected normally.
            return
        if nav["open"] is None and nav.get("ss_overseas_unavailable") is not None:
            sha = self.observe_route("training_menu", path)
            report.update(
                status="optional_unavailable",
                reason="overseas_expedition_no_ss_information",
                returned_to_training=True,
                turn_consumed=False,
                turn_consuming_action_executed=False,
                ss_availability={
                    "status": "overseas_unavailable",
                    "source": dict(self.source(path), sha256=sha),
                    "evidence": nav["ss_overseas_unavailable"],
                },
            )
            return
        if nav["open"] is None:
            raise ValueError("information_entry_unverified")
        self.initial = image.copy()
        report["entry_source"]=dict(report["last_source"])
        self.act("open", nav["open"], path, "training_menu", "larc_ss_information", image,nav)
        path, image, nav = self.capture()
        open_frames=[(path,image.copy())]
        open_started=time.monotonic()
        for _ in range(20):
            if (nav["page_verified"] or time.monotonic()-open_started>=4.
                    or (len(open_frames)>=3
                        and self.probe.prechecker.check(path,expected_tab=self.before.selected_tab).accepted)):
                break
            self.wait(.2)
            path,image,nav=self.capture()
            open_frames.append((path,image.copy()))
        report["open_readiness"]={"reads":len(open_frames),
            "seconds":round(time.monotonic()-open_started,3)}
        if not nav["page_verified"] and self.probe.prechecker.check(path,expected_tab=self.before.selected_tab).accepted:
            report["hud_comparison"]=_training_hud_comparison(self.initial,image)
            report["same_training_hud"]=report["hud_comparison"]["same"]
            if not report["same_training_hud"]:
                raise ValueError("training_hud_changed")
            if len(open_frames)>=3 and all(np.array_equal(open_frames[-1][1],item[1]) for item in open_frames[-3:]):
                report['freeze_frames']=[str(item[0]) for item in open_frames[-3:]]
                raise ValueError('information_open_frozen')
            self.observe_route("training_menu",path,resync=True)
            report.update(status="partial",reason="information_open_deferred",
                          returned_to_training=True,turn_consumed=False)
            report["return_source"]=dict(report["last_source"])
            return
        self.collect(roster, path, image, nav)

    def collect(self, roster, path, image, nav):
        report = self.report
        reached_top = False
        reached_bottom = False
        up_count = down_count = 0
        report["stage"]="collect"
        while nav["page_verified"] and nav["close"] is not None:
            frame_sha = self.observe_route("larc_ss_information", path)
            scroll = nav["scroll"]
            reached_top = reached_top or bool(scroll and scroll["at_top"])
            if reached_top and nav["information"]["status"] == "accepted":
                report["observations"].append({"source": dict(self.source(path), sha256=frame_sha),
                                               "result": nav["information"]})
            if scroll is None:
                break
            if not reached_top:
                if up_count >= 3:
                    break
                kind = "scroll_up"
                up_count += 1
            elif scroll["at_bottom"]:
                reached_bottom = True
                break
            else:
                if down_count >= MAX_SCROLLS:
                    break
                kind = "scroll_down"
                down_count += 1
            recovered=self.act(kind, None, path, "larc_ss_information", "larc_ss_information", image,nav)
            path, image, nav = recovered or self.capture()
        if not nav["page_verified"] or nav["close"] is None:
            raise ValueError("information_page_lost")
        self.act("close", nav["close"], path, "larc_ss_information", "training_menu", image,nav,
            close_only_text=nav.get("verified_text"))
        report["stage"]="return"
        path,image=self.capture_frame()
        path,image,returned,comparison,readiness=self.wait_for_training_return(path,image)
        report['return_readiness']=readiness
        report["return_precheck"] = asdict(returned)
        if not returned.accepted:
            raise ValueError("return_training_unverified")
        self.observe_route("training_menu", path)
        report["returned_to_training"] = True
        # Compare each numeric/date field, not a whole-header mean: one
        # changed countdown digit would be diluted by the white background.
        report["hud_comparison"]=comparison
        report["same_training_hud"] = comparison["same"]
        if not report["same_training_hud"]:
            raise ValueError("training_hud_changed")
        report["turn_consumed"] = False
        report["return_source"]=dict(report["last_source"])
        # Keep uncommitted observations in the report if return verification
        # fails; never associate their rewards with an unverified turn.
        for item in report["observations"]:
            frame = cv2.imdecode(np.frombuffer(
                Path(item["source"]["absolute_path"]).read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
            item["result"] = roster.observe_information(frame, item["result"], source=item["source"])
        complete = reached_top and reached_bottom and bool(report["observations"])
        if complete:
            roster.mark_information_scan_complete(source=self.source(path))
        report.update(status="completed" if complete else "partial",
                      reason="returned_after_collection" if complete else "scroll_coverage_incomplete")
