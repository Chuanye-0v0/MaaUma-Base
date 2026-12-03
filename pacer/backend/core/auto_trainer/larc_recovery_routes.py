"""Small energy-route comparison over future free actions; no game simulator.

Future layouts are estimates from recent observations. Rest weights describe
planning scenarios, not a measured probability distribution of game outcomes.
"""
from functools import lru_cache

from core.auto_trainer.larc_recovery import (
    FUTURE_WISDOM_VALUE_CREDIT, FUTURE_WISDOM_RECOVERY_CREDIT,
    PLANNING_START_ENERGY, critical_window, period_value, planning_context,
    points_to_percent, recovery_value,
)
from core.auto_trainer.larc_ss_opportunity import ss_redemption
from core.auto_trainer.larc_capacity import recover_points
from core.auto_trainer.larc_calendar import FORCED_RACES, free_action_days, is_overseas, period_at, period_ordinal

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.larc_recovery_routes_parts import comparison as _comparison, forecast as _forecast, search as _search

_hooks = _ModuleHooks(globals())

REST_SCENARIOS = ((30, .25), (50, .5), (70, .25))
FUTURE_DISCOUNT = .95


def terminal_energy_weight(state, goal, window):
    """Carry energy once past a domestic rolling horizon, never an ending.

    The old .5 potential remains frozen. V2 modestly raises its coefficient
    only when a further free training can still use the stored energy. This
    lives inside route valuation; no second immediate recovery score is added.
    """
    from core.auto_trainer.larc_policy import training_balance_v2_enabled
    period = period_value(state)
    year, month = period.get("year_index"), period.get("month")
    calendar = window.get("action_calendar", [])
    ending = period_ordinal(calendar[-1]["period"]) if calendar else None
    if window["kind"] == "expedition_continuity":
        # Year 2 continues after Classic Arc (day 42), so leftover energy still carries into domestic turns.
        # Year 3 overseas ends at Final Arc (day 66) and carries zero terminal energy.
        if year != 2 or ending is None or not free_action_days(ending + 1):
            return 0.
        if training_balance_v2_enabled(goal) and calendar[-1]["kind"] == "domestic":
            return .7
        return .5
    if window["kind"] != "rolling_recovery":
        return 0.
    if not training_balance_v2_enabled(goal):
        return .5
    domestic = year == 1 or year in {2, 3} and type(month) is int and not 7 <= month <= 9
    if not domestic:
        return .5
    if ending is not None:
        horizon = state.scenario_state.get("larc_ss_planning_horizon",
            getattr(goal, 'larc_policy', {}).get('ss_planning_horizon', 'full_career'))
        cutoff = 23 if horizon == "junior_cutoff_discard" else None
        remaining = free_action_days(ending + 1, cutoff) if cutoff is not None else free_action_days(ending + 1)
        if not remaining:
            return 0.
    elif window.get("steps") == 0:
        return 0.
    elif not (year == 1 and period.get("pre_debut") is True):
        return .5
    return .7


def recovery_window(state):
    context = planning_context(state, include_held_ss=False)
    if context["final_training"]:
        return None
    critical = critical_window(state)
    period = period_value(state)
    now = period_ordinal(period)
    if now is not None:
        if critical:
            end = (period["year_index"] - 1) * 24 + 18
            days = free_action_days(now + 1, end)
            # In Year 2 overseas, roll at least 4 steps past Classic Arc into domestic turns
            # instead of collapsing to a 1-step cliff at Y2M8b before snapping back on Y2M9b.
            if critical["kind"] == "expedition_continuity" and period.get("year_index") == 2 and len(days) < 4:
                days = free_action_days(now + 1)[:4]
        else:
            days = free_action_days(now + 1)[:4]
        if not days:
            return None
        calendar = [{"period": period_at(day), "kind": "overseas" if is_overseas(day) else "domestic"}
                    for day in days]
        domestic = sum(row["kind"] == "domestic" for row in calendar)
        base = critical or {"kind": "rolling_recovery", "future_trainings": len(days),
                            "free_actions_including_current": 1 + len(days), "race_before_entry": False}
        return {**base, "steps": len(days), "domestic_steps": domestic, "action_calendar": calendar,
                "skipped_races": [{"period": period_at(day), "race": race} for day, race in FORCED_RACES.items()
                                  if now < day < days[-1]]}
    # Ordinary domestic turns also need a recovery plan. Four future actions
    # can distinguish one full recovery from repeatedly taking a small heal.
    return {"kind": "rolling_recovery", "steps": 4, "future_trainings": 4,
            "free_actions_including_current": 5, "race_before_entry": False,
            "domestic_steps": 4 if period.get("month") not in {7, 8, 9}
                              or period.get("year_index") == 1 else 0}


def effective_recovery_window(state, goal):
    """V2 bounds all future energy uses by an explicitly discarded career."""
    window = recovery_window(state)
    from core.auto_trainer.larc_policy import training_balance_v2_enabled
    horizon = state.scenario_state.get("larc_ss_planning_horizon",
        getattr(goal, 'larc_policy', {}).get('ss_planning_horizon', 'full_career'))
    if window is None or not training_balance_v2_enabled(goal) or horizon != 'junior_cutoff_discard':
        return window
    now = period_ordinal(period_value(state))
    if now is None:
        return window
    calendar = [step for step in window.get("action_calendar", [])
                if period_ordinal(step["period"]) < 23]
    if len(calendar) == window["steps"]:
        return window
    return {**window, "kind": "rolling_recovery", "steps": len(calendar),
            "future_trainings": len(calendar), "domestic_steps": len(calendar),
            "free_actions_including_current": 1 + len(calendar), "action_calendar": calendar,
            "discard_cutoff_ordinal": 23,
            "basis": "future_energy_actions_end_before_explicit_junior_discard"}


def route_continuation(state, goal, delta_percent, *, training_value, training_cost,
                       wisdom_value, wisdom_recovery, outings=(), consumed_outing=False,
                       include_held_ss=True, layouts=(), opportunity_layouts=(), expedition=None,
                       held_numeric_value=0., consumed_held_ss=False, held_fan_values=(), held_numeric_value_after=None,
                       consumed_gains=None, held_gains=None, stateful_context=None, historical_layout_count=0,
                       consumed_training_type=None, ss_cycle_context=None):
    window = effective_recovery_window(state, goal)
    if window is None:
        return {"active": False, "score": 0.}
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    unified = unified_larc_enabled(goal)
    mei_first = unified
    future_inventory = None
    if mei_first:
        from core.auto_trainer.larc_recovery_policy import known_future_outings, future_mei_available
        outings, future_inventory = known_future_outings(outings)
    from core.auto_trainer.larc_risk import strategy_v4_enabled, risk_at_energy
    from core.auto_trainer.larc_recovery import scheduled_recovery_after
    v4 = strategy_v4_enabled(state, goal)
    from core.auto_trainer.larc_charge_unlock import charge_unlock_window
    opening=charge_unlock_window(state,goal)
    from core.auto_trainer.larc_policy import overseas_purchase_v2_enabled
    opportunity_v2 = overseas_purchase_v2_enabled(goal)
    context = planning_context(state, include_held_ss=include_held_ss)
    before = min(100., max(0., state.vitality))
    after = min(100., max(0., before + delta_percent))
    scheduled = context["scheduled_recovery_percent"]
    held = context["held_ss_reward"]
    held_available = context["held_ss_available"] and (held["points"] > 0 or held_numeric_value > 0)
    cycle = None
    cycle_info = None
    followup = unified
    cycle_enabled = unified
    if cycle_enabled:
        from core.auto_trainer.larc_ss_resource_cycle import current_packet, from_packet
        observed_discounts=[row.get('forecast_discount') for layout in opportunity_layouts for row in layout
            if type(row.get('forecast_discount'))in (int,float) and 0<row['forecast_discount']<=1]
        try:
            packet = ss_cycle_context if ss_cycle_context is not None else current_packet(state,goal,held_numeric_value,held_gains,
                min(observed_discounts) if observed_discounts else .65)
            cycle, cycle_info = from_packet(packet,followup=followup)
        except (AttributeError,TypeError,ValueError,KeyError,ArithmeticError) as error:
            cycle=None
            cycle_info={'status':'unknown','reason':'optional_member_cycle_input_unavailable','error_kind':type(error).__name__}
        if not include_held_ss or not held_available:
            cycle = None
            cycle_info = {'status': 'unknown', 'reason': 'held_resource_not_in_current_comparison'}
    capacity = context["planning_capacity"]
    # Energy and all costs use percent of the original planning capacity.
    # Growing the cap changes storage, never grants additional healing points.
    expanded_limit = min(120., capacity + held["max_increase"]) * 100 / capacity
    reserve = PLANNING_START_ENERGY[goal.risk_tolerance]
    cost = max(1., training_cost)
    # At most one discounted future wisdom layout is credited. Repeated weak
    # wisdom is not assumed to restore a full bar while retaining today's yield.
    wisdom_value = min(wisdom_value, training_value * FUTURE_WISDOM_VALUE_CREDIT)
    wisdom_recovery = max(0., wisdom_recovery) * FUTURE_WISDOM_RECOVERY_CREDIT
    layouts = tuple(layouts) or ((training_value, wisdom_value),)
    steps = window["steps"]
    domestic_steps = window["domestic_steps"]
    calendar = window.get("action_calendar") or [
        {"period": None, "kind": "domestic" if elapsed < domestic_steps else "overseas"}
        for elapsed in range(steps)]
    automatic_after = [scheduled_recovery_after(state, step.get('period') or {}) if v4 else 0.
                       for step in calendar]
    charge_factors = [ss_redemption(state, earliest_actions=elapsed + 3)["value_factors"]["net_charge"]
                      if calendar[elapsed]["kind"] == "domestic" else 0. for elapsed in range(steps)]
    scenario_values, scenario_actions, opening_credits = _forecast.layout_values(
        _hooks, steps, layouts, opportunity_layouts, opening, charge_factors)
    # Carry some energy value past an ordinary short horizon; overseas the
    # window already ends at its last training. Do not also price it now.
    terminal_weight = terminal_energy_weight(state, goal, window)
    rest_percent = tuple((points_to_percent(state, points), weight) for points, weight in REST_SCENARIOS)
    cases, cycle_models, period_cases = _forecast.expedition_cases(
        _hooks, expedition, cycle, calendar, charge_factors, opportunity_v2, cost)
    horizon = _search.RecoveryHorizon(
        steps=steps, calendar=calendar, automatic_after=automatic_after, cost=cost, reserve=reserve,
        expanded_limit=expanded_limit, wisdom_recovery=wisdom_recovery, terminal_weight=terminal_weight,
        rest_percent=rest_percent, period_cases=period_cases, scenario_values=scenario_values,
        scenario_actions=scenario_actions, charge_factors=charge_factors, v4=v4)
    resources = _search.RecoveryResources(
        capacity=capacity, held=held, held_available=held_available, held_fan_values=held_fan_values,
        held_numeric_value=held_numeric_value, held_numeric_value_after=held_numeric_value_after,
        cycle_models=cycle_models, outings=outings, mei_first=mei_first)
    solve, energy_key = _search.make_solver(
        _hooks, state, goal, horizon, resources, risk_at_energy, future_mei_available if mei_first else None)
    branches, cycle_info, cycle_before_states, cycle_after_states = _comparison.compare_cases(
        solve, energy_key, horizon, resources, cases, before=before, after=after, scheduled=scheduled,
        consumed_outing=consumed_outing, consumed_held_ss=consumed_held_ss,
        consumed_training_type=consumed_training_type, cycle=cycle, cycle_info=cycle_info, followup=followup)
    stateful = None
    if unified:
        from core.auto_trainer.larc_stateful_routes import compare_stateful_routes, MAX_PREFIX_STEPS
        if steps > MAX_PREFIX_STEPS:
            stateful = {'status': 'fallback', 'prefix_steps': 0,
                'reason': 'full_route_exceeds_stateful_bound', 'remaining_steps': steps,
                'max_stateful_steps': MAX_PREFIX_STEPS,
                'sample_basis': 'unchanged legacy full route; no frozen-utility stateful tail'}
        else:
            try:
                stateful = compare_stateful_routes(state, goal, calendar=calendar, cases=cases,
                    opportunity_layouts=opportunity_layouts, context=stateful_context,
                    consumed_gains=consumed_gains, historical_layout_count=historical_layout_count,
                    before_energy=energy_key(before + scheduled),
                    after_energy=energy_key(after + scheduled, held_available and not consumed_held_ss),
                    capacity=capacity, cost=cost, reserve=reserve, automatic_after=automatic_after,
                    charge_factors=charge_factors, rest_percent=rest_percent, terminal_weight=terminal_weight,
                    outings=outings, held=held, held_available=held_available,
                    held_numeric_value=held_numeric_value, held_numeric_value_after=held_numeric_value_after,
                    held_gains=held_gains,
                    consumed_outing=consumed_outing, consumed_held_ss=consumed_held_ss,
                    held_fan_values=held_fan_values, energy_key=energy_key, legacy_solve=solve,
                    discount=FUTURE_DISCOUNT,ss_cycles=tuple(cycle_models),
                    cycle_before_states=tuple(cycle_before_states),cycle_after_states=tuple(cycle_after_states))
            except (KeyError, TypeError, ValueError, ArithmeticError) as error:
                stateful = {'status': 'fallback', 'prefix_steps': 0,
                    'reason': 'stateful_optional_input_unavailable', 'error_kind': type(error).__name__}
        if stateful['status'] == 'applied':
            branches = stateful['branches']
    solve.cache_clear()  # Do not retain the search table until cyclic GC runs.
    before_value = sum(row["weight"] * row["future_value_before"] for row in branches)
    after_value = sum(row["weight"] * row["future_value_after"] for row in branches)
    before_route, after_route = branches[0]["future_route_before"], branches[0]["future_route_after"]
    difference = after_value - before_value
    if cycle_info is not None:
        coverage=(sum(row['weight']for row in branches if row.get('after_cycle_model_selected'))
                  if followup else sum(row['weight']for row in branches if row.get('ss_cycle_used')))
        current_coverage=(sum(row['weight']for row,model in zip(branches,cycle_models)
            if row.get('current_identified_charge_repriced'))
            if followup else coverage)
        current=cycle_info.get('current_training_charge_coverage',{})
        if not current_coverage:current={**current,'identified_net_cells':0,'identified_newly_full_members':0,'fraction':0.,'members':[]}
        elif current.get('identified_net_cells',0)>0:current={**current,'fraction':current_coverage}
        cycle_info={**cycle_info,'scenario_branches':branches,
            'configured_release_fraction':cycle_info.get('replaces_battery_release_fraction',0.),
            'replaces_battery_release_credit':bool(coverage),'replaces_battery_release_fraction':coverage,
            'replaces_future_charge_scalar':bool(coverage),'replaces_future_charge_scalar_fraction':coverage,
            'current_training_charge_coverage':current,
            **({'shared_before_selection':'state-only non-additive proxy/resource envelope',
                'release_overlap_basis':'after resource valuation selected; no coverage inferred solely from before'}if followup else {}),
            'representative_path_not_committed_plan':True,'no_extra_main_action_budget':True}
    # Replace the old marginal energy value; adding both would price the same
    # recovery twice and can make resting beat a useful high-energy training.
    adjustment = difference - recovery_value(state, delta_percent,
        include_held_ss=include_held_ss and not consumed_held_ss)
    return {"active": True, **window, "score": round(adjustment, 4),
            **({'ss_resource_cycle':cycle_info} if cycle_info is not None else {}),
            **({'recovery_policy': {'mei_first': True, 'future_inventory': future_inventory,
                'known_outing_stages': [item['stage'] for item in outings],
                'current_outing_consumed': bool(consumed_outing), 'dedicated_recovery_cap': None}}
               if mei_first else {}),
            **({'stateful_prefix': stateful} if stateful is not None else {}),
            **({'scheduled_recovery_after_actions': [
                {'period': step['period'], 'recovery_percent': round(amount, 4), 'timing': 'after_action'}
                for step, amount in zip(calendar, automatic_after) if amount],
                'future_training_risk': 'sampled_rate_only_at_its_observed_energy; otherwise_unknown',
                'readiness_basis': 'access_and_risk_preference_not_measured_failure_probability'} if v4 else {}),
            **({"terminal_energy_weight": terminal_weight,
                "terminal_energy_basis": "once_at_end_of_domestic_route; no_extra_immediate_recovery_credit"}
               if terminal_weight != (.5 if window["kind"] == "rolling_recovery" else 0.) else {}),
            "opening_charge_unlock":opening,"opening_charge_future_credits":opening_credits,
            "opening_charge_wisdom_credits":[v*FUTURE_WISDOM_VALUE_CREDIT for v in opening_credits],
            "continuation_value_delta": round(difference, 4),
            "future_value_before": round(before_value, 4), "future_value_after": round(after_value, 4),
            "after_vitality_percent": round(after, 4),
            "future_route_before": list(before_route), "future_route_after": list(after_route),
            "held_ss_reward": held,
            "unready_ss_reward":context['unready_ss_reward'],
            "held_ss_numeric_value": round(held_numeric_value, 4),
            "held_ss_ready_count":context['held_ss_ready_count'],
            "held_ss_numeric_value_after": round(held_numeric_value_after, 4) if held_numeric_value_after is not None else round(held_numeric_value, 4),
            "held_ss_conditional_fan_values": list(held_fan_values),
            "held_ss_consumed_now": consumed_held_ss,
            "future_energy_basis": "percent_of_initial_capacity; held SS clips only at use and may raise capacity",
            "future_training_value": round(training_value, 4),
            "future_wisdom_value_credit": round(wisdom_value, 4),
            "future_wisdom_max_credited_turns": steps if opportunity_v2 else 1,
            "future_ordinary_wisdom_max_credited_turns": 1,
            "future_wisdom_opportunity_model": "conditional_observed_layouts" if opportunity_v2 else "one_discounted_current_wisdom",
            "rest_scenarios": [{"points": p, "planning_weight": w} for p, w in REST_SCENARIOS],
            "rest_probability_status": "unknown; weights are policy scenarios",
            "future_layout_scenarios": len(layouts),
            "future_charge_redemption_factors": charge_factors,
            "expedition_branches": branches if (expedition or {}).get("active") else [],
            "basis": "same future action budget; empirical layout scenarios; recovery uses a turn; no random event heal promised"}
