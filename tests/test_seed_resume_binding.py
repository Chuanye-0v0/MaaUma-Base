"""Only the selected seed batch may be resumed. Never start a device."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from _backend_isolation import backend_imports


BASE = Path(__file__).resolve().parents[1] / 'backend'
ENDPOINT = '127.0.0.1:15555'
BATCH = '1797130298667780123'


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf8')


def _files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.fixture(scope='module')
def backend():
    with patch.dict(os.environ, UMA_PUBLIC_ENDPOINT=ENDPOINT), backend_imports(BASE):
        from desktop import umaa_seed_cycle
        yield umaa_seed_cycle


@pytest.fixture
def seed(backend, tmp_path, monkeypatch):
    from core import device_occupancy, harvest_presets
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path/'locks'))
    library = {'version': 1, 'skills': [], 'factors': []}
    monkeypatch.setattr(backend, 'catalog', lambda: library)
    monkeypatch.setattr(harvest_presets, 'catalog', lambda: library)
    raw = dict(cycle=dict(max_cycles=1, integrated=True, adopt_existing=False, resume=False),
               plant={}, harvest={})
    original = backend.validate(raw, library)
    original['cycle'].pop('resume')
    state = dict(version=1, endpoint=ENDPOINT, config=original, status='paused', completed_cycles=0,
                 tp_spent=7, jewel_spent=5, history=[], current=dict(number=1, phase='plant'))
    target = dict(endpoint=ENDPOINT, batch_id=BATCH)
    request = deepcopy(original)
    request['cycle']['resume'] = True
    request['resume_target'] = target
    engine = backend.SeedCycle(tmp_path/'runs', endpoint=ENDPOINT, adb_path='', skill_database=None)
    engine._attempt = Mock(return_value=dict(ok=True, reason='started_home_verified',
        last_observation={'page':'home','endpoint':ENDPOINT}, current_account_only=True))
    scope = engine.root / '15555'
    batch = scope / BATCH
    pointer = scope / 'latest.json'
    _write(batch/'state.json', state)
    _write(pointer, dict(directory=str(batch)))
    ctx = SimpleNamespace(engine=engine, batch=batch, scope=scope, pointer=pointer, request=request,
                          state=state, raw=raw, lock_calls=[], transition=lambda: None)

    @contextmanager
    def locked(folder, endpoint, owner):
        assert endpoint == ENDPOINT and owner == 'umaa_seed_cycle'
        ctx.lock_calls.append(owner)
        ctx.transition()  # Pointer changes *after* GUI validation, before lock admission.
        yield
    monkeypatch.setattr(device_occupancy, 'hold', locked)
    return ctx


@pytest.mark.parametrize('change', [
    'missing', 'empty', 'invalid_json', 'other_batch_same_config', 'state_lost', 'wrong_device',
    'scope_escape', 'wrong_target_endpoint', 'empty_state',
])
def test_resume_rechecks_batch_inside_device_lock(seed, change):
    old = seed.pointer
    def change_owner():
        if change == 'missing':
            old.unlink()
        elif change == 'empty':
            _write(old, {})
        elif change == 'invalid_json':
            old.write_bytes(b'{')
        elif change == 'state_lost':
            (seed.batch/'state.json').unlink()
        elif change == 'empty_state':
            _write(seed.batch/'state.json', {})
        elif change == 'wrong_device':
            _write(seed.batch/'state.json', dict(seed.state, endpoint='127.0.0.1:16416'))
        elif change in ('scope_escape', 'other_batch_same_config'):
            directory = (seed.scope/'2' if change == 'other_batch_same_config' else seed.scope.parent/'other'/BATCH)
            _write(directory/'state.json', seed.state)
            _write(old, dict(directory=str(directory)))
        seed.before = _files(seed.engine.root)
    if change == 'wrong_target_endpoint':
        seed.request['resume_target']['endpoint'] = '127.0.0.1:16416'
    seed.transition = change_owner
    result = seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert result['reason'] == 'seed_resume_target_changed' and not result['ok']
    assert result['device_actions'] == 0 and result['stop_queue'] and '重新选择' in result['reason_text']
    assert seed.lock_calls == ['umaa_seed_cycle']
    assert _files(seed.engine.root) == seed.before
    seed.engine._attempt.assert_not_called()


@pytest.mark.parametrize('batch_id', ['', 123, True, '1/2', '../2', '１', None])
def test_invalid_resume_identity_never_reaches_execution(seed, batch_id):
    seed.request['resume_target']['batch_id'] = batch_id
    with pytest.raises(ValueError):
        seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert not seed.lock_calls
    seed.engine._attempt.assert_not_called()


def test_unbound_legacy_request_cannot_silently_create(seed):
    seed.request.pop('resume_target')
    seed.pointer.unlink()
    before = _files(seed.engine.root)
    with pytest.raises(ValueError, match='重新选择'):
        seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    result = seed.engine._run(seed.request, lambda _:None, Event())
    assert result['device_actions'] == 0
    seed.engine._attempt.assert_not_called()
    assert _files(seed.engine.root) == before


def test_dry_run_and_valid_same_batch_preserve_original_budget(seed):
    request = json.loads(json.dumps(seed.request))
    before = deepcopy(request)
    dry = seed.engine.run(request, lambda _:None, Event(), execute=False)
    assert dry['options']['resume_target'] == request['resume_target'] and not seed.lock_calls
    result = seed.engine.run(request, lambda _:None, Event(), execute=True)
    assert request == before and result['ok'] and Path(result['output_dir']) == seed.batch
    assert (result['tp_spent'], result['jewel_spent']) == (7,5)
    seed.engine._attempt.assert_called_once()
    assert seed.engine._attempt.call_args.args[1:3] == (seed.batch,'plant')
    persisted = json.loads((seed.batch/'state.json').read_bytes())
    assert persisted['config'] == seed.state['config']
    before_files = _files(seed.engine.root)
    # If a stale request is delivered after the batch finished, it must be idempotent.
    again = seed.engine.run(request, lambda _:None, Event(), execute=True)
    assert again['ok'] and seed.engine._attempt.call_count==1 and _files(seed.engine.root)==before_files


def test_fresh_start_is_explicit_and_never_stores_resume_target(seed):
    seed.pointer.unlink()
    with pytest.raises(ValueError):
        seed.engine.run(dict(seed.raw,resume_target=seed.request['resume_target']), lambda _:None, Event(), execute=True)
    result = seed.engine.run(seed.raw, lambda _:None, Event(), execute=True)
    new = Path(result['output_dir'])
    assert result['ok'] and new!=seed.batch and new.parent==seed.scope
    assert json.loads(seed.pointer.read_bytes())['directory']==str(new)
    assert 'resume_target' not in json.loads((new/'state.json').read_bytes())['config']
    seed.engine._attempt.assert_called_once()


def _mature():
    return dict(ok=True, reason='harvest_home_verified', last_observation=dict(page='home', endpoint=ENDPOINT),
                factor_selection=dict(done=True, retained=dict(rows=[{'key':'blue:耐力','stars':2}],
                                                               frame_sha256='a'*64)))


def _running():
    return dict(ok=True, skipped=True, reason='harvest_empty_home_verified', skip_reason='still_running',
                remaining_seconds=120, last_observation=dict(page='home', endpoint=ENDPOINT))


@pytest.mark.parametrize('mature', [False, True])
def test_resume_after_overnight_pause_rechecks_same_crop_once(seed, backend, mature):
    seed.state.update(reason='operator_stop', current=dict(number=1, phase='wait', due_at=300,
                                                         wait_deadline=backend.WAIT_LIMIT))
    _write(seed.batch/'state.json', seed.state)
    clock = [7*3600]
    seed.engine.clock = lambda: clock[0]
    seed.engine.sleeper = lambda delay: clock.__setitem__(0, clock[0]+delay)
    seed.engine._attempt.side_effect = [_mature()] if mature else [_running(), _mature()]
    result = seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert result['ok'] and result['completed_cycles']==1 and Path(result['output_dir'])==seed.batch
    assert [call.args[2] for call in seed.engine._attempt.call_args_list] == ['harvest'] * (1 if mature else 2)
    assert clock[0]==7*3600+(0 if mature else 120)
    assert result['tp_spent']==7 and result['jewel_spent']==5


@pytest.mark.parametrize('extra, reason', [
    (dict(action_outcome=dict(execution_status='uncertain', action_id='confirm_start',
                              input_attempts=1)), 'seed_input_unconfirmed'),
    (dict(action_outcome=dict(execution_status='partial')), 'seed_input_unconfirmed'),
    (dict(action_outcome=dict(decision='identity_required', execution_status='not_executed')),
     'seed_account_requires_user'),
    (dict(action_outcome=dict(observed_page='connection_conflict')), 'seed_account_requires_user'),
    (dict(pending=True), 'seed_input_unconfirmed'),
    (dict(device_action_count_complete=False), 'seed_input_unconfirmed'),
    (dict(tp_refill={'pending': True}), 'seed_input_unconfirmed'),
    (dict(last_observation={'page':'factor_result','endpoint':'127.0.0.1:15556'}),
     'seed_child_endpoint_unverified'),
])
def test_adopt_existing_cannot_clear_an_unresolved_attempt(seed, extra, reason):
    seed.request['cycle']['adopt_existing'] = True
    report = dict(ok=False, current_account_only=True, device_actions=0, records=[],
                  last_observation=dict(page='factor_result', endpoint=ENDPOINT))
    report.update(extra)
    seed.engine._attempt.return_value = report
    result = seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert not result['ok'] and result['stop_queue'] and result['reason'] == reason
    assert (result['tp_spent'], result['jewel_spent'], result['completed_cycles']) == (7, 5, 0)
    assert seed.engine._attempt.call_count == 1 and seed.engine._attempt.call_args.args[2] == 'plant'
    current = json.loads((seed.batch/'state.json').read_bytes())['current']
    assert current['phase'] == 'plant' and 'adopted_existing' not in current
    assert Path(current['attempt']['output']).is_relative_to(seed.batch)


def test_verified_readonly_existing_settlement_still_adopts(seed):
    seed.request['cycle']['adopt_existing'] = True
    seed.engine._attempt.side_effect = [
        dict(ok=False, device_actions=0, records=[], current_account_only=True,
             last_observation=dict(page='factor_result', endpoint=ENDPOINT)),
        _mature(),
    ]
    result = seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert result['ok'] and result['completed_cycles'] == 1
    assert [call.args[2] for call in seed.engine._attempt.call_args_list] == ['plant', 'harvest']
    assert (result['tp_spent'],result['jewel_spent']) == (7,5)


@pytest.mark.parametrize('interruption', [
    dict(decision='identity_required', execution_status='not_executed', input_attempts=0),
    dict(observed_page='auth_blocked', execution_status='not_executed', input_attempts=0),
    dict(execution_status='uncertain', action_id='confirm_start', input_attempts=1),
    dict(execution_status='partial', action_id='confirm_start'),
])
def test_unclear_owner_neither_restarts_nor_replays(seed, backend, interruption):
    source = seed.batch/'tasks/123/plant'
    seed.state['current']['attempt'] = dict(output=str(source), options=seed.state['config']['plant'])
    _write(seed.batch/'state.json', seed.state)
    _write(source/'adapter_result.json', dict(
        ok=False, reason='interrupted', current_account_only=True, device_actions=0,
        device_action_count_complete=True, records=[], action_outcome=interruption,
        last_observation=dict(page='unknown', endpoint=ENDPOINT)))
    _write(source/'context.json', dict(mode='start',start_submitted=False))
    original = _files(source)
    saved = _files(seed.engine.root)
    fresh = seed.engine.run(seed.raw, lambda _: None, Event(), execute=True)
    assert not fresh['ok'] and fresh['reason'] == 'seed_new_start_previous_transaction_unverified'
    assert fresh['device_actions'] == 0 and _files(seed.engine.root) == saved
    seed.engine._attempt = backend.SeedCycle._attempt.__get__(seed.engine)
    seed.engine.executor = Mock(side_effect=AssertionError('unexpected replay'))
    result = seed.engine.run(seed.request, lambda _: None, Event(), execute=True)
    assert result['reason'] == ('seed_account_requires_user'
        if interruption['execution_status'] == 'not_executed' else 'seed_input_unconfirmed')
    assert (result['tp_spent'],result['jewel_spent']) == (7,5)
    seed.engine.executor.assert_not_called()
    assert _files(source) == original


@pytest.mark.parametrize('missing', [False, True])
def test_pending_without_navigation_or_start_receipt_cannot_retry(seed, backend, missing):
    source = seed.batch/'tasks/123/plant'
    seed.state['current']['attempt'] = dict(output=str(source), options=seed.state['config']['plant'])
    _write(seed.batch/'state.json', seed.state)
    if not missing:
        _write(source/'adapter_result.json', dict(ok=False, pending=True, reason='interrupted',
            current_account_only=True, device_actions=0, records=[]))
    _write(source/'context.json', dict(mode='start',start_submitted=False,pending=True))
    saved = _files(source)
    seed.engine._attempt = backend.SeedCycle._attempt.__get__(seed.engine)
    seed.engine.executor = Mock(side_effect=AssertionError('unexpected replay'))
    result = seed.engine.run(seed.request, lambda _: None, Event(), execute=True)
    assert result['reason'] == ('seed_input_without_result_requires_review' if missing else 'seed_input_unconfirmed')
    assert not result['ok'] and _files(source) == saved
    seed.engine.executor.assert_not_called()


def test_interrupted_last_action_without_adapter_report_stays_paused(seed, backend):
    source = seed.batch/'tasks/123/plant'
    seed.state['current']['attempt'] = dict(output=str(source), options=seed.state['config']['plant'])
    _write(seed.batch/'state.json', seed.state)
    _write(source/'recovery/last-action.json', dict(
        execution_status='not_executed', input_attempts=0, acknowledged_inputs=0,
        decision='identity_required', observed_page='auth_blocked'))
    original = _files(source)
    assert not backend._scenario_child_readonly(source, None)
    fresh = seed.engine.run(seed.raw, lambda _: None, Event(), execute=True)
    assert fresh['reason'] == 'seed_new_start_previous_transaction_unverified'
    seed.engine._attempt = backend.SeedCycle._attempt.__get__(seed.engine)
    seed.engine.executor = Mock(side_effect=AssertionError('unexpected start'))
    result = seed.engine.run(seed.request, lambda _: None, Event(), execute=True)
    assert not result['ok'] and result['reason'] == 'seed_account_requires_user'
    assert (result['tp_spent'], result['jewel_spent']) == (7, 5)
    assert _files(source) == original
    seed.engine.executor.assert_not_called()


def test_active_wait_still_times_out_and_operator_stop_wins(seed, backend):
    seed.state.update(current=dict(number=1, phase='wait', due_at=7, wait_deadline=6))
    _write(seed.batch/'state.json', seed.state)
    clock=[0]
    seed.engine.clock=lambda: clock[0]
    seed.engine.sleeper=lambda delay: clock.__setitem__(0, clock[0]+delay)
    first = seed.engine.run(seed.request, lambda _:None, Event(), execute=True)
    assert first['reason']=='seed_training_wait_timeout'
    stop=Event()
    stop.set()
    second = seed.engine.run(seed.request, lambda _:None, stop, execute=True)
    assert second['reason']=='operator_stop'
    seed.engine._attempt.assert_not_called()


@pytest.fixture
def conflict(seed, backend, monkeypatch):
    # The passive popup guard can interrupt the very first capture. In this case
    # _attempt saves the failure before a harvest context or receipt exists.
    monkeypatch.setattr(backend, '_public_latest_state', lambda _: backend._latest_state(seed.scope))
    monkeypatch.setattr(backend, '_read_preparation_home', Mock(return_value=dict(page='home',frame_sha256='a'*64)))
    source=seed.batch/'tasks'/'456'/'harvest'
    seed.source=source
    seed.prior=dict(ok=False,reason='account_connection_conflict',current_account_only=True,
                    device_action_count_complete=False,output_dir=str(source))
    seed.state.update(reason=seed.prior['reason'],current=dict(number=1,phase='harvest',
        plant_cost_accounted=True,attempt=dict(output=str(source), options=seed.state['config']['harvest'])))
    _write(seed.batch/'state.json',seed.state)
    for file in ['adapter_result.json','backend_result.json']:
        _write(source/file,seed.prior)
    connection=dict(endpoint=ENDPOINT,adb_path=str(Path(__file__).resolve()))
    seed.preflight=dict(action='preflight_start',connection=connection)
    seed.review=dict(action='review_harvest_conflict', connection=connection,confirmed=True,
                     resume_target=seed.request['resume_target'],attempt_id='456')
    with patch.dict(os.environ):
        yield seed


def test_early_capture_conflict_real_attempt_can_be_reviewed(conflict, backend):
    seed=conflict
    seed.state['current']=dict(number=1,phase='wait',due_at=0,wait_deadline=1000)
    _write(seed.batch/'state.json',seed.state)
    seed.engine.clock=lambda: 100
    seed.engine._attempt=backend.SeedCycle._attempt.__get__(seed.engine)
    seed.engine.executor=Mock(side_effect=RuntimeError('account_connection_conflict'))
    result=seed.engine.run(seed.request,lambda _:None,Event(),execute=True)
    assert result['reason']=='account_connection_conflict'
    paused=json.loads((seed.batch/'state.json').read_bytes())
    output=Path(paused['current']['attempt']['output'])
    assert output.name=='harvest' and output!=seed.source and not (output/'context.json').exists()
    request=dict(seed.review,attempt_id=output.parent.name)
    assert backend.editor_request(request)['results'][0]['reviewed']
    assert backend.editor_request(seed.preflight)['results'][0]['ready']
    seed.engine.executor.assert_called_once()


def test_harvest_conflict_requires_manual_confirmation_before_recheck(conflict, backend):
    seed=conflict
    receipts=_files(seed.source)
    with pytest.raises(RuntimeError, match='previous_transaction_unverified'):
        backend.editor_request(seed.preflight)
    with pytest.raises(ValueError):
        backend.editor_request(dict(seed.review,confirmed=False))
    backend._read_preparation_home.assert_not_called()
    # Clicking continue alone never discards the original login interruption.
    seed.engine._attempt=backend.SeedCycle._attempt.__get__(seed.engine)
    first=seed.engine.run(seed.request,lambda _:None,Event(),execute=True)
    assert first['reason']=='seed_account_requires_user'
    seed.engine._attempt=Mock(return_value=_mature())
    assert backend.editor_request(seed.review)['results'][0]['reviewed']
    backend._read_preparation_home.assert_called_once_with(ENDPOINT, seed.review['connection']['adb_path'],seed.batch)
    assert _files(seed.source)==receipts
    stored=json.loads((seed.batch/'state.json').read_bytes())
    assert stored['status']=='paused' and stored['current']['phase']=='harvest'
    assert stored['reviewed_harvest_entries'][0]['attempt_output']==str(seed.source)
    assert stored['current']['plant_cost_accounted'] and 'attempt' not in stored['current']
    assert not backend.editor_request(seed.review)['results'][0]['reviewed']
    assert backend.editor_request(seed.preflight)['results'][0]['ready']
    seed.engine._attempt.assert_not_called()
    result=seed.engine.run(seed.request,lambda _:None,Event(),execute=True)
    assert result['ok'] and result['completed_cycles']==1
    assert seed.engine._attempt.call_args.args[1:3]==(seed.batch,'harvest')
    assert result['tp_spent']==7 and result['jewel_spent']==5


def test_harvest_review_logs_stage_without_account_details(conflict, backend, caplog):
    before = _files(conflict.scope)
    backend._read_preparation_home.side_effect = OSError(5, 'private-test-detail')
    with caplog.at_level('DEBUG', logger=backend.__name__):
        assert not backend.editor_request(conflict.review)['results'][0]['reviewed']
    assert 'seed_harvest_conflict_review failed phase=verify_home error=OSError errno=5' in caplog.text
    assert 'private-test-detail' not in caplog.text
    assert _files(conflict.scope) == before


@pytest.mark.parametrize('problem', ['different_batch','different_attempt','wrong_endpoint','receipt',
                                     'pending','submitted','uncertain','other_failure','not_home'])
def test_harvest_review_retains_unverified_attempt(conflict, backend, problem):
    seed=conflict
    request=deepcopy(seed.review)
    if problem=='different_batch':
        request['resume_target']['batch_id']='321'
    if problem=='different_attempt':
        request['attempt_id']='789'
    if problem=='wrong_endpoint':
        request['connection']['endpoint']='127.0.0.1:5555'
    if problem=='receipt':
        _write(seed.source/'10-receipt.json',dict(action_id='confirm_factor_choice', performed=True))
    if problem=='pending':
        _write(seed.source/'context.json',dict(factor_selection=dict(pending=True)))
    if problem=='submitted':
        _write(seed.source/'context.json',dict(finish_submitted=True))
    if problem=='uncertain':
        _write(seed.source/'recovery/last-action.json',dict(execution_status='uncertain',input_attempts=1))
    if problem=='other_failure':
        _write(seed.source/'adapter_result.json',dict(seed.prior,reason='training_page_unknown'))
    if problem=='not_home':
        backend._read_preparation_home.return_value=None
    before=_files(seed.scope)
    assert not backend.editor_request(request)['results'][0]['reviewed']
    assert _files(seed.scope)==before
    assert backend._read_preparation_home.call_count==int(problem=='not_home')
    seed.engine._attempt.assert_not_called()


@pytest.mark.parametrize('swap', [False, True])
def test_public_worker_keeps_selected_identity_through_json(seed, backend, tmp_path, monkeypatch, swap):
    from desktop import umaa_screenshot_retention
    from scripts import umaa_public_worker as worker

    monkeypatch.setattr(worker, 'ROOT', tmp_path/'backend')
    monkeypatch.setattr(umaa_screenshot_retention, 'worker_maintenance', lambda *args: None)
    monkeypatch.setattr(backend.SeedCycle, '_attempt', seed.engine._attempt)
    scope = worker.ROOT / 'runs/seed-cycles/15555'
    original = scope/BATCH
    other = scope/'2'
    for directory in (original, other):
        _write(directory/'state.json', seed.state)
    _write(scope/'latest.json', dict(directory=str(original)))
    if swap:
        seed.transition = lambda: _write(scope/'latest.json', dict(directory=str(other)))
    job = tmp_path/'runs/jobs/synthetic/request.json'
    _write(job, dict(task='seed_cycle', options=seed.request, execute=True,
                     connection=dict(endpoint=ENDPOINT, adb_path=str(job))))
    monkeypatch.setattr(sys, 'argv', [str(worker.__file__), str(job)])
    with patch.dict(os.environ):
        assert worker.main() == 0
    result = json.loads((job.parent/'result.json').read_bytes())
    assert seed.lock_calls == ['umaa_seed_cycle']
    assert json.loads((other/'state.json').read_bytes()) == seed.state
    if swap:
        seed.engine._attempt.assert_not_called()
        assert result['reason'] == 'seed_resume_target_changed' and result['device_actions'] == 0
        assert json.loads((original/'state.json').read_bytes()) == seed.state
    else:
        assert result['ok'] and Path(result['output_dir']) == original
        seed.engine._attempt.assert_called_once()



def test_resume_empty_after_manual_harvest_ends_without_counting_or_planting(seed,backend):
    seed.state["current"]["phase"]="harvest"
    _write(seed.batch/"state.json",seed.state)
    seed.engine._attempt.return_value=dict(ok=True, skipped=True,reason="harvest_empty_home_verified",
        skip_reason="no_completed_training_at_entry",last_observation=dict(page="home",endpoint=ENDPOINT))
    result=seed.engine.run(seed.request,lambda *_:None,Event(),execute=True)
    assert result["reason"]=="seed_already_collected" and not result["game_task_complete"]
    assert result["completed_cycles"]==0 and not result["target_met"]
    assert (result["tp_spent"],result["jewel_spent"])==(7,5)
    assert seed.engine._attempt.call_count==1 and seed.engine._attempt.call_args.args[2]=="harvest"
    stored=json.loads((seed.batch/"state.json").read_bytes())
    assert stored["status"]=="ended" and "attempt" not in stored["current"]
    assert backend._public_fresh_start_guard(seed.engine,stored,seed.batch) is None
    again=seed.engine.run(seed.request,lambda *_:None,Event(),execute=True)
    assert again["reason"]=="seed_already_collected" and seed.engine._attempt.call_count==1


@pytest.mark.parametrize("patch", [{"skip_reason":"unknown"},{"pending":True},{"action_outcome":{"execution_status":"uncertain"}},
                                     {"last_observation":{"page":"training_status","endpoint":ENDPOINT}}])
def test_unverified_empty_does_not_end_the_old_batch(seed,patch):
    seed.state["current"]["phase"]="harvest"
    _write(seed.batch/"state.json",seed.state)
    value=dict(ok=True,skipped=True,reason="harvest_empty_home_verified",
        skip_reason="no_completed_training_at_entry",last_observation=dict(page="home",endpoint=ENDPOINT))
    seed.engine._attempt.return_value=dict(value,**patch)
    result=seed.engine.run(seed.request,lambda *_:None,Event(),execute=True)
    assert result["reason"]!="seed_already_collected" and not result["game_task_complete"]
    assert json.loads((seed.batch/"state.json").read_bytes())["status"]=="paused"
