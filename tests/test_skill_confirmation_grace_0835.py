"""Offline deadline checks. Neither a live worker nor a device is started."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import controlled_process as control
        from scripts import skill_learning_session as session
        yield SimpleNamespace(control=control, session=session)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def opened(batch, endpoint, turn_id, selection="selection"):
    root = batch.parent.parent
    write(batch / "worker_report.json", dict(
        run_root=str(root), run_session_id=root.name, output_dir=str(batch),
        turn_id=turn_id, endpoint=endpoint, stage="learning_pending"))
    cart = batch / "transaction" / selection
    write(cart / "purchase_preflight.json", dict(mode="live", execute=True,
          stop_reason="confirmation_opened", confirmation_opened=True,
          plan_sha256="a"*64, inventory_sha256="b"*64))
    write(cart / "promotion_review.json", dict(session_id=f"race-terminal-{turn_id}-123",
          batch_plan_sha256="a"*64, inventory_packet_sha256="b"*64))
    return cart


@pytest.mark.parametrize("selection", ["selection", "selection_forward"])
def test_only_this_open_cart(api, tmp_path, selection):
    root = tmp_path.resolve()
    batch = root / "skills/batch_002"
    turn = f"{root.name}_turn77_terminal_batch_002"
    endpoint = "127.0.0.1:16384"
    probe = api.session._terminal_confirmation_open
    cart = opened(batch, endpoint, turn, selection)
    assert probe(root, batch, turn, endpoint)
    assert not probe(root, batch.parent / "batch_001", turn, endpoint)
    assert not probe(root, batch, turn, "127.0.0.1:16416")
    assert not probe(root, batch, "wrong_turn", endpoint)
    for file, key, other in (
        (batch / "worker_report.json", "stage", "open_skills_pending"),
        (batch / "worker_report.json", "output_dir", "stale"),
        (cart / "promotion_review.json", "session_id", "previous"),
        (cart / "promotion_review.json", "batch_plan_sha256", "stale"),
        (cart / "purchase_preflight.json", "inventory_sha256", "stale"),
        (cart / "purchase_preflight.json", "mode", "dry-run"),
        (cart / "purchase_preflight.json", "execute", False),
        (cart / "purchase_preflight.json", "confirmation_opened", False),
    ):
        before = json.loads(file.read_bytes())
        write(file, {**before, key: other})
        assert not probe(root, batch, turn, endpoint), key
        write(file, before)


def simulate(monkeypatch, cp, ticks, *, finishes=False, stop=None, finish_after=360):
    clock = SimpleNamespace(now=0.)
    ticks = iter(ticks)
    def communicate(timeout):
        if timeout == 5:
            return "", ""
        clock.now = next(ticks)
        if finishes and clock.now > finish_after:
            proc.returncode = 0
            return "done", ""
        raise cp.subprocess.TimeoutExpired(["offline"], timeout)
    proc = SimpleNamespace(pid=9, returncode=None, communicate=communicate)
    popen = Mock()
    popen.return_value.__enter__ = Mock(return_value=proc)
    popen.return_value.__exit__ = Mock(return_value=False)
    kill = Mock()
    monkeypatch.setattr(cp, "time", SimpleNamespace(monotonic=lambda:clock.now))
    monkeypatch.setattr(cp.subprocess, "Popen", popen)
    monkeypatch.setattr(cp, "_kill_process_tree", kill)
    monkeypatch.setattr(cp, "current", lambda:stop)
    monkeypatch.setattr(cp, "ChildControlServer", Mock(return_value=Mock(environment=lambda env:env)))
    return clock, popen, kill


def test_large_terminal_cart_can_finish_after_old_cutoff(api, monkeypatch):
    from scripts.skill_learning_session import TERMINAL_BATCH_TIMEOUT
    clock, popen, kill = simulate(monkeypatch, api.control, [359., 360.391, 399., 420.],
                                  finishes=True, finish_after=419)
    probe = Mock(return_value=False)
    result=api.control.run_controlled_process(["offline"], total_timeout=TERMINAL_BATCH_TIMEOUT,
                                              confirmation_probe=probe)
    assert clock.now == 420. and result.returncode == 0 and not result.timed_out
    popen.assert_called_once()
    probe.assert_not_called()
    kill.assert_not_called()


@pytest.mark.parametrize("outcome", ["absent", "not_open", "malformed", "complete", "stalled", "late"])
def test_once_at_deadline_from_original_start(api, monkeypatch, outcome):
    cp = api.control
    clock, popen, kill = simulate(monkeypatch, cp, [358., 364. if outcome=="late" else 360., 368.,389.99,390.],
                                  finishes=outcome=="complete")
    probe = Mock(return_value=outcome not in ("absent", "not_open"))
    if outcome=="malformed":
        probe.side_effect = ValueError("partial file")
    params = {} if outcome=="absent" else {"confirmation_probe":probe}
    result = cp.run_controlled_process(["offline"], total_timeout=360., **params)
    popen.assert_called_once()
    assert "confirmation_probe" not in popen.call_args.kwargs
    assert probe.call_count == (0 if outcome=="absent" else 1)
    assert result.confirmation_grace == (outcome in ("stalled", "late", "complete"))
    assert clock.now == {"stalled":390., "late":390., "complete":368.}.get(outcome,360.)
    assert result.timed_out == (outcome!="complete")
    assert kill.call_count == (outcome!="complete")


def test_slow_startup_cannot_enter_grace(api, monkeypatch):
    cp = api.control
    clock, _, kill = simulate(monkeypatch, cp, [14.,35.])
    monkeypatch.setattr(cp, "_process_cpu_seconds", lambda _:0.)
    probe = Mock(return_value=True)
    result = cp.run_controlled_process(["offline"], startup_probe=lambda:False, startup_timeout=35.,
                                       total_timeout=360., confirmation_probe=probe)
    assert result.startup_stalled and result.timed_out and clock.now == 35.
    kill.assert_called_once()
    probe.assert_not_called()


def test_user_stop_during_grace_wins(api, monkeypatch):
    cp = api.control
    stop=Mock(stopping=False)
    clock, _, kill = simulate(monkeypatch, cp, [360.,361.,363.], stop=stop)
    def opened_then_stop():
        stop.stopping = True
        return True
    with pytest.raises(cp.RunStopped):
        cp.run_controlled_process(["offline"], total_timeout=360., confirmation_probe=opened_then_stop)
    assert clock.now == 363.
    kill.assert_called_once()
