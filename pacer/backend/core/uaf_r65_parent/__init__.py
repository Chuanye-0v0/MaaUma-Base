# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Isolated UAF transfer candidate (`Reserve` / `GaugeUE`).

Zero external worktree dependencies. Offline validation package compatible with `pacer/backend/core/uaf_local_strategy/`.

Public entrypoints:
- `choose(obs, role='parent', risk_limit=28, variant=None, dynamic_risk=True) -> int`
- `decide(obs, role='parent', risk_limit=28, variant=None, dynamic_risk=True) -> dict`
  (directly matches `uaf_cn/policy.py::_score_w1` return structure!)

Role aliases:
- `'parent'` -> parent strategy (default variant: `'GaugeUE'`; also supports `'Gauge'`, `'GaugeSafe'`, `'Route'`)
- `'ace'`, `'short_mile'`, `'mid_long'`, `'race'` -> ace strategy (default variant: `'Reserve'`; also supports `'Vote'`)
"""
from __future__ import annotations

from . import uaf_r2
from . import ace_reserve as _ace_reserve
from . import parent_gauge_ue as _parent_gauge_ue

VERSION = "UAF-R6.5-Parent-Lab-20261228"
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


def choose(
    obs: dict,
    role: str = "parent",
    risk_limit: int = 28,
    variant: str | None = None,
    dynamic_risk: bool = True,
) -> int:
    """Select one legal action index (`0..51`) without mutating caller's `obs`."""
    norm_role = _normalize_role(role)
    if type(risk_limit) is not int or not 0 <= risk_limit <= 100:
        raise ValueError("integer risk cap required")
    default_var = "GaugeUE" if norm_role == "parent" else "Reserve"
    used_var = variant or default_var

    o = _normalize_obs(obs, norm_role)
    # The last optional parent workout has no subsequent training day.
    # Apply the user's original maximum; risk is explicitly priced on each eligible option.
    final_menu = False
    if norm_role == "parent" and used_var == "GaugeUE" and o["turn"] == 76:
        from . import ura_parent
        final_menu = ura_parent.ready(o)
    if dynamic_risk and risk_limit > 10 and not final_menu:
        o = _apply_dynamic_risk(o, base_cap=10, burst_cap=risk_limit, role=norm_role)
    else:
        kept = {
            idx: z
            for idx, z in o["options"].items()
            if 0 <= idx < 50 and o["mask"][idx] and z.get("fail", 0) <= risk_limit
        }
        for idx in range(50):
            if o["mask"][idx] and idx not in kept:
                o["mask"][idx] = False
        o["options"] = kept

    # Safety fallback if options is empty and rest/outing is legal
    if not o["options"]:
        if o["mask"][51]:
            return 51
        if o["mask"][50]:
            return 50
        raise ValueError("No legal actions remaining on board")

    if any(o["mask"][52:]) or (o["mask"][51] and o["actions"][51] != "ryoka_outing"):
        raise ValueError("expected a scheduled training menu with optional Ryoka outing")
    if norm_role == "ace":
        if used_var == "Vote":
            pick = uaf_r2.choose(o, norm_role, risk_limit)
        elif used_var in _ace_reserve.ARMS:
            pick = _ace_reserve.choose(o, risk_limit, used_var, None)
        else:
            raise ValueError(f"Unsupported ace variant: {used_var!r}")
    else:
        if used_var == "Route":
            pick = uaf_r2.choose(o, norm_role, risk_limit)
        elif used_var in _parent_gauge_ue.ARMS:
            if used_var == "GaugeUE":
                _parent_gauge_ue.validate(o)
                ref = None
            else:
                ref = uaf_r2.choose(o, norm_role, risk_limit)
            pick = _parent_gauge_ue.choose(o, risk_limit, used_var, ref)
        else:
            raise ValueError(f"Unsupported parent variant: {used_var!r}")

    if pick in (50, 51) and not o["mask"][pick] and not any(o["mask"][50:52]):
        # A legacy scorer assumes recovery is always available. Resolve
        # this exceptional case on the same already filtered menu.
        pick = uaf_r2.uaf_pair.choose(o, norm_role, risk_limit)
    if (norm_role, used_var) in (("ace", "Reserve"), ("parent", "GaugeUE")):
        from . import transfer
        pick = transfer.choose(o, norm_role, pick, risk_limit)
        if norm_role == "parent":
            from . import changes, senior
            pick = changes.pick(o, pick)
            pick = senior.pick(o, pick, risk_limit)
            from . import parent_pace
            pick = parent_pace.choose(o, pick, risk_limit)
            if 48 <= o["turn"] < 72:
                from . import meet_trade
                pick = meet_trade.resolve(o, pick)
            if o["turn"] in (74, 76):
                from . import ura_parent
                pick = ura_parent.choose(o, pick, risk_limit)
            if o["turn"] in (72, 74) and pick < 50:
                from . import workout_price
                pick = workout_price.improve(o, pick, risk_limit)
            if 12 <= o['turn'] <= 74:
                from . import parent_choices
                pick = parent_choices.choose(o, pick, risk_limit)
    if type(pick) is not int or not 0 <= pick < 52 or not o["mask"][pick]:
        raise ValueError(f"Strategy returned illegal action index {pick!r}")
    return pick


def decide(
    obs: dict,
    role: str = "parent",
    risk_limit: int = 28,
    variant: str | None = None,
    dynamic_risk: bool = True,
) -> dict:
    """Drop-in wrapper matching `uaf_cn/policy.py::_score_w1` return dict."""
    norm_role = _normalize_role(role)
    used_var = variant or ("GaugeUE" if norm_role == "parent" else "Reserve")
    pick = choose(obs, role=norm_role, risk_limit=risk_limit, variant=used_var, dynamic_risk=dynamic_risk)
    actions = obs.get("actions") or [str(i) for i in range(54)]
    act_name = actions[pick]
    return {
        "pick": pick,
        "action": act_name,
        "role": norm_role,
        "variant": used_var,
        "version": VERSION,
        "dynamic_risk": bool(dynamic_risk),
        "risk_limit": int(risk_limit),
        "choices": [{"index": pick, "action": act_name, "total": 1.0}],
    }

# Optional event entry point, independent from the course selector.
from .meal import choose_meal
