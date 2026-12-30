"""Unit tests for UAF infirmary (clinic_bright) auto-cure interception & confirmation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.screen import Page
from core.uaf_cn import pilot as pilot_mod
from core.uaf_cn.policy import assemble_board

FRAME_46 = BACKEND.parent / "runs" / "uaf-cn" / "16384-20261225-230930-782" / "frames" / "000364-home-46.jpg"


def _make_home_page(has_outing: bool = True) -> Page:
    tokens = [
        {"text": "养成", "bbox": [10, 10, 80, 40], "confidence": 0.99},
        {"text": "训练", "bbox": [324, 997, 395, 1036], "confidence": 0.99},
        {"text": "技能", "bbox": [567, 998, 639, 1037], "confidence": 0.99},
        {"text": "医务室", "bbox": [60, 1137, 151, 1175], "confidence": 0.99},
        {"text": "比赛", "bbox": [572, 1138, 638, 1178], "confidence": 0.99},
    ]
    if has_outing:
        tokens.append({"text": "外出", "bbox": [243, 1136, 308, 1173], "confidence": 0.99})
    return Page(np.zeros((1280, 720, 3), dtype=np.uint8), {"tokens": tokens})


def _make_host(state: dict, hud: dict, plan: dict | None = None):
    page = _make_home_page()
    host = NS(
        state=dict(state),
        plan=dict(plan or {"goals": [23, 35, 47, 59, 71, 73, 75, 77], "schedule": {}}),
        log=Mock(),
        tap=Mock(),
        mark_action=Mock(),
        open_race=Mock(),
        observe=Mock(return_value=({"board": {}}, {})),
        execute_choice=Mock(),
        inspect_home=Mock(return_value=(page, dict(hud))),
        advance=Mock(),
        start_deck_inspection=Mock(return_value=False),
        before_action=Mock(return_value=False),
        meet_screen=Mock(return_value=False),
        race_screen=Mock(return_value=False),
    )

    def _save(**kw):
        host.state.update(kw)

    host.save = _save
    return host, page


class TestUafInfirmaryAutoCure(unittest.TestCase):
    def test_assemble_board_syncs_clinic_bright_to_bad_skin(self) -> None:
        tabs = [
            {
                "slot": i,
                "color": "blue",
                "risk": 0,
                "gain": [10, 0, 0, 0, 0, 5],
                "level_gain": 5,
                "stats": [600, 500, 500, 400, 500, 500],
                "cards": [],
                "consults": 1,
                "stat_caps": [1600, 1400, 1400, 1400, 1400],
            }
            for i in range(5)
        ]
        hud = {
            "turn": 46,
            "vital": 62,
            "max_vital": 113,
            "stats": [600, 500, 500, 400, 500, 500],
            "mood": 1,
            "consultation_remaining": 1,
            "heat_remaining": [0, 0, 3],
            "friend_badge": True,
            "clinic_bright": True,
        }
        grid = [[60, 55, 53, 53, 68], [34, 25, 35, 28, 34], [91, 41, 54, 42, 36]]
        plan = {"uma_id": 103202, "mode": "parent", "goals": [23, 35, 47, 59, 71, 73, 75, 77], "schedule": {}, "deck": []}
        board = assemble_board(plan, {"bad_skin": False, "outings": 4}, hud, tabs, grid)
        self.assertTrue(board["bad_skin"])
        self.assertFalse(board["legal_controls"]["infirmary"])

    def test_home_taps_infirmary_on_clinic_bright(self) -> None:
        hud = {
            "turn": 46,
            "date": "经典级12月上半月",
            "vital": 62,
            "mood": 1,
            "race_day": False,
            "friend_badge": True,
            "clinic_bright": True,
            "totals": [289, 156, 264],
        }
        grid = [[60, 55, 53, 53, 68], [34, 25, 35, 28, 34], [91, 41, 54, 42, 36]]
        state = {"turn": 46, "outings": 4, "tracked_grid": grid}
        host, page = _make_host(state, hud)
        with patch.object(pilot_mod, "due_race", return_value=None):
            self.assertTrue(pilot_mod.Pilot.home(host, page))
        host.observe.assert_not_called()
        host.mark_action.assert_called_once_with(46, "infirmary", next_grid=grid)
        host.tap.assert_called_once_with("infirmary", (115, 1122))
        self.assertTrue(host.state["bad_skin"])

    def test_home_prefers_ryoka_3rd_outing_when_available(self) -> None:
        hud = {
            "turn": 44,
            "date": "经典级11月上半月",
            "vital": 58,
            "mood": 2,
            "race_day": False,
            "friend_badge": True,
            "clinic_bright": True,
            "totals": [260, 150, 220],
        }
        host, page = _make_host({"turn": 44, "outings": 2}, hud)
        with patch.object(pilot_mod, "due_race", return_value=None):
            self.assertTrue(pilot_mod.Pilot.home(host, page))
        host.mark_action.assert_not_called()
        host.observe.assert_not_called()
        host.tap.assert_called_once_with("outing-menu", (279, 1122))
        self.assertEqual(host.state["outing_requested"], 44)
        self.assertTrue(host.state["bad_skin"])

    def test_home_skips_infirmary_for_last_day_12_win_rescue(self) -> None:
        hud = {
            "turn": 46,
            "date": "经典级12月上半月",
            "vital": 62,
            "mood": 1,
            "race_day": False,
            "friend_badge": False,
            "clinic_bright": True,
            "totals": [150, 120, 130],
        }
        # Only 10 cells >= 30 (cut for meet 47 is 30) -> must skip infirmary and rescue 12 wins.
        grid = [[40, 40, 40, 40, 40], [40, 40, 28, 28, 28], [40, 40, 40, 20, 20]]
        host, page = _make_host({"turn": 46, "outings": 4, "tracked_grid": grid}, hud)
        with patch.object(pilot_mod, "due_race", return_value=None):
            self.assertTrue(pilot_mod.Pilot.home(host, page))
        host.mark_action.assert_not_called()
        host.observe.assert_called_once()

    def test_home_turn_66_plus_respects_mood_threshold(self) -> None:
        hud_ok = {
            "turn": 68, "date": "高级11月上半月", "vital": 70, "mood": 4,
            "race_day": False, "friend_badge": False, "clinic_bright": True,
        }
        host_ok, page_ok = _make_host({"turn": 68, "outings": 5}, hud_ok)
        with patch.object(pilot_mod, "due_race", return_value=None):
            pilot_mod.Pilot.home(host_ok, page_ok)
        host_ok.observe.assert_called_once()

        hud_low = dict(hud_ok, mood=2)
        host_low, page_low = _make_host({"turn": 68, "outings": 5}, hud_low)
        with patch.object(pilot_mod, "due_race", return_value=None):
            pilot_mod.Pilot.home(host_low, page_low)
        host_low.observe.assert_not_called()
        host_low.mark_action.assert_called_once_with(68, "infirmary", next_grid=None)
        host_low.tap.assert_called_once_with("infirmary", (115, 1122))

    def test_route_confirms_infirmary_modal_and_clears_bad_skin(self) -> None:
        im = np.zeros((1280, 720, 3), dtype=np.uint8)
        im[810:860, 470:570] = (40, 220, 80)  # bright green button around (518, 835)
        page = Page(
            im,
            {
                "tokens": [
                    {"text": "医务室确认", "bbox": [240, 390, 480, 430], "confidence": 0.99},
                    {"text": "是否前往医务室？", "bbox": [180, 560, 540, 600], "confidence": 0.99},
                    {"text": "确定", "bbox": [460, 815, 580, 855], "confidence": 0.99},
                ]
            },
        )
        host = NS(
            state={"turn": 46, "pending": {"turn": 46, "action": "infirmary"}, "bad_skin": True},
            plan={},
            tap=Mock(),
            log=Mock(),
            meet_screen=Mock(return_value=False),
            race_screen=Mock(return_value=False),
        )
        host.save = lambda **kw: host.state.update(kw)
        self.assertTrue(pilot_mod.Pilot.route(host, page))
        host.tap.assert_called_once_with("infirmary-confirm", (518, 835), limit=1)
        self.assertFalse(host.state["bad_skin"])

    def test_live_frame_000364_triggers_infirmary(self) -> None:
        if not FRAME_46.is_file():
            self.skipTest("live frame not present in this checkout")
        import cv2
        from core.uaf_cn.vision import Vision

        v = Vision([], BACKEND / "data" / "uaf" / "cardDB.json")
        im = cv2.imread(str(FRAME_46))
        hud = v.hud(im)
        self.assertTrue(hud["clinic_bright"])
        self.assertEqual(hud["turn"], 46)
        grid = [[60, 55, 53, 53, 68], [34, 25, 35, 28, 34], [91, 41, 54, 42, 36]]
        host, page = _make_host({"turn": 46, "outings": 4, "tracked_grid": grid}, hud)
        with patch.object(pilot_mod, "due_race", return_value=None):
            self.assertTrue(pilot_mod.Pilot.home(host, page))
        host.mark_action.assert_called_once_with(46, "infirmary", next_grid=grid)
        host.tap.assert_called_once_with("infirmary", (115, 1122))


if __name__ == "__main__":
    unittest.main()

class TestLongGauge(unittest.TestCase):
    def test_long_cap_needs_pixels_beyond_right_edge(self):
        from core.uaf_cn.vision import vitality

        for edge in (510, 546, 573, 580):
            im = np.full((1280, 720, 3), 150, np.uint8)
            width = edge - 228 - 4
            im[162, 228:edge-4] = (230, 180, 30)
            im[162, edge-4:edge] = 250
            im[162, edge:edge+2] = 60
            im[162, edge+2:edge+5] = 246
            cap = round(width*100/278)
            self.assertEqual(vitality(im), (cap, cap, 0))
            im[162, 228+width//2:edge-4] = 110
            self.assertEqual(vitality(im), (round((width//2)*cap/width),cap,0))

    def test_missing_border_does_not_guess_the_cap(self):
        from core.uaf_cn.vision import vitality

        im = np.full((1280, 720, 3), 250, np.uint8)
        self.assertEqual(vitality(im), (None, None, None))


class TestSummerClinic(unittest.TestCase):
    def test_light_background_is_not_a_summer_infirmary(self):
        from core.uaf_cn.vision import clinic_available
        im = np.zeros((1280,720,3),np.uint8)
        im[1089:1137,57:96] = 245
        for turn in [36,37,38,39,60,61,62,63]:
            self.assertFalse(clinic_available(im,turn))
        for turn in [35,40,59,64]:
            self.assertTrue(clinic_available(im,turn))
        im[1089:1137,139:212] = 245
        self.assertTrue(clinic_available(im,36))

    def test_enabled_summer_infirmary_uses_shifted_button(self):
        hud = dict(turn=36,date="经典级7月上半月",vital=98,clinic_bright=True,
                   mood=3,race_day=False,friend_badge=False)
        host,_=_make_host({"turn":36},hud)
        self.assertTrue(pilot_mod.Pilot.home(host,_make_home_page(False)))
        host.tap.assert_called_once_with("infirmary",(175,1122))

    def test_recover_old_ignored_infirmary_only_when_resuming_that_day(self):
        for turn,action,restored,bright,expect in [
            (36,"infirmary",36,False,True), (61,"infirmary",61,False,True),
            (36,"rest",36,False,False), (36,"infirmary",35,False,False),
            (36,"infirmary",None,False,False), (35,"infirmary",35,False,False),
            (36,"infirmary",36,True,False),
        ]:
            hud=dict(turn=turn,date="合宿",vital=98,clinic_bright=bright,
                     mood=5,race_day=False,friend_badge=False)
            state=dict(turn=turn,pending=dict(turn=turn,action=action),bad_skin=True,
                       pending_grid=[[9]*5]*3,tracked_grid=[[8]*5]*3,actions=[])
            h,page=_make_host(state,hud)
            page.labels=[("医务室",175,1156), ("休息&",116,1004), ("外出",133,1027),
                         ("商量",358,1154), ("训练",360,1017), ("养成",47,22)]
            h._resumed_infirmary=restored
            self.assertEqual(pilot_mod.Pilot.home(h,page),expect)
            self.assertEqual(h.observe.called,expect)
            self.assertEqual(not bool(h.state.get('pending')),expect)
            self.assertEqual(h.state['actions'],[])
            self.assertEqual(h.state['tracked_grid'],[[8]*5]*3)
            h.tap.assert_not_called()
            h.mark_action.assert_not_called()
