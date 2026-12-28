# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 种马 R2。决策只读本日可见菜单、日历和支援状态。

Switch 向前估计至多六个自由日的消耗和收益，比较今天训练或恢复的价值。
Lean 增加不改变项目增量的三项 1100 修正。
Route 在出道前也比较练与回。Long 以 到 T24 时预计的状态估价，Agree 要两种判断同向。
Guide 在三项把握较高时兼顾估分。Shield 另付代价争取大会全胜。
所有分支都保留宿主的强制赛历、风险上限和 URA 决定。
"""
import math
from . import incumbent as I
ARMS = ('Switch', 'Lean', 'Route', 'Long', 'Agree', 'Guide', 'Shield')
sat = I.sat


class Window:
    """Project the next free dates. The calendar contains fixed and optional races."""

    def __init__(self, o, depth=6):
        self.o = o
        t = self.t = o['turn']
        self.m = o['max_vital']
        self.hp = o['vital']
        f = self.f = o['friend']
        self.first = f['used']
        self.stock = o['consults']
        self.links = sum((p['link'] for p in o['people']))
        self.days = [d for d in range(t + 1, 78) if d not in o['goals']]
        self.depth = min(depth, len(self.days))
        self.stage = min(71, (t // 12 + 1) * 12 - 1) if t < 72 else 77
        self.demand = sum((max(0, 400 - o['colors'][0]), max(0, 400 - max(o['colors'][1:]))))
        self.past = min(o['uaf_wins'], default=15)
        self.scaled = [int(z.get('vital', 38.75) * f['hp_scale']) for z in o['friend_rules']['outings']]
        self.active = f['stage'] >= 2
        self.slotvalue = 4.35 + 0.173 * self.links
        self.price = 7.9 if t < 48 else 7.65
        self.future = []
        last = t
        for d in self.days[:self.depth]:
            race = d > last + 1
            drain = 0.0
            chain = []
            for v in range(last, d):
                loss = 0.0
                if v in o['elective']:
                    loss = 15.0 + (7.5 if v - last >= 4 else 1.75 if v - last == 3 else 0.0)
                    drain += loss
                chain.append((v, loss))
            self.future.append((d, race, drain, chain))
            last = d
        self.reset = sum((d <= self.stage for d in self.days))
        self.stockleft = sum((d <= self.stage for d in self.days[self.depth:]))
        self.rollcache = {}
        self.daycache = {}
        self.hitcache = {}
        self.cut = self.stage // 12 * 10 if t < 72 else 0
        self.miss = sum((x < self.cut for row in o['levels'] for x in row))
        self.sweep = sat((self.reset * 0.97 + 0.55 - self.miss * 0.65) / (1.3 + 0.12
            * self.reset)) if self.miss else 1.0

    def hit(self, z):
        if z is None:
            return 0.0
        f = self.f
        return 4.4 if f['at'] == z['slot'] and f['stage'] else 0.0

    def next_hp(self, h, j, sweep, drift):
        d, race, drain, chain = self.future[j]
        m = self.m
        # Loss after a dense chain is floored at zero before the next gain.
        for v, loss in chain:
            h = max(0.0, h - loss)
            if v in I.MEETS:
                p = sweep if v == self.stage else 0.82 if v <= 47 else 0.4 if v == 59 else 0.1
                h = min(m, h + 15 * p)
                if v == 23:
                    miss = m - h
                    h += 16 if self.active else 7
                    if miss >= 20:
                        h += 20
                elif v == 47 and m - h >= 30:
                    h += 30
            elif v == 48:
                h += 19.4
            elif v == 53:
                h -= 2.5
            h = min(m, h + drift * (v < 72))
        return h

    def class_value(self, d, hot):
        k = (d, hot)
        if k not in self.daycache:
            unit = (self.slotvalue + 1.0 * sat((d - 9) / 18) + 3 * bool(hot)) * self.price
            attr = 133 if d < 24 else 143 if d < 36 else 181 if d < 48 else 205 if d < 60 else 230
            if d in I.CAMPS:
                attr += 34
            # Training baseline before paying any stock, plus two marginal conversions.
            self.daycache[k] = (attr + 2.43 * unit, 1.57 * unit + 19, 0.56 * unit + 10)
        return self.daycache[k]

    def project(self, h, refresh=False, used=False, sweep=None):
        if sweep is None:
            sweep = self.sweep
        key = (h, refresh, used, sweep)
        if key in self.rollcache:
            return self.rollcache[key]
        scores = [0.0, 0.0, 0.0, 0.0]
        moves = 0.0
        near = 0.0
        boost = 0.0
        next_hp = 0.0
        later = 0.0
        # Low, central and high-recovery paths are deterministic quadrature, not rollouts.
        for hp0, drift, cost, need, rest, wt in ((-3, 1.0, 17.5, 45.0, 44, 0.22), (0, 1.9, 15.3, 44.0, 51,
            0.53), (3, 3.0, 13.8, 42.8, 60, 0.25)):
            hp = max(0, min(self.m, h + hp0))
            b = refresh
            out = self.first + int(used)
            value = 0.0
            bids = []
            future = []
            work = 0
            local = 0
            for j, (d, race, drain, _) in enumerate(self.future):
                hp = self.next_hp(hp, j, sweep, drift)
                if not j:
                    next_hp += wt * hp
                if d > self.stage and d // 12 != (self.future[j - 1][0] // 12 if j else self.t // 12):
                    value += sum(sorted(future, reverse=True)[:3])
                    future = []
                if hp >= need:
                    hot = race or b
                    if hot:
                        boost += wt
                    pay, v, w = self.class_value(d, hot)
                    if d <= self.stage:
                        bids.extend((v, w))
                    else:
                        future.extend((v, w))
                    value += pay
                    hp = max(0, hp - cost)
                    work += 1
                    local += d <= self.stage
                    b = False
                else:
                    if d not in I.CAMPS and self.active and (out < 5):
                        hp += self.scaled[out]
                        out += 1
                        value += 14 * self.price + 22
                    else:
                        hp += 40 if d in I.CAMPS else rest
                    hp = min(self.m, hp)
                    b = True
            value += sum(sorted(future, reverse=True)[:3])
            extra = len(self.days) - self.depth
            if extra:
                value += min(hp, 45 + 18 * extra) * min(3.6, 1.75 + 0.56 * extra)
                if b and self.days[self.depth] == self.days[self.depth - 1] + 1:
                    value += self.price * 8
                if self.active:
                    value += 26 * min(5 - out, extra)
            bids.extend([82.0] * min(self.stockleft, 3))
            bids.sort(reverse=True)
            for stock in range(4):
                scores[stock] += wt * (value + sum(bids[:stock]))
            moves += wt * work
            near += wt * local
            later += wt * hp
        self.rollcache[key] = dict(score=scores, moves=moves, near=near, hot=boost, hpNext=next_hp,
            end=later)
        return self.rollcache[key]

    def sweep_after(self, i):
        if not self.miss:
            return 1.0
        z = self.o['options'].get(i)
        if z:
            c = z['color']
            today = sum((v < self.cut <= v + g for v, g in zip(self.o['levels'][c], z['disc'])))
        else:
            today = sum((x == self.cut - 1 for row in self.o['levels'] for x in row)) if i == 51 else 0
        miss = self.miss - today
        if not miss:
            return 1.0
        if not self.reset:
            return 0.0
        return sat((self.reset * 0.97 + 0.55 - miss * 0.65) / (1.3 + 0.12 * self.reset))

    def after(self, i):
        z = self.o['options'].get(i)
        if z:
            return self.project(self.hp + z['hp'] + self.hit(z), sweep=self.sweep_after(i))
        h = self.scaled[self.first] if i == 51 else 40 if self.t in I.CAMPS else 51.4
        return self.project(min(self.m, self.hp + h), True, i == 51, self.sweep_after(i))


class Compare(Window):
    """Compare work and recovery, never re-rank training actions by the HP forecast."""

    def __init__(self, o, b, arm):
        super().__init__(o)
        self.b = b
        self.arm = arm
        self.e = I.Harvest(o, 'Triangle', b)
        self.base = {}
        self.marked = {}
        self.center = self.project(self.hp)
        self.rest = 51 if o['mask'][51] else 50

    def old(self, i):
        if i not in self.base:
            self.base[i] = self.e.score(i, True)
        return self.base[i]

    def mark(self, i):
        if i in self.marked:
            return self.marked[i]
        z = self.o['options'].get(i)
        p = self.after(i)
        e = self.e
        rest = i >= 50
        k = self.stock
        L = self.o['levels']
        if z:
            c = z['color']
            k -= z['cost']
            L = L[:]
            L[c] = [x + d for x, d in zip(L[c], z['disc'])]
            v = self.old(i)
            attr = 1.15 * (sum(z['gain']) + 0.56 * z['pt']) + 1.16 * e.power[z['slot']]
            if self.t >= 36:
                attr += 0.5 * (e.attributes(z['gain']) - sum(z['gain']))
            net = z['net']
            premium = 0.8 * v['heat']
            risk = v['risk']
        elif i == 51:
            L = [[min(100, x + 1) for x in r] for r in L]
            attr = (18, 25, 0, 31, 32)[self.first] + (8 if self.first == 4 else 0)
            attr += 17 * (self.o['mood'] < 5) + 14 * (self.first == 2 and self.o['bad_skin'])
            net = sum(map(sum, L)) - sum(self.o['colors'])
            premium = risk = 0
        else:
            net = premium = risk = 0
            attr = 17 * (self.t in I.CAMPS and self.o['mood'] < 5)
        vals = list(map(sum, L))
        useful = self.demand - max(0, 400 - vals[0]) - max(0, 400 - max(vals[1:]))
        level = self.price * (net - (net - useful) * 0.24 * sat((self.t - 32) / 25))
        gate = 0
        if self.miss:
            if self.reset:
                g = e.meeting(L, p['near'], 0, k) - e.meeting(self.o['levels'], p['near'], 0, k)
                gate = min(105, max(0, g * 0.19))
            else:
                won = sum((v >= self.cut for row in L for v in row))
                gate = (380 if self.past >= 12 else 90) * (won >= 12) + (196 if self.past
                    == 15 else 38) * (won == 15)
        waste = max(0, self.hp + (self.scaled[self.first] if i == 51 else 40 if self.t in I.CAMPS else 51)
            - self.m) if rest else 0
        fee = max(0, waste - 6) * (3.9 if i == 51 else 2.3)
        value = attr + premium + level + gate - risk - fee
        future = p['score'][k] - self.center['score'][self.stock]
        total = value + future
        x = self.marked[i] = dict(score=total, now=value, waste=waste, fee=fee, attr=attr, levels=level,
            risk=risk, gate=gate, heat=premium, future=future, work=p['moves'], stock=k, hp=p['hpNext'],
            boost=p['hot'])
        return x

    def decide(self):
        # Keep the upstream order inside each family of actions.
        b = self.b
        i = b if b < 50 else max(self.o['options'], key=lambda j: self.old(j)['score'])
        margin = self.mark(i)['score'] - self.mark(self.rest)['score']
        if self.arm == 'Spend':
            margin += 78
        if margin < -44 and b < 50:
            return self.rest
        if margin > 44 and b >= 50:
            return i
        return b

# Same-cost workout replacement. The 1100 threshold estimates use analysis/capacity.py.
STAT = [11.801394, 1.997505, -7.416519, -0.084249, -5.709861, -0.181411, 1.961384, 2.002397, -3.700451,
    1.83061, 2.597028, 3.836015, -0.617861, 0.557474, -0.852759, -0.36448, -0.298714, 1.170081, 0.36023,
    0.539555, -0.772865, 3.640379, 10.169115, -8.53997, -6.781011, -5.426595, -3.812593, 6.921222, 5.325389,
    4.124728, 2.143702, -1.179098, 11.439345, -15.112123, 5.938847, -2.951111, 1.508379, 0.059471, 3.864762,
    -0.426605, 0.205821, 0.221038, 6.445252]
SIGMA = [[102.27, 103.64, 98.04, 126.46, 135.88], [95.13, 91.59, 85.57, 109.77, 117.96], [82.57, 79.45,
    72.01, 87.03, 98.16], [59.03, 55.37, 48.87, 56.38, 66.83]]
CAL = [[1.37721, 1.29807, 0.879687], [1.45978, 1.22543, 0.881009], [1.62475, 1.29313, 0.883324],
    [1.40656, 1.18373, 0.879513]]


def public_inherit(e):
    # An estimate from initial cap offsets; reliability worsens after the first draw.
    t = e.t
    pending = (t <= 29) + (t <= 53)
    prior = 2 - pending
    return [6 * pending * min(18, max(0, (u - v - prior * 1.75) / (5.34 + prior))) for u,
        v in zip(e.o['caps'], (1700, 1500, 1500, 1500, 1300))]


def pre(e):
    inc = public_inherit(e)
    return [I.internal(x) + p + y for x, p, y in zip(e.o['stats'], e.passive, inc)]


def stat_input(e, j, x, n, h):
    t = e.t
    u = (t - 48) / 24
    w = math.sqrt(n + 1)
    z = e.cnt[j]
    f = e.fire
    g = e.o['growth'][j] / 15.0
    reach = (x + n * e.grow[j] - 1100) / (25 + 36 * w)
    group = max(-2.5, min(2.5, reach))
    a = (1100 - x) / (38 * w)
    room = max(0, min(2.5, a))
    need = max(0, min(2.0, (600 - x) / (25 + 22 * w)))
    prof = e.links / 3
    return (1.0, u, u * u, (h - 60) / 38, n / 10, w / 4, z, g, prof, prof * u, (f - 4) / 3, e.past == 15,
        e.past >= 12, int(t < 36), int(t >= 60), int(t >= 48), e.o['bad_skin'], e.o['mood'] - 4,
        min(2, e.heat[0]), min(2, e.heat[1]), int(e.f['stage'] >= 2), (5 - e.f['used']) / 3, j == 0, j == 1,
        j == 2, j == 3, u * (j == 0), u * (j == 1), u * (j == 2), u * (j == 3), z * u, g * u, group,
        max(0.0, group), room, room * u, need, int(x > 1100), int(x >= 1200), z * group, prof * group,
        int(x < 900), min(2, max(-2, a)))


def inner(x, w):
    return sum((a * b for a, b in zip(x, w)))


def three(m, k):
    a, b, c = (1.0, 0.0, 0.0)
    for mu, w in zip(m, SIGMA[k]):
        p = 0.5 + 0.5 * math.erf((mu - 1099.5) * 0.70710678 / w)
        q = 1 - p
        a, b, c = (a * q, b * q + a * p, c * q + b * p)
    p = max(0.005, min(0.995, 1 - a - b - c))
    f, g, _ = CAL[k]
    return 1 / (1 + math.exp(-f - g * math.log(p / (1 - p))))


class Priority:

    def __init__(self, e, first, old):
        self.e = e
        self.first = first
        self.z = e.o['options']
        self.old = old
        self.k = e.t // 12 - 2
        h = max(0, e.hp - 15)
        s = min(1, e.stock)
        n = e.budget(h, s).trainable
        ws = math.sqrt(e.n + 1)
        self.mu = [x + n * e.grow[j] + ws * inner(stat_input(e, j, x, n, h), STAT) for j,
            x in enumerate(pre(e))]
        self.rate = three(self.mu, self.k)
        self.prices = {}

    def mark(self, i, rate=False):
        key = (i, rate)
        if key in self.prices:
            return self.prices[key]
        z = self.z[i]
        e = self.e
        gain = [I.internal(x + v) - I.internal(x) for x, v in zip(e.o['stats'], z['gain'])]
        post = [x + y for x, y in zip(self.mu, gain)]
        q = three(post, self.k)
        if not rate:
            v = 850 * (q - self.rate)
        else:
            result = 0.0
            for x, y, cap in zip(self.mu, post, e.o['caps']):
                slope = 1.85 if x < 800 else 2.97 if x < 1000 else 4.43 if x < 1200 else 2.89
                result += max(0, min(I.internal(cap), y) - x) * slope
            result += 2.3 * z['pt']
            v = 0.37 * (result - 178)
        p = self.old(i)
        premium = v * (1 - 0.01 * z['fail'])
        d = self.prices[key] = dict(p, score=p['score'] + premium, after=q, add=premium)
        return d

    def decide(self, arm):
        # At high confidence only the optional rating-oriented variant seeks points per level.
        z = self.z
        o = self.e.o
        b = self.first
        y = z[b]
        if arm == 'Choice':
            arm = 'Spare' if self.rate >= 0.92 else 'Trim'
        rating = arm == 'Spare'
        cur = self.mark(b, rating)

        def merit(i):
            if i == b:
                return cur['score']
            x = z[i]
            if arm in ('Large', 'Trim',
                'Spare') and (x['color'] != y['color'] or x['cost'] != y['cost'] or x['disc'] != y['disc']):
                return -1000000000000.0
            v = self.mark(i, rating)
            d = v['after'] - cur['after']
            if arm == 'Large' and (d < 0.05 or x['fail'] > y['fail'] + 2):
                return -1000000000000.0
            return v['score']
        return max(z, key=merit)

# analysis/before.py and beforefit.py. One legal action per fork, then Lean.
# Weights are fixed at the end of the training subset (p25,p26,p35,p36).


def measurements(u, i, j):
    o = u.o
    z = o['options'][i]
    t = u.t
    f = u.f
    c = z['color']
    l = z['slot']
    v = u.mark(i)
    x = u.mark(j)
    a = u.old(i)
    stage = [p for p in o['people'] if p['kind'] == 'support' and p['at'] == l and (p['bond'] < 80)]
    bond = sum((min(80 - p['bond'], 7 + 5 * p['hint']) for p in stage))
    ready = sum((80 - p['bond'] <= 7 + 5 * p['hint'] for p in stage))
    other = sum((p['kind'] == 'support' and p['bond'] < 80 for p in o['people']))
    out = j == 51
    prior = int(o['last_nontrain'])
    before = o['colors'][c]
    fresh = int(before < 50 <= before + z['net'])
    return dict(t=t, vital=u.hp, stock=u.stock, out=int(out), friend=int(f['at'] == l), stage=f['stage'],
        ready=ready, bond=bond, unlit=other, prev=prior, links=u.links, nowpt=z['pt'], gains=sum(z['gain']),
        fail=z['fail'], net=z['net'], cost=z['cost'], hp=z['hp'], hpDiff=v['hp'] - x['hp'],
        work=v['work'] - x['work'], boost=v['boost'] - x['boost'], quote=v['score'] - x['score'],
        immediate=v['now'] - x['now'], life=v['future'] - x['future'], waste=x['waste'], attr=a['attr'],
        bill=a['bill'], heat=a['heat'], gate=a['meet'], fire=int(c == 0 and fresh), cross=fresh,
        red=int(c == 1 and fresh), hot=int(o['heat'][0] > 0), tax=int(t >= 9 and u.stock >= 11 - t))


def design(r):
    # Keys come only from the present pre-debut menu.
    d = (r['t'] - 6) * 0.35
    h = (r['vital'] - 55) / 15
    u = (r['net'] - 16) / 7
    c = r['cost']
    l = (r['links'] - 2.7) * 0.7
    s = r['stock'] - 1.5
    last = r['t'] == 10
    w = r['waste'] / 17
    out = r['out']
    b = (r['bond'] - 10) / 8
    a = (r['attr'] - 166) / 96
    p = r['prev']
    cal = r['quote'] / 140
    return (1.0, d, h, h * h, h * d, l, l * d, s, s * d, s * h, c, c * d, c * s, a, a * d, b, b * d,
        r['ready'], r['unlit'] - 4, w, w * d, out, out * h, r['friend'], r['stage'] - 1, p, p * u, u, u * l,
        u * d, r['fail'] / 5, r['fire'], r['cross'], r['red'], r['hot'], r['tax'], last, last * u, last * s,
        last * h, last * w, last * cal, r['work'] + 0.6, r['boost'], cal, r['immediate'] / 230,
        r['life'] / 230, r['hpDiff'] / 50, r['gate'] / 90, r['heat'] / 75, r['bill'] / 120,
        (r['hp'] + 15) / 4, (r['gains'] - 55) / 24, (r['nowpt'] - 19) / 8)

FORMATION = {'Long': [-0.53621, -10.41157, 1.17724, 2.87361, 6.1032, -8.41969, 0.96499, -9.54213, -1.69679,
    -1.86858, -7.1571, -5.06694, 0.2497, 12.49738, -2.44284, 0.52086, 0.83071, 2.12473, -1.58908, -1.31236,
    -2.26501, 5.73264, 7.8916, 3.73739, 3.31971, 4.13926, 12.03539, 17.79251, -1.71625, -2.24934, -3.67019,
    1.05256, 0.08438, 3.23111, -7.78664, 4.14498, 15.37628, -0.42569, -16.55315, 3.45051, 5.13073, 8.7517,
    -0.11658, 23.16051, 37.51712, 5.05331, 17.78319, 0.38766, 12.13176, 1.00784, -10.25452, -3.92205,
    -5.72824, 1.10416], 'Joint': [-0.18934, -2.56277, 2.54756, -0.99185, -8.19753, -4.2798, 6.46872,
    -6.44045, -3.35073, -1.70101, -6.26428, -6.26978, -2.87756, -1.68393, -4.11585, -0.8752, 9.42042,
    -3.44262, -1.38633, 1.2733, -6.17318, -1.27551, 7.45825, -9.90387, 1.47523, -0.06166, 0.58654, 8.17163,
    1.48838, -5.80362, -2.61231, -2.91559, 5.85937, 6.06485, -6.05124, 1.51136, 5.89862, 1.44339, -7.31131,
    5.15607, 5.21326, 2.61037, 0.30797, 11.93757, 11.9022, 2.85591, 4.38891, -0.2818, 1.36121, -0.14364,
    -5.92871, -5.67647, -2.18292, 0.82873]}


def debut(o, original, arm, d):
    if arm in ('Switch', 'Lean') or o['vital'] > 80:
        if original >= 50:
            return original
        e = I.Harvest(o, 'Triangle', original)
        return max(o['options'], key=e.score)
    u = Compare(o, original, 'Route')
    i = max(o['options'], key=lambda j: u.old(j)['score'])
    j = u.rest
    initial = i if original < 50 else original
    if arm in ('Long', 'Agree'):
        inputs = design(measurements(u, i, j))

        def predict(k):
            return sum((x * w for x, w in zip(inputs, FORMATION[k])))
        gap = predict('Long')
        if arm == 'Agree':
            other = predict('Joint')
            gap = 0 if gap * other < 0 else 0.5 * gap + 0.5 * other
        toll = 35
    else:
        gap = u.mark(i)['score'] - u.mark(j)['score']
        toll = 44
    if d is not None:
        d.update(initial=initial, margin=gap, threshold=toll, work=u.mark(i), recover=u.mark(j))
    return i if gap > toll else j if gap < -toll else initial

# Optional Shield: estimate the chance of missing the next 12/15 crossing. analysis/coverage.py.
CDF = [[[0.687971, 0.346057, 0.107484, 0.008875, 0.002804, 0.001683, 0.001682, 0.000515, 0.000112, 6.5e-05,
    0, 0, 0, 0], [0.709576, 0.480718, 0.340713, 0.286421, 0.284825, 0.172213, 0.172088, 0.052641, 0.011467,
    0.006681, 1.9e-05, 0, 0, 0], [0.756868, 0.606665, 0.530108, 0.502728, 0.502331, 0.301651, 0.301646,
    0.085155, 0.018689, 0.011071, 1e-06, 0, 0, 0]], [[0.689408, 0.352318, 0.113735, 0.01135, 0.003412,
    0.001826, 0.001796, 0.000614, 0.000131, 7.2e-05, 4e-06, 0, 0, 0], [0.709859, 0.487821, 0.345155,
    0.288447, 0.284638, 0.173882, 0.171353, 0.058545, 0.012498, 0.006917, 0.000398, 8e-06, 0, 0],
    [0.756604, 0.606235, 0.529194, 0.501554, 0.501055, 0.300968, 0.300859, 0.085218, 0.018691, 0.011055,
    1.7e-05, 0, 0, 0]], [[0.699198, 0.424641, 0.18597, 0.045872, 0.011096, 0.003796, 0.002847, 0.00174,
    0.000447, 0.000155, 6.9e-05, 1.1e-05, 0, 0], [0.712913, 0.539913, 0.377952, 0.305798, 0.284045, 0.189091,
    0.167611, 0.102395, 0.026319, 0.009116, 0.004059, 0.000669, 0, 0], [0.749091, 0.596526, 0.504001,
    0.468063, 0.463224, 0.282023, 0.277511, 0.089788, 0.020517, 0.010797, 0.000853, 0.00014, 0, 0]],
    [[0.69642, 0.482548, 0.243785, 0.082811, 0.018279, 0.005871, 0.003288, 0.002613, 0.000853, 0.00022,
    0.00015, 3.7e-05, 0, 0], [0.716175, 0.575357, 0.400508, 0.320669, 0.284585, 0.203074, 0.167086, 0.13288,
    0.043398, 0.011187, 0.007622, 0.001857, 2e-06, 0], [0.717077, 0.576203, 0.403509, 0.324864, 0.28955,
    0.205427, 0.170149, 0.132053, 0.042936, 0.011199, 0.007472, 0.00182, 2e-06, 0]],
    [[0.698165, 0.525753, 0.26028, 0.120088, 0.026141, 0.008225, 0.004063, 0.002731, 0.001211, 0.000305,
    0.00016, 7.2e-05, 1.6e-05, 1e-06], [0.714118, 0.597384, 0.404639, 0.335249, 0.284118, 0.214741, 0.165506,
    0.14107, 0.062537, 0.015749, 0.008245, 0.003712, 0.000814, 3.3e-05], [0.714137, 0.597462, 0.404801,
    0.335489, 0.284406, 0.214968, 0.165686, 0.141218, 0.062602, 0.015765, 0.008254, 0.003716, 0.000815,
    3.3e-05]], [[0.705378, 0.639736, 0.296892, 0.219534, 0.047376, 0.01457, 0.006285, 0.002906, 0.002143,
    0.000538, 0.000168, 0.000167, 6.1e-05, 2e-06], [0.706733, 0.656756, 0.411592, 0.376477, 0.282425,
    0.247065, 0.160513, 0.158553, 0.11692, 0.029364, 0.009146, 0.009108, 0.003344, 0.000134],
    [0.706735, 0.656776, 0.411723, 0.376657, 0.282695, 0.247331, 0.16069, 0.158732, 0.117052, 0.029397,
    0.009156, 0.009118, 0.003348, 0.000134]], [[0.705435, 0.640637, 0.29718, 0.220321, 0.047544, 0.01462,
    0.006303, 0.002908, 0.002151, 0.00054, 0.000168, 0.000168, 6.2e-05, 2e-06], [0.706671, 0.657252,
    0.411649, 0.376821, 0.282411, 0.247335, 0.160471, 0.158698, 0.117374, 0.029478, 0.009153, 0.009153,
    0.003365, 0.000135], [0.706673, 0.657271, 0.411781, 0.377001, 0.282681, 0.247602, 0.160648, 0.158877,
    0.117506, 0.029511, 0.009163, 0.009163, 0.003369, 0.000135]]]


def ready(o):
    return [min(2, sum((p['kind'] == 'support' and p['typ'] == j and (p['bond']
        >= 80) for p in o['people']))) for j in range(5)]


def colors(stock, n):
    # Uniform independent colour of each of n eligible lanes. Pick the best destination support.
    v = [0.0] * (n + 1)
    for t in range(n + 1):
        for a in range(n - t + 1):
            b = n - t - a
            count = math.comb(n, t) * math.comb(n - t, a)
            supply = t + (0 if not stock else max(a, b) if stock == 1 else a + b)
            for k in range(supply + 1):
                v[k] += count / 3 ** n
    return v
LINKS = tuple((tuple((colors(s, n) for n in range(6))) for s in range(3)))


def convertible(L, cut, goal, stock, boost, table):
    need = goal - sum((x >= cut for r in L for x in r))
    if need <= 0:
        return 1.0
    if need > 5:
        return 0.0

    def p(j, d):
        d -= 3 * boost
        return 1.0 if d <= 3 else 0.0 if d > 17 else table[j][d - 4]
    if need == 1:
        # With any conversion, every lane can be hit. Without a token its current colour must match.
        miss = 1.0
        for j in range(5):
            q = [p(j, cut - r[j]) for r in L if r[j] < cut]
            if q:
                miss *= 1 - (max(q) if stock else sum(q) / 3.0)
        return 1 - miss
    cost = min(2, stock)
    a = LINKS[cost]
    bycolor = []
    for r in L:
        ps = [p(j, cut - x) for j, x in enumerate(r) if x < cut]
        if len(ps) < need:
            continue
        # Distribution of how many lanes would clear the threshold if reached.
        pi = [1.0]
        for u in ps:
            pi.append(0.0)
            for i in range(len(pi) - 1, 0, -1):
                pi[i] = pi[i] * (1 - u) + pi[i - 1] * u
            pi[0] *= 1 - u
        bycolor.append(sum((pi[i] * a[i][need] for i in range(need, len(pi)))))
    # Different choices of destination share cards. Approximate this final union only.
    return 1 - math.prod((1 - v for v in bycolor))


def table_for(o):
    links = min(6, sum((p['link'] for p in o['people'])))
    return [CDF[links][a] for a in ready(o)]


class Secure:

    def __init__(self, o, window, plan):
        self.o = o
        self.u = window
        self.plan = plan
        self.L = I.W.aftermath(o, plan)
        self.d = window.reset
        self.cut = window.cut
        self.w = sum((x >= self.cut for r in self.L for x in r))
        self.z = o['options']
        self.trace = {}

    def exposure(self, goal):
        u = self.u
        if self.w >= goal:
            return 0.0
        if not self.d:
            return 1.0
        i = self.plan
        k = u.stock - self.z.get(i, {}).get('cost', 0)
        days = u.days[:self.d]
        left = min(self.d, max(0.0, u.after(i)['near']))
        table = table_for(self.o)
        # Approximate risk that none of the remaining workouts independently closes this hole.
        risk = 1.0
        used = 0.0
        canOut = u.active and u.first + int(i == 51) < 5
        if canOut and any((d not in I.CAMPS for d in days)):
            if sum((x >= self.cut - 1 for r in self.L for x in r)) >= goal:
                risk = 0.2 if left < 0.5 else 0.58
        cache = {}
        for j, d in enumerate(days):
            boost = not j and i >= 50 or d - 1 in self.o['goals']
            s = min(2, max(0, k - int(used)))
            key = (s, boost)
            if key not in cache:
                cache[key] = convertible(self.L, self.cut, goal, s, boost, table)
            p = cache[key]
            if left > 0:
                risk *= 1 - min(1, p) * min(1.0, left)
                used += 0.39 * min(1.0, left)
                left -= 1.0
        return max(0.0, min(1.0, risk))

    def decide(self):
        u = self.u
        i = self.plan
        d = self.d
        w = self.w
        if d > 4 or u.past < 12:
            return i
        if w < 12:
            goal = 12
        elif u.past == 15 and w < 15 and (d <= 2):
            goal = 15
        else:
            return i
        if goal == 12 and u.e.past < 12 or goal - w > 5:
            return i
        alternatives = []
        for j in (*self.z, u.rest):
            if j == i:
                continue
            board = I.W.aftermath(self.o, j)
            if sum((v >= self.cut for row in board for v in row)) >= goal:
                alternatives.append(j)
        if not alternatives:
            return i
        risk = self.exposure(goal)
        credit = (650 if goal == 12 else 460) * risk
        current = u.mark(i)
        old = u.old(i) if i < 50 else None

        def price(j):
            if j == i:
                return 0.0
            v = u.mark(j)
            if j < 50 and old:
                value = u.old(j)['score'] - old['score']
            else:
                value = v['score'] - current['score']
            value += credit * (1 - 0.01 * self.z.get(j, {}).get('fail', 0))
            if goal == 12 and d and (u.e.spare < -38):
                value -= 60
            self.trace[j] = (value, credit, risk, goal, v['score'] - current['score'])
            return value
        return max([i, *alternatives], key=price)


def decision(o, arm, original, d=None):
    if arm not in ARMS:
        raise ValueError(arm)
    t = o['turn']
    if not o['options'] or t >= 72 or t == 11:
        return original
    if t < 11:
        return debut(o, original, arm, d)
    u = Compare(o, original, 'Spend' if o['last_nontrain'] else 'Route')
    action = u.decide()
    if d is not None:
        d.update(before=original, interim=action, agenda=[t for t, _, _, _ in u.future],
            window=[u.mark(i) for i in d['actions']])
    if t >= 24 and action < 50 and (arm != 'Switch'):
        p = Priority(u.e, action, u.old)
        action = p.decide('Choice' if arm == 'Guide' else 'Large')
        if d is not None:
            d.update(rate=p.rate, mu=p.mu, after=action, priority=[p.mark(i, arm == 'Guide' and p.rate
                >= 0.92) for i in d['actions'] if i < 50])
    if arm == 'Shield' and u.reset <= 4 and (u.past >= 12):
        repair = Secure(o, u, action)
        action = repair.decide()
        if d is not None:
            d['guard'] = repair.trace
    return action


def choose(o, cap, arm, original):
    """The host has already enforced the risk and calendar constraints in the action mask."""
    return decision(o, arm, original)


def describe(o, cap, arm, original, actions):
    """Recompute a visible explanation for development review without retaining state."""
    d = dict(actions=list(actions))
    d['chosen'] = decision(o, arm, original, d)
    return d
