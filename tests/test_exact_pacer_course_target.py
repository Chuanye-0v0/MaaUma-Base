"""Pacer's static race fields and timing windows use the packaged toolbox routes."""
from pathlib import Path
from types import SimpleNamespace
import json
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "knowledge-tools/engine/vendor/kachi-uma-tools/uma-skill-tools/data/course_data.json"


@pytest.fixture(scope="module")
def api():
    with backend_imports(ROOT / "pacer/backend"):
        from core.auto_trainer import larc_target_skills
        from core.skill_planner import cm_skill_compiler
        from core.skill_knowledge import race_inputs
        from core.skill_conditions import evaluate_condition
        yield SimpleNamespace(larc=larc_target_skills, cm=cm_skill_compiler, evaluate=evaluate_condition, inputs=race_inputs)


def test_all_packaged_courses_and_static_inputs(api):
    catalog = json.loads(DATA.read_text("utf-8-sig"))
    assert len(catalog) == 121 and len({c["raceTrackId"] for c in catalog.values()}) == 16
    for identifier, row in catalog.items():
        target = {"course_id": int(identifier), "style": "front", "season": 2,
                  "weather": 3, "ground_condition": 4, "field_size": 12}
        original = {"enabled": True, "final_target": target}
        result = api.larc.normalize_arc_policy(original)
        assert api.larc.normalize_arc_policy(result) == result
        actual = result["final_target"]
        assert actual == {**target, "track_id": row["raceTrackId"], "distance_m": row["distance"],
                          "distance_type": ("short", "mile", "middle", "long")[row["distanceType"]-1],
                          "surface": "turf" if row["surface"] == 1 else "dirt", "rotation": row["turn"]}
        assert api.inputs(actual) == {"always": 1, "running_style": 2, "season": 2, "weather": 3,
            "ground_condition": 4, "track_id": row["raceTrackId"], "rotation": row["turn"],
            "course_distance": row["distance"], "distance_type": row["distanceType"], "ground_type": row["surface"]}
        course = api.cm._course(actual, None)
        assert course.distance == row["distance"] and course.course_id == int(identifier)
        assert course.sections[0][0] == 0 and course.sections[-1][1] == row["distance"]
        assert all(0 <= left < right <= row["distance"] for left, right, _ in course.sections)
        assert all(a[1] == b[0] for a, b in zip(course.sections, course.sections[1:]))
        assert min(a for a, _, info in course.sections if info["is_last_straight"]) == row["straights"][-1]["start"]


def test_legacy_meet_and_unset_conditions(api):
    old = {"enabled": True, "preset_id": "kawasaki_2100_dirt_loh",
           "final_target": {"style": "leader", "weather": 2, "season": 3, "ground_condition": 2}}
    normalized = api.larc.normalize_arc_policy(old)
    assert normalized["final_target"] == {**old["final_target"], "field_size": 12, "rotation": 2,
        "track_id": 10103, "distance_m": 2100, "surface": "dirt", "distance_type": "middle"}
    selected = api.larc.normalize_arc_policy({**old, "final_target": {"course_id": 11303, "weather": 4}})
    assert selected["preset_id"] is None
    assert selected["final_target"]["weather"] == 4
    for k in ("season", "ground_condition", "field_size"):
        assert k not in selected["final_target"]
    partial, _ = api.cm.resolve_cm_target({"track_id": 10201})
    assert partial == {"track_id": 10201}
    custom, _ = api.cm.resolve_cm_target({"track_id": 10103, "distance_m": 2100})
    assert "season" not in custom and "field_size" not in custom and "ground_condition" not in custom
    ambiguous, preset = api.cm.resolve_cm_target({"track_id": 10006, "distance_m": 1600})
    assert "surface" not in ambiguous and preset is None
    unique, _ = api.cm.resolve_cm_target({"track_id": 10201, "distance_m": 2400})
    assert unique["surface"] == "turf" and "season" not in unique
    assert api.larc.list_only_policy(selected, terminal=True)["enabled"] is False
    assert api.inputs({"distance_m": 1500})["distance_type"] == 1  # no ID in an old partial target


def test_old_ladder_preset_cannot_restore_cleared_fields(api, monkeypatch):
    preset = {"preset_id": "tokyo_2400_turf", "final_target": {"style": "leader", "season": 1},
              "ladder": {"tiers": [{"id": "T0", "skills": ["直线能手"]}]}}
    monkeypatch.setattr(api.larc._ladder_presets(), "resolve_tiered_ladder_preset", lambda key: preset)
    original = {"enabled": True, "ladder_preset_id": "old"}
    assert api.larc.normalize_arc_policy(original)["final_target"]["season"] == 1
    cleared = api.larc.normalize_arc_policy({**original, "preset_id": None, "final_target": {}})
    assert cleared["final_target"] == {} and cleared["preset_id"] is None
    assert api.larc.normalize_arc_policy(cleared) == cleared
    assert cleared["ladder"]["tiers"][0]["skills"] == ["直线能手"]


def test_exact_routes_distinguish_geometry_and_ignore_preset_defaults(api):
    def windows(cid, variable, value=1):
        target, match = api.cm.resolve_cm_target({"course_id": cid})
        course = api.cm._course(target, match)
        return api.cm._trigger_windows([{"variable": variable, "operator": "==", "value": value}], course, api.evaluate)
    assert windows(10802, "is_last_straight")[0][0] == 1072  # Kyoto turf 1400 inner
    assert windows(10803, "is_last_straight")[0][0] == 997   # Kyoto turf 1400 outer
    assert windows(11605, "corner", 1) != windows(11612, "corner", 1)
    assert windows(10301, "all_corner_random") == []  # Niigata straight
    assert windows(10301, "is_finalcorner_random") == []
    assert windows(10301, "is_last_straight")[0][0] == 0
    assert len(windows(10914, "corner", 4)) >= 2
    assert windows(10914, "is_finalcorner_random")[0][0] == 2550  # not the earlier lap
    assert windows(10613, "is_finalcorner_random")[0][0] == 1675  # ignore fragment past finish


def test_invalid_new_route_rejected_and_user_skill_scope_unchanged(api):
    for raw in ({"course_id": 99999}, {"course_id": 10902, "surface": "dirt"},
                {"course_id": 10902, "distance_type": "long"}):
        with pytest.raises(ValueError, match="course"):
            api.larc.normalize_arc_policy({"enabled": True, "final_target": raw})
    policy = {"enabled": True, "mode": "tiered_ladder", "final_target": {"course_id": 10902},
              "ladder": {"tiers": [{"id": "T0", "skills": ["弧线大师"]}], "avoid": ["直线能手"]}}
    actual = api.larc.list_only_policy(policy, terminal=True)
    assert actual["list_only"] is True and actual["ladder"]["unlisted_policy"] == "skip"
    assert actual["ladder"]["avoid"] == ["直线能手"]
    assert actual["ladder"]["tiers"][0]["skills"] == ["弧线大师"]
