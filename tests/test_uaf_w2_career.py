"""Offline UAF contracts for the public runner and its fixed strategy IDs."""
from pathlib import Path
from types import SimpleNamespace
import json
import pytest

from _backend_isolation import backend_imports

PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'


@pytest.fixture
def api(tmp_path):
    with backend_imports(PACER):
        from core.uaf_cn import plan, assets, presets, races, policy
        from core.career_runtime import finish, screen
        from scripts import uaf_career
        def save(name, entries):
            (tmp_path/name).write_text(json.dumps(dict(entries=entries)),encoding='utf8')
        save('roster.json',[dict(card_id='100101',name='A',outfit='a'),dict(card_id='103202',name='B',outfit='b')])
        save('goals.json',[dict(card_id='100101',goals=[dict(type='race',turn=30)]),
            dict(card_id='103202',goals=[dict(type='condition',condition_type=3,turn=34),
                dict(type='branch',turn=32),dict(type='branch',turn=33),dict(type='race',turn=59)])])
        save('supports.json',[dict(card_id=n) for n in range(10001,10008)])
        def compile(mode='regular',cid='100101',**overrides):
            req=dict(schema='maauma.uaf.request.v1',character_id=cid,mode=mode,strategy_id='uaf.w2.'+mode)
            req.update(overrides)
            return plan.compile_request(req,tmp_path)
        yield SimpleNamespace(run=uaf_career,assets=assets,compile=compile,roster=tmp_path,
          presets=presets,races=races,finish=finish,screen=screen,policy=policy)


def test_other_ports_but_no_remote_or_mismatched_run(api,tmp_path,monkeypatch):
    for i in (5555,13765,17501):
        assert api.run.target(f'127.0.0.1:{i}')==i
    for bad in ('127.0.0.1:0','127.0.0.1:65536','localhost:4422','10.0.0.2:5555','127.0.0.1:4566;cmd'):
        with pytest.raises(ValueError):api.run.target(bad)
    monkeypatch.setattr(api.run,'RUNS',tmp_path)
    name='13765-20261224-080000-001'
    (tmp_path/name).mkdir()
    assert api.run.run_path(name,13765)==tmp_path/name
    for path in [name,'../'+name,str(tmp_path/name)]:
        with pytest.raises(ValueError):api.run.run_path(path,13766)


@pytest.mark.parametrize('mode,version,variant,risk',[
    ('regular','W2','spare',28),('parent','W2-Parent','energy',9)])
def test_strategies_are_bound_to_purpose_and_pinned(api,mode,version,variant,risk):
    p=api.compile(mode)
    assert p['strategy_id']=='uaf.w2.'+mode and p['strategy']==version and p['variant']==variant
    assert p['max_risk']==risk and p['finish']=='skip' and not p['use_items'] and p['tp_limit']==30
    engine,rule,source=api.assets.load_strategy(mode,p['strategy_id'])
    assert len(source)==64 and rule['variant']==variant
    with pytest.raises(ValueError):engine.decide({'seed':4},purpose=rule['purpose'],risk_limit=risk)
    with pytest.raises(api.screen.Hold):api.compile(mode,strategy_id='uaf.w2.'+('regular' if mode=='parent' else 'parent'))
    with pytest.raises(api.screen.Hold):api.compile(mode,max_risk=101)
    with pytest.raises(api.screen.Hold):api.compile(mode,finish='list')
    with pytest.raises(api.screen.Hold):api.compile(mode,cid='000000')


def test_conditional_schedule_has_no_unrequested_default_or_collisions(api):
    fan='race.1024.junior.12.second'
    assert not api.compile()['schedule']
    with pytest.raises(api.screen.Hold):api.compile(races=[fan],fan_race=fan)
    with pytest.raises(api.screen.Hold):api.compile(races=['race.1005.classic.04.first'])
    with pytest.raises(api.screen.Hold):api.compile(races=[fan,fan])
    p=api.compile('parent','103202',races=[fan,'race.1010.classic.05.second'],fan_race=fan)
    assert p['schedule']['23']==fan and p['branch_days']==[32,33] and 59 in p['goals']
    fixed,custom=api.races.adapt_goal_day(p,{},33)
    assert 33 in fixed and '33' not in custom and custom['23']==fan


def test_actual_cards_and_borrow_requirements(api):
    owned=list(range(10001,10006))
    with pytest.raises(api.screen.Hold):api.compile(owned_ids=owned)
    with pytest.raises(api.screen.Hold):api.compile(owned_ids=owned,support_deck=1,borrow_card_id=owned[2])
    plan=api.compile(owned_ids=owned,support_deck=4,borrow_card_id=10006,borrow_min_level=40,borrow_min_break=2)
    rows=[dict(slot=i,card_id=cid,match={'status':'matched'},level=45,limit_break=3) for i,cid in enumerate(owned+[10006])]
    cards={str(x['card_id']):dict(cardValue=[dict(filled=True)]*5) for x in rows}
    assert [x['card_id'] for x in api.presets.confirmed_team(rows,plan,cards)]==owned+[10006]
    for diff in (dict(card_id=10001),dict(level=35),dict(limit_break=1),dict(match={'status':'unknown'})):
        with pytest.raises(api.screen.Hold):api.presets.confirmed_team(rows[:-1]+[dict(rows[-1],**diff)],plan,cards)


def test_uaf_free_result_never_left_or_stale_layout(api):
    def page(x,y,label):
        def token(s,x,y):
            return dict(text=s,bbox=[x-12,y-6,x+12,y+6],confidence=.99)
        return api.screen.Page(None,dict(tokens=[token('养成结束确认',350,301),token('确定要结束养成吗',327,439),
                     token('指定因子后结束',199,784),token('取消',376,928),token(label,x,y)]))
    assert api.finish.free_finish_button(page(530,781,'完成'))==(530,781)
    assert not api.finish.free_finish_button(page(205,781,'完成'))
    assert not api.finish.free_finish_button(page(530,710,'完成'))
    assert not api.finish.free_finish_button(page(530,787,'购买后完成'))


@pytest.mark.parametrize('mode',['regular','parent'])
def test_goal_values_and_handoffs_use_the_plan(api,mode):
    params=dict(target=[1800,1250,1220,1140,0],max_risk=17,conserve_energy=False,
                event_choices={'4123':2},manual_handoff={'dates':[
                    dict(year_index=1,month=7,half='first'),
                    dict(year_index=2,month=4,half='second',enabled=False),
                    dict(year_index=3,month=12,half='second')]})
    plan=api.compile(mode,**params)
    assert plan['profile']['target']==params['target'] and plan['profile']['floor'][-1]==0
    assert plan['max_risk']==17 and not plan['conserve_energy'] and plan['event_choices']=={'4123':2}
    assert plan['pause_turns']==[12,71]
    with pytest.raises(api.screen.Hold):api.compile(mode,target=[500,600,700,800,3001])
    with pytest.raises(api.screen.Hold):api.compile(mode,target=[1100]*4)


def test_early_pause_is_single_use_and_bound_to_this_turn(api):
    from core.uaf_cn.pilot import Pilot
    p=Pilot.__new__(Pilot)
    p.plan={'pause_turns':[23]}
    p.state={'turn':23}
    p.save=lambda **diff:p.state.update(diff)
    with pytest.raises(api.screen.Hold,match='交接日期'):p.advance(23)
    assert p.state['handoffs']==[23]
    p.advance(23)
    assert p.state['handoffs']==[23]


def test_race_catalog_does_not_treat_uaf_as_an_overseas_trip(api):
    from core.auto_trainer.larc_custom_race_catalog import normalize_custom_races
    races=['race.1102.classic.07.first','race.1020.senior.12.first']
    assert normalize_custom_races(races,scenario='uaf')==races
    with pytest.raises(ValueError):normalize_custom_races(races)
    assert api.compile('parent',races=races)['schedule']==dict(zip(['36','70'],races))
