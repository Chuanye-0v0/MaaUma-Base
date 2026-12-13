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
