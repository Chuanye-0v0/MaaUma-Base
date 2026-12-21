"""Real Pacer settlement and D1 control path, with in-memory observations and no ADB."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / "pacer/backend"
BRIDGE = PACER / "bridges/skills/backend"
ENDPOINT = "127.0.0.1:16416"
ACTIONS = ("factor_reroll", "confirm_factor_reroll", "cancel_factor_reroll",
           "select_original_factors", "select_new_factors", "confirm_factors", "confirm_factor_choice",
           "open_designation","skip_designation","change_designation","pick_designation","apply_designation","use_designation")


def plan(*, rolls=2, tp=30, jewel=20, target=3):
    profile = {"id": "race", "name": "速度", "star_weights": [1, 2, 3],
               "weights": [{"key": "blue:速度", "weight": 30, "min_stars": 1},
                           {"key": "blue:力量", "weight": 100, "min_stars": 1}]}
    if target:
        profile["requirements"] = {"blue": {"keys": ["blue:速度"], "min_stars": target}}
    return {"factor_profile": profile, "rerolls": rolls, "tp_budget": tp, "jewel_budget": jewel}


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_bytes())


@pytest.fixture(scope="module")
def pacer():
    with backend_imports(PACER):
        from core import career_access, career_panel_presets, larc_factor_plan
        from core.career_workflow_library_v2 import BuildLibraryStore, SCHEMA_V2
        from core.auto_trainer.larc_strategy_versions import CURRENT_REVISION
        from scripts import (larc_run_route_owners, larc_d1_settlement_worker, larc_panel_setup,
                             larc_autonomous_run, career_workflow_runtime)
        from core.auto_trainer import cut_farming
        yield SimpleNamespace(**locals())


@pytest.fixture
def d1(pacer, monkeypatch):
    # Use the packaged bridge's actual authorization, step and receipt functions.
    # Stale copies must fail these tests instead of silently using another core.
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", ENDPOINT)
    with backend_imports(BRIDGE):
        from core.autonomous_training.takeover import SkillTakeoverDevice
        yield SkillTakeoverDevice


def row(stars, key="blue:速度"):
    return {"key": key, "stars": stars, "name": key.partition(":")[2]}


def controls(*actions):
    return {action: {"point": [300, 300 + ACTIONS.index(action)]} for action in actions}


FREE = {"resource": "free", "amount": 0}
TP = {"resource": "tp", "amount": 30}
JEWEL = {"resource": "jewel", "amount": 20}


def result(stars, *, key="blue:速度", price=None, compare=False, complete=True):
    actions = controls("confirm_factors")
    if price is not None:
        actions.update(controls("factor_reroll"))
    if compare:
        actions.update(controls("select_original_factors", "select_new_factors"))
    return {"page": "factor_result", "actions": actions,
            "factor_observation": {"rows": [row(stars, key)], "complete": complete},
            "factor_reroll_cost": price}


def confirm(cost):
    return {"page": "factor_reroll_confirm", "factor_reroll_cost": cost,
            "actions": controls("confirm_factor_reroll", "cancel_factor_reroll")}


TAIL = [{"page": "factor_confirm", "actions": controls("confirm_factor_choice")}, {"page": "home","actions": {}}]


@pytest.fixture
def playback(tmp_path, pacer, d1, monkeypatch):
    worker = pacer.larc_d1_settlement_worker
    root = tmp_path / "career"
    progress = dict(run_session_id=root.name, device=ENDPOINT, next_turn=67)
    write(root / "progress.json", progress)
    finish = root / "session/larc_terminal_finish.json"

    def bind(value, status="submitted"):
        data = dict(run_session_id=root.name, device=ENDPOINT, turn_index=67, status=status)
        if value is not None:
            data["factor_plan"] = deepcopy(value)
        write(finish, data)

    action_log = []
    replay = SimpleNamespace(bind=bind, actions=action_log, root=root, index=0,
                             stop_after_charge=False, unknown_input=None)
    bind(plan())

    class Device:
        def __init__(self, endpoint, adb, output, expected_endpoint):
            self.context = {}
            self.endpoint = endpoint
            self.output_dir = output
            output.mkdir(exist_ok=True)
        def connect(self):
            return True
        def capture(self):
            if replay.stop_after_charge and self.context.get("factor_selection", {}).get("needs_comparison"):
                raise RuntimeError("offline_stopped_between_receipts")
            page = deepcopy(replay.frames[replay.index])
            page.update(endpoint=self.endpoint, frame_sha256=f"{replay.index:064x}",
                        captured_monotonic=time.monotonic(), captured_at_unix_ms=int(time.time()*1000))
            return page
        def step(self, action, stop_event=None):
            assert action in ("confirm_factors", "confirm_factor_choice")
            return d1.step(self, action, stop)
        def command(self, *args):
            assert args[:5] == ("-s", ENDPOINT, "shell", "input", "tap")
            name = ACTIONS[int(args[-1])-300]
            action_log.append(name)
            if name == replay.unknown_input:
                raise RuntimeError("offline_input_unknown")
            replay.index += 1
            return b""

    # Skip elapsed time only. Preserve the wrapped D1 step and all authorizations.
    real = worker._factor_api()
    stop = SimpleNamespace(wait=lambda _: False, is_set=lambda: False)
    step = real.step
    real.step = lambda device, action, signal: step(device, action, stop)
    monkeypatch.setattr(worker, "_factor_api", lambda: real)
    monkeypatch.setattr(worker, "_load_api", lambda *a,**kw: SimpleNamespace(
        Device=Device, result_actions={}, bind_transport=lambda e: None))
    replay.call = lambda: worker.run_settlement(d1_root=BRIDGE,run_root=root,output_dir=root/"result",
                                                endpoint=ENDPOINT,execute=True)
    return replay


def test_real_factor_path_stops_at_goal_and_uses_original_resource_caps(playback):
    p = playback
    p.frames = [result(1,price=TP), confirm(TP), result(2,compare=True), result(2,price=JEWEL),
                confirm(JEWEL), result(3,compare=True), result(3,price=FREE), *TAIL]
    out = p.call()
    assert out["ok"], out.get("reason")
    assert p.actions == ["factor_reroll","confirm_factor_reroll","select_new_factors",
                         "factor_reroll","confirm_factor_reroll","select_new_factors",
                         "confirm_factors","confirm_factor_choice"]
    assert out["factor_summary"] == dict(name="速度",rolls=2,tp_spent=30,jewel_spent=20,score=90,
                                         target_met=True,has_requirements=True,limit_reason="target_factors_met")
    assert len([r for r in out["records"] if r.get("comparison")]) == 2
    assert p.call() == out and len(p.actions) == 8


@pytest.mark.parametrize("value", [None, {}])
def test_no_authorized_plan_leaves_old_free_settlement_alone(playback, value):
    p = playback
    p.bind(value)
    write(p.root / "session/umaa_panel_options.json", {"factor_plan": plan()})
    p.frames = [result(1,price=FREE),*TAIL]
    out = p.call()
    assert out["ok"], out["reason"]
    assert p.actions == ["confirm_factors","confirm_factor_choice"]
    assert "factor_selection" not in out


def test_review_only_zero_rolls(playback):
    p = playback
    p.bind(plan(rolls=0, target=None))
    p.frames = [result(1,price=FREE),*TAIL]
    out = p.call()
    assert out["ok"], out["reason"]
    assert out["factor_summary"]["score"] == 30 and out["factor_summary"]["target_met"] is None
    assert out["factor_summary"]["rolls"] == 0
    assert p.actions == ["confirm_factors","confirm_factor_choice"]


def test_four_free_attempts_end_on_best_scored_result(playback):
    p=playback
    value=plan(rolls=4,tp=0,jewel=0,target=None)
    value["factor_profile"]["weights"][0]["scores"]=[2,12,27]
    p.bind(value)
    p.frames=[result(1,price=FREE)]
    for proposal,retained in [(2,2),(3,3),(1,3),(3,3)]:
        p.frames.extend((result(proposal,compare=True),result(retained,price=FREE)))
    p.frames.extend(TAIL)
    out=p.call()
    assert out["ok"],out["reason"]
    assert out["factor_summary"]["rolls"] == p.actions.count("factor_reroll") == 4
    assert out["factor_summary"]["score"] == 27
    assert out["factor_summary"]["limit_reason"] == "configured_reroll_limit"
    assert p.actions.count("select_new_factors") == p.actions.count("select_original_factors") == 2
    assert out["records"][-3]["comparison"]["reason"] == "tie"


@pytest.mark.parametrize("price", [None,{"resource":"tp","amount":31},{"resource":"jewel","amount":21}])
def test_unclear_or_over_budget_price_preserves_result(playback, price):
    p=playback
    p.frames = [result(1,price=price),*TAIL]
    out = p.call()
    assert out["ok"], out["reason"]
    assert out["factor_summary"]["rolls"] == 0 and out["factor_summary"]["score"] == 30
    assert "factor_reroll" not in p.actions


def test_pending_same_price_must_be_rechecked_and_cancels_if_changed(playback):
    p=playback
    p.frames = [result(1,price=TP),confirm(JEWEL),result(1,price=TP),*TAIL]
    out=p.call()
    assert out["ok"], out["reason"]
    assert p.actions == ["factor_reroll","cancel_factor_reroll","confirm_factors","confirm_factor_choice"]
    assert out["factor_summary"]["rolls"] == 0


def test_target_can_outrank_a_more_expensive_unmatched_result(playback):
    p=playback
    p.frames = [result(3,key="blue:力量",price=FREE),result(3,compare=True),result(3,price=FREE),*TAIL]
    out=p.call()
    assert out["ok"], out["reason"]
    assert p.actions[:2] == ["factor_reroll","select_new_factors"]
    assert out["factor_summary"]["target_met"] is True
    assert out["records"][1]["comparison"]["reason"] == "profile_requirements"


def test_failed_goal_keeps_best_and_resumes_budget_from_receipt(playback):
    p=playback
    p.frames = [result(2,price=TP),confirm(TP),result(1,compare=True),result(2,price=TP),*TAIL]
    p.stop_after_charge = True
    prior = p.call()
    assert not prior["ok"] and prior["factor_selection"]["tp_spent"] == 30
    assert p.actions == ["factor_reroll", "confirm_factor_reroll"]
    p.stop_after_charge = False
    out=p.call()
    assert out["ok"], out["reason"]
    assert p.actions[:3] == ["factor_reroll","confirm_factor_reroll","select_original_factors"]
    assert out["factor_summary"]["target_met"] is False and out["factor_summary"]["score"] == 60
    assert out["factor_summary"]["rolls"] == 1 and out["factor_summary"]["tp_spent"] == 30


def test_pending_input_is_not_a_new_budget(playback):
    p=playback
    p.frames=[result(1,price=TP),confirm(TP),result(3,compare=True)]
    p.unknown_input="confirm_factor_reroll"
    first=p.call()
    assert not first["ok"] and first["records"][-1]["status"] == "pending"
    retry=p.call()
    assert "settlement_unknown_input_not_replayed" in retry["reason"]
    assert p.actions == ["factor_reroll","confirm_factor_reroll"]


def test_no_verified_finish_cannot_trigger_reroll(playback):
    playback.bind(plan(),"pending")
    assert "settlement_finish_or_device_not_bound" in playback.call()["reason"]
    assert playback.actions == []


def test_renewed_budget_does_not_authorize_resume(playback):
    p=playback
    p.frames=[result(2,price=TP),confirm(TP),result(1,compare=True)]
    p.stop_after_charge=True
    assert not p.call()["ok"]
    p.bind(plan(tp=90))
    assert "settlement_factor_plan_changed" in p.call()["reason"]
    assert p.actions==["factor_reroll","confirm_factor_reroll"]


@pytest.mark.parametrize("reason",["incomplete","target","empty"])
def test_incomplete_unneeded_and_unweighted_rolls_never_spend(playback, reason):
    p=playback
    if reason == "empty":
        value=plan(target=None)
        value["factor_profile"]["weights"]=[]
        p.bind(value)
    p.frames=[result(3 if reason=="target" else 1,price=TP,complete=reason!="incomplete"),*TAIL]
    out=p.call()
    assert out["ok"],out["reason"]
    assert p.actions==["confirm_factors","confirm_factor_choice"]
    if reason=="incomplete":
        assert out["factor_summary"]["score"] is None and out["factor_summary"]["target_met"] is None
    if reason=="target":
        assert out["factor_summary"]["target_met"] is True and out["factor_summary"]["rolls"]==0


def recipe(pacer, *, automatic=True):
    return {"id":"A", "name":"Pacer",
            "recipe":{"setup":{"character_id":"101001","character_name":"大树快车","support_deck":7},
                      "larc_policy":{"variant":"baseline","revision":pacer.CURRENT_REVISION},
                      "terminal_skills":automatic, "factor_plan":plan()}}


def save_build(pacer, tmp_path, source, mode):
    store=pacer.BuildLibraryStore(tmp_path)
    library={"schema_version":pacer.SCHEMA_V2,"revision":0,"selected_build_id":"A",
             "selected_mode_id":mode,"builds":[source]}
    store.save(library)
    return store.resolve(mode,build_id="A")


@pytest.fixture
def advanced(pacer, monkeypatch):
    # Only the legacy cycle/handoff cases simulate an already verified package.
    monkeypatch.setattr(pacer.career_access, "advanced_available", lambda: True)
    monkeypatch.setattr(pacer.career_access, "advanced_mounted", lambda: True)


@pytest.mark.parametrize("mode", ["direct_career","parent_career","ace_career_cycle","ss_sieve_cycle","cut_then_career"])
def test_build_save_and_compile_preserves_plan_only_on_parent(pacer, tmp_path, mode, request):
    if mode not in ("direct_career","parent_career"):
        request.getfixturevalue("advanced")
    original=recipe(pacer)
    original["purpose_id"]=mode
    if mode=="parent_career":
        original["mode_settings"]={mode:{"factor_plan":plan()}}
    doc=save_build(pacer,tmp_path,original,mode)
    original["recipe"]["factor_plan"]["rerolls"]=4
    policy=doc["policies"]["default"]
    if mode=="parent_career":
        assert policy["career_options"]["factor_plan"]["rerolls"]==2
    else:
        assert "factor_plan" not in policy["career_options"]
    assert "factor_plan" not in policy.get("cut_options",{})


@pytest.mark.parametrize("automatic",[True,False])
def test_actual_cycle_attempt_binds_and_can_only_authorize_its_automatic_finish(pacer,tmp_path,automatic,advanced):
    from scripts import career_sieve_cycle
    source=recipe(pacer,automatic=automatic)
    doc=save_build(pacer,tmp_path,source,"ss_sieve_cycle")
    batch,cfg=career_sieve_cycle.create_sieve_batch(tmp_path,ENDPOINT,doc)
    assert "factor_plan" not in doc["policies"]["default"]["career_options"]
    session=pacer.cut_farming.CutSession(batch,cfg)
    root=career_sieve_cycle._ordinary_attempt(session,ENDPOINT)
    args=pacer.larc_autonomous_run.parse_args(["--run-root",str(root),"--adb-port","16416",
        "--max-actions","1","--d1-skill-root",str(BRIDGE),"--external-skill-db-path",str(tmp_path/"db")])
    ctx=pacer.larc_autonomous_run._context(args)
    assert not ctx.factor_plan
    assert not read(root/"session/umaa_panel_options.json").get("factor_plan")
    hooks=SimpleNamespace(_atomic_write_json=write, _read=read, advance_args=lambda x:x,
        run_larc_terminal_skills=lambda **kwargs:({"status":"skipped","ready_to_finish":True,
            "remaining_skill_points":None,"report_path":str(root/"skills.json")},0))
    def step(argv):
        action = argv[argv.index("--expected-action-id")+1]
        return dict(step_reports=[dict(result=dict(performed=True,tap_performed=True,
            decision={"tap":{"coordinate_name":action}},frame_safety={"source_image_sha256":"observed"}))]),0
    hooks.advance=step
    normal,reason=pacer.larc_run_route_owners._finish_terminal(hooks,ctx,root/"auto",{"route_reports":[]},lambda:None)
    assert normal,reason
    assert pacer.larc_run_route_owners._terminal_finish_verified(hooks,ctx)
    receipt=read(root/"session/larc_terminal_finish.json")
    assert not receipt.get("factor_plan")


@pytest.mark.parametrize("key,invalid", [("rerolls",5),("tp_budget",10000),("jewel_budget",-1),("rerolls",True)])
def test_invalid_plan_rejected_at_save(pacer,tmp_path,key,invalid):
    source=recipe(pacer)
    source["purpose_id"]="parent_career"
    source["mode_settings"]={"parent_career":{"factor_plan":source["recipe"].pop("factor_plan")}}
    source["mode_settings"]["parent_career"]["factor_plan"][key]=invalid
    with pytest.raises(ValueError,match="harvest_resource_limit_invalid"):
        save_build(pacer,tmp_path,source,"parent_career")


def test_unset_plan_or_implicit_legacy_switch_does_not_grant_new_spending(pacer):
    assert pacer.larc_factor_plan.normalize_factor_plan({}) is None
    assert pacer.larc_factor_plan.normalize_factor_plan({"factor_profile":{}}) is None
    assert pacer.larc_factor_plan.automatic_factor_plan({"factor_plan":plan()}) is None
    settings=pacer.career_panel_presets.sanitize_settings({"factor_plan":plan()})
    assert settings["factor_plan"]["rerolls"]==0


def test_cut_handoff_switches_to_the_bound_career_budget(pacer,tmp_path,advanced):
    doc=save_build(pacer,tmp_path,recipe(pacer),"cut_then_career")
    assert "factor_plan" not in doc["policies"]["default"]["career_options"]
    # A session frozen before typed plans keeps its recorded handoff.
    doc["policies"]["default"]["career_options"]["factor_plan"]=plan()
    session=pacer.career_workflow_runtime.WorkflowState(tmp_path,document=doc,endpoint=ENDPOINT)
    ctx=SimpleNamespace(root=tmp_path/"attempt",run_id="attempt",terminal_skill_enabled=True,factor_plan=None)
    pacer.career_workflow_runtime.apply_policy(ctx,session,session.node)
    assert ctx.factor_plan is None
    session.choose("matched")
    session.choose("next")
    assert session.node["kind"]=="career"
    pacer.career_workflow_runtime.apply_policy(ctx,session,session.node)
    assert ctx.factor_plan["tp_budget"]==30
    # A new process resuming an already-applied phase reuses the same snapshot.
    resumed=SimpleNamespace(root=ctx.root,run_id=ctx.run_id,terminal_skill_enabled=True)
    pacer.career_workflow_runtime.apply_policy(resumed,session,session.node)
    assert resumed.factor_plan==ctx.factor_plan
    session.document["policies"]["unbound"]={"career_options":{}}
    pacer.career_workflow_runtime.apply_policy(resumed,session,dict(kind="career",id="another",policy="unbound"))
    assert resumed.factor_plan is None
