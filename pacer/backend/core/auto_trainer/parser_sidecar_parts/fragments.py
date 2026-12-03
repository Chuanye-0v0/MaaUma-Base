"""Reconcile Grand Masters fragment production and inventory across training tabs."""
from __future__ import annotations

from typing import Any


def _canonicalize_fragment_production(
    hooks,
    scenario_mechanics: dict[str, Any],
) -> dict[str, Any]:
    grand_masters = scenario_mechanics.get("grand_masters")
    if not isinstance(grand_masters, dict):
        return scenario_mechanics
    production = grand_masters.get("production")
    if isinstance(production, str):
        grand_masters["production"] = hooks._FRAGMENT_PRODUCTION_ALIASES.get(
            production,
            production,
        )
    return scenario_mechanics


def _aggregate_grand_masters_fragment_layers(hooks, options: list[dict[str, Any]]) -> None:
    """Attach one turn-global inventory and one per-tab prospective output.

    A slot enters inventory only when every captured tab independently calls it
    filled.  This prevents the selected card's changing fourth tile from being
    promoted into the shared table.
    """
    if len(options) != len(hooks.TRAINING_TYPES) or {option.get("training_type") for option in options} != set(hooks.TRAINING_TYPES):
        for option in options:
            gm = option.get("scenario_mechanics", {}).get("grand_masters")
            if isinstance(gm, dict):
                gm["fragment_inventory"] = {"capacity": 8, "filled_slots": None, "slots": [], "status": "abstain", "reason": "incomplete_or_duplicate_five_tab_group"}
        return
    mechanics = [
        option.get("scenario_mechanics", {}).get("grand_masters")
        for option in options
        if isinstance(option.get("scenario_mechanics"), dict)
    ]
    if not mechanics or not all(isinstance(item, dict) for item in mechanics):
        return
    slot_lists = [item.get("inventory_state", {}).get("evidence", {}).get("slots", []) for item in mechanics]
    stable_slots: list[dict[str, Any]] = []
    incomplete = False
    for index in range(8):
        observed = [slots[index] for slots in slot_lists if isinstance(slots, list) and len(slots) > index]
        if not observed:
            incomplete = True
            continue
        if len(observed) != len(options):
            incomplete = True
            continue
        stable_state = hooks._stable_fragment_slot_state(observed)
        if stable_state is None:
            incomplete = True
            continue
        if stable_state == "filled":
            stable_slots.append(
                {
                    "slot": index,
                    "color": "unknown",
                    "kind": "unknown",
                    "status": "stable_slot_class",
                    "evidence": {"observations": len(observed)},
                }
            )
    effect_values = [
        True if item.get("wisdom_effect_active") is True or item.get("state") == "effect_active"
        else False if item.get("wisdom_effect_active") is False
        else None
        for item in mechanics
    ]
    effect_active = True if all(value is True for value in effect_values) else False if all(value is False for value in effect_values) else None
    inventory = {"capacity": 8, "filled_slots": None if incomplete else len(stable_slots), "slots": stable_slots, "status": "partial" if incomplete else "accepted_cross_tab_stable"}
    if effect_active is True and inventory["filled_slots"] != inventory["capacity"]:
        inventory = {
            **inventory,
            "filled_slots": None,
            "status": "partial",
            "reason": "effect_active_inventory_not_complete",
        }
    for option, gm in zip(options, mechanics):
        gm["fragment_inventory"] = dict(inventory)
        gm["wisdom_effect_active"] = effect_active
        output = gm.get("prospective_fragment_output")
        if inventory["filled_slots"] == 8:
            gm["prospective_fragment_output"] = {"status": "abstain", "reason": "inventory_full_no_observed_new_output"}
        elif isinstance(output, dict):
            color, count, kind = output.get("color"), output.get("count"), output.get("kind")
            if color and isinstance(count, int) and not kind:
                gm["prospective_fragment_output"] = {**output, "kind": "unknown", "status": "partial"}
            elif output.get("status") in {"accepted", "partial", "abstain"}:
                gm["prospective_fragment_output"] = dict(output)
            else:
                gm["prospective_fragment_output"] = {"status": "abstain", "reason": "invalid_prospective_structure"}
        else:
            gm["prospective_fragment_output"] = {"status": "abstain", "reason": "no_nonlegacy_prospective_output"}


def _stable_fragment_slot_state(observed: list[dict[str, Any]]) -> str | None:
    """Return a conservative cross-tab occupancy class for one fixed slot.

    Template filenames are candidate evidence only; different source templates
    may represent the same occupancy.  An abstained page participates only
    when its candidate class and quality bounds agree across all five pages.
    """
    states: list[str] = []
    for slot in observed:
        declared = slot.get("state")
        if declared in {"filled", "empty"} and not slot.get("abstained"):
            states.append(declared)
            continue
        evidence = slot.get("evidence")
        if not isinstance(evidence, dict):
            return None
        template = str(evidence.get("template") or "")
        best_score = evidence.get("best_score")
        coverage = evidence.get("coverage")
        if not isinstance(best_score, (int, float)) or not isinstance(coverage, (int, float)):
            return None
        if best_score > 0.16 or coverage < 0.8:
            return None
        if "fragment_slot_filled_" in template:
            states.append("filled")
        elif "fragment_slot_empty_" in template:
            # Filled artwork can be closer to an empty template when its icon
            # differs from the available fixtures.  The lower coverage is a
            # second, pixel-derived occupancy signal and must agree on all tabs.
            states.append("filled" if coverage < 0.895 else "empty")
        else:
            return None
    return states[0] if states and len(set(states)) == 1 else None
