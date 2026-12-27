# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF R4. R3 Reserve on ordinary stamina targets, incremental short/mile bids.

The upstream workout menu is formed only once. Camp forecasts compare the
same current-board workout with the permitted recovery. World simulation
and all scheduled race execution are owned by the caller.
"""
from __future__ import annotations

import math
from . import ace_sprint as sprint
from .uaf_r2 import uaf_pair
from .uaf_r2.ace import candidate as VA
from .uaf_r2.uaf_pair.w2._w1 import validate as validate_board

ARMS = ("Reserve",)


def _uaf_progress(o: dict, cut: int, opt: dict) -> tuple[int, int]:
    levels = o["levels"][opt["color"]]
    cov = sum(x < cut <= x + y for x, y in zip(levels, opt["disc"]))
    sh = sum(min(max(0, cut - x), y) for x, y in zip(levels, opt["disc"]))
    return cov, sh


def _build_menu(o: dict, cap: int) -> VA.Menu:
    # CashIn always ranks the same training rows as Menu.raw. camp_offer
    # uses the best training row even if CashIn picked a recovery. Ask it
    # to compute that row directly, avoiding two full prior votes.
    validate_board(o)
    return VA.Menu(o, cap, 50)


def choose(o: dict, cap: int, arm: str, original: int | None) -> int:
    if arm not in ARMS:
        raise ValueError(arm)
    special = sprint.short_mile(o)
    policy = sprint.plan(o) if special else None
    if not o["options"] or not 24 <= o["turn"] < 72:
        b = original if original is not None else uaf_pair.choose(o, "ace", cap)
        if special and o["turn"] >= 72:
            return sprint.finish_window(o, b, policy)
        return b

    # CashIn + Vote and Reserve share exactly one current-board menu.
    e = _build_menu(o, cap)
    if original is None:
        original = e.pick("Vote")
    b = _reserve(o, e, original)
    return sprint.rerank(e, b, policy) if special else b


def _reserve(o, e, original):
    min_p0 = min(e.attr.prob0)
    jp0 = math.prod(e.attr.prob0)
    jp1 = math.prod(e.attr.prob1)
    camp_surplus = (jp0 >= 0.84 and jp1 >= 0.08) or (min_p0 >= 0.90 and jp1 >= 0.05)
    pt_surplus = jp0 >= 0.86 and jp1 >= 0.10

    if not camp_surplus and not pt_surplus:
        return original

    best = max(e.z, key=e.reach.get)
    gap = e.reach[best] - e.reach[e.rest]
    margin = gap
    if e.rebate:
        margin = e.rebate["forecast"] + 0.55 * (gap - e.rebate["price"])

    p = e.rebate.get("position", 9) if e.rebate else 9
    rescued_camp = False
    if camp_surplus and 0 <= p <= 3 and margin < 0 and gap >= 0:
        zb = e.z[best]
        if zb["fail"] == 0:
            face = sum(zb["gain"]) + 0.55 * zb["pt"]
            friend_heal = 3 if (e.f and e.f["stage"] > 0 and e.f["at"] == zb["slot"]) else 0
            h_after = e.h + zb["hp"] + friend_heal
            ryoka_next = (
                p == 3 and e.h >= 60 and e.f and e.f["stage"] >= 2 and e.f["used"] < 5
            )
            if h_after >= 48 or ryoka_next:
                if (
                    (e.hits[1] > 0 and (gap >= 12.0 or face >= 92.0))
                    or gap >= 24.0
                    or face >= 112.0
                    or (p == 3 and gap >= 12.0)
                ):
                    rescued_camp = True

    if not rescued_camp:
        if original >= 50:
            return original
        b = original
    else:
        b = e.choose_training("Vote")

    if pt_surplus:
        values = e.scores()
        fc = e.quote("floor", b)
        tc = e.quote("target", b)
        cov_b, sh_b = _uaf_progress(o, e.cut, e.z[b])
        prices = {i: values[i][:3] for i in e.z}
        top = [max(col) for col in zip(*prices.values())]

        def regret(i: int) -> float:
            return max(t - v for t, v in zip(top, prices[i]))

        init_reg = regret(b)

        def advance(i: int) -> float:
            if i == b:
                return 0.0
            zi = e.z[i]
            if zi["fail"] > 0 or zi["fail"] > e.z[b]["fail"]:
                return -1e9
            if e.base.left > 0:
                cov_i, sh_i = _uaf_progress(o, e.cut, zi)
                if cov_i < cov_b or sh_i < sh_b:
                    return -1e9
            if e.quote("floor", i) > fc + 1e-4 or e.quote("target", i) > tc + 0.035:
                return -1e9
            return min(18.0, 1.30 * (values[i][3] - values[b][3])) + init_reg - regret(i)

        b = max([b, *e.z], key=advance)

    return b


def describe(o: dict, cap: int, arm: str, original: int) -> dict:
    """Offline diagnostic snapshot on a single public board."""
    if not o["options"] or not 24 <= o["turn"] < 72:
        return {}
    e = _build_menu(o, cap)
    pick = choose(o, cap, arm, original)
    offers = e.scores()
    acts = sorted({original, pick, *list(o["options"])[:5]})
    return dict(
        turn=o["turn"],
        vital=o["vital"],
        consults=o["consults"],
        prob0=[round(x, 4) for x in e.attr.prob0],
        prob1=[round(x, 4) for x in e.attr.prob1],
        joint_prob0=round(math.prod(e.attr.prob0), 4),
        joint_prob1=round(math.prod(e.attr.prob1), 4),
        camp=e.rebate,
        original=original,
        choice=pick,
        quotes=[
            dict(
                i=i,
                reach=round(e.reach[i], 3),
                offer=[round(x, 3) for x in offers[i]] if i in offers else None,
                floor_courses=round(e.quote("floor", i), 4) if i < 50 else None,
                target_courses=round(e.quote("target", i), 4) if i < 50 else None,
            )
            for i in acts
            if i in e.reach
        ],
    )
