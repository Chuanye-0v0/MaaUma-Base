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
    return SimpleNamespace(backend=backend, generation=generation, ctx=ctx, action=action,
                           marker=runs / 'queue-stopped.txt',
                           run=lambda: action.run(ctx, SimpleNamespace(custom_action_param='{}')))


@pytest.mark.parametrize('failure, expected', [
    (dict(kind='daily_activities', reason='filter_not_off', failure_observation={'filter_state': 'on'}),
     '筛选：开'),
    (dict(kind='limited_legend', reason='filter_not_off', failure_observation={'filter_state': 'unknown'}),
     '未能识别'),
    (dict(kind='champions_race', reason='proof_missing', missing_proof_frame='private/example.png'),
     '大赛缺少比赛校验截图'),
])
def test_actionable_receipt_precedes_generic_retry(queue, monkeypatch, failure, expected):
    import runpy
    receipt_text = runpy.run_path(str(ROOT / 'backend/desktop/receipts.py'))['receipt_text']
    monkeypatch.setattr(sys.modules['desktop.receipts'], 'receipt_text', receipt_text)
    queue.ctx.run_task = Mock()
    queue.backend.run.return_value = dict(ok=False, retry_allowed=True, **failure)
    assert not queue.run()
    focus = queue.ctx.run_task.call_args.args[1]['UmaReceipt']['focus']['Node.Action.Succeeded']
    assert expected in focus and '直接点击开始重试' not in focus
    if failure['kind'] == 'champions_race':
        assert '勿重复报名' in focus and 'example.png' not in focus
    else:
        assert '选马页' in focus and '筛选：关' in focus and '重试' in focus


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

def _blocked_seed():
    return dict(kind="seed_cycle",ok=False,game_task_complete=False,
                reason="seed_previous_navigation_home_required",failure_stage="seed_admission",
                queue_continue=True,pending=False,device_actions=0,device_action_count_complete=True)


def test_seed_gate_at_dispatch_keeps_following_daily_tasks(queue):
    queue.action.task="seed_cycle"
    queue.backend.run.return_value=_blocked_seed()
    assert queue.run()
    assert queue.action.last_result["game_task_complete"] is False
    assert not queue.marker.exists()
    queue.action.task="daily_rewards"
    queue.backend.run.return_value={"ok":True}
    assert queue.run() and queue.backend.run.call_count==2
    queue.ctx.tasker.post_stop.assert_not_called()


@pytest.mark.parametrize("patch", [
    {"device_actions":1},{"queue_continue":False},{"failure_stage":"seed_cycle"},
    {"reason":"seed_total_tp_budget_exhausted"},{"pending":True},{"account_conflict":True},
    {"action_outcome":{"execution_status":"uncertain"}},{"stop_queue":True}
])
def test_seed_gate_never_swallows_an_active_or_uncertain_operation(queue,patch):
    queue.action.task="seed_cycle"
    queue.backend.run.return_value=dict(_blocked_seed(),**patch)
    assert not queue.run()
    queue.ctx.tasker.post_stop.assert_called_once()
