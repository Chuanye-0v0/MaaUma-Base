"""Offline regular UAF host, including restricted training and the final free day."""
from copy import deepcopy
import json
import math
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace

import pytest
from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'
ID = 'uaf.n1l.reserve'
VERSION = 'UAF-N1-Lite-Ace-Pt-20270101-r4'
TREE = 'ae0d1c185a04b6a9fcbd1b86c9e8a09a87b4cdf21f9892dc21bdbe4fee38eadd'
FROZEN_VERSION = 'UAF-N1-Lite-Ace-Pt-20261231-r2'
FROZEN_TREE = '4b0a32e2a6eef3673be41b44e1259b07f519ec4cf50b12d6797f3d73435e11bf'


@pytest.fixture(scope='module')
def host(tmp_path_factory):
    with backend_imports(PACER):
        from core.uaf_cn import adapter, assets, events, plan, policy
        root = tmp_path_factory.mktemp('n1l')
        ref, data = root / 'cn_uaf_end', root / 'uaf'
        ref.mkdir()
        data.mkdir()
        for name in ('training.json', 'cardDB.json', 'jp_character_avatar_bank_v1.json'):
            copyfile(assets.DATA / name, data / name)
        for name, rows in (
            ('roster', [dict(card_id=103202, name='测试', outfit='默认', stat_bonus=[8, 0, 8, 0, 14])]),
            ('goals', [dict(card_id=103202, goals=[dict(type='debut', turn=11)])]),
            ('supports', []),
        ):
            (ref / (name + '.json')).write_text(json.dumps(dict(entries=rows)), encoding='utf-8')

        def compile_plan(**changes):
            req = dict(schema='maauma.uaf.request.v1', mode='regular', character_id='103202',
                       strategy_id=ID, support_deck=3, career_batch={'max_careers': 2},
                       finish='list', skill_list=dict(id='example', name='测试', skill_ids=['1001']),
                       uaf_parent_ue_finish=True, event_choices={'501068516': 1})
            req.update(changes)
            return adapter.compile_request(req, reference=ref)

        yield SimpleNamespace(compile=compile_plan, data=data, adapter=adapter, policy=policy,
                              assets=assets, events=events, Hold=plan.Hold)


def current_board(host, plan, *, turn=15, only=None, risk=0, consults=3, state=None):
    deck = [dict(card_id=k, limit_break=4) for k in (30028, 30016, 30154, 30005, 30141, 30188)]
    hud = dict(turn=turn, vital=90, max_vital=100, stats=[120]*5 + [100], mood=3,
               heat_remaining=[0]*3, consultation_remaining=consults)
    tabs = []
    for i, color in enumerate(('blue', 'red', 'yellow', 'blue', 'red')):
        if only is not None and only != i:
            tabs.append(dict(slot=i, color=color, restricted=True, cards=[], risk=None,
                             gain=None, level_gain=None, level=None, consults=None, stat_caps=None))
        else:
            tabs.append(dict(slot=i, color=color, risk=risk, stats=hud['stats'], cards=[],
                             level_gain=4, consults=consults,
                             gain=[12 if i == j else 0 for j in range(5)] + [4]))
    return host.policy.assemble_board(dict(plan, deck=deck), state or {}, hud, tabs, [[1]*5 for _ in range(3)])


def test_plan_round_trip_and_separate_parent(host, monkeypatch):
    monkeypatch.setattr(host.adapter, 'DATA', host.data)
    plan = json.loads(json.dumps(host.compile()))
    prior = json.loads(json.dumps(host.compile(strategy_id='uaf.r5.reserve')))
    assert {k for k in plan.keys() | prior.keys() if plan.get(k) != prior.get(k)} == {
        'strategy_id', 'strategy', 'strategy_version'}
    assert plan['max_risk'] == 28 and plan['dynamic_risk'] is True and 'uaf_parent_ue_finish' not in plan
    assert ID not in host.events._MEAL_STRATEGIES
    assert host.assets.resolve_strategy_spec('regular', ID)['label'] == '战马 N1'
    assert host.adapter.preflight(plan)['strategy_version'] == VERSION
    assert host.adapter.preflight(prior)['strategy'] == 'R5'
    parent = host.compile(mode='parent', strategy_id='uaf.n1p0.gauge_ue')
    assert parent['uaf_parent_ue_finish'] and host.adapter.preflight(parent)['strategy'] == 'N1P0'
    with pytest.raises(host.Hold):
        host.compile(mode='parent')
    with pytest.raises(host.Hold):
        host.compile(dynamic_risk=1)
    with pytest.raises(ValueError):
        host.assets.load_strategy('parent', ID)
    for change in (dict(variant='GaugeUE'), dict(strategy='N1P0'), dict(strategy_version=parent['strategy_version'])):
        with pytest.raises(ValueError):
            host.adapter.preflight(dict(plan, **change))
    monkeypatch.setitem(host.assets.LOCAL_R6_STRATEGIES[ID], 'tree_sha256', '0'*64)
    with pytest.raises(ValueError, match='策略文件'):
        host.assets.load_strategy('regular', ID)


@pytest.mark.parametrize('turn,wins', [(15, []), (76, [15, 14, 15, 15, 15])])
def test_current_menu_and_final_training(host, turn, wins, monkeypatch):
    plan = host.compile()
    actor = host.policy.Policy(host.data, plan)
    assert actor.snapshot()['module'] == 'uaf_n1l_ace'
    board = current_board(host, plan, turn=turn, state={'wins': wins})
    original = deepcopy(board)
    decision = actor.decide(board, wins)
    assert board == original
    assert decision['index'] in decision['legal'] and decision['index'] == decision['scores']['pick']
    assert decision['scores']['role'] == 'ace' and decision['variant'] == 'Reserve'
    assert decision['strategy_id'] == ID and decision['sha256'] == TREE
    assert decision['strategy_version'] == VERSION
    assert all(math.isfinite(c['total']) for c in decision['scores']['choices'])
    with pytest.raises(ValueError, match='已排赛日'):
        actor.decide(dict(board, scheduled=[turn]), wins)
    with pytest.raises(ValueError):
        actor.engine.decide(actor.current_menu(board, wins), role='parent', risk_limit=28)
    monkeypatch.setattr(actor.engine, 'decide', lambda *a, **kw: dict(decision['scores'], role='parent'))
    with pytest.raises(ValueError, match='本地策略'):
        actor.decide(board, wins)


def test_legacy_plan_uses_original_engine_without_changing_new_requests(host,monkeypatch):
    monkeypatch.setattr(host.adapter,'DATA',host.data)
    current=host.compile(pt_weight=2.0,pt_target=4000,extra_races=True)
    frozen=dict(current,strategy_version=FROZEN_VERSION)
    old=host.policy.Policy(host.data,frozen)
    assert host.adapter.preflight(frozen)['strategy_version']==FROZEN_VERSION
    assert old.digest==FROZEN_TREE and old.engine.VERSION==FROZEN_VERSION
    assert old.snapshot()['module']=='uaf_n1l_ace'
    assert 'pt_extra_audit' not in old.decide(current_board(host,frozen),[])
    actor=host.policy.Policy(host.data,current)
    assert actor.digest==TREE and actor.engine.VERSION==VERSION
    assert actor.engine is not old.engine and old.engine.VERSION==FROZEN_VERSION
    assert 'pt_extra_audit' in actor.decide(current_board(host,current),[])
    assert host.compile(strategy_version=FROZEN_VERSION)['strategy_version']==VERSION
    assert host.assets.load_strategy('regular',ID)[2]==TREE
    assert all(spec['version']!=FROZEN_VERSION for spec in host.assets.LOCAL_R6_STRATEGIES.values())
    with pytest.raises(ValueError,match='版本不匹配'):
        host.policy.Policy(host.data,dict(current,strategy_version="not-a-release"))


def test_pt_fan_threshold_uses_version_bound_to_the_run(host):
    current=host.compile(pt_weight=2.0,extra_races=True)
    current.update(goals=[11],schedule={},aptitude=['A']*6)
    frozen=dict(current,strategy_version=FROZEN_VERSION)
    def eligible(plan):
        return {r['id'] for r in host.policy._pt_available_races(plan,{},23,{'fans':1000})}
    race='race.1024.junior.12.second'
    assert race in eligible(current) and race not in eligible(frozen)
    assert host.policy._pt_available_races(dict(current,schedule={'23':race}),{},23,{'fans':10000})==[]


def test_dynamic_risk_and_unavailable_training(host):
    plan = host.compile()
    actor = host.policy.Policy(host.data, plan)
    risky = current_board(host, plan, consults=0, risk=15)
    assert actor.decide(risky)['index'] == 50
    fixed = host.policy.Policy(host.data, host.compile(dynamic_risk=False))
    assert len(fixed.decide(risky)['scores']['choices']) == 6
    for slot in range(5):
        for state in ({}, {'converted_turn': 15}):
            d = actor.decide(current_board(host, plan, only=slot, state=state))
            assert {i % 5 for i in d['forecast_options']} == {slot}
            assert d['legal'] == sorted([*d['forecast_options'], 50])
            assert d['index'] in d['legal']
            if state:
                assert d['legal'] == [slot, 50]
        for state, fallback in (({}, 50), ({'outings': 1}, 51)):
            d = fixed.decide(current_board(host, plan, only=slot, risk=29, state=state))
            assert d['legal'] == [fallback] and d['index'] == fallback
