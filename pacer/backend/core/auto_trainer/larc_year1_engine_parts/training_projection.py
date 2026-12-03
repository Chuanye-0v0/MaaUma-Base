"""Project participants, training gains, bond and charge effects."""
from __future__ import annotations


def _person(hooks, raw, *, ss=False):
    identity, role = hooks._mapping(raw.get("identity")), hooks._mapping(raw.get("role"))
    name = identity.get("character_id") if identity.get("status") == "known" else None
    if name in {"1007", 1007}:
        name = "gold_ship"
    mei = name in {"satake_mei", "9043", 9043}
    kind = "mei_support" if mei else hooks.ROLE.get(role.get("kind"), role.get("kind")) if role.get("status") == "accepted" else None
    if (
        kind is None
        and identity.get("status") == "known"
        and identity.get("entity_kind") == "support_card"
        and identity.get("card_type") not in {None, "friend", "友人"}
    ):
        kind = "support_card"
    ref = hooks._mapping(raw.get("member_ref"))
    member = ref.get("member_id") if ref.get("status") == "accepted" else None
    bond = hooks._mapping(raw.get("bond"))
    points, ratio, bond_basis = None, None, "unknown"
    if bond.get("status") == "accepted":
        points = hooks._bounded(bond.get("bond_points"), 0, 100)
        ratio = hooks._bounded(bond.get("fill_ratio_estimate"), 0, 1)
        bond_basis = "confirmed_points" if points is not None else "estimated_visible_bond_bar"
        if points is None:
            points = 100 if bond.get("is_max") is True else ratio * 100 if ratio is not None else None
    charge = hooks.visible_charge(raw)
    reward = hooks._mapping(raw.get("current_reward") if ss else raw.get("ss_reward"))
    reward_kind = reward.get("kind") if reward.get("status") == "accepted" and reward.get("earned") is not True else None
    hint = hooks._mapping(raw.get("training_hint"))
    hint_reward = hooks._mapping(hint.get("reward_on_hint")) if hint.get("status") == "accepted" else {}
    gain = hooks._bounded(raw.get("bond_gain_regardless_member_success" if ss else "bond_gain_on_success_direct"), 0, 100)
    gain_basis = "known_direct_preview"
    if gain is None and kind in {"support_card", "mei_support"}:
        gain = 4 if kind == "mei_support" else 7
        gain_basis = "estimated_base_contact_no_unverified_charm"
    if gain is not None and points is not None:
        gain = min(gain, 100 - points)
    return {
        "member_id": member,
        "support_slot": raw.get("support_slot"),
        "role": kind,
        "character_id": "satake_mei" if mei else name,
        "identity_status": identity.get("status"),
        "card_id": identity.get("matched_card_id") if identity.get("status") == "known" else None,
        "bond_points": points,
        "bond_ratio": ratio,
        "bond_gain": gain,
        "charge_filled": charge[0] if charge is not None else None,
        "charge_capacity": 3 if charge is not None else None,
        "charge_gain": charge[1] if charge is not None else None,
        "hint": hint.get("present") if hint.get("status") == "accepted" else None,
        "hint_reward": hint_reward,
        "reward_kind": hooks.REWARD.get(reward_kind, reward_kind),
        "sources": {"bond": bond_basis, "bond_gain": gain_basis if gain is not None else "unknown"},
    }


def _bond(person, gain, probability, timing, *, before=None):
    before = person["bond_points"] if before is None else before
    threshold = {"support_card": 80, "mei_support": 60}.get(person["role"])
    effective = min(gain, max(0, threshold - before)) if None not in (gain, before, threshold) else None
    return {
        **{k: person[k] for k in ("member_id", "role", "support_slot")},
        "before_points": before,
        "gain_points": gain,
        "timing": timing,
        "threshold": threshold,
        "effective_gain_to_threshold": effective,
        "expected_gain_points": gain * probability if None not in (gain, probability) else None,
        "expected_effective_gain_to_threshold": effective * probability if None not in (effective, probability) else None,
        "basis": person["sources"]["bond_gain"],
    }


def _mei_reference(hooks, profile):
    run = profile.get("run_session_id") or "current_confirmed_mei"
    return hooks.resolve_mei_effects(profile or None, run, confirmed_outing=True)


def _training_mechanics(hooks, state, people, complete, success, profile, direct, inventory):
    unknown, bonds = [], []
    stats = dict.fromkeys(hooks.ATTRIBUTES, 0.0)
    pt, charge = 0.0, None
    hints = [p for p in people if p["role"] == "support_card" and p["hint"] is True]
    if hints:
        ambiguous = [p for p in people if p["role"] in {None, "support_card"} and p["hint"] is not False]
        pool = len(ambiguous) if complete else max(5, len(ambiguous))
        for person in hints:
            before, bond_gain = person["bond_points"], person["bond_gain"]
            after = min(100, before + bond_gain) if None not in (before, bond_gain) else None
            bond = hooks._bond(
                person,
                min(5, 100 - after) if after is not None else None,
                success / pool if success is not None else None,
                "additional_event",
                before=after,
            )
            bonds.append({**bond, "event_probability_given_training_success": 1 / pool, "basis": "estimated_hint_selection_lower_bound"})
            reward = person["hint_reward"]
            if reward:
                for axis, value in hooks._vector(reward.get("stats", reward.get("stats_display_gain"))).items():
                    if value is not None:
                        stats[axis] += value / pool
            else:
                unknown.append("hint_card_stat_and_proxy_effect")
    elif not complete or any(p["role"] in {None, "support_card"} and p["hint"] is not False for p in people):
        unknown.append("hint_pool")
    mei = next((p for p in people if p["role"] == "mei_support"), None)
    stage = state["mei"]["contact_stage"] if mei is not None else "no_visible_mei" if complete else "mei_presence_unknown"
    info = {"status": stage or "mei_contact_stage_unknown"}
    if mei is not None and stage in {"first_contact", "subsequent_proc"}:
        mood = state["mood"]
        mood_room = min(1, 5 - mood) if mood is not None else None
        prob = 1.0 if stage == "first_contact" else 0.4
        if stage == "first_contact":
            ref = hooks._mei_reference(profile)
            bonus = ref["event"]
            guts, pt = 15 * (100 + bonus) // 100, 5 * (100 + bonus) // 100
            info.update(raw_guts=guts, spendable_pt=pt, mood_gain=mood_room, extra_charge=None, reference=ref["resolution"])
        else:
            priority = [p for p in people if p["charge_filled"] is not None and p["charge_filled"] + p["charge_gain"] < 3]
            current_ids = {p["member_id"] for p in people if p["member_id"] is not None}
            possible_overlap = sum(p["member_id"] is None and p["role"] != "mei_support" for p in people)
            outside = sum(member not in current_ids and cells < 3 for member, cells in inventory.items())
            outside = max(0, outside - possible_overlap) if complete else 0
            cells_floor = len(priority) + min(max(0, 5 - len(priority)), outside)
            charge = prob * cells_floor * success if success is not None else None
            guts, pt = 3 * prob, 3 * prob
            info.update(
                raw_guts_if_proc=3,
                spendable_pt_if_proc=3,
                mood_probability_if_proc=0.1,
                expected_mood_given_training_success=0.04 * mood_room if mood_room is not None else None,
                extra_charge={
                    "known_current_priority_count": len(priority),
                    "known_outside_draw_floor": outside,
                    "outside_pool_complete": len(inventory) == 15 and complete and possible_overlap == 0,
                },
            )
            if not info["extra_charge"]["outside_pool_complete"]:
                unknown.append("mei_outside_draw_roster")
        current_guts, direct_guts = state["stats"]["guts"], direct["stats"]["guts"]
        room_for_raw = 1200 - current_guts - (200 if direct_guts is None else direct_guts) if current_guts is not None else None
        if room_for_raw is not None and room_for_raw >= stats["guts"] + (guts if stage == "first_contact" else 3):
            stats["guts"] += guts
        else:
            if stats["guts"] == 0:
                stats["guts"] = None
            unknown.append("mei_guts_raw_display_conversion")
        before, bond_gain = mei["bond_points"], mei["bond_gain"]
        after = min(100, before + bond_gain) if None not in (before, bond_gain) else None
        bond = hooks._bond(
            mei,
            min(10 if stage == "first_contact" else 7, 100 - after) if after is not None else None,
            prob * success if success is not None else None,
            "additional_event",
            before=after,
        )
        bonds.append({**bond, "event_probability_given_training_success": prob, "basis": "estimated_pinned_mei_event"})
        info.update(event_probability_given_training_success=prob, stage_basis=state["mei"]["contact_basis"])
    elif stage != "no_visible_mei":
        unknown.append("mei_current_event")
    return {
        "mei": info,
        "hint": {"status": "estimated_current_hint_bond" if hints else "no_confirmed_hint_card"},
        "additional_bond": bonds,
        "additional_stats_given_training_success": stats,
        "known_additional_skill_pt_given_training_success": pt,
        "known_expected_additional_charge_net": charge,
        "unknown_effects": unknown,
        "basis": "current_visible_mechanics_reference",
        "cn_verified": False,
    }


def _training(hooks, state, candidate, action, profile, page, inventory):
    evidence = hooks.gain_evidence(candidate)
    gains = {key: value for key, value in candidate.stats_gain.items() if key not in evidence["unverified_used_attributes"]}
    failure = hooks._bounded(candidate.failure_rate, 0, 100)
    success = 1 - failure / 100 if failure is not None else None
    action["risk"].update(training_failure_percent=failure, failure_probability=failure / 100 if failure is not None else None)
    hp = state["vitality"]
    larc = hooks._mapping(candidate.scenario_mechanics.get("larc"))
    preview = hooks._mapping(larc.get("vitality_preview"))
    if hooks.accepted_preview(preview) and preview.get("training_type", candidate.training_type) == candidate.training_type:
        percent = preview["delta_percent"]
        delta, source = percent * hp["max_points"] / 100, "visible_bar_delta_and_" + state["sources"]["vitality_capacity"]
    else:
        delta = hooks._number(candidate.vitality_delta)
        source = "current_vitality_delta_points" if delta is not None else "estimated_parent_training_cost"
        if delta is None:
            delta = 5 if candidate.training_type == "wisdom" else -20
        if hp["points"] is not None:
            delta = min(hp["max_points"] - hp["points"], max(-hp["points"], delta))
        percent = delta * 100 / hp["max_points"]
    action["direct"].update(
        stats=hooks._vector(gains),
        skill_pt=hooks._number(gains.get("skill_pt")),
        adaptation_pt=hooks._number(larc.get("adaptation_pt_gain")),
        hp_points=delta,
        hp_percent_points=percent,
    )
    action["sources"].update(hp=source, stats="current_training_numeric_columns", risk="current_training_failure_rate")
    people, complete = page
    action.update(
        participants=people,
        resource_partial=not complete,
        training_mechanics=hooks._training_mechanics(state, people, complete, success, profile, action["direct"], inventory),
    )
    packet = hooks._mapping(larc.get("training_participants"))
    count = packet.get("visible_portrait_count")
    if (
        complete
        and packet.get("schema_version") == "larc_training_participants.v1"
        and packet.get("training_type") == candidate.training_type
        and type(count) is int
        and len(people) <= count <= 5
        and count == len(packet["participants"])
    ):
        action["participant_count"] = count
        action["sources"]["participant_count"] = "current_verified_training_lane"
    action["resource_effects"]["bond"] = [
        hooks._bond(p, p["bond_gain"], success, "training_success") for p in people if p["role"] in {"support_card", "mei_support"}
    ]
    action["resource_effects"]["charge"] = [
        {
            "member_id": p["member_id"],
            "before_cells": p["charge_filled"],
            "gain_cells": p["charge_gain"],
            "expected_net": p["charge_gain"] * success if success is not None else None,
            "basis": p.get("sources", {}).get("charge_basis", "current_visible_net_cells"),
        }
        for p in people
        if p["charge_gain"] is not None
    ]


def _page_people(hooks, rows, *, state=None, candidate=None):
    people, seen = [], {}
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        person = hooks._person(raw)
        if state is not None and candidate is not None:
            resolved = hooks.effective_domestic_charge(raw, state=state, tab_participants=rows, candidate=candidate)
            if resolved is not None:
                filled, net, basis = resolved
                person.update(charge_filled=filled, charge_capacity=3, charge_gain=net)
                person["sources"]["charge_basis"] = "current_visible_net_cells" if basis == "observed" else basis
        key = ("mei",) if person["role"] == "mei_support" else ("member", person["member_id"]) if person["member_id"] is not None else None
        if key is not None and key in seen:
            previous = seen[key]
            for field, value in person.items():
                if previous.get(field) is None:
                    previous[field] = value
            continue
        if key is not None:
            seen[key] = person
        people.append(person)
    return people
