"""Delayed grid updates after a successful, reversible adaptation selection."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def grid(tmp_path, monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import larc_adaptation as la
        from core.auto_trainer.advance.executor_action import _submit_tap

        monkeypatch.setattr(la, "_adaptation_control", lambda *args: {"status": "enabled"})
        image = np.zeros((1280, 720, 3), np.uint8)
        source = tmp_path / "grid.png"
        source.write_bytes(b"synthetic")
        session = la.LarcAdaptationSession("test", path=tmp_path / "state.json")

        def plan(first=1, second=1, *, cost=0, selected=0, sixth=0, phase=None):
            if phase:
                session.phase = phase
            observation = dict(levels=[first, second, 1, 1, 0, sixth, 0, 0, 0, 0],
                               pending_cost=cost, points=350, selected_slot=selected, errors=[])
            evidence = {"image": str(source), "screen_text": {"normalized_text": "海外适应性 消耗积分"}}
            return la.plan_larc_adaptation(image, evidence, session=session,
                reader=SimpleNamespace(read_grid=lambda _: observation))

        def send(decision, *, accepted=True):
            assert decision["action"] == "tap"
            ctx = SimpleNamespace(larc_adaptation_session=session, larc_member_roster=None,
                larc_member_roster_path=None, larc_observed_turn=22, transition_session=None,
                adb=object(), packet=SimpleNamespace(source_image_sha256="1" * 64),
                decision=decision, capture_handoff=None, loading_contract_amendment=None,
                transition_view=None, staged_live_tap=False, safety_evidence={})
            with patch("core.execution_frames.tap_without_settle", return_value=accepted) as tap:
                result = _submit_tap(ctx, decision["tap"], True)
                tap.assert_called_once()
            if not accepted:
                assert result["reason"] == "adb_tap_failed"

        def reload():
            nonlocal session
            session = la.LarcAdaptationSession.load(session.path, "test")
            return session

        yield SimpleNamespace(plan=plan, send=send, reload=reload, source=source)


def test_first_exchange_stale_frames_then_two_distinct_upgrades(grid):
    first = grid.plan()
    assert first["reason"] == "larc_adaptation_level_up"
    grid.send(first)
    grid.source.write_bytes(b"sparkle-animation")
    for _ in range(3):
        grid.reload()
        assert grid.plan()["action"] == "wait"
    assert grid.plan(2, cost=0)["action"] == "wait"
    assert grid.plan(1, cost=50)["action"] == "wait"
    switch = grid.plan(2, cost=50)
    assert switch["reason"] == "larc_adaptation_select"
    grid.send(switch)
    grid.reload()
    assert grid.plan(selected=1)["action"] == "wait"
    second = grid.plan(2, cost=50, selected=1)
    assert second["reason"] == "larc_adaptation_level_up"
    grid.send(second)
    grid.reload()
    assert grid.plan(2, cost=50, selected=1)["action"] == "wait"
    assert grid.plan(2, 2, cost=100, selected=1)["reason"] == "larc_adaptation_review"


def test_dry_planning_or_failed_tap_does_not_claim_success(grid):
    first = grid.plan()
    assert grid.plan()["action"] == "tap"
    grid.send(first, accepted=False)
    grid.reload()
    assert grid.plan()["reason"] == "larc_adaptation_level_up"


def test_two_levels_for_same_slot_require_two_distinct_previews(grid):
    first = grid.plan(sixth=1, selected=5, phase="expedition_skill_pt")
    grid.send(first)
    grid.reload()
    assert grid.plan(sixth=1, selected=5)["action"] == "wait"
    second = grid.plan(sixth=2, cost=100, selected=5)
    assert second["reason"] == "larc_adaptation_level_up"
    grid.send(second)
    grid.reload()
    assert grid.plan(sixth=2, cost=100, selected=5)["action"] == "wait"
    assert grid.plan(sixth=3, cost=300, selected=5)["reason"] == "larc_adaptation_review"


def test_over_target_never_authorizes_spending(grid):
    grid.send(grid.plan())
    grid.reload()
    decisions = [grid.plan(3, cost=250, selected=1) for _ in range(3)]
    assert [d["action"] for d in decisions] == ["wait", "wait", "stop"]
    assert decisions[-1]["reason"] == "larc_adaptation_untracked_change"


def test_receipt_survives_restart_until_a_real_home_entry(grid):
    grid.send(grid.plan())
    grid.reload()
    reopen = {"action": "tap", "reason": "larc_adaptation_open", "route_state": "main_menu",
              "tap": {"coordinate_name": "safe_advance.larc_adaptation_open", "x": 445, "y": 1133}}
    grid.send(reopen, accepted=False)
    grid.reload()
    assert grid.plan()["action"] == "wait"
    grid.send(reopen)
    grid.reload()
    assert grid.plan()["reason"] == "larc_adaptation_level_up"


def test_no_use_of_preview_as_a_purchase_receipt(grid):
    grid.send(grid.plan())
    session = grid.reload()
    session.stage = "submission_pending"
    session.submitted_source_sha256 = "2" * 64
    session.save()
    session = grid.reload()
    result = grid.plan(2, 2, cost=100)
    assert result["action"] == "stop"
    assert result["reason"] == "larc_adaptation_submission_outcome_unknown"
    assert session.receipt is None
