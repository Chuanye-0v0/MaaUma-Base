"""Read-only tests for the T8 outing return / T9 countdown repaint."""

from copy import deepcopy
from test_larc_outing_connecting_wait import (
    _FakeAdb, _FakeReader, _FakeGate, _FakeSafety, _verified_source,
    MeiOutingRoute, MeiOutingSession, RouteTransitionSession, REQUIRED_EXECUTION_TOKEN,
)


def run_inspection(tmp_path, turns, *, acknowledged=True):
    session_path = tmp_path / 'session' / 'larc_friend_outing.json'
    route_path = tmp_path / 'session' / 'route.json'
    run_id = 'outing_replay'
    prev = _verified_source(tmp_path / 'turn8.png', run_id, 8)
    expected = dict(current_stats=dict(speed=297, stamina=100, power=244, guts=181, wisdom=114, skill_pt=243),
                    remaining_turns=4, target_text='参加初级新人战', vitality=100, mood='excellent',
                    period=dict(pre_debut=True, stage='junior', year_index=1))
    session = MeiOutingSession(run_id)
    session.data.update(unlocked=True, completed=0, source=prev, unlock_source=prev)
    session.reserve(1, prev, menu_snapshot=dict(expected, vitality=51))
    if acknowledged:
        session.record_tap(True)
    session.save(session_path)
    route = RouteTransitionSession.new(run_id)
    route.observe('main_menu', source_sha256=prev['sha256'])
    route.save(route_path)
    reads = iter(turns)

    def read_menu(*args, **kwargs):
        state = deepcopy(expected)
        state.update(remaining_turns=next(reads), scenario_state={
            'larc_period': dict(status='verified', value=state.pop('period')),
            'mood': state.pop('mood')})
        return dict(valid_for_training=True, state_context=state)

    adb = _FakeAdb()
    waits = []
    router = MeiOutingRoute(adb=adb, reader=_FakeReader(), safety=_FakeSafety(), gate=_FakeGate(),
                            sleep_fn=waits.append, menu_reader=read_menu)
    report = router.run(run_id=run_id, turn=9, session_path=session_path, transition_path=route_path,
                        output_dir=tmp_path / 'inspection', mode='live', execute_training_confirm=True,
                        confirm_token=REQUIRED_EXECUTION_TOKEN, max_turns=1, expected_menu=expected)
    assert not adb.taps and not report['turn_consumed']
    return report, waits, MeiOutingSession.load(session_path, run_id).data


def test_confirmed_outing_only_resolves_once_after_countdown_changes(tmp_path):
    report, waits, ledger = run_inspection(tmp_path, [3, 3])
    assert report['is_valid'] and report['optional_outing_replan'], report.get('error')
    assert report['returned_main_menu_identity']['remaining_turns'] == 3
    assert waits == [1.0]
    assert ledger['completed'] == 1 and ledger['pending'] is None and len(ledger['receipts']) == 1


def test_unchanged_unverified_countdown_stops_after_two_reads(tmp_path):
    report, waits, ledger = run_inspection(tmp_path, [None, None, None])
    assert waits == [1.0, 1.0]
    assert not report['is_valid'] and report['reason'] == 'mei_outing_main_menu_changed'
    assert ledger['pending']['stage'] == 1 and len(ledger['receipts']) == 1


def test_unknown_input_never_becomes_a_confirmed_outing(tmp_path):
    report, waits, ledger = run_inspection(tmp_path, [3], acknowledged=False)
    assert not waits and not report['is_valid']
    assert not ledger['receipts'] and ledger['pending']['tap_performed'] is None
