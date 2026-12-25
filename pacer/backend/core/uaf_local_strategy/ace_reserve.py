# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 战马 R3 锁定候选（Reserve）。

全部计算仅读取当手公开盘面 `o` 与风险上限 `cap`，逐手无状态构造，不保存跨手缓存，
不接触任何角色编号、支援卡编号、单元名、种子或宿主引擎对象。

核心诊断与机制（相对 R2 基线 `Vote`）：
1. **为何在紧负荷主组（`q28`/`q09`）严禁盲目恢复双合宿四练**：
   UAF 夏合宿不把设施直拉 Lv5（仅提供 +10% 连携倍率），而合宿内休息固定回 +40 体力（不溢出）且附带下回合 +3 休赛补正；
   在 `9%` 风险上限（`q09`）下，合宿内勉强硬练把体力压到 45 以下会导致次日非智训练全被风险掩码锁死，且亏掉出营后第三年 Lv5 设施高产回合。
   消融反例 `AX_naive_camp4` 在主组多拿 +21 局双四练，却导致 `u -59.22`、`floor -6`、`Pt -22.6`、`B5 -7.32`。
2. **`CAMP_WEIGHTS` 的余量盲区修正（余量门控防锁死合宿救援）**：
   `Vote` 的 45 维 `CAMP_WEIGHTS` 在高耐力负荷主组上拟合，完全不含五维完工余量特征，第三年合宿截距固定为 `-24.35`（`-14.62 - 9.73`），
   导致五维底线已稳的高余量盘面（如 `road` 顺风局与 `power`/`flower` 迁移盘面）在合宿内过度睡掉 `0%` 失败高收益课。
   `Reserve` 仅在公开完工估计满足五维联合过底线概率 `jp0 >= 0.84` 且五维目标联合余量 `jp1 >= 0.08`（或单项最弱底线概率 `min_p0 >= 0.90`）、
   当手最优课 `0%` 失败、且练后体力 `h_after >= 48`（严防次日 9% 风险掩码锁死，或合宿末手 `p == 3` 可接友人出行）时，救援被 `CAMP_WEIGHTS` 误杀的合宿课。
3. **零风险、不伤大赛门控与底线课数的可花 Pt 收割**：
   当训练已确定且盘面具备余量（`jp0 >= 0.86` 且 `jp1 >= 0.10`）时，仅在 `0%` 失败、不降低当届 UAF 过线覆盖度与有效缺口缩减量、
   且不增加 `floor`（`+1e-4`）与 `target`（`+0.035` 课）预计补课量的前提下，用 `SURPLUS` 净现金分微调高可花 Pt 训练。
"""
from __future__ import annotations

import math
from .uaf_r2 import uaf_pair
from .uaf_r2.ace import candidate as VA, incumbent as IA

ARMS = ("Reserve",)


def _uaf_progress(o: dict, cut: int, opt: dict) -> tuple[int, int]:
    levels = o["levels"][opt["color"]]
    cov = sum(x < cut <= x + y for x, y in zip(levels, opt["disc"]))
    sh = sum(min(max(0, cut - x), y) for x, y in zip(levels, opt["disc"]))
    return cov, sh


def _build_menu(o: dict, cap: int) -> VA.Menu:
    # Reconstruct exact R2 upstream CashIn action `old` expected by `VA.Menu` / `camp_offer`.
    seed_act = uaf_pair.choose(o, "ace", cap)
    old = IA.choose(o, cap, "CashIn", seed_act)
    return VA.Menu(o, cap, old)


def choose(o: dict, cap: int, arm: str, original: int) -> int:
    if arm not in ARMS:
        raise ValueError(arm)
    if not o["options"] or not 24 <= o["turn"] < 72:
        return original

    e = _build_menu(o, cap)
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
