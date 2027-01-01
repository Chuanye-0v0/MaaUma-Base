"""The >2 range only changes an elective race bid. It cannot authorize an action."""
from copy import deepcopy
import pytest
from test_uaf_n1l_ace import host, current_board
from test_uaf_n1_pt_layer import _free_menu
from test_uaf_advanced_settings import PUBLIC_IDS, weak_menu
from core.uaf_cn import advanced_settings as adv


@pytest.mark.parametrize('v',[2.01,2.5,3,3.9,4.0])
def test_config_accepts_both_settings(host,v):
    plan=host.compile(pt_weight=v,extra_races=True,uaf_advanced={'race':{'aggressiveness':v}})
    profile=host.policy.Policy(host.data,plan).snapshot()['profile']
    assert profile['pt_weight']==v and profile['uaf_advanced']['race']['aggressiveness']==v
    assert profile['extra_races']is True


@pytest.mark.parametrize('bad',[-.01,4.01,float('inf'),float('nan'),True,'3.5'])
def test_outside_bounds(host,bad):
    with pytest.raises(host.Hold):host.compile(pt_weight=bad)
    with pytest.raises(host.Hold):host.compile(uaf_advanced={'race':{'aggressiveness':bad}})


def call(host,w,a,*,eligible=True,enabled=True,extra=None,tg=4000,edits=None,gr='G1'):
    plan=host.compile()
    p=host.policy.Policy(host.data,plan)
    o=weak_menu()
    o.update(pt_weight=w,extra_races=enabled,pt_target=tg)
    if edits:edits(o)
    pool=host.policy._pt_available_races({'aptitude':['A']*6},{},30,{'fans':50000})
    offers=[z for z in pool if z['grade']==gr] if eligible else []
    rules={'race':dict(aggressiveness=a,**(extra or {}))}
    if a==1 and not extra:rules={}
    original=deepcopy(o)
    z=adv.decide(p.engine,o,rules,role='ace',variant='Reserve',risk_limit=28,
        confirmed_extra=1,available_races=offers,days_since_extra=10,allow_extra_races=enabled)
    assert original==o
    return z


def test_overflow_never_multiplies(host):
    base=call(host,2,1)
    hi=call(host,4,1)
    assert hi['race'] and hi['pt_meta']['race_level']==4 and hi['pt_meta']['pt_weight']==2
    for w,a in ((4,4),(2,4),(3.5,4),(4,2.9),(4,.5)):
        z=call(host,w,a)
        assert z['race']==hi['race']
        assert z['pick']==hi['pick']==base['pick'] and z['choices']==hi['choices']==base['choices']
        assert z['advanced']['race']['level']==4
    assert call(host,3,1)['race']['edge'] < hi['race']['edge']
    for w,a in [(2.01,1),(2.7,1),(2,3),(4,4)]:
        z=call(host,w,a,enabled=False)
        assert not z.get('race') and z['choices']==base['choices']


def test_only_high_advanced_does_not_raise_pt(host):
    low=call(host,1.3,1)
    high=call(host,1.3,4)
    assert high['pt_meta']['pt_weight']==1.3 and high['pt_meta']['race_level']==4
    assert high['choices']==low['choices']
    assert not call(host,0.,4,tg=None).get('race')
    assert not call(host,4,4,tg=1000).get('race')


def test_refusals(host):
    for kw in (dict(eligible=False),dict(extra={'max_extra':1}),dict(extra={'allowed_grades':['G2']}),
               dict(extra={'min_gap':12}),dict(edits=lambda o:o.update(streak=1)),
               dict(edits=lambda o:o.update(vital=10)),dict(edits=lambda o:o.update(goals=[31,32])),
               dict(edits=lambda o:o['options'][0].update(rainbow=2)),
               dict(edits=lambda o:[v.update(pt=100)for v in o['options'].values()])):
        assert not call(host,4,4,**kw).get('race')
    assert not call(host,4,0).get('race')


@pytest.mark.parametrize('sid',PUBLIC_IDS)
def test_host_end_to_end_no_change_in_training(host,sid):
    ace=sid==adv.STRATEGY
    def act(w,aggr,enabled):
        plan=host.compile(mode='parent' if sid==adv.PARENT else 'regular',strategy_id=sid,
            pt_weight=w,extra_races=enabled,uaf_advanced={'race':{'enabled':enabled,'aggressiveness':aggr}})
        p=host.policy.Policy(host.data,plan)
        b=current_board(host,dict(plan,aptitude=['A']*6),turn=30,
                state={'actions':[{'action':'race:goal'}]*6,'wins':[15]})
        b.update(mood=5,vital=92,discipline_levels=[[40]*5 for _ in range(3)],consultation_remaining=0)
        for x in b['trainings']:x.update(gains=[4,0,0,0,0,5])
        b['legal_controls'].update(rest=False,outing=False,consultation=False)
        return p.decide(b,[15])
    lo=act(2,1,True)
    hi=act(4,4,True)
    assert hi['pt_race'] and hi['scores']['advanced']['race']['level']==4
    assert hi['pt_race']['edge']>lo['pt_race']['edge']
    assert lo['scores']['choices']==hi['scores']['choices']
    assert not act(4,4,False).get('pt_race')
    if ace:
        # No advanced object necessary for a Pt-only high request.
        plan=host.compile(pt_weight=4.,extra_races=True)
        assert 'uaf_advanced' not in plan['profile']
        p=host.policy.Policy(host.data,plan)
        d=p.decide(current_board(host,plan,turn=30),[15])
        assert d['scores']['advanced']['race']['level']==4
        assert act(4,1,True)['pt_race']==hi['pt_race']
