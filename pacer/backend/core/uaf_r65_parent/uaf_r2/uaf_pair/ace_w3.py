# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF W3 Warhorse Strategy Candidate.

Only today's public board and risk_limit are used; never mutates input board,
never accesses RNG, seeds, future draws, or character IDs.
"""
from __future__ import annotations
import math
from .w2 import _w1 as W, decisions as D, endurance as E
from .w2.spare import decide as w2_baseline

VERSION = "w3-final"

FLAGS = dict(
    m1_ura_heat=True,
    m2_consult=True,
    m3_camp_hp=True,
    m4_late_stats=True,
    unguarded_camp_consult=False,
)


def real_limit_floor(limit: int) -> float:
    return E.limit_floor(max(1, min(35, limit)))


class W3Race(D.Race):
    """Refined W3 decision evaluation over W2 Race (bit-exact when all FLAGS are False)."""

    def __init__(self, o, plan, limit, flags=None):
        self.flags = FLAGS if flags is None else flags
        self.w = plan
        self.limit = limit
        self.opening = 36 if o['turn'] < 48 else 60
        start = self.opening
        diff = start - o['turn']
        charge = (
            plan.energy if 0 < diff <= 36 - plan.cutoff and start == 36 else
            plan.late if 0 < diff <= 7 and start == 60 else 0.0
        )
        self.plan = E.Plan(price=charge, stage='camp')
        self.days_before = [t for t in range(o['turn'] + 1, start) if t not in o['goals']]
        self.summer = [t for t in range(start, start + 4) if t not in o['goals']]
        if self.flags['m3_camp_hp']:
            lf = real_limit_floor(min(22, limit))
            self.hurdle = lf + 16.8 * max(0, len(self.summer) - 1)
        else:
            self.hurdle = E.limit_floor(min(12, limit)) + 17 * max(0, len(self.summer) - 1)
        D.Year3.__init__(self, o, D.W1, D.ARMS['camp'])

    def entry_value(self, hp, holes_after=None):
        if not self.flags['m3_camp_hp']:
            return super().entry_value(hp)
        if not self.plan.price or not self.summer:
            return 0.0
        left = len(self.days_before)
        if left and not self.plan.flex:
            return 0.0
        meet = 15 if (self.left if holes_after is None else holes_after) == 0 else 0

        def endpoint(h):
            h_in = min(self.m, h + meet)
            base = 0.62 * E.cl((h_in - self.hurdle + 23) / 25) + 0.23 * E.cl((h_in - self.hurdle + 6) / 15)
            tail = 0.35 * E.cl((h_in - (self.hurdle - 46)) / 28)
            return base + tail

        keep = endpoint(hp - 15 * left)
        if not left:
            return 1.14 * keep
        pre = hp - 15 * (left - 1)
        post = sum(p * endpoint(pre + d) for d, p in ((30, 0.18), (50, 0.57), (70, 0.25)))
        late = max(0.0, post - 0.24)
        return max(keep, late) * (0.91 ** left)

    def stat_value(self, gain):
        if not self.flags['m4_late_stats'] or self.day < 56:
            return super().stat_value(gain)
        n = self.n
        close = 0
        value = 0.0
        remain = 0.0
        winners = self.o['uaf_wins']
        sweep_extra = 16.0 if (len(winners) < 5 and min(winners, default=15) == 15 and self.left <= max(2, self.days)) else 0.0
        late_blend = W.clamp((self.day - 56) / 16.0, 0.0, 1.0)

        for j, g in enumerate(gain):
            d = self.defs[j]
            target = self.targ[j]
            x = self.stats[j]
            cur = W.internal(x)
            cap_int = W.internal(self.o['caps'][j])
            raw_inc = W.internal(min(x + g, self.o['caps'][j])) - cur
            pas_cap = self.bonus[j] + sweep_extra
            inc = max(0.0, min(cap_int, cur + raw_inc + pas_cap) - min(cap_int, cur + pas_cap))
            if inc <= 0:
                remain += d
                continue
            eff_g = g * (inc / raw_inc) if raw_inc > 0 else 0.0
            effort = (eff_g + (inc - eff_g) * self.c.above1200) / inc
            f = min(d, inc)
            b = max(0.0, min(target, inc) - f)
            ex = max(0.0, inc - b - f)
            p = self.priority[j]
            floor_price = p * (1 + self.c.floor_urgency * min(0.6, d / max(60, 48 * n)) * (0.12 + 0.88 * self.intensity))
            w1_part = effort * (f * floor_price + b * self.c.goal_credit * (0.8 + 0.2 * self.m_weights[j]) + ex * self.c.surplus)
            disp_ratio = eff_g / inc
            true_part = disp_ratio * (2.50 * f + 1.00 * b + 0.25 * ex)
            value += (1.0 - 0.55 * late_blend) * w1_part + (0.55 * late_blend) * true_part
            if 0 < d <= inc:
                close += 1
            remain += max(0.0, d - inc)

        if n <= 12:
            value += self.c.floor_urgency * (17 * close + (78 if not remain and any(self.defs) else 0)) * (13 - n) / 12
            if self.c.extra_floor and sum(self.defs) > 0:
                value += self.c.extra_floor * (22 * close + 45 * (0 < remain <= max(0, n - 1) * 16) + 64 * (remain == 0)) * (13 - n) / 12
        return value

    def skip_price(self):
        if not self.flags['m1_ura_heat']:
            return super().skip_price()
        if self.n <= 1:
            return 0.0
        add = 0.0 if self.nextday > self.day + 1 else 13 + 3 * (self.supply > 0)
        future = self.n - 1
        keep_red = int(self.heat[1] > 0 and future > self.heat[1])
        keep_blue = int(self.heat[0] > 0 and future > self.heat[0])
        retain = (8 + 16 * self.intensity) * keep_red + 13 * keep_blue
        return add + self.c.heat * retain * min(1.0, future / 3.0)

    def heat_value(self, inc, training, raw_hp=None):
        val = super().heat_value(inc, training)
        if not self.flags['m1_ura_heat']:
            return val
        future = self.n - 1
        total_colors = sum(self.o['colors'])
        delta_all = sum(sum(v) for _, v in inc)
        if self.day >= 72:
            if future <= 0:
                return 22.0 if (total_colors < 1200 <= total_colors + delta_all) else 0.0
            if training and raw_hp is not None and future == 1:
                v_min = real_limit_floor(self.limit)
                if raw_hp < v_min - 1:
                    cross_1200 = 22.0 if (total_colors < 1200 <= total_colors + delta_all) else 0.0
                    return cross_1200 + 0.10 * val
        return val

    def evaluate_train(self, z, energy_only=False):
        if not any(self.flags.values()):
            return super().evaluate_train(z)
        slot = z['slot']
        x = self.o
        fail = z['fail'] * 0.01
        raw_hp = W.net_hp(self.h, z['hp'], self.m)
        fr = self.f
        friend = bool(fr and fr['at'] == slot)
        mood = extra = bond = 0.0

        closed_holes = 0
        if self.meet and self.left > 0:
            col = z['color']
            for j, d in enumerate(z['disc']):
                if d and 0 < self.missing[col][j] <= d:
                    closed_holes += 1
        holes_after = max(0, self.left - closed_holes)

        if self.flags['m3_camp_hp']:
            hp_after = W.Turn.hp_value(self, raw_hp) + self.plan.price * self.entry_value(raw_hp, holes_after)
        else:
            hp_after = self.hp_value(raw_hp)

        if friend and fr['stage'] == 0:
            mood = self.mood_price * (x['mood'] < 5)
            extra = (32 + 8 * self.ryo_scale('stat')) * min(1, self.n / 12)
        elif friend:
            p = self.c.ryo_proc
            recovered = int(7 * fr['hp_scale'])
            if self.flags['m3_camp_hp']:
                hp_rec = W.Turn.hp_value(self, min(self.m, raw_hp + recovered)) + self.plan.price * self.entry_value(min(self.m, raw_hp + recovered), holes_after)
            else:
                hp_rec = self.hp_value(min(self.m, raw_hp + recovered))
            extra = p * self.c.ryo * (hp_rec - hp_after)
            if fr['bond'] < 60:
                bond = 6

        energy = hp_after - self.hpbase
        price = self.res[z['cost']]

        # Counterexample branch: unguarded camp consultation discount without same-slot or color-hole protection
        if self.flags['unguarded_camp_consult'] and z['cost'] > 0 and self.day in (36, 37, 38, 39, 60, 61, 62, 63):
            plain = x['options'].get(slot)
            if plain and z['links'] > plain['links']:
                diff = (sum(z['gain']) - sum(plain['gain']) + 0.55 * (z['pt'] - plain['pt'])) / z['cost']
                if diff >= 16:
                    price *= (1.0 - 0.55 * W.clamp((diff - 14.0) / 24.0, 0.0, 1.0))

        # M2a: Safe expiring consultation release (low risk today, non-starving UAF color holes, forced rest before reset)
        if self.flags['m2_consult'] and z['cost'] > 0 and z['fail'] <= 5:
            rem_days = self.window - 1
            if rem_days > 0:
                v_min = real_limit_floor(self.limit)
                rem_colors = 0
                if self.meet and self.left > 0:
                    rem_colors = sum(
                        1 for c_idx in range(3)
                        if any(self.missing[c_idx][f] > (z['disc'][f] if z['color'] == c_idx else 0) for f in range(5))
                    )
                if (self.supply - z['cost']) >= rem_colors:
                    if rem_days == 1 and raw_hp < v_min - 1:
                        price *= 0.15
                    elif rem_days == 1 and self.nextday in (35, 58) and raw_hp < (78 if self.limit <= 9 else 62):
                        price *= 0.25
                    elif rem_days == 2 and self.supply == 3 and raw_hp < v_min + 14:
                        if z['cost'] == 1:
                            price *= 0.18
                        elif z['cost'] == 2:
                            price *= 0.55

        if energy_only:
            return dict(hp=energy, friend=extra, reserve=-price)
        inc = [(z['color'], z['disc'])]
        level = self.meet_value(inc)
        heat = self.heat_value(inc, 1, raw_hp=raw_hp)
        attr = self.stat_value(z['gain'])
        pts = z['pt'] * self.c.pt

        if self.flags['m1_ura_heat'] and self.day >= 72:
            tot_lv = sum(x['colors'])
            if self.n <= 1 or tot_lv >= 1200 or tot_lv + z['net'] >= 1200:
                link = 0.0
            else:
                link = 0.18 * min(1200 - tot_lv, z['net'])
        else:
            link = self.c.equipment * z['net'] * (0.45 if self.day < 48 else 0.25)

        rel = self.contact[slot] + bond
        risk = fail * (
            attr + pts + rel + level + heat + link + max(0, extra) + mood + energy
            + self.c.risk * (90 - 44 * self.pressure + 30 * self.intensity)
        )
        return dict(
            attributes=attr, pt=pts, bond=rel, friend=extra, mood=mood,
            hp=energy, meet=level, heat=heat, levels=link,
            reserve=-price, risk=-risk,
        )


class W3Spare(W3Race):
    """Camp 1 & Camp 2 same-facility burst consultation release with deficient-color budget guard."""

    def heat_value(self, inc, training, raw_hp=None):
        val = super().heat_value(inc, training, raw_hp=raw_hp)
        if 32 <= self.day < 39 and self.limit > 9:
            pre = 36 - self.day
            if (pre == 2 and self.nextday == 35 and self.left == 0 and 50 <= self.h <= 79
                and (self.o['mask'][51] or self.o['mask'][50]) and not self.heat[1]
                and any(c == 1 and (self.o['colors'][1] + sum(v)) // 50 > self.o['colors'][1] // 50 for c, v in inc)):
                val += 24
        return val

    def evaluate_train(self, z):
        q = W3Race.evaluate_train(self, z)
        in_c1 = (36 <= self.day <= 39) and (self.limit > 9)
        in_c2 = self.flags['m2_consult'] and (60 <= self.day <= 63) and (self.limit > 9 or self.supply >= 3)
        if not (in_c1 or in_c2):
            return q
        active_burst = (self.heat[1] > 0) or (in_c2 and self.heat[0] > 0 and self.supply >= 3)
        if not active_burst or z['cost'] != 1 or z['links'] < 4 or self.supply < 2:
            return q
        plain = self.o['options'].get(z['slot'])
        if not plain or plain['links'] >= z['links'] or z['fail'] > plain['fail']:
            return q
        if self.flags['m2_consult']:
            rem_colors = sum(
                1 for c_idx in range(3)
                if any(self.missing[c_idx][f] > (z['disc'][f] if z['color'] == c_idx else 0) for f in range(5))
            )
            if (self.supply - z['cost']) < rem_colors:
                return q
        else:
            if sum(h > 0 for h in self.holes) >= self.supply:
                return q
        if sum(z['gain']) - sum(plain['gain']) + 0.55 * (z['pt'] - plain['pt']) < 22:
            return q
        if z['gain'][z['slot']] < plain['gain'][z['slot']] + 12:
            return q
        if sum(self.missing[plain['color']]) and z['color'] != plain['color']:
            return q
        if self.flags['m2_consult']:
            safe = max(0.4, 1.0 - 1.5 * (z['fail'] * 0.01))
            q['reserve'] *= (1.0 - 0.40 * safe)
        else:
            q['reserve'] *= 0.60
        return q


def decide_with_flags(o, limit, flags, detail=False):
    if o['turn'] < 32:
        return W.decide(o, D.W1, detail)
    W.validate(o)

    def base_eval(fl, det=False):
        in_c1 = 36 <= o['turn'] <= 39 and o['consults'] >= 2 and o['heat'][1] and limit > 9
        in_c2 = (
            fl['m2_consult'] and 60 <= o['turn'] <= 63 and o['consults'] >= 2
            and (o['heat'][1] or (o['heat'][0] and o['consults'] >= 3))
            and (limit > 9 or o['consults'] >= 3)
        )
        if o['turn'] == 34 and limit > 9:
            return W3Spare(o, D.RACE['HP'], limit, fl).decide(det)
        if in_c1 or in_c2:
            new = W3Spare(o, D.RACE['HP'], limit, fl).decide(det)
            old = W3Race(o, D.RACE['HP'], limit, fl).decide(det)
            if old['pick'] < 50 and new['pick'] < 50 and old['pick'] % 5 == new['pick'] % 5:
                return new
            return old
        return W3Race(o, D.RACE['HP'], limit, fl).decide(det)

    if not flags['m2_consult']:
        return base_eval(flags, detail)
    p0 = base_eval(dict(flags, m2_consult=False), detail)
    if p0['pick'] >= 50:
        return p0
    p1 = base_eval(flags, detail)
    return p1 if p1['pick'] < 50 else p0


def choose(board, risk_limit):
    """Return a single legal index. Only today's board and the public schedule are provided."""
    if not any(FLAGS.values()):
        return w2_baseline(board, 'HP' if risk_limit <= 9 else 'spare', risk_limit, False)['pick']
    return decide_with_flags(board, risk_limit, FLAGS, False)['pick']
