"""Apply pinned training mechanics and price marginal action utility."""
from __future__ import annotations


def apply_known_mechanics(hooks, action):
    """Apply each normalized V4 training event exactly once to a fresh action."""
    out = hooks.deepcopy(action)
    if out.get("mechanics_applied") is True or out.get("direct_basis") == "shadow_base_plus_known_pinned_training_events":
        return out, []
    extra = out.get("training_mechanics")
    unknown = []
    if not isinstance(extra, dict):
        if out.get("kind") == "train":
            unknown.append("training_mechanics")
        return out, unknown
    direct = out.get("direct")
    resources = out.get("resource_effects")
    if not isinstance(direct, dict):
        return out, ["direct"]
    stats = direct.get("stats")
    extra_stats = extra.get("additional_stats_given_training_success")
    if isinstance(stats, dict) and isinstance(extra_stats, dict):
        for axis in hooks.ATTRIBUTES:
            base, gain = hooks.finite(stats.get(axis)), hooks.finite(extra_stats.get(axis))
            if base is not None and gain is not None:
                stats[axis] = base + gain
            elif base is None and gain is not None and gain >= 0 and out.get("kind") == "train":
                stats[axis] = gain
                unknown.append("direct.stats_base." + axis)
            elif gain is None:
                unknown.append("mechanics.stats." + axis)
    else:
        unknown.append("mechanics.stats")
    pt = hooks.finite(extra.get("known_additional_skill_pt_given_training_success"))
    if hooks.finite(direct.get("skill_pt")) is not None and pt is not None:
        direct["skill_pt"] += pt
    elif pt is not None and pt >= 0:
        direct["skill_pt"] = pt
        unknown.append("direct.skill_pt_base")
    elif pt is None:
        unknown.append("mechanics.skill_pt")
    if isinstance(resources, dict):
        bonds = resources.get("bond")
        additions = extra.get("additional_bond")
        if isinstance(bonds, list) and isinstance(additions, list):
            bonds.extend(additions)
        elif not isinstance(bonds, list) and isinstance(additions, list):
            resources["bond"] = additions
            unknown.append("bond.base")
        elif additions is None:
            unknown.append("mechanics.bond")
        charge = hooks.finite(extra.get("known_expected_additional_charge_net"))
        if charge is not None and isinstance(resources.get("charge"), list):
            resources["charge"].append({"member_id": None, "expected_net": charge, "basis": "proc_visible_floor"})
        elif charge is not None and not isinstance(resources.get("charge"), list):
            resources["charge"] = [{"member_id": None, "expected_net": charge, "basis": "proc_visible_floor"}]
            unknown.append("charge.base")
        elif charge is None and (extra.get("mei") or {}).get("status") == "subsequent_proc":
            unknown.append("mechanics.extra_charge")
    else:
        unknown.append("resource_effects")
    unknown.extend(x for x in extra.get("unknown_effects", []) if isinstance(x, str))
    return out, unknown


def mei_phase_bonus(hooks, state, action, *, params):
    phase = state.get("junior_phase")
    note = {"phase": phase, "nominal_q": 0.0, "value": 0.0, "status": "non_training"}
    if action.get("kind") != "train":
        return note
    if state.get("year") != 1:
        return {**note, "status": "outside_first_year"}
    amount = {
        "junior_early": params.year1_mei_junior_early_bonus,
        "junior_late": params.year1_mei_junior_late_bonus,
    }.get(phase)
    if amount is None:
        return {**note, "status": "phase_unknown"}
    people = action.get("participants")
    if not isinstance(people, list):
        return {**note, "status": "participants_unknown"}
    if not any(isinstance(row, dict) and row.get("role") == "mei_support" for row in people):
        return {**note, "status": "no_confirmed_mei"}
    risk = hooks.finite((action.get("risk") or {}).get("failure_probability"))
    if risk is None or not 0 <= risk <= 1:
        return {**note, "nominal_q": amount, "status": "training_risk_unknown"}
    return {
        **note,
        "nominal_q": amount,
        "value": amount * (1.0 - risk),
        "status": "confirmed_mei",
        "training_success_probability": 1.0 - risk,
    }


def _preferences(hooks, preferences):
    if preferences is None:
        return dict(hooks.DEFAULT_PREFERENCES)
    if not isinstance(preferences, dict):
        raise ValueError("preferences must be a dictionary")
    result = dict(hooks.DEFAULT_PREFERENCES)
    for key in result:
        if key in preferences:
            value = hooks.finite(preferences[key])
            if value is None or value < 0:
                raise ValueError("preference must be finite and nonnegative: " + key)
            result[key] = value
    return result


def _extra_presence(action, preferences, probability):
    notes = {"gold_ship_bonus": 0.0, "mei_bonus": 0.0}
    unknown = []
    if action.get("kind") != "train" or not any(preferences[k] for k in notes):
        return notes, unknown
    people = action.get("participants")
    if not isinstance(people, list):
        return notes, ["current_participants_for_user_bonus"]
    if probability is None or not 0 <= probability <= 1:
        return notes, ["training_risk_for_user_bonus"]
    known = set()
    identity_unknown = False
    for person in people:
        if not isinstance(person, dict):
            continue
        identity = person.get("identity")
        if isinstance(identity, dict):
            name = identity.get("character_id") if identity.get("status") == "known" else None
        else:
            name = person.get("character_id") if person.get("identity_status") == "known" else None
        if name in ("gold_ship", "satake_mei"):
            known.add(name)
        if name is None and person.get("role") != "mei_support":
            identity_unknown = True
        if person.get("role") == "mei_support":
            known.add("satake_mei")
    for character, key in (("gold_ship", "gold_ship_bonus"), ("satake_mei", "mei_bonus")):
        if character in known:
            notes[key] = preferences[key] * (1.0 - probability)
        elif preferences[key] and (action.get("resource_partial") is True or identity_unknown):
            unknown.append("user_bonus_presence." + character)
    return notes, unknown


def score_action(hooks, state, action, *, preferences=None, params):
    """Return B marginal score, components and evidence; no mutation or I/O."""
    coefficients = params.year1_coefficients
    pref = hooks._preferences(preferences)
    action, mechanics_unknown = hooks.apply_known_mechanics(action)
    direct = action.get("direct") or {}
    risk = action.get("risk") or {}
    kind = action.get("kind")
    unknown = list(mechanics_unknown)
    unknown.extend(item for item in action.get("unknown", []) if isinstance(item, str))
    explicit = hooks.finite(risk.get("failure_probability"))
    raw = hooks.finite(risk.get("training_failure_percent"))
    allwin = hooks.finite(risk.get("ss_all_win_probability"))
    probability = (
        explicit
        if explicit is not None and 0 <= explicit <= 1
        else raw / 100
        if raw is not None
        else 1 - allwin
        if allwin is not None
        else None
    )
    success = (1.0 - probability if probability is not None else 1.0) if kind == "train" else 1.0
    if probability is None:
        unknown.append("risk")
    if kind == "ss":
        ss = action.get("ss_effects") or {}
        expected, fixed = ss.get("expected_direct") or {}, ss.get("fixed_direct") or {}

        def pick(key):
            value = hooks.finite(expected.get(key))
            if value is None:
                unknown.append("ss_expected_" + key)
                return hooks.finite(fixed.get(key))
            return value

        exp_stats, fixed_stats = expected.get("stats") or {}, fixed.get("stats") or {}
        direct_stats = {}
        for key in hooks.ATTRIBUTES:
            value = hooks.finite(exp_stats.get(key))
            if value is None:
                unknown.append("ss_expected_stats." + key)
                value = hooks.finite(fixed_stats.get(key))
            direct_stats[key] = value
        pt, hp, ap = pick("skill_pt"), pick("hp_points"), pick("adaptation_pt")
    else:
        direct_stats = direct.get("stats") or {}
        pt, hp, ap = (hooks.finite(direct.get(key)) for key in ("skill_pt", "hp_points", "adaptation_pt"))
    weights, stats, targets = state.get("goal_attribute_weights") or {}, state.get("stats") or {}, state.get("target_stats") or {}
    numeric = 0.0
    for key in hooks.ATTRIBUTES:
        gain, current, target, weight = (
            hooks.finite(direct_stats.get(key)),
            hooks.finite(stats.get(key)),
            hooks.finite(targets.get(key)),
            hooks.finite(weights.get(key, 1.0)),
        )
        if None in (gain, current, target, weight):
            unknown.append("stats." + key)
        else:
            numeric += max(0.0, min(gain, max(0.0, target - current))) * weight * success
    if pt is None:
        unknown.append("skill_pt")
    else:
        numeric += 0.85 * max(0.0, pt) * success
    if hp is None:
        unknown.append("hp_points")
    if ap is None:
        unknown.append("adaptation_pt")
    resource = action.get("resource_effects") or {}
    bonds, charges = resource.get("bond"), resource.get("charge")
    support_bond = mei_bond = charge = 0.0
    if not isinstance(bonds, list):
        unknown.append("bond")
    else:
        for row in bonds:
            role = row.get("role")
            if role not in ("support_card", "mei_support"):
                if role is None:
                    unknown.append("bond_role")
                continue
            value = hooks.finite(row.get("expected_effective_gain_to_threshold"))
            if value is None:
                value = hooks.finite(row.get("expected_gain_points"))
                unknown.append("bond_threshold")
            if value is None:
                unknown.append("bond_effect")
            elif role == "support_card":
                support_bond += value
            else:
                mei_bond += value
    if kind == "mei_outing" and not bonds:
        value = hooks.finite(direct.get("bond_gain"))
        if value is not None:
            mei_bond += value
            unknown.append("bond_threshold")
    if not isinstance(charges, list):
        unknown.append("charge")
    else:
        for row in charges:
            basis = row.get("basis")
            if isinstance(basis, str) and "refill_unknown" in basis:
                unknown.append("charge.conditional_refill_unknown")
            value = hooks.finite(row.get("expected_net"))
            if value is None:
                unknown.append("charge_net")
            else:
                charge += value
    charm = direct.get("charm") if kind != "ss" else None
    if kind == "ss":
        ss = action.get("ss_effects") or {}
        members = ss.get("conditional_members")
        if isinstance(members, list) and ss.get("complete_visible_group") is True:
            charms = [row for row in members if (row.get("reward_on_success") or {}).get("charm") is True]
            probs = [hooks.finite(row.get("success_probability")) for row in charms]
            if not charms:
                charm = 0.0
            elif all(p is not None and 0 <= p <= 1 for p in probs) and (len(probs) == 1 or ss.get("independent_members") is True):
                charm = 1.0 - hooks.prod(1.0 - p for p in probs)
        if charm is None and isinstance(members, list):
            lower = hooks.finite(ss.get("expected_charm_lower_bound"))
            known = [hooks.finite(row.get("success_probability")) for row in members if (row.get("reward_on_success") or {}).get("charm") is True]
            known = [p for p in known if p is not None and 0 <= p <= 1]
            if lower is not None and 0 <= lower <= 1 and known and lower <= max(known) + 1e-12:
                charm = lower
                unknown.append("ss_other_member_charm")
    if type(charm) is bool:
        charm = float(charm) * success
    elif kind == "ss":
        charm = hooks.finite(charm)
    else:
        charm = None
    if charm is None:
        unknown.append("charm")
    values = (
        (hp if hp is not None else 0.0) / 100.0,
        (ap if ap is not None else 0.0) / 100.0 * success,
        (support_bond + mei_bond) / 100.0,
        charge / 10.0,
        charm or 0.0,
        (probability or 0.0) if kind == "train" else 0.0,
        (probability or 0.0) if kind == "ss" else 0.0,
    )
    from core.auto_trainer.larc_strategy_extension import active_provider

    hp_scale, charm_scale = active_provider().year1_scales(params)
    parts = {name: c * v for name, c, v in zip(hooks.EFFECTS, coefficients, values)}
    parts["hp"] *= float(hp_scale)
    parts["charm"] *= float(charm_scale)
    parts["bond"] = coefficients[2] * (support_bond * pref["bond"] + mei_bond) / 100.0
    parts["charge"] *= pref["charge"]
    parts["numeric"] = numeric * pref["numeric"]
    phase = hooks.mei_phase_bonus(state, action, params=params)
    parts["mei_phase"] = phase["value"]
    extra, presence_unknown = hooks._extra_presence(action, pref, probability)
    parts.update(extra)
    unknown.extend(presence_unknown)
    if phase["status"] in ("phase_unknown", "participants_unknown", "training_risk_unknown"):
        unknown.append("mei_phase." + phase["status"])
    if action.get("resource_partial") is True:
        unknown.append("other_current_participant_charge_unknown")
    unknown = sorted(set(unknown))
    direct_basis = action.get("direct_basis") or "unknown"
    mechanics_basis = (action.get("training_mechanics") or {}).get("basis") or "unknown"
    known_sources = ["goal_target_and_weights", "configured_unit_prices"]
    estimated_sources = []
    if direct_basis != "unknown":
        (estimated_sources if "estimat" in str(direct_basis).lower() or "reference" in str(direct_basis).lower() else known_sources).append("direct:" + str(direct_basis))
    if kind == "train" and mechanics_basis != "unknown":
        estimated_sources.append("training_mechanics:" + str(mechanics_basis))
    if kind == "ss":
        known_sources.append("ss_fixed_when_supplied")
        estimated_sources.append("ss_member_conditional_expectation_when_supplied")
    return {
        "score": sum(parts.values()),
        "components": parts,
        "effects": dict(zip(hooks.EFFECTS, values)),
        "sources": {
            "known": known_sources,
            "estimated": estimated_sources,
            "unknown": unknown,
            "direct": direct_basis,
            "mechanics": mechanics_basis,
            "ss": "expected_fixed_and_conditional" if kind == "ss" else None,
            "charge_rows": [
                {"member_id": row.get("member_id"), "basis": row.get("basis"), "expected_net": row.get("expected_net")}
                for row in charges
                if isinstance(row, dict)
            ]
            if isinstance(charges, list)
            else None,
            "phase": phase,
            "preference": "user_configured",
        },
        "unknown": unknown,
        "preferences": pref,
        "value_kind": "current_menu_marginal_score_not_absolute_q",
    }
