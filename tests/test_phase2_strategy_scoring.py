"""Phase 2: real public scoring over synthetic training menus, no installed run data."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        from core.auto_trainer import config, larc_calendar, larc_opening, larc_score_tuning
        from core.auto_trainer import larc_strategy_params, larc_timeline_workflow, larc_user_preferences, state

        with patch.object(larc_user_preferences, "runtime_enabled", return_value=True):
            yield SimpleNamespace(
                config=config, calendar=larc_calendar, opening=larc_opening, tuning=larc_score_tuning,
                params=larc_strategy_params, workflow=larc_timeline_workflow, prefs=larc_user_preferences,
                state=state,
            )


@pytest.fixture(autouse=True)
def empty_cache(api):
    api.opening._BASELINE_CACHE.clear()


def make_goal(api, **policy):
    raw = api.config.UGParentGoal.default().to_dict()
    raw.update(scenario="larc", larc_policy={"variant": "baseline", "revision": "2.3", **policy})
    goal = api.config.UGParentGoal.from_dict(raw)
    api.config.validate_goal_config(goal)
    return goal


def menu(api, turn=30):
    tabs = []
    for i, stat in enumerate(api.state.TRAINING_TYPES):
        mei = {"identity": {"status": "known", "character_id": "satake_mei"},
               "role": {"status": "accepted", "kind": "friend"}}
        source = {"run_session_id": "synthetic", "turn_index": turn,
                  "absolute_path": "synthetic.png", "sha256": "a" * 64}
        people = {"schema_version": "larc_training_participants.v1", "status": "accepted",
                  "training_type": stat, "participants": [mei] if stat == "speed" else []}
        tabs.append(api.state.TrainingCandidate(
            training_type=stat, stats_gain={stat: 12 + i, "skill_pt": 6}, failure_rate=0, confidence=.95,
            scenario_mechanics={"larc": {"training_participants": people}},
            raw_data={"capture": source, "effective_support_count": int(stat == "speed")},
        ))
    period = {**api.calendar.period_at(turn), "stage": "classic" if turn >= 24 else "junior"}
    return api.state.TrainingTurnState(
        screen="training_menu", turn=turn, vitality=65, training_options=tabs,
        current_stats={**dict.fromkeys(api.state.TRAINING_TYPES, 500), "skill_pt": 300},
        scenario_state={"scenario": "larc", "max_vitality": 100,
                        "larc_period": {"status": "verified", "value": period}},
    )


@pytest.mark.parametrize("key", [
    "late_far_surplus_ordinals", "rest_scenarios", "default_attribute_weights",
    "year1_coefficients", "first_exp_entry_band", "second_exp_mei_courage_band",
    "second_exp_fallback_band",
])
def test_json_array_preserves_numeric_semantics_and_cache_hits(api, key):
    defaults = api.params.PRESET_2_3_PRO
    overrides = json.loads(json.dumps({key: getattr(defaults, key)}))
    goal = make_goal(api, strategy22_params=overrides)
    original = deepcopy(goal.larc_policy)
    state = menu(api)
    reference = api.opening.LarcOpeningStrategy(make_goal(api)).evaluate(state)
    engine = api.opening.LarcOpeningStrategy(goal)
    with patch.object(engine, "_evaluate_baseline_uncached", wraps=engine._evaluate_baseline_uncached) as raw:
        first = engine.evaluate(state)
        assert first == reference
        assert first.action == "train" and len(first.scored_candidates) >= 5
        first.scored_candidates[0]["score"] = -1
        assert engine.evaluate(state) == reference
        assert raw.call_count == 1
    assert goal.larc_policy == original
    assert api.params.params_for_goal(goal) == defaults


@pytest.mark.parametrize("key, bad", [
    ("late_far_surplus_ordinals", "63,65"), ("late_far_surplus_ordinals", [63, True]),
    ("late_far_surplus_ordinals", [[63], 65]), ("late_far_surplus_ordinals", [1.2, 2]),
    ("rest_scenarios", []), ("rest_scenarios", [[30], [70, .5]]),
    ("rest_scenarios", [[30, .5], [70, float("nan")]]),
    ("rest_scenarios", [[30, -1]]), ("rest_scenarios", [[50, 0]]),
    ("rest_scenarios", [[True, 1]]), ("rest_scenarios", [[30, ["1"]]]),
    ("year1_coefficients", [1, 2]), ("year1_coefficients", [1] * 6 + [False]),
    ("default_attribute_weights", [["bogus", 1.0]]),
    ("default_attribute_weights", [["speed", 1], ["speed", 2]]),
    ("default_attribute_weights", [["speed", {"value": 1}]]),
    ("first_exp_entry_band", [80]), ("second_exp_mei_courage_band", [90, 70]),
    ("second_exp_fallback_band", [True, 95]), ("purchase_beam_width", 4.2),
    ("restore_high_stat_value", "false"), ("default_failure_limit", True),
    ("future_discount", float("inf")), ("default_after_target_credit", []),
])
def test_invalid_arrays_and_scalar_types_rejected_during_goal_validation(api, key, bad):
    goal = make_goal(api)
    invalid = replace(goal, larc_policy={**goal.larc_policy, "strategy22_params": {key: bad}})
    with pytest.raises(ValueError, match=key):
        api.config.validate_goal_config(invalid)


def test_nested_extension_cache_key_and_unsupported_object_fallback(api, monkeypatch):
    state = menu(api)
    goal = make_goal(api)
    engine = api.opening.LarcOpeningStrategy(goal)
    original = api.params.PRESET_2_3_PRO
    opaque = {"nested": [{"values": [0.25, 0.75]}]}
    monkeypatch.setitem(api.params.PRESET_REGISTRY, "2.3", api.params.with_ext(original, synthetic=opaque))
    with patch.object(engine, "_evaluate_baseline_uncached", wraps=engine._evaluate_baseline_uncached) as raw:
        first = engine.evaluate(state)
        assert engine.evaluate(state) == first
        assert raw.call_count == 1
        opaque["nested"][0]["values"][1] = 0.5
        assert engine.evaluate(state) == first
        assert raw.call_count == 2
        opaque["nested"][0]["values"][1] = bytearray(b"opaque")
        assert engine.evaluate(state) == engine.evaluate(state) == first
        assert raw.call_count == 4


def workflow(api, enabled=False, rules=False):
    stage = {"id": "s", "label": "Synthetic", "enabled": rules, "rules": []}
    if rules:
        stage["rules"].append({"id": "r", "label": "Speed", "effects": {"training_multipliers": {"speed": 5}}})
    return api.workflow.normalize({"enabled": enabled, "stages": [stage]})


@pytest.mark.parametrize("turn", [15, 30])
@pytest.mark.parametrize("rules", [False, True])
def test_disabled_workflow_preserves_editor_data_and_full_builtin_scoring(api, turn, rules):
    state = menu(api, turn)
    base = make_goal(api)
    stored = workflow(api, enabled=False, rules=rules)
    disabled = make_goal(api, decision_preferences={"workflow": stored})
    assert api.prefs.normalize(disabled.larc_policy["decision_preferences"])["workflow"] == stored
    assert not api.workflow.enabled(disabled)
    assert api.prefs.values(disabled) == api.prefs.values(base)
    assert api.prefs.values(disabled)["mei_bonus"] == 1.18
    assert api.tuning.settings(disabled) == api.tuning.settings(base) == api.tuning.BUILTIN_2_3_PRO_TUNING
    reference = api.opening.LarcOpeningStrategy(base).evaluate(state)
    assert api.opening.LarcOpeningStrategy(disabled).evaluate(state) == reference
    assert next(r for r in reference.scored_candidates if r["action_id"] == "train:speed")["components"]["user_mei_bonus"] == 1.18
    assert disabled.to_dict()["larc_policy"]["decision_preferences"]["workflow"] == stored


def test_enabled_workflow_and_tuning_keep_precedence_even_if_toggled_in_place(api):
    state = menu(api)
    tuning = {"mode": "formula", "factors": {}, "formula": "base_score + 50 * is_stamina"}
    base = make_goal(api, decision_preferences={"tuning": tuning})
    goal = make_goal(api, decision_preferences={"tuning": tuning, "workflow": workflow(api, rules=True)})
    engine = api.opening.LarcOpeningStrategy(goal)
    reference = api.opening.LarcOpeningStrategy(base).evaluate(state)
    assert reference.target == "stamina"
    assert engine.evaluate(state) == reference
    goal.larc_policy["decision_preferences"]["workflow"]["enabled"] = True
    assert api.workflow.enabled(goal)
    assert api.prefs.builtin_preset_revision(goal) is None
    result = engine.evaluate(state)
    assert result.target == "speed"
    assert any(r.get("score_workflow", {}).get("status") == "applied" for r in result.scored_candidates)
    goal.larc_policy["decision_preferences"]["workflow"]["enabled"] = False
    assert engine.evaluate(state) == reference


def test_panel_normalized_disabled_stage_scores_as_absent_and_custom_values_survive(api):
    state = menu(api)
    disabled = workflow(api)
    panel = api.prefs.normalize({"workflow": disabled})
    with_stage = make_goal(api, decision_preferences=panel)
    no_stage = make_goal(api)
    reference = api.opening.LarcOpeningStrategy(no_stage).evaluate(state)
    assert api.opening.LarcOpeningStrategy(with_stage).evaluate(state) == reference
    assert with_stage.larc_policy["decision_preferences"]["workflow"] == disabled
    custom = api.prefs.normalize({"mei_bonus": 4.5, "bond": 1.2})
    plain = make_goal(api, decision_preferences=custom)
    saved = make_goal(api, decision_preferences={**custom, "workflow": disabled})
    assert api.prefs.values(saved) == api.prefs.values(plain)
    assert api.prefs.values(saved)["mei_bonus"] == 4.5
    assert api.opening.LarcOpeningStrategy(saved).evaluate(state) == api.opening.LarcOpeningStrategy(plain).evaluate(state)


def test_nondefault_json_pairs_and_ordinals_preserve_values_and_order(api):
    raw = {"late_far_surplus_ordinals": [61, 63, 65],
           "rest_scenarios": [[30, .1], [55, .6], [80, .3]],
           "default_attribute_weights": [["power", 1.5], ["stamina", .8]]}
    goal = make_goal(api, strategy22_params=raw)
    params = api.params.params_for_goal(goal)
    assert params.late_far_surplus_ordinals == (61, 63, 65)
    assert params.rest_scenarios == ((30, .1), (55, .6), (80, .3))
    assert params.default_attribute_weights == (("power", 1.5), ("stamina", .8))
    assert goal.to_dict()["larc_policy"]["strategy22_params"] == raw
    assert hash(params) == hash(api.params.params_for_goal(goal))
