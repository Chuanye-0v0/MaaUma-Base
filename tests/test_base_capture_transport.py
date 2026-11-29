"""Regression for the public Base screenshot path without native capture modules."""
from __future__ import annotations

from contextlib import contextmanager
import importlib
import importlib.util
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import pytest


BASE = Path(__file__).resolve().parents[1] / 'backend'
ENDPOINT = '127.0.0.1:16384'
SCREENSHOT = ('-s', ENDPOINT, 'exec-out', 'screencap', '-p')
ADB = 'adb-fixture.exe'


@contextmanager
def _base_device(monkeypatch):
    def relevant(name):
        return name.split('.', 1)[0] in {'core', 'desktop', 'config'}

    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    with monkeypatch.context() as scoped:
        scoped.syspath_prepend(str(BASE))
        scoped.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
        try:
            live = importlib.import_module('core.support_library.live')
            autonomous = importlib.import_module('core.autonomous_training.live')
            assert Path(live.__file__).resolve() == BASE / 'core/support_library/live.py'
            assert importlib.util.find_spec('core.mumu_capture') is None
            assert issubclass(autonomous.AutonomousDevice, live.SupportDevice)
            device = autonomous.AutonomousDevice.__new__(autonomous.AutonomousDevice)
            device.endpoint = ENDPOINT
            device.adb = ADB
            yield device, live
        finally:
            for name in list(sys.modules):
                if relevant(name):
                    sys.modules.pop(name, None)
            sys.modules.update(saved)


@pytest.fixture
def png():
    ok, encoded = cv2.imencode('.png', np.full((1280, 720, 3), 120, dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def test_base_consecutive_training_uses_adb_without_native_module(monkeypatch, png):
    with _base_device(monkeypatch) as (device, live):
        with patch.object(live.subprocess, 'run', return_value=SimpleNamespace(stdout=png)) as run:
            assert device.command(*SCREENSHOT) == png
        run.assert_called_once_with([ADB, *SCREENSHOT], capture_output=True, timeout=15,
                                    check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def test_base_capture_retries_observation_and_rejects_invalid_png(monkeypatch, png):
    with _base_device(monkeypatch) as (device, live):
        with patch.object(live.time, 'sleep') as wait:
            with patch.object(live.subprocess, 'run', side_effect=[
                subprocess.CalledProcessError(1, ADB), subprocess.TimeoutExpired(ADB, 15),
                SimpleNamespace(stdout=png[:-12]), SimpleNamespace(stdout=png),
            ]) as run:
                assert device.command(*SCREENSHOT) == png
                assert run.call_count == 4
                assert all(call.args[0] == [ADB, *SCREENSHOT] for call in run.call_args_list)
                assert [call.args[0] for call in wait.call_args_list] == [0.5, 1.0]
            with patch.object(live.subprocess, 'run', return_value=SimpleNamespace(stdout=png[:-12])) as run:
                with pytest.raises(RuntimeError, match='^screenshot_invalid$'):
                    device.command(*SCREENSHOT)
                assert run.call_count == 3


def test_base_capture_propagates_persistent_adb_error_without_retrying_other_commands(monkeypatch):
    with _base_device(monkeypatch) as (device, live):
        failure = subprocess.CalledProcessError(1, ADB)
        with patch.object(live.time, 'sleep'), patch.object(live.subprocess, 'run', side_effect=failure) as run:
            with pytest.raises(subprocess.CalledProcessError) as error:
                device.command(*SCREENSHOT)
            assert error.value is failure
            assert run.call_count == 5
        with patch.object(live.subprocess, 'run', side_effect=failure) as run:
            with pytest.raises(subprocess.CalledProcessError):
                device.command('-s', ENDPOINT, 'get-state')
            assert run.call_count == 1
