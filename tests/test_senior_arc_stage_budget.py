"""Opt-in whole-stage spend/count limits and close-only recovery (no device)."""
from __future__ import annotations

from copy import deepcopy
from contextlib import nullcontext
import hashlib
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


REPO = Path(__file__).resolve().parents[1]
PACER = REPO / "pacer/backend"
ENDPOINT = "127.0.0.1:16448"
CAP = {"mode": "t0_only", "max_skills": 8, "reserve_pt": 400, "max_spend_pt": 1200}


@pytest.fixture
def modules(monkeypatch):
    # Isolate actual Pacer imports from Base/bridge tests in the same process.
    project = lambda n: n.split(".")[0] in {"core", "desktop", "scripts", "config"}
    saved = {n: m for n, m in sys.modules.copy().items() if project(n)}
    for n in saved:
        sys.modules.pop(n, None)
    monkeypatch.syspath_prepend(str(REPO / "backend"))
    monkeypatch.syspath_prepend(str(PACER))
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("MAAUMA_STRATEGY_PACK_DIR", "__NONE__")
    try:
        yield importlib.import_module("scripts.larc_autonomy_arc_skills"), importlib.import_module(
            "scripts.larc_d1_prerace_skill_worker")
    finally:
        for n in list(sys.modules):
            if project(n):
                sys.modules.pop(n, None)
        sys.modules.update(saved)


def _context(*, year=3, terminal=False, senior=CAP, budget=None, count=15):
    policy = {"max_purchase_count": count}
    if budget is not None:
        policy["trigger_budget"] = budget
    return {"larc_year": year, "terminal_build": terminal, "policy": policy,
            "arc_policy": {"enabled": True, "mode": "tiered_ladder",
                           "ladder": {"tiers": [{"id": "T0", "skills": ["直线巧者"]}]},
                           "stage_policy": {"senior_arc": deepcopy(senior)}}}


def _plan(initial, remaining, count):
    return {"initial_skill_points": initial, "expected_remaining_skill_points": remaining,
            "selected_action_ids": [f"skill{i}" for i in range(count)]}


def test_worker_stage_budget_is_opt_in_and_preserves_tighter_context(modules):
    _, worker = modules
    context = _context()
    budget = worker._apply_senior_stage_budget(context)
    assert budget == {"max_spend_pt": 1200, "max_skills": 8, "reserve_pt": 400}
    assert context["policy"] == {"trigger_budget": 1200, "max_purchase_count": 8}
    tight = _context(budget=300, count=3)
    assert worker._apply_senior_stage_budget(tight) == {"max_spend_pt": 300,
                                                      "max_skills": 3, "reserve_pt": 400}
    assert worker._apply_senior_stage_budget(_context(senior={**CAP, "mode": "speed_only"})) == budget
    for legacy in (_context(year=2), _context(terminal=True),
                   _context(senior={k: v for k, v in CAP.items() if k != "max_spend_pt"})):
        original = deepcopy(legacy)
        assert worker._apply_senior_stage_budget(legacy) is None
        assert legacy == original


def test_worker_plan_budget_on_fresh_and_subset_recovery(modules):
    _, worker = modules
    budget = worker._apply_senior_stage_budget(_context())
    for initial, remaining, count, expected in (
        (2800, 1600, 8, True), (2800, 1599, 8, False),  # aggregate Pt
        (2800, 1600, 9, False), (510, 400, 1, True), (510, 399, 1, False),
        (300, 300, 0, True), (300, 299, 0, False),
    ):
        assert worker._within_senior_stage_budget(_plan(initial, remaining, count), budget, initial) is expected
    # A rebuilt subset cannot use a different initial balance or overspend.
    assert not worker._within_senior_stage_budget(_plan(3000, 1800, 7), budget, 2800)
    assert worker._within_senior_stage_budget(_plan(2800, 2000, 7), budget, 2800)


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _stage(root, arc, monkeypatch, *, senior=None):
    root.mkdir()
    (root / "session").mkdir()
    policy = _context(senior=CAP if senior is None else senior)["arc_policy"]
    goal = SimpleNamespace(skill_timing=SimpleNamespace(arc_policy=policy))
    monkeypatch.setattr(arc, "load_goal_config", lambda _: goal)
    monkeypatch.setattr(arc, "resolve_configured_running_style", lambda *_a, **_kw: ("leader", None))
    ctx = SimpleNamespace(root=root, run_id=root.name, progress={"device": ENDPOINT, "next_turn": 60},
                          d1_skill_root=root, external_skill_db_path=root / "db.json")
    race = {"status": "verified", "target_id": "larc_final_arc_top5",
            "period": {"value": {"year_index": 3, "month": 10, "half": "first"}}}
    nav = SimpleNamespace(open=Mock(), return_race_day=Mock(return_value="race-day.png"))
    return ctx, race, nav


def _result(ctx, before=2800, remaining=1650, count=8, **overrides):
    return {"ok": True, "stage": "complete", "reason": "prerace_skills_learned", "returned": True,
            "run_session_id": ctx.run_id, "endpoint": ENDPOINT, "turn_index": 60,
            "year": 3, "purpose": "prerace", "before": {"current_skill_points": before},
            "remaining_skill_points": remaining, "selected_action_ids": [f"skill{i}" for i in range(count)],
            **overrides}


def _pending(ctx, race, pending, report):
    _write(pending / "worker_report.json", report)
    _write(ctx.root / "session/larc_arc_skills.json", {"run_session_id": ctx.run_id, "device": ENDPOINT,
          "stages": {"3": {"status": "pending", "year": 3, "turn_index": 60,
                     "request": {"year": 3, "style": "leader", "max_purchase_count": 8},
                     "pending_worker": str(pending), "race_context": race, "batches": []}}})


def _read_stage(ctx):
    return json.loads((ctx.root / "session/larc_arc_skills.json").read_text(encoding="utf-8"))["stages"]["3"]


@pytest.mark.parametrize("first_count,remaining", [(8, 1650), (3, 2400), (0, 2800)])
@pytest.mark.parametrize("senior_mode", ["t0_only", "speed_only"])
def test_capped_stage_is_one_completed_batch_even_if_more_pt_remains(modules, monkeypatch, tmp_path,
                                                              first_count, remaining, senior_mode):
    arc, _ = modules
    ctx, race, nav = _stage(tmp_path / "run", arc, monkeypatch, senior={**CAP, "mode": senior_mode})
    calls = []

    def first(_ctx, batch, request):
        calls.append(request.copy())
        row = _result(ctx, remaining=remaining, count=first_count)
        _write(batch / "worker_report.json", row)
        return row

    out = arc.prepare_arc_skills(ctx, race, "before.png", ctx.root / "arc", navigation_factory=lambda _: nav, worker=first)
    assert out["status"] == "complete"
    assert len(calls) == len(out["batches"]) == 1
    assert calls[0]["max_purchase_count"] == 8
    assert out["skill_pt_ledger"]["senior_arc"] == 2800 - remaining
    repeated = arc.prepare_arc_skills(ctx, race, None, ctx.root / "reopen", navigation_factory=lambda _: nav, worker=first)
    assert repeated["status"] == "already_complete" and len(calls) == 1


def test_pending_zero_purchase_reprepare_keeps_cap_and_count(modules, monkeypatch, tmp_path):
    arc, _ = modules
    ctx, race, nav = _stage(tmp_path / "run", arc, monkeypatch)
    path = ctx.root / "pending"
    _pending(ctx, race, path, _result(ctx, ok=False, stage="preparing", returned=False))
    monkeypatch.setattr(arc, "_observe_preparation_retry", lambda *_: {"purchase_replayed": False})
    requests = []

    def retry(_ctx, batch, request):
        requests.append(request.copy())
        result = _result(ctx, count=3, remaining=2350)
        _write(batch / "worker_report.json", result)
        return result

    out = arc.prepare_arc_skills(ctx, race, None, ctx.root / "resume", navigation_factory=lambda _: nav, worker=retry)
    assert out["status"] == "complete"
    assert requests == [{"year": 3, "style": "leader", "max_purchase_count": 8}]
    assert len(out["batches"]) == 1
    nav.open.assert_not_called()


def test_confirmed_recovery_remains_single_paid_batch_across_parent_interrupt(modules, monkeypatch, tmp_path):
    arc, _ = modules
    ctx, race, nav = _stage(tmp_path / "run", arc, monkeypatch)
    path = ctx.root / "pending"
    original = _result(ctx, ok=False, returned=False, stage="confirmation_pending", purchase_may_have_occurred=True)
    _pending(ctx, race, path, original)
    _write(path / "confirmation/final_confirmation_report.json", {"final_confirmation_performed": True})
    calls = []

    def close_only(_ctx, batch, request):
        calls.append(request.copy())
        assert request["resume_confirmed_from"] == str(path)
        row = _result(ctx, reason="confirmed_purchase_returned", recovery_of=str(path),
                      purchase_confirmed_before_resume=True)
        _write(batch / "worker_report.json", row)
        return row

    nav.return_race_day.side_effect = RuntimeError("simulated parent interruption after confirmed return")
    with pytest.raises(RuntimeError, match="parent interruption"):
        arc.prepare_arc_skills(ctx, race, None, ctx.root / "arc", navigation_factory=lambda _: nav, worker=close_only)
    saved = _read_stage(ctx)
    recovered = Path(saved["confirmed_recovery_worker"])
    assert recovered.is_dir() and saved["pending_worker"] == str(path)
    nav.return_race_day.side_effect = None
    nav.return_race_day.return_value = "after.png"
    out = arc.prepare_arc_skills(ctx, race, None, ctx.root / "another", navigation_factory=lambda _: nav, worker=close_only)
    assert len(calls) == 1  # no repeated purchase or close-worker dispatch
    assert out["batches"] == [str(recovered / "worker_report.json")]
    assert out["skill_pt_ledger"]["senior_arc"] == 1150
    assert _read_stage(ctx)["status"] == "complete"
    nav.open.assert_not_called()


def test_uncertain_purchase_does_not_get_new_budget(modules, monkeypatch, tmp_path):
    arc, _ = modules
    ctx, race, nav = _stage(tmp_path / "run", arc, monkeypatch)
    path = ctx.root / "pending"
    _pending(ctx, race, path, _result(ctx, ok=False, returned=False,
                                     stage="confirmation_pending", purchase_may_have_occurred=True))
    worker = Mock(side_effect=AssertionError("must not launch a second worker"))
    out = arc.prepare_arc_skills(ctx, race, None, ctx.root / "arc", navigation_factory=lambda _: nav, worker=worker)
    assert out["ok"] is False
    assert _read_stage(ctx)["pending_worker"] == str(path)
    worker.assert_not_called()


@pytest.mark.parametrize("initial,remaining,count,expected_ok,mode,run_style,expected_style", [
    (2800, 1599, 8, False, "speed_only", None, "any"),
    (2800, 1800, 9, False, "speed_only", "front", "front"),
    (510, 399, 1, False, "speed_only", "leader", "leader"),
    (300, 300, 0, True, "speed_only", "leader", "leader"),
    (300, 300, 0, True, "t0_only", None, "leader"),
])
def test_worker_checks_budget_before_any_selection(modules, monkeypatch, tmp_path,
                                                  initial, remaining, count, expected_ok, mode,
                                                  run_style, expected_style):
    _, worker = modules
    root, d1 = tmp_path / "run", tmp_path / "d1"
    root.mkdir(); d1.mkdir()
    _write(root / "progress.json", {"run_session_id": root.name, "device": ENDPOINT, "next_turn": 60})
    files = {}
    for name, payload in {"resolver": {}, "planner": {}, "database": {}, "inventory": {},
                          "plan": _plan(initial, remaining, count)}.items():
        files[name] = root / (name + ".json")
        _write(files[name], payload)

    class FakeDevice:
        def __init__(self, *_a, **_kw): pass
        def connect(self): pass
        def capture(self):
            return {"endpoint": ENDPOINT, "page": "skills", "current_skill_points": initial,
                    "skill_cart_disabled": True}

    ready = {"status": "ready", "plan_path": str(files["plan"]),
             "inventory_path": str(files["inventory"]), "batch_plan_path": str(files["plan"]),
             "target_diagnostic": {}}
    api = SimpleNamespace(Device=FakeDevice, ocr_session=lambda: nullcontext(),
                          prepare=Mock(return_value=ready), validate=lambda *_: (True, "ok"),
                          select=Mock(), complete=Mock(), close=Mock())
    policy = _context(senior={**CAP, "mode": mode})["arc_policy"]
    policy["final_target"] = {"style": "leader"}
    fake_target = SimpleNamespace(policy_from_run=lambda *_: policy,
                                  list_only_policy=worker._target_policy().list_only_policy,
                                  target_context=lambda context, p: {**context, "arc_policy": p},
                                  read_current_stats=lambda *_a, **_kw: {}, validate_target_plan=Mock())
    monkeypatch.setattr(worker, "_target_policy", lambda: fake_target)
    monkeypatch.setattr(worker, "_load_d1", lambda *_a, **_kw: api)
    monkeypatch.setattr(worker, "bind_startup_transport", lambda *_: None)
    monkeypatch.setattr(worker, "apply_race_preference", lambda *_: ready)
    result = worker.run_skill_batch(d1_root=d1, run_root=root, output_dir=root / "out",
        run_style=run_style, year=3, resolver_catalog=files["resolver"],
        planner_catalog=files["planner"], external_skill_db_path=files["database"],
        endpoint=ENDPOINT, execute=True, max_purchase_count=10)
    assert result["ok"] is expected_ok, result
    assert result["context"]["policy"]["trigger_budget"] == 1200
    assert result["context"]["policy"]["max_purchase_count"] == 8
    assert result["context"]["current_race_profile"]["style"] == expected_style
    assert result["context"]["current_race_profile"].get("surface") == ("turf" if mode == "speed_only" else None)
    api.select.assert_not_called()
    api.complete.assert_not_called()
    api.close.assert_not_called()
    if expected_ok:
        assert result["reason"] == "no_suitable_skills"
    else:
        assert result["reason"].endswith("prerace_plan_points_or_count_invalid")


@pytest.mark.parametrize("fallback_mode,directory", [
    ("forward_scroll", "selection_forward"),
    ("cart_reset_forward_scroll", "selection_forward_after_reset_run"),
    ("cart_reset_subset_forward", "selection_subset"),
])
def test_confirmed_fallback_recovers_original_child_only_for_capped_stage(modules, tmp_path,
                                                                       fallback_mode, directory):
    _, worker = modules
    root, source = tmp_path / "run", tmp_path / "run/batch"
    selection_root = source / directory
    child = selection_root / "issued/promotion_plan.final_child.json"
    _write(child, {"expected_remaining_skill_points": 1650})
    race_profile = {"style": "leader", "distance_type": "middle"}
    original = {"run_session_id": root.name, "endpoint": ENDPOINT, "turn_index": 60,
                "context": {"race_profile": race_profile}, "year": 3, "stage": "confirmation_pending",
                "returned": False, "remaining_skill_points": 1650, "selection_fallback_mode": fallback_mode}
    _write(source / "worker_report.json", original)
    final = {"promotion_plan_path": str(child), "promotion_plan_sha256": hashlib.sha256(child.read_bytes()).hexdigest(),
             "final_confirmation_performed": True, "stop_reason": "batch_final_confirmation_probe_complete",
             "actions": ["skill_purchase.final_confirm"], "device_action_count": 1}
    _write(source / "confirmation/final_confirmation_report.json", final)
    progress = {"device": ENDPOINT, "next_turn": 60}
    context = {"year": 3, "race_profile": race_profile}
    confirmed = worker._confirmed_purchase(source, root, progress, context, allow_fallback_selection=True)
    assert confirmed[3] == child.resolve() and confirmed[4] == selection_root.resolve()
    # Original policy retains its legacy path; an unrelated path/mode is not accepted.
    with pytest.raises(ValueError, match="prerace_confirmed_child_missing"):
        worker._confirmed_purchase(source, root, progress, context)
    _write(source / "worker_report.json", {**original, "selection_fallback_mode": "unknown"})
    with pytest.raises(ValueError, match="prerace_confirmed_child_missing"):
        worker._confirmed_purchase(source, root, progress, context, allow_fallback_selection=True)
