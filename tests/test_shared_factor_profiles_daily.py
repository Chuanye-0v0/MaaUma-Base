"""Offline D1 profile, receipt, and integrated-cycle checks. No device or I/O services."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports

BASE = Path(__file__).resolve().parents[1] / "backend"
ADDRESS = "127.0.0.1:65535"
BLUE, POW, PINK, TURF, GREEN = "blue:速度", "blue:力量", "pink:英里", "pink:草地", "green:胜利的鼓动"
W1, W2, W3 = "white:弯道能手", "white:直线能手", "white:春季优俊少女"
LIBRARY = {"version": 1, "skills": [], "factors": [
    {"key": key, "name": key.split(":", 1)[-1]} for key in (BLUE, POW, PINK, TURF, GREEN, W1, W2, W3)
]}


def need(key, stars=2):
    return {"key": key, "min_stars": stars}


def factor(key, stars=2):
    return {"key": key, "stars": stars}


def rules():
    return {"blue": {"keys": [BLUE, POW], "min_stars": 2},
            "pink": {"keys": [PINK, TURF], "min_stars": 3},
            "green": {"min_stars": 2},
            "white": {"groups": [[need(W1, 1), need(W2, 3)], [need(W3)], [need("custom:额外白因子")]],
                      "min_groups": 2}}


def profile(requirements=None, weights=None):
    value = {"id": "daily-test", "name": "测试", "star_weights": [1, 2, 3],
             "weights": weights if weights is not None else [dict(**need(W1, 1), weight=10)]}
    if requirements is not None:
        value["requirements"] = requirements
    return value


def preset(selected, *, rerolls=2, tp=20, jewels=80):
    return dict(version=1, skill_list=None, factor_profile=selected, rerolls=rerolls,
                tp_budget=tp, jewel_budget=jewels)


def context(selected, goals=None, **limits):
    return dict(mode="harvest", harvest_active=True, completion_submitted=True,
                harvest_preset=preset(selected, **limits), factor_goal=goals or [])


def observation(rows, *, resource="tp", amount=10, comparison=False, complete=True):
    actions = {"factor_reroll": {}, "confirm_factors": {}}
    if comparison:
        actions.update(select_original_factors={}, select_new_factors={})
    return dict(endpoint=ADDRESS, page="factor_result", frame_sha256="f" * 64, actions=actions,
                factor_observation=dict(rows=rows, complete=complete),
                factor_reroll_cost=dict(resource=resource, amount=amount))


def modal(resource="tp", amount=10):
    return dict(endpoint=ADDRESS, page="factor_reroll_confirm",
                factor_reroll_cost=dict(resource=resource, amount=amount),
                actions=dict(confirm_factor_reroll={}, cancel_factor_reroll={}))


@pytest.fixture(scope="module")
def api():
    with pytest.MonkeyPatch.context() as patch, backend_imports(BASE):
        patch.setenv("UMA_PUBLIC_ENDPOINT", ADDRESS)
        from core import factor_goals, harvest_factors, harvest_presets
        from core.autonomous_training.harvest import choose_harvest_action
        from desktop import umaa_seed_cycle
        patch.setattr(harvest_presets, "catalog", lambda: LIBRARY)
        patch.setattr(umaa_seed_cycle, "catalog", lambda: LIBRARY)
        yield SimpleNamespace(goals=factor_goals, factors=harvest_factors, presets=harvest_presets,
                              choose=choose_harvest_action, seed=umaa_seed_cycle)


def cycle_config(api, selected, goals=(), count=2, **limits):
    return api.seed.validate(dict(cycle=dict(max_cycles=count, integrated=True, targets=list(goals)),
                                  plant={}, harvest=dict(preset=preset(selected, **limits), learn_skills=False)),
                             library=LIBRARY)


def test_white_only_scope_keeps_color_goals_and_all_weights_but_ranks_white_only(api):
    settings=profile({"blue":{"keys":[BLUE],"min_stars":1}}, weights=[
        dict(key=BLUE, weight=100, min_stars=1), dict(key=W1, weight=40, min_stars=1),
        dict(key=W2, weight=10, min_stars=2, scores=[3, 3, 3]),
        dict(key="custom:额外白因子", weight=12, min_stars=1),
    ])
    blue=[factor(BLUE,3), factor(W1,1),factor(W2,1)]
    white=[factor(BLUE,1),factor(W1,3),factor(W2,2),factor("custom:额外白因子",1)]
    assert not api.factors.prefer_new(blue,white,settings)
    scoped=dict(settings,score_scope="white")
    config=cycle_config(api,scoped)
    frozen=config["harvest"]["preset"]["factor_profile"]
    assert frozen==scoped
    assert api.factors.prefer_new(blue,white,frozen)
    assert api.factors.score_factors(blue,frozen)["score"]==40
    assert api.factors.score_factors(white,frozen)["score"]==135
    assert api.goals.profile_targets_met(blue,frozen)
    assert not api.goals.profile_targets_met([factor(W1,3)],frozen)
    assert "score_scope" not in settings


def test_white_only_scope_without_enabled_rules_does_not_roll_for_color(api):
    configuration=profile(weights=[dict(key=POW, weight=60, min_stars=1)])
    scoped=dict(configuration,score_scope="white")
    ctx=context(scoped)
    assert not api.goals.allows_factor_reroll(scoped)
    assert api.choose(observation([factor(POW)],resource="free",amount=0),ctx)=="confirm_factors"
    assert ctx["factor_selection"]["retained"]["score"]==0
    assert api.goals.allows_factor_reroll(configuration)
    with pytest.raises(ValueError, match="score_scope"):
        api.presets.validate_snapshot(preset(dict(configuration,score_scope="wrong")),LIBRARY)


@pytest.mark.parametrize("goals", [[], [need(BLUE, 3)]])
@pytest.mark.parametrize("resource,amount", [("free", 0), ("tp", 10), ("jewel", 50)])
def test_preserve_initial_does_not_spend_stale_budgets_even_with_old_targets(api, goals, resource, amount):
    config = cycle_config(api, None, goals, rerolls=4, tp=90, jewels=200)
    frozen = config["harvest"]["preset"]
    assert (frozen["rerolls"], frozen["tp_budget"], frozen["jewel_budget"]) == (4, 90, 200)
    assert cycle_config(api, frozen["factor_profile"], goals, rerolls=4, tp=90, jewels=200) == config
    ctx = {**context(None, goals), "harvest_preset": frozen}
    current = observation([factor(BLUE, 1)], resource=resource, amount=amount)
    assert api.choose(current, ctx) == "confirm_factors"
    state = ctx["factor_selection"]
    assert state["done"] and state["retained"]["rows"] == [factor(BLUE, 1)]
    assert not any(state[k] for k in ("rolls", "tp_spent", "jewel_spent"))
    with pytest.raises(RuntimeError, match="not_requested"):
        api.factors.authorize_factor_action("factor_reroll", current, ctx)
    assert api.choose(current, context(None)) == "confirm_factors"


@pytest.mark.parametrize("selected", [
    profile({}, []),
    profile(None, [dict(**need(W1), weight=0)]),
    profile(None, [dict(**need(W1), weight=10, scores=[25, 0, 0])]),
    {**profile(), "star_weights": [0, 0, 0]},
])
def test_no_effective_rules_no_reroll_no_hit(api, selected):
    ctx = context(selected)
    current = observation([factor(W1, 1)])
    assert api.choose(current, ctx) == "confirm_factors"
    assert not ctx["factor_selection"].get("target_met")
    assert ctx["factor_selection"]["limit_reason"] == "no_reroll_profile_or_rules"


def test_snapshot_round_trip_and_direct_scoring_without_changing_legacy(api):
    previous = profile()
    assert api.presets.validate_snapshot(preset(previous), LIBRARY) == preset(previous)
    mixed = profile(rules(), [dict(**need(BLUE), weight=3), dict(**need(W1), weight=99, scores=[4, 21, 9])])
    request = preset(mixed)
    frozen = api.presets.validate_snapshot(request, LIBRARY)
    assert frozen == request
    mixed["requirements"]["blue"]["keys"].clear()
    mixed["weights"][1]["scores"][1] = 0
    saved = frozen["factor_profile"]
    assert saved["requirements"]["blue"]["keys"] == [BLUE, POW]
    for stars, expected in enumerate((0, 27, 18), start=1):
        assert api.factors.score_factors([factor(BLUE, stars), factor(W1, stars)], saved)["score"] == expected
    assert api.factors.score_factors([factor(W1, 3)], previous)["score"] == 30
    spec = importlib.util.spec_from_file_location("isolated_presets", BASE / "core/harvest_presets.py")
    isolated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(isolated)
    assert isolated.validate_snapshot(frozen, LIBRARY) == frozen


@pytest.mark.parametrize("requirements", [
    {"blue": {"keys": [PINK], "min_stars": 2}}, {"pink": {"keys": [], "min_stars": 2}},
    {"green": {"min_stars": 4}}, {"green": {"min_stars": True}},
    {"white": {"groups": [[need(W1)], [need(W1)]], "min_groups": 2}},
    {"white": {"groups": [[need(W1)], [need("custom:弯道能手○")]], "min_groups": 1}},
    {"white": {"groups": [[need(W1)]], "min_groups": 2}},
    {"white": {"groups": [[need(BLUE)]], "min_groups": 1}},
    {"white": {"groups": [[]], "min_groups": 1}},
])
def test_reject_wrong_color_invalid_count_and_shared_white_witness(api, requirements):
    with pytest.raises(ValueError, match="harvest_factor"):
        api.presets.validate_snapshot(preset(profile(requirements)), LIBRARY)


@pytest.mark.parametrize("scores", [[1, 2], [-1, 5, 7], [0, False, 2], [1, 2, float("nan")], [1, 2, 1000001]])
def test_direct_scores_are_finite_nonnegative_triples(api, scores):
    with pytest.raises(ValueError, match="scores_invalid"):
        api.presets.validate_snapshot(preset(profile(weights=[dict(**need(W2), weight=2, scores=scores)])), LIBRARY)


def test_and_across_colors_and_count_white_groups_once(api):
    valid = profile(rules(), [])
    colors = [factor(POW), factor(TURF, 3), factor("green:另一固有")]
    hits = [factor(W2, 3), factor("custom:额外白因子")]
    assert api.goals.profile_targets_met(colors + hits, valid)
    assert not api.goals.profile_targets_met(colors + [factor(W1, 1), factor(W2, 3)], valid)
    assert not api.goals.profile_targets_met(colors + [factor(W2, 2), factor(W3)], valid)
    for i in range(len(colors)):
        assert not api.goals.profile_targets_met(colors[:i] + colors[i+1:] + hits, valid)
    ctx = context(valid)
    assert api.choose(observation(colors + hits), ctx) == "confirm_factors"
    assert ctx["factor_selection"]["goal_source"] == "profile"
    assert api.choose(observation(colors), context(valid)) == "factor_reroll"


def _perform(api, action, before, after, ctx):
    assert api.choose(before, ctx) == action
    api.factors.authorize_factor_action(action, before, ctx)
    api.factors.mark_factor_dispatch(action, before, ctx)
    api.factors.record_factor_receipt(action, dict(performed=True, action_id=action, observation=after), ctx)


def test_profile_hit_wins_over_high_score_and_ends_round(api):
    config = profile({"blue": {"keys": [BLUE], "min_stars": 3}})
    first, second = [factor(W1, 3)], [factor(BLUE, 3)]
    assert api.factors.prefer_new(first, second, config)
    ctx = context(config)
    before = observation(first)
    after = observation(second, comparison=True)
    _perform(api, "factor_reroll", before, modal(), ctx)
    _perform(api, "confirm_factor_reroll", modal(), after, ctx)
    _perform(api, "select_new_factors", after, observation(second), ctx)
    assert api.choose(observation(second), ctx) == "confirm_factors"
    state = ctx["factor_selection"]
    assert state["retained"]["rows"] == second and state["retained"]["score"] == 0
    assert state["rolls"] == 1 and state["tp_spent"] == 10
    assert state["comparison_decision"]["reason"] == "profile_requirements"
    assert state["target_met"] is True


def test_no_hit_scoring_and_tie_keep_original_and_honor_budget(api):
    ctx = context(profile({"blue": {"keys": [BLUE], "min_stars": 3}}), rerolls=4, jewels=50)
    original = [factor(W1, 2), factor(BLUE, 1)]
    new = [factor(W1, 2), factor(POW, 2)]
    before = observation(original, resource="jewel", amount=50)
    after = observation(new, comparison=True)
    _perform(api, "factor_reroll", before, modal("jewel", 50), ctx)
    _perform(api, "confirm_factor_reroll", modal("jewel", 50), after, ctx)
    _perform(api, "select_original_factors", after, before, ctx)
    assert api.choose(before, ctx) == "confirm_factors"
    state = ctx["factor_selection"]
    assert state["retained"]["rows"] == original and state["jewel_spent"] == 50 and state["tp_spent"] == 0
    assert state["comparison_decision"]["reason"] == "tie" and state["rolls"] == 1


def test_cost_change_or_interrupted_confirmation_cannot_repeat(api):
    ctx = context(profile())
    _perform(api, "factor_reroll", observation([factor(BLUE)]), modal(), ctx)
    copied = deepcopy(ctx)
    _perform(api, "cancel_factor_reroll", modal("jewel", 20), observation([factor(BLUE)]), copied)
    assert not copied["factor_selection"]["rolls"] and copied["factor_selection"]["done"]
    api.factors.mark_factor_dispatch("confirm_factor_reroll", modal(), ctx)
    with pytest.raises(RuntimeError, match="already_submitted"):
        api.factors.next_factor_action(modal(), deepcopy(ctx))


def test_legacy_stop_takes_priority_when_a_previous_selection_already_hit_profile(api):
    selected = profile({"blue": {"keys": [BLUE], "min_stars": 3}})
    targets = [need(PINK, 3)]
    previous, fresh = [factor(BLUE, 3), factor(W1, 3)], [factor(PINK, 3)]
    assert api.factors.prefer_new(previous, fresh, selected, targets)
    assert not api.factors.prefer_new(fresh, previous, selected, targets)


def test_free_roll_can_improve_an_unmet_build_but_counts_once(api):
    selected = profile({"blue":{"keys":[BLUE],"min_stars":3}},
                       [dict(**need(W1, 1), weight=90, scores=[1, 12, 4])])
    ctx = context(selected, rerolls=1, tp=0, jewels=0)
    first = observation([factor(W1, 3)], resource="free", amount=0)
    next_rows = [factor(W1, 2)]
    after = observation(next_rows, resource="free", amount=0, comparison=True)
    _perform(api, "factor_reroll", first, after, ctx)
    _perform(api, "select_new_factors", after, observation(next_rows), ctx)
    assert api.choose(observation(next_rows, resource="free", amount=0), ctx) == "confirm_factors"
    state = ctx["factor_selection"]
    assert (state["rolls"], state["tp_spent"], state["jewel_spent"]) == (1, 0, 0)
    assert state["retained"]["score"] == 12 and state["limit_reason"] == "configured_reroll_limit"
    assert state["comparison_decision"]["reason"] == "score"


def test_interrupted_auto_generated_profile_can_only_cancel_its_old_modal(api):
    frozen = cycle_config(api, None, [need(BLUE, 3)])["harvest"]["preset"]
    ctx = {**context(None), "harvest_preset": frozen, "factor_selection":{
        "pending":{"resource":"tp","amount":10}, "tp_spent":0, "jewel_spent":0, "rolls":0}}
    _perform(api, "cancel_factor_reroll", modal(), observation([factor(BLUE)]), ctx)
    assert ctx["factor_selection"]["done"] and ctx["factor_selection"]["tp_spent"] == 0
    assert api.choose(observation([factor(BLUE)]), ctx) == "confirm_factors"


def test_unreadable_first_result_and_comparison_keep_current_without_more_spending(api):
    ctx = context(profile())
    partial = observation([], complete=False)
    assert api.choose(partial, ctx) == "confirm_factors"
    assert ctx["factor_selection"]["limit_reason"] == "factor_list_not_fully_recognized"
    ctx = context(profile())
    _perform(api, "factor_reroll", observation([factor(POW)], resource="free", amount=0), partial, ctx)
    comparing=observation([],comparison=True,complete=False)
    assert api.choose(comparing,ctx)=="select_original_factors"
    assert ctx["factor_selection"]["comparison_decision"]["reason"]=="incomplete_new_list"
    assert api.choose(partial,ctx)=="confirm_factors"
    assert ctx["factor_selection"]["done"] and ctx["factor_selection"]["rolls"]==1


@pytest.mark.parametrize("partial", [True, False])
def test_runner_keeps_original_without_formatting_an_unavailable_score(api, partial):
    from core.autonomous_training.harvest import HarvestRunner, mark_harvest_dispatch

    ctx = context(profile())
    initial = observation([factor(W1, 2)], resource="free", amount=0)
    comparing = observation([factor(W2, 1)], comparison=True, complete=not partial)
    if not partial:
        comparing["actions"].pop("select_new_factors")
    _perform(api, "factor_reroll", initial, comparing, ctx)
    def screen(page, *actions):
        return dict(page=page, endpoint=ADDRESS, actions={key: {} for key in actions})
    frames = [
        comparing, initial, screen("factor_confirm", "confirm_factor_choice"),
        screen("training_complete", "close_completed_training"), screen("home"),
    ]
    actions, progress = [], []

    def step(action, stop):
        shown = frames.pop(0)
        mark_harvest_dispatch(action, shown, ctx, "test-only")
        actions.append(action)
        return dict(action_id=action, performed=True, observation=frames[0])

    device = SimpleNamespace(context=ctx, endpoint=ADDRESS, capture=lambda: frames[0], step=step)
    runner = HarvestRunner(device, progress.append, threading.Event())
    report = runner.run(update_team=False, execute=True, learn_skills=False)
    assert report["ok"], report["reason"]
    assert actions == ["select_original_factors", "confirm_factors", "confirm_factor_choice",
                       "close_completed_training"]
    state = ctx["factor_selection"]
    assert state["retained"]["score"] == 20 and state["comparison_decision"]["new_score"] is None
    assert state["done"] and state["rolls"] == 1 and not state["tp_spent"] and not state["jewel_spent"]
    assert any("保留原因子" in row["message"] for row in progress if row.get("phase") == "factors")


def test_named_and_custom_requirements_use_observed_color_and_stars(api, monkeypatch):
    # The OCR token reader and color/star detectors are replaced by existing
    # observations; the matcher and requirements are the production code.
    readouts = {200: ("力量", "blue", 2), 265: ("草地", "pink", 3),
                335: ("新衣装固有", "green", 2), 405: ("直线能手", "white", 3),
                480: ("额外白因子", "white", 2)}
    tokens = [dict(bbox=[90, y - 10, 270, y + 10], text=v[0], confidence=.99)
              for y, v in readouts.items()]
    monkeypatch.setattr(api.factors, "_stars", lambda _, cy: readouts[cy][2])
    monkeypatch.setattr(api.factors, "_row_kind", lambda _, cy: readouts[cy][1])
    selected = profile(rules(), [])
    import numpy as np
    # Only read_factors' blank-tail check accesses the image.
    parsed = api.factors.read_factors(np.full((920, 640, 3), 255, dtype="uint8"), tokens, LIBRARY, selected)
    assert parsed["complete"] and api.goals.profile_targets_met(parsed["rows"], selected)
    assert [r["key"] for r in parsed["rows"]] == [POW, TURF, "green:新衣装固有", W2, "custom:额外白因子"]


def test_notifications_use_matched_profile_witnesses_only_once(api, tmp_path, monkeypatch):
    import sys
    mocked = Mock(return_value={"status":"accepted"})
    monkeypatch.setitem(sys.modules, "desktop.notifications", SimpleNamespace(send_event=mocked))
    config = cycle_config(api, profile({"blue":{"keys":[POW],"min_stars":2}}))
    state = dict(status="completed", target_met=True, config=config, tp_spent=0, jewel_spent=0,
                 history=[dict(target_met=True, number=1, factors=dict(frame_sha256="a"*64, rows=[factor(POW)]))])
    for _ in range(2):
        api.seed.SeedCycle._notify_factor_hit(state, tmp_path)
    assert mocked.call_count == 1
    assert POW in mocked.call_args.kwargs["content"] and "2★" in mocked.call_args.kwargs["content"]


@pytest.mark.parametrize("targets,requirements,expected,count", [
    ([], {"blue":{"keys":[POW],"min_stars":2}}, "target_factors_met", 1),
    ([], {}, "max_cycles_reached", 2),
    ([], None, "max_cycles_reached", 2),
    ([need(BLUE, 3)], {"blue":{"keys":[POW],"min_stars":2}}, "target_factors_met", 2),
    ([need(TURF, 3)], {"blue":{"keys":[POW],"min_stars":2}}, "max_cycles_reached", 2),
    ([], "preserve_initial", "max_cycles_reached", 2),
    ([need(BLUE, 3)], "preserve_initial", "target_factors_met", 2),
])
def test_real_seed_loop_uses_only_the_designated_stop_source(api, tmp_path, targets, requirements, expected, count):
    preserve = requirements == "preserve_initial"
    config = cycle_config(api, None if preserve else profile(requirements), targets, rerolls=4 if preserve else 0)
    engine = object.__new__(api.seed.SeedCycle)
    engine.root, engine.endpoint = tmp_path, ADDRESS
    engine.clock, engine.sleeper = lambda: 0, lambda _: None
    engine._notify_factor_hit = Mock()
    rolled = []

    def attempt(state, directory, task, options, source, prior, emit, stop):
        result = dict(ok=True, current_account_only=True, last_observation=dict(page="home", endpoint=ADDRESS))
        if task == "plant":
            return dict(result, reason="started_home_verified")
        rows = [factor(POW)] if not rolled else [factor(BLUE, 3)]
        ctx = dict(harvest_preset=options["preset"], factor_goal=targets)
        assert api.choose(observation(rows), ctx) == "confirm_factors"
        rolled.append(rows)
        return dict(result, reason="harvest_home_verified", factor_selection=ctx["factor_selection"])

    engine._attempt = attempt
    report = engine._run(config, lambda _: None, threading.Event())
    assert report["ok"] and report["reason"] == expected
    assert len(rolled) == report["completed_cycles"] == count
    assert engine._notify_factor_hit.call_count == int(expected == "target_factors_met")
    saved = json.loads((Path(report["output_dir"]) / "state.json").read_text(encoding="utf8"))
    assert saved["history"][-1]["factors"]["rows"] == rolled[-1]
    if preserve:
        assert saved["tp_spent"] == saved["jewel_spent"] == 0



def test_daily_harvest_adopts_carousel_without_buying_any_roll(api):
    from core.autonomous_training.harvest import HarvestRunner, mark_harvest_dispatch, authorize_harvest_action
    # Starting on card 1 with a zero budget still allows visiting both sides.
    def card(i):
        rows=[factor(W1,3 if i==2 else 1)]
        value=observation(rows)
        value.pop("factor_reroll_cost")
        value.update(factor_sheet_kind="picker",factor_card=i)
        value["actions"]={"confirm_factors":{}}
        if i:value["actions"]["factor_card_older"]={}
        if i<2:value["actions"]["factor_card_newer"]={}
        return value
    sequence=[card(i) for i in (1,2,1,0,1,2)]+[
        dict(endpoint=ADDRESS,page="factor_confirm",actions={"confirm_factor_choice":{}}),
        dict(endpoint=ADDRESS,page="training_complete",actions={"close_completed_training":{}}),
        dict(endpoint=ADDRESS,page="home",actions={})]
    log=[]
    device=SimpleNamespace(context={},endpoint=ADDRESS,capture=lambda:sequence[0])
    def step(action,stop):
        before=sequence.pop(0)
        authorize_harvest_action(action,before,device.context)
        mark_harvest_dispatch(action,before,device.context,"offline")
        log.append(action)
        return dict(action_id=action,performed=True,endpoint=ADDRESS,observation=sequence[0])
    device.step=step
    stop=SimpleNamespace(wait=lambda s:False,is_set=lambda:False)
    runner=HarvestRunner(device,lambda _:None,stop,preset=preset(profile(),rerolls=0,tp=0,jewels=0))
    out=runner.run(update_team=False,execute=True,learn_skills=False)
    assert out["ok"],out.get("reason")
    assert log==["factor_card_newer","factor_card_older","factor_card_older",
                 "factor_card_newer","factor_card_newer","confirm_factors",
                 "confirm_factor_choice","close_completed_training"]
    assert out["factor_selection"]["best_roll"]==2 and out["factor_selection"]["rolls"]==0
    assert not device.context.get("completion_submitted")


def test_picker_scan_cannot_reopen_a_paid_sheet_or_replay_an_unknown_payment(api):
    ctx=context(profile())
    ctx["factor_selection"]={"rolls":1,"tp_spent":0,"jewel_spent":0,"history":[],"done":False,
                             "picker_scan":{"cards":{},"cursor":1,"action":"factor_card_newer"}}
    paid=observation([factor(W1)])
    with pytest.raises(RuntimeError,match="picker_scope"):
        api.choose(paid,ctx)
    with pytest.raises(RuntimeError,match="picker_scope"):
        api.factors.authorize_factor_action("factor_reroll",paid,ctx)
    ctx["factor_selection"]={"pending":{"resource":"tp","amount":30},"confirmation_submitted":True}
    unowned=dict(paid,factor_sheet_kind="picker",factor_card=0)
    with pytest.raises(RuntimeError):
        api.choose(unowned,ctx)
    assert "picker_scan" not in ctx["factor_selection"]


def test_daily_paid_and_free_receipts_precede_carousel_scoring(api):
    from core.autonomous_training.harvest import HarvestRunner, mark_harvest_dispatch, authorize_harvest_action
    ctx=context(profile(),rerolls=3,tp=10,jewels=0)
    free=dict(resource="free",amount=0)
    start=dict(observation([],complete=False,**free),factor_multi_offer=True)
    new=dict(observation([],complete=False),factor_sheet_kind="rerolled",
             actions={"factor_reroll":{},"open_factor_choices":{}})
    last=dict(observation([],complete=False),factor_sheet_kind="last_reroll",
              actions={"open_factor_choices":{}},factor_reroll_cost=None)
    def card(i):
        return dict(observation([factor(W1,[1,3,2][i])]),factor_sheet_kind="picker",factor_card=i,
                    actions={"factor_card_older":{},"factor_card_newer":{},"confirm_factors":{}})
    frames=[start,modal(**free),new,modal(),last,*[card(i) for i in (2,1,0,1)],
            dict(endpoint=ADDRESS,page="factor_confirm",actions={"confirm_factor_choice":{}}),
            dict(endpoint=ADDRESS,page="training_complete",actions={"close_completed_training":{}}),
            dict(endpoint=ADDRESS,page="home",actions={})]
    log,progress=[],[]
    device=SimpleNamespace(context=ctx,endpoint=ADDRESS,capture=lambda:frames[0])
    def step(action,stop):
        shown=frames.pop(0)
        authorize_harvest_action(action,shown,ctx)
        mark_harvest_dispatch(action,shown,ctx,"offline")
        log.append(action)
        return dict(action_id=action,performed=True,endpoint=ADDRESS,observation=frames[0])
    device.step=step
    runner=HarvestRunner(device,progress.append,threading.Event())
    out=runner.run(update_team=False,execute=True,learn_skills=False)
    assert out["ok"],out["reason"]
    assert log==["factor_reroll","confirm_factor_reroll"]*2+["open_factor_choices","factor_card_older",
                "factor_card_older","factor_card_newer","confirm_factors","confirm_factor_choice","close_completed_training"]
    state=out["factor_selection"]
    assert state["picker_scores"]==[10,30,20] and state["best_roll"]==1
    assert state["rolls"]==2 and state["free_rolls"]==1 and state["tp_spent"]==10 and state["jewel_spent"]==0
    assert not any("保留初次结果" in str(msg) for msg in progress)
