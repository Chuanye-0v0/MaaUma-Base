"""Offline UAF tab timeout. Fake video, fake time, no emulator or processes."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.career_runtime import portrait, screen, stalls
        from core.uaf_cn import training
        yield SimpleNamespace(**locals())


def labels(*words):
    return {"tokens": [dict(text=word, confidence=.98, bbox=[x, y, x+6, y+6]) for word, x, y in words]}


def tab(slot):
    return dict(slot=slot, selected=True, color="red", colors=["red"]*5,
                gain=[1]*6, level_gain=5, risk=0)


@pytest.fixture
def case(api, monkeypatch):
    menu = np.zeros((1280, 720, 3), np.uint8)
    frozen = menu.copy()
    frozen[0, 0] = 130
    ctx = SimpleNamespace(now=0., mode="preview", old=3, after=76, before=76, frozen=frozen,
                          source=tab(3), moved=False, reads=0, return_slot=3, stale=False)
    ctx.words = [("训练", 34, 18), ("返回", 91, 1221), ("失败率", 450, 936), ("快定", 480, 1130)]
    monkeypatch.setattr(api.stalls, "time", SimpleNamespace(monotonic=lambda: ctx.now))

    class Session(api.training.Training, api.portrait.PortraitCareer):
        scenario = "uaf"

        def run_label(self):
            return "offline"

        def save(self, **changes):
            self.state.update(changes)

        def _finish(self, page):
            return api.portrait.NEXT_HANDLER

        def home_visible(self, page):
            return page.has("^养成$")

        def _active_turn(self, page):
            assert self.home_visible(page)
            if self.dev.restart_game.called:
                return "fresh route"
            if ctx.mode == "preview":
                self.gather(76)
            elif ctx.mode == "choose":
                self.execute_choice(dict(board=dict(turn=76), tabs=[tab(s) for s in range(5)],
                                         decision=dict(index=4)), ctx.source)
            else:
                # Rechecking the already-selected slot and consultation receipt
                # checks are not tab switches, even with a stale prev value.
                self.prev = ctx.mode
                self.wait_preview(4, proof=["red"]*5)
            raise AssertionError("old stack must not run after a failed switch")

        def route(self, page):
            raise AssertionError("unexpected route")

        handle_options = story = route

    c = ctx.host = Session()
    c.plan = {"uaf_restart_on_stall": True, "max_risk": 28}
    c.state = dict(entered=True, turn=76, key="same run", actions=[{"turn": 75}])
    c.prev = None
    c.repeats = 0
    c.log = Mock()
    c.dev = Mock(serial="127.0.0.1:12345", size=(720, 1280))
    c.dev.tap.side_effect = lambda *args: setattr(c.dev, "last_frame", None)
    c.dev.read_adb_frame.return_value = frozen
    c.eyes = Mock()
    c.eyes.scan.side_effect = lambda im: labels(*ctx.words) if im is frozen else labels(("养成", 28, 17))
    c.eyes.read.side_effect = lambda im, boxes: ["训练", "神速空手道" if c.prev == "train-menu" else "巨力投掷"]
    c.eyes.hud.side_effect = lambda im: dict(turn=ctx.before if im is frozen else ctx.after, race_day=False)

    def capture(delay, *, allow_landscape_skip=True):
        ctx.now += delay
        image = menu if c.prev is None or c.dev.restart_game.called else frozen
        if not allow_landscape_skip and ctx.moved:
            image = image.copy()
            image[1, 2, 0] += 1
        c.dev.last_frame = menu if ctx.stale else image
        return image

    def read_tab(im, slot, *, with_cards=True):
        if not with_cards:
            return tab(ctx.return_slot)
        if slot == 4:
            ctx.reads += 1
            return None
        return ctx.source if slot == ctx.old else tab(slot)

    c.eyes.preview.side_effect = read_tab
    c.dev.capture.side_effect = capture
    return ctx


def inputs(c):
    return [call.args[0] for call in c.dev.tap.call_args_list]


@pytest.mark.parametrize("mode", ["preview", "choose"])
def test_verified_stale_tab_unwinds_restarts_once_and_validates_same_date(case, mode):
    c = case.host
    case.mode = mode
    assert c.run() == "fresh route"
    assert case.reads == 9
    expected = ["train-menu", "preview-stamina", "preview-power", "preview-guts"] if mode == "preview" else []
    assert inputs(c) == expected + [mode + "-wisdom"]
    assert c.state["stall_restart"] == dict(action=mode + "-wisdom", seconds=30, status="resumed", turn=76)
    assert c.state["actions"] == [{"turn": 75}] and c.state["key"] == "same run"
    assert c.state["turn"] == 76 and not c.state.get("pending") and not c._align_resume
    c.dev.restart_game.assert_called_once_with()
    assert c.dev.read_adb_frame.call_count == 2
    checks = [call for call in c.dev.capture.call_args_list if call.args == (.75,)]
    assert len(checks) == 40 and all(call.kwargs == {"allow_landscape_skip": False} for call in checks)


@pytest.mark.parametrize("reason", [
    "off", "used", "move", "adb", "modal", "unknown", "pending", "race", "conversion", "converted",
    "locked", "unselected", "stale", "already-target", "date", "choose-wisdom", "preview-wisdom",
    "consult-confirm", "execute-wisdom",
])
def test_no_guess_or_repeated_training_input(api, case, reason):
    c = case.host
    if reason == "off":
        c.plan["uaf_restart_on_stall"] = False
    elif reason == "used":
        c.state["stall_restart"] = {"status": "requested"}
    elif reason == "move":
        case.moved = True
    elif reason == "adb":
        c.dev.read_adb_frame.return_value = np.zeros_like(case.frozen)
    elif reason == "modal":
        case.words.append(("是否进行商量", 132, 433))
    elif reason == "unknown":
        case.words = [("返回", 91, 1221)]
    elif reason in ("pending", "race", "conversion"):
        c.state[reason] = dict(turn=76)
    elif reason == "converted":
        c.state["converted_turn"] = 76
    elif reason == "locked":
        case.source["restricted_slots"] = (0, 1, 2, 4)
    elif reason == "unselected":
        case.source["selected"] = False
    elif reason == "stale":
        case.stale = True
    elif reason == "already-target":
        case.return_slot = 4
    elif reason == "date":
        case.before = 75
    else:
        case.mode = reason
    with pytest.raises(api.screen.Hold, match="独立截图" if reason == "adb" else "训练预览尚未打开"):
        c.run()
    assert case.reads == 9
    assert inputs(c).count("preview-wisdom") == (1 if case.mode == "preview" else 0)
    c.dev.restart_game.assert_not_called()
    if reason not in ("adb", "move"):
        c.dev.read_adb_frame.assert_not_called()
    if reason in ("off", "used"):
        assert c.eyes.scan.call_count == 1 and case.now < 5


def test_restart_does_not_adopt_a_different_turn(api, case):
    case.after = 77
    c = case.host
    with pytest.raises(api.screen.Hold, match="训练日期"):
        c.run()
    c.dev.restart_game.assert_called_once_with()
    assert c.state["stall_restart"]["status"] == "launched"
    assert c.state["turn"] == 76 and not c._align_resume
    assert inputs(c).count("preview-wisdom") == 1
