"""JJC transitions use current observations without a race or resource input."""
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest


@pytest.fixture(params=["backend", "pacer/backend/bridges/skills/backend"])
def api(request, monkeypatch):
    from _backend_isolation import backend_imports

    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core.jjc import live
        yield live


def results_frame(*, ready=False):
    image = np.zeros((1280, 720, 3), np.uint8)
    # Bright gap between the event title and the first result row.
    image[105:150] = 245
    image[20:97, 185:535] = (35, 200, 150)
    if ready:
        image[1070:1160, 230:490] = (40, 210, 85)
    raw = cv2.imencode(".png", image)[1].tobytes()
    return raw, image


def label(text, width=160, height=42):
    return [([[15, 10], [width, 10], [width, height], [15, height]], text, .98)], None


@pytest.mark.parametrize("leaving", [False, True])
def test_results_animation_uses_only_title_and_never_taps(api, tmp_path, leaving):
    raw, _ = results_frame()
    device = api.JjcDevice.__new__(api.JjcDevice)
    device.endpoint, device.output_dir = "127.0.0.1:65535", tmp_path
    device.command = Mock(return_value=raw)
    device.ocr = Mock(return_value=label("赛事结束"))
    device._playback = not leaving
    device._settlement = device._leaving_results = leaving
    with patch.object(api, "observe_loading_fast", return_value=None), \
            patch.object(api, "read_tokens", side_effect=AssertionError("full OCR")), \
            patch.object(api, "observe_summary_fast", side_effect=AssertionError("summary OCR")):
        result = device.capture()
    assert result["page"] == "results"
    assert result["actions"] == result["navigation_actions"] == {}
    assert result["rp"] is None
    device.command.assert_called_once_with("-s", device.endpoint, "exec-out", "screencap", "-p")
    assert device.ocr.call_count == 1
    assert device.ocr.call_args.args[0].shape[:2] == (65, 220)


def test_results_ready_still_requires_a_readable_button(api):
    raw, image = results_frame(ready=True)
    ocr = Mock(side_effect=[label("赛事结束"), label("继续", 300, 100)])
    ready = api.observe_results_fast(raw, image, ocr)
    assert set(ready["actions"]) == {"continue_results"}
    ocr = Mock(side_effect=[label("赛事结束"), label("关闭")])
    assert api.observe_results_fast(raw, image, ocr) is None


def test_overlay_or_different_page_does_not_claim_results(api):
    raw, image = results_frame()
    assert api.observe_results_fast(raw, image, Mock(return_value=label("团队竞技场"))) is None
    dark = image // 2
    assert api.observe_results_fast(cv2.imencode(".png", dark)[1].tobytes(), dark,
                                    Mock(return_value=label("赛事结束"))) is None


def test_loading_takes_precedence_while_leaving_results(api, tmp_path):
    raw, _ = results_frame()
    device = api.JjcDevice.__new__(api.JjcDevice)
    device.endpoint, device.output_dir = "127.0.0.1:65535", tmp_path
    device.command = Mock(return_value=raw)
    device.ocr = Mock()
    device._settlement = device._leaving_results = True
    loading = dict(page="loading", actions={}, frame_sha256="offline")
    with patch.object(api, "observe_loading_fast", return_value=loading), \
            patch.object(api, "observe_results_fast", side_effect=AssertionError("unexpected probe")):
        assert device.capture()["page"] == "loading"
