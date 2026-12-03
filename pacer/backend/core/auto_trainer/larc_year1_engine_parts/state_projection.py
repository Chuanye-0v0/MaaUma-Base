"""Normalize score inputs, participant-independent state and Year-1 timing."""
from __future__ import annotations


def finite(hooks, value):
    return float(value) if type(value) in (int, float) and hooks.isfinite(value) else None


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(hooks, value):
    return value if type(value) in (int, float) and hooks.isfinite(value) else None


def _bounded(hooks, value, lo, hi):
    value = hooks._number(value)
    return value if value is not None and lo <= value <= hi else None


def _unit(hooks, value):
    value = hooks.finite(value)
    return value if value is not None and 0 <= value <= 1 else None


def _count(hooks, value):
    value = hooks.finite(value)
    return int(value) if value is not None and value >= 0 and value.is_integer() else None


def _vector(hooks, values):
    if isinstance(values, (tuple, list)) and len(values) == 5:
        return dict(zip(hooks.ATTRIBUTES, map(hooks._number, values)))
    values = hooks._mapping(values)
    return {axis: hooks._number(values.get(axis)) for axis in hooks.ATTRIBUTES}


def _direct(hooks, values=None, *, zero=False):
    values = hooks._mapping(values)
    default = 0 if zero else None
    return {
        "stats": dict.fromkeys(hooks.ATTRIBUTES, 0) if zero else hooks._vector(values.get("stats", values.get("stats_display_gain"))),
        **{key: hooks._number(values.get(key, default)) for key in hooks.NUMERIC},
        "charm": values.get("charm") if type(values.get("charm")) is bool else False if zero else None,
    }


def _delta_packet(hooks, packet):
    packet = hooks._mapping(packet)
    return hooks._direct(
        {
            **packet,
            **{
                key: packet.get(key, packet.get(raw))
                for key, raw in (
                    ("skill_pt", "skill_pt_gain"),
                    ("adaptation_pt", "adaptation_pt_gain"),
                    ("hp_points", "energy_delta_points"),
                    ("hp_percent_points", "energy_delta_percent_points"),
                    ("hp_cap_points", "max_energy_delta_points"),
                    ("mood", "mood_delta"),
                    ("charm", "grants_charm"),
                )
            },
        }
    )


def _current_run(hooks, state):
    ids = {hooks._mapping(option.raw_data.get("capture")).get("run_session_id") for option in state.training_options}
    ids.discard(None)
    return next(iter(ids)) if len(ids) == 1 else None


def _declared_profile(hooks, state, supplied):
    ctx = state.scenario_state
    outing = hooks._mapping(ctx.get("larc_friend_outing"))
    profile = hooks._mapping(supplied if supplied is not None else outing.get("support_card_profile", ctx.get("support_card_profile")))
    run = hooks._current_run(state)
    return profile if run is None or profile.get("run_session_id") in {None, run} else {}


def _stage(hooks, ctx, turn, run):
    outing = hooks._mapping(ctx.get("larc_friend_outing"))
    public = hooks._mapping(ctx.get("mei_outing"))
    contact = hooks._mapping(ctx.get("larc_mei_contact"))
    if run is not None and contact.get("run_session_id") not in {None, run}:
        contact = {}
    first = public.get("first_training_interaction_completed")
    if type(first) is bool:
        stage = "subsequent_proc" if first else "first_contact"
        basis = "current_first_interaction_flag"
    elif (outing.get("status") == "accepted" and outing.get("unlocked") is True) or contact.get("status") == "unlock_event_seen":
        stage, basis = "subsequent_proc", "confirmed_current_outing_or_unlock_event"
    elif contact.get("status") == "training_selected" and type(turn) is int and type(contact.get("turn_index")) is int and contact["turn_index"] < turn:
        stage, basis = "subsequent_proc", "estimated_from_prior_committed_contact"
    elif contact.get("status") == "unrecorded":
        stage, basis = "first_contact", "estimated_first_contact_without_record"
    else:
        stage, basis = None, "contact_stage_unknown"
    completed = hooks._bounded(outing.get("completed", public.get("used")), 0, 5)
    unlocked = outing.get("unlocked", public.get("unlocked"))
    return {
        "contact_stage": stage,
        "contact_basis": basis,
        "unlocked": unlocked if type(unlocked) is bool else None,
        "completed": completed,
        "next_stage": int(completed + 1) if completed is not None and completed < 5 else None,
    }


def _state_packet(hooks, state, goal, preview, profile):
    ctx = state.scenario_state
    packet = hooks._mapping(ctx.get("larc_period"))
    period = hooks._mapping(packet.get("value")) if packet.get("status") in {"verified", "accepted"} else {}
    calendar = hooks.period_ordinal(period)
    capacity = hooks._bounded(ctx.get("max_vitality"), 100, 120)
    capacity_source = "current_max_vitality"
    if capacity is None:
        lo, hi = hooks.capacity_bounds(state)
        declared = hooks._bounded(profile.get("max_vitality"), 100, 120)
        capacity = lo if lo == hi else declared if declared is not None and lo <= declared <= hi else (lo + hi) / 2
        capacity_source = (
            "bound_capacity"
            if lo == hi
            else "estimated_profile_capacity_reference"
            if capacity == declared
            else "estimated_parent_capacity_midpoint"
        )
    hp = hooks._bounded(state.vitality, 0, 100)
    growth = hooks._mapping(ctx.get("larc_growth_observation"))
    adaptation = hooks._number(growth.get("adaptation_points")) if growth.get("status") == "accepted" else None
    if adaptation is None:
        wallet = hooks._mapping(ctx.get("larc_expedition_context"))
        if wallet.get("balance_current") is True and wallet.get("through_turn") == state.turn:
            adaptation = hooks._number(wallet.get("points"))
    mood = ctx.get("mood")
    mood = 3 + hooks.MOODS[mood] if isinstance(mood, str) and mood in hooks.MOODS else hooks._bounded(mood, 1, 5)
    target = goal.get("target_stats") if isinstance(goal, dict) else goal.target_stats
    policy = goal.get("larc_policy") if isinstance(goal, dict) else goal.larc_policy
    cards = profile.get("cards")
    support_types = [card.get("type") for card in cards if isinstance(card, dict)] if isinstance(cards, list) else None
    explicit_weights = hooks._mapping(hooks._mapping(policy).get("attribute_weights"))
    weights = dict(explicit_weights)
    rev = hooks._mapping(policy).get("revision") if hooks._mapping(policy).get("variant") == "baseline" else None
    from core.auto_trainer.larc_strategy_params import (
        AUTO_ROUTED_REVISIONS,
        PRESET_REGISTRY,
        resolve_auto_preset,
    )
    from core.auto_trainer.larc_strategy_versions import _revision_version_key
    from core.auto_trainer.run_support_profile import canonical_type
    if isinstance(rev, str) and rev in PRESET_REGISTRY and (_revision_version_key(rev) >= (2, 3) or rev in AUTO_ROUTED_REVISIONS):
        if rev in AUTO_ROUTED_REVISIONS:
            raw_deck = (None if isinstance(goal, dict) else getattr(goal, "_support_deck_types", None)) or support_types or ()
            canon_deck = tuple(filter(None, (canonical_type(t) or (str(t).strip().lower() if isinstance(t, str) else None) for t in raw_deck)))
            preset = resolve_auto_preset(rev, canon_deck)
        else:
            preset = PRESET_REGISTRY[rev]
        weights = {**preset.attribute_weights_dict(), **explicit_weights}
    # The B197 engine must price the same conditional weights as the parent.
    from core.auto_trainer.larc_timeline_workflow import resolve
    arrangement = resolve(state, goal)
    if arrangement.get("status") == "matched":
        weights.update(arrangement["effects"].get("attribute_weights") or {})
    entry = hooks._mapping(ctx.get("larc_ss_entry"))
    if not entry:
        legacy = hooks._mapping(ctx.get(hooks.NONFULL_ENTRY))
        source = hooks._mapping(legacy.get("source"))
        if (source.get("run_session_id") == hooks._current_run(state)
                and source.get("turn_index") == state.turn
                and source.get("path") and source.get("sha256")):
            entry = legacy
    ready = next(
        (
            hooks._bounded(offer.get("ready_count"), 0, 5)
            for offer in (preview, entry)
            if offer.get("status") == "accepted" and hooks._bounded(offer.get("ready_count"), 0, 5) is not None
        ),
        None,
    )
    return {
        "year": period.get("year_index"),
        "junior_phase": hooks.phase_for_period(period),
        "calendar": calendar,
        "month": period.get("month"),
        "half": period.get("half"),
        "step": state.turn,
        "phase": period.get("stage"),
        "stats": hooks._vector(state.current_stats),
        "target_stats": hooks._vector(target),
        "goal_attribute_weights": {key: weights.get(key, 1.0) for key in hooks.ATTRIBUTES},
        "vitality": {"points": hp * capacity / 100 if hp is not None else None, "max_points": capacity, "percent": hp},
        "skill_pt": hooks._number(state.current_stats.get("skill_pt")),
        "adaptation_pt": adaptation,
        "mood": mood,
        "ss_ready_count": ready,
        "sss": preview.get("kind") == "SSS" if preview.get("kind") in {"SS", "SSS"} else None,
        "support_types": support_types,
        "mei": hooks._stage(ctx, state.turn, hooks._current_run(state)),
        "sources": {"vitality_capacity": capacity_source, "vitality": "current_percent_bar"},
    }
