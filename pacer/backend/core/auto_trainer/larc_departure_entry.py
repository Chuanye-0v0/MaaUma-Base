"""Install entry policies, quote adaptation baskets and choose entry investments."""
from __future__ import annotations


def quote_late_baskets(hooks, owned, source):
    """Finite conditional c60 quotes from existing rules, never a live shop receipt."""
    from core.auto_trainer.larc_adaptation import selected_upgrade_cost

    slots = [i for i in (0, 1, 2, 3, 4, 6, 7) if owned[i] in (1, 2)]
    plans = []
    for size in (1, 2):
        for chosen in hooks.combinations(slots, size):
            if sum(i < 5 for i in chosen) > 1:
                continue
            levels = list(owned)
            buys = []
            for i in chosen:
                after = levels[:]
                after[i] = 3
                cost = selected_upgrade_cost(levels, after)
                if type(cost) is not int or cost <= 0:
                    raise ValueError("late_existing_rule_price_unavailable")
                buys.append({"slot": i, "from_level": levels[i], "to_level": 3, "cost": cost})
                levels = after
            total = sum(b["cost"] for b in buys)
            if selected_upgrade_cost(owned, levels) != total:
                raise ValueError("late_existing_rule_price_sum_mismatch")
            plans.append(
                {
                    "plan_id": "+".join(str(i) + ":3" for i in chosen),
                    "targets": levels,
                    "cost": total,
                    "atomic_buys": buys,
                    "legal": True,
                    "price_basis": "existing_rule_reference",
                }
            )
    plans.append(
        {
            "plan_id": "hold",
            "targets": list(owned),
            "cost": 0,
            "atomic_buys": [],
            "legal": True,
            "price_basis": "existing_rule_reference",
        }
    )
    assert len(plans) <= 29
    return {
        "schema_version": "larc.entry_investment_policy.v1",
        "calendar": 60,
        "selection_mode": "joint_basket_action",
        "source": source,
        "basis": "finite_rule_quotes_for_simulated_entry_menu_not_actual_future_purchase",
        "entry_unlocked_levels": list(owned),
        "alternatives": plans,
        "price_rule": "existing_selected_upgrade_cost",
        "no_hypothetical_paid_or_locked_upgrade": True,
        "actual_purchase_execution_changed": False,
        "forecast_only": True,
    }


def install_entry_policy(hooks, self, policy):
    late = isinstance(policy, dict) and policy.get("calendar") == 60 and policy.get("selection_mode") == "joint_basket_action"
    entry = 60 if late else 36
    if (
        not isinstance(policy, dict)
        or policy.get("schema_version") != "larc.entry_investment_policy.v1"
        or policy.get("calendar") != entry
        or entry not in self.days
        or self.days[0] >= entry
        or not hooks._source_binding(policy.get("source"), self.r)
        or not policy.get("basis")
    ):
        raise ValueError("entry_policy_source_or_scope_invalid")
    if late and not callable(self.reserve_policy):
        raise ValueError("late_entry_requires_pure_reserve_callback")
    unlocked = policy.get("entry_unlocked_levels")
    if not self.valid_levels(unlocked) or any(
        b < a or (b != a and not (a == 0 and b == 1)) for a, b in zip(self.owned, unlocked)
    ):
        raise ValueError("entry_unlock_must_be_declared_monotone0to1_only")
    if late and tuple(unlocked) != self.owned:
        raise ValueError("late_numeric_owned_must_not_assume_conditional_slot8_unlock")
    if tuple(unlocked) != self.owned and not policy.get("unlock_basis"):
        raise ValueError("entry_unlock_basis_required_not_current_owned_fact")
    plans = policy.get("alternatives")
    if not isinstance(plans, list) or not plans:
        raise ValueError("entry_ordered_policy_alternatives_required")
    seen = set()
    targets_needed = set()
    for p in plans:
        target = p.get("targets")
        cost = p.get("cost")
        buys = p.get("atomic_buys")
        if (
            not isinstance(p.get("plan_id"), str)
            or p["plan_id"] in seen
            or not self.valid_levels(target)
            or any(b < a for a, b in zip(unlocked, target))
            or not hooks.num(cost)
            or cost < 0
            or p.get("legal") is not True
            or p.get("price_basis") not in ("existing_rule_reference", "accepted_conditional_entry_quote")
            or not isinstance(buys, list)
        ):
            raise ValueError("entry_plan_levels_cost_legality_or_identity_invalid")
        changed = {i for i, (a, b) in enumerate(zip(unlocked, target)) if b != a}
        if late and (len(changed) > 2 or sum(i < 5 for i in changed) > 1 or any(target[i] != 3 for i in changed)):
            raise ValueError("late_basket_two_slots_one_facility_to3_only")
        paid = set()
        total = 0.0
        for buy in buys:
            slot = buy.get("slot")
            if (
                type(slot) is not int
                or not 0 <= slot < 8
                or slot in paid
                or buy.get("from_level") != unlocked[slot]
                or unlocked[slot] < 1
                or buy.get("to_level") != target[slot]
                or target[slot] <= unlocked[slot]
                or not hooks.num(buy.get("cost"))
                or buy["cost"] <= 0
            ):
                raise ValueError("entry_atomic_quote_unknown_locked_or_duplicate")
            paid.add(slot)
            total += buy["cost"]
        if changed != paid or abs(total - cost) > 1e-8:
            raise ValueError("entry_atomic_quote_sum_or_changed_levels_mismatch")
        seen.add(p["plan_id"])
        targets_needed.add(tuple(target))
    last = plans[-1]
    if last["cost"] != 0 or tuple(last["targets"]) != tuple(unlocked) or last["atomic_buys"]:
        raise ValueError("entry_policy_requires_last_zero_cost_hold")
    base = self.menus["overseas"]
    byid = {m.source_id: m for m in base}
    if len(byid) != len(base):
        raise ValueError("entry_base_joint_menu_source_id_ambiguous")
    variants = self.r.get("menus_by_owned")
    if not isinstance(variants, list):
        raise ValueError("entry_complete_menus_by_owned_required")
    for variant in variants:
        owned = variant.get("owned_levels")
        if not self.valid_levels(owned) or tuple(owned) in self.owned_menus:
            raise ValueError("entry_menu_owned_key_invalid_or_duplicate")
        rows = variant.get("overseas")
        if not isinstance(rows, list) or len(rows) != len(base):
            raise ValueError("entry_owned_menu_count_mismatch")
        parsed = {}
        for row in rows:
            sid = row.get("source_id")
            original = byid.get(sid)
            source = row.get("source") or {}
            if (
                original is None
                or sid in parsed
                or not hooks._source_binding(source, self.r, past=True)
                or source.get("turn_index") != original.source_turn
                or row.get("source_calendar") != original.source_calendar
                or any((a.get("source") or {}).get("turn_index") != original.source_turn for a in row.get("actions", []))
            ):
                raise ValueError("entry_owned_menu_not_same_strict_past_source")
            effects = tuple(hooks._parse_effect(a, self.r, past=True) for a in row.get("actions", []))
            if (
                len(effects) != 5
                or {e.action.training_type for e in effects} != set(range(5))
                or any(e.action.kind != "train" for e in effects)
            ):
                raise ValueError("entry_owned_menu_joint_five_required")
            old = {e.action.training_type: e for e in original.effects}
            for e in effects:
                prior = old[e.action.training_type].action
                if (
                    e.action.p_percent != prior.p_percent
                    or e.action.anchor_hp != prior.anchor_hp
                    or e.action.public_training_level != prior.public_training_level
                ):
                    raise ValueError("entry_projection_changed_past_risk_anchor")
            parsed[sid] = hooks.Menu(sid, original.source_turn, original.source_calendar, effects)
        owned_key = tuple(owned)
        menu_tuple = tuple(parsed[m.source_id] for m in base)
        self.owned_menus[owned_key] = menu_tuple
        for m in menu_tuple:
            self._owned_menu_index[(owned_key, m.source_id)] = m
    if not targets_needed <= set(self.owned_menus):
        raise ValueError("entry_paid_or_hold_owned_menu_missing")
    self.entry_policy = policy
    self.late_joint = late
    self.first_entry_adaptive = entry == 36 and policy.get("selection_mode") == "adaptive_menu_remaining_h"
    if late and any(
        e.action.kind == "ss" and e.action.allowed and e.action.p_percent != 0
        for e in (*self.root, *((self.held,) if self.held else ()), *((self.generated,) if self.generated else ()))
    ):
        raise ValueError("late_joint_SS_win_counter_requires_known_all5_success")
    wins = self.r["state"].get("ss_wins") if late else None
    if wins is not None and (type(wins) is not int or wins < 0):
        raise ValueError("known_SS_wins_must_be_nonnegative_integer")
    self.initial = hooks.replace(self.initial, owned_levels=self.owned, ss_wins=wins)


def first_entry_quotes(hooks, self, node, index):
    plans = self.entry_policy["alternatives"]
    payable = tuple(i for i, p in enumerate(plans) if p["cost"] <= node.cash)
    physical = hooks.replace(node.physical, pt=0.0)
    key = (physical, node.owned_levels, node.mei_index, index, payable)
    if key in self.entry_choices:
        self.first_entry_stats["cache_hits"] += 1
        return self.entry_choices[key]
    self.first_entry_stats["calls"] += 1
    quote_node = hooks.replace(node, physical=physical)
    proposals = {menu.source_id: [] for menu in self.menus["overseas"]}
    diagnostics = []
    for i, plan in enumerate(plans):
        cost = plan["cost"]
        row = {"plan_id": plan["plan_id"], "cost": cost}
        diagnostics.append(row)
        if i not in payable:
            row["status"] = "unaffordable_before_first_course"
            continue
        paid = self.entry_paid_node(quote_node, plan)
        menus = self.owned_menus[paid.owned_levels]
        courses = [self.available(paid, index, menu) for menu in menus]
        missing = [menu.source_id for menu, choices in zip(menus, courses) if not choices]
        if missing:
            row["unpriced_past_sources"] = missing
            skipped = self.first_entry_stats["unpriced_baskets"]
            skipped[plan["plan_id"]] = skipped.get(plan["plan_id"], 0) + len(missing)
        row.update(
            status="priced" if len(missing) < len(menus) else "no_priceable_current_course",
            menus_priced=len(menus) - len(missing),
        )
        self.first_entry_stats["Q_pairs"] += sum(map(len, courses))
        for menu, choices in zip(menus, courses):
            if choices:
                winner = max(
                    ((self.entry_action_value(paid, index, e), e.action.action_id, e) for e in choices),
                    key=lambda item: item[:2],
                )
                score, aid, effect = winner
                proposals[menu.source_id].append((score, -cost, aid, plan, effect))
    if any(not choices for choices in proposals.values()):
        raise ValueError("first_entry_past_menu_has_no_payable_basket_and_course")
    best = {source_id: max(choices, key=lambda item: item[:3]) for source_id, choices in proposals.items()}
    self.entry_choices[key] = best
    if len(self.first_entry_examples) < 8:
        pt_value = self.valuation.pt_factor * node.physical.pt
        self.first_entry_examples.append(
            {
                "HP_points": node.physical.hp,
                "cash_before": node.cash,
                "selected_by_menu": [
                    {
                        "source_id": source_id,
                        "plan_id": plan["plan_id"],
                        "action_id": aid,
                        "cash_after_payment": node.cash - plan["cost"],
                        "score": score + pt_value,
                    }
                    for source_id, (score, _, aid, plan, _) in best.items()
                ],
                "baskets": diagnostics,
            }
        )
    return best


def representative_after_entry(self, paid, e, index, source_id):
    branches = self.transitions(paid, e, index)
    node = branches[0][1]
    previous = self.days[index]
    route = []
    order = [m.source_id for m in self.menus["overseas"]]
    start = order.index(source_id)
    for k in range(index + 1, len(self.days)):
        day = self.days[k]
        node = self.scheduled(node, previous, day - 1)
        menu = self.menus_for(k, node)[(start + k - index) % len(order)]
        action = self.choose(node, k, menu)
        outcomes = self.transitions(node, action, k)
        u = (0.125 + k * 0.38196601125) % 1.0
        cumulative = 0.0
        chosen = outcomes[-1]
        for branch in outcomes:
            cumulative += branch[0]
            if u < cumulative:
                chosen = branch
                break
        before = node
        node = chosen[1]
        route.append(self.step_readout(before, node, action, day, chosen[2], menu.source_id))
        previous = day
    share = sum(s["kind"] == "train" for s in route) / len(route) if route else 0.0
    return share, route


def choose_entry(hooks, self, node, index, source_id):
    if not self.pending_late_entry(node, index):
        raise ValueError("joint_entry_only_once_at60_before_first_main")
    key = (node, index, source_id)
    if key in self.entry_choices:
        self.entry_joint_stats["cache_hits"] += 1
        return self.entry_choices[key]
    self.entry_joint_stats["calls"] += 1
    proposals = []
    for plan in self.entry_policy["alternatives"]:
        cost = plan["cost"]
        if cost > node.cash:
            continue
        owned = tuple(plan["targets"])
        paid = hooks.Node(
            node.physical, node.cash - cost, node.ready_lower, node.held_offer_left,
            node.mei_index, node.deferred, owned, True, plan["plan_id"], cost, node.cash, node.ss_wins,
        )
        menu = self._owned_menu_index.get((owned, source_id)) or next(
            m for m in self.owned_menus[owned] if m.source_id == source_id
        )
        changed = [i for i in range(5) if owned[i] > node.owned_levels[i]]
        if not changed:
            effects = self.available(paid, index, menu)
        elif len(changed) == 1:
            target_slot = changed[0]
            limit = self.valuation.failure_limit
            hp = paid.physical.hp
            effects = []
            for e in menu.effects:
                a = e.action
                if (3, 1, 2, 0, 4)[a.training_type] != target_slot or not a.allowed or e.cost:
                    continue
                p = hooks.K.future_risk(a, hp)
                if p is not None and p <= limit:
                    effects.append(self._with_future_risk(e, p))
        else:
            effects = ()
        for effect in effects:
            self.entry_joint_stats["Q_pairs"] += 1
            q = self.entry_action_value(paid, index, effect)
            proposals.append((q, cost, effect.action.action_id, plan, paid, effect))
    proposals.sort(key=lambda p: p[2], reverse=True)
    proposals.sort(key=lambda p: (-p[0], p[1]))
    financial = []
    for q, cost, aid, plan, paid, effect in proposals:
        if cost == 0:
            share = None
            count_info = None
            quote = {"status": "empty_basket_no_financial_gate", "required_post_basket_reserve": None}
            reserve = None
            funded = True
        else:
            share, count_info = self.finance_training_share(paid, effect, index)
            context = {
                "levels_after": list(paid.owned_levels),
                "cash_before": node.cash,
                "basket_cost": cost,
                "current_conditional_income": effect.income,
                "p_percent": effect.action.p_percent,
                "future_training_share": share,
                "ss_wins": node.ss_wins,
            }
            self.entry_joint_stats["finance_checks"] += 1
            try:
                quote = self.reserve_policy(context)
            except Exception as exc:
                quote = {"status": "unavailable", "required_post_basket_reserve": None, "error_type": type(exc).__name__}
            reserve = quote.get("required_post_basket_reserve") if isinstance(quote, dict) else None
            funded = hooks.num(reserve) and paid.cash >= reserve
        row = {
            "plan_id": plan["plan_id"],
            "action_id": aid,
            "Q": q,
            "entry_score_mode": "one_course_plus_remaining_R4_H_absolute",
            "basket_cost": cost,
            "cash_before": node.cash,
            "cash_after_payment": paid.cash,
            "future_training_share": share,
            "H_training_expectation": count_info,
            "current_income_conditional_not_payable_cash": effect.income,
            "SS_wins_known_or_planned": node.ss_wins,
            "finance": quote,
            "allowed_by_reserve_gate": funded,
            "empty_basket_bypass": cost == 0,
        }
        financial.append(row)
        if funded:
            result = {
                "score": q,
                "paid_node": paid,
                "effect": effect,
                "plan": plan,
                "finance_row": row,
                "finance_H_training_expectation": count_info,
                "financial_rows_checked": financial,
            }
            self.entry_choices[key] = result
            self.entry_finance_by_paid[(paid, index, source_id, aid)] = row
            if len(self.entry_joint_examples) < 8:
                self.entry_joint_examples.append({"source_id": source_id, **row})
            return result
    raise ValueError("joint_entry_no_cash_and_reserve_supported_plan")


def host_reserve_for_entry(hooks, context):
    """The existing production263 reserve; never credits unverified 59/64 cash."""
    from core.auto_trainer.larc_adaptation_schedule import future_reserve

    owned = context["levels_after"]
    legacy = future_reserve(
        owned,
        60,
        "ordinary",
        context["future_training_share"],
        include_today_income=False,
        end_day=66,
        respect_observed_locks=True,
    )
    report = hooks.K.reserve_for_action(
        60,
        owned,
        context.get("current_conditional_income"),
        context.get("p_percent"),
        context["future_training_share"],
        branch="ordinary",
        end_day=66,
        respect_observed_locks=True,
        fixed_race_incomes=None,
        cash_before=context["cash_before"],
        basket_cost=context["basket_cost"],
        existing_legacy_reserve=legacy,
    )
    report.update(
        purchase_authorized=False,
        basis="retained263_production_reserve_no_unverified_fixed_race_credit",
        future_cash_not_current_wallet=True,
        conditional_slot8_unlock_assumed=False,
        ss_wins_known_or_planned=context.get("ss_wins"),
    )
    return report


def _first_entry_policy(hooks, state, owned, source, *, compare_menus=False, goal=None):
    """Quote the existing Pt and deck-dominant facility prices at entry."""
    from core.auto_trainer.larc_adaptation import TRAINING_UPGRADES, selected_upgrade_cost
    from core.auto_trainer.larc_adaptation_schedule import UNLOCK_DAYS
    from core.auto_trainer.larc_adaptation_strategy import deck_training_coverage

    coverage = deck_training_coverage(state)
    if coverage.get("complete") is not True:
        raise ValueError("first_entry_deck_coverage_unknown_hold_owned_scenario")
    counts = coverage["counts"]
    top = max(counts.values())
    kinds = [k for k in hooks.TABS if counts[k] == top]
    allow_tie = hooks.params_for_goal(goal).first_entry_allow_tied_dominant_deck
    if top <= 0 or (len(kinds) != 1 and not allow_tie):
        raise ValueError("first_entry_deck_dominant_type_tie_original_priority_unknown")
    unlocked = list(owned)
    for index, due in UNLOCK_DAYS.items():
        if due == 36 and unlocked[index] == 0:
            unlocked[index] = 1
    selected_kinds = kinds if (allow_tie and compare_menus) else [kinds[0]]
    for k in selected_kinds:
        if unlocked[TRAINING_UPGRADES[k][1]] < 1 or unlocked[5] < 1:
            raise ValueError("first_entry_facility_or_Pt_unlock_uncovered")
    plans = []
    alternatives = [("pt3_plus_" + k + "3", (5, TRAINING_UPGRADES[k][1])) for k in selected_kinds]
    alternatives.append(("pt3", (5,)))
    if compare_menus:
        alternatives.extend((k + "3", (TRAINING_UPGRADES[k][1],)) for k in selected_kinds)
    for label, slots in (*alternatives, ("hold", ())):
        target = list(unlocked)
        buys = []
        for index in dict.fromkeys(slots):
            if target[index] == 3:
                continue
            before = list(target)
            target[index] = 3
            amount = selected_upgrade_cost(before, target)
            if type(amount) is not int or amount <= 0:
                raise ValueError("first_entry_existing_rule_quote_unavailable")
            buys.append({"slot": index, "from_level": before[index], "to_level": 3, "cost": amount})
        plans.append(
            {
                "plan_id": label,
                "targets": target,
                "cost": sum(b["cost"] for b in buys),
                "atomic_buys": buys,
                "legal": True,
                "price_basis": "existing_rule_reference",
            }
        )
    return {
        "schema_version": "larc.entry_investment_policy.v1",
        "calendar": 36,
        "source": source,
        "entry_unlocked_levels": unlocked,
        "unlock_basis": "existing_host_UNLOCK_DAYS_conditional0to1_not_current_paid_levels",
        "alternatives": plans,
        "deck_coverage": coverage,
        **({"selection_mode": "adaptive_menu_remaining_h"} if compare_menus else {}),
        "basis": (
            "strict_past_menu_conditional_basket_plus_remaining_H_actual_owner_reobserves"
            if compare_menus
            else "conditional_Pt3_then_confirmed_deck_dominant_facility3_priority_actual_owner_reobserves"
        ),
        "forecast_only": True,
        "actual_purchase_execution_changed": False,
    }


def augment_finance(hooks, base, state):
    if base["calendar_ordinal"] < 56:
        return base, None
    request = hooks.deepcopy(base)
    context = state.scenario_state or {}
    wins = context.get("larc_ss_wins") or {}
    if (
        wins.get("status") == "accepted"
        and wins.get("run_session_id") == base["run_session_id"]
        and type(wins.get("through_turn")) is int
        and wins["through_turn"] <= state.turn
        and type(wins.get("value")) is int
        and wins["value"] >= 0
    ):
        request["state"]["ss_wins"] = wins["value"]
    owned = base["state"]["owned_levels"]
    policy = hooks.quote_late_baskets(owned, {"run_session_id": base["run_session_id"], "turn_index": state.turn})
    policy["basis"] = "conditional_calendar60_existing_formal_rule_quotes_actual_purchase_owner_reobserves"
    request["entry_investment_policy"] = policy
    domestic, camp = hooks._past_records(state, base["run_session_id"])
    growth = context["larc_growth_observation"]
    request["menus_by_owned"] = [
        {
            "owned_levels": list(levels),
            "overseas": hooks._menus(
                camp or domestic,
                state,
                list(levels),
                growth["expectation"],
                60,
                base["state"]["capacity_points"],
            )[0],
        }
        for levels in sorted({tuple(p["targets"]) for p in policy["alternatives"]})
    ]
    request["late_finance_rule_basis"] = "existing_production263_host_reserve; future_estimates_not_current_payment"
    return request, hooks.host_reserve_for_entry
