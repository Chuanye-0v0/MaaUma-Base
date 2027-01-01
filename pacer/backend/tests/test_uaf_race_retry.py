"""Per-race clock controls. Only synthetic screenshots, receipts and mock taps."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from core.career_runtime.screen import Page, Hold
from core.auto_trainer import race_clock_retry as clock
from core.auto_trainer.race_retry_budget import ClockBudget, classify_race, larc_race_kind, normalize, retry_mode
from core.uaf_cn.pilot import Pilot
from core.career_runtime.services import freeze_services


def config(mode="clock", count=1):
    return normalize(dict(enabled=True,max_clock_uses=count,rules={"debut":mode,"maiden":"free"},
                          rescue_maiden=True))


def frame(*labels):
    image=np.full((1280,720,3),244,np.uint8)
    image[1145:1218,378:655]=(64,209,73)
    return Page(image,dict(tokens=[dict(text=t,bbox=[x-14,y-10,x+14,y+10],confidence=.99)
                                   for t,x,y in labels]))


def result():
    return frame(("第2名",200,330),("初级新人战",210,515),("人气第1",619,712),
                 ("重新挑战",214,1182),("下一页",514,1182))


def modal(*more, rank=2, remaining=5, banner=True):
    page=frame((f"挑战结果 第{rank}名",218,165),("是否使用闹钟重新挑战？",310,345),
               (f"重新挑战次数还剩{remaining}次",250,410),("取消",207,1182),("重新挑战",513,1182),
               *((("每天3次免费机会！",312,854),) if banner else ()),*more)
    # The ledger hashes screen bytes. Different remaining counts must be
    # rendered on the synthetic frame too, not only changed in OCR labels.
    page.im[407:415,216:224]=remaining
    page.im[35:90,20:700]=(70,208,50)
    page.im[845:935,180:267]=(170,70,230)
    return page


def host(tmp_path, mode="clock"):
    h=Pilot.__new__(Pilot)
    h.state=dict(turn=11,entered=True,actions=[],pending={"turn":11,"action":"race:goal"},
                 race={"turn":11,"phase":"result","name":None,"goal":True})
    h.plan=dict(goals=[11,28,73,75,77],schedule={},race_retry=config(mode))
    h.log=Mock(root=tmp_path)
    h.dev=SimpleNamespace(serial="127.0.0.1:65535")
    h.eyes=SimpleNamespace(ocr=None)
    h.save=lambda **values:h.state.update(values)
    h.tap=Mock()
    return h


def names(h):
    return [v.args[0] for v in h.tap.call_args_list]


def enter(h):
    proof=dict(rank=2,box=[66,1139,284,78],screen_size=[720,1280])
    with patch.object(clock,'read_result_entry_and_candidate',return_value=(proof,None)):
        assert h.race_screen(result())
        assert names(h)==["open-race-retry"]
        assert h.race_screen(result())
        assert names(h)==["open-race-retry"]


def stock(left,right):
    def read(_image,roi,_reader=None):
        return (str(left if roi[0]<490 else right),.99)
    return patch.object(clock,"_line",side_effect=read)


def ledger(h):
    return ClockBudget(h.log.root,h.plan["race_retry"],portrait=(h.dev.serial,h.state["turn"]))


def test_contract_preserves_old_plans_and_disables_unspecified_kinds():
    assert normalize(None) is None
    assert "race_retry" not in freeze_services({})
    old={"enabled":True,"max_clock_uses":3}
    assert normalize(old)==old and retry_mode(old,"g1")=="clock"
    policy=config()
    assert freeze_services({"race_retry":policy})["race_retry"]==policy
    assert retry_mode(policy,"debut")=="clock" and retry_mode(policy,"maiden")=="free"
    assert retry_mode(policy,"g1")=="off" and retry_mode(None,"debut")=="off"
    assert retry_mode(dict(policy,enabled=False),"maiden")=="off"
    for bad in (dict(rules={"x":"clock"}),dict(rules={"g1":"buy"}),dict(max_clock_uses=True),
                dict(max_clock_uses=6),dict(rescue_maiden="yes")):
        with pytest.raises(ValueError):
            normalize(dict(policy,**bad))


def test_same_race_categories_across_hosts():
    assert classify_race(debut=True,goal=True)==larc_race_kind("初级新人战")=="debut"
    assert classify_race(maiden=True)==larc_race_kind("零胜战")=="maiden"
    assert classify_race(grade="G1",goal=True)=="goal"
    assert classify_race(final=True,goal=True)==larc_race_kind("凯旋门奖")=="finals"
    assert classify_race(grade="G1")==larc_race_kind("",custom={"grade":"G1"})=="g1"
    assert classify_race(grade="G2")==larc_race_kind("",fan=True)=="other"


@pytest.mark.parametrize("mode,before,after,used,action",[
    ("clock",21,20,1,"confirm-race-retry"), ("clock",21,21,0,"confirm-race-retry"),
    ("free",0,0,0,"confirm-race-retry"), ("free",21,20,0,"cancel-race-retry"),
])
def test_open_read_stock_modal_and_prevent_duplicate(tmp_path,mode,before,after,used,action):
    h=host(tmp_path,mode)
    enter(h)
    with stock(before,after):
        assert h.race_screen(modal())
        assert h.race_screen(modal())
    assert names(h)==["open-race-retry",action]
    assert ledger(h).used==used
    assert h.state["pending"]=={"turn":11,"action":"race:goal"}
    if action=="confirm-race-retry":
        assert h.race_screen(frame(("查看结果",257,1179),("前往赛事",362,845)))
        assert names(h)[-1]=="view-race-result"
    else:
        assert h.race_screen(result()) and names(h)[-1]=="rank-next"


def test_same_career_budget_survives_resume_confirmation_and_interruption(tmp_path):
    h=host(tmp_path)
    enter(h)
    with stock(21,20):
        h.race_screen(modal(banner=False))
    assert ledger(h).remaining==0
    resumed=host(tmp_path)
    enter(resumed)
    with stock(20,19):
        resumed.race_screen(modal(banner=False))
    assert names(resumed)[-1]=="cancel-race-retry" and ledger(resumed).used==1
    free=host(tmp_path)
    enter(free)
    with stock(20,20):
        free.race_screen(modal(remaining=3))
    assert names(free)[-1]=="confirm-race-retry" and ledger(free).used==1
    # A new career gets its own independent ledger.
    other=host(tmp_path/"other")
    assert ledger(other).remaining==1
    # Leave budget available so the pending receipt, not the cap, prevents a second charge.
    other.plan['race_retry'] = config(count=2)
    enter(other)
    other.tap.side_effect=OSError("lost input response")
    with stock(10,9),pytest.raises(OSError):
        other.race_screen(modal(banner=False))
    assert ledger(other).retry_pending and ledger(other).used==1
    resumed=host(tmp_path/"other")
    resumed.plan["race_retry"] = config(count=2)
    assert ledger(resumed).remaining == 1
    with stock(10,9),pytest.raises(Hold,match="未确认"):
        resumed.race_screen(modal(banner=False))
    assert not names(resumed)


def test_no_payment_no_unowned_prompt_no_retry_when_disabled(tmp_path):
    h=host(tmp_path,"off")
    assert h.race_screen(result()) and names(h)==["rank-next"]
    h=host(tmp_path, "off")
    assert h.race_screen(modal()) and names(h) == ["cancel-race-retry"]
    h=host(tmp_path)
    h.state['pending'] = None
    with pytest.raises(Hold):
        h.race_screen(modal())
    assert not names(h)
    h=host(tmp_path)
    enter(h)
    with pytest.raises(Hold,match="购买"):
        h.race_screen(modal(("使用萝卜购买",523,630)))
    assert names(h)==["open-race-retry"] and ledger(h).used==0
    assert not clock.retry_text("第1名 是否使用闹钟重新挑战？ 重新挑战次数还剩2次")


def test_maiden_correction_preserves_the_original_schedule_and_checks_suitability(tmp_path):
    h=host(tmp_path)
    h.state.update(turn=12,race=None,pending=None)
    h.before_action=lambda *a:False
    h.advance=lambda t:None
    page=frame(("零胜战第1名",380,117),("零胜",93,790),("比赛",618,1121))
    h.inspect_home=lambda p:(p,dict(turn=12,race_day=False))
    assert h.home(page) and h.state['race']['name']=="零胜战"
    assert h.plan["schedule"]=={}
    assert h._clock_category()=="maiden"
    menu=frame(("赛事一览",60,22),("零胜战第1名",419,120),("零胜战",501,352),
               ("零胜",300,742),("参赛",358,1081))
    with pytest.raises(Hold,match="适性"):
        h.race_screen(menu)
    assert names(h)==['open-race']
    for y in (785,814):menu.im[y-8:y+8,582:597]=(32,185,242)
    menu.im[1049:1110,240:470]=(64,209,73)
    assert h.race_screen(menu) and names(h)[-1]=='review-race'
    assert h.confirmed_race_title(frame(("初级零胜战",352,492)),h.state['race'])
    assert not h.confirmed_race_title(frame(("朝日杯未来锦标赛",352,492)),h.state['race'])


def test_first_win_moving_frame_waits_twice_before_next(tmp_path):
    h = host(tmp_path)
    with patch.object(clock, "read_result_entry_and_candidate", return_value=(None, None)), \
            patch.object(clock, "read_result_entry", return_value=None):
        assert h.race_screen(result()) and h.race_screen(result())
        assert not names(h)
        assert h.race_screen(result()) and names(h) == ["rank-next"]
    h = host(tmp_path)
    entry = dict(rank=2, box=[66, 1139, 284, 78], screen_size=[720, 1280])
    with patch.object(clock, "read_result_entry_and_candidate",
                      side_effect=[(None, None), (entry, None)]), \
            patch.object(clock, "read_result_entry", return_value=None):
        assert h.race_screen(result()) and h.race_screen(result())
    assert names(h) == ["open-race-retry"]


@pytest.mark.parametrize("phase", ["submitted", "result"])
def test_resume_prompt_without_previous_click_uses_saved_budget(tmp_path, phase):
    h = host(tmp_path)
    h.state["race"]["phase"] = phase
    h.prev = None
    with stock(20, 19):
        assert h.race_screen(modal(banner=False)) and ledger(h).used == 1
        assert h.race_screen(modal(banner=False))
    assert names(h) == ["confirm-race-retry"]
    # A fresh process does not retain the previous click. A second loss
    # shows one fewer opportunity, so it is safe to price it as a new retry.
    resumed = host(tmp_path)
    resumed.state = json.loads(json.dumps(h.state))
    with stock(19, 18):
        assert resumed.race_screen(modal(remaining=4, banner=False))
    assert names(resumed) == ["cancel-race-retry"] and ledger(resumed).used == 1


def test_unreadable_price_yields_only_cancel_when_identified(tmp_path):
    h = host(tmp_path)
    with stock(20, 18):
        for _ in range(3):
            assert h.race_screen(modal())
    assert names(h) == ["cancel-race-retry"] and ledger(h).used == 0


@pytest.mark.parametrize("title,custom,fan,kind,allowed,remaining", [
    ("初级 出道前 参加初级新人战", None, None, "debut", True, 1),
    ("零胜战第1名", None, None, "maiden", True, 0),
    ("经典 目标赛", None, None, "goal", False, 0),
    ("第2年 凯旋门奖", None, None, "finals", False, 0),
    ("自选赛", {"grade":"G1"}, None, "g1", True, 0),
    ("粉丝目标", None, {"count":500}, "other", False, 0),
])
def test_larc_race_policy_uses_same_categories_and_budget(tmp_path, title, custom, fan,
                                                         kind, allowed, remaining):
    from scripts.larc_race.policy import _configure_race_policy
    rules = config()
    rules["rules"]["g1"] = "free"
    opt = SimpleNamespace(race_retry=rules, larc_policy=None)
    root = tmp_path / "race"
    root.mkdir()
    (root / "progress.json").write_text(json.dumps(dict(
        run_session_id=root.name, device="offline", next_turn=11)), encoding="utf8")
    context = SimpleNamespace(goal=opt, fan_goal=fan, live_source=None, report={}, run_root=root,
                              run_id=root.name, saved={}, preflight={}, custom_race=custom,
                              debut_clock_retry=None, first_win_rescue=kind == "maiden",
                              incomplete_first_arc_turn=None, clock_budget=ClockBudget(root, rules),
                              steps=[{"result":{"frame_safety":{"visible_text":title}}}])
    with patch("core.auto_trainer.larc_custom_race_catalog.resolve_configured_running_style",
               return_value=("keep", "default")), \
         patch("scripts.larc_race.policy._load_race_tactic_state", return_value={}):
        _configure_race_policy(context)
    assert context.report["retry_kind"] == kind
    assert context.policy.allow_clock_retry is allowed
    assert context.policy.allow_result_retry_entry is allowed
    assert context.clock_budget.allowed_remaining == remaining


def cn_dialog():
    p = frame(("重新挑战",361,329), ("是否使用闹钟进行重新挑战?",356,504),
              ("每天1次免费机会!",411,709), ("重新挑战次数还剩5次",360,845),
              ("取消",201,919), ("重新挑战",519,919))
    p.im[880:955,377:659] = (64,209,73)
    return p


@pytest.mark.parametrize("mode,rank,score,after,expected", [
    ("free", "第4名", .99, 294, "confirm-race-retry"),
    ("clock", "第4名", .99, 294, "confirm-race-retry"),
    ("clock", "4", .99, 293, "confirm-race-retry"),
    ("free", "4", .99, 293, "cancel-race-retry"),
    ("clock", "4", .52, 293, "cancel-race-retry"),
    ("clock", "第1名", .99, 293, "cancel-race-retry"),
    ("clock", "84", .99, 293, "cancel-race-retry"),
])
def test_cn_clock_dialog_rank_missed_by_whole_screen_ocr(tmp_path,mode,rank,score,after,expected):
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    def line(_im, roi, _reader=None):
        if roi[0] < 150 and 365 <= roi[1] <= 445:
            return rank, score
        if roi[0] > 390 and 710 <= roi[1] <= 765:
            return str(294 if roi[0] < 490 else after), .99
        return "", 0.
    h = host(tmp_path, mode)
    with patch.object(SafeAdvancePlanner, "_final_loss_recovery_decision",
                      return_value={"reason":"cancel_clock_retry"}), patch.object(clock, "_line", side_effect=line):
        for _ in range(3):
            assert h.race_screen(cn_dialog())
            if names(h):break
    assert names(h) == [expected]
    assert ledger(h).used == int(expected == "confirm-race-retry" and after < 294)


@pytest.mark.parametrize("saved", [None, {"enabled":False,"max_clock_uses":2}])
def test_disabled_auto_dialog_cancels_without_consuming(tmp_path,saved):
    h = host(tmp_path)
    h.plan["race_retry"] = saved
    assert h.race_screen(modal())
    assert h.race_screen(modal())
    assert names(h) == ["cancel-race-retry"]
    assert not (tmp_path/"session/race_clock_budget.json").exists()


def interrupted(h):
    enter(h)
    h.tap.side_effect = OSError("input response lost")
    with stock(21,20), pytest.raises(OSError):
        h.race_screen(modal(banner=False))
    assert ledger(h).used == 1 and ledger(h).retry_pending
    h.tap.reset_mock(side_effect=True)


def later_race(h):
    h.plan["race_retry"]["rules"]["goal"] = "clock"
    h.state.update(turn=28, race=dict(turn=28,goal=True,name=None,phase="result"),
                   pending=dict(turn=28,action="race:goal"))


def test_winner_is_not_blocked_by_prior_unconfirmed_clock(tmp_path):
    h = host(tmp_path)
    interrupted(h)
    lineup = frame(("查看结果",253,1182),("前往赛事",367,891))
    assert h.race_screen(lineup) and names(h)==["view-race-result"]
    assert ledger(h).used == 1 and not ledger(h).retry_pending
    later_race(h)
    winner = frame(("第1名",205,326),("人气第2",597,780),("重新挑战",230,1184),("下一页",514,1183))
    with patch.object(clock,"read_result_entry_and_candidate",return_value=(None,None)):
        assert h.race_screen(winner)
    assert names(h)==["view-race-result","rank-next"]
    assert ledger(h).used==1


@pytest.mark.parametrize("after,action",[(20,"confirm-race-retry"), (19,"cancel-race-retry")])
def test_new_race_releases_lock_but_preserves_reserved_cost(tmp_path,after,action):
    h = host(tmp_path)
    interrupted(h)
    later_race(h)
    enter(h)
    with stock(20,after):
        assert h.race_screen(modal(remaining=4))
    assert names(h)[-1]==action
    assert ledger(h).used==1 and not ledger(h).retry_pending


def test_lost_ack_does_not_replay_old_prompt_or_charge_twice(tmp_path):
    h=host(tmp_path)
    interrupted(h)
    resumed=host(tmp_path)
    resumed.state=json.loads(json.dumps(h.state))
    with stock(21,20):
        for _ in range(3):
            assert resumed.race_screen(modal(banner=False))
    assert names(resumed)==[]
    assert ledger(resumed).used==1 and ledger(resumed).retry_pending


@pytest.fixture
def style_plan(tmp_path):
    from core.uaf_cn.plan import compile_request
    roster=[dict(card_id=cid,name="测试",outfit=f"测试{cid}") for cid in (104601,104602)]
    goals=[dict(type='debut',turn=11),dict(type='condition',turn=23,condition_type=3),
           dict(type='race',turn=30),dict(type='branch',turn=31),dict(type='final',turn=73)]
    for key,items in (('roster',roster),('supports',[]),('goals',[
            dict(card_id=104601,goals=goals),dict(card_id=104602,goals=[dict(type='debut',turn=11)])])):
        (tmp_path/f'{key}.json').write_text(json.dumps(dict(entries=items)),encoding='utf8')
    def build(**changes):
        request=dict(schema='maauma.uaf.request.v1',mode='parent',strategy_id='uaf.r3.gauge_ue',
                     character_id='104601',races=['race.4514.junior.11.second','race.1010.classic.05.second'])
        request.update(changes)
        return compile_request(request,reference=tmp_path)
    return build


def test_style_plan_roundtrip_and_verified_identity(style_plan):
    from core.uaf_cn.plan import resolve_race_style as resolve
    dirt='race.4514.junior.11.second'
    derby='race.1010.classic.05.second'
    old=style_plan()
    assert old==style_plan(running_style='inherit',race_running_styles={'goal.30':'inherit',derby:'auto'})
    assert resolve(old,30,goal=True) is None and resolve(old,33,race_id=derby) is None
    plan=style_plan(running_style='front',race_running_styles={dirt:'leader',derby:'keep','goal.30':'chaser'})
    assert plan['max_risk']==old['max_risk'] and plan['skill_target']==old['skill_target']
    plan=json.loads(json.dumps(plan))
    assert resolve(plan,21,race_id=dirt)=='leader'
    assert resolve(plan,30,goal=True)=='back'
    assert resolve(plan,33,race_id=derby)=='keep'
    assert resolve(plan,33,race_id='race.1009.classic.05.second')=='front'
    assert resolve(plan,21,race_id='race.4511.junior.11.second')=='front'
    assert resolve(plan,33,goal=True)=='front'
    assert resolve(plan,33)=='front'
    assert resolve(plan,30,goal=False)=='front'
    assert resolve(dict(plan,uma_id=104602),30,goal=True)=='front'
    assert resolve(dict(plan,uma_id=None,race_style_uma_id=None),30,goal=True)=='front'
    assert resolve(dict(plan,schedule={}),21,race_id=dirt)=='front'
    assert resolve(plan,None,goal=True) is None and resolve(plan,True) is None
    # Different callers may explicitly retain the in-game tactic on a single race.
    active=style_plan(mode='regular',strategy_id='uaf.n1l.reserve',fan_race=dirt,
                      race_running_styles={dirt:'betweener','goal.30':'keep'})
    assert resolve(active,21,race_id=dirt)=='middle'
    assert resolve(active,30,goal=True)=='keep'
    assert resolve(active,33,race_id=derby) is None


@pytest.mark.parametrize('invalid',[
    {'running_style':'bogus'}, {'race_running_styles':[]},
    {'race_running_styles':{'goal.30':True}},
    {'character_id':'104602','race_running_styles':{'goal.30':'back'}},
    *[{'race_running_styles':{key:'leader'}} for key in (
        'goal.11','goal.23','goal.31','goal.33','goal.73','goal.030','scenario.derby','1010',
        'race.1009.classic.05.second','race.4511.junior.11.second','race.1010.classic.05.second ')]
])
def test_style_plan_refuses_unscheduled_or_unconfirmed_races(style_plan,invalid):
    with pytest.raises(Hold,match='跑法'):
        style_plan(**invalid)


@pytest.mark.parametrize('mode',['direct_career','parent_career'])
def test_uaf_workflow_preserves_style_keys_without_expanding_larc(mode):
    from core.career_workflow_library_v2_parts.compiler import _preview_document
    dirt='race.4514.junior.11.second'
    recipe=dict(setup={'character_id':'104601'},running_style='betweener',custom_races=[dirt],
                race_running_styles={'goal.30':'keep',dirt:'chaser'})
    def options(scenario,r):
        return _preview_document(dict(scenario_id=scenario,recipe=r),mode)['policies']['default']['career_options']
    saved=options('uaf',recipe)
    assert saved['running_style']=='middle'
    assert saved['race_running_styles']=={'goal.30':'keep',dirt:'back'}
    assert saved['custom_races']==[dirt]
    with pytest.raises(ValueError):options('larc',dict(recipe,custom_races=[]))
    with pytest.raises(ValueError):options('uaf',dict(recipe,race_running_styles={'goal.78':'front'}))
    assert options('larc',dict(recipe,custom_races=[],race_running_styles={'scenario.derby':'back'}))[
        'race_running_styles']=={'scenario.derby':'back'}


@pytest.mark.parametrize("cid",["104601","104602"])
def test_junior_dirt_preop_both_falcon_costumes(tmp_path,cid):
    from core.uaf_cn.plan import race_map, calendar
    from core.uaf_cn.races import races_for_plan
    from core.auto_trainer.larc_custom_race_catalog import normalize_custom_races
    a="race.4505.junior.10.first"
    b="race.4514.junior.11.second"
    alternate="race.4511.junior.11.second"
    events = [dict(type="debut",turn=11),dict(type="condition",turn=24,condition_type=2,count=2)]
    roster=[dict(card_id=int(cid),name="醒目飞鹰",outfit="测试")]
    for key,items in (("roster",roster),("goals",[dict(card_id=int(cid),goals=events)]),("supports",[])):
        (tmp_path/(key+".json")).write_text(json.dumps(dict(entries=items)),encoding="utf8")
    schedule=[a,b]
    assert normalize_custom_races([b,a],scenario="uaf")==schedule
    with pytest.raises(ValueError):
        normalize_custom_races([a])
    with pytest.raises(ValueError):
        normalize_custom_races([b,alternate],scenario="uaf")
    with pytest.raises(Hold,match="同一日期"):
        calendar(events,[b,alternate])
    with pytest.raises(Hold,match="冲突"):
        calendar([*events,dict(type="race",turn=18)],[a])
    from core.uaf_cn.plan import compile_request
    plan=compile_request(dict(schema="maauma.uaf.request.v1",mode="parent",strategy_id="uaf.r3.gauge_ue",
                              character_id=cid,races=schedule,finish="skip"),reference=tmp_path)
    assert plan["schedule"]=={"18":a,"21":b}
    assert len([v for v in race_map().values() if v[1]["grade"]=="Pre-OP" and v[1]["surface"]=="dirt"])==6
    by_turn=races_for_plan(plan)
    assert set(by_turn)=={18,21}
    h=host(tmp_path)
    h.plan=plan
    h.state.update(turn=21, race=dict(turn=21,goal=False,phase="ready",name=by_turn[21]))
    assert h._clock_category()=="other"
    assert h.selected_race_visible(frame(("卡特兰赏",496,348)),by_turn[21])
    assert not h.selected_race_visible(frame(("喙冬青奖",502,347)),by_turn[21])
    assert h.find_race_in_list(frame(("PRE-OP",293,734),("东京泥地1600米",461,733)),by_turn[21])
    assert h.find_race_in_list(frame(("PRE-OP",293,734),("京都泥地1800米",461,733)),by_turn[21]) is None
    assert h.find_race_in_list(frame(("G1",293,734),("东京泥地1600米",461,733)),by_turn[21]) is None
    assert h.confirmed_race_title(frame(("嘉德丽雅兰赏",351,541)),h.state["race"])
    assert not h.confirmed_race_title(frame(("京都泥地1800米",230,680),("OP",70,414)),h.state["race"])

def test_manual_retry_after_next_resumes_same_turn_and_does_not_spend(tmp_path):
    from core.career_runtime.flow import NEXT_HANDLER, REOBSERVE
    h = host(tmp_path)
    h.idle = 0
    h.plan.pop("race_retry")
    race = "广播协会英里杯"
    h.state.update(turn=32, pending={"turn":32,"action":"race:"+race},
                   race=dict(turn=32, name=race, goal=False, phase="result"))
    assert h.race_screen(result()) and h.state["race"]["phase"] == "ranked"
    prompt = frame(("重新挑战",360,329), ("是否使用闹钟进行重新挑战？",354,504),
                   ("重新挑战次数还剩5次",362,843), ("取消",201,919), ("重新挑战",516,917))
    assert h._loading(prompt) is REOBSERVE
    assert names(h) == ["rank-next"]
    # Restart at the lineup after the player has decided on the clock.
    h = _resume_ranked(h, tmp_path)
    lineup = frame(("广播协会英里杯",355,42), ("查看结果",254,1174), ("前往赛事",468,1175))
    assert h._loading(lineup) is NEXT_HANDLER
    assert h.race_screen(lineup) and h.state["race"]["phase"] == "result"
    assert h.tap.call_args.args == ("view-race-result",(254,1174))
    assert h.race_screen(frame(("点击",360,1055)))
    fade = frame(("GI广播协会英里杯",158,522),("东京草地1600米(英里)逆",184,567),
                 ("人气第1",623,733), ("3/4身位",630,839), ("人气第7",624,877))
    for _ in range(10):
        assert h._loading(fade) is REOBSERVE
    winner = frame(("第1名",193,321),("人气第1",623,733),("下一页",509,1178),
                   ("重新挑战",223,1178))
    assert h._loading(winner) is NEXT_HANDLER
    assert h.race_screen(winner)
    assert names(h)==["view-race-result","show-rank","rank-next"]
    assert h.state["turn"] == 32 and h.state["actions"] == []
    assert h.state["pending"] == {"turn":32,"action":"race:"+race}
    assert "clock_budget" not in h.state and not list(tmp_path.iterdir())


def _resume_ranked(previous, tmp_path):
    h = host(tmp_path)
    h.idle = 0
    h.plan = previous.plan
    h.state = json.loads(json.dumps(previous.state))
    return h


def test_manual_retry_during_animation_accepts_click_only_on_race_page(tmp_path):
    h = host(tmp_path)
    h.state["race"]["phase"] = "ranked"
    assert not h.race_screen(frame(("点击",360,1055)))
    assert h.race_screen(frame(("第1名",183,348),("点击",360,1055)))
    assert names(h) == ["show-rank"]


def test_manual_retry_wait_keeps_clock_choice_with_player(tmp_path):
    from core.career_runtime.flow import NEXT_HANDLER, REOBSERVE
    h = host(tmp_path)
    h.idle = 0
    q = frame(("重新挑战",360,329),("是否使用闹钟进行重新挑战？",351,504),
              ("取消",202,917),("重新挑战",516,917))
    h.state["race"]["phase"] = "ranked"
    assert h._loading(q) is REOBSERVE
    with pytest.raises(Hold,match="手动"):
        h._loading(q)
    assert h.log.wait.call_count == 1
    assert not names(h) and not list(tmp_path.iterdir())
    for phase, retry in (("result","opening"), ("submitted",None), ("result",None)):
        h.state["race"].update(phase=phase,retry_phase=retry)
        assert h._loading(q) is NEXT_HANDLER
        assert h._loading(modal()) is NEXT_HANDLER


def test_manual_retry_transition_never_clicks_missing_or_unrelated_controls(tmp_path):
    from core.career_runtime.flow import NEXT_HANDLER, REOBSERVE
    h = host(tmp_path)
    h.idle = 0
    h.state["race"]["phase"] = "ranked"
    fade = frame(("东京草地1600米",190,567),("人气第1",623,733),("人气第7",624,877))
    assert h._loading(fade) is REOBSERVE
    with pytest.raises(Hold,match="排名"):
        for _ in range(60):
            h._loading(fade)
    assert h._loading(frame(("人气第1",620,733),("人气第2",625,877))) is NEXT_HANDLER
    assert not h.race_screen(frame(("查看结果",254,1174)))
    assert not h.race_screen(frame(("取消",201,919),("查看结果",254,1174),("前往赛事",468,1175)))
    for phase in ("menu","ready"):
        h.state["race"]["phase"]=phase
        assert not h.race_screen(frame(("查看结果",254,1174),("前往赛事",468,1175)))
    assert not names(h)



def test_fan_banner_missing_runs_the_scheduled_race(tmp_path):
    h=host(tmp_path)
    h.plan.update(goals=[],fan_race="race.1010.classic.05.second",schedule={"33":"race.1010.classic.05.second"})
    h.state.update(turn=33,race=None,pending=None)
    h.inspect_home=lambda p:(p,dict(turn=33,race_day=False))
    h.before_action=lambda *args:False
    h.open_race=Mock()
    p=frame(("养成",66,33),("训练",360,1017),("技能",603,1018),("比赛",605,1159))
    assert h.home(p)
    h.open_race.assert_called_once()
    assert h.open_race.call_args.args[2]=="东京优骏（全国德比）"


def test_consecutive_warning_digit_is_optional_and_acknowledged_once(tmp_path):
    h=host(tmp_path)
    h.state.update(pending=None,race_streak=2,race=dict(turn=11,goal=True,phase="menu",name=None))
    q=frame(("连续参赛",360,395),("可能导致干劲低下",355,620),("取消",204,840),("确定",520,840))
    q.im[816:860,377:658]=(64,209,73)
    assert h.race_screen(q)
    assert names(h)==["planned-consecutive"] and h.state["race_streak"]==2
    assert h.state["race"]["streak_ack"]
    h.state.update(race=dict(turn=10,goal=True,phase="menu",name=None))
    with pytest.raises(Hold):h.race_screen(q)
    assert names(h)==["planned-consecutive"]

def test_ranked_prompt_explicit_off_only_declines_once(tmp_path,monkeypatch):
    from core.career_runtime.flow import REOBSERVE
    h=host(tmp_path,"off")
    h.state["race"]["phase"]="ranked"
    q=frame(("重新挑战",360,329),("是否使用闹钟进行重新挑战？",351,504),("取消",202,917),("重新挑战",516,917))
    monkeypatch.setattr(clock,"decline_retry",lambda *_:dict(layout="modal",screen_size=[720,1280]))
    assert h._loading(q) is REOBSERVE and h._loading(q) is REOBSERVE
    assert names(h)==["cancel-race-retry"] and not list(tmp_path.iterdir())



def _shortfall_list(suitable=False, recommended_reward=1000, *, scroll=False, goal=True):
    banner = (("获得3000名粉丝",318,90),("达成条件剩余",435,119),("1,679人",557,120)) if goal else ()
    p=frame(("赛事一览",69,22),("初级12月上半月",240,55),*banner,
            ("石楠花奖",512,342),("粉丝数",64,544),("1,321人",107,571),
            ("初级12月上半月",359,649),("推荐!",635,717),
            ("PRE-OP阪神草地2000米(中距离)顺·内",468,742),
            ("石楠花奖",144,778),("★草地",613,782),("★中距离",617,812),
            (f"+{recommended_reward:,}人",382,799),
            ("G1",293,895),("阪神草地1600米(英里)顺·外",488,894),("朝日杯",147,920),
            ("未来锦标赛",145,949),("★草地",613,935),("+7,000人",382,952),
            ("★英里" if suitable else "英里",631,967),
            ("预测",139,1082),("参赛",361,1084),("参赛计划",604,1081),("返回",88,1232))
    p.im[1046:1119,220:500]=(39,211,89)
    if scroll:
        p.im[692:1010,697:704]=214
        p.im[692:778,697:704]=124
    return p


def _shortfall_host(tmp_path):
    h=host(tmp_path)
    h.state.update(turn=21,pending={"turn":21,"action":"train:0"},race=None,wins=[])
    h._align_resume=True
    return h


def test_fan_shortfall_dialog_and_resume_to_recommended_preop(tmp_path):
    h=_shortfall_host(tmp_path)
    q=frame(("目标粉丝数不足",361,330),("距离目标期限还剩3回合",358,410),
            ("通过参赛获得粉丝吧。",238,796),("取消",201,919),("前往赛事",519,919))
    q.im[880:956,377:659]=(64,209,73)
    assert h.in_career_screen(q) and h.race_screen(q)
    assert h.state["turn"]==21 and h.state["pending"]["turn"]==21
    assert h.race_screen(q)
    assert names(h)==["fan-race-menu"]
    assert h.race_screen(_shortfall_list())
    assert h.state["race"]["name"]=="石楠花奖"
    assert h.state["turn"]==22 and h.state["pending"] is None and len(h.state["actions"])==1
    assert names(h)==["fan-race-menu","review-race"]
    assert not h.plan["schedule"]
    confirm=frame(("参赛确认",360,310),("石楠花奖",361,541),("是否参赛",300,701),("参赛",518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm)
    assert h.state["pending"]=={"turn":22,"action":"race:石楠花奖"}
    assert h.state["race"]["phase"]=="submitted" and h._clock_category()=="other"


@pytest.mark.parametrize("suitable,expected",[(True,"京都初级锦标赛"),(False,"石楠花奖")])
def test_fan_shortfall_best_partial_reward_beats_recommended_preop(tmp_path,suitable,expected):
    h=_shortfall_host(tmp_path)
    p=_shortfall_list(suitable)
    replace={"获得3000名粉丝":"获得5000名粉丝","1,679人":"3,999人","1,321人":"1,001人",
             "G1":"GIII","朝日杯":"京都初级锦标赛","未来锦标赛":"","+7,000人":"+3,300人"}
    p.labels=[(replace.get(t,t),x,y) for t,x,y in p.labels if replace.get(t,t)]
    assert h.race_screen(p)
    assert h.state["race"]["name"]==expected


def test_fan_shortfall_list_prefers_suitable_covering_alternative(tmp_path):
    h=_shortfall_host(tmp_path)
    sheet=_shortfall_list(True)
    assert h.in_career_screen(sheet) and h.race_screen(sheet)
    assert h.state["race"]["name"]=="朝日杯未来锦标赛"
    assert h._clock_category()=="g1"
    assert names(h)==["select-planned"]
    assert h.state["pending"] is None
    sheet.labels=[("朝日杯未来锦标赛" if s=="石楠花奖" and y<400 else s,x,y) for s,x,y in sheet.labels]
    assert h.race_screen(sheet) and names(h)[-1]=="review-race"
    assert not h.state["pending"]


def _scheduled_shortfall(tmp_path):
    h=_shortfall_host(tmp_path)
    h.plan['schedule']={'22':'race.1022.junior.12.first'}
    sheet=_shortfall_list(suitable=True)
    replacements={'1,679人':'679人','1,321人':'9,321人','获得3000名粉丝':'获得10000名粉丝'}
    sheet.labels=[(replacements.get(t,t),x,y) for t,x,y in sheet.labels]
    sheet.text='|'.join(t for t,_,_ in sheet.labels)
    return h,sheet


@pytest.mark.parametrize('warning',[False,True])
def test_fan_shortfall_honors_suitable_schedule_over_recommendation(tmp_path,warning):
    h,sheet=_scheduled_shortfall(tmp_path)
    if warning:
        dialog=frame(('目标粉丝数不足',361,330),('距离目标期限还剩3回合',358,410),
                     ('通过参赛获得粉丝吧。',238,796),('取消',201,919),('前往赛事',519,919))
        dialog.im[880:956,377:659]=(64,209,73)
        assert h.race_screen(dialog)
    assert h.race_screen(sheet)
    title='朝日杯未来锦标赛'
    assert names(h)[-1]=='select-planned' and h.state['race']['name']==title
    assert h._clock_category()=='g1' and h.state['pending'] is None
    sheet.labels=[(title if t=='石楠花奖' and y<400 else t,x,y) for t,x,y in sheet.labels]
    assert h.race_screen(sheet) and names(h)[-1]=='review-race'
    confirm=frame(('参赛确认',360,310),(title,361,541),('是否参赛',300,701),('参赛',518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm) and names(h)[-1]=='confirm-race'
    assert h.state['pending']==dict(turn=22,action='race:'+title)
    assert h.plan['schedule']=={'22':'race.1022.junior.12.first'}


@pytest.mark.parametrize('reason',['unsuitable','short','locked','removed','other_day'])
def test_fan_shortfall_schedule_priority_requires_current_eligible_cover(tmp_path,reason):
    h,sheet=_scheduled_shortfall(tmp_path)
    if reason=='unsuitable':
        sheet.labels=[('英里' if t=='★英里' else t,x,y) for t,x,y in sheet.labels]
    elif reason=='short':
        sheet.labels=[('+500人' if t=='+7,000人' else t,x,y) for t,x,y in sheet.labels]
    elif reason=='locked':
        sheet.labels.append(('无法参赛',529,930))
    elif reason=='removed':
        h.state.update(uaf_schedule={},uaf_fixed=[])
    else:
        h.plan['schedule']={'32':'race.1007.classic.05.first'}
    assert h.race_screen(sheet)
    assert h.state['race']['name']=='石楠花奖' and names(h)==['review-race']
    assert h.state['pending'] is None


@pytest.mark.parametrize('found',[False,True])
def test_fan_shortfall_scans_for_scheduled_cover_and_keeps_first_fallback(tmp_path,found):
    h=_shortfall_host(tmp_path)
    h.plan['schedule']={'22':'race.1022.junior.12.first'}
    first=_shortfall_list(scroll=True,recommended_reward=2000)
    first.labels=[('其他赛事' if t=='朝日杯' else t,x,y) for t,x,y in first.labels]
    assert h.race_screen(first) and names(h)==['scan-fan-races']
    assert not h.state.get('race') and h.state['pending'] is None
    second=_shortfall_list(suitable=True)
    second.labels=[('另一场赛事' if t=='石楠花奖' else t,x,y) for t,x,y in second.labels]
    if not found:
        second.labels=[('未排赛事' if t=='朝日杯' else t,x,y) for t,x,y in second.labels]
    assert h.race_screen(second)
    assert h.state['race']['name']==('朝日杯未来锦标赛' if found else '石楠花奖')
    assert names(h)[-1]==('select-planned' if found else 'scroll-races-up')
    assert not h.state.get('fan_search') and h.state['pending'] is None


def test_fan_shortfall_scrolls_before_fallback_and_does_not_steal_other_lists(tmp_path):
    h=_shortfall_host(tmp_path)
    assert not h.race_screen(_shortfall_list(goal=False)) and not h.tap.called
    assert h.race_screen(_shortfall_list(scroll=True))
    assert names(h)==["scan-fan-races"]
    assert h.race_screen(_shortfall_list(suitable=True))
    assert h.state["race"]["name"]=="朝日杯未来锦标赛"
    assert names(h)[-1]=="select-planned"


def test_fan_recovery_resumes_off_clock_meet_without_fabricating_turns(tmp_path):
    h=_shortfall_host(tmp_path)
    q=frame(("大赛结束",360,97),("大赛成绩",76,202),("获胜15",130,296),("入围",510,294),
            ("竞技详情",81,339),("继续",359,1112))
    q.info["fields"]={"大赛获胜项目":15}
    q.im[1075:1147,220:501]=(64,209,73)
    assert h.in_career_screen(q) and h.meet_screen(q)
    assert names(h)==["meet-continue"] and h.state["wins"]==[]
    assert not h.state["actions"] and h.state["turn"]==21
    h.advance(24)
    assert h.state["turn"]==24 and h.state["wins"]==[15]
    assert not h.state["actions"] and not h.state["pending"]
    h.advance(24)
    assert h.state["wins"]==[15]
    assert not h.meet_screen(frame(("继续",360,1100),("竞技详情",100,301)))



def test_follow_up_fans_are_read_not_predicted_and_cannot_replace_a_later_plan(tmp_path):
    for goal, should_run in [("达成条件剩余679人",True),("达成条件已达成",False)]:
        h=_shortfall_host(tmp_path)
        h.state.update(turn=23,pending=None,fan_check_after=22)
        h.before_action=lambda *_:False
        h.inspect_home=lambda p:(p,dict(turn=23,race_day=False))
        h.observe=Mock(return_value=({},{}))
        h.execute_choice=Mock()
        h.plan["schedule"]={"32":"race.1007.classic.05.first"}
        home=frame(("获得3000名粉丝",310,88),(goal,415,117),("赛事",592,1157))
        assert h.home(home)
        assert ("fan-race-menu" in names(h)) is should_run
        assert h.plan["schedule"]=={"32":"race.1007.classic.05.first"}
        assert not h.state["pending"]


def test_fan_list_wrong_month_and_ineligible_race_are_not_chosen(tmp_path):
    h=_shortfall_host(tmp_path)
    p=_shortfall_list(suitable=True)
    p.labels=[("初级12月下半月" if y==649 else t,x,y) for t,x,y in p.labels]
    assert not h.race_screen(p)
    assert not h.tap.called and h.state["turn"]==21
    p=_shortfall_list(suitable=True)
    p.labels.append(("参赛条件不足",370,912))
    assert h.race_screen(p)
    assert h.state["race"]["name"]=="石楠花奖"
    assert names(h)==["review-race"]


def test_fan_shortfall_scroll_fallback_returns_to_top_split_title_race(tmp_path):
    h=_shortfall_host(tmp_path)
    def make_page0(selected_top):
        labels=[("赛事一览",69,22),("初级12月上半月",240,55),
                ("获得3000名粉丝",318,90),("达成条件剩余",435,119),("1,679人",557,120),
                *selected_top,("粉丝数",64,544),("1,321人",107,571),
                ("初级12月上半月",359,649),("推荐!",635,717),
                ("PRE-OP阪神草地2000米(中距离)顺·内",468,742),
                ("石楠",96,777),("花奖",174,779),("★草地",613,782),("★中距离",617,812),
                ("+1,000人",382,799),
                ("G1",293,895),("阪神草地1600米(英里)顺·外",488,894),
                ("其他赛事",144,932),("草地",613,935),("+500人",382,952),("英里",631,967),
                ("预测",139,1082),("参赛",361,1084),("参赛计划",604,1081),("返回",88,1232)]
        p=frame(*labels)
        p.im[1046:1119,220:500]=(39,211,89)
        p.im[692:1010,697:704]=214
        p.im[692:778,697:704]=124
        return p

    page0=make_page0([("未选赛事",512,342)])
    assert h.race_screen(page0)
    assert names(h)==["scan-fan-races"]

    page1=frame(("赛事一览",69,22),("初级12月上半月",240,55),
                ("获得3000名粉丝",318,90),("达成条件剩余",435,119),("1,679人",557,120),
                ("未选赛事",512,342),("粉丝数",64,544),("1,321人",107,571),
                ("初级12月上半月",359,649),
                ("OP中京泥地1400米(短距离)左",468,742),
                ("次要赛事",144,778),("泥地",613,782),("+400人",382,799),("短距离",631,812),
                ("预测",139,1082),("参赛",361,1084),("参赛计划",604,1081),("返回",88,1232))
    page1.im[1046:1119,220:500]=(39,211,89)
    assert h.race_screen(page1)
    assert h.state["race"]["name"]=="石楠花奖"
    assert h.state["race"]["scroll"]==7
    assert names(h)==["scan-fan-races","scroll-races-up"]

    assert h.race_screen(page0)
    assert names(h)[-1]=="select-planned"

    page0_selected=make_page0([("石楠",472,343),("花奖",548,341)])
    assert h.race_screen(page0_selected)
    assert names(h)[-1]=="review-race"

    confirm=frame(("参赛确认",360,310),("石楠",322,542),("花奖",402,540),
                  ("草地2000米",260,680),("是否参赛",300,701),("参赛",518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm)
    assert names(h)[-1]=="confirm-race"
    assert h.state["pending"]=={"turn":22,"action":"race:石楠花奖"}


def test_off_clock_uaf_meet_advances_all_five_screens_and_syncs_wins_on_next_date(tmp_path):
    from core.uaf_cn import races as races_mod
    h=_shortfall_host(tmp_path)

    s1=frame(("U.A.F.",59,22),("摸底测试",556,54),("直播",605,96),
             ("UIRIF3",353,520),("大赛期待位",356,729),("盛况空前的预感",359,771),
             ("实战",359,1007),("U.A.F.",363,1109),
             ("跳过",255,1249),("缩短版",419,1249),("记录",551,1253))
    assert h.in_career_screen(s1)
    assert not h.story(s1)
    assert h.meet_screen(s1)
    assert names(h)==["compete-meet"]

    s2=frame(("摸底测试",578,54),("机枪接球",587,101),
             ("U.A.F",367,641),("爱丽速子",306,1093),("特雷森学园",301,1126))
    with patch.object(races_mod,"meet_skip_button",return_value=(655,1216)):
        assert h.in_career_screen(s2)
        assert h.meet_screen(s2)
        assert names(h)==["compete-meet","skip-uaf-intro"]
        assert not h.meet_screen(s2)

    s3=frame(("大赛结束",368,100),("大赛成绩",63,197),
             ("获胜",145,274),("14",220,274),("入围1",523,274),
             ("竞技详情",63,347),("继续",359,1112))
    s3.im[1075:1147,220:501]=(64,209,73)
    assert h.in_career_screen(s3)
    assert h.meet_screen(s3)
    assert h.state["resumed_meet"]=={"wins":14}
    assert names(h)[-1]=="meet-continue"

    s4=frame(("总冠军",359,876),("优胜数14",294,1055),("结果详情",432,1054),("继续",361,1181))
    s4.im[1145:1215,220:501]=(64,209,73)
    assert h.in_career_screen(s4)
    assert h.meet_screen(s4)
    assert h.state["resumed_meet"]=={"wins":14}
    assert names(h)[-1]=="meet-continue"

    s5=frame(("TRIALS1STSTAGE",361,238),("摸底测试",361,320),("获胜",591,376),
             ("选拔赛第1轮",360,456),("最终决赛",361,864),
             ("举办",103,923),("高级12月下半月结束时",277,924),("继续",360,1113))
    s5.im[1075:1147,220:501]=(64,209,73)
    assert h.in_career_screen(s5)
    assert h.meet_screen(s5)
    assert names(h)[-1]=="meet-overview"

    h.advance(24)
    assert h.state["turn"]==24
    assert h.state["pending"] is None
    assert h.state["wins"]==[14]
    assert h.state["resumed_meet"] is None


def test_meet_entry_never_trapped_in_story_when_fire_ocr_fluctuates(tmp_path):
    h=_shortfall_host(tmp_path)
    for noise in ("UIRIF3","URR","URF","UAR"):
        p=frame(("U.A.F.",59,22),(noise,360,520),("大赛期待位",356,729),
                ("实战",359,1007),("U.A.F.",363,1109),
                ("跳过",255,1249),("缩短版",419,1249),("记录",551,1253))
        assert not h.story(p)

def _placement_warning(*extra, requirement="还需在三级赛事赛事1次进入第3，努力达成吧。"):
    p=frame(("目标达成次数不足",361,329),("距离目标期限还剩2回合",357,410),
            ("未达成目标赛事的战绩要求。",266,782),(requirement,355,810),
            ("取消",201,919),("前往赛事",518,919),*extra)
    p.im[880:956,377:659]=(64,209,73)
    return p


def _placement_list(*, banner=(), grade="GIII", reward=True, scroll=False):
    p=frame(("赛事一览",69,22),("经典级4月上半月",240,55),*banner,
            ("未央奖",511,342),("经典级4月上半月",359,649),
            ("推荐!",637,717),("OP阪神草地1800米(中距离)顺",467,742),
            ("未央奖",144,778),("★草地",613,782),("★中距离",617,812),("+5,000人",382,799),
            (grade,295,895),("阪神草地1600米(英里)顺·外",488,894),("阿灵顿杯",147,920),
            ("★草地",613,935),("★英里",631,967),
            *((("+3,800人",382,952),) if reward else ()),
            ("预测",139,1082),("参赛",361,1084),("参赛计划",604,1081),("返回",88,1232))
    p.im[1046:1119,220:500]=(39,211,89)
    if scroll:
        p.im[692:1010,697:704]=214
        p.im[692:778,697:704]=124
    return p


def test_noisy_fan_title_regions_keep_the_three_original_substring_paths(tmp_path):
    h=host(tmp_path)
    title='石楠花奖'
    race=dict(name=title,turn=23,phase='ready',fan_card=dict(name=title,meters=2000,surface='草地'))
    h.state.update(turn=23,race=race,pending=None)
    assert h.selected_race_visible(frame(('推荐石楠花奖GI',512,337)),title)
    sheet=_shortfall_list()
    sheet.labels=[('石楠花奖GIII' if s==title and y>700 else s,x,y) for s,x,y in sheet.labels]
    assert h.find_race_in_list(sheet,title)==(144,781)
    assert h.confirmed_race_title(frame(('推荐石楠花奖GIII',378,495),('阪神草地2000米',139,687)),race)
    assert not h.confirmed_race_title(frame(('推荐石楠花奖GIII',378,495),('阪神泥地2000米',139,687)),race)


def _maiden_shortfall_list(*, marked=0, turf=0, heading='WAKAYA胜战', title='零胜战'):
    labels = [('赛事一览', 69, 22), ('初级12月下半月', 239, 53), ('获得5000名粉丝', 318, 90),
              ('达成条件剩余', 435, 119), ('4,886人', 564, 119), ('初级', 512, 325),
              (heading, 472, 364), ('粉丝数', 64, 544), ('114人', 94, 571),
              ('初级12月下半月', 359, 650), ('推荐!', 635, 717 + 153*turf),
              ('预测', 139, 1082), ('参赛', 361, 1084), ('参赛计划', 604, 1081)]
    for i in range(2):
        y = 742 + 153*i
        course = '中山草地2000米(中距离)顺·内' if i == turf else '中山泥地1800米(英里)顺'
        labels.extend([('零胜', 300, y), (course, 487, y-1), ('初级', 141, y+21),
                       (title, 144, y+51), ('+500人', 373, y+56)])
        if i == turf:
            labels.extend([('★草地', 613, y+40), ('★中距离', 617, y+71)])
    page = frame(*labels)
    page.im[1046:1119,220:500] = (39,211,89)
    if marked is not None:
        for y in (719 + 153*marked, 843 + 153*marked):
            for x in (36,683):
                page.im[y-10:y+10,x-10:x+10] = (32,221,117)
    return page


def _maiden_quota(tmp_path):
    h = host(tmp_path)
    h.state.update(turn=23, race=None, pending=None, fan_search={'opened': True})
    h.plan.update(schedule={'23': 'race.1024.junior.12.second'})
    return h


def test_maiden_fan_shortfall_ignores_noisy_heading_and_reviews_once(tmp_path):
    h = _maiden_quota(tmp_path)
    page = _maiden_shortfall_list()
    assert h.race_screen(page)
    assert not h.race_screen(page)
    race = h.state['race']
    assert names(h) == ['review-race'] and not h.state['pending']
    assert race['phase'] == 'ready' and race['name'] == '初级零胜战'
    assert race['fan_card']['surface'] == '草地' and race['fan_card']['meters'] == 2000
    assert h.plan['schedule'] == {'23': 'race.1024.junior.12.second'}
    confirm = frame(('参赛确认',360,310), ('初级零胜战',361,541), ('中山草地2000米',200,675),
                    ('是否参赛',300,701), ('参赛',518,919))
    confirm.im[880:956,377:659] = (64,209,73)
    assert h.race_screen(confirm)
    with pytest.raises(Hold, match='重复确认'):
        h.race_screen(confirm)
    assert names(h) == ['review-race', 'confirm-race'] and h.state['pending']['turn'] == 23


@pytest.mark.parametrize('title', ['零胜战', '未胜战'])
def test_same_title_and_reward_cannot_select_marked_dirt_or_first_row(tmp_path, title):
    h = _maiden_quota(tmp_path)
    wrong = _maiden_shortfall_list(marked=0, turf=1, heading=title, title=title)
    assert h.race_screen(wrong)
    assert names(h) == ['select-planned'] and h.tap.call_args.args[1] == (144, 933)
    assert not h.selected_race_visible(wrong, '初级'+title)
    right = _maiden_shortfall_list(marked=1, turf=1, heading=title, title=title)
    assert h.race_screen(right)
    assert names(h) == ['select-planned','review-race']
    assert not h.state.get('pending')


def test_prior_ungraded_fan_card_needs_its_own_brackets_and_stars(tmp_path):
    h = _maiden_quota(tmp_path)
    name = '初级零胜战'
    card = dict(name=name, meters=2000, surface='草地', suitable=True, reward=500)
    race = dict(name=name, turn=23, phase='menu', scroll=0, fan_card=card)
    h.state.update(race=race, fan_search=None)
    assert h.selected_race_visible(_maiden_shortfall_list(), name)
    assert not h.selected_race_visible(_maiden_shortfall_list(marked=None, heading='零胜战'), name)
    assert not h.selected_race_visible(_maiden_shortfall_list(marked=1, heading='零胜战'), name)
    blocked = _maiden_shortfall_list()
    blocked.labels = [r for r in blocked.labels if '★' not in r[0]]
    with pytest.raises(Hold, match='适性'):
        h.race_screen(blocked)
    assert not names(h)


def test_ambiguous_or_missing_maiden_course_never_falls_back_to_name(tmp_path):
    h = _maiden_quota(tmp_path)
    assert h.race_screen(_maiden_shortfall_list())
    name = h.state['race']['name']
    for course_y, replacement in ((894, '中山草地2000米(中距离)顺'), (741, '')):
        page = _maiden_shortfall_list(heading='零胜战')
        page.labels = [(replacement if y == course_y else text, x, y)
                       for text, x, y in page.labels]
        if replacement:
            with pytest.raises(Hold, match='无法区分'):
                h.find_race_in_list(page, name)
        else:
            assert not h.selected_race_visible(page, name)
            assert h.find_race_in_list(page, name) is None


@pytest.mark.parametrize('details', ['', '中山泥地1800米', '中山草地1800米', '中山泥地2000米', '中山草地', '2000米'])
def test_same_maiden_name_does_not_submit_missing_or_wrong_course(tmp_path, details):
    h = _maiden_quota(tmp_path)
    assert h.race_screen(_maiden_shortfall_list())
    dialog = frame(('参赛确认',360,310), ('初级零胜战',361,541), (details,200,675),
                   ('是否参赛',300,701), ('参赛',518,919))
    dialog.im[880:956,377:659] = (64,209,73)
    assert h.race_screen(dialog) and h.race_screen(dialog)
    with pytest.raises(Hold, match='比赛名称与赛程不一致'):
        h.race_screen(dialog)
    assert names(h) == ['review-race'] and h.state['pending'] is None


def test_exact_planned_title_without_course_panel_still_confirms(tmp_path):
    from core.uaf_cn.plan import race_map
    race_id = 'race.1010.classic.05.second'
    turn, row = race_map()[race_id]
    name = row['name_zh_cn']
    h = host(tmp_path)
    h.plan.update(goals=[], schedule={str(turn): race_id})
    race = dict(turn=turn, phase='ready', name=name, goal=False, scroll=0)
    h.state.update(turn=turn, pending=None, race=race)
    assert h.confirmed_race_title(frame((name,360,528), ('推荐',137,476)), race)
    for conflict in (('GII',96,400), ('泥地2400米',176,679), ('草地1600米',176,679)):
        assert not h.confirmed_race_title(frame((name,360,528), conflict), race)


def _placement_host(tmp_path):
    h=_shortfall_host(tmp_path)
    h.state.update(turn=29,pending={"turn":29,"action":"rest"},wins=[10])
    return h


def _race_recommendation(*extra, button="确定"):
    # Locations from the initial December fan shortfall, before the race list.
    p=frame(("赛事推荐功能",361,66),("定位舞台中心路线",310,304),
            ("知名优俊少女路线",309,546),("孤高自我之旅路线",310,789),
            ("今后不再弹出该提示",407,1037),(button,360,1184),*extra)
    p.im[1145:1218]=244
    p.im[1145:1218,219:501]=(64,209,73)
    return p


@pytest.mark.parametrize("placement", [False,True])
def test_race_recommendation_preserves_shortfall_until_dated_list(tmp_path,placement):
    from copy import deepcopy
    if placement:
        h=_placement_host(tmp_path)
        warning=_placement_warning()
        sheet=_placement_list()
        expected="阿灵顿杯"
    else:
        h=_shortfall_host(tmp_path)
        h.state["pending"]["action"]="consult:yellow:blue+train:0"
        h.plan["schedule"]={"22":"race.1022.junior.12.first"}
        warning=frame(("目标粉丝数不足",361,330),("距离目标期限还剩3回合",358,410),
                      ("通过参赛获得粉丝吧。",238,796),("取消",201,919),("前往赛事",519,919))
        warning.im[880:956,377:659]=(64,209,73)
        sheet=_shortfall_list(suitable=True)
        expected="朝日杯未来锦标赛"
    assert h.race_screen(warning)
    before=deepcopy(h.state)
    # A resumed worker has only the persisted search, no previous tap in memory.
    resumed=host(tmp_path)
    resumed.plan=h.plan
    resumed.state=deepcopy(before)
    resumed._align_resume=True
    modal=_race_recommendation()
    assert resumed.in_career_screen(modal) and resumed.route(modal)
    assert names(resumed)==["race-suggestions-default"]
    assert resumed.tap.call_args.args[1]==(360,1184)
    assert resumed.state==before and not resumed.log.save.called
    assert resumed.race_screen(sheet)
    assert resumed.state["turn"]==before["turn"]+1 and resumed.state["pending"] is None
    assert resumed.state["actions"]==[before["pending"]]
    assert resumed.state["race"]["name"]==expected and resumed.state["fan_search"] is None
    assert names(resumed)==["race-suggestions-default","select-planned"]


@pytest.mark.parametrize("owner",["menu","recheck"])
def test_race_recommendation_confirms_only_current_setting(tmp_path,owner):
    h=_shortfall_host(tmp_path)
    h.state.update(pending=None)
    if owner=="menu":
        h.state["race"]=dict(turn=21,phase="menu",name="京都初级锦标赛",goal=False)
    else:
        h.state["fan_search"]={"turn":21}
    p=_race_recommendation()
    # A lingering modal is observed again, not immediately tapped a second time.
    h.prev=None
    h.dev.tap=Mock()
    h.tap.side_effect=lambda *args,**kwargs: Pilot.tap(h,*args,**kwargs)
    assert h.race_screen(p)
    assert h.race_screen(p)
    assert names(h)==["race-suggestions-default"] and not h.log.save.called
    h.dev.tap.assert_called_once_with("race-suggestions-default",360,1184)


@pytest.mark.parametrize("case",["no_search","stale","submitted","payment","retry","entry","cancel",
                                 "wrong_label","disabled","wrong_layout","no_routes"])
def test_race_recommendation_rejects_unowned_or_unsafe_modal(tmp_path,case):
    h=_shortfall_host(tmp_path)
    h.state["fan_search"]={"opened":True}
    if case=="no_search":
        h.state["fan_search"]=None
    elif case=="stale":
        h.state["fan_search"]={"turn":20}
    elif case=="submitted":
        h.state["race"]=dict(turn=21,phase="submitted",name="京都初级锦标赛")
    warning={"payment":"消耗萝卜","retry":"使用闹钟","entry":"参赛确认","cancel":"取消"}.get(case)
    p=_race_recommendation(*([(warning,200,870)] if warning else []),
                           button="继续" if case=="wrong_label" else "确定")
    if case=="disabled":
        p.im[1145:1218]=100
    elif case=="wrong_layout":
        p.im[500:740]=0
    elif case=="no_routes":
        p=frame(("赛事推荐功能",361,66),("确定",360,1184))
        p.im[1145:1218]=244
        p.im[1145:1218,219:501]=(64,209,73)
    assert not h.race_screen(p)
    assert not h.tap.called and not h.log.save.called


def test_placement_warning_after_rest_resumes_and_submits_only_matching_grade(tmp_path):
    h=_placement_host(tmp_path)
    q=_placement_warning()
    assert h.in_career_screen(q) and h.race_screen(q) and h.race_screen(q)
    assert names(h)==["placement-race-menu"] and h.tap.call_args.args[1]==(518,919)
    assert h.state['pending']=={"turn":29,"action":"rest"}
    assert h.state['fan_search']['placement']['grade']=="G3"
    assert h.state['fan_search']['placement']['rank']==3
    assert h.state['fan_search']['placement']['count']==1
    page=_placement_list()
    assert h.in_career_screen(page) and h.race_screen(page)
    assert h.state['turn']==30 and h.state['pending'] is None and len(h.state['actions'])==1
    assert h.state['race']['name']=='阿灵顿杯'
    assert h.state['race']['fan_card']['grade']=='G3'
    assert names(h)[-1]=='select-planned'
    assert h.state.get('fan_check_after') is None and not h.plan['schedule']
    page.labels=[('阿灵顿杯' if t=='未央奖' and y<400 else t,x,y) for t,x,y in page.labels]
    assert h.race_screen(page) and names(h)[-1]=='review-race'
    confirm=frame(('参赛确认',360,310),('阿灵顿杯',361,541),('是否参赛',300,701),('参赛',518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm)
    assert h.state['pending']=={'turn':30,'action':'race:阿灵顿杯'}
    assert names(h).count('confirm-race')==1


@pytest.mark.parametrize('grade,label',[('G3','三级赛事'),('GⅡ','二级赛事'),('G1','一级赛事')])
def test_placement_binds_grade_not_the_character_or_fan_reward(tmp_path,grade,label):
    h=_placement_host(tmp_path)
    q=_placement_warning(requirement='还需在'+label+'中2次进入前5名')
    assert h.race_screen(q)
    page=_placement_list(grade=grade,reward=False)
    assert h.race_screen(page)
    assert h.state['race']['name']=='阿灵顿杯'


def test_placement_direct_list_uses_unmet_goal_only(tmp_path):
    h=_placement_host(tmp_path)
    for text in ('达成条件已达成',''):
        p=_placement_list(banner=(('在三级赛事中1次进入前3',288,88),(text,351,120)))
        assert not h.race_screen(p) and not h.tap.called
    p=_placement_list(banner=(('在三级赛事中1次进入前3',288,88),('达成条件剩余1次',359,120)))
    assert h.in_career_screen(p) and h.race_screen(p)
    assert h.state['race']['name']=='阿灵顿杯'


def test_placement_never_substitutes_an_open_race_or_ineligible_row(tmp_path):
    h=_placement_host(tmp_path)
    assert h.race_screen(_placement_warning())
    first=_placement_list(grade='OP',scroll=True)
    assert h.race_screen(first)
    assert names(h)[-1]=='scan-fan-races'
    assert not h.state.get('race')
    second=_placement_list()
    second.labels.append(('无法参赛',529,930))
    assert not h.race_screen(second)
    assert not h.state.get('race') and 'review-race' not in names(h)
    assert h.race_screen(_placement_list())
    assert h.state['race']['name']=='阿灵顿杯'


def test_placement_warning_never_reuses_labels_for_a_different_modal(tmp_path):
    for q in (_placement_warning(('确认购买',360,470)),_placement_warning(requirement='还需提升能力'),
              frame(('目标达成次数不足',360,329),('前往赛事',518,919))):
        h=_placement_host(tmp_path)
        assert not h.race_screen(q)
        assert not names(h)
    h=_placement_host(tmp_path)
    assert h.race_screen(_placement_warning())
    h.plan['goals'].append(30)
    assert not h.race_screen(_placement_list())
    assert not h.state.get('race')

@pytest.mark.parametrize('day,grade,title,venue,dist',[
    (30,'GIII','阿灵顿杯','阪神',1600),
    (43,'GII','富士锦标赛','东京',1600),
    (43,'GI','天王奖(秋)','东京',2000),
    (43,'','富士锦标赛','东京',1600),
])
def test_placement_graded_quota_uses_actual_calendar_across_both_stages(tmp_path,monkeypatch,day,grade,title,venue,dist):
    from core.uaf_cn import assets
    from core.uaf_cn.plan import race_map

    # Source checkouts omit the runtime goal table. Keep the real calendar
    # and exercise both graded objectives using just the fields read by Races.
    if not (assets.REFERENCE / 'goals.json').is_file():
        goals = [dict(turn=t, type='condition', condition_type=2, program_id=300,
                      condition_value=3, count=1) for t in (31, 45)]
        data = {'entries': [{'card_id': 107601, 'goals': goals}]}
        (tmp_path / 'goals.json').write_text(json.dumps(data), encoding='utf-8')
        monkeypatch.setattr(assets, 'REFERENCE', tmp_path)

    available=[r for t,r in race_map().values() if t==day]
    if day==43:
        assert not any(r['grade']=='G3' for r in available)
    h=_placement_host(tmp_path)
    h.plan['uma_id']=107601
    h.state.update(turn=day-1,pending={'turn':day-1,'action':'rest'},wins=[11] if day==30 else [11,12])
    assert h.race_screen(_placement_warning())
    page=_placement_list(grade=grade)
    date="经典级4月上半月" if day==30 else "经典级10月下半月"
    course=f'{venue}草地{dist}米(英里)顺'
    page.labels=[(date if y in (55,649) else title if y==920 else course if y==894 else text,x,y)
                 for text,x,y in page.labels]
    assert h.race_screen(page)
    assert h.state['race']['name']==title and h.state['turn']==day
    assert h.state['race']['fan_card']['grade'] in ('G1','G2','G3')
    assert not h.state['pending'] and not h.plan['schedule']


def test_placement_g1_does_not_relax_into_other_graded_goals(tmp_path):
    h=_placement_host(tmp_path)
    h.plan['uma_id']=107601
    assert h.race_screen(_placement_warning(requirement='还需在一级赛事中1次进入前3'))
    assert not h.race_screen(_placement_list(grade='G3'))
    assert not h.state.get('race')

def _medal_frame(*caption, color=(20,180,245)):
    # Marker colors are synthetic; the data file shipped to users has no screenshots.
    p=frame(*caption)
    p.im[:]=(49,32,44)
    p.im[742:879,210:510]=color
    p.im[687:738,307:415]=color
    return p


@pytest.mark.parametrize('labels,color',[
    ((('1',360,804),('第',267,825),('名',456,826)),(20,180,245)),
    ((('第',267,799),('2名',409,809)),(206,190,161)),
    ((('第3名',361,819),),(67,116,172)),
    ((('名',461,820),('第',266,814)),(32,168,250)),
])
def test_award_handoff_and_running_share_the_same_free_action(tmp_path,labels,color):
    from core.career_runtime.races import post_race_visible
    p=_medal_frame(*labels,color=color)
    assert post_race_visible(p)
    for phase in (None,'submitted','result','ranked'):
        h=host(tmp_path)
        if phase:
            h.state['race']['phase']=phase
        else:
            h.state.update(race=None,pending=None,entered=False)
        before=json.loads(json.dumps(h.state))
        assert h.in_career_screen(p)
        assert h.race_screen(p)
        assert names(h)==['show-rank'] and h.state==before
        x,y=h.tap.call_args.args[1]
        assert 300<=x<=420 and 995<=y<=1115
    assert not list(tmp_path.iterdir())


def test_award_fallback_is_not_a_global_click_or_clock_confirmation(tmp_path):
    from core.career_runtime.races import post_race_visible
    h=host(tmp_path)
    h.state['race']['phase']='result'
    h.plan['race_retry']=None
    for p in (frame(('第1名',359,821)),frame(('第1名',355,823),('确认购买',360,615)),
              _medal_frame(('第2名',200,325),('人气第1',605,705)),
              _medal_frame(('第1名',360,800),('取消',202,911),('确定',500,911)),
              _medal_frame(('第1名',360,800),('使用道具',355,570)),
              _medal_frame(('目标赛事第1名',360,811)), _medal_frame(('故事',360,711))):
        assert not post_race_visible(p)
        assert not h.race_screen(p)
    assert not names(h)


def test_medal_is_distinct_from_the_following_result_and_never_sets_rank(tmp_path):
    h=host(tmp_path)
    h.state['race']['phase']='result'
    h.plan['race_retry']=None
    pending=dict(h.state['pending'])
    award=_medal_frame(('1',360,804),('第',267,825),('名',456,826))
    assert h.race_screen(award)
    assert 'rank' not in h.state['race'] and h.state['race']['phase']=='result'
    assert h.race_screen(result())
    assert names(h)==['show-rank','rank-next']
    assert h.state['race']['phase']=='ranked' and h.state['pending']==pending
    assert not h.state['actions']


def test_portrait_wait_tracks_controls_not_character_animation(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    h=host(tmp_path)
    h.idle=0
    p=frame()
    p.im[:]=112
    p.im[0:160:3,::2]=44
    p.im[150:1120:2,::4]=186
    for i in range(7):
        p.im[300:720,170:511]=80 if i%2 else 239
        assert h._unrecognized(p) is REOBSERVE
    with pytest.raises(Hold,match='未识别'):
        h._unrecognized(p)
    assert not h.tap.called and not h.state['actions']


def test_portrait_real_controls_changing_get_time_even_after_seven_reads(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    from core.auto_trainer.transition_wait import TransitionBudget
    h=host(tmp_path)
    h.idle=0
    now=[0.]
    h._transition_budget=TransitionBudget(clock=lambda:now[0],total_seconds=25)
    for i in range(12):
        p=frame()
        p.im[:]=105
        p.im[10:110,10:610]=240 if (i//4)%2 else 60
        p.im[200:1080:3,::2]=177
        now[0]=float(i)
        assert h._unrecognized(p) is REOBSERVE
    assert not h.tap.called
    now[0]=26.
    with pytest.raises(Hold):
        h._unrecognized(p)
    h._acted()
    assert h._transition_budget.started is None and h.idle==0
    assert not h.tap.called


def test_known_wipe_does_not_spend_the_unrecognized_page_allowance(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    h=host(tmp_path)
    h.idle=0
    white=frame()
    white.im[:]=255
    for _ in range(11):
        assert h._unrecognized(white) is REOBSERVE
    assert h.idle<=1 and not names(h)

def test_free_overlay_lingering_while_fading_does_not_repeat_input(tmp_path):
    h=host(tmp_path)
    h.state['race']['phase']='result'
    h.plan.update(name='test',race_retry=None)
    h.policy=SimpleNamespace(version='offline',strategy_id='offline')
    h.prev=None
    h.repeats=0
    h._resumed_infirmary=None
    h.unchanged_story=0
    h.last_story=None
    h.tap=type(h).tap.__get__(h)
    h.dev.tap=Mock()
    award=_medal_frame(('1',360,804),('第',267,825),('名',456,826))
    blink=_medal_frame(('第1名',360,819),('点击',360,1055))
    end=frame(('养成',60,24),('训练',359,1016),('技能',601,1016),('比赛',603,1152))
    h.page=Mock(side_effect=[frame() for _ in range(9)]+[award,blink,award,blink,result(),end])
    pending=dict(h.state['pending'])
    h.run(until_home=True,max_steps=18)
    assert [call.args[0] for call in h.dev.tap.call_args_list]==['show-rank','rank-next']
    assert h.state['pending']==pending and not h.state['actions']


def test_no_color_only_navigation_on_unknown_or_hidden_badge(tmp_path):
    from core.career_runtime.races import post_race_visible
    h=host(tmp_path)
    h.state['race']['phase']='result'
    h.plan['race_retry']=None
    for p in (_medal_frame(),_medal_frame(('第1名',120,104)),_medal_frame(('3',359,800))):
        assert not post_race_visible(p) and not h.race_screen(p)
    assert not h.tap.called


def test_takeover_does_not_treat_story_with_race_words_as_result(tmp_path):
    from core.career_runtime.races import post_race_visible
    p=frame(('明天还有一场比赛',340,588),('点击',360,1055),('跳过',216,1233),('记录',542,1248))
    h=host(tmp_path)
    h.state.update(race=None,pending=None)
    assert not post_race_visible(p)
    assert not h.race_screen(p)
    assert not h.tap.called


def _derby_plan(tmp_path,race_id='race.1010.classic.05.second'):
    from core.uaf_cn.plan import race_map
    turn,row=race_map()[race_id]
    h=host(tmp_path)
    h.plan.update(goals=[],schedule={str(turn):race_id})
    h.state.update(turn=turn,pending=None,race=dict(turn=turn,phase='menu',name=row['name_zh_cn'],goal=False,scroll=0))
    return h,row['name_zh_cn']


@pytest.mark.parametrize('words,ok',[
    (('全国德比','东京优骏'),True),
    (('东京优骏','全国德比'),True),
    (('全国德比',),False),
    (('东京优骏',),False),
    (('全国德比东京优骏',),True),
    (('东京优骏（全国德比）',),True),
    (('全国泥地德比',),False),
    (('全国泥地德比','东京优骏'),False),
    (('德比',),False),
])
def test_layered_plaques_share_full_names_across_selection_and_confirmation(tmp_path,words,ok):
    h,name=_derby_plan(tmp_path)
    page=frame(*[(word,510,354+47*i) for i,word in enumerate(words)])
    assert h.selected_race_visible(page,name) is ok
    confirm=frame(*[(word,360,456+45*i) for i,word in enumerate(words)])
    # The original confirmation reader also accepts its registered short alias.
    assert h.confirmed_race_title(confirm,dict(h.state['race'],phase='ready')) is (ok or words==('全国德比',))


def _derby_page(*headline,title=('全国德比','东京优骏'),selected=False,day='经典级5月下半月'):
    p=frame(('赛事一览',68,21),('经典级5月下半月',241,54),
            *[(s,510,354+i*47) for i,s in enumerate(headline)],(day,359,650),
            ('推荐!',632,717),('OP',294,742),('京都草地1800米(英里)顺·外',487,742),
            ('白百合锦标赛',144,779),('GI',293,895),('东京草地2400米(中距离)逆',482,894),
            *[(s,145,922+32*i) for i,s in enumerate(title)],
            ('预测',139,1082),('参赛',360,1083),('参赛计划',604,1081),('返回',88,1232))
    p.im[1050:1118,220:500]=(48,218,95)
    if selected:
        for y in (870,995):
            for x in (35,683):
                p.im[y-10:y+10,x-10:x+10]=(14,230,152)
    return p


def test_derby_list_uses_actual_selected_headline_without_reselecting(tmp_path):
    h,name=_derby_plan(tmp_path)
    listing=_derby_page('白百合锦标赛')
    assert h.race_screen(listing)
    assert names(h)==['select-planned']
    assert 880<=h.tap.call_args.args[1][1]<=980
    current=_derby_page('全国德比','东京优骏',selected=True)
    assert h.race_screen(current)
    assert names(h)==['select-planned','review-race']
    assert h.state['pending'] is None and h.state['race']['phase']=='ready'
    assert not h.race_screen(current)
    assert len(names(h))==2
    review=frame(('参赛确认',360,311),('全国德比',359,455),('东京优骏',360,518),
                 ('东京草地2400米',195,687),('GI',69,390),('是否参赛',313,719),('参赛',515,919))
    review.im[880:957,376:660]=(47,207,69)
    assert h.race_screen(review)
    assert names(h)==['select-planned','review-race','confirm-race']
    assert h.state['pending']=={'turn':33,'action':'race:'+name}


def test_derby_short_alias_requires_row_evidence_while_other_titles_remain_valid(tmp_path):
    h,name=_derby_plan(tmp_path)
    assert h.selected_race_visible(_derby_page('全国德比',selected=True),name)
    assert h.selected_race_visible(_derby_page('东京优骏',selected=True),name)
    assert h.selected_race_visible(_derby_page(selected=True),name)
    assert not h.selected_race_visible(_derby_page('白百合锦标赛',selected=True),name)
    assert not h.selected_race_visible(_derby_page('全国德比',selected=False),name)
    assert h.find_race_in_list(frame(('全国德比',144,779),('OP',294,742),('京都草地1800米',487,742)),name) is None
    assert not h.selected_race_visible(_derby_page('全国德比',title=('奥克斯',),selected=True),name)
    assert not h.selected_race_visible(_derby_page('全国德比','东京优骏',title=('奥克斯',),selected=True),name)
    assert not h.selected_race_visible(_derby_page('全国泥地德比','东京优骏',selected=True),name)
    assert not h.find_race_in_list(_derby_page(title=('全国泥地德比','东京优骏')),name)
    assert h.confirmed_race_title(frame(('全国德比',356,544),('GI',69,390),
                                        ('东京草地2400米',188,681)),dict(h.state['race'],phase='ready'))
    h,name=_derby_plan(tmp_path,'race.1007.classic.05.first')
    assert h.selected_race_visible(frame(('NHK英里杯',508,364)),name)
    assert h.find_race_in_list(frame(('NHK英里杯',145,782)),name)==(145,782)
    assert h.confirmed_race_title(frame(('NHK英里杯',357,532)),dict(h.state['race'],phase='ready'))


def test_derby_never_uses_a_different_date_or_ambiguous_course_alone(tmp_path):
    h,name=_derby_plan(tmp_path)
    for wrong in ('奥克斯','全国泥地德比','未知'):
        page=_derby_page(wrong,title=(wrong,),selected=True)
        assert not h.selected_race_visible(page,name)
        assert h.find_race_in_list(page,name) is None
        q=frame((wrong,358,510),('GI',69,390),('东京草地2400米',194,684))
        assert not h.confirmed_race_title(q,dict(h.state['race'],phase='ready'))
    page=_derby_page('全国德比','东京优骏',selected=True,day='经典级5月上半月')
    assert not h.selected_race_visible(page,name)
    assert h.find_race_in_list(page,name) is None
    h,name=_derby_plan(tmp_path,'race.1009.classic.05.second')
    derby=_derby_page('全国德比','东京优骏',selected=True)
    assert not h.selected_race_visible(derby,name)
    assert h.find_race_in_list(derby,name) is None


def test_derby_review_preserves_phase_and_conflicting_grade_and_course(tmp_path):
    h,name=_derby_plan(tmp_path)
    race=dict(h.state['race'],phase='ready')
    for label in ('中山草地2400米','东京泥地2400米','东京草地2000米'):
        page=frame(('全国德比东京优骏',350,512),('GI',66,412),(label,190,677))
        assert not h.confirmed_race_title(page,race)
    p=frame(('全国德比东京优骏',350,512),('GII',66,412),('东京草地2400米',190,677))
    assert not h.confirmed_race_title(p,race)
    for changes in ({'turn':34},{'phase':'submitted'}):
        assert not h.confirmed_race_title(frame((name,356,500)),dict(race,**changes))


def test_exact_race_without_course_panel_still_confirms(tmp_path):
    h,name=_derby_plan(tmp_path)
    r=dict(h.state['race'],phase='ready')
    assert h.confirmed_race_title(frame((name,360,528),('推荐',137,476)),r)
    assert not h.confirmed_race_title(frame((name,360,528),('泥地1600米',176,679)),r)


def _resume_derby_home(tmp_path, phase, day):
    # Bind an in-memory run through the real fresh/resume constructor and date alignment.
    h, _ = _derby_plan(tmp_path)
    plan = dict(h.plan, strategy_id='uaf.r3.gauge_ue')
    log = Mock(root=tmp_path)
    with patch('core.uaf_cn.pilot.Policy') as policy, patch('core.uaf_cn.pilot.Vision'):
        policy.return_value.snapshot.return_value = {}
        initial = Pilot(plan, tmp_path, log, h.dev, fresh=True)
        log.load.return_value = dict(initial.state, entered=True, turn=33, pending=None,
                                     race=dict(h.state['race'], phase=phase))
        runner = Pilot(plan, tmp_path, log, h.dev, fresh=False)
    runner.until_home = False
    runner.tap = Mock()
    runner._wait = Mock()
    runner.before_action = Mock(return_value=True)
    page = frame(('养成',66,33), ('训练',360,1017), ('技能',603,1018), ('比赛',605,1159))
    runner.inspect_home = Mock(return_value=(page, dict(turn=day, race_day=False)))
    return runner, page


def test_resume_after_manual_derby_advances_without_replaying_race(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    h, page = _resume_derby_home(tmp_path, 'menu', 34)
    assert h._active_turn(page) is REOBSERVE
    h._wait.assert_not_called()
    h.tap.assert_not_called()
    h.before_action.assert_called_once_with(page, 34, dict(turn=34, race_day=False))
    assert h.state['turn'] == 34 and h.state['race'] is None
    assert h.state['pending'] is None and h.state['actions'] == []
    assert h.state['manual_intervals'] == [dict(from_turn=33, to_turn=34, previous_pending=None)]
    assert not h._resumed_race_menu


@pytest.mark.parametrize('phase',['menu','ready'])
@pytest.mark.parametrize('lineup_first',[True,False])
def test_resume_manual_race_result_drops_only_unsubmitted_menu(tmp_path,phase,lineup_first):
    from core.career_runtime.flow import REOBSERVE
    h,home=_resume_derby_home(tmp_path,phase,34)
    h.plan['race_retry']['rules']['g1']='clock'
    if lineup_first:
        assert h.route(frame(('查看结果',254,1174),('前往赛事',468,1175)))
        assert names(h)==['view-race-result']
    assert h.route(result())
    assert names(h)==(['view-race-result'] if lineup_first else [])+['rank-next']
    assert h.state['race'] is None and not h._resumed_race_menu
    assert h.state['turn']==33 and h.state['pending'] is None and not h.state['actions']
    assert 'clock_budget' not in h.state
    assert h._active_turn(home) is REOBSERVE
    assert h.state['manual_intervals']==[dict(from_turn=33,to_turn=34,previous_pending=None)]
    assert h.state['turn']==34 and not h.state['actions']


@pytest.mark.parametrize('guard',['pending','no_resume','different_turn','prompt','purchase','incomplete'])
def test_resume_manual_race_result_preserves_unresolved_state(tmp_path,guard):
    h,_=_resume_derby_home(tmp_path,'ready',34)
    page=frame(('查看结果',254,1174),('前往赛事',468,1175))
    if guard=='pending':
        h.state['pending']=dict(turn=33,action='race:'+h.state['race']['name'])
    elif guard=='no_resume':
        h._resumed_race_menu=False
    elif guard=='different_turn':
        h.state['race']['turn']=32
    elif guard=='prompt':
        page=modal()
    elif guard=='purchase':
        page.labels.append(('是否支付',352,435))
    else:
        page=frame(('查看结果',254,1174))
    before=json.loads(json.dumps(h.state))
    if guard=='prompt':
        with pytest.raises(Hold,match='重试'):
            h.race_screen(page)
    else:
        assert not h.race_screen(page)
    assert not names(h) and h.state==before


def test_resume_after_leaving_derby_on_same_turn_clears_unsubmitted_menu(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    h, page = _resume_derby_home(tmp_path, 'ready', 33)
    assert h._active_turn(page) is REOBSERVE
    h._wait.assert_not_called()
    h.tap.assert_not_called()
    h.before_action.assert_called_once_with(page, 33, dict(turn=33, race_day=False))
    assert h.state['turn'] == 33 and h.state['race'] is None
    assert h.state['pending'] is None and h.state['actions'] == []
    assert not h.state.get('manual_intervals') and not h._resumed_race_menu


def test_only_unowned_race_navigation_exits(tmp_path):
    h, _ = _derby_plan(tmp_path)
    h.state.update(race=None, pending=None)
    page = _derby_page('白百合锦标赛')
    assert h.race_screen(page)
    assert names(h) == ['exit-untracked-race-list']
    confirm = frame(('参赛确认',360,310),('是否参赛',300,700),('取消',166,919),('参赛',515,919))
    assert h.race_screen(confirm)
    assert names(h)[-1] == 'cancel-untracked-race'
    h.state['pending'] = dict(turn=33, action='train:0')
    assert not h.race_screen(page)
    assert not h.race_screen(confirm)
    assert len(names(h)) == 2 and h.state['pending']['action'] == 'train:0'


def test_ready_list_can_be_reopened_after_resume_only_once(tmp_path):
    h, _ = _resume_derby_home(tmp_path, 'ready', 33)
    current = _derby_page('全国德比','东京优骏',selected=True)
    assert h.race_screen(current)
    assert not h.race_screen(current)
    assert names(h) == ['review-race']
    assert h.state['pending'] is None and h.state['race']['phase'] == 'ready'


def test_wrong_month_listing_goes_back_without_selecting(tmp_path):
    h, _ = _derby_plan(tmp_path)
    fading = _derby_page('东京优骏（全国德比）',selected=True,day='经典级5月上半月')
    fading.labels = [row for row in fading.labels if row[0] != '返回']
    assert not h.race_screen(fading) and not h.tap.called
    shown = _derby_page('全国德比','东京优骏',selected=True,day='经典级5月上半月')
    assert h.race_screen(shown)
    assert names(h) == ['reset-race-list-month']
    assert h.state['race'] is None and h.state['pending'] is None
    assert h.state['turn'] == 33 and not h.state['actions']


def test_resume_can_scroll_towards_a_missing_race(tmp_path):
    h, _ = _resume_derby_home(tmp_path, 'ready', 33)
    page = _derby_page('白百合锦标赛',title=('奥克斯',))
    assert h.race_screen(page)
    assert h.state['race']['phase'] == 'menu'
    assert names(h) == ['scroll-races']
    assert h.tap.call_args.args[1] == (410,930,410,785,620)


def _november_list(*extra, top=696, date='经典级11月下半月'):
    # The OP shares the distance and the Japan Cup shares the grade.
    page=frame(('赛事一览',68,22), ('经典级11月下半月',250,53),
               ('公开赛',512,271), ('首都锦标赛',511,342), (date,357,649),
               ('OP',299,742), ('东京草地1600米(英里)逆',470,742), ('首都锦标赛',145,778),
               ('GI',293,895), ('东京草地2400米(中距离)逆',481,894), ('全国杯',146,932),
               ('预测',139,1082), ('参赛',361,1084), ('参赛计划',604,1081), ('返回',88,1232), *extra)
    page.im[1045:1118,220:500]=(48,218,95)
    if top is not None:
        page.im[695:1012,698:703]=212
        page.im[top:top+87,698:703]=128
    return page


@pytest.mark.parametrize('scroll',[8,12,16])
def test_planned_list_at_top_can_rescan_but_never_substitutes_a_race(tmp_path,scroll):
    h,name=_derby_plan(tmp_path,'race.1018.classic.11.second')
    assert h.state['turn']==45 and name=='英里冠军赛'
    h.state['race']['scroll']=scroll
    page=_november_list()
    assert h.race_screen(page)
    assert names(h)==['rescan-planned-races']
    assert h.tap.call_args.args[1]==(490,931,490,811,820)
    assert h.race_screen(_november_list(top=727))
    fresh=_november_list(top=759)
    fresh.labels=[row for row in fresh.labels if not 860<=row[2]<=965]
    fresh.labels.extend([('GI',293,895),('京都草地1600米(英里)顺',481,894),(name,146,932)])
    assert h.race_screen(fresh)
    assert names(h)==['rescan-planned-races','rescan-planned-races','select-planned']
    assert h.tap.call_args.args[1]==(146,932)
    assert h.state['race']['name']==name and h.state['race']['phase']=='menu'
    assert h.state['pending'] is None and h.state['actions']==[]


def test_planned_rescan_waits_once_on_a_frozen_top_then_stops(tmp_path):
    h,_=_derby_plan(tmp_path,'race.1018.classic.11.second')
    h.state['race']['scroll']=16
    page=_november_list()
    assert h.race_screen(page) and h.race_screen(page)
    with pytest.raises(Hold,match='未继续推进'):
        h.race_screen(page)
    assert names(h)==['rescan-planned-races'] and not h.state.get('pending')


def test_planned_rescan_cannot_loop_or_submit_from_the_list(tmp_path):
    h,name=_derby_plan(tmp_path,'race.1018.classic.11.second')
    h.state['race']['scroll']=16
    for step in range(12):
        assert h.race_screen(_november_list(top=696+step*14))
    with pytest.raises(Hold,match='本页未找到指定赛事'):
        h.race_screen(_november_list(top=864))
    assert names(h)==['rescan-planned-races']*12
    assert not h.state.get('pending') and h.state['race']['name']==name


@pytest.mark.parametrize('top',[None,744,932])
def test_planned_rescan_needs_top_thumb_and_available_track(tmp_path,top):
    h,_=_derby_plan(tmp_path,'race.1018.classic.11.second')
    h.state['race']['scroll']=16
    with pytest.raises(Hold,match='本页未找到指定赛事'):
        h.race_screen(_november_list(top=top))
    assert not h.tap.called


@pytest.mark.parametrize('case',['wrong_age','wrong_plan','pending','quota','retry','payment','no_date'])
def test_planned_rescan_requires_owned_turn_and_menu(tmp_path,case):
    h,_=_derby_plan(tmp_path,'race.1018.classic.11.second')
    h.state['race']['scroll']=16
    page=_november_list()
    if case=='wrong_age':
        page=_november_list(date='高级11月下半月')
        assert h.race_screen(page) and names(h)==['reset-race-list-month']
        assert not h.state.get('pending')
        return
    if case=='wrong_plan':
        h.plan['schedule']['45']='race.1018.senior.11.second'
    elif case=='pending':
        h.state['pending']=dict(turn=45,action='race:goal')
    elif case=='quota':
        h.state['race']['fan_card']=dict(name='英里冠军赛')
    elif case=='retry':
        h.state['race']['retry_phase']='result'
    elif case=='payment':
        page.labels.append(('购买',360,450))
        with pytest.raises(Hold,match='弹窗'):
            h.race_screen(page)
        assert not h.tap.called
        return
    elif case=='no_date':
        page.labels=[row for row in page.labels if row[2]!=649]
    assert not h._rescan_planned_list(page,h.state['race'])
    assert not h.tap.called and 'list_rescan' not in h.state['race']


@pytest.mark.parametrize('name', ['宝石榴石', '宝石石', '钻石花', '胡萝卜星'])
def test_ranking_name_is_not_currency(tmp_path, name):
    h=host(tmp_path)
    won=frame(('第1名',165,302),('初级新人战',200,522),('人气第1',620,733),
              (name,366,985),('人气第13',620,1021),('重新挑战',204,1178),('下一页',510,1178))
    assert h.race_screen(won)
    assert names(h)==['rank-next']
    assert h.state['race']['phase']=='ranked'


def test_losing_result_uses_same_filtered_retry_text(tmp_path):
    h=host(tmp_path)
    lost=frame(('第2名',165,302),('初级新人战',200,522),('人气第1',620,733),
               ('钻石花',366,985),('人气第13',620,1021),('重新挑战',204,1178),('下一页',510,1178))
    proof=dict(rank=2,box=[66,1139,284,78],screen_size=[720,1280])
    with patch.object(clock,'read_result_entry_and_candidate',return_value=(proof,None)) as reader:
        assert h.race_screen(lost)
        assert '钻石花' not in reader.call_args.args[1]
    assert names(h)==['open-race-retry']


@pytest.mark.parametrize('warning', ['使用宝石','购买宝石','宝石不足','支付','兑换','消耗宝石','宝石','宝石×10'])
def test_currency_guard_still_applies_at_standings_coordinates(tmp_path, warning):
    for p in [frame(('第2名',165,302),('初级新人战',200,522),('人气第1',620,733),
                    (warning,366,985),('人气第13',620,1021),('重新挑战',204,1178),('下一页',510,1178)),
              modal((warning,366,985),('人气第13',620,1021))]:
        h=host(tmp_path)
        with pytest.raises(Hold,match='购买'):
            h.race_screen(p)
        assert not names(h)


def _senior_mile_page(*, marked=True, header='维多利英里赛', title='维多利亚英里赛',
                      date='高级5月上半月', course='东京草地1600米(英里)逆', grade='GI'):
    page=frame(('赛事一览',92,44),('高级5月上半月',242,53),('GI',511,279),(header,511,356),
               (date,359,650),('推荐!',635,718),(grade,293,742),(course,470,742),
               (title,144,776),('GI',293,895),('船桥泥地1600米(英里)逆',471,895),
               ('柏市纪念',145,934),('预测',139,1082),('参赛',360,1083),('参赛计划',604,1082))
    page.im[1046:1118,221:500]=(32,221,117)
    if marked:
        for y in (719,843):
            for x in (36,683):
                page.im[y-10:y+10,x-10:x+10]=(32,221,117)
    return page


def test_marked_planned_miler_with_one_missing_heading_glyph_goes_to_review_once(tmp_path):
    h=host(tmp_path)
    name='维多利亚英里赛'
    h.plan.update(schedule={'56':'race.1008.senior.05.first'})
    h.state.update(turn=56,pending=None,race=dict(turn=56,name=name,goal=False,phase='menu',scroll=0))
    page=_senior_mile_page()
    assert h.race_screen(page)
    assert names(h)==['review-race']
    assert h.state['race']['phase']=='ready' and h.state['pending'] is None
    assert not h.race_screen(page)
    assert names(h)==['review-race']


@pytest.mark.parametrize('change', [
    dict(marked=False), dict(title='柏市纪念'), dict(header='柏市纪念'),
    dict(date='高级5月下半月'), dict(course='东京草地1800米'), dict(course='船桥泥地1600米'),
    dict(grade='GII'), dict(header='维多利赛'), dict(title='维多利英里赛')
])
def test_missing_glyph_needs_exact_marked_row_and_course(tmp_path,change):
    h=host(tmp_path)
    name='维多利亚英里赛'
    h.plan.update(schedule={'56':'race.1008.senior.05.first'})
    h.state.update(turn=56,pending=None,race=dict(turn=56,name=name,goal=False,phase='menu',scroll=0))
    assert not h.selected_race_visible(_senior_mile_page(**change),name)


def _heading_case(tmp_path, turn=56, race_id='race.1008.senior.05.first', name='维多利亚英里赛'):
    h = host(tmp_path)
    h.plan.update(schedule={str(turn): race_id})
    h.state.update(turn=turn, pending=None,
                   race=dict(turn=turn, name=name, goal=False, phase='menu', scroll=0))
    return h


def test_extra_inner_heading_glyph_is_review_only(tmp_path):
    h = _heading_case(tmp_path)
    page = _senior_mile_page(header='维多利购亚英里赛')
    assert h.race_screen(page)
    assert h.state['race']['phase'] == 'ready' and h.state['pending'] is None
    assert not h.race_screen(page)
    assert names(h) == ['review-race']
    # This extra tolerance must never substitute for confirmation evidence.
    assert not h.confirmed_race_title(frame(('维多利购亚英里赛', 360, 416)), h.state['race'])
    assert h.confirmed_race_title(frame(('维多利亚英里赛', 360, 416), ('推荐', 145, 485)), h.state['race'])
    assert not h.confirmed_race_title(
        frame(('维多利亚英里赛', 360, 416), ('船桥泥地1600米', 205, 673)), h.state['race'])


@pytest.mark.parametrize('change', [
    dict(marked=False), dict(title='柏市纪念'), dict(title='维多利英里赛'),
    dict(title='维多利购亚英里赛'), dict(date='高级5月下半月'),
    dict(course='东京草地1800米'), dict(course='船桥泥地1600米'),
    dict(grade='GII'), dict(grade='OP'), dict(header='维多利购英里赛'),
    dict(header='维多利购购亚英里赛'), dict(header='新维多利亚英里赛'),
    dict(header='维多利亚英里赛杯'),
])
def test_extra_heading_glyph_needs_independent_evidence(tmp_path, change):
    h = _heading_case(tmp_path)
    page = _senior_mile_page(**dict({'header': '维多利购亚英里赛'}, **change))
    assert not h.selected_race_visible(page, '维多利亚英里赛')


@pytest.mark.parametrize('turn,race_id,date,name,heading,course,expect', [
    (23, 'race.1024.junior.12.second', '初级12月下半月', '希望锦标赛', '希望锦清标赛', '中山草地2000米', True),
    (36, 'race.1102.classic.07.first', '经典7月上半月', '全国泥地德比', '全国洒泥地德比', '大井泥地2000米', True),
    (22, 'race.1022.junior.12.first', '初级12月上半月', '朝日杯未来锦标赛', '朝日杯未本来锦标赛', '阪神草地1600米', False),
])
def test_extra_glyph_rule_follows_schedule_and_course_uniqueness(tmp_path, turn, race_id, date, name, heading, course, expect):
    h = _heading_case(tmp_path, turn, race_id, name)
    p = _senior_mile_page(header=heading, title=name, date=date, course=course)
    p.labels = [(date if text == '高级5月上半月' else text, x, y) for text, x, y in p.labels]
    assert h.selected_race_visible(p, name) is expect


def test_missing_plaque_still_uses_established_course_fallback(tmp_path):
    h = _heading_case(tmp_path)
    for header in ('维多利英里赛', '维多利购亚英里赛', ''):
        assert h.selected_race_visible(_senior_mile_page(title='', header=header), '维多利亚英里赛')


@pytest.mark.parametrize('visible', [True, False])
def test_race_review_waits_for_fading_course_without_resubmitting(tmp_path, visible):
    h = host(tmp_path)
    name = '英里冠军南部杯'
    h.state.update(turn=66, pending=None, race=dict(turn=66, name=name, phase='ready', goal=False))
    common = [('参赛确认',360,329), ('GI',70,392), ('英里冠军',364,496), ('南都杯',395,572),
              ('要参加比赛吗?',357,845), ('取消',201,919), ('参赛',518,919)]
    early = frame(*common)
    early.im[880:957,376:660]=(47,207,69)
    for _ in range(2):
        assert h.race_screen(early)
        assert not names(h) and h.state['pending'] is None and h.state['race']['phase']=='ready'
    course = '盛冈泥地1600米(英里)逆' if visible else '东京草地1600米(英里)逆'
    fresh = frame(*common, (course,188,686))
    fresh.im[880:957,376:660]=(47,207,69)
    row = dict(grade='G1',distance_m=1600,surface_zh='泥地',venue_zh='盛冈',
               name_zh_cn=name,ocr_names=[name],race_id='race.1110.senior.10.first',
               venue='morioka',surface='dirt')
    with patch.object(h,'_planned_race_row',return_value=row), patch(
            'core.uaf_cn.plan.race_map',return_value={row['race_id']:(66,row)}):
        if visible:
            assert h.race_screen(fresh)
            assert names(h)==['confirm-race']
            assert h.state['pending']==dict(turn=66,action='race:'+name)
        else:
            with pytest.raises(Hold,match='比赛名称与赛程不一致'):
                h.race_screen(fresh)
            assert not names(h) and h.state['pending'] is None


def _fan_home(h, turn, *extra):
    h.before_action=lambda *_:False
    h.inspect_home=lambda p:(p,dict(turn=turn,race_day=False))
    return frame(('获得5000名粉丝',355,95),('赛事',617,1130),*extra)


def test_accepted_debut_loss_with_clocks_off_checks_next_free_day(tmp_path):
    h=host(tmp_path,'off')
    h.plan['race_retry']['enabled']=False
    h.state.update(race_streak=0)
    assert h.race_screen(result())
    assert names(h)==['rank-next'] and h.state['race'].get('check_maiden')
    h.advance(12)
    assert h.state['maiden_check_turn']==12 and h.state['pending'] is None
    assert h.home(_fan_home(h,12))
    assert h.state['race']['name']=='零胜战' and names(h)==['rank-next','open-race']
    assert h.plan['schedule']=={} and not h.state['pending']
    assert h._clock_category()=='maiden'
    assert retry_mode(h.plan['race_retry'],'maiden')=='off'


@pytest.mark.parametrize('header', ['第1名', '人气第2名', '目标第2名以内', '首战告捷'])
def test_debut_no_loss_from_popularity_goal_or_winner(tmp_path,header):
    h=host(tmp_path,'off')
    p=frame((header,200,330),('初级新人战',210,515),('人气第1',619,712),('下一页',360,1182))
    p.im[1145:1218,200:505]=(64,209,73)
    assert h.race_screen(p)
    assert names(h)==['rank-next']
    assert not h.state['race'].get('check_maiden')


def test_no_unrequested_maiden_after_loss(tmp_path):
    h=host(tmp_path,'off')
    h.plan['race_retry']['rescue_maiden']=False
    assert h.race_screen(result())
    assert not h.state['race'].get('check_maiden')
    h.advance(12)
    assert not h.state.get('maiden_check_turn')


@pytest.mark.parametrize('label',['零胜','未胜'])
def test_zero_wins_badge_with_fan_target_keeps_schedule_and_binds_course(tmp_path,label):
    h=_maiden_quota(tmp_path)
    h.state.pop('fan_search')
    h.plan['race_retry']['enabled']=False
    assert h.home(_fan_home(h,23,(label,98,780)))
    assert names(h)==['open-race'] and h.state['race']['name']=='零胜战'
    sheet=_maiden_shortfall_list()
    assert h.race_screen(sheet)
    assert names(h)==['open-race','review-race']
    assert h._clock_category()=='maiden' and h.state['race']['fan_card']['meters']==2000
    assert not h.race_screen(sheet)
    assert h.plan['schedule']=={'23':'race.1024.junior.12.second'}
    confirm=frame(('参赛确认',360,310),('初级零胜战',361,541),('中山草地2000米',200,675),
                  ('是否参赛',300,701),('参赛',518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm)
    assert names(h)==['open-race','review-race','confirm-race']
    assert h.state['pending']=={'turn':23,'action':'race:初级零胜战'}
    assert h._clock_category()=='maiden'


def test_no_maiden_on_disabled_missing_badge_or_stale_loss(tmp_path):
    for enabled,when,label in [(False,23,'零胜'),(True,12,'粉丝'),(True,23,'1胜')]:
        h=_maiden_quota(tmp_path)
        h.state.pop('fan_search')
        h.plan['race_retry']['rescue_maiden']=enabled
        h.state['maiden_check_turn']=when
        home=_fan_home(h,23,(label,97,740))
        assert h.home(home)
        assert h.state['race']['name']!='零胜战'


@pytest.mark.parametrize('unsafe',['month','stars','regular'])
def test_no_automatic_entry_into_another_race(tmp_path,unsafe):
    h=_maiden_quota(tmp_path)
    h.state.pop('fan_search')
    assert h.home(_fan_home(h,23,('零胜',98,780)))
    p=_maiden_shortfall_list()
    if unsafe=='month':
        p.labels=[(t.replace('12月下','12月上'),x,y) if 600<y<681 else (t,x,y) for t,x,y in p.labels]
    elif unsafe=='stars':
        p.labels=[(t,x,y)for t,x,y in p.labels if '★'not in t]
    else:
        p.labels=[(t.replace('零胜战','公开赛'),x,y)for t,x,y in p.labels]
    h.race_screen(p)
    assert not h.state.get('pending') and not set(names(h)) & {'review-race','confirm-race','select-planned'}


def test_fan_rescue_reads_maiden_clock_setting_not_other(tmp_path):
    h=_maiden_quota(tmp_path)
    h.plan['race_retry']['rules'].update(maiden='off',other='clock')
    assert h.race_screen(_maiden_shortfall_list())
    assert h._clock_category()=='maiden'
    assert retry_mode(h.plan['race_retry'],h._clock_category())=='off'
    assert names(h)==['review-race']


def test_later_clock_win_never_queues_a_maiden_for_the_next_turn(tmp_path):
    h=host(tmp_path,'clock')
    enter(h)
    assert not h.state['race'].get('check_maiden')
    h.state['race'].update(phase='result',retry_phase=None)
    p=frame(('第1名',200,330),('初级新人战',210,515),('人气第2',619,712),('下一页',360,1182))
    p.im[1145:1218,200:505]=(64,209,73)
    assert h.race_screen(p)
    h.advance(12)
    assert not h.state.get('maiden_check_turn')


def test_mandatory_maiden_may_inspect_even_if_small_badge_unreadable(tmp_path):
    h=host(tmp_path,'off')
    h.state.update(turn=12,race=None,pending=None)
    h.inspect_home=lambda p:(p,dict(turn=12,race_day=False))
    h.before_action=lambda *_:False
    assert h.home(frame(('零胜战第1名',380,117),('比赛',618,1121)))
    assert names(h)==['open-race'] and h.state['race']['name']=='零胜战'


def test_fan_shortfall_alone_never_indicates_a_debut_loss(tmp_path):
    h=host(tmp_path,'off')
    h.state.update(turn=12,race=None,pending=None)
    p=_fan_home(h,12,('达成条件剩余',415,115),('4,886人',556,117))
    h.observe=Mock(return_value=(dict(decision=dict(index=0)),None))
    h.execute_choice=Mock(return_value=True)
    from core.uaf_cn import pilot as module
    with patch.object(module,'due_race',return_value=None):
        h.inspect_home=lambda p:(p,dict(turn=12,race_day=False,clinic_bright=False,vital=100))
        h.home(p)
    assert h.state['race'] is None and 'open-race' not in names(h)


def _style_host(tmp_path,style_plan,*,extra=False,style="front",default="leader"):
    rid="race.1010.classic.05.second"
    h=host(tmp_path)
    h.plan=style_plan(running_style=default,race_running_styles={rid if extra else "goal.30":style})
    turn,name=(33,"") if extra else (30,None)
    h.state.update(turn=turn)
    if extra:name=h._scheduled_race_row()["name_zh_cn"]
    h.state.update(pending={"turn":turn,"action":"race:"+(name or "goal")},
                   race={"turn":turn,"phase":"submitted","name":name,"goal":not extra})
    return h


def _lineup_frame(style="居中",*,custom=True):
    p=frame(("查看结果",253,1174),("前往赛事",467,1174),("适应性",401,452),
            ("中距离",548,497),("A",594,497), (style,540,532),("A",594,532),
            ("后追",480,681),("跟前",601,681),("领跑",663,681),
            *((("更改战术",576,745),) if custom else ()))
    p.im[718:769,512:634]=(51,193,83)
    return p


def _style_modal(selected="middle", *, extra=(), unclear=False):
    from core.auto_trainer.larc_race_tactics import STYLE_CENTERS,STYLE_LABELS
    p=frame(("战术",360,329),("已选择",271,842),("取消",200,919),("确定",518,919),
            *((STYLE_LABELS[k],x,777) for k,x in STYLE_CENTERS.items()), *extra)
    p.im[300:352,12:703]=(54,206,66)
    p.im[886:948,392:642]=(54,206,66)
    for key in ([selected,"leader"] if unclear else [selected]):
        x=STYLE_CENTERS[key]
        for top in (732,813):
            for left in (x-61,x+46):p.im[top:top+10,left:left+12]=(54,206,66)
    return p


@pytest.mark.parametrize('extra',[False,True])
@pytest.mark.parametrize('sid,label,x',[('front','跟前',436),('leader','领跑',590),('back','后追',130),('middle','居中',283)])
def test_uaf_style_reread_before_viewing_result(tmp_path,style_plan,extra,sid,label,x):
    h=_style_host(tmp_path,style_plan,extra=extra,style=sid)
    before=h.state["pending"].copy()
    start='middle' if sid!='middle' else 'front'
    first=_lineup_frame("居中" if start=='middle' else "跟前")
    assert h.race_screen(first)
    assert h.race_screen(first)  # preview animation
    assert h.race_screen(_style_modal(start))
    assert h.race_screen(_style_modal(start))
    assert h.tap.call_args.args==("race-style-select",(x,777))
    assert h.race_screen(_style_modal(sid))
    assert h.race_screen(_style_modal(sid))
    assert h.race_screen(first)  # stale preview after confirm
    assert names(h)==["race-style-open","race-style-select","race-style-confirm"]
    assert h.state["race"]["phase"]=="submitted"
    assert h.race_screen(_lineup_frame(label))
    assert names(h)[-1]=="view-race-result" and h.state["race"]["phase"]=="result"
    assert h.state["pending"]==before
    h.state["race"].update(phase="submitted",attempts=1)
    assert h.race_screen(first)
    assert names(h)[-1]=="race-style-open"


@pytest.mark.parametrize('style,default', [('keep','back'),('inherit','middle'),('inherit','keep'),('inherit','inherit')])
def test_uaf_style_keep_or_already_correct_advances(tmp_path,style_plan,style,default):
    h=_style_host(tmp_path,style_plan,style=style,default=default)
    assert h.race_screen(_lineup_frame())
    assert names(h)==["view-race-result"]


def test_uaf_style_preview_read_never_infers_from_other_runners(tmp_path,style_plan):
    h=_style_host(tmp_path,style_plan)
    for _ in range(8):assert h.race_screen(_lineup_frame(""))
    with pytest.raises(Hold,match="跑法"):h.race_screen(_lineup_frame(""))
    assert not names(h)


def test_uaf_style_unrelated_or_ambiguous_modal_not_tapped(tmp_path,style_plan):
    h=_style_host(tmp_path,style_plan)
    assert h.race_screen(_style_modal(unclear=True))
    with pytest.raises(Hold,match="确认提示"):
        h.race_screen(_style_modal(extra=(("消耗",371,576),)))
    assert not names(h)


@pytest.mark.parametrize("kind",["fan","stale","replacement","untracked","manual","turn","switched"])
def test_uaf_style_does_not_assign_unbound_races(tmp_path,style_plan,kind):
    h=_style_host(tmp_path,style_plan,extra=kind in ("fan","replacement"),default="keep")
    if kind=="fan":h.state["race"]["fan_card"]={"name":h.state["race"]["name"]}
    if kind=="stale":h.state["pending"]["action"]="race:other"
    if kind=="replacement":h.state["uaf_schedule"]={}
    if kind=="untracked":h.state["race"]=None
    if kind=="manual":h.state["pending"]=None
    if kind=="turn":h.state["turn"]+=1
    if kind=="switched":h.plan["uma_id"]+=1
    assert not h._lineup_style(_lineup_frame())
    assert not h._lineup_style(_style_modal())
    assert not names(h)


def test_uaf_style_resume_from_selected_modal(tmp_path,style_plan):
    h=_style_host(tmp_path,style_plan)
    assert h.race_screen(_style_modal("front"))
    assert names(h)==["race-style-confirm"]
    assert h.race_screen(_lineup_frame("跟前"))
    assert names(h)==["race-style-confirm","view-race-result"]


def _takarazuka_list(*, title='宝冢纪念', heading='宝家纪念', badge='GI',
                     course='阪神草地2200米(中距离)顺·内', date='经典级6月下半月', selected=True):
    p = frame(('赛事一览',86,21),('经典级6月下半月',243,55),('GI',508,279),
              (heading,512,352),(date,359,650),('推荐!',632,717),
              ('OP',293,742),('阪神草地1600米',487,742),('米子锦标赛',142,779),
              (badge,293,895),(course,498,895),(title,142,929),
              ('预测',139,1082),('参赛',360,1083),('参赛计划',604,1082))
    p.im[1046:1118,221:500]=(32,221,117)
    if selected:
        for y in (872,996):
            for x in (36,683):
                p.im[y-10:y+10,x-10:x+10]=(32,221,117)
    return p


@pytest.mark.parametrize('title,badge', [('宝冢纪念','GI'),('宝家纪念','GI'),
                                         ('宝家纪念',''),('宝冢纪念','')])
def test_selected_takarazuka_goes_to_review_once(tmp_path, title, badge):
    h = _heading_case(tmp_path,35,'race.1012.classic.06.second','宝冢纪念')
    h.eyes.read=Mock(return_value=['GI','GI'])
    p=_takarazuka_list(title=title,badge=badge)
    assert h.race_screen(p)
    assert names(h)==['review-race']
    assert h.state['pending'] is None and h.state['race']['phase']=='ready'
    assert h.eyes.read.call_count == (0 if badge else 1)
    assert not h.race_screen(p) and names(h)==['review-race']


@pytest.mark.parametrize('change', [
    dict(title='米子锦标赛'), dict(heading='米子锦标赛'), dict(selected=False),
    dict(course='阪神草地1600米'), dict(course='东京草地2200米'),
    dict(badge='GII'), dict(badge='OP'), dict(date='经典级6月上半月'),
])
def test_takarazuka_row_needs_independent_course_and_selection(tmp_path,change):
    h = _heading_case(tmp_path,35,'race.1012.classic.06.second','宝冢纪念')
    h.eyes.read=Mock(return_value=['GI','GI'])
    assert not h.selected_race_visible(_takarazuka_list(**change),'宝冢纪念')
    assert not h.eyes.read.called


@pytest.mark.parametrize('reads', [['GI',''],['GII','GI'],['GII','GII'],[]])
def test_missing_race_badge_requires_two_matching_reads(tmp_path,reads):
    h=_heading_case(tmp_path,35,'race.1012.classic.06.second','宝冢纪念')
    h.eyes.read=Mock(return_value=reads)
    assert not h.selected_race_visible(_takarazuka_list(badge=''),'宝冢纪念')
    h.eyes.read.assert_called_once()


@pytest.mark.parametrize('case', ['clean','agree','disagree','wrong_course','wrong_date','other_row','ambiguous'])
def test_planned_title_crop_is_only_used_for_verified_disagreements(tmp_path,case):
    h=_heading_case(tmp_path)
    title='维多利亚英里赛'
    heading=title if case=='clean' else '维多利购英里赛'
    p=_senior_mile_page(header=heading,
                        title='柏市纪念' if case=='other_row' else title,
                        date='高级5月下半月' if case=='wrong_date' else '高级5月上半月',
                        course='东京草地1800米' if case=='wrong_course' else '东京草地1600米')
    if case=='ambiguous':
        p.info['tokens'].append(dict(text=heading,bbox=[459,340,565,370],confidence=.92))
    h.eyes.read=Mock(return_value=[title,heading if case=='disagree' else title])
    assert h.selected_race_visible(p,title) is (case in ('clean','agree'))
    assert h.eyes.read.call_count==int(case in ('agree','disagree'))
    if h.eyes.read.called:
        image,boxes,cutoff=h.eyes.read.call_args.args
        assert image is p.im and len(boxes)==2 and boxes[0]!=boxes[1] and cutoff>=.90


@pytest.mark.parametrize('a,b', [('天王奖春','天王奖秋'),('英里赛1号','英里赛2号'),
                                 ('进入内赛道','进入外赛道'),('现在出发','现在不发')])
def test_recheck_never_treats_semantic_changes_as_noise(a,b):
    from core.career_runtime.screen import one_glyph_noise
    assert not one_glyph_noise(a,b)


def test_same_dropped_glyph_on_unique_course_selects_without_looping(tmp_path):
    h = _heading_case(tmp_path, 32, 'race.1007.classic.05.first', '广播协会英里杯')
    def mk(heading, row_text):
        p = frame(
            ('经典级5月上半月', 359, 650),
            (heading, 507, 393),
            ('GI', 293, 895),
            ('东京草地1600米(英里)逆', 470, 895),
            (row_text, 144, 913),
            ('参赛', 361, 1084),
            ('预测', 139, 1082),
            ('参赛计划', 604, 1082),
        )
        for cy in (895 - 23, 895 + 101):
            for cx in (36, 683):
                p.im[cy-10:cy+10, cx-10:cx+10] = (47, 207, 69)
        return p
    assert h.selected_race_visible(mk('播协会英里杯', '播协会英里杯'), '广播协会英里杯')
    assert not h.selected_race_visible(mk('播协会英里杯', '其他英里杯'), '广播协会英里杯')
    assert not h.selected_race_visible(mk('广播放协会英里杯', '广播放协会英里杯'), '广播协会英里杯')


def test_jbc_rotating_venues_and_asahi_hai_stray_digit(tmp_path):
    from core.uaf_cn.races import _course_text_matches_row

    # All 3 JBC dirt races match their rotating venues/distances and reject cross-race courses.
    jbc_1103 = {'apk_code': '1103', 'venue_zh': 'oi', 'surface_zh': '泥地', 'distance_m': 1800, 'grade': 'G1'}
    jbc_1104 = {'apk_code': '1104', 'venue_zh': 'oi', 'surface_zh': '泥地', 'distance_m': 1200, 'grade': 'G1'}
    jbc_1105 = {'apk_code': '1105', 'venue_zh': 'oi', 'surface_zh': '泥地', 'distance_m': 2000, 'grade': 'G1'}
    assert _course_text_matches_row('船桥 泥地 1600米（英里）逆', jbc_1103)
    assert _course_text_matches_row('大井 泥地 1800米', jbc_1103)
    assert _course_text_matches_row('盛冈 泥地 1800米', jbc_1103)
    assert _course_text_matches_row('川崎 泥地 1600米', jbc_1103)
    assert not _course_text_matches_row('船桥 泥地 1000米', jbc_1103)
    assert not _course_text_matches_row('船桥 泥地 1600米', jbc_1104)
    assert _course_text_matches_row('川崎 泥地 1400米', jbc_1104)
    assert _course_text_matches_row('川崎 泥地 2100米', jbc_1105)
    assert not _course_text_matches_row('大井 草地 2000米', jbc_1105)

    # Synthetic JBC Ladies' Classic confirmation page (Funabashi 1600m dirt).
    h11 = _heading_case(tmp_path / 'jbc', 68, 'race.1103.senior.11.first', '全国育成杯女士经典赛')
    page11 = frame(
        ('全国育成杯女士经典赛', 360, 420),
        ('船桥 泥地 1600米（英里）逆', 360, 478),
    )
    assert h11.confirmed_race_title(page11, {'turn': 68, 'phase': 'ready', 'name': '全国育成杯女士经典赛'}) is True

    # Synthetic race-list page where the heading contains stray ASCII OCR noise.
    h12 = _heading_case(tmp_path / 'asahi', 22, 'race.1022.junior.12.first', '朝日杯未来锦标赛')
    page12 = frame(
        ('初级12月上半月', 359, 650),
        ('朝日杯HANSHHV1未来锦标赛', 507, 393),
        ('GI', 293, 895),
        ('阪神草地1600米(英里)顺外', 470, 895),
        ('朝日杯未来锦标赛', 144, 913),
        ('参赛', 361, 1084),
        ('预测', 139, 1082),
        ('参赛计划', 604, 1082),
    )
    for cy in (895 - 23, 895 + 101):
        for cx in (36, 683):
            page12.im[cy-10:cy+10, cx-10:cx+10] = (47, 207, 69)
    assert h12.selected_race_visible(page12, '朝日杯未来锦标赛') is True
    assert h12.selected_race_visible(page12, '阪神初级少女杯赛') is False

def _fan_reminder_host(tmp_path):
    h=_shortfall_host(tmp_path)
    h.plan.update(uma_id=106803, mode='regular', strategy_id='uaf.r3.reserve',
                  goals=[11,41,43,47,53,55,59,67,69,71,73,75,77],
                  condition_days=[29],condition_goals=[dict(turn=29,condition_type=3,condition_value=5000)],
                  aptitude=list('AGECAAABCG'))
    h.state.update(turn=24,pending={'turn':24,'action':'consult:all:yellow+train:3'},
                   fan_objective=dict(turn=24,total=5000,deadline=29,gap=2613,complete=False))
    return h


def _fan_reminder(*extra):
    p=frame(('目标粉丝数不足',361,330),('距离目标期限还剩5回合',358,410),
            ('通过参赛获得粉丝吧。',238,796),('取消',201,919),('前往赛事',519,919),*extra)
    p.im[880:956,377:659]=(64,209,73)
    return p


def test_kitafan_warning_waits_for_real_home_and_rechecks_before_op(tmp_path):
    h=_fan_reminder_host(tmp_path)
    original=h.state['pending']
    notice=_fan_reminder()
    assert h.race_screen(notice) and names(h)==['cancel-fan-warning']
    assert h.tap.call_args.args[1]==(201,919)
    assert h.state['pending']==original and h.state['turn']==24 and not h.state['actions']
    assert h.state['fan_warning_cancelled_turn']==25 and not h.state.get('fan_search')
    for _ in range(3):
        assert h.race_screen(notice)
    assert names(h)==['cancel-fan-warning']
    h.before_action=lambda *_:False
    hud=dict(turn=25,goal='目标获得5000名粉丝成各件剩全2.613人',race_day=False,vital=90)
    h.inspect_home=lambda p:(p,hud)
    h.observe=Mock(return_value=({'decision':{'index':0},'board':{},'tabs':[]},{}))
    h.execute_choice=Mock()
    home=frame(('赛事',592,1157))
    assert h.home(home)
    h.observe.assert_called_once_with(hud)
    h.execute_choice.assert_called_once()
    assert h.state['turn']==25 and h.state['actions']==[original] and h.state['pending'] is None
    assert names(h)==['cancel-fan-warning']
    logged={c.args[0]:c.kwargs for c in h.log.event.call_args_list}
    assert logged['fan-warning-cancel']['source']=='prior_hud'
    assert logged['fan-quota']['gap']==2613
    assert [(v['turn'],v['min_fans']) for v in logged['fan-quota']['windows']]==[(28,1750)]


def test_warning_recurrence_is_bounded_and_retains_emergency_route(tmp_path):
    h=_fan_reminder_host(tmp_path)
    for _ in range(9):
        assert h.race_screen(_fan_reminder())
    assert names(h)==['cancel-fan-warning','fan-race-menu']
    assert h.state['fan_search']['reason']=='warning_repeated'
    assert h.state['turn']==24 and h.state['pending']['turn']==24


@pytest.mark.parametrize('case',['last_day','below_minimum','too_small','no_aptitude','booked'])
def test_unreliable_future_cannot_delay_warning(tmp_path,case):
    h=_fan_reminder_host(tmp_path)
    if case=='last_day':
        h.state.update(turn=28,pending=None)
        h.state['fan_objective']['turn']=28
    if case=='below_minimum':h.state['fan_objective']['gap']=3251
    if case=='too_small':
        h.plan['condition_goals'][0]['condition_value']=9000
        h.state['fan_objective'].update(total=9000,gap=6000)
    if case=='no_aptitude':h.plan['aptitude']=['G']*10
    if case=='booked':h.plan['schedule']={'28':'reserved'}
    assert h.race_screen(_fan_reminder())
    assert names(h)==['fan-race-menu']
    assert h.state['fan_search']['reason']=='insufficient_windows'


def test_warning_respects_reserved_day_and_refreshes_after_a_race(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.plan['schedule']={'25':'reserved'}
    assert h.race_screen(_fan_reminder())
    assert names(h)==['cancel-fan-warning']
    assert h.log.event.call_args.kwargs['reason']=='reserved_turn'
    h.state.update(turn=25,pending=None,fan_check_after=24)
    h.plan['schedule']={}
    h.before_action=lambda *_:False
    h.inspect_home=lambda p:(p,dict(turn=25,race_day=False,goal='目标获得5000名粉丝成各件剩全2.613人'))
    h.observe=Mock(return_value=({},{}))
    h.execute_choice=Mock()
    assert h.home(frame(('赛事',595,1158)))
    h.observe.assert_called_once()
    assert names(h)==['cancel-fan-warning'] and h.state['fan_check_after'] is None


def test_completed_banner_beats_proactive_search_and_stale_hud(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state.update(turn=22,pending=None,fan_search=dict(proactive=True,turn=22,gap=2613))
    sheet=_shortfall_list()
    sheet.labels=[('目标获得5000名粉丝目标达成!' if y==90 else v,x,y) for v,x,y in sheet.labels]
    assert h.race_screen(sheet)
    assert h.state.get('fan_search') is None and not h.state.get('race')
    assert names(h)==['exit-untracked-race-list']


def test_optional_graded_race_cannot_turn_into_unneeded_op(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state.update(turn=22,pending=None,fan_search=dict(proactive=True,turn=22,gap=613,preferred_race='希望锦标赛'))
    sheet=_shortfall_list(recommended_reward=1000)
    sheet.labels=[({'获得3000名粉丝':'获得5000名粉丝','1,679人':'613人'}.get(t,t),x,y)
                  for t,x,y in sheet.labels]
    assert h.race_screen(sheet)
    assert names(h)==['quota-race-back']
    assert h.state.get('race') is None and h.state['quota_race_skipped_turn']==22


def test_fan_reminder_with_resource_prompt_never_uses_cancel_shortcut(tmp_path):
    h=_fan_reminder_host(tmp_path)
    assert h._fan_race(_fan_reminder(('是否消耗萝卜',420,603))) is None
    h.tap.assert_not_called()

def _dated_kitafan_sheet(day, gap, *, locked=False):
    # A visible OP and a row with a GII badge on the final graded day.
    date={25:'经典级1月下半月',28:'经典级3月上半月'}[day]
    p=_shortfall_list(suitable=True,recommended_reward=2000)
    names={'初级12月上半月':date,'获得3000名粉丝':'目标获得5000名粉丝',
           '达成条件剩余':'成各件剩全','1,679人':gap,'石楠花奖':'若驹锦标赛',
           'PRE-OP阪神草地2000米(中距离)顺·内':'OP中山草地2000米(中距离)顺·内',
           'G1':'GII','阪神草地1600米(英里)顺·外':'中山草地2000米(中距离)顺·内',
           '朝日杯':'弥生奖','未来锦标赛':'','★英里':'★中距离','+7,000人':'+5,400人'}
    p.labels=[(names.get(t,t),x,y) for t,x,y in p.labels if names.get(t,t) and
              (day==28 or not 874<=y<=999)]
    if locked:
        p.labels.append(('无法参赛',529,930))
    return p


def test_fan_last_window_allowed_only_after_visible_eligibility_and_confirmation(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state.update(turn=28,pending=None,fan_search=dict(turn=28,proactive=True,gap=2613,
                   reason='quota_deadline_must_race',preferred_race='弥生奖'))
    sheet=_dated_kitafan_sheet(28,'2.613人')
    assert h.race_screen(sheet)
    assert h.state['race']['name']=='弥生奖'
    assert names(h)==['select-planned'] and h.state['pending'] is None
    sheet.labels=[('弥生奖' if text=='若驹锦标赛' and y<400 else text,x,y) for text,x,y in sheet.labels]
    assert h.race_screen(sheet)
    assert names(h)[-1]=='review-race' and not h.state['pending']
    confirm=frame(('参赛确认',360,310),('弥生奖',361,541),('是否参赛',300,701),('参赛',518,919))
    confirm.im[880:956,377:659]=(64,209,73)
    assert h.race_screen(confirm) and names(h)[-1]=='confirm-race'
    assert h.state['pending']==dict(turn=28,action='race:弥生奖')


def test_fan_emergency_can_still_take_suitable_op_when_grade_locked(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state.update(turn=28,pending=None,fan_search=dict(turn=28,proactive=True,gap=2613,
                   reason='quota_deadline_must_race',preferred_race='弥生奖'))
    assert h.race_screen(_dated_kitafan_sheet(28,'2,613人',locked=True))
    assert h.state['race']['name']=='若驹锦标赛' and names(h)==['review-race']
    assert h.state['pending'] is None


def test_kitafan_open_list_has_same_deferral_as_reminder(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state.update(turn=25,pending=None,fan_search=dict(opened=True))
    assert h.race_screen(_dated_kitafan_sheet(25,'2613人'))
    assert names(h)==['quota-race-back'] and h.state.get('race') is None


def test_warning_complete_never_resurrects_prior_gap_and_no_cross_goal_cache(tmp_path):
    h=_fan_reminder_host(tmp_path)
    p=_fan_reminder(('目标达成!',375,93))
    assert h.race_screen(p) and names(h)==['cancel-fan-warning']
    h.state['fan_objective'].update(complete=True,gap=None)
    h.state.update(pending=None,turn=25)
    h._fan_cancel_waits=None
    with pytest.raises(Hold):
        h.race_screen(p)
    assert names(h)==['cancel-fan-warning']


def test_warning_partial_read_cannot_use_wrong_mission_as_evidence(tmp_path):
    h=_fan_reminder_host(tmp_path)
    h.state['fan_objective']['deadline']=17
    assert h.race_screen(_fan_reminder())
    assert h.log.event.call_args.kwargs['reason']=='inspect_home'
    assert h.state.get('fan_search') is None
