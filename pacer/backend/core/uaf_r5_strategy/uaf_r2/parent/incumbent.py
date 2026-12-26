# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 历战种马。赛历与独立 G1 均由宿主强制执行。

训练日期内先保留参照的恢复决定，再在当日所有合法训练间重排。
前期兼顾羁绊、爆发、等级总量，后期按有效级数、每届 12 与 15 项、
三项 1100 的可行性计价。URA 独立对训练和恢复进行边际选择。
所有暂存表都只用于当前公共盘面。
"""

from math import sqrt
from collections import namedtuple
from ..uaf_pair import policy as W

from ..uaf_pair.w2 import parent_v3 as V
from ..uaf_pair.w2.parent import ACE_START

ARMS = ('Triangle',)
MEETS = (23, 35, 47, 59, 71)
CAMPS = (36, 37, 38, 39, 60, 61, 62, 63)
SLOTS = ('speed', 'stamina', 'power', 'guts', 'wisdom')
Budget = namedtuple('Budget', 'trainable window levels')


def sat(x):
    return 0.0 if x <= 0 else 1.0 if x >= 1 else x


def soft(x):
    return 0.5 + 0.5 * x / sqrt(1 + x * x)


def internal(x):
    return x + max(0, x - 1200)


def visible(x):
    return x - 0.5 * max(0, x - 1200)


class Plan:
    def __init__(self, o, arm):
        self.o = o
        t = self.t = o['turn']
        self.hp = o['vital']
        self.f = o['friend']
        self.m = o['max_vital']
        self.heat = o['heat']
        self.stock = o['consults']
        self.L = o['levels']
        self.C = o['colors']
        self.races = set(o['goals'])
        self.opt = set(o['elective'])
        self.free = [i for i in range(t + 1, 78) if i not in self.races]
        self.n = len(self.free)
        self.meet = next((i for i in MEETS if i >= t), 77)
        self.cut = (self.meet // 12) * 10 if self.meet <= 71 else 0
        self.days = sum(i <= self.meet for i in self.free)
        self.past = min(o['uaf_wins'], default=15)
        self.links = sum(p['link'] for p in o['people'])
        self.cnt = [
            sum(p['kind'] == 'support' and p['typ'] == i for p in o['people']) for i in range(5)
        ]
        self.fire = sum(p['kind'] == 'support' and p['bond'] >= 80 for p in o['people'])
        self.missing = sum(x < self.cut for r in self.L for x in r)
        self.out = []
        if self.f and self.f['stage'] >= 2:
            for v in o['friend_rules']['outings'][self.f['used'] :]:
                self.out.append(int((v.get('vital', 38.75)) * self.f['hp_scale'] + 0.001))
        # Each interval starts after a decision. A non-race action resets the streak.
        self.schedule = []
        start = t
        for d in self.free:
            drain = 0.0
            for j in range(start + 1, d):
                if j in self.opt:
                    drain += 15 + (7.5 if j - start >= 4 else 1.75 if j - start == 3 else 0)
            extra = 0.0
            if start <= 23 < d:
                extra = 24
            if start <= 47 < d:
                extra += 22
            if start <= 48 < d:
                extra += 18
            meet = next((q for q in MEETS if start <= q < d), 0)
            self.schedule.append((d, d - start > 1, drain, extra, meet, max(0, min(72, d) - start)))
            start = d
        self.timing = {}
        self.forecast = {}
        self.passive = self.receipts()

        self.power = [self.contact(j) for j in range(5)]
        self.mean_train = 0.77 * self.n
        self.grow = [
            (10 + 6 * min(2, v)) * (1 + 0.01 * o['growth'][j]) for j, v in enumerate(self.cnt)
        ]

    def receipts(self):
        """已知结算与平滑的预期被动收益，计量单位与内部属性一致。"""
        t = self.t
        rb = 1 + 0.01 * self.o['race_bonus']
        common = sum(int(10 * rb) for v in (73, 75, 77) if t < v)
        common += sum(
            1 + int(2 * rb) if r in self.opt else int(3 * rb) for r in self.races if t < r < 72
        )
        common += sum(a for a, d in zip((5, 10, 15, 20, 25), MEETS) if t <= d)
        common += 5 + 2 + 1.3 * max(0, 72 - t)
        common += (
            55
            if self.past == 15 and t >= 72
            else 32 if self.past == 15 else 30 if self.past >= 12 else 20
        )
        friend = (
            int((30 if self.f and self.f['used'] >= 5 else 25) * self.f['stat_scale'])
            if self.f and self.f['stage'] >= 2
            else 0
        )
        return [common + (friend if j in (0, 4) else 0) for j in range(5)]

    def contact(self, j):
        v = 0.0
        for p in self.o['people']:
            if p['at'] != j:
                continue
            if p['kind'] == 'support' and p['bond'] < 80:
                v += (
                    19 + 5 * (self.cnt[j] == 1) + 12 * (p['bond'] + 7 + 5 * p['hint'] >= 80)
                ) * min(1, self.n / 15)
            elif p['kind'] == 'ryoka':
                if not self.f['stage']:
                    v += 72 * min(1, self.n / 18)
                elif p['bond'] < 60:
                    v += 7
        return v

    def route(self, hp):
        """今天训练之后，按已知日历算训练机会和下一段基础产出。"""
        # Conditional mean path through published gaps. No access to an actual next board.
        key = hp
        if key in self.timing:
            return self.timing[key]
        answer = []
        for shift, wt in ((-5, 0.23), (0, 0.54), (5, 0.23)):
            h = hp
            rec = 0
            boost = False
            count = window = extra = net = 0.0
            for j, (d, race, drain, event, meet, drift) in enumerate(self.schedule):
                h = max(0, h - drain)
                if meet:
                    if meet == self.meet:
                        h += 0 if not self.days else 12 if meet < 48 else 7 if meet == 59 else 2
                    else:
                        h += 11 if meet < 48 else 6 if meet == 59 else 2
                h = min(self.m, h + event + 1.8 * drift)
                if j == 0 and d < 72:
                    h = max(0, min(self.m, h + shift))
                camp = d in CAMPS
                # Approximate the threshold for at least one decent legal training.
                ready = h + shift * 0.45 >= 45
                if ready:
                    count += 1
                    s = race or boost
                    level = (
                        4.05
                        + 0.17 * self.links
                        + 1.18 * min(1.0, max(self.fire / 5, (d - 12) / 19))
                        + 3 * s
                    )
                    if d <= self.meet:
                        window += 1
                        extra += s
                    else:
                        slots = (
                            3.15
                            if d < 36
                            else 3.5 if d < 48 else 3.8 if d < 60 else 3.55 if d < 72 else 4.46
                        )
                        net += level * slots
                    h = max(0, h - 14.8)
                    boost = False
                else:
                    if not camp and rec < len(self.out):
                        h += self.out[rec]
                        rec += 1
                        net += 9
                    else:
                        h += 40 if camp else 51 + 2.5 * shift
                    h = min(self.m, h)
                    boost = True
            answer.append((wt, (count, window, extra, net)))
        v = tuple(sum(w * x[i] for w, x in answer) for i in range(4))
        self.timing[key] = v
        return v

    def budget(self, hp, cost):
        key = (hp, cost)
        if key in self.forecast:
            return self.forecast[key]
        n, k, b, net = self.route(hp)
        left = self.stock - cost
        one = min(k, left)
        two = min(k, max(0, left - k))
        # 243 equally likely assignments. With two target colors the best covers
        # 2.39/4.38/5 facilities. Charge the second token only for its marginal.
        level = 4.05 + 0.17 * self.links + 1.18 * min(1.0, max(self.fire / 5, (self.t - 9) / 19))
        net += (
            2.32 * (level * k + 3 * b)
            + 1.94 * (level * one + 3 * min(b, one))
            + 0.66 * (level * two + 3 * min(b, two))
        )
        v = Budget(n, k, net)
        self.forecast[key] = v
        return v

    def meeting(self, L, k, outs, s):
        """分别估算全胜和可放弃三项时的最小补课量。"""
        if not self.cut:
            return 0.0
        # Sort the unfinished work, not the already high color totals. Ignoring
        # at most three costly lanes leaves just the cheapest route to 12.
        works = []
        miss = 0
        difficult = 0
        rows = 0
        for c, row in enumerate(L):
            gaps = [self.cut - v for v in row if v < self.cut]
            if gaps:
                rows += 1
            for j, v in enumerate(row):
                if v >= self.cut:
                    continue
                miss += 1
                rate = 4.3 + 0.68 * min(2, self.cnt[j]) + 0.15 * self.links + 1.5 * (self.t >= 40)
                gap = max(0, self.cut - v - outs * 0.6)
                e = (0.50 + gap / rate) * (0.56 if gap < 0.7 else 1)
                works.append((e, c))
                if gap >= 8:
                    difficult += 1
        works.sort()
        over = works[:-3]

        def debt(a):
            return sum(v for v, c in a) + 0.58 * len(set(c for v, c in a))

        def possible(a):
            if not a:
                return 1.0
            if not k:
                return 0.0
            cols = len(set(c for v, c in a))
            hard = max(v for v, c in a)
            demand = max(cols - 0.15, hard - 0.35, debt(a) * 0.42)
            cover = 0.55 * k + 0.51 * min(k, s)
            return sat(0.5 + (cover - demand) / (0.75 + 0.25 * k))

        early = self.cut <= 30
        intact = self.past >= 15
        p15 = possible(works)
        p12 = possible(over)
        full = (
            (210 if intact else 98)
            if early
            else (174 if intact else 56) if self.cut == 40 else (146 if intact else 15)
        )
        # No premium for an already lost cumulative reward.
        twelve = 410 if self.past >= 12 else 94
        allweight = (33 if early else 18 if self.cut == 40 else 6) * (0.82 if not intact else 1)
        need = 1.30
        if self.past == 15:
            full *= 1.55
            allweight *= 1.1
        price = (
            full * p15
            + need * twelve * p12
            - (allweight * debt(works) + need * 55 * debt(over)) / (1 + 0.10 * k)
        )
        # Investing in exactly two lanes of the third color at 50 can avoid
        # paying for an entire third row when the desired two rows are healthy.
        if self.t < 66:
            v = sorted((x for row in L for x in row), reverse=True)
            price += 2.65 * sum(min(50, x) for x in v[:12])
        return price

    def attributes(self, g):
        """过 1200 时按显示增量计总量，1100 临界收益单独计。"""
        n = self.mean_train
        w = 12 + 26 * sqrt(n)
        price = 242 + 192 / (1 + n)
        if self.t >= 72:
            price += 92
        v = 0.0
        for j, b in enumerate(g):
            if b <= 0:
                continue
            x = self.o['stats'][j]
            cap = self.o['caps'][j]
            before = internal(x) + self.passive[j]
            after = internal(x + b) + self.passive[j]
            ordinary = min(cap, visible(after)) - min(cap, visible(before))
            v += 0.80 * ordinary + 0.20 * b
            if before < 600:
                v += 4.2 * (min(600, after) - before)
            if before < 1100:
                y = (before + n * self.grow[j] - 1100) / w
                z = (after + n * self.grow[j] - 1100) / w
                v += price * (soft(z) - soft(y))
                if after >= 1100:
                    v += price * 0.69 / (1 + n)
        return v


class Home(Plan):
    def __init__(self, o, arm):
        super().__init__(o, arm)
        self.roomcache = {}

    def chance(self, row, cost, days):
        """合并同色数分布并扣除同一项目重复命中导致的截断。"""
        gap = 400 - sum(row)
        if gap <= 0:
            return 1.0
        if days <= 0:
            return 0.0
        key = tuple(row), cost, days
        if key in self.roomcache:
            return self.roomcache[key]

        # Integrate over the iid link counts; cap each projected hit on its own lane.
        def hit(k):
            return W.COUNT[min(k, 2)]

        level = 8.03 + 0.16 * self.links
        ans = 0.0
        for x, p in hit(min(2, cost) if days <= 1 else max(0, min(2, cost - 1))):
            for y, q in hit(min(2, 1 if cost else 0)) if days > 1 else [(0, 1.0)]:
                room = sum(min(level, 100 - v) for v in row)
                mu = (x + y) * room / 5
                if days > 1:
                    room2 = sum(min(2 * level, 100 - v) for v in row)
                    mu -= x * y / 25 * (2 * room - room2)
                chance = 0 if 0 == x + y else sat(0.5 + (mu - gap + 0.5) / (5 + 1.6 * (x + y)))
                ans += p * q * chance
        self.roomcache[key] = ans
        return ans

    def color_utility(self, L, k, stock):
        needs = [i for i, r in enumerate(L) if sum(r) < 400]
        hit = [c not in needs for c in range(3)]
        if k == 0:
            return 390 * sum(hit) + 150 * hit[0] + 720 * (hit[0] and any(hit[1:]))
        if len(needs) == 3:
            first = max(self.chance(L[i], stock, k) * (1 + 0.2 * (i == 0)) for i in range(3))
        else:
            first = 1.0
        p = [self.chance(r, stock, k) for r in L]
        p2 = 0.0
        for i in [1, 2]:
            if hit[i] or hit[0]:
                p2 = max(p2, min(p[0], p[i]))
            elif k == 2:
                p2 = max(
                    p2,
                    max(
                        self.chance(L[0], s, 1) * self.chance(L[i], stock - s, 1)
                        for s in range(stock + 1)
                    ),
                )
        return 205 * first + 235 * max(p) + 290 * p[0] + 725 * p2 + 80 * sum(hit)

    def score(self, i, detail=False):

        o = self.o
        z = o['options'].get(i)
        L = W.aftermath(o, i)
        cost = z['cost'] if z else 0
        stock = self.stock - cost
        r = 0.01 * z['fail'] if z else 0.0
        if z:
            g = z['gain']
            pt = z['pt']
        else:
            g = [0] * 5
            pt = 0
            if i == 51:
                branch = o['friend_rules']['outings'][self.f['used']]
                b = branch.get('normal', branch)
                g = [int(b.get(k, 0) * self.f['stat_scale']) for k in SLOTS]

        def value(j):
            colors = self.color_utility(L, j, stock)
            count = sum(a + b + v >= 1100 for a, b, v in zip(o['stats'], self.passive, g))
            credible = [
                soft((a + b + v + j * f - 1100) / (7 + 28 * sqrt(j)))
                for a, b, v, f in zip(o['stats'], self.passive, g, self.grow)
            ]
            if j == 0:
                attr = 225 * count + 210 * (count >= 3)
            else:
                attr = 155 * sum(credible) + 35 * count + 75 * (count >= 3)
            return colors + attr + 147 * j + 32 * min(stock, j) + 14 * min(j, max(0, stock - j))

        def ready(h):
            return sat((h - 40) / 5)

        def tail(h):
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
        v = sum(g) + 0.55 * pt + future + heat - 315 * r
        if self.n:
            hit = sum(a >= 400 for a in self.C)
            if hit >= 2 and self.C[0] >= 400:
                v += 210 * max(
                    (self.chance(L[c], stock, min(2, self.n)) for c in range(3) if self.C[c] < 400),
                    default=0.0,
                )
            n = self.n
            for b, x, y, f in zip(self.passive, o['stats'], g, self.grow):
                scale = 9 + 21 * sqrt(n)
                v += 113 * (
                    soft((x + b + y + n * f - 1100) / scale) - soft((x + b + n * f - 1100) / scale)
                )
        elif sum(map(sum, L)) >= 1200 > sum(self.C):
            v += 22
        if detail:
            return dict(score=v, attr=sum(g) + 0.55 * pt, future=future, heat=heat)
        return v


class Harvest(Plan):
    def __init__(self, o, arm, orig):
        super().__init__(o, arm)
        self.anchor = V.W.Turn(o, ACE_START)
        self.pay = 9 if self.t < 48 else 8
        self.pair = 1 if self.C[1] + (30 if self.t < 48 else 6) >= self.C[2] else 2
        self.tax = self.toll()
        self.ref = self.budget(max(0, self.hp - 15), min(1, self.stock))
        self.due = max(0, 400 - self.C[0]) + max(0, 400 - self.C[self.pair])
        self.room = self.ref.levels + (31 if o['last_nontrain'] else 21) - self.due
        self.ample = sat((self.room - 30) / 100)
        self.late = sat((self.t - 34) / 18)
        self.minprice = (
            self.meeting(self.L, self.ref.window, 0, self.stock) if self.t >= 48 else 0.0
        )
        self.hard = self.effort(self.L)
        self.spare = (
            self.ref.levels
            + (31 if o['last_nontrain'] else 21)
            + 4.5 * max(0, self.n - 10)
            - self.hard
        )
        total = (
            sum(self.C)
            + self.ref.levels
            + (31 if o['last_nontrain'] else 21)
            + 4.5 * max(0, self.n - 10)
        )
        self.third = sat((total - 1130) / 93) * sat((self.spare - 58) / 80)

    def effort(self, L):
        """在蓝红和蓝黄之间比较 400 缺口、满槽和第三色的必要投入。"""

        # Minimum adjusted effective work for blue plus either other hue.
        # One capped lane decreases the usable yield of a future five-link hit.
        def effort(c):
            r = L[c]
            gap = max(0, 400 - sum(r))
            available = sum(min(9, 100 - x) for x in r)
            return gap / (0.37 + 0.63 * available / 45)

        def backup(c):
            r = sorted(L[c], reverse=True)
            return sum(max(0, 50 - x) for x in r[:2]) + sum(max(0, 30 - x) for x in r[2:])

        red = effort(1) + 0.8 * backup(2)
        yellow = effort(2) + 0.8 * backup(1)
        return effort(0) + min(red, yellow + 22 * sat((66 - self.t) / 25))

    def toll(self):
        """留住相谈的价值等于未来最佳报价对现有库存的边际需求。"""
        v = [0.0] * 4
        ds = self.free[: self.anchor.window - 1]
        # Plan for a better-than-median unconverted grouping. A boosted turn
        # adds three levels per newly reached slot, not three per intervening race.
        for d in reversed(ds):
            ready = 0.78 if d < 48 else 0.73
            boost = d - 1 in self.races
            mu = 4.05 + 0.17 * self.links + 1.18 * min(1.0, d / 27) + 3 * (1 if boost else 0.21)
            unit = (
                (1.63 * mu + 0.5) * self.pay
                + (0.27 * mu * self.pay if d >= 24 else 6)
                + (13 if d < 24 else 28)
            )
            alloc = [0.0]
            for k in (1, 2, 3):
                opt = (1 - ready) * v[k]
                for weight, x, y in ((0.26, 0.55, 0.60), (0.50, 0.95, 1.31), (0.24, 1.54, 1.86)):
                    best = max(v[k], x * unit + v[k - 1])
                    if k > 1:
                        best = max(best, y * unit + v[k - 2])
                    opt += weight * ready * best
                alloc.append(opt)
            v = alloc
        return [v[self.stock] - v[max(0, self.stock - c)] for c in range(3)]

    def score(self, i, detail=False):
        z = self.o['options'][i]
        inc = [(z['color'], z['disc'])]
        p = {'meet': self.anchor.meet_value(inc), 'heat': self.anchor.heat_value(inc, 1)}
        c = z['color']
        slot = z['slot']
        cost = z['cost']
        row = [x + y for x, y in zip(self.L[c], z['disc'])]
        L = self.L[:]
        L[c] = row
        gained = z['net']
        useful = min(gained, max(0, 400 - self.C[c])) if c in (0, self.pair) else 0
        # Preserve calendar potential. When already winning on levels,
        # increasing a capped slot brings no second color closer.
        if c not in (0, self.pair):
            old = sorted(self.L[c], reverse=True)
            new = sorted(row, reverse=True)
            # Prepay two lanes of the third color while protecting early sweeps.
            useful = 0.66 * sum(min(50, n) - min(50, x) for n, x in zip(new[:2], old[:2]))
        frac = 0.21 if self.t < 24 else 0.53 if self.t < 48 else 0.76
        frac += self.late * (0.20 - 0.44 * self.ample)
        hue = self.pay * ((1.16 - frac) * gained + frac * useful)
        if self.t >= 48 and c == 0:
            hue += 0.56 * useful
        if self.t >= 60:
            if self.C[c] < 400 <= self.C[c] + gained:
                hue += 92
            if self.C[c] >= 400:
                hue *= 0.25
        if self.t >= 24 and self.third > 0:
            # 双色供给充足且总量接近 1200 时，恢复可用第三色的边际信用。
            useful3 = min(gained, max(0, 400 - self.C[c]))
            premium = self.third * (7.7 * (useful3 - useful) + 0.29 * p['meet'])
            hue += sat((self.t - 17) / 14) * premium
        link = self.power[slot] * 1.55
        friend = self.f and self.f['at'] == slot
        hp = (z['hp'] + 4.35 * bool(friend and self.f['stage'])) * (2.05 if self.t < 48 else 1.5)
        hp *= 2.0
        if self.t < 22:
            for s in self.o['people']:
                if s['at'] == slot and s['kind'] == 'support' and s['bond'] < 80:
                    link += 18 + 12 * s['hint'] + 9 * (s['typ'] in (1, 2))
        if self.t < 36:
            attr = 0.8 * sum(z['gain']) + 0.55 * z['pt'] + link
        else:
            attr = self.attributes(z['gain']) + 0.59 * z['pt'] + link
        if self.t <= 47:
            gate = p['meet'] * 1.27
        else:
            k = self.budget(self.hp + z['hp'] + 4 * bool(friend), cost).window
            plan = self.meeting(L, k, 0, self.stock - cost)
            gate = 0.36 * plan + 0.64 * p['meet'] if self.t < 60 else 0.72 * plan + 0.08 * p['meet']
            if self.missing <= 3 and self.past < 15:
                gate *= 0.27
            if self.past == 15:
                gate += (0.13 + 0.43 * self.ample) * p['meet']
        heat = 0.67 * p['heat']
        r = 0.01 * z['fail']
        charge = self.tax[cost]
        charge *= 1.40
        if cost:
            n = self.budget(self.hp + z['hp'] + 4 * bool(friend), cost).window
            ratio = sat((n + 0.27) / max(0.5, self.stock - cost + 0.5))
            charge *= 0.20 + 0.80 * ratio
        attr *= 1.20
        heat += 0.32 * p['heat']
        common = 0.0
        if self.t >= 48:
            common = (0.36 if self.t < 60 else 0.72) * self.minprice
            if self.missing <= 3 and self.past < 15:
                common *= 0.27
        risk = r * (attr + hue + max(0, gate - common) + 130)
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


def choose(o, cap, arm, original):
    if arm not in ARMS:
        raise ValueError(arm)
    t = o['turn']
    if not o['options']:
        return original
    if t < 72:
        if t < 12 or original >= 50:
            return original
        e = Harvest(o, arm, original)
        return max(o['options'], key=e.score)
    ev = Home(o, arm)
    return max([*o['options'], *(i for i in (50, 51) if o['mask'][i])], key=ev.score)
