"""Compare current purchases with the waiting route and select a funded upgrade."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.larc_strategy_extension import StrategyExtensionProvider
    from core.auto_trainer.larc_strategy_params import LarcStrategyParams


@dataclass(frozen=True)
class PurchaseComparison:
    """Current cash, policy and baseline shared by every quote on this turn."""

    now: int
    points: int
    levels: list[int]
    days: list[int]
    plan: dict
    waits: list[dict]
    baseline_score: float
    params: LarcStrategyParams
    unified: bool
    provider: StrategyExtensionProvider
    wisdom_gate: dict | None
    goal: Any
    base_rows: dict

    def quote_rows(
        self, hooks, observation, rows, state, candidates, *, quote_routes, value_of,
        wait_value, share, deck_prior, stage_funding, power_deferred, focused_first_cycle,
    ):
        """Price each payable basket against waiting on the same action date."""
        from core.auto_trainer.larc_adaptation_strategy import _known_failure_rate, training_income
        from core.auto_trainer.larc_strategy_rules import first_arc_basket_allowed
        considered = []
        for row in rows:
            try:
                purchase = hooks.build_adaptation_plan(observation, phase=row['phase'])
            except ValueError as error:
                if self.unified:
                    considered.append({'phase': row.get('phase'), 'purchase_phases': row.get('purchase_phases', []),
                        'after_action_id': row.get('after_action_id'), 'training': row.get('training'),
                        'rejected': True, 'v3_rejection_reason': 'current_purchase_plan_unavailable',
                        'v3_rejection_message': str(error),
                        'current_payment': {'cash': self.points, 'cost': None, 'payable_now': False,
                            'unverified_legacy_quote': row.get('cost'), 'future_income_credited_for_current_payment': 0},
                        'budget': {'model': hooks.VERSION, 'affordable_at_deadline': False,
                            'protected_goal_blocked': False}})
                continue
            if not first_arc_basket_allowed(purchase['targets'], self.levels, self.points, purchase['cost'], self.now):
                continue
            action = row.get('after_action_id') or 'train:' + str(row.get('training'))
            item = candidates.get(action)
            failure = _known_failure_rate(item, self.base_rows.get(action, {})) if item else 0
            income = training_income(item)[0] if item and failure is not None and hooks.is_overseas(self.now) else 0
            routes = quote_routes(purchase['targets'], purchase['cost'], income, failure, row['purchase_phases'])
            future = value_of(routes) - wait_value
            current = row.get('training_score_after_purchase')
            if current is None:
                current = row.get('action_score_after_purchase', self.baseline_score)
            # Old v2 rejection can include its limited-window forecast. Recompute
            # only the imminent cash condition; neither model may spend tomorrow's cash today.
            due = [i for i in range(9) if purchase['targets'][i] == 1
                   and hooks.mandatory_due(i, self.now, defer_niel_power=power_deferred) <= self.now + 1]
            if self.plan['language_debuff_deferred']:
                due = [i for i in due if i != 4]
            required = sum(hooks.LEVEL_TWO_COSTS[i] for i in due)
            known_income = hooks._imminent_training_income_credit(item,income)
            currently_payable = 0 <= purchase['cost'] <= self.points
            future = future + self.provider.purchase_high_cash_bonus(
                params=self.params,
                now=self.now,
                currently_payable=currently_payable,
                points=self.points,
                cost=purchase['cost'],
                levels=self.levels,
                purchase_phases=row['purchase_phases'],
                training_phase_slots=hooks.TRAINING_PHASE_SLOTS,
                future=future,
                days_count=len(self.days),
            )
            rejected = (self.unified and not currently_payable) or self.points - purchase['cost'] + known_income < required
            after_funding = hooks._stage_funding(self.now, self.points - purchase['cost'], purchase['targets'], income * (1 - (failure or 0) / 100.),
                                           share, focused=focused_first_cycle)
            # In 1.7 even the primary facility must not delay the first-Arc
            # permanent goals. The exception remains frozen for older revisions.
            first_main_with_pt = (False if self.unified else hooks._main_pt_exception(row, self.levels, self.unified, deck_prior))
            protected = bool(stage_funding and after_funding and not first_main_with_pt
                and any((phase in hooks.GROWTH_PHASE_SLOTS or (self.unified and phase == 'french_two'))
                        and phase not in {'expedition_skill_pt', 'willpower_three'}
                        for phase in row['purchase_phases'])
                and after_funding['shortfall_estimate'] > stage_funding['shortfall_estimate'] + 1e-6)
            permanent_shortfall_increased = protected
            if focused_first_cycle:
                # Same finite route utility already prices later friendship and
                # funding shortfalls. A permanent-goal forecast is not locked cash.
                protected = False
            courage_deferred = self.provider.purchase_courage_deferred(
                params=self.params,
                now=self.now,
                purchase_phases=row['purchase_phases'],
                action=action,
            )
            projection = {}
            if item is not None and failure is not None:
                from core.auto_trainer.larc_expedition_forecast import forecast_metadata
                from core.auto_trainer.larc_training_forecast import project_gains
                source = {**forecast_metadata(item, state), 'levels': self.levels, 'purchase_v3': True}
                _, projection = project_gains(state.current_stats, item.stats_gain, item.training_type,
                                              source, {**source, 'levels': purchase['targets']})
            w_gate = (
                self.provider.purchase_wisdom_gate_check(
                    self.wisdom_gate,
                    state=state,
                    goal=self.goal,
                    levels=self.levels,
                    targets=purchase['targets'],
                    points=self.points,
                    cost=purchase['cost'],
                    now=self.now,
                    item=item,
                    projection=projection,
                    failure=failure,
                    after_funding=after_funding,
                )
                if self.wisdom_gate is not None
                else {'active': False, 'in_band': False, 'allowed': True, 'reason': 'not_applicable'}
            )
            w_blocked = bool(w_gate.get('active') and not w_gate.get('allowed'))
            pre_w_rejected = bool(rejected or protected or courage_deferred)
            rejected = pre_w_rejected or w_blocked
            # Do not attach v2's limited-window budget/timing fields to a v3 score.
            clean = {key: value for key, value in row.items() if key not in {
                'purchase_schedule', 'purchase_timing_difference', 'future_delay_value',
                'future_delay_values_by_period', 'deck_opportunity_prior', 'budget'}}
            after_gap = sum(route['weight'] * route['unfunded_estimate'] for route in routes)
            before_gap = sum(route['weight'] * route['unfunded_estimate'] for route in self.waits)
            considered.append({**clean,
                **({'cost': purchase['cost'], 'level_targets': purchase['targets']} if self.unified else {}),
                'score': round(current + future, 4), 'rejected': rejected,
                'w_pre_rejected': pre_w_rejected, 'w_blocked': w_blocked,
                **({'w_entry_wisdom_gate': w_gate} if w_gate.get('active') else {}),
                'future_value_change': round(future, 4), 'purchase_routes_v3': routes,
                'future_utility_difference': round(sum(route['weight'] * route['future_value'] for route in routes)
                    - sum(route['weight'] * route['future_value'] for route in self.waits), 4),
                'funding_risk_difference': round((after_gap - before_gap) * .35, 4),
                'current_cash_after': self.points - purchase['cost'], 'imminent_required': required,
                'stage_funding_after': after_funding,
                'gain_projection_v3': projection,
                'budget': {'model': hooks.VERSION, 'penalty': round(max(0., after_gap - before_gap) * .35, 4),
                           'unfunded_estimate': round(after_gap, 3), 'deadline_total': required,
                           'affordable_at_deadline': (not self.unified or currently_payable) and self.points - purchase['cost'] + known_income >= required,
                           'protected_goal_blocked': protected},
                **({'current_payment': {'cash': self.points, 'cost': purchase['cost'], 'payable_now': currently_payable,
                        'future_income_credited_for_current_payment': 0},
                    'conditional_current_action_income': {'action_id': action,
                        'model_credit_after_action': income,
                        'basis': ('non_training_income_unmodeled_not_assumed' if item is None else
                                  'current_failure_rate_unreadable_no_income_credit' if failure is None else
                                  training_income(item)[1]),
                        'failure_rate_percent': failure if item else None,
                        'conditional_not_received_cash': True, 'usable_for_current_payment': False},
                    'permanent_budget_comparison': {'mode': 'soft_timing_and_conditional_funding',
                        'old_aggregate_shortfall_increased': permanent_shortfall_increased,
                        'before': stage_funding, 'after': after_funding}} if self.unified else {}),
                'v3_rejection_reason': 'unaffordable_current_cash' if self.unified and not currently_payable else 'protected_first_arc_friendship_budget' if protected else
                    'courage_deferred_on_zero_stamina_action' if courage_deferred else w_gate['reason'] if w_blocked else 'imminent_preparation_shortfall' if rejected else None,
                'v3_rejection_message': '当前代币不足，未来收入不能支付本次购买。' if self.unified and not currently_payable else '为首凯后的20%友情保留代币，暂缓第二项限时升级。' if protected else
                    '当前行动不消耗体力，暂缓勇气Lv3升级。' if courage_deferred else '700档智力条件购未满足，先买Pt下一手重算。' if w_blocked else '购买后不足以支付临近比赛的必要费用。' if rejected else None})
        return considered

    def select(self, hooks, considered, rows, result, unknown, joint):
        """Apply funding and deadline priorities, then publish the selected route."""
        from core.auto_trainer.larc_strategy_params import params_for_goal
        if self.unified:
            from core.auto_trainer.larc_purchase_training_coupling import couple_purchase_rows
            considered = couple_purchase_rows(considered, purchase_rows=rows, current_rows=self.base_rows, goal=self.goal)
            if joint is not None:
                considered = joint.bind_current(considered, purchase_rows=rows, current_rows=self.base_rows, goal=self.goal)
            self.plan['current_training_purchase_coupling'] = {
                'enabled': True, 'specific_facility_use_before_payment': True,
                'global_upgrades_exempt': True, 'normal_post_purchase_reobservation_unchanged': True,
                'deferred_candidate_count': sum(r['current_training_purchase_coupling']['active']
                    and not r['current_training_purchase_coupling']['allowed'] for r in considered)}
        funded = [row for row in considered if not row['rejected']]
        eligible = []
        friendship_due = 41 <= self.now <= 43 and self.levels[7] in (1, 2)
        waiting_deadlines = hooks._route_deadline_shortfalls(self.waits, friendship_due=friendship_due)
        for row in funded:
            row['deadline_benefit'] = hooks._route_deadline_benefit(
                waiting_deadlines, row['purchase_routes_v3'], friendship_due=friendship_due)
            if hooks._purchase_beats_wait(row, self.baseline_score):
                eligible.append(row)
        # Early permanent Pt is an explicit purchase goal, not a fabricated score
        # bonus. Protect it from another temporary facility when currently payable
        # and the ordinary remaining-career comparison has positive utility.
        if 36 <= self.now <= 39 and self.levels[5] in (1, 2):
            route_priority = self.unified and not params_for_goal(self.goal).protect_early_pt50_on_fallback
            pt = (eligible if route_priority else
                  hooks._early_pt_candidates(eligible) if self.unified else
                  [row for row in eligible if 'expedition_skill_pt' in row['purchase_phases']])
            if pt:
                eligible = pt
                self.plan['goals']['skill_pt']['selection_priority'] = (
                    'finite_career_route_comparison_no_hard_early_Pt3_filter' if route_priority
                    else 'first_expedition_permanent_upgrade')
            elif self.points < hooks._cost(5, self.levels[5]):
                eligible = [row for row in eligible if 'expedition_skill_pt' in row['purchase_phases']]
                self.plan['goals']['skill_pt']['status'] = 'unfunded'
        # Once unlocked after the prep race, compare early friendship first. At
        # the first domestic action it is the user's required budget milestone.
        # For post-Arc1 domestic turns (44 <= now < 60), buy affordable funded
        # willpower_three immediately rather than tying wait indefinitely.
        if 41 <= self.now <= 43 and self.levels[7] in (1, 2):
            due_friend = [row for row in funded if 'willpower_three' in row['purchase_phases']
                          and (hooks._purchase_beats_wait(row, self.baseline_score)
                               or abs(row['score'] - self.baseline_score) <= hooks.SCORE_TIE_EPSILON
                               or ((self.unified or self.now >= 43) and row['score'] < self.baseline_score - hooks.SCORE_TIE_EPSILON))]
            if due_friend:
                eligible = due_friend
        elif 44 <= self.now < 60 and self.levels[7] in (1, 2):
            due_friend = [row for row in funded if 'willpower_three' in row['purchase_phases']
                          and (self.provider.purchase_bugfix_tie_enabled(self.params) or row['score'] >= self.baseline_score - hooks.SCORE_TIE_EPSILON)
                          and float((row.get('budget') or {}).get('unfunded_estimate') or 0.0) <= 1e-6]
            if due_friend:
                eligible = due_friend
        result['considered'] = considered
        self.plan['unknown_fields'] = unknown + ['future_income', 'future_attendance', 'future_race_results']
        self.plan['waiting_routes'] = self.waits
        best = hooks._best_purchase(eligible) if eligible else None
        if self.wisdom_gate is not None:
            self.provider.purchase_wisdom_gate_finalize(
                self.wisdom_gate,
                considered=considered,
                best=best,
                plan=self.plan,
                result=result,
                unified=self.unified,
                params=self.params,
                now=self.now,
                levels=self.levels,
                points=self.points,
                baseline_score=self.baseline_score,
                revised=self.unified,
                cost_fn=hooks._cost,
                purchase_beats_wait_fn=hooks._purchase_beats_wait,
                early_pt_candidates_fn=hooks._early_pt_candidates,
                best_purchase_fn=hooks._best_purchase,
            )
        if not eligible:
            result.update(phase=None, cost=0, training=None, purchase_phases=[], points_after_purchase=self.points,
                          reason='v3_no_funded_purchase_improvement', budget={'model': hooks.VERSION, 'purchase_selected': False})
            self.plan['selected_route'] = hooks._representative(self.waits)
            if self.unified:
                result['procurement_trace'] = hooks._focused_trace(considered, self.plan, self.now, self.points, self.levels, self.days, self.waits, None)
            return result
        if 'french_two' in best['purchase_phases']:
            self.plan['language_debuff_deferred'] = False
            result['language_debuff_deferred'] = False
            result['language_deferral_basis'] = None
        result.update(phase=best['phase'], cost=best['cost'], training=best.get('training'),
                      purchase_phases=best['purchase_phases'], points_after_purchase=self.points-best['cost'],
                      score=best['score'], reason='v3_full_career_route_preferred',
                      after_action_id=best.get('after_action_id') or 'train:' + str(best.get('training')),
                      budget=best['budget'], reserved_race_points=best['imminent_required'])
        self.plan['selected_route'] = hooks._representative(best['purchase_routes_v3'])
        if 'current_training_purchase_coupling' in best:
            result['current_training_purchase_coupling'] = best['current_training_purchase_coupling']
        if 'willpower_three' in best['purchase_phases']:
            self.plan['goals']['friendship']['status'] = 'planned'
        if self.unified:
            result['procurement_trace'] = hooks._focused_trace(considered, self.plan, self.now, self.points, self.levels, self.days, self.waits, best)
        return result
