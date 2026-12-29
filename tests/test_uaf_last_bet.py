"""UAF parent final free day. All pages and receipts below are local fixtures."""
from copy import deepcopy
import json
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / 'pacer/backend'
KEY = 'uaf_parent_last_bet'
UE, COLOR = 'ue', 'ue_or_color'
COLORS = ('blue', 'red', 'yellow', 'blue', 'red')
WINS = [15] * 5


@pytest.fixture(scope='module')
def host(tmp_path_factory):
    with backend_imports(PACER):
        from core.uaf_cn import assets, final_ue, plan, policy, training
        folder = tmp_path_factory.mktemp('last')
        ref, db = folder / 'cn_uaf_end', folder / 'uaf'
        ref.mkdir()
        db.mkdir()
        for filename in ('training.json', 'cardDB.json'):
            copyfile(assets.DATA / filename, db / filename)
        for name, rows in (
            ('roster', [dict(card_id=103202, name='测试', outfit='默认', stat_bonus=[8, 0, 8, 0, 14])]),
            ('goals', [dict(card_id=103202, goals=[dict(type='debut', turn=11)])]),
            ('supports', []),
        ):
            (ref / (name + '.json')).write_text(json.dumps(dict(entries=rows)), encoding='utf-8')

        def compile_plan(**options):
            req = dict(schema='maauma.uaf.request.v1', character_id='103202', mode='parent',
                       strategy_id='uaf.n1p0.gauge_ue', max_risk=28, finish='list',
                       spend_down=True, skill_list=dict(id='sample', name='测试', skill_ids=['1001']))
            req.update(options)
            p = json.loads(json.dumps(plan.compile_request(req, reference=ref)))
            p['deck'] = [dict(card_id=i, limit_break=4) for i in (30028, 30016, 30154, 30005, 30141, 30188)]
            return p

        yield SimpleNamespace(plan=compile_plan, use=lambda p: policy.Policy(db, p),
                              make=policy.assemble_board, bet=final_ue, Training=training.Training,
                              Hold=plan.Hold)


def fixture(host, *, mode=COLOR, turn=76, risk=35, consults=0, state=None, slot=1,
            pts=200, grid=None, gain=20, change=None):
    p = host.plan(**{KEY: mode, **(change or {})})
    st = dict(turn=turn, wins=WINS, **(state or {}))
    hud = dict(turn=turn, vital=18, max_vital=110, mood=3, heat_remaining=[0]*3,
               stats=[1440, 1070, 1170, 730, 1200, pts], consultation_remaining=consults)
    tabs = []
    for i, color in enumerate(COLORS):
        if i == slot or slot is None:
            tabs.append(dict(slot=i, selected=True, color=color, cards=[], risk=risk, stats=hud['stats'],
                             gain=[gain if j == i else 0 for j in range(5)]+[8], level_gain=5, consults=consults))
        else:
            tabs.append(dict(slot=i, color=color, cards=[], restricted=True, level_gain=None, risk=None, gain=None))
    grid = grid or [[82]*5, [78, 77, 78, 78, 78], [64]*5]
    board = host.make(p, st, hud, tabs, grid)
    before = deepcopy(board)
    d = host.use(p).decide(board, WINS)
    assert board == before
    return p, st, dict(board=board, tabs=tabs, decision=d)


def test_omitted_and_off_preserve_existing_plan_and_snapshot(host):
    plain = host.plan()
    off = host.plan(**{KEY: 'off'})
    assert plain == off and KEY not in off
    assert host.use(plain).snapshot() == host.use(off).snapshot()
    for mode in (UE, COLOR):
        p = host.plan(**{KEY: mode})
        assert p == dict(plain, **{KEY: mode})
        assert host.use(p).snapshot()[KEY] == mode
        with pytest.raises(host.Hold):
            host.plan(mode='regular', strategy_id='uaf.n1l.reserve', **{KEY: mode})
    for invalid in ('all', 'UE', None, 1, False, [], {}):
        with pytest.raises(host.Hold):
            host.plan(**{KEY: invalid})


@pytest.mark.parametrize('sid', ['uaf.n1p0.gauge_ue', 'uaf.r65.gauge_ue', 'uaf.r3.gauge_ue', 'uaf.w2.parent'])
def test_forced_rest_can_gain_exact_second_color_without_changing_base_strategy(host, sid):
    p, state, entry = fixture(host, risk=50, change=dict(strategy_id=sid))
    d = entry['decision']
    assert d['strategy_id'] == sid and d['raw_index'] == 50 and d['raw_action'] == 'rest'
    assert d['index'] == 1 and d['risk_limit'] == 50 and d['regular_limit'] == 28
    assert d['final_bet_reason'] == 'second_color'
    assert host.bet.execution_limit(p, state['turn'], entry) == 50
    assert not any(entry['board']['legal_controls']['train'])
    assert host.use(p).max_risk == 28


@pytest.mark.parametrize('kw', [
    dict(mode='off'), dict(mode=UE), dict(risk=51), dict(turn=74), dict(risk=28),
    dict(state={'outings': 1}), dict(state={'mid_pending': {'turn': 76}}),
    dict(state={'mid_ledger': {'run_session_id': 'other'}}),
    dict(grid=[[75]*5, [79]*5, [79]*5]), dict(grid=[[80]*5, [80]*5, [79]*5]),
    dict(grid=[[80]*5, [77]*5, [64]*5]),
])
def test_no_exception(host, kw):
    _, _, entry = fixture(host, **kw)
    d = entry['decision']
    assert not d.get('final_bet') and d['index'] == d['raw_index']
    if kw.get('state', {}).get('outings'):
        assert d['index'] == 51


def test_ue_crossing_and_protection(host):
    p, _, entry = fixture(host, mode=UE, slot=0, pts=3560, gain=70)
    d = entry['decision']
    assert d.get('final_bet_reason') == 'ue', d.get('last_bet_review')
    row = d['last_bet_review']['candidate']
    assert row['ordinary'] < 28800 <= row['success'] and row['ue_gain'] > 0 and row['score_gain'] > 0
    for pts in (200, 6000):
        _, _, alternative = fixture(host, mode=UE, slot=0, pts=pts, gain=70)
        assert alternative['decision']['index'] == 50
    assert host.bet.reason(dict(row, protect_ue=True, second_color=True), COLOR) is None
    assert host.bet.reason(dict(row, second_color=True), COLOR) == 'ue_and_color'
    assert host.bet.reason(dict(row, second_color=True), UE) == 'ue'


def runner(host, p, state, current):
    r = host.Training()
    r.state, r.plan, r.log = state, p, Mock()
    r.mark_action, r.tap, r.rest_or_out, r.page, r.save = Mock(), Mock(), Mock(), Mock(), Mock()
    r.wait_preview = Mock(return_value=(None, current))
    r.conversion = Mock(return_value=current)
    return r


def test_execution_recheck_and_stale_input(host):
    p, st, entry = fixture(host)
    tab = entry['tabs'][1]
    for patch, expected in [({}, 'execute-'), ({'level_gain': 0}, 'leave-train'), ({'risk': 51}, None)]:
        r = runner(host, p, st, dict(tab, **patch))
        if expected is None:
            with pytest.raises(host.Hold):
                r.execute_choice(entry, tab)
            r.tap.assert_not_called()
            continue
        r.execute_choice(entry, tab)
        r.tap.assert_called_once()
        assert r.tap.call_args.args[0].startswith(expected)
        if expected == 'leave-train':
            r.rest_or_out.assert_called_once()
            r.mark_action.assert_not_called()
    for invalid in (dict(p, **{KEY: 'off'}), dict(p, mode='regular'), dict(p, max_risk=10)):
        r = runner(host, invalid, st, tab)
        with pytest.raises(host.Hold):
            r.execute_choice(entry, tab)
        r.tap.assert_not_called()
    with pytest.raises(ValueError):
        host.bet.execution_limit(p, 75, entry)


def test_receipt_must_belong_to_confirmed_turn(host, tmp_path):
    f = tmp_path / 'm/t24/worker/worker_report.json'
    f.parent.mkdir(parents=True)
    st = dict(mid_ledger=dict(run_session_id=tmp_path.name, checked_dates=['2-01-first']))
    data = dict(run_session_id='t24', purpose='support_startup', ok=True, stage='complete',
                turn_index=24, before=dict(current_skill_points=700), remaining_skill_points=450,
                returned=True, selected_action_ids=['test'], learning_result=dict(ok=True))
    f.write_text(json.dumps(data), encoding='utf8')
    assert host.bet.spent_before(tmp_path, st) == 250
    f.write_text(json.dumps(dict(data, returned=False)), encoding='utf8')
    assert host.bet.spent_before(tmp_path, st) is None
    f.write_text(json.dumps(data), encoding='utf8')
    st['mid_ledger']['checked_dates'] = ['2-01-second']
    assert host.bet.spent_before(tmp_path, st) is None


def test_linked_slot_and_observed_color_gate(host):
    _, _, entry = fixture(host)
    d = entry['decision']
    # Stamina +5 and linked wisdom +6 at 389. The latter still contributes
    # even though the wisdom tab itself cannot be selected.
    assert d['option']['disc'] == [0, 5, 0, 0, 6]
    assert d['last_bet_review']['candidate']['colors'][1] == 400
    assert {i % 5 for i in d['forecast_options']} == {1}
    tab = entry['tabs'][1]
    assert host.bet.recheck(entry['board'], d, tab)
    for changes in (dict(level_gain=4), dict(level_gain=None), dict(color='yellow'), dict(gain=[None]*6)):
        assert not host.bet.recheck(entry['board'], d, dict(tab, **changes))
    # The linked +6 alone can also suffice if the visible row gains nothing.
    _, _, enough = fixture(host, grid=[[82]*5, [79]*5, [64]*5])
    assert host.bet.recheck(enough['board'], enough['decision'], dict(tab, level_gain=0))


def test_consult_cannot_repeat_and_undershooting_returns_to_rest(host):
    grid = [[82]*5, [76]*5, [64]*5]
    p, st, entry = fixture(host, grid=grid, consults=1)
    d = entry['decision']
    assert d.get('final_bet') and d['option']['cost'] == 1 and d['index'] % 5 == 1
    assert d['option']['color'] == 1 and sum(d['option']['disc']) == 23
    tab = entry['tabs'][1]
    for read_gain, expected in ((5, 'execute-stamina'), (1, 'leave-train')):
        r = runner(host, p, st, dict(tab, level_gain=read_gain, consults=0))
        r.execute_choice(entry, tab)
        r.conversion.assert_called_once()
        assert r.tap.call_count == 1 and r.tap.call_args.args[0] == expected
        assert r.rest_or_out.called == (read_gain == 1)
    for state in (dict(converted_turn=76), dict(conversion={'turn': 76})):
        _, _, disabled = fixture(host, grid=grid, consults=1, state=state)
        assert disabled['decision']['index'] == 50
        r = runner(host, p, dict(st, **state), tab)
        with pytest.raises(host.Hold):
            r.execute_choice(entry, tab)
        r.conversion.assert_not_called()


def test_already_ue_protection_even_if_second_color_possible(host):
    _, _, initial = fixture(host)
    remaining = host.bet.GOAL - initial['decision']['last_bet_review']['ordinary']
    _, _, protected = fixture(host, pts=200 + (remaining*100 + 196)//197)
    d = protected['decision']
    assert host.bet.GOAL <= d['last_bet_review']['ordinary'] <= host.bet.GOAL + 2
    assert d['last_bet_review']['reason'] == 'protect_ue' and d['index'] == 50
    _, _, safe = fixture(host, pts=6000)
    assert safe['decision']['final_bet_reason'] == 'second_color'


def test_date_boundaries_and_incomplete_estimates(host):
    p, state, entry = fixture(host)
    d = entry['decision']
    board = entry['board']
    assert host.bet.extra_slots(dict(board, scheduled=[76]), 28) is None
    assert host.bet.extra_slots(dict(board, goal_turns=[76]), 28) is None
    unknown = dict(board, estimated_fields={'trainings[1].gains[3]': '未读清'})
    assert host.bet.extra_slots(unknown, 28) is None
    assert host.use(p).decide(board, WINS[:4])['index'] == 50
    for altered in (dict(d, raw_index=2), dict(d, strategy_id='other'), dict(d, risk_limit=60)):
        with pytest.raises(ValueError):
            host.bet.execution_limit(p, state['turn'], dict(entry, decision=altered))
