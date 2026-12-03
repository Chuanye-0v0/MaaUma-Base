"""Prepare targeted purchases and summarize procurement comparisons."""


def _targeted_language_rows(hooks, rows, observation, now, base_rows):
    """Lv2 removes a race debuff; it does not buy the Lv3 training boost.

    A mixed Lv2 language + Lv3 Pt basket has exactly the Pt basket's current
    training gains. All cash, future utility and deadlines are then evaluated
    by the ordinary shared route comparison below.
    """
    if not hooks.is_overseas(now) or observation['levels'][4] != 1:
        return []
    additions = []
    try:
        solo = hooks.build_adaptation_plan(observation, phase='french_two')
    except ValueError:
        return []
    for action, base in base_rows.items():
        training = base.get('training_type')
        additions.append({'phase': 'french_two', 'cost': solo['cost'], 'training': training,
            'after_action_id': action, 'purchase_phases': ['french_two'],
            'score': base['score'], 'training_score_after_purchase': base['score'] if training else None,
            'action_score_after_purchase': base['score'], 'estimated_gains': {},
            'level_targets': solo['targets'],
            'assumptions': ['language Lv2 removes race debuff only; no invented training or victory bonus']})
    try:
        combo = hooks.build_adaptation_plan(observation, phase='bundle_french_two_pt')
    except ValueError:
        return additions
    for row in rows:
        if row.get('purchase_phases') != ['expedition_skill_pt']:
            continue
        additions.append({**row, 'phase': 'bundle_french_two_pt', 'cost': combo['cost'],
            'purchase_phases': ['french_two', 'expedition_skill_pt'], 'level_targets': combo['targets'],
            'assumptions': [*row.get('assumptions', []),
                'language Lv2 + Pt Lv3; no extra overseas training multiplier from language']})
    return additions


def _early_pt_candidates(eligible):
    """The Pt goal is not a free preference for an extra language purchase."""
    pt = [row for row in eligible if 'expedition_skill_pt' in row['purchase_phases']
          and 'french_two' not in row['purchase_phases']]
    for row in eligible:
        if not {'french_two', 'expedition_skill_pt'} <= set(row['purchase_phases']):
            continue
        # Compare the same subsequent action. A real marginal route benefit
        # may justify the added Lv2 cost; the Pt basket's own gain may not.
        action = row.get('after_action_id') or 'train:' + str(row.get('training'))
        standalone = [other for other in pt if other['purchase_phases'] == ['expedition_skill_pt']
                      and (other.get('after_action_id') or 'train:' + str(other.get('training'))) == action]
        if standalone and row['score'] > max(other['score'] for other in standalone):
            pt.append(row)
    return pt


def _friendship_timing(hooks, routes, already_owned=False):
    rows = []
    for route in routes:
        day = next((a['ordinal'] for a in route.get('actions', [])
                    if 'willpower_three' in a.get('phases', [])), None)
        rows.append({'scenario_weight': route.get('weight', 0),
            'income_branch': route.get('income_branch'),
            'current_training_success': route.get('current_training_success'),
            'already_owned': already_owned, 'purchase_ordinal': day,
            'met_reference_43': already_owned or day is not None and day <= 43,
            'unacquired': not already_owned and day is None,
            'missed_free_actions_after_43': (sum(43 <= d < day for d in hooks.free_action_days(43, day))
                                           if day is not None and day > 43 else None if day is None and not already_owned else 0),
            'continuation_feasible': route.get('continuation_feasible'),
            'halted_at': route.get('halted_at'), 'forecast_only': True})
    return rows


def _focused_trace(hooks, considered, plan, now, points, levels, days, waits, selected):
    """Bounded exporter-facing data, without embedding every forecast layout."""
    first_days = [d for d in hooks.free_action_days(now, 43) if 36 <= d <= 41]
    selected_key = (selected or {}).get('phase'), (selected or {}).get('after_action_id')
    ordered = sorted(enumerate(considered), key=lambda pair:
        (0 if (pair[1].get('phase'), pair[1].get('after_action_id')) == selected_key else 1, pair[0]))
    trace = []
    for _, row in ordered[:128]:
        budget = row.get('budget', {})
        trace.append({'phase': row.get('phase'), 'purchase_phases': row.get('purchase_phases', []),
            'after_action_id': row.get('after_action_id'), 'training': row.get('training'),
            'considered': True, 'selected': row is selected,
            'rejected': bool(row.get('rejected')), 'rejection_reason': row.get('v3_rejection_reason'),
            'value_improved': row.get('score', float('-inf')) > plan.get('baseline_score', float('inf')),
            'score': row.get('score'), 'current_score_after': row.get('training_score_after_purchase', row.get('action_score_after_purchase')),
            'future_utility_difference': row.get('future_utility_difference'),
            'funding_risk_difference': row.get('funding_risk_difference'),
            'current_payment': row.get('current_payment', {}),
            **({'level_targets_after': list(row['level_targets']),
                'level_targets_after_basis': 'planned_not_actual_receipt'}
               if isinstance(row.get('level_targets'), list) else {}),
            'conditional_current_action_income': row.get('conditional_current_action_income'),
            'budget': {k: budget.get(k) for k in ('deadline_total', 'affordable_at_deadline',
                'protected_goal_blocked', 'unfunded_estimate', 'penalty')},
            'imminent_preparation_required': row.get('imminent_required'),
            'permanent_goal_comparison': row.get('permanent_budget_comparison'),
            'friendship_timing_after': hooks._friendship_timing(row.get('purchase_routes_v3', []), levels[7] == 3),
            **({'current_training_purchase_coupling': row['current_training_purchase_coupling']}
               if 'current_training_purchase_coupling' in row else {}),
            'training_windows': {'current_action_id': row.get('after_action_id'),
                'first_expedition_free_ordinals': first_days, 'remaining_full_career_action_count': len(days),
                'actual_future_training_or_rainbow_count_unknown': True}})
    action_space=None
    if 'future_purchase_action_space' in plan:
        action_space={**plan['future_purchase_action_space']}
        for label,routes in (('waiting_route_counts',waits),('selected_route_counts',(selected or{}).get('purchase_routes_v3',[]))):
            action_space[label]=[{'income_branch':r.get('income_branch'),
                'current_training_success':r.get('current_training_success'),
                **r['future_purchase_action_space']}for r in routes[:4]if isinstance(r.get('future_purchase_action_space'),dict)]
    return {'schema_version': 'larc_procurement_focus.v1', 'revision': plan.get('focused_purchase_revision','1.7.1'),
        'through_ordinal': now, 'cash_current': points, 'levels_current': list(levels), 'current_payment_only': True,
        'future_income_can_pay_current_purchase': False,
        'candidate_count': len(considered), 'included_count': len(trace), 'omitted_count': max(0, len(considered)-len(trace)),
        'limit': 128, 'baseline_score': plan.get('baseline_score'),
        'friendship_timing_before': hooks._friendship_timing(waits, levels[7] == 3),
        'deck_upgrade_prior': plan.get('deck_upgrade_prior'),
        'income_assumptions': {'future_training': 'existing conservative/ordinary conditional priors; not actual cash',
            'future_SS_and_Mei': 'unknown; no new guaranteed income or retrospective receipts inserted',
            'scenario_weights_are_not_empirically_calibrated_probabilities': True},
        'considered': trace, 'forecast_only': True,
        **({'future_purchase_action_space': action_space}if action_space is not None else {})}
