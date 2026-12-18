"""Offline public-worker re-entry using the native paid-round fixture."""
import json
from pathlib import Path

import pytest

from test_champions_round_retention import case


@pytest.fixture
def ticket_entry():
    return True


def retry(c, *, rounds=1, restart=False):
    runner = type(c.runner)(c.device, lambda _: None, c.clock, max_rounds=rounds,
                            allow_jewels=True, allow_final_jewels=True)
    return runner.run(resume_from=c.root, restart_task=restart)


def saved(c):
    return [(c.root / name).read_bytes() for name in ('active.json', 'context.json')]


@pytest.mark.parametrize('damage', ['entry_image', 'entry_status', 'claim_without_receipt', 'missing_receipt'])
def test_unsafe_resume_keeps_owner_and_never_touches_the_game(case, monkeypatch, damage):
    c = case
    receipts = {json.loads(p.read_bytes())['action_id']: p for p in c.directory.glob('*-receipt.json')}
    admission = json.loads(receipts['confirm_entry'].read_bytes())
    if damage == 'entry_image':
        Path(admission['observation']['screenshot_path']).unlink()
    elif damage == 'entry_status':
        admission['action_outcome'] = {'execution_status': 'uncertain'}
        receipts['confirm_entry'].write_text(json.dumps(admission), encoding='utf8')
    elif damage == 'claim_without_receipt':
        (c.directory / 'claim_round-submitted.json').write_text(json.dumps(
            dict(action_id='claim_round', event=c.device.event, source_frame_sha256='e' * 64)), encoding='utf8')
    else:
        receipts['launch_match_1'].unlink()
    before = saved(c)
    monkeypatch.setattr(c.device, 'capture', lambda **_: pytest.fail('resume did not own the round'))
    result = retry(c)
    assert result['reason'] == 'champions_race_resume_evidence_invalid'
    assert result['pending'] and not result['ok'] and result['resumed_pending_round']
    assert saved(c) == before and c.actions.count('confirm_entry') == 1


@pytest.mark.parametrize('reason', ['settled', 'wrong_round_budget', 'phase_changed'])
def test_reentry_never_starts_another_round(case, monkeypatch, reason):
    c = case
    if reason == 'settled':
        c.runner.book.update(started=False, active_round=None, pending_matches=0, stage='round_complete')
        c.runner._persist()
    monkeypatch.setattr(c.device, 'capture', lambda **_: dict(page='champions_hub', event_phase=2,
                        endpoint=c.device.endpoint, actions={'open_entry': {}}))
    monkeypatch.setattr(c.device, 'step', lambda *_: pytest.fail('no transition to a new entry'))
    result = retry(c, rounds=4 if reason == 'wrong_round_budget' else 1)
    assert result['pending'] and not result['ok']
    assert result['reason'] == ('champions_race_phase_changed' if reason == 'phase_changed'
                                else 'champions_pending_round_unverified')
    assert c.actions.count('confirm_entry') == 1


@pytest.mark.parametrize('rounds,reconnect', [(1, False), (4, False), (4, True)])
def test_old_victory_uses_bound_receipts_and_finishes_only_the_paid_round(case, monkeypatch, rounds, reconnect):
    c = case
    c.runner.max_rounds = rounds
    c.runner._persist()
    for before, after in c.pairs:
        before.unlink()
        after.unlink()
    if reconnect:
        with monkeypatch.context() as mp:
            mp.setattr(c.device, 'capture', lambda **_: dict(page='connection_conflict', endpoint=c.device.endpoint))
            first = retry(c, rounds=rounds)
            assert first['pending'] and first['reason'] == 'account_connection_conflict'
            assert c.actions.count('confirm_entry') == 1
    native = c.device.step
    # The interrupted result still uses the actual preflight, fresh observation
    # and single-submit marker. Replay the remaining board and reward pages.
    def step(action, stop, expected):
        if action == 'dismiss_match_outcome_1':
            return native(action, stop, expected)
        c.actions.append(action)
        state = dict(endpoint=c.device.endpoint, event_phase=1)
        if action == 'continue_match_result_1' or action.startswith('launch_match_'):
            n = int(action[-1])
            state.update(page='champions_board', table_verified=True, completed_matches=n,
                         next_match=n+1, actions={'claim_round' if n == 5 else 'launch_match': {}})
        elif action == 'claim_round':
            (c.directory / 'claim_round-submitted.json').write_text(json.dumps(
                dict(action_id=action, event=c.device.event)), encoding='utf8')
            state.update(page='champions_hub', actions={'open_entry': {}, 'return_home': {}})
        elif action == 'return_home':
            state.update(page='home', actions={})
        else:
            pytest.fail('unexpected request: ' + action)
        return dict(observation=state)

    monkeypatch.setattr(c.device, 'step', step)
    result = retry(c, rounds=rounds, restart=reconnect)
    assert result['reason'] == 'champions_pending_round_home_verified', result
    assert result['ok'] and not result['pending'] and result['resumed_pending_round']
    assert result['completed_rounds'] == 1 and result['completed_matches'] == 5
    assert result['requested_rounds'] == rounds and result['complete'] == (rounds == 1)
    assert result['resources_used'] == {'free': 0, 'tickets': 1, 'jewels': 0}
    assert c.actions.count('confirm_entry') == c.actions.count('dismiss_match_outcome') == 1
    assert c.actions[-2:] == ['claim_round', 'return_home']
    assert not (c.root / 'active.json').exists()
