"""Public synthetic regression of the current-account seed preparation exit."""
from copy import deepcopy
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
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    try:
        path = BASE / 'desktop/umaa_seed_cycle.py'
        spec = importlib.util.spec_from_file_location('desktop.umaa_seed_cycle', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        yield mod
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf8')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


@pytest.fixture
def owner(backend, tmp_path, monkeypatch):
    monkeypatch.setattr(backend, 'ROOT', tmp_path)
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path / 'locks'))
    directory = tmp_path / 'runs/seed-cycles/5555/123'
    source = directory / 'tasks/456/plant'
    # Four acknowledged navigation operations, then a support-deck OCR failure.
    records = []
    for i, action in enumerate(('open_training', 'continue_scenario', 'continue_trainee', 'continue_inheritance')):
        path = source / f'{i+1}-receipt.json'
        row = dict(action_id=action, performed=True, endpoint=ENDPOINT, status='observed',
                   source_frame_sha256=str(i + 1) * 64, receipt_path=str(path))
        _write(path, row)
        records.append(row)
    prior = dict(ok=False, reason='support_deck_index_unverified', current_account_only=True,
                 start_submitted=False, start_confirmed=False, records=records, device_actions=4,
                 last_observation=dict(page='support_deck', endpoint=ENDPOINT))
    _write(source / 'adapter_result.json', prior)
    _write(source / 'context.json', dict(mode='start', start_submitted=False, start_confirmed=False))
    _write(source / 'recovery/last-action.json', dict(execution_status='not_executed', input_attempts=0))
    state = dict(version=1, endpoint=ENDPOINT, status='paused', reason=prior['reason'],
                 config={'cycle': {'integrated': True}}, completed_cycles=1, tp_spent=30, jewel_spent=2,
                 history=[{'number': 1, 'target_met': False}],
                 current=dict(number=2, phase='plant', attempt=dict(output=str(source), options={})))
    _write(directory / 'state.json', state)
    _write(directory.parent / 'latest.json', dict(directory=str(directory)))
    adb = tmp_path / 'adb.exe'
    adb.write_bytes(b'fake')  # binding checks that a path exists; never executes it
    req = dict(action='abandon_setup', connection=dict(endpoint=ENDPOINT, adb_path=str(adb)))
    observations = []

    def home(endpoint, adb_path, where, stop=None):
        observations.append((endpoint, where))
        return {'page': 'home', 'frame_sha256': 'f' * 64, 'observed_at': 1.0}

    monkeypatch.setattr(backend, '_read_preparation_home', home)
    return directory, source, state, prior, req, observations


def _engine(backend):
    return backend.SeedCycle('', endpoint=ENDPOINT, adb_path='', skill_database=None)


def test_existing_navigation_gate_is_real_and_archive_preserves_receipts(backend, owner):
    directory, source, state, prior, req, observations = owner
    engine = _engine(backend)
    assert backend._public_fresh_start_guard(engine, state, directory) == 'verified_navigation'
    assert not observations
    receipt_bytes = {p: p.read_bytes() for p in source.rglob('*') if p.is_file()}
    result = backend.editor_request(req)['results'][0]
    assert result['abandoned'] and result['reason_code'] == 'seed_previous_setup_abandoned'
    assert observations == [(ENDPOINT, directory)]
    new = _read(directory / 'state.json')
    assert new['status'] == 'ended' and new['reason'] == 'operator_abandon_preparation'
    assert 'attempt' not in new['current']
    assert new['abandoned_preparations'][0]['attempt_output'] == str(source)
    assert new['abandoned_preparations'][0]['number'] == 2
    assert new['abandoned_preparations'][0]['observed']['frame_sha256'] == 'f' * 64
    for key in ('tp_spent', 'jewel_spent', 'completed_cycles', 'history'):
        assert new[key] == state[key]
    assert all(p.read_bytes() == before for p, before in receipt_bytes.items())
    assert not (directory / 'state.json').read_bytes().startswith(b'\xef\xbb\xbf')
    # No special bypass; standard fresh guard now allows the cleared owner.
    assert backend._public_fresh_start_guard(engine, new, directory) is None
    assert backend.editor_request(req)['results'][0]['abandoned']
    assert len(_read(directory / 'state.json')['abandoned_preparations']) == 1
    assert len(observations) == 1


@pytest.mark.parametrize('mutation', ['submitted', 'confirmed', 'prior_tp', 'receipt_uncertain', 'unrecorded_receipt',
                                      'pending_refill', 'account_conflict', 'current_cost', 'harvest_phase', 'wrong_endpoint',
                                      'saved_plan', 'pending_factor', 'unknown_extra'])
def test_abandon_refuses_unconfirmed_or_committed_evidence(backend, owner, mutation):
    directory, source, state, prior, req, observations = owner
    context = _read(source / 'context.json')
    if mutation == 'submitted': context['start_submitted'] = True
    if mutation == 'confirmed': prior['start_confirmed'] = True
    if mutation == 'prior_tp': prior['tp_spent'] = 30
    if mutation == 'receipt_uncertain': _write(source / 'recovery/last-action.json', {'execution_status':'uncertain', 'input_attempts':1})
    if mutation == 'unrecorded_receipt': _write(source / '999-receipt.json', {'action_id':'start_autonomous','performed':True})
    if mutation == 'pending_refill': prior['tp_refill'] = {'pending': True}
    if mutation == 'account_conflict': prior['account_conflict'] = True
    if mutation == 'current_cost': state['current']['plant_cost_accounted'] = True
    if mutation == 'harvest_phase': state['current']['phase'] = 'harvest'
    if mutation == 'wrong_endpoint': state['endpoint'] = '127.0.0.1:5556'
    if mutation == 'saved_plan':
        prior['records'][3]['action_id'] = 'plan_save_races'
        _write(source / '4-receipt.json', prior['records'][3])
    if mutation == 'pending_factor': prior['factor_selection'] = {'pending': True}
    if mutation == 'unknown_extra': _write(source / 'unknown.json', {'device_actions':1})
    _write(source / 'context.json', context)
    _write(source / 'adapter_result.json', prior)
    _write(directory / 'state.json', state)
    before = (directory / 'state.json').read_bytes()
    result = backend.editor_request(req)['results'][0]
    assert not result['abandoned']
    assert (directory / 'state.json').read_bytes() == before
    assert not observations


def test_unknown_or_changed_owner_read_keeps_original(backend, owner, monkeypatch):
    directory, source, state, prior, req, observations = owner
    before = (directory / 'state.json').read_bytes()
    monkeypatch.setattr(backend, '_read_preparation_home', lambda *args, **kwargs: None)
    assert backend.editor_request(req)['results'][0]['reason_code'] == 'seed_abandon_observation_unverified'
    assert (directory / 'state.json').read_bytes() == before

    def changed(*args, **kwargs):
        state['reason'] = 'changed'
        _write(directory / 'state.json', state)
        return {'page': 'home', 'frame_sha256': 'a' * 64}

    monkeypatch.setattr(backend, '_read_preparation_home', changed)
    assert backend.editor_request(req)['results'][0]['reason_code'] == 'seed_abandon_owner_changed'
    assert _read(directory / 'state.json')['current']['attempt'] == state['current']['attempt']


def test_verified_navigation_aggregate_counts_are_not_extra_inputs(backend, owner):
    directory, source, state, prior, req, observations = owner
    context = _read(source / 'context.json')
    context.update(device_actions=4, acknowledged_inputs=4)
    _write(source / 'context.json', context)
    _write(source / 'duplicate-summary.json', dict(records=prior['records'], device_actions=4,
                                                   input_attempts=4, endpoint=ENDPOINT))
    assert backend._public_fresh_start_guard(_engine(backend), state, directory) == 'verified_navigation'
    assert backend.editor_request(req)['results'][0]['abandoned']


@pytest.mark.parametrize('change', ['count_mismatch', 'other_records', 'other_endpoint', 'extra_receipt', 'extra_intent'])
def test_unbound_summary_or_additional_receipt_keeps_guard(backend, owner, change):
    directory, source, state, prior, req, observations = owner
    summary = dict(records=deepcopy(prior['records']), device_actions=4, endpoint=ENDPOINT)
    if change == 'count_mismatch': summary['device_actions'] = 5
    if change == 'other_records': summary['records'][0]['action_id'] = 'another'
    if change == 'other_endpoint': summary['endpoint'] = '127.0.0.1:5556'
    if change == 'extra_receipt': _write(source/'sub/extra-receipt.json', dict(performed=False))
    if change == 'extra_intent': _write(source/'sub/extra-intent.json', {})
    _write(source/'duplicate-summary.json', summary)
    with pytest.raises(RuntimeError, match='seed_new_start_previous_transaction_unverified'):
        backend._public_fresh_start_guard(_engine(backend), state, directory)
    assert not backend.editor_request(req)['results'][0]['abandoned']
    assert not observations


def test_bom_state_is_read_but_abandon_writes_no_bom(backend, owner):
    directory, _, _, _, req, _ = owner
    path = directory / 'state.json'
    path.write_bytes(b'\xef\xbb\xbf' + path.read_bytes())
    assert backend.editor_request(req)['results'][0]['abandoned']
    assert not path.read_bytes().startswith(b'\xef\xbb\xbf')


def test_fresh_start_on_preparation_page_keeps_owner(backend, owner, monkeypatch):
    directory, _, state, _, _, observations = owner
    monkeypatch.setattr(backend, '_read_preparation_home', lambda *args, **kwargs: None)
    engine = backend.SeedCycle(directory.parent.parent, endpoint=ENDPOINT, adb_path='', skill_database=None)
    options = {'cycle': {'resume': False, 'integrated': True}, 'plant': {}, 'harvest': {}}
    result = engine._run(options, lambda event: None, threading.Event())
    assert result['reason'] == 'seed_previous_navigation_home_required'
    assert result['device_actions'] == 0
    assert _read(directory / 'state.json') == state
    assert _read(directory.parent / 'latest.json')['directory'] == str(directory)


@pytest.mark.parametrize('page,active,expected', [('home', None, True), ('home', True, False),
                                                  ('training_status', None, False), ('autonomous_running', True, False),
                                                  ('connection_conflict', None, False), ('support_deck', None, False),
                                                  ('unknown', None, False)])
def test_home_recheck_is_readonly_and_refuses_actual_running_pages(backend, tmp_path, monkeypatch, page, active, expected):
    from core.autonomous_training import live
    actions = []

    class Device:
        def __init__(self, endpoint, adb_path, output): self.endpoint = endpoint
        def connect(self): actions.append('connect')
        def capture(self):
            actions.append('capture')
            return {'page': page, 'endpoint': ENDPOINT, 'frame_sha256': 'a'*64,
                    'autonomous_active': active, 'actions': {'open_training': {}}}
        def close(self): actions.append('close')
        def step(self, *args): raise AssertionError('readonly preflight clicked')

    monkeypatch.setattr(live, 'AutonomousDevice', Device)
    monkeypatch.setattr(backend.time, 'sleep', lambda *_: None)
    result = backend._read_preparation_home(ENDPOINT, '', tmp_path)
    assert bool(result) == expected
    assert actions[0] == 'connect' and actions[-1] == 'close'
    assert all(a in {'connect', 'capture', 'close'} for a in actions)
