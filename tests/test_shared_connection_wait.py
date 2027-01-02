import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def modules(request):
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core import connection_wait, action_recovery
        yield connection_wait, action_recovery


def _token(label):
    return dict(text=label, confidence=.99, bbox=[544, 59, 651, 103])


def test_overlay_cannot_hide_disconnect_or_account_conflict(modules):
    wait, _ = modules
    badge = _token(' 连 接 中 … ')
    assert wait.connecting([badge, _token('进行商量')])
    assert not wait.connecting([dict(badge, bbox=[150, 220, 330, 252])])
    assert not wait.connecting([_token('连接中出现错误')])
    assert not wait.connecting([_token('连接...')])
    assert not wait.connecting([badge, _token('已在其他设备登录')])
    assert not wait.connecting([badge, _token('网络错误')])
    assert not wait.busy_observation(dict(page='disconnected', native_busy=True))


@pytest.mark.parametrize('outcome', ['fast', 'delayed', 'stuck', 'pause', 'disconnect'])
def test_daily_capture_does_not_resend_action(modules, outcome):
    wait, recovery = modules
    stop = threading.Event()
    stop.wait = Mock(return_value=False)
    pending = dict(page='unknown', tokens=[_token('连接中')])
    target = dict(page='connection_conflict' if outcome=='disconnect' else 'result')
    def observe():
        if outcome=='pause' and device.capture_count == 1:
            stop.set()
        device.capture_count += 1
        if outcome=='fast' or (device.capture_count > 9 and outcome!='stuck'):
            return target
        return pending

    device = SimpleNamespace(capture=observe, command=Mock(), capture_count=0)
    @recovery.action_boundary
    def once(dev, action, stop_event):
        dev.command('shell', 'input', 'tap', '0', '0')
        return dict(ok=True, observation=dev.capture())

    if outcome in ('pause', 'stuck'):
        with pytest.raises(RuntimeError, match='operator_stop' if outcome=='pause' else 'connection_wait_timeout'):
            once(device, 'claim', stop)
        assert device.last_action_outcome['execution_status'] == 'uncertain'
        assert device.capture_count == (2 if outcome=='pause' else 33)
    else:
        receipt = once(device, 'claim', stop)
        assert receipt['observation'] is target
        if outcome=='fast':
            assert device.capture_count == 1
            stop.wait.assert_not_called()
        else:
            assert device.capture_count == 10
            assert device.last_action_outcome['connection_reads'] == 9
    device.command.assert_called_once()


def test_daily_overlaid_controls_are_suppressed(modules):
    import cv2
    import numpy as np
    from core.autonomous_training.observer import observe as auto
    from core.daily_tasks.observer import observe as daily
    im = np.zeros((1280,720,3),np.uint8)
    raw = cv2.imencode('.png', im)[1].tobytes()
    for inspect in (auto, daily):
        observed = inspect(raw, [_token('连接中'), _token('确定')])
        assert observed.get('native_busy') is True
        assert observed['page'] == 'loading'
        assert not observed.get('actions')
