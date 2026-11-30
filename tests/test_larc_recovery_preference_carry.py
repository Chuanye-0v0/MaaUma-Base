"""Synthetic public regressions for recovery timing and the year-one score bridge."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "pacer" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.auto_trainer import larc_recovery_timing as timing
from core.auto_trainer import larc_year1_engine as year1
from core.auto_trainer.config import UGParentGoal
from core.auto_trainer.larc_strategy_extension import StrategyExtensionProvider
from core.auto_trainer.state import TrainingCandidate, TrainingTurnState


def _goal():
    raw = UGParentGoal.default().to_dict()
    raw["scenario"] = "larc"
    raw["risk_tolerance"] = "low"
    raw["larc_policy"] = {
        "variant": "baseline", "revision": "2.3",
        "training_balance_v2": True, "strategy_v4": True,
    }
    return UGParentGoal.from_dict(raw)


def _state():
    return TrainingTurnState(
        screen="training_menu", turn=57, vitality=40,
        current_stats={"speed": 1500, "stamina": 900, "power": 1100,
                       "guts": 800, "wisdom": 1150},
        scenario_state={"scenario": "larc", "larc_period": {
            "status": "verified", "value": {
                "year_index": 3, "stage": "senior", "month": 7, "half": "second"}}},
        training_options=[TrainingCandidate(
            training_type="wisdom", stats_gain={"speed": 5, "wisdom": 20, "skill_pt": 30},
            failure_rate=0., support_count=1, friendship=False)],
    )


def _board():
    # Fully synthetic numeric and energy-route values, not a saved run or preset.
    training_horizon = {
        "kind": "symmetric_short_energy_only", "active": True, "steps": 2,
        "future_value_reference": {"numeric_training": 150.0, "training": 165.0},
        "after_vitality_percent": 45.0, "estimated_training_cost_percent": 16.0,
        "continuation_value_delta": 10.0,
    }
    rest_horizon = {**training_horizon, "after_vitality_percent": 80.0,
                    "continuation_value_delta": 75.0}
    train = {
        "action_id": "train:wisdom", "action": "train", "training_type": "wisdom",
        "score": 104.0, "failure_rate": 0.0, "hard_rejected": False,
        "components": {"stats": 25.0, "skill_pt": 29.0,
                       "dynamic_attribute_gap": 40.0, "energy_continuity": 10.0},
        "planning": {"energy_horizon": training_horizon,
                     "training_vitality_percent": 5.0, "scheduled_recovery_percent": 0.0,
                     "reserve_discount": 0.0, "held_ss_recovery_percent": 0.0},
    }
    rest = {
        "action_id": "rest.normal", "action": "rest", "score": 70.0,
        "hard_rejected": False, "components": {"recovery": 45.0, "energy_continuity": 25.0},
        "planning": {"energy_horizon": rest_horizon},
    }
    return [train, rest]


class WeakWisdomRecoveryTest(unittest.TestCase):
    def test_small_heal_nested_reference(self):
        rows = _board()
        timing.apply_recovery_timing_preference(_state(), _goal(), rows)
        self.assertGreater(rows[1]["score"], rows[0]["score"])
        self.assertLessEqual(rows[1]["components"]["recovery_timing_preference"], 65.0)
        self.assertEqual(rows[0]["score"], 104.0)
        self.assertIn("small_heal_wisdom_comparison", rows[1]["planning"])
        self.assertEqual(rows[1]["components"]["recovery"], 45.0)
        self.assertEqual(rows[1]["components"]["energy_continuity"], 25.0)

    def test_strong_wisdom_is_not_displaced(self):
        rows = _board()
        rows[0]["components"]["stats"] = 155.0
        rows[0]["score"] = sum(rows[0]["components"].values())
        timing.apply_recovery_timing_preference(_state(), _goal(), rows)
        self.assertEqual(rows[1]["score"], 70.0)

    def test_one_later_course_already_ready(self):
        rows = _board()
        for row in rows:
            row["planning"]["energy_horizon"]["steps"] = 1
        timing.apply_recovery_timing_preference(_state(), _goal(), rows)
        self.assertEqual(rows[1]["score"], 70.0)

    def test_final_course_has_no_recovery_preference(self):
        rows = _board()
        for row in rows:
            row["planning"]["energy_horizon"]["steps"] = 0
        timing.apply_recovery_timing_preference(_state(), _goal(), rows)
        self.assertEqual(rows[1]["score"], 70.0)

    def test_same_usable_route_does_not_buy_more_energy(self):
        rows = _board()
        rows[1]["planning"]["energy_horizon"]["continuation_value_delta"] = 10.0
        timing.apply_recovery_timing_preference(_state(), _goal(), rows)
        self.assertEqual(rows[1]["score"], 70.0)

    def test_full_ss_is_left_to_its_own_comparison(self):
        state = _state()
        options = [TrainingCandidate(training_type=tab, raw_data={"capture": {
            "run_session_id": "synthetic-ss-fixture", "turn_index": state.turn}})
            for tab in ("speed", "stamina", "power", "guts", "wisdom")]
        preview = {"status": "accepted", "stage": "preview", "kind": "SS", "ready_count": 5,
                   "source": {"run_session_id": "synthetic-ss-fixture", "turn_index": state.turn}}
        state = replace(state, training_options=options,
                        scenario_state={**state.scenario_state, "larc_ss_preview": preview})
        rows = _board()
        timing.apply_recovery_timing_preference(state, _goal(), rows)
        self.assertEqual(rows[1]["score"], 70.0)

    def test_last_overseas_scale_applies_to_new_timing(self):
        state = replace(_state(), scenario_state={"scenario": "larc", "larc_period": {
            "status": "verified", "value": {
                "year_index": 2, "stage": "classic", "month": 9, "half": "second"}}})
        for scale in (1.0, 0.25, 0.0):
            with self.subTest(scale=scale), patch.object(
                StrategyExtensionProvider, "last_overseas_timing_scale", return_value=scale
            ), patch("core.auto_trainer.larc_strategy_extension.active_provider",
                     return_value=StrategyExtensionProvider()):
                rows = _board()
                # Do not let the route cap mask the custom scaling factor.
                rows[1]["planning"]["energy_horizon"]["continuation_value_delta"] = 145.0
                timing.apply_recovery_timing_preference(state, _goal(), rows)
                credit = rows[1]["components"].get("recovery_timing_preference", 0.0)
                if scale == 1.0:
                    unscaled = credit
                    self.assertGreater(unscaled, 0.0)
                else:
                    self.assertAlmostEqual(credit, unscaled * scale, places=3)
                self.assertEqual(rows[0]["score"], 104.0)


class YearOneRecoveryCarryTest(unittest.TestCase):
    def _choose(self, rows, *, already_weighted):
        """Exercise choose's real post-reprice bridge with controlled B scores."""
        state = replace(_state(), scenario_state={"scenario": "larc", "larc_period": {
            "status": "verified", "value": {
                "year_index": 1, "stage": "junior", "month": 9, "half": "first"}}})
        actions = [{"action_id": row["action_id"], "scorable": True,
                    "kind": ("training" if row["action"] == "train" else
                             "rest" if row["action"] == "rest" else "mei_outing")} for row in rows]

        def score(_state, action, **_kwargs):
            aid = action["action_id"]
            if aid.startswith("train:"):
                return {"score": 100.0, "components": {"direct": 100.0}}
            if aid == "rest.normal":
                return {"score": 80.0, "components": {"hp": 80.0}}
            return {"score": 85.0, "components": {"hp": 80.0, **already_weighted}}

        def reprice(_state, actions, scores, _evidence, **_kwargs):
            return dict(scores), {"selected": year1._select(scores), "actions": {
                a["action_id"]: {"hp": {"hp_delta_q": 0.0}, "cross80": {"option_q": 0.0}}
                for a in actions}}

        def training_only(_state, _actions, scores, *_args, **_kwargs):
            return dict(scores), {"actions": {}}

        with patch.object(year1, "project", return_value={"actions": actions, "state": {}}), \
             patch.object(year1, "score_action", side_effect=score), \
             patch.object(year1, "_reprice_combo198", side_effect=reprice), \
             patch.object(year1, "_reprice_contact", side_effect=training_only), \
             patch.object(year1, "_reprice_close", side_effect=training_only), \
             patch("core.auto_trainer.larc_strategy_extension.active_provider",
                   return_value=StrategyExtensionProvider()):
            return year1.choose(state, _goal(), rows)

    def test_outing_carries_only_missing_preference_and_mei_pool_stays_intact(self):
        mei = "outing.satake_mei.1"
        rows = [
            {"action_id": "train:wisdom", "action": "train", "components": {}},
            {"action_id": mei, "action": "outing", "components": {
                "recovery": 99.0, "energy_continuity": 35.0,
                "outing_chain_progress": 10.0, "mei_recovery_preference": 5.0,
                "recovery_timing_preference": 12.0}},
            {"action_id": "rest.normal", "action": "rest", "components": {
                "recovery_timing_preference": 150.0}},
        ]
        decision = self._choose(rows, already_weighted={"mei_recovery_preference": 5.0})
        self.assertEqual(decision["action_id"], mei)
        self.assertNotIn("rest.normal", decision["values"])
        self.assertEqual(decision["values"][mei], 107.0)
        self.assertEqual(decision["evidence"][mei]["score"], 107.0)
        self.assertEqual(decision["combo198"]["actions"][mei]["final_q"], 107.0)
        self.assertEqual(decision["combo198"]["recovery_preference_credit"][mei], {
            "outing_chain_progress": 10.0, "recovery_timing_preference": 12.0})
        parts = decision["evidence"][mei]["components"]
        self.assertEqual(parts["mei_recovery_preference"], 5.0)
        self.assertNotIn("recovery", parts)
        self.assertNotIn("energy_continuity", parts)

    def test_rest_carries_timing_only_and_can_win_against_weak_training(self):
        rows = [
            {"action_id": "train:wisdom", "action": "train", "components": {
                "recovery_timing_preference": 500.0}},
            {"action_id": "rest.normal", "action": "rest", "components": {
                "recovery": 99.0, "mei_recovery_preference": 40.0,
                "recovery_timing_preference": 21.0}},
        ]
        decision = self._choose(rows, already_weighted={})
        self.assertEqual(decision["action_id"], "rest.normal")
        self.assertEqual(decision["values"], {"train:wisdom": 100.0, "rest.normal": 101.0})
        self.assertEqual(decision["combo198"]["recovery_preference_credit"], {
            "rest.normal": {"recovery_timing_preference": 21.0}})


if __name__ == "__main__":
    unittest.main()
