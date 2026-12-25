# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Standalone UAF R3 Strategy Package (`Reserve` / `GaugeUE`).

Zero external worktree dependencies. Safe for direct drop-in into `pacer/backend/core/uaf_local_strategy/`.

Public entrypoints:
- `choose(obs, role='parent', risk_limit=28, variant=None, dynamic_risk=True) -> int`
- `decide(obs, role='parent', risk_limit=28, variant=None, dynamic_risk=True) -> dict`
  (directly matches `uaf_cn/policy.py::_score_w1` return structure!)

Role aliases:
- `'parent'` -> parent strategy (default variant: `'GaugeUE'`; also supports `'Gauge'`, `'GaugeSafe'`, `'Route'`)
- `'ace'`, `'short_mile'`, `'mid_long'`, `'race'` -> ace strategy (default variant: `'Reserve'`; also supports `'Vote'`)
"""
from __future__ import annotations

from copy import deepcopy

from . import uaf_r2
from . import ace_reserve as _ace_reserve
from . import parent_gauge_ue as _parent_gauge_ue

VERSION = "UAF-R3-20261225"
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
    if "last_nontrain" not in o:
        o["last_nontrain"] = False
    if "bad_skin" not in o:
        o["bad_skin"] = False
    if "races" not in o or o["races"] is None:
        o["races"] = []
    if "streak" not in o:
        o["streak"] = 0
    return o


def _apply_dynamic_risk(obs: dict, base_cap: int = 10, burst_cap: int = 28) -> dict:
    """Allow <= base_cap normally; unlock up to burst_cap ONLY for high-upside / emergency turns.

    High-upside / emergency burst triggers:
    - Blue or Red Heat active (`heat[0] > 0 or heat[1] > 0`)
    - Double rainbow or higher (`rainbow >= 2`)
    - Heavy raw gain + Pt turn (adjusted for >1200 display halving) >= 120
    - Major level surge (`net >= 32`, e.g., 4-5 link or post-rest +3)
    - Pre-meet gate rescue (<= 2 free days to next UAF meet and crosses threshold)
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

    kept: dict[int, dict] = {}
    for idx, z in orig_options.items():
        if idx >= 50 or not obs["mask"][idx]:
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
        crosses_gate = False
        if cut and free_to_meet <= 2:
            c = z.get("color", 0)
            row = levels[c]
            crosses_gate = any(x < cut <= x + y for x, y in zip(row, z.get("disc", (0,) * 5)))
        if (
            heat_on
            or z.get("rainbow", 0) >= 2
            or eff_gain >= 120.0
            or z.get("net", 0) >= 32
            or crosses_gate
        ):
            kept[idx] = z

    if not kept:
        can_rest = bool(obs["mask"][50] or obs["mask"][51])
        legal_orig = {
            idx: z for idx, z in orig_options.items() if idx < 50 and obs["mask"][idx]
        }
        if legal_orig and (not can_rest or all(z.get("fail", 0) > base_cap for z in legal_orig.values()) and obs.get("vital", 0) >= 55):
            min_f = min(z.get("fail", 0) for z in legal_orig.values())
            kept = {idx: z for idx, z in legal_orig.items() if z.get("fail", 0) == min_f}

    new_mask = list(obs["mask"])
    for idx in range(50):
        if new_mask[idx] and idx not in kept:
            new_mask[idx] = False
    obs["options"] = kept
    obs["mask"] = new_mask
    return obs


def choose(
    obs: dict,
    role: str = "parent",
    risk_limit: int = 28,
    variant: str | None = None,
    dynamic_risk: bool = True,
) -> int:
    """Select one legal action index (`0..51`) without mutating caller's `obs`."""
    norm_role = _normalize_role(role)
    default_var = "GaugeUE" if norm_role == "parent" else "Reserve"
    used_var = variant or default_var

    o = _normalize_obs(obs, norm_role)
    # Apply caller hard cap first, then optional dynamic burst filter
    if dynamic_risk and risk_limit > 10:
        o = _apply_dynamic_risk(o, base_cap=10, burst_cap=risk_limit)
    else:
        kept = {
            idx: z
            for idx, z in o["options"].items()
            if idx < 50 and o["mask"][idx] and z.get("fail", 0) <= risk_limit
        }
        if kept or (o["mask"][50] or o["mask"][51]):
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

    ref = uaf_r2.choose(o, norm_role, risk_limit)
    if norm_role == "ace":
        if used_var == "Vote":
            pick = ref
        elif used_var == "Reserve":
            pick = _ace_reserve.choose(o, risk_limit, "Reserve", ref)
        else:
            raise ValueError(f"Unsupported ace variant: {used_var!r}")
    else:
        if used_var == "Route":
            pick = ref
        elif used_var in _parent_gauge_ue.ARMS:
            pick = _parent_gauge_ue.choose(o, risk_limit, used_var, ref)
        else:
            raise ValueError(f"Unsupported parent variant: {used_var!r}")

    if type(pick) is not int or not 0 <= pick < 52 or not obs["mask"][pick]:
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
