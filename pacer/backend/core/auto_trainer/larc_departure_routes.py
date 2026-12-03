"""Roll out competing departure routes and assemble their ranking evidence."""
from __future__ import annotations


def rollout(self, node, path, stratum):
    route = []
    penalty = 0.0
    previous = self.days[0]
    for index in range(1, len(self.days)):
        day = self.days[index]
        node = self.scheduled(node, previous, day - 1)
        if day == self.entry_band_calendar:
            penalty -= self.entry_band_adjustment(node)
        node = self.prepare_entry(node, index)
        menus = self.menus_for(index, node)
        menu = menus[(path + index - 1) % len(menus)]
        if self.pending_first_entry(node, index):
            _, _, _, plan, e = self.first_entry_quotes(node, index)[menu.source_id]
            node = self.entry_paid_node(node, plan)
        elif self.pending_late_entry(node, index):
            decision = self.choose_entry(node, index, menu.source_id)
            node = decision["paid_node"]
            e = decision["effect"]
        else:
            e = self.choose(node, index, menu)
        branches = self.transitions(node, e, index)
        u = ((stratum + 0.5) / 4.0 + index * 0.38196601125) % 1.0
        cumulative = 0.0
        chosen = branches[-1]
        for branch in branches:
            cumulative += branch[0]
            if u < cumulative:
                chosen = branch
                break
        before = node
        node = chosen[1]
        penalty += self.valuation.risk_aversion_per_percent * e.action.p_percent
        route.append(self.step_readout(before, node, e, day, chosen[2], menu.source_id))
        previous = day
    value, last = self.terminal_value(node, previous)
    return value - penalty, route, last


def residual(hooks, self, e):
    allowed = hooks.K.RESIDUAL_ALLOW | {"mood_recovery"}
    if (self.r.get("future_recovery") or {}).get("allow_rest_with_Mei") is True:
        allowed = allowed | {"mei_recovery_preference", "weak_training_two_step_adjustment"}
    values = dict(e.components)
    drop = {}
    generated_modeled = self.generated is not None and self.initial.ready_lower < 5 and self.initial.ready_lower + e.newly_full >= 5
    if generated_modeled:
        fraction = min(e.newly_full, 5 - self.initial.ready_lower) / max(1, e.newly_full)
        requested = dict(e.proxy_fractions)
        requested.setdefault("newly_full", fraction)
        requested.setdefault("ss_preparation", 1.0)
        drop = {key: values.get(key, 0.0) * frac for key, frac in requested.items()}
    return e.action.residual + sum(v for k, v in values.items() if k in allowed) - sum(drop.values()), drop, generated_modeled


def step_readout(self, before, after, e, day, ok, menu):
    result = {
        "calendar": day,
        "action_id": e.action.action_id,
        "kind": e.action.kind,
        "menu": menu,
        "success_scenario": ok,
        "HP_before": before.physical.hp,
        "HP_after": after.physical.hp,
        "capacity_after": after.physical.cap,
        "cash_before": before.cash,
        "current_cost": e.cost,
        "conditional_income": e.income,
        "cash_after": after.cash,
        "ready_before": before.ready_lower,
        "ready_after": after.ready_lower,
        "held_offer_left": after.held_offer_left,
        "ss_consumed": e.action.kind == "ss",
        "current_SS_token_consumed": e.action.kind == "ss" and before.held_offer_left,
        "current_SS_token_id": self.ss.get("token_id") if e.action.kind == "ss" and before.held_offer_left else None,
        "past_prior_qualified_SS_consumed": e.action.kind == "ss" and not before.held_offer_left,
        "Mei_stage": e.mei_stage,
        "Mei_index_after": after.mei_index,
        "deferred_after": after.deferred,
        "risk_percent": e.action.p_percent,
    }
    if self.entry_policy is not None:
        result.update(owned_levels_after=after.owned_levels, entry_policy_applied=after.entry_applied)
        if day == self.entry_policy["calendar"] and before.entry_applied:
            result["entry_forecast_purchase_before_main"] = {
                "plan_id": before.entry_plan_id,
                "cost": before.entry_cost,
                "cash_before_payment": before.entry_cash_before,
                "cash_after_payment": before.entry_cash_before - before.entry_cost,
                "target_levels": before.owned_levels,
                "main_actions_consumed": 0,
                "purchase_verified": False,
            }
    if self.late_joint:
        result["ss_wins_known_or_planned_after"] = after.ss_wins
        if day == 60:
            finance = self.entry_finance_by_paid.get((before, self.days.index(day), menu, e.action.action_id))
            if finance is not None:
                result["entry_finance_forecast"] = finance
    return result


def _forced_ss_entry_hp_delta(hooks, self, e):
    if (
        self.generated is not None
        or self.limit != 0
        or len(self.days) < 3
        or self.days[0] != 34
        or self.days[1] != 35
        or self.days[1] not in self.debt_days
        or not hooks.CAL.is_overseas(self.days[2])
        or self.entry_band_calendar != 36
        or self.entry_energy_contract.get("active") is not True
        or e.action.kind != "train"
        or e.action.hp_delta >= 0
        or not (self.initial.ready_lower < 5 and self.initial.ready_lower + e.newly_full >= 5)
    ):
        return 0.0
    cap = max(1.0, float(self.initial.physical.cap))
    after_hp_pct = max(0.0, min(cap, float(self.initial.physical.hp) + float(e.action.hp_delta))) * 100.0 / cap
    band_low = float(self.entry_energy_contract.get("band_low", 88.0))
    if after_hp_pct >= band_low:
        return 0.0
    from core.auto_trainer.larc_strategy_rules import entry_band_adjustment_from_contract

    effective_entry_hp = min(100.0, after_hp_pct + 5.0)
    optimistic_entry_hp = min(100.0, after_hp_pct + 45.0)
    real_adj = entry_band_adjustment_from_contract(effective_entry_hp, self.entry_energy_contract)
    opt_adj = entry_band_adjustment_from_contract(optimistic_entry_hp, self.entry_energy_contract)
    if real_adj >= opt_adj:
        return 0.0
    return round((real_adj - opt_adj) * (1.0 - e.action.p_percent / 100.0), 4)


def rank(hooks, self):
    from core.auto_trainer.larc_strategy_extension import active_provider

    provider = active_provider()
    rows = []
    base_raw, base_last = self.terminal_value(self.after_main(self.initial, self.days[0]), self.days[0])
    base = (
        provider.planner_adjust_terminal_value(self, base_raw, base_last, base_last, hooks.K)
        if self._has_terminal_override
        else base_raw
    )
    paths = max(len(v) for v in self.menus.values())
    for e in self.available(self.initial, 0):
        mean = 0.0
        representative = None
        term = []
        for prob, nxt, ok in self.transitions(self.initial, e, 0):
            vals = []
            for path in range(paths):
                for stratum in range(4):
                    v, route, last = self.rollout(nxt, path, stratum)
                    if self._has_terminal_override:
                        v = provider.planner_adjust_terminal_value(self, v, last, base_last, hooks.K)
                    vals.append(v)
                    term.append((prob / (paths * 4), last))
                    if representative is None:
                        representative = {
                            "first": self.step_readout(self.initial, nxt, e, self.days[0], ok, "current_visible"),
                            "future": route,
                            "last_state": self.node_readout(last),
                        }
            mean += prob * sum(vals) / len(vals)
        residual, drop, generated = self.residual(e)
        conditional_residual = residual * (1 - e.action.p_percent / 100 if e.action.kind in ("train", "ss") else 1.0)
        forced_ss_entry_hp_delta = self._forced_ss_entry_hp_delta(e)
        score = (
            mean
            - base
            + conditional_residual
            - self.valuation.risk_aversion_per_percent * e.action.p_percent
            + forced_ss_entry_hp_delta
        )
        meanstate = {
            "stats_display": [sum(w * hooks.K.display(n.physical.raw[i]) for w, n in term) for i in range(5)],
            "Pt": sum(w * n.physical.pt for w, n in term),
            "HP": sum(w * n.physical.hp for w, n in term),
            "cash": sum(w * n.cash for w, n in term),
        }
        rows.append(
            {
                "action_id": e.action.action_id,
                "score": score,
                "original_baseline_score": e.action.baseline_score,
                "expected_window_utility_delta": mean - base,
                "current_residual_once": conditional_residual,
                "current_risk_aversion": -self.valuation.risk_aversion_per_percent * e.action.p_percent,
                **({"forced_ss_blocks_entry_recovery": forced_ss_entry_hp_delta} if forced_ss_entry_hp_delta != 0.0 else {}),
                "modeled_proxy_removed": drop,
                "generated_SS_reward_modeled_from_past_prior": generated,
                "mean_window_end": meanstate,
                "representative_not_forecast": representative,
            }
        )
    rows.sort(key=lambda r: (-r["score"], r["action_id"]))
    if not rows:
        raise ValueError("no_originally_eligible_priced_root_action")
    result = {
        "active": True,
        "schema_version": "larc.departure_route_result.v1",
        "feature": hooks.VERSION,
        "selected_action_id": rows[0]["action_id"],
        "first_action_only": True,
        "execution_authorized": False,
        "rankings": rows,
        "operations": self.ops,
        "cache_states": len(self.cache),
        "free_action_days": self.days,
        "equal_main_action_budget": len(self.days),
        "fixed_events_not_main_actions": True,
        "terminal_HP_covered": self.terminal_hp_covered,
        "terminal_HP_credit_zero_at_end65": self.stop >= 65,
        "terminal_Mei_completion_delta_contract": self.completion_bonus,
        "deadline_obligation": self.ss.get("deadline_obligation"),
        "new_global_full5_force_rule": False,
        "stock_contract": {
            "current_group_consumed_once": True,
            "generated_recharge_after_SS_modeled": False,
            "root_known_newly_full_qualification_only": True,
            "unpriced_new_full_does_not_become_fake_offer": True,
        },
        "future_policy": "263-style_online_two_step_over_strict_past_phase_menus_shared_quadrature",
        "future_layout_guaranteed": False,
        "next_turn_replan_required": True,
        "cash_policy": "current_cost_before_current_success_income; future_purchases_hold_input_owned_levels",
        "adaptation_points_not_converted_into_extra_attributes": True,
        "diagnostics": self.notes,
    }
    if self.entry_policy is not None:
        result["entry_investment_forecast"] = {
            "calendar": self.entry_policy["calendar"],
            "priority": [p["plan_id"] for p in self.entry_policy["alternatives"]],
            "basis": self.entry_policy["basis"],
            "cash_payment_before_first_overseas_main": True,
            "policy_chosen_by_caller": True,
            "real_purchase_execution_changed": False,
            "menus_by_owned_count": len(self.owned_menus),
        }
        result["cash_policy"] = "conditional_entry_debit_then_matching_owned_menus"
    if self.first_entry_adaptive:
        result["entry_investment_forecast"].update(
            selection_mode="adaptive_menu_remaining_h",
            comparison_basis="mean_of_each_current_menu_best_payable_basket_and_coupled_course_plus_remaining_H",
            same_past_menus_for_each_basket=True,
            first_arc_reserve_gate_added=False,
            statistics=dict(self.first_entry_stats),
            examples=list(self.first_entry_examples),
        )
    if self.late_joint:
        result["cash_policy"] = "visible_past_menu60_joint_basket_action_paid_once_then_hold; no_cash_linear_bonus"
        result["late_entry_joint"] = {
            "statistics": dict(self.entry_joint_stats),
            "examples_first8": self.entry_joint_examples,
            "same_entry_chooser_used_by_H_and_rollout": True,
            "entry_Q_is_absolute_no_added_terminal_or_F": True,
            "entry_score_mode": "one_course_plus_remaining_R4_H_absolute; later61plus_online_two_step_H",
            "reserve_share_mode": "same_H_policy_expected_remaining_training_attempt_fraction; empty_share_null",
            "post_paid_numeric_memo": {
                "enabled": self.numeric_memo_enabled,
                "hits": self.post_paid_numeric_hits,
                "entries": len(self.post_paid_numeric_cache),
            },
            "conditional_slot8_debt_only_no_numeric_owned_upgrade": True,
            "actual_purchase_execution_changed": False,
        }
    if self.frontier_enabled:
        result["future_policy"] = "two_step_with_remaining_foreign_energy_frontier"
        result["remaining_energy_frontier"] = {
            "enabled": True,
            "grid_points": 5,
            "operations": self.frontier_ops,
            "tables": len(self.frontier_tables),
            "reward_anchor": "request_current_plus_declared_fixed_rewards",
            "risk_and_recovery": "unchanged_current_model_rules",
            "only_guides_future_online_choices": True,
            "extra_root_HP_or_frontier_credit": False,
            "terminal_HP_credit_replaced_not_added": True,
            "future_layout_guaranteed": False,
        }
    return result
