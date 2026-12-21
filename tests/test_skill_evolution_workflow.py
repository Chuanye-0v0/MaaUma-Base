"""Exercise the same local preset, goal and continuation paths used by a career start."""
from copy import deepcopy
import json

from test_shared_pacer_skills import api, ENDPOINT, build


def test_v2_keeps_raw_ids_but_binds_only_the_selected_outfit_in_goal(api, tmp_path):
    raw = build(api)
    recipe = raw["recipe"]
    for key in ("shared_skill_lists", "early_skill_allowlist", "mid_skill_learning"):
        recipe.pop(key)
    recipe["setup"].update(character_id="100601", character_name="小栗帽")
    choice = {"enabled": True, "by_card": {
        "100601": {"201351": "100601121", "200341": "skip"},
        "100602": {"201351": "100602111"}}}
    recipe["arc_policy"] = {"enabled": False, "mode": "tiered_ladder", "evolution_policy": deepcopy(choice)}
    store = api.library.BuildLibraryStore(tmp_path)
    store.save({"schema_version": api.library.SCHEMA_V2, "revision": 0, "selected_build_id": "A",
                "selected_mode_id": "direct_career", "builds": [raw]})
    options = store.resolve("direct_career", build_id="A")["policies"]["default"]["career_options"]
    settings = api.career_panel_presets.sanitize_settings(options, tmp_path, new_configuration=True)
    assert settings["arc_policy"]["evolution_policy"]["by_card"] == choice["by_card"]
    root = api.larc_panel_setup.create_panel_run(device_port=16416, targets=settings["targets"],
            runs_dir=tmp_path / "runs", larc_policy=settings["larc_policy"], arc_policy=settings["arc_policy"])
    api.career_panel_presets.save_new_run(root, ENDPOINT, settings, {})
    settings["arc_policy"]["evolution_policy"]["by_card"]["100601"]["201351"] = "skip"
    saved = api.larc_umaa_host.PacerHost.settings(None, root)
    assert saved["arc_policy"]["evolution_policy"]["by_card"] == choice["by_card"]
    raw_goal = json.loads((root/"goal.json").read_text(encoding="utf-8-sig"))
    goal_policy = raw_goal["skill_timing"]["arc_policy"]
    frozen = goal_policy["evolution_policy"]
    assert "by_card" not in frozen
    assert frozen["overrides"] == {"大胃王": "饥饿的怪物", "曲线行家": "skip"}
    assert not goal_policy["enabled"]
    assert not goal_policy["classic_allowlist"]
    assert all(not tier["skills"] for tier in goal_policy["ladder"]["tiers"])
    assert api.config.load_goal_config(root / "goal.json").skill_timing.arc_policy["evolution_policy"] == frozen
    assert raw["recipe"]["arc_policy"]["evolution_policy"] == choice
