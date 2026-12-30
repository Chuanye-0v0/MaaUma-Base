"""Offline bonus draws and designated factors through the D1/Pacer owners."""
from copy import deepcopy
import json
import threading
import pytest

from test_shared_factor_profiles_daily import (
    api, LIBRARY, BLUE, W1, PINK, GREEN, factor, observation, preset, profile, context, modal, _perform, need,
)
from test_shared_factor_pacer import pacer, d1, playback, FREE, TP, JEWEL, TAIL, plan, result, confirm
from test_shared_factor_reroll_daily import setup, sources


def roll(api, ctx, price, *, prompt=True):
    rows = [factor(W1,2)]
    before = observation(rows, **price)
    compare = observation(rows, comparison=True)
    if prompt:
        _perform(api, "factor_reroll", before, modal(**price), ctx)
        _perform(api, "confirm_factor_reroll", modal(**price), compare, ctx)
    else:
        _perform(api, "factor_reroll", before, compare, ctx)
    _perform(api, "select_original_factors", compare, before, ctx)


@pytest.mark.parametrize("old_limit", [0,1,2,3])
def test_free_event_does_not_override_smaller_selection(api, old_limit):
    ctx = setup(sources(True,True,True), count=old_limit)
    for _ in range(old_limit):
        roll(api, ctx, FREE, prompt=False)
    assert api.choose(observation([factor(W1)], **FREE), ctx) == "confirm_factors"
    assert ctx["factor_selection"]["rolls"] == old_limit
    assert ctx["harvest_preset"]["rerolls"] == old_limit


@pytest.mark.parametrize("limit", [4,5])
def test_mixed_prices_can_spend_at_most_four_receipted_paid_rolls(api, limit):
    ctx = setup(sources(True,True,True), count=limit, jewels=100)
    for _ in range(4):
        roll(api, ctx, JEWEL)
    ctx = json.loads(json.dumps(ctx))
    paid = observation([factor(W1)], **JEWEL)
    assert api.choose(paid, deepcopy(ctx)) == "confirm_factors"
    with pytest.raises(RuntimeError,match="budget_unverified"):
        api.factors.authorize_factor_action("factor_reroll", paid, ctx)
    # A free fifth draw is possible even after a historical checkpoint with
    # no count of prior free rolls. Changing its price must cancel.
    switched = deepcopy(ctx)
    _perform(api, "factor_reroll", observation([factor(W1)], **FREE), modal(**JEWEL), switched)
    _perform(api, "cancel_factor_reroll", modal(**JEWEL), paid, switched)
    assert switched["factor_selection"]["jewel_spent"] == 80
    roll(api, ctx, FREE)
    assert api.choose(observation([factor(W1)], **FREE), ctx) == "confirm_factors"
    saved = ctx["factor_selection"]
    assert (saved["rolls"], saved["free_rolls"], saved["jewel_spent"], saved["tp_spent"]) == (5,1,80,0)


def test_resumed_free_receipt_retains_the_fourth_paid_opportunity(api):
    ctx = setup(sources(True,True,True), count=4, pt=60, jewels=60)
    roll(api, ctx, FREE, prompt=False)
    roll(api, ctx, TP)
    ctx = json.loads(json.dumps(ctx))
    assert api.choose(observation([factor(W1)], **TP), deepcopy(ctx)) == "confirm_factors"
    for _ in range(3):
        roll(api, ctx, JEWEL)
    assert api.choose(observation([factor(W1)], **FREE), ctx) == "confirm_factors"
    saved = ctx["factor_selection"]
    assert (saved["rolls"], saved["free_rolls"], saved["tp_spent"], saved["jewel_spent"]) == (5,1,30,60)


def test_free_must_be_explicit_to_expand_total_limit(api):
    legacy = context(profile(), rerolls=4)
    assert api.presets.effective_rerolls(legacy["harvest_preset"]) == 4
    mask = setup(sources(tp=True, jewel=True))
    assert api.presets.effective_rerolls(mask["harvest_preset"]) == 4
    assert api.choose(observation([factor(W1)], **FREE), mask) == "confirm_factors"
    for invalid in (dict(legacy["harvest_preset"], rerolls=5),dict(mask["harvest_preset"], rerolls=5),
                    dict(setup(sources(free=True))["harvest_preset"], rerolls=6)):
        with pytest.raises(ValueError, match="resource_limit"):
            api.presets.validate_snapshot(invalid, LIBRARY)


def test_pacer_mixed_fifth_and_restart_use_charge_history(playback):
    p = playback
    p.bind(dict(plan(rolls=4,target=None,tp=30,jewel=60),reroll_sources=sources(True,True,True)))
    p.frames = [result(2,price=FREE),result(2,compare=True),result(2,price=TP),confirm(TP),
                result(2,compare=True),result(2,price=JEWEL)]
    for _ in range(3):
        p.frames.extend([confirm(JEWEL),result(2,compare=True),result(2,price=JEWEL)])
    p.frames.extend(TAIL)
    p.stop_after_charge = True
    assert not p.call()["ok"]
    p.stop_after_charge = False
    report = p.call()
    assert report["ok"],report["reason"]
    state = report["factor_selection"]
    assert (state["rolls"], state["free_rolls"], state["tp_spent"], state["jewel_spent"]) == (5,1,30,60)
    assert p.actions.count("factor_reroll") == 5 and p.actions.count("confirm_factor_reroll") == 4


def test_pacer_no_free_receipt_means_no_extra_paid_roll(playback):
    p = playback
    p.bind(dict(plan(rolls=5,target=None,tp=30,jewel=100),reroll_sources=sources(True,True,True)))
    p.frames = [result(2,price=JEWEL)]
    for _ in range(4):
        p.frames.extend([confirm(JEWEL),result(2,compare=True),result(2,price=JEWEL)])
    p.frames.extend(TAIL)
    out = p.call()
    assert out["ok"],out["reason"]
    assert out["factor_summary"]["rolls"] == 4 and out["factor_summary"]["jewel_spent"] == 80
    assert p.actions.count("confirm_factor_reroll") == 4


@pytest.mark.parametrize("choice", [BLUE, PINK])
def test_designation_does_not_buy_or_reroll(api, tmp_path, choice):
    chosen = dict(profile(weights=[]), designated_factor=choice)
    options = api.presets.empty_store()
    options["factors"] = [chosen]
    options["selection"]["factor_profile_id"] = chosen["id"]
    saved = api.presets.save_store(options, tmp_path/"store.json", LIBRARY)
    assert saved["factors"][0] == chosen
    assert saved == api.presets.load_store(tmp_path/"store.json", LIBRARY)
    snap = api.presets.snapshot(saved)
    assert snap["rerolls"] == 5 and snap["reroll_sources"] == sources(free=True)
    assert api.presets.validate_snapshot(snap, LIBRARY) == snap
    config = api.seed.validate({"cycle":{"integrated":True,"max_cycles":2},
                                "plant":{},"harvest":{"preset":snap,"learn_skills":False}}, LIBRARY)
    assert config["harvest"]["preset"] == snap
    found = [factor(PINK,3),factor(BLUE,3),factor(W1,3)]
    assert not api.goals.allows_factor_reroll(chosen)
    assert not api.goals.profile_targets_met(found, chosen)
    assert not api.goals.cycle_match_keys(found, config)
    assert api.factors.score_factors(found, chosen)["score"] == 0
    ctx = context(chosen)
    ctx["harvest_preset"] = snap
    assert api.choose(observation(found, **FREE), ctx) == "confirm_factors"
    assert ctx["factor_selection"]["rolls"] == 0
    for cost in (TP, JEWEL):
        paid = context(chosen, tp=30, jewels=100)
        with pytest.raises(RuntimeError, match="factor_reroll_not_requested"):
            api.factors.authorize_factor_action("factor_reroll", observation(found, **cost), paid)


def test_designated_factor_does_not_influence_real_scoring_or_requirements(api):
    regular = profile({"blue":{"keys":[BLUE],"min_stars":2}})
    designated = dict(regular, designated_factor=PINK)
    rows = [factor(PINK,3),factor(W1,1)]
    assert api.factors.score_factors(rows, regular) == api.factors.score_factors(rows, designated)
    assert api.goals.matching_profile_keys(rows, designated) == []
    assert api.goals.matching_profile_keys([factor(BLUE,2)], designated) == [BLUE]
    for empty in (None, "", " "):
        clean = api.presets.validate_snapshot(preset(dict(regular, designated_factor=empty)), LIBRARY)
        assert clean["factor_profile"] == regular


@pytest.mark.parametrize("bad", [GREEN, W1, "custom:速度", "blue:未知", "pink:未知", [BLUE], [PINK, BLUE],
                                 need(BLUE, 3), f"{BLUE},{PINK}"])
def test_designated_factor_requires_one_standard_blue_or_pink_key(api, bad):
    with pytest.raises(ValueError, match="harvest_designated_factor_invalid"):
        api.presets.validate_snapshot(preset(dict(profile(), designated_factor=bad)), LIBRARY)


def test_pacer_designation_only_never_authorizes_rerolls(playback):
    p = playback
    source = dict(plan(rolls=5,target=None), reroll_sources=sources(True,True,True))
    source["factor_profile"].update(weights=[], designated_factor=BLUE)
    p.bind(source)
    p.frames = [result(3,price=FREE), *TAIL]
    out = p.call()
    assert out["ok"], out["reason"]
    assert p.actions == ["confirm_factors", "confirm_factor_choice"]
    assert out["factor_plan"]["factor_profile"]["designated_factor"] == BLUE
    assert out["factor_summary"]["score"] == 0 and out["factor_summary"]["target_met"] is None
    assert out["factor_summary"]["rolls"] == 0


@pytest.mark.parametrize("prompt", [False, True])
def test_daily_harvest_runner_allows_five_repetitions_of_each_factor_control(api, prompt):
    from core.autonomous_training.harvest import HarvestRunner, mark_harvest_dispatch
    first = observation([factor(W1)], **FREE)
    comparison = observation([factor(W1)], comparison=True)
    events = [first]
    for _ in range(5):
        if prompt:
            events.append(modal(**FREE))
        events.extend([comparison, first])
    for page, actions in (("factor_confirm", {"confirm_factor_choice":{}}),
                          ("training_complete", {"close_completed_training":{}}),
                          ("home", {})):
        events.append(dict(page=page, actions=actions, endpoint=first["endpoint"]))

    class LocalActions:
        endpoint = first["endpoint"]

        def __init__(self):
            self.context = {"completion_submitted":True}
            self.log = []

        def capture(self):
            return deepcopy(events[len(self.log)])

        def step(self, action, stop):
            mark_harvest_dispatch(action, self.capture(), self.context, None)
            self.log.append(action)
            return {"action_id":action, "performed":True, "observation":self.capture()}

    device = LocalActions()
    config = setup(sources(free=True), count=4)["harvest_preset"]
    runner = HarvestRunner(device, lambda _:None, threading.Event(), preset=config)
    report = runner.run(update_team=False,execute=True,learn_skills=False)
    assert report["ok"], report.get("reason")
    assert report["factor_selection"]["free_rolls"] == 5
    assert report["factor_selection"]["rolls"] == 5
    assert device.log.count("factor_reroll") == device.log.count("select_original_factors") == 5
    assert device.log.count("confirm_factor_reroll") == (5 if prompt else 0)
    assert device.log[-3:] == ["confirm_factors", "confirm_factor_choice", "close_completed_training"]


def _run_modal_sequence(api, initial_price, confirm_frames, after_cancel=None):
    """Run HarvestRunner across a factor_reroll -> confirm modal sequence."""
    from core.autonomous_training.harvest import HarvestRunner, mark_harvest_dispatch
    first = observation([factor(W1)], **initial_price)
    comparison = observation([factor(W1)], comparison=True)
    tail = [
        dict(page="factor_confirm", actions={"confirm_factor_choice": {}}, endpoint=first["endpoint"]),
        dict(page="training_complete", actions={"close_completed_training": {}}, endpoint=first["endpoint"]),
        dict(page="home", actions={}, endpoint=first["endpoint"]),
    ]

    class SequenceStop(threading.Event):
        def __init__(self):
            super().__init__()
            self.waits = []

        def wait(self, timeout=None):
            self.waits.append(timeout)
            return False

    class SequenceDevice:
        endpoint = first["endpoint"]

        def __init__(self):
            self.context = {"completion_submitted": True}
            self.queue = [first]
            self.modal_frames = list(confirm_frames)
            self.modal_pos = 0
            self.in_modal = False
            self.idx = 0
            self.log = []
            self.captures = 0

        def capture(self):
            self.captures += 1
            if self.in_modal:
                frame = deepcopy(self.modal_frames[min(self.modal_pos, len(self.modal_frames) - 1)])
                self.modal_pos += 1
                return frame
            return deepcopy(self.queue[min(self.idx, len(self.queue) - 1)])

        def step(self, action, stop):
            current = self.capture()
            mark_harvest_dispatch(action, current, self.context, None)
            self.log.append(action)
            if action == "factor_reroll":
                self.in_modal = True
                self.modal_pos = 0
            elif action == "confirm_factor_reroll":
                self.in_modal = False
                self.queue.extend([comparison, observation([factor(W1)], **initial_price), *tail])
                self.idx = len(self.queue) - len(tail) - 2
            elif action == "cancel_factor_reroll":
                self.in_modal = False
                assert after_cancel is not None
                self.queue.extend([after_cancel, *tail])
                self.idx = len(self.queue) - len(tail) - 1
            else:
                self.idx += 1
            return {"action_id": action, "performed": True, "observation": self.capture()}

    stop = SequenceStop()
    device = SequenceDevice()
    sources_cfg = sources(free=True, tp=(initial_price["resource"] == "tp"))
    config = setup(sources_cfg, count=1, pt=30)["harvest_preset"]
    runner = HarvestRunner(device, lambda _: None, stop, preset=config)
    report = runner.run(update_team=False, execute=True, learn_skills=False)
    return report, device, stop


def test_free_reroll_rereads_doubtful_tp9_and_recovers_confirm(api):
    """Exact 0.8.44 9->9 incident: free -> tp:9 (dropped right '9') -> free."""
    report, device, stop = _run_modal_sequence(
        api, FREE, [modal("tp", 9), modal(**FREE)],
    )
    assert report["ok"], report.get("reason")
    assert device.log == [
        "factor_reroll", "confirm_factor_reroll", "select_original_factors",
        "confirm_factors", "confirm_factor_choice", "close_completed_training",
    ]
    assert report["factor_selection"]["rolls"] == 1
    assert report["factor_selection"]["free_rolls"] == 1
    assert report["factor_selection"]["tp_spent"] == 0
    assert report["factor_selection"]["jewel_spent"] == 0
    assert stop.waits == [0.2]


@pytest.mark.parametrize("bad_cost", [("tp", 9), ("tp", 30), None])
def test_free_reroll_cancels_when_reread_stays_unclear_or_paid(api, bad_cost):
    bad_modal = modal(*bad_cost) if bad_cost else modal(**FREE)
    if bad_cost is None:
        bad_modal["factor_reroll_cost"] = None
    report, device, stop = _run_modal_sequence(
        api, FREE, [deepcopy(bad_modal), deepcopy(bad_modal), deepcopy(bad_modal)],
        after_cancel=observation([factor(W1)], **FREE),
    )
    assert report["ok"], report.get("reason")
    assert device.log[:2] == ["factor_reroll", "cancel_factor_reroll"]
    assert "confirm_factor_reroll" not in device.log
    assert report["factor_selection"]["rolls"] == 0
    assert report["factor_selection"]["tp_spent"] == 0
    assert report["factor_selection"]["jewel_spent"] == 0
    assert stop.waits == [0.2, 0.2]


def test_free_reroll_cancels_jewel_immediately_without_reread(api):
    report, device, stop = _run_modal_sequence(
        api, FREE, [modal(**JEWEL)],
        after_cancel=observation([factor(W1)], **FREE),
    )
    assert report["ok"], report.get("reason")
    assert device.log[:2] == ["factor_reroll", "cancel_factor_reroll"]
    assert report["factor_selection"]["rolls"] == 0
    assert report["factor_selection"]["jewel_spent"] == 0
    assert stop.waits == []


def test_paid_reroll_cancels_doubtful_or_changed_price_without_reread(api):
    bad_modal = modal(**TP)
    bad_modal["factor_reroll_cost"] = None
    for frame in (bad_modal, modal(**JEWEL)):
        report, device, stop = _run_modal_sequence(
            api, TP, [frame],
            after_cancel=observation([factor(W1)], **TP),
        )
        assert report["ok"], report.get("reason")
        assert device.log[:2] == ["factor_reroll", "cancel_factor_reroll"]
        assert report["factor_selection"]["rolls"] == 0
        assert report["factor_selection"]["tp_spent"] == 0
        assert stop.waits == []


def test_normal_free_reroll_adds_zero_wait(api):
    report, device, stop = _run_modal_sequence(api, FREE, [modal(**FREE)])
    assert report["ok"], report.get("reason")
    assert device.log[:2] == ["factor_reroll", "confirm_factor_reroll"]
    assert stop.waits == []


def test_harvest_bridge_copy_parity():
    import hashlib
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    a = (root / "backend/core/autonomous_training/harvest.py").read_bytes().replace(b"\r\n", b"\n")
    b = (root / "pacer/backend/bridges/skills/backend/core/autonomous_training/harvest.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()
