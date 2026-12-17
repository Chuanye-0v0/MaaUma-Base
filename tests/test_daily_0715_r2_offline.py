"""Offline policy and transition checks. No transport, accounts or installed data."""
from pathlib import Path
import json
import re
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
DECK = "编成信息\n养成优俊少女\n协助卡\n活动加成总计\n关闭\n"
HUD = "养成\n目标\n体力\n回合\n跳过\n"


@pytest.fixture(scope="module")
def pacer_imports():
    with backend_imports(ROOT / "pacer/backend"):
        yield


@pytest.mark.parametrize("text,extra,stop", [
    (DECK + "[胡萝卜商店闹钟]", "", False),
    (DECK + "[假日宝石蓝]", "", False),
    ("第一红宝石", "", False),
    ("时钟之针", "", False),
    (HUD + "商店街", "", False),
    (HUD + "去商店街购买礼物", "", False),
    ("手纲小姐的建议\n可以在商店购买道具", "", False),
    ("手纲小姐的建议\n购买宝石\n确定", "", True),
    (HUD + "是否购买道具", "", True),
    (DECK + "使用宝石恢复TP\n确定", "", True),
    (DECK + "购买宝石", "", True),
    (HUD + "购买宝石\n确定\n取消", "", True),
    ("时钟之针\n使用时钟重新挑战", "", True),
    (DECK, "购买宝石\n确认", True),
    ("选择目标", "购买宝石\n确认", True),
])
def test_graph_exempts_only_cleared_terms(text, extra, stop, pacer_imports):
    from core.screen_text import analyze_screen_text, resource_terms_from_state
    from core.auto_trainer.screen_graph import ScreenGraph
    from core.auto_trainer.advance.plan_stage_screen_graph import _match_screen_graph

    graph = ScreenGraph.load(ROOT / "pacer/backend/config/auto_trainer_screen_graph.json")
    assert graph.nodes
    analysis = analyze_screen_text(text)
    state = {"screen_text": analysis, "ocr_text": extra}
    match, _ = _match_screen_graph(
        SimpleNamespace(re=re), SimpleNamespace(screen_graph=graph), Path("synthetic.png"),
        np.zeros((1280, 720, 3), np.uint8), state, analysis, {"training_menu_precheck": {}},
    )
    assert bool(resource_terms_from_state(state)) is stop
    assert (match["node_id"] == "resource_prompt") is stop


def test_home_with_stable_footer_but_blocking_modal(pacer_imports):
    from scripts.larc_ordinary_entry import _looks_like_global_home_screen

    rng = np.random.default_rng(142)
    frame = rng.integers(20, 80, size=(1280, 720, 3), dtype=np.uint8)
    frame[27:66, 162:207] = (30, 140, 220)
    frame[27:66, 405:453] = (210, 130, 40)
    frame[45:78, 365:395] = frame[44:78, 570:601] = (40, 180, 60)
    frame[78:124, 170:535] = 240
    frame[10:120, 590:710] = (40, 180, 60)
    frame[1160:1265, 255:465] = (215, 135, 35)
    frame[1160:1265, :250] = frame[1160:1265, 470:] = 240
    nav = "强化编成 主页 赛事 招募 养成 活动确认"
    assert _looks_like_global_home_screen(frame, nav)
    frame[300:945, 68:652] = rng.integers(210, 255, size=(645, 584, 3), dtype=np.uint8)
    frame[782:865, 335:526] = (40, 180, 60)
    assert not _looks_like_global_home_screen(frame, nav + " 取消 确定")


def friend_page(*, bottom=True, ready=False):
    actions = {"support_refresh": {}} if ready else {}
    if not bottom:
        actions["support_scroll"] = {}
    return dict(page="support_friend", actions=actions, support_refresh_cooling=not ready,
                support_rows=[{}, {}, {}], support_list_bottom=bottom)


@pytest.fixture(params=["backend", "pacer/backend/bridges/skills/backend"])
def daily_imports(request):
    with backend_imports(ROOT / request.param):
        yield


@pytest.mark.parametrize("bottom,count,ready,expected,waits", [
    (False, 0, False, "support_scroll", 0),
    (True, 12, False, None, 0),
    (True, 11, True, "support_refresh", 1),
    (True, 0, False, None, 20),
])
def test_wait_for_refresh_only_at_bottom(bottom, count, ready, expected, waits, daily_imports):
    from core.autonomous_training import runner

    device = Mock()
    device.context = dict(support_options={"borrow_card_id": 30114}, support_refreshes=count,
                          support_filters_applied=True)
    device.capture.side_effect = [friend_page(bottom=bottom)] + [friend_page(ready=ready)] * waits
    device.step.side_effect = RuntimeError("mock_action_recorded")
    stop = Mock()
    stop.is_set.return_value = stop.wait.return_value = False
    report = runner.AutonomousRunner(device, lambda event: None, stop).run("start")
    assert stop.wait.call_count == waits
    assert device.capture.call_count == waits + 1
    if expected:
        device.step.assert_called_once_with(expected, stop)
    else:
        device.step.assert_not_called()
        assert report["reason"] == ("requested_borrow_card_not_found" if count == 12
                                    else "support_refresh_not_ready")


def test_filter_cache_does_not_reset_budget(pacer_imports):
    from core.auto_trainer.cut_support_selection import SupportPreparation
    from core.autonomous_training import plant_support

    opts = dict(support_deck=1, borrow_card_id=30114, borrow_min_level=50, borrow_min_break=4)
    cache = {"verified": True, "signature": json.dumps(opts, sort_keys=True)}
    with patch.object(plant_support, "validate", return_value=opts):
        prep = SupportPreparation(SimpleNamespace(**opts), api=plant_support, ocr=object(), filter_cache=cache)
    frame = np.full((1280, 720, 3), 240, dtype=np.uint8)
    # Ordinary filtered list retains its twelve-refresh cap.
    for y in (217, 392, 567):
        cv2.rectangle(frame, (25, y), (678, y + 158), (255, 255, 255), -1)
    cv2.rectangle(frame, (632, 983), (671, 1030), (160, 160, 160), -1)
    tokens = [dict(text="选择好友协助卡", confidence=1.0, bbox=[200, 40, 500, 90])]
    prep.context.update(support_scrolls=plant_support.MAX_SCAN_SCROLLS, support_refreshes=11)
    with patch.object(plant_support, "card_details",
                      return_value={"card_id": 30134, "level": 50, "limit_break": 4}):
        assert prep.analyze(frame, tokens)["state"] == "wait"
        prep.context["support_refreshes"] = 12
        assert prep.analyze(frame, tokens)["reason"] == "requested_borrow_card_not_found"
        assert prep.context["support_refreshes"] == 12


def test_story_artwork_and_rotation(daily_imports):
    from core.story_event import banner

    for group in (banner.WHITELIST, banner.EXCLUDED_BANNERS):
        for keys in group.values():
            for key in keys:
                assert banner._template(key) is not None, key

    def observe_with_art(key, x=450, y=155):
        frame = np.zeros((1280, 720, 3), dtype=np.uint8)
        template = banner._template(key)
        h, w = template.shape[:2]
        frame[y:y+h, x:x+w] = template
        with patch.object(banner.PageIdentity, "home", return_value=True):
            return banner.observe_banner(cv2.imencode(".png", frame)[1].tobytes())

    story = observe_with_art("banner-xingweian-native")
    assert story.get("banner_id") == "xingweian"
    assert set(story["actions"]) == {"event_banner"}
    for result in (observe_with_art("banner-limited-legend-king-halo-20261216"),
                   observe_with_art("banner-limited-legend-header", 394, 148)):
        assert result.get("banner_excluded") == "limited_legend"
        assert set(result["actions"]) == {"next_banner"}


def test_refresh_cooling_rechecks_selection_and_stops_without_tapping(daily_imports):
    from core.autonomous_training import runner

    for cancelled in (True, False):
        device, stop = Mock(), Mock()
        device.context = dict(support_options={"borrow_card_id": 30114}, support_filters_applied=True)
        found = friend_page()
        found["actions"]["support_select_friend"] = {"point": [123, 456]}
        device.capture.side_effect = [friend_page(), found]
        device.step.side_effect = RuntimeError("mock_action_recorded")
        stop.is_set.return_value = False
        stop.wait.return_value = cancelled
        result = runner.AutonomousRunner(device, lambda event: None, stop).run("start")
        if cancelled:
            assert result["reason"] == "operator_stop"
            device.step.assert_not_called()
        else:
            device.step.assert_called_once_with("support_select_friend", stop)
