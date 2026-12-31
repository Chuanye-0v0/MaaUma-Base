"""Bounded skill-family knapsack for compiled CM profiles."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace


def is_cm_profile(profile):
    return profile.profile_id.endswith("-arc-target-cm")


def is_cm_core_candidate(candidate):
    # The compiler emits positive adjustments for core and negative
    # adjustments for filler. An explicit must-buy also makes a skill core.
    return candidate.rule.mode == "must_buy_if_safe" or candidate.rule.prefer_weight > 0


def _bind_groundwork(options, profile):
    by_id = {option.root_id: option for option in options}
    linked = {rule.selector.value: rule.priority for rule in profile.rules
              if rule.selector.kind == "skill_id" and rule.mode == "prefer" and rule.priority in {-400, -410}}
    sources = {sid for sid, priority in linked.items() if priority == -410}
    if sources <= by_id.keys():
        support = frozenset().union(*(by_id[sid].selected_ids for sid in sources))
        return tuple(replace(option, selected_ids=option.selected_ids | support)
                     if linked.get(option.root_id) == -400 else option for option in options)
    return tuple(option for option in options if linked.get(option.root_id) != -400)


def _families(options, candidates, initial):
    parents = {sid: sid for sid in candidates}

    def root(sid):
        while sid != parents[sid]:
            sid = parents[sid]
        return sid

    for sid, candidate in candidates.items():
        for key in ("lower", "supersedes"):
            for lower in candidate.row.relations.get(key, []):
                if lower in parents:
                    parents[root(lower)] = root(sid)
    for option in options:
        for sid in option.selected_ids:
            parents[root(sid)] = root(option.root_id)
    groups = defaultdict(list)
    for option in options:
        groups[root(option.root_id)].append(option.selected_ids)
    initial_groups = defaultdict(set)
    for sid in initial:
        initial_groups[root(sid)].add(sid)
    return [(frozenset(initial_groups[key]), groups[key]) for key in sorted(groups.keys() | initial_groups.keys())]


@dataclass(frozen=True, slots=True)
class _Choice:
    ids: frozenset
    cost: int
    must_bits: int
    utility: float


def _family_choices(initial, options, candidates, must_bits, cost_cap, batch_cap, auto_lower):
    """Enumerate actual buyable subsets only within one upgrade family."""
    conflicts = {
        sid: set(candidate.row.relations.get("lower", [])) | set(candidate.row.relations.get("supersedes", []))
        for sid, candidate in candidates.items() if auto_lower and candidate.skill.cost_basis == "observed_final"
    }
    subsets = {initial}
    for option in options:
        for previous in tuple(subsets):
            merged = previous | option
            added = merged - initial
            if len(added) > batch_cap or any(conflicts.get(sid, set()) & merged for sid in merged):
                continue
            if sum(candidates[sid].final_cost for sid in added) <= cost_cap:
                subsets.add(merged)
    return [_Choice(ids, sum(candidates[sid].final_cost for sid in ids),
                    sum(must_bits.get(sid, 0) for sid in ids),
                    sum(candidates[sid].utility for sid in sorted(ids)))
            for ids in sorted((ids - initial for ids in subsets), key=lambda ids: tuple(sorted(ids)))]


def _prune_core_frontier(states):
    """A lower-cost equal-count build with greater priority/utility dominates."""
    result, best_by_count = {}, {}
    for key in sorted(states):
        state = states[key]
        count = key[1]
        score = state.must_bits, state.utility
        if count not in best_by_count or score > best_by_count[count]:
            best_by_count[count] = score
            result[key] = state
    return result


def _prune_spenddown_frontier(states):
    """At equal cost and must_bits, keep utility ties for the final ID tie-break."""
    grouped = defaultdict(list)
    for (cost, count), state in states.items():
        grouped[(cost, state.must_bits)].append((count, state))
    result = {}
    for (cost, _must), items in grouped.items():
        items.sort(key=lambda pair: pair[0])
        best_utility = None
        for count, state in items:
            if best_utility is None or state.utility >= best_utility:
                best_utility = state.utility
                result[(cost, count)] = state
    return result


def search_cm_options(options, candidates, context, profile, must_targets, limits, *,
                      initial_selected=frozenset()):
    """Use the existing options, costs and prerequisites in the two search passes."""
    options = _bind_groundwork(options, profile)
    max_states = min(limits.max_states, 50000)
    batch_cap = profile.max_batch_size
    if context.policy.max_purchase_count is not None:
        batch_cap = min(batch_cap, context.policy.max_purchase_count)
    reserve = max(context.policy.reserve_skill_pt, profile.reserve_skill_pt)
    cost_cap = max(0, context.current_skill_pt - reserve)
    if context.policy.trigger_budget is not None:
        cost_cap = min(cost_cap, context.policy.trigger_budget)
    initial_spent = sum(candidates[sid].final_cost for sid in initial_selected)
    if (not options or batch_cap <= len(initial_selected)
            or cost_cap <= initial_spent):
        return initial_selected, 1, False
    spenddown = profile.filler_policy == "spend_all_safe" and (
        bool(initial_selected) or any(not is_cm_core_candidate(candidates[option.root_id]) for option in options))
    must_bits = {sid: 1 << index for index, sid in enumerate(reversed(must_targets))}
    fam_choices = []
    for seed, family in _families(options, candidates, initial_selected):
        choices = _family_choices(seed, family, candidates, must_bits,
                                  cost_cap - initial_spent, batch_cap - len(initial_selected),
                                  context.policy.allow_gold_without_lower)
        if len(choices) == 1 and not choices[0].ids:
            continue
        fam_choices.append(choices)
    if not fam_choices:
        return initial_selected, 1, False
    # Exact deterministic family order: must-bearing families first, then descending max cost.
    fam_choices.sort(key=lambda ch: (
        0 if any(c.must_bits for c in ch) else 1,
        -max(c.cost for c in ch),
        -len(ch),
        tuple(sorted(ch[-1].ids)) if ch else (),
    ))
    n_fams = len(fam_choices)
    suf_max_items = [0] * (n_fams + 1)
    suf_single_item = [True] * (n_fams + 1)
    suf_must = [0] * (n_fams + 1)
    suf_min_costs = [[] for _ in range(n_fams + 1)]
    suf_max_costs = [[] for _ in range(n_fams + 1)]
    for i in range(n_fams - 1, -1, -1):
        ch = fam_choices[i]
        max_len = max(len(c.ids) for c in ch)
        suf_max_items[i] = suf_max_items[i + 1] + max_len
        suf_single_item[i] = suf_single_item[i + 1] and (max_len <= 1)
        suf_must[i] = suf_must[i + 1] | max(c.must_bits for c in ch)
        non_empty = [c.cost for c in ch if c.ids]
        if non_empty:
            suf_min_costs[i] = sorted([*suf_min_costs[i + 1], min(non_empty)])
        suf_max_costs[i] = sorted([*suf_max_costs[i + 1], max(c.cost for c in ch)], reverse=True)

    def _count_key(cost, actual_count, step):
        rem_slots = batch_cap - actual_count
        if rem_slots >= suf_max_items[step]:
            return -1
        if suf_single_item[step] and sum(suf_min_costs[step][:rem_slots + 1]) > (cost_cap - cost):
            return -1
        return actual_count

    initial = _Choice(initial_selected, initial_spent,
                      sum(must_bits.get(sid, 0) for sid in initial_selected),
                      sum(candidates[sid].utility for sid in sorted(initial_selected)))
    states = {(initial_spent, _count_key(initial_spent, len(initial_selected), 0)): initial}
    explored = 1
    for i, choices in enumerate(fam_choices):
        following = {}
        next_step = i + 1
        for (cost, _count_bucket), previous in states.items():
            actual_count = len(previous.ids)
            for option in choices:
                new_cost = cost + option.cost
                new_count = actual_count + len(option.ids)
                if new_cost > cost_cap or new_count > batch_cap:
                    continue
                key = (new_cost, _count_key(new_cost, new_count, next_step))
                score = previous.must_bits | option.must_bits, previous.utility + option.utility
                incumbent = following.get(key)
                if incumbent is not None and score < (incumbent.must_bits, incumbent.utility):
                    continue
                merged = previous.ids | option.ids
                if (incumbent is None or score > (incumbent.must_bits, incumbent.utility)
                        or tuple(sorted(merged)) > tuple(sorted(incumbent.ids))):
                    following[key] = _Choice(merged, new_cost, *score)
        # Core values protect the race build. The filler pass keeps these
        # locked and searches for the largest affordable spend on other skills.
        states = _prune_spenddown_frontier(following) if spenddown else _prune_core_frontier(following)
        # Exact suffix cost-floor pruning once no remaining family carries must_bits.
        if spenddown and suf_must[next_step] == 0 and states:
            max_must = max(st.must_bits for st in states.values())
            best_cost = max(st.cost for st in states.values() if st.must_bits == max_must)
            rem_hi = suf_max_costs[next_step]
            pruned = {}
            for key, st in states.items():
                if st.must_bits < max_must:
                    continue
                rem_slots = batch_cap - len(st.ids)
                if st.cost + sum(rem_hi[:rem_slots]) < best_cost:
                    continue
                pruned[key] = st
            states = pruned
        explored += len(states)
        if explored > max_states:
            return initial_selected, max_states, True
    if not states:
        return initial_selected, explored, False
    best = max(states.values(), key=lambda state: (
        state.must_bits, (state.cost, state.utility) if spenddown else (state.utility, -state.cost),
        tuple(sorted(state.ids))))
    return best.ids, explored, False
