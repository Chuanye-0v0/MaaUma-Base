"""Offline race routing for user-selected dates and manual handoffs."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import config, larc_manual_handoff as manual, runtime_control
        from scripts import larc_autonomy_support_skills as mid, larc_autonomy_arc_skills as arc
        from scripts.larc_run_route_parts import races
        from scripts.larc_run_route_parts.state import REOBSERVE
        yield NS(**locals())


def skill_list(name):
    return {"id": name, "name": name, "through": 1, "avoid": ["cn:耳边风"],
            "tiers": [{"skills": ["cn:" + name, "cn:耳边风"]}, {"skills": ["cn:末脚"]}]}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def run(api, tmp_path, monkeypatch):
    root = tmp_path / "run"
    progress = {"run_session_id": root.name, "device": "127.0.0.1:16448", "next_turn": 42}
    write(root / "progress.json", progress)
    ctx = NS(root=root, run_id=root.name, progress=progress, allow_fixed_races=True,
             allow_adaptations=False, batch_limit=72, prerace_skill_enabled=True,
             d1_skill_root=tmp_path / "unused", external_skill_db_path=tmp_path / "unused.json")
    nav = Mock()
    nav.open.return_value = True
    nav.return_race_day.return_value = "race.png"
    worker = Mock(return_value={"ok": True, "stage": "complete", "selected_action_ids": [],
                                "before": {"current_skill_points": 480}, "remaining_skill_points": 480})
    original = api.mid.prepare_race_day_skills
    monkeypatch.setattr(api.mid, "prepare_race_day_skills",
                        lambda *args: original(*args, navigation_factory=lambda _: nav, worker=worker))
    legacy = Mock(return_value={"ok": True, "status": "complete"})
    fixed = Mock(return_value=(True, "ready"))
    date = {"year_index": 2, "month": 10, "half": "first"}
    race = {"status": "verified", "period": {"status": "verified", "value": date},
            "target_id": "larc_arc_participation"}
    settings = {"enabled": True, "interval_enabled": False, "mode": "allowlist_v1",
                "dates": [{**date, "skill_list": skill_list("速度之星"), "max_cost": 350}],
                "before_race": {"enabled": True, "skill_list": skill_list("弯道恢复○"), "min_discount": 75}}
    policy = {"enabled": True, "mode": "tiered_ladder", "ladder": {"tiers": [{"id": "T0", "skills": ["末脚"]}]},
              "stage_policy": {"classic_arc": {"mode": "allowlist"}, "senior_arc": {"mode": "full"}}}

    def goal(_):
        return NS(skill_timing=api.config.SkillTiming.from_dict({"mid_skill_learning": settings,
                                                               "arc_policy": policy}))

    def manual_check(context, *_):
        api.manual.checkpoint(context, race)
        return race

    hooks = NS(_is_larc_exchange_hub=lambda _: False, _cut_screening=lambda _: False,
               _manual_race_checkpoint=manual_check, _ss_sieve_config=lambda *_: None,
               load_goal_config=goal, read_larc_race_day_context=lambda *_, **kw: race,
               prepare_arc_skills=legacy, _run_fixed_race=fixed)
    routing = NS(ctx=ctx, hooks=hooks, output=root / "route", summary={"consumed_turns_this_run": 0},
                 save_summary=Mock(), wait_budget=Mock())
    page = NS(index=0, reason="race_day_main_menu", decision={}, report={"step_reports": []})

    def step():
        page.index += 1
        assert api.races.handle_race_day(routing, page) is api.REOBSERVE

    def configure(year):
        date["year_index"] = year
        settings["dates"][0]["year_index"] = year
        race["target_id"] = "larc_arc_participation" if year == 2 else "larc_final_arc_top5"

    return NS(**locals())


@pytest.mark.parametrize("year", [2, 3])
def test_date_owns_both_observations_even_with_an_active_legacy_policy(run, year):
    run.configure(year)
    if year == 3:
        run.worker.return_value.update(learning_result={"ok": True}, selected_action_ids=["cn:速度之星"],
                                       remaining_skill_points=300, returned=True)
    run.step()
    run.nav.open.assert_called_once()
    assert run.nav.open.call_args.kwargs["expected_race"] == run.race
    run.fixed.assert_not_called()
    ledger = json.loads((run.root / "session/larc_support_skill_startup.json").read_text(encoding="utf-8"))
    assert ledger["trigger_reasons"] == [f"date:{year}-10-first"]
    assert ledger["early_skill_allowlist"] == ["cn:速度之星"]
    assert ledger["options"]["max_cost"] == 350
    assert ledger["options"]["min_discount"] == 10
    if year == 3:
        assert ledger["purchase_history"][0]["spent_pt"] == 180
    run.step()
    run.fixed.assert_called_once()
    run.worker.assert_called_once()
    run.legacy.assert_not_called()


@pytest.mark.parametrize("case", ["all_banned", "unset", "no_budget", "missing_button", "startup_only"])
def test_no_fallback_if_date_cannot_buy(run, case):
    entry = run.settings["dates"][0]
    if case == "all_banned":
        entry["skill_list"]["avoid"].append("cn:速度之星")
    elif case == "unset":
        entry.pop("skill_list")
    elif case == "no_budget":
        entry["spend_percent"] = 0
    elif case == "missing_button":
        run.nav.open.return_value = False
    else:
        run.ctx.prerace_skill_enabled = False
    run.step()
    run.fixed.assert_called_once()
    run.legacy.assert_not_called()
    run.worker.assert_not_called()
    assert run.nav.open.call_count == int(case == "missing_button")


@pytest.mark.parametrize("year", [2, 3])
@pytest.mark.parametrize("dated", [False, True])
def test_manual_date_precedes_both_owners_and_remains_acknowledged(api, run, year, dated):
    run.configure(year)
    if not dated:
        run.settings["dates"] = []
    api.manual.save_options(run.root, {"dates": [run.date]})
    with pytest.raises(api.runtime_control.RunStopped):
        run.step()
    pause = api.manual.snapshot(run.root)
    assert pause["stage"] == "date" and pause["can_resume"]
    run.fixed.assert_not_called()
    api.manual.acknowledge(run.root, run.progress["device"], pause_id=pause["pause_id"], explicit=True)
    run.step()
    run.fixed.assert_called_once()
    run.legacy.assert_not_called()
    run.nav.open.assert_not_called()


def test_legacy_support_check_does_not_run_on_an_acknowledged_home_date(api, run, monkeypatch):
    date = {"year_index": 2, "month": 7, "half": "first"}
    period = {"status": "verified", "value": date}
    api.manual.save_options(run.root, {"dates": [date]})
    with pytest.raises(api.runtime_control.RunStopped):
        api.manual.checkpoint(run.ctx, period=period)
    api.manual.acknowledge(run.root, run.progress["device"], explicit=True,
                           pause_id=api.manual.snapshot(run.root)["pause_id"])
    timing = api.config.SkillTiming.from_dict({"early_required": {"speed": 1},
                                              "early_skill_allowlist": ["cn:速度之星"]})
    monkeypatch.setattr(api.mid, "load_goal_config", lambda _: NS(skill_timing=timing))
    provider = {"larc_period": period, "state_context": {"current_stats": {"skill_pt": 420}}}
    result = api.mid.prepare_support_skills(run.ctx, "home.png", provider, run.root / "visit",
                                            navigation_factory=lambda _: run.nav, worker=run.worker)
    assert result == (None, "home.png", provider)
    run.nav.open.assert_not_called()
    run.worker.assert_not_called()


@pytest.mark.parametrize("year", [2, 3])
def test_generic_important_race_does_not_take_over_an_undated_arc(run, year):
    run.configure(year)
    run.settings["dates"][0]["half"] = "second"
    run.step()
    run.fixed.assert_called_once()
    run.legacy.assert_called_once()
    run.nav.open.assert_not_called()


def test_other_fixed_race_date_without_generic_or_legacy_learning(run):
    run.date.update(month=5, half="second")
    run.race["target_id"] = "larc_japan_derby_top3"
    run.settings["dates"][0].update(run.date)
    run.settings.pop("before_race")
    run.policy["enabled"] = False
    run.step()
    run.step()
    run.worker.assert_called_once()
    run.legacy.assert_not_called()
    run.fixed.assert_called_once()


def test_completed_legacy_scan_without_purchase_does_not_reopen_for_date(run):
    write(run.root / "session/larc_arc_skills.json", {"run_session_id": run.root.name,
          "device": run.progress["device"], "stages": {"2": {"status": "complete",
          "degraded_skipped": True, "turn_index": 42, "race_context": run.race, "batches": []}}})
    run.step()
    run.fixed.assert_called_once()
    run.nav.open.assert_not_called()
    run.worker.assert_not_called()
    run.legacy.assert_not_called()


def test_pending_senior_receipt_preempts_date_and_no_second_cart_is_opened(api, run, monkeypatch):
    run.configure(3)
    prior = run.root / "prior"
    write(prior / "worker_report.json", {"ok": True, "stage": "complete", "returned": True,
          "purpose": "prerace", "run_session_id": run.root.name, "endpoint": run.progress["device"],
          "turn_index": 42, "year": 3, "before": {"current_skill_points": 1800},
          "selected_action_ids": ["already-paid"], "remaining_skill_points": 1700})
    write(run.root / "session/larc_arc_skills.json", {"run_session_id": run.root.name,
          "device": run.progress["device"], "stages": {"3": {"status": "pending", "request": {"year": 3},
          "pending_worker": str(prior), "turn_index": 42, "race_context": run.race, "batches": []}}})
    original = api.arc.prepare_arc_skills
    monkeypatch.setattr(api.arc, "load_goal_config", run.goal)
    monkeypatch.setattr(api.arc, "prepare_arc_skills",
                        lambda *args: original(*args, navigation_factory=lambda _: run.nav, worker=run.worker))
    recovered = api.arc.resume_arc_skill_learning(run.ctx, run.root / "recovery")
    assert recovered["purchased_count"] == 1 and recovered["remaining_skill_points"] == 1700
    run.step()
    run.nav.return_race_day.assert_called_once()
    run.fixed.assert_called_once()
    run.worker.assert_not_called()
    run.nav.open.assert_not_called()
    run.legacy.assert_not_called()
