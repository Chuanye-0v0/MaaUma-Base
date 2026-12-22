"""Offline L'Arc checks. Source-only tests use the same training menu as the scoring suite."""
from pathlib import Path
from types import SimpleNamespace
import json

from _backend_isolation import backend_imports
from test_phase2_strategy_scoring import menu, make_goal

BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
CATALOG = json.loads((BACKEND / "core/auto_trainer/larc_open/catalog.json").read_bytes())


def test_open_revisions_without_a_launcher(monkeypatch):
    for key in ("MAAUMA_SESSION_CATALOG", "MAAUMA_SESSION_SHA256", "MAAUMA_STRATEGY_PACK_DIR"):
        monkeypatch.delenv(key, raising=False)
    with backend_imports(BACKEND):
        from core.auto_trainer import config, state, larc_calendar, larc_opening
        from core.auto_trainer import larc_strategy_extension as extension, larc_strategy_versions as versions
        status = extension.strategy_pack_status()
        assert not status["loaded_packs"] and not status["load_errors"]
        assert not status["has_external_pack"] and status["current_revision"] == "2.3"
        api = SimpleNamespace(config=config, state=state, calendar=larc_calendar)
        entries = CATALOG["ui_revisions"]
        assert len({row["revision"] for row in entries}) == len(entries) == 19
        labels = [alias for row in entries for alias in [row["revision"], *row.get("aliases", ())]]
        assert len(set(labels)) == len(labels)
        for value in labels:
            assert versions.revision_for_preset(versions.preset_for_revision(value)) == value
        for row in entries:
            goal = make_goal(api, revision=row["revision"])
            for turn in (9, 30, 54):
                result = larc_opening.LarcOpeningStrategy(goal).evaluate(menu(api, turn))
                assert result.action and result.reason, (row["revision"], turn)


def test_builtin_templates_are_isolated_and_have_no_replenishment(monkeypatch):
    for key in ("MAAUMA_SESSION_CATALOG", "MAAUMA_SESSION_SHA256"):
        monkeypatch.delenv(key, raising=False)
    with backend_imports(BACKEND):
        from core.auto_trainer import larc_strategy_extension as extension
        from core.career_workflow_library_v2 import create_build_from_preset
        reg = extension.ensure_bootstrapped()
        assert len(reg.weight_presets) == 6 and len(reg.skill_ladder_presets) == 10
        assert set(reg.unlocked_workflow_modes) == {"direct_career", "parent_career"}
        assert len(CATALOG["screening_presets"]) == 5
        assert not any(s["config"]["notify"] for s in CATALOG["screening_presets"])
        assert len(reg.build_presets) == 11
        for row in reg.build_presets:
            template = extension.get_build_preset(row["id"])
            assert template["recipe"]["event_preferences"]["mei_unlock_policy"]["mode"] == "safe"
            assert template["recipe"]["setup"]["support_deck"] == 0
            for mode_id in reg.unlocked_workflow_modes:
                build = create_build_from_preset(
                    {**template, "purpose_id": mode_id}, preserve_support_deck=4)
                assert build["recipe"]["setup"]["support_deck"] == 4
                assert template["recipe"]["setup"]["support_deck"] == 0
                assert set(build["mode_settings"]) == {mode_id}
                settings = build["mode_settings"][mode_id]
                assert settings["career_batch"]["max_careers"] == 1
                budget = settings.get("factor_plan") or {}
                assert budget.get("tp_budget", 0) == budget.get("jewel_budget", 0) == 0
                assert not any(budget.get("reroll_sources", {}).get(k) for k in ("tp", "jewel"))
                assert not settings.get("continuation", {}).get("notify", False)
