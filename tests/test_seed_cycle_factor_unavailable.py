"""Public synthetic regression: verified harvest, optional missing factor data."""
import importlib.util
import json
from pathlib import Path
import sys
import threading

import pytest


BASE = Path(__file__).resolve().parents[1] / 'backend'
ENDPOINT = '127.0.0.1:5555'


@pytest.fixture
def backend(monkeypatch):
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.syspath_prepend(str(BASE))
    try:
        path = BASE / 'desktop/umaa_seed_cycle.py'
        spec = importlib.util.spec_from_file_location('desktop.umaa_seed_cycle', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        assert Path(mod.__file__).resolve() == path.resolve()
        yield mod
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def plant():
    return dict(ok=True, reason='started_home_verified', last_observation={'page':'home','endpoint':ENDPOINT}, current_account_only=True)


def harvest(factors=None, **overrides):
    unreadable = dict(done=True, limit_reason='factor_list_not_fully_recognized', rolls=0, tp_spent=0, jewel_spent=0, history=[], unrecognized_factor_evidence={'frame_sha256':'f'*64})
    if factors is not None:
        unreadable.update(factors)
    result = dict(ok=True, reason='harvest_home_verified', last_observation={'page':'home','endpoint':ENDPOINT}, current_account_only=True, factor_selection=unreadable)
    result.update(overrides)
    return result


def run_cycle(backend, root, responses, *, count=2, learn=False, targets=None, rerolls=0):
    engine = object.__new__(backend.SeedCycle)
    engine.root, engine.endpoint = root, ENDPOINT
    engine.clock, engine.sleeper = lambda: 0, lambda _: None
    engine._notify_factor_hit = lambda *_: None
    actions = []

    def attempt(state, directory, task, options, source, prior, emit, stop):
        expected, response = responses[len(actions)]
        assert task == expected
        actions.append(task)
        return response

    engine._attempt = attempt
    settings = backend.settings({'max_cycles':count, 'integrated':True, 'targets':targets or []}, {'factors':[{'key':'blue:test'}]})
    config = {'cycle':settings, 'plant':{}, 'harvest':{'learn_skills':learn, 'preset':{'rerolls':rerolls}}}
    result = engine._run(config, lambda _: None, threading.Event())
    state = json.loads((Path(result['output_dir'])/'state.json').read_text())
    return result, state, actions


def test_no_learning_no_goals_no_rerolls_counts_verified_harvest(backend, tmp_path):
    result, state, actions = run_cycle(backend, tmp_path, [('plant',plant()),('harvest',harvest()),('plant',plant()),('harvest',harvest())])
    assert result['ok'] is True and result['reason'] == 'max_cycles_reached'
    assert result['completed_cycles'] == 2 and actions == ['plant','harvest','plant','harvest']
    assert state['completed_cycles'] == 2 and state['target_met'] is False
    assert [row['number'] for row in state['history']] == [1,2]
    assert all(row['factor_data_unavailable'] is True and row['factor_data_reason'] == 'factor_list_not_fully_recognized' and row['factors'] == {} and row['target_met'] is False for row in state['history'])


@pytest.mark.parametrize('options', [{'learn':True}, {'learn':None}, {'targets':[{'key':'blue:test','min_stars':3}]}, {'rerolls':1}, {'rerolls':False}])
def test_settings_other_than_explicit_no_learn_no_goals_no_rerolls_still_pause(backend, tmp_path, options):
    result, state, actions = run_cycle(backend, tmp_path, [('plant',plant()),('harvest',harvest())], **options)
    assert result['ok'] is False and result['reason'] == 'seed_factor_result_incomplete'
    assert state['completed_cycles'] == 0 and state['history'] == [] and actions == ['plant','harvest']


@pytest.mark.parametrize('factors', [{'done':False}, {'pending':{'resource':'free','amount':0}}, {'await_selection':True}, {'needs_comparison':True}, {'confirmation_submitted':True}, {'rolls':1}, {'tp_spent':1}, {'jewel_spent':1}, {'limit_reason':'configured_reroll_limit'}])
def test_unsettled_factor_or_other_reason_does_not_count(backend, tmp_path, factors):
    result, state, actions = run_cycle(backend, tmp_path, [('plant',plant()),('harvest',harvest(factors))])
    assert result['ok'] is False and result['reason'] == 'seed_factor_result_incomplete'
    assert state['completed_cycles'] == 0 and state['history'] == [] and actions == ['plant','harvest']


@pytest.mark.parametrize('overrides', [{'ok':False}, {'pending':True}, {'dry_run':True}, {'skipped':True}, {'account_paused':True}, {'account_conflict':True}, {'current_account_only':False}, {'action_outcome':{'execution_status':'uncertain'}}, {'last_observation':{'page':'home','endpoint':'127.0.0.1:5557'}}])
def test_non_verified_harvest_or_account_conflict_never_counts(backend, tmp_path, overrides):
    result, state, actions = run_cycle(backend, tmp_path, [('plant',plant()),('harvest',harvest(**overrides))])
    assert result['ok'] is False
    assert state['completed_cycles'] == 0 and state['history'] == [] and actions == ['plant','harvest']


def test_known_factors_keep_original_history_and_target_rule(backend, tmp_path):
    data = {'rows':[{'key':'blue:test','stars':3}], 'frame_sha256':'f'*64, 'score':3}
    known = harvest({'retained':data,'limit_reason':'target_factors_met'})
    engine_result, state, actions = run_cycle(backend, tmp_path, [('plant',plant()),('harvest',known)], targets=[{'key':'blue:test','min_stars':3}])
    assert engine_result['ok'] is True and engine_result['reason'] == 'target_factors_met'
    assert state['history'][0]['factors'] == data and state['history'][0]['target_met'] is True
    assert 'factor_data_unavailable' not in state['history'][0] and actions == ['plant','harvest']
