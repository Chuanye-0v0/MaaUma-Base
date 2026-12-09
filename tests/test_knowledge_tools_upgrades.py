"""Tests for Plan B toolbox upgrades: support.recommend, simulation.batch, and integration handoff."""

import json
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


def test_support_box_crud_persistence_and_corrupt_guard(tmp_path):
    empty = api.dispatch({"action": "support.box.get", "server": "cn"}, storage_root=tmp_path)
    assert empty["ok"] is True
    assert empty["result"]["cards"] == {}
    assert empty["result"]["count"] == 0

    up = api.dispatch(
        {"action": "support.box.upsert", "server": "cn", "card_id": "30028", "limit_breaks": 2, "level": None},
        storage_root=tmp_path,
    )
    assert up["ok"] is True
    assert up["result"]["count"] == 1
    assert up["result"]["cards"]["30028"] == {"card_id": "30028", "limit_breaks": 2, "level": None}

    box_file = tmp_path / "support_card_box.json"
    assert box_file.is_file()

    bad_lb = api.dispatch(
        {"action": "support.box.upsert", "card_id": "30028", "limit_breaks": 5},
        storage_root=tmp_path,
    )
    assert bad_lb["ok"] is False

    bad_id = api.dispatch(
        {"action": "support.box.upsert", "card_id": "999999999", "limit_breaks": 0},
        storage_root=tmp_path,
    )
    assert bad_id["ok"] is False

    saved = api.dispatch(
        {
            "action": "support.box.save",
            "cards": {
                "30028": {"card_id": "30028", "limit_breaks": 4, "level": 50},
                "10001": {"card_id": "10001", "limit_breaks": None, "level": None},
            },
        },
        storage_root=tmp_path,
    )
    assert saved["ok"] is True
    assert saved["result"]["count"] == 2

    rem = api.dispatch({"action": "support.box.remove", "card_id": "10001"}, storage_root=tmp_path)
    assert rem["ok"] is True
    assert rem["result"]["removed"] is True
    assert rem["result"]["count"] == 1

    # Corrupt file guard: must fail with support_box_corrupt and NEVER overwrite
    corrupt_text = "{not valid json"
    box_file.write_text(corrupt_text, encoding="utf-8")
    for req in [
        {"action": "support.box.get"},
        {"action": "support.box.upsert", "card_id": "30028", "limit_breaks": 1},
        {"action": "support.box.remove", "card_id": "30028"},
        {"action": "support.recommend", "skills": ["弯道恢复"], "use_saved_box": True},
    ]:
        res = api.dispatch(req, storage_root=tmp_path)
        assert res["ok"] is False
        assert res["result"]["error"] == "support_box_corrupt"
    assert box_file.read_text(encoding="utf-8") == corrupt_text


def test_card_effects_at_lb_and_conditional_unique_decoding(monkeypatch):
    c = knowledge.catalog()
    eff_unk, status_unk, lv_unk = c.card_effects_at_level("30028", level=None, limit_breaks=None)
    assert eff_unk is None and status_unk == "level_unknown" and lv_unk is None

    eff_0lb, status_0lb, lv_0lb = c.card_effects_at_level("30028", limit_breaks=0)
    assert status_0lb == "exact" and lv_0lb == 30
    assert isinstance(eff_0lb, dict) and all(v >= 0 for v in eff_0lb.values())

    eff_interp, status_interp, lv_interp = c.card_effects_at_level("30028", level=32, limit_breaks=4)
    assert status_interp == "interpolated_reference" and lv_interp == 32
    assert isinstance(eff_interp, dict)

    u_locked = c.card_unique_effect_summary("30028", level=25)
    assert u_locked["active_status"] == "locked"
    u_active = c.card_unique_effect_summary("30028", level=30)
    assert u_active["active_status"] == "active"

    u_goddess = c.card_unique_effect_summary("30137", level=None)
    assert u_goddess["active_status"] == "unknown"
    assert u_goddess["has_conditional_unique"] is True
    assert len(u_goddess["conditional_descriptions"]) >= 1

    u_urara = c.card_unique_effect_summary("30098", level=50)
    assert u_urara["active_status"] == "active"
    assert any("特殊条件" in d for d in u_urara["conditional_descriptions"])

    monkeypatch.setitem(
        c.cards,
        "999991",
        {"card_id": "999991", "unique_effect_reference": {"level": 30, "effects": [{"type": 999, "value": 10}]}},
    )
    u_fallback = c.card_unique_effect_summary("999991", level=30)
    assert u_fallback["conditional_descriptions"] == ["条件触发固有(类型 999)"]


def test_support_recommend_owned_box_with_one_borrow_limit(tmp_path):
    # Save one owned card (10001 covers 200162 道恶○) with unknown LB
    api.dispatch(
        {"action": "support.box.upsert", "card_id": "10001", "limit_breaks": None, "level": None},
        storage_root=tmp_path,
    )
    # Also save 30028 with 2LB (covers e.g. 200351 弧线的教授 / 200122 弯道恢复 etc.)
    api.dispatch(
        {"action": "support.box.upsert", "card_id": "30028", "limit_breaks": 2, "level": None},
        storage_root=tmp_path,
    )
    res = api.dispatch(
        {
            "action": "support.recommend",
            "server": "cn",
            "deck_purpose": "parent",
            "skills": ["200162", "全神贯注", "末脚", "先行直线○"],
            "use_saved_box": True,
            "owned_only": True,
            "allow_one_borrow": True,
            "max_cards": 6,
        },
        storage_root=tmp_path,
    )
    assert res["ok"] is True, res
    out = res["result"]
    assert out["ownership_known"] is True
    cards = out["recommended_cards"]
    borrow_cards = [x for x in cards if x["ownership"] == "borrow_candidate"]
    assert len(borrow_cards) <= 1
    assert out["deck_effects_summary"]["borrow_count"] == len(borrow_cards)
    if borrow_cards:
        assert borrow_cards[0]["effects_source"] == "borrow_max_reference"
    owned_10001 = [x for x in cards if x["card"]["card_id"] == "10001"]
    if owned_10001:
        assert owned_10001[0]["effects_effective"] is None
        assert owned_10001[0]["effects_source"] == "owned_lb_unknown"


def test_support_box_multi_account_switch_isolation_and_import_export(tmp_path):
    box_file = tmp_path / "support_card_box.json"
    box_file.write_text(
        json.dumps(
            {
                "schema_version": "uma.support_box.v1",
                "cards": {
                    "30028": {"card_id": "30028", "limit_breaks": 4, "level": 50},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1. v1 auto-upgrade on read
    v1_read = api.dispatch({"action": "support.box.get"}, storage_root=tmp_path)
    assert v1_read["ok"] is True
    out = v1_read["result"]
    assert out["schema_version"] == "uma.support_box.v2"
    assert out["active_account"] == "default"
    assert out["account_label"] == "默认账号"
    assert out["count"] == 1
    assert "30028" in out["cards"]

    # 2. Create and switch to 小号
    sw = api.dispatch(
        {"action": "support.box.accounts.switch", "label": "小号", "create": True},
        storage_root=tmp_path,
    )
    assert sw["ok"] is True
    alt = sw["result"]
    alt_id = alt["active_account"]
    assert alt_id != "default"
    assert alt["account_label"] == "小号"
    assert alt["count"] == 0
    assert alt["cards"] == {}
    assert {a["id"] for a in alt["accounts"]} == {"default", alt_id}

    # 3. Upsert into 小号 and verify isolation with default
    up_alt = api.dispatch(
        {"action": "support.box.upsert", "card_id": "10001", "limit_breaks": 1, "level": None},
        storage_root=tmp_path,
    )
    assert up_alt["ok"] is True
    assert set(up_alt["result"]["cards"].keys()) == {"10001"}

    default_get = api.dispatch({"action": "support.box.get", "account_id": "default"}, storage_root=tmp_path)
    assert default_get["ok"] is True
    assert set(default_get["result"]["cards"].keys()) == {"30028"}

    # 4. support.recommend isolation between default and 小号
    rec_alt = api.dispatch(
        {
            "action": "support.recommend",
            "server": "cn",
            "skills": ["200162"],
            "use_saved_box": True,
            "owned_only": True,
            "allow_one_borrow": False,
        },
        storage_root=tmp_path,
    )
    assert rec_alt["ok"] is True
    assert [c["card"]["card_id"] for c in rec_alt["result"]["recommended_cards"]] == ["10001"]

    rec_default = api.dispatch(
        {
            "action": "support.recommend",
            "server": "cn",
            "skills": ["200162"],
            "use_saved_box": True,
            "owned_only": True,
            "allow_one_borrow": False,
            "account_id": "default",
        },
        storage_root=tmp_path,
    )
    assert rec_default["ok"] is True
    assert rec_default["result"]["recommended_cards"] == []

    # 5. Export from default and import into 小号 (with unknown card skipped)
    exp = api.dispatch({"action": "support.box.export", "account_id": "default"}, storage_root=tmp_path)
    assert exp["ok"] is True
    export_obj = exp["result"]["export"]
    assert export_obj["schema_version"] == "uma.support_box.export.v1"
    assert export_obj["account_id"] == "default"
    assert export_obj["cards"] == [{"card_id": "30028", "limit_breaks": 4, "level": 50}]

    imp_payload = {
        "schema_version": export_obj["schema_version"],
        "cards": [*export_obj["cards"], {"card_id": "999999999", "limit_breaks": 0, "level": None}],
    }
    imp_merge = api.dispatch(
        {"action": "support.box.import", "data": imp_payload, "account_id": alt_id, "replace": False},
        storage_root=tmp_path,
    )
    assert imp_merge["ok"] is True
    assert imp_merge["result"]["imported_count"] == 1
    assert imp_merge["result"]["skipped_unknown"] == 1
    assert set(imp_merge["result"]["cards"].keys()) == {"10001", "30028"}

    imp_replace = api.dispatch(
        {"action": "support.box.import", "data": export_obj, "account_id": alt_id, "replace": True},
        storage_root=tmp_path,
    )
    assert imp_replace["ok"] is True
    assert set(imp_replace["result"]["cards"].keys()) == {"30028"}

    # 6. Default account deletion protection & deleting 小号 resets active_account
    del_default = api.dispatch({"action": "support.box.accounts.delete", "account_id": "default"}, storage_root=tmp_path)
    assert del_default["ok"] is False
    assert del_default["result"]["error"] == "cannot_delete_default_account"

    del_alt = api.dispatch({"action": "support.box.accounts.delete", "account_id": alt_id}, storage_root=tmp_path)
    assert del_alt["ok"] is True
    assert del_alt["result"]["active_account"] == "default"
    assert [a["id"] for a in del_alt["result"]["accounts"]] == ["default"]

