"""Portrait overlay waits use fake frames and clocks. Never start a controller."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import global_home_layout
        from core.career_runtime import device, portrait, screen, stalls
        from core.uaf_cn import training
        yield SimpleNamespace(**locals())


def strip(*, y=20, stamp=True, border=True):
    # The task text and underlying game screen are deliberately unrelated to UAF.
    frame = np.full((1280, 720, 3), (190, 113, 20), np.uint8)
    frame[y:y+80, 25:695] = (245, 242, 241)
    if border:
        frame[y:y+2, 25:695] = frame[y+78:y+80, 25:695] = (100, 85, 110)
    frame[y+29:y+42, 185:499] = (42, 74, 87)
    if stamp:
        cv2.circle(frame, (652, y+41), 31, (121, 25, 244), -1)
    return frame


def fake(api, frames):
    dev = api.device.Device.__new__(api.device.Device)
    dev.serial = "offline"
    dev.log = Mock()
    dev.action_count = 7
    dev.size = None
    dev.last_frame = None
    dev.capture_backend = "mumu-ipc"
    dev._grab_raw_frame = Mock(side_effect=frames)
    dev._run = Mock(side_effect=AssertionError("no input while clearing a banner"))
    dev._skip_landscape = Mock(side_effect=AssertionError("no landscape input"))
    return dev


@pytest.mark.parametrize("offset", [-8, -4, 0, 4, 8])
@pytest.mark.parametrize("scale", [1, 2])
def test_strip_uses_geometry_not_text_or_resolution(api, offset, scale):
    covered = strip(y=20+offset)
    clear = np.zeros_like(covered)
    if scale == 2:
        covered = cv2.resize(covered, (1440, 2560))
        clear = cv2.resize(clear, (1440, 2560))
    dev = fake(api, [covered, clear])
    frame = dev.capture()
    assert frame.shape == (1280, 720, 3) and frame is dev.last_frame
    assert not frame.any() and dev.action_count == 7
    assert dev._grab_raw_frame.call_count == 2
    dev.log.wait.assert_called_once_with(api.device._BANNER_INTERVAL)


@pytest.mark.parametrize("kind", ["blank", "no_stamp", "pink_dialog", "pink_only", "small_icon", "different_row"])
def test_clean_and_near_miss_have_no_extra_reads_or_waits(api, kind):
    im = strip(stamp=kind != "no_stamp", border=kind != "pink_dialog")
    if kind == "blank":
        im[:] = 255
    if kind == "pink_only":
        im[:, :605] = (250, 90, 55)
    if kind == "small_icon":
        im[23:97, 610:700] = 255
        cv2.circle(im, (650, 70), 10, (130, 25, 254), -1)
    if kind == "different_row":
        im = np.roll(im, 230, axis=0)
    dev = fake(api, [im])
    assert dev.capture() is im and dev.last_frame is im
    dev.log.wait.assert_not_called()
    dev.log.event.assert_not_called()
    dev._grab_raw_frame.assert_called_once_with()
    if kind == "pink_dialog":
        # The global-home detector has independent navigation anchors.
        assert api.global_home_layout.has_completion_banner(im)


def test_ordinary_capture_never_converts_full_frame(api, monkeypatch):
    dev = fake(api, [np.zeros((1280,720,3),np.uint8)])
    monkeypatch.setattr(cv2, "cvtColor", Mock(side_effect=AssertionError("unexpected conversion")))
    dev.capture(.35)
    dev.log.wait.assert_called_once_with(.35)
    dev._grab_raw_frame.assert_called_once_with()


@pytest.mark.parametrize("heading", ["养成", "训练", "赛事一览", "商量内容确认"])
def test_reobserve_before_ocr_even_when_screen_underneath_changes(api, heading):
    clear = np.zeros((1280,720,3),np.uint8)
    dev = fake(api, [strip(), strip(y=16), clear])
    career = api.portrait.PortraitCareer.__new__(api.portrait.PortraitCareer)
    career.dev, career.log, career.state = dev, dev.log, {"turn": 10}
    career.eyes = SimpleNamespace(scan=Mock(return_value={"tokens": [
        dict(text=heading, confidence=1., bbox=[20,10,115,43])]}))
    p = career.page(0)
    assert p.im is clear and p.text == heading
    career.eyes.scan.assert_called_once_with(clear)
    assert dev.banner_epoch == 1 and dev.action_count == 7
    assert [c.args[0] for c in dev.log.event.call_args_list] == [
        "header-banner-wait", "header-banner-cleared"]


def test_never_dismiss_or_accept_purchase_on_new_frame(api):
    clear = np.zeros((1280,720,3),np.uint8)
    dev = fake(api, [strip(), clear])
    career = api.portrait.PortraitCareer.__new__(api.portrait.PortraitCareer)
    career.dev, career.log, career.state = dev, dev.log, {"turn": 10}
    career.eyes = SimpleNamespace(scan=Mock(return_value={"tokens": [
        dict(text="充值", confidence=1., bbox=[280,460,432,502])]}))
    with pytest.raises(api.screen.Halt):
        career.page(0)
    career.eyes.scan.assert_called_once_with(clear)
    dev._run.assert_not_called()


def test_training_direct_capture_uses_only_fresh_frame(api, monkeypatch):
    clear = np.zeros((1280,720,3),np.uint8)
    dev = fake(api, [strip(), clear])
    pilot = api.training.Training()
    pilot.dev, pilot.log = dev, dev.log
    pilot.eyes = Mock()
    pilot.eyes.preview.return_value = dict(risk=0, gain=[1]*6, level_gain=4)
    frame, tab = pilot.wait_preview(4, wait=0)
    assert frame is clear and tab["risk"] == 0
    pilot.eyes.preview.assert_called_once_with(clear, 4)
    pilot.eyes.scan.assert_not_called()


def test_banner_timeout_cannot_refresh_its_own_budget_or_authorize_a_tap(api):
    covered = strip()
    dev = fake(api, [covered] * (1 + api.device._BANNER_READS))
    dev.last_frame = np.zeros_like(covered)
    with pytest.raises(api.screen.Halt, match="持续遮挡"):
        dev.capture()
    assert dev._grab_raw_frame.call_count == 1 + api.device._BANNER_READS
    assert dev.last_frame is None and dev.action_count == 7
    dev.log.shot.assert_called_once_with(covered, "header-banner-timeout")
    with pytest.raises(api.screen.Hold, match="没有当前画面"):
        dev.tap("not-authorized", 360, 620)


def test_banner_deadline_includes_capture_time(api, monkeypatch):
    dev = fake(api, [strip(), strip()])
    clock = SimpleNamespace(now=1.)
    monkeypatch.setattr(api.device, "time", SimpleNamespace(monotonic=lambda: clock.now))
    dev.log.wait.side_effect = lambda _: setattr(clock, "now", clock.now+6)
    with pytest.raises(api.screen.Halt):
        dev.capture()
    assert dev._grab_raw_frame.call_count <= 2 and dev.last_frame is None


@pytest.mark.parametrize("stop", ["before_read", "after_read", "landscape", "resize"])
def test_abort_while_covered_has_no_side_effect(api, stop):
    next_frame = np.zeros((720,1280,3) if stop == "landscape" else (2560,1440,3),np.uint8)
    dev = fake(api, [strip(), next_frame])
    if stop == "before_read":
        dev.log.wait.side_effect = api.screen.Halt("paused")
    if stop == "after_read":
        dev.log.check.side_effect = api.screen.Halt("paused")
    with pytest.raises(api.screen.Halt):
        dev.capture()
    assert dev.last_frame is None
    assert dev._grab_raw_frame.call_count == (1 if stop == "before_read" else 2)
    dev._skip_landscape.assert_not_called()
    dev._run.assert_not_called()


def test_watchdog_probe_still_gets_raw_frame(api):
    im = strip()
    dev = fake(api, [im])
    assert dev.capture(.75, allow_landscape_skip=False) is im
    dev.log.wait.assert_called_once_with(.75)
    dev._grab_raw_frame.assert_called_once_with()


def test_hidden_movement_breaks_stall_interval_even_if_underlying_pixels_match(api, monkeypatch):
    im = np.zeros((1280,720,3),np.uint8)
    dev = fake(api, [im, strip(), im, im])
    monitor = api.stalls.PortraitWatch(SimpleNamespace(dev=dev))
    clock = SimpleNamespace(now=0.)
    monkeypatch.setattr(api.stalls, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monitor.observe(api.screen.Page(dev.capture(), {}))
    assert monitor.watch.since == 0
    clock.now = 3.
    monitor.observe(api.screen.Page(dev.capture(), {}))
    assert monitor.watch.since == 3
    clock.now = 4.
    monitor.observe(api.screen.Page(dev.capture(), {}))
    assert monitor.watch.since == 3