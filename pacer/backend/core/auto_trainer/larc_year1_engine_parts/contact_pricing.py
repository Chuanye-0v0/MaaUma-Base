"""Price ordinary contacts and proximity to a full SS match."""
from __future__ import annotations


def _card_keys(hooks, row):
    member, slot = hooks._identity(row)
    return {key for key in (("member", member), ("slot", slot)) if key[1] is not None}


def _confirmed_npc(person):
    return person.get("role") == "scenario_npc" and person.get("support_slot") is None and person.get("card_id") is None


def _solo_mei_status(hooks, action, people):
    mei = [p for p in people if p.get("role") == "mei_support" and p.get("identity_status") == "known" and p.get("character_id") == "satake_mei"]
    if len(mei) != 1:
        return "mei_presence_unconfirmed"
    if any(p.get("role") == "support_card" for p in people):
        return "ordinary_support_visible"
    count = action.get("participant_count")
    if (
        action.get("resource_partial") is not False
        or type(count) is not int
        or count != len(people)
        or (action.get("sources") or {}).get("participant_count") != "current_verified_training_lane"
    ):
        return "participant_lane_incomplete"
    if not all(p is mei[0] or hooks._confirmed_npc(p) for p in people):
        return "other_participant_role_unresolved"
    return "confirmed_solo_mei"


def _ordinary_contacts(hooks, action, people, cross, preference, *, ordinary_contact_q):
    failure = hooks._failure(action)
    if failure is None or preference is None or preference <= 0:
        return []
    direct = [
        row
        for row in (action.get("resource_effects") or {}).get("bond", [])
        if row.get("role") == "support_card" and row.get("timing") == "training_success"
    ]
    cross_cards = {tuple(row["key"]): row["option_q"] for row in cross.get("cards", [])}
    cards = []
    for row in direct:
        keys = hooks._card_keys(row)
        before, gain = hooks.finite(row.get("before_points")), hooks.finite(row.get("gain_points"))
        if (
            not keys
            or before is None
            or not 0 <= before < 80
            or gain is None
            or gain <= 0
            or sum(bool(keys & hooks._card_keys(other)) for other in direct) != 1
        ):
            continue
        matched = [p for p in people if keys & hooks._card_keys(p)]
        if len(matched) != 1:
            continue
        person = matched[0]
        source = (person.get("sources") or {}).get("bond")
        if person.get("role") != "support_card" or source not in hooks.BOND_SOURCES or hooks.finite(person.get("bond_points")) != before:
            continue
        expected_gain = min(gain, 80 - before) * (1 - failure)
        contact_q = ordinary_contact_q * expected_gain / hooks.ORDINARY_CONTACT_POINTS * preference
        prior_cross_q = max((cross_cards.get(key, 0.0) for key in keys | hooks._card_keys(person)), default=0.0)
        member, slot = hooks._identity(person)
        cards.append({
            "member_id": member,
            "support_slot": slot,
            "before": before,
            "bond_source": source,
            "gain_source": row.get("basis"),
            "effective_gain_expected": expected_gain,
            "contact_q": contact_q,
            "cross80_q_already_priced": prior_cross_q,
            "delta_q": max(0.0, contact_q - prior_cross_q),
        })
    return cards


def _reprice_contact(hooks, state, actions, scores, evidence, *, combo, params):
    ordinary_contact_q = params.combo198_cross80_price / 3.0
    result = dict(scores)
    audit = {"actions": {}, "ordinary_contact_q_per_7_points": ordinary_contact_q}
    eligible = {action["action_id"]: action for action in actions}
    cross_actions = combo.get("actions", {})
    for action_id, score in scores.items():
        action = eligible.get(action_id, {})
        note = {
            "solo_mei_status": "outside_first_year_training",
            "solo_mei_delta_q": 0.0,
            "manual_mei_bonus_q_retained": 0.0,
            "ordinary_contact_delta_q": 0.0,
            "ordinary_contacts": [],
        }
        audit["actions"][action_id] = note
        if state.get("year") != 1 or action.get("kind") != "train":
            continue
        people = action.get("participants") or []
        detail = evidence.get(action_id) or {}
        components = detail.get("components") or {}
        phase_q = hooks.finite(components.get("mei_phase")) or 0.0
        solo = hooks._solo_mei_status(action, people)
        cross = (cross_actions.get(action_id) or {}).get("cross80") or {}
        preference = hooks.finite((detail.get("preferences") or {}).get("bond"))
        cards = hooks._ordinary_contacts(action, people, cross, preference, ordinary_contact_q=ordinary_contact_q)
        note.update(
            solo_mei_status=solo,
            solo_mei_delta_q=-phase_q if solo == "confirmed_solo_mei" else 0.0,
            manual_mei_bonus_q_retained=hooks.finite(components.get("mei_bonus")) or 0.0,
            ordinary_contacts=cards,
            ordinary_contact_delta_q=sum(card["delta_q"] for card in cards),
        )
        result[action_id] = score + note["solo_mei_delta_q"] + note["ordinary_contact_delta_q"]
    return result, audit


def _ready_count_for_close(hooks, state, preview):
    from core.auto_trainer.larc_ss_deadline import _current_full, _run_id

    run_id = _run_id(state, None)
    context = state.scenario_state
    packets = (
        preview,
        context.get("larc_ss_preview"),
        context.get("larc_ss_entry"),
        context.get(hooks.NONFULL_ENTRY),
    )
    ready = {packet["ready_count"] for packet in packets if _current_full(packet, run_id, state.turn) is not None}
    return next(iter(ready)) if len(ready) == 1 else None


def _reprice_close(hooks, state, actions, scores, *, selected, preferences, ss_preview=None, params):
    completion_q = params.year1_coefficients[hooks.EFFECTS.index("charge")] / 10.0
    ready = hooks._ready_count_for_close(state, ss_preview)
    note = {"ready": ready, "actions": {}, "price_q": completion_q}
    if not selected.startswith("train:") or ready is None or ready >= 5:
        return scores, note

    result = dict(scores)
    charge_preference = hooks._preferences(preferences)["charge"]
    for action in actions:
        if action["kind"] != "train":
            continue
        key = action["action_id"]
        new_full = hooks._charge_bounds(action)["lower"]
        failure = hooks._failure(action)
        q = completion_q * (1 - failure) * charge_preference if failure is not None and ready + new_full >= 5 else 0.0
        result[key] += q
        note["actions"][key] = {"known_new_full": new_full, "completion_q": q}
    return result, note
