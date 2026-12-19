"""Regression tests for silent-stdout ADB connect and capture fallbacks (0.8.7)."""
from __future__ import annotations

from pathlib import Path
import subprocess
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
ENDPOINT = '127.0.0.1:16384'
ADB_EXE = 'adb-fixture.exe'


def _png_bytes() -> bytes:
    ok, encoded = cv2.imencode('.png', np.full((32, 32, 3), 128, dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def test_scan_device_connect_silent_stdout_and_failures(monkeypatch, tmp_path):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(REPO / 'backend'):
        from desktop.parent_library_jobs import ScanDevice

        dev = ScanDevice(ADB_EXE, ENDPOINT, tmp_path / 'job', tmp_path)

        # Normal connect output
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, f'already connected to {ENDPOINT}\n', '')) as run:
            dev.connect()
            assert run.call_count == 1

        # Silent connect -> get-state reports 'device'
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, 'device\n', ''),
        ]) as run:
            dev.connect()
            assert run.call_count == 2

        # Silent connect -> silent get-state -> shell true rc=0
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, b'', b''),
        ]) as run:
            dev.connect()
            assert run.call_count == 3

        # Silent connect -> failed get-state
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 1, '', 'error: device not found'),
        ]):
            with pytest.raises(RuntimeError, match='ADB连接未成功'):
                dev.connect()

        # Explicit failure marker even with rc=0
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, f'cannot connect to {ENDPOINT}: refused', '')):
            with pytest.raises(RuntimeError, match='ADB连接未成功'):
                dev.connect()

        # Offline state rejected
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, 'offline\n', ''),
        ]):
            with pytest.raises(RuntimeError, match='ADB连接未成功'):
                dev.connect()


def test_scan_device_capture_empty_exec_out_falls_back_to_pull(monkeypatch, tmp_path):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    png = _png_bytes()
    with backend_imports(REPO / 'backend'):
        from desktop.parent_library_jobs import ScanDevice

        dev = ScanDevice(ADB_EXE, ENDPOINT, tmp_path / 'job', tmp_path)

        # Normal exec-out PNG
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, png, b'')):
            frame = dev.capture()
            assert frame.shape == (32, 32, 3)

        # Empty exec-out falls back to shell screencap + pull and caches _exec_out_failed
        calls = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            if 'exec-out' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            if 'pull' in cmd:
                Path(cmd[-1]).write_bytes(png)
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            return subprocess.CompletedProcess(cmd, 0, b'', b'')

        with patch.object(subprocess, 'run', side_effect=fake_run):
            frame = dev.capture()
            assert frame.shape == (32, 32, 3)
            assert dev._exec_out_failed is True
            assert not (tmp_path / 'job' / '_capture_fallback.png').exists()

        # Subsequent capture skips exec-out
        calls.clear()
        with patch.object(subprocess, 'run', side_effect=fake_run):
            frame = dev.capture()
            assert frame.shape == (32, 32, 3)
            assert all('exec-out' not in cmd for cmd in calls)

        # Total failure raises friendly message
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'', b'')):
            with pytest.raises(RuntimeError, match='未取得模拟器画面'):
                dev.capture()


@pytest.mark.parametrize('backend_rel', ['backend', 'pacer/backend/bridges/skills/backend'])
def test_support_device_silent_connect_and_pull_fallback(monkeypatch, tmp_path, backend_rel):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    png = _png_bytes()
    with backend_imports(REPO / backend_rel):
        from core.support_library.live import SupportDevice

        dev = SupportDevice.__new__(SupportDevice)
        dev.adb = ADB_EXE
        dev.endpoint = ENDPOINT
        dev.output_dir = tmp_path / 'out'
        dev._native_capture_disabled = True

        # Silent get-state + shell true rc=0
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, b'', b''),
            subprocess.CompletedProcess([], 0, b'', b''),
            subprocess.CompletedProcess([], 0, b'', b''),
        ]) as run:
            dev.connect()
            assert run.call_count == 3

        # Silent get-state + shell true rc=1 raises device_not_ready
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, b'', b''),
            subprocess.CompletedProcess([], 0, b'', b''),
            subprocess.CalledProcessError(1, ADB_EXE),
        ]):
            with pytest.raises(RuntimeError, match='^device_not_ready$'):
                dev.connect()

        # Empty exec-out falls back to pull
        def fake_pull(cmd, **_kwargs):
            if 'exec-out' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            if 'pull' in cmd:
                Path(cmd[-1]).write_bytes(png)
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            return subprocess.CompletedProcess(cmd, 0, b'', b'')

        with patch.object(subprocess, 'run', side_effect=fake_pull):
            raw = dev.command('-s', ENDPOINT, 'exec-out', 'screencap', '-p')
            assert raw == png


@pytest.mark.parametrize('backend_rel', ['backend', 'pacer/backend'])
def test_adb_connect_silent_stdout_and_wrong_endpoint_rejection(monkeypatch, backend_rel):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(REPO / backend_rel):
        from core.adb import ADB

        adb = ADB(host='127.0.0.1', port=16384)
        if backend_rel == 'pacer/backend':
            monkeypatch.setattr(adb, '_begin_capture', lambda: None)
            monkeypatch.setattr(adb, '_capture_succeeded', lambda **_kw: None)
            monkeypatch.setattr(adb, '_capture_failed', lambda *_a, **_kw: None)
            monkeypatch.setattr(adb, 'close', lambda: None)

        # Silent connect -> get-state 'device' succeeds
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, 'device\n', ''),
        ]) as run:
            assert adb.connect() is True
            assert run.call_count == 2

        # Silent connect -> silent get-state -> shell true rc=0 succeeds
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, b'', b''),
        ]) as run:
            assert adb.connect() is True
            assert run.call_count == 3

        # Silent connect -> get-state rc=1 fails
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 1, '', ''),
        ]):
            assert adb.connect() is False

        # Wrong-endpoint text never falls back to probe
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'connected to 127.0.0.1:9999', '')) as run:
            assert adb.connect() is False
            assert run.call_count == 1

        if backend_rel == 'pacer/backend':
            with patch.object(subprocess, 'run', side_effect=[
                subprocess.CompletedProcess([], 0, '', ''),
                subprocess.CompletedProcess([], 0, 'device\n', ''),
            ]) as run:
                assert adb._reconnect_transport(timeout=3) is True
                assert run.call_count == 2


@pytest.mark.parametrize('backend_rel', ['backend', 'pacer/backend'])
def test_adb_is_connected_silent_get_state(monkeypatch, backend_rel):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    monkeypatch.setenv('UMA_ADB_PORT', '16384')
    with backend_imports(REPO / backend_rel):
        from core.adb import ADB
        adb = ADB(port=16384)
        notes = []
        if backend_rel == 'pacer/backend':
            monkeypatch.setattr(adb, '_note_device_link', notes.append)
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 0, '', ''),
        ]) as run:
            assert adb.is_connected() is True
            assert run.call_count == 2
        if backend_rel == 'pacer/backend':
            assert notes == ['connected']
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 1, '', ''),
        ]):
            assert adb.is_connected() is False
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'offline\n', '')):
            assert adb.is_connected() is False


@pytest.mark.parametrize('backend_rel', ['backend', 'pacer/backend/bridges/skills/backend'])
def test_adb_probe_silent_get_state(monkeypatch, tmp_path, backend_rel):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    png = _png_bytes()
    with backend_imports(REPO / backend_rel):
        from desktop.adb_probe import AdbProbe
        calls = []

        def fake_runner(cmd, **_kwargs):
            calls.append(cmd)
            if 'connect' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            if 'get-state' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            if 'shell' in cmd and 'true' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            if 'wm' in cmd:
                return subprocess.CompletedProcess(cmd, 0, b'Physical size: 720x1280\n', b'')
            if 'exec-out' in cmd:
                return subprocess.CompletedProcess(cmd, 0, png, b'')
            return subprocess.CompletedProcess(cmd, 1, b'', b'unexpected')

        adb_bin = tmp_path / 'adb.exe'
        adb_bin.write_bytes(b'')
        result = AdbProbe(str(adb_bin), ENDPOINT, tmp_path / 'out', command_runner=fake_runner).run()
        assert result['ok'] is True
        assert result['state'] == 'device'
        assert result['screen_size'] == [720, 1280]
        assert any('shell' in c and 'true' in c for c in calls)


def test_scan_device_connect_writes_stderr_on_failure(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(REPO / 'backend'):
        from desktop.parent_library_jobs import ScanDevice
        dev = ScanDevice(ADB_EXE, ENDPOINT, tmp_path / 'job', tmp_path)
        with patch.object(subprocess, 'run', side_effect=[
            subprocess.CompletedProcess([], 0, '', ''),
            subprocess.CompletedProcess([], 1, '', 'error: device not found'),
        ]):
            with pytest.raises(RuntimeError, match='ADB连接未成功'):
                dev.connect()
        err = capsys.readouterr().err
        assert 'stage=get-state' in err and 'rc=1' in err and ENDPOINT in err
