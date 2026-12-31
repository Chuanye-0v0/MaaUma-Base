"""Comprehensive offline tests for mid-skill full-discount & support unique triggers."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "pacer/backend"
ASSEMBLED = ROOT / ".build/tasks/0845-event-preferences-20261230/offline/assembled"


@pytest.fixture(scope="module")
def mod():
    with backend_imports(BACKEND):
        from core.auto_trainer import mid_skill_triggers as trig
        from core.auto_trainer import larc_support_skill_startup as startup
        from core.auto_trainer import skill_schedule as sched
        from core.career_runtime import mid_skills as uaf_mid
        from core.career_runtime import services
        from scripts import larc_d1_prerace_skill_worker as worker
        with backend_imports(BACKEND / "bridges/skills/backend"):
            from core import skill_batch_purchase as d1
            yield NS(trig=trig, startup=startup, sched=sched, uaf_mid=uaf_mid,
                     services=services, worker=worker, d1=d1)


def _synth_catalog():
    return {"skills": [
        {"skill_id": "spd_a", "name_zh_cn": "速度甲", "type": "speed", "base_cost": 180, "relations": {}},
        {"skill_id": "spd_b", "name_zh_cn": "速度乙", "type": "speed", "base_cost": 160, "relations": {}},
        {"skill_id": "spd_low", "name_zh_cn": "弯道灵巧", "type": "speed", "base_cost": 120, "relations": {"upper": ["spd_gold"]}},
        {"skill_id": "spd_gold", "name_zh_cn": "弧线大师", "type": "speed", "base_cost": 180, "relations": {"lower": ["spd_low"]}},
        {"skill_id": "spd_c", "name_zh_cn": "速度丙", "type": "speed", "base_cost": 140, "relations": {}},
        {"skill_id": "spd_d", "name_zh_cn": "速度丁", "type": "speed", "base_cost": 140, "relations": {}},
        {"skill_id": "spd_e", "name_zh_cn": "速度戊", "type": "speed", "base_cost": 140, "relations": {}},
        {"skill_id": "rec_low", "name_zh_cn": "弯道恢复", "type": "recovery", "base_cost": 120, "relations": {"upper": ["rec_gold"]}},
        {"skill_id": "rec_gold", "name_zh_cn": "圆弧艺术家", "type": "recovery", "base_cost": 180, "relations": {"lower": ["rec_low"]}},
        {"skill_id": "rec_b", "name_zh_cn": "回复乙", "type": "recovery", "base_cost": 140, "relations": {}},
        {"skill_id": "rec_c", "name_zh_cn": "回复丙", "type": "recovery", "base_cost": 140, "relations": {}},
        {"skill_id": "green_1", "name_zh_cn": "顺时针○", "type": "green", "base_cost": 90, "relations": {}},
        {"skill_id": "ban_1", "name_zh_cn": "禁买技能", "type": "speed", "base_cost": 100, "relations": {}},
    ]}


def _build_inv(mod, candidates, *, points=600, owned=()):
    binding = dict(schema_version="uma.skill_capture_binding.v1", turn_id="t", capture_sha256="a" * 64,
                   captured_at_unix_ms=1000, expires_at_unix_ms=301000,
                   page_hashes=[dict(name="page_00.png", sha256="b" * 64)])
    obs = []
    for i, (sid, cost, disc) in enumerate(candidates):
        y = 480 + 170 * i
        obs.append(dict(
            skill_id=sid, display_cost=cost, recognition_confidence=0.98, cost_basis="observed_final",
            observed_discount_percent=disc,
            identity_binding=dict(status="auto_confirmed", confidence=0.98, margin=0.65, evidence_dimensions=4),
            source_evidence=[dict(source_page="capture/page_00.png", page_index=0, row_index=i,
                                  row_bbox=[30, y, 690, y + 165], fragment_only=False)]))
    inv = mod.d1.build_skill_inventory_packet(
        capture_binding=binding,
        planner_observation=dict(schema_version="uma.skill_planner_observation.v1",
                                 current_skill_pt=points, available_skills=obs),
        planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True, uses_carrots=False,
                                                            uses_clocks=False, uses_paid_currency=False)),
        build_context=dict(target_mode="parent"))
    inv["owned_skill_ids"] = list(owned)
    return inv


def test_old_plan_invariance(mod):
    legacy = {"enabled": True, "dates": [{"year_index": 2, "month": 6, "half": "first"}],
              "min_discount": 20, "max_cost": 180, "spend_percent": 60}
    norm = mod.startup.normalize_mid_skill_learning(legacy)
    assert "full_discount_trigger" not in norm
    assert "support_unique_trigger" not in norm
    assert mod.sched.has_event_triggers(norm) is False
    frozen = mod.services.freeze_services({"mid_skill_learning": legacy})
    assert "full_discount_trigger" not in frozen["mid_skill_learning"]
    assert "support_unique_trigger" not in frozen["mid_skill_learning"]


def test_real_supports_and_card_type_discrimination(mod):
    sup_path = ASSEMBLED / "pacer/backend/data/cn_uaf_end/supports.json"
    if not sup_path.is_file():
        pytest.skip("assembled supports.json not present")
    entries = {str(r["card_id"]): r for r in json.loads(sup_path.read_text(encoding="utf-8"))["entries"]}
    assert entries["30134"]["unique"]["type_0"] == 116 and entries["30134"]["unique"]["value_0"] == 1 and entries["30134"]["unique"]["value_0_3"] == 5
    assert entries["30154"]["unique"]["type_0"] == 116 and entries["30154"]["unique"]["value_0"] == 3 and entries["30154"]["unique"]["value_0_3"] == 3

    # 30175 (SSR power Ramonu) must NEVER match 30134 rule
    rules_power_ramonu = mod.trig.active_support_unique_rules({"cards": [entries["30175"]]})
    assert rules_power_ramonu == []
    # Real 30134 + 30154 match strictly by exact card_id
    rules_both = mod.trig.active_support_unique_rules({"cards": [entries["30134"], entries["30154"]]})
    assert [(r["card_id"], r["category"], r["required"]) for r in rules_both] == [
        ("30134", "speed", 5),
        ("30154", "recovery", 3),
    ]
    # Level < 30 does not unlock unique
    assert mod.trig.active_support_unique_rules({"cards": [{**entries["30134"], "level": 25}]}) == []


def test_zero_extra_visits_without_new_hints(mod):
    cat = _synth_catalog()
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
        "support_unique_trigger": {"enabled": True},
    })
    plan = {"mid_skill_learning": settings, "early_skill_allowlist": ["spd_a"], "mid_list": None}
    deck = [{"card_id": 30134, "limit_break": 4}]
    ledger = {"run_session_id": "run-1", "owned_skill_ids": []}
    visits = 0
    for turn in range(0, 72):
        date = {"year_index": turn // 24 + 1, "month": turn % 24 // 2 + 1, "half": "second" if turn % 2 else "first"}
        if mod.uaf_mid.planned_visit(plan, date, turn, 500, ledger, run_id="run-1", race_day=False,
                                     hint_tracker=None, deck_profile=deck, catalog=cat):
            visits += 1
    assert visits == 0


def test_duplicate_frames_and_low_to_full_discount_transition(mod):
    cat = _synth_catalog()
    tracker = mod.trig.new_hint_tracker("run-1")
    # Same frame / popup seen 5 times -> counted ONCE (+1)
    for _ in range(5):
        tracker, _ = mod.trig.observe_hint_text(
            tracker, run_id="run-1", turn=10, text="“速度甲”的启发等级提升了1", source_key="popup-10"
        )
    assert tracker["unverified_increments"]["速度甲"] == 1
    assert tracker["revision"] == 1

    # Suppose prior skill-page scan observed Lv2 (20% OFF)
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
    })
    ledger = mod.trig.merge_skill_page_observations(
        {"run_session_id": "run-1", "owned_skill_ids": [], "hint_baseline_increments": {}},
        {"spd_a": {"display_cost": 144, "observed_discount_percent": 20.0, "name_zh_cn": "速度甲"}},
        revision=0, turn=8,
    )
    # Lv2 + 1 = Lv3 < Lv5 -> NO extra visit!
    reasons, tplan = mod.trig.evaluate_event_triggers(
        settings, ledger, turn=11, points=500, hint_tracker=tracker, catalog=cat
    )
    assert reasons == [] and tplan is None

    # Another +2 arrives -> Lv2 + 3 = Lv5 -> triggers 1 verification visit!
    tracker, added = mod.trig.observe_hint_text(
        tracker, run_id="run-1", turn=14, text="“速度甲”的启发等级提升了2", source_key="popup-14"
    )
    assert added == 1 and tracker["unverified_increments"]["速度甲"] == 3
    reasons, tplan = mod.trig.evaluate_event_triggers(
        settings, ledger, turn=15, points=500, hint_tracker=tracker, catalog=cat
    )
    assert reasons == ["full_discount"] and tplan is not None

    # On real skill page: low discount (30%) or unknown (None) must NOT be bought as full discount
    inv_low = _build_inv(mod, [("spd_a", 126, 30.0), ("spd_b", 96, None)], points=500)
    _, diag_low = mod.startup.startup_preference(
        inv_low, cat, required=2, mode="allowlist_v1", allowlist=["spd_a", "spd_b"],
        options={"min_discount": 10, "max_skills": 2, "max_cost": 180, "spend_fraction": 0.6},
        trigger_plan=tplan,
    )
    assert diag_low["selected_skill_ids"] == []

    # Verified 40% OFF -> bought cleanly!
    inv_full = _build_inv(mod, [("spd_a", 108, 40.0)], points=500)
    _, diag_full = mod.startup.startup_preference(
        inv_full, cat, required=1, mode="allowlist_v1", allowlist=["spd_a"],
        options={"min_discount": 10, "max_skills": 2, "max_cost": 180, "spend_fraction": 0.6},
        trigger_plan=tplan,
    )
    assert diag_full["selected_skill_ids"] == ["spd_a"]
    assert diag_full["full_discount_selected"] == ["spd_a"]


def test_coincident_triggers_coalesce_into_single_visit(mod):
    cat = _synth_catalog()
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [{"year_index": 2, "month": 6, "half": "first"}],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
        "support_unique_trigger": {"enabled": True, "min_discount": 20},
    })
    plan = {"mid_skill_learning": settings, "early_skill_allowlist": ["spd_a", "spd_b"], "mid_list": None}
    tracker, _ = mod.trig.observe_hint_text(
        None, run_id="run-1", turn=34, text="“速度甲”的启发等级提升了2", source_key="p34"
    )
    deck = [{"card_id": 30134, "limit_break": 4}]
    date = {"year_index": 2, "month": 6, "half": "first"}
    job = mod.uaf_mid.planned_visit(plan, date, 34, 600, {"run_session_id": "run-1", "owned_skill_ids": []},
                                      run_id="run-1", race_day=False,
                                      hint_tracker=tracker, deck_profile=deck, catalog=cat)
    assert job is not None
    assert "date:2-06-first" in job["trigger_reasons"]
    assert "full_discount" in job["trigger_reasons"]
    assert "support_unique" in job["trigger_reasons"]
    assert job["trigger_plan"]["include_scheduled"] is True
    # Only ONE visit record for this turn; calling again on same turn returns None
    checked_ledger = {"run_session_id": "run-1", "last_checked_turn": 34, "checked_dates": ["2-06-first"], "owned_skill_ids": []}
    assert mod.uaf_mid.planned_visit(plan, date, 34, 600, checked_ledger,
                                     run_id="run-1", race_day=False,
                                     hint_tracker=tracker, deck_profile=deck, catalog=cat) is None


def test_support_unique_dedup_saturation_and_avoid_guardrail(mod):
    cat = _synth_catalog()
    # Gold + lower counts as 1 (NOT 2!)
    held_rec = mod.trig.held_category_skills(["rec_low", "rec_gold", "rec_b"], cat, "recovery", native_known=True)
    assert held_rec["confirmed_count"] == 2
    assert held_rec["confirmed_skill_ids"] == ["rec_b", "rec_gold"]

    # Saturated (3/3 recovery for 30154) -> stops triggering & stops buying
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [],
        "support_unique_trigger": {"enabled": True, "min_discount": 10},
    })
    tracker, _ = mod.trig.observe_hint_text(None, run_id="run-1", turn=20, text="“回复丙”的启发等级提升了1", source_key="p20")
    deck_30154 = [{"card_id": 30154, "limit_break": 4}]
    sat_ledger = {"run_session_id": "run-1", "owned_skill_ids": ["rec_gold", "rec_b", "rec_c"], "native_observation_covered": True}
    reasons, _ = mod.trig.evaluate_event_triggers(
        settings, sat_ledger, turn=21, points=500, hint_tracker=tracker, deck_profile=deck_30154, catalog=cat
    )
    assert reasons == []

    # Avoid guardrail: banned skill never bought even for support unique or full discount
    def_ledger = {"run_session_id": "run-1", "owned_skill_ids": [], "native_observation_covered": True}
    reasons2, tplan2 = mod.trig.evaluate_event_triggers(
        settings, def_ledger, turn=21, points=500, hint_tracker=tracker,
        deck_profile=[{"card_id": 30154, "limit_break": 4}], catalog=cat,
        default_allowlist=["rec_c", "ban_1"], default_avoid=["ban_1"],
    )
    assert reasons2 == ["support_unique"]
    inv = _build_inv(mod, [("ban_1", 60, 40.0), ("rec_c", 98, 30.0)], points=500)
    _, diag = mod.startup.startup_preference(
        inv, cat, required=2, mode="allowlist_v1", allowlist=["ban_1", "rec_c"], shared_avoid=["ban_1"],
        options={"min_discount": 10, "max_skills": 2, "max_cost": 180, "spend_fraction": 0.6},
        trigger_plan=tplan2,
    )
    assert diag["selected_skill_ids"] == ["rec_c"]
    assert "ban_1" not in diag["selected_skill_ids"]


def test_insufficient_pt_missed_hint_and_cross_run_isolation(mod):
    cat = _synth_catalog()
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [{"year_index": 2, "month": 10, "half": "first"}],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
    })
    # Cached 40% OFF costing 108 Pt, but only 150 Pt * 60% = 90 Pt available -> NO visit!
    ledger = mod.trig.merge_skill_page_observations(
        {"run_session_id": "run-A", "owned_skill_ids": []},
        {"spd_a": {"display_cost": 108, "observed_discount_percent": 40.0, "name_zh_cn": "速度甲"}},
        revision=1, turn=10,
    )
    assert mod.trig.evaluate_event_triggers(settings, ledger, turn=12, points=150, catalog=cat)[0] == []
    # Once Pt increases to 200 (120 Pt available >= 108) -> triggers!
    assert mod.trig.evaluate_event_triggers(settings, ledger, turn=13, points=200, catalog=cat)[0] == ["full_discount"]

    # Missed hint (skipped animation, tracker empty) -> NO instant visit, caught on scheduled date
    plan = {"mid_skill_learning": settings, "early_skill_allowlist": ["spd_a"], "mid_list": None}
    assert mod.uaf_mid.planned_visit(plan, {"year_index": 2, "month": 9, "half": "second"}, 41, 500,
                                     {"run_session_id": "run-A", "owned_skill_ids": []},
                                     run_id="run-A", race_day=False, hint_tracker=None, catalog=cat) is None
    assert mod.uaf_mid.planned_visit(plan, {"year_index": 2, "month": 10, "half": "first"}, 42, 500,
                                     {"run_session_id": "run-A", "owned_skill_ids": []},
                                     run_id="run-A", race_day=False, hint_tracker=None, catalog=cat) is not None

    # Cross-run isolation: run-B ignores run-A's tracker and ledger
    t_a, _ = mod.trig.observe_hint_text(None, run_id="run-A", turn=10, text="“速度甲”的启发等级提升了2", source_key="p10")
    t_b = mod.trig.tracker_from_event_progress({"run_id": "run-A", "hint_increase_observations": []}, t_a, run_id="run-B")
    assert t_b["run_id"] == "run-B" and t_b["unverified_increments"] == {}
    # pending_purchase blocks replay
    pending_ledger = {"run_session_id": "run-A", "status": "pending_purchase", "owned_skill_ids": []}
    assert mod.trig.evaluate_event_triggers(settings, pending_ledger, turn=15, points=500, hint_tracker=t_a, catalog=cat)[0] == []


def test_r2_neighbor_fade_restart_resume_and_independent_gains(mod):
    from core.uaf_cn.pilot import Pilot
    cat = _synth_catalog()
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
    })
    state = {"turn": 7}
    fake = NS(plan={"mid_skill_learning": settings}, state=state,
              log=NS(root=Path("run-r2")), movie_skip=lambda _p: True, save=state.update)
    msg = "“速度甲”的启发等级提升了3"
    # Same +3 popup while unrelated neighbor text changes/fades out -> counted ONCE (+3)
    for other in ("体力减少了13", "体力减少了13", "", "干劲上升了1"):
        labels = [(msg, 200, 420)] + ([(other, 200, 446)] if other else [])
        Pilot.story(fake, NS(labels=labels, text=f"{msg}\n{other}" if other else msg))
    assert state["hint_tracker"]["unverified_increments"] == {"速度甲": 3}

    # Simulated process restart (JSON round-trip) on the same popup -> still +3
    state["hint_tracker"] = json.loads(json.dumps(state["hint_tracker"]))
    Pilot.story(fake, NS(labels=[(msg, 200, 420)], text=msg))
    assert state["hint_tracker"]["unverified_increments"] == {"速度甲": 3}

    # Lv0 + 3 = Lv3 < Lv5 -> must NOT trigger full_discount
    led0 = mod.trig.merge_skill_page_observations(
        {"run_session_id": "run-r2", "owned_skill_ids": [], "hint_baseline_increments": {}},
        {"spd_a": {"display_cost": 180, "observed_discount_percent": 0, "name_zh_cn": "速度甲"}},
        revision=0, turn=5,
    )
    assert mod.trig.evaluate_event_triggers(settings, led0, turn=8, points=500,
                                            hint_tracker=state["hint_tracker"], catalog=cat)[0] == []

    # Same turn after popup clears (non-hint frame) -> second genuinely independent +2 accumulates to +5!
    Pilot.story(fake, NS(labels=[("剧情对白", 200, 800)], text="剧情对白"))
    msg2 = "“速度甲”的启发等级提升了2"
    Pilot.story(fake, NS(labels=[(msg2, 200, 420)], text=msg2))
    assert state["hint_tracker"]["unverified_increments"] == {"速度甲": 5}
    assert mod.trig.evaluate_event_triggers(settings, led0, turn=8, points=500,
                                            hint_tracker=state["hint_tracker"], catalog=cat)[0] == ["full_discount"]

    # Next turn with identical text/increment -> independent popup accumulates (+3 -> +8)
    state["turn"] = 9
    Pilot.story(fake, NS(labels=[(msg, 200, 420)], text=msg))
    assert state["hint_tracker"]["unverified_increments"] == {"速度甲": 8}


@pytest.mark.parametrize("start_lv,inc,expected", [
    (0, 3, False),
    (0, 4, False),
    (0, 5, True),
    (1, 4, True),
    (2, 3, True),
    (2, 4, True),
    (3, 1, False),
])
def test_r2_multistep_both_scenarios(mod, start_lv, inc, expected):
    cat = _synth_catalog()
    settings = mod.startup.normalize_mid_skill_learning({
        "enabled": True,
        "dates": [],
        "full_discount_trigger": {"enabled": True, "min_discount": 40, "target_skills": ["速度甲"]},
    })
    pct = [0, 10, 20, 30, 35, 40][start_lv]
    led = mod.trig.merge_skill_page_observations(
        {"run_session_id": "r", "owned_skill_ids": [], "hint_baseline_increments": {}},
        {"spd_a": {"display_cost": 180, "observed_discount_percent": pct, "name_zh_cn": "速度甲"}},
        revision=0, turn=5,
    )
    tracker = None
    for other in ("体力减少了13", ""):
        tracker, _, _ = mod.trig.observe_hint_frame(
            tracker, run_id="r", turn=7,
            text=f"“速度甲”的启发等级提升了{inc}\n{other}" if other else f"“速度甲”的启发等级提升了{inc}",
        )
    assert tracker["unverified_increments"]["速度甲"] == inc
    plan = {"mid_skill_learning": settings, "early_skill_allowlist": ["spd_a"], "mid_list": None}
    date = {"year_index": 1, "month": 9, "half": "first"}
    uaf_job = mod.uaf_mid.planned_visit(plan, date, 8, 500, led, run_id="r", race_day=False,
                                        hint_tracker=tracker, catalog=cat)
    ep = mod.trig.tracker_from_event_progress(
        {"run_id": "r", "hint_increase_observations": [{"name": "速度甲", "increment": inc, "hint_popup_id": "p1"}] * 3},
        run_id="r",
    )
    assert ep["unverified_increments"]["速度甲"] == inc
    timing = mod.uaf_mid.Timing(settings, ["spd_a"], {"shared_skill_lists": {"mid": None}})
    target = mod.startup.startup_target(None, "r", timing)
    larc_due = mod.startup.due_reasons(led, target, run_id="r", turn=8, points=500,
                                       timing=timing, period=date, hint_tracker=ep, catalog=cat)
    assert bool(uaf_job) is expected
    assert bool(larc_due) is expected
