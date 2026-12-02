"""Round-trip optional senior-stage scope via actual local configuration stores."""
from copy import deepcopy
import os
from pathlib import Path
import sys


import pytest

pytestmark = pytest.mark.usefixtures("pacer_desktop")


PACER_BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"
sys.path.insert(0, str(PACER_BACKEND))
os.environ.setdefault("UMA_PUBLIC_ENDPOINT", "127.0.0.1:16448")

from core.career_panel_presets import sanitize_settings, settings_for_storage  # noqa: E402
from core.career_workflow_library_v2 import (  # noqa: E402
    BuildLibraryStore, SCHEMA_V2, default_mode_settings,
)


def _policy(*, scoped, mode="t0_only"):
    senior = {
        "mode": mode, "allowed_tiers": ["T0", "T1"],
        "max_skills": 3, "reserve_pt": 500, "allow_recovery": False,
    }
    if scoped:
        senior.update(skill_allowlist=["直线能手", "弯道能手○"], max_spend_pt=600)
    return {
        "enabled": True, "mode": "tiered_ladder",
        "ladder": {"tiers": [{"id": "T0", "skills": ["直线能手", "弯道能手○"]}]},
        "stage_policy": {"senior_arc": senior},
    }


def _stage(options):
    return options["arc_policy"]["stage_policy"]["senior_arc"]


def test_named_career_settings_storage_preserves_only_explicit_scope(tmp_path):
    for scoped, mode in ((True, "t0_only"), (False, "t0_only"), (True, "speed_only")):
        requested = {"arc_policy": _policy(scoped=scoped, mode=mode)}
        settings = sanitize_settings(requested, tmp_path)
        saved = settings_for_storage(settings)
        restored = sanitize_settings(saved, tmp_path)
        assert _stage(restored) == _stage(requested)
        assert ("skill_allowlist" in _stage(restored)) == scoped
        assert ("max_spend_pt" in _stage(restored)) == scoped


def test_workflow_library_save_reload_resolve_keeps_scope_build_local(tmp_path):
    scoped = {"id": "example-a", "name": "Example A", "recipe": {
        "setup": {}, "arc_policy": _policy(scoped=True, mode="speed_only"), "larc_policy": None,
    }, "mode_settings": default_mode_settings()}
    old = {"id": "example-b", "name": "Example B", "recipe": {
        "setup": {}, "arc_policy": _policy(scoped=False), "larc_policy": None,
    }, "mode_settings": default_mode_settings()}
    lib = {"schema_version": SCHEMA_V2, "revision": 0,
           "selected_build_id": "example-a", "selected_mode_id": "direct_career",
           "builds": [scoped, old], "custom_modes": []}
    store = BuildLibraryStore(tmp_path)
    saved = store.save(deepcopy(lib))
    loaded = store.load()
    assert loaded == saved
    for build, expected in ((scoped, True), (old, False)):
        doc = store.resolve("direct_career", build_id=build["id"])
        options = doc["policies"]["default"]["career_options"]
        restored = sanitize_settings(options, tmp_path)
        assert _stage(restored) == _stage(build["recipe"])
        assert ("max_spend_pt" in _stage(restored)) == expected
        assert ("skill_allowlist" in _stage(restored)) == expected


def test_implicit_new_stage_uses_generic_speed_scope_not_other_build_allowlist(tmp_path):
    policy = _policy(scoped=False)
    policy.pop("stage_policy")
    requested = {"arc_policy": policy}
    restored = sanitize_settings(settings_for_storage(sanitize_settings(requested, tmp_path)), tmp_path)
    assert _stage(restored) == {
        "mode": "speed_only", "allowed_tiers": ["T0", "T1", "T2", "T3"],
        "max_skills": 8, "reserve_pt": 400, "max_spend_pt": 1200,
        "allow_recovery": False,
    }


def test_new_mode_normalizes_stage_caps_without_changing_old_mode(tmp_path):
    for mode in ("speed_only", "t0_only"):
        policy = _policy(scoped=True, mode=mode)
        policy["stage_policy"]["senior_arc"].update(max_skills=10, reserve_pt=0, max_spend_pt=1800)
        restored = sanitize_settings({"arc_policy": policy}, tmp_path)
        stage = _stage(restored)
        expected = (8, 400, 1200) if mode == "speed_only" else (10, 0, 1800)
        assert (stage["max_skills"], stage["reserve_pt"], stage["max_spend_pt"]) == expected
