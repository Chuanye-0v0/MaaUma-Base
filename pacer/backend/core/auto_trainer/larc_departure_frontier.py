"""Evaluate the remaining-energy frontier and continuation values."""
from __future__ import annotations


def frontier_table(hooks, self, index, cap, owned):
    key = (index, cap, owned)
    if key in self.frontier_tables:
        return self.frontier_tables[key]
    grid = tuple(float(h) for h in range(0, int(cap) // 5 * 5 + 1, 5))
    if not grid or grid[-1] != cap:
        grid = (*grid, float(cap))
    menus = self.frontier_menus(index, owned)
    day = self.days[index]
    rest = self._future_rest("overseas")
    values = []
    training_values = []
    for hp in grid:
        menu_values = []
        menu_training_counts = []
        for menu in menus:
            options = (*menu.effects, *((rest,) if rest is not None else ()))
            best = float("-inf")
            best_training_count = None
            for effect in options:
                a = effect.action
                if a.kind not in ("train", "rest") or not a.allowed or effect.cost:
                    continue
                p = hooks.K.future_risk(a, hp)
                if p is None or p > self.valuation.failure_limit:
                    continue
                self.frontier_tick()
                value = 0.0
                expected_later_training = 0.0
                reward = self.frontier_reward(a)
                for probability, ok in ((1 - p / 100.0, True), (p / 100.0, False)):
                    if probability <= 0:
                        continue
                    outcomes = effect.outcomes if ok else ((1.0, 0.0, 0.0),)
                    for weight, delta, dcap in outcomes:
                        if weight <= 0:
                            continue
                        self.frontier_tick()
                        nh, nc = self.frontier_hp_effect(hp, cap, delta, dcap)
                        nh, nc = self.frontier_fixed_hp(nh, nc, day, day, post_main=True)
                        if index + 1 < len(self.days):
                            nh, nc = self.frontier_fixed_hp(nh, nc, day, self.days[index + 1] - 1)
                            future = self.frontier_value(index + 1, nh, nc, owned)
                            count = self.frontier_training_value(index + 1, nh, nc, owned) if self.late_joint else 0.0
                        else:
                            nh, nc = self.frontier_fixed_hp(nh, nc, day, self.stop, terminal=True)
                            future = self.frontier_hp_credit(nh, nc)
                            count = 0.0
                        value += probability * weight * ((reward if ok else 0.0) + future)
                        if self.late_joint:
                            expected_later_training += probability * weight * count
                value -= self.valuation.risk_aversion_per_percent * p
                if self.late_joint and value > best:
                    best_training_count = (1.0 if a.kind == "train" else 0.0) + expected_later_training
                best = max(best, value)
            menu_values.append(best)
            if self.late_joint:
                menu_training_counts.append(best_training_count)
        values.append(sum(menu_values) / len(menu_values))
        if self.late_joint:
            training_values.append(
                sum(menu_training_counts) / len(menu_training_counts)
                if all(hooks.num(c) for c in menu_training_counts)
                else float("nan")
            )
    self.frontier_tables[key] = (grid, tuple(values))
    if self.late_joint:
        self.frontier_training_tables[key] = (grid, tuple(training_values))
    return self.frontier_tables[key]


def finance_training_share(self, paid, e, index):
    remaining = len(self.days) - index - 1
    if remaining == 0:
        return 0.0, {"expected_training_attempts": 0.0, "remaining_actions": 0, "share": 0.0}
    count = 0.0
    for probability, nxt, _ in self.transitions(paid, e, index):
        before = self.scheduled(nxt, self.days[index], self.days[index + 1] - 1)
        count += probability * self.frontier_training_value(
            index + 1, before.physical.hp, before.physical.cap, paid.owned_levels
        )
    share = count / remaining
    return share, {
        "expected_training_attempts": count,
        "remaining_actions": remaining,
        "share": share,
        "basis": "same_maximizing_H_policy_same_probability_and_floor_grid; current_course_excluded; attempts_not_successes",
        "not_actual_future_or_guaranteed_income": True,
    }


def expected_with_frontier(hooks, self, node, e, index):
    if not self.frontier_enabled or index + 1 >= len(self.days):
        return self.expected_immediate(node, e, index)
    self.tick()
    day = self.days[index]
    value = 0.0
    for probability, nxt, _ in self.transitions(node, e, index):
        before = self.scheduled(nxt, day, self.days[index + 1] - 1)
        band_adj = self.entry_band_adjustment(before) if self.days[index + 1] == self.entry_band_calendar else 0.0
        if self.pending_first_entry(before, index + 1):
            value += probability * (self.first_entry_value(before, index + 1) + band_adj)
            continue
        before = self.prepare_entry(before, index + 1)
        if self.pending_late_entry(before, index + 1):
            future = sum(self.choose_entry(before, index + 1, m.source_id)["score"] for m in self.menus["overseas"]) / len(
                self.menus["overseas"]
            )
            value += probability * (future + band_adj)
            continue
        terminal, last = self.terminal_value(nxt, day)
        owned = before.owned_levels if self.entry_policy is not None else self.owned
        future = self.frontier_value(index + 1, before.physical.hp, before.physical.cap, owned)
        if not hooks.num(future):
            raise ValueError("frontier_has_no_feasible_foreign_continuation")
        value += probability * (terminal - self.frontier_hp_credit(last.physical.hp, last.physical.cap) + future + band_adj)
    return value - self.valuation.risk_aversion_per_percent * e.action.p_percent


def choice_value(self, node, index, e):
    memo = self.late_joint and self.numeric_memo_enabled and node.entry_applied and self.days[index] >= 60
    key = ("online_two_step", node.physical, node.owned_levels, node.mei_index, index, e) if memo else None
    if memo and key in self.post_paid_numeric_cache:
        self.post_paid_numeric_hits += 1
        return self.post_paid_numeric_cache[key]
    exact_key = (node, index, e) if self.numeric_memo_enabled else None
    if exact_key is not None and exact_key in self._choice_value_cache:
        return self._choice_value_cache[exact_key]
    value = self.uncached_choice_value(node, index, e)
    if memo:
        self.post_paid_numeric_cache[key] = value
    if exact_key is not None:
        self._choice_value_cache[exact_key] = value
    return value


def uncached_choice_value(self, node, index, e):
    self.tick()
    if index == len(self.days) - 1:
        return self.expected_immediate(node, e, index)
    total = 0.0
    for prob, nxt, _ in self.transitions(node, e, index):
        nxt = self.scheduled(nxt, self.days[index], self.days[index + 1] - 1)
        band_adj = self.entry_band_adjustment(nxt) if self.days[index + 1] == self.entry_band_calendar else 0.0
        if self.pending_first_entry(nxt, index + 1):
            total += prob * (self.first_entry_value(nxt, index + 1) + band_adj)
            continue
        nxt = self.prepare_entry(nxt, index + 1)
        if self.pending_late_entry(nxt, index + 1):
            values = [self.choose_entry(nxt, index + 1, m.source_id)["score"] for m in self.menus["overseas"]]
        else:
            values = []
            for following in self.menus_for(index + 1, nxt):
                choices = self.available(nxt, index + 1, following)
                if not choices:
                    values.append(float("-inf"))
                else:
                    values.append(max(self.expected_with_frontier(nxt, b, index + 1) for b in choices))
        total += prob * (sum(values) / len(values) + band_adj)
    return total - self.valuation.risk_aversion_per_percent * e.action.p_percent


def choose(hooks, self, node, index, menu):
    if self.pending_late_entry(node, index):
        raise ValueError("joint_entry_requires_paid_node_and_action_together")
    key = (node, index, menu.source_id)
    if key in self.cache:
        return self.cache[key]
    options = self.available(node, index, menu)
    if not options and self.soft_ss_due and index > 0:
        rest = self._future_rest("domestic" if not hooks.CAL.is_overseas(self.days[index]) else "overseas")
        if rest is not None:
            self.soft_rest_fallbacks += 1
            options = [rest]
    if not options:
        raise ValueError("explicit_obligation_or_eligibility_has_no_priced_future_action")
    answer = max(options, key=lambda e: (self.choice_value(node, index, e), e.action.action_id))
    self.cache[key] = answer
    return answer
