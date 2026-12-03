"""Prepare calendar-dependent training opportunities once per comparison."""

def layout_values(hooks, steps, layouts, opportunity_layouts, opening, charge_factors):
    scenario_values = []
    scenario_actions = []
    opening_credits=[]
    for elapsed in range(steps):
        charge_credit=(opening['forecast_credit'] if opening and elapsed+1>=opening['actions_until_unlock'] else 0.)
        opening_credits.append(charge_credit)
        current_layouts = []
        current_actions = []
        for index, pair in enumerate(layouts):
            if index < len(opportunity_layouts):
                # Re-select within each layout using the shared value scale.
                # This depends on the calendar, not on simulated energy, so
                # compute it once rather than for every energy branch below.
                values = [(row["tab"], row["numeric"] + row["bond"] + row["charge"] * charge_factors[elapsed])
                          for row in opportunity_layouts[index]]
                pair = (max(value for tab, value in values if tab != "wisdom"),
                        max((value for tab, value in values if tab == "wisdom"), default=0.))
                current_actions.append([(row['tab'], value + charge_credit *
                    (hooks.FUTURE_WISDOM_VALUE_CREDIT if row['tab'] == 'wisdom' else 1.),
                    row.get('risk_metadata', {}), row)
                    for row, (_, value) in zip(opportunity_layouts[index], values)])
            else:
                current_actions.append([])
            # Both types can charge after unlock. Future wisdom is one
            # uncertain location, not a promise of the same heads as the best
            # of four consuming locations; retain its existing prior discount.
            current_layouts.append((pair[0]+charge_credit,pair[1]+charge_credit*hooks.FUTURE_WISDOM_VALUE_CREDIT))
        scenario_values.append(current_layouts)
        scenario_actions.append(current_actions)
    return scenario_values, scenario_actions, opening_credits


def expedition_cases(hooks, expedition, cycle, calendar, charge_factors, opportunity_v2, cost):
    cases = (expedition or {}).get("scenarios") or [{"name": "current_phase", "weight": 1.}]
    cycle_models=[]
    if cycle is not None:
        expanded=[]
        for case in cases:
            for model,weight,label in cycle.variants():
                expanded.append({**case,'name':case['name']+'|'+label,'weight':case['weight']*weight})
                cycle_models.append(model)
        cases=expanded
    else:cycle_models=[None]*len(cases)
    # Layout values/costs do not depend on simulated energy. Prepare them once,
    # preserving row order (including tie breaking) for each overseas case.
    period_cases = []
    for case in cases:
        days = []
        for elapsed, step in enumerate(calendar):
            projected = (case["calendar_layouts"][elapsed] if case.get("calendar_layouts") else
                         case.get("layouts", ()) if step["kind"] == "overseas" else ())
            prepared = []
            for layout in projected:
                values = [(row, row["numeric"] + row.get("bond", 0.)
                           + row.get("charge", 0.) * charge_factors[elapsed]) for row in layout]
                train_reference = max((value for row, value in values if row["tab"] != "wisdom"), default=0.)
                prepared_rows=[]
                for row,value in values:
                    is_wisdom=row['tab']=='wisdom'
                    recovery=row.get('wisdom_recovery_percent')
                    observed_friendship=(opportunity_v2 and step['kind']=='overseas' and is_wisdom
                        and row.get('wisdom_friendship_opportunity') is True
                        and type(recovery) in {int,float} and recovery>0)
                    numeric=(min(value,train_reference*hooks.FUTURE_WISDOM_VALUE_CREDIT)
                        if is_wisdom and not observed_friendship else value)
                    prepared_rows.append((is_wisdom,numeric,max(1.,row.get('cost',cost)),
                        recovery if observed_friendship else 0.,observed_friendship,
                        row.get('risk_metadata', {})))
                prepared.append(tuple(prepared_rows))
            days.append((prepared, tuple(dict.fromkeys(
                row_cost for layout in prepared for wisdom, _, row_cost, _, _, _ in layout if not wisdom))))
        period_cases.append(days)
    return cases, cycle_models, period_cases
