"""Project SS victory probabilities, member rewards and healing."""
from __future__ import annotations


def _member_probability(hooks, row, rates, guaranteed):
    if guaranteed or row.get("win_guaranteed") is True:
        return 1.0
    rate = rates.get(row.get("slot"), {})
    if rate.get("guaranteed") is True and rate.get("band") == "blue":
        return 1.0
    return hooks._bounded(row.get("success_probability", rate.get("success_probability")), 0, 1)


def _member_reward(hooks, raw, person):
    packet = hooks._mapping(raw.get("reward_on_member_success", raw.get("reward_on_success")))
    reward = hooks._delta_packet(packet)
    kind = person["reward_kind"]
    icon = hooks._mapping(raw.get("current_reward"))
    amount = hooks._number(icon.get("amount"))
    heal, cap = reward["hp_points"], reward["hp_cap_points"]
    if kind in {"energy", "energy_and_mood", "energy_and_cap"}:
        heal = amount if amount is not None else 20
        cap = 4 if kind == "energy_and_cap" else 0
    if kind == "energy_and_mood" and reward["mood"] is None:
        reward["mood"] = 1
    if kind == "adaptation_pt" and reward["adaptation_pt"] is None:
        reward["adaptation_pt"] = amount if amount is not None else 50
    if kind == "charm":
        reward["charm"] = True
    return reward, heal, cap


def _member_hp_on_success(kind, reward, heal, cap):
    if kind in {"adaptation_pt", "recharge", "skill_hint", "stat_gain", "skill_pt", "charm", "practice_good"}:
        heal, cap = 0, 0
    elif kind not in {"energy", "energy_and_mood", "energy_and_cap"} or heal < 0:
        return None
    for name, nominal in (("hp_points", heal), ("hp_cap_points", cap)):
        observed = reward[name]
        if observed is not None and not 0 <= observed <= nominal:
            return None
    return {"hp_points": heal, "hp_cap_points": cap, "source": "current_ss_reward_icon_and_frozen_recovery_rule"}


def _expected_healing(hooks, hp, fixed, members, independent):
    fixed_heal, fixed_cap = fixed["hp_points"], fixed["hp_cap_points"]
    known = [(p, heal or 0, cap or 0) for p, heal, cap in members if p is not None and (heal is not None or cap is not None)]
    if fixed_heal is None and fixed_cap is None and not known:
        return None, None, None
    certain = [row for row in known if row[0] == 1]
    heal, cap = (fixed_heal or 0) + sum(row[1] for row in certain), (fixed_cap or 0) + sum(row[2] for row in certain)
    uncertain = [row for row in known if 0 < row[0] < 1]
    if hp["points"] is None:
        return None, None, cap + sum(p * extra_cap for p, _, extra_cap in uncertain)
    if len(uncertain) <= 1 or independent:
        outcomes = []
        for hits in hooks.product((False, True), repeat=len(uncertain)):
            weight = hooks.prod(p if hit else 1 - p for hit, (p, _, _) in zip(hits, uncertain))
            applied = [row for hit, row in zip(hits, uncertain) if hit]
            h, c = heal + sum(row[1] for row in applied), cap + sum(row[2] for row in applied)
            outcomes.append((*hooks._heal(hp, h, c), c, weight))
        return tuple(sum(row[i] * row[3] for row in outcomes) for i in range(3))
    base_hp, base_percent = hooks._heal(hp, heal, cap)
    addition = max(p * (hooks._heal(hp, heal + h, cap + c)[0] - base_hp) for p, h, c in uncertain)
    return base_hp + addition, base_percent if addition == 0 else None, cap + sum(p * c for p, _, c in uncertain)


def _ss_action(hooks, state, action, preview, win_policy):
    accepted = preview.get("status") == "accepted" and preview.get("stage") == "preview" and preview.get("kind") in {"SS", "SSS"}
    if not accepted:
        action["unknown"].append("current_ss_preview")
        return
    victory = win_policy if isinstance(win_policy, dict) else preview.get("win_policy")
    if not isinstance(victory, dict):
        victory = hooks.ss_victory_evidence(preview)
    guaranteed = victory.get("guaranteed") is True
    count = preview.get("ready_count")
    observed = hooks._mapping(preview.get("participants_observation"))
    rows = observed.get("participants")
    rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    rates = {row.get("slot"): row for row in observed.get("win_rates") or [] if isinstance(row, dict)} if observed.get("win_rates_status") == "accepted" else {}
    all_win_p = 1.0 if guaranteed else hooks._bounded(victory.get("all_members_success_probability"), 0, 1)
    independent = victory.get("member_draw_model") == "independent_bernoulli_in_upstream_runSS"
    action["risk"].update(ss_all_win_probability=all_win_p, failure_probability=1 - all_win_p if all_win_p is not None else None)
    panel = hooks._delta_packet(preview.get("all_members_succeed_direct_rewards"))
    gains = hooks._mapping(preview.get("stats_gain"))
    if gains:
        panel["stats"] = hooks._vector(gains)
        panel["skill_pt"] = hooks._number(gains.get("skill_pt"))
    panel_ap = hooks._number(preview.get("adaptation_points_if_all_win"))
    if panel_ap is not None:
        panel["adaptation_pt"] = panel_ap
    fixed = hooks._delta_packet(preview.get("fixed_direct", preview.get("base_rewards")))
    from core.auto_trainer.larc_ss_visible import ss_adaptation_income_quote
    ap_quote = ss_adaptation_income_quote(preview)
    if fixed["adaptation_pt"] is None and ap_quote is not None:
        fixed["adaptation_pt"] = ap_quote["base_ap_reference"]
        action["sources"]["ss_base_ap"] = "reference_base_10_per_member_SS_or_SSS_not_wallet"
    if ap_quote is not None:
        action["sources"]["ss_ap_quote"] = ap_quote
    people, conditional, hp_members, charge, bonds = [], [], [], [], []
    seen = set()
    for index, raw in enumerate(rows):
        person = hooks._person(raw, ss=True)
        key = ("member", person["member_id"]) if person["member_id"] is not None else ("slot", raw.get("slot", index))
        if key in seen:
            continue
        seen.add(key)
        people.append(person)
        p = hooks._member_probability(raw, rates, guaranteed)
        reward, heal, cap = hooks._member_reward(raw, person)
        member = {"member_id": person["member_id"], "reward_kind": person["reward_kind"], "success_probability": p, "reward_on_success": reward}
        hp_on_success = hooks._member_hp_on_success(person["reward_kind"], reward, heal, cap)
        if hp_on_success is not None:
            member["hp_on_success"] = hp_on_success
        conditional.append(member)
        hp_members.append((p, heal, cap))
        if person["role"] == "support_card":
            bonds.append(hooks._bond(person, person["bond_gain"], 1.0, "fixed"))
        before = hooks._bounded(raw.get("charge_before", person["charge_filled"]), 0, 3)
        before = 3 if before is None else before
        without = hooks._bounded(raw.get("charge_after_without_member_reward"), 0, 3)
        without = 0 if without is None else without
        after = hooks._bounded(raw.get("charge_after_on_member_success"), 0, 3)
        if after is None and person["reward_kind"] is not None:
            after = 3 if person["reward_kind"] == "recharge" else 0
        refill = (after - without) * p if None not in (p, after) else None
        charge.append({
            "member_id": person["member_id"],
            "fixed_consumed_cells": before - without,
            "expected_net": without - before + (refill or 0),
            "basis": "known_fixed_and_conditional" if refill is not None else "known_clear_refill_unknown",
        })
    if type(count) is int and 0 <= len(people) < count <= 5:
        charge.append({
            "member_id": None,
            "fixed_consumed_cells": 3 * (count - len(people)),
            "expected_net": -3 * (count - len(people)),
            "basis": "estimated_known_group_count_unmatched_rewards",
        })
    complete = type(count) is int and len(people) == count
    expected = hooks._direct()
    known = [row for row in conditional if row["success_probability"] is not None]
    for key in ("skill_pt", "adaptation_pt"):
        values = [row["reward_on_success"][key] * row["success_probability"] for row in known if row["reward_on_success"][key] is not None]
        if fixed[key] is not None or values:
            expected[key] = (fixed[key] or 0) + sum(values)
    for axis in hooks.ATTRIBUTES:
        values = [row["reward_on_success"]["stats"][axis] * row["success_probability"] for row in known if row["reward_on_success"]["stats"][axis] is not None]
        base = fixed["stats"][axis]
        if base is not None or values:
            expected["stats"][axis] = (base or 0) + sum(values)
    expected["hp_points"], expected["hp_percent_points"], expected["hp_cap_points"] = hooks._expected_healing(
        state["vitality"], fixed, hp_members, independent
    )
    if guaranteed:
        expected.update({key: value for key, value in panel.items() if key != "stats" and value is not None})
        expected["stats"].update({key: value for key, value in panel["stats"].items() if value is not None})
    charm = [row["success_probability"] for row in known if row["reward_on_success"]["charm"] is True]
    action.update(
        direct=panel,
        direct_basis="current_ss_all_members_success_preview",
        participants=people,
        resource_partial=not complete,
        displayed_preview={"direct": panel, "scope": "all_members_win", "is_actual_receipt": False},
        ss_effects={
            "fixed_direct": fixed,
            "expected_direct": expected,
            "conditional_members": conditional,
            "complete_visible_group": complete,
            "independent_members": independent,
            "expected_charm_lower_bound": max(charm) if charm else None,
            "expected_charm_basis": "confirmed_current_member_success_probability_lower_bound" if charm else None,
        },
    )
    action["resource_effects"].update(bond=bonds, charge=charge)
    action["sources"]["ss_victory"] = victory.get("basis", "unknown")
    action["sources"]["ss_current_reward_effects"] = "estimated_visible_icon_rule_where_preview_not_supplied"
    if not complete:
        action["unknown"].append("ss_other_member_rewards")
    if not guaranteed and all_win_p is None:
        action["unknown"].append("ss_member_risk_or_fixed_panel_split")
