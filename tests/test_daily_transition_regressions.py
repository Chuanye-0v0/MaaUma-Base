"""Replay only existing observations, with no transport or game process."""
from types import SimpleNamespace
from unittest.mock import Mock
import time

import pytest


class Clock:
    now = 0.0

    def is_set(self):
        return False

    def wait(self, seconds):
        self.now += seconds
        return False


@pytest.mark.parametrize("submitted", [False, True])
def test_results_entrance_has_one_wait_budget(api, monkeypatch, tmp_path, submitted):
    live, jjc, _ = api
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", lambda: clock.now)
    device = live.JjcDevice.__new__(live.JjcDevice)
    device.context = {}
    device.endpoint = "127.0.0.1:16416"
    device.output_dir = tmp_path
    device.command = Mock()
    animation = dict(page="animation", actions={"skip": {"point": [620, 1100]}})
    entrance = dict(page="results", actions={})
    frames = [animation] * (2 if submitted else 1)

    def capture():
        value = frames.pop(0) if frames else entrance
        return dict(value, frame_sha256="offline", endpoint=device.endpoint, captured_monotonic=clock.now)

    device.capture = Mock(side_effect=capture)
    result = jjc.JjcRunner(device, lambda _msg: None, clock).run()
    assert result["reason"] == "jjc_results_controls_timeout"
    assert device.command.call_count == int(submitted)
    assert 20 <= clock.now < 21
    assert device.capture.call_count <= 43


@pytest.mark.parametrize("stale_count", [0, 3, 4, 5])
def test_last_reward_frame_is_consumed_without_new_input(api, tmp_path, stale_count):
    _, _, limited = api
    runner = limited.LimitedLegendRunner.__new__(limited.LimitedLegendRunner)
    runner.device = SimpleNamespace(output_dir=tmp_path)
    runner.output = tmp_path
    runner.stop = Clock()
    runner.claim_skipped = []
    runner.mission_results = {}
    runner.missions_checked = []
    runner._read_tickets = Mock()
    runner._wait = lambda pages, *args, **kwargs: runner.current["page"] in pages or pytest.fail("unexpected page")
    calls = []
    observations = []

    def missions(tab, enabled):
        return dict(page="limited_missions", mission_tab=tab, mission_state_verified=True,
                    claim_present=True, claim_enabled=enabled, claimable_rows=int(enabled))

    def capture():
        runner.current = missions("daily", len(observations) < stale_count)
        observations.append(runner.current)

    def act(action):
        calls.append(action)
        if action == "claim_daily":
            runner.current = dict(page="limited_mission_rewards", frame_sha256="receipt")
        elif action == "close_mission_rewards":
            capture()
        elif action == "missions_period":
            runner.current = missions("period", False)
        elif action == "close_missions":
            runner.current = dict(page="legend")
        else:
            pytest.fail(f"unexpected {action}")

    runner._act = act
    runner._capture = capture
    runner.current = missions("daily", True)
    if stale_count > 4:
        with pytest.raises(RuntimeError, match="limited_claim_not_reconciled"):
            runner._claim_missions()
        assert runner.missions_checked == []
        assert runner.mission_results["daily"]["status"] == "claimed_pending_reconciliation"
    else:
        runner._claim_missions()
        assert runner.missions_checked == ["daily", "period"]
        assert runner.mission_results["daily"]["status"] == "claimed"
    assert calls.count("claim_daily") == calls.count("close_mission_rewards") == 1
    assert len(observations) == min(stale_count + 1, 5)
    assert runner.stop.now == pytest.approx(min(stale_count, 4) * .4)


@pytest.fixture(params=["backend", "pacer/backend/bridges/skills/backend"])
def api(request, monkeypatch):
    from pathlib import Path
    from _backend_isolation import backend_imports
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:16416")
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core.jjc import live, runner
        from core.limited_legend import runner as limited
        yield live, runner, limited
