"""Unified pre-expedition joint departure route planner (d32/34/35 & d56/57/58).

Consolidates basket quotes, partial current-gain lower bounds, finite equal-budget
route planning with remaining foreign energy frontier (H) and entry-finance (C),
and real-observation request binding onto ``larc_expedition_kernel`` and
``LarcStrategyParams`` with zero historical revision branching.
"""
from __future__ import annotations

from bisect import bisect_right
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from itertools import combinations
import json
from math import fsum, isfinite
from time import perf_counter
import sys as _sys

from core.auto_trainer import larc_calendar as CAL
from core.auto_trainer import larc_expedition_kernel as K
from core.auto_trainer.larc_opportunity_forecast import display_gain, raw_gain
from core.auto_trainer.larc_strategy_params import DEFAULT_PARAMS, params_for_goal, unified_larc_enabled
from core.auto_trainer.larc_tail263 import consumer as retained
from core.auto_trainer.rejection_policy import is_hard_rejected
from core.auto_trainer.state import STAT_KEYS, TRAINING_TYPES

from core.auto_trainer import larc_departure_setup as _setup
from core.auto_trainer import larc_departure_entry as _entry
from core.auto_trainer import larc_departure_transitions as _transitions
from core.auto_trainer import larc_departure_frontier as _frontier
from core.auto_trainer import larc_departure_routes as _routes
from core.auto_trainer import larc_departure_observations as _observations
from core.auto_trainer import larc_departure_request as _request

# Keep the original module object so patched bindings survive backend isolation.
_hooks = _sys.modules[__name__]

STRATEGY_ID = "1.8"
DISPLAY_LABEL = "1.8"
PRESET_ID = "unified_v1_8"
POLICY_VERSION = "larc_unified_v1_8_preview"
BASELINE_ARITHMETIC_REVISION = "1.7.26.3"
SOURCE_CANDIDATE = "R5-C"
BASE_COMPUTATION_MAX_OPS = DEFAULT_PARAMS.departure_base_max_ops
LATE_COMPUTATION_MAX_OPS = DEFAULT_PARAMS.departure_late_max_ops
AUTOMATIC_CULL_ENABLED = False

VERSION = STRATEGY_ID
SCHEMA = "larc.departure_route_request.v1"
STATS = K.STATS
TABS = retained.TABS
DAYS = (32, 34, 35, 56, 57, 58)
PLAN_KEY = "larc_strategy18_plan"
BASIS = "current_verified_gain_lower_bound_unknown_attributes_not_observed_zero"
PROXY_KEYS = {
    "net_charge",
    "newly_full",
    "ss_preparation",
    "cycle_reward_preparation",
    "charming_charge_progress",
    "mei_expected_charge",
}
number = retained.number


def enabled_for_revision(revision):
    return revision == STRATEGY_ID


def enabled_for_goal(goal):
    return unified_larc_enabled(goal)


def identity():
    return {
        "strategy_id": STRATEGY_ID,
        "display_label": DISPLAY_LABEL,
        "preset_id": PRESET_ID,
        "goal_revision": STRATEGY_ID,
        "policy_version": POLICY_VERSION,
        "source_candidate": SOURCE_CANDIDATE,
        "baseline_arithmetic_revision": BASELINE_ARITHMETIC_REVISION,
        "automatic_cull_enabled": AUTOMATIC_CULL_ENABLED,
    }


def num(x):
    return type(x) in (int, float) and isfinite(x)


def quote_late_baskets(owned, source):
    """Finite conditional c60 quotes from existing rules, never a live shop receipt."""
    return _entry.quote_late_baskets(_hooks, owned, source)


def lower_bound(tab, gains, current_stats, numeric, unread_attributes, verified_zero=()):
    """Convert an already validated numeric verdict to a current-only vector."""
    return _observations.lower_bound(
        _hooks, tab, gains, current_stats, numeric, unread_attributes, verified_zero,
    )


def complete_current_sample(state, sample):
    """Build a local copy for the H request. The historical sample stays strict."""
    return _observations.complete_current_sample(_hooks, state, sample)


def _source_binding(source, request, *, past=False):
    if not isinstance(source, dict) or source.get("run_session_id") != request["run_session_id"]:
        return False
    t = source.get("turn_index")
    return type(t) is int and (t < request["turn_index"] if past else t == request["turn_index"])


@dataclass(frozen=True)
class Effect:
    action: object
    outcomes: tuple
    income: float | None = None
    cost: float = 0.0
    newly_full: int = 0
    mei_stage: int | None = None
    components: tuple = ()
    proxy_fractions: tuple = ()
    source_basis: str = ""


@dataclass(frozen=True)
class Node:
    physical: object
    cash: float
    ready_lower: int
    held_offer_left: bool
    mei_index: int
    deferred: int
    owned_levels: tuple = ()
    entry_applied: bool = False
    entry_plan_id: str | None = None
    entry_cost: float = 0.0
    entry_cash_before: float | None = None
    ss_wins: int | None = None


@dataclass(frozen=True)
class Menu:
    source_id: str
    source_turn: int
    source_calendar: int
    effects: tuple


def _parse_effect(data, request, *, past=False):
    return _setup._parse_effect(_hooks, data, request, past=past)


class Planner:
    def __init__(self, request, max_ops, *, reserve_policy=None):
        _setup.initialize(_hooks, self, request, max_ops, reserve_policy=reserve_policy)

    @staticmethod
    def valid_levels(value):
        return (
            isinstance(value, (list, tuple))
            and len(value) == 10
            and all(type(v) is int and 0 <= v <= (3 if i < 8 else 2) for i, v in enumerate(value))
        )

    def install_entry_policy(self, policy):
        return _entry.install_entry_policy(_hooks, self, policy)

    def prepare_entry(self, node, index):
        if self.late_joint or self.first_entry_adaptive:
            return node
        if self.entry_policy is None or node.entry_applied or self.days[index] < 36:
            return node
        if self.days[index] != 36:
            raise ValueError("entry_payment_missed_first_overseas_main")
        plan = next(p for p in self.entry_policy["alternatives"] if p["cost"] <= node.cash)
        return self.entry_paid_node(node, plan)

    @staticmethod
    def entry_paid_node(node, plan):
        return replace(
            node,
            cash=node.cash - plan["cost"],
            owned_levels=tuple(plan["targets"]),
            entry_applied=True,
            entry_plan_id=plan["plan_id"],
            entry_cost=plan["cost"],
            entry_cash_before=node.cash,
        )

    def pending_first_entry(self, node, index):
        return self.first_entry_adaptive and self.days[index] == 36 and node is not None and not node.entry_applied

    def first_entry_quotes(self, node, index):
        return _entry.first_entry_quotes(_hooks, self, node, index)

    def first_entry_value(self, node, index):
        quotes = self.first_entry_quotes(node, index)
        return fsum(q[0] for q in quotes.values()) / len(quotes) + self.valuation.pt_factor * node.physical.pt

    @staticmethod
    def phase(day):
        return "overseas" if CAL.is_overseas(day) else "domestic"

    def tick(self):
        self.ops += 1
        if self.ops > self.max_ops:
            raise K.BudgetExceeded()

    def _future_rest(self, key):
        if key not in self._parsed_rest:
            rest = (self.r.get("future_recovery") or {}).get(key)
            self._parsed_rest[key] = _parse_effect(rest, self.r) if rest is not None else None
        return self._parsed_rest[key]

    @staticmethod
    def _with_future_risk(e, p):
        a = e.action
        act = K.Action(
            a.action_id, a.kind, a.raw_gain, a.pt, a.hp_delta, a.cap_delta,
            p, a.training_type, a.anchor_hp, a.public_training_level,
            a.allowed, a.rejected_reason, a.baseline_score, a.residual, a.assumptions,
        )
        return Effect(act, e.outcomes, e.income, e.cost, 0, e.mei_stage, (), (), e.source_basis)

    def physical(self, s, a):
        max_cap = max(0.0, 120.0 - s.cap)
        if a.cap_delta <= max_cap:
            return K.success(s, a)
        return K.success(s, K.Action(
            a.action_id, a.kind, a.raw_gain, a.pt, a.hp_delta, max_cap,
            a.p_percent, a.training_type, a.anchor_hp, a.public_training_level,
            a.allowed, a.rejected_reason, a.baseline_score, a.residual, a.assumptions,
        ))

    def apply_event(self, node, event):
        return _transitions.apply_event(_hooks, self, node, event)

    def scheduled(self, node, after, through, *, include_future_after_main=False):
        for event in sorted(self.events, key=lambda e: e["calendar"]):
            if after < event["calendar"] <= through and (
                include_future_after_main or event.get("application_phase", "between_free_actions") == "between_free_actions"
            ):
                node = self.apply_event(node, event)
        return node

    def after_main(self, node, day):
        for event in self.events:
            if event["calendar"] == day and event.get("application_phase") == "after_main_action":
                node = self.apply_event(node, event)
        return node

    def terminal_value(self, node, after):
        return _transitions.terminal_value(_hooks, self, node, after)

    def ss_effect(self, node):
        if node.ready_lower < 5:
            return None
        return self.held if node.held_offer_left else self.generated

    def available(self, node, index, menu=None):
        return _transitions.available(_hooks, self, node, index, menu)

    def transitions(self, node, e, index):
        return _transitions.transitions(_hooks, self, node, e, index)

    def expected_immediate(self, node, e, index):
        self.tick()
        day = self.days[index]
        return (
            sum(prob * self.terminal_value(nxt, day)[0] for prob, nxt, _ in self.transitions(node, e, index))
            - self.valuation.risk_aversion_per_percent * e.action.p_percent
        )

    def frontier_tick(self):
        self.frontier_ops += 1
        self.tick()

    def frontier_hp_credit(self, hp, cap):
        coefficient = self.terminal.get("legacy_coefficient")
        if self.stop >= 65 or not num(coefficient):
            return 0.0
        bar = hp * 100 / cap
        return coefficient * (2 * bar - 0.008 * bar * bar)

    def entry_band_adjustment(self, node):
        if self.entry_band_calendar is None:
            return 0.0
        from core.auto_trainer.larc_strategy_rules import entry_band_adjustment_from_contract

        return entry_band_adjustment_from_contract(node.physical.hp * 100.0 / node.physical.cap, self.entry_energy_contract)

    @staticmethod
    def frontier_hp_effect(hp, cap, delta, cap_delta=0.0):
        cap = max(1.0, min(120.0, cap + cap_delta))
        return max(0.0, min(cap, hp + delta)), cap

    def frontier_fixed_hp(self, hp, cap, after, through, *, post_main=False, terminal=False):
        for event in sorted(self.events, key=lambda x: x["calendar"]):
            phase = event.get("application_phase", "between_free_actions")
            match = (
                (event["calendar"] == after and phase == "after_main_action")
                if post_main
                else (after < event["calendar"] <= through and (terminal or phase == "between_free_actions"))
            )
            if match:
                hp, cap = self.frontier_hp_effect(hp, cap, event.get("HP_points", 0.0), event.get("capacity_points", 0.0))
        return hp, cap

    def frontier_reward(self, action):
        key = (action.raw_gain, action.pt)
        if key not in self.frontier_rewards:
            self.frontier_tick()
            self.frontier_rewards[key] = (
                K.utility(K.success(self.frontier_anchor, replace(action, hp_delta=0.0, cap_delta=0.0)), self.valuation)
                - self.frontier_anchor_utility
            )
        return self.frontier_rewards[key]

    def frontier_menus(self, index, owned):
        if not CAL.is_overseas(self.days[index]):
            raise ValueError("frontier_domestic_inventory_not_modeled")
        return self.owned_menus[owned] if self.entry_policy is not None else self.menus["overseas"]

    def frontier_table(self, index, cap, owned):
        return _frontier.frontier_table(_hooks, self, index, cap, owned)

    def frontier_value(self, index, hp, cap, owned):
        grid, values = self.frontier_table(index, cap, owned)
        at = max(0, bisect_right(grid, hp + 1e-9) - 1)
        return values[at]

    def frontier_training_value(self, index, hp, cap, owned):
        self.frontier_table(index, cap, owned)
        grid, values = self.frontier_training_tables[(index, cap, owned)]
        at = max(0, bisect_right(grid, hp + 1e-9) - 1)
        value = values[at]
        if not num(value):
            raise ValueError("frontier_has_no_feasible_training_count_policy")
        return value

    def finance_training_share(self, paid, e, index):
        return _frontier.finance_training_share(self, paid, e, index)

    def expected_with_frontier(self, node, e, index):
        return _frontier.expected_with_frontier(_hooks, self, node, e, index)

    def menus_for(self, index, node=None):
        if self.pending_late_entry(node, index) or self.pending_first_entry(node, index):
            return self.menus["overseas"]
        if self.entry_policy is not None and self.phase(self.days[index]) == "overseas":
            if node is None or not node.entry_applied:
                raise ValueError("entry_menus_requested_before_branch_payment")
            return self.owned_menus[node.owned_levels]
        return self.menus[self.phase(self.days[index])]

    def pending_late_entry(self, node, index):
        return self.late_joint and self.days[index] == 60 and node is not None and not node.entry_applied

    def entry_action_value(self, node, index, e):
        memo = self.numeric_memo_enabled
        key = ("entry_one_course_H", node.physical, node.owned_levels, node.mei_index, index, e)
        if memo and key in self.post_paid_numeric_cache:
            self.post_paid_numeric_hits += 1
            return self.post_paid_numeric_cache[key]
        value = self.expected_with_frontier(node, e, index)
        if memo:
            self.post_paid_numeric_cache[key] = value
        return value

    def choice_value(self, node, index, e):
        return _frontier.choice_value(self, node, index, e)

    def uncached_choice_value(self, node, index, e):
        return _frontier.uncached_choice_value(self, node, index, e)

    def choose(self, node, index, menu):
        return _frontier.choose(_hooks, self, node, index, menu)

    @staticmethod
    def coupled_entry(effect, before, after):
        changed = [i for i in range(5) if after[i] > before[i]]
        return not changed or (
            len(changed) == 1 and effect.action.kind == "train" and (3, 1, 2, 0, 4)[effect.action.training_type] == changed[0]
        )

    def representative_after_entry(self, paid, e, index, source_id):
        return _entry.representative_after_entry(self, paid, e, index, source_id)

    def choose_entry(self, node, index, source_id):
        return _entry.choose_entry(_hooks, self, node, index, source_id)

    def rollout(self, node, path, stratum):
        return _routes.rollout(self, node, path, stratum)

    def residual(self, e):
        return _routes.residual(_hooks, self, e)

    def step_readout(self, before, after, e, day, ok, menu):
        return _routes.step_readout(self, before, after, e, day, ok, menu)

    def _forced_ss_entry_hp_delta(self, e):
        return _routes._forced_ss_entry_hp_delta(_hooks, self, e)

    def rank(self):
        return _routes.rank(_hooks, self)

    @staticmethod
    def node_readout(node):
        result = {
            "stats_raw_equivalent": node.physical.raw,
            "stats_display": [K.display(x) for x in node.physical.raw],
            "Pt": node.physical.pt,
            "HP": node.physical.hp,
            "capacity": node.physical.cap,
            "cash": node.cash,
            "ready_lower": node.ready_lower,
            "held_offer_left": node.held_offer_left,
            "Mei_index": node.mei_index,
            "deferred": node.deferred,
        }
        if node.owned_levels:
            result.update(
                owned_levels=node.owned_levels,
                entry_applied=node.entry_applied,
                entry_plan_id=node.entry_plan_id,
                entry_cost=node.entry_cost,
                entry_cash_before=node.entry_cash_before,
            )
        if node.ss_wins is not None:
            result["ss_wins_known_or_planned"] = node.ss_wins
        return result


def _rank_routes(request, *, max_ops=BASE_COMPUTATION_MAX_OPS, reserve_policy=None):
    start = perf_counter()
    planner = None
    try:
        planner = Planner(request, max_ops, reserve_policy=reserve_policy)
        result = planner.rank()
    except (K.BudgetExceeded, ValueError, KeyError, TypeError, IndexError) as exc:
        result = {
            "active": False,
            "feature": VERSION,
            "reason": "whole_pool_compute_budget_exceeded" if isinstance(exc, K.BudgetExceeded) else str(exc),
            "selected_action_id": None,
            "execution_authorized": False,
            "new_stop_required": False,
            "keep_original_263_or161": True,
        }
        if planner is not None and planner.frontier_enabled:
            result["remaining_energy_frontier"] = {
                "enabled": True,
                "operations": planner.frontier_ops,
                "tables": len(planner.frontier_tables),
                "whole_pool_fallback": True,
            }
    policy = request.get("entry_investment_policy") or {}
    if not result.get("active") and policy.get("calendar") == 60 and policy.get("selection_mode") == "joint_basket_action":
        result["fallback_policy"] = "frozen_r4_h_same_state"
        if planner is not None:
            result.update(
                operations=planner.ops,
                frontier_operations=planner.frontier_ops,
                entry_joint_statistics=dict(planner.entry_joint_stats),
            )
    result["strategy_id"] = STRATEGY_ID
    result["policy_version"] = POLICY_VERSION
    result["seconds"] = perf_counter() - start
    return result


def _late(request):
    policy = request.get("entry_investment_policy") or {}
    return policy.get("calendar") == 60 and policy.get("selection_mode") == "joint_basket_action"


def _same_current(request, base):
    if not isinstance(base, dict) or _late(base):
        return False
    fields = (
        "run_session_id",
        "turn_index",
        "calendar_ordinal",
        "period_status",
        "goal",
        "current_actions",
        "last_free_day",
        "settlement_through",
        "ss",
        "mei",
        "terminal_mei_completion_bonus",
        "terminal_energy_contract",
        "expedition_entry_energy_contract",
        "remaining_energy_frontier",
    )
    if any(request.get(key) != base.get(key) for key in fields):
        return False
    state_fields = ("raw_equivalent", "HP_points", "capacity_points", "Pt", "cash", "owned_levels", "caps_raw")
    a, b = request.get("state") or {}, base.get("state") or {}
    return all(a.get(key) == b.get(key) for key in state_fields)


def _stamp(result, effective_impl, **extra):
    output = dict(result)
    output.update(
        strategy_id=STRATEGY_ID,
        policy_version=POLICY_VERSION,
        effective_impl=effective_impl,
        execution_authorized=False,
        purchase_authorized=False,
        **extra,
    )
    return output


def evaluate_request(request, *, reserve_policy=None, base_request=None, max_ops=None, strategy_id=STRATEGY_ID):
    if strategy_id != STRATEGY_ID:
        return _stamp(
            {"active": False, "reason": "strategy_id_not_1.8_keep_registered_revision", "new_stop_required": False},
            None,
            requested_strategy_id=strategy_id,
        )
    late = _late(request)
    budget = max_ops if max_ops is not None else (LATE_COMPUTATION_MAX_OPS if late else BASE_COMPUTATION_MAX_OPS)
    primary = _rank_routes(request, max_ops=budget, reserve_policy=reserve_policy)
    if primary.get("active"):
        return _stamp(
            primary,
            "departure_joint_C" if late else "departure_joint_H",
            computation_budget=budget,
            used_H_fallback=False,
        )
    reason = primary.get("reason")
    if late and base_request is not None:
        if not _same_current(request, base_request):
            return _stamp(
                primary,
                None,
                computation_budget=budget,
                used_H_fallback=False,
                H_fallback_coverage="caller_base_current_binding_mismatch",
                delegate_to_existing_flow=True,
            )
        fallback = _rank_routes(base_request, max_ops=BASE_COMPUTATION_MAX_OPS)
        if fallback.get("active"):
            return _stamp(
                fallback,
                "departure_joint_H",
                used_H_fallback=True,
                computation_budget=BASE_COMPUTATION_MAX_OPS,
                finance_attempt={"active": False, "reason": reason, "operations": primary.get("operations")},
                same_current_base_verified=True,
            )
    return _stamp(
        primary,
        None,
        computation_budget=budget,
        used_H_fallback=False,
        H_fallback_coverage="caller_base_request_missing" if late and base_request is None else "unavailable",
        delegate_to_existing_flow=True,
    )


def rank_routes(request, *, reserve_policy=None, base_request=None, max_ops=None, strategy_id=STRATEGY_ID):
    return evaluate_request(
        request,
        reserve_policy=reserve_policy,
        base_request=base_request,
        max_ops=max_ops,
        strategy_id=strategy_id,
    )


def evaluate_tail(current, *, max_ops=BASE_COMPUTATION_MAX_OPS):
    return _stamp(K.rank(current, max_ops=max_ops), "tail263_reference", computation_budget=max_ops)


# --- Production Real-Observation Binding & Ranking Application ---


def in_scope(state, goal):
    period = (state.scenario_state or {}).get("larc_period") or {}
    return enabled_for_goal(goal) and period.get("status") == "verified" and CAL.period_ordinal(period.get("value") or {}) in DAYS


def binding(state, goal):
    """Bind accepted five-page facts and caller Goal, never a wall-clock cache."""
    run = retained._source(state)
    facts = {
        "run_session_id": run,
        "turn_index": state.turn,
        "period": (state.scenario_state or {}).get("larc_period"),
        "vitality": state.vitality,
        "stats": state.current_stats,
        "goal": asdict(goal),
        "pages": [],
    }
    for candidate in sorted(state.training_options, key=lambda c: c.training_type):
        capture = (candidate.raw_data or {}).get("capture") or {}
        if not isinstance(capture.get("sha256"), str) or not capture["sha256"]:
            raise ValueError("current_five_page_capture_hash_missing")
        facts["pages"].append(
            {
                "training": candidate.training_type,
                "capture": capture,
                "gains": candidate.stats_gain,
                "risk": candidate.failure_rate,
                "larc": (candidate.scenario_mechanics or {}).get("larc"),
            }
        )
    return {
        "run_session_id": run,
        "turn_index": state.turn,
        "source_fingerprint": sha256(
            json.dumps(facts, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
        ).hexdigest(),
    }


def cached_plan(state, goal):
    value = (state.scenario_state or {}).get(PLAN_KEY)
    try:
        if isinstance(value, dict) and value.get("binding") == binding(state, goal):
            return deepcopy(value)
    except (ValueError, TypeError, KeyError):
        pass
    return None


def bind_plan(state, report):
    return replace(state, scenario_state={**state.scenario_state, PLAN_KEY: deepcopy(report)})


def _effect_packet(source, aid, kind, raw, pt, hp, **extra):
    return {
        "action_id": aid,
        "kind": kind,
        "raw_gain": list(raw),
        "Pt": pt,
        "hp_delta_points": hp,
        "p_percent": 0,
        "allowed": True,
        "source": deepcopy(source),
        "basis": "accepted_current_or_strict_past_formal_projection",
        **extra,
    }


def _context(state):
    return _observations._context(_hooks, state)


def _past_records(state, run):
    return _observations._past_records(_hooks, state, run)


def _menus(records, state, owned, expectation, dest, capacity):
    """Formal gain/cost projection of complete strict-past joint layouts."""
    return _observations._menus(_hooks, records, state, owned, expectation, dest, capacity)


def _ss(state, preview, source, comparison=None):
    return _observations._ss(_hooks, state, preview, source, comparison)


def _mei(state, rows, source):
    return _observations._mei(_hooks, state, rows, source)


def host_reserve_for_entry(context):
    """The existing production263 reserve; never credits unverified 59/64 cash."""
    return _entry.host_reserve_for_entry(_hooks, context)


def _first_entry_policy(state, owned, source, *, compare_menus=False, goal=None):
    """Quote the existing Pt and deck-dominant facility prices at entry."""
    return _entry._first_entry_policy(
        _hooks, state, owned, source, compare_menus=compare_menus, goal=goal,
    )


def build_request(state, goal, baseline, *, ss_preview, ss_comparison=None):
    return _request.build_request(
        _hooks, state, goal, baseline, ss_preview=ss_preview, ss_comparison=ss_comparison,
    )


def augment_finance(base, state):
    return _entry.augment_finance(_hooks, base, state)


def _host_identity(goal):
    p = params_for_goal(goal)
    if p.revision != STRATEGY_ID:
        return {
            "strategy_id": p.revision,
            "policy_version": p.policy_version,
            "parent_strategy_id": STRATEGY_ID,
        }
    return {"strategy_id": STRATEGY_ID, "policy_version": POLICY_VERSION}


def evaluate(state, goal, baseline=None, *, ss_preview=None, ss_comparison=None, max_ops=None):
    """Called once by the SS owner before it executes either branch."""
    report = {
        "schema_version": "larc.strategy18_production.v1",
        **_host_identity(goal),
        "active": False,
        "execution_authorized": False,
        "purchase_authorized": False,
        "new_stop_required": False,
        "coverage": {},
    }
    if not in_scope(state, goal):
        return {**report, "reason": "outside1.8_departure_scope"}
    try:
        report["binding"] = binding(state, goal)
        saved = cached_plan(state, goal)
        if saved is not None:
            return saved
        if baseline is None:
            from core.auto_trainer.larc_opening import LarcOpeningStrategy

            baseline = LarcOpeningStrategy(goal).evaluate_baseline(state)
        base, coverage = build_request(state, goal, baseline, ss_preview=ss_preview, ss_comparison=ss_comparison)
        if base is None:
            return {
                **report,
                "reason": "optional18_failure_rate_unreadable",
                "advice": None,
                "baseline_advice": {"action": baseline.action, "target": baseline.target},
                "coverage": coverage,
                "delegate_to_existing_flow": True,
            }
        finance_gap = None
        try:
            request, reserve = augment_finance(base, state)
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            request, reserve = base, None
            finance_gap = str(exc)
        output = evaluate_request(request, base_request=base, reserve_policy=reserve, max_ops=max_ops)
        if finance_gap:
            output.update(used_H_fallback=output.get("active") is True, finance_attempt={"active": False, "reason": finance_gap})
        keep = (
            "active",
            "reason",
            "effective_impl",
            "used_H_fallback",
            "finance_attempt",
            "H_fallback_coverage",
            "delegate_to_existing_flow",
            "operations",
            "computation_budget",
            "free_action_days",
            "diagnostics",
            "entry_investment_forecast",
            "remaining_energy_frontier",
        )
        report.update({k: deepcopy(output[k]) for k in keep if k in output})
        score_keys = (
            "action_id",
            "score",
            "expected_window_utility_delta",
            "current_residual_once",
            "current_risk_aversion",
            "soft_risk_discount",
        )
        ranks = output.get("rankings", [])
        soft_actions = {r.get("action_id") for r in baseline.scored_candidates if r.get("soft_risk") is True}
        adjusted = retained.discount_soft_ranking(ranks, soft_actions)
        report["ranking"] = [{k: deepcopy(r[k]) for k in score_keys if k in r} for r in adjusted]
        joint = output.get("late_entry_joint") or {}
        if joint:
            report["finance"] = {
                "statistics": joint.get("statistics"),
                "basis": "conditional_entry_estimates_not_payments",
                "examples": [
                    {
                        **{
                            k: deepcopy(r.get(k))
                            for k in (
                                "plan_id",
                                "action_id",
                                "Q",
                                "cash_before",
                                "basket_cost",
                                "current_income_conditional_not_payable_cash",
                                "allowed_by_reserve_gate",
                                "empty_basket_bypass",
                            )
                        },
                        "required_post_basket_reserve": (r.get("finance") or {}).get("required_post_basket_reserve"),
                    }
                    for r in joint.get("examples_first8", [])[:3]
                ],
            }
        report["coverage"] = {**coverage, **(output.get("coverage") or {})}
        report["advice"] = adjusted[0]["action_id"] if adjusted is not ranks else output.get("selected_action_id")
        report["baseline_advice"] = {"action": baseline.action, "target": baseline.target}
        report["request_digest"] = sha256(json.dumps(request, sort_keys=True, allow_nan=False).encode()).hexdigest()
        report["current_action_ids"] = [a["action_id"] for a in request["current_actions"] if a["allowed"]]
        if report["active"] and report["advice"] not in report["current_action_ids"]:
            report.update(active=False, reason="planner_action_not_current_legal_pool", advice=None)
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
        report.update(active=False, reason=str(exc), advice=None, delegate_to_existing_flow=True)
    return report


def summary(report):
    fields = (
        "schema_version",
        "strategy_id",
        "policy_version",
        "parent_strategy_id",
        "active",
        "reason",
        "advice",
        "effective_impl",
        "used_H_fallback",
        "finance_attempt",
        "H_fallback_coverage",
        "coverage",
        "binding",
        "operations",
        "computation_budget",
        "request_digest",
        "finance",
        "entry_investment_forecast",
        "assumptions",
        "current_action_ids",
        "delegate_to_existing_flow",
    )
    value = {k: deepcopy(report[k]) for k in fields if k in report}
    value["top_ranking"] = deepcopy((report.get("ranking") or [])[:3])
    value.update(execution_authorized=False, purchase_authorized=False, new_stop_required=False)
    return value


def apply_ranking(state, goal, baseline):
    if not in_scope(state, goal):
        return baseline
    from core.auto_trainer.larc_score_tuning import explicit_action_scoring
    if explicit_action_scoring(goal, baseline.scored_candidates):
        return baseline
    report = cached_plan(state, goal) or {
        "active": False,
        **_host_identity(goal),
        "reason": "joint_SS_comparison_pending_original_pool_kept",
    }
    rows = deepcopy(baseline.scored_candidates)
    for row in rows:
        row.setdefault("planning", {})["departure18"] = summary(report)
    if not report.get("active"):
        return replace(baseline, scored_candidates=rows)
    aid = report.get("advice")
    if aid == "ss.full":
        return replace(baseline, scored_candidates=rows)
    winner = next((r for r in rows if r.get("action_id") == aid and not is_hard_rejected(r)), None)
    if winner is None:
        return replace(baseline, scored_candidates=rows)
    ranks = {r["action_id"]: r for r in report.get("ranking", [])}
    for row in rows:
        rank = ranks.get(row.get("action_id"))
        if rank is not None and number(rank.get("score")):
            row["baseline161_score"] = row.get("score")
            row["score"] = rank["score"]
            row["components"] = {
                k: rank[k]
                for k in (
                    "expected_window_utility_delta",
                    "current_residual_once",
                    "current_risk_aversion",
                    "soft_risk_discount",
                )
                if k in rank
            }
            row["score_basis"] = "1.8_equal_budget_departure_joint_value"
    action = winner.get("action") or ("train" if aid.startswith("train:") else "rest")
    target = winner.get("target") if action != "train" else aid.split(":", 1)[1]
    from core.auto_trainer.larc_timeline_workflow import selection_key

    return replace(
        baseline,
        action=action,
        target=target,
        scored_candidates=sorted(rows, key=selection_key),
        confidence=winner.get("source_confidence", baseline.confidence),
        risk_flags=list(winner.get("risk_flags") or []),
        reason="1.8 joint departure selection from the same accepted SS/current five-page pool",
    )
