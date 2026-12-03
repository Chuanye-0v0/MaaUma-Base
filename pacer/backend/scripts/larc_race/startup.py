"""Validate the race run, establish entry ownership, and attach its input transport."""

import json
from pathlib import Path
from types import SimpleNamespace
from core.adb import ADB
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.race_route import RaceRouteExecutor, RaceRouteSession
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.runtime_control import guarded_input
from core.auto_trainer.skip_session import RunSkipSession
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from scripts.ug_parent_safe_advance import parse_args as advance_args, run as advance
from scripts.ug_parent_supervised_run import (
    _load_race_owner_session,
    _settle_race_day_owner_preflight,
)
from .fan_goal import _FanReceiptPlanner
from .handoff import (
    _fresh_entry_preflight_safe,
    _fresh_exchange_preflight,
    _fresh_race_day_preflight,
)
from .run_state import RaceRun
from .tactics import _file_sha256
from .transitions import _clock_usage, _live_clock_session


def _open_run(race: RaceRun):
    fan_goal = race.fan_goal
    race.run_root, race.output_dir = Path(race.run_root).resolve(), Path(race.output_dir).resolve()
    if race.debut_clock_retry is not None and type(race.debut_clock_retry) is not bool:
        raise ValueError('debut_clock_retry_invalid')
    if (not race.output_dir.is_relative_to(race.run_root) or race.output_dir == race.run_root
            or type(race.max_steps) is not int or not 1 <= race.max_steps <= 24):
        raise ValueError("larc_race_output_or_budget_invalid")
    race.progress = json.loads((race.run_root / "progress.json").read_text(encoding="utf-8"))
    race.run_id = race.progress.get("run_session_id")
    if (race.run_id != race.run_root.name or type(race.adb_port) is not int
            or race.progress.get("device") != f"127.0.0.1:{race.adb_port}"
            or type(race.progress.get("next_turn")) is not int or race.progress["next_turn"] < 1):
        raise ValueError("larc_race_run_or_device_mismatch")
    race.goal = load_goal_config(race.run_root / "goal.json")
    from core.auto_trainer.race_retry_budget import ClockBudget
    race.clock_budget = ClockBudget(race.run_root, race.goal.race_retry)
    if race.goal.scenario != "larc" or not race.goal.execution.allow_race:
        raise ValueError("larc_race_execution_not_authorized")
    race.turn = race.progress["next_turn"]
    if race.incomplete_first_arc_turn is not None and (type(race.incomplete_first_arc_turn) is not int
            or race.incomplete_first_arc_turn != race.turn or fan_goal is not None):
        raise ValueError("first_arc_exception_turn_or_mode_mismatch")
    if fan_goal is not None:
        try:
            source = fan_goal["source"]
            path = Path(source["path"]).resolve(strict=True)
            if (fan_goal.get("schema_version") != "larc_fan_goal.v1" or fan_goal.get("status") != "accepted"
                    or fan_goal.get("target_id") != "larc_japan_derby_top3"
                    or type(fan_goal.get("remaining_fans")) is not int or fan_goal["remaining_fans"] <= 0
                    or type(fan_goal.get("remaining_turns")) is not int or not 1 <= fan_goal["remaining_turns"] <= 6
                    or source.get("run_session_id") != race.run_id or type(source.get("turn_index")) is not int
                    or source["turn_index"] not in ({race.turn, race.turn-1} if race.resume else {race.turn})
                    or not path.is_relative_to(race.run_root) or _file_sha256(path) != source.get("sha256")):
                raise ValueError("fan_goal_binding_invalid")
            race.turn = source["turn_index"]
        except (OSError, KeyError, TypeError) as exc:
            raise ValueError("fan_goal_binding_invalid") from exc
    race.route_path, race.skip_path = (race.run_root / "session" / name for name in ("transition_session.json", "skip_session.json"))
    RouteTransitionSession.load(race.route_path, expected_run_session_id=race.run_id)
    RunSkipSession.load(race.skip_path, expected_run_session_id=race.run_id)
    race.owner_args = SimpleNamespace(route_transition_json=str(race.route_path), run_session_id=race.run_id)
    race.output_dir.mkdir(parents=True, exist_ok=False)
    race.checkpoint = race.run_root / "session/larc_race_checkpoint.json"
    race.report = {"is_valid": False, "status": "stopped", "run_session_id": race.run_id,
              "device": race.progress["device"], "turn_index": race.turn,
              "performed_steps": 0, "step_reports": []}
    race.preflight={}
    race.fan_list_resume = False
    race.clock_usage_baseline = _clock_usage([])
    if fan_goal is not None:
        race.report["fan_goal"] = fan_goal
    if race.custom_race is not None:
        if not isinstance(race.custom_race, dict) or not isinstance(race.custom_race.get("race_id") or race.custom_race.get("id"), str):
            raise ValueError("custom_race_spec_invalid")
        race.report["custom_race"] = dict(race.custom_race)
    if race.incomplete_first_arc_turn is not None:
        race.report["incomplete_first_arc_turn"] = race.incomplete_first_arc_turn


def _start_segment(race: RaceRun):
    race.steps = race.report["step_reports"]
    race.receipts = []
    # Preserve prior stops in the checkpoint, but this segment's report only
    # emits newly exhausted waits so summary aggregation cannot count a resume
    # as another occurrence of the old failure.
    race.technical_wait_history = list((race.saved or {}).get("technical_wait_stops", []))


def _connect_executor(race: RaceRun):
    fan_goal = race.fan_goal
    from core.native_capture_adb import native_instance_id
    from core.cut_portable_runtime import portable_root
    race.native_capture = native_instance_id(race.adb_port) is not None
    race.managed_capture = race.native_capture or portable_root() is not None
    if race.managed_capture:
        from core.native_capture_adb import adb_for_capture
        from scripts.larc_race_transport import RaceNativeTransport
        race.transport = RaceNativeTransport(adb_for_capture(race.adb_port))
        race.resources.callback(race.transport.close)
    else:
        race.transport = ADB(port=race.adb_port)
    receipt_adb = _ReceiptADB(race.transport, race.record_input)
    race.executor = RaceRouteExecutor(adb_factory=lambda: receipt_adb,
        planner=_FanReceiptPlanner(fan_goal) if fan_goal is not None else None,
        safety_analyzer=race.safety_analyzer)


def _enter_race(race: RaceRun):
    fan_goal = race.fan_goal
    live_source = race.live_source
    output_dir = race.output_dir
    owner_args = race.owner_args
    report = race.report
    if live_source is not None:
        race.owner = _load_race_owner_session(owner_args)
        owner_args.verified_race_dialogue_handoff_owner = race.owner.to_dict()
        try:
            race.session, race.clock_usage_baseline = _live_clock_session(live_source)
        except ValueError as exc:
            return race.finish(str(exc))
    else:
        if race.resume:
            return race.finish("race_checkpoint_missing")
        preflight_args = advance_args([
            "--mode", "live", "--scenario", "larc", "--max-steps", "1",
            "--screenshot-dir", str(output_dir / "preflight"), "--adb-port", str(race.adb_port),
            "--run-session-id", race.run_id, "--transition-session-json", str(race.route_path),
            "--skip-session-json", str(race.skip_path),
        ])
        if race.safety_analyzer is not None:
            preflight_args._safety_analyzer = race.safety_analyzer
        race.preflight, code = advance(preflight_args)
        _atomic_write_json(output_dir / "preflight_report.json", race.preflight)
        expected_stops = ({"race_list"} if race.first_win_rescue else
            {"ready_main_menu"} if race.custom_race is not None else
            {"ready_main_menu", "fan_goal_warning_handoff"} if fan_goal is not None else {"race_day_main_menu"})
        if code or race.preflight.get("is_valid") is not True or race.preflight.get("stop_reason") not in expected_stops:
            return race.finish("race_day_preflight_unverified")
        if race.cold_result_handoff:
            if report.get("consecutive_exchange") and not _fresh_exchange_preflight(race.preflight):
                return race.finish('consecutive_exchange_preflight_unverified')
            if report.get("prior_live_result_handoff"):
                preflight_ok = (
                    _fresh_race_day_preflight(race.preflight)
                    if (fan_goal is None and race.custom_race is None and not race.first_win_rescue)
                    else _fresh_entry_preflight_safe(race.preflight, expected_stops)
                )
                if not preflight_ok:
                    return race.finish('prior_live_result_preflight_unverified')
        if race.superseded is not None:
            if report.get("consecutive_exchange") or report.get("adaptation_reentry"):
                last = race.preflight.get("step_reports", [{}])[-1].get("result", {})
                text = str(last.get("frame_safety", {}).get("visible_text", ""))
                expected_race = report.get("adaptation_reentry", {}).get("race_title", "凯旋门代表交流赛")
                if expected_race not in "".join(text.split()):
                    return race.finish("consecutive_exchange_wrong_race" if report.get("consecutive_exchange")
                                  else "race_adaptation_reentry_wrong_race")
            archive = output_dir / "superseded_checkpoint.json"
            _atomic_write_json(archive, race.superseded)
            history = (
                report.get("consecutive_exchange")
                or report.get("adaptation_reentry")
                or report.get("prior_live_result_handoff")
            )
            history.update(superseded_checkpoint_path=str(archive),
                fresh_preflight_report_path=str(output_dir / "preflight_report.json"))
        if race.first_win_rescue:
            from core.auto_trainer.larc_first_win import first_win_required
            last = (race.preflight.get("step_reports") or [{}])[-1].get("result", {})
            if not first_win_required(last.get("frame_safety", {}).get("visible_text")):
                return race.finish("first_win_current_requirement_missing")
        elif fan_goal is None and race.custom_race is None:
            report["owner_preflight"] = _settle_race_day_owner_preflight(owner_args, race.preflight)
        race.owner = _load_race_owner_session(owner_args)
        race.session = RaceRouteSession()


class _ReceiptADB:
    """Preserve actual input outcomes even when the executor later raises."""
    def __init__(self, adb, record):
        self.adb, self.record, self.source = adb, record, None

    def __getattr__(self, name):
        return getattr(self.adb, name)

    def screenshot(self, path):
        result = self.adb.screenshot(path)
        self.source = Path(path)
        return result

    @guarded_input
    def tap(self, x, y, *, scaled=False):
        receipt = {"source_path": str(self.source.resolve()),
                   "source_sha256": _file_sha256(self.source),
                   "x": x, "y": y, "scaled": scaled, "outcome": "pending"}
        self.record(receipt)
        try:
            result = self.adb.tap(x, y, scaled=scaled)
        except Exception:
            receipt["outcome"] = "unknown"
            self.record(receipt)
            raise
        # Reaching the native adapter without a confirmed result does not
        # prove zero input. The pre-input SafetyGate never reaches this hook.
        receipt["outcome"] = "confirmed" if result is True else "unknown"
        self.record(receipt)
        if result is not True:
            raise RuntimeError("race_tap_outcome_" + receipt["outcome"])
        return True
