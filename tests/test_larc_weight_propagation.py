"""Public regression fixtures for the shared L'Arc weight propagation contracts."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PACER_BACKEND = ROOT / "pacer" / "backend"
if str(PACER_BACKEND) not in sys.path:
    sys.path.insert(0, str(PACER_BACKEND))

from core.auto_trainer import larc_attribute_plan as attribute_plan
from core.auto_trainer import larc_departure_planner as departure
from core.auto_trainer import larc_expedition_kernel as kernel
from core.auto_trainer import larc_policy, larc_score_tuning, larc_strategy_extension
from core.auto_trainer import larc_user_preferences, larc_year1_engine
from core.auto_trainer.larc_calendar import period_at
from core.auto_trainer.larc_tail263 import production as tail


class KernelWeightPropagationTest(unittest.TestCase):
    def setUp(self):
        self.state = kernel.State((1000, 1000, 1000, 1000, 1000), 50, 100, 0)
        self.current = kernel.Current(
            self.state, 60, (), (), (), (1160,) * 5,
            loh_deficit_kappas=(0, 0.3, 0.2, 0, 0),
            loh_deficit_starts=(60,) * 5, loh_deficit_full=220,
        )

    def test_vector_spans_preserve_old_scalar_protocol(self):
        scalar = self.current
        equal = replace(scalar, loh_deficit_fulls=(220,) * 5)
        self.assertAlmostEqual(kernel.utility(self.state, scalar), kernel.utility(self.state, equal))
        invalid = replace(scalar, loh_deficit_fulls=(200, 240))
        self.assertAlmostEqual(kernel.utility(self.state, scalar), kernel.utility(self.state, invalid))

    def test_per_axis_deficit_spans_do_not_cross(self):
        current = replace(self.current, loh_deficit_fulls=(220, 180, 240, 220, 220))
        # Only the power span changes; the stamina marginal value does not.
        different = replace(current, loh_deficit_fulls=(220, 180, 300, 220, 220))
        stamina = replace(self.state, raw=(1000, 1030, 1000, 1000, 1000))
        power = replace(self.state, raw=(1000, 1000, 1030, 1000, 1000))
        change = lambda c, s: kernel.utility(s, c) - kernel.utility(self.state, c)
        self.assertAlmostEqual(change(current, stamina), change(different, stamina))
        self.assertGreater(change(current, power), change(different, power))
        self.assertAlmostEqual(change(current, stamina), 30 + 0.3 * (100**2 - 70**2) / 240)
        self.assertAlmostEqual(change(current, power), 30 + 0.2 * (100**2 - 70**2) / 360)
        disabled = replace(current, loh_deficit_kappas=(0,) * 5)
        self.assertAlmostEqual(
            kernel.utility(self.state, disabled),
            kernel.utility(self.state, replace(disabled, loh_deficit_fulls=(60,) * 5)),
        )


def _departure_request():
    def actions(turn, past=False):
        return [
            {"source": {"run_session_id": "synthetic", "turn_index": turn},
             "kind": "train", "action_id": "train:" + tab, "raw_gain": [0, 0, 0, 0, 0],
             "Pt": 0, "p_percent": 0, "hp_delta_points": 0, "allowed": True,
             "training_type": tab,
             **({"anchor_hp_points": 50, "training_level_prior": 1} if past else {})}
            for tab in kernel.STATS
        ]
    return {
        "schema_version": departure.SCHEMA, "run_session_id": "synthetic", "turn_index": 35,
        "calendar_ordinal": 35, "last_free_day": 36, "period_status": "verified",
        "goal": {"failure_limit": 25, "targets": [1000] * 5, "far_surplus_credit": 0.1,
                 "far_surplus_buffer": 20, "after_target_credit": 0.5},
        "state": {"raw_equivalent": [1100] * 5, "HP_points": 50, "capacity_points": 100,
                  "Pt": 0, "cash": 0, "owned_levels": [0] * 10},
        "current_actions": actions(35),
        "past_menus_by_phase": {
            "overseas": [{"source_id": "synthetic-history", "source_calendar": 24,
                          "source": {"run_session_id": "synthetic", "turn_index": 24},
                          "actions": actions(24, past=True)}],
        },
    }


class DepartureWeightPropagationTest(unittest.TestCase):
    def test_exact_buffer_survives_departure_constructor(self):
        req = _departure_request()
        provider = larc_strategy_extension.StrategyExtensionProvider()
        with patch.object(larc_strategy_extension, "active_provider", return_value=provider):
            legacy = departure.Planner(req, 10).valuation
            req["goal"]["far_surplus_exact_buffer"] = True
            exact = departure.Planner(req, 10).valuation
        self.assertFalse(legacy.far_surplus_exact_buffer)
        self.assertTrue(exact.far_surplus_exact_buffer)
        self.assertEqual(exact.far_surplus_buffer, 20)
        # At x=1100 and target=1000, the legacy edge is 1100 but the exact edge
        # is 1020: 80 points per axis now receive the far-surplus credit.
        self.assertAlmostEqual(kernel.utility(legacy.state, legacy) - kernel.utility(exact.state, exact), 5 * 80 * 0.4)


class TimelineWeightPropagationTest(unittest.TestCase):
    def test_same_current_timeline_weights_reach_b197_and_shared_options(self):
        state = SimpleNamespace(
            scenario_state={"larc_period": {"status": "verified", "value": period_at(16)},
                            "max_vitality": 100}, turn=16, vitality=70,
            current_stats={**dict.fromkeys(kernel.STATS, 500), "skill_pt": 100}, training_options=[],
        )
        weights = dict(speed=1.2, stamina=1.1, power=0.9, guts=1.0, wisdom=0.8)
        goal = SimpleNamespace(scenario="larc", target_stats=dict.fromkeys(kernel.STATS, 1000),
                               larc_policy={"variant": "beta", "attribute_weights": weights, "after_target_credit": 0.5})
        # The resolved timeline changes only two axes and the post-target
        # credit; other axes and extension-valued fields remain intact.
        workflow = {"enabled": True, "stages": [{"id": "stage", "label": "test", "enabled": True,
                     "window": {"phase": "all"}, "rules": [{"id": "rule", "label": "test", "enabled": True,
                     "when": {"all": []}, "effects": {"attribute_weights": {"stamina": 2.5, "power": 0.2},
                                                       "after_target_credit": 0.3}}]}]}
        with patch.object(larc_user_preferences, "values", return_value={"workflow": workflow}):
            local = larc_year1_engine._state_packet(state, goal, {}, {})
            shared = attribute_plan.effective_attribute_options(state, goal)
        expected = {**weights, "stamina": 2.5, "power": 0.2}
        self.assertEqual(local["goal_attribute_weights"], expected)
        self.assertEqual(shared["attribute_weights"], expected)
        self.assertEqual(shared["after_target_credit"], 0.3)
        self.assertEqual(goal.larc_policy["attribute_weights"], weights)

    def test_only_explicit_action_scoring_preserves_local_rank(self):
        goal = SimpleNamespace(larc_policy={"decision_preferences": {"tuning": {}}})
        plain = {"action_id": "train:speed", "score_workflow": {"status": "applied",
                 "effects": {"attribute_weights": {"speed": 2.0}}}}
        explicit = {"action_id": "rest.normal", "score_tuning": {"mode": "formula", "status": "applied",
                    "formula": "base_score + 2 * is_rest"}}
        action_rule = {"action_id": "rest.normal", "score_workflow": {"status": "applied",
                      "effects": {"preferred_actions": ["rest"]}}}
        multiplier = {"action_id": "train:speed", "score_workflow": {"status": "applied",
                      "effects": {"training_multipliers": {"speed": 2.0}}}}
        self.assertFalse(larc_score_tuning.explicit_action_scoring(goal, [plain]))
        for row in (explicit, action_rule, multiplier):
            with self.subTest(row=row):
                self.assertTrue(larc_score_tuning.explicit_action_scoring(goal, [plain, row]))
                self.assertFalse(larc_score_tuning.explicit_action_scoring(goal, [plain, {**row, "rejected": True}]))
        builtin = SimpleNamespace(larc_policy={})
        self.assertFalse(larc_score_tuning.explicit_action_scoring(builtin, [explicit]))
        baseline = SimpleNamespace(action="rest", scored_candidates=[plain, explicit])
        with patch.object(departure, "in_scope", return_value=True), patch.object(departure, "cached_plan", side_effect=AssertionError("explicit ranking overwritten")):
            self.assertIs(departure.apply_ranking(None, goal, baseline), baseline)
        with patch.object(tail, "in_scope", return_value=True):
            result = tail.evaluate(None, goal, baseline)
        self.assertEqual(result["research"]["reason"], "explicit_action_scoring_preserved")
        self.assertFalse(result["research"]["new_stop_required"])


if __name__ == "__main__":
    unittest.main()
