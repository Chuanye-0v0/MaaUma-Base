# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 种马 `2+1+3` 赛程与全链路冲 UE 候选（Gauge / GaugeUE）。

独立公开策略模块。
全部计算仅读取当手公开盘面 `o` 与风险上限 `cap`，逐手无状态构造，不保存跨手缓存，
不接触角色编号、支援卡编号、单元名、种子或宿主引擎对象。

`GaugeUE` 相对 `Gauge` 的五段全链路增强：
1. `GaugeUEHarvest.attributes`：引入 `stat_score_lut` 50 点分段线性精确评价斜率（>1200 显示属性斜率达 9..12 分/点），
   在双色余量与三项 1100 预期健康时主动奖励洗高主属性冲 UE。
2. `GaugeUECompare.mark`：在 `t >= 28` 训练-恢复滚动比较中同步引入 `e.attributes(gain)`，避免高属性大彩圈被减半显示值低估。
3. `_decide_priority_ue`：当 `3x1100` 概率 `>= 0.86` 且同色/大赛安全等价时，按精确 `Δstat_rating + 2.3*ΔPt` 换槽洗分。
4. `T68` 智能 `2+1+3` 断战休整：若目标赛历存在 `T69, T70, T71` 三连赛且当前 `vital < 76`，无紧迫 12 胜/双色救命需求时优先走凉花/休息保满体进 URA。
5. `HomeUE`（`T72/T74/T76`）：URA 前两手改用精确评价点增量，并压低低胜率（`<45%`）第三色对相谈的无效虹吸；
   `T76` 终手按 `(joint_0, b2, joint_3, a600, n400_key, exact_rating_3)` 零风险确定性收口（未达 `UE1 28850` 前不盲追第三色）。
"""
from __future__ import annotations

from . import parent_pair as PP, parent_pivot as pivot
from .uaf_r2.parent import candidate as RP, incumbent as IP
from .uaf_r2.uaf_pair import policy as W, terminal as T

sat = IP.sat
ARMS = ("Gauge", "GaugeSafe", "GaugeUE")

# Exact 50-internal-stat block deltas of `stat_score_lut_internal` (len=56, covers 0..2800 internal).
_STAT_BLOCK_50 = (
    25, 41, 50, 65, 80, 91, 105, 120, 130, 140, 146, 150, 155, 165, 170, 175,
    196, 205, 210, 216, 260, 276, 330, 340, 200, 208, 215, 224, 232, 240, 249,
    256, 265, 273, 281, 289, 298, 306, 314, 322, 330, 338, 347, 355, 363, 371,
    379, 388, 396, 404, 412, 420, 429, 437, 445, 453,
)
_STAT_PREFIX = [0]
for _d in _STAT_BLOCK_50:
    _STAT_PREFIX.append(_STAT_PREFIX[-1] + _d)
_STAT_PREFIX = tuple(_STAT_PREFIX)


def stat_rating(internal_x: float) -> int:
    x = int(internal_x)
    if x <= 0:
        return 0
    if x >= 2800:
        return _STAT_PREFIX[56]
    b = x // 50
    return _STAT_PREFIX[b] + (_STAT_BLOCK_50[b] * (x % 50)) // 50


def marginal_stat_rating(stats, caps, passive, gain) -> float:
    total = 0.0
    for x, cap, p, g in zip(stats, caps, passive, gain):
        if g <= 0:
            continue
        lim = IP.internal(cap)
        b0 = min(lim, IP.internal(x) + p)
        b1 = min(lim, IP.internal(x + g) + p)
        total += stat_rating(b1) - stat_rating(b0)
    return total


def _analyze_ue_targets(o: dict, stats, caps, passive, mean_train: float, grow, cnt) -> dict:
    """Stateless per-turn parser for UI `target` / `floor`, `focus_1100`, and `wash_target`."""
    raw_target = o.get("target") or (1100,) * 5
    target = [
        int(raw_target[j]) if j < len(raw_target) and raw_target[j] is not None else 1100
        for j in range(5)
    ]
    raw_floor = o.get("floor") or (600,) * 5
    floor = [
        max(
            0,
            min(
                target[j],
                int(raw_floor[j]) if j < len(raw_floor) and raw_floor[j] is not None else 600,
            ),
        )
        for j in range(5)
    ]
    proj_int = [
        IP.internal(stats[j]) + passive[j] + mean_train * grow[j] for j in range(5)
    ]
    proj_vis = [min(float(caps[j]), IP.visible(proj_int[j])) for j in range(5)]

    cand_1100 = [j for j, t_val in enumerate(target) if t_val >= 1100]
    explicit_1100 = 1 <= len(cand_1100) <= 3
    if explicit_1100:
        focus_1100 = set(cand_1100)
    else:
        pool = cand_1100 if cand_1100 else list(range(5))
        hi = sorted(
            (j for j in pool if target[j] >= 1250),
            key=lambda j: (target[j], proj_int[j]),
            reverse=True,
        )[:3]
        focus_1100 = set(hi)
        if len(focus_1100) < 3:
            rest = sorted(
                (j for j in pool if j not in focus_1100),
                key=lambda j: proj_int[j],
                reverse=True,
            )
            for j in rest[: 3 - len(focus_1100)]:
                focus_1100.add(j)

    if len(focus_1100) >= 3:
        focus_secure = sum(proj_int[j] >= 1115 for j in focus_1100) >= 3
    else:
        focus_secure = all(proj_int[j] >= 1115 for j in focus_1100) and (
            sum(p >= 1115 for p in proj_int) >= 3
        )

    f_projs = sorted((proj_int[j] for j in focus_1100), reverse=True)
    focus_near_secure = bool(
        focus_secure
        or (len(f_projs) >= 3 and f_projs[0] >= 1130 and f_projs[1] >= 1130 and f_projs[2] >= 1075)
    )

    if any(t_val >= 1250 for t_val in target):
        wash_target = [
            min(int(caps[j]), target[j]) if target[j] >= 1250 else 0 for j in range(5)
        ]
    else:
        wash_target = [
            min(int(caps[j]), 1520) if (cnt[j] >= 2 and target[j] >= 1100) else 0
            for j in range(5)
        ]

    return {
        "target": target,
        "floor": floor,
        "proj_int": proj_int,
        "proj_vis": proj_vis,
        "future_drift": [mean_train * grow[j] for j in range(5)],
        "cand_1100": cand_1100,
        "explicit_1100": explicit_1100,
        "focus_1100": focus_1100,
        "focus_secure": focus_secure,
        "focus_near_secure": focus_near_secure,
        "wash_target": wash_target,
    }


def _wash_stat_adjustment(
    ut: dict, stats, caps, passive, gain, scale_pull: float, room_gate: float
) -> tuple[float, float]:
    """Return `(weighted_rat_gain, wash_pull_minus_overflow)` for a gain vector."""
    rat_gain = 0.0
    wash_adj = 0.0
    wash_target = ut["wash_target"]
    proj_vis = ut["proj_vis"]
    drifts = ut.get("future_drift") or (0.0,) * 5
    for j in range(5):
        g = gain[j]
        if g <= 0:
            continue
        x = stats[j]
        cap = float(caps[j])
        p = passive[j]
        drift = drifts[j]
        lim = IP.internal(cap)
        before = IP.internal(x) + p
        after = IP.internal(x + g) + p
        wt = wash_target[j]
        if wt == 0 and drift > 0.0:
            b0 = min(lim, before + drift)
            b1 = min(lim, after + drift)
        else:
            b0 = min(lim, before)
            b1 = min(lim, after)
        d_rat = stat_rating(b1) - stat_rating(b0)
        vis_before = min(cap, IP.visible(before))
        vis_after = min(cap, IP.visible(after))
        if wt > 0 and vis_before >= wt:
            rat_gain += 0.55 * d_rat
        else:
            rat_gain += d_rat

        ordinary = max(0.0, vis_after - vis_before)
        if wt >= 1250:
            pv = proj_vis[j]
            if pv < wt and cap - vis_before > 25.0:
                eff_pts = min(
                    ordinary,
                    max(0.0, wt - pv),
                    max(0.0, (cap - 25.0) - vis_before),
                )
                wash_adj += scale_pull * room_gate * eff_pts
            if x < 1200 and pv < wt:
                pre1200_pts = min(g, max(0, 1200 - x))
                wash_adj += 0.1270 * room_gate * pre1200_pts
            near_cap = max(0.0, vis_after - max(vis_before, cap - 25.0))
            over_wt = min(ordinary, max(0.0, pv - wt)) if pv > wt else 0.0
            hard_over = max(0.0, (x + g) - cap)
            wash_adj -= 0.42 * near_cap + 0.22 * over_wt + 0.20 * hard_over

        start_vis = IP.visible(before + drift)
        end_vis = IP.visible(after + drift)
        if end_vis > cap - 60.0:
            soft_over = max(0.0, min(end_vis, cap - 36.8443) - max(start_vis, cap - 73.6886))
            hard_over_end = max(0.0, end_vis - max(start_vis, cap - 36.8443))
            wash_adj -= 1.2154 * soft_over + 1.9750 * hard_over_end
    return rat_gain, wash_adj


class GaugeHarvest(IP.Harvest):
    """Exact R3 `Gauge` Harvest (frozen copy for standalone comparison)."""

    def __init__(self, o: dict, mode: str = "Gauge"):
        IP.Plan.__init__(self, o, "Triangle")
        self.mode = mode
        self.anchor = IP.V.W.Turn(o, IP.ACE_START)
        self.pay = 9 if self.t < 48 else 8

        self.pair = PP.secondary(self.L, self.C, self.t, getattr(self, "pair_policy", None))
        self.tax = self.toll()
        self.ref = self.budget(max(0, self.hp - 15), min(1, self.stock))
        self.due = max(0, 400 - self.C[0]) + max(0, 400 - self.C[self.pair])
        reserve = 31 if o["last_nontrain"] else 21
        self.room = self.ref.levels + reserve - self.due
        policy = getattr(self, "pair_policy", None)
        if policy and policy.writeoff and self.t >= policy.cutoff:
            # Not every nominal level will go to the two target rows. Count
            # the two cheapest third-row lanes needed for a minimum of 12,
            # and the expected unusable fraction when hitting a capped slot.
            lanes = sorted(self.L[3-self.pair], reverse=True)[:2]
            need3 = sum(max(0, 50-x) for x in lanes)
            spill = sum(8 + sum(max(0, x-85) for x in self.L[c])*.30
                        for c in (0,self.pair) if self.C[c]<400)
            # A live perfect-meet path still has extra HP and rating value;
            # do not needlessly close it on a high-supply schedule.
            guard = policy.upside*sat((self.room-22)/42.) if self.past>=15 else 0.
            self.room -= (1.-guard) * policy.writeoff * (min(65., 1.5*need3) + spill)
        self.ample = sat((self.room - 30) / 100)
        self.late = sat((self.t - 34) / 18)

        self.hard = self.effort(self.L)
        self.spare = self.ref.levels + reserve + 4.5 * max(0, self.n - 10) - self.hard
        self.proj_total = sum(self.C) + self.ref.levels + reserve + 4.5 * max(0, self.n - 10)
        if mode == "GaugeSafe":
            self.sweep_budget = sat((self.proj_total - 1075.0) / 55.0) * sat((self.room - 24.0) / 50.0)
        else:
            self.sweep_budget = sat((self.proj_total - 1040.0) / 50.0) * sat((self.room - 10.0) / 46.0)
        if policy and policy.protect and self.past==15 and self.t>=48 and self.due>0:
            self.sweep_budget = max(self.sweep_budget,
                policy.protect*sat((self.room+12.)/62.)*sat((self.proj_total-993.)/70.))
        self.third = sat((self.proj_total - 1130.0) / 93.0) * sat((self.spare - 58.0) / 80.0)
        self.minprice = (
            self.meeting_gauge(self.L, self.ref.window, 0, self.stock) if self.t >= 40 else 0.0
        )

    def meeting_gauge(self, L, k: int, outs: int, s: int) -> float:
        if not self.cut:
            return 0.0
        works = []
        for c, row in enumerate(L):
            is_third = c not in (0, self.pair)
            for j, v in enumerate(row):
                if v >= self.cut:
                    continue
                rate = 4.3 + 0.68 * min(2, self.cnt[j]) + 0.15 * self.links + 1.5 * (self.t >= 40)
                gap = max(0.0, self.cut - v - outs * 0.6)
                e = (0.50 + gap / rate) * (0.56 if gap < 0.7 else 1.0)
                if is_third and self.cut >= 40 and self.sweep_budget < 0.45:
                    e *= 1.07
                works.append((e, c))
        works.sort()
        over = works[:-3]

        def debt(a):
            return sum(v for v, _ in a) + 0.58 * len(set(c for _, c in a))

        def possible(a):
            if not a:
                return 1.0
            if not k:
                return 0.0
            cols = len(set(c for _, c in a))
            hard = max(v for v, _ in a)
            demand = max(cols - 0.15, hard - 0.35, debt(a) * 0.42)
            cover = 0.55 * k + 0.51 * min(k, s)
            return sat(0.5 + (cover - demand) / (0.75 + 0.25 * k))

        early = self.cut <= 30
        intact = self.past >= 15
        p15 = possible(works)
        p12 = possible(over)

        sb = self.sweep_budget
        sweep_scale = (0.75 + 0.25 * sb) if early else (0.16 + 0.84 * sb)

        full = (
            (210 if intact else 98)
            if early
            else (174 if intact else 56) if self.cut == 40 else (146 if intact else 15)
        )
        twelve = 515 if self.past >= 12 else 115
        allweight = (33 if early else 18 if self.cut == 40 else 6) * (0.82 if not intact else 1.0)
        need = 1.50
        if self.past == 15:
            full *= 1.08 + 0.52 * sb
            allweight *= 0.90 + 0.22 * sb
        full *= sweep_scale
        allweight *= sweep_scale

        price = (
            full * p15
            + need * twelve * p12
            - (allweight * debt(works) + need * 64.0 * debt(over)) / (1.0 + 0.10 * k)
        )
        if self.t < 66:
            v = sorted((x for row in L for x in row), reverse=True)
            price += 2.65 * sum(min(50, x) for x in v[:12])
        return price

    def score(self, i: int, detail: bool = False):
        z = self.o["options"][i]
        inc = [(z['color'], z['disc'])]
        p = {'meet': self.anchor.meet_value(inc), 'heat': self.anchor.heat_value(inc, 1)}
        c = z["color"]
        slot = z["slot"]
        cost = z["cost"]
        row = [x + y for x, y in zip(self.L[c], z["disc"])]
        L = self.L[:]
        L[c] = row
        gained = z["net"]
        is_target_hue = c in (0, self.pair)
        useful = min(gained, max(0, 400 - self.C[c])) if is_target_hue else 0
        if not is_target_hue:
            old = sorted(self.L[c], reverse=True)
            new = sorted(row, reverse=True)
            useful = (0.56 + 0.14 * self.sweep_budget) * sum(
                min(50, n) - min(50, x) for n, x in zip(new[:2], old[:2])
            )

        frac = 0.21 if self.t < 24 else 0.55 if self.t < 48 else 0.80
        frac += self.late * (0.20 - 0.44 * self.ample)
        if self.t >= 36 and not is_target_hue and self.third <= 0:
            f_boost = 0.19 if self.mode == "GaugeSafe" else 0.16
            frac = min(1.05, frac + f_boost * (1.0 - self.sweep_budget))

        hue = self.pay * ((1.16 - frac) * gained + frac * useful)
        if self.t >= 36 and is_target_hue and self.C[c] < 400:
            t_pull = 0.45 if self.t < 48 else (0.86 if self.mode == "GaugeSafe" else 0.78)
            hue += t_pull * (1.0 - 0.5 * self.ample) * useful
        if self.t >= 48 and c == 0:
            hue += 0.60 * useful
        if self.t >= 60:
            if is_target_hue and self.C[c] < 400 <= self.C[c] + gained:
                hue += 98.0
            if self.C[c] >= 400 and self.third <= 0:
                hue *= 0.23
        if self.t >= 24 and self.third > 0:
            useful3 = min(gained, max(0, 400 - self.C[c]))
            premium = self.third * (7.7 * (useful3 - useful) + 0.29 * p["meet"])
            hue += sat((self.t - 17) / 14) * premium

        link = self.power[slot] * 1.55
        friend = self.f and self.f["at"] == slot
        hp = (
            (z["hp"] + 4.35 * bool(friend and self.f["stage"]))
            * (2.05 if self.t < 48 else 1.5)
            * 2.0
        )
        if self.t < 22:
            for s in self.o["people"]:
                if s["at"] == slot and s["kind"] == "support" and s["bond"] < 80:
                    link += 18 + 12 * s["hint"] + 9 * (s["typ"] in (1, 2))
        if self.t < 36:
            attr = 0.8 * sum(z["gain"]) + 0.55 * z["pt"] + link
        else:
            attr = self.attributes(z["gain"]) + 0.59 * z["pt"] + link

        if self.t < 40:
            gate = p["meet"] * 1.27
        elif self.t <= 47:
            k = self.budget(self.hp + z["hp"] + 4 * bool(friend), cost).window
            plan = self.meeting_gauge(L, k, 0, self.stock - cost)
            gate = 0.30 * plan + 0.90 * p["meet"]
        else:
            k = self.budget(self.hp + z["hp"] + 4 * bool(friend), cost).window
            plan = self.meeting_gauge(L, k, 0, self.stock - cost)
            w_anc = (0.52 if self.t < 60 else 0.08) * (0.40 + 0.60 * self.sweep_budget)
            w_plan = 0.50 if self.t < 60 else 0.80
            gate = w_plan * plan + w_anc * p["meet"]
            if self.missing <= 3 and self.past < 15:
                gate *= 0.27
            if self.past == 15 and self.sweep_budget > 0.25:
                gate += (0.13 + 0.45 * self.sweep_budget) * p["meet"]

        heat = 0.99 * p["heat"]
        r = 0.01 * z["fail"]
        charge = self.tax[cost] * (1.6378 if self.mode == 'GaugeUE' or isinstance(self, GaugeUEHarvest) else 1.40)
        if cost:
            n = self.budget(self.hp + z["hp"] + 4 * bool(friend), cost).window
            ratio = sat((n + 0.27) / max(0.5, self.stock - cost + 0.5))
            charge *= 0.20 + 0.80 * ratio
            if self.t >= 42 and not is_target_hue and self.third <= 0 and self.sweep_budget < 0.35:
                s_old = sorted(self.L[c], reverse=True)
                if s_old[1] >= min(50, self.cut):
                    charge += 18.0 * cost * (1.0 - self.sweep_budget)

        attr *= 1.20
        common = 0.0
        if self.t >= 40:
            w_c = 0.30 if self.t <= 47 else (0.50 if self.t < 60 else 0.80)
            common = w_c * self.minprice
            if self.t >= 48 and self.missing <= 3 and self.past < 15:
                common *= 0.27
        risk = r * (attr + hue + max(0.0, gate - common) + 130.0)
        value = attr + hue + gate + heat + hp - charge - risk
        if detail:
            return dict(
                score=value,
                attr=attr,
                levels=hue,
                meet=gate,
                hp=hp,
                bill=charge,
                heat=heat,
                risk=risk,
            )
        return value


class GaugeUEHarvest(GaugeHarvest):
    """Target/floor-aware >1200 stat_score_lut & primary-stat wash when dual-400 & 3x1100 are healthy."""

    def __init__(self, o: dict, mode: str = "GaugeUE", pair_policy=PP.DEFAULT):
        self.pair_policy = pair_policy
        super().__init__(o, mode)
        self.ut = _analyze_ue_targets(
            o, o["stats"], o["caps"], self.passive, self.mean_train, self.grow, self.cnt
        )

        self.pivot = pivot.Pivot(self, pivot.DEFAULT)

    def attributes(self, g):
        n = self.mean_train
        w = 12.0 + 26.0 * (n ** 0.5)
        price = 242.0 + 192.0 / (1.0 + n)
        if self.t >= 72:
            price += 92.0
        ut = self.ut
        focus_1100 = ut["focus_1100"]
        target = ut["target"]
        floor = ut["floor"]
        focus_secure = ut["focus_secure"]
        focus_near_secure = ut.get("focus_near_secure", focus_secure)
        floor_scale = 0.4103 + (1.0 - 0.4103) * sat((self.t - 51.7753) / 14.0)

        v = 0.0
        for j, b in enumerate(g):
            if b <= 0:
                continue
            x = self.o["stats"][j]
            cap = float(self.o["caps"][j])
            before = IP.internal(x) + self.passive[j]
            after = IP.internal(x + b) + self.passive[j]
            ordinary = min(cap, IP.visible(after)) - min(cap, IP.visible(before))
            v += 0.80 * ordinary + 0.20 * b
            fl = IP.internal(floor[j])
            if before < fl:
                v += (4.2 * floor_scale) * (min(fl, after) - before)
            start_vis = IP.visible(before + n * self.grow[j])
            end_vis = IP.visible(after + n * self.grow[j])
            if end_vis > cap - 36.8443:
                v -= 1.1141 * max(0.0, end_vis - max(start_vis, cap - 36.8443))
            if before < 1100:
                if j in focus_1100:
                    w11 = 1.0
                elif target[j] < 1100:
                    w11 = 0.0
                elif focus_secure:
                    w11 = 0.1984
                elif focus_near_secure:
                    w11 = 0.2984
                else:
                    w11 = 1.0
                if ut["proj_int"][j] >= 1135 and (
                    cap - ut["proj_vis"][j] < 95.0 or cap - end_vis < 95.0
                ):
                    w11 *= 0.35
                if w11 > 0.0:
                    y = (before + n * self.grow[j] - 1100.0) / w
                    z = (after + n * self.grow[j] - 1100.0) / w
                    v += w11 * price * (IP.soft(z) - IP.soft(y))
                    if after >= 1100:
                        v += w11 * price * 0.69 / (1.0 + n)

        room_gate = 0.45 + 0.55 * sat((self.room + 15.0) / 45.0)
        rat_gain, wash_adj = _wash_stat_adjustment(
            ut, self.o["stats"], self.o["caps"], self.passive, g, scale_pull=1.1393, room_gate=room_gate
        )
        extra_rat = max(0.0, 0.3157 * rat_gain - 0.85 * sum(g))
        n11_proj = 3 if focus_secure else sum(p >= 1105 for p in ut["proj_int"])
        ue_ready = (
            sat((self.t - 20.0) / 22.0)
            * (0.35 + 0.65 * sat((self.room + 10.0) / 45.0))
            * (1.1676 if n11_proj >= 3 else 0.55)
        )
        return v + ue_ready * extra_rat + sat((self.t - 16.0) / 20.0) * wash_adj

    def score(self, i: int, detail: bool = False):
        res = super().score(i, detail=detail)
        z = self.o["options"][i]
        risk, weak = PP.throughput(self,z,self.pair_policy)
        adj = PP.reprice(self,z,self.pair_policy) + risk + weak
        risk_credit = self.pair_policy.rating if self.pair_policy and self.pivot.secure else 0.
        if (risk_credit and self.t >= self.pair_policy.start and self.t >= 24 and self.n>=6
                and not (self.pair_policy.scarce_only and self.past==15 and self.room>26 and self.proj_total>1050)
                and not (self.days<=2 and (self.missing>3 or self.t<36 and self.missing))):
            # Value the incremental rating vs today's typical workout; do
            # not make training outrank recovery simply by adding a constant.
            ready = sat((self.room-5)/85.) if self.t>=48 else sat((self.room-28)/88.)
            delta = marginal_stat_rating(self.o["stats"], self.o["caps"], self.passive, z["gain"])
            mid = 300 if self.t<36 else 402 if self.t<60 else 475
            adj += risk_credit * (.15+.85*ready) * (delta+2.08*z["pt"]-mid)*(1.-.01*z["fail"])
        if detail:
            res["weak_pull"] = weak
            res["pair_delta"] = adj
            res["score"] += adj
        else:
            res += adj
        friend = self.f and self.f["at"] == z["slot"]
        if friend and self.f["stage"] and not (self.f["stage"] == 1 and self.f.get("bond", 0) < 60):
            # Reduce double-counted friend-slot HP credit once green bond is met / unlocked.
            delta_hp = (1.9016 - 4.35) * (2.05 if self.t < 48 else 1.5) * 2.0
            if detail:
                res["hp"] += delta_hp
                res["score"] += delta_hp
            else:
                res += delta_hp
        if self.t < 36:
            ut = self.ut
            wash_early = sum(
                z["gain"][j]
                for j in range(5)
                if ut["wash_target"][j] >= 1250 and ut["proj_vis"][j] < ut["wash_target"][j]
            )
            bonus = min(11.815, 0.2363 * wash_early) * (1.0 - 0.01 * z["fail"])
            if detail:
                res["attr"] += bonus
                res["score"] += bonus
                return res
            return res + bonus
        return res


class GaugeCompare(RP.Compare):
    def __init__(self, o: dict, b: int, mode: str = "Gauge", use_ue: bool = False, pair_policy=PP.DEFAULT):
        RP.Window.__init__(self, o)
        self.b = b
        self.arm = mode
        self.use_ue = use_ue
        self.e = GaugeUEHarvest(o, mode, pair_policy) if use_ue else GaugeHarvest(o, mode)
        self.base = {}
        self.marked = {}
        self.center = self.project(self.hp)
        self.rest = 51 if o["mask"][51] else 50
        self.high_hp_suppress_penalty = 0.0
        if use_ue and o["mask"][51]:
            hi_vital = (self.hp >= 58.0 and o["mood"] >= 4) or (self.hp >= 70.0 and o["mood"] >= 3)
            has_rainbow = any(z["fail"] <= 5 and z["rainbow"] >= 1 for z in o["options"].values())
            has_high_out = hi_vital and (
                has_rainbow
                or any(
                    z["fail"] <= 5 and (sum(z["gain"]) >= 54 or sum(z["gain"]) + 0.35 * z["pt"] >= 58)
                    for z in o["options"].values()
                )
            )
            if hi_vital and has_high_out:
                rescue_12 = False
                if self.cut > 0 and sum(d < self.stage for d in self.days) == 0:
                    won_now = sum(v >= self.cut for row in o["levels"] for v in row)
                    if won_now < 12 and sum(min(100, v + 1) >= self.cut for row in o["levels"] for v in row) >= 12:
                        train_can_12 = any(
                            sum(v >= self.cut for row in W.aftermath(o, idx) for v in row) >= 12
                            for idx, z in o["options"].items()
                            if z["fail"] <= 5
                        )
                        rescue_12 = not train_can_12
                if not rescue_12:
                    self.high_hp_suppress_penalty = 165.7214 if has_rainbow else 139.2060
        self.high_hp_suppress = self.high_hp_suppress_penalty > 0.0

    def decide(self):
        if self.use_ue and self.high_hp_suppress:
            i = self.b if self.b < 50 else max(self.o["options"], key=lambda j: self.old(j)["score"])
            best_train_mark = max(
                self.mark(i)["score"],
                max(
                    (self.mark(j)["score"] for j, z in self.o["options"].items() if z["fail"] <= 5),
                    default=self.mark(i)["score"],
                ),
            )
            margin = best_train_mark - self.mark(self.rest)["score"]
            if self.arm == "Spend":
                margin += 78
            if margin < -44:
                return self.rest
            return i
        return super().decide()

    def mark(self, i: int) -> dict:
        if i in self.marked:
            return self.marked[i]
        z = self.o["options"].get(i)
        p = self.after(i)
        e = self.e
        rest = i >= 50
        k = self.stock
        L = self.o["levels"]
        if z:
            c = z["color"]
            k -= z["cost"]
            L = L[:]
            L[c] = [x + d for x, d in zip(L[c], z["disc"])]
            v = self.old(i)
            if self.use_ue and self.t >= 28:
                attr = (
                    1.15 * (0.45 * sum(z["gain"]) + 0.55 * e.attributes(z["gain"]) + 0.58 * z["pt"])
                    + 1.16 * e.power[z["slot"]]
                )
            else:
                attr = 1.15 * (sum(z["gain"]) + 0.56 * z["pt"]) + 1.16 * e.power[z["slot"]]
                if self.t >= 36:
                    attr += 0.5 * (e.attributes(z["gain"]) - sum(z["gain"]))
            net = z["net"]
            premium = 0.8 * v["heat"]
            risk = v["risk"]
        elif i == 51:
            L = [[min(100, x + 1) for x in r] for r in L]
            attr = (18, 25, 0, 31, 32)[self.first] + (8 if self.first == 4 else 0)
            attr += 17 * (self.o["mood"] < 5) + 14 * (self.first == 2 and self.o["bad_skin"])
            net = sum(map(sum, L)) - sum(self.o["colors"])
            premium = risk = 0
        else:
            net = premium = risk = 0
            attr = 17 * (self.t in IP.CAMPS and self.o["mood"] < 5)
        vals = list(map(sum, L))
        useful = self.demand - max(0, 400 - vals[0]) - max(0, 400 - max(vals[1:]))
        level = self.price * (net - (net - useful) * 0.24 * sat((self.t - 32) / 25))
        gate = 0
        if self.miss:
            if self.reset:
                fn = e.meeting_gauge if self.t >= 40 else e.meeting
                g = fn(L, p["near"], 0, k) - fn(self.o["levels"], p["near"], 0, k)
                gate = min(112.0, max(0.0, g * 0.20))
            else:
                won = sum(v >= self.cut for row in L for v in row)
                s15 = (200 if e.sweep_budget >= 0.45 else 55) if self.past == 15 else 38
                gate = (400 if self.past >= 12 else 90) * (won >= 12) + s15 * (won == 15)
        waste = (
            max(
                0,
                self.hp
                + (self.scaled[self.first] if i == 51 else 40 if self.t in IP.CAMPS else 51)
                - self.m,
            )
            if rest
            else 0
        )
        if i == 51:
            fee = (
                max(0, waste - 2) * 7.6686 + self.high_hp_suppress_penalty
                if self.use_ue
                else max(0, waste - 6) * 3.9
            )
        else:
            fee = max(0, waste - 6) * 2.3
        value = attr + premium + level + gate - risk - fee
        future = p["score"][k] - self.center["score"][self.stock]
        total = value + future
        x = self.marked[i] = dict(
            score=total,
            now=value,
            waste=waste,
            fee=fee,
            attr=attr,
            levels=level,
            risk=risk,
            gate=gate,
            heat=premium,
            future=future,
            work=p["moves"],
            stock=k,
            hp=p["hpNext"],
            boost=p["hot"],
        )
        return x


class SecureExact(RP.Secure):
    def decide_exact(self) -> int:
        u = self.u
        e = u.e
        i = self.plan
        d = self.d
        w = self.w
        if d > 3 or u.past < 12:
            return i
        if w < 12:
            goal = 12
        elif (
            u.past == 15
            and w < 15
            and d <= 2
            and (e.sweep_budget >= 0.58 or (e.C[0] >= 385 and e.C[e.pair] >= 385))
        ):
            goal = 15
        else:
            return i
        if goal - w > 5:
            return i

        alternatives = []
        for j in (*self.z, u.rest):
            if j == i:
                continue
            if j == 51 and goal == 15 and getattr(u, "high_hp_suppress", False):
                continue
            board = W.aftermath(self.o, j)
            if sum(v >= self.cut for row in board for v in row) >= goal:
                if goal == 15 and j < 50:
                    zj = self.z[j]
                    if zj["color"] not in (0, e.pair) and zj["cost"] >= 2 and e.due > 45:
                        continue
                alternatives.append(j)
        if not alternatives:
            return i

        risk = self.exposure(goal)
        if risk < 0.08:
            return i
        credit = (670.0 if goal == 12 else (390.0 + 130.0 * e.sweep_budget)) * risk
        current = u.mark(i)
        old = u.old(i) if i < 50 else None

        def price(j: int) -> float:
            if j == i:
                return 0.0
            v = u.mark(j)
            value = (
                (u.old(j)["score"] - old["score"])
                if (j < 50 and old)
                else (v["score"] - current["score"])
            )
            value += credit * (1.0 - 0.01 * self.z.get(j, {}).get("fail", 0))
            if goal == 12 and d and e.spare < -38:
                value -= 55.0
            return value

        return max([i, *alternatives], key=price)


def _decide_priority(p: RP.Priority, use_ue: bool = False) -> int:
    z = p.z
    e = p.e
    b = p.first
    y = z[b]
    cur = p.mark(b, False)
    c_b = y["color"]

    def safe_equiv(x: dict) -> bool:
        if x["color"] != c_b or x["cost"] > y["cost"]:
            return False
        if x["disc"] == y["disc"] and x["cost"] == y["cost"]:
            return True
        if e.C[c_b] >= 400 and e.third <= 0:
            req = max(e.cut, 50 if c_b in (0, e.pair) else 0)
            ok_x = all(
                lv + dx >= req or dx >= dy for lv, dx, dy in zip(e.L[c_b], x["disc"], y["disc"])
            )
            if ok_x and (
                e.sweep_budget < 0.45 or all(lv + dx >= e.cut for lv, dx in zip(e.L[c_b], x["disc"]))
            ):
                return True
        return False

    ut = getattr(e, "ut", None) if use_ue else None
    focus_secure = bool(ut and ut["focus_secure"])

    def ue_merit_pts(opt: dict) -> float:
        if ut is not None:
            rat_g, wash_adj = _wash_stat_adjustment(
                ut, e.o["stats"], e.o["caps"], e.passive, opt["gain"], scale_pull=1.1393, room_gate=1.0
            )
            return rat_g + 2.3 * opt["pt"] + 3.2 * wash_adj
        return marginal_stat_rating(e.o["stats"], e.o["caps"], e.passive, opt["gain"]) + 2.3 * opt["pt"]

    ue_active = use_ue and (cur["after"] >= 0.86 or (focus_secure and cur["after"] >= 0.78))
    base_rat = ue_merit_pts(y) if ue_active else 0.0
    after_tol = 0.035 if focus_secure else 0.015

    def merit(i: int) -> float:
        if i == b:
            return cur["score"]
        x = z[i]
        if not safe_equiv(x):
            return -1e12
        v = p.mark(i, False)
        if x["fail"] > y["fail"] + 2:
            return -1e12
        if ue_active and v["after"] >= cur["after"] - after_tol:
            x_rat = ue_merit_pts(x)
            return v["score"] + 0.14 * (x_rat - base_rat)
        if v["after"] - cur["after"] < 0.05:
            return -1e12
        if x["disc"] != y["disc"] and p.old(i)["score"] < p.old(b)["score"] - 20.0:
            return -1e12
        return v["score"]

    return max(z, key=merit)


class HomeUE(IP.Home):
    """Exact stat-rating + target/floor wash + low-prob 3rd-color suppression on URA T72/T74."""

    def __init__(self, o: dict, arm: str, pair_policy=PP.DEFAULT):
        self.pair_policy = pair_policy
        super().__init__(o, arm)
        self.ut = _analyze_ue_targets(
            o, o["stats"], o["caps"], self.passive, self.mean_train, self.grow, self.cnt
        )

    def score(self, i: int, detail: bool = False):
        o = self.o
        z = o["options"].get(i)
        L = W.aftermath(o, i)
        cost = z["cost"] if z else 0
        stock = self.stock - cost
        r = 0.01 * z["fail"] if z else 0.0
        if z:
            g = z["gain"]
            pt = z["pt"]
        else:
            g = [0] * 5
            pt = 0
            if i == 51:
                branch = o["friend_rules"]["outings"][self.f["used"]]
                b = branch.get("normal", branch)
                g = [int(b.get(k, 0) * self.f["stat_scale"]) for k in IP.SLOTS]

        ut = self.ut
        target = ut["target"]
        floor = ut["floor"]
        focus_1100 = ut["focus_1100"]
        explicit_1100 = ut["explicit_1100"]

        n11_settled_0 = (
            sum((IP.internal(o["stats"][k]) + self.passive[k]) >= 1100 for k in range(5)) >= 3
            or (
                bool(focus_1100)
                and all((IP.internal(o["stats"][k]) + self.passive[k]) >= 1100 for k in focus_1100)
            )
            or ut["focus_secure"]
        )
        floor_all_safe = all(
            (IP.internal(o["stats"][k]) + self.passive[k]) >= IP.internal(floor[k])
            for k in range(5)
        )
        suppress_extra_1100 = n11_settled_0 and floor_all_safe

        def w11(idx: int) -> float:
            if target[idx] < 1100:
                return 0.0
            if idx in focus_1100:
                return 1.0
            return 0.08 if suppress_extra_1100 else 1.0

        def value(j: int) -> float:
            colors = self.color_utility(L, j, stock)
            count_all = sum(
                IP.internal(a + v) + b >= 1100 for a, b, v in zip(o["stats"], self.passive, g)
            )
            count_elig = sum(
                (IP.internal(a + v) + b >= 1100)
                for idx, (a, b, v) in enumerate(zip(o["stats"], self.passive, g))
                if (not explicit_1100 or target[idx] >= 1100)
            )
            count_eff = min(3, count_elig) if suppress_extra_1100 else count_elig
            credible = [
                w11(idx)
                * IP.soft((IP.internal(a + v) + b + j * f - 1100) / (7 + 28 * (j ** 0.5)))
                for idx, (a, b, v, f) in enumerate(zip(o["stats"], self.passive, g, self.grow))
            ]
            if j == 0:
                attr = 225 * count_eff + 210 * (count_all >= 3)
            else:
                attr = 155 * sum(credible) + 35 * count_eff + 75 * (count_all >= 3)
            return colors + attr + 147 * j + 32 * min(stock, j) + 14 * min(j, max(0, stock - j))

        def ready(h: float) -> float:
            return sat((h - 40) / 5)

        def tail(h: float) -> float:
            if self.n == 0:
                return value(0)
            p = ready(h)
            if self.n == 1:
                return p * value(1) + (1 - p) * value(0)
            p2 = p * ready(h - 15.2)
            p0 = (1 - p) * 0.18 * (1 - ready(h + 30))
            return p2 * value(2) + (1 - p2 - p0) * value(1) + p0 * value(0)

        future = sum(prob * tail(h) for h, prob in W.hp_paths(o, i))
        heat = 0.0
        if self.n:
            for c in range(2):
                heat += 27 * min(
                    self.n,
                    max(0, self.heat[c] - int(i < 50)) + 2 * (sum(L[c]) // 50 - self.C[c] // 50),
                )
        cols_after = [sum(r) for r in L]
        blue2_safe = (cols_after[0] >= 400 and max(cols_after[1], cols_after[2]) >= 400) or (
            self.n >= 1
            and stock >= 1
            and cols_after[0] >= 385
            and max(cols_after[1], cols_after[2]) >= 385
        )
        rat_g, wash_adj = _wash_stat_adjustment(
            ut,
            o["stats"],
            o["caps"],
            self.passive,
            g,
            scale_pull=(0.9342 if suppress_extra_1100 else 0.3418) if blue2_safe else 0.0,
            room_gate=1.0,
        )
        rat_term = (0.3567 if blue2_safe else 0.14) * (rat_g + 2.3 * pt) + wash_adj
        v = rat_term + future + heat - 315 * r
        if z and self.o["turn"] in (72, 74) and self.o["vital"] <= 45 and z["fail"] >= 15 and sum(z["gain"]) < 85:
            v -= 180.0 + 55.0 * cost

        # Strong floor (e.g. all600) rescue on URA T72/T74 without overpowering blue2 (+720..1110).
        for idx in range(5):
            fl_idx = IP.internal(floor[idx])
            before_idx = IP.internal(o["stats"][idx]) + self.passive[idx]
            if before_idx < fl_idx:
                after_idx = IP.internal(o["stats"][idx] + g[idx]) + self.passive[idx]
                v += 6.5 * (min(fl_idx, after_idx) - before_idx)
                scale_fl = 8.0 + 18.0 * (max(1, self.n) ** 0.5)
                v += 150.0 * (
                    IP.soft((after_idx + 0.35 * self.n * self.grow[idx] - fl_idx) / scale_fl)
                    - IP.soft((before_idx + 0.35 * self.n * self.grow[idx] - fl_idx) / scale_fl)
                )

        if self.n:
            hit = sum(a >= 400 for a in self.C)
            if hit >= 2 and self.C[0] >= 400:
                c3 = max(
                    (self.chance(L[c], stock, min(2, self.n)) for c in range(3) if self.C[c] < 400),
                    default=0.0,
                )
                v += (210.0 * c3) if c3 >= 0.45 else (35.0 * c3)
            n = self.n
            for idx, (b, x, y, f) in enumerate(zip(self.passive, o["stats"], g, self.grow)):
                wi = w11(idx)
                if wi <= 0.0:
                    continue
                scale = 9 + 21 * (n ** 0.5)
                v += wi * 113 * (
                    IP.soft((IP.internal(x + y) + b + n * f - 1100) / scale)
                    - IP.soft((IP.internal(x) + b + n * f - 1100) / scale)
                )
        elif sum(map(sum, L)) >= 1200 > sum(self.C):
            v += 22
        if self.pair_policy and self.pair_policy.prudent:
            v -= self.pair_policy.prudent * max(0,r*100-3) * (1.+.18*cost)
        return (v + PP.tail_delta(self, z, self.pair_policy)
                + PP.next_lesson(o,i,self.n,self.pair_policy,W.hp_paths)
                + PP.scarcer(o,z,self.pair_policy))


def _choose_t76_closer(o: dict, base_pick: int, use_ue: bool = False) -> int:
    if o["turn"] != 76:
        return base_pick
    if len(o["uaf_wins"]) != 5:
        if not use_ue:
            return base_pick
        from . import closing_gap
        return closing_gap.parent(o, base_pick)
    f = o["friend"]
    candidates = [*o["options"].keys(), *(i for i in (50, 51) if o["mask"][i])]
    raw_target = o.get("target") or (1100,) * 5
    target = [
        int(raw_target[j]) if j < len(raw_target) and raw_target[j] is not None else 1100
        for j in range(5)
    ]
    raw_floor = o.get("floor") or (600,) * 5
    fl_req = [
        max(
            0,
            min(
                target[j],
                int(raw_floor[j]) if j < len(raw_floor) and raw_floor[j] is not None else 600,
            ),
        )
        for j in range(5)
    ]
    cand_1100 = [j for j, t_val in enumerate(target) if t_val >= 1100]
    explicit_1100 = 1 <= len(cand_1100) <= 3

    def stat_after(i: int, reporter: int):
        z = o["options"].get(i)
        if z:
            g = z["gain"]
        elif i == 51:
            br = o["friend_rules"]["outings"][f["used"]]
            bn = br.get("normal", br)
            g = [int(bn.get(k, 0) * f["stat_scale"]) for k in IP.SLOTS]
        else:
            g = [0] * 5
        return T.finish(o, g, reporter=reporter)[2]

    # A final missing color must be reachable today; a merely speculative
    # 450 heat after the last lesson cannot compensate for losing blue2.
    colors = o["colors"]
    need_pair = colors[0] < 400 or max(colors[1:]) < 400
    useful_now = need_pair and any(
        z["fail"] == 0 and colors[z["color"]] < 400 <= colors[z["color"]] + z["net"]
        and (z["color"] == 0 or max(colors[1:]) < 400) for z in o["options"].values()
    )
    base_end0 = stat_after(base_pick, 0)
    must_600 = all(base_end0[j] >= fl_req[j] for j in range(5))

    def key_76(i: int):
        z = o["options"].get(i)
        fail = z["fail"] if z else 0
        if fail > 0 and i != base_pick:
            return (-1, -1, -1, (-1, -10**6), (-1, -1), -1, -1e9)
        end0 = stat_after(i, 0)
        end3 = stat_after(i, 3)
        a600 = int(all(end0[j] >= fl_req[j] for j in range(5)))
        if must_600 and not a600:
            return (-1, -1, -1, (-1, -10**6), (-1, -1), -1, -1e9)
        a600_key = (1, 0) if a600 else (0, -sum(max(0, fl_req[j] - end0[j]) for j in range(5)))
        cols = [sum(row) for row in W.aftermath(o, i)]
        b2 = int(cols[0] >= 400 and max(cols[1], cols[2]) >= 400)
        n400 = sum(c >= 400 for c in cols)
        b400 = int(cols[0] >= 400)
        n11_0 = sum(v >= 1100 for v in end0)
        n11_3 = sum(v >= 1100 for v in end3)
        joint_0 = b2 * int(n11_0 >= 3) * a600
        joint_3 = b2 * int(n11_3 >= 3) * a600
        focus_spec_key = (
            (
                sum(end0[j] >= 1100 for j in cand_1100),
                sum(end3[j] >= 1100 for j in cand_1100),
            )
            if explicit_1100
            else (0, 0)
        )
        pt = (z["pt"] if z else 0) + (40 if sum(cols) >= 1200 > sum(o["colors"]) else 0)
        if use_ue:
            stat_r3 = sum(stat_rating(IP.internal(v)) for v in end3)
            exact_rat_3 = stat_r3 + 2.3 * pt - 15.0 * fail
            if useful_now and z and z["cost"] and colors[z["color"]] >= 400:
                exact_rat_3 -= 180.0 * z["cost"]
            if o.get("unique") is not None and o.get("skill_pt") is not None:
                tot_cn = stat_r3 + o["unique"] + 2.08 * (o["skill_pt"] + pt) - 15.0 * fail
                n400_key = n400 if n400 <= 2 else (3 if tot_cn >= 29400 else 2)
            else:
                n400_key = n400 if n400 <= 2 else (3 if exact_rat_3 >= 28850 else 2)
            return (joint_0, b2, joint_3, a600_key, focus_spec_key, n400_key, exact_rat_3)
        tie = sum(end3) + 0.56 * pt - 8.0 * fail + (2.5 if i == base_pick else 0.0)
        return (
            joint_0,
            b2,
            joint_3,
            a600_key,
            focus_spec_key,
            n400 * 10 + b400 * 3 + min(3, n11_0) * 4 + n11_0,
            tie,
        )

    return max(candidates, key=key_76)


def validate(o):
    # Lazy evaluation below may skip the legacy voter, but not its input checks.
    from .uaf_r2.uaf_pair.w2._w1 import validate as validate_board
    validate_board(o)
    fixed, elective = set(o["fixed"]), set(o["elective"])
    if fixed & elective or (fixed | elective) != set(o["goals"]):
        raise ValueError("inconsistent schedule")


def _family(o, cap):
    """Exact work/recovery decision of Route without re-ranking a discarded slot.

    Triangle preserves the prior family, chooses its best Harvest workout
    on work days. Route only changes that family outside the +/-44 band.
    Its later Priority pass never changes a workout into recovery.
    """
    t = o["turn"]
    if t < 11 and o["vital"] > 80:
        return W.choose(o, "parent", cap)
    u = RP.Compare(o, 0, "Spend" if t >= 12 and o["last_nontrain"] else "Route")
    work = max(o["options"], key=lambda k: u.old(k)["score"])
    gap = u.mark(work)["score"] - u.mark(u.rest)["score"]
    if u.arm == "Spend":
        gap += 78
    if gap > 44:
        return work
    if gap < -44:
        return u.rest
    return W.choose(o, "parent", cap)


def choose(o: dict, cap: int, arm: str, original: int | None, pair_policy=PP.DEFAULT) -> int:
    if arm not in ARMS:
        raise ValueError(arm)
    use_ue = arm == "GaugeUE"
    if use_ue and pair_policy is PP.DEFAULT:
        pair_policy = PP.for_board(o, cap)
    t = o["turn"]
    if not o["options"] or t == 11:
        return original if original is not None else W.choose(o, "parent", cap)
    if t >= 72:
        if t == 76:
            if original is None:
                original = IP.choose(o, cap, "Triangle", 0)
            return _choose_t76_closer(o, original, use_ue=use_ue)
        if use_ue:
            ev = HomeUE(o, "Triangle", pair_policy)
            cands = [*o["options"], *(i for i in (50, 51) if o["mask"][i])]
            pick = max(cands, key=ev.score)
            if cap<=10 and (ev.C[0]<400 or max(ev.C[1:])<400):
                return pick
            pick = pivot.secure_third(ev, pick, pivot.DEFAULT, marginal_stat_rating)
            return pivot.lock_paid(ev, pick, pivot.DEFAULT, marginal_stat_rating)
        return original

    # Smart `2 + 1 + 3` gap recovery on T68 before Year-3 Dec triple race (T69, T70, T71):
    if use_ue and t == 68 and {69, 70, 71}.issubset(set(o["goals"])):
        rest_act = 51 if o["mask"][51] else 50
        e_chk = GaugeUEHarvest(o, "GaugeUE", pair_policy)
        w_now = sum(v >= e_chk.cut for row in o["levels"] for v in row)
        urgent_rescue = (
            (w_now < 12 and e_chk.past >= 12) or (0 < e_chk.due <= 36)
        ) and any(
            z["fail"] == 0 and (z["color"] in (0, e_chk.pair) or w_now < 12)
            for z in o["options"].values()
        )
        if pair_policy and pair_policy.shield and w_now<12:
            urgent_rescue=any(z["fail"]<=10 and w_now+sum(
                x<e_chk.cut<=x+d for x,d in zip(e_chk.L[z["color"]],z["disc"]))>=12
                for z in o["options"].values())
        if o["vital"] < 76 and not urgent_rescue and o["mask"][rest_act]:
            return rest_act

    if t < 11:
        if o["vital"] > 80:
            if original is None:
                original = _family(o, cap)
            if original >= 50:
                return original
            e = GaugeUEHarvest(o, arm) if use_ue else GaugeHarvest(o, arm)
            return max(o["options"], key=e.score)
        u = GaugeCompare(o, original, arm, use_ue=use_ue)
        i = max(o["options"], key=lambda j: u.old(j)["score"])
        j = u.rest
        gap = u.mark(i)["score"] - u.mark(j)["score"]
        if gap > 44 or gap < -44:
            return i if gap > 44 else j
        if original is None:
            original = _family(o, cap)
        return i if original < 50 else original

    mode = "Spend" if o["last_nontrain"] else arm
    u = GaugeCompare(o, original, mode, use_ue=use_ue, pair_policy=pair_policy)
    best_h = max(o["options"], key=lambda j: u.old(j)["score"])
    if original is None and not u.high_hp_suppress:
        gap = u.mark(best_h)["score"] - u.mark(u.rest)["score"]
        if mode == "Spend":
            gap += 78
        original = best_h if gap > 44 else u.rest if gap < -44 else _family(o, cap)
    u.b = best_h if (u.high_hp_suppress or original < 50) else original
    action = u.decide()

    if t >= 24 and action < 50:
        p = RP.Priority(u.e, action, u.old)
        action = _decide_priority(p, use_ue=use_ue)
        if use_ue:
            action = pivot.protect_slot(p, action, p.first)

    if u.reset <= 3 and u.past >= 12:
        repair = SecureExact(o, u, action)
        action = repair.decide_exact()

    if use_ue:
        if pair_policy and pair_policy.sweep:
            action = PP.real_sweep(o,u,action,pair_policy,W.aftermath)
        action = PP.keep_rescue(o, u, action, SecureExact, pair_policy)
        action = PP.reserve_cut(o, u, action, SecureExact, pair_policy)
        action = PP.landing(o, u, action, pair_policy, W.hp_paths)
        if cap<=10:
            return action
        action = pivot.secure_third(u.e, action, pivot.DEFAULT, marginal_stat_rating)
        action = pivot.lock_paid(u.e, action, pivot.DEFAULT, marginal_stat_rating)
    return action
