"""N1 can price observed previews without inferring a deck during a direct takeover."""
from copy import deepcopy
import json
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'
STRATEGIES = {'regular': 'uaf.n1l.reserve', 'parent': 'uaf.n1p0.gauge_ue'}
DECK = [dict(card_id=k, limit_break=4) for k in (30028, 30016, 30154, 30005, 30141, 30188)]


@pytest.fixture(scope='module')
def host(tmp_path_factory):
    with backend_imports(PACER):
        from core.uaf_cn import assets, plan, policy
        root = tmp_path_factory.mktemp('n1-takeover')
        db, ref = root / 'uaf', root / 'cn_uaf_end'
        db.mkdir()
        ref.mkdir()
        for name in ('training.json', 'cardDB.json'):
            copyfile(assets.DATA / name, db / name)
        for name, rows in (
            ('roster', [dict(card_id=106802, name='测试', outfit='默认', stat_bonus=[10, 0, 10, 0, 10])]),
            ('goals', [dict(card_id=106802, goals=[dict(type='debut', turn=11)])]),
            ('supports', []),
        ):
            (ref / f'{name}.json').write_text(json.dumps(dict(entries=rows)), encoding='utf8')

        def make(mode, *, turn=1, observed=True, deck=None, only=None, risk=0, grid=None, consults=3, **options):
            request = dict(schema='maauma.uaf.request.v1', mode=mode, character_id='106802',
                           strategy_id=STRATEGIES[mode], max_risk=10, **options)
            compiled = plan.compile_request(request, reference=ref)
            compiled['deck'] = [] if deck is None else deepcopy(deck)
            hud = dict(turn=turn, vital=100, max_vital=100, mood=3, stats=[133, 183, 200, 103, 118, 120],
                       heat_remaining=[0]*3, consultation_remaining=consults)
            tabs = []
            for i, color in enumerate(['blue']*4 + ['yellow']):
                if only is not None and i != only:
                    tabs.append(dict(slot=i, color=color, restricted=True, cards=[]))
                    continue
                gain = [12 if j == i else 0 for j in range(5)] + [4]
                if i == 4:
                    gain = [None if turn == 1 else 4, 0, 0, 0, 11, 5]
                tabs.append(dict(slot=i, color=color, risk=risk, cards=[], gain=gain, stats=hud['stats'],
                                 level_gain=[4, 5, 4, 6, 3][i], consults=consults))
            state = {'observed_only': observed}
            board = policy.assemble_board(compiled, state, hud, tabs, grid or [[1]*5 for _ in range(3)])
            return policy.Policy(db, compiled), board

        yield make


@pytest.mark.parametrize('mode', STRATEGIES)
@pytest.mark.parametrize('turn', [1, 76])
def test_unknown_slots_are_inert_and_never_persisted(host, mode, turn):
    driver, board = host(mode, turn=turn)
    menu = driver.current_menu(board, ())
    before = deepcopy((board, menu, driver.snapshot()))
    with patch.object(driver, 'current_menu', return_value=menu), \
            patch.object(driver.engine, 'decide', wraps=driver.engine.decide) as score:
        decision = driver.decide(board)
    assert (board, menu, driver.snapshot()) == before
    assert board['cards'] == menu['people'] == [] and menu['friend'] is None
    assert decision['support_types'] == decision['link_flags'] == [] and decision['friend_link'] is None
    assert decision['strategy_id'] == STRATEGIES[mode] and decision['sha256'] == driver.snapshot()['sha256']
    assert decision['index'] in decision['legal'] and 51 not in decision['legal']
    scoring, = score.call_args.args
    assert dict(scoring, people=[]) == menu
    assert len(scoring['people']) == 6 and all(p['kind']=='unknown' and p['typ'] is None for p in scoring['people'])
    packed = driver.engine.public.pack(scoring, 10, mode == 'parent')
    assert packed[156:222] == ([5, 0, -1] + [0]*8)*6
    # Both encoders ignore every non-support slot, including its secondary fields.
    probe = packed[:]
    for i in range(156, 222, 11):
        probe[i+1:i+11] = [90, 0, 1, 1] + [10]*6
    encode = driver.engine.features.encode
    assert encode(probe) == encode(packed)
    probe[156] = 0
    assert encode(probe) != encode(packed)


@pytest.mark.parametrize('mode', STRATEGIES)
def test_known_deck_and_friend_match_original_engine(host, mode):
    driver, board = host(mode, deck=DECK)
    menu = driver.current_menu(board, ())
    assert len(menu['people']) == 6 and menu['friend'] is not None
    previous = driver.engine.decide(deepcopy(menu), role=driver.purpose, risk_limit=10,
                                    variant=driver.variant, dynamic_risk=driver.dynamic_risk)
    decision = driver.decide(board)
    assert decision['scores'] == previous and decision['index'] == previous['pick']
    assert decision['support_types'] == [p['typ'] for p in menu['people']]
    assert decision['friend_link'] == next(p['link'] for p in menu['people'] if p['kind']=='ryoka')


@pytest.mark.parametrize('mode', STRATEGIES)
def test_only_unavailable_deck_in_observed_mode_is_supported(host, mode):
    for observed, deck in ((False, []), (True, DECK[:5])):
        driver, board = host(mode, observed=observed, deck=deck)
        with pytest.raises(ValueError, match='six support descriptions required'):
            driver.decide(board)
    driver, board = host(mode)
    menu = driver.current_menu(board, ())
    menu['people'] = [{}]
    with patch.object(driver, 'current_menu', return_value=menu), \
            pytest.raises(ValueError, match='six support descriptions required'):
        driver.decide(board)


@pytest.mark.parametrize('mode', STRATEGIES)
def test_unknown_deck_still_obeys_risk_and_restrictions(host, mode):
    driver, board = host(mode, only=4, risk=10)
    d = driver.decide(board)
    assert {i % 5 for i in d['legal'] if i < 50} == {4}
    assert 50 in d['legal'] and d['index'] in d['legal']
    for turn in (1, 76):
        driver, board = host(mode, turn=turn, only=4, risk=11)
        d = driver.decide(board)
        assert d['legal'] == [50] and d['index'] == 50 and not d.get('final_bet')


@pytest.mark.parametrize('mode,risk,expected', [
    ('off', 50, 50), ('ue', 50, 50), ('ue_or_color', 50, 4), ('ue_or_color', 51, 50),
])
def test_parent_without_deck_does_not_change_last_day_permission(host, mode, risk, expected):
    driver, board = host('parent', turn=76, only=4, risk=risk, consults=0, uaf_parent_last_bet=mode,
                         grid=[[82]*5, [65]*5, [80, 80, 80, 80, 77]])
    before = deepcopy(board)
    decision = driver.decide(board, [15]*5)
    assert board == before and driver.max_risk == 10
    assert decision['raw_index'] == 50 and decision['index'] == expected
    assert decision.get('final_bet_reason') == ('second_color' if expected == 4 else None)
    assert decision['support_types'] == [] and decision['friend_link'] is None
