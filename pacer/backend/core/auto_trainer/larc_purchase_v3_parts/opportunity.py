"""Price training facility upgrades against the observed deck and training samples."""


def _deck_upgrade_context(state, goal, period, support_profile):
    from core.auto_trainer.larc_strategy_params import params_for_goal, unified_larc_enabled
    if not unified_larc_enabled(goal):
        return None
    params = params_for_goal(goal)
    value = period.get('value', {})
    if value.get('year_index') != 2 or value.get('month') not in {7, 8, 9}:
        return None
    from core.auto_trainer.larc_adaptation_strategy import deck_training_coverage
    coverage = deck_training_coverage(state, support_profile)
    enough_known = coverage['complete'] or coverage.get('known_slots', 0) >= params.deck_upgrade_min_known_slots
    return {**coverage, 'active': enough_known and sum(coverage['counts'].values()) > 0,
            'observed_weight': 1.0 - params.deck_prior_weight, 'deck_weight': params.deck_prior_weight,
            'scope': 'future first-expedition facility uplift only',
            'basis': coverage['basis'] + '; bounded deck prior, not measured attendance probability'}


def _facility_value(global_values, upgraded_values, tabs, counts):
    """Replace, never add to, the old copied-layout facility uplift.

    Permanent Pt/friendship utility remains in the global maximum. Current
    gains, cash and all non-facility preferences are evaluated elsewhere.
    """
    weight = sum(counts.get(tab, 0) for tab in tabs)
    if weight <= 0:
        return max(upgraded_values)
    baseline = max(global_values)
    observed = max(upgraded_values) - baseline
    deck = sum(counts.get(tab, 0) * max(0., after - before)
               for tab, before, after in zip(tabs, global_values, upgraded_values)) / weight
    return baseline + .5 * observed + .5 * deck


def _main_pt_exception(row, levels, revised, deck_prior):
    """Only a real main-axis facility may borrow the first-main + Pt exemption.

    This does not reject off-axis purchases: they still use the existing cash
    and permanent-goal comparison, and may win when they do not worsen it.
    """
    allowed = ('expedition_skill_pt' in row['purchase_phases']
        and (not revised or 'french_two' not in row['purchase_phases'])
        and not any(level == 3 for level in levels[:5]))
    if not allowed or not deck_prior or not deck_prior['active']:
        return allowed
    counts = deck_prior['counts']
    from core.auto_trainer.larc_adaptation import TRAINING_UPGRADES
    upgraded = [tab for tab, (phase, _) in TRAINING_UPGRADES.items()
                if phase in row['purchase_phases']]
    return not upgraded or any(counts.get(tab, 0) == max(counts.values()) for tab in upgraded)


def _utility_model(hooks, state, goal, levels, days, *, deck_prior=None):
    from core.auto_trainer.larc_training_value import _future_numeric_values
    from core.auto_trainer.larc_training_forecast import training_scenarios, project_gains, numeric_at_period
    from core.auto_trainer.larc_recovery import estimated_training_cost
    from core.auto_trainer.larc_attribute_plan import attribute_plan
    reference = _future_numeric_values(state, goal)
    window = {'steps': len(days), 'future_trainings': len(days), 'kind': 'purchase_full_career',
              'action_calendar': [{'period': hooks.period_at(day), 'kind': 'overseas' if hooks.is_overseas(day) else 'domestic'} for day in days]}
    cost, _ = estimated_training_cost(state)
    forecast = training_scenarios(state, goal, reference, window, cost,
        cases=[{'name': 'owned', 'levels': levels, 'cost': 0, 'weight': 1.}])
    scenarios = forecast.get('scenarios') or [{}]
    layouts = scenarios[0].get('calendar_layouts', [])
    context = attribute_plan(state, goal)
    @hooks.lru_cache(maxsize=16384)
    def projected(index, sample, position, training_level, pt_level, friend_level):
        row = layouts[index][sample][position]
        source = {**row.get('destination_metadata', {}), 'period': hooks.period_at(days[index]),
                  'levels': levels, 'purchase_v3': True}
        target_levels = list(levels)
        from core.auto_trainer.larc_expedition_forecast import TRAINING_SLOTS
        target_levels[TRAINING_SLOTS[row['tab']]] = training_level
        target_levels[5], target_levels[7] = pt_level, friend_level
        gains, _ = project_gains(state.current_stats, row['gains'], row['tab'], source,
                                 {**source, 'levels': target_levels})
        return (numeric_at_period(state, goal, gains, hooks.period_at(days[index]), attribute_context=context)
                * row.get('forecast_discount', 1.))
    @hooks.lru_cache(maxsize=16384)
    def _utility_8(index, owned):
        if index >= len(layouts):
            return 0.
        values = []
        from core.auto_trainer.larc_expedition_forecast import TRAINING_SLOTS
        for sample, layout in enumerate(layouts[index]):
            before, after = [], []
            globals_, tabs = [], []
            for position, row in enumerate(layout):
                before.append(row['numeric'])
                after.append(projected(index, sample, position, owned[TRAINING_SLOTS[row['tab']]], owned[5], owned[7]))
                if deck_prior and deck_prior['active']:
                    globals_.append(projected(index, sample, position,
                        levels[TRAINING_SLOTS[row['tab']]], owned[5], owned[7]))
                    tabs.append(row['tab'])
            if before:
                # Keep absolute future utility so an unfunded mandatory race
                # loses ordinary future training too, not only upgrade deltas.
                # Complete routes cancel their common utility on comparison.
                destination = hooks.period_at(days[index])
                if (deck_prior and deck_prior['active'] and destination['year_index'] == 2
                        and hooks.is_overseas(days[index])):
                    values.append(hooks._facility_value(globals_, after, tabs, deck_prior['counts']))
                else:
                    values.append(max(after))
        result = hooks.mean(values) if values else 0.
        # Cost reduction has no domestic value. It can save only a fraction of
        # a recovery action; it never creates a guaranteed extra rainbow.
        if hooks.is_overseas(days[index]) and owned[6] == 3 and levels[6] != 3:
            baseline = [max(row['numeric'] for row in layout) for layout in layouts[index] if layout]
            result += (hooks.mean(baseline) if baseline else 0.) * min(.2, max(0., cost) * .2 / 50.)
        return result

    def utility(index, owned):
        return _utility_8(index, owned[:8])
    return utility, forecast.get('unknown_fields', [])
