"""Finite full-career purchase routes. Estimates are never current cash.

All alternatives share the same action calendar and opportunity samples. The
beam bounds runtime, not dates: every route reaches the last training action.
No training weights, device inputs, or settled receipts are changed here.
"""
from functools import lru_cache
from statistics import mean

from core.auto_trainer.larc_adaptation import LEVEL_TWO_COSTS, GROWTH_PHASE_SLOTS, TRAINING_PHASE_SLOTS, build_adaptation_plan
from core.auto_trainer.larc_adaptation_schedule import UNLOCK_DAYS, income_at, mandatory_due, training_share,canonical_training_share
from core.auto_trainer.larc_calendar import free_action_days, period_at, period_ordinal, is_overseas
from core.auto_trainer.rejection_policy import is_hard_rejected
from core.auto_trainer.larc_adaptation_strategy import _best_purchase, _improves_purchase_deadline, _purchase_beats_wait
from core.auto_trainer.thresholds import SCORE_TIE_EPSILON

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.larc_purchase_v3_parts import (
    opportunity as _opportunity,
    routes as _route_search,
    procurement as _procurement,
)
from core.auto_trainer.larc_purchase_v3_parts.comparison import PurchaseComparison as _PurchaseComparison

_hooks = _ModuleHooks(globals())

VERSION = 'larc_purchase_plan.v3'
PHASES = {slot: phase for phase, slot in GROWTH_PHASE_SLOTS.items()}
BEAM = 12
_ROUTE_FORCED_RACE_AP = {40: 50.0, 42: 50.0, 64: 50.0}


def _route_income_at(day, branch, share):
    """Realistic AP priors for full-career DP routing (preserving legacy income_at)."""
    if is_overseas(day):
        return 100.0 if branch == 'conservative' else 140.0
    return 15.0 if branch == 'conservative' else 22.0


def _cost(slot, level):
    if level >= 3 or level <= 0:
        return None
    if slot == 6 and level != 2:
        return None  # The existing courage executor requires Lv2 first.
    return (LEVEL_TWO_COSTS[slot] if level == 1 else 0) + (300 if slot in (6, 7) else 200)


def _identity(state):
    runs = {row.raw_data.get('capture', {}).get('run_session_id') for row in state.training_options} if state else set()
    return next(iter(runs)) if len(runs) == 1 else None


def _first_arc_french_budgets(levels, points):
    pre_arc_prep = sum(LEVEL_TWO_COSTS[i] for i in range(8)
        if i not in {4, 5, 7} and levels[i] in {0, 1}
        and (levels[i] == 1 or UNLOCK_DAYS.get(i, 99) <= 42))
    perm_req = sum(_cost(i, levels[i]) or (500 if i == 7 and levels[i] == 0 else 0)
                   for i in (5, 7) if levels[i] < 3)
    french_cost = LEVEL_TWO_COSTS[4]
    can_afford_french = points >= pre_arc_prep + french_cost
    after_french = points - pre_arc_prep - french_cost
    return {
        'pre_arc_prep': pre_arc_prep,
        'perm_req': perm_req,
        'french_cost': french_cost,
        'can_afford_french': can_afford_french,
        'after_french': after_french,
        'win_cash': after_french + 80,
        'loss_cash': after_french + 50,
        'win_shortfall': max(0, perm_req - (after_french + 80)),
        'loss_shortfall': max(0, perm_req - (after_french + 50)),
    }


def _language(levels, points, now, *, balance_resources=False, arc1_ap_credit=0):
    if now is None or not 36 <= now <= 42 or levels[4] != 1:
        return False
    if balance_resources:
        # Locked friendship still needs its complete 1->3 cost. In particular,
        # a 0 observed after the prep race is not a free permanent upgrade.
        b = _first_arc_french_budgets(levels, points)
        if arc1_ap_credit > 0 and now in (41, 42):
            return not (
                b['can_afford_french']
                and b['after_french'] + arc1_ap_credit >= b['perm_req']
            )
        required = b['pre_arc_prep'] + b['perm_req']
        return points < required + b['french_cost']
    # This is a declared performance tradeoff, not a claim that a race was won.
    required = sum(LEVEL_TWO_COSTS[i] for i in range(8) if i not in {4, 5, 7} and levels[i] == 1)
    goal_cost = sum(_cost(i, levels[i]) or (500 if i == 7 and now < 41 else 0)
                    for i in (5, 7) if levels[i] < 3)
    return points >= required and points < required + goal_cost + LEVEL_TWO_COSTS[4]


def _stage_funding(now, points, levels, current_income, share, *, focused=False):
    """Reserve permanent goals once, without counting their Lv2 cost twice."""
    if not 36 <= now <= 43 or levels[7] == 3:
        return None
    preparation = sum(LEVEL_TWO_COSTS[i] for i in range(8)
                   if i not in {4, 5, 7} and levels[i] in {0, 1}
                   and (levels[i] == 1 or UNLOCK_DAYS.get(i, 99) <= 42))
    required = preparation
    permanent = {}
    for slot in (5, 7):
        permanent[slot] = _cost(slot, levels[slot]) or (500 if slot == 7 and levels[slot] == 0 else 0)
        required += permanent[slot]
    income = current_income + sum(income_at(day, 'ordinary', share) for day in free_action_days(now + 1, 43))
    result = {'deadline_ordinal': 43, 'required_remaining': required,
            'cash_current': points, 'income_estimate_before_deadline': round(income, 3),
            'shortfall_estimate': round(max(0., required - points - income), 3),
            'forecast_only': True}
    if focused:
        result.update(reserve_mode='conditional_goal_timing_not_current_cash_lock',
            other_preparation_remaining=preparation,
            permanent_goals_remaining={str(k): v for k, v in permanent.items()},
            income_is_conditional_not_payment=True)
    return result


def first_arc_language_reserve_decision(state, goal, levels, points, now, *, balance_resources=False):
    """Shared First-Arc language deferral check unifying main purchase & return budget."""
    arc1_branch = None
    arc1_credit = 0.0
    if goal is not None and now in (41, 42) and isinstance(levels, (list, tuple)) and len(levels) > 4 and levels[4] == 1:
        from core.auto_trainer.larc_strategy_extension import active_provider
        from core.auto_trainer.larc_strategy_params import params_for_goal

        params = params_for_goal(goal)
        ext_res = active_provider().first_arc_reserve_decision(
            params, state, goal, levels, points, now, balance_resources
        )
        if ext_res is not None:
            return ext_res
    deferred = _language(levels, points, now, balance_resources=balance_resources, arc1_ap_credit=arc1_credit)
    return deferred, arc1_branch, arc1_credit


def _diagnostic(state, period, levels, points, *, balance_resources=False, goal=None):
    now = period_ordinal(period.get('value', {}))
    remaining = free_action_days(now + 1) if now is not None else []
    friend_cost = _cost(7, levels[7])
    friend = 'owned' if levels[7] == 3 else 'locked' if levels[7] == 0 else 'planned' if points >= friend_cost else 'unfunded'
    deferred, arc1_branch, _ = first_arc_language_reserve_decision(
        state, goal, levels, points, now, balance_resources=balance_resources)
    result = {'schema_version': VERSION, 'run_session_id': _identity(state),
        'through_turn': state.turn if state else None,
        'calendar': [period_at(day) for day in remaining],
        'goals': {'skill_pt': {'target_level': 3, 'status': 'owned' if levels[5] == 3 else 'locked' if levels[5] == 0 else 'planned'},
                  'friendship': {'target_level': 3, 'preferred_ordinal': 41,
                                 'deadline_ordinal': 43, 'status': friend}},
        'language_debuff_deferred': deferred,
        'selected_route': {'actions': []},
        'basis': 'same remaining calendar; observed opportunity samples; conditional future income',
        'forecast_only': True}
    if arc1_branch is not None:
        result['first_arc_ap_branch'] = arc1_branch
    return result


def _deck_upgrade_context(state, goal, period, support_profile):
    return _opportunity._deck_upgrade_context(state, goal, period, support_profile)


def _facility_value(global_values, upgraded_values, tabs, counts):
    """Replace, never add to, the old copied-layout facility uplift.

    Permanent Pt/friendship utility remains in the global maximum. Current
    gains, cash and all non-facility preferences are evaluated elsewhere.
    """
    return _opportunity._facility_value(global_values, upgraded_values, tabs, counts)


def _main_pt_exception(row, levels, revised, deck_prior):
    """Only a real main-axis facility may borrow the first-main + Pt exemption.

    This does not reject off-axis purchases: they still use the existing cash
    and permanent-goal comparison, and may win when they do not worsen it.
    """
    return _opportunity._main_pt_exception(row, levels, revised, deck_prior)


def _utility_model(state, goal, levels, days, *, deck_prior=None):
    return _opportunity._utility_model(_hooks, state, goal, levels, days, deck_prior=deck_prior)


def _same_day_upgrades(owned, cash, day, *, multiple=False):
    """Zero-main upgrades affordable from cash already held on this date.

    Eight fixed slots give at most256 subsets. No income is added while
    expanding this monotone closure; each slot can change toLv3 only once.
    The caller applies its one training opportunity/income after purchases.
    """
    return _route_search._same_day_upgrades(_hooks, owned, cash, day, multiple=multiple)


def _imminent_training_income_credit(candidate, income):
    """Original production fact gate, separately adaptable in a model process.

    A model frontend may wrap this pure boundary only after validating its
    own bound public success preview. It must retain simulation provenance;
    no simulator label is accepted as a real-game observation here.
    This credit funds the next preparation, never today's purchase price.
    """
    return _route_search._imminent_training_income_credit(candidate, income)


def _route(now, points, original, days, utility, *, initial, initial_cost, current_income, share, branch, phases,
           allow_language_deferral=False, balance_resources=False, focused_first_cycle=False,
           same_day_purchases=False, allow_power_deferral=False, keep_first_arc_cash_route=False):
    return _route_search._route(
        _hooks, now, points, original, days, utility, initial=initial, initial_cost=initial_cost,
        current_income=current_income, share=share, branch=branch, phases=phases,
        allow_language_deferral=allow_language_deferral, balance_resources=balance_resources,
        focused_first_cycle=focused_first_cycle, same_day_purchases=same_day_purchases,
        allow_power_deferral=allow_power_deferral, keep_first_arc_cash_route=keep_first_arc_cash_route,
    )


def _routes(now, points, levels, days, utility, *, initial, initial_cost, current_income,
            failure, share, phases, allow_language_deferral=False, balance_resources=False,
            focused_first_cycle=False,same_day_purchases=False,allow_power_deferral=False):
    return _route_search._routes(
        _hooks, now, points, levels, days, utility, initial=initial, initial_cost=initial_cost,
        current_income=current_income, failure=failure, share=share, phases=phases,
        allow_language_deferral=allow_language_deferral, balance_resources=balance_resources,
        focused_first_cycle=focused_first_cycle, same_day_purchases=same_day_purchases,
        allow_power_deferral=allow_power_deferral,
    )


def _value(routes):
    return _route_search._value(routes)


def _representative(routes):
    return _route_search._representative(routes)


def _route_deadline_shortfalls(routes, *, friendship_due):
    return _route_search._route_deadline_shortfalls(routes, friendship_due=friendship_due)


def _route_deadline_benefit(waiting, after, *, friendship_due):
    return _route_search._route_deadline_benefit(_hooks, waiting, after, friendship_due=friendship_due)


def _targeted_language_rows(rows, observation, now, base_rows):
    """Lv2 removes a race debuff; it does not buy the Lv3 training boost.

    A mixed Lv2 language + Lv3 Pt basket has exactly the Pt basket's current
    training gains. All cash, future utility and deadlines are then evaluated
    by the ordinary shared route comparison below.
    """
    return _procurement._targeted_language_rows(_hooks, rows, observation, now, base_rows)


def _early_pt_candidates(eligible):
    """The Pt goal is not a free preference for an extra language purchase."""
    return _procurement._early_pt_candidates(eligible)


def _friendship_timing(routes, already_owned=False):
    return _procurement._friendship_timing(_hooks, routes, already_owned)


def _focused_trace(considered, plan, now, points, levels, days, waits, selected):
    """Bounded exporter-facing data, without embedding every forecast layout."""
    return _procurement._focused_trace(
        _hooks, considered, plan, now, points, levels, days, waits, selected,
    )


def recommend(observation, period, state, goal, legacy, *, support_profile=None, race_day=False):
    from core.auto_trainer.larc_joint_career.dispatch import enabled as career_enabled, recommend as career_recommend
    from core.auto_trainer.larc_strategy_rules import first_arc_purchase_scope
    with first_arc_purchase_scope(state, goal, period, support_profile, observation=observation):
        if career_enabled(goal):
            return career_recommend(observation, period, state, goal, legacy,
                parent=_recommend_before_career, support_profile=support_profile, race_day=race_day)
        return _recommend_before_career(observation, period, state, goal, legacy,
            support_profile=support_profile, race_day=race_day)


def _recommend_before_career(observation, period, state, goal, legacy, *, support_profile=None, race_day=False):
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    if unified_larc_enabled(goal):
        from core.auto_trainer.larc_joint_career.low_cash_quote import recommend as joint_recommend
        return joint_recommend(observation, period, state, goal, legacy,
            parent=_recommend_before_joint192_low, support_profile=support_profile, race_day=race_day)
    return _recommend_before_joint192_low(observation, period, state, goal, legacy,
        support_profile=support_profile, race_day=race_day)


def _recommend_before_joint192_low(observation, period, state, goal, legacy, *, support_profile=None, race_day=False, _joint=None):
    utility_model = _utility_model if _joint is None else _joint.utility
    routes_for = _routes if _joint is None else _joint.routes
    value_of = _value if _joint is None else _joint.value
    targeted_rows = _targeted_language_rows if _joint is None else _joint.targeted
    from core.auto_trainer.larc_strategy_params import params_for_goal, unified_larc_enabled
    unified = unified_larc_enabled(goal)
    params = params_for_goal(goal)
    balanced = unified
    focused = unified
    followup = unified
    if not isinstance(observation, dict) or not isinstance(period, dict) or period.get('status') != 'verified':
        return legacy
    levels, points = observation.get('levels'), observation.get('points')
    now = period_ordinal(period.get('value', {}))
    if (now is None or not isinstance(levels, list) or len(levels) != 10
            or any(type(level) is not int or not 0 <= level <= 3 for level in levels)
            or type(points) is not int or points < 0
            or observation.get('errors') or observation.get('pending_cost') != 0):
        if focused:
            return {**legacy, 'phase': None, 'cost': 0, 'purchase_phases': [],
                'reason': 'focused_purchase_observation_unusable',
                'procurement_trace': {'schema_version': 'larc_procurement_focus.v1',
                    'status': 'blocked_observation_or_pending', 'pending_cost': observation.get('pending_cost'),
                    'levels_current': list(levels) if isinstance(levels, list) and len(levels) == 10
                        and all(type(level) is int and 0 <= level <= 3 for level in levels) else None,
                    'errors': observation.get('errors'), 'considered': [], 'current_payment_only': True}}
        return legacy
    focused_first_cycle = focused and 36 <= now <= 43
    power_deferred = unified and params.arc1_defer_niel_power and 36 <= now <= 42
    power_route_kwargs = {'allow_power_deferral': True} if power_deferred else {}
    plan = _diagnostic(state, period, levels, points, balance_resources=balanced, goal=goal)
    if power_deferred and levels[2] == 1:
        plan['power_deferral'] = {'slot': 2, 'cost': 100, 'due_ordinal': 42,
                                 'deferred_through_niel': True, 'forecast_only': True}
    if followup:
        plan['future_purchase_action_space']={
            'mode':'same_date_affordable_monotone_subset_closure','max_subset_count_per_state':256,
            'global_beam_limit':BEAM,'same_rule_for_wait_and_after_purchase':True,
            'purchases_use_main_actions':False,'income_once_after_that_dates_purchases':True}
    if focused:
        plan['focused_purchase_revision'] = '1.7.2' if followup else '1.7.1'
        plan['goals']['friendship']['time_is_reference_not_current_cash_lock'] = focused_first_cycle
    result = {**legacy, 'purchase_plan': plan, 'language_debuff_deferred': plan['language_debuff_deferred'],
              'policy_kind': 'full_career_purchase_v3'}
    result['language_deferral_basis'] = ({'kind': 'permanent_upgrade_budget_competition',
        'slot': 4, 'deferred_cost': LEVEL_TWO_COSTS[4], 'points_current': points,
        'race_performance_effect': 'not_quantified; explicit_user_tradeoff',
        'other_unresolved_hazards_allowed': False,
        **({'selected_ordinal': now, 'exclusive_end_ordinal': 43,
            'scope': 'first_expedition_language_only'} if balanced else {})}
        if plan['language_debuff_deferred'] else None)
    if race_day or state is None or now > 65:
        if focused:
            result['procurement_trace'] = _focused_trace([], plan, now, points, levels,
                free_action_days(now + 1), [], None)
            result['procurement_trace']['comparison_status'] = 'no_current_discretionary_training_comparison'
        return result
    from dataclasses import replace
    run_id = _identity(state)
    if run_id:
        state = replace(state, scenario_state={**state.scenario_state, 'larc_expedition_context': {
            'status': 'accepted', 'run_session_id': run_id, 'through_turn': state.turn,
            'levels': list(levels), 'points': points, 'balance_current': True}})
    rows = [row for row in legacy.get('considered', []) if 'score' in row]
    baseline_score = legacy.get('baseline_score')
    if baseline_score is None:
        if focused:
            result['procurement_trace'] = _focused_trace([], plan, now, points, levels,
                free_action_days(now + 1), [], None)
            result['procurement_trace'].update(comparison_status='baseline_action_unavailable',
                reason=legacy.get('reason'))
        return result
    if focused:
        plan['baseline_score'] = baseline_score
    days = free_action_days(now + 1)
    deck_prior = _deck_upgrade_context(state, goal, period, support_profile)
    if deck_prior is not None:
        plan['deck_upgrade_prior'] = deck_prior
        utility, unknown = utility_model(state, goal, levels, days, deck_prior=deck_prior)
    else:
        utility, unknown = utility_model(state, goal, levels, days)
    from core.auto_trainer.larc_adaptation_strategy import _known_failure_rate, training_income
    candidates = {row.action_id: row for row in state.training_options}
    baseline_item = candidates.get(legacy.get('baseline_action'))
    local = __import__('core.auto_trainer.larc_opening', fromlist=['LarcOpeningStrategy']).LarcOpeningStrategy(goal).evaluate(state)
    base_rows = {row['action_id']: row for row in local.scored_candidates if not is_hard_rejected(row)
                 and row.get('allowed') is not False and row.get('eligible') is not False}
    from core.auto_trainer.larc_risk import strategy_v4_enabled
    if strategy_v4_enabled(state, goal) and not (balanced and plan['language_debuff_deferred']):
        rows.extend(targeted_rows(rows, observation, now, base_rows))
    base_action = base_rows.get(legacy.get('baseline_action'), {})
    base_failure = _known_failure_rate(baseline_item, base_action) if baseline_item else 0
    baseline_income = (training_income(baseline_item)[0]
                       if baseline_item and base_failure is not None and is_overseas(now) else 0)
    share_fn=canonical_training_share if unified else training_share
    share = share_fn(base_action)
    if _joint is not None:
        _joint.prepare_current(rows, base_rows, goal)
    stage_funding = _stage_funding(now, points, levels, baseline_income * (1 - (base_failure or 0) / 100.), share,
                                   focused=focused_first_cycle)
    plan['stage_funding'] = stage_funding
    from core.auto_trainer.larc_strategy_extension import active_provider
    provider = active_provider()
    wisdom_gate_ctx = provider.purchase_wisdom_gate_prepare(
        params=params,
        now=now,
        levels=levels,
        points=points,
        baseline_income=baseline_income,
        base_failure=base_failure,
        share=share,
        focused_first_cycle=focused_first_cycle,
        cost_fn=_cost,
        stage_funding_fn=_stage_funding,
    )

    def quote_routes(targets, cost, income, failure, phases):
        return routes_for(
            now, points, levels, days, utility, initial=targets, initial_cost=cost,
            current_income=income, failure=failure if failure is not None else 100,
            share=share, phases=phases, allow_language_deferral=plan['language_debuff_deferred'],
            balance_resources=unified, focused_first_cycle=focused_first_cycle,
            same_day_purchases=unified, **power_route_kwargs,
        )

    waits = quote_routes(levels, 0, baseline_income, base_failure, [])
    comparison = _PurchaseComparison(
        now=now, points=points, levels=levels, days=days, plan=plan, waits=waits,
        baseline_score=baseline_score, params=params, unified=unified, provider=provider,
        wisdom_gate=wisdom_gate_ctx, goal=goal, base_rows=base_rows,
    )
    considered = comparison.quote_rows(
        _hooks, observation, rows, state, candidates, quote_routes=quote_routes,
        value_of=value_of, wait_value=value_of(waits), share=share, deck_prior=deck_prior,
        stage_funding=stage_funding, power_deferred=power_deferred,
        focused_first_cycle=focused_first_cycle,
    )
    return comparison.select(_hooks, considered, rows, result, unknown, _joint)
