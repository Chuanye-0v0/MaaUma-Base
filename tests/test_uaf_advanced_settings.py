"""N1 advanced contract on the real plan compiler, scorer and synthetic host fixtures."""
from copy import deepcopy
from itertools import product
from collections import Counter
import json
import pytest
from test_uaf_n1l_ace import host, current_board, FROZEN_VERSION
from test_uaf_n1_pt_layer import _free_menu


@pytest.fixture
def api(host):
    from core.uaf_cn import advanced_settings
    return advanced_settings


def actor(host, settings=None, **opts):
    if settings is not None:
        opts["uaf_advanced"] = settings
    plan = json.loads(json.dumps(host.compile(**opts)))
    return plan, host.policy.Policy(host.data, plan)


def test_omitted_equals_explicit_defaults(host, api):
    defaults = {g:{k:v[1] for k,v in fields.items()} for g,fields in api.FIELDS.items()}
    assert api.normalize(dict(version=1, **defaults)) == {}
    for opts in ({},dict(pt_weight=2., pt_target=4000, extra_races=True)):
        base, x = actor(host, **opts)
        for neutral in (None, {}, dict(version=1), defaults):
            test, y = actor(host, neutral, **opts)
            assert test == base and y.snapshot() == x.snapshot()
            assert 'uaf_advanced' not in test['profile']
        board = current_board(host, base)
        a=x.decide(board);b=y.decide(board)
        for k in ('index','raw_index','action','scores','top3','legal'):
            assert a[k]==b[k]
        assert 'advanced' not in a['scores']


@pytest.mark.parametrize('bad', [
    [], {'version': 2}, {'version': True}, {'vitality':{}}, {'energy':[]},
    {'consultation':{'max_per_turn':3}}, {'consultation':{'reserve':False}},
    {'consultation':{'allow_double_311':0}}, {'color':{'blue':float('nan')}},
    {'color':{'camp_red':float('inf')}}, {'color':{'red':True}},
    {'energy':{'camp_target':121}}, {'energy':{'ryoka':0.25}},
    {'race':{'allowed_grades':['G1','G1']}}, {'race':{'allowed_grades':['OP']}},
    {'race':{'max_extra':-1}}, {'race':{'min_gap':2.0}}, {'race':{'aggressiveness':4.1}},
    {'race':{'min_gap':'3'}}, {'race':{'expression':'fake'}},
])
def test_invalid_fails_before_start(host,bad):
    with pytest.raises(host.Hold,match='uaf_advanced'):
        host.compile(uaf_advanced=bad)


def test_other_branches_and_old_frozen_careers(host,api):
    prefs={'consultation':{'max_per_turn':0}}
    for changes in (dict(mode='parent',strategy_id='uaf.r5.gauge_ue'),dict(mode='parent',strategy_id='uaf.r6.gauge_ue')):
        assert host.compile(uaf_advanced=prefs, **changes)==host.compile(**changes)
    pl,owner=actor(host,prefs)
    frozen=dict(pl,strategy_version=FROZEN_VERSION)
    old=host.policy.Policy(host.data,frozen)
    assert old.frozen_n1 and old.local_version==FROZEN_VERSION
    v=old.decide(current_board(host,frozen))
    assert 'advanced' not in v['scores']
    assert owner.snapshot()['profile']['uaf_advanced']==dict(version=1,**prefs)


def test_311_only_exhaustive(host,api):
    o=_free_menu()
    for c in product(range(3),repeat=5):
        q=dict(o,training_colors=c,mask=[True]*52+[False]*2)
        before=deepcopy(q)
        updated,log=api._consult(q,dict(allow_double_311=False))
        is311=sorted(Counter(c).values())==[1,1,3]
        assert q==before and updated['consults']==o['consults']
        assert updated['mask'][:35]==q['mask'][:35]
        assert updated['mask'][35:50]==[not is311]*15
        assert updated['mask'][50:]==q['mask'][50:]


@pytest.mark.parametrize('layout,block',[(['blue']*3+['red','yellow'],True),(['blue','red','yellow','blue','red'],False)])
def test_311_in_host(host,api,layout,block):
    plan,p=actor(host,{'consultation':{'allow_double_311':False}})
    ref,base=actor(host)
    board=current_board(host,plan,turn=25,consults=3)
    for row,color in zip(board['trainings'],layout):row['color']=color
    snap=deepcopy(board)
    old=base.decide(board);z=p.decide(board)
    assert snap==board
    blocked=z['scores']['advanced']['consultation']['blocked']
    assert len(blocked)==(15 if block else 0)
    assert z['raw_index']==old['index'] and z['raw_action']==old['action']
    assert set(z['legal'])==set(old['legal'])-set(blocked)
    assert all(row['index']not in blocked for row in z['scores']['choices'])
    assert z['index']==z['scores']['choices'][0]['index']
    assert z['consults_before']==3


@pytest.mark.parametrize('maximum',[0,1,2])
def test_turn_cap_is_hard_with_pt_and_restricted_training(host,api,maximum):
    plan,p=actor(host,{'consultation':{'max_per_turn':maximum},
                      'color':{'red':1.5}},pt_weight=2.,extra_races=True)
    for only in (None,2):
        board=current_board(host,plan,turn=25,only=only)
        z=p.decide(board)
        assert all(i>=50 or int(i>=5)+int(i>=35)<=maximum for i in z['legal'])
        assert all(i>=50 or only is None or i%5==only for i in z['legal'])
        assert z['index']in z['legal']


def test_reserve_looks_at_remaining_free_dates(host,api):
    o=dict(_free_menu(),mask=[True]*52+[False]*2,consults=2,goals=[34,35])
    for day,allowed in [(30,0),(32,1),(33,2)]:
        q,log=api._consult(dict(o,turn=day),dict(reserve=2))
        assert log['max_cost']==allowed and q['consults']==2
    q,log=api._consult(dict(o,turn=76,goals=[77]),dict(reserve=3,max_per_turn=1))
    assert log['max_cost']==1


def test_coloring_uses_selected_color_and_red_crossing(host,api):
    o=_free_menu(turn=60)
    o['colors']=[200,249,300];o['options'][0].update(color=1,net=3)
    choices=[{'index':0}]
    cfg={'color':{'red':1.1,'camp_red':1.1,'senior_red_heat':1.1}}
    v,parts=api._deltas(o,cfg,choices)[0]
    assert set(parts)=={'red_heat','color','camp_color'} and v==pytest.approx(3.6)
    o['options'][0].update(color=0)
    assert not api._deltas(o,cfg,choices)
    o['options'][0].update(color=1)
    for t in (47,76):
        _,parts=api._deltas(dict(o,turn=t),cfg,choices)[0]
        assert set(parts)=={'color'}
    o['colors'][1]=251
    assert 'red_heat' not in api._deltas(o,cfg,choices)[0][1]


def test_camp_prep_and_recovery_cannot_invent_actions(host,api):
    o=_free_menu(turn=57,hp=60);o['goals']=[58,59]
    zs=[{'index':i}for i in (0,50,51)]
    cfg={'energy':{'camp_target':85,'rest':1.5,'ryoka':1.2}}
    d=api._deltas(o,cfg,zs)
    assert d[0][0]<0 and d[50][0]>0 and d[51][0]>0
    assert all(abs(v[0])<=12 for v in d.values())
    assert api._deltas(dict(o,turn=24,vital=100),cfg,zs)=={}
    assert api._deltas(dict(o,turn=24),cfg,zs)[50][0]>0
    assert not api._deltas(dict(o,turn=24),{'energy':{'camp_target':90}},zs)
    plan,p=actor(host,cfg)
    board=current_board(host,plan,turn=57)
    z=p.decide(board)
    assert all(r['index'] in z['legal']for r in z['scores']['choices'])
    assert all(r['index']!=51 for r in z['scores']['choices'])


def weak_menu():
    o=_free_menu(turn=30,hp=90)
    for z in o['options'].values():
        z.update(gain=[4,0,0,0,0],net=3,pt=5,hp=-15)
    o.update(pt_weight=2.0,extra_races=True,race_bonus=35)
    o['mask'][50]=False
    return o


def test_race_options_and_receipts(host,api):
    plan,p=actor(host,{'race':{'max_extra':2}},pt_weight=2.,extra_races=True)
    o=weak_menu()
    pool=[dict(id=v['id'],grade=v['grade'],turn=30,surface_fit='A',distance_fit='A',eligible=True)
          for v in p.engine.pt_layer.load_races().values()if v['turn']==30]
    def choose(opts,*,menu=o,enabled=True,count=1,gap=6,offers=pool):
        return api.decide(p.engine,menu,{'race':opts},role='ace',risk_limit=28,
                          available_races=offers,days_since_extra=gap,allow_extra_races=enabled,
                          confirmed_extra=count)
    before=deepcopy(pool)
    assert choose({})['race']['grade']=='G1'
    assert choose({'allowed_grades':['G2']})['race']['grade']=='G2'
    assert choose({'allowed_grades':['G3']})['race']['grade']=='G3'
    assert choose({'allowed_grades':[]})['race']is None
    assert choose({'max_extra':2})['race'] is not None
    assert choose({'max_extra':1})['race'] is None
    assert choose({'max_extra':2},count=None)['race']is None
    assert choose({'min_gap':7})['race']is None
    assert choose({'allow_consecutive':False},menu=dict(o,goals=[31]))['race']is None
    assert choose({'aggressiveness':0})['race']is None
    assert choose({'aggressiveness':2},enabled=False)['race']is None
    assert choose({'aggressiveness':2},offers=[])['race']is None
    assert choose({'aggressiveness':2},menu=dict(o,pt_weight=0)).get('race')is None
    assert choose({'aggressiveness':2})['race']['edge']>choose({'aggressiveness':.5})['race']['edge']
    assert pool==before
    b=current_board(host,plan,turn=30,state={'pt_races_run':['a','a','b']})
    assert b['pt_confirmed_extra']==2
    z=p.decide(b)
    assert z['scores']['advanced']['race']['reason']=='race_limit'
    assert not z.get('pt_race') and z['scores'].get('race') is None


PUBLIC_IDS = ['uaf.w2.regular','uaf.r3.reserve','uaf.r3.vote','uaf.r5.reserve','uaf.n1l.reserve','uaf.n1p0.gauge_ue']

@pytest.mark.parametrize('sid',PUBLIC_IDS)
def test_all_public_strategies(host,api,sid):
    assert set(PUBLIC_IDS)==set(api.PUBLIC)
    kwargs=dict(mode='parent' if sid==api.PARENT else 'regular',strategy_id=sid)
    base0,ref=actor(host,**kwargs)
    defaults={g:{k:v[1] for k,v in fields.items()} for g,fields in api.FIELDS.items()}
    empty,p0=actor(host,defaults,**kwargs)
    assert base0==empty and p0.snapshot()==ref.snapshot()
    rules={'consultation':dict(max_per_turn=1),
           'color':dict(blue=.6,red=1.5,camp_yellow=1.25),
           'energy':dict(camp_target=85,rest=1.3,ryoka=1.2),
           'race':dict(enabled=True,allowed_grades=['G1'],max_extra=1,aggressiveness=1.4)}
    plan,p=actor(host,rules,**kwargs)
    assert plan['profile']['uaf_advanced']==api.normalize(rules)
    for day in (15,27,38,49,57,68,76):
        state=dict(wins=[15]*sum(day>=t for t in (24,36,48,60,72)))
        board=current_board(host,plan,turn=day,state=state)
        snap=deepcopy(board)
        a=ref.decide(board,state['wins']);x=p0.decide(board,state['wins']);y=p.decide(board,state['wins'])
        assert board==snap
        assert a['scores']==x['scores'] and 'advanced'not in a['scores']
        assert y['raw_action']==a['action']
        assert all(not 35<=i<50 for i in y['legal'])
        assert y['index']in y['legal'] and not 35<=y['index']<50
        assert y['scores']['advanced']['original_pick']==a['index']
        assert not y.get('pt_race')or y['pt_race']['grade']=='G1'
        if sid==api.STRATEGY:assert not y.get('pt_race')


@pytest.mark.parametrize("sid",PUBLIC_IDS)
def test_public_race_gates(host,api,sid):
    kwargs=dict(mode='parent' if sid==api.PARENT else 'regular',strategy_id=sid)
    if sid==api.STRATEGY:kwargs.update(extra_races=True,pt_weight=2.0)
    cfg=dict(race=dict(enabled=True,allowed_grades=['G2'],max_extra=1))
    plan,p=actor(host,cfg,**kwargs)
    board=current_board(host,dict(plan,aptitude=['A']*6),turn=30,
                        state={'actions':[{'action':'race:goal'}]*5,'wins':[15]})
    assert board.get('pt_available_races')
    board.update(mood=5,vital=92,discipline_levels=[[40]*5 for _ in range(3)],
                 consultation_remaining=0)
    for t in board['trainings']:
        t.update(gains=[4,0,0,0,0,5])
    board['legal_controls'].update(rest=False,outing=False,consultation=False)
    ok=p.decide(board,[15])
    assert ok['scores']['race']['grade']=='G2'
    assert ok['scores']['advanced']['selected_race']==ok['pt_race']['id']
    limited=p.decide(dict(board,pt_confirmed_extra=1),[15])
    assert limited['scores']['race']is None
    assert limited['scores']['advanced']['race']['reason']=='race_limit'
    # A persisted target or mandatory race is outside this elective path.
    assert not host.policy._pt_available_races(plan,{'uaf_schedule':{'30':'planned'}},30,board)
    if sid!=api.STRATEGY:
        pl,off=actor(host,{'race':{'max_extra':2}},**kwargs)
        assert not off.decide(board,[15]).get('pt_race')


def test_double_winner_actually_changes(host,api):
    plan,p=actor(host,{'consultation':{'allow_double_311':False}})
    b=current_board(host,plan,turn=25,consults=3)
    for row,color in zip(b['trainings'],['blue','blue','red','blue','yellow']):row['color']=color
    o=p.current_menu(b,[15])
    for i,z in o['options'].items():
        z.update(gain=[4,1,0,0,0],pt=4,net=4,disc=[4,0,0,0,0],rainbow=0)
        if i>=35 and i%5==0:
            z.update(gain=[87,0,40,0,0],pt=60,net=43,disc=[9,8,9,9,8],rainbow=2)
    args=dict(role='ace',risk_limit=28)
    raw=p.engine.decide(o,**args)
    assert 35<=raw['pick']<50
    blocked=api.decide(p.engine,o,plan['profile']['uaf_advanced'],**args)
    assert not 35<=blocked['pick']<50
    assert blocked['advanced']['original_pick']==raw['pick']


def test_legacy_optional_alternative_cannot_break_original_pick(api):
    from types import SimpleNamespace
    menu=weak_menu()
    menu['mask'][50]=True
    menu['vital']=50
    for i in range(1,5):
        menu['options'][i].update(fail=2)
    def legacy(o, **kwargs):
        if not o['mask'][50]:
            raise ValueError('illegal R2 action')
        return dict(pick=50, action='rest',choices=[dict(index=50,total=1.,action='rest')])
    engine=SimpleNamespace(decide=legacy,_normalize_obs=lambda o,r:o)
    val=api.decide(engine,menu,{'energy':{'rest':.5}},strategy='uaf.r3.vote',
                   role='ace',risk_limit=10,dynamic_risk=False)
    assert val['pick']==50
    menu['mask'][50]=False
    with pytest.raises(ValueError,match='illegal R2 action'):
        api.decide(engine,menu,{'energy':{'rest':.5}},strategy='uaf.r3.vote',
                   role='ace',risk_limit=10,dynamic_risk=False)


def test_two_consult_ban_on_parent_final_menu(host,api,monkeypatch):
    plan,owner=actor(host,dict(consultation={'max_per_turn':0}),
                     mode='parent',strategy_id=api.PARENT,max_risk=10)
    module=host.policy.final_ue
    owner.last_mode=module.UE
    b=current_board(host,plan,turn=76,risk=35,consults=3,state={'wins':[15]*5})
    b['last_bet_info']={}
    checked=[]
    def review(o,ordinary,mode,info):
        checked.append((ordinary,mode))
        assert not any(o['mask'][5:50])
        assert o['options'] and max(o['options'])<5
        return dict(selected=None,reason='no_allowed_improvement')
    monkeypatch.setattr(module,'pick',review)
    d=owner.decide(b,[15]*5)
    assert checked and d['index']==50
