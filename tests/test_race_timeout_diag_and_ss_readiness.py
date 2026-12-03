"""Offline regressions for nested timeout reports and SS entry polling."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pacer/backend"))

from core.auto_trainer import larc_ss_information_probe as ss
from core.auto_trainer.racing.models import RaceRoutePolicy, RaceRouteSession
from core.auto_trainer.transition_wait import GentleTransitionWaitPolicy, TransitionBudget
from core.training_menu_precheck import TrainingMenuPrecheckResult
from scripts import larc_autonomous_run
from scripts.larc_race.steps import _observe_step_result
from scripts.larc_run_route_parts import MenuRoute, RoutePage, observation


def expired_decision(owner):
    now = 10.0
    policy = GentleTransitionWaitPolicy(TransitionBudget(clock=lambda: now, idle_seconds=5))
    wait = {"action": "wait", "reason": "counts_loading", "route_state": "preview"}
    policy.evaluate(wait, None, owner=owner)
    now += 7.0
    decision = policy.evaluate(wait, None, owner=owner)
    assert decision["technical_wait_stop"]["wait"]["expired_by"] == ["idle"]
    return decision


def assert_bound_stop(report, inner, owner, source):
    stop, = report["technical_wait_stops"]
    expected = {
        **inner, "owner": owner, "reason": f"{owner}_transition_no_progress_timeout",
        "run_session_id": "run-1", "turn_index": 12, "source_report_path": str(source),
    }
    assert {key: stop.get(key) for key in expected} == expected


def test_race_report_preserves_expired_inner_budget(tmp_path):
    decision = expired_decision("race_route")
    inner = deepcopy(decision["technical_wait_stop"])
    race = SimpleNamespace(
        executor=SimpleNamespace(planner=SimpleNamespace(_default_gentle_budget=TransitionBudget())),
        result={"performed": False, "reason": decision["reason"], "decision": decision},
        run_id="run-1", turn=12, run_root=tmp_path, output_dir=tmp_path,
        session=RaceRouteSession(), step_policy=RaceRoutePolicy(), clock_budget=SimpleNamespace(unresolved=False),
        report={}, steps=[], live_source=None, transport=None, status="stopped",
        wait_budget=TransitionBudget(), save=Mock(),
    )
    assert _observe_step_result(race) is False
    assert_bound_stop(race.report, inner, "race", tmp_path / "report.json")
    assert decision["technical_wait_stop"] == inner
    race.save.assert_called_once_with("stopped", "race_transition_no_progress_timeout")


def test_career_report_preserves_expired_inner_budget(tmp_path):
    decision = expired_decision("safe_advance")
    inner = deepcopy(decision["technical_wait_stop"])
    hooks = Mock()
    hooks._record_wait_stop = larc_autonomous_run._record_wait_stop
    hooks._adopt_wait_stops = larc_autonomous_run._adopt_wait_stops
    hooks.monotonic.return_value = 0.0
    hooks.advance.return_value = ({
        "stop_reason": decision["reason"], "step_reports": [{"result": {"decision": decision}}],
    }, 1)
    hooks.advance_args.return_value = SimpleNamespace()
    ctx = SimpleNamespace(run_id="run-1", root=tmp_path, port=1234, route=tmp_path / "route.json",
                          skip=tmp_path / "skip.json", ledger=tmp_path / "ledger.json",
                          progress={"next_turn": 12}, screen_reader=None, cut_farming_hook=Mock())
    route = MenuRoute(hooks, ctx, tmp_path, {"route_reports": []}, Mock(), True, None, TransitionBudget(), False)
    page = RoutePage(0, tmp_path)
    observation.observe_page(route, page)
    assert page.reason == "career_transition_no_progress_timeout"
    assert_bound_stop(route.summary, inner, "career", tmp_path / "report.json")
    assert route.summary["technical_wait_stop_counts"]["by_expired_limit"] == {"idle": 1}
    assert decision["technical_wait_stop"] == inner


@pytest.fixture
def scan(tmp_path, monkeypatch):
    probe = Mock()
    probe.adb.connect.return_value = True
    probe.prechecker.check.return_value = TrainingMenuPrecheckResult(True, "ok", "speed")
    report = {"run_session_id": "run-1", "turn_index": 12, "observations": []}
    scan = ss._InformationScan(probe, report, tmp_path, None, tmp_path / "route.json")
    scan.act = Mock()
    scan.collect = Mock()
    scan.observe_route = Mock(return_value="frame-digest")
    monkeypatch.setattr(ss, "time", SimpleNamespace(monotonic=lambda: 0.0))
    return scan


def feed_frames(scan, *frames):
    # Repeat the final frame so a still-loading control can exhaust the window.
    def capture():
        index = scan.sequence
        scan.sequence += 1
        path = scan.root / f"frame_{index}.png"
        scan.report["last_source"] = {"path": str(path)}
        nav = {"page_verified": False, "open": None, "close": None, "ss_locked": None,
               **frames[min(index, len(frames) - 1)]}
        return path, np.full((2, 2, 3), index, np.uint8), nav

    scan.capture = capture


def test_delayed_open_uses_control_and_training_tab_from_same_frame(scan):
    point = [82, 340]
    feed_frames(scan, {}, {"open": point}, {"open": point}, {"page_verified": True})
    scan.probe.prechecker.check.side_effect = [
        TrainingMenuPrecheckResult(True, "ok", tab) for tab in ("speed", "ss", "speed")
    ]
    scan.scan(None)
    assert scan.report["entry_readiness"]["reads"] == 3
    scan.act.assert_called_once()
    assert scan.act.call_args.args[:5] == (
        "open", point, scan.root / "frame_2.png", "training_menu", "larc_ss_information",
    )
    assert scan.report["entry_source"] == {"path": str(scan.root / "frame_2.png")}
    scan.collect.assert_called_once()


@pytest.mark.parametrize(("field", "status"), [
    ("ss_locked", "locked"), ("ss_overseas_unavailable", "overseas_unavailable"),
])
def test_delayed_unavailability_uses_observed_evidence_without_input(scan, field, status):
    evidence = {"status": "accepted", "reason": field}
    feed_frames(scan, {}, {field: evidence})
    scan.scan(None)
    assert scan.report["entry_readiness"]["reads"] == 2
    availability = scan.report["ss_availability"]
    assert availability["status"] == status
    assert availability["evidence"] == evidence
    assert availability["source"]["absolute_path"] == str(scan.root / "frame_1.png")
    scan.act.assert_not_called()
    scan.collect.assert_not_called()


def test_unverified_entry_exhausts_read_window_without_input_or_data(scan):
    feed_frames(scan, {})
    with pytest.raises(ValueError, match="^information_entry_unverified$"):
        scan.scan(None)
    assert scan.report["entry_readiness"]["reads"] == 21
    assert scan.report["observations"] == []
    assert "ss_availability" not in scan.report
    scan.act.assert_not_called()
    scan.collect.assert_not_called()
