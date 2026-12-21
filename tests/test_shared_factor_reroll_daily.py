"""Reroll source opt-ins on both D1 and the isolated Pacer settlement worker."""
from copy import deepcopy
from itertools import product
import json

import pytest

from test_shared_factor_profiles_daily import (
    api, LIBRARY, BLUE, W1, factor, observation, preset, profile, context, modal, _perform,
)
from test_shared_factor_pacer import pacer, d1, playback, FREE, TP, JEWEL, TAIL, plan, result, confirm


def sources(free=False, tp=False, jewel=False):
    return dict(free=free, tp=tp, jewel=jewel)


MATRIX = [sources(*bits) for bits in product((False, True), repeat=3)]


def setup(mask, *, count=4, pt=30, jewels=50):
    ctx = context(profile(), rerolls=count, tp=pt, jewels=jewels)
    ctx["harvest_preset"]["reroll_sources"] = deepcopy(mask)
    return ctx


@pytest.mark.parametrize("mask", MATRIX)
def test_daily_or_integrated_snapshot_gates_each_actual_price(api, mask):
    for price in (FREE, TP, JEWEL):
        ctx = setup(mask)
        p = ctx["harvest_preset"]
        expected = deepcopy(p)
        assert api.presets.validate_snapshot(p, LIBRARY) == expected
        integrated = api.seed.validate({
            "cycle": {"integrated":True, "max_cycles":2}, "plant":{},
            "harvest":{"preset":p, "learn_skills":False}
        }, LIBRARY)
        assert integrated["harvest"]["preset"] == expected
        shown = observation([factor(W1, 2)], **price)
        enabled = mask[price["resource"]]
        assert api.choose(shown, ctx) == ("factor_reroll" if enabled else "confirm_factors")
        state = ctx["factor_selection"]
        assert state["retained"]["score"] == 20
        if not enabled:
            assert state["done"] and state["rolls"] == 0
            with pytest.raises(RuntimeError, match="budget_unverified"):
                api.factors.authorize_factor_action("factor_reroll", shown, ctx)


def test_new_selection_is_free_only_and_switching_profile_never_transfers_spending(api, tmp_path):
    file = tmp_path / "harvest-presets.json"
    store = api.presets.empty_store()
    store["factors"] = [profile(), {**profile(), "id":"new", "name":"另一方案"}]
    store["selection"].update(factor_profile_id="daily-test", tp_budget=60, jewel_budget=99, rerolls=2)
    first = api.presets.save_store(store, file, LIBRARY)
    assert first["selection"] == dict(factor_profile_id="daily-test", skill_list_id="", rerolls=5,
                                       tp_budget=0, jewel_budget=0, reroll_sources=sources(free=True))
    first["selection"].update(reroll_sources=sources(True, True, True), tp_budget=30, jewel_budget=50)
    armed = api.presets.save_store(first, file, LIBRARY)
    assert armed == first
    frozen = api.presets.snapshot(armed)
    armed["selection"]["reroll_sources"]["free"] = False
    assert frozen["reroll_sources"]["free"] is True
    armed["selection"]["reroll_sources"]["free"] = True
    armed["selection"]["factor_profile_id"] = "new"
    updated = api.presets.save_store(armed, file, LIBRARY)
    assert updated["selection"]["reroll_sources"] == sources(free=True)
    assert updated["selection"]["tp_budget"] == updated["selection"]["jewel_budget"] == 0
    updated["selection"]["factor_profile_id"] = ""
    cleared = api.presets.save_store(updated, file, LIBRARY)
    assert cleared["selection"]["rerolls"] == 0 and cleared["selection"]["reroll_sources"] == sources()


def test_reading_or_resaving_an_old_selection_does_not_raise_limits(api, tmp_path):
    file = tmp_path / "harvest-presets.json"
    store = api.presets.empty_store()
    store["factors"] = [profile()]
    store["selection"].update(factor_profile_id="daily-test", tp_budget=13, jewel_budget=7, rerolls=1)
    file.write_text(json.dumps(store), encoding="utf8")
    saved = api.presets.load_store(file, LIBRARY)
    assert saved == store == api.presets.save_store(saved, file, LIBRARY)
    frozen = api.presets.snapshot(saved)
    assert "reroll_sources" not in frozen
    assert frozen == api.presets.validate_snapshot(frozen, LIBRARY)
    assert not api.factors._affordable(TP, frozen, {}) and not api.factors._affordable(JEWEL, frozen, {})
    frozen["reroll_sources"] = sources(True, True, True)
    assert api.presets.validate_snapshot(frozen, LIBRARY) == frozen
    assert not api.factors._affordable(TP, frozen, {}) and not api.factors._affordable(JEWEL, frozen, {})


@pytest.mark.parametrize("flags", [{"free":True}, {"free":1,"tp":False,"jewel":False},
                                     {**sources(), "other":True}, None, []])
def test_missing_or_nonboolean_permissions_do_not_mean_legacy(api, flags):
    value = {**preset(profile()), "reroll_sources":flags}
    with pytest.raises(ValueError, match="reroll_sources_invalid"):
        api.presets.validate_snapshot(value, LIBRARY)


def test_no_high_jewel_limit_can_be_implicit(api):
    value = setup(sources(jewel=True), jewels=9999)["harvest_preset"]
    with pytest.raises(ValueError, match="authorized_limit"):
        api.presets.validate_snapshot(value, LIBRARY)
    assert not api.factors._affordable(JEWEL, value, {})
    del value["reroll_sources"]
    assert api.presets.validate_snapshot(value, LIBRARY)["jewel_budget"] == 9999


@pytest.mark.parametrize("amount", [0, 10, 29, 31, 60])
def test_tp_requires_one_exact_thirty(api, amount):
    ctx = setup(sources(tp=True), pt=90)
    assert api.choose(observation([factor(BLUE)], amount=amount), ctx) == "confirm_factors"


def test_no_second_tp_even_after_pause_with_surplus_numeric_budget(api):
    ctx = setup(sources(tp=True), pt=90)
    initial = observation([factor(W1, 1)], **TP)
    comparison = observation([factor(W1, 2)], comparison=True)
    _perform(api, "factor_reroll", initial, modal(**TP), ctx)
    _perform(api, "confirm_factor_reroll", modal(**TP), comparison, ctx)
    saved = json.loads(json.dumps(ctx))
    retained = observation([factor(W1, 2)], **TP)
    _perform(api, "select_new_factors", comparison, retained, saved)
    assert api.choose(retained, saved) == "confirm_factors"
    assert saved["factor_selection"]["tp_spent"] == 30 and saved["factor_selection"]["rolls"] == 1


@pytest.mark.parametrize("mask", MATRIX)
@pytest.mark.parametrize("price", [FREE, TP, JEWEL])
def test_pacer_worker_and_bridge_use_only_the_frozen_sources(playback, mask, price):
    p = playback
    value = dict(plan(rolls=4, jewel=50), reroll_sources=mask)
    p.bind(value)
    first = result(1, price=price)
    allowed = mask[price["resource"]]
    middle = [] if price == FREE else [confirm(price)]
    p.frames = [first, *middle, result(3,compare=True), result(3,price=price), *TAIL] if allowed else [first, *TAIL]
    report = p.call()
    assert report["ok"], report["reason"]
    assert report["factor_plan"]["reroll_sources"] == mask
    assert p.actions.count("factor_reroll") == int(allowed)
    assert p.actions.count("confirm_factor_reroll") == int(allowed and price != FREE)
    assert report["factor_summary"]["tp_spent"] == (30 if allowed and price == TP else 0)
    assert report["factor_summary"]["jewel_spent"] == (20 if allowed and price == JEWEL else 0)
    assert report["factor_summary"]["rolls"] == int(allowed)
    sent = list(p.actions)
    assert p.call() == report and p.actions == sent


def test_pacer_real_prices_share_one_jewel_budget(playback):
    p = playback
    p.bind(dict(plan(rolls=4, target=None, jewel=50), reroll_sources=sources(jewel=True)))
    low, high = dict(resource="jewel",amount=13), dict(resource="jewel",amount=34)
    p.frames = [result(1,price=low),confirm(low),result(3,compare=True),result(3,price=high),
                confirm(high),result(2,compare=True),result(3,price=low),*TAIL]
    report = p.call()
    assert report["ok"],report["reason"]
    summary = report["factor_summary"]
    assert summary["jewel_spent"] == 47 and summary["rolls"] == 2 and summary["score"] == 90
    assert p.actions.count("select_original_factors") == p.actions.count("select_new_factors") == 1


@pytest.mark.parametrize("configured", [4,5])
def test_pacer_free_bonus_can_reach_five_without_spending(playback,configured):
    p = playback
    p.bind(dict(plan(rolls=configured,target=None), reroll_sources=sources(free=True)))
    p.frames = [result(1,price=FREE)]
    for stars, kept in [(2,2),(3,3),(1,3),(3,3),(2,3)]:
        p.frames += [result(stars,compare=True),result(kept,price=FREE)]
    p.frames.extend(TAIL)
    report = p.call()
    assert report["ok"] and report["factor_summary"]["rolls"] == 5
    assert report["factor_selection"]["free_rolls"]==5
    assert report["factor_plan"]["rerolls"]==configured
    assert p.actions.count("factor_reroll") == 5 and "confirm_factor_reroll" not in p.actions


def test_price_changes_cancel_no_purchase(playback):
    p = playback
    p.bind(dict(plan(rolls=4,jewel=50), reroll_sources=sources(True,True,True)))
    p.frames = [result(1,price=TP),confirm(JEWEL),result(1,price=TP),*TAIL]
    report = p.call()
    assert report["ok"] and p.actions == ["factor_reroll","cancel_factor_reroll","confirm_factors","confirm_factor_choice"]
    assert report["factor_summary"]["tp_spent"] == report["factor_summary"]["jewel_spent"] == 0


def test_pacer_plan_legacy_roundtrip_and_manual_handoff(pacer):
    helper = pacer.larc_factor_plan
    legacy = plan(jewel=8,tp=11)
    assert helper.normalize_factor_plan(legacy) == legacy
    source = dict(legacy, reroll_sources=sources(True,True,True))
    target = {}
    helper.copy_factor_plan(target, {"factor_plan":source,"terminal_skills":True})
    source["reroll_sources"]["jewel"] = False
    assert target["factor_plan"]["reroll_sources"]["jewel"] is True
    assert target["factor_plan"]["jewel_budget"] == 8
    helper.copy_factor_plan(target, {"factor_plan":source,"terminal_skills":False})
    assert target["factor_plan"]["reroll_sources"] == sources()
    assert target["factor_plan"]["rerolls"] == 0


def test_changed_source_cannot_resume_an_old_confirmation(playback):
    p = playback
    value = dict(plan(), reroll_sources=sources(tp=True))
    p.bind(value)
    p.frames = [result(1,price=TP),confirm(TP), result(2,compare=True)]
    p.stop_after_charge = True
    assert not p.call()["ok"]
    p.bind(dict(value, reroll_sources=sources(tp=True,jewel=True)))
    assert "settlement_factor_plan_changed" in p.call()["reason"]
    assert p.actions == ["factor_reroll","confirm_factor_reroll"]
