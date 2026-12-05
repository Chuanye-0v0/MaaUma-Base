"""Regression coverage for historical overseas wisdom previews at the HP cap."""
from dataclasses import replace
from pathlib import Path

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True)
def pacer_imports():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        yield


RUN = "synthetic"
OBSERVED = "wisdom_clipped_at_full_hp_same_run_observed"
ANCHOR = "wisdom_clipped_at_full_hp_scenario_anchor"


def _record(turn, calendar):
    from core.auto_trainer.larc_calendar import period_at
    from core.auto_trainer.larc_tail263.consumer import TABS

    source = {"run_session_id": RUN, "turn_index": turn, "sha256": "a" * 64}
    metadata = {}
    for tab in TABS:
        energy = {"source": source, "status": "accepted", "unit": "points",
                  "clipped": False, "before_points": [60, 60],
                  "requested_delta_points": [-15, -15], "applied_delta_points": [-15, -15]}
        if tab == "wisdom":
            energy.update(clipped=True, before_points=[100, 100],
                          requested_delta_points=None, applied_delta_points=[0, 0])
        metadata[tab] = {"expectation": 40, "energy_observation": energy}
    return {"run_session_id": RUN, "turn_index": turn, "calendar_ordinal": calendar,
            "period": period_at(calendar), "known_owned_levels": [0] * 10,
            "raw_gains": {tab: {k: 10 if k == tab else 0 for k in TABS} for tab in TABS},
            "skill_points": dict.fromkeys(TABS, 5), "forecast_metadata": metadata,
            "risk_observations": {tab: {**source, "source": source, "failure_rate": 0,
                                         "public_training_level": 6} for tab in TABS}}


def _energy(rec, tab="wisdom"):
    return rec["forecast_metadata"][tab]["energy_observation"]


def _menus(records, **scenario):
    from core.auto_trainer import larc_expedition_kernel as kernel
    from core.auto_trainer.larc_tail263 import consumer, production
    from core.auto_trainer.state import TrainingTurnState

    state = TrainingTurnState("training_menu", current_stats=dict.fromkeys(consumer.TABS, 500))
    return consumer._menus(records, production._risk_annotations(records), state, [0] * 10,
                           40, 100, {"calendar": 60, **scenario}, kernel)


def _assert_wisdom(menu, audits, mode, bounds, source_turns):
    assert [a.action_id for a in menu.actions] == [
        "future:speed", "future:stamina", "future:power", "future:guts", "future:wisdom"]
    action = menu.actions[-1]
    assert mode in action.assumptions
    assert action.hp_delta == bounds[0]
    audit = next(a for a in audits if a["source_turn"] == 35 and a["training"] == "wisdom")
    assert audit["fallback_mode"] == mode
    assert audit["past_HP_request_range"] == bounds
    assert audit["source_turns"] == source_turns
    return audit


@pytest.mark.parametrize("turn,day", [(56, 60), (57, 61), (58, 62), (59, 63)])
def test_clipped_wisdom_keeps_four_menus_and_activates_tail(turn, day, monkeypatch):
    from core.auto_trainer import larc_expedition_kernel as kernel
    from core.auto_trainer.config import UGParentGoal
    from core.auto_trainer.larc_adaptation import selected_upgrade_cost
    from core.auto_trainer.larc_calendar import period_at
    from core.auto_trainer.larc_first_expedition_reference import SCHEMA
    from core.auto_trainer.larc_tail263 import consumer, production
    from core.auto_trainer.state import TrainingCandidate, TrainingTurnState

    records = [_record(t, d) for t, d in zip(range(35, 40), (36, 37, 38, 39, 41))]
    # T36 loses its menu but its independently bound wisdom preview is still evidence.
    records[1]["forecast_metadata"]["speed"]["expectation"] = None
    _energy(records[1]).update(clipped=False, before_points=[60, 60],
                               requested_delta_points=[4, 6], applied_delta_points=[4, 6])
    _energy(records[2]).update(clipped=False, before_points=[60, 60],
                               requested_delta_points=None, applied_delta_points=[5, 7])
    sample = _record(turn, day)
    capture = {"run_session_id": RUN, "turn_index": turn}
    options = [TrainingCandidate(tab, {**gains, "skill_pt": sample["skill_points"][tab]},
                                 failure_rate=0, raw_data={"capture": capture},
                                 scenario_mechanics={"larc": {"vitality_preview": {
                                     "source": capture, "status": "accepted",
                                     "unit": "percent_of_current_max",
                                     "delta_percent": 5 if tab == "wisdom" else -15}}})
               for tab, gains in sample["raw_gains"].items()]
    state = TrainingTurnState("training_menu", turn=turn, vitality=60, training_options=options,
                              current_stats=dict.fromkeys((*consumer.TABS, "skill_pt"), 500),
                              scenario_state={"scenario": "larc",
                                              "larc_period": {"status": "verified", "value": period_at(day)},
                                              "larc_growth_observation": {"status": "accepted",
                                                                          "turn_index": turn, "expectation": 40}})
    goal = replace(UGParentGoal.default(), scenario="larc", larc_policy={"variant": "baseline"})
    scenario = production.scenario(state, goal)
    scenario.update(capacity_points=100, overseas_wisdom_hp_recovery_range=[11, 12])
    owned = [2] * 10
    upgraded = [3, *owned[1:]]
    cost = selected_upgrade_cost(owned, upgraded)
    quote = {**capture, "through_turn": turn, "calendar": day, "basket_id": "facility",
             "targets": upgraded, "cost": cost, "price_basis": "accepted_current_shop_quote", "legal": True}
    ranked_menus = []
    rank = kernel.rank

    def capture_rank(current, **kwargs):
        ranked_menus.append(current.menus)
        return rank(current, **kwargs)

    monkeypatch.setattr(kernel, "rank", capture_rank)
    result = consumer.evaluate_current(
        state, goal, baseline_rows=[{"action_id": c.action_id, "failure_rate": 0, "score": 1} for c in options],
        accepted_current_sample={"status": "accepted", "run_session_id": RUN, "sample": sample},
        phase_archive={"schema_version": SCHEMA, "run_session_id": RUN, "records": records},
        past_risk_annotations=production._risk_annotations(records), scenario=scenario,
        purchase_options=[quote],
        current_context={"status": "accepted", "run_session_id": RUN, "through_turn": turn,
                         "levels": owned, "balance_current": True, "points": cost})
    assert result["research"]["active"], result["research"]
    coverage = result["coverage"]
    assert coverage["past_menu_skipped"] == [{"turn": 36, "reason": "past_owned_or_expectation_unknown:T36"}]
    assert coverage["past_menus_used"] == 4
    assert coverage["future_steps"] == 60 - turn
    assert len(ranked_menus) == 2  # Both the original and the paid projection reached the kernel.
    for menus in ranked_menus:
        assert [m.source_id for m in menus] == ["real-past-T35", "real-past-T37", "real-past-T38", "real-past-T39"]
        _assert_wisdom(menus[0], coverage["past_projection_audit"], OBSERVED, [4, 7], [36, 37])


@pytest.mark.parametrize("key", ["overseas_wisdom_hp_recovery_range", "clipped_wisdom_hp_points_range"])
def test_all_clipped_uses_explicit_anchor(key):
    records = [_record(35, 36), _record(37, 38)]
    _energy(records[0])["before_points"] = [98, 99]
    menus, audits = _menus(records, **{key: [4, 8]})
    audit = _assert_wisdom(menus[0], audits, ANCHOR, [4, 8], [])
    assert audit["scenario_key"] == key
    assert audit["past_HP_anchor_range"] == [98, 99]


def test_clipping_is_relative_to_the_observed_historical_capacity():
    record = _record(35, 36)
    energy = _energy(record)
    energy["capacity_points"] = [100, 120]
    with pytest.raises(ValueError, match="^past_requested_or_anchor_HP_unknown:T35:wisdom$"):
        _menus([record], overseas_wisdom_hp_recovery_range=[4, 8])
    energy["before_points"] = [100, 120]
    menus, audits = _menus([record], overseas_wisdom_hp_recovery_range=[4, 8])
    _assert_wisdom(menus[0], audits, ANCHOR, [4, 8], [])


@pytest.mark.parametrize("tab", ["speed", "stamina", "power", "guts"])
def test_clipped_non_wisdom_is_rejected(tab):
    record = _record(35, 36)
    _energy(record, tab).update(clipped=True, requested_delta_points=None, before_points=[100, 100])
    with pytest.raises(ValueError, match=f"^past_requested_or_anchor_HP_unknown:T35:{tab}$"):
        _menus([record], overseas_wisdom_hp_recovery_range=[4, 8])


@pytest.mark.parametrize("before", [None, [90, 98], [100, 99], [100], [99, float("nan")], [-1, 100]])
def test_clipped_wisdom_needs_valid_near_cap_before(before):
    record = _record(35, 36)
    _energy(record)["before_points"] = before
    with pytest.raises(ValueError, match="^past_requested_or_anchor_HP_unknown:T35:wisdom$"):
        _menus([record], overseas_wisdom_hp_recovery_range=[4, 8])


@pytest.mark.parametrize("anchor", [None, [0, 5], [8, 4], [True, 5], [5, float("inf")], [5]])
def test_no_valid_recovery_source(anchor):
    with pytest.raises(ValueError, match="^past_requested_or_anchor_HP_unknown:T35:wisdom$"):
        _menus([_record(35, 36)], overseas_wisdom_hp_recovery_range=anchor)


@pytest.mark.parametrize("changes", [
    {"status": "unknown"}, {"unit": "percent"},
    {"source": {"run_session_id": "other", "turn_index": 35}},
    {"source": {"run_session_id": RUN, "turn_index": 34}},
])
def test_fallback_requires_bound_target_observation(changes):
    record = _record(35, 36)
    _energy(record).update(changes)
    with pytest.raises(ValueError, match="^past_energy_source_unknown:T35$"):
        _menus([record], overseas_wisdom_hp_recovery_range=[4, 8])


@pytest.mark.parametrize("case", ["other_run", "wrong_turn", "domestic", "unknown_status",
                                  "wrong_unit", "unknown_clip", "nonpositive_range"])
def test_unqualified_donor_cannot_supply_recovery(case):
    donor = _record(37, 30 if case == "domestic" else 38)
    energy = _energy(donor)
    energy.update(clipped=False, before_points=[60, 60], requested_delta_points=None,
                  applied_delta_points=[4, 8])
    if case == "other_run":
        donor["run_session_id"] = "other"
        energy["source"] = {"run_session_id": "other", "turn_index": 37}
    elif case == "wrong_turn":
        energy["source"] = {"run_session_id": RUN, "turn_index": 36}
    elif case == "unknown_status":
        energy["status"] = "unknown"
    elif case == "wrong_unit":
        energy["unit"] = "percent"
    elif case == "unknown_clip":
        energy["clipped"] = None
    elif case == "nonpositive_range":
        energy["applied_delta_points"] = [0, 8]
    with pytest.raises(ValueError, match="^past_requested_or_anchor_HP_unknown:T35:wisdom$"):
        _menus([_record(35, 36), donor])
