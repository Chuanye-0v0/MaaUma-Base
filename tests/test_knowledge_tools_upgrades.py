"""Tests for Plan B toolbox upgrades: support.recommend, simulation.batch, and integration handoff."""

from pathlib import Path
import sys

import pytest

TOOLS_ROOT = Path(__file__).resolve().parents[1] / "knowledge-tools"
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from hub import api, knowledge, simulation  # noqa: E402


def test_support_recommend_greedy_set_cover_and_character_exclusion():
    res = api.dispatch({
        "action": "support.recommend",
        "server": "cn",
        "deck_purpose": "parent",
        "skills": ["弯道恢复", "末脚", "弧线的教授", "全神贯注"],
    })
    assert res["ok"] is True, res
    out = res["result"]
    assert out["same_character_constraint_enforced"] is True
    assert out["ownership_known"] is False
    cards = out["recommended_cards"]
    assert 1 <= len(cards) <= 6
    # Same-character mutual exclusion
    char_ids = [c["card"].get("character_id") for c in cards if c["card"].get("character_id")]
    assert len(char_ids) == len(set(char_ids))
    # Never pads with zero-coverage cards
    assert all(len(c["marginal_covered"]) > 0 for c in cards)
    assert all(c["ownership"] == "unknown" for c in cards)
    # Separates hint vs event source kinds
    for c in cards:
        for sk in c["marginal_covered"]:
            assert all(k in ("training_hint_pool", "event_reward") for k in sk["source_kinds"])


def test_support_recommend_does_not_pad_to_six_and_respects_exclusions():
    # Single skill covered by 1 card -> should return 1 card, never padded to 6
    res = api.dispatch({
        "action": "support.recommend",
        "server": "cn",
        "skills": ["200162"],  # 道恶○
        "owned_card_ids": ["10001"],
        "owned_only": True,
    })
    assert res["ok"] is True
    out = res["result"]
    assert out["ownership_known"] is True
    assert len(out["recommended_cards"]) == 1
    assert out["recommended_cards"][0]["card"]["card_id"] == "10001"
    assert out["recommended_cards"][0]["ownership"] == "owned"

    # Excluding that character prevents picking card 10001
    res_excl = api.dispatch({
        "action": "support.recommend",
        "server": "cn",
        "skills": ["200162"],
        "exclude_character_ids": ["1001"],
    })
    assert res_excl["ok"] is True
    assert all(c["card"]["card_id"] != "10001" for c in res_excl["result"]["recommended_cards"])


def test_simulation_batch_reproducible_and_handles_partial_failure():
    if not simulation._node_executable():
        pytest.skip("Node runtime not available")

    courses = simulation.courses(query="2400", ruleset="jp", limit=5)
    assert courses["ok"] is True and courses["courses"]
    course_id = courses["courses"][0]["course_id"]

    req = {
        "action": "simulation.batch",
        "course_id": course_id,
        "ruleset": "jp",
        "server": "cn",
        "strategy": "oikomi",
        "stats": {"speed": 1200, "stamina": 1000, "power": 1000, "guts": 800, "wisdom": 1000},
        "candidate_skills": ["200162", "200512", "999999999"],
        "samples": 8,
        "seed": 20261207,
    }
    res1 = api.dispatch(req)
    res2 = api.dispatch(req)
    assert res1["ok"] is True, res1
    out1, out2 = res1["result"], res2["result"]
    assert out1["succeeded_count"] == 3
    rows1 = {r["skill_id"]: r for r in out1["results"]}
    rows2 = {r["skill_id"]: r for r in out2["results"]}
    assert rows1["200512"]["bashin_mean"] == rows2["200512"]["bashin_mean"]
    assert rows1["200512"]["bashin_per_100_sp"] is not None
    # Unknown SP / unmodeled skill keeps bashin_per_100_sp as None (never 0)
    assert rows1["999999999"]["bashin_per_100_sp"] is None
    assert any("单技能边际收益" in a for a in out1["assumptions"])


def test_simulation_batch_partial_failure_isolation(monkeypatch):
    real_dispatch = simulation.dispatch

    def fake_dispatch(request):
        if request.get("action") == "simulation.run" and request.get("compare_skill_id") == "BAD_SKILL":
            return {"ok": False, "error": "mock_failure", "message": "模拟失败"}
        if request.get("action") == "simulation.run":
            return {"ok": True, "skill_delta": {"bashin": {"mean": 0.42, "median": 0.4, "min": 0.1, "max": 0.8}, "activated_samples": 5}}
        return real_dispatch(request)

    monkeypatch.setattr(simulation, "dispatch", fake_dispatch)
    out = simulation._dispatch_batch({
        "course_id": "10810",
        "ruleset": "jp",
        "server": "cn",
        "strategy": "oikomi",
        "stats": {"speed": 1200, "stamina": 1000, "power": 1000, "guts": 800, "wisdom": 1000},
        "candidate_skills": ["200512", "BAD_SKILL"],
        "samples": 5,
        "seed": 1,
    })
    assert out["ok"] is True
    assert out["succeeded_count"] == 1
    assert out["failed_count"] == 1
    assert out["results"][0]["skill_id"] == "200512" and out["results"][0]["status"] == "ok"
    assert out["results"][1]["skill_id"] == "BAD_SKILL" and out["results"][1]["status"] == "error"


def test_integration_context_roundtrip(tmp_path):
    ctx = {
        "schema_version": "uma.toolbox.context.v1",
        "server": "cn",
        "target_character_id": 1006,
        "support_profile": {"cards": [{"slot": 0, "card_id": 30028, "type": "speed"}]},
        "skill_targets": [{"skill_id": "200162", "name": "路况不佳○"}],
    }
    imp = api.dispatch({"action": "integration.context.import", "context": ctx}, storage_root=tmp_path)
    assert imp["ok"] is True
    cid = imp["result"]["context_id"]
    got = api.dispatch({"action": "integration.context.get", "context_id": cid}, storage_root=tmp_path)
    assert got["ok"] is True
    assert got["result"]["context"]["target_character_id"] == 1006


def test_sprint_courses_present_for_presets():
    if not simulation._node_executable():
        pytest.skip("Node runtime not available")

    courses = simulation.courses(query="1200", ruleset="jp", limit=50)
    assert courses["ok"] is True
    rows = courses["courses"]
    assert any(r.get("venue") == "中山" and r.get("surface") == "turf" and r.get("distance") == 1200 for r in rows)
    assert any(r.get("venue") == "中京" and r.get("surface") == "turf" and r.get("distance") == 1200 for r in rows)


def test_white_factor_compat_handoff_context_roundtrip(tmp_path):
    ctx = {
        "schema_version": "uma.toolbox.context.v1",
        "server": "cn",
        "account": {"label": "配种规划白因子"},
        "target_character_id": 1007,
        "skill_targets": [{"name": "地固"}, {"name": "弯道加速"}],
    }
    imp = api.dispatch({"action": "integration.context.import", "context": ctx}, storage_root=tmp_path)
    assert imp["ok"] is True
    cid = imp["result"]["context_id"]
    got = api.dispatch({"action": "integration.context.get", "context_id": cid}, storage_root=tmp_path)
    assert got["ok"] is True
    assert [s["name"] for s in got["result"]["context"]["skill_targets"]] == ["地固", "弯道加速"]


def test_all_official_courses_and_presets_available():
    if not simulation._node_executable():
        pytest.skip("Node runtime not available")

    jp = simulation.courses(query="", ruleset="jp", limit=500)
    assert jp["ok"] is True and len(jp["courses"]) == 121
    gl = simulation.courses(query="", ruleset="global", limit=500)
    assert gl["ok"] is True and len(gl["courses"]) == 107

    jp_rows = jp["courses"]
    surfaces = {r["surface"] for r in jp_rows}
    assert surfaces == {"turf", "dirt"}
    assert any(r["distance"] <= 1400 for r in jp_rows)
    assert any(1500 <= r["distance"] <= 1800 for r in jp_rows)
    assert any(1900 <= r["distance"] <= 2400 for r in jp_rows)
    assert any(r["distance"] >= 2500 for r in jp_rows)

    must_have = [
        ("中山", "turf", 1200), ("中京", "turf", 1200), ("新潟", "turf", 1000),
        ("东京", "turf", 1600), ("阪神", "turf", 1600), ("京都", "turf", 1600),
        ("东京", "turf", 2400), ("中山", "turf", 2000), ("阪神", "turf", 2200), ("隆尚", "turf", 2400),
        ("中山", "turf", 2500), ("京都", "turf", 3000), ("京都", "turf", 3200), ("中山", "turf", 3600),
        ("东京", "dirt", 1600), ("大井", "dirt", 2000), ("中京", "dirt", 1800),
        ("川崎", "dirt", 2100), ("船桥", "dirt", 1600), ("盛冈", "dirt", 1600),
    ]
    for venue, surface, distance in must_have:
        assert any(r["venue"] == venue and r["surface"] == surface and r["distance"] == distance for r in jp_rows), (
            venue, surface, distance
        )


def test_simulation_batch_respects_race_conditions():
    if not simulation._node_executable():
        pytest.skip("Node runtime not available")

    # 200162 = 路况不佳○ (triggers on yielding/soft/heavy ground, not on good ground)
    common = {
        "action": "simulation.batch",
        "course_id": "10602",
        "ruleset": "jp",
        "server": "cn",
        "strategy": "oikomi",
        "stats": {"speed": 1200, "stamina": 1000, "power": 1000, "guts": 800, "wisdom": 1000},
        "candidate_skills": ["200162"],
        "samples": 5,
        "seed": 20261207,
    }
    good = api.dispatch({**common, "season": "autumn", "weather": "sunny", "ground": "good"})
    heavy = api.dispatch({**common, "season": "winter", "weather": "rainy", "ground": "heavy"})
    assert good["ok"] is True and heavy["ok"] is True
    assert good["result"]["results"][0]["activated_samples"] == 0
    assert heavy["result"]["results"][0]["activated_samples"] == 5


def test_support_card_effects_max_reference_and_unique_separation():
    detail = api.dispatch({"action": "support.detail", "server": "cn", "card_id": "30028"})
    assert detail["ok"] is True
    sup = detail["result"]["support"]
    eff = sup["effects_max_reference"]
    assert eff["race_bonus"] == 5
    assert eff["hint_levels"] == 2
    assert eff["hint_frequency"] == 30
    assert eff["training_effectiveness"] == 10
    assert eff["friendship_bonus"] == 25
    assert eff["specialty_priority"] == 80
    # Never leak -1 into extracted effects
    assert all(v >= 0 for v in eff.values())
    # Unique effect is kept separate, NOT blindly summed into effects_max_reference
    uniq = sup["unique_effect_summary"]
    assert uniq["level"] == 30
    assert any(e["key"] == "training_effectiveness" and e["value"] == 5 for e in uniq["unconditional_effects"])

    # Conditional unique (30137 三女神) flagged cleanly
    goddess = api.dispatch({"action": "support.detail", "server": "cn", "card_id": "30137"})
    assert goddess["ok"] is True
    assert goddess["result"]["support"]["unique_effect_summary"]["has_conditional_unique"] is True

    # support.recommend includes deck_effects_summary and supports prefer_race_bonus=True
    rec = api.dispatch({
        "action": "support.recommend",
        "server": "cn",
        "deck_purpose": "parent",
        "prefer_race_bonus": True,
        "skills": ["弯道恢复", "末脚", "弧线的教授"],
    })
    assert rec["ok"] is True
    out = rec["result"]
    assert out["prefer_race_bonus"] is True
    summary = out["deck_effects_summary"]
    assert isinstance(summary["base_race_bonus_max_sum"], int)
    assert summary["cards_with_known_effects"] >= 1


def test_simulation_checkup_stamina_verdict_and_bare_stats():
    if not simulation._node_executable():
        pytest.skip("Node runtime not available")

    # 1. Bare-stats stamina check on 3000m Kyoto (10810) with low stamina -> insufficient
    low = api.dispatch({
        "action": "simulation.checkup",
        "course_id": "10810",
        "ruleset": "jp",
        "server": "cn",
        "strategy": "oikomi",
        "stats": {"speed": 1200, "stamina": 450, "power": 1000, "guts": 800, "wisdom": 1000},
        "skills": [],
        "samples": 8,
        "seed": 20261207,
    })
    assert low["ok"] is True, low
    low_out = low["result"]
    assert low_out["requested_skill_count"] == 0
    assert low_out["stamina_verdict"]["status"] == "insufficient"
    assert low_out["with_skills"]["hp_positive_finish_rate"] < 0.70

    # 2. High stamina + recovery + speed skills -> sufficient & deterministic, no fabricated bashin
    req_ok = {
        "action": "simulation.checkup",
        "course_id": "10810",
        "ruleset": "jp",
        "server": "cn",
        "strategy": "oikomi",
        "stats": {"speed": 1200, "stamina": 1600, "power": 1000, "guts": 800, "wisdom": 1000},
        "skills": ["200351", "200512"],
        "samples": 8,
        "seed": 20261207,
    }
    ok1 = api.dispatch(req_ok)
    ok2 = api.dispatch(req_ok)
    assert ok1["ok"] is True, ok1
    out1, out2 = ok1["result"], ok2["result"]
    assert out1["stamina_verdict"]["status"] == "sufficient"
    assert isinstance(out1["comparison"]["finish_time_saved_seconds"], float)
    assert "bashin" not in out1["comparison"]
    assert out1["comparison"]["finish_time_saved_seconds"] == out2["comparison"]["finish_time_saved_seconds"]

    # 3. Unknown skill ID surfaces incomplete coverage warning cleanly
    inc = api.dispatch({**req_ok, "skills": ["200512", "999999999"]})
    assert inc["ok"] is True
    inc_out = inc["result"]
    assert inc_out["incomplete_skill_coverage"] is True
    assert "999999999" in inc_out["unavailable_skills"]
    assert any("不完整" in w for w in inc_out["warnings"])
