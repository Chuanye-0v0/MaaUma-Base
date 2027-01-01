"""No device or live profile. Exercise the actual frame wrapper and control snapshots."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from _backend_isolation import backend_imports


@pytest.fixture(autouse=True)
def pacer_only():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        yield


def test_frame_proof_belongs_to_this_device_and_run():
    from core.adb import ADB
    from core.auto_trainer.runtime_control import RunControl, bind
    now = [10.0]
    runtime = RunControl(clock=lambda: now[0])
    endpoint = "127.0.0.1:16416"
    frame = object()
    with bind(runtime, endpoint), patch("core.adb.subprocess.run", side_effect=AssertionError):
        device = ADB(port=16416)
        assert not runtime.snapshot().get("device_link")
        with patch.object(device, "_read_portable_native_frame", return_value=frame):
            assert device.read_frame() is frame
        now[0] += 1.5
        assert runtime.snapshot()["device_link"] == dict(endpoint=endpoint, state="frame", age=1.5)
        now[0] += 50
        runtime.checkpoint("waiting")
        assert runtime.snapshot()["device_link"]["age"] == 51.5
        other = ADB(port=16384)
        other._capture_succeeded()
        assert runtime.snapshot()["device_link"]["endpoint"] == endpoint
        runtime.finish()
        assert not runtime.snapshot().get("device_link")
    replacement = RunControl()
    with bind(replacement, endpoint):
        device._capture_succeeded()
        assert not replacement.snapshot().get("device_link")


def test_transport_failure_wins_over_native_frames_until_adb_recovers():
    from core.adb import ADB
    from core.auto_trainer.runtime_control import RunControl, bind
    runtime = RunControl()
    endpoint = "127.0.0.1:16416"
    def state():
        return runtime.snapshot()["device_link"]["state"]
    with bind(runtime, endpoint), patch("core.adb.subprocess.run") as run:
        device = ADB(port=16416)
        run.return_value = SimpleNamespace(returncode=0, stdout="connected to " + endpoint, stderr="")
        assert device.connect()
        assert state() == "connected"
        device._capture_failed("adb-png", "decode", "decode_failed")
        assert state() == "uncertain"
        device._capture_succeeded()
        assert state() == "frame"
        run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="device offline")
        assert not device.is_connected()
        assert state() == "offline"
        device._capture_succeeded()
        assert state() == "offline"
        run.return_value = SimpleNamespace(returncode=0, stdout="device", stderr="")
        assert device.is_connected()
        assert state() == "connected"
        run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="connect failed")
        assert not device.connect()
        assert state() == "offline"


def test_manual_probe_distinguishes_connect_failure_from_frame_or_size_error():
    from scripts.larc_pacer_standalone_host_parts.diagnostics import capture_probe
    config = {"adb_port": 16416, "adb_path": "unused"}
    with patch("core.adb.ADB") as mock, patch("core.portable_capture.reset_capture_probe"), \
            patch("core.portable_adb_capture.reset_adb_frame_probe"):
        device = mock.return_value
        device.capture_diagnostics.return_value = {"backend": "mumu-ipc"}
        device.connect.return_value = False
        assert capture_probe(config)["connected"] is False
        device.connect.return_value = True
        device.read_frame.return_value = None
        assert capture_probe(config)["connected"] is True
        device.read_frame.return_value = SimpleNamespace(shape=(900, 600, 3))
        result = capture_probe(config)
        assert not result["ok"] and result["connected"] is True


@pytest.mark.parametrize("mode", ["cut", "career"])
def test_live_snapshot_carries_frame_before_first_completed_turn(tmp_path, mode):
    from core.adb import ADB
    from core.auto_trainer.pacer_runtime_license import LicensedRunControl
    from core.auto_trainer.dashboard_control import DashboardControlService
    from core.auto_trainer.runtime_control import bind
    from scripts.larc_umaa_host import PacerHost

    endpoint = "127.0.0.1:16416"
    lease = SimpleNamespace(probe=lambda *_: {"owner": "pacer"})
    host = PacerHost(tmp_path, root=tmp_path, lease=lease)
    host.mode, host.endpoint = mode, endpoint
    service = DashboardControlService(state_dir=tmp_path / "control", profiles={}, runner_factory=None)
    host.service = service
    service._state.update(state="running", run_id="fake-run", session_id="fake-session",
                          heartbeat_at=service.clock())
    control = LicensedRunControl()
    service._attach_runtime("fake-run", "fake-session", control)
    with bind(control, endpoint), patch("core.adb.subprocess.run", side_effect=AssertionError):
        device = ADB(port=16416)
        with patch.object(device, "_read_portable_native_frame", return_value=object()):
            device.read_frame()
        snapshot = host.snapshot(endpoint, mode)
        link = snapshot["control"]["runtime"]["device_link"]
        assert link["endpoint"] == endpoint and link["state"] == "frame"
        assert not snapshot["record"] and snapshot["device_owner"]["owner"] == "pacer"
