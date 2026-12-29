"""Offline UAF training availability checks with the shipped policies and forecasts."""
from copy import deepcopy
import json
from pathlib import Path
from shutil import copyfile

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'
REGULAR = ('uaf.w2.regular', 'uaf.r3.reserve', 'uaf.r3.vote', 'uaf.r5.reserve')
PARENT = ('uaf.w2.parent', 'uaf.r3.gauge_ue', 'uaf.r3.gauge_safe', 'uaf.r3.gauge',
          'uaf.r5.gauge_ue', 'uaf.r5.gauge_ue_1link', 'uaf.r6.gauge_ue',
          'uaf.r61.gauge_ue', 'uaf.r65.gauge_ue', 'uaf.n1p0.gauge_ue')
COLORS = ('blue', 'red', 'yellow', 'blue', 'red')
GRID = [[10 + 10 * c + j for j in range(5)] for c in range(3)]


@pytest.fixture(scope='module')
def host(tmp_path_factory):
    with backend_imports(PACER):
        from core.uaf_cn import assets, policy
        from core.uaf_cn.plan import compile_request

        root = tmp_path_factory.mktemp('restricted')
        data, ref = root / 'uaf', root / 'cn_uaf_end'
        data.mkdir()
        ref.mkdir()
        for name in ('training.json', 'cardDB.json'):
            copyfile(assets.DATA / name, data / name)
        for name, rows in (
            ('roster', [dict(card_id=103202, name='测试', outfit='默认', stat_bonus=[8, 0, 8, 0, 14])]),
            ('goals', [dict(card_id=103202, goals=[dict(type='debut', turn=11)])]),
            ('supports', []),
        ):
            (ref / f'{name}.json').write_text(json.dumps(dict(entries=rows)), encoding='utf-8')

        def load(sid):
            plan = compile_request(dict(schema='maauma.uaf.request.v1', character_id='103202',
                                        mode='regular' if sid in REGULAR else 'parent',
                                        strategy_id=sid, support_deck=3, max_risk=28), reference=ref)
            plan['deck'] = [dict(card_id=i, limit_break=4) for i in
                            (30028, 30016, 30154, 30005, 30141, 30188)]
            return plan, policy.Policy(data, plan)
        yield load, policy.assemble_board


def observations(available, risk=0):
    hud = dict(turn=15, vital=95, max_vital=100, stats=[120]*5 + [90], mood=3,
               heat_remaining=[0]*3, consultation_remaining=3)
    tabs = []
    for i, color in enumerate(COLORS):
        if i in available:
            tabs.append(dict(slot=i, color=color, cards=[], risk=risk, stats=hud['stats'][:],
                             gain=[12 if j == i else 0 for j in range(5)] + [4],
                             level_gain=5, consults=3))
        else:
            # The restricted tile has a color, but no readable training preview.
            tabs.append(dict(slot=i, color=color, restricted=True, cards=[], risk=None,
                             gain=None, level_gain=None, level=None, consults=None, stat_caps=None))
    return hud, tabs


@pytest.mark.parametrize('sid', REGULAR + PARENT)
def test_only_the_available_training_can_be_selected(host, sid):
    load, assemble = host
    plan, policy = load(sid)
    for slot in range(5):
        hud, tabs = observations([slot])
        before = deepcopy(tabs)
        for state in ({}, {'converted_turn': hud['turn']}):
            board = assemble(plan, state, hud, tabs, GRID)
            decision = policy.decide(board)
            allowed = set(decision['forecast_options'])
            assert {i % 5 for i in allowed} == {slot}
            assert slot in allowed
            assert set(decision['legal']) == allowed | {50}
            assert decision['index'] in decision['legal']
            if state:
                assert allowed == {slot}
            else:
                assert any(i >= 5 for i in allowed)
        assert tabs == before

    hud, tabs = observations([2], risk=29)
    for state, fallback in (({}, 50), ({'outings': 1}, 51)):
        decision = policy.decide(assemble(plan, state, hud, tabs, GRID))
        assert decision['legal'] == [fallback]
        assert decision['index'] == fallback


def test_restriction_retains_links_without_making_up_previews(host):
    load, assemble = host
    plan, policy = load(PARENT[-1])
    hud, tabs = observations([0])
    board = assemble(plan, {'conversion': {'turn': 15}}, hud, tabs, GRID)
    assert board['stats'] == hud['stats'][:5] and board['skill_pt'] == 90
    assert board['consultation_remaining'] == 3 and not board['legal_controls']['consultation']
    assert board['legal_controls']['train'] == [True, False, False, False, False]
    for i, row in enumerate(board['trainings'][1:], 1):
        assert row['restricted'] and row['color'] == COLORS[i]
        assert row['selected_level'] == GRID[('blue', 'red', 'yellow').index(row['color'])][i]
        assert row['failure_rate'] is row['gains'] is row['shining'] is None
        assert row['level_gain'] == 0 and f'trainings[{i}].level_gain' in board['estimated_fields']
    option = policy.current_menu(board, ())['options'][0]
    assert option['links'] == 2 and option['disc'][3] > 0


def test_ordinary_and_incomplete_training_menus(host):
    load, assemble = host
    plan, _ = load(PARENT[-1])
    hud, tabs = observations(range(5), risk=28)
    tabs[0]['gain'][0] = None
    board = assemble(plan, {}, hud, tabs, GRID)
    assert board['legal_controls']['train'] == [True]*5
    assert board['trainings'][0]['gains'][0] == 0 and tabs[0]['gain'][0] is None
    for count in (0, 2, 3, 4):
        with pytest.raises(ValueError, match='训练限制'):
            assemble(plan, {}, *observations(range(count)), GRID)
    for i, field in ((2, 'risk'), (2, 'color'), (0, 'color')):
        hud, tabs = observations([2])
        tabs[i][field] = None
        with pytest.raises(ValueError, match='训练颜色或失败率'):
            assemble(plan, {}, hud, tabs, GRID)
    hud, tabs = observations([2])
    tabs[2]['stats'][0] += 1
    with pytest.raises(ValueError, match='五维'):
        assemble(plan, {}, hud, tabs, GRID)
