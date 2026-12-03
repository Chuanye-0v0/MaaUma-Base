"""Project HP, mood and other effects of rest and outings."""
from __future__ import annotations


def _lower(hooks, value):
    return hooks._number(value[0]) if isinstance(value, (list, tuple)) and value else hooks._number(value)


def _heal(hooks, hp, points, cap=0):
    if hp["points"] is None or points is None:
        return None, None
    after, capacity = hooks.recover_points(hp["points"], hp["max_points"], points, cap)
    return after - hp["points"], after / capacity * 100 - hp["percent"]


def _mei_hp_distribution(hooks, effects):
    source = "current_mei_outing_effects"
    if "vitality_branches" in effects:
        branches = effects["vitality_branches"]
        if not isinstance(branches, (list, tuple)) or not branches:
            return None
    else:
        points = effects.get("vitality_points")
        if isinstance(points, (list, tuple)):
            if len(points) != 2 or hooks._number(points[0]) != hooks._number(points[1]):
                return None
            points = points[0]
        branches = [{"weight": 1.0, "hp_points": points}]
    resolved = []
    for branch in branches:
        branch = hooks._mapping(branch)
        weight = hooks._bounded(branch.get("weight"), 0, 1)
        points = hooks._number(branch.get("hp_points"))
        cap = hooks._number(branch.get("hp_cap_points", 0))
        if None in (weight, points, cap) or points < 0 or cap < 0:
            return None
        resolved.append({"weight": weight, "hp_points": points, "hp_cap_points": cap, "source": branch.get("source") or source})
    if not hooks.isclose(sum(branch["weight"] for branch in resolved), 1.0, abs_tol=1e-9, rel_tol=0.0):
        return None
    return {"branches": resolved, "source": source}


def _recovery(hooks, state, row, action, people, profile):
    kind, hp = action["kind"], state["vitality"]
    direct = hooks._direct(zero=True)
    action.update(direct=direct, participants=[], direct_basis="estimated_normal_recovery_reference")
    if kind == "rest":
        branches = [hooks._heal(hp, points) for points, _ in hooks.DOMESTIC_REST_REFERENCE]
        direct["hp_points"], direct["hp_percent_points"] = (
            sum(branch[i] * weight for branch, (_, weight) in zip(branches, hooks.DOMESTIC_REST_REFERENCE))
            if hp["points"] is not None
            else None
            for i in (0, 1)
        )
        action["risk"].update(failure_probability=0.0, failure_basis="rest_no_training_failure")
        action["sources"]["hp"] = "estimated_frozen_b_c1_domestic_rest_reference"
    elif kind == "outing":
        direct.update(mood=min(1, 5 - state["mood"]) if state["mood"] is not None else None, hp_points=None, hp_percent_points=None)
        action["sources"]["mood"] = "estimated_parent_ordinary_outing_one_level"
    else:
        effects = hooks._mapping(row.get("effects"))
        distribution = hooks._mei_hp_distribution(effects)
        if distribution is not None:
            action["hp_distribution"] = distribution
        if not effects:
            stage = action["action_id"].rsplit(".", 1)[-1]
            stage = int(stage) if stage in {"1", "2", "3", "4", "5"} else state["mei"]["next_stage"]
            if type(stage) is int and 1 <= stage <= 5:
                ref = hooks._mei_reference(profile)
                effects = hooks.outing_effects(stage, recovery_bonus=ref["recovery"], event_bonus=ref["event"])
                effects["support_effect_resolution"] = ref["resolution"]
        heal = hooks._lower(effects.get("vitality_points"))
        direct["hp_points"], direct["hp_percent_points"] = hooks._heal(hp, heal)
        stats = hooks._mapping(effects.get("stats"))
        direct["stats"] = {axis: hooks._lower(stats[axis]) if axis in stats else 0 if stats else None for axis in hooks.ATTRIBUTES}
        direct["mood"] = hooks._number(effects.get("mood_levels"))
        direct["bond_gain"] = hooks._number(effects.get("friend_bond"))
        if direct["mood"] is not None and state["mood"] is not None:
            direct["mood"] = min(5 - state["mood"], direct["mood"])
        mei = next((p for p in people if p["role"] == "mei_support"), None)
        if mei is None:
            mei = {
                "member_id": None,
                "support_slot": None,
                "role": "mei_support",
                "bond_points": None,
                "sources": {"bond_gain": "current_legal_mei_outing_reference"},
            }
        if direct["bond_gain"] is not None:
            action["resource_effects"]["bond"] = [hooks._bond(mei, direct["bond_gain"], 1.0, "fixed")]
        action["sources"].update(hp="estimated_normal_outing_effects", mei_effects=effects.get("support_effect_resolution"))
