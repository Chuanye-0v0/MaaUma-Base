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
           "open_designation","skip_designation","change_designation","pick_designation","apply_designation","use_designation",
           "open_factor_choices","continue_factor_choices","factor_card_older","factor_card_newer",
           "return_to_factor_rolls","enter_factor_picker")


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
        from core import career_panel_presets, larc_factor_plan
        from core.career_workflow_library_v2 import BuildLibraryStore, SCHEMA_V2
        from core.auto_trainer.larc_strategy_versions import CURRENT_REVISION
        from scripts import larc_d1_settlement_worker, career_workflow_runtime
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


@pytest.mark.parametrize("mode", ["direct_career","parent_career","ace_career_cycle","ss_sieve_cycle","cut_then_career"])
def test_build_save_and_compile_preserves_plan_only_on_parent(pacer, tmp_path, mode):
    original=recipe(pacer)
    original["purpose_id"]=mode
    if mode=="parent_career":
        original["mode_settings"]={mode:{"factor_plan":plan()}}
    if mode not in ("direct_career", "parent_career"):
        with pytest.raises(ValueError, match="常规育成或历战种马"):
            save_build(pacer, tmp_path, original, mode)
        assert pacer.BuildLibraryStore(tmp_path).payload()["selection_required"]
        return
    doc=save_build(pacer,tmp_path,original,mode)
    original["recipe"]["factor_plan"]["rerolls"]=4
    policy=doc["policies"]["default"]
    if mode=="parent_career":
        assert policy["career_options"]["factor_plan"]["rerolls"]==2
    else:
        assert "factor_plan" not in policy["career_options"]
    assert "factor_plan" not in policy.get("cut_options",{})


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


def test_bound_parent_budget_keeps_only_the_selected_policy(pacer, tmp_path):
    source=recipe(pacer)
    source.update(purpose_id="parent_career", mode_settings={"parent_career":{"factor_plan":plan()}})
    doc=save_build(pacer,tmp_path,source,"parent_career")
    session=pacer.career_workflow_runtime.WorkflowState(tmp_path,document=doc,endpoint=ENDPOINT)
    ctx=SimpleNamespace(root=tmp_path/"attempt",run_id="attempt",terminal_skill_enabled=True,factor_plan=None)
    node=next(n for n in doc["run_graph"]["nodes"] if n["kind"]=="career")
    pacer.career_workflow_runtime.apply_policy(ctx,session,node)
    assert ctx.factor_plan["tp_budget"]==30
    resumed=SimpleNamespace(root=ctx.root,run_id=ctx.run_id,terminal_skill_enabled=True)
    pacer.career_workflow_runtime.apply_policy(resumed,session,node)
    assert resumed.factor_plan==ctx.factor_plan
    session.document["policies"]["unbound"]={"career_options":{}}
    pacer.career_workflow_runtime.apply_policy(resumed,session,dict(kind="career",id="another",policy="unbound"))
    assert resumed.factor_plan is None

def test_portrait_parent_shares_result_worker_without_second_purchase(playback,pacer):
    p=playback
    p.frames=[result(1,price=FREE),result(3,compare=True),result(3,price=TP),*TAIL]
    progress=read(p.root/'progress.json')
    progress['owner_plan_key']='owner/round-one'
    write(p.root/'progress.json',progress)
    finish=read(p.root/'session/larc_terminal_finish.json')
    finish.update(scope='factors',owner_plan_key=progress['owner_plan_key'])
    finish['factor_plan']['reroll_sources']={'free':True,'tp':True,'jewel':True}
    write(p.root/'session/larc_terminal_finish.json',finish)
    def submit():
        return pacer.larc_d1_settlement_worker.run_settlement(d1_root=BRIDGE,run_root=p.root,
             output_dir=p.root/'result',endpoint=ENDPOINT,execute=True,factors_only=True)
    out=submit()
    assert out['ok'] and out['final_page']=='factors_committed',out.get('reason')
    assert p.actions==['factor_reroll','select_new_factors','confirm_factors','confirm_factor_choice']
    assert out['factor_selection']['rolls']==1 and out['factor_selection']['target_met']
    assert out['factor_selection']['done'] and not out['factor_selection'].get('pending')
    assert submit()['ok'] and len(p.actions)==4
    finish['factor_plan']['rerolls']=1
    write(p.root/'session/larc_terminal_finish.json',finish)
    assert not submit()['ok'] and len(p.actions)==4


def test_portrait_factor_stage_does_not_adopt_unowned_prompt(playback,pacer):
    p=playback
    p.frames=[confirm(JEWEL),*TAIL]
    out=pacer.larc_d1_settlement_worker.run_settlement(d1_root=BRIDGE,run_root=p.root,
        output_dir=p.root/'result',endpoint=ENDPOINT,execute=True,factors_only=True)
    assert not out['ok'] and not p.actions


def test_long_factor_sheet_requires_contiguous_overlap_and_same_price(d1,monkeypatch):
    from core import factor_pages
    from types import SimpleNamespace
    def page(top,bottom,keys,cost=FREE):
        return dict(page='factor_result',endpoint=ENDPOINT,captured_monotonic=time.monotonic(),
            actions=controls('confirm_factors','factor_reroll'),factor_reroll_cost=cost,
            factor_observation=dict(rail=dict(top=top,bottom=bottom),coverage=True,complete=False,
                                    rows=[row(2,'white:'+v)for v in keys]))
    first=page(134,695,'abcdefghi')
    other=page(312,880,'efghijklm')
    def play(frames):
        gestures=[]
        it=iter(frames)
        fake=SimpleNamespace(endpoint=ENDPOINT,command=lambda *args:gestures.append(args[4]),
                             capture=lambda:next(it))
        res=factor_pages.whole_list(fake,deepcopy(first))
        assert gestures==['swipe','swipe']
        return res['factor_observation']
    monkeypatch.setattr(factor_pages.time,'sleep',lambda x:None)
    joined=play([other,deepcopy(first)])
    assert joined['complete'] and len(joined['rows'])==13
    assert not play([page(312,880,'nopqrstuv'),deepcopy(first)])['complete']
    changed=play([other,page(134,695,'abcdefghi',TP)])
    assert not changed['complete'] and changed['scope']=='partial'
    assert play([page(312,880,'ijklmn'),deepcopy(first)])['complete']


def test_free_pass_price_excludes_counters_and_nonzero_prices(d1):
    import numpy as np
    from core import factor_pages
    im=np.zeros((1280,720,3),np.uint8)
    row=dict(text='训练值 消耗0',confidence=.93,bbox=[135,1184,278,1208])
    def reader(text,confidence=.99):return lambda *_a,**_k:([[text,confidence]],None)
    assert factor_pages.verified_zero_cost(im,[row],reader('训练值消耗0'))
    assert factor_pages.verified_zero_cost(im,[row],None)
    for label in ('免费','TP消耗0','体力消耗0','训练值消耗0'):
        assert factor_pages.verified_zero_cost(im,[dict(row,text=label)],None)
    split=[dict(row,text='训练值',bbox=[123,1184,190,1208]),
           dict(row,text='消耗0',bbox=[199,1183,292,1207]),
           dict(row,text='还可重新获得3次！',bbox=[125,1124,285,1145]),
           dict(row,text='还剩4天截止',bbox=[156,1235,266,1258])]
    assert factor_pages.verified_zero_cost(im,split,None)
    for words in (['宝石20','训练值消耗0'],['萝卜','免费'],['0'],['训练值消耗30'],['还剩4天截止']):
        assert not factor_pages.verified_zero_cost(im,[dict(row,text=w) for w in words],reader('0'))


def test_comparison_tabs_downshifted_one_overlap_and_incomplete_scroll(d1,monkeypatch):
    from core import factor_pages
    from types import SimpleNamespace
    monkeypatch.setattr(factor_pages.time,'sleep',lambda _:None)
    def page(top,bottom,keys):
        return dict(page='factor_result',endpoint=ENDPOINT,captured_monotonic=time.monotonic()-7,
                    actions=controls('confirm_factors','select_original_factors','select_new_factors'),
                    factor_observation=dict(rail=dict(top=top,bottom=bottom,start=227,end=880),
                                            coverage=True,complete=False,rows=[row(2,'white:'+k) for k in keys]))
    first=page(228,668,'abcdefgh')
    last=page(438,880,'hijkl')
    def play(frames):
        ops=[];it=iter(frames)
        fake=SimpleNamespace(endpoint=ENDPOINT,command=lambda *args:ops.append(args[6:9]),capture=lambda:next(it))
        frame=factor_pages.whole_list(fake,deepcopy(first))
        return frame['factor_observation'],ops
    result,ops=play([last,deepcopy(first)])
    assert [x['key'] for x in result['rows']]==['white:'+k for k in 'abcdefghijkl']
    assert result['complete'] and len(ops)==2
    for queue in ([last],[last,last],[page(438,880,'zuvw'),deepcopy(first)]):
        incomplete,_=play(queue)
        assert not incomplete['complete']
    assert not factor_pages.stitch(first['factor_observation']['rows'],page(438,880,'hijkha')['factor_observation'])


@pytest.mark.parametrize("failure", ["timeout", "command", "image", "stop"])
def test_read_only_factor_scroll_errors_preserve_original_and_operator_stop(d1, monkeypatch, failure):
    import cv2
    import subprocess
    from core import factor_pages
    from types import SimpleNamespace
    monkeypatch.setattr(factor_pages.time, "sleep", lambda _: None)
    initial = dict(page="factor_result", endpoint=ENDPOINT, captured_monotonic=time.monotonic(),
                   actions=controls("select_original_factors", "select_new_factors"),
                   factor_observation=dict(coverage=True, complete=False, rail=dict(top=227, bottom=622,
                        start=227, end=880), rows=[row(2, "white:测试")]))
    errors = {"timeout": subprocess.TimeoutExpired("mock", 1),
              "command": subprocess.CalledProcessError(1, "mock"),
              "image": cv2.error("bad frame"),
              "stop": RuntimeError("operator_stop")}
    def broken(*args):
        raise errors[failure]
    gestures = []
    def swipe(*args):
        gestures.append(args[4])
        if failure == "command":
            broken()
    device = SimpleNamespace(endpoint=ENDPOINT, command=swipe, capture=broken)
    if failure == "stop":
        with pytest.raises(RuntimeError, match="operator_stop"):
            factor_pages.whole_list(device, initial)
    else:
        result = factor_pages.whole_list(device, initial)
        assert not result["factor_observation"]["complete"]
        assert result["factor_observation"]["scope"] == "partial"
        assert "select_original_factors" in result["actions"]
    assert gestures == ["swipe"]


def test_low_confidence_badge_needs_two_matching_name_crops(d1):
    import numpy as np
    from core import factor_pages
    im = np.zeros((1280,720,3),np.uint8)
    im[171:236,32:688] = (255,180,40)
    token = dict(text="○力量",confidence=.79,bbox=[45,187,128,221])
    catalog = dict(factors=[dict(name="力量",key="blue:力量"),dict(name="耐力",key="blue:耐力")])
    def reread(*labels):
        answers=iter(labels)
        def engine(*a,**k):
            return [[next(answers),.99]], None
        return factor_pages.factor_tokens(im,[token],engine,catalog)[0]
    result=reread("力量","力量")
    assert result["text"]=="力量" and result["source"]=="factor_label_recheck"
    assert reread("力量","耐力")==token
    assert reread("耐力","耐力")==token


def test_clipped_edges_do_not_hide_a_full_row(d1):
    import numpy as np
    from core import factor_pages
    image=np.full((1280,720,3),255,np.uint8)
    image[223:881,701:707]=211
    image[419:881,701:707]=127
    centers=(231,310,389,468,547,626,705,784,863)
    for y in centers:
        image[y-8:y+9,549:566]=(20,191,251)
    data=dict(rows=[dict(key='white:'+str(y),y=y,stars=1) for y in centers],unknown=[dict(y=878)])
    factor_pages.mark_view(image,data,{})
    assert data['coverage'] and data['rail']['start']==223
    assert [item['y'] for item in data['rows']]==list(centers[1:]) and not data['unknown']
    data['rows'].pop(3)
    factor_pages.mark_view(image,data,{})
    assert not data['coverage']


def _monthly_sheet(stars, *, final=False):
    sheet = result(stars, price=None if final else FREE)
    sheet["factor_sheet_kind"] = "last_reroll" if final else "rerolled"
    sheet["actions"].pop("confirm_factors")
    sheet["actions"].update(controls("open_factor_choices"))
    return sheet


def _monthly_card(roll, stars):
    sheet = result(stars)
    sheet.update(factor_sheet_kind="picker", factor_card=roll)
    sheet["actions"].update(controls("factor_card_older", "factor_card_newer"))
    return sheet


def _monthly_notice():
    return {"page":"factor_result","factor_sheet_kind":"picker_notice",
            "actions":controls("continue_factor_choices")}


def test_monthly_all_results_use_best_roll_after_all_confirmations(playback):
    p=playback
    p.bind(plan(rolls=3,tp=0,jewel=0,target=None))
    p.frames=[result(2,price=FREE),confirm(FREE),_monthly_sheet(1),confirm(FREE),
              _monthly_sheet(3),confirm(FREE),_monthly_sheet(1,final=True),
              _monthly_notice(),_monthly_card(3,1),_monthly_card(2,3),
              _monthly_card(1,1),_monthly_card(0,2),_monthly_card(1,1),_monthly_card(2,3),*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions==["factor_reroll","confirm_factor_reroll"]*3+[
        "open_factor_choices","continue_factor_choices"]+["factor_card_older"]*3+[
        "factor_card_newer","factor_card_newer","confirm_factors","confirm_factor_choice"]
    state=out["factor_selection"]
    assert state["best_roll"]==2 and state["free_rolls"]==state["rolls"]==3
    assert [item["score"] for item in state["history"]]==[60,30,90,30]
    assert out["factor_summary"]["score"]==90
    assert not state["tp_spent"] and not state["jewel_spent"]


def test_monthly_short_read_still_draws_last_chance_and_tie_keeps_original(playback):
    p=playback
    p.bind(plan(rolls=3,tp=0,jewel=0,target=None))
    partial=_monthly_sheet(3)
    partial["factor_observation"]["complete"]=False
    p.frames=[result(2,price=FREE),confirm(FREE),_monthly_sheet(2),confirm(FREE),
              partial,confirm(FREE),_monthly_sheet(1,final=True),_monthly_notice(),
              _monthly_card(3,1),_monthly_card(2,1),_monthly_card(1,2),_monthly_card(0,2),*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions.count("factor_reroll")==3
    assert p.actions.count("factor_card_older")==3
    assert out["factor_selection"]["best_roll"]==0
    assert out["factor_summary"]["score"]==60


def test_monthly_wrong_card_content_and_unowned_picker_never_commit(playback):
    p=playback
    p.bind(plan(rolls=1,tp=0,jewel=0,target=None))
    p.frames=[result(2,price=FREE),confirm(FREE),_monthly_sheet(3,final=True),
              _monthly_notice(),_monthly_card(1,3),_monthly_card(0,2),
              _monthly_card(1,1),*TAIL]
    out=p.call()
    assert not out["ok"] and "confirm_factors" not in p.actions
    assert "confirm_factor_choice" not in p.actions

@pytest.mark.parametrize("balance,pending,free", [
    ("1616",True,True), ("17>17",True,True), ("",True,True),
    ("1616",False,False), ("30",True,False), ("30>0",True,False),
    ("宝石30",True,False), ("消耗30",True,False),
])
def test_pass_modal_balance_is_not_a_price(d1, balance, pending, free):
    import numpy as np
    from core.factor_pages import free_reroll_balance
    def token(text,x,y):
        return dict(text=text,bbox=[x,y,x+112,y+25],confidence=.99)
    tokens = [token("重新获得因子通行证生效中",230,460),token("还可重新获得3次！",402,781),
              token("训练值",245,669)]
    if balance:
        tokens.append(token(balance,359,667))
    im=np.full((1280,720,3),255,np.uint8)
    assert free_reroll_balance(im,tokens,None,pending_free=pending) is free
    assert not free_reroll_balance(im,tokens[1:],None,pending_free=True)


def test_actual_tp_balance_region_overrides_pending_free_on_a_debit(d1):
    import numpy as np
    from core.factor_pages import free_reroll_balance
    im=np.full((1280,720,3),255,np.uint8)
    im[677:688,415:422]=100
    tokens=[dict(text=t,bbox=bb,confidence=.99) for t,bb in [
        ("重新获得因子通行证生效中",[257,462,464,482]),
        ("还可重新获得3次！",[429,785,598,811]),
        ("训练值",[245,669,314,697]), ("1616",[359,667,489,697])]]
    def reader(left,right):
        answers=iter((left,left,right,right))
        return lambda *a,**kw:([[next(answers),.99]],None)
    assert free_reroll_balance(im,tokens,reader("16","16"))
    assert not free_reroll_balance(im,tokens,reader("46","16"),pending_free=True)
    assert not free_reroll_balance(im,tokens+[dict(text="宝石",bbox=[250,640,300,665],confidence=.92)],
                                   reader("16","16"),pending_free=True)


def test_unowned_factor_picker_cannot_authorize_a_choice(d1):
    from core.harvest_factors import next_factor_action
    with pytest.raises(RuntimeError, match="unbound"):
        next_factor_action(_monthly_card(1,2),{"harvest_preset":plan()})


def test_white_only_pacer_keeps_lower_blue_with_better_whites(playback):
    p=playback
    chosen=plan(rolls=1,tp=0,jewel=0,target=None)
    profile=chosen["factor_profile"]
    profile["score_scope"]="white"
    profile["weights"].append(dict(key="white:弯道能手",weight=20,min_stars=1))
    p.bind(chosen)
    first=result(3,price=FREE)
    other=_monthly_sheet(1,final=True)
    card=_monthly_card(1,1)
    for frame in (other,card):
        frame["factor_observation"]["rows"].append(row(2,"white:弯道能手"))
    p.frames=[first,confirm(FREE),other,_monthly_notice(),card,_monthly_card(0,3),card,*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert out["factor_summary"]["score"]==40
    assert out["factor_selection"]["best_roll"]==1
    assert out["factor_selection"]["history"][0]["score"]==0



def _manual_card(i, stars, last=3):
    card=_monthly_card(i,stars)
    if not i:card["actions"].pop("factor_card_older")
    if i==last:card["actions"].pop("factor_card_newer")
    return card


def test_resume_carousel_from_middle_scores_every_card_without_spending(playback):
    p=playback
    p.bind(plan(rolls=0,tp=0,jewel=0,target=None))
    p.frames=[_manual_card(i,[1,3,2,1][i]) for i in (2,3,2,1,0,1)]+TAIL
    out=p.call()
    assert out["ok"],out.get("reason")
    state=out["factor_selection"]
    assert state["best_roll"]==1 and state["retained"]["score"]==90
    assert state["tp_spent"]==state["jewel_spent"]==state["rolls"]==0
    assert state["picker_last"]==3
    assert p.actions==["factor_card_newer"]+["factor_card_older"]*3+[
        "factor_card_newer","confirm_factors","confirm_factor_choice"]


def test_resume_picker_notice_prefers_original_on_tie(playback):
    p=playback
    p.bind(plan(rolls=0,tp=0,jewel=0,target=None))
    p.frames=[_monthly_notice(),_manual_card(1,2,1),_manual_card(0,2,1),*TAIL]
    out=p.call()
    assert out["ok"] and out["factor_selection"]["best_roll"]==0,out.get("reason")
    assert p.actions==["continue_factor_choices","factor_card_older","confirm_factors","confirm_factor_choice"]


def test_target_card_single_star_glare_is_reread_before_commit(playback):
    p=playback
    p.bind(plan(rolls=1,tp=0,jewel=0,target=None))
    p.frames=[result(1,price=FREE),confirm(FREE),_monthly_sheet(3,final=True),
              _monthly_notice(),_manual_card(1,3,1),_manual_card(0,1,1),_manual_card(1,2,1),*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions.count("confirm_factors")==1 and p.actions.count("confirm_factor_reroll")==1
    assert out["factor_selection"]["best_roll"]==1


def test_picker_observation_recovers_missing_heading_and_transient_star(d1,monkeypatch):
    from core import harvest_factors as hf
    pending={"rolls":1,"done":True,"multi_result":True,"best_roll":1,"retained":{"rows":[row(3)]}}
    device=SimpleNamespace(endpoint=ENDPOINT,context={"factor_selection":pending,"harvest_preset":plan()})
    stale=_manual_card(1,2,1)
    stale.pop("factor_card")
    seq=iter([_manual_card(1,2,1),_manual_card(1,3,1)])
    device.capture=lambda:dict(next(seq),endpoint=ENDPOINT)
    stop=SimpleNamespace(wait=lambda _:False)
    frame=hf.prepare_picker(device,dict(stale,endpoint=ENDPOINT),stop)
    assert frame["factor_card"]==1 and frame["factor_observation"]["rows"]==[row(3)]
    assert hf._picker_action(frame,pending) is None


def test_picker_header_confidence_dedup_and_disagreement(d1):
    from core.factor_pages import card_controls
    import numpy as np
    im=np.zeros((1280,720,3),np.uint8)
    a=dict(text="新因子 2",confidence=.87,bbox=[270,110,450,164])
    for tokens,expected in (([a],2),([a,a],2),([dict(a,confidence=.84)],None),
                            ([a,dict(a,text="原因子")],None)):
        observation={"actions":{}}
        card_controls(im,tokens,observation)
        assert observation.get("factor_card")==expected

def _extra_notice():
    return {"page":"factor_result", "factor_sheet_kind":"extra_roll_notice",
            "actions":controls("return_to_factor_rolls","enter_factor_picker")}


def test_extra_roll_price_recovery_does_not_replay_or_rescore(playback):
    p=playback
    p.bind(plan(rolls=3,tp=0,jewel=0,target=None))
    missed=_monthly_sheet(1)
    missed["factor_reroll_cost"]=None
    p.frames=[result(3,price=FREE),confirm(FREE),missed,_extra_notice(),
              _monthly_sheet(1),confirm(FREE),_monthly_sheet(3,final=True),
              _monthly_notice(),_monthly_card(2,3),_monthly_card(1,1),_monthly_card(0,3),*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions[2:6]==["open_factor_choices","return_to_factor_rolls",
                             "factor_reroll","confirm_factor_reroll"]
    state=out["factor_selection"]
    assert [r["score"] for r in state["history"]]==[90,30,90]
    assert state["rolls"]==state["free_rolls"]==2 and not state.get("best_roll")
    assert state["tp_spent"]==state["jewel_spent"]==0


@pytest.mark.parametrize("rolls,expected_returns",[(1,0),(3,1)])
def test_extra_warning_no_loop_when_capped_or_unreadable(playback,rolls,expected_returns):
    p=playback
    p.bind(plan(rolls=rolls,tp=0,jewel=0,target=None))
    missed=_monthly_sheet(2)
    missed["factor_reroll_cost"]=None
    p.frames=[result(1,price=FREE),confirm(FREE),missed,_extra_notice(),
              *([missed,_extra_notice()]*expected_returns),_monthly_notice(),
              _monthly_card(1,2),_monthly_card(0,1),_monthly_card(1,2),*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions.count("return_to_factor_rolls")==expected_returns
    assert p.actions.count("enter_factor_picker")==p.actions.count("confirm_factor_reroll")==1
    assert out["factor_selection"]["rolls"]==1


def test_single_new_card_header_needs_two_pagination_dots(d1):
    from core.factor_pages import card_controls
    import numpy as np
    image = np.full((1280,720,3),255,np.uint8)
    header = dict(text="新因子",confidence=.99,bbox=[298,129,423,174])
    def active():
        result = {"actions":{}}
        card_controls(image,[header],result)
        return result.get("factor_card")
    assert active() is None
    image[178:186,348:356]=(24,222,153)
    image[178:186,364:372]=(22,70,121)
    assert active()==1
    image[178:186,380:388]=(22,70,121)
    assert active() is None


def test_event_free_roll_exact_preview_and_unchanged_balance(d1):
    from core.factor_pages import verified_zero_cost, free_reroll_balance
    import numpy as np
    image=np.full((1280,720,3),255,np.uint8)
    image[677:688,415:422]=90
    def reader(*texts):
        replies=iter(texts)
        return lambda *args,**kwargs: ([[next(replies),.995]],None)
    label=dict(text="训练值消耗",bbox=[134,1183,257,1210],confidence=.99)
    zero=dict(text="0",bbox=[262,1190,274,1203],confidence=.746)
    price=[label,zero]
    good="训练值消耗0"
    assert verified_zero_cost(image,price,reader(good,good))
    assert not verified_zero_cost(image,price,reader(good,"训练值消耗30"))
    assert not verified_zero_cost(image,[label,dict(zero,text="30")],reader(good,good))
    assert not verified_zero_cost(image,[label,dict(zero,text="宝石")],reader(good,good))
    tokens=[dict(text=t,bbox=bb,confidence=.99) for t,bb in [
        ("每天可不消耗训练值额外重新获得1次！",[182,492,529,514]),
        ("训练值",[245,669,314,697]),("2929",[358,667,488,697])]]
    assert free_reroll_balance(image,tokens,reader("29","29","29","29"),pending_free=True)
    assert not free_reroll_balance(image,tokens,reader("29","29","29","29"))
    assert not free_reroll_balance(image,tokens,reader("59","59","29","29"),pending_free=True)
    assert not free_reroll_balance(image,tokens,None,pending_free=True)
    assert not free_reroll_balance(image,tokens+[dict(label,text="宝石")],None,pending_free=True)

def test_roll_before_reading_then_scroll_every_card_and_keep_earliest_tie(playback,monkeypatch):
    from core import factor_pages
    p=playback
    selected=plan(rolls=3,tp=30,jewel=0,target=None)
    selected["factor_profile"].update(score_scope="white",
        weights=[dict(key="white:弯道能手",weight=20,min_stars=1)])
    selected["reroll_sources"]=dict(free=True,tp=True,jewel=False)
    p.bind(selected)
    first=result(1,price=FREE,complete=False)
    first.update(factor_multi_offer=True)
    first["factor_observation"]["rows"]=[]
    second=_monthly_sheet(1)
    second["factor_observation"].update(complete=False,coverage=True,rail=dict(top=134,bottom=521))
    third=deepcopy(second)
    third["factor_reroll_cost"]=TP
    last=_monthly_sheet(1,final=True)
    last["factor_observation"].update(complete=False,rows=[])
    def card(i):
        shown=_monthly_card(i,1)
        shown["factor_observation"].update(complete=False,coverage=True,rail=dict(top=205,bottom=655,start=204,end=880))
        return shown
    p.frames=[first,confirm(FREE),second,confirm(FREE),third,confirm(TP),last,
              _monthly_notice(),*[card(i) for i in (3,2,1,0,1)],*TAIL]
    # Each card has a white factor below the fold. Swiping vertically must
    # never change the currently selected card or authorize another draw.
    visited=[]
    base=factor_pages.whole_list
    def scroll(device,observed,*,picker=False):
        if not picker:
            return base(device,observed)
        i=observed["factor_card"]
        visited.append(i)
        assert p.actions.count("confirm_factor_reroll")==3
        top=deepcopy(observed)
        overlap=row(1,"white:直线恢复")
        top["factor_observation"]["rows"].append(overlap)
        bottom=deepcopy(top)
        bottom["factor_observation"].update(rows=[overlap,row([1,3,3,2][i],"white:弯道能手")],
                                           rail=dict(top=430,bottom=880,start=204,end=880))
        frames=iter([bottom,deepcopy(top)])
        fake=SimpleNamespace(endpoint=ENDPOINT,capture=lambda:next(frames),command=lambda *a:None)
        return base(fake,top,picker=True)
    monkeypatch.setattr(factor_pages,"whole_list",scroll)
    monkeypatch.setattr(factor_pages.time,"sleep",lambda _s:None)
    out=p.call()
    assert out["ok"],out.get("reason")
    state=out["factor_selection"]
    assert visited==[3,2,1,0] and state["picker_scores"]==[20,60,60,40]
    assert state["best_roll"]==1 and [r["roll"] for r in state["history"]]==[0,1,2,3]
    assert state["free_rolls"]==2 and state["tp_spent"]==30 and not state["jewel_spent"]
    assert p.actions[-2:]==["confirm_factors","confirm_factor_choice"]


def test_late_picker_read_failure_resumes_without_more_draws(playback,monkeypatch):
    p=playback
    p.bind(plan(rolls=1,tp=0,jewel=0,target=None))
    first=dict(result(1,price=FREE,complete=False),factor_multi_offer=True)
    partial=_monthly_card(0,1)
    partial["factor_observation"]["complete"]=False
    p.frames=[first,confirm(FREE),_monthly_sheet(1,final=True),_monthly_notice(),
              _monthly_card(1,2),partial,_monthly_card(1,2),*TAIL]
    monkeypatch.setattr(time,"sleep",lambda _s:None)
    out=p.call()
    assert not out["ok"] and "factor_picker_list_incomplete" in out["reason"]
    assert "confirm_factors" not in p.actions and p.actions.count("factor_reroll")==1
    p.frames[p.index]=_monthly_card(0,1)
    out=p.call()
    assert out["ok"],out.get("reason")
    assert out["factor_selection"]["picker_scores"]==[30,60]
    assert p.actions.count("factor_reroll")==p.actions.count("confirm_factor_reroll")==1


def test_deferred_roll_rechecks_cost_and_never_uses_a_changed_payment(playback):
    p=playback
    p.bind(plan(rolls=3,tp=0,jewel=0,target=None))
    first=dict(result(1,price=FREE,complete=False),factor_multi_offer=True)
    p.frames=[first,confirm(JEWEL),first,*TAIL]
    out=p.call()
    assert out["ok"],out.get("reason")
    assert p.actions==["factor_reroll","cancel_factor_reroll","confirm_factors","confirm_factor_choice"]
    assert out["factor_selection"]["rolls"]==0 and not out["factor_selection"]["jewel_spent"]


def test_nine_full_rows_without_a_scrollbar_do_not_need_an_extra_row_of_padding(d1):
    import numpy as np
    from core import factor_pages
    im=np.full((1280,720,3),255,np.uint8)
    rows=[dict(key=f"white:{i}",stars=1,y=y) for i,y in enumerate(range(206,839,79))]
    assert len(rows)==9 and rows[-1]["y"]==838
    for r in rows:
        y=r["y"]
        im[y-8:y+9,549:566]=(20,191,251)
    for missing in (False,True):
        data=dict(rows=rows[:-1] if missing else rows,unknown=[],complete=False)
        factor_pages.mark_view(im,data,{})
        assert data["complete"] is not missing


def test_roll_budget_and_price_are_checked_even_when_no_factor_rows_are_read(d1):
    from core.harvest_factors import next_factor_action, authorize_factor_action
    item=dict(result(1,price=FREE,complete=False),factor_multi_offer=True,endpoint=ENDPOINT)
    item["factor_observation"]["rows"]=[]
    ctx=dict(mode="harvest",harvest_active=True,completion_submitted=True,harvest_preset=plan(target=None),
             expected_reroll_cost=FREE,expected_reroll_rows=[])
    assert next_factor_action(item,ctx)=="factor_reroll"
    authorize_factor_action("factor_reroll",item,ctx)
    for replaced in (dict(item,factor_reroll_cost=TP),dict(item,factor_multi_offer=False)):
        with pytest.raises(RuntimeError,match="price_changed"):
            authorize_factor_action("factor_reroll",replaced,ctx)
    for chosen in (plan(rolls=0,target=None),plan(rolls=2,target=None,tp=0)):
        action=next_factor_action(dict(item,factor_reroll_cost=TP),dict(ctx,harvest_preset=chosen,
                                                                     factor_selection={}))
        assert action is None


def test_explicit_goal_still_stops_on_a_verified_hit_but_not_on_a_failed_read(d1):
    from core.harvest_factors import next_factor_action
    item=dict(result(3,price=FREE),factor_multi_offer=True,endpoint=ENDPOINT)
    ctx=dict(mode="harvest",harvest_active=True,completion_submitted=True,harvest_preset=plan())
    assert next_factor_action(item,deepcopy(ctx)) is None
    item["factor_observation"]["complete"]=False
    assert next_factor_action(item,ctx)=="factor_reroll"


def test_manual_carousel_both_arrows_wrap_and_no_draw_ledger(playback):
    p=playback
    p.bind(plan(rolls=0,tp=0,jewel=0,target=None))
    p.frames=[dict(_monthly_card(i,[2,3,1][i]),factor_last_card=2) for i in (1,2,1,0,1)]+TAIL
    out=p.call()
    assert out["ok"],out.get("reason")
    assert out["factor_selection"]["picker_scores"]==[60,90,30]
    assert p.actions==["factor_card_newer","factor_card_older","factor_card_older",
                       "factor_card_newer","confirm_factors","confirm_factor_choice"]
