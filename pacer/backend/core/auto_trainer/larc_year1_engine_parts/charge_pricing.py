"""Reprice charge inventory, friendship thresholds and combo opportunities."""
from __future__ import annotations


def _identity(row):
    member, slot = row.get("member_id"), row.get("support_slot")
    member = member if type(member) in (str, int) and member != "" else None
    slot = slot if type(slot) is int and 0 <= slot < 6 else None
    return member, slot


def _charge_bounds(hooks, action):
    people = action.get("participants")
    if not isinstance(people, list):
        return {"lower": 0, "upper": None, "reason": "participant_count_unknown"}
    count = hooks._count(action.get("participant_count"))
    if count is None and action.get("resource_partial") is False:
        count = len(people)
    members, slots = set(), set()
    lower = nonnew = 0
    for person in people:
        person = hooks._mapping(person)
        member, slot = hooks._identity(person)
        if member in members or slot in slots:
            return {"lower": 0, "upper": None, "reason": "participant_identity_conflict"}
        if member is not None:
            members.add(member)
        if slot is not None:
            slots.add(slot)
        before = hooks._count(person.get("charge_filled", person.get("charge")))
        after = hooks._count(person.get("charge_after_on_success_direct"))
        gain = hooks._count(person.get("charge_gain"))
        from_gain = before + gain if before is not None and gain is not None else None
        if after is None:
            after = from_gain
        if person.get("charge_applicable") is False or (person.get("role") == "mei_support" and before is None):
            nonnew += 1
        elif after is not None and from_gain is not None and after != from_gain:
            continue
        elif before is not None and after is not None and 0 <= before <= after <= 3:
            lower += before < 3 and after == 3
            nonnew += before == 3 or after < 3
        elif before == 3 and after is None:
            nonnew += 1
        elif before is None and after is not None and after < 3 and person.get("charge_applicable") is True:
            nonnew += 1
    if count is None or count < len(people):
        return {"lower": lower, "upper": None, "reason": "participant_count_unknown"}
    unknown = count - lower - nonnew
    return {
        "lower": lower,
        "upper": lower + unknown,
        "participant_count": count,
        "unknown_participants": unknown,
        "reason": "partial_bounded" if unknown else "known",
    }


def _window(hooks, state, training):
    ready = hooks._count(state.get("ss_ready_count"))
    ready_source = hooks._mapping(state.get("sources")).get("ss_ready_count")
    note = {
        "current_ready": ready,
        "ready_source": ready_source or ("canonical_ss_ready_count" if ready is not None else None),
        "eligible_training": list(training),
        "enabled": False,
    }
    if ready is None:
        return {**note, "reason": "ready_unknown"}
    if ready >= 5:
        return {**note, "reason": "already_full"}
    slots = 5 - ready
    bounds = {key: hooks._charge_bounds(action) for key, action in training.items()}
    note.update(slots_needed=slots, direct_bounds=bounds)
    if any(row["lower"] >= slots for row in bounds.values()):
        return {**note, "reason": "eligible_training_can_close"}
    if any(row["upper"] is None or row["upper"] >= slots for row in bounds.values()):
        return {**note, "reason": "closure_not_ruled_out"}
    return {**note, "enabled": True, "reason": "all_eligible_direct_upper_below_missing"}


def _cross80(hooks, action, *, cross80_price=6.0):
    failure = hooks._failure(action)
    if failure is None:
        return {"option_q": 0.0, "cards": [], "status": "training_failure_probability_unknown"}
    shadow, _ = hooks.apply_known_mechanics(action)
    bonds = hooks._mapping(shadow.get("resource_effects")).get("bond")
    people = action.get("participants")
    people = people if isinstance(people, list) else []
    rows = [row for row in bonds or [] if hooks._mapping(row).get("role") == "support_card"]
    slots = hooks.defaultdict(set)
    sources = {}
    for row in [*people, *rows]:
        row = hooks._mapping(row)
        if row.get("role") != "support_card":
            continue
        member, slot = hooks._identity(row)
        if member is not None and slot is not None:
            slots[member].add(slot)
        if "sources" in row:
            sources[member, slot] = hooks._mapping(row["sources"])
    groups = hooks.defaultdict(list)
    for row in rows:
        member, slot = hooks._identity(row)
        if member is not None and len(slots[member]) > 1:
            continue
        if slot is None and member is not None and slots[member]:
            slot = next(iter(slots[member]))
        if slot is not None or member is not None:
            groups[("slot", slot) if slot is not None else ("member", member)].append(row)

    cards = []
    for key, group in groups.items():
        direct = [row for row in group if row.get("timing") == "training_success"]
        points = {(hooks.finite(row.get("before_points")), hooks.finite(row.get("gain_points"))) for row in direct}
        members = {hooks._identity(row)[0] for row in group} - {None}
        if len(points) != 1 or len(members) > 1:
            continue
        before, gain = next(iter(points))
        if before is None or gain is None or not 0 <= before < 80 or gain < 0:
            continue
        after = before + gain
        hints = {
            (
                hooks.finite(row.get("before_points")),
                hooks.finite(row.get("gain_points")),
                hooks._unit(row.get("event_probability_given_training_success")),
            )
            for row in group
            if row.get("timing") == "additional_event"
        }
        hint = None
        if after < 80 and len(hints) == 1:
            hint_before, hint_gain, chance = next(iter(hints))
            if hint_before == after and hint_gain is not None and hint_gain >= 0 and chance is not None:
                hint = chance if after + hint_gain >= 80 else 0.0
        conditional = 1.0 if after >= 80 else hint or 0.0
        probability = (1 - failure) * conditional
        member, slot = hooks._identity(direct[0])
        card_source = sources.get((member, slot), sources.get((member, key[1]), {}))
        cards.append({
            "key": list(key),
            "before": before,
            "after_direct": after,
            "hint_cross_probability_given_success": hint,
            "cross_probability": probability,
            "option_q": cross80_price * probability,
            "bond_source": card_source.get("bond"),
            "direct_gain_sources": sorted({row["basis"] for row in direct if isinstance(row.get("basis"), str)}),
            "hint_gain_sources": sorted({row["basis"] for row in group if row.get("timing") == "additional_event" and isinstance(row.get("basis"), str)}),
        })
    return {
        "option_q": sum(row["option_q"] for row in cards),
        "cards": cards,
        "training_failure_probability": failure,
        "status": "priced_available_card_rows" if cards else "no_usable_crossing_rows",
    }


def _select(scores):
    return min(scores, key=lambda key: (-scores[key], key != "ss", key))


def _reprice_combo198(hooks, state, actions, scores, evidence, *, params):
    result = dict(scores)
    base_selected = hooks._select(result) if result else None
    note = {
        "b_selected": base_selected,
        "hp_selected": base_selected,
        "selected": base_selected,
        "b_values": dict(scores),
        "actions": {},
        "alpha": params.combo198_hp_alpha,
        "window": {"enabled": False, "reason": "outside_first_year_or_empty"},
    }
    if state.get("year") != 1 or not result:
        return result, note
    eligible = {action["action_id"]: action for action in actions if action["action_id"] in scores}
    if eligible.keys() != scores.keys():
        note["window"]["reason"] = "eligible_action_details_incomplete"
        return result, note
    for key, action in eligible.items():
        hp = hooks._hp_quote(state, action, hooks._mapping(evidence.get(key)), params=params)
        result[key] += hp["hp_delta_q"]
        note["actions"][key] = {
            "hp": hp,
            "b_q": scores[key],
            "after_hp_q": result[key],
            "cross80": {"option_q": 0.0, "cards": []},
            "final_q": result[key],
        }
    proposal = hooks._select(result)
    note.update(hp_selected=proposal, selected=proposal, values_after_hp=dict(result))
    if eligible[proposal].get("kind") != "train":
        note["window"]["reason"] = "hp_non_training_proposal_preserved"
        return result, note
    training = {key: action for key, action in eligible.items() if action.get("kind") == "train"}
    note["window"] = hooks._window(state, training)
    if note["window"]["enabled"]:
        for key, action in training.items():
            cross = hooks._cross80(action, cross80_price=params.combo198_cross80_price)
            result[key] += cross["option_q"]
            note["actions"][key].update(cross80=cross, final_q=result[key])
        note["selected"] = hooks._select({key: result[key] for key in training})
    return result, note
