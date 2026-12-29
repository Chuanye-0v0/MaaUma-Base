"""Exercise the bundled parent policy through the public, offline career host."""
from copy import deepcopy
import json
import math
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'
ID = 'uaf.n1p0.gauge_ue'
VERSION = 'UAF-N1P0-Parent-Lab-20261229'
TREE = 'ea00f7978c522f508e052d071d07568e4c7e92d43a73b256685c5b63dc688d99'


@pytest.fixture(scope='module')
def host(tmp_path_factory):
    with backend_imports(PACER):
        from core.uaf_cn import adapter, assets, events, plan, policy
        root = tmp_path_factory.mktemp('uaf-parent')
        ref = root / 'cn_uaf_end'
        data = root / 'uaf'
        ref.mkdir()
        data.mkdir()
        for filename in ('training.json', 'cardDB.json', 'jp_character_avatar_bank_v1.json'):
            copyfile(assets.DATA / filename, data / filename)
        for name, rows in (
            ('roster', [dict(card_id=103202, name='测试', outfit='默认', stat_bonus=[8, 0, 8, 0, 14])]),
            ('goals', [dict(card_id=103202, goals=[dict(type='debut', turn=11)])]),
            ('supports', []),
        ):
            (ref / (name + '.json')).write_text(json.dumps(dict(entries=rows)), encoding='utf-8')

        def compile_plan(**overrides):
            req = dict(schema='maauma.uaf.request.v1', mode='parent', character_id='103202',
                       strategy_id=ID, support_deck=3, career_batch={'max_careers': 2},
                       finish='list', spend_down=True, uaf_parent_ue_finish=True,
                       skill_list=dict(id='example', name='测试', skill_ids=['1001']))
            req.update(overrides)
            return adapter.compile_request(req, reference=ref)

        yield SimpleNamespace(compile=compile_plan, adapter=adapter, assets=assets, events=events,
                              Policy=policy.Policy, Hold=plan.Hold, data=data)


def board(plan, turn=15, failure=0, consults=3):
    trainings = [dict(color=color, selected_level=1, level_gain=4, failure_rate=failure,
                      gains=[12 if j == i else 0 for j in range(5)] + [4])
                 for i, color in enumerate(('blue', 'red', 'yellow', 'blue', 'red'))]
    cards = [dict(card_id=cid, limit_break=4, trainings=[i % 5], hint=False)
             for i, cid in enumerate((30028, 30016, 30154, 30005, 30141, 30188))]
    return dict(turn=turn, uma_id=plan['uma_id'], goal_turns=plan['goals'], cards=cards,
                stats=[120]*5, skill_pt=100, vital=95, max_vital=100, mood=3,
                bad_skin=False, race_streak=0, last_action=None, trainings=trainings,
                ryoka_unlocked=False, ryoka_outings_completed=0, estimated_fields={},
                heat_remaining=[0]*3, discipline_levels=[[1]*5 for _ in range(3)],
                consultation_remaining=consults, legal_controls=dict(
                    train=[True]*5, consultation=consults > 0, rest=True, outing=False,
                    race=False, infirmary=False))


def test_parent_plan_roundtrip_and_legacy_coexistence(host, monkeypatch):
    monkeypatch.setattr(host.adapter, 'DATA', host.data)
    plan = json.loads(json.dumps(host.compile()))
    legacy = json.loads(json.dumps(host.compile(strategy_id='uaf.r65.gauge_ue')))
    assert {k for k in plan.keys() | legacy.keys() if plan.get(k) != legacy.get(k)} == {
        'strategy_id', 'strategy', 'strategy_version'}
    assert host.adapter.preflight(legacy)['strategy'] == 'R6.5'
    assert host.adapter.preflight(plan)['strategy_version'] == VERSION
    assert plan['max_risk'] == 28 and plan['dynamic_risk'] is True and plan['uaf_parent_ue_finish']
    assert host.assets.resolve_strategy_spec('parent', ID)['label'] == '历战种马 N1'
    assert host.Policy(host.data, plan).snapshot()['module'] == 'uaf_n1p0_parent'
    with pytest.raises(host.Hold):
        host.compile(mode='regular')
    with pytest.raises(host.Hold):
        host.compile(dynamic_risk=1)
    with pytest.raises(ValueError):
        host.assets.load_strategy('regular', ID)
    for change in (dict(variant='Reserve'), dict(strategy_version=legacy['strategy_version']), dict(strategy='R6.5')):
        with pytest.raises(ValueError):
            host.adapter.preflight(dict(plan, **change))
    monkeypatch.setitem(host.assets.LOCAL_R6_STRATEGIES[ID], 'tree_sha256', '0'*64)
    with pytest.raises(ValueError, match='策略文件'):
        host.assets.load_strategy('parent', ID)


@pytest.mark.parametrize('turn,wins', [(15, []), (76, [15, 14, 15, 15, 15])])
def test_real_decision_and_rejection_of_bad_result(host, monkeypatch, turn, wins):
    plan = host.compile()
    policy = host.Policy(host.data, plan)
    frame = board(plan, turn)
    original = deepcopy(frame)
    decision = policy.decide(frame, wins)
    assert original == frame
    assert decision['index'] in decision['legal']
    assert decision['strategy_id'] == ID and decision['sha256'] == TREE
    assert decision['strategy_version'] == VERSION and decision['strategy_module'] == 'uaf_n1p0_parent'
    assert decision['scores']['role'] == 'parent' and decision['variant'] == 'GaugeUE'
    assert all(math.isfinite(s['total']) for s in decision['scores']['choices'])
    with pytest.raises(ValueError, match='已排赛日'):
        policy.decide(dict(frame, scheduled=[turn]), wins)
    with pytest.raises(ValueError):
        policy.engine.decide(policy.current_menu(frame, wins), role='ace', risk_limit=28)
    monkeypatch.setattr(policy.engine, 'decide', lambda *a, **kw: dict(decision['scores'], version='other'))
    with pytest.raises(ValueError, match='本地策略'):
        policy.decide(frame, wins)


def test_dynamic_gate_and_hard_cap(host):
    active = host.compile()
    fixed = host.compile(dynamic_risk=False)
    risky = board(active, failure=15, consults=0)
    assert host.Policy(host.data, active).decide(risky)['index'] == 50
    solver = host.Policy(host.data, fixed)
    assert len(solver.decide(risky)['scores']['choices']) == 6
    assert solver.decide(board(fixed, failure=29))['index'] == 50


@pytest.mark.parametrize('hp,forced,expected', [(74, None, 2), (90, None, 1), (74, 1, 1)])
def test_meal_uses_bound_engine_with_explicit_precedence(host, monkeypatch, hp, forced, expected):
    event = host.events
    sid = '501068516'
    actor = event.Events()
    actor.plan = host.compile(event_choices={sid: forced} if forced else {})
    actor.state = dict(turn=16, mood=5, hp=hp)
    actor.assets = host.data
    actor.policy = host.Policy(host.data, actor.plan)
    actor.tap, actor.log = Mock(), Mock()
    page = SimpleNamespace(labels=[('普通吃饭', 200, 250)], im=None, has=lambda text, *args: text == '选项效果')
    monkeypatch.setattr(event, 'lookup', lambda *a: dict(story_id=sid, name='普通吃饭'))
    monkeypatch.setattr(event, 'button_points', lambda *a: [(310, 710), (310, 830)])
    monkeypatch.setattr(event, 'local_effects', lambda *a: ['体力+10 技能点+5', '体力+30 技能点+10 可能长胖'])
    monkeypatch.setattr(event, 'vitality', lambda *a: (hp, 118, None))
    assert actor.handle_options(page)
    receipt = actor.log.event.call_args.kwargs
    assert receipt['chosen'] == expected and actor.tap.call_count == 1
    if forced:
        assert receipt['source'] == '方案指定' and 'meal' not in receipt
    else:
        assert receipt['source'].startswith('N1 吃饭') and receipt['meal']['choice'] == expected
