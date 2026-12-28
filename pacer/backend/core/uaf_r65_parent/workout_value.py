# SPDX-License-Identifier: GPL-3.0-or-later
"""Score the difference between two workouts on the current filtered board.

The feature order is part of the frozen fit. Only training alternatives enter
this comparison. Several fields are constant across them, so cancel exactly.
"""
from math import exp, sqrt
from . import changes, parent_gauge_ue as core, transfer

FIELDS = """train plain_rest hot_before has_heat camp_train followed_race friend_contact mood_hit
hp hp_low hp_hi tempo outing remaining_out net_h
trains boosts spent1 spent2 carry_hot
stock surplus cost_early late after_hot cost_hot
secure12 cover missed12 last15 soon15 was_perfect earlier12 unmet15 spread hard12
third_gap gap12 count50 near50 finished2 colors400 crowd over400 progress complete
net early_net blue red yellow use_blue committed pressure tight_fee blue_pressure flip xp1200
blue_heat red_heat yellow_heat blue_active red_active both_active
shown pt raw gain eligible third_hit pass_floor middle quality low high
risk risk2 risk_lv""".split()
LOW = FIELDS.index('low')
MIDDLE = FIELDS.index('middle')
THIRD = FIELDS.index('third_hit')


def _smooth(v):
    return 1 / (1 + exp(-max(-28., min(28., v))))


def _schedule(o, first, end_days):
    schedule = []
    prev = first
    for d in end_days:
        races = sum(prev < j < d for j in o['elective'])
        offset = 19 * (prev <= 48 < d) + (d - prev) * 1.95 - 15 * races
        schedule.append((d, d > prev + 1, offset))
        prev = d
    return schedule


def _opportunities(schedule, hp, tokens, max_hp):
    totals = [0.] * 4
    for diff, cost, threshold, rest, prob in ((-4, 18, 46, 45, .24),
                                               (0, 16, 44, 51, .51),
                                               (5, 14, 42, 58, .25)):
        h = hp + diff
        work = fresh = 0
        recovered = False
        for day, raced, offset in schedule:
            h = min(max_hp, max(0, h + offset))
            if h >= threshold:
                work += 1
                fresh += int(recovered or raced)
                h -= cost
                recovered = False
            else:
                h = min(max_hp, h + (40 if 60 <= day < 64 else rest))
                recovered = True
        totals[0] += prob * work
        totals[1] += prob * fresh
        totals[2] += prob * min(work, tokens)
        totals[3] += prob * min(work, max(0, tokens - work))
    return totals


def features(o):
    t = o['turn']
    last = t // 12 * 12 + 11
    cut = t // 12 * 10
    future = [d for d in range(t + 1, 72) if d not in o['goals']]
    free = [d for d in future if d <= last]
    count, left = len(free), len(future)
    first = future[0] if future else 72
    schedule = _schedule(o, t, free)
    contests = min(o.get('uaf_wins') or [15])
    fee_now = 15 * sum(t < d < first for d in o['elective'])
    drain = 15 * sum(d > t for d in o['elective'])
    c = o['colors']
    gap = changes.debt(c)
    other = 1 if c[1] >= c[2] else 2
    f = o['friend']
    active = f['stage'] >= 2
    tickets = (5 - f['used']) if active else 0
    reward = 19 * (t == 48)
    need_hp = left * 16 + 65 + drain - reward - (72 - t) * 2.2
    expected = max(.35, left - (need_hp - o['vital']) / 64.)
    links = sum(int(p['link']) for p in o['people'])
    pressure = min(1., max(0., .5 + (gap - 80 - expected * (20 + 1.1 * links)) / 95.))
    rb = o.get('race_bonus', 30) * .01
    # These constants are forecast inputs, never paid to the actual scoreboard.
    passive = 3 * int(10 * (1 + rb)) + 25 * (t <= 59) + 25 + 34
    passive += sum(int(2 * (1 + rb)) + 1 if d in o['elective'] else int(3 * (1 + rb))
                   for d in o['goals'] if t < d < 72)
    fixed = [passive + 30 * (active and j in (0, 4)) for j in range(5)]
    stats, caps = o['stats'], o['caps']
    base = [transfer.raw(x) + k for x, k in zip(stats, fixed)]
    boosted = int(o['last_nontrain'])
    close = 1 / (1 + .63 * count)
    estimate_cache = {}

    def vector(i):
        z = o['options'][i]
        color, charge, net = z['color'], z['cost'], z['net']
        gains, failure = z['gain'], z['fail'] * .01
        friend = bool(f['stage'] and f.get('at') == z['slot'])
        delta = z['hp'] + (int(7 * f.get('hp_scale', 1)) * .4 if friend else 0.)
        hp = min(o['max_vital'], o['vital'] + delta)
        tokens = o['consults'] - charge
        key = (hp, tokens)
        if key not in estimate_cache:
            estimate_cache[key] = _opportunities(schedule, hp, tokens, o['max_vital'])
        work, refreshed, single, double = estimate_cache[key]
        rows = list(o['levels'])
        rows[color] = [min(100, x + y) for x, y in zip(rows[color], z['disc'])]
        colors = list(map(sum, rows))
        values = sorted((x for row in rows for x in row), reverse=True)
        won = sum(x >= cut for x in values)
        cost15 = sum(max(0, cut - x) for x in values)
        cost12 = sum(max(0, cut - x) for x in values[:12])
        final12 = sum(max(0, 50 - x) for x in values[:12])
        near50 = sum(min(1., max(0., (50 - x) / 12)) for x in values[:12])
        count50 = min(12, sum(x >= 50 for x in values))
        paired = 1 if colors[1] >= colors[2] else 2
        third = sum(max(0, 50 - x) for x in sorted(rows[3 - paired], reverse=True)[:2])
        due = changes.debt(colors)
        progress = gap - due
        next_hp = hp - fee_now + 2.2 * (first - t) + 19 * (t == 48)
        next_hp += 15 * (won == 15 and not count)
        supply = max(.1, left - (need_hp - hp - 12 * (won == 15)) / 64.)
        crowded = sum(max(0, x - 84) for j in (0, paired) for x in rows[j])
        available = work + .08 * count
        spread = sum(min(1., max(0., (cut - min(row)) / 8)) for row in rows)
        exposure = max(0, 12 - won)
        spare = _smooth(1.6 * (available + min(single, .8) - spread - min(cost15 / 17, 2.)))
        secure = 1. if won >= 12 else (0. if not count else _smooth(
            (available * 1.15 + .22 * single - .66 * exposure - .036 * cost12 - .24) * 3.))
        debt = due + third * .45 - .16 * sum(min(x, 50) for x in values[12:]) - 18.5 * supply - min(40, tokens * 8) - 62
        heat = [max(0, v - 1) + 2 * (a // 50 - b // 50) for a, b, v in zip(colors, c, o['heat'])]
        projected = [min(transfer.raw(x + d) + r, transfer.raw(m))
                     for x, d, r, m in zip(stats, gains, fixed, caps)]
        low, middle = sorted(projected)[::2][:2]
        focused = sum(min(1., max(0., (1100 - v) / (65 + 18 * expected))) * d for d, v in zip(gains, base))
        shown = sum(transfer.display(a) - min(limit, transfer.display(b))
                    for a, b, limit in zip(projected, base, caps))
        raw_gain = sum(a - min(transfer.raw(limit), b) for a, b, limit in zip(projected, base, caps))
        quality = sum(_smooth((x + 15 * expected - 1100) / (15 + 12 * sqrt(expected))) for x in projected)
        third_hit = _smooth((middle + 15 * expected - 1098) / (15 + 14 * sqrt(expected)))
        pass_floor = _smooth((low + 10 * expected - 598) / (10 + 10 * sqrt(expected)))
        return (
            1, 0, boosted, sum(x > 0 for x in o['heat'][:2]), 60 <= t < 64, first > t + 1, friend, 0,
            hp / 48, min(hp, 45) / 32, max(0, hp - 67) / 30, _smooth((next_hp - 43) / 6), 0, tickets / 3,
            float(not count) * min(100, next_hp) / 60, work, refreshed, single, double, 0.,
            min(tokens, count), tokens * close, charge * min(1., count / 3), t >= 60, t >= 60 and boosted,
            int(charge and boosted), secure * (1 if contests >= 12 else .28), won / 4, -cost12 / 14,
            (won == 15) * close, _smooth(1.45 * (available - spread)), (contests == 15) * (1 if won == 15 else spare),
            int(won >= 12), -cost15 / 20, -spread / 3, -max(0, cut - values[11]) / 8,
            -third / 24, -final12 / 35, count50 / 5, -near50 / 3, int(due == 0), sum(y >= 400 for y in colors),
            -crowded / 30, int(colors[color] >= 400), progress / 28, _smooth(-debt / 26),
            net / 30, 0, (colors[0] - c[0]) / 30, (colors[1] - c[1]) / 30, (colors[2] - c[2]) / 30,
            int(color == 0), min(400, colors[paired]) / 250, progress * pressure / 30,
            pressure * charge, float(net * (color == 0) * pressure) / 30,
            int(color != 0 and color != other), float(sum(colors) >= 1200),
            min(3, heat[0]) / 2, min(3, heat[1]) / 2, min(3, heat[2]) / 2,
            min(1, heat[0]), min(1, heat[1]), int(heat[0] > 0 and heat[1] > 0),
            shown * (1 - failure) / 90, z['pt'] * (1 - failure) / 40, raw_gain * (1 - failure) / 90,
            float(sum(gains)) / 100, focused / 38, third_hit, pass_floor,
            min(middle, 1100) / 110, quality / 2, min(low, 600) / 90, max(0, middle - 1100) / 100,
            failure * 5, failure * failure * 22, failure * net / 6,
        )
    return vector


def bid(o, original, params, weights):
    if original >= 50:
        return original
    t = o['turn']
    vector = features(o)
    old_vec = vector(original)
    if len(old_vec) != len(weights) or len(weights) != len(FIELDS):
        raise ValueError('invalid workout pricing vector')
    old = o['options'][original]
    current = changes.approvals(o, 50)
    before = changes.approvals(o, original)
    free = len(changes.room(o))
    base = core.IP.Plan(o, 'Triangle')
    forecast = [transfer.raw(x) + h + base.mean_train * rate for x, h, rate in zip(o['stats'], base.passive, base.grow)]
    incumbent = [x + g for x, g in zip(forecast, old['gain'])]
    initial = sorted(incumbent)
    owed = changes.owed(o, original)
    best, top = original, params['bar']
    for i, z in o['options'].items():
        if i == original or z['fail'] > old['fail']:
            continue
        extra = z['cost'] - old['cost']
        if extra > params['charge'] or z['net'] < old['net'] - 7:
            continue
        hits = changes.approvals(o, i)
        if hits < min(12, before) or (before == 15 and hits < 15):
            continue
        if current < 12 and hits < 12:
            if hits < before or extra > 0 or free <= 1:
                continue
            if t >= 60 and (hits <= before or extra >= 0):
                continue
            if z['cost'] >= o['consults'] > 0 or z['net'] < old['net']:
                continue
        income = sum(z['gain']) + .8 * z['pt'] - (sum(old['gain']) + .8 * old['pt'])
        progress = owed - changes.owed(o, i)
        if income < -28 or progress < -3 or (income < -15 and hits <= before):
            continue
        if extra > 0 and not (progress > 12 or hits > before or income > 32):
            continue
        if z['hp'] < old['hp'] - 4 or o['vital'] + z['hp'] < 43 <= o['vital'] + old['hp']:
            continue
        estimate = [x + d for x, d in zip(forecast, z['gain'])]
        line = sorted(estimate)
        if min(line[0], 606) < min(initial[0], 606) or min(1120, line[2]) + 7 < min(1120, initial[2]):
            continue
        if initial[2] >= 1100 > line[2]:
            continue
        if any(a >= 1100 > b and target >= 1100 for a, b, target in zip(incumbent, estimate, o['target'])):
            continue
        current_vec = vector(i)
        if current_vec[LOW] < old_vec[LOW] - .033:
            continue
        if current_vec[MIDDLE] < old_vec[MIDDLE] - .1 and current_vec[THIRD] < old_vec[THIRD] - .04:
            continue
        marginal = sum((v - prior) * w for v, prior, w in zip(current_vec, old_vec, weights))
        marginal += params['progress'] * progress
        if marginal > top:
            top, best = marginal, i
    return best
