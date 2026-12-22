"""Supported career plans, archive preservation and execution boundaries. No device I/O."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
SUPPORTED = ("direct_career", "parent_career")
ARCHIVED = ("cut_then_career", "cut_preserve", "ace_career_cycle", "ss_sieve_cycle")


@pytest.fixture(scope="module")
def api():
    with backend_imports(BACKEND):
        from core import career_execution_guard as guard, career_workflow_library_v2 as library
        from core.auto_trainer import larc_strategy_extension as strategies
        from desktop import larc_panel_local_actions as local
        from scripts import career_workflow_host as host
        yield SimpleNamespace(**locals())


def example(mode):
    return {"id": "plan_" + mode, "name": "示例", "purpose_id": mode,
            "recipe": {"setup": {"character_id": "101001", "character_name": "大树快车",
                                 "support_deck": 7}, "early_skill_allowlist": ["弧线大师"]}}


def test_catalog_and_local_actions_are_closed_by_default(api, tmp_path):
    catalog = api.host.dispatch(SimpleNamespace(root=tmp_path), {"action": "workflow_schema"}, endpoint="offline")
    assert tuple(item["id"] for item in catalog["builtin_modes"]) == SUPPORTED
    assert tuple(catalog["builtin_templates"]) == SUPPORTED
    assert tuple(doc["id"] for doc in catalog["templates"]) == SUPPORTED
    registry = api.strategies.StrategyExtensionRegistry()
    registry.register_workflow_modes(ARCHIVED, allow_custom=True, unlock_all=True)
    assert not registry.allow_custom_workflows
    assert tuple(registry.unlocked_workflow_modes) == SUPPORTED
    assert api.local.LOCAL_ACTIONS == {
        "configuration_snapshot", "cut_presets", "career_presets", "save_cut_preset",
        "save_career_preset", "select_cut_preset", "select_career_preset", "decision_preferences_schema",
        "validate_decision_preferences", "preview_decision_preferences", "continuation_schema",
        "ai_schema", "ai_status", "ai_test", "ai_configure", "ai_clear",
    }
    with pytest.raises(ValueError, match="不支持"):
        api.local.handle(None, {"action": "unknown"}, root=tmp_path, center_enabled=True)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", SUPPORTED)
def test_preset_round_trip_preserves_fields_and_original(api, tmp_path, mode):
    preset = example(mode)
    preset.pop("name")
    preset["recipe"]["terminal_skills"] = True
    before = deepcopy(preset)
    imported = api.library.create_build_from_preset(preset, preserve_support_deck=4)
    assert preset == before
    assert imported["id"] != before["id"] and imported["name"] == "导入的培养方案"
    assert imported["purpose_id"] == mode and imported["recipe"]["setup"]["support_deck"] == 4
    store = api.library.BuildLibraryStore(tmp_path)
    store.save({"schema_version": api.library.SCHEMA_V2, "builds": [imported],
                "selected_mode_id": mode, "selected_build_id": imported["id"]})
    doc = store.resolve()
    assert doc["purpose_id"] == mode
    options = doc["policies"]["default"]["career_options"]
    assert options["early_skill_allowlist"] == ["弧线大师"] and options["terminal_skills"]
    assert options["setup"]["support_deck"] == 4
    assert store.payload()["document"] == doc
    api.guard.require_document(doc)


@pytest.mark.parametrize("mode", ARCHIVED)
def test_archived_plan_survives_an_edit_but_cannot_execute(api, tmp_path, mode):
    old, current = example(mode), example("direct_career")
    store = api.library.BuildLibraryStore(tmp_path)
    original = store.save({"schema_version": api.library.SCHEMA_V2, "builds": [old, current],
                           "selected_mode_id": mode, "selected_build_id": old["id"]})
    raw = store.path.read_bytes()
    payload = store.payload()
    assert payload["selection_required"] and payload["document"] is None
    assert not payload["advanced_available"] and payload["build_id"] is None
    assert store.path.read_bytes() == raw
    with pytest.raises(ValueError, match="常规育成或历战种马"):
        store.resolve()
    with pytest.raises(ValueError):
        store.resolve("direct_career", build_id=old["id"])
    incoming = payload["library"]
    incoming.update(selected_mode_id="direct_career", selected_build_id=current["id"])
    incoming["builds"] = [b for b in incoming["builds"] if b["id"] == current["id"]]
    incoming["builds"][0]["name"] = "改名"
    saved = store.save(incoming)
    assert next(b for b in saved["builds"] if b["id"] == old["id"]) == original["builds"][0]
    assert store.resolve()["purpose_id"] == "direct_career"
    malicious = deepcopy(saved)
    next(b for b in malicious["builds"] if b["id"] == old["id"]).update(purpose_id="parent_career")
    with pytest.raises(ValueError):
        store.save(malicious)
    assert store.load() == saved
    host = SimpleNamespace(root=tmp_path, service=None, service_factory=Mock())
    preview = api.library._preview_document(old, mode)
    for request in ({"build_id": old["id"]}, {"document": preview}, {"mode_id": mode}):
        check = api.host.dispatch(host, dict(action="validate_workflow_start", **request), endpoint="offline")
        assert not check["ok"]
        with pytest.raises(ValueError):
            api.host.dispatch(host, dict(action="start_workflow", request_id="start-old", **request),
                              endpoint="offline")
    host.service_factory.assert_not_called()


@pytest.mark.parametrize("path,payload", [
    ("session/pacer_center_run.json", {"mode": "cut"}),
    ("session/pacer_center_run.json", {"cut_origin": {}}),
    ("session/ace_cycle_binding.json", {}),
    ("session/umaa_panel_options.json", {"purpose_id": "cut_preserve"}),
    ("goal.json", {"ss_sieve": {"enabled": True}}),
    ("session/larc_continuation_options.json", {"config": {
        "enabled": True, "custom_dates": [{"on_fail": "restart"}]}}),
    ("cut_farming.json", {}),
])
def test_owner_markers_disable_both_snapshot_and_resume(api, tmp_path, path, payload):
    doc = api.library.compile_v2_document(example("direct_career"), "direct_career")
    target = tmp_path / path
    target.parent.mkdir(exist_ok=True)
    raw = json.dumps(payload).encode()
    target.write_bytes(raw)
    with pytest.raises(ValueError):
        api.guard.require_run(tmp_path)
    with pytest.raises(ValueError):
        api.guard.check_resume_view(doc, tmp_path, tmp_path)
    assert target.read_bytes() == raw


def test_scope_and_graph_are_validated_separately(api, tmp_path):
    document = api.library.compile_v2_document(example("direct_career"), "direct_career")
    with pytest.raises(ValueError):
        api.guard.require_document(dict(document, mode_id="parent_career"))
    with pytest.raises(ValueError, match="UAF"):
        api.guard.require_document(dict(document, scenario_id="uaf"))
    for key in ("cut", "screening", "ss_sieve", "ace_cycle", "restart"):
        forged = deepcopy(document)
        next(n for n in forged["run_graph"]["nodes"] if n["kind"] == "career")[key] = {}
        with pytest.raises(ValueError):
            api.guard.require_document(forged)
        with pytest.raises(ValueError):
            api.guard.require_career_options({key: {"enabled": True}})
    with pytest.raises(ValueError):
        api.guard.require_run(tmp_path / "attempts" / "old")
    with pytest.raises(ValueError):
        api.guard.require_career_options({"event_preferences": {"mei_unlock_policy": {"mode": "gamble_when_low"}}})
    api.guard.require_career_options({"event_preferences": {"mei_unlock_policy": {"mode": "safe"}}})
    api.guard.require_career_options({"continuation": {"enabled": True, "junior": {"on_fail": "pause"}}})
