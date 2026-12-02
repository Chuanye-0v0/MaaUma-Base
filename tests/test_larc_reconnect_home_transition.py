"""Bounded read-only handling of a fading home during existing-career reconnect."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import pytest


_BACKEND = Path(os.environ.get("MAAUMA_PACER_BACKEND_DIR") or
                Path(__file__).resolve().parents[1] / "pacer" / "backend")
sys.path.insert(0, str(_BACKEND.resolve()))

from core.auto_trainer.frame_safety import FrameSafetyAnalyzer, FormalActionSafetyGate
from core.auto_trainer.global_home_layout import (
    global_home_portal_point, has_blocking_home_overlay, home_layout_anchors,
)
from core.auto_trainer.safe_advance import SafeAdvanceExecutor, SafeAdvancePlanner
from core.screen_text import analyze_screen_text
from scripts.larc_same_account_reconnect import (
    HOME_TRANSITION_WAITS, ReconnectPlanner, reconnect_existing_career,
)


FADE_TEXT = "团队一等级\n86/100\n菜单\n强化编成\n剧情\n招募\n主页\n赛事"
STABLE_TEXT = FADE_TEXT + "\nRP\n经典级12月上半月\n养成"
MODAL_TEXT = "继续养成\n经典级12月上半月\n取消\n继续"
CONNECTING_TEXT = STABLE_TEXT + "\n连接中"
READY_TEXT = "经典级12月上半月\n目标\n体力\n训练\n还剩2回合"


def home(*, portal):
    # Textured scenery, fixed top HUD and five-tab footer. Only the career
    # portal is absent in the fade frame; no actual game asset is embedded.
    rng = np.random.default_rng(86)
    img = rng.integers(55, 175, (1280, 720, 3), dtype=np.uint8)
    img[20:140, 0:130] = (220, 110, 40)
    img[:155, 146:590] = (225, 225, 225)
    img[10:140, 580:720] = (55, 180, 80)
    img[1152:1267, :] = (235, 235, 235)
    img[1152:1267, 252:468] = (220, 110, 40)
    if portal:
        img[1040:1120, 440:670] = (45, 180, 70)
    assert all(home_layout_anchors(img))
    assert bool(global_home_portal_point(img)) == portal
    assert not has_blocking_home_overlay(img)
    return img


def fake_base_plan(self, path, **kwargs):
    text = kwargs.get("visible_text")
    # A resource stop with the original text must never be reclassified by
    # changing to a second OCR pass without that evidence.
    assert text is not None, "unexpected text-free replan"
    evidence = {"screen_text": analyze_screen_text(text)}
    if text == STABLE_TEXT:
        return self._tap_decision("enter_training_from_home", "safe_advance.home_training",
                                  (550, 1080), evidence=evidence)
    if text == MODAL_TEXT:
        return self._tap_decision("continue_training_modal", "safe_advance.continue_training",
                                  (520, 900), evidence=evidence)
    if text == CONNECTING_TEXT:
        # Reproduce the variant where the planner calls home unrecognized
        # instead of resource_prompt even though the packet retains labels.
        return self._stop("common_career_page_unrecognized", evidence=evidence)
    if text == READY_TEXT:
        return self._stop("ready_main_menu", evidence=evidence)
    return self._stop("resource_prompt", evidence=evidence)


def replay(tmp_path, frames, texts, **kwargs):
    class Replay:
        index = -1

        def connect(self):
            return True

        def screenshot(self, path):
            self.index += 1
            frame = frames[self.index]
            assert cv2.imwrite(path, frame)
            return frame.copy()

    adb = Replay()
    analyzer = FrameSafetyAnalyzer(text_reader=lambda _path: texts[adb.index])
    executor_frames, taps = [], []

    class Executor:
        def __init__(self, *, planner, **_kwargs):
            self.planner = planner

        def run_once(self, *, screenshot_path, allow_enter_training_from_global_home, **kw):
            executor_frames.append(adb.index)
            packet = analyzer.analyze(screenshot_path)
            decision = self.planner.plan(screenshot_path, scenario="larc", visible_text=packet.visible_text,
                allow_enter_training_from_global_home=allow_enter_training_from_global_home)
            assert decision["reason"] not in HOME_TRANSITION_WAITS
            if decision["action"] == "tap":
                taps.append(decision["tap"]["coordinate_name"])
                if decision["reason"] == "enter_training_from_home":
                    assert kw["expected_action_id"] == "safe_advance.home_training"
            return {"performed": decision["action"] in {"tap", "wait"},
                    "tap_performed": decision["action"] == "tap", "decision": decision,
                    "reason": decision["reason"], "frame_safety": packet.to_dict()}

    ctx = SimpleNamespace(root=tmp_path, run_id="offline", port=5555,
                          progress={"device": "127.0.0.1:5555"}, screen_reader=analyzer)
    with patch.object(SafeAdvancePlanner, "plan", fake_base_plan):
        report = reconnect_existing_career(ctx, tmp_path / "reconnect", executor_factory=Executor,
            require_existing_career=True, allow_bilibili_sdk_terms=False, adb=adb,
            sleep_fn=lambda _seconds: None, **kwargs)
    return report, executor_frames, taps


def test_fade_and_already_submitted_continue_are_read_only(tmp_path):
    fade, stable = home(portal=False), home(portal=True)
    neutral = np.full_like(fade, 130)
    report, frames, taps = replay(tmp_path, [fade, stable, neutral, stable, stable, neutral],
        [FADE_TEXT, STABLE_TEXT, MODAL_TEXT, CONNECTING_TEXT, STABLE_TEXT, READY_TEXT],
        title_start_submitted=True)
    assert report["ok"] and not report["new_career_started"] and not report["tp_start_submitted"]
    assert taps == ["safe_advance.home_training", "safe_advance.continue_training"]
    assert frames == [1, 2, 5]  # no executor call, even a planning pass, on home transition frames
    for index, reason in ((0, "reconnect_home_fade_wait"), (3, "reconnect_home_continue_wait"),
                          (4, "reconnect_home_continue_wait")):
        record = report["records"][index]
        assert record["reason"] == reason and record["performed"] is False
        assert record["decision"]["action"] == "wait" and "tap" not in record["decision"]
        assert record["frame_safety"]["dangerous"] is True
        assert "招募" in record["frame_safety"]["resource_terms"]


@pytest.mark.parametrize("reason_text,overlay,expected", [
    (FADE_TEXT + "\nTP不足\n购买\n使用胡萝卜", False, "resource_prompt"),
    (FADE_TEXT + "\n取消\n确定", False, "resource_prompt"),
    (FADE_TEXT, True, "resource_prompt"),
    (FADE_TEXT + "\n选择账号\n验证码", False, "reconnect_manual_account_login_required"),
    (FADE_TEXT + "\n已在其他设备登录", False, "account_login_conflict"),
])
def test_real_blockers_are_not_replanned_or_treated_as_home_fade(tmp_path, reason_text, overlay, expected):
    frame = home(portal=False)
    if overlay:
        frame[410:920, 55:670] = (245, 245, 245)
        assert has_blocking_home_overlay(frame)
    report, frames, taps = replay(tmp_path, [frame], [reason_text],
                             title_start_submitted=True, continue_training_submitted=True)
    assert not report["ok"] and report["reason"] == expected
    assert frames == [] and taps == []


def test_home_wait_requires_recorded_navigation_and_is_bounded(tmp_path):
    frame = home(portal=False)
    report, _, taps = replay(tmp_path, [frame], [FADE_TEXT])
    assert report["reason"] == "resource_prompt" and not taps
    repeat = tmp_path / "repeat"
    repeat.mkdir()
    report, frames, taps = replay(repeat, [frame] * 30, [FADE_TEXT] * 30,
                                  title_start_submitted=True)
    assert report["reason"] == "reconnect_observation_limit" and not report["ok"]
    assert not frames and not taps and len(report["records"]) == 30


def test_explicit_prior_continue_does_not_require_title_click(tmp_path):
    frame = home(portal=True)
    neutral = np.full_like(frame, 130)
    report, frames, taps = replay(tmp_path, [frame, neutral], [CONNECTING_TEXT, READY_TEXT],
                                  continue_training_submitted=True)
    assert report["ok"] and frames == [1] and not taps


def test_stable_home_resource_labels_use_only_exact_existing_executor_scope(tmp_path):
    frame = home(portal=True)
    path = tmp_path / "stable.png"
    assert cv2.imwrite(str(path), frame)
    planner = ReconnectPlanner(require_existing_career=True)
    planner.title_start_submitted = True

    def force_resource_stop(self, _path, **kwargs):
        assert kwargs.get("visible_text") is not None
        return self._stop("resource_prompt", evidence={"screen_text": analyze_screen_text(kwargs["visible_text"])})

    with patch.object(SafeAdvancePlanner, "plan", force_resource_stop):
        packet = FrameSafetyAnalyzer(text_reader=lambda _path: STABLE_TEXT).analyze(path)
        decision = planner.plan(path, scenario="larc", visible_text=packet.visible_text,
                                allow_enter_training_from_global_home=True)
        assert decision["action"] == "tap" and decision["reason"] == "enter_training_from_home"
        assert (decision["tap"]["x"], decision["tap"]["y"]) == global_home_portal_point(frame)
        assert packet.dangerous and decision["evidence"]["screen_text"]["dangerous"]
        assert not FormalActionSafetyGate().evaluate(packet, decision).allowed
        scoped = SafeAdvanceExecutor._scope_global_home_training_navigation_packet(
            packet, decision, path, expected_action_id="safe_advance.home_training")
        assert FormalActionSafetyGate().evaluate(scoped, decision).allowed
        # No date: despite a visible portal, do not submit a possible new career.
        missing_date = planner.plan(path, scenario="larc", visible_text=FADE_TEXT,
                                    allow_enter_training_from_global_home=True)
        assert missing_date["action"] == "wait"
        assert missing_date["reason"] == "reconnect_home_fade_wait"
