"""Price current HP against recovery and training outcome distributions."""
from __future__ import annotations


def _failure(hooks, action):
    risk = hooks._mapping(action.get("risk"))
    percent = hooks.finite(risk.get("training_failure_percent"))
    from_percent = hooks._unit(percent / 100) if percent is not None else None
    raw = risk.get("failure_probability")
    explicit = hooks._unit(raw)
    if (raw is not None and explicit is None) or (percent is not None and from_percent is None):
        return None
    if from_percent is not None and explicit is not None and not hooks.isclose(from_percent, explicit, abs_tol=1e-12):
        return None
    return from_percent if from_percent is not None else explicit


def _branch(heal, cap, weight, source):
    return {"hp_points": heal, "hp_cap_points": cap, "weight": weight, "source": source}


def _hp_packet(hooks, packet):
    packet = hooks._mapping(packet)
    heal, cap = hooks.finite(packet.get("hp_points")), hooks.finite(packet.get("hp_cap_points"))
    if heal is None or cap is None or cap < 0:
        return None
    return heal, cap


def _ss_branches(hooks, action):
    effects, risk = hooks._mapping(action.get("ss_effects")), hooks._mapping(action.get("risk"))
    displayed = hooks._mapping(action.get("displayed_preview"))
    all_win = hooks._unit(risk.get("ss_all_win_probability"))
    if all_win == 1 and displayed.get("scope") == "all_members_win":
        panel = hooks._hp_packet(displayed.get("direct"))
        if panel is not None:
            source = "current_guaranteed_all_win_hp_and_cap"
            return [hooks._branch(*panel, 1.0, source)], source

    fixed = hooks._hp_packet(effects.get("fixed_direct"))
    rows = effects.get("conditional_members")
    if fixed is None or effects.get("complete_visible_group") is not True or not isinstance(rows, list) or not 1 <= len(rows) <= 5:
        return None, "ss_fixed_hp_cap_or_current_group_unknown"
    heal, cap = fixed
    uncertain = []
    sources = []
    probabilities = []
    for row in rows:
        row = hooks._mapping(row)
        p = hooks._unit(row.get("success_probability"))
        hp = hooks._mapping(row.get("hp_on_success"))
        effect = hooks._hp_packet(hp)
        if p != 0 and effect is None:
            return None, "ss_member_hp_or_cap_unknown"
        if p is None and effect != (0.0, 0.0):
            return None, "ss_member_probability_unknown"
        probabilities.append(p)
        if p == 0 or effect == (0.0, 0.0):
            continue
        sources.append(hp.get("source") or "canonical_member_nominal_hp_cap")
        if p == 1:
            heal += effect[0]
            cap += effect[1]
        else:
            uncertain.append((p, *effect))

    independent = effects.get("independent_members") is True
    if len(uncertain) > 1 and not independent:
        return None, "ss_member_dependence_unknown"
    if independent and all_win is not None and None not in probabilities and not hooks.isclose(hooks.prod(probabilities), all_win, abs_tol=1e-9):
        return None, "ss_all_win_probability_conflict"
    if all_win == 1 and any(p is not None and p != 1 for p in probabilities):
        return None, "ss_all_win_probability_conflict"
    source = "current_ss_independent_hp_members" if len(uncertain) > 1 else "current_ss_known_hp_members"
    branches = []
    for hits in hooks.product((False, True), repeat=len(uncertain)):
        weight = hooks.prod(p if hit else 1 - p for hit, (p, _, _) in zip(hits, uncertain))
        branches.append(
            hooks._branch(
                heal + sum(h for hit, (_, h, _) in zip(hits, uncertain) if hit),
                cap + sum(c for hit, (_, _, c) in zip(hits, uncertain) if hit),
                weight,
                {"fixed": "current_ss_fixed_hp_cap", "members": sources},
            )
        )
    return branches, source


def _hp_branches(hooks, action):
    kind = action.get("kind")
    supplied = hooks._mapping(action.get("hp_distribution"))
    if supplied:
        rows = supplied.get("branches")
        branches = []
        if isinstance(rows, list):
            for row in rows:
                effect = hooks._hp_packet(row)
                weight = hooks._unit(hooks._mapping(row).get("weight"))
                if effect is None or weight is None:
                    return None, "current_hp_distribution_incomplete"
                branches.append(hooks._branch(*effect, weight, row.get("source") or supplied.get("source")))
        if not branches or not hooks.isclose(sum(row["weight"] for row in branches), 1.0, abs_tol=1e-8):
            return None, "current_hp_distribution_incomplete"
        return branches, supplied.get("source") or "canonical_current_hp_distribution"
    if kind == "train":
        direct, sources = hooks._mapping(action.get("direct")), hooks._mapping(action.get("sources"))
        heal = hooks.finite(direct.get("hp_points"))
        failure = hooks._failure(action)
        if failure is None or heal is None or sources.get("hp") == "estimated_parent_training_cost":
            return None, "current_training_hp_or_failure_unknown"
        big = failure ** 2 if failure >= 0.2 else 0.0
        return [
            hooks._branch(heal, 0.0, 1 - failure, sources.get("hp") or "canonical_training_success_hp"),
            hooks._branch(0.0, 0.0, failure - big, "estimated_model_small_failure_hp"),
            hooks._branch(10.0, 0.0, big, "estimated_model_big_failure_hp"),
        ], "training_failure_branches_pinned_model"
    if kind in {"rest", "outing"}:
        reference = hooks.DOMESTIC_REST_REFERENCE if kind == "rest" else ((0, 0.5), (10, 0.5))
        source = "estimated_pinned_model_domestic_" + kind + "_hp_distribution"
        return [hooks._branch(heal, 0.0, weight, source) for heal, weight in reference], source
    if kind == "ss":
        return hooks._ss_branches(action)
    return None, "current_recovery_distribution_unknown"


def _hp_quote(hooks, state, action, evidence, *, params):
    from core.auto_trainer.larc_strategy_extension import active_provider

    alpha = params.combo198_hp_alpha
    hp_scale, _ = active_provider().year1_scales(params)
    hp_price = (params.year1_coefficients[0] * float(hp_scale)) / 100.0
    vitality = hooks._mapping(state.get("vitality"))
    current, capacity = hooks.finite(vitality.get("points")), hooks.finite(vitality.get("max_points"))
    old_q = hooks.finite(hooks._mapping(evidence.get("components")).get("hp"))
    note = {
        "old_hp_q": old_q,
        "hp_delta_q": 0.0,
        "alpha": alpha,
        "vitality_source": hooks._mapping(state.get("sources")).get("vitality"),
        "capacity_source": hooks._mapping(state.get("sources")).get("vitality_capacity"),
        "model_reference_cn_verified": False,
    }
    if current is None or capacity is None or not 0 <= current <= capacity <= 120 or capacity == 0 or old_q is None:
        return {**note, "status": "unchanged_unknown", "reason": "current_hp_capacity_or_b_hp_component_unknown"}
    branches, basis = hooks._hp_branches(action)
    if branches is None:
        return {**note, "status": "unchanged_unknown", "reason": basis}

    def value(hp, cap):
        return hp_price * ((1 + alpha) * hp - alpha * hp * hp / cap)

    before = value(current, capacity)
    quoted = []
    for branch in branches:
        after, cap = hooks.recover_points(current, capacity, branch["hp_points"], branch["hp_cap_points"])
        quoted.append({**branch, "after_hp_points": after, "after_cap_points": cap, "branch_q": value(after, cap) - before})
    new_q = sum(row["weight"] * row["branch_q"] for row in quoted)
    return {**note, "status": "priced", "basis": basis, "branches": quoted, "new_hp_q": new_q, "hp_delta_q": new_q - old_q}
