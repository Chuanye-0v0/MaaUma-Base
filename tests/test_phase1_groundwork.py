"""Offline cases for the production source-selection pass, isolated from other backends."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest


_PATH = Path(__file__).resolve().parents[1] / "pacer/backend/core/skill_planner/tiered_selection.py"
_SPEC = importlib.util.spec_from_file_location("_phase1_tiered_selection", _PATH)
_SELECTION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SELECTION)


class _Selection(_SELECTION.SelectionPasses):
    """Only the state entering bundle_groundwork. No catalog, presets or devices."""

    def __init__(self, sources, *, budget=510, cap=5, reliable=True, owned=(), terminal=True):
        self.cm = SimpleNamespace(CM_START_SOURCE_LINK=-410, CM_GROUNDWORK_LINK=-400)
        self.ladder = {
            "groundwork_gate": {"enabled": True, "min_sources": 3, "reliable_active_pair": reliable},
            "green_skill_quota": {},
        }
        self.terminal, self.budget, self.batch_cap = terminal, budget, cap
        self.stage_skip = False
        self.list_only = False
        self.owned = {sid: {"cost": {"chain": [fam]}, "type": kind} for sid, fam, kind in owned}
        self.owned_ratings = {sid: SimpleNamespace(start_requirement=0, start_source=True) for sid in self.owned}
        self.superseded_masters = self.avoid_set = set()
        self.senior_skill_ids = None
        self.fallback_tier_idx, self.tier_defs = 2, [{"id": "T0"}, {"id": "T1"}]
        self.eff_rank, self.promoted_reasons, self.dynamic_promotions = {}, {}, []
        self.learnable_clickable = {"gw": {"display_cost": 280}}
        self.cand_ratings = {"gw": SimpleNamespace(start_requirement=3, start_source=False)}
        self.decisions, self.eff_tier, self.eligible = {"gw": {}}, {"gw": 0}, {"gw"}
        self.families, self.rows, self.cand_exclusions, self.cand_quotes = {}, {}, {}, {}
        for sid, cost, tier, family, kind in sources:
            self.families[sid] = family
            self.rows[sid] = {"type": kind, "rarity": "normal"}
            self.cand_ratings[sid] = SimpleNamespace(start_requirement=0, start_source=True)
            self.cand_exclusions[sid] = None
            self.cand_quotes[sid] = {"cost_pt": cost}
            self.learnable_clickable[sid] = {"display_cost": cost}
            self.decisions[sid], self.eff_tier[sid] = {}, tier
            self.eligible.add(sid)
        self.masters = self.rows
        self.bundle_groundwork()

    def resolve_skills(self, entries):
        return [], []

    def family_id(self, sid):
        return self.families[sid]

    def _is_green_skill(self, sid):
        return self.rows[sid]["type"] == "green"

    def _green_quota_bucket(self, sid, cost, **kwargs):
        return 0

    def _is_full_speed_green(self, sid):
        return False

    def discount_percent(self, item, base_pt):
        return 0

    def sources(self):
        return self.groundwork_bundles["gw"]["required_skill_ids"]


def _green(sid, cost, tier=0, family=None):
    return sid, cost, tier, family or sid, "green"


_BASE = [_green("a", 70), _green("b", 90), _green("d", 70, 1)]
_MORE = _BASE + [_green("c", 90)]


class TestGroundwork(unittest.TestCase):
    def test_extra_preferred_green_does_not_remove_affordable_bundle(self):
        for terminal in (True, False):
            for reliable in (True, False):
                with self.subTest(terminal=terminal, reliable=reliable):
                    options = {"terminal": terminal, "reliable": reliable}
                    self.assertEqual(_Selection(_BASE, **options).sources(), ["a", "b", "d"])
                    result = _Selection(list(reversed(_MORE)), **options)
                    self.assertEqual(result.sources(), ["a", "b", "d"])
                    self.assertEqual(result.link_priorities, {"gw": -400, "a": -410, "b": -410, "d": -410})

    def test_priority_budget_and_batch_boundary(self):
        self.assertEqual(_Selection(_MORE, budget=530).sources(), ["a", "b", "c"])
        for result in (_Selection(_MORE, budget=509), _Selection(_MORE, cap=3)):
            self.assertNotIn("gw", result.eligible)
            self.assertEqual(result.decisions["gw"]["reason"], "insufficient_start_activation_sources")

    def test_owned_and_duplicate_families(self):
        owned = [("old", "a", "green")]
        choices = [_green("a2", 10, family="a"), _green("b1", 110, family="b"),
                   _green("b2", 60, 1, "b"), _green("c", 80)]
        result = _Selection(choices, budget=420, cap=3, owned=owned)
        self.assertEqual(result.sources(), ["c", "b2"])
        self.assertEqual(result.groundwork_bundles["gw"]["owned_source_count"], 1)
        self.assertNotIn("gw", _Selection(choices[:-1], owned=owned).eligible)

    def test_reliable_pair_reserves_room_for_active_sources(self):
        choices = [_green("a", 80), _green("b", 120), _green("c", 60, 1),
                   ("x", 50, 0, "x", "speed"), ("y", 60, 0, "y", "speed")]
        result = _Selection(choices, budget=530)
        self.assertEqual(result.sources(), ["a", "c", "x", "y"])
        self.assertEqual(_Selection(choices, budget=610).sources(), ["a", "b", "x", "y"])

    def test_many_expensive_sources(self):
        options = [_green(f"p{i}", 100) for i in range(120)] + [_green(s, 50, 1) for s in "abc"]
        self.assertEqual(_Selection(options, budget=430).sources(), ["a", "b", "c"])

    def test_default_groundwork_gate_disabled_allows_direct_buy_and_strips_exam_badge(self):
        import sys
        pacer_backend = str(Path(__file__).resolve().parents[1] / "pacer/backend")
        if pacer_backend not in sys.path:
            sys.path.insert(0, pacer_backend)
        from core.skill_planner.tiered_skill_compiler import normalize_ladder_policy
        from core.skill_acquisition_parser import _normalize_ocr_text

        normalized = normalize_ladder_policy({"tiers": [{"id": "T0", "label": "核心", "skills": ["cn:打基础"]}]})
        self.assertIs(normalized["groundwork_gate"]["enabled"], False)

        # Disabled gate keeps groundwork eligible even with zero owned start sources.
        sel = _Selection([], budget=280, cap=5, reliable=False)
        sel.ladder = {**sel.ladder, "groundwork_gate": normalized["groundwork_gate"]}
        sel.eligible = {"gw"}
        sel.decisions = {"gw": {}}
        sel.bundle_groundwork()
        self.assertIn("gw", sel.eligible)

        # Exam bonus badge noise is stripped cleanly from skill titles.
        self.assertEqual(_normalize_ocr_text("考试加成打基础"), "打基础")
        self.assertEqual(_normalize_ocr_text("打基础考试加成"), "打基础")
        self.assertEqual(_normalize_ocr_text("达成进化条件打基础"), "打基础")


if __name__ == "__main__":
    unittest.main()
