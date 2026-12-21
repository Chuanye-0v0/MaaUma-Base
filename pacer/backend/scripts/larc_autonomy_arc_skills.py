"""Target-aware pre-Arc learning using the existing isolated D1 skill owner."""
import json
import os
from pathlib import Path
import sys
from time import monotonic
import traceback

import cv2

from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_race_day_context import read_larc_race_day_context
from core.auto_trainer.runtime_control import Reobserve, current
from core.auto_trainer.controlled_process import run_controlled_process
from core.auto_trainer.larc_custom_race_catalog import resolve_configured_running_style
from core.auto_trainer.larc_pages import is_larc_race_day, larc_race_day_controls
from core.auto_trainer.main_menu_state_provider import _CALENDAR_REGION_READER
from core.auto_trainer.safe_advance import SafeAdvancePlanner
from core.skill_acquisition_parser import inspect_skill_acquisition_page, resolve_tesseract_runtime
from scripts.larc_autonomy_support_skills import StartupNavigation
from scripts.larc_d1_prerace_skill_worker import SCROLL_ACTIONS, skill_ocr_environment, unconfirmed_capture_recovery_points
from scripts.larc_skill_completion_frames import success_close_box
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def arc_year(context):
    date = context.get("period", {}).get("value") or {}
    year = date.get("year_index")
    target = {2: "larc_arc_participation", 3: "larc_final_arc_top5"}.get(year)
    return year if (context.get("status") == "verified" and target is not None
                    and context.get("target_id") == target
                    and date.get("month") == 10 and date.get("half") == "first") else None


def legacy_visit_started(ctx, year):
    """A recovered pre-update cart already owns this race, including its return."""
    path = ctx.root / "session/larc_arc_skills.json"
    if not path.is_file():
        return False
    ledger = read(path)
    if ledger.get("run_session_id") != ctx.run_id or ledger.get("device") != ctx.progress["device"]:
        raise ValueError("arc_skill_session_mismatch")
    stage = ledger.get("stages", {}).get(str(year)) or {}
    return bool(stage.get("pending_worker") or stage.get("batches") or stage.get("status") == "complete")


class ArcSkillNavigation(StartupNavigation):
    def open(self, source, folder, *, expected_year=None, expected_race=None):
        # The route owner observed source on a different ADB instance. Only
        # our own fresh frame binds this navigation to the current input epoch.
        control = current()
        if control is not None and self.frames.adb.address != self.ctx.progress["device"]:
            raise ValueError("arc_skill_session_mismatch")
        if expected_year is None and expected_race is None:
            # Compatibility with two-argument callers. The old frame identifies
            # the expected race only; it can never authorize a tap.
            prior = self.safety.analyze(source)
            expected_year = arc_year(read_larc_race_day_context(
                source, source_sha256=prior.source_image_sha256, visible_text=prior.visible_text))
            if expected_year is None:
                raise ValueError("arc_skill_not_race_day")
        for attempt in range(2):
            before = control.inputs if control else None
            source, image = self.capture(folder)
            if image.shape[:2] != (1280, 720):
                raise ValueError("arc_skill_source_unreadable")
            packet = self.safety.analyze(source)
            fresh = read_larc_race_day_context(source, source_sha256=packet.source_image_sha256,
                                               visible_text=packet.visible_text)
            if expected_race is not None:
                from core.auto_trainer.skill_schedule import game_date
                matches=(fresh.get("status")=="verified" and fresh.get("target_id")==expected_race["target_id"]
                    and game_date(fresh["period"]["value"])==game_date(expected_race["period"]["value"]))
            else:
                matches=arc_year(fresh)==expected_year
            if not matches:
                if attempt == 0 and fresh.get("status") == "unverified":
                    self.sleep(.2)
                    continue
                if expected_race is not None:return False
                raise ValueError("arc_skill_not_race_day")
            label, confidence = _CALENDAR_REGION_READER.read_line(image[1080:1130, 60:155])
            if label != "技能" or confidence < .95:
                if attempt == 0:
                    self.sleep(.2)
                    continue
                if expected_race is not None:return False
                raise ValueError("arc_skill_entry_not_found")
            try:
                self.tap(source, (108, 1095), "main_menu", "arc.skills.open", ("skill_acquisition", "loading"))
            except Reobserve:
                # Only the pre-input epoch mismatch may be retried. Never
                # repeat an issued tap or invoke a purchase worker on retry.
                if attempt or control is None or control.inputs != before:
                    raise
                continue
            break
        else:
            raise ValueError("arc_skill_entry_not_found")
        for _ in range(12):
            path, frame = self.capture(folder)
            if inspect_skill_acquisition_page(frame).get("accepted"):
                sha = self.observe(path, "skill_acquisition")
                self.route.commit_action("arc.skills.worker_handoff",
                    expected_next_states=("main_menu", "skill_acquisition", "loading", "modal"), source_sha256=sha)
                self.route.save(self.ctx.route)
                return True
            self.sleep(.2)
        raise ValueError("arc_skill_entry_not_settled")

    def return_race_day(self, folder, *, worker_returned=False):
        """Close/back only; never selects or confirms a skill purchase."""
        closed = False
        backed = worker_returned
        for _ in range(20):
            path, frame = self.capture(folder)
            if larc_race_day_controls(frame):
                packet = self.safety.analyze(path)
                if is_larc_race_day(frame, {"screen_text": {"normalized_text": packet.visible_text}}):
                    self.observe(path, "main_menu", resync=True)
                    return str(path)
            box = success_close_box(frame)
            if box is not None and not closed:
                self.observe(path, "modal", resync=True)
                self.tap(path, ((box[0]+box[2])//2, (box[1]+box[3])//2), "modal",
                    "arc.skills.close_success", ("skill_acquisition", "main_menu", "loading", "modal"))
                closed = True
            elif inspect_skill_acquisition_page(frame).get("accepted") and not backed:
                point = SafeAdvancePlanner._skill_acquisition_back_button(frame) or SafeAdvancePlanner._skill_acquisition_back_control(frame)
                if point is None:
                    raise ValueError("arc_skill_back_control_missing")
                self.observe(path, "skill_acquisition", resync=True)
                self.tap(path, point, "skill_acquisition", "arc.skills.back", ("main_menu", "loading"))
                backed = True
            self.sleep(.2)
        raise ValueError("arc_skill_return_not_settled")


def launch_arc_worker(ctx, output, request):
    catalogs = Path(__file__).resolve().parents[1]/"data/skills/cn_larc_end"
    runtime = resolve_tesseract_runtime()
    env = skill_ocr_environment(os.environ, executable=runtime.executable)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if request.get("capture_backend_override"):
        env["UMA_CUT_CAPTURE_BACKEND"] = str(request["capture_backend_override"])
    out_path = Path(output)
    argv = [sys.executable, "-B", str(Path(__file__).with_name("larc_d1_prerace_skill_worker.py")),
        "--purpose", "prerace", "--year", str(request["year"]), "--d1-root", str(ctx.d1_skill_root),
        "--run-root", str(ctx.root), "--output-dir", str(output),
        "--resolver-catalog", str(catalogs/"cn_skill_resolver_catalog.json"),
        "--planner-catalog", str(catalogs/"cn_skill_planner_catalog.json"),
        "--external-skill-db-path", str(ctx.external_skill_db_path), "--endpoint", ctx.progress["device"], "--execute"]
    if request.get("style"):
        argv += ["--run-style", request["style"]]
    if type(request.get("max_purchase_count")) is int and request["max_purchase_count"] > 0:
        argv += ["--max-purchase-count", str(request["max_purchase_count"])]
    if request.get("resume_confirmed_from"):
        argv += ["--resume-confirmed-from", request["resume_confirmed_from"]]
    if request.get("resume_unconfirmed_from"):
        argv += ["--resume-unconfirmed-from", request["resume_unconfirmed_from"]]
    probe = lambda: (out_path / "worker_report.json").is_file() or (out_path.is_dir() and any(out_path.iterdir()))
    child = run_controlled_process(
        argv,
        cwd=str(ctx.root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        startup_timeout=35.0,
        startup_probe=probe,
        total_timeout=300.0,
        diagnostics_dir=out_path.parent,
    )
    stalled = bool(getattr(child, "startup_stalled", False))
    diag_path = getattr(child, "diagnostics_path", None)
    _atomic_write_json(out_path.parent / (out_path.name + "_process.json"), {
        "returncode": child.returncode,
        "stdout": child.stdout,
        "stderr": child.stderr,
        "startup_stalled": stalled,
        "timed_out": bool(getattr(child, "timed_out", False)),
        "diagnostics_path": diag_path,
    })
    path = out_path / "worker_report.json"
    if path.is_file():
        return read(path)
    zero_output = (not out_path.exists()) or (not any(out_path.iterdir()))
    return {
        "ok": False,
        "reason": "arc_worker_startup_stalled" if stalled else "arc_worker_report_missing",
        "zero_output_startup_failure": zero_output,
        "returncode": child.returncode,
        "startup_stalled": stalled,
        "diagnostics_path": diag_path,
    }


def _worker_bound(ctx, result, year):
    return (result.get("run_session_id") == ctx.run_id and result.get("endpoint") == ctx.progress["device"]
            and result.get("turn_index") == ctx.progress["next_turn"] and result.get("year") == year
            and result.get("purpose") == "prerace")


def _zero_purchase_preparation(ctx, pending, result, year):
    """A failed read-only scan is not an uncertain purchase transaction."""
    prepared = result.get("preparation") or {}
    if (not _worker_bound(ctx, result, year) or result.get("ok") is not False
            or result.get("stage") != "preparing" or result.get("returned") is not False
            or result.get("purchase_may_have_occurred") is not False
            or prepared.get("execution_allowed") is not False
            or prepared.get("purchase_executed") is not False or prepared.get("tap_count") != 0
            or type(result.get("before", {}).get("current_skill_points")) is not int
            or result["before"]["current_skill_points"] < 0
            or any(key in result for key in ("selected_action_ids", "selection", "learning_result"))
            or any((pending/name).exists() for name in
                ("selection", "confirmation", "success_close", "return_after_learning"))):
        return None
    manifest = prepared.get("capture_manifest") or {}
    if manifest.get("purchase_executed") is not False or manifest.get("tap_count") != 0:
        return None
    receipts = list(pending.rglob("*receipt*.json"))
    for path in receipts:
        receipt = read(path)
        if (receipt.get("action_id") not in SCROLL_ACTIONS
                or receipt.get("endpoint") != ctx.progress["device"]
                or receipt.get("performed") is not True or receipt.get("status") != "observed"
                or receipt.get("input_may_have_occurred") or receipt.get("purchase_may_have_occurred")):
            return None
    return {"previous_worker": str(pending), "scroll_receipts_checked": len(receipts),
            "expected_skill_points": result["before"]["current_skill_points"]}


def _zero_purchase_loading(ctx, pending, result, year):
    """Identify a worker failure during loading before any selection or purchase could occur."""
    if (not _worker_bound(ctx, result, year) or result.get("ok") is not False
            or result.get("stage") != "loading" or result.get("returned") is not False
            or result.get("purchase_may_have_occurred") is True
            or any(key in result for key in ("selected_action_ids", "selection", "learning_result"))
            or any((pending / name).exists() for name in
                   ("selection", "confirmation", "success_close", "return_after_learning"))):
        return None
    for path in pending.rglob("*receipt*.json"):
        receipt = read(path)
        if receipt.get("action_id") not in SCROLL_ACTIONS or receipt.get("input_may_have_occurred") or receipt.get("purchase_may_have_occurred"):
            return None
    return {"previous_worker": str(pending), "reason": result.get("reason"), "stage": "loading"}


def _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, skip_reason):
    return_dir = output / f"return_degraded_{len(stage['batches']) + 1:02d}"
    return_dir.mkdir(parents=True, exist_ok=True)
    returned_source = navigation.return_race_day(return_dir, worker_returned=False)
    stage.pop("pending_worker", None)
    stage.update(
        status="complete",
        degraded_skipped=True,
        skip_reason=skip_reason,
        source_after=returned_source,
    )
    _atomic_write_json(ledger_path, ledger)
    return {
        "ok": True,
        "status": "degraded_skipped_after_zero_purchase_failure",
        "year": year,
        "batches": stage["batches"],
        "degraded_skipped": True,
        "skip_reason": skip_reason,
        "turn_consumed": False,
        "source_after": returned_source,
    }


def _observe_preparation_retry(ctx, pending, result, year, output, navigation):
    proof = _zero_purchase_preparation(ctx, pending, result, year)
    if proof is None:
        return None
    if f"127.0.0.1:{getattr(ctx, 'port', None)}" != ctx.progress["device"]:
        raise ValueError("arc_prepare_retry_endpoint_mismatch")
    output.mkdir(parents=True, exist_ok=True)
    path, frame = navigation.capture(output)
    page = inspect_skill_acquisition_page(frame)
    if (page.get("accepted") is not True
            or SafeAdvancePlanner._looks_like_confirm_modal_panel(frame) or success_close_box(frame) is not None):
        raise ValueError("arc_prepare_retry_current_skill_page_unverified")
    if page.get("current_skill_points") != proof["expected_skill_points"]:
        raise ValueError("arc_prepare_retry_points_mismatch")
    small = cv2.resize(frame, (720, 1280))
    hsv = cv2.cvtColor(small[1050:1115, 230:490], cv2.COLOR_BGR2HSV)
    disabled = float(((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 130)
        & (hsv[:, :, 2] >= 90) & (hsv[:, :, 2] < 165)).mean()) > .7
    if not disabled:
        raise ValueError("arc_prepare_retry_cart_not_empty")
    navigation.observe(path, "skill_acquisition", resync=True)
    proof.update(source=str(path), observed_skill_points=page["current_skill_points"],
        skill_cart_disabled=True, purchase_replayed=False, old_selected_actions_reused=False, turn_consumed=False)
    _atomic_write_json(output/"preparation_retry_observation.json", proof)
    return proof


def _record_arc_call_timing(ctx, output_dir, started, report, *, entrypoint, raised, error=None):
    """Pacer-call duration only; missing worker-stage clocks stay unknown."""
    if report is None and not raised:
        return  # Not an applicable skill call; do not manufacture an episode.
    timing = {"elapsed_seconds": max(0., monotonic() - started),
        "timing_scope": "pacer_call_inclusive", "stage_elapsed_seconds": None}
    if isinstance(report, dict):
        report.update(timing)
    try:
        root = Path(ctx.root).resolve(strict=True)
        output = Path(output_dir).resolve()
        if (ctx.run_id != root.name or output == root or not output.is_relative_to(root)):
            return
        payload = {
            "schema_version": "uma.pacer_skill_call_timing.v1",
            "run_session_id": ctx.run_id, "device": ctx.progress.get("device"),
            "entrypoint": entrypoint, "outcome": "raised" if raised else "returned",
            **timing}
        if raised and error is not None:
            payload.update({
                "error_type": type(error).__name__,
                "error_message": str(error)[:1000],
                "traceback": "".join(traceback.format_exception(type(error), error, error.__traceback__))[-4000:],
            })
            _atomic_write_json(output / f"{entrypoint}_error.json", payload)
        _atomic_write_json(output / (entrypoint + "_timing.json"), payload)
    except Exception:
        # Telemetry cannot change a return, mask an original exception, or
        # create a new execution/recovery gate when an output cannot be saved.
        pass


def prepare_arc_skills(ctx, race_context, source, output_dir, *, navigation_factory=ArcSkillNavigation,
                       worker=launch_arc_worker):
    started = monotonic()
    report = None
    raised = False
    caught_error = None
    try:
        report = _prepare_arc_skills(ctx, race_context, source, output_dir,
            navigation_factory=navigation_factory, worker=worker)
        return report
    except Reobserve:
        # This control signal derives from BaseException. The route owner
        # needs a concrete stop result, not a silently abandoned live job.
        # Retain ready/pending/confirmed receipts verbatim for reconciliation.
        report = {"ok": False, "status": "arc_skill_reobserve_required",
                  "reason": "arc_skill_reobserve_required", "year": arc_year(race_context),
                  "turn_consumed": False}
        return report
    except BaseException as exc:
        raised = True
        caught_error = exc
        raise
    finally:
        _record_arc_call_timing(ctx, output_dir, started, report,
            entrypoint="prepare_arc_skills", raised=raised, error=caught_error)


def _no_purchase_reason(report):
    """Only attribute a skip to a specific filter when the planner agrees."""
    diagnostic = (report.get("preference_preparation") or {}).get("target_diagnostic") or {}
    if not diagnostic.get("list_only"):
        return None
    points = report.get("remaining_skill_points")
    if type(points) is int and points <= diagnostic.get("reserve_skill_pt", 0):
        return "points_reserved"
    listed = set(diagnostic.get("listed_skill_ids", []))
    if not listed or diagnostic.get("eligible_skill_ids"):
        return None
    reasons = {item.get("reason") for item in diagnostic.get("skills", []) if item.get("skill_id") in listed}
    if not reasons:
        return "listed_skills_not_visible"
    return reasons.pop() if len(reasons) == 1 else None


def _prepare_arc_skills(ctx, race_context, source, output_dir, *, navigation_factory,
                        worker):
    from core.auto_trainer.larc_target_skills import list_only_policy, read_current_stats, summarize_run_skill_pt

    goal = load_goal_config(ctx.root/"goal.json")
    year = arc_year(race_context)
    if year is None or getattr(ctx, "cut_farming_hook", None) is not None:
        return None
    policy = list_only_policy(goal.skill_timing.arc_policy, year=year)
    skip_reason = policy.get("skip_reason")
    if not getattr(ctx, "prerace_skill_enabled", True):
        skip_reason = "disabled_by_execution_options"
    ledger_path = ctx.root/"session/larc_arc_skills.json"
    ledger = read(ledger_path) if ledger_path.is_file() else {
        "schema_version": "larc_arc_skills.v1", "run_session_id": ctx.run_id, "device": ctx.progress["device"], "stages": {}}
    if ledger.get("run_session_id") != ctx.run_id or ledger.get("device") != ctx.progress["device"]:
        raise ValueError("arc_skill_session_mismatch")
    key = str(year)
    stage = ledger["stages"].get(key)
    if stage and stage.get("status") == "complete":
        return {"ok": True, "status": "already_complete", "year": year, "turn_consumed": False}
    if stage and stage.get("turn_index") != ctx.progress["next_turn"]:
        raise ValueError("arc_skill_pending_turn_mismatch")
    if stage and stage.get("pending_worker"):
        # Reconcile the submitted batch, but never open a fresh follow-up
        # cart when the current date belongs to a manual or scheduled visit.
        from core.auto_trainer.larc_manual_handoff import snapshot
        from core.auto_trainer.skill_schedule import date_skill_owner
        mid = getattr(goal.skill_timing, "mid_skill_learning", None) or {}
        skip_reason = date_skill_owner(mid, race_context["period"]["value"], snapshot(ctx.root)) or skip_reason
    if skip_reason and not (stage and stage.get("pending_worker")):
        return {"ok": True, "status": skip_reason, "year": year, "turn_consumed": False}

    stage_policy = policy.get("stage_policy") or {}
    c_cfg = stage_policy.get("classic_arc") or {}
    s_cfg = stage_policy.get("senior_arc") or {}
    can_gate_before_nav = stage is None or (not stage.get("pending_worker") and not stage.get("batches"))
    if year == 2 and can_gate_before_nav and c_cfg.get("mode") == "stat_rescue":
        stats = read_current_stats(ctx.root, ctx.progress, getattr(ctx, "current_stats", None))
        spd_ok = type(stats.get("speed")) is int and stats["speed"] >= c_cfg["speed_threshold"]
        sta_ok = type(stats.get("stamina")) is int and stats["stamina"] >= c_cfg["stamina_threshold"]
        if spd_ok and sta_ok:
            return {"ok": True, "status": "skipped_stats_sufficient", "year": 2,
                    "current_stats": stats, "turn_consumed": False,
                    "skill_pt_ledger": summarize_run_skill_pt(ctx.root)}
    if not getattr(ctx, "d1_skill_root", None) or not getattr(ctx, "external_skill_db_path", None):
        return {"ok": False, "status": "skill_driver_not_configured", "year": year}

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    if stage is None:
        style, _ = resolve_configured_running_style(goal, visible_text="凯旋门")
        request = {"year": year, "max_purchase_count": (c_cfg if year == 2 else s_cfg)["max_skills"]}
        if style in {"leader", "front", "betweener", "chaser"}:
            request["style"] = style
        stage = {"status": "ready", "turn_index": ctx.progress["next_turn"], "year": year,
                 "request": request,
                 "race_context": race_context, "batches": [], "turn_consumed": False}
        ledger["stages"][key] = stage
        _atomic_write_json(ledger_path, ledger)

    senior_max_skills = s_cfg.get("max_skills", 5)
    senior_reserve_pt = s_cfg.get("reserve_pt", 500)
    # An explicit spend ceiling belongs to the whole stage. One completed
    # batch (including a verified no-purchase return) finishes this policy;
    # retries before confirmation never authorize a second purchase batch.
    capped_senior = year == 3 and "max_spend_pt" in s_cfg
    bought_total = 0
    for bp in stage["batches"]:
        bp_path = Path(bp)
        if not bp_path.is_absolute():
            bp_path = ctx.root / bp_path
        if bp_path.is_file():
            try:
                bought_total += len(read(bp_path).get("selected_action_ids") or [])
            except (OSError, ValueError, TypeError):
                pass
    # Classic retains its one-batch budget for later discounts. Senior may use
    # several existing D1 batches, each with the newly observed remaining Pt.
    allow_more_batches = year == 3 and not capped_senior
    while stage.get("pending_worker") or (not skip_reason and (not stage["batches"] or allow_more_batches)):
        if year == 3 and not stage.get("pending_worker"):
            remaining_cap = senior_max_skills - bought_total
            if remaining_cap <= 0:
                break
            stage["request"]["max_purchase_count"] = remaining_cap
        navigation = navigation_factory(ctx)
        batch = output/f"batch_{len(stage['batches'])+1:02d}"
        pending = stage.get("pending_worker")
        if pending:
            path = Path(pending).resolve()
            if not path.is_relative_to(ctx.root.resolve()):
                raise ValueError("arc_worker_outside_run")
            result = read(path/"worker_report.json") if (path/"worker_report.json").is_file() else {}
            if not _worker_bound(ctx, result, year):
                raise ValueError("arc_skill_worker_context_mismatch")
            # Old runs can have a submitted cart but no user list. Recover
            # its receipt or return from a read-only scan, never re-plan it.
            if (skip_reason and result.get("purchase_may_have_occurred") is False
                    and result.get("stage") in {"loading", "preparing"}
                    and not any((path / name).exists() for name in ("selection", "confirmation"))):
                return _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, skip_reason)
            if unconfirmed_capture_recovery_points(result, path) is not None:
                recovered = batch.with_name(batch.name + "_cart_reset")
                stage["pending_worker"] = str(recovered)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, recovered, {**stage["request"], "resume_unconfirmed_from": str(path)})
                path = recovered
            loading_zero = _zero_purchase_loading(ctx, path, result, year)
            if loading_zero is not None:
                stage.pop("pending_worker", None)
                discarded = stage.setdefault("discarded_batches", [])
                discarded.append({**loading_zero, "stage": "loading"})
                _atomic_write_json(ledger_path, ledger)
                if skip_reason or len(discarded) >= 2:
                    return _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, result.get("reason"))
                fresh = batch.with_name(batch.name + "_adb_retry")
                stage["pending_worker"] = str(fresh)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, fresh, {**stage["request"], "capture_backend_override": "adb"})
                path = fresh
            if stage.get("preparation_restarts") and _zero_purchase_preparation(ctx, path, result, year) is not None:
                return _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, result.get("reason"))
            retry = None if skip_reason else _observe_preparation_retry(ctx, path, result, year,
                batch.with_name(batch.name+"_prepare_observe"), navigation)
            if retry is not None:
                fresh = batch.with_name(batch.name+"_reprepare")
                retry["new_worker"] = str(fresh)
                stage.setdefault("preparation_restarts", []).append(retry)
                stage["pending_worker"] = str(fresh)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, fresh, dict(stage["request"]))
                path = fresh
            elif result.get("ok") is not True or result.get("stage") != "complete":
                final_receipt = path / "confirmation" / "final_confirmation_report.json"
                if result.get("stage") == "confirmation_pending" and final_receipt.is_file():
                    # The worker verifies the existing final-confirmation receipt;
                    # recovery only closes/returns and never selects a new cart.
                    recovered = batch.with_name(batch.name+"_return")
                    if capped_senior:
                        # A completed close-only recovery remains the single
                        # paid batch even if the parent stops before recording
                        # the race-day return. Keep its path before dispatch.
                        previous_recovery = stage.get("confirmed_recovery_worker")
                        if previous_recovery:
                            recovered = Path(previous_recovery).resolve()
                            if not recovered.is_relative_to(ctx.root.resolve()):
                                raise ValueError("arc_worker_outside_run")
                        else:
                            stage["confirmed_recovery_worker"] = str(recovered)
                            _atomic_write_json(ledger_path, ledger)
                        recovered_report = recovered / "worker_report.json"
                        if recovered_report.is_file():
                            result = read(recovered_report)
                        elif recovered.exists():
                            # No completed proof: never start a new purchase
                            # or repeat an unobserved return action.
                            return {"ok": False, "status": "arc_skill_worker_pending",
                                    "reason": "prerace_confirmed_return_pending", "year": year}
                        else:
                            result = worker(ctx, recovered,
                                {**stage["request"], "resume_confirmed_from": str(path)})
                        if (not _worker_bound(ctx, result, year)
                                or result.get("recovery_of") != str(path)
                                or result.get("purchase_confirmed_before_resume") is not True
                                or result.get("reason") != "confirmed_purchase_returned"
                                or result.get("ok") is not True or result.get("stage") != "complete"
                                or result.get("returned") is not True):
                            return {"ok": False, "status": "arc_skill_worker_pending",
                                    "reason": result.get("reason"), "year": year}
                        path = recovered
                    else:
                        result = {**result, **worker(ctx, recovered,
                            {**stage["request"], "resume_confirmed_from": str(path)})}
                elif (result.get("purchase_may_have_occurred") is False
                        and not any((path / name).exists() for name in
                                    ("selection", "confirmation", "success_close", "return_after_learning"))):
                    stage.pop("pending_worker", None)
                    discarded = stage.setdefault("discarded_batches", [])
                    discarded.append({"previous_worker": str(path), "reason": result.get("reason"), "stage": result.get("stage")})
                    _atomic_write_json(ledger_path, ledger)
                    if skip_reason or len(discarded) >= 2:
                        return _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, result.get("reason"))
                    fresh = batch.with_name(batch.name + "_adb_retry")
                    stage["pending_worker"] = str(fresh)
                    _atomic_write_json(ledger_path, ledger)
                    result = worker(ctx, fresh, {**stage["request"], "capture_backend_override": "adb"})
                    path = fresh
                else:
                    return {"ok": False, "status": "arc_skill_confirmation_missing", "reason": "prerace_confirmation_missing", "year": year}
            batch = path
        else:
            nav_output = output/f"navigation_{len(stage['batches'])+1:02d}"
            nav_output.mkdir(parents=True, exist_ok=True)
            if isinstance(navigation, ArcSkillNavigation):
                navigation.open(source, nav_output, expected_year=year)
            else:
                navigation.open(source, nav_output)
            stage.update(status="pending", pending_worker=str(batch))
            _atomic_write_json(ledger_path, ledger)
            result = worker(ctx, batch, stage["request"])
            if result.get("zero_output_startup_failure") is True and (not batch.exists() or not any(batch.iterdir())):
                retry_batch = batch.with_name(batch.name + "_retry1")
                stage.setdefault("startup_failure_retries", []).append({
                    "previous_worker": str(batch),
                    "retry_worker": str(retry_batch),
                    "reason": result.get("reason"),
                    "returncode": result.get("returncode"),
                    "startup_stalled": bool(result.get("startup_stalled")),
                })
                stage["pending_worker"] = str(retry_batch)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, retry_batch, dict(stage["request"]))
                batch = retry_batch
                if result.get("zero_output_startup_failure") is True and (not batch.exists() or not any(batch.iterdir())):
                    return_dir = output / f"return_degraded_{len(stage['batches'])+1:02d}"
                    return_dir.mkdir(parents=True, exist_ok=True)
                    source = navigation.return_race_day(return_dir, worker_returned=False)
                    stage.pop("pending_worker", None)
                    stage.update(
                        status="complete",
                        degraded_skipped=True,
                        skip_reason=result.get("reason"),
                        source_after=source,
                    )
                    _atomic_write_json(ledger_path, ledger)
                    return {
                        "ok": True,
                        "status": "degraded_skipped_worker_startup_failure",
                        "year": year,
                        "batches": stage["batches"],
                        "degraded_skipped": True,
                        "skip_reason": result.get("reason"),
                        "turn_consumed": False,
                        "source_after": source,
                    }
            loading_zero = _zero_purchase_loading(ctx, batch, result, year)
            if loading_zero is not None:
                stage.setdefault("discarded_batches", []).append({**loading_zero, "stage": "loading"})
                retry_batch = batch.with_name(batch.name + "_adb_retry")
                stage["pending_worker"] = str(retry_batch)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, retry_batch, {**stage["request"], "capture_backend_override": "adb"})
                batch = retry_batch
            retry = _observe_preparation_retry(ctx, batch, result, year,
                batch.with_name(batch.name+"_prepare_observe"), navigation)
            if retry is not None:
                fresh = batch.with_name(batch.name+"_reprepare")
                retry["new_worker"] = str(fresh)
                stage.setdefault("preparation_restarts", []).append(retry)
                stage["pending_worker"] = str(fresh)
                _atomic_write_json(ledger_path, ledger)
                result = worker(ctx, fresh, dict(stage["request"]))
                batch = fresh
        if not _worker_bound(ctx, result, year) or result.get("ok") is not True or result.get("stage") != "complete":
            if _zero_purchase_loading(ctx, batch, result, year) is not None or _zero_purchase_preparation(ctx, batch, result, year) is not None:
                return _degrade_zero_purchase_stage(ctx, stage, ledger, ledger_path, navigation, output, year, result.get("reason"))
            return {"ok": False, "status": "arc_skill_worker_pending", "reason": result.get("reason"), "year": year}
        return_dir = output/f"return_{len(stage['batches'])+1:02d}"
        return_dir.mkdir(parents=True, exist_ok=True)
        source = navigation.return_race_day(return_dir, worker_returned=result.get("returned") is True)
        stage["batches"].append(str(batch/"worker_report.json"))
        stage.pop("pending_worker", None)
        if capped_senior:
            stage.pop("confirmed_recovery_worker", None)
            stage["source_after"] = source
        stage.update(status="ready", remaining_skill_points=result.get("remaining_skill_points"))
        if not bought_total and not result.get("selected_action_ids"):
            stage["no_purchase_reason"] = _no_purchase_reason(result)
        _atomic_write_json(ledger_path, ledger)
        points = result.get("remaining_skill_points")
        before = result.get("before", {}).get("current_skill_points")
        bought_total += len(result.get("selected_action_ids") or [])
        if (not result.get("selected_action_ids") or type(points) is not int or type(before) is not int
                or points <= 20 or points >= before):
            break
        if year == 3 and (bought_total >= senior_max_skills or points <= senior_reserve_pt):
            break
    stage.update(status="complete", source_after=stage.get("source_after", source) if capped_senior else source)
    _atomic_write_json(ledger_path, ledger)
    return {"ok": True, "status": "complete", "year": year, "batches": stage["batches"],
            "purchased_count": bought_total,
            "no_purchase_reason": stage.get("no_purchase_reason"),
            "remaining_skill_points": stage.get("remaining_skill_points"), "turn_consumed": False,
            "skill_pt_ledger": summarize_run_skill_pt(ctx.root, current_pt=stage.get("remaining_skill_points"))}


def resume_arc_skill_learning(ctx, output_dir):
    started = monotonic()
    report = None
    raised = False
    caught_error = None
    try:
        path = ctx.root/"session/larc_arc_skills.json"
        if not path.is_file():
            return None
        ledger = read(path)
        for stage in ledger.get("stages", {}).values():
            if stage.get("status") == "pending":
                report = prepare_arc_skills(ctx, stage["race_context"], None, output_dir)
                return report
        return None
    except BaseException as exc:
        raised = True
        caught_error = exc
        raise
    finally:
        _record_arc_call_timing(ctx, output_dir, started, report,
            entrypoint="resume_arc_skill_learning", raised=raised, error=caught_error)
