"""Portable CI unit tests for the bundled UAF R3 (`Reserve` / `GaugeUE`) strategies."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core import uaf_local_strategy
from core.uaf_cn.assets import load_strategy, resolve_strategy_spec
from core.uaf_cn.plan import compile_request
from core.uaf_local_strategy import parent_gauge_ue as P


def _synthetic_parent_obs(
    *,
    turn: int,
    stats: list[int],
    caps: list[int],
    vital: int = 70,
    max_vital: int = 100,
    mood: int = 5,
    levels: list[list[int]] | None = None,
    consults: int = 1,
    heat: list[int] | None = None,
    uaf_wins: list[int] | None = None,
    target: list[int] | None = None,
    floor: list[int] | None = None,
    options: dict[int, dict] | None = None,
    friend: dict | None = None,
    goals: list[int] | None = None,
    fixed: list[int] | None = None,
    elective: list[int] | None = None,
) -> dict:
    levels = levels or [[40, 40, 40, 40, 40], [40, 40, 40, 40, 40], [40, 40, 40, 40, 40]]
    colors = [sum(row) for row in levels]
    goals = list(goals if goals is not None else [23, 35, 47, 59, 71, 73, 75, 77])
    fixed = list(fixed if fixed is not None else goals)
    elective = list(elective if elective is not None else [])
    opts = options or {}
    mask = [False] * 54
    for idx in opts:
        if 0 <= idx < 50:
            mask[idx] = True
    mask[50] = True
    mask[51] = friend is not None and friend.get("used", 5) < 5 and friend.get("stage", 0) > 0
    actions = [f"train:{i}" if i < 5 else f"act:{i}" for i in range(54)]
    actions[50] = "rest"
    actions[51] = "ryoka_outing"
    return {
        "turn": turn,
        "goals": goals,
        "fixed": fixed,
        "elective": elective,
        "stats": stats,
        "caps": caps,
        "growth": [20, 0, 0, 0, 10],
        "race_bonus": 40,
        "vital": vital,
        "max_vital": max_vital,
        "mood": mood,
        "bad_skin": False,
        "heat": heat or [0, 0, 0],
        "levels": levels,
        "colors": colors,
        "consults": consults,
        "uaf_wins": uaf_wins if uaf_wins is not None else [],
        "free_left": sum(d not in goals for d in range(turn, 78)),
        "races_left": 0,
        "mask": mask,
        "actions": actions,
        "races": [],
        "streak": 0,
        "skill_pt": 1500,
        "virtual_pt": 0,
        "unique": 680,
        "people": [
            {"at": 0, "kind": "support", "typ": 0, "bond": 100, "hint": 0, "link": 1},
            {"at": 0, "kind": "support", "typ": 0, "bond": 100, "hint": 0, "link": 1},
            {"at": 1, "kind": "support", "typ": 1, "bond": 100, "hint": 0, "link": 1},
            {"at": 2, "kind": "support", "typ": 2, "bond": 100, "hint": 0, "link": 1},
            {"at": 4, "kind": "support", "typ": 4, "bond": 100, "hint": 0, "link": 1},
        ],
        "friend": friend or {"at": -1, "bond": 100, "stage": 2, "used": 5, "hp_scale": 1.0, "stat_scale": 1.0},
        "friend_rules": {"outings": [{"vital": 40}] * 5},
        "target": target or [1550, 1100, 1100, 1100, 1100],
        "floor": floor or [600, 600, 600, 600, 600],
        "weights": [1.0, 1.0, 1.0, 1.0, 1.0],
        "options": opts,
        "last_nontrain": False,
    }


def _opt(
    *,
    slot: int,
    i: int | None = None,
    color: int = 0,
    gain=(0, 0, 0, 0, 0),
    pt: int = 10,
    hp: int = -20,
    fail: int = 0,
    rainbow: int = 0,
    people: int = 1,
    bond: int = 0,
    hints: int = 0,
    disc=(10, 0, 0, 0, 0),
    cost: int = 0,
    link: int = 0,
    links: int | None = None,
) -> dict:
    idx = slot if i is None else i
    disc_list = list(disc)
    return {
        "i": idx,
        "slot": slot,
        "color": color,
        "gain": list(gain),
        "pt": pt,
        "hp": hp,
        "fail": fail,
        "rainbow": rainbow,
        "people": people,
        "bond": bond,
        "hints": hints,
        "disc": disc_list,
        "net": sum(disc_list),
        "cost": cost,
        "link": link,
        "links": people if links is None else links,
        "friend": False,
        "consult": cost > 0,
    }


class TestUafR3Bundle(unittest.TestCase):
    def test_strategy_routing_and_compile_request(self) -> None:
        cases = [
            ("regular", "uaf.r3.reserve", "Reserve"),
            ("regular", "uaf.r3.vote", "Vote"),
            ("regular", "uaf.w2.regular", "W2"),
            ("parent", "uaf.r3.gauge_ue", "GaugeUE"),
            ("parent", "uaf.r3.gauge_safe", "GaugeSafe"),
            ("parent", "uaf.r3.gauge", "Gauge"),
            ("parent", "uaf.w2.parent", "W2-Parent"),
        ]
        for mode, sid, variant in cases:
            spec = resolve_strategy_spec(mode, sid)
            self.assertEqual(spec["id"], sid)
            engine, loaded_rule, digest = load_strategy(mode, sid)
            self.assertEqual(loaded_rule["id"], sid)
            self.assertTrue(digest)
            if sid.startswith("uaf.r3."):
                self.assertEqual(spec["mode"], mode)
                self.assertIs(engine, uaf_local_strategy)
                self.assertEqual(spec["name"], "R3")
                self.assertEqual(spec["variant"], variant)

        # Verify schedules_213_presets.json is present and valid JSON.
        preset_path = BACKEND / "core" / "uaf_local_strategy" / "schedules_213_presets.json"
        self.assertTrue(preset_path.is_file())
        data = json.loads(preset_path.read_text(encoding="utf-8-sig"))
        self.assertIn("parent_23g1_standard_213", data["presets"])
        self.assertIn("parent_22g1_camp_or_treasure_213", data["presets"])

        # Verify compile_request accepts uaf.r3.gauge_ue and defaults max_risk=28.
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp)
            (ref / "roster.json").write_text(
                json.dumps({"entries": [{"card_id": 100101, "name": "测试马娘", "outfit": "原皮"}]}),
                encoding="utf-8",
            )
            (ref / "goals.json").write_text(
                json.dumps({"entries": [{"card_id": 100101, "goals": [{"type": "debut", "turn": 11}]}]}),
                encoding="utf-8",
            )
            (ref / "supports.json").write_text(
                json.dumps({"entries": []}),
                encoding="utf-8",
            )
            req = {
                "schema": "maauma.uaf.request.v1",
                "mode": "parent",
                "strategy_id": "uaf.r3.gauge_ue",
                "character_id": "100101",
                "races": [],
                "finish": "skip",
            }
            plan = compile_request(req, reference=ref)
            self.assertEqual(plan["strategy"], "R3")
            self.assertEqual(plan["variant"], "GaugeUE")
            self.assertEqual(plan["max_risk"], 28)

    def test_gauge_ue_prefers_wash_speed_over_fourth_stat(self) -> None:
        o = _synthetic_parent_obs(
            turn=64,
            stats=[1240, 780, 1150, 630, 1140],
            caps=[1709, 1524, 1516, 1500, 1319],
            vital=98,
            levels=[[90, 80, 90, 60, 85], [85, 75, 90, 60, 85], [60, 40, 50, 30, 45]],
            uaf_wins=[15, 15, 14, 13],
            target=[1550, 1100, 1100, 1100, 1100],
            options={
                0: _opt(slot=0, color=0, gain=(42, 0, 8, 0, 0), pt=35, hp=-16, rainbow=1, people=2, disc=(8, 0, 0, 0, 0)),
                1: _opt(slot=1, color=0, gain=(0, 60, 6, 4, 0), pt=35, hp=-16, rainbow=1, people=2, disc=(0, 8, 0, 0, 0)),
            },
        )
        pick = uaf_local_strategy.choose(o, role="parent", risk_limit=28, variant="GaugeUE", dynamic_risk=True)
        self.assertEqual(pick, 0)

    def test_gauge_ue_suppresses_high_hp_ryoka_outing_with_rainbow(self) -> None:
        o = _synthetic_parent_obs(
            turn=25,
            stats=[520, 380, 420, 310, 360],
            caps=[1600, 1300, 1300, 1300, 1300],
            vital=67,
            max_vital=100,
            mood=5,
            levels=[[60, 50, 50, 40, 40], [50, 40, 40, 40, 40], [40, 40, 40, 40, 40]],
            uaf_wins=[15],
            friend={"at": 1, "bond": 80, "stage": 2, "used": 1, "hp_scale": 0.6, "stat_scale": 1.1},
            options={
                0: _opt(slot=0, color=0, gain=(45, 0, 20, 0, 0), pt=25, hp=-19, rainbow=2, people=3, disc=(20, 0, 0, 0, 0)),
                1: _opt(slot=1, color=1, gain=(0, 28, 0, 0, 0), pt=12, hp=-18, rainbow=0, people=1, disc=(0, 8, 0, 0, 0)),
            },
        )
        pick = uaf_local_strategy.choose(o, role="parent", risk_limit=28, variant="GaugeUE", dynamic_risk=True)
        self.assertEqual(pick, 0)

    def test_gauge_ue_protects_all600_and_blue2_in_endgame(self) -> None:
        # T74: Guts is 480 (< 600 floor after passive); must rescue all600.
        o_floor = _synthetic_parent_obs(
            turn=74,
            stats=[1420, 820, 1220, 480, 1180],
            caps=[1600, 1300, 1300, 1300, 1300],
            levels=[[100, 86, 100, 64, 92], [91, 63, 100, 59, 87], [64, 31, 51, 28, 44]],
            uaf_wins=[15, 15, 14, 13, 12],
            options={
                0: _opt(slot=0, color=0, gain=(45, 0, 8, 0, 0), pt=40, hp=-16, rainbow=2, people=2, disc=(0, 0, 0, 0, 0)),
                3: _opt(slot=3, color=0, gain=(5, 5, 5, 38, 0), pt=30, hp=-16, rainbow=0, people=2, disc=(0, 0, 0, 6, 0)),
            },
        )
        pick_floor = uaf_local_strategy.choose(o_floor, role="parent", risk_limit=28, variant="GaugeUE", dynamic_risk=True)
        self.assertEqual(pick_floor, 3)

        # T74: Blue = 430, Red = 380 (20 short of 400!), Yellow = 210; must choose red+24 over yellow speed wash.
        o_blue = _synthetic_parent_obs(
            turn=74,
            stats=[1260, 820, 1160, 650, 1150],
            caps=[1600, 1300, 1300, 1300, 1300],
            levels=[[100, 80, 100, 70, 80], [90, 70, 90, 60, 70], [60, 30, 50, 30, 40]],
            uaf_wins=[15, 15, 14, 13, 12],
            options={
                0: _opt(slot=0, color=2, gain=(48, 0, 10, 0, 0), pt=45, hp=-16, rainbow=2, people=3, disc=(8, 0, 8, 0, 8)),
                1: _opt(slot=1, color=1, gain=(5, 18, 5, 5, 0), pt=30, hp=-16, rainbow=0, people=3, disc=(8, 8, 8, 0, 0)),
            },
        )
        pick_blue = uaf_local_strategy.choose(o_blue, role="parent", risk_limit=28, variant="GaugeUE", dynamic_risk=True)
        self.assertEqual(pick_blue, 1)

    def test_pre1200_wash_beats_near_cap_wit(self) -> None:
        o = _synthetic_parent_obs(
            turn=63,
            stats=[1060, 760, 1140, 620, 1210],
            caps=[1600, 1300, 1300, 1300, 1320],
            levels=[[75, 75, 75, 75, 75], [70, 70, 70, 70, 70], [70, 70, 70, 70, 70]],
            uaf_wins=[15, 15, 15, 15],
            target=[1550, 1100, 1100, 1100, 1100],
            options={
                0: _opt(slot=0, color=0, gain=(110, 0, 35, 0, 0), pt=35, hp=-24, rainbow=2, people=3, disc=(25, 0, 0, 0, 0)),
                4: _opt(slot=4, color=0, gain=(0, 0, 0, 0, 100), pt=35, hp=0, rainbow=2, people=3, disc=(0, 0, 0, 0, 25)),
            },
        )
        pick = uaf_local_strategy.choose(o, role="parent", risk_limit=28, variant="GaugeUE", dynamic_risk=True)
        self.assertEqual(pick, 0)
        self.assertIn("GaugeUE", P.ARMS)


if __name__ == "__main__":
    unittest.main()
