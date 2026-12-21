"""Offline coverage for shared list snapshots across Pacer workflows and D1."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from _backend_isolation import backend_imports

BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
ENDPOINT = "127.0.0.1:16416"


@pytest.fixture(scope="module")
def api():
    with backend_imports(BACKEND):
        from core import career_panel_presets, cut_panel_presets, shared_skill_list
        from core.auto_trainer import (config, cut_farming, larc_strategy_versions, larc_support_skill_startup,
                                       larc_target_skills)
        from core import career_workflow_library_v2 as library
        from scripts import (career_sieve_cycle, career_batch_runtime, career_workflow_runtime,
                             larc_d1_prerace_skill_worker, larc_panel_setup,
                             larc_umaa_cut, larc_umaa_host, cut_farming as cut_runner)
        yield SimpleNamespace(**locals())


def snapshot(through=2):
    return {"id": "shared", "name": "中距离", "through": through,
            "tiers": [{"id": "first", "label": "必学", "skills": ["cn:弧线大师", "cn:耳边风"]},
                      {"id": "second", "label": "优先", "skills": ["cn:速度之星", "cn:弧线大师"]},
                      {"id": "third", "label": "补充", "skills": ["cn:直线能手"]}],
            "avoid": ["cn:耳边风"]}


def build(api):
    shared = {k: snapshot(n) for k, n in (("mid", 1), ("classic_arc", 2), ("senior_arc", 1), ("terminal", 3))}
    return {"id": "A", "name": "中距离", "recipe": {
        "setup": {"character_id": "101001", "character_name": "大树快车", "support_deck": 7},
        "larc_policy": {"variant": "baseline", "revision": api.larc_strategy_versions.CURRENT_REVISION},
        "early_skill_allowlist": ["cn:不屈之心"],
        "mid_skill_learning": {"enabled": True, "dates": [{"year_index": 1, "month": 10, "half": "first"}]},
        "arc_policy": {"enabled": True, "classic_only": True, "classic_allowlist": ["cn:不屈之心"],
                       "mode": "tiered_ladder", "ladder": {"tiers": [{"id": "T0", "skills": ["cn:不屈之心"]}]},
                       "stage_policy": {"classic_arc": {"mode": "allowlist", "min_discount_percent": 0},
                                        "senior_arc": {"mode": "full", "reserve_pt": 575},
                                        "terminal": {"mode": "full_ladder"}}},
        "shared_skill_lists": shared}}


def names(resolved):
    return [s for t in resolved["ladder"]["tiers"] for s in t["skills"]]


@pytest.fixture
def advanced(api, monkeypatch):
    from core import career_access
    monkeypatch.setattr(career_access,"advanced_available",lambda: True)
    monkeypatch.setattr(career_access,"advanced_mounted",lambda: True)


@pytest.mark.parametrize("mode", ["direct_career", "parent_career", "ss_sieve_cycle", "ace_career_cycle",
                                  "cut_preserve", "cut_then_career"])
def test_v2_compile_keeps_all_stages_without_rewriting_recipe(api, mode, request):
    if mode not in ("direct_career","parent_career"):
        request.getfixturevalue("advanced")
    src = build(api)
    before = deepcopy(src)
    workflow = api.library.compile_v2_document(src, mode)
    policy = workflow["policies"]["default"]
    if mode != "cut_preserve":
        options = policy["career_options"]
        assert options["shared_skill_lists"] == before["recipe"]["shared_skill_lists"]
        assert options["early_skill_allowlist"] == ["cn:不屈之心"]
    if mode.startswith("cut_"):
        options = policy["cut_options"]
        assert options["mid_skill_learning"]["enabled"]
        assert options["shared_skill_lists"] == before["recipe"]["shared_skill_lists"]
    assert src == before


def test_save_round_trip_and_frozen_run(api, tmp_path):
    store = api.library.BuildLibraryStore(tmp_path)
    library = {"schema_version": api.library.SCHEMA_V2, "revision": 0, "selected_build_id": "A",
               "selected_mode_id": "direct_career", "builds": [build(api)]}
    mid = library["builds"][0]["recipe"]["mid_skill_learning"]
    mid.update(max_skills=2, reserve_pt=130)
    mid["dates"][0].update(max_skills=1, reserve_pt=320, min_discount=30)
    store.save(library)
    options = store.resolve("direct_career", build_id="A")["policies"]["default"]["career_options"]
    settings = api.career_panel_presets.sanitize_settings(options, tmp_path, new_configuration=True)
    root = api.larc_panel_setup.create_panel_run(device_port=16416, targets=settings["targets"],
            runs_dir=tmp_path / "runs", larc_policy=settings["larc_policy"], arc_policy=settings["arc_policy"],
            early_skill_allowlist=settings["early_skill_allowlist"], mid_skill_learning=settings["mid_skill_learning"])
    api.career_panel_presets.save_new_run(root, ENDPOINT, settings, {})
    settings["shared_skill_lists"]["classic_arc"]["through"] = 1
    settings["mid_skill_learning"]["dates"][0].update(max_skills=9, reserve_pt=0)
    reloaded = api.larc_umaa_host.PacerHost.settings(None, root)
    assert reloaded["shared_skill_lists"]["classic_arc"]["through"] == 2
    assert reloaded["early_skill_allowlist"] == ["cn:不屈之心"]
    goal = api.config.load_goal_config(root / "goal.json")
    assert goal.skill_timing.early_skill_allowlist == ["cn:弧线大师"]
    assert goal.skill_timing.mid_skill_learning["mode"] == "allowlist_v1"
    assert goal.skill_timing.mid_skill_learning["dates"][0]["month"] == 10
    frozen = goal.skill_timing.mid_skill_learning
    assert (frozen["max_skills"], frozen["reserve_pt"]) == (2, 130)
    assert frozen["dates"] == mid["dates"] == reloaded["mid_skill_learning"]["dates"]
    assert "max_skills" not in goal.skill_timing.arc_policy["stage_policy"]["terminal"]
    assert api.config.UGParentGoal.from_dict(goal.to_dict()).skill_timing == goal.skill_timing
    assert_bound(api, root)


def assert_bound(api, root):
    driver = api.larc_d1_prerace_skill_worker._target_policy()
    policy = driver.policy_from_run(root)
    outer = api.config.load_goal_config(root / "goal.json").skill_timing.arc_policy
    assert policy == outer
    classic = driver.list_only_policy(policy, year=2)
    senior = driver.list_only_policy(policy, year=3)
    terminal = driver.list_only_policy(policy, terminal=True)
    assert names(classic) == ["cn:弧线大师", "cn:速度之星"]
    assert names(senior) == ["cn:弧线大师"]
    assert names(terminal) == ["cn:弧线大师", "cn:速度之星", "cn:直线能手"]
    assert classic["stage_policy"]["classic_arc"]["allowed_tiers"] == ["first", "second"]
    assert senior["stage_policy"]["senior_arc"]["reserve_pt"] == 575
    assert len(policy["shared_skill_lists"]["mid"]["tiers"]) == 3
    assert "classic_only" not in classic and "cn:耳边风" in terminal["ladder"]["avoid"]
    assert names(driver.list_only_policy(driver.target_context({}, classic)["arc_policy"], year=2)) == names(classic)


@pytest.mark.parametrize("mode", ["ace_career_cycle", "ss_sieve_cycle"])
def test_restarted_attempts_read_same_batch_snapshot(api, tmp_path, mode, advanced):
    doc = api.library.compile_v2_document(build(api), mode)
    batch, cfg = api.career_sieve_cycle.create_sieve_batch(tmp_path, ENDPOINT, doc)
    doc["policies"]["default"]["career_options"]["shared_skill_lists"]["terminal"]["through"] = 1
    for _ in range(2):
        session = api.cut_farming.CutSession(batch, cfg)
        root = api.career_sieve_cycle._ordinary_attempt(session, ENDPOINT)
        assert_bound(api, root)


def test_cut_uses_only_selected_mid_list_and_ignores_old_templates(api, tmp_path, advanced):
    options = api.library.compile_v2_document(build(api), "cut_preserve")["policies"]["default"]["cut_options"]
    clean = api.cut_panel_presets.sanitize_settings(options, ENDPOINT)
    cfg = api.cut_farming.CutFarmingConfig("101001", device_port=16416, support_deck=7)
    batch = api.larc_umaa_cut.create_batch(tmp_path, cfg, mid_skill_learning=clean["mid_skill_learning"],
                                          shared_skill_lists=clean["shared_skill_lists"])
    session = api.cut_farming.CutSession(batch, cfg)
    root = api.cut_runner.make_attempt(session)
    goal = api.config.load_goal_config(root / "goal.json")
    assert goal.skill_timing.early_skill_allowlist == ["cn:弧线大师"]
    assert list(goal.skill_timing.arc_policy["shared_skill_lists"]) == ["mid"]
    assert goal.skill_timing.mid_skill_learning["enabled"]
    raw = json.loads((root / "goal.json").read_text(encoding="utf-8"))
    api.shared_skill_list.bind_cut_skills(raw["skill_timing"], {})
    assert "shared_skill_lists" not in raw["skill_timing"]


def test_bound_empty_list_never_falls_back_to_old_list(api):
    data = build(api)["recipe"]
    for scope in data["shared_skill_lists"].values():
        scope["avoid"].extend(["cn:弧线大师", "cn:速度之星", "cn:直线能手"])
    timing = api.config.SkillTiming.from_dict(data)
    assert not api.larc_support_skill_startup.startup_target(None, "fixture", timing)["enabled"]
    for kwargs in ({"year": 2}, {"year": 3}, {"terminal": True}):
        policy = api.larc_target_skills.list_only_policy(timing.arc_policy, **kwargs)
        assert not policy["enabled"] and policy["skip_reason"] == "skill_list_empty"


def test_single_override_preserves_legacy_lists_and_explicit_switch(api):
    data = build(api)["recipe"]
    data["shared_skill_lists"] = {"senior_arc": snapshot()}
    data["arc_policy"]["stage_policy"]["senior_arc"] = {"mode": "skip"}
    timing = api.config.SkillTiming.from_dict(data)
    assert timing.early_skill_allowlist == ["cn:不屈之心"]
    assert names(api.larc_target_skills.list_only_policy(timing.arc_policy, year=2)) == ["cn:不屈之心"]
    assert names(api.larc_target_skills.list_only_policy(timing.arc_policy, terminal=True)) == ["cn:不屈之心"]
    assert api.larc_target_skills.list_only_policy(timing.arc_policy, year=3)["skip_reason"] == "skipped_by_stage_policy"


def test_tight_senior_setting_and_legacy_bans_are_preserved(api):
    data = build(api)["recipe"]
    data["shared_skill_lists"]["senior_arc"] = snapshot(3)
    data["arc_policy"]["stage_policy"]["senior_arc"] = {"mode": "t0_only"}
    data["arc_policy"]["ladder"]["avoid"] = ["cn:弧线大师"]
    policy = api.larc_target_skills.policy_from_timing(data)
    senior = api.larc_target_skills.list_only_policy(policy, year=3)
    assert not senior["enabled"] and senior["skip_reason"] == "skill_list_empty"
    for kwargs in ({"year": 2}, {"terminal": True}):
        other = api.larc_target_skills.list_only_policy(policy, **kwargs)
        assert other["enabled"]
        assert set(other["ladder"]["avoid"]) == {"cn:耳边风", "cn:弧线大师"}


def test_mid_respects_order_and_banned_lower(api):
    catalog = {"skills": [{"skill_id": k, "base_cost": v, "type": "speed",
                           "relations": {"lower": ["low"]} if k == "gold" else {}}
                          for k, v in (("gold", 250), ("low", 70), ("first", 190), ("cheap", 50), ("other", 10))]}
    inventory = {"current_skill_points": 210, "candidates": [
        {"skill_id": row["skill_id"], "display_cost": row["base_cost"], "cost_basis": "observed_final",
         "recognition_confidence": 1.0} for row in catalog["skills"]]}
    _, info = api.larc_support_skill_startup.startup_preference(inventory, catalog, required=4,
        options={"min_discount": 0, "max_cost": 300, "spend_fraction": 1},
        allowlist=["gold", "first", "cheap"], shared_avoid=["low"], mode="allowlist_v1")
    assert info["selected_skill_ids"] == ["first"]
    assert "gold" not in info["authorized_skill_ids"]


def test_invalid_cutoff_rejected_before_start(api):
    data = build(api)
    data["recipe"]["shared_skill_lists"]["mid"]["through"] = 9
    with pytest.raises(ValueError, match="skill_list_through_invalid"):
        api.library.compile_v2_document(data, "direct_career")


def test_cut_transfer_and_resume_use_selected_stage_and_manual_finish(api, tmp_path, advanced):
    source = build(api)
    source["recipe"]["terminal_skills"] = False
    doc = api.library.compile_v2_document(source, "cut_then_career")
    cut = doc["policies"]["default"]["cut_options"]
    cfg = api.cut_farming.CutFarmingConfig("101001", device_port=16416, support_deck=7)
    batch = api.larc_umaa_cut.create_batch(tmp_path, cfg, mid_skill_learning=cut["mid_skill_learning"],
                                           shared_skill_lists=cut["shared_skill_lists"])
    store = api.career_workflow_runtime.WorkflowState(batch, doc, endpoint=ENDPOINT)
    session = api.cut_farming.CutSession(batch, cfg)
    root = api.cut_runner.make_attempt(session)
    store.bind(root)
    assert store.node["kind"] == "cut"
    ctx = SimpleNamespace(root=root, run_id=root.name, terminal_skill_enabled=True)
    api.career_workflow_runtime.apply_policy(ctx, store, store.node)
    assert set(ctx.goal.skill_timing.arc_policy["shared_skill_lists"]) == {"mid"}
    store.choose("matched")
    store.choose("next")
    assert store.node["kind"] == "career"
    api.career_workflow_runtime.apply_policy(ctx, store, store.node)
    assert not ctx.terminal_skill_enabled
    assert_bound(api, root)
    saved = (root / "goal.json").read_bytes()
    resumed = SimpleNamespace(root=root, run_id=root.name, terminal_skill_enabled=True)
    api.career_workflow_runtime.apply_policy(resumed, store, store.node)
    assert not resumed.terminal_skill_enabled
    assert (root / "goal.json").read_bytes() == saved


def test_direct_batch_repeat_uses_frozen_options(api, tmp_path):
    doc = api.library.compile_v2_document(build(api), "direct_career")
    doc["career_batch"] = {"max_careers": 2}
    options = api.career_panel_presets.sanitize_settings(doc["policies"]["default"]["career_options"],
                                                         tmp_path, new_configuration=True)
    root = api.larc_panel_setup.create_panel_run(device_port=16416, targets=options["targets"],
            runs_dir=tmp_path / "runs", larc_policy=options["larc_policy"], arc_policy=options["arc_policy"],
            early_skill_allowlist=options["early_skill_allowlist"], mid_skill_learning=options["mid_skill_learning"])
    api.career_panel_presets.save_new_run(root, ENDPOINT, options, {})
    store = api.career_workflow_runtime.WorkflowState(root, document=doc, endpoint=ENDPOINT)
    store.bind(root)
    options["shared_skill_lists"]["classic_arc"]["through"] = 1
    second = api.career_batch_runtime._create_next_run(store)
    assert second != root
    assert_bound(api, second)


def test_large_shared_tier_and_deny_list_use_live_catalog(api):
    catalog = json.loads((BACKEND / "data/skills/cn_larc_end/cn_skill_planner_catalog.json").read_text(encoding="utf-8-sig"))
    d1 = json.loads((BACKEND / "bridges/skills/backend/data/skills/cn-20260916/cn_skill_planner_catalog.json")
                    .read_text(encoding="utf-8-sig"))
    valid = {row["skill_id"] for row in d1["skills"]}
    ids = [row["skill_id"] for row in catalog["skills"] if row["skill_id"] in valid
           and row["rarity"] in {"normal", "gold"} and (row.get("base_cost") or 0) > 0]
    assert len(ids) > 200
    value = snapshot(1)
    value["tiers"][0]["skills"] = ids
    value["avoid"] = []
    options = build(api)["recipe"]
    options["shared_skill_lists"]["terminal"] = value
    policy = api.larc_target_skills.policy_from_timing(options)
    assert names(api.larc_target_skills.list_only_policy(policy, terminal=True)) == ids
    value["avoid"] = ids
    policy = api.larc_target_skills.policy_from_timing(options)
    assert api.larc_target_skills.list_only_policy(policy, terminal=True)["skip_reason"] == "skill_list_empty"


@pytest.mark.parametrize("year,terminal,wanted", [
    (2, False, {"cn:弧线大师", "cn:速度之星"}),
    (3, False, {"cn:弧线大师"}),
    (3, True, {"cn:弧线大师", "cn:速度之星", "cn:直线能手"}),
])
def test_detached_worker_and_optimizer_stop_at_selected_tier(api, year, terminal, wanted):
    from test_phase_a_outer_loop_and_tiered_skills import _base_profile, _inv_cand, _valid_binding
    from test_senior_arc_skill_scope import _optimize

    path = BACKEND / "data/skills/cn_larc_end/cn_skill_planner_catalog.json"
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = {r["skill_id"]: r for r in catalog["skills"]}
    items = []
    for skill in ("cn:耳边风", "cn:弧线大师", "cn:速度之星", "cn:直线能手", "cn:不屈之心"):
        row = rows[skill]
        item = _inv_cand(skill, row["base_cost"])
        item["identity_binding"] = _valid_binding(str(row["external_truth"]["db_id"]))
        items.append(item)
    inventory = {"current_skill_points": 2800, "owned_skill_ids": [], "candidates": items}
    worker = api.larc_d1_prerace_skill_worker._target_policy()
    policy = worker.policy_from_timing(build(api)["recipe"])
    effective = worker.list_only_policy(policy, year=year, terminal=terminal)
    context = worker.target_context({"terminal_build": terminal, "planner_catalog": path,
        "current_race_profile": {"style": "front", "distance_type": "middle"},
        "policy": {"max_purchase_count": 10}}, effective)
    profile, diagnostic = worker.stage_skill_preference(_base_profile(), inventory, catalog,
                                                        context=context, year=year)
    assert set(diagnostic["listed_skill_ids"]) == wanted
    chosen = [row.skill_id for row in _optimize((None, None, None, path), inventory, profile).purchases]
    assert set(chosen) == wanted
    worker.validate_target_plan(chosen, diagnostic)
    with pytest.raises(ValueError, match="outside_user_list"):
        worker.validate_target_plan(["cn:耳边风"], diagnostic)
