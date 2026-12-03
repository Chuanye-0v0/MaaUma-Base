"""Apply training, SS, outing and scheduled-event effects to route nodes."""
from __future__ import annotations


def apply_event(hooks, self, node, event):
    s = node.physical
    gain = tuple(event.get("stats_gain", [0.0] * 5))
    if event.get("stats_unit", "raw") == "display":
        gain = tuple(hooks.K.raw_for_display_gain(hooks.K.display(x), g) for x, g in zip(s.raw, gain))
    s = self.physical(
        s,
        hooks.K.Action(
            "fixed:" + str(event.get("label")),
            "scheduled",
            gain,
            event.get("Pt", 0.0),
            event.get("HP_points", 0.0),
            event.get("capacity_points", 0.0),
        ),
    )
    return hooks.replace(node, physical=s, cash=node.cash + (event.get("cash_income_points", 0.0) or 0.0))


def terminal_value(hooks, self, node, after):
    last = self.scheduled(node, after, self.stop, include_future_after_main=True)
    bonus = self.completion_bonus
    initial_completed = self.mei.get("completed") if self.mei.get("unlocked") is True else 0
    if (
        bonus is not None
        and type(initial_completed) is int
        and initial_completed < 5
        and initial_completed + node.mei_index >= 5
        and after < bonus["calendar"] <= self.stop
    ):
        gain = tuple(bonus["stats_gain"])
        if bonus["stats_unit"] == "display":
            gain = tuple(hooks.K.raw_for_display_gain(hooks.K.display(x), g) for x, g in zip(last.physical.raw, gain))
        last = hooks.replace(
            last,
            physical=self.physical(last.physical, hooks.K.Action("terminal:Mei_completed_delta", "scheduled", gain, bonus["Pt"])),
        )
    value = hooks.K.utility(last.physical, self.valuation) + float(
        self._provider.planner_terminal_node_bonus(self, node, after, initial_completed, bonus)
    )
    coefficient = self.terminal.get("legacy_coefficient")
    if self.stop < 65 and hooks.num(coefficient):
        bar = last.physical.hp * 100 / last.physical.cap
        value += coefficient * (2 * bar - 0.008 * bar * bar)
    return value, last


def available(hooks, self, node, index, menu=None):
    day = self.days[index]
    domestic = not hooks.CAL.is_overseas(day)
    limit = self.valuation.failure_limit
    due = node.ready_lower >= 5 and self.limit is not None and day in self.debt_days and node.deferred >= self.limit
    if due and self.soft_ss_due and (not domestic or self.ss_effect(node) is None):
        # The obligation cannot be priced on this branch (no held/generated SS effect).
        self.soft_due_relaxed += 1
        due = False
    first_adapt = self.first_entry_adaptive and day == 36 and node.entry_applied
    if index == 0:
        eligible = []
        for e in self.root:
            a = e.action
            if not a.allowed or a.p_percent > limit or e.cost > node.cash:
                continue
            if first_adapt and not self.coupled_entry(e, self.entry_policy["entry_unlocked_levels"], node.owned_levels):
                continue
            if a.kind == "ss" and (not domestic or self.ss_effect(node) is None):
                continue
            if a.kind == "mei_outing" and (
                not domestic or node.mei_index >= len(self.outings) or e.mei_stage != self.outings[node.mei_index].mei_stage
            ):
                continue
            if due and a.kind != "ss":
                continue
            eligible.append(e)
        return eligible
    eligible = []
    hp = node.physical.hp
    cash = node.cash
    unlocked = self.entry_policy["entry_unlocked_levels"] if first_adapt else None
    if not due:
        for e in menu.effects:
            a = e.action
            if not a.allowed or e.cost or e.cost > cash:
                continue
            if first_adapt and not self.coupled_entry(e, unlocked, node.owned_levels):
                continue
            p = hooks.K.future_risk(a, hp)
            if p is not None and p <= limit:
                eligible.append(self._with_future_risk(e, p))
    if domestic:
        offer = self.ss_effect(node)
        if offer is not None:
            a = offer.action
            if a.allowed and a.p_percent <= limit and not offer.cost and offer.cost <= cash:
                if not first_adapt or self.coupled_entry(offer, unlocked, node.owned_levels):
                    eligible.append(offer)
        mei_available = node.mei_index < len(self.outings)
        if mei_available and not due:
            m = self.outings[node.mei_index]
            a = m.action
            if a.allowed and a.p_percent <= limit and not m.cost and m.cost <= cash:
                if not first_adapt or self.coupled_entry(m, unlocked, node.owned_levels):
                    eligible.append(m)
    else:
        mei_available = False
    recovery = self.r.get("future_recovery") or {}
    if not mei_available or recovery.get("allow_rest_with_Mei") is True:
        rest = self._future_rest("domestic" if domestic else "overseas")
        if rest is not None and (not due or rest.action.kind == "ss"):
            a = rest.action
            if a.allowed and a.p_percent <= limit and not rest.cost and rest.cost <= cash:
                if (a.kind != "ss" or (domestic and self.ss_effect(node) is not None)) and (
                    not first_adapt or self.coupled_entry(rest, unlocked, node.owned_levels)
                ):
                    eligible.append(rest)
    return eligible


def transitions(hooks, self, node, e, index):
    a = e.action
    debt = node.deferred
    ready = node.ready_lower
    held = node.held_offer_left
    mei = node.mei_index
    if a.kind == "ss":
        ready = max(0, ready - 5)
        held = False
        debt = 0
    elif a.kind == "mei_outing":
        mei += 1
    if a.kind != "ss" and node.ready_lower >= 5 and self.days[index] in self.debt_days:
        debt += 1
    p = a.p_percent / 100.0
    day = self.days[index]
    out = []
    base_ready = min(15, ready)
    base_debt = 0 if (node.ready_lower < 5 and base_ready >= 5) else debt
    base_ss_wins = node.ss_wins
    for prob, ok in ((1 - p, True), (p, False)):
        if prob <= 0:
            continue
        outcomes = e.outcomes if ok else ((1.0, 0.0, 0.0),)
        for weight, hp, cap in outcomes:
            if weight <= 0:
                continue
            if hp == a.hp_delta and cap == a.cap_delta:
                act = a
            else:
                act = hooks.K.Action(
                    a.action_id, a.kind, a.raw_gain, a.pt, hp, cap,
                    a.p_percent, a.training_type, a.anchor_hp, a.public_training_level,
                    a.allowed, a.rejected_reason, a.baseline_score, a.residual, a.assumptions,
                )
            if ok:
                physical = self.physical(node.physical, act)
                nxtready = ready + (e.newly_full if a.kind == "train" and index == 0 else 0)
                nxtready = 15 if nxtready > 15 else nxtready
                nextdebt = 0 if (node.ready_lower < 5 and nxtready >= 5) else debt
                cash = node.cash - e.cost + (e.income if e.income is not None else 0.0)
                next_ss_wins = base_ss_wins + 5 if a.kind == "ss" and base_ss_wins is not None else base_ss_wins
            else:
                physical = hooks.K.failed(node.physical, act)
                nxtready = base_ready
                nextdebt = base_debt
                cash = node.cash - e.cost
                next_ss_wins = base_ss_wins
            nxt_node = hooks.Node(
                physical, cash, nxtready, held, mei, nextdebt,
                node.owned_levels, node.entry_applied, node.entry_plan_id,
                node.entry_cost, node.entry_cash_before, next_ss_wins,
            )
            out.append((prob * weight, self.after_main(nxt_node, day), ok))
    return out
