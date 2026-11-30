"""Senior pre-race scope is optional, exact, and bounded in the real optimizer."""
from copy import deepcopy
import json
import sys

import pytest

from test_phase_a_outer_loop_and_tiered_skills import (
    PACER_BACKEND,
    CORE_BACKEND,
    _base_profile,
    _inv_cand,
    _master_row,
)


@pytest.fixture
def skill_api(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "path", [str(PACER_BACKEND), str(CORE_BACKEND)] + sys.path)
    monkeypatch.setenv("MAAUMA_STRATEGY_PACK_DIR", "__NONE__")
    from core.skill_knowledge import SkillKnowledgeLibrary
    from core.skill_planner import tiered_skill_compiler as compiler
    rows = [
        _master_row(
            f"cn-db:{1000+i}", f"速度{i}", group_id=1000+i,
            effects=[{"kind": "speed", "value": 0.15, "target_type": 1}],
        )
        for i in range(1, 11)
    ]
    rows.extend([
        _master_row(
            "cn-db:1011", "走位白", group_id=1011, skill_type="speed",
            type_raw="横向速度", effects=[{"kind": "lateral_speed", "value": 0.15, "target_type": 1}],
            relations={"upper": ["cn-db:1012"]},
        ),
        _master_row(
            "cn-db:1012", "上位速度金", group_id=1011, rarity="gold", group_rate=2,
            chain=["cn-db:1011", "cn-db:1012"], relations={"lower": ["cn-db:1011"]},
            effects=[{"kind": "speed", "value": 0.35, "target_type": 1}],
        ),
        _master_row(
            "cn-db:1013", "回复白", group_id=1013, skill_type="recovery",
            type_raw="体力回复",
            effects=[{"kind": "stamina_recovery", "value": 0.015, "target_type": 1}],
        ),
        _master_row(
            "cn-db:1014", "未配置速度", group_id=1014,
            effects=[{"kind": "speed", "value": 0.15, "target_type": 1}],
        ),
        _master_row(
            "cn-db:1015", "地固类", group_id=1015, skill_type="acceleration",
            type_raw="加速度", trigger_code="phase==0&activate_count_start>=3",
            condition_terms=[
                {"variable": "phase", "operator": "==", "value": 0},
                {"variable": "activate_count_start", "operator": ">=", "value": 3},
            ],
            effects=[{"kind": "acceleration", "value": 0.2, "target_type": 1}],
        ),
        _master_row(
            "cn-db:1016", "开局绿", group_id=1016, skill_type="green",
            type_raw="被动(速度)", value_raw="40",
            effects=[{"kind": "passive_speed", "value": 40, "target_type": 1}],
        ),
        _master_row("cn-db:1017", "即时速度", group_id=1017,
                    effects=[{"kind": "instant_speed", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1018", "速度回复混合", group_id=1018,
                    effects=[{"kind": "target_speed", "value": 0.15, "target_type": 1},
                             {"kind": "stamina_recovery", "value": 0.015, "target_type": 1}]),
        _master_row("cn-db:1019", "速度加速混合", group_id=1019,
                    effects=[{"kind": "target_speed", "value": 0.15, "target_type": 1},
                             {"kind": "acceleration", "value": 0.1, "target_type": 1}]),
        _master_row("cn-db:1020", "速度走位混合", group_id=1020,
                    effects=[{"kind": "target_speed", "value": 0.15, "target_type": 1},
                             {"kind": "lane_change", "value": 0.1, "target_type": 1}]),
        _master_row("cn-db:1021", "未知速度", group_id=1021,
                    effects=[{"kind": "unknown", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1022", "他人速度", group_id=1022,
                    effects=[{"kind": "target_speed", "value": 0.15, "target_type": 10}]),
        _master_row("cn-db:1023", "纯速度下位", group_id=1023,
                    relations={"upper": ["cn-db:1024"]},
                    effects=[{"kind": "target_speed", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1024", "纯速度上位", group_id=1023, rarity="gold", group_rate=2,
                    chain=["cn-db:1023", "cn-db:1024"], relations={"lower": ["cn-db:1023"]},
                    effects=[{"kind": "target_speed", "value": 0.35, "target_type": 1}]),
        _master_row("cn-db:1025", "终局填充速度", group_id=1025,
                    effects=[{"kind": "current_speed_with_natural_decel", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1026", "泥地专用速度", group_id=1026,
                    condition_terms=[{"variable": "ground_type", "operator": "==", "value": 2}],
                    effects=[{"kind": "speed", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1027", "领跑专用速度", group_id=1027,
                    condition_terms=[{"variable": "running_style", "operator": "==", "value": 1}],
                    effects=[{"kind": "speed", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1028", "跟前专用速度", group_id=1028,
                    condition_terms=[{"variable": "running_style", "operator": "==", "value": 2}],
                    effects=[{"kind": "speed", "value": 0.15, "target_type": 1}]),
        _master_row("cn-db:1029", "条件暂缺的直接速度", group_id=1029,
                    effects=[{"kind": "speed", "value": 0.15, "target_type": 1}]),
    ])
    rows[-1]["activation_branches"] = []
    rows[-1]["knowledge"]["activation_branches"] = []
    catalog = {"schema_version": "uma.cn_larc_skill_library.v1", "skills": rows}
    catalog_path = tmp_path / "senior_fixture.json"
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return compiler, catalog, SkillKnowledgeLibrary.load(catalog_path), catalog_path


def _policy(*, scoped=True):
    result = {
        "enabled": True,
        "mode": "tiered_ladder",
        "preset_id": "kawasaki_2100_dirt_loh",
        "final_target": {"style": "front"},
        "ladder": {
            "tiers": [
                {"id": "T0", "skills": [f"速度{i}" for i in range(1, 11)] + ["上位速度金"]},
                {"id": "T1", "skills": ["走位白", "回复白", "地固类"]},
            ],
            "unlisted_policy": "safe_cm_fallback",
            "combo_promotions": [
                {"combo_id": "bundle", "require_all": ["速度1"], "promote_skills": ["走位白"], "target_tier": "T0"},
            ],
            "groundwork_gate": {"enabled": True, "min_sources": 3, "reliable_active_pair": False},
        },
        "stage_policy": {
            "senior_arc": {
                "mode": "t0_only", "allowed_tiers": ["T0", "T1"], "max_skills": 8,
                "reserve_pt": 400, "allow_recovery": False,
            },
        },
    }
    if scoped:
        result["stage_policy"]["senior_arc"].update({
            "max_spend_pt": 1200,
            "skill_allowlist": [f"速度{i}" for i in range(1, 11)] + ["上位速度金", "未配置速度"],
        })
    return result


def _inventory(points=2782, cost=150):
    return {
        "current_skill_points": points,
        "owned_skill_ids": [],
        "candidates": [_inv_cand(f"cn-db:{1000+i}", cost) for i in range(1, 17)],
    }


def _compile(skill_api, policy, inventory, *, year=3, terminal=False, current_race_profile=None):
    compiler, catalog, knowledge, _ = skill_api
    return compiler.compile_tiered_skill_profile(
        _base_profile(), inventory, catalog, policy=policy, year=year,
        terminal=terminal, knowledge=knowledge, current_race_profile=current_race_profile,
    )


def _optimize(skill_api, inventory, compiled):
    from core.skill_planner.candidate_set import build_skill_candidate_set
    from core.skill_planner.catalog import SkillCatalog
    from core.skill_planner.global_optimizer import optimize_final_skill_build
    from core.skill_planner.models import SkillPurchaseContext
    from core.skill_planner.preferences import parse_skill_preference_profile
    profile = parse_skill_preference_profile(compiled)
    ctx = SkillPurchaseContext.from_dict({
        "schema_version": "uma_skill_purchase_context.v1",
        "run_session_id": "synthetic_senior", "turn_id": "synthetic_turn",
        "target_mode": "race", "trigger": "terminal",
        "current_skill_pt": inventory["current_skill_points"],
        "owned_skills": inventory["owned_skill_ids"],
        "policy": {"reserve_skill_pt": 0, "allow_gold_without_lower": True, "require_condition_match": False},
        "available_skills": inventory["candidates"],
        "race_profile": {"distance_type": "middle", "style": "front", "surface": "dirt"},
    })
    cset = build_skill_candidate_set(ctx, profile_sha256=profile.profile_sha256)
    return optimize_final_skill_build(ctx, SkillCatalog.load(skill_api[3]), profile, cset)


def test_optional_scope_normalization_and_old_stages_unchanged(skill_api):
    compiler = skill_api[0]
    legacy = compiler.normalize_stage_policy({"senior_arc": {"mode": "t0_only"}}, mode="tiered_ladder")
    assert "skill_allowlist" not in legacy["senior_arc"]
    assert "max_spend_pt" not in legacy["senior_arc"]
    raw = _policy()["stage_policy"]
    normalized = compiler.normalize_stage_policy(raw, mode="tiered_ladder")
    assert normalized["senior_arc"]["max_spend_pt"] == 1200
    assert normalized["senior_arc"]["skill_allowlist"] == raw["senior_arc"]["skill_allowlist"]
    assert compiler.normalize_stage_policy(normalized, mode="tiered_ladder") == normalized
    for mode in ("skip", "full"):
        invalid = deepcopy(raw)
        invalid["senior_arc"]["mode"] = mode
        with pytest.raises(ValueError, match="scoped_buy_requires_tier_mode"):
            compiler.normalize_stage_policy(invalid, mode="tiered_ladder")
    for key, value in (("max_spend_pt", True), ("max_spend_pt", -1), ("skill_allowlist", "速度1")):
        invalid = deepcopy(raw)
        invalid["senior_arc"][key] = value
        with pytest.raises(ValueError):
            compiler.normalize_stage_policy(invalid, mode="tiered_ladder")
    for year, terminal in ((2, False), (3, True)):
        assert _compile(skill_api, _policy(), _inventory(), year=year, terminal=terminal) == _compile(
            skill_api, _policy(scoped=False), _inventory(), year=year, terminal=terminal,
        )


def test_speed_only_default_uses_effects_not_coarse_category(skill_api):
    compiler = skill_api[0]
    default = compiler.normalize_stage_policy(mode="tiered_ladder")["senior_arc"]
    assert default == {
        "mode": "speed_only", "allowed_tiers": ["T0", "T1", "T2", "T3"],
        "max_skills": 8, "reserve_pt": 400, "allow_recovery": False, "max_spend_pt": 1200,
    }
    assert compiler.normalize_stage_policy(mode="auto_cm")["senior_arc"]["mode"] == "full"
    assert compiler.normalize_stage_policy({"senior_arc": {
        "mode": "speed_only", "max_skills": 12, "max_spend_pt": 2500, "reserve_pt": 100,
    }}, mode="tiered_ladder")["senior_arc"] == default
    conservative = compiler.normalize_stage_policy({"senior_arc": {
        "mode": "speed_only", "max_skills": 4, "max_spend_pt": 600, "reserve_pt": 800,
    }}, mode="tiered_ladder")["senior_arc"]
    assert (conservative["max_skills"], conservative["max_spend_pt"], conservative["reserve_pt"]) == (4, 600, 800)
    legacy = compiler.normalize_stage_policy({"senior_arc": {
        "mode": "t0_only", "max_skills": 10, "max_spend_pt": 1800, "reserve_pt": 250,
    }}, mode="tiered_ladder")["senior_arc"]
    assert (legacy["max_skills"], legacy["max_spend_pt"], legacy["reserve_pt"]) == (10, 1800, 250)
    policy = _policy(scoped=False)
    policy["stage_policy"]["senior_arc"] = {"mode": "speed_only", "allow_recovery": True}
    policy["ladder"]["tiers"] = [
        {"id": "T0", "skills": ["速度1", "上位速度金", "走位白", "回复白", "速度回复混合",
                                "速度加速混合", "速度走位混合", "未知速度", "他人速度", "纯速度上位"]},
        {"id": "T1", "skills": ["开局绿"]},
        {"id": "T3", "skills": ["即时速度"]},
        {"id": "T4", "skills": ["终局填充速度"]},
    ]
    inventory = _inventory()
    inventory["candidates"].extend(_inv_cand(f"cn-db:{1000+i}", 150) for i in range(17, 26))
    compiled, diag = _compile(skill_api, policy, inventory)
    expected = {"cn-db:1001", "cn-db:1017", "cn-db:1024"}
    assert set(diag["eligible_skill_ids"]) == expected
    plan = _optimize(skill_api, inventory, compiled)
    assert {row.skill_id for row in plan.purchases} == expected
    assert compiled["reserve_skill_pt"] == 1582
    # An explicit scope can exclude the unlisted lower even when it is speed;
    # the already-owned lower still permits a legitimate gold upgrade.
    policy["stage_policy"]["senior_arc"]["skill_allowlist"] = ["即时速度", "纯速度上位"]
    assert set(_compile(skill_api, policy, inventory)[1]["eligible_skill_ids"]) == {"cn-db:1017"}
    inventory["owned_skill_ids"] = ["cn-db:1023"]
    assert set(_compile(skill_api, policy, inventory)[1]["eligible_skill_ids"]) == {"cn-db:1017", "cn-db:1024"}
    del policy["stage_policy"]["senior_arc"]["skill_allowlist"]
    policy["stage_policy"]["senior_arc"]["allowed_tiers"] = ["T4"]
    assert set(_compile(skill_api, policy, inventory)[1]["eligible_skill_ids"]) == {"cn-db:1025"}


def test_speed_only_checks_actual_arc_surface_and_style_without_guessing_unknown(skill_api):
    policy = _policy(scoped=False)
    policy["stage_policy"]["senior_arc"] = {"mode": "speed_only"}
    policy["final_target"] = {"style": "leader"}
    policy["ladder"]["tiers"] = [{"id": "T0", "skills": [
        "泥地专用速度", "领跑专用速度", "跟前专用速度", "条件暂缺的直接速度"
    ]}]
    inventory = _inventory()
    inventory["candidates"] = [_inv_cand(f"cn-db:{i}", 150) for i in (1026, 1027, 1028, 1029)]
    # The real Arc preset resolves surface=turf from the existing track/distance.
    current = {"track_id": 10201, "distance_m": 2400, "style": "front"}
    _, diag = _compile(skill_api, policy, inventory, current_race_profile=current)
    assert set(diag["eligible_skill_ids"]) == {"cn-db:1028", "cn-db:1029"}
    assert {r["reason"] for r in diag["skills"] if r["skill_id"] in {"cn-db:1026", "cn-db:1027"}} == {
        "not_senior_race_compatible"
    }
    # Unknown current style must not imply the final LoH target's leader style.
    current.pop("style")
    _, diag = _compile(skill_api, policy, inventory, current_race_profile=current)
    assert set(diag["eligible_skill_ids"]) == {"cn-db:1027", "cn-db:1028", "cn-db:1029"}
    assert all(r["current_race_reason"] == "unknown_target_requirement"
               for r in diag["skills"] if r["skill_id"] in set(diag["eligible_skill_ids"]))
    assert _compile(skill_api, policy, inventory, terminal=True, current_race_profile=current) == _compile(
        skill_api, policy, inventory, terminal=True
    )


def test_scoped_optimizer_stays_in_ladder_allowlist_budget_and_count(skill_api):
    allowed = {f"cn-db:{1000+i}" for i in range(1, 11)}
    inventory = _inventory()
    compiled, diag = _compile(skill_api, _policy(), inventory)
    assert set(diag["eligible_skill_ids"]) == allowed
    assert compiled["reserve_skill_pt"] == 1582
    assert compiled["max_batch_size"] == 8
    plan = _optimize(skill_api, inventory, compiled)
    picked = {row.skill_id for row in plan.purchases}
    assert picked <= allowed
    assert len(plan.purchases) == 8
    assert inventory["current_skill_points"] - plan.remaining_skill_pt == 1200
    # Weaker discounts or fewer eligible rows never spend extra to fill eight slots.
    for points, cost, expected_count in ((2782, 400, 3), (510, 150, 0)):
        inventory = _inventory(points, cost)
        compiled, diag = _compile(skill_api, _policy(), inventory)
        plan = _optimize(skill_api, inventory, compiled)
        assert len(plan.purchases) == expected_count
        assert set(row.skill_id for row in plan.purchases) <= allowed
        assert points - plan.remaining_skill_pt <= 1200
        assert plan.remaining_skill_pt >= 400


def test_scoped_chain_cannot_import_unlisted_lower_but_allows_already_owned(skill_api):
    policy = _policy()
    inventory = _inventory()
    _, diag = _compile(skill_api, policy, inventory)
    by_id = {row["skill_id"]: row for row in diag["skills"]}
    assert by_id["cn-db:1012"]["reason"] == "senior_skill_chain_outside_allowlist"
    assert by_id["cn-db:1011"]["reason"] == "not_in_senior_skill_allowlist"
    inventory["owned_skill_ids"] = ["cn-db:1011", "cn-db:1001"]
    compiled, diag = _compile(skill_api, policy, inventory)
    assert "cn-db:1012" in diag["eligible_skill_ids"]
    assert "cn-db:1001" not in diag["eligible_skill_ids"]
    plan = _optimize(skill_api, inventory, compiled)
    assert all(row.skill_id not in inventory["owned_skill_ids"] for row in plan.purchases)
    # With only the unavailable upper in scope, lower-fallback must not
    # silently buy the unlisted prerequisite.
    unavailable = _inventory()
    unavailable["candidates"] = [_inv_cand("cn-db:1011", 90)]
    policy["stage_policy"]["senior_arc"]["skill_allowlist"] = ["上位速度金"]
    assert not _compile(skill_api, policy, unavailable)[1]["eligible_skill_ids"]


def test_scoped_groundwork_combination_cannot_pull_in_unlisted_start_sources(skill_api):
    policy = _policy()
    policy["stage_policy"]["senior_arc"]["skill_allowlist"] = ["地固类"]
    # Even when a terminal quota could promote an ordinary start source, the
    # scoped pre-race purchase cannot add it or force the unsatisfied combo.
    inventory = _inventory()
    _, diag = _compile(skill_api, policy, inventory)
    assert not diag["eligible_skill_ids"]
    assert not diag["groundwork_bundles"]
