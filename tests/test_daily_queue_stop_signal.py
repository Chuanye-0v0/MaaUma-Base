"""Offline checks for the public agent's queue stop marker; no Maa or device needed."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = spec_from_file_location(name, ROOT / 'agent' / (name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    monkeypatch.setenv('PATH', os.environ.get('PATH', ''))
    for name in ('maa', 'maa.custom_action', 'harvest_adapter', 'desktop', 'desktop.receipts'):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules['maa.custom_action'].CustomAction = object
    adapter = sys.modules['harvest_adapter']
    adapter.HarvestOptions = adapter.run_preview = None
    adapter.MaaStopSignal = lambda tasker: SimpleNamespace(is_set=lambda: False)
    sys.modules['desktop.receipts'].receipt_text = lambda *_a, **_kw: None

    main = load('main')
    main.PACKAGE = tmp_path
    backend = main.ProcessBackend()
    runs = tmp_path / 'runs'
    runs.mkdir()
    generation = runs / 'queue-generation.txt'
    generation.write_text('a' * 32, encoding='utf8')
    action = load('mfa_action').BackendTaskAction(backend, 'daily_legend')
    backend.run = Mock(return_value={'ok': False, 'reason': 'race_grid_not_observed'})
    ctx = SimpleNamespace(tasker=Mock())
    return SimpleNamespace(backend=backend, generation=generation, ctx=ctx,
                           marker=runs / 'queue-stopped.txt',
                           run=lambda: action.run(ctx, SimpleNamespace(custom_action_param='{}')))


def test_stop_notifies_panel_before_return_and_next_generation_can_run(queue):
    calls = []
    queue.ctx.tasker.post_stop.side_effect = lambda: calls.append(queue.marker.read_text('utf8'))
    assert not queue.run()
    assert calls == ['a' * 32]
    assert not queue.run()
    assert queue.backend.run.call_count == 1
    queue.generation.write_text('b' * 32, encoding='utf8')
    queue.backend.run.return_value = {'ok': True}
    assert queue.run()
    assert queue.backend.run.call_count == 2
    assert queue.marker.read_text('utf8') != queue.generation.read_text('utf8')


@pytest.mark.parametrize('result', [
    {'ok': True},
    {'ok': False, 'reason': 'task_options_invalid', 'failure_stage': 'options_validation',
     'game_task_complete': False, 'device_actions': 0, 'device_action_count_complete': True},
])
def test_success_and_recoverable_config_failure_do_not_stop(queue, result):
    queue.backend.run.return_value = result
    assert queue.run() is result['ok']
    assert not queue.marker.exists()
    queue.ctx.tasker.post_stop.assert_not_called()


def test_agent_exception_and_explicit_stop(queue):
    queue.backend.run.side_effect = RuntimeError('offline_test')
    assert not queue.run()
    assert queue.marker.read_text('utf8') == 'a' * 32
    queue.generation.write_text('b' * 32, encoding='utf8')
    queue.backend.run.side_effect = None
    queue.backend.run.return_value = {'ok': True, 'stop_queue': True}
    assert queue.run()
    assert queue.marker.read_text('utf8') == 'b' * 32


def test_advisory_failure_still_stops_backend(queue):
    queue.backend.notify_queue_stopped = Mock(side_effect=PermissionError())
    assert not queue.run()
    assert queue.backend.queue_stopped
    queue.ctx.tasker.post_stop.assert_called_once()


def test_new_queue_collects_rewards_after_limited_legend():
    tasks = json.loads((ROOT / 'interface.json').read_text('utf8'))['task']
    order = [task['entry'] for task in tasks]
    assert order.index('UmaLimitedLegend') < order.index('UmaDailyRewards')
