# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""UAF 战马 R2。全部模型仅使用本日菜单和已知日历。

按是否训练、训练排序两个步骤计算。每次调用新建一个 Menu，离开盘面即释放。
Glide 使用单手反事实定价，Blend 兼顾五维过线，Duo 再考虑节省的课数。
Vote 挑选在三种估价下最大损失最小的课。Value 偏向实得 Pt，Scale 把它纳入比较。
Select 仅在预计的底线补课量和失败风险受限时追加 Pt 激励。
训练来源与拟合方法见 NOTES.md。主评估采用宿主的可花 Pt，绝不读取赛后结果。
"""
from math import erf, sqrt
from . import incumbent as I
from .incumbent import raw, shown, sat, soft
ARMS = ('Glide', 'Blend', 'Duo', 'Vote', 'Value', 'Scale', 'Select')

# Conditionally expected attribute production after passive payments.
# Fitted on dev0 / dev1 only. analysis/ace_forecast.py and analysis/fit.py.


def payment(o):
    # One remaining inheritance pays 6 per star in internal units.
    t = o['turn']
    unseen = int(t <= 29) + int(t <= 53)
    before = 2 - unseen
    caps = o['caps']
    scale = 5.34 + before
    # The random cap gain after each inheritance averages 1.75 display.
    return [6 * unseen * max(0, min(18, (v - b - 1.75 * before) / scale)) for v, b in zip(caps, (1700, 1500,
        1500, 1500, 1300))]


def expected(e):
    n = e.n
    inc = payment(e.o)
    # The availability of the next outing is public. No information from a hidden profile.
    if e.f and e.f['stage'] >= 2:
        for rank, p in enumerate(e.o['friend_rules']['outings'][e.f['used']:]):
            weight = sat((n - 1 - 3 * rank) / 7) * e.f['stat_scale']
            for j, key in ((0, 'speed'), (4, 'wisdom')):
                if 'great' in p:
                    bonus = 0.75 * p['great'].get(key, 0) + 0.25 * p['normal'].get(key, 0)
                else:
                    bonus = p.get(key, 0)
                inc[j] += weight * bonus
    common = 4 + 0.38 * n
    return [v + common + x for v, x in zip(e.perm, inc)]


class Supply:
    """End-of-career course mix, in raw stat units, using public slot types only."""

    def __init__(self, e):
        o = e.o
        self.o = o
        n = e.n
        self.e = e
        self.D = expected(e)
        self.raw = [raw(x) for x in o['stats']]
        self.targets = [[raw(x) for x in o[k]] for k in ('floor', 'target')]
        self.k = k = max(0.2, min(n, 0.837 * n + 0.014 * (e.h - 66) + 0.15 * sat((e.t - 55) / 15)))
        # Conditional yield of a selected primary exercise varies with the season.
        ratio = self.ratio = 1 + 0.00565 * (e.t - 24) + 0.04 * sat((e.t - 62) / 8)
        rise = [1 + 0.01 * g for g in o['growth']]
        usual = (7, 5, 4.45, 4.8, 5.05)
        self.shares = [ratio * v for v in usual]
        self.rate = [max(26, ratio * a * (1 + 0.25 * min(2, c)) * x - p) for a, c, x,
            p in zip((53, 48, 46, 49, 48), e.base.counts, rise, self.shares)]
        self.cross = tuple((ratio * a * x for a, x in zip((11, 8.6, 11.5, 10, 5, 13.4), (rise[2], rise[1],
            rise[3], rise[0], rise[2], rise[0]))))
        # Uniform collateral on all courses, then the net cross-slot effects.
        self.start = [x + p + q * k for x, p, q in zip(self.raw, self.D, self.shares)]
        self.need = [[max(0, x - y) for x, y in zip(goals, self.start)] for goals in self.targets]
        self.ref = [self.solve(*v) for v in self.need]
        a, b = self.ref
        lo = sum(a)
        hi = sum(b)
        if k < lo:
            mix = [x * k / lo for x in a]
        elif k < hi:
            z = (k - lo) / max(0.01, hi - lo)
            mix = [x + (y - x) * z for x, y in zip(a, b)]
        else:
            mix = [x + (k - hi) * p for x, p in zip(b, (0.32, 0.21, 0.1, 0.17, 0.2))]
        aa, bb, cc, dd, ff = mix
        st, pw, gt, sp, gp, ws = self.cross
        extra = (sp * dd + ws * ff, pw * cc, st * aa + gp * dd, gt * bb, 0)
        self.end = [x + y * z + w for x, y, z, w in zip(self.start, mix, self.rate, extra)]
        self.width = [24 + sqrt(0.4 + k * 0.05 + q) * (0.72 * r) for q, r in zip(mix, self.rate)]
        self.capacity = (k, lo, hi)

    def solve(self, s, b, p, g, w):
        vs, vb, vp, vg, vw = self.rate
        st, pw, gt, sp, gp, ws = self.cross
        w /= vw
        g0 = g
        g /= vg
        for _ in (0, 1, 2):
            a = max(0, (s - sp * g - ws * w) / vs)
            f = max(0, (p - st * a - gp * g) / vp)
            l = max(0, (b - pw * f) / vb)
            g = max(0, (g0 - gt * l) / vg)
        return (a, l, f, g, w)


def features(p, j):
    e = p.e
    t = e.t
    k, lo, hi = p.capacity
    x, y = (p.ref[0][j], p.ref[1][j])
    v = p.rate[j]
    est = p.end[j]
    m = sqrt(k + 1)
    slot = e.base.counts
    base = 0.148 + 0.049 * min(2, slot[j])
    a = (x - base * k) / m
    b = (y - base * k) / m
    shift = (est - p.targets[0][j]) / v
    phase = (t - 46) / 25
    energy = (e.h - 69) / 36
    deck = slot[j] - 1
    raw = (p.targets[0][j] - p.start[j]) / v
    # Available growth and calendar. No labels or identifying patterns.
    return (1, phase, energy, (k - lo) / m, (k - hi) / m, a, b, min(0, raw), shift, deck, int(j == 0),
        int(j == 1), int(j == 2), int(j == 3), phase * a, phase * b, phase * shift, phase * int(j == 0),
        phase * int(j == 1), phase * int(j == 2), phase * int(j == 3), max(0, a), max(0, b), e.hits[0] / 2,
        e.hits[1] / 2, e.s / 3)

# Training source: dev0,dev1 only. Regularized fit of residual future increments.
COEF = (0.7553, 0.0229, -0.0942, 0.0605, 0.0847, -0.407, -0.2281, -0.1834, -0.3501, 0.0239, 0.1679, -0.2681,
    0.144, 0.2837, 0.0728, 0.1505, -0.1905, -0.2145, 0.0645, 0.1103, -0.1961, -0.3269, -0.2672, 0.0013,
    0.0085, -0.0058)
SD = ((96, 100, 56, 73, 71), (90, 96, 52, 72, 67), (87, 88, 49, 68, 63), (70, 70, 39, 52, 51))


def chance(x):
    return 0.5 + 0.5 * erf(0.70710678 * x)


class Completion:

    def __init__(self, p):
        self.p = p
        e = p.e
        self.sd = SD[e.t // 12 - 2]
        self.mid = []
        self.ration = []
        for j, v in enumerate(p.end):
            x = features(p, j)
            mu = v + p.rate[j] * sum((a * b for a, b in zip(COEF, x)))
            self.mid.append(mu)
            self.ration.append(0.63 * soft(x[5] * 2) + 0.37 * soft(x[6] * 1.6))
        sub = sum(self.ration) / 5
        self.ration = [r - sub for r in self.ration]
        self.lo, self.hi = p.targets
        self.prob0 = [chance((x - y) / w) for x, y, w in zip(self.mid, self.lo, self.sd)]
        self.prob1 = [chance((x - y) / w) for x, y, w in zip(self.mid, self.hi, self.sd)]

    def bonus(self, g):
        """Smoothed marginal value of both five-dimensional crossings."""
        low = high = low2 = high2 = 1
        delta = 0
        for j, (x, h) in enumerate(zip(self.p.o['stats'], g)):
            v = raw(x + h) - raw(x)
            delta += v
            y = self.mid[j] + v
            s = self.sd[j]
            low *= self.prob0[j]
            high *= self.prob1[j]
            low2 *= chance((y - self.lo[j]) / s)
            high2 *= chance((y - self.hi[j]) / s)
        return 165 * ((high2 + 0.0002) ** 0.32 - (high + 0.0002) ** 0.32) + 72 * (low2 - low) - 0.055 * delta

# Camp recovery contrast on CashIn menus. analysis/camp_learn.py (Upper).
CAMP_WEIGHTS = [-14.61657, -9.73231, -0.96731, -2.56928, -3.05273, 6.50736, 2.22541, 2.94853, 0.57619,
    0.17906, 2.71354, 2.04752, -6.30234, -4.64761, 3.57627, -5.00001, 5.17365, 5.85799, -3.6908, 0.67069,
    2.2167, -0.29284, 1.41571, 1.88847, 0.55486, -28.17768, -5.2872, 3.1945, -15.90276, 6.50736, 4.23113,
    2.07813, 2.39028, -0.63189, -5.6372, 2.86958, 1.09962, -0.60123, -0.02447, -4.04764, -1.04731, -1.13208,
    2.84252, 3.64084, -2.05846]


def period(o):
    t = o['turn']
    goals = o['goals']
    for first in (36, 60):
        if not first - 9 <= t <= first + 10:
            continue
        if t < first:
            k = -sum((d not in goals for d in range(t, first)))
        elif t < first + 4:
            k = t - first
        else:
            k = 4 + sum((d not in goals for d in range(first + 4, t)))
        if -3 <= k <= 5:
            return (k, int(first == 60))
    return (9, 0)


def learn_input(p, late, cap, h, room, stock, red, blue, debt, boost, rec, face, pay, risk, rainbow, cost,
    friend, pt, margin, hpGap, riskGap, cover, expiry, interval):
    pre = p < 0
    inside = 0 <= p < 4
    post = p >= 4
    v = (h - 75) / 25
    d = (face - 112) / 43
    g = max(-2.5, min(2.5, margin / 100))
    wc = min(1, max(0, (94 - h) / 26))
    exc = max(0, 1 - room / 42)
    delta = (h + cost + 4.3 * friend + 1.8 * interval + 15 * (p == -1 and debt <= 1) - 53) / 20
    miss = max(0, min(2, 1 - delta))
    low = min(1, max(0, -delta))
    return (1.0, late, pre, post, inside and p < 2, p == -1, p == 3, interval > 1, cap / 20.0, v, exc, wc,
        red > 0, blue > 0, min(debt, 4) / 3.0, stock / 2.0, boost, rec == 51, d, pay, risk / 10.0, rainbow,
        (cost + 17) / 6, friend, (pt - 31) / 15, g, hpGap / 115, riskGap / 70, cover / 110, expiry, miss,
        low, low * inside, miss * pre, d * pre, d * post, v * pre, v * post, exc * pre,
        int(red > 0 and inside), int(blue > 0 and pre), int(pay > 0 and expiry), min(2, max(-2, delta)),
        min(2, max(0, (55 - h) / 15)), min(2, max(0, (risk - 9) / 7)))


def camp_offer(o, cap, original, e):
    p, late = period(o)
    if p > 5:
        return {}
    train = original if original < 50 else max(e.z, key=lambda i: e.raw[i]['score'])
    recovery = e.rest
    v = e.z[train]
    x = e.raw[train]
    y = e.raw[recovery]
    diff = x['score'] - y['score']
    inputs = learn_input(p, late, cap, e.h, e.m - e.h, e.s, e.hits[1], e.hits[0], e.base.left,
        int(o['last_nontrain']), recovery, sum(v['gain']) + 0.55 * v['pt'], v['cost'], v['fail'],
        v['rainbow'], v['hp'], int(e.f['at'] == v['slot']), v['pt'], diff, x['hp'] - y['hp'], x['risk'],
        x['cover'] - y['cover'], int(not e.dates), e.free[0] - e.t)
    bonus = sum((u * v for u, v in zip(inputs, CAMP_WEIGHTS)))
    return dict(position=p, workout=train, recover=recovery, price=diff, forecast=0.55 * diff + bonus)

# Same-state workout intervention series. analysis/workout.py, workfit.py, surplus.py.
GOAL = [-4.9597, -3.52613, -5.54398, -6.18791, -1.02406, 2.7805, 0.16949, -0.92391, -0.67458, 2.30925,
    7.36111, -0.54382, 0.68595, -1.43716, -0.85464, -1.73229, -3.25724, 1.91387, 1.01164, 0.05767, -1.73838,
    2.71305, -0.33219, 0.28826, -4.06658, -6.46569, -2.04955, -2.49011, 0.50952, -7.51427, -2.05917,
    -3.94867, -2.98877, -3.90213, -2.31316, 1.19704, 3.28417, 0.74481, 2.69987, 3.0896, -1.09431, -1.47014,
    3.6913, -0.95565, 2.15216, 2.24693, 3.7906, 2.85167, -0.37175, 0.8183, -0.71132, 0.06518, 1.16681,
    2.62218, -5.0615, 3.80191, 0.04206, -1.01011, 1.08417, 0.07017, -1.60542, -2.77689, 6.07444, 2.38208,
    -3.03855, -1.91937, -0.71661, 0.27585, 2.46466, -2.05687, -3.26834, 2.42169, -2.98414, -0.85297, 3.8068,
    5.8017, -1.6978, 4.79531, -3.81658, -1.93597, -3.63148, 1.34536, 0, -0.47388, 2.11489]


def receipt(e, i, x):
    o = e.o
    v = o['options'][i]
    cost = v['cost']
    f = v['fail'] * 0.01
    t = e.t
    s = (t - 48) / 24
    stock = e.s
    gain = v['gain']
    pt = v['pt']
    net = v['net']
    k = v['color']
    slot = v['slot']
    red = int(k == 1)
    blue = int(k == 0)
    cut = e.cut
    levels = o['levels'][k]
    last = stock == cost and cost > 0
    cross = (o['colors'][k] + net) // 50 - o['colors'][k] // 50
    h = max(0, e.hits[k] - 1)
    ready = cross and h == 0
    avail = min(1.0, e.n / 6)
    covered = sum((x < cut <= x + y for x, y in zip(levels, v['disc'])))
    short = sum((min(max(0, cut - x), y) for x, y in zip(levels, v['disc'])))
    close = covered == e.base.left and covered > 0
    friend = int(e.f['at'] == slot and e.f['stage'] > 0)
    effort = v['hp'] + friend * 0.4 * int(7 * e.f['hp_scale'])
    value = sum(gain) + 0.55 * pt
    steps = [I.raw(min(cap, a + g)) - I.raw(a) for a, g, cap in zip(o['stats'], gain, o['caps'])]
    raw = sum(steps)
    a = 0.0
    b = 0.0
    skew = 0.0
    extra = 0.0
    scarce = 0.0
    under = 0.0
    past = 0.0
    for j, u in enumerate(steps):
        start, lo, hi, mid, width = e.urgency[j]
        a += u * lo
        b += u * hi
        skew += u * max(0.0, lo - 0.5)
        extra += u * (mid > I.raw(o['target'][j]))
        scarce += u / (e.base.counts[j] + 1)
        under += u * min(1.0, max(0.0, (I.raw(o['floor'][j]) - start) / 240.0))
        past += u * (o['stats'][j] >= 1200)
    remain = min(1, len(e.dates) / 4)
    weather = int(t in I.CAMP)
    need = max(0, e.base.left - covered)
    pre = int(e.meet in (35, 59) and len(e.dates) <= 2)
    right = I.sat((e.t - 47) / 20)
    place = I.sat((e.t - 58) / 10)
    s1 = I.sat((70 - e.h) / 30)
    level = net / 19
    prob = 1.0 - f
    z = [x['gain'] / 75, x['extra'] / 40, x['heat'] / 60, x['cover'] / 135, x['hp'] / 60,
        x['inventory'] / 90, x['risk'] / 90, value / 60, raw / 65, pt / 20, level, a / 34, b / 45, skew / 15,
        extra / 40, scarce / 40, under / 50, past / 30, level * blue, level * red, level * red * right,
        level * blue * right, level * place, cross * red, cross * blue, cross * avail, int(ready and red),
        int(ready and blue), int(cross and h > 0), covered / 3, short / 12, int(close),
        int(need > 0 and last), int(need > 0 and cost > 0) * remain, cost, cost * remain, int(last) * remain,
        int(cost == 2), cost * int(e.hits[1] > 0), cost * weather, cost * s, effort / 6, friend,
        (effort + 16) * s1 / 6, (effort + 16) * pre / 6, v['rainbow'], v['links'] / 3,
        e.base.contact[slot] / 15, f * 10, f * 10 * int(f >= 0.2), f * 10 * weather, pt * s / 25,
        value * s / 70, raw * s / 60, net * s / 20, value * weather / 65, raw * place / 75, a * right / 40,
        b * right / 48, short * place / 12, int(stock == 0) * pt / 22, level * int(stock == 0),
        int(need == 0 and last) * remain, x['inventory'] * s / 75, x['cover'] * s / 120, x['heat'] * s / 60,
        x['gain'] * s / 80, int(e.hits[1] > 0) * value / 65, level * int(e.hits[1] > 0),
        cost * int(e.hits[0] > 0)]
    z.extend((u / 50 for u in steps))
    z.extend((u * s / 50 for u in steps))
    z.extend((min(1.0, e.base.counts[j] / 2) * u / 45 for j, u in enumerate(steps)))
    return z
INDEX = [0, 2, 3, 4, 5, 6, 10, 23, 24, 25, 26, 27, 29, 30, 31, 32, 34, 35, 36, 37, 39, 40, 41, 42, 43, 44,
    47, 48, 49, 50, 63]

SURPLUS = [2.63585, -3.75009, 4.92346, 1.97098, -5.84516, -0.0039, 4.06689, -2.41201, 4.53169, -1.05711,
    -2.99214, 4.56063, 1.68691, 2.47928, 4.38348, -2.15634, -4.82685, -4.67724, -2.16697, -0.8123, -1.1778,
    -1.31517, 1.85853, 1.48431, 0.49613, -0.26336, 2.76491, -0.40202, 0.36393, -0.66864, 0.53319]

# Course production matrix, by primary workout and elapsed season. analysis/mixfit.py.
MIX = {'work': [[79.943955, -24.710257, 5.221147, -26.418012, -2.895258, -32.837156, -5.208033, -0.551607,
    -0.644699, -1.902893, 2.7386, -61.600662, 14.917366, 4.079576, 5.539621, -6.501123, 1.039931, 11.115446,
    -4.94492, -6.96921, -7.8113], [-1.737141, -1.922284, -1.144768, 3.51074, 0.610567, 0.493183, 0.474365,
    0.166758, 0.244368, 1.025317, -1.266408, 4.799405, -3.055839, 1.913112, -1.327509, 0.25642, -1.048042,
    -2.681947, -4.745189, 1.369705, 1.564323], [-1.853948, -3.395367, 0.530518, 3.37307, 0.287924, -1.861218,
    1.75909, 0.035491, 0.247357, -0.731586, -0.841674, 3.354329, -1.827174, 5.331738, -3.607193, -0.283641,
    -1.064049, -3.008742, -3.642109, 1.253865, 0.80773], [5.057532, -6.266448, 1.140805, -3.677874, 0.144284,
    -1.128014, 2.187835, 0.343412, -0.083717, 0.21061, -0.56564, 3.039128, 0.476532, 2.8512, -2.676041,
    -0.228626, -0.529456, -0.517143, -4.891864, -1.003643, -0.125835], [40.082623, -6.384047, -0.694788,
    -2.696664, -0.617267, -0.024099, -0.195482, -0.089828, 0.117095, -0.653231, -0.514689, -24.08063,
    -6.870527, 2.761431, 0.579892, -0.527313, -0.662197, 0.073344, -4.902245, -0.445072, 0.117028]],
    'prim': [[[92.939614, 0.03098, 3.803877, 3.803877, -4.87071], [7.167629, 0.002389, 0.94186, 0.94186,
    0.485728], [20.867222, 0.006956, 2.130259, 2.130259, 0.066996], [7.32786, 0.002443, 1.097228, 1.097228,
    0.555388], [7.887567, 0.002629, 1.014015, 1.014015, 0.313374]], [[8.690277, 1.53554, 1.567531, 1.350591,
    0.140249], [69.169652, 19.891186, 9.804406, 6.017887, -0.736143], [5.926619, 1.214859, 1.918058,
    0.738042, 0.478117], [16.831962, 0.97295, 3.21143, 1.478735, 0.246068], [6.428653, 0.494517, 1.861682,
    0.344038, 0.554816]], [[8.230764, 0.980547, 0.326, -0.309938, -0.328584], [18.849452, 4.235825, 1.925952,
    0.25793, -0.161569], [72.594444, 18.084659, 4.7414, -0.609692, -1.761299], [6.578267, 1.64646, 1.263255,
    0.269128, 0.281596], [6.503228, 1.303771, 1.16501, -0.0318, 0.379977]], [[20.382957, 5.663583, 3.108865,
    1.295464, -0.471689], [5.75561, 0.543396, 1.875211, 0.759453, 0.566448], [11.739701, 0.406389, 2.954475,
    1.233045, 0.682199], [73.820859, 10.861867, 9.564985, 3.138273, -1.697397], [6.523644, 0.583568,
    2.093587, 0.714462, 0.55695]], [[21.7033, 0, 2.54105, 0, -1.098568], [5.767997, 0, 1.363322, 0,
    0.375977], [5.888814, 0, 1.739616, 0, 0.448238], [6.011387, 0, 1.431307, 0, 0.371042], [72.513475, 0,
    7.137202, 0, -4.187943]]]}


def inner(a, b):
    return sum((x * y for x, y in zip(a, b)))


def workload(v):
    t, n, h, m, s, blue, red, mood, boost, on, used, intact, left, pre, camp = v
    u = (t - 48) / 24
    remain = n / 23
    return (1.0, u, u * u, remain, (h - 66) / 35, (m - 105) / 10, s / 3, min(2, blue), min(2, red), mood - 4,
        boost, on, used / 4, intact, left / 5, pre, camp, t < 36, t >= 48, t >= 60, t >= 68)


def primary(j, counts, t):
    d = (t - 48) / 24
    c = counts[j] - 1
    return (1.0, c, d, d * c, d * d)


def solve_courses(goal, mat):
    # Active set iteration. Each normalized unit here is a typical selected lesson of its kind.
    # rows = outputs, columns = workout. Matrix is diagonally dominant on development.
    r0, r1, r2, r3, r4 = mat
    x0 = x1 = x2 = x3 = x4 = 0.0
    g0, g1, g2, g3, g4 = goal
    for _ in range(5):
        x0 = max(0.0, (g0 - r0[1] * x1 - r0[2] * x2 - r0[3] * x3 - r0[4] * x4) / r0[0])
        x1 = max(0.0, (g1 - r1[0] * x0 - r1[2] * x2 - r1[3] * x3 - r1[4] * x4) / r1[1])
        x2 = max(0.0, (g2 - r2[0] * x0 - r2[1] * x1 - r2[3] * x3 - r2[4] * x4) / r2[2])
        x3 = max(0.0, (g3 - r3[0] * x0 - r3[1] * x1 - r3[2] * x2 - r3[4] * x4) / r3[3])
        x4 = max(0.0, (g4 - r4[0] * x0 - r4[1] * x1 - r4[2] * x2 - r4[3] * x3) / r4[4])
    x = (x0, x1, x2, x3, x4)
    return sum(x)


def levels(e):
    o = e.o
    f = e.f
    n = e.n
    weather = int(e.t in I.CAMP)
    return [e.t, n, e.h, e.m, e.s, e.hits[0], e.hits[1], o['mood'], int(o['last_nontrain']),
        int(f['stage'] >= 2), f['used'], int(e.intact), e.base.left, int(e.meet in (35, 59) and len(e.dates)
        <= 3), weather]


def params(v, counts, growth, co):
    y = workload(v)
    resid = [inner(y, b) for b in co['work']]
    m = [[max(20.0 if i == j else 0.0, inner(primary(j, counts, v[0]), co['prim'][j][i])) * (1 + 0.01
        * growth[i]) for j in range(5)] for i in range(5)]
    return (resid, m)


class Menu(I.Exchange):
    """Price only the supplied legal actions. All memoization belongs to this menu."""

    def __init__(self, o, cap, original):
        super().__init__(o, cap, 'CashIn')
        self.z = o['options']
        self.rest = 51 if o['mask'][51] else 50
        self.raw = {i: I.Exchange.score(self, i, True) for i in (*self.z, self.rest)}
        self.attr = Completion(Supply(self))
        self.changes = {}
        self.reach = {i: v['score'] + self.incr(i) for i, v in self.raw.items()}
        self.rebate = camp_offer(o, cap, original, self)
        self.cache = {}
        self.evidence = {}

    def bonus(self, g):
        k = tuple(g)
        if k not in self.changes:
            self.changes[k] = self.attr.bonus(g)
        return self.changes[k]

    def incr(self, i):
        if i == 50:
            return 0.0
        if i == 51:
            row = self.o['friend_rules']['outings'][self.f['used']]
            cases = ((row['great'], 0.75), (row['normal'], 0.25)) if 'great' in row else ((row, 1.0),)
            return sum((p * self.bonus([int(v.get(k, 0) * self.f['stat_scale']) for k in I.SLOTS]) for v,
                p in cases))
        z = self.z[i]
        shift = self.bonus(z['gain'])
        value = sum(z['gain']) + 0.55 * z['pt']
        scale = sat((value - (85 if self.t < 36 else 110)) / 60.0)
        before = value - self.raw[i]['gain']

        def slack(x):
            return min(25, max(-10, 0.33 * x))
        return (shift + scale * (slack(before - shift) - slack(before))) * (1 - z['fail'] * 0.01)

    def attend(self):
        # Only the train versus recover decision receives the camp adjustment.
        best = max(self.z, key=self.reach.get)
        gap = self.reach[best] - self.reach[self.rest]
        margin = gap
        if self.rebate:
            margin = self.rebate['forecast'] + 0.55 * (gap - self.rebate['price'])
        self.evidence['start'] = (best, margin, gap)
        return best if margin >= 0 else self.rest

    def option(self, i):
        if i not in self.cache:
            x = self.raw[i]
            v = receipt(self, i, x)
            goal = 0.64 * x['score'] + sum((a * b for a, b in zip(v, GOAL)))
            z = self.z[i]
            net = z['pt'] * (1 - 0.01 * z['fail']) + sum((v[j] * w for j, w in zip(INDEX, SURPLUS)))
            self.cache[i] = (goal, 0.75 * goal + 0.25 * self.reach[i], net)
        return self.cache[i][0]

    def schedule(self):
        if hasattr(self, 'costs'):
            return
        o = self.o
        cnt = [sum((q['typ'] == j and q['kind'] == 'support' for q in o['people'])) for j in range(5)]
        residual, self.matrix = params(levels(self), cnt, o['growth'], MIX)
        end = [raw(x) + b + d for x, b, d in zip(o['stats'], expected(self), residual)]
        self.costs = {}
        self.gap = {key: [raw(y) - x for y, x in zip(o[key], end)] for key in ('floor', 'target')}
        self.pressure = self.quote('target', None)

    def quote(self, key, i):
        if (key, i) not in self.costs:
            y = self.gap[key]
            if i is not None:
                g = self.z[i]['gain']
                y = [m - raw(min(c, v + w)) + raw(v) for m, c, v, w in zip(y, self.o['caps'],
                    self.o['stats'], g)]
            self.costs[key, i] = solve_courses(y, self.matrix)
        return self.costs[key, i]

    def scores(self):
        # Each training is priced on three comparable utility scales.
        self.schedule()
        values = {}
        for i, z in self.z.items():
            self.option(i)
            goal, blend, cash = self.cache[i]
            saving = self.pressure - self.quote('target', i)
            unit = goal + 42 * saving * (1 - 0.01 * z['fail'])
            values[i] = (goal, blend, unit, cash)
        return values

    def choose_training(self, arm):
        z = self.z
        if arm == 'Glide':
            return max(z, key=self.option)
        if arm in ('Blend', 'Value'):
            for i in z:
                self.option(i)
            b = max(z, key=lambda i: self.cache[i][1])
            if arm == 'Blend':
                return b
            # Use an expected change in spendable Pt. The current Pt balance is not public.
            _, basis, surplus = self.cache[b]

            def margin(i):
                if i == b:
                    return 0.0
                _, value, coins = self.cache[i]
                return value - basis + 1.6 * (coins - surplus)
            return max([b, *z], key=margin)
        values = self.scores()
        if arm == 'Duo':
            return max(z, key=lambda i: 0.5 * (values[i][1] + values[i][2]))

        def views(i):
            goal, blend, unit, cash = values[i]
            if arm == 'Scale':
                return (blend, unit, blend + 1.6 * cash)
            return (goal, blend, unit)
        prices = {i: views(i) for i in z}
        top = [max(column) for column in zip(*prices.values())]

        def regret(i):
            return max((t - v for t, v in zip(top, prices[i])))
        b = min(z, key=regret)
        if arm in ('Vote', 'Scale'):
            return b
        if arm == 'Select':
            # A small extra cash incentive may change the compromise only under a floor guard.
            floor_cost = self.quote('floor', b)
            initial = regret(b)

            def advance(i):
                if i == b:
                    return 0.0
                if z[i]['fail'] > z[b]['fail'] + 2:
                    return -1000000000.0
                if self.quote('floor', i) > floor_cost + 0.03:
                    return -1000000000.0
                return min(25.0, 1.5 * (values[i][3] - values[b][3])) + initial - regret(i)
            return max([b, *z], key=advance)
        raise ValueError(arm)

    def pick(self, arm):
        a = self.attend()
        if a >= 50:
            return a
        return self.choose_training(arm)


def choose(o, cap, arm, original):
    if arm not in ARMS:
        raise ValueError(arm)
    if not o['options'] or not 24 <= o['turn'] < 72:
        return original
    return Menu(o, cap, original).pick(arm)


def describe(o, cap, arm, original, actions):
    """Produce the same numerical offers for an offline development comparison."""
    if not o['options'] or not 24 <= o['turn'] < 72:
        return {}
    e = Menu(o, cap, original)
    choice = e.pick(arm)
    offers = e.scores()
    return dict(choice=choice, training=e.evidence['start'], camp=e.rebate, pressure=e.pressure,
        quotes=[dict(i=i, basic=e.raw[i], reach=e.reach[i], offer=offers.get(i), required=e.quote('floor',
        i) if i < 50 else None) for i in actions])
