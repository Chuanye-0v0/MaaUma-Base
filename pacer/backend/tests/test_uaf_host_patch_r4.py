"""Offline unit tests for UAF host patch R4 (#1 plan, #6 finish, #7 events, #8 skills)."""
from __future__ import annotations

import sys
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.screen import Hold, Page
from core.uaf_cn import events, finish, plan, skills


def _synthetic_scenario_evolution_frame() -> tuple[np.ndarray, list[dict]]:
    im = np.full((1280, 720, 3), 245, np.uint8)
    # Pink evolved skill card (HSV H~165, S~88, V~252)
    im[332:492, 118:672] = (205, 165, 252)
    # Left unchecked square checkbox (46x46 border)
    cv2.rectangle(im, (42, 310), (88, 356), (120, 120, 120), 2)
    # Bright green confirm button at bottom right
    im[1148:1214, 400:638] = (35, 215, 110)
    tokens = [
        {"text": "剧本技能进化选择", "bbox": [235, 50, 488, 82], "confidence": 0.99},
        {"text": "全神贯注", "bbox": [247, 146, 344, 174], "confidence": 0.99},
        {"text": "在最后冲刺阶段的关键时刻速度提升", "bbox": [246, 190, 566, 213], "confidence": 0.99},
        {"text": "尽我所能！", "bbox": [246, 352, 358, 381], "confidence": 0.99},
        {"text": "在最后冲刺阶段的关键时刻", "bbox": [245, 396, 487, 421], "confidence": 0.99},
        {"text": "速度大幅提升<英里/中距离>", "bbox": [246, 423, 504, 443], "confidence": 0.98},
        {"text": "还可选择1个", "bbox": [210, 1052, 372, 1078], "confidence": 0.99},
        {"text": "请选择进化技能", "bbox": [276, 1097, 446, 1123], "confidence": 0.99},
        {"text": "确定", "bbox": [477, 1163, 559, 1201], "confidence": 1.0},
    ]
    return im, tokens


def _synthetic_finish_start_tokens() -> list[dict]:
    # Mirrors real 103202 finish-start OCR, omitting dirt & betweener grades
    # to exercise crop fallback via eyes.read().
    return [
        {"text": "场地适应性", "bbox": [351, 596, 447, 621], "confidence": 0.99},
        {"text": "草地", "bbox": [482, 597, 530, 621], "confidence": 1.0},
        {"text": "A", "bbox": [552, 600, 569, 620], "confidence": 0.99},
        {"text": "泥地", "bbox": [592, 597, 641, 621], "confidence": 0.99},
        {"text": "距离适应性", "bbox": [354, 637, 447, 660], "confidence": 0.99},
        {"text": "短距离", "bbox": [472, 642, 539, 665], "confidence": 0.99},
        {"text": "G", "bbox": [552, 645, 569, 661], "confidence": 0.93},
        {"text": "英里", "bbox": [594, 641, 641, 666], "confidence": 0.99},
        {"text": "C", "bbox": [665, 644, 680, 664], "confidence": 0.97},
        {"text": "中距离", "bbox": [472, 677, 539, 700], "confidence": 0.99},
        {"text": "A", "bbox": [549, 678, 571, 699], "confidence": 0.99},
        {"text": "长距离", "bbox": [584, 676, 651, 700], "confidence": 0.99},
        {"text": "A", "bbox": [662, 677, 682, 700], "confidence": 0.99},
        {"text": "跑法适应性", "bbox": [353, 725, 446, 745], "confidence": 0.99},
        {"text": "领跑", "bbox": [482, 728, 529, 753], "confidence": 1.0},
        {"text": "E", "bbox": [551, 729, 570, 751], "confidence": 0.99},
        {"text": "跟前", "bbox": [594, 728, 641, 753], "confidence": 0.99},
        {"text": "A", "bbox": [662, 729, 682, 752], "confidence": 0.99},
        {"text": "居中", "bbox": [483, 762, 529, 787], "confidence": 0.99},
        {"text": "B", "bbox": [552, 762, 570, 787], "confidence": 0.99},
        {"text": "后追", "bbox": [595, 762, 640, 787], "confidence": 0.99},
        {"text": "F", "bbox": [663, 759, 682, 784], "confidence": 0.99},
    ]


class PlanProfileTests(unittest.TestCase):
    def test_sprint_mile_auto_weights_and_floor(self):
        prof = plan.profile_for("regular", {"target": [1620, 650, 1350, 1320, 1220]})
        self.assertEqual(prof["weights"], [1.15, 0.30, 1.35, 0.95, 1.05])
        self.assertEqual(prof["floor"], [1540, 580, 1220, 1180, 1140])

        prof_low_guts = plan.profile_for("regular", {"target": [1620, 650, 1350, 1100, 1220]})
        self.assertEqual(prof_low_guts["weights"], [1.15, 0.30, 1.35, 0.85, 1.05])

    def test_medium_auto_weights_and_floor(self):
        prof = plan.profile_for("regular", {"target": [1650, 1050, 1300, 1100, 1200]})
        self.assertEqual(prof["weights"], [1.10, 1.15, 1.25, 0.85, 1.00])
        self.assertEqual(prof["floor"], [1550, 950, 1180, 980, 1100])

    def test_long_auto_weights_and_floor(self):
        prof = plan.profile_for("regular", {"target": [1650, 1450, 1250, 1050, 1200]})
        self.assertEqual(prof["weights"], [1.05, 1.55, 1.20, 0.75, 1.00])
        self.assertEqual(prof["floor"], [1550, 1350, 1150, 950, 1100])

    def test_explicit_passthrough_and_validation(self):
        prof = plan.profile_for(
            "regular",
            {
                "target": [1600, 700, 1300, 1200, 1200],
                "floor": [1500, 600, 1100, 1000, 1000],
                "weights": [1.2, 0.4, 1.4, 0.9, 1.0],
            },
        )
        self.assertEqual(prof["floor"], [1500, 600, 1100, 1000, 1000])
        self.assertEqual(prof["weights"], [1.2, 0.4, 1.4, 0.9, 1.0])

        with self.assertRaises(Hold):
            plan.profile_for(
                "regular",
                {"target": [1500, 600, 1200, 1000, 1100], "floor": [1600, 600, 1200, 1000, 1100]},
            )
        with self.assertRaises(Hold):
            plan.profile_for(
                "regular",
                {"target": [1500, 600, 1200, 1000, 1100], "weights": [1.0, 0.0, 1.0, 1.0, 1.0]},
            )

    def test_parent_defaults(self):
        prof = plan.profile_for("parent", {"target": [1500, 1100, 1100, 700, 1100]})
        self.assertEqual(prof["weights"], [1.0] * 5)
        self.assertEqual(prof["floor"], [600] * 5)


class ScenarioEvolutionTests(unittest.TestCase):
    def setUp(self):
        self.im, self.tokens = _synthetic_scenario_evolution_frame()

    def test_parse_skill_restrictions(self):
        r = finish.parse_skill_restrictions("在最后冲刺阶段的关键时刻速度大幅提升<英里/中距离>")
        self.assertEqual(r["distances"], {"mile", "middle"})
        self.assertEqual(r["styles"], set())
        self.assertEqual(r["surfaces"], set())
        r2 = finish.parse_skill_restrictions("＜跟前·中距离＞<泥地>")
        self.assertEqual(r2["distances"], {"middle"})
        self.assertEqual(r2["styles"], {"front"})
        self.assertEqual(r2["surfaces"], {"dirt"})

    def test_scenario_evolution_numeric_remaining_is_not_a_fixed_phrase(self):
        for number in (0, 1, 2, 3, 10):
            with self.subTest(remaining=number):
                tokens = [dict(t, text=f"还可选择 {number} 个") if "还可选择" in t["text"] else t
                          for t in self.tokens]
                result = finish.resolve_scenario_evolution_page(
                    self.im, tokens, {"mode": "parent", "uma_id": 103202}
                )
                self.assertEqual(result["remaining"], number)
                self.assertEqual(result["action"], "toggle" if number else "confirm")

    def test_scenario_evolution_parent_and_regular(self):
        res_parent = finish.resolve_scenario_evolution_page(
            self.im, self.tokens, {"mode": "parent", "uma_id": 103202}
        )
        self.assertEqual(res_parent["action"], "toggle")
        self.assertEqual(res_parent["remaining"], 1)
        self.assertTrue(20 <= res_parent["point"][0] <= 100)
        self.assertTrue(280 <= res_parent["point"][1] <= 380)

        tokens_zero = [
            ({**t, "text": "还可选择0个"} if "还可选择" in str(t.get("text")) else t)
            for t in self.tokens
        ]
        res_done = finish.resolve_scenario_evolution_page(
            self.im, tokens_zero, {"mode": "parent", "uma_id": 103202}
        )
        self.assertEqual(res_done["action"], "confirm")
        full = [dict(t, text="无法选择更多") if "还可选择" in t["text"] else t
                for t in self.tokens]
        res_full = finish.resolve_scenario_evolution_page(
            self.im, full, {"mode": "parent", "uma_id": 103202}
        )
        self.assertEqual(res_full["remaining"], 0)
        self.assertEqual(res_full["action"], "confirm")

        res_mile = finish.resolve_scenario_evolution_page(
            self.im,
            self.tokens,
            {"mode": "regular", "uma_id": 103202, "skill_target": {"distance_type": "mile", "style": "front"}},
        )
        self.assertEqual(res_mile["action"], "toggle")

        res_long = finish.resolve_scenario_evolution_page(
            self.im,
            self.tokens,
            {"mode": "regular", "uma_id": 103202, "skill_target": {"distance_type": "long", "style": "front"}},
        )
        self.assertEqual(res_long["action"], "confirm")

    def test_unreadable_banner_holds_safely(self):
        actor = finish.Finish()
        actor.plan = {"mode": "parent", "uma_id": 103202}
        actor.state = {}
        actor.log = Mock()
        actor.tap = Mock()
        bad_tokens = [t for t in self.tokens if "还可选择" not in str(t.get("text"))]
        p = Page(self.im, {"tokens": bad_tokens})
        with self.assertRaises(Hold):
            actor.evolve(p)
        actor.tap.assert_not_called()


class EventsOptimizationTests(unittest.TestCase):
    def test_additional_training_requires_full_current_bar(self):
        for hp, cap in [(85,113), (99,100), (100,113), (112,113), (None,113),
                        (100,None), (0,0), (101,100), ('100',100), (True,True)]:
            with self.subTest(hp=hp, cap=cap):
                idx, source = events.choose_additional_training_option(hp, cap)
                self.assertEqual(idx, 1)
                self.assertIn("保留体力", source)
        for cap in (100,113,123):
            self.assertEqual(events.choose_additional_training_option(cap, cap)[0], 0)

    def test_long_distance_bonus_scoped(self):
        s_any = events.rank_effect("长距离弯道 启发等级+1", 5, 80, [1.0] * 5, distance_type="any")
        s_mile = events.rank_effect("长距离弯道 启发等级+1", 5, 80, [1.0] * 5, distance_type="mile")
        s_long = events.rank_effect("长距离弯道 启发等级+1", 5, 80, [1.0] * 5, distance_type="long")
        self.assertEqual(s_any, s_mile)
        self.assertEqual(round(s_long - s_any, 2), 6.0)

    def test_bond_coeff_turn_decay(self):
        self.assertEqual(events._bond_coeff(10), 1.45)
        self.assertEqual(events._bond_coeff(36), 0.65)
        self.assertEqual(events._bond_coeff(50), 0.15)
        s_early = events.rank_effect("友情槽+10", 5, 80, [1.0] * 5, turn=10)
        s_mid = events.rank_effect("友情槽+10", 5, 80, [1.0] * 5, turn=36)
        s_late = events.rank_effect("友情槽+10", 5, 80, [1.0] * 5, turn=50)
        self.assertEqual((s_early, s_mid, s_late), (14.5, 6.5, 1.5))

    def test_parent_event_stat_weights_lut_slope(self):
        w = events.parent_event_stat_weights([1360, 760, 1120, 620, 1100])
        self.assertAlmostEqual(sum(w) / 5.0, 1.0, places=3)
        self.assertGreater(w[0], 1.4)
        self.assertGreater(w[0], w[1])
        self.assertGreater(w[1], w[3])
        idx, scores = events.select_effects(["速度+15", "毅力+15"], 5, 80, w, cap=113, conserve=True)
        self.assertEqual(idx, 0)
        self.assertGreater(scores[0], scores[1] + 10.0)


class ParentTerminalSkillsAptitudeTests(unittest.TestCase):
    def test_finish_start_aptitudes_and_filter(self):
        blank = np.zeros((1280, 720, 3), np.uint8)
        eyes = Mock()
        eyes.read.return_value = ["泥地C"]
        page = Page(blank, {"tokens": _synthetic_finish_start_tokens()})
        apts = skills.read_terminal_aptitudes({"uma_id": 103202}, page=page, eyes=eyes)
        self.assertEqual(apts["turf"], "A")
        self.assertEqual(apts["dirt"], "C")
        self.assertEqual(apts["short"], "G")
        self.assertEqual(apts["mile"], "C")
        self.assertEqual(apts["middle"], "A")
        self.assertEqual(apts["long"], "A")
        self.assertEqual(apts["leader"], "E")
        self.assertEqual(apts["front"], "A")
        self.assertEqual(apts["betweener"], "B")
        self.assertEqual(apts["chaser"], "F")

        snap = {
            "id": "test-parent",
            "name": "种马清Pt",
            "through": 1,
            "avoid": [],
            "tiers": [
                {
                    "id": "T0",
                    "label": "主表",
                    "skills": [
                        "cn:先发制人",
                        "cn:游刃有余",
                        "cn:换挡",
                        "cn:圆弧艺术家",
                    ],
                }
            ],
        }
        fake_meta = {
            "cn:先发制人": {"distances": frozenset(), "styles": frozenset(("leader",)), "surfaces": frozenset()},
            "cn:游刃有余": {"distances": frozenset(), "styles": frozenset(("front",)), "surfaces": frozenset()},
            "cn:换挡": {"distances": frozenset(("mile",)), "styles": frozenset(), "surfaces": frozenset()},
            "cn:圆弧艺术家": {"distances": frozenset(), "styles": frozenset(), "surfaces": frozenset()},
        }
        has_catalog = (BACKEND / "data/skills/cn_larc_end/cn_skill_planner_catalog.json").is_file()
        if has_catalog:
            filtered = skills.filter_parent_terminal_list(snap, apts)
        else:
            with patch.object(skills, "_planner_skill_restrictions", return_value=fake_meta):
                filtered = skills.filter_parent_terminal_list(snap, apts)
        self.assertNotIn("cn:先发制人", filtered["avoid"])
        self.assertEqual(filtered["tiers"][0]["skills"], ["cn:圆弧艺术家", "cn:游刃有余"])
        self.assertEqual(filtered["through"], 2)
        self.assertEqual(filtered["tiers"][1]["skills"], ["cn:换挡","cn:先发制人"])

        actor = skills.Skills()
        actor.plan = {"mode": "regular", "finish": "list", "skill_list": snap}
        self.assertEqual(actor.terminal_list()["tiers"][0]["skills"], snap["tiers"][0]["skills"])

    def test_optional_live_finish_start_frame(self):
        shot = BACKEND.parent / "runs/uaf-cn/16384-20261225-230930-782/frames/000608-finish-start.jpg"
        if not shot.is_file():
            self.skipTest("optional local run frame not present")
        from core.uaf_cn.vision import Vision

        im = cv2.imread(str(shot))
        eyes = Vision([], BACKEND / "data" / "uaf" / "cardDB.json")
        page = Page(im, {"tokens": eyes.scan(im)["tokens"]})
        apts = skills.read_terminal_aptitudes({"uma_id": 103202}, page=page, eyes=eyes)
        self.assertEqual(apts["dirt"], "C")
        self.assertEqual(apts["middle"], "A")
        self.assertEqual(apts["front"], "A")

    def test_parent_explicit_low_aptitude_still_allowed_with_real_bans_preserved(self):
        snap = {
            "id": "all-low",
            "name": "全低适性",
            "through": 1,
            "avoid": [],
            "tiers": [{"id": "T0", "label": "主表", "skills": ["cn:短距A", "cn:泥地B"]}],
        }
        apts = {"short": "G", "dirt": "G", "turf": "A", "middle": "A", "front": "A"}
        fake_meta = {
            "cn:短距A": {"distances": frozenset(("short",)), "styles": frozenset(), "surfaces": frozenset()},
            "cn:泥地B": {"distances": frozenset(), "styles": frozenset(), "surfaces": frozenset(("dirt",))},
        }
        with patch.object(skills, "_planner_skill_restrictions", return_value=fake_meta):
            filtered = skills.filter_parent_terminal_list(snap, apts)
        self.assertEqual(filtered["tiers"][0]["skills"], ["cn:短距A","cn:泥地B"])
        self.assertEqual(filtered["through"], 1)
        self.assertEqual(filtered["avoid"], [])
        self.assertTrue(skills._has_runnable_skills(filtered))
        with patch.object(skills, "_planner_skill_restrictions", return_value=fake_meta):
            banned=skills.filter_parent_terminal_list(dict(snap,avoid=["cn:短距A","cn:泥地B"]),apts)
        self.assertFalse(skills._has_runnable_skills(banned))
        actor=skills.Skills()
        actor.plan={"mode":"parent","finish":"list","skill_list":banned,"uma_id":103202}
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        actor.log=Mock(root=Path(folder.name))
        actor.state={}
        actor.save=Mock()
        with patch.object(skills.TerminalSkills,"run_terminal_session") as shared:
            self.assertTrue(actor.run_terminal_session(Page(np.zeros((1280,720,3),np.uint8),{"tokens":[]})))
            shared.assert_not_called()
        actor.save.assert_called_once_with(skills_done=True)

    def test_parent_empty_after_restart_cannot_skip_pending_receipts(self):
        page = Page(np.zeros((1280, 720, 3), np.uint8), {"tokens": []})
        for started, directory in ((True, False), (False, True), (True, True)):
            with self.subTest(started=started, directory=directory), tempfile.TemporaryDirectory() as tmp:
                actor = skills.Skills()
                actor.log = Mock(root=Path(tmp))
                if directory:
                    (actor.log.root / "learn").mkdir()
                actor.plan = {"mode": "parent", "finish": "list", "skill_list": {
                    "id": "one", "name": "one", "tiers": [{"skills": []}], "through": 1}}
                actor.state = {"skills_started": started}
                actor.save = Mock()
                with patch.object(skills.TerminalSkills, "run_terminal_session",
                                  side_effect=Hold("pending receipt")) as shared:
                    with self.assertRaisesRegex(Hold, "pending receipt"):
                        actor.run_terminal_session(page)
                    shared.assert_called_once_with(page)
                actor.save.assert_not_called()

    def test_parent_resume_reuses_bound_mile_list_until_receipt(self):
        from scripts import skill_learning_session as session
        from core.shared_skill_list import selected_skills

        with tempfile.TemporaryDirectory() as tmp:
            actor = finish.Finish()
            actor.log = Mock(root=Path(tmp))
            actor.state = {"turn": 77, "finishing": True}
            actor.save = actor.state.update
            actor.scenario = "uaf"
            actor.dev = Mock(serial="127.0.0.1:19999", adb=None)
            actor.eyes = Mock()
            actor.eyes.read.side_effect = lambda im, rects, threshold: [""] * len(rects)
            actor.tap = Mock()
            sid = "cn:英里统治者"
            actor.plan = {"mode": "parent", "finish": "list", "name": "测试角色", "uma_id": 103202,
                          "skill_list": {"id": "mile", "name": "英里", "through": 1,
                                         "tiers": [{"id": "T0", "label": "必学", "skills": [sid]}]}}
            meta = {sid: {"distances": {"mile"}, "styles": set(), "surfaces": set()}}
            tokens = [{"text": "养成结束确认", "bbox": [140, 22, 420, 55], "confidence": 1},
                      {"text": "养成结束", "bbox": [410, 1030, 605, 1100], "confidence": 1}]
            im = np.zeros((1280, 720, 3), np.uint8)
            readable = Page(im, {"tokens": tokens + [{"text": "B", "bbox": [660, 645, 690, 665], "confidence": 1}]})
            missing = Page(im, {"tokens": tokens})
            pending = ({"ready_to_finish": False, "stop_reason": "terminal_skill_pending_requires_review"}, 2)
            with patch.object(skills, "_planner_skill_restrictions", return_value=meta), \
                 patch.object(skills, "_roster_aptitudes", return_value={"103202": {"mile": "D"}}), \
                 patch.object(session, "run_terminal_skills", side_effect=[pending, pending,
                              ({"ready_to_finish": True, "remaining_skill_points": 23}, 0)]) as receipts:
                with self.assertRaises(Hold):
                    actor.terminal(readable)
                goal = actor.log.root / "learn/goal.json"
                frozen = goal.read_bytes()
                snap = json.loads(frozen)["skill_timing"]["shared_skill_lists"]["terminal"]
                self.assertEqual(selected_skills(snap)["skill_ids"], [sid])
                with self.assertRaises(Hold):
                    actor.terminal(missing)
                self.assertFalse(actor.state.get("skills_done"))
                self.assertTrue(actor.terminal(missing))
                self.assertEqual(receipts.call_count, 3)
                self.assertEqual(goal.read_bytes(), frozen)
                self.assertEqual(actor.state["remaining_pt"], 23)
                actor.tap.assert_not_called()
                self.assertTrue(actor.terminal(missing))
                actor.tap.assert_called_once_with("open-finish-confirm", (511, 1069))

    def test_parent_resume_does_not_expand_or_replace_plan(self):
        from scripts import skill_learning_session as session

        with tempfile.TemporaryDirectory() as tmp:
            actor = skills.Skills()
            actor.log = Mock(root=Path(tmp))
            actor.state = {"turn": 77, "finishing": True, "skills_started": True}
            actor.save = actor.state.update
            actor.scenario = "uaf"
            actor.dev = Mock(serial="127.0.0.1:19999", adb=None)
            actor.eyes = Mock()
            actor.eyes.read.side_effect = lambda im, boxes, score: [""] * len(boxes)
            source = {"id": "one", "name": "one", "through": 1, "avoid": ["blocked"],
                      "tiers": [{"id": "T0", "skills": ["yes", "blocked"]}, {"id": "T1", "skills": ["later"]}]}
            actor.plan = {"mode": "parent", "name": "测试", "finish": "list", "skill_list": source}
            frame = Page(np.zeros((1280, 720, 3), np.uint8), {"tokens": []})
            learn = Path(tmp) / "learn"
            learn.mkdir()
            with patch.object(session, "run_terminal_skills") as purchase:
                with self.assertRaises(Hold):
                    actor.run_terminal_session(frame)
                for wrong in (dict(source, through=2), dict(source, id="other"), dict(source, avoid=[])):
                    (learn / "goal.json").write_text(json.dumps({
                        "skill_timing": {"shared_skill_lists": {"terminal": wrong}}}), encoding="utf8")
                    with self.assertRaises(Hold):
                        actor.run_terminal_session(frame)
                purchase.assert_not_called()
                self.assertFalse(actor.state.get("skills_done"))

    def test_scenario_evolution_enabled_false_overrides_legacy_override(self):
        im, tokens = _synthetic_scenario_evolution_frame()
        res = finish.resolve_scenario_evolution_page(
            im,
            tokens,
            {
                "mode": "parent",
                "uma_id": 103202,
                "evolution_policy": {"enabled": False, "overrides": {"全神贯注": "scenario"}},
            },
        )
        self.assertEqual(res["action"], "confirm")
        self.assertFalse(any(c["want"] for c in res["cards"]))


if __name__ == "__main__":
    unittest.main()
