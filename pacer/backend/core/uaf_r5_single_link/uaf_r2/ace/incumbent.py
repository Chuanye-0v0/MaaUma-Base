# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 战马。只重排当日可见动作，不展开模拟器。

每个 Exchange 仅存活一个自由日。体力的停止问题、相谈库存、
大会缺口和五维工作量分开估计，再按边际变化合并。未来机会使用
事前开发菜单的小型近似，权重单位为策略分，不能当作实收 Pt。
原始对照和被淘汰的分支保存在 runs 快照。
"""

from math import sqrt, ceil
from ..uaf_pair import policy as W

ARMS = ('CashIn',)
CAMP = (36, 37, 38, 39, 60, 61, 62, 63)
MEET = (23, 35, 47, 59, 71)
SLOTS = ('speed', 'stamina', 'power', 'guts', 'wisdom')


def sat(x):
    return 0.0 if x <= 0 else 1.0 if x >= 1 else x


def raw(x):
    return x + max(0, x - 1200)


def shown(x):
    return x - 0.5 * max(0, x - 1200)


def soft(x):
    return 0.5 + 0.5 * x / sqrt(1 + x * x)


class Exchange:
    def __init__(self, o, cap, arm):
        self.o = o
        self.cap = cap
        self.base = W.F.W3Race(o, W.F.D.RACE['HP'], cap)
        self.t = t = o['turn']
        self.h = o['vital']
        self.m = o['max_vital']
        self.f = f = o['friend']
        self.hits = o['heat']
        self.s = o['consults']
        self.meet = self.base.meet
        self.cut = self.base.req
        self.free = self.base.free[1:]
        self.dates = [d for d in self.free if d <= self.meet]
        self.intact = min(o['uaf_wins'], default=15) == 15
        self.n = len(self.free)
        self.stocktable = {}
        self.memo = {}
        self.energy = {}
        self.attempts = {}
        self.outings = []
        if f and f['stage'] >= 2:
            for v in o['friend_rules']['outings'][f['used'] :]:
                if 'great' in v:
                    self.outings.append(
                        (
                            (int(v['great']['vital'] * f['hp_scale'] + 0.001), 0.75),
                            (int(v['normal']['vital'] * f['hp_scale'] + 0.001), 0.25),
                        )
                    )
                else:
                    self.outings.append(((int(v['vital'] * f['hp_scale'] + 0.001), 1.0),))
        # 临近合宿时把整个合宿纳入窗口，目标赛不会消耗一次自由行动。
        horizon = 5
        for start in (36, 60):
            if t < start and len([d for d in self.free if d < start]) < 4:
                horizon = sum(d < start + 4 for d in self.free)
        self.future = self.free[:horizon]
        self.events = []
        for j, d in enumerate(self.future):
            nx = self.free[j + 1] if j + 1 < len(self.free) else 78
            camp = d in CAMP
            # Net HP cost includes the empirical joint friend click and random event drift.
            val = 101 if d < 36 else 127 if d < 48 else 115 if d < 60 else 113 if d < 72 else 107
            val += 18 * camp
            self.events.append(
                (
                    val,
                    40 if camp else 51,
                    1.8 * max(0, min(72, nx) - d),
                    next((q for q in MEET if d <= q < nx), 0),
                    nx == d + 1,
                )
            )
        self.perm = self.base.bonus[:]
        if self.intact:
            self.perm = [v + 14 for v in self.perm]
        self.attributes = {}
        self.urgency = []
        # Fixed rewards are raw units, the public preview is already in display units.
        for j, (x, fl, tar) in enumerate(zip(o['stats'], o['floor'], o['target'])):
            left = self.n
            ncard = self.base.counts[j]
            fixed = self.perm[j]
            rate = (
                (22, 16, 15, 12, 15)[j]
                * (0.77 + 0.20 * min(2, ncard))
                * (1 + 0.01 * o['growth'][j])
            )
            capacity = rate * left
            start = raw(x) + fixed
            width = 36 + 24 * sqrt(left)
            future = 0.74 * capacity + 0.26 * max(0, raw(tar) - start)
            mid = start + future
            scarce = soft((raw(fl) - mid) / width)
            useful = soft((raw(tar) - mid) / width)
            self.urgency.append((start, scarce, useful, mid, width))

        # Estimate work remaining in units of a future principal workout.
        # Jointly allocate the predictable cross-stat gains. Raw increments
        # approximated from selected development training previews, by capacity.
        k = 0.84 * self.n
        self.common = (5.0 + 2.8 * sat((self.t - 38) / 32)) * k
        self.baselines = []
        for j in range(5):
            eff = self.perm[j] + self.common
            self.baselines.append(raw(o['stats'][j]) + eff)
        # 各槽已有卡种和公开成长率只影响未来训练供给。
        self.scale = 0.86 + 0.23 * sat((t - 26) / 40)
        self.yieldrate = [
            (55 if j == 0 else 51)
            * (1 + 0.235 * min(2, self.base.counts[j]))
            * (1 + o['growth'][j] / 100)
            * self.scale
            for j in range(5)
        ]
        self.loads = [
            [max(0, raw(g) - x) for g, x in zip(goals, self.baselines)]
            for goals in (o['floor'], o['target'])
        ]
        self.reference = [self.work(x) for x in self.loads]

    def work(self, d):
        """以主训练为单位，扣掉两轮预计连带收益。"""
        a, b, c, e, f = d
        sa, sb, sc, se, sf = self.yieldrate
        m = a / sa
        l = b / sb
        p = c / sc
        g = e / se
        w = f / sf
        for _ in range(2):
            m = max(0.0, (a - 14 * w - 12 * g) / sa)
            p = max(0.0, (c - 12 * m - 5 * g) / sc)
            l = max(0.0, (b - 9 * p) / sb)
            g = max(0.0, (e - 10 * l) / se)
        return m + l + p + g + w

    def approach(self, g):
        """分别比较减轻的训练量和触及两条线的平滑机会。"""
        add = [
            raw(min(x + u, cap)) - raw(x) for x, u, cap in zip(self.o['stats'], g, self.o['caps'])
        ]
        progress = 0.0
        reach = 0.0
        for j in (0, 1):
            old = self.reference[j]
            if old <= 0:
                continue
            fresh = self.work([max(0, x - y) for x, y in zip(self.loads[j], add)])
            horizon = 0.845 * self.n
            width = 0.32 + 0.38 * sqrt(self.n)
            weight = 0.65 if not j else 0.35
            threshold = soft((horizon - fresh) / width) - soft((horizon - old) / width)
            progress += weight * 77 * (old - fresh)
            reach += (125 if j == 0 else 255) * threshold
        return progress, reach

    def recovery(self, used, camp):
        if camp:
            return ((40, 1.0),), used
        if used < len(self.outings):
            return self.outings[used], used + 1
        return ((30, 0.18), (50, 0.57), (70, 0.25)), used

    def value(self, j, h, used):
        """未来训练与恢复择优的期望值。体力按 2 点离散。"""
        # A small stopping problem over the next free days. Value of a menu is
        # E[max(today's training, recovery)] on a three-point distribution.
        h = max(0, min(self.m, 2 * round(h * 0.5)))
        key = j, h, used
        if key in self.memo:
            return self.memo[key]
        if j == len(self.future):
            return 0.0 if j == self.n else 1.55 * min(92, h)
        pay, rest, drift, meet, chain = self.events[j]
        if meet:
            drift += 13 if meet < 71 else 11
            if meet == 47:
                drift += 23
        d = self.future[j]
        if d == 48:
            drift += 17
        opts, v = self.recovery(used, rest == 40)
        sleep = sum(p * self.value(j + 1, h + x + drift, v) for x, p in opts)
        sleep += 17 * (v > used) + 9 * chain
        risk = W.failure(h)
        if risk > self.cap + 2:
            answer = sleep
        else:
            risk *= 0.0095
            after = self.value(j + 1, h - 15.4 + drift, used)
            cost = risk * (pay + 104)
            train = after + pay - cost
            spread = 0.34 * pay
            answer = (
                0.26 * max(sleep, train - spread)
                + 0.5 * max(sleep, train)
                + 0.24 * max(sleep, train + spread)
            )
        self.memo[key] = answer
        return answer

    def tail(self, h, used, full):
        key = h, used, full
        if key in self.energy:
            return self.energy[key]
        nxt = self.free[0]
        adjust = 1.8 * (min(72, nxt) - self.t)
        if nxt > self.meet:
            adjust += 15 * full
            if self.meet == 47 and self.m - min(self.m, h + adjust) >= 30:
                adjust += 30
        if self.t <= 48 < nxt:
            adjust += 18
        a = self.value(0, h + adjust, used)
        self.energy[key] = a
        return a

    def usable(self, h, used):
        """库存重置前可兑现的训练次数。三个体力情景不取随机数。"""
        key = h, used
        if key in self.attempts:
            return self.attempts[key]
        count = 0.0
        for jitter, wt in ((-4, 0.23), (0, 0.54), (5, 0.23)):
            hp = h
            prev = self.t
            u = used
            for d in self.dates:
                hp = min(self.m, hp + 1.8 * (d - prev) + (18 if prev <= 48 < d else 0))
                if W.failure(hp + jitter) > min(12, self.cap):
                    recovery, u = self.recovery(u, d in CAMP)
                    hp = min(self.m, hp + sum(v * p for v, p in recovery))
                else:
                    count += wt
                    hp -= 15.0
                prev = d
        self.attempts[key] = count
        return count

    def auction(self, k, red, boost):
        # Marginal bid distribution calibrated on unmodified development menus at
        # HP>=51 and stock>=2. A second bid buys only the extra above the best single.
        key = k, red, boost
        if key in self.stocktable:
            return self.stocktable[key]
        future = [0.0] * 4
        for j in reversed(range(k)):
            d = self.dates[j]
            unit = 32 if d < 36 else 38 if d < 48 else 41
            unit += (
                4 * (d in CAMP)
                + 16 * (j < red)
                + 6 * ((j == 0 and boost) or d - 1 in self.o['goals'])
            )
            nxt = [0.0]
            for c in (1, 2, 3):
                out = 0.0
                for p, one, two in ((0.25, 0.54, 0.64), (0.5, 0.96, 1.30), (0.25, 1.54, 1.95)):
                    take = max(future[c], future[c - 1] + unit * one)
                    if c > 1:
                        take = max(take, future[c - 2] + unit * two)
                    out += p * take
                nxt.append(out)
            future = nxt
        self.stocktable[key] = future
        return future

    def bill(self, k, c, red, boost):
        if not c:
            return 0.0
        a = min(len(self.dates), int(k))
        r = k - a

        def diff(j):
            v = self.auction(j, red, boost)
            return v[self.s] - v[self.s - c]

        return diff(a) if r <= 1.0e-6 else (1 - r) * diff(a) + r * diff(a + 1)

    def cover(self, L, n, stock):
        # Remaining work in units of hits. Unserved lanes have a lower level
        # increment. One appointment can solve only one color on its date.
        if not self.base.left:
            return 0.0
        holes = hard = value = 0
        for row in L:
            steps = []
            for j, x in enumerate(row):
                if x >= self.cut:
                    continue
                gap = self.cut - x
                avg = 4.1 + 1.16 * min(2, self.base.counts[j]) + 1.25 * (self.t >= 60)
                hits = max(1, ceil((gap - 0.6) / avg))
                steps.append(hits)
                value += (0.78 + gap / avg) * (1.18 if self.base.counts[j] == 0 else 1)
            if steps:
                holes += len(steps)
                hard += max(steps) + 0.26 * (sum(steps) - max(steps))
        if not holes:
            return 0.0
        chance = 0.39 * n + 0.64 * min(stock, n)
        pressure = sat(0.5 + (hard - chance) / (0.73 + 0.18 * n))
        price = 213 if self.intact else 68
        if not n:
            pressure = 1
        loss = value * (6 + 16 / (1 + 0.6 * n)) + price * pressure
        return -loss

    def price(self, g):
        key = tuple(g)
        if key in self.attributes:
            return self.attributes[key]
        v = 0.0
        o = self.o
        for j, a in enumerate(g):
            if not a:
                continue
            x = o['stats'][j]
            cap = o['caps'][j]
            step = raw(min(cap, x + a)) - raw(x)
            start, f, b, mid, width = self.urgency[j]
            fl = o['floor'][j]
            tar = o['target'][j]
            # Shared outcomes pay from the bottom up, after passive gains.
            y = min(cap, shown(start))
            end = min(cap, shown(start + step))
            margin = min(42, 10 + 2 * self.n)
            low = min(tar, fl + margin)
            inside = min(end, low) - min(y, low)
            valid = min(end, tar) - min(y, tar)
            dep = 0.22 + 0.47 * sat((self.t - 39) / 26)
            immediate = 1.58 * inside + 0.68 * valid + 0.28 * (end - y)
            load = self.base.load[j] - sum(self.base.load) / 5
            flow = (0.63 + 0.31 * b + 0.48 * f + min(0.75, max(-0.26, load / 42))) * (
                0.50 * (end - y) + 0.50 * step
            )
            # Closing earlier frees later menus.
            tail = soft((mid + step - raw(fl)) / width) - soft((mid - raw(fl)) / width)
            action = (1 - dep) * flow + dep * immediate + 103 * tail
            v += action
        v = 0.50 * v + 0.50 * self.base.stat_value(g)
        progress, reach = self.approach(g)
        v = 0.78 * v + 0.22 * (progress + 0.30 * sum(g))
        v += reach * 0.31
        self.attributes[key] = v
        return v

    def score(self, i, detail=False):
        """保留分解结果用于公开盘面的独立复核。"""
        o = self.o
        z = o['options'].get(i)
        training = i < 50
        used = int(i == 51)
        gain = extra = r = 0.0
        cost = 0
        if training:
            s = z['slot']
            r = z['fail'] * 0.01
            gain = self.price(z['gain']) + 0.65 * z['pt']
            cost = z['cost']
            extra = self.base.contact[s] * (0.8 if self.t < 32 else 0.35)
            inc = [(z['color'], z['disc'])]
        else:
            inc = []
            if used:
                inc = [(c, [int(x < 100) for x in row]) for c, row in enumerate(o['levels'])]
                v = o['friend_rules']['outings'][self.f['used']]
                cases = ((v['great'], 0.75), (v['normal'], 0.25)) if 'great' in v else ((v, 1.0),)
                for row, p in cases:
                    gain += p * self.price(
                        [int(row.get(k, 0) * self.f['stat_scale']) for k in SLOTS]
                    )
                    extra += p * (row.get('mood', 0) and o['mood'] < 5) * 28
                extra += 7 + 11 * (self.f['used'] == 4)
            elif self.t in CAMP:
                extra += 23 * (o['mood'] < 5)
            if self.free[0] == self.t + 1:
                extra += 11
            extra += 15 * (self.hits[1] > 0) + 10 * (self.hits[0] > 0)
        L = W.aftermath(o, i)
        full = min(map(min, L)) >= self.cut
        heat = 0.0
        red = max(0, self.hits[1] - training)
        for c, d in inc:
            now = o['colors'][c]
            delta = sum(d)
            cross = (now + delta) // 50 - now // 50
            busy = max(0, self.hits[c] - training)
            if c == 1:
                red += 2 * cross
            unit = (29, 31, 2.5)[c]
            if self.t < 48 and c == 1:
                unit *= 0.79
            if self.t < 48 and now >= 245 and c == 1:
                unit *= 0.5
            if self.t >= 48 and c == 1:
                unit += 4
            if self.free[min(busy, self.n - 1)] in CAMP and c == 1:
                unit += 8
            rem = max(0, self.n * 0.86 - busy)
            heat += unit * (0.64 * delta / 25 * sat(rem / 3) + 0.36 * min(rem, 2 * cross))
            heat += 0.16 * delta
        heat = 0.50 * heat + 0.50 * self.base.heat_value(inc, int(training))
        if inc:
            # Single future 40-Pt prize, model only its incremental probability.
            delta = sum(sum(b) for c, b in inc)
            slack = sum(self.o['colors']) - 1200 + 17.5 * self.n + 25
            sd = 6 + 10 * sqrt(self.n)
            heat += 22 * (soft((slack + delta) / sd) - soft(slack / sd))
            for c, b in inc:
                x = sum(b)
                last = o['colors'][c]
                if c == 1:
                    heat += 0.29 * x * (self.t >= 37)
                elif c == 2 and self.t > 38:
                    heat -= 0.35 * x
                if self.n <= 10 and c != 2:
                    first = last % 50
                    rem = 5.5 * self.n
                    heat += 0.38 * (min(50, first + x + rem) - min(50, first + rem))
        if training:
            # Public big lesson: only the unpriced part of its productive yield.
            z0 = sum(z['gain']) + 0.55 * z['pt']
            size = sat((z0 - (85 if self.t < 36 else 110)) / 60)
            extra += size * min(25, max(-10, 0.33 * (z0 - gain)))
        hp = wait = 0.0
        for h, p in W.hp_paths(o, i):
            hp += p * self.tail(h, used, full)
            wait += p * self.usable(h, used)
        coverage = self.cover(L, wait, self.s - cost)
        old = self.base.meet_value(inc)
        # Pay a lower bid when few trainable dates remain. Preserve the option
        # to cover a specific lane when the last point would otherwise expire.
        cover = 0.79 * old + 0.58 * coverage
        bill = self.bill(wait, cost, red, not training)
        # 只读取指定的原策略分量，原风险与属性总分均不再叠加。
        p = self.base.evaluate_train(z, energy_only=True) if training else self.base.recovery(used)
        oldbill = -p.get('reserve', 0.0)
        factor = 0.78
        bill = (1 - factor) * 1.15 * bill + factor * oldbill
        if cost:
            fit = sat((wait + 0.15) / max(0.5, self.s - cost + 1))
            # No effective future opportunity, no storage tax. If the last
            # outstanding color has no natural backup, keep the option price.
            bill *= 0.30 + 0.70 * fit
            if wait > 1.25 and self.s > 1 and red == 0 and (self.t in CAMP or z['rainbow']):
                bill *= 0.9
            if not full and self.s == cost and wait >= 0.5:
                bill += 24
        oldhp = p['hp'] + p.get('friend', 0.0)
        if not training and o['vital'] < 75:
            busy = sum(d in CAMP or d in (72, 74, 76) for d in self.free[:2])
            oldhp += 1.5 * sat((78 - o['vital']) / 22) * (20 + 12 * busy)
        wt = 0.29 if self.meet in (35, 59) and len(self.dates) <= 3 else 0.58
        # Quote the inventory at fixed stock before charging today's bid.
        # With little HP an extra opportunity may be lost to recovery.
        k = min(wait, len(self.dates))
        base = int(k)
        nxt = min(len(self.dates), base + 1)
        salvage = (1 + base - k) * self.auction(base, 0, False)[self.s] + (k - base) * self.auction(
            nxt, 0, False
        )[self.s]
        extra += 0.58 * (salvage - self.auction(len(self.dates), 0, False)[self.s])
        if not training:
            if self.t in CAMP and self.hits[1] > 0:
                extra -= 22
            if self.meet in (35, 59) and 1 <= len(self.dates) <= 3:
                extra += 18 * sat((82 - self.h) / 20)
        if self.meet in (35, 59) and len(self.dates) <= 3:
            # If today is a particularly poor recovery chance and tomorrow
            # is much better, waiting is valuable. Protect admission against
            # a weak, token-expensive workout on the final two free dates.
            if not training and self.h < 85:
                extra += 21 * sat((88 - self.h) / 23) * (1.0 - 0.27 * len(self.dates))
            if training and cost and not self.dates:
                extra += 0.18 * max(0, sum(z['gain']) + 0.55 * z['pt'] - 137)
            if not training and self.meet == 59:
                extra += 11
        if not training and self.t not in CAMP:
            # Temper the storage value when it spills over cap before a known
            # payment. Any non-HP part of the date survives this correction.
            fullbonus = 15 * full * (self.free[0] > self.meet)
            if used and self.outings:
                lost = 0.0
                for u, p in self.outings[0]:
                    lost += p * max(0, self.h + u + fullbonus - self.m)
                extra -= 0.86 * lost
            elif not used:
                extra -= 0.76 * sum(
                    p * max(0, self.h + d + fullbonus - self.m)
                    for d, p in ((30, 0.18), (50, 0.57), (70, 0.25))
                )
        penalty = 0.0
        if r:
            # 失败仍消耗库存。成功与失败的体力差按各自后态比较。
            miss = self.cover(self.base.levels, self.usable(self.h, 0), self.s - cost)
            saved = self.tail(self.h, 0, self.base.left == 0)
            penalty = r * (
                gain
                + extra
                + heat
                + wt * (hp - saved)
                + (1 - wt) * oldhp
                + cover
                - 0.58 * miss
                + 240
            )
            penalty += r * (190 + min(150, z['fail'] * 7))
        hp = wt * hp + (1 - wt) * oldhp
        risk = penalty
        v = gain + extra + heat + hp + cover - bill - risk
        if detail:
            return dict(
                score=v,
                gain=gain,
                extra=extra,
                heat=heat,
                hp=hp,
                cover=cover,
                inventory=bill,
                risk=risk,
                attempts=wait,
            )
        return v


def choose(o, cap, arm, original):
    if arm not in ARMS:
        raise ValueError(arm)
    if not o['options']:
        return original
    e = Exchange(o, cap, arm)
    return max([*o['options'], *(i for i in (50, 51) if o['mask'][i])], key=e.score)
