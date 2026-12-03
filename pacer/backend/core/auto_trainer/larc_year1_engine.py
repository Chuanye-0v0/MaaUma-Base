"""Unified Year-1 L'Arc action scoring engine (b197 + combo198 + contact + close).

Projects the current Year-1 menu into a canonical state/action packet, prices
marginal utility using ``LarcStrategyParams``, and applies HP/cross-80/contact/
full-SS-completion repricing in a single pass with zero revision branching.
"""
from __future__ import annotations

from collections import defaultdict
from contextvars import ContextVar
from copy import deepcopy
from itertools import product
from math import isclose, isfinite, prod

from core.auto_trainer.larc_calendar import period_ordinal
from core.auto_trainer.larc_capacity import capacity_bounds, recover_points
from core.auto_trainer.larc_friend_outing import outing_effects
from core.auto_trainer.larc_gain_evidence import gain_evidence
from core.auto_trainer.larc_mood import MOODS
from core.auto_trainer.larc_participant_evidence import effective_domestic_charge, training_rows, visible_charge
from core.auto_trainer.larc_phase import phase_for_period
from core.auto_trainer.larc_ss_visible import ss_victory_evidence
from core.auto_trainer.larc_strategy_params import DEFAULT_PARAMS, larc_enabled, params_for_goal
from core.auto_trainer.larc_vitality_preview import accepted_preview
from core.auto_trainer.mei_outing_effects import resolve_mei_effects
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.larc_year1_engine_parts import (
    state_projection as _state_projection,
    training_projection as _training_projection,
    recovery_projection as _recovery_projection,
    ss_projection as _ss_projection,
    action_projection as _action_projection,
    scoring as _scoring,
    energy_pricing as _energy_pricing,
    charge_pricing as _charge_pricing,
    contact_pricing as _contact_pricing,
    decision as _decision,
)

# Each facade instance retains its own live patch points, including isolated imports.
_hooks = _ModuleHooks(globals())

ATTRIBUTES = ("speed", "stamina", "power", "guts", "wisdom")
NUMERIC = ("skill_pt", "adaptation_pt", "hp_points", "hp_percent_points", "hp_cap_points", "mood", "bond_gain")
ROLE = {"support": "support_card", "npc": "scenario_npc", "friend": "friend"}
REWARD = {
    "aptitude_pt": "adaptation_pt",
    "max_vitality_and_recovery": "energy_and_cap",
    "motivation_and_vitality": "energy_and_mood",
    "charge_gain": "recharge",
    "charming": "charm",
}
DOMESTIC_REST_REFERENCE = ((30, 0.18), (50, 0.57), (70, 0.25))
EFFECTS = ("hp", "ap", "bond", "charge", "charm", "training_failure", "ss_some_member_failure")
DEFAULT_PREFERENCES = {"numeric": 1.0, "bond": 1.0, "charge": 1.0, "gold_ship_bonus": 0.0, "mei_bonus": 0.0}
NONFULL_ENTRY = "larc_b198_nonfull_entry"
ORDINARY_CONTACT_POINTS = 7.0
BOND_SOURCES = {"confirmed_points", "estimated_visible_bond_bar"}
_FALLBACK: ContextVar[str | None] = ContextVar("b197_fallback", default=None)


def fallback_reason() -> str | None:
    return _FALLBACK.get()


def enabled(goal) -> bool:
    policy = getattr(goal, "larc_policy", None)
    return isinstance(policy, dict) and policy.get("variant") == "baseline" and larc_enabled(goal)


def finite(value):
    return _state_projection.finite(_hooks, value)


def _mapping(value):
    return _state_projection._mapping(value)


def _number(value):
    return _state_projection._number(_hooks, value)


def _bounded(value, lo, hi):
    return _state_projection._bounded(_hooks, value, lo, hi)


def _unit(value):
    return _state_projection._unit(_hooks, value)


def _count(value):
    return _state_projection._count(_hooks, value)


def _vector(values):
    return _state_projection._vector(_hooks, values)


def _direct(values=None, *, zero=False):
    return _state_projection._direct(_hooks, values, zero=zero)


def _delta_packet(packet):
    return _state_projection._delta_packet(_hooks, packet)


def _current_run(state):
    return _state_projection._current_run(_hooks, state)


def _declared_profile(state, supplied):
    return _state_projection._declared_profile(_hooks, state, supplied)


def _stage(ctx, turn, run):
    return _state_projection._stage(_hooks, ctx, turn, run)


def _state_packet(state, goal, preview, profile):
    return _state_projection._state_packet(_hooks, state, goal, preview, profile)


def _person(raw, *, ss=False):
    return _training_projection._person(_hooks, raw, ss=ss)


def _bond(person, gain, probability, timing, *, before=None):
    return _training_projection._bond(person, gain, probability, timing, before=before)


def _mei_reference(profile):
    return _training_projection._mei_reference(_hooks, profile)


def _training_mechanics(state, people, complete, success, profile, direct, inventory):
    return _training_projection._training_mechanics(
        _hooks, state, people, complete, success, profile, direct, inventory,
    )


def _training(state, candidate, action, profile, page, inventory):
    return _training_projection._training(_hooks, state, candidate, action, profile, page, inventory)


def _page_people(rows, *, state=None, candidate=None):
    return _training_projection._page_people(_hooks, rows, state=state, candidate=candidate)


def _lower(value):
    return _recovery_projection._lower(_hooks, value)


def _heal(hp, points, cap=0):
    return _recovery_projection._heal(_hooks, hp, points, cap)


def _mei_hp_distribution(effects):
    return _recovery_projection._mei_hp_distribution(_hooks, effects)


def _recovery(state, row, action, people, profile):
    return _recovery_projection._recovery(_hooks, state, row, action, people, profile)


def _member_probability(row, rates, guaranteed):
    return _ss_projection._member_probability(_hooks, row, rates, guaranteed)


def _member_reward(raw, person):
    return _ss_projection._member_reward(_hooks, raw, person)


def _member_hp_on_success(kind, reward, heal, cap):
    return _ss_projection._member_hp_on_success(kind, reward, heal, cap)


def _expected_healing(hp, fixed, members, independent):
    return _ss_projection._expected_healing(_hooks, hp, fixed, members, independent)


def _ss_action(state, action, preview, win_policy):
    return _ss_projection._ss_action(_hooks, state, action, preview, win_policy)


def project(state, goal, rows, *, ss_preview=None, win_policy=None, support_profile=None):
    """Return a canonical first-year menu without choosing or executing an action."""
    return _action_projection.project(
        _hooks, state, goal, rows, ss_preview=ss_preview, win_policy=win_policy,
        support_profile=support_profile,
    )


def apply_known_mechanics(action):
    """Apply each normalized V4 training event exactly once to a fresh action."""
    return _scoring.apply_known_mechanics(_hooks, action)


def mei_phase_bonus(state, action, *, params=DEFAULT_PARAMS):
    return _scoring.mei_phase_bonus(_hooks, state, action, params=params)


def _preferences(preferences):
    return _scoring._preferences(_hooks, preferences)


def _extra_presence(action, preferences, probability):
    return _scoring._extra_presence(action, preferences, probability)


def score_action(state, action, *, preferences=None, params=DEFAULT_PARAMS):
    """Return B marginal score, components and evidence; no mutation or I/O."""
    return _scoring.score_action(_hooks, state, action, preferences=preferences, params=params)


def _failure(action):
    return _energy_pricing._failure(_hooks, action)


def _branch(heal, cap, weight, source):
    return _energy_pricing._branch(heal, cap, weight, source)


def _hp_packet(packet):
    return _energy_pricing._hp_packet(_hooks, packet)


def _ss_branches(action):
    return _energy_pricing._ss_branches(_hooks, action)


def _hp_branches(action):
    return _energy_pricing._hp_branches(_hooks, action)


def _hp_quote(state, action, evidence, *, params=DEFAULT_PARAMS):
    return _energy_pricing._hp_quote(_hooks, state, action, evidence, params=params)


def _identity(row):
    return _charge_pricing._identity(row)


def _charge_bounds(action):
    return _charge_pricing._charge_bounds(_hooks, action)


def _window(state, training):
    return _charge_pricing._window(_hooks, state, training)


def _cross80(action, *, cross80_price=6.0):
    return _charge_pricing._cross80(_hooks, action, cross80_price=cross80_price)


def _select(scores):
    return _charge_pricing._select(scores)


def _reprice_combo198(state, actions, scores, evidence, *, params=DEFAULT_PARAMS):
    return _charge_pricing._reprice_combo198(_hooks, state, actions, scores, evidence, params=params)


def _card_keys(row):
    return _contact_pricing._card_keys(_hooks, row)


def _confirmed_npc(person):
    return _contact_pricing._confirmed_npc(person)


def _solo_mei_status(action, people):
    return _contact_pricing._solo_mei_status(_hooks, action, people)


def _ordinary_contacts(action, people, cross, preference, *, ordinary_contact_q):
    return _contact_pricing._ordinary_contacts(
        _hooks, action, people, cross, preference, ordinary_contact_q=ordinary_contact_q,
    )


def _reprice_contact(state, actions, scores, evidence, *, combo, params=DEFAULT_PARAMS):
    return _contact_pricing._reprice_contact(
        _hooks, state, actions, scores, evidence, combo=combo, params=params,
    )


def _ready_count_for_close(state, preview):
    return _contact_pricing._ready_count_for_close(_hooks, state, preview)


def _reprice_close(state, actions, scores, *, selected, preferences, ss_preview=None, params=DEFAULT_PARAMS):
    return _contact_pricing._reprice_close(
        _hooks, state, actions, scores, selected=selected, preferences=preferences,
        ss_preview=ss_preview, params=params,
    )


def choose(state, goal, rows, *, ss_preview=None, ss_executions=None):
    """Return selected original ID and scored pool, or None outside Year-1 scope."""
    return _decision.choose(_hooks, state, goal, rows, ss_preview=ss_preview, ss_executions=ss_executions)


def decorate_rows(rows, decision):
    """Keep parent score separately and expose the actual B comparable score."""
    return _decision.decorate_rows(_hooks, rows, decision)
