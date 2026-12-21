"""Mid-career date, action and race plans, without a device or live profile."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports

BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
MONDAY = {"year_index": 2, "month": 5, "half": "second"}
G1 = {"year_index": 2, "month": 4, "half": "first"}


def selected(name, through=1):
    return {"id": name, "name": name, "through": through, "avoid": ["cn:耳边风"],
            "tiers": [{"id": "fast", "label": "必学", "skills": ["cn:" + name, "cn:耳边风"]},
                      {"id": "extra", "label": "备选", "skills": ["cn:直线能手"]}]}


def options():
    return {"enabled": True, "interval_enabled": False, "interval_turns": 4, "mode": "allowlist_v1",
            "min_discount": 20, "max_cost": 180, "spend_percent": 50,
            "before_race": {"enabled": True, "skill_list": selected("弯道恢复○")},
            "dates": [{**MONDAY, "skill_list": selected("速度之星", 2), "min_discount": 5,
                       "spend_percent": 85, "max_cost": 320}]}


@pytest.fixture(scope="module")
def api():
    with backend_imports(BACKEND):
        from core.auto_trainer import config, larc_manual_handoff as manual, skill_schedule as schedule
        from core.auto_trainer import larc_support_skill_startup as startup
        from core.career_workflow_library_v2_parts import compiler, recipes
        from scripts import larc_autonomy_support_skills as outer, larc_autonomy_arc_skills as arc
        return_api = SimpleNamespace(**locals())
        yield return_api


def test_only_explicit_times_are_active_for_new_or_dated_plans(api):
    for raw in (None, {"enabled": True}, {"enabled": True, "dates": [MONDAY]},
                {"enabled": True, "dates": [MONDAY], "interval_turns": 6}):
        settings=api.startup.new_mid_skill_learning(raw)
        assert settings["interval_enabled"] is False
        assert not api.schedule.trigger_reasons(settings, {}, 1, G1)
    explicit=api.startup.new_mid_skill_learning({"enabled":True, "interval_enabled":True, "interval_turns":9})
    assert api.schedule.trigger_reasons(explicit, {}, 1, G1)==["interval"]
    legacy=api.startup.normalize_mid_skill_learning({"enabled":True, "interval_turns":9})
    assert legacy["interval_enabled"] and legacy["interval_turns"]==9


def test_new_plan_is_not_enabled_by_a_card_and_old_names(api):
    from core.career_panel_presets import sanitize_settings
    config={"with_ramonu":True,"early_skill_allowlist":["cn:弧线大师"],
            "setup":{"character_id":"101001","character_name":"大树快车","support_deck":7}}
    current=sanitize_settings(config,new_configuration=True)
    assert not current["mid_skill_learning"]["enabled"]
    assert not current["mid_skill_learning"]["interval_enabled"]
    assert current["early_skill_allowlist"]==config["early_skill_allowlist"]
    assert sanitize_settings(config,new_configuration=False)["mid_skill_learning"]["enabled"]


@pytest.fixture
def folder(api, tmp_path, monkeypatch):
    root = tmp_path / "arc"
    (root / "session").mkdir(parents=True)
    progress = {"device": "127.0.0.1:16416", "run_session_id": root.name, "next_turn": 34}
    (root / "progress.json").write_text(json.dumps(progress), encoding="utf-8")
    ctx = SimpleNamespace(root=root, run_id=root.name, progress=progress, allow_fixed_races=True,
                          d1_skill_root=tmp_path / "bridge", external_skill_db_path=tmp_path / "db.json")
    nav = Mock()
    nav.open.return_value = True
    nav.return_race_day.return_value = "race.png"
    worker = Mock(return_value={"ok": True, "stage": "complete", "reason": "no_suitable_skills",
                                "before": {"current_skill_points": 420}, "remaining_skill_points": 420,
                                "selected_action_ids": [], "returned": False})
    source = {"larc_period": {"value": G1, "status": "verified"},
              "state_context": {"current_stats": {"skill_pt": 420}}}
    nav.return_menu.return_value = ("home.png", source)
    packet = SimpleNamespace(to_dict=lambda: {}, visible_text="")
    monkeypatch.setattr(api.outer, "FrameSafetyAnalyzer", lambda: SimpleNamespace(analyze=lambda _: packet))
    return SimpleNamespace(ctx=ctx, root=root, source=source, nav=nav, worker=worker,
                           ledger=root / "session/larc_support_skill_startup.json",
                           status=root / "session/mid_skill_learning_status.json")


def goal(api, cfg, *, shared=True, custom_races=()):
    timing = {"mid_skill_learning": cfg, "min_pt": 60}
    if shared:
        timing["shared_skill_lists"] = {"mid": selected("弧线大师")}
    return SimpleNamespace(skill_timing=api.config.SkillTiming.from_dict(timing), custom_races=custom_races)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def prerace(api, folder, cfg, *, target="larc_japan_derby_top3", period=MONDAY):
    race = {"target_id": target, "status": "verified", "period": {"status": "verified", "value": period}}
    return api.outer.prepare_race_day_skills(folder.ctx, goal(api, cfg, shared=False), "race.png", race,
        folder.root / "out", navigation_factory=lambda _: folder.nav, worker=folder.worker)


def test_mid_only_and_date_override_preserve_interval_and_date_limits(api):
    cfg = options()
    cfg["interval_enabled"] = True
    timing = goal(api, cfg).skill_timing
    original = deepcopy(timing)
    dated = api.schedule.for_node(timing, MONDAY, before_race=True)
    assert dated.early_skill_allowlist == ["cn:速度之星", "cn:直线能手"]
    assert timing == original and timing.early_skill_allowlist == ["cn:弧线大师"]
    prefs = api.startup.execution_options(dated, period=MONDAY, before_race=True)
    assert (prefs["max_cost"], prefs["min_discount"], prefs["spend_fraction"]) == (320, 5, .85)
    reasons = api.startup.due_reasons({}, {"enabled": True}, run_id="unit", turn=34, points=420,
                                     timing=dated, period=MONDAY, race_id="derby")
    assert reasons == ["date:2-05-second", "race:2-05-second:derby", "interval"]
    assert not api.startup.due_reasons({"last_checked_turn": 34}, {"enabled": True}, run_id="unit",
        turn=34, points=420, timing=dated, period=MONDAY, race_id="derby")
    assert api.schedule.for_node(timing, G1, before_race=True).early_skill_allowlist == ["cn:弯道恢复○"]
    assert api.schedule.for_node(timing, G1).early_skill_allowlist == ["cn:弧线大师"]


def test_date_only_plan_no_default_can_start_and_others_wait(api, folder, monkeypatch):
    cfg = options()
    cfg.pop("before_race")
    scenario = goal(api, cfg, shared=False)
    monkeypatch.setattr(api.outer, "load_goal_config", lambda _: scenario)
    visit = lambda: api.outer.prepare_support_skills(folder.ctx, "home.png", folder.source, folder.root / "out",
        navigation_factory=lambda _: folder.nav, worker=folder.worker)
    assert visit()[0] is None and read(folder.status)["reason"] == "node_wait"
    folder.source["larc_period"]["value"] = MONDAY
    assert visit()[0]["visited"]
    ledger = read(folder.ledger)
    assert ledger["early_skill_allowlist"] == ["cn:速度之星", "cn:直线能手"]
    assert ledger["options"]["max_cost"] == 320
    assert ledger["checked_dates"] == ["2-05-second"]
    assert visit()[0] is None
    folder.worker.assert_called_once()


def test_empty_date_snapshot_never_reverts_to_common_or_race_list(api, folder, monkeypatch):
    cfg = options()
    cfg["interval_enabled"] = True
    cfg["dates"][0]["skill_list"]["avoid"].extend(["cn:速度之星", "cn:直线能手"])
    monkeypatch.setattr(api.outer, "load_goal_config", lambda _: goal(api, cfg))
    folder.source["larc_period"]["value"] = MONDAY
    result, _, _ = api.outer.prepare_support_skills(folder.ctx, "home.png", folder.source,
        folder.root / "out", navigation_factory=lambda _: folder.nav, worker=folder.worker)
    assert result["status"] == "early_skill_allowlist_empty"
    folder.worker.assert_not_called()
    folder.nav.open.assert_not_called()


def test_manual_handoff_wins_even_after_ack(api, folder, monkeypatch):
    monkeypatch.setattr(api.manual, "snapshot", lambda *_: {"status": "acknowledged",
                                                             "acknowledged_dates": ["2-05-second"]})
    assert prerace(api, folder, options()) is None
    assert read(folder.status)["reason"] == "manual_handoff"
    folder.nav.open.assert_not_called()


@pytest.mark.parametrize("target", ["larc_japan_derby_top3", "larc_takarazuka_top3",
                                    "larc_niel_participation", "larc_foy_participation"])
def test_fixed_races_use_mid_owner_and_only_one_visit(api, folder, target):
    cfg = options()
    cfg["dates"] = []
    result = prerace(api, folder, cfg, target=target)
    assert result["visited"] and result["before_skill_pt"] == 420
    ledger = read(folder.ledger)
    assert ledger["early_skill_allowlist"] == ["cn:弯道恢复○"]
    assert ledger["race_day"] and ledger["min_pt"] == 60
    assert ledger["checked_races"] == ["2-05-second:" + target]
    assert prerace(api, folder, cfg, target=target) is None
    folder.worker.assert_called_once()
    folder.nav.return_race_day.assert_called_once()
    folder.nav.return_menu.assert_not_called()


@pytest.mark.parametrize("target", ["larc_arc_participation","larc_final_arc_top5","participate_in_debut_race",None])
def test_special_and_unknown_races_keep_previous_owners(api, folder, target):
    assert prerace(api, folder, options(), target=target) is None
    folder.nav.open.assert_not_called()


def test_unavailable_fixed_skill_entry_does_not_interrupt_race(api, folder):
    folder.nav.open.return_value = False
    result = prerace(api, folder, options())
    assert result["visited"] is False and result["status"] == "entry_unverified"
    folder.worker.assert_not_called()
    folder.nav.return_race_day.assert_not_called()


def test_calendar_g1_takes_precedence_over_interval(api, folder, monkeypatch):
    cfg = options()
    cfg["interval_enabled"] = True
    race_id = "race.1005.classic.04.first"
    monkeypatch.setattr(api.outer, "load_goal_config", lambda _: goal(api, cfg, custom_races=[race_id]))
    report, _, _ = api.outer.prepare_support_skills(folder.ctx, "home.png", folder.source, folder.root / "out",
        navigation_factory=lambda _: folder.nav, worker=folder.worker)
    assert report["visited"]
    ledger = read(folder.ledger)
    assert ledger["early_skill_allowlist"] == ["cn:弯道恢复○"]
    assert ledger["trigger_reasons"] == ["race:2-04-first:" + race_id, "interval"]


def test_cut_recipe_without_common_binding_preserves_dates_and_legacy_list(api, monkeypatch):
    from core import career_access
    monkeypatch.setattr(career_access, "advanced_available", lambda: True)
    from core.auto_trainer.larc_strategy_versions import CURRENT_REVISION
    cfg = options()
    recipe = {"setup": {"character_id":"101001","character_name":"大树快车","support_deck":7},
              "larc_policy":{"variant":"baseline","revision":CURRENT_REVISION},
              "early_skill_allowlist": ["弧线大师"], "mid_skill_learning": cfg}
    doc = api.compiler.compile_v2_document(dict(id="abc",name="example",recipe=recipe), "cut_preserve")
    saved = doc["policies"]["default"]["cut_options"]
    assert saved["mid_skill_learning"]["dates"][0]["skill_list"]["through"] == 2
    extracted, _, _ = api.recipes._extract_cut_phase_recipe_and_params(saved)
    assert extracted["mid_skill_learning"]["before_race"]["skill_list"]["id"] == "弯道恢复○"
    assert extracted["early_skill_allowlist"] == ["弧线大师"]


def test_unbound_time_only_legacy_settings_are_unchanged(api):
    timing = api.startup.normalize_mid_skill_learning({"enabled": True, "dates": [MONDAY]})
    assert timing["dates"] == [MONDAY] and "before_race" not in timing
    assert api.schedule.select_node(timing, MONDAY) == MONDAY
    assert api.schedule.trigger_reasons(timing, {}, 1, G1, race_day=True) == []
    limits = api.startup.execution_options(SimpleNamespace(mid_skill_learning=timing), period=MONDAY)
    assert (limits["max_skills"], limits["reserve_pt"]) == (48, 0)


@pytest.mark.parametrize("key,value", [("max_skills", -1), ("max_skills", 49), ("max_skills", True),
                                       ("reserve_pt", -1), ("reserve_pt", 1.2), ("reserve_pt", False)])
def test_reject_invalid_mid_limits_at_all_entry_points(api, key, value):
    with pytest.raises(ValueError, match=key):
        api.startup.startup_options({key: value})
    for cfg in ({key: value}, {"dates": [{**MONDAY, key: value}]}):
        with pytest.raises(ValueError, match=key):
            api.config.SkillTiming.from_dict({"mid_skill_learning": cfg})


def test_date_caps_override_independently_and_zero_is_explicit(api, folder):
    cfg = options()
    cfg.update(max_skills=2, reserve_pt=155)
    cfg["dates"][0]["max_skills"] = 1
    cfg["dates"].append({**G1, "reserve_pt": 0})
    timing = goal(api, cfg).skill_timing
    first = api.startup.execution_options(timing, period=G1)
    assert (first["max_skills"], first["reserve_pt"]) == (2, 0)
    assert prerace(api, folder, cfg)["visited"]
    ledger = read(folder.ledger)
    assert (ledger["options"]["max_skills"], ledger["options"]["reserve_pt"]) == (1, 155)
    assert folder.worker.call_args.args[2]["max_purchase_count"] == 1
    assert "reserve_pt" not in cfg["dates"][0]


@pytest.mark.parametrize("limit", [{"max_skills": 0}, {"reserve_pt": 420}, {"reserve_pt": 999}])
def test_empty_allowance_skips_navigation_and_purchase(api, folder, monkeypatch, limit):
    cfg = options()
    cfg["dates"][0].update(limit)
    folder.source["larc_period"]["value"] = MONDAY
    monkeypatch.setattr(api.outer, "load_goal_config", lambda _: goal(api, cfg))
    api.outer.prepare_support_skills(folder.ctx, "home.png", folder.source, folder.root / "out",
                                    navigation_factory=lambda _: folder.nav, worker=folder.worker)
    assert read(folder.status)["status"] == "skipped"
    folder.nav.open.assert_not_called()
    folder.worker.assert_not_called()


def test_fixed_race_owner_reobserves_after_visit_before_entering_race(api, folder, monkeypatch):
    from scripts.larc_run_route_parts import races
    from scripts.larc_run_route_parts.state import REOBSERVE
    cfg = options()
    scenario = goal(api, cfg, shared=False)
    race = {"status": "verified", "target_id": "larc_japan_derby_top3",
            "period": {"status": "verified", "value": MONDAY}}
    visits = []
    owner = api.outer.prepare_race_day_skills
    def visit(*args):
        visits.append("check")
        return owner(*args, navigation_factory=lambda _: folder.nav, worker=folder.worker)
    monkeypatch.setattr(api.outer, "prepare_race_day_skills", visit)
    monkeypatch.setattr(api.manual, "checkpoint", lambda *_: visits.append("handoff"))
    folder.ctx.allow_adaptations = False
    folder.ctx.batch_limit = 72
    hooks = SimpleNamespace(_is_larc_exchange_hub=lambda _: False, _cut_screening=lambda _: False,
                            _manual_race_checkpoint=lambda *_: race, _ss_sieve_config=lambda *_: None,
                            load_goal_config=lambda _: scenario, read_larc_race_day_context=lambda *_,**kw: race,
                            _run_fixed_race=Mock(return_value=(True, "ready")))
    routing = SimpleNamespace(ctx=folder.ctx, hooks=hooks, output=folder.root / "route",
                              summary={"consumed_turns_this_run": 0}, save_summary=Mock(), wait_budget=Mock())
    page = SimpleNamespace(index=1, reason="race_day_main_menu", decision={}, report={"step_reports": []})
    assert races.handle_race_day(routing, page) is REOBSERVE
    assert visits == ["handoff", "check"]
    hooks._run_fixed_race.assert_not_called()
    page.index += 1
    assert races.handle_race_day(routing, page) is REOBSERVE
    hooks._run_fixed_race.assert_called_once()
    folder.worker.assert_called_once()


def test_fixed_race_confirmed_purchase_resume_only_closes_and_returns(api, folder, monkeypatch):
    ledger = {"run_session_id": folder.ctx.run_id, "status": "pending_purchase", "race_day": True,
              "target": {"mode": "allowlist_v1"}, "pending_worker_root": str(folder.root / "worker"),
              "trigger_reasons": ["date:2-05-second", "race:2-05-second:larc_japan_derby_top3"]}
    folder.ledger.write_text(json.dumps(ledger), encoding="utf-8")
    proof = {"worker_root": ledger["pending_worker_root"], "remaining_skill_points": 123,
             "learned_skill_ids": ["cn:速度之星"], "ownership": {"owned_skill_ids": ["cn:速度之星"]}}
    monkeypatch.setattr(api.outer, "confirmed_startup_learning", lambda *_: proof)
    for _ in range(2):
        assert api.outer.resume_support_skill_completion(folder.ctx, folder.root / "return",
            navigation_factory=lambda _: folder.nav) is None
    assert read(folder.ledger)["checked_dates"] == ["2-05-second"]
    assert read(folder.ledger)["last_checked_turn"] == folder.ctx.progress["next_turn"]
    folder.nav.open.assert_not_called()
    folder.nav.return_race_day.assert_called_once()
