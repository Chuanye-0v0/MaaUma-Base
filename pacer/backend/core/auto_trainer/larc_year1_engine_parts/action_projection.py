"""Assemble the canonical menu and action inventory."""
from __future__ import annotations


def project(hooks, state, goal, rows, *, ss_preview=None, win_policy=None, support_profile=None):
    """Return a canonical first-year menu without choosing or executing an action."""
    preview = hooks._mapping(ss_preview if ss_preview is not None else state.scenario_state.get("larc_ss_preview"))
    profile = hooks._declared_profile(state, support_profile)
    current = hooks._state_packet(state, goal, preview, profile)
    menu = {"state": current, "actions": [], "unknown": []}
    if current["year"] != 1 or state.screen != "training_menu":
        menu["unknown"].append("outside_verified_first_year_training_menu")
        return menu
    candidates = {candidate.training_type: candidate for candidate in state.training_options}
    pages, sightings = {}, hooks.defaultdict(set)
    for tab, candidate in candidates.items():
        observed, complete = hooks.training_rows(candidate) or ([], False)
        people = hooks._page_people(observed, state=state, candidate=candidate)
        pages[tab] = (people, complete)
        for person in people:
            if person["member_id"] is not None and person["charge_filled"] is not None:
                sightings[person["member_id"]].add(person["charge_filled"])
    inventory = {key: next(iter(values)) for key, values in sightings.items() if len(values) == 1}
    mei = [person for people, _ in pages.values() for person in people if person["role"] == "mei_support"]
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("action_id"), str):
            continue
        aid = row["action_id"]
        tab = row.get("training_type", aid.partition(":")[2]) if aid.startswith("train:") else None
        if tab not in hooks.ATTRIBUTES and aid.startswith("train:") and aid.partition(":")[2] in {"0", "1", "2", "3", "4"}:
            tab = hooks.ATTRIBUTES[int(aid.partition(":")[2])]
        kind = (
            "train"
            if aid.startswith("train:")
            else "ss"
            if aid == "ss"
            else "rest"
            if aid in {"rest", "rest.normal"}
            else "mei_outing"
            if aid == "mei_outing" or aid.startswith("outing.satake_mei.")
            else "outing"
            if aid in {"outing", "outing.normal"}
            else None
        )
        action = {
            "action_id": aid,
            "kind": kind,
            "tab": tab,
            "scorable": kind is not None,
            "direct": hooks._direct(),
            "direct_basis": "current_normal_action",
            "risk": {"failure_probability": None, "training_failure_percent": None, "ss_all_win_probability": None},
            "participants": None,
            "resource_effects": {"bond": [], "charge": []},
            "ss_effects": None,
            "training_mechanics": None,
            "sources": {},
            "unknown": [],
        }
        if kind == "train" and tab in candidates:
            hooks._training(current, candidates[tab], action, profile, pages[tab], inventory)
        elif kind == "ss":
            hooks._ss_action(current, action, preview, win_policy)
        elif kind in {"rest", "outing", "mei_outing"}:
            hooks._recovery(current, row, action, mei, profile)
        else:
            action["unknown"].append("current_action_details")
        menu["actions"].append(action)
    return menu
