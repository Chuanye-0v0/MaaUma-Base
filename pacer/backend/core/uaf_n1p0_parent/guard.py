# SPDX-License-Identifier: GPL-3.0-or-later
# Public normalization and risk limits retained from the local R4.1 rule package.
from __future__ import annotations
MEETS = (23, 35, 47, 59, 71)
_ACE_ALIASES = frozenset(("ace", "short_mile", "mid_long", "race"))
_PARENT_ALIASES = frozenset(("parent",))
_DUMMY_FRIEND = {
    "at": -1,
    "bond": 0,
    "stage": 0,
    "used": 5,
    "hp_scale": 1.0,
    "stat_scale": 1.0,
}


def _normalize_role(role: str) -> str:
    r = str(role).strip().lower()
    if r in _PARENT_ALIASES:
        return "parent"
    if r in _ACE_ALIASES:
        return "ace"
    raise ValueError(f"Unsupported role {role!r}; expected 'parent', 'ace', 'short_mile', or 'mid_long'")


def _normalize_obs(obs: dict, norm_role: str) -> dict:
    """Return a non-mutated copy of `obs` with safe defaults for live OCR bridges."""
    o = dict(obs)
    o["mask"] = list(obs["mask"])
    o["options"] = {int(k): dict(v) for k, v in obs.get("options", {}).items()}
    if o.get("friend") is None:
        o["friend"] = dict(_DUMMY_FRIEND)
    if norm_role == "parent":
        goals = set(o.get("goals", ()))
        fixed = set(o.get("fixed", ()))
        if "elective" not in o or o["elective"] is None:
            o["elective"] = sorted(goals - fixed)
        if not o.get("floor"):
            o["floor"] = [600, 600, 600, 600, 600]
        if not o.get("target"):
            o["target"] = [1100, 1100, 1100, 1100, 1100]
        if not o.get("weights"):
            o["weights"] = [1.0, 1.0, 1.0, 1.0, 1.0]
        if "unique" not in o or o["unique"] is None:
            t_cur = o["turn"]
            o["unique"] = 170 * (1 + sum(t_cur > d for d in (49, 53, 70)))
        if "skill_pt" not in o or o["skill_pt"] is None:
            o["skill_pt"] = 0
        if "virtual_pt" not in o:
            o["virtual_pt"] = 0
    if "heat" not in o or o["heat"] is None:
        o["heat"] = [0, 0, 0]
    if "uaf_wins" not in o or o["uaf_wins"] is None:
        o["uaf_wins"] = []
    elif any(type(n) is not int or not 0 <= n <= 15 for n in o["uaf_wins"]):
        o["uaf_wins"] = [n for n in o["uaf_wins"] if type(n) is int and 0 <= n <= 15]
    if "last_nontrain" not in o:
        o["last_nontrain"] = False
    if "bad_skin" not in o:
        o["bad_skin"] = False
    if "races" not in o or o["races"] is None:
        o["races"] = []
    if "streak" not in o:
        o["streak"] = 0
    return o


def _apply_dynamic_risk(obs: dict, base_cap: int = 10, burst_cap: int = 28,
                        role: str = "parent") -> dict:
    """Filter an integer-keyed public menu without reinstating rejected actions.

    A large level gain has value while building the first two parent colors,
    but is not an independent reason to risk a saturated row or a URA workout.
    """
    orig_options = obs.get("options", {})
    if not orig_options:
        return obs

    t = obs["turn"]
    meet = next((m for m in MEETS if m >= t), 77)
    cut = (meet // 12) * 10 if meet <= 71 else 0
    goals = set(obs.get("goals", ()))
    free_to_meet = sum(d not in goals for d in range(t, meet + 1)) if cut else 99
    heat = obs.get("heat", (0, 0, 0))
    heat_on = (heat[0] > 0) or (heat[1] > 0)
    stats = obs["stats"]
    levels = obs["levels"]
    colors = obs["colors"]
    total = sum(colors)
    won = sum(x >= cut for row in levels for x in row) if cut else 0

    kept: dict[int, dict] = {}
    for idx, z in orig_options.items():
        if not 0 <= idx < 50 or not obs["mask"][idx]:
            continue
        f = z.get("fail", 0)
        if f > burst_cap:
            continue
        if f <= base_cap:
            kept[idx] = z
            continue
        # Burst tier: base_cap < fail <= burst_cap
        gain = z.get("gain", (0, 0, 0, 0, 0))
        eff_gain = sum(
            gain[j] * (1.8 if stats[j] >= 1200 else 1.0) for j in range(5)
        ) + 0.6 * z.get("pt", 0)
        c = z["color"]
        net = z["net"]
        if t >= 72:
            progress = (role == "parent" and obs["vital"] >= 48 and net > 0
                        and colors[c] < 400 and (c == 0 or colors[c] >= colors[3-c]))
            if total < 1200 <= total + net or progress or eff_gain >= 115.0:
                kept[idx] = z
            continue
        scarce = colors[c] < 400 or won < 12
        crosses_gate = False
        if cut and free_to_meet <= 2:
            row = levels[c]
            crosses_gate = any(x < cut <= x + y for x, y in zip(row, z.get("disc", (0,) * 5)))
        if (
            heat_on
            or z.get("rainbow", 0) >= 2
            or eff_gain >= 120.0
            or (scarce and (net >= 32 or crosses_gate))
        ):
            kept[idx] = z

    new_mask = list(obs["mask"])
    for idx in range(50):
        if new_mask[idx] and idx not in kept:
            new_mask[idx] = False
    return dict(obs, options=kept, mask=new_mask)


