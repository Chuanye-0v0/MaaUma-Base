"""Offline coverage for shared list snapshots across Pacer workflows and D1."""
from copy import deepcopy
import hashlib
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
        from core import career_panel_presets, shared_skill_list
        from core.auto_trainer import (config, larc_strategy_versions, larc_support_skill_startup,
                                       larc_target_skills)
        from core import career_workflow_library_v2 as library
        from scripts import (career_batch_runtime, career_workflow_runtime,
                             larc_d1_prerace_skill_worker, larc_panel_setup,
                             larc_umaa_host)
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


@pytest.mark.parametrize("mode", ["direct_career", "parent_career", "ss_sieve_cycle", "ace_career_cycle",
                                  "cut_preserve", "cut_then_career"])
def test_v2_keeps_all_stages_without_rewriting_recipe(api, mode):
    src = build(api)
    before = deepcopy(src)
    if mode in ("direct_career", "parent_career"):
        workflow = api.library.compile_v2_document(src, mode)
    else:
        with pytest.raises(ValueError):
            api.library.compile_v2_document(src, mode)
        workflow = api.library._preview_document(src, mode)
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


@pytest.mark.parametrize("enabled,terminal",[(True,True),(True,False),(False,True)])
def test_terminal_spend_down_never_opens_mid_or_forbidden_skills(api,enabled,terminal):
    from test_phase_a_outer_loop_and_tiered_skills import _base_profile,_inv_cand,_valid_binding
    from test_senior_arc_skill_scope import _optimize
    path=BACKEND/"data/skills/cn_larc_end/cn_skill_planner_catalog.json"
    catalog=json.loads(path.read_text(encoding="utf-8-sig"))
    rows={r["skill_id"]:r for r in catalog["skills"]}
    items=[]
    for sid in ("cn:弧线大师","cn:直线能手","cn:速度之星","cn:耳边风","cn:圆弧艺术家","cn:不屈之心"):
        row=rows[sid]
        item=_inv_cand(sid,row["base_cost"])
        item["identity_binding"]=_valid_binding(str(row["external_truth"]["db_id"]))
        items.append(item)
    inventory={"current_skill_points":2800,"owned_skill_ids":[],"candidates":items}
    worker=api.larc_d1_prerace_skill_worker._target_policy()
    timing=build(api)["recipe"]
    timing["arc_policy"]["spend_down"]=enabled
    binding=timing["shared_skill_lists"]["terminal"]
    binding["through"]=1
    binding["avoid"]=["cn:耳边风","cn:不屈之心"]
    result=worker.list_only_policy(worker.policy_from_timing(timing),year=3,terminal=terminal)
    ctx=worker.target_context({"terminal_build":terminal,"planner_catalog":path,
        "current_race_profile":{"style":"front","distance_type":"middle"},
        "policy":{"max_purchase_count":10}},result)
    profile,diag=worker.stage_skill_preference(_base_profile(),inventory,catalog,context=ctx,year=3)
    selected={row.skill_id for row in _optimize((None,None,None,path),inventory,profile).purchases}
    assert selected and selected.isdisjoint({"cn:耳边风","cn:不屈之心"})
    worker.validate_target_plan(selected,diag)
    if not enabled or not terminal:
        assert not diag.get('spend_down') and selected<=set(diag["listed_skill_ids"])
    else:
        assert diag.get("spend_down")
        assert selected-set(diag["listed_skill_ids"]), (selected,diag.get("spend_down_skill_ids"))
        assert selected-set(diag["listed_skill_ids"])<=set(diag["spend_down_skill_ids"])


@pytest.fixture(scope="module")
def terminal_cart_api():
    with backend_imports(BACKEND):
        from scripts.larc_d1_prerace_parts import cart
        from core.auto_trainer.larc_target_skills import validate_target_plan
        with backend_imports(BACKEND / "bridges/skills/backend"):
            from core import skill_batch_purchase as d1
            yield cart, validate_target_plan, d1


def _cart_inventory(d1, prices, points, *, capture="a"):
    # Use real D1 packet and plan validation. Two complete offers per synthetic page.
    pages, offers = [], []
    for i, (sid, cost) in enumerate(prices.items()):
        page, row = divmod(i, 2)
        name = f"page_{page:02d}.png"
        if not row:
            pages.append(dict(name=name, sha256=f"{page+1:064x}"))
        y = 480+170*row
        offers.append(dict(skill_id=sid, display_cost=cost, cost_basis="observed_final",
            observed_discount_percent=10, recognition_confidence=.98,
            identity_binding=dict(status="auto_confirmed", confidence=.98, margin=.65, evidence_dimensions=4),
            source_evidence=[dict(source_page=name, page_index=page, row_index=row,
                                  row_bbox=[30,y,690,y+165], fragment_only=False)]))
    return d1.build_skill_inventory_packet(
        capture_binding=dict(schema_version="uma.skill_capture_binding.v1", turn_id="terminal",
            capture_sha256=capture*64, captured_at_unix_ms=1000, expires_at_unix_ms=301000, page_hashes=pages),
        planner_observation=dict(schema_version="uma.skill_planner_observation.v1",
            current_skill_pt=points, available_skills=offers),
        planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True, uses_carrots=False,
            uses_clocks=False, uses_paid_currency=False)), build_context=dict(target_mode="race"))


def test_terminal_preferences_never_invent_a_hidden_circle_price(terminal_cart_api):
    cart, _, _ = terminal_cart_api
    low, upper = "cn:跟前弯道○", "cn:跟前弯道◎"
    pool = [low] + [f"ordinary_{i}" for i in range(45)]
    profile = dict(max_batch_size=20, rules=[])
    diag = dict(eligible_skill_ids=pool, listed_skill_ids=pool+[upper])
    inv = dict(allowed_action_ids=pool, candidates=[dict(skill_id=sid, display_cost=84,
               observed_discount_percent=35) for sid in pool])
    catalog = {"skills":[dict(skill_id=low,name_zh_cn="跟前弯道○"),
                         dict(skill_id=upper,name_zh_cn="跟前弯道◎",relations={"lower":[low]})]}
    known = {}
    def estimate(target, *, owned, extra_discount_percent):
        assert (target, owned, extra_discount_percent)==(upper, (low,), 35)
        return {"cost_pt_range":[91,91]}

    first = set(pool[:20])
    with pytest.raises(ValueError, match="needs_revealed_circle"):
        cart._terminal_preferences(profile,diag,inv,catalog,first,known,{},SimpleNamespace(quote_cost=estimate))
    assert known["deferred_circles"]==[dict(lower=low,upper=upper,if_same_discount=35,estimated_step_range=[91,91])]
    assert upper not in inv["allowed_action_ids"]
    diag["listed_skill_ids"]=pool
    expanded, locked = cart._terminal_preferences(profile,diag,inv,catalog,first,{}, {}, None)
    assert expanded["max_batch_size"]==40 and locked==first and profile==dict(max_batch_size=20,rules=[])


@pytest.mark.parametrize("case", [
    "merge", "not_full", "reserve", "budget", "not_terminal", "omitted", "lost_first",
    "different_capture", "different_report", "changed_price", "double_charge", "remaining_60",
    "unseen_circle", "avoid_gold", "banned_extra", "ue_veto",
])
def test_terminal_cart_keeps_original_or_one_verified_extension(terminal_cart_api, tmp_path, case):
    cart, validate_target, d1 = terminal_cart_api
    keep = [f"first_{i}" for i in range(19)]
    low, gold = "cn:弯道恢复○", "cn:圆弧艺术家"
    prices = {**dict.fromkeys(keep,100), low:153, gold:306, "extra":104, "replacement":100}
    points = 19*100 + 306 + 104 + (60 if case=="remaining_60" else 59)
    inventory = _cart_inventory(d1, prices, points)
    original = keep + [low] if case!="not_full" else keep
    ids = keep + [gold, "extra"]
    catalog = {"skills":[dict(skill_id=gold, name_zh_cn="圆弧艺术家", rarity="gold",
                              relations={"lower":[low], "supersedes":[low]})]}
    context = dict(terminal_build=case!="not_terminal", larc_skill_purpose="arc_target",
                   planner_catalog="offline.json", policy=dict(max_purchase_count=20, allow_gold_without_lower=True))
    diag = dict(enabled=True, list_only=True, terminal_build=True, mode="tiered_ladder", max_batch_size=20,
                listed_skill_ids=list(prices), eligible_skill_ids=list(prices), prerequisites_by_target={gold:[low]})
    profile = dict(max_batch_size=20, rules=[dict(selector=dict(kind="skill_id",value=low),mode="must_buy_if_safe")])
    if case=="reserve": context["policy"]["reserve_skill_pt"]=60
    if case=="budget": context["policy"]["trigger_budget"]=points-100
    if case=="avoid_gold":
        profile["rules"].append(dict(selector=dict(kind="skill_id",value=gold),mode="avoid"))
    if case=="banned_extra":
        diag["eligible_skill_ids"].remove("extra")
        profile["rules"].append(dict(selector=dict(kind="skill_id",value="extra"),mode="avoid"))
    if case=="unseen_circle":
        diag["listed_skill_ids"].append("cn:京都赛场◎")
        catalog["skills"].extend([dict(skill_id=keep[0], name_zh_cn="京都赛场○"),
            dict(skill_id="cn:京都赛场◎", name_zh_cn="京都赛场◎", relations={"lower":[keep[0]]})])
    if case=="lost_first": ids[0]="replacement"
    if case=="double_charge": ids=keep+[low,gold]

    source=tmp_path/"original_scan.json"
    source.write_text(json.dumps({"inventory_packet":inventory}),encoding="utf8")
    source_digest=hashlib.sha256(source.read_bytes()).hexdigest()

    def make_report(inv, chosen):
        plan=d1.build_skill_batch_plan(inventory=inv,selected_action_ids=chosen,decision_source="local_auto")
        assert d1.validate_skill_batch_plan(plan,inv)[0]
        return dict(inventory_packet=inv, batch_plan=plan, source_report_sha256=source_digest,
                    verdict={"planner_verdict":"PLANNER_READY"})

    report=make_report(inventory, original)
    pref=tmp_path/"target_preference.json"
    pref.write_text(json.dumps(profile),encoding="utf8")
    rel=Path("planner/fresh_skill_dry_run.report.json")
    (tmp_path/rel).parent.mkdir()
    (tmp_path/rel).write_text(json.dumps(report),encoding="utf8")
    before=deepcopy((context,diag,report))
    original_bytes=(tmp_path/rel).read_bytes()
    calls=[]

    def replan(*, source_report_path, output_dir, build_context, preference_profile, **kwargs):
        calls.append((source_report_path, build_context, preference_profile))
        new_prices={**prices,"extra":105} if case=="changed_price" else prices
        inv=_cart_inventory(d1,new_prices,points,capture="b" if case=="different_capture" else "a")
        alt=make_report(inv,ids)
        if case=="different_report": alt["source_report_sha256"]="e"*64
        if case=="omitted": alt["batch_plan_omitted_action_ids"]=["extra"]
        (output_dir/rel).parent.mkdir()
        (output_dir/rel).write_text(json.dumps(alt),encoding="utf8")
        return alt

    api=SimpleNamespace(validate=d1.validate_skill_batch_plan, replan=replan,
                        load_preference=lambda path:json.loads(path.read_bytes()))
    result=cart.combine_terminal_cart(api,{"planner_report_path":source},tmp_path,context,pref,
        diag,catalog,report,validate_target,ue_guard=lambda _:case!="ue_veto")
    info=json.loads((tmp_path/"terminal_merge.json").read_bytes())
    assert info["combined"]==(case=="merge"),info
    assert report==before[2] and json.loads(pref.read_bytes())==profile
    assert hashlib.sha256(source.read_bytes()).hexdigest()==source_digest
    assert not list(tmp_path.glob("combine-*"))
    if case=="merge":
        (origin,expanded,locked),=calls
        assert origin==source and expanded["policy"]["max_purchase_count"]==len(prices)
        required={r["selector"]["value"] for r in locked["rules"] if r["mode"]=="must_buy_if_safe"}
        assert required==set(keep+[gold])
        assert result["batch_plan"]["selected_action_ids"]==ids
        assert result["batch_plan"]["spent_skill_points"]==19*100+306+104
        assert result["batch_plan"]["expected_remaining_skill_points"]==59
        assert context["policy"]["max_purchase_count"]==diag["max_batch_size"]==len(prices)
        assert json.loads((tmp_path/rel).read_bytes())==result
    else:
        assert result is report and (context,diag)==before[:2]
        assert (tmp_path/rel).read_bytes()==original_bytes
        assert not (tmp_path/"combined_preference.json").exists()
        if case in ("not_full","reserve","budget","not_terminal","unseen_circle","avoid_gold"):
            assert not calls
        else:
            assert len(calls)==1 and info["reason"] not in ("AssertionError","KeyError","TypeError")
        if case=="unseen_circle": assert info["reason"]=="needs_revealed_circle"
        if case=="ue_veto": assert info["reason"]=="keep_ue_review"
