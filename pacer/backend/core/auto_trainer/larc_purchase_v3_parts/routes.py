"""Evaluate same-day upgrades, full-career routes, and deadline shortfalls."""


def _same_day_upgrades(hooks, owned, cash, day, *, multiple=False):
    """Zero-main upgrades affordable from cash already held on this date.

    Eight fixed slots give at most256 subsets. No income is added while
    expanding this monotone closure; each slot can change toLv3 only once.
    The caller applies its one training opportunity/income after purchases.
    """
    from core.auto_trainer.larc_strategy_rules import banned_on_day, first_arc_basket_allowed
    candidates=[]
    for slot in range(8):
        price=hooks._cost(slot,owned[slot])
        if price is not None and price<=cash and(slot in(5,7)or hooks.is_overseas(day)) and not banned_on_day(slot, day):
            candidates.append((slot,price))
    if not multiple:
        options = [((),0)]+[((slot,),price)for slot,price in candidates]
    else:
        options=[((),0)]
        for slot,price in candidates:
            options += [(slots+(slot,),cost+price)for slots,cost in options if cost+price<=cash]
    if 36 <= day <= 41:
        filtered = [((), 0)]
        for slots, cost in options[1:]:
            after = list(owned)
            for s in slots:
                after[s] = 3
            if first_arc_basket_allowed(after, owned, cash, cost, day):
                filtered.append((slots, cost))
        return filtered
    return options


def _imminent_training_income_credit(candidate, income):
    """Original production fact gate, separately adaptable in a model process.

    A model frontend may wrap this pure boundary only after validating its
    own bound public success preview. It must retain simulation provenance;
    no simulator label is accepted as a real-game observation here.
    This credit funds the next preparation, never today's purchase price.
    """
    if candidate is None or getattr(candidate, 'failure_rate', None) != 0:
        return 0
    from core.auto_trainer.larc_adaptation_strategy import training_income
    amount, basis = training_income(candidate)
    if basis == 'observed_training_preview':
        return income
    if basis == 'participant_headcount_floor' and type(amount) is int and amount > 0:
        return min(income, amount)
    return 0


def _route(hooks, now, points, original, days, utility, *, initial, initial_cost, current_income, share, branch, phases,
           allow_language_deferral=False, balance_resources=False, focused_first_cycle=False,
           same_day_purchases=False, allow_power_deferral=False, keep_first_arc_cash_route=False):
    owned = tuple(initial)
    actions = ([{'ordinal': now, 'phases': list(phases), 'cost': initial_cost,
                 'points_before': points, 'points_after': points - initial_cost}] if phases else [])
    # cash is never negative. Unfunded obligations stay unpaid, not invented.
    friendship_deadline = not balance_resources or 36 <= now <= 43
    deadline_gap = (None if now < 43 or not friendship_deadline else
                    (hooks._cost(7, owned[7]) or (500 if owned[7] == 0 else 0)))
    states = [(points - initial_cost + current_income, owned, 0., 0., actions, deadline_gap)]
    halted = []
    indices = {day: i for i, day in enumerate(days)}
    option_count=option_max=expanded_states=pruned_owned=pruned_beam=0

    @hooks.lru_cache(maxsize=4096)
    def _min_cash_to_survive(ow_t, cur_day, end_day):
        bal = 0.0
        worst = 0.0
        ow = list(ow_t)
        for d in range(cur_day + 1, end_day + 1):
            for slot, unlock in hooks.UNLOCK_DAYS.items():
                if ow[slot] == 0 and now < unlock <= d:
                    ow[slot] = 1
            due = [
                slot for slot, lv in enumerate(ow)
                if slot != 9 and lv == 1
                and hooks.mandatory_due(slot, now, defer_niel_power=allow_power_deferral) <= d
            ]
            if allow_language_deferral and now <= 42 and d < 64:
                due = [slot for slot in due if slot != 4]
            for slot in due:
                bal -= hooks.LEVEL_TWO_COSTS[slot]
                ow[slot] = 2
            if bal < worst:
                worst = bal
            if d in indices:
                bal += hooks._route_income_at(d, branch, share)
            elif d in hooks._ROUTE_FORCED_RACE_AP:
                bal += hooks._ROUTE_FORCED_RACE_AP[d]
        return -worst

    for day in range(now + 1, 67):
        updated = []
        for cash, owned, value, gap, actions, deadline_gap in states:
            owned = list(owned)
            for slot, unlock in hooks.UNLOCK_DAYS.items():
                if owned[slot] == 0 and now < unlock <= day:
                    owned[slot] = 1
            due = [slot for slot, level in enumerate(owned) if slot != 9 and level == 1
                   and hooks.mandatory_due(slot, now, defer_niel_power=allow_power_deferral) <= day]
            # Language may wait for the two permanent upgrades only on the
            # first expedition. It becomes ordinary preparation afterwards.
            if allow_language_deferral and now <= 42 and day < 64:
                due = [slot for slot in due if slot != 4]
            shortage = max(0., sum(hooks.LEVEL_TWO_COSTS[slot] for slot in due) - cash)
            for slot in due:
                price = hooks.LEVEL_TWO_COSTS[slot]
                if cash >= price:
                    cash -= price
                    owned[slot] = 2
            gap = max(gap, shortage)
            if shortage > 0:
                halted.append(((cash, tuple(owned), value, gap, actions, deadline_gap),
                    {'ordinal': day, 'unpaid_slots': [slot for slot in due if owned[slot] == 1],
                     'shortfall': round(shortage, 3)}))
                continue
            if day not in indices:
                extra = hooks._ROUTE_FORCED_RACE_AP.get(day, 0.0)
                updated.append((cash + extra, tuple(owned), value, gap, actions, deadline_gap))
                continue
            options = hooks._same_day_upgrades(owned,cash,day,multiple=same_day_purchases)
            if same_day_purchases:
                option_count+=len(options);option_max=max(option_max,len(options));expanded_states+=1
            for slots, price in options:
                target = list(owned)
                log = actions
                balance = cash
                for slot in slots:
                    atomic_price = hooks._cost(slot,target[slot])
                    target[slot] = 3
                    log = log + [{'ordinal': day, 'phases': [hooks.PHASES[slot]], 'cost': atomic_price,
                                  'points_before': round(balance, 3), 'points_after': round(balance - atomic_price, 3)}]
                    balance -= atomic_price
                amount = utility(indices[day], tuple(target)) * share
                goal_gap = ((hooks._cost(7, target[7]) or (500 if target[7] == 0 else 0))
                            if day == 43 and friendship_deadline else deadline_gap)
                updated.append((cash - price + hooks._route_income_at(day, branch, share), tuple(target), value + amount, gap, log, goal_gap))
        # Merge states with the same owned levels, keeping solvent/value tradeoffs.
        if not updated:
            states = []
            break
        if friendship_deadline and not focused_first_cycle and day >= 43 and any(row[5] == 0 for row in updated):
            updated = [row for row in updated if row[5] == 0]
        def _beam_sort_key(row):
            c, ow = row[0], row[1]
            s_full = 1 if c + 1e-9 >= _min_cash_to_survive(ow, day, 66) else 0
            s_arc1 = (1 if c + 1e-9 >= _min_cash_to_survive(ow, day, 42) else 0) if day < 42 else s_full
            return (s_full, s_arc1, row[2] - row[3] * .35)
        updated.sort(key=_beam_sort_key, reverse=True)
        selected = [];counts = {}
        for position,row in enumerate(updated):
            key = row[1]
            if counts.get(key, 0) >= 2:
                if same_day_purchases:pruned_owned+=1
                continue
            counts[key] = counts.get(key, 0) + 1
            selected.append(row)
            if len(selected) >= hooks.BEAM:
                if same_day_purchases:pruned_beam+=len(updated)-position-1
                break
        if keep_first_arc_cash_route and day < 42:
            # Keep a cash-heavy route until first Arc preparation is paid.
            cash_route = max(updated, key=lambda row: row[0])
            if cash_route not in selected:
                if len(selected) < hooks.BEAM and counts.get(cash_route[1], 0) < 2:
                    selected.append(cash_route)
                else:
                    replace_at = next((i for i in range(len(selected) - 1, -1, -1)
                                       if selected[i][1] == cash_route[1]), len(selected) - 1)
                    selected[replace_at] = cash_route
        states = selected
    finished = [(row, None) for row in states] + halted
    best, stopped = max(finished, key=lambda pair: pair[0][2] - pair[0][3] * .35)
    result = {'actions': best[4], 'future_value': round(best[2], 4), 'unfunded_estimate': round(best[3], 3),
            'friendship_goal_shortfall': best[5] or 0, 'points_at_end_estimate': round(best[0], 3),
            'final_levels': list(best[1]), 'income_branch': branch, 'forecast_only': True,
            'current_income': current_income, 'conditional_on_continuing': True,
            **({'friendship_deadline_active': friendship_deadline} if balance_resources else {}),
            'continuation_feasible': stopped is None, 'halted_at': stopped}
    if focused_first_cycle:
        friend_day = next((a['ordinal'] for a in best[4] if 'willpower_three' in a['phases']), None)
        result.update(friendship_deadline_mode='soft_timing_comparison',
            friendship_purchase_ordinal=friend_day,
            friendship_already_owned=original[7] == 3,
            friendship_met_reference_day=original[7] == 3 or friend_day is not None and friend_day <= 43,
            friendship_unacquired_at_route_end=best[1][7] < 3,
            permanent_goal_timing_is_conditional=True)
    if same_day_purchases:
        result['future_purchase_action_space']={
            'mode':'same_date_affordable_monotone_subset_closure','optional_slot_limit':8,
            'max_subset_count_per_state':256,'maximum_observed_options':option_max,
            'enumerated_options':option_count,'expanded_date_states':expanded_states,
            'global_beam_limit':hooks.BEAM,'per_owned_state_limit':2,
            'same_day_options_prepruned':False,'same_rule_for_wait_and_after_purchase':True,
            'pruned_same_owned_states':pruned_owned,'pruned_at_global_beam':pruned_beam,
            'purchases_use_main_actions':False,'training_utility_once_per_free_date':True,
            'income_once_after_that_dates_purchases':True,'future_income_pays_same_date_purchase':False}
    return result


def _routes(hooks, now, points, levels, days, utility, *, initial, initial_cost, current_income,
            failure, share, phases, allow_language_deferral=False, balance_resources=False,
            focused_first_cycle=False,same_day_purchases=False,allow_power_deferral=False):
    probability = max(0., min(1., (failure or 0) / 100.))
    routes = []
    for branch in ('conservative', 'ordinary'):
        for success, chance in ((True, 1 - probability), (False, probability)):
            if chance <= 0:
                continue
            row = hooks._route(now, points, levels, days, utility, initial=initial, initial_cost=initial_cost,
                         current_income=current_income if success else 0, share=share, branch=branch, phases=phases,
                         allow_language_deferral=allow_language_deferral, balance_resources=balance_resources,
                         focused_first_cycle=focused_first_cycle,same_day_purchases=same_day_purchases,
                         allow_power_deferral=allow_power_deferral)
            row.update(current_training_success=success, weight=.5 * chance)
            routes.append(row)
    return routes


def _value(routes):
    return sum(row['weight'] * (row['future_value'] - row['unfunded_estimate'] * .35) for row in routes)


def _representative(routes):
    return next((row for row in routes if row['income_branch'] == 'ordinary'
                 and row['current_training_success']), routes[-1])


def _route_deadline_shortfalls(routes, *, friendship_due):
    totals = {}
    friendship = 0.
    known_friendship = friendship_due
    for route in routes:
        halted = route.get('halted_at')
        if halted:
            key = (halted['ordinal'], 'mandatory')
            totals[key] = totals.get(key, 0.) + route['weight'] * halted['shortfall']
            known_friendship = False
        elif route.get('continuation_feasible') is not True:
            return None, None
        gap = route.get('friendship_goal_shortfall')
        if gap is None:
            known_friendship = False
        elif known_friendship:
            friendship += route['weight'] * gap
    return totals, friendship if known_friendship else None


def _route_deadline_benefit(hooks, waiting, after, *, friendship_due):
    before, before_friendship = waiting
    after, after_friendship = hooks._route_deadline_shortfalls(after, friendship_due=friendship_due)
    if before_friendship is not None and after_friendship is not None:
        before = {**before, (43, 'friendship'): before_friendship}
        after[(43, 'friendship')] = after_friendship
    return hooks._improves_purchase_deadline(before, after)
