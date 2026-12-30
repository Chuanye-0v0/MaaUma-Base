"""Unit tests for UAF event conserve_energy hp_ratio valuation and 830161003 gold-skill preference."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.screen import Page
from core.uaf_cn import events as ev

# Real events.json entries for 830161003 (飞往世界) and 809044001 (忙碌即是快乐！).
EL_CONDOR_830161003 = {
    "story_id": "830161003",
    "name": "飞往世界",
    "support_ids": ["30161"],
    "options": [
        {
            "index": 1,
            "reference_effects": [
                ["sp", "+20"], ["st", "+20"], ["sk", "+3", 202711], ["bo", "+5", 1014],
                ["di"],
                ["sp", "+10"], ["st", "+5"], ["sk", "+1", 202711], ["bo", "+5", 1014],
            ],
            "skill_ids": ["202711"],
        },
        {
            "index": 2,
            "reference_effects": [
                ["en", "+10"], ["sp", "+10"], ["st", "+10"], ["sk", "+3", 200331], ["bo", "+5", 1014],
                ["di"],
                ["en", "+5"], ["sp", "+5"], ["st", "+5"], ["sk", "+1", 200331], ["bo", "+5", 1014],
            ],
            "skill_ids": ["200331"],
        },
    ],
}

RYOKA_809044001 = {
    "story_id": "809044001",
    "name": "忙碌即是快乐！",
    "support_ids": ["10104", "30188"],
    "options": [
        {"index": 1, "reference_effects": [["sp", "+15"], ["bo", "+5", 9044]], "skill_ids": []},
        {"index": 2, "reference_effects": [["en", "+15"], ["bo", "+5", 9044]], "skill_ids": []},
    ],
}


def _make_page(title: str, opt1: str, opt2: str) -> Page:
    tokens = [
        {"text": title, "bbox": [120, 250, 360, 274], "confidence": 0.99},
        {"text": opt1, "bbox": [150, 704, 520, 718], "confidence": 0.99},
        {"text": opt2, "bbox": [150, 824, 520, 838], "confidence": 0.99},
        {"text": "选项效果", "bbox": [150, 940, 280, 960], "confidence": 0.99},
    ]
    return Page(None, {"tokens": tokens})


def _make_host(plan: dict, state: dict | None = None, weights=None):
    return NS(
        assets=BACKEND / "data" / "uaf",
        plan=plan,
        state=dict(state or {"mood": 5, "hp": 68, "turn": 40}),
        log=Mock(),
        tap=Mock(),
        page=Mock(),
        policy=NS(profile={"weights": weights or [1.0, 1.0, 1.0, 1.0, 1.0]}),
    )


class TestUafEventEnergyAndGoldSkill(unittest.TestCase):
    def test_additional_training_uses_event_gauge_or_manual_choice_not_cached_hp(self):
        story = '501032715'
        page = _make_page('追加的自主训练', '随她去', '阻止她')
        for gauge, forced, expected in [
            ((85,113,0),None,2), ((112,113,0),None,2), ((113,113,0),None,1),
            ((None,None,None),None,2), ((100,None,0),None,2), ((113,113,-7),None,2),
            ((60,113,0),1,1), ((113,113,0),2,2),
        ]:
            plan = dict(uma_id=103202, mode='parent', event_choices={story:forced} if forced else {})
            actor = _make_host(plan, dict(turn=20, hp=113, uaf_fixed=[21,22]))
            with (self.subTest(gauge=gauge, forced=forced),
                  patch.object(ev, 'lookup', return_value=dict(story_id=story,name='追加的自主训练')),
                  patch.object(ev, 'button_points', return_value=[(310,710),(310,830)]),
                  patch.object(ev, 'vitality', return_value=gauge) as read):
                self.assertTrue(ev.Events.handle_options(actor, page))
                self.assertEqual(actor.log.event.call_args.kwargs['chosen'], expected)
                self.assertEqual(actor.tap.call_args.args[1], (310,710 if expected==1 else 830))
                if forced:
                    read.assert_not_called()
                else:
                    read.assert_called_once()

    def test_r65_standard_meals_keep_explicit_choices_and_other_strategies(self):
        from core.uaf_cn.assets import load_strategy

        story = '501068516'
        page = _make_page('普通吃饭', '就这样', '再来一份')
        effects = ['体力+10 技能点+5', '体力+30 技能点+10 可能长胖']
        engine = load_strategy('parent', 'uaf.r65.gauge_ue')[0]
        cases = [
            ('uaf.r65.gauge_ue', 74, 16, None, story, 2),
            ('uaf.r65.gauge_ue', 28, 16, None, story, 2),
            ('uaf.r65.gauge_ue', 90, 16, None, story, 1),
            ('uaf.r65.gauge_ue', 74, 37, None, story, 1),
            ('uaf.r65.gauge_ue', 74, 16, 1, story, 1),
            ('uaf.r65.gauge_ue', 74, 16, None, '500001234', 1),
            ('uaf.r61.gauge_ue', 74, 16, None, story, 1),
        ]
        for sid, hp, turn, forced, event_id, expected in cases:
            choices = {event_id: forced} if forced else {}
            plan = dict(uma_id=106801, mode='parent', strategy_id=sid, event_choices=choices)
            actor = _make_host(plan, dict(turn=turn, hp=hp, mood=5))
            actor.policy.engine = load_strategy('parent', sid)[0]
            with (
                self.subTest(sid=sid, hp=hp, turn=turn, forced=forced, event_id=event_id),
                patch.object(ev, 'lookup', return_value=dict(story_id=event_id, name='普通吃饭')),
                patch.object(ev, 'button_points', return_value=[(310, 710), (310, 830)]),
                patch.object(ev, 'local_effects', return_value=effects),
                patch.object(ev, 'vitality', return_value=(hp, 118, None)),
                patch.object(engine, 'choose_meal', wraps=engine.choose_meal) as meal,
            ):
                self.assertTrue(ev.Events.handle_options(actor, page))
                data = actor.log.event.call_args.kwargs
                self.assertEqual(data['chosen'], expected)
                self.assertEqual(actor.tap.call_args.args[1], (310, 710 if expected == 1 else 830))
                if forced or sid != 'uaf.r65.gauge_ue':
                    meal.assert_not_called()
                else:
                    meal.assert_called_once()
                if event_id == story and not forced and sid == 'uaf.r65.gauge_ue':
                    self.assertIn('R6.5 吃饭', data['source'])
                    self.assertEqual(data['meal']['choice'], expected)
                else:
                    self.assertNotIn('meal', data)


    def test_el_condor_pasa_830161003_conserve_mid_hp_and_regular_full_hp(self) -> None:
        page = _make_page("飞往世界", "你居然把目光投向凯旋门奖之后了", "我深刻体会到了充分准备的重要性")
        with (
            patch.object(ev, "lookup", return_value=EL_CONDOR_830161003),
            patch.object(ev, "button_points", return_value=[(310, 710), (310, 830)]),
        ):
            # 1) Parent mode, hp=68/113 (ratio=0.602 < 0.78), conserve=True -> Option 2 wins decisively.
            host = _make_host(
                {"uma_id": 103202, "mode": "parent", "conserve_energy": True, "deck": [{"card_id": 30161}]},
                {"mood": 5, "hp": 68, "turn": 40, "uaf_fixed": [], "uaf_schedule": {}},
            )
            with patch.object(ev, "vitality", return_value=(68, 113, None)):
                self.assertTrue(ev.Events.handle_options(host, page))
            kw = host.log.event.call_args.kwargs
            self.assertEqual(kw["chosen"], 2)
            self.assertGreater(kw["scores"][1], kw["scores"][0])
            self.assertEqual(kw["scores"], [31.25, 41.81])

            # 2) Pre-camp (turn=35 / turn=59) & pre-race (turn=42 with 43 scheduled) add +0.30 urgency bonus
            #    while bond coefficient decays by turn (32..47 -> 0.65, >=48 -> 0.15).
            for turn, sched, expected_opt2 in ((35, {}, 43.69), (59, {}, 41.19), (42, {"43": "race.1015"}, 43.69)):
                host_u = _make_host(
                    {"uma_id": 103202, "mode": "parent", "conserve_energy": True, "deck": [{"card_id": 30161}]},
                    {"mood": 5, "hp": 68, "turn": turn, "uaf_fixed": [], "uaf_schedule": sched},
                )
                with patch.object(ev, "vitality", return_value=(68, 113, None)):
                    self.assertTrue(ev.Events.handle_options(host_u, page))
                kw_u = host_u.log.event.call_args.kwargs
                self.assertEqual(kw_u["chosen"], 2)
                self.assertEqual(kw_u["scores"][1], expected_opt2)

            # 3) Regular mode, near-full hp=111/113 -> Option 1 wins by net stat gain.
            for target in ({}, {"style": "front", "distance_type": "middle"}):
                host_r = _make_host(
                    {
                        "uma_id": 103202,
                        "mode": "regular",
                        "conserve_energy": True,
                        "skill_target": target,
                        "deck": [{"card_id": 30161}],
                    },
                    {"mood": 5, "hp": 111, "turn": 40},
                )
                with patch.object(ev, "vitality", return_value=(111, 113, None)):
                    self.assertTrue(ev.Events.handle_options(host_r, page))
                kw_r = host_r.log.event.call_args.kwargs
                self.assertEqual(kw_r["chosen"], 1)
                self.assertGreater(kw_r["scores"][0], kw_r["scores"][1])

            # 4) Explicit event_choices override still forces Option 1 even in parent mode at hp=68/113.
            host_f = _make_host(
                {
                    "uma_id": 103202,
                    "mode": "parent",
                    "conserve_energy": True,
                    "event_choices": {"830161003": 1},
                    "deck": [{"card_id": 30161}],
                },
                {"mood": 5, "hp": 68, "turn": 40},
            )
            with patch.object(ev, "vitality", return_value=(68, 113, None)):
                self.assertTrue(ev.Events.handle_options(host_f, page))
            self.assertEqual(host_f.log.event.call_args.kwargs["chosen"], 1)

    def test_ryoka_809044001_full_hp_vs_half_hp_and_ratio_bands(self) -> None:
        page = _make_page("忙碌即是快乐！", "料理视频", "游乐园视频")
        with (
            patch.object(ev, "lookup", return_value=RYOKA_809044001),
            patch.object(ev, "button_points", return_value=[(310, 710), (310, 830)]),
        ):
            # Full HP 102/104: only +2 usable energy -> chooses Speed+15 (Option 1).
            host_full = _make_host(
                {"uma_id": 103202, "mode": "parent", "conserve_energy": True, "deck": [{"card_id": 30188}]},
                {"mood": 5, "hp": 102, "turn": 20},
            )
            with patch.object(ev, "vitality", return_value=(102, 104, None)):
                self.assertTrue(ev.Events.handle_options(host_full, page))
            kw_full = host_full.log.event.call_args.kwargs
            self.assertEqual(kw_full["chosen"], 1)
            self.assertGreater(kw_full["scores"][0], kw_full["scores"][1])

            # Half HP 65/113 with conserve=True -> chooses Energy+15 (Option 2).
            host_half = _make_host(
                {"uma_id": 103202, "mode": "parent", "conserve_energy": True, "deck": [{"card_id": 30188}]},
                {"mood": 5, "hp": 65, "turn": 20},
            )
            with patch.object(ev, "vitality", return_value=(65, 113, None)):
                self.assertTrue(ev.Events.handle_options(host_half, page))
            kw_half = host_half.log.event.call_args.kwargs
            self.assertEqual(kw_half["chosen"], 2)
            self.assertEqual(kw_half["scores"], [22.25, 44.0])

        # Verify hp_ratio bands for cap=120.
        self.assertEqual(ev._energy_coeff(75, 120, conserve=False), 2.0)   # 0.625 < 0.63
        self.assertEqual(ev._energy_coeff(90, 120, conserve=False), 1.3)   # 0.75 < 0.82
        self.assertEqual(ev._energy_coeff(105, 120, conserve=False), 0.65) # 0.875 >= 0.82
        self.assertEqual(ev._energy_coeff(90, 120, conserve=True), 2.45)   # 0.75 < 0.78
        self.assertEqual(ev._energy_coeff(102, 120, conserve=True), 1.65)  # 0.85 < 0.92
        self.assertEqual(ev._energy_coeff(112, 120, conserve=True), 0.65)  # 0.933 >= 0.92


if __name__ == "__main__":
    unittest.main()
