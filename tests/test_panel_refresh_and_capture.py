"""Regression checks for one refresh / one capture. No live connections."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
EP = "127.0.0.1:16384"


@pytest.mark.parametrize("mode", ["career", "cut"])
@pytest.mark.parametrize("action", ["snapshot", "list"])
def test_one_batch_scan_per_panel_read(tmp_path, monkeypatch, mode, action):
    with backend_imports(ROOT / "pacer/backend"):
        from core.auto_trainer import larc_continuation
        from desktop import cut_package_profile
        from scripts import larc_cut_standalone_host as standalone
        from scripts import larc_umaa_cut as cut

        root = tmp_path / "pacer/backend"
        runs = root / "runs"
        runs.mkdir(parents=True)
        (tmp_path / "backend").mkdir()
        monkeypatch.setattr(standalone, "ROOT", root)
        monkeypatch.setattr(cut_package_profile, "pacer_center_enabled", lambda root: True)
        monkeypatch.setattr(larc_continuation, "feature_available", lambda root: True)
        host = standalone.make_host({"adb_path": "", "adb_port": 16384})
        host.lease = Mock()
        host.lease.probe.return_value = None

        def create_batch(name):
            batch = runs / name
            batch.mkdir()
            data = dict(schema_version="uma.cut_farming_session.v1", attempts=[], status="ready",
                        config=cut.CutFarmingConfig("101001").public_dict())
            (batch / "cut_farming.json").write_text(json.dumps(data), encoding="utf8")

        scans = []
        original = Path.glob

        def glob(path, pattern, *args, **kwargs):
            if path == runs and pattern == "cut_*/cut_farming.json":
                scans.append(path)
            return original(path, pattern, *args, **kwargs)

        monkeypatch.setattr(Path, "glob", glob)
        create_batch("cut_pacer_a")
        request = dict(action=action, endpoint=EP, mode=mode)
        response = host.dispatch(request)
        assert len(scans) == 1
        if mode == "cut":
            assert Path(response["current_record"]["path"]).name == "cut_pacer_a"
        if action == "list":
            assert response["snapshot"]["current_record"] == response["current_record"]
        create_batch("cut_pacer_b")
        response = host.dispatch(request)
        assert len(scans) == 2
        if action == "list" and mode == "cut":
            assert len(response["records"]) == 2
        # Explicit operations outside a refresh see the latest disk state.
        assert len(cut.batch_records(root, EP)) == 2
        assert not cut.batch_records(root, "127.0.0.1:16416")
        assert len(scans) == 4


@pytest.mark.parametrize("backend", ["backend", "pacer/backend/bridges/skills/backend"])
def test_one_decode_per_capture_including_popup_and_supplement(tmp_path, monkeypatch, backend):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", EP)
    with backend_imports(ROOT / backend):
        from core import ocr_runtime, passive_popup_runtime as popup
        from core.daily_tasks import live
        from core.support_library.live import AdbProbe

        pixels = np.full((1280, 720, 3), 180, dtype=np.uint8)
        raw = cv2.imencode(".png", pixels)[1].tobytes()
        decode = Mock(wraps=cv2.imdecode)
        monkeypatch.setattr(cv2, "imdecode", decode)
        monkeypatch.setattr(AdbProbe, "_resolve_adb_path", lambda self: "offline")
        monkeypatch.setattr(ocr_runtime, "create_ocr", lambda: Mock(return_value=([], None)))
        monkeypatch.setattr(live, "_public_endpoint", lambda: EP)
        monkeypatch.setattr(popup, "_public_endpoint", lambda: EP)
        monkeypatch.setattr(live, "read_tokens", lambda image, ocr: [])
        token = dict(text="日常", confidence=1., bbox=[100, 150, 150, 180])
        monkeypatch.setattr(live, "supplement_missing_fields", lambda *args: [token])
        with popup.PassivePopupSession(EP, Event()):
            device = live.DailyDevice(EP, "offline", tmp_path)
            take = Mock(return_value=raw)
            monkeypatch.setattr(device, "_read_screenshot_once", take)
            for count in (1, 2):
                result = device.capture()
                assert result["frame_sha256"] == sha256(raw).hexdigest()
                assert result["screen_pixel_sha256"] == sha256(
                    str(pixels.shape).encode("ascii") + b"\0" + pixels.tobytes()).hexdigest()
                assert Path(result["screenshot_path"]).read_bytes() == raw
                assert len([c for c in decode.call_args_list if c.args[1] == cv2.IMREAD_COLOR]) == count
                assert take.call_count == count


def test_capture_pixels_release_on_error():
    with backend_imports(ROOT / "backend"):
        from core.image_io import decode_screenshot, share_capture_pixels

        raw = cv2.imencode(".png", np.full((64, 64, 3), 75, dtype=np.uint8))[1].tobytes()
        images = []

        @share_capture_pixels
        def capture():
            image = decode_screenshot(raw)
            images.append(image)
            assert decode_screenshot(raw) is image
            assert decode_screenshot(raw, fresh=True) is not image
            images.append(decode_screenshot(raw))
            raise RuntimeError("reader interrupted")

        with pytest.raises(RuntimeError, match="reader interrupted"):
            capture()
        assert decode_screenshot(raw) is not images[-1]
