"""Cross-scenario tests with no external device, credentials or network."""
import json
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
from unittest.mock import Mock
import pytest

from _backend_isolation import backend_imports

BACKEND=Path(__file__).resolve().parents[1]/'pacer/backend'
EP='127.0.0.1:17999'


@pytest.fixture
def api(monkeypatch, notification_root):
    with backend_imports(BACKEND):
        from desktop import notifications
        monkeypatch.setattr(notifications, 'installation_root', lambda *_: notification_root)
        from core.career_runtime import series,mid_skills as mid,checkpoints,services
        from core.career_runtime.device import Log
        from core.career_runtime.screen import Hold
        from core.career_runtime import factors
        from core.uaf_cn.pilot import Pilot
        from core.uaf_cn import adapter
        from scripts import career_batch_runtime
        yield SimpleNamespace(**locals())


def sample_list(skill='cn:弧线大师',avoid=None):
    return dict(id='local',name='出道前',through=1,avoid=avoid or [],
                tiers=[dict(id='T'+str(i),skills=[skill] if i==0 and skill else []) for i in range(4)])


def fake_series(api,root,play,*,count=3,resume=False,serial=EP):
    return api.series.PortraitSeries(api.Log(root),serial,
          dict(career_batch=dict(max_careers=count),character_id='100101',scenario_id='test'),
          play,resume=resume)


def home(api,folder,plan):
    state=dict(key='observed',turn=78,pending=None,done=True,endpoint=EP,final_page='home',
               owner_plan_key=api.series.plan_key(plan,EP))
    api.Log(folder).save('state.json',state)
    return state


def test_same_engine_for_two_owners_and_no_interrupted_repeat(api,tmp_path):
    assert api.career_batch_runtime.drive_series is api.series.drive_series
    assert api.career_batch_runtime.completed_once is api.series.completed_once
    seen=[]
    def play(path,plan,fresh,n):
        seen.append((n,fresh))
        api.Log(path).save('state.json',dict(key='running',done=False))
        if n==2 and fresh:raise api.Hold('pause')
        return home(api,path,plan)
    host=fake_series(api,tmp_path,play)
    with pytest.raises(api.Hold):api.series.drive_series(host)
    assert host.current()['completed']==1 and host.current()['runs'][-1]['status']=='stopped'
    assert api.series.unfinished(tmp_path)
    with pytest.raises(ValueError):fake_series(api,tmp_path,play,serial='127.0.0.1:18999',resume=True)
    with pytest.raises(ValueError):fake_series(api,tmp_path,play,count=4,resume=True)
    report,code=api.series.drive_series(fake_series(api,tmp_path,play,resume=True))
    assert code==0 and report['career_batch']['completed']==3
    assert seen==[(1,True),(2,True),(2,False),(3,True)]
    assert not api.series.unfinished(tmp_path)
    api.series.drive_series(fake_series(api,tmp_path,play,resume=True))
    assert len(seen)==4


def test_can_recover_between_home_and_next_creation(api,tmp_path):
    def play(path,plan,fresh,n):
        if n==1:
            home(api,path,plan)
            raise api.Hold('app closed before counting')
        assert n==2
        return home(api,path,plan)
    with pytest.raises(api.Hold):api.series.drive_series(fake_series(api,tmp_path,play,count=2))
    report,_=api.series.drive_series(fake_series(api,tmp_path,play,count=2,resume=True))
    assert report['career_batch']['completed']==2


@pytest.mark.parametrize('change',[{'done':False},{'pending':{'action':'race'}},{'final_page':'rating'},{'endpoint':'other'}])
def test_no_new_start_without_verified_completion(api,tmp_path,change):
    runs=[]
    def play(folder,plan,fresh,n):
        runs.append(n)
        return dict(home(api,folder,plan),**change)
    with pytest.raises(ValueError):api.series.drive_series(fake_series(api,tmp_path,play))
    assert runs==[1] and not (tmp_path/'round-0002').exists()


def test_only_authorized_date_limits_and_owned_by_manual(api):
    date=dict(year_index=2,month=7,half='first')
    day=dict(**date,skill_list=sample_list(),max_skills=1,reserve_pt=250,max_cost=130,min_discount=32,spend_percent=45)
    plan=api.services.freeze_services(dict(mid_skill_learning=dict(enabled=True,dates=[day],max_skills=5),
                                         mid_list=sample_list('cn:跟前直线○')))
    assert not plan['mid_skill_learning']['interval_enabled']
    def choose(when=date,point=500,ledger=None):
        return api.mid.planned_visit(plan,when,36,point,ledger or {},run_id='r',race_day=False)
    picked=choose()
    assert picked['early_skill_allowlist']==['cn:弧线大师']
    opts=picked['options']
    assert (opts['max_skills'],opts['reserve_pt'],opts['max_cost'],opts['min_discount'])==(1,250,130,32)
    assert api.mid.available_mid_pt(500,opts)==225 and not choose(point=200)
    assert not choose(when=dict(date,half='second'))
    assert not choose(ledger={'checked_dates':['2-07-first']})
    runner=SimpleNamespace(state=dict(turn=36,handoffs=[36]),plan=plan)
    assert not api.services.visit_turn(runner,None,36,{})


def test_uses_d1_limit_and_does_not_duplicate_pending_transaction(api,tmp_path):
    date=dict(year_index=2,month=7,half='first')
    plan=api.services.freeze_services(dict(mid_skill_learning=dict(enabled=True,dates=[date],reserve_pt=200,max_skills=2),
                                         mid_list=sample_list()))
    actor=SimpleNamespace(log=api.Log(tmp_path),state=dict(turn=36,key='a'),plan=plan,
        dev=SimpleNamespace(serial=EP),calendar_date=api.services.date_for_turn,
        skill_entry=lambda *a:(602,1018),tap=Mock(),on_skill_page=lambda p:True,
        restored_menu=lambda *a:{'skill_pt':425})
    actor.save=lambda **kw:actor.state.update(kw)
    actor.log.wait=lambda _:None
    assert api.mid.visit(actor,None,date,500,race_day=False)
    def buy(r,folder,rec):
        return dict(ok=True,turn_index=36,stage='complete',endpoint=EP,run_session_id=folder.name,year=2,
                    purpose='support_startup',before={'current_skill_points':500},remaining_skill_points=425,
                    selected_action_ids=['a'],returned=True,learning_result={'ok':True},selected_skills=[{'skill_id':'a'}])
    assert api.mid.resume(actor,None,worker=buy)
    assert api.mid.resume(actor,None,worker=lambda *_:pytest.fail('duplicate charge'))
    assert not api.mid.visit(actor,None,date,425,race_day=False)
    assert actor.state['turn']==36 and actor.state['mid_ledger']['owned_skill_ids']==['a']
    actor.state.update(mid_pending=dict(phase='worker',turn=36,date=date,key='a'),mid_ledger={})
    with pytest.raises(api.Hold,match='不会重放'):
        api.mid.resume(actor,None,worker=lambda *_:pytest.fail('replayed unreceipted input'))


@pytest.mark.parametrize('field,zero',[('spend_percent',0),('max_cost',0),('max_skills',0),('reserve_pt',500)])
def test_noop_budget_does_not_open(api,field,zero):
    date=dict(year_index=2,month=7,half='first')
    x=dict(enabled=True,dates=[date])
    x[field]=zero
    plan=api.services.freeze_services(dict(mid_skill_learning=x,mid_list=sample_list()))
    assert api.mid.planned_visit(plan,date,36,500,{},run_id='a',race_day=False) is None


@pytest.mark.parametrize('score,status',[(1100,'passed'),(650,'failed'),(None,'unknown')])
def test_custom_check_before_learning_once(api,tmp_path,score,status):
    config=dict(enabled=True,junior=dict(mode='observe'),inheritance=dict(mode='observe'),
                custom_dates=[dict(year=2,month=7,half='first',id='speed',on_fail='restart',
                                   conditions=[dict(kind='stat_min',stat='speed',minimum=950)])])
    actor=SimpleNamespace(log=api.Log(tmp_path),state=dict(turn=36,key='a'),checkpoint_days={},
                          plan=api.services.freeze_services(dict(continuation=config)))
    actor.save=lambda **kw:actor.state.update(kw)
    assert actor.plan['continuation']['custom_dates'][0]['on_fail']=='pause'
    f=lambda:api.checkpoints.monitor(actor,None,api.services.date_for_turn(36),dict(stats={'speed':score}),race_day=False)
    if status=='passed':assert f() is False
    else:
        with pytest.raises(api.Hold):f()
    assert actor.state['checkpoints']['36']==status
    assert not f() and actor.state['turn']==36


def test_inheritance_skill_or_grade_is_the_existing_policy(api):
    config=dict(enabled=True,junior=dict(mode='observe'),inheritance=dict(mode='filter',
                skills=['弧线大师'],distances={'medium':'S'}))
    conf=api.services.freeze_services(dict(continuation=config))['continuation']
    nodes=api.checkpoints.due_checks(conf,api.services.date_for_turn(30),api.Pilot.checkpoint_days)
    assert [n for n,_ in nodes]==['inheritance']
    for facts,expect in ((dict(distances={'medium':'S'}),'passed'),
                         (dict(skills=[dict(state='available',name='弧线大师')]),'passed'),
                         (dict(skills_complete=True,distances={'medium':'A'}),'failed'),({},'unknown')):
        assert api.checkpoints.evaluate(nodes,conf,facts)[0]['status']==expect


def test_parent_budget_never_inherits_from_regular_or_manual(api):
    p=dict(rerolls=3,tp_budget=30,jewel_budget=0,
           factor_profile={'id':'x','name':'x','weights':[{'key':'blue:速度','weight':1,'min_stars':1}]})
    for mode,finish in [('regular','list'),('parent','manual')]:
        assert api.factors.freeze_factor_plan(dict(mode=mode,finish=finish,factor_plan=p)) is None
    with pytest.raises(api.Hold):
        api.factors.freeze_factor_plan(dict(mode='parent',finish='skip',factor_plan=p))

def test_pause_after_home_retains_remaining_rounds(api,tmp_path):
    def play(path,plan,fresh,n):
        assert n==1
        (tmp_path/'pause-after-1.flag').write_text('user')
        return home(api,path,plan)
    owner=fake_series(api,tmp_path,play)
    def check():
        if (tmp_path/'pause.flag').exists():
            raise api.Hold('paused')
    owner.log.check=check
    with pytest.raises(api.Hold,match='paused'):
        api.series.drive_series(owner)
    assert owner.current()['completed']==1 and owner.current()['started']==1
    assert not (tmp_path/'pause-after-1.flag').exists()
    assert not (tmp_path/'round-0002').exists()
    assert api.series.unfinished(tmp_path)


def test_stop_after_home_never_begins_another_run(api,tmp_path):
    def play(path,plan,fresh,n):
        assert n==1
        (tmp_path/'stop-after.flag').write_text('user')
        return home(api,path,plan)
    report,code=api.series.drive_series(fake_series(api,tmp_path,play))
    assert code==0 and report['stop_reason']=='stop_after_current'
    assert report['career_batch']['completed']==1 and not api.series.unfinished(tmp_path)
    assert not (tmp_path/'round-0002').exists()


def test_date_and_race_limits_can_never_authorize_a_second_plan(api):
    day=dict(year_index=1,month=12,half='second')
    mid=dict(enabled=True,interval_enabled=True,interval_turns=1,before_race=dict(enabled=True,skill_list=sample_list()),
             dates=[dict(day,skill_list=sample_list('cn:跟前直线○'))])
    plan=api.services.freeze_services(dict(mid_skill_learning=mid))
    assert api.mid.planned_visit(plan,day,23,None,{},run_id='t',race_day=True)['early_skill_allowlist']==['cn:跟前直线○']
    for race in (True,False):
        assert api.mid.planned_visit(plan,dict(day,half='first'),22,500,{},run_id='t',race_day=race) is None
    with pytest.raises(api.Hold,match='事件体力偏好'):
        api.services.freeze_services({'conserve_energy':0})


def test_shared_batch_driver_larc_path_preserves_run_identity(api,tmp_path,monkeypatch):
    # The existing workflow driver and its checkpoints, with only the device-specific
    # run constructor and the ordinary solver replaced by pure local fixtures.
    from core import career_execution_guard as guard
    runtime=api.career_batch_runtime
    roots=[tmp_path/('larc_panel_'+str(n)) for n in range(3)]
    for root in roots:root.mkdir()
    store=SimpleNamespace(root=roots[0],document={'career_batch':{'max_careers':3},'run_graph':{'entry':'start'}},advance_controls=Mock(),
                          data={'endpoint':EP},save=Mock())
    monkeypatch.setattr(guard,'require_run',lambda *_:None)
    monkeypatch.setattr(guard,'require_document',lambda *_:None)
    monkeypatch.setattr(runtime,'_store_for',lambda _:store)
    monkeypatch.setattr(runtime,'_adopt_run',lambda a,r,s:setattr(a,'run_root',r))
    def create(store):
        batch=store.data['career_batch']
        root=roots[batch['started']]
        batch.update(current_run_id=root.name,started=batch['started']+1)
        batch['runs'].append(dict(run_root=str(root),run_id=root.name,status='created'))
    monkeypatch.setattr(runtime,'_create_next_run',create)
    args=SimpleNamespace(run_root=roots[0],_run_control=SimpleNamespace(checkpoint=Mock()))
    called=[]
    def run(a):
        called.append(a.run_root)
        report=dict(status='completed',career_complete=True,run_session_id=a.run_root.name)
        # Match the ordinary workflow owner, which can save ahead of the outer loop.
        runtime.record_completion(store,report)
        return report,0
    result,code=runtime.run_careers(args,run)
    assert not code and result['career_batch']['completed']==3 and called==roots
    assert args._run_control.checkpoint.call_count==3


def test_preflight_scans_no_device_and_unknown_scenario_denied(api,tmp_path,monkeypatch):
    from scripts import career_session
    with pytest.raises(SystemExit):
        career_session.main(['--scenario','../../bad','--check','--run','x','--serial',EP])


def test_date_check_preserves_points_on_manual_and_invalid_receipt(api,tmp_path):
    date=dict(year_index=3,month=5,half='second')
    plan=api.services.freeze_services(dict(mid_skill_learning=dict(enabled=True,dates=[date]),mid_list=sample_list()))
    actor=SimpleNamespace(log=api.Log(tmp_path),state=dict(turn=57,key='r'),plan=plan,
        dev=SimpleNamespace(serial=EP),calendar_date=api.services.date_for_turn,
        skill_entry=lambda *a:(602,1018),tap=Mock(),on_skill_page=lambda p:True,
        restored_menu=lambda *a:{'skill_pt':425})
    actor.save=lambda **kw:actor.state.update(kw)
    actor.log.wait=lambda _:None
    assert api.mid.visit(actor,None,date,500,race_day=False)
    with pytest.raises(api.Hold,match='回执'):
        api.mid.resume(actor,None,worker=lambda *_:dict(ok=False,purchase_may_have_occurred=True))
    assert api.mid.resume(actor,None,worker=lambda *_:pytest.fail('retry'))
    assert not api.mid.visit(actor,None,date,500,race_day=False)
    assert actor.tap.call_count==1


def test_mixed_roles_have_independent_limits_and_no_shared_counters(api):
    date=dict(year_index=1,month=6,half='first')
    one=api.services.freeze_services({'career_batch':{'max_careers':2},'mid_skill_learning':dict(enabled=True,dates=[date])})
    two=api.services.freeze_services({})
    one['mid_skill_learning']['dates'][0]['month']=3
    assert not two['mid_skill_learning']['dates'] and date['month']==6
    assert two['career_batch']=={'max_careers':1}
    for n in [True,0,-1,1001,1.5]:
        with pytest.raises(ValueError):api.services.freeze_services({'career_batch':{'max_careers':n}})
