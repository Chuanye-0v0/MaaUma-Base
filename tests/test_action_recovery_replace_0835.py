"""JJC summary -> next, with real recovery files and a mock-only transport."""
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def case(request, monkeypatch, tmp_path):
    endpoint = '127.0.0.1:65535'
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', endpoint)
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core import action_recovery as recovery
        from core.jjc.live import JjcDevice
        from core.jjc.runner import JjcRunner

        device = JjcDevice.__new__(JjcDevice)
        device.endpoint, device.output_dir, device.context = endpoint, tmp_path, {}
        stop = threading.Event()
        runner = JjcRunner(device, Mock(), stop)
        device.command = Mock()
        before = dict(page='summary', actions={'next': {'point': [360, 1100]}},
                      captured_monotonic=time.monotonic(), frame_sha256='f'*64, endpoint=endpoint)
        after = dict(page='arena', actions={}, rp=0, endpoint=endpoint)
        device._latest = before
        device.capture = Mock(side_effect=[before, after])
        path = tmp_path / 'recovery/last-action.json'
        path.parent.mkdir()
        path.write_text('{"old":true}', encoding='utf8')
        attempts, waits = [], []
        original = recovery.os.replace
        fail = Mock(return_value=False)

        def replace(source, target):
            assert Path(target) == path
            journal = json.loads(Path(source).read_bytes())
            attempts.append((source, journal))
            code = fail(journal)
            if code:
                error = PermissionError('locked')
                error.winerror = code
                raise error
            return original(source, target)

        monkeypatch.setattr(recovery.os, 'replace', replace)
        monkeypatch.setattr(recovery, 'time', SimpleNamespace(sleep=waits.append))
        yield SimpleNamespace(**locals())
        assert device._action_boundary_active is False
        assert not list(path.parent.glob('*.tmp'))


@pytest.mark.parametrize('code', [5, 32, 33])
def test_replace_retries_same_file_never_repeats_command(case, code):
    case.fail.side_effect = [code, code, False, code, False]
    report = case.runner.run()
    assert report['ok'] and report['reason'] == 'rp_exhausted'
    case.device.command.assert_called_once()
    assert case.waits == [.02, .05, .02]
    assert case.attempts[0] == case.attempts[1] == case.attempts[2]
    assert case.attempts[3] == case.attempts[4]
    assert case.attempts[0][0] != case.attempts[3][0]
    assert case.attempts[0][1]['execution_status'] == 'uncertain'
    assert json.loads(case.path.read_bytes()) == case.device.last_action_outcome
    assert case.device.last_action_outcome['execution_status'] == 'executed'


@pytest.mark.parametrize('after_input', [False, True])
def test_persistent_lock_stops_and_retains_last_published_record(case, after_input):
    case.fail.side_effect = lambda row: 5 if not after_input or row['acknowledged_inputs'] else False
    result = case.runner.run()
    assert not result['ok'] and '动作记录' in result['reason'] and '已暂停' in result['reason']
    assert case.waits == [.02, .05, .10, .20, .40]
    assert case.device.command.call_count == int(after_input)
    outcome = result['action_outcome']
    assert outcome['input_attempts'] == outcome['acknowledged_inputs'] == int(after_input)
    old = json.loads(case.path.read_bytes())
    if after_input:
        assert old['execution_status'] == 'uncertain' and old['acknowledged_inputs'] == 0
        assert outcome['execution_status'] == 'executed'
    else:
        assert old == {'old': True}
        assert outcome['execution_status'] == 'not_executed' and outcome['decision'] == 'stop'


def test_other_errors_are_not_retried(case):
    case.fail.return_value = 112
    with pytest.raises(PermissionError) as exc:
        case.runner.run()
    assert exc.value.winerror == 112 and len(case.attempts) == 1
    assert not case.waits
    case.device.command.assert_not_called()


def test_operator_stop_during_backoff_prevents_input(case):
    case.fail.side_effect = [5, False, False]
    case.recovery.time.sleep = lambda _: case.stop.set()
    result = case.runner.run()
    assert result['reason'] == 'operator_stop'
    assert result['action_outcome']['input_attempts'] == 0
    case.device.command.assert_not_called()


def test_transport_exception_is_not_replaced_by_checkpoint_failure(case):
    send = case.device.command
    case.fail.side_effect = lambda row: 5 if send.called else False
    send.side_effect = RuntimeError('transport_lost')
    result = case.runner.run()
    assert result['reason'] == 'transport_lost'
    assert result['action_outcome']['execution_status'] == 'uncertain'
    assert result['action_outcome']['acknowledged_inputs'] == 0
    case.device.command.assert_called_once()


def test_expired_authorization_after_wait_does_not_tap(case):
    case.fail.side_effect = [32, False, False]
    case.recovery.time.sleep = lambda _: case.before.update(captured_monotonic=time.monotonic()-16)
    with pytest.raises(case.recovery.ReobserveRequired):
        case.device.step('next', case.stop)
    case.device.command.assert_not_called()


def test_compound_gesture_cannot_replay_its_first_command(case):
    case.fail.side_effect = lambda row: 5 if row['input_attempts'] == 2 else False

    @case.recovery.action_boundary
    def pair(device, action, stop):
        device.command('shell', 'input', 'first')
        device.command('shell', 'input', 'second')

    with pytest.raises(RuntimeError, match='已暂停') as error:
        pair(case.device, 'pair', case.stop)
    assert error.value.action_outcome['input_attempts'] == 1
    assert error.value.action_outcome['acknowledged_inputs'] == 1
    assert error.value.action_outcome['decision'] == 'reconcile_original_progress'
    case.device.command.assert_called_once_with('shell', 'input', 'first')
