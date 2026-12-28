# SPDX-License-Identifier: GPL-3.0-or-later
"""Visible endgame choices. The DP only prices missing levels, never actual future boards."""
from functools import lru_cache
from pathlib import Path
import json

from . import changes, parent_gauge_ue as core, senior, transfer


@lru_cache(None)
def _probabilities():
    with Path(__file__).with_name('levels.json').open(encoding='utf8') as stream:
        return json.load(stream)


def probability(lessons, stock, blue, other):
    """Rounded two-color reachability for 0–3 refreshed lessons.

    Rows outside the stored support have zero empirical mass. The three-lesson
    case is only used at the transition into URA, which restores three tokens.
    """
    if lessons <= 0:
        return float(blue <= 0 and other <= 0)
    stock = 3 if lessons == 3 else min(stock, 2 * lessons)
    rows = _probabilities()[str(lessons) + str(stock)]
    x = max(0, round(blue))
    y = max(0, round(other))
    if x >= len(rows) or y >= len(rows[x]):
        return 0.
    return rows[x][y] * .0001


def equivalent_gaps(levels, links):
    """Map the remaining headroom of each lane into the nominal DP scale."""
    result = []
    mean = 8.1 + .23 * (links - 1)
    for row in levels:
        gap = 400 - sum(row)
        if gap <= 0:
            result.append(0.)
            continue
        sessions = min(3., max(1., gap / 33.))
        room = sum(min(sessions * mean, 100 - v) for v in row)
        usable = max(.47, room / (sessions * mean * 5))
        result.append(min(180., gap / usable ** .86 * 8.1 / mean))
    return result[0], min(result[1:])


def _ready(hp, cap):
    low = 34 if cap <= 10 else 26
    return min(1., max(0., (hp - low) / (50 - low))) ** .47


def _options(o, cap):
    t = o['turn']
    n = 3 if t < 72 else (76 - t) // 2
    active = o['mask'][51] and o.get('friend') and o['friend']['used'] < 5
    passive = transfer.remaining(o)
    if t < 72:
        won = sum(v >= 50 for row in o['levels'] for v in row)
        offset = (25 if won >= 12 else 20) + 3 * (o['race_bonus'] >= 34) + 6
        passive = [x + offset for x in passive]
    count = sum(p['link'] for p in o['people'])

    def option(i):
        z = o['options'].get(i)
        cost = z['cost'] if z else 0
        stock = o['consults'] - cost if t >= 72 else 3
        rows = core.W.aftermath(o, i)
        colors = list(map(sum, rows))
        gap = changes.debt(colors)
        missing = equivalent_gaps(rows, count)
        risk = z['fail'] * .01 if z else 0.
        gain = z['gain'] if z else (0,) * 5
        if i == 51 and active:
            friend = o['friend']
            rule = o['friend_rules']['outings'][friend['used']]
            event = rule.get('normal', rule)
            gain = [int(event.get(k, 0) * friend['stat_scale']) for k in core.IP.SLOTS]

        volume = sum(gain)
        pt = z['pt'] if z else 0
        reserve = sorted(min(transfer.raw(x + g) + p, transfer.raw(limit))
                         for x, g, p, limit in zip(o['stats'], gain, passive, o['caps']))
        effective = sum(min(transfer.raw(x + g) + p, transfer.raw(limit)) -
                        min(transfer.raw(x) + p, transfer.raw(limit))
                        for x, g, p, limit in zip(o['stats'], gain, passive, o['caps']))
        now = volume + .92 * pt + .17 * (effective - volume)
        activation = [max(0, o['heat'][j] - int(i < 50)) +
                      2 * (colors[j] // 50 - o['colors'][j] // 50) for j in range(3)]
        wins = sum(v >= 50 for row in rows for v in row)
        heat = expected = single = pair = floor = third = tokens = 0.
        for hp, chance in core.W.hp_paths(o, i):
            if t < 72:
                drain = 15 * sum(t < day < 72 for day in o['elective'])
                hp = min(o['max_vital'], max(0, hp - drain) + 1.8 * (72 - t) + 15 * (wins == 15))
            if n == 1:
                p = _ready(hp, cap)
                outcomes = ((0, 1 - p), (1, p))
            elif n == 2:
                p = _ready(hp - 16, cap)
                outcomes = ((1, 1 - p), (2, p))
            else:
                p = _ready(hp - 32, cap)
                any_two = min(1., max(0., (hp - 9) / 23))
                outcomes = ((1, (1 - any_two) * (1 - p)), (2, any_two * (1 - p)), (3, p))
            for exercises, mass in outcomes:
                weight = mass * chance
                if not weight:
                    continue
                expected += weight * exercises
                heat += weight * (min(exercises, activation[0]) * 39 + min(exercises, activation[1]) * 24)
                hit = probability(exercises, stock, *missing)
                if active and i != 51 and exercises < n:
                    aided = [[min(x + 1, 100) for x in row] for row in rows]
                    hit = max(hit, probability(exercises, stock, *equivalent_gaps(aided, count)))
                pair += weight * hit
                single += weight * probability(exercises, stock, min(missing), 0)
                tokens += weight * (min(exercises, stock) * 30 + min(exercises, max(0, stock - exercises)) * 12)
                third += weight * min(1., max(0., (reserve[2] + exercises * 16 - 1095) / (18 + 10 * exercises) + .5))
                floor += weight * min(1., max(0., (reserve[0] + exercises * 11 - 596) / (16 + 9 * exercises) + .5))
        extra = min(1., max(0., .5 + (sum(colors) + 19 * expected + min(stock, expected) * 13 - 1200) /
                            (22 + 20 * expected)))
        return dict(risk=risk, now=now, raw=volume, pt=pt, win=(1-risk)*pair, main=(1-risk)*single,
                    expected=expected, heat=heat, stock=tokens, low=reserve[0], mid=reserve[2],
                    third=third, floor=floor, gate=extra, won=wins, need=gap,
                    secured=sum(v >= 400 for v in colors))

    return {i: option(i) for i in [*o['options'], *(j for j in (50, 51) if o['mask'][j])]}


def reprice(o, prior, cap, config, cache):
    """Compare holding a token with paying to complete a row. Do not borrow a future hand."""
    t = o['turn']
    if t < 72 and (t < 60 or not set(range(t + 1, 72)).issubset(o['goals'])):
        return prior
    if t >= 76 or len(o.get('uaf_wins') or []) < (4 if t < 72 else 5):
        return prior
    if not changes.debt(o['colors']) and not config.get('done'):
        return prior
    if prior == 51:
        return prior
    if 'horizon' not in cache:
        cache['horizon'] = _options(o, cap)
    options = cache['horizon']
    old = options[prior]
    if t < 72 and old['won'] < 12:
        return prior

    def score(m):
        pay = m['now'] + config.get('extra', 0.) * m['pt'] + 42 * m['gate']
        future = m['expected'] * config.get('study', 105.) + m['stock'] + m['heat'] * config.get('heat', 1.)
        progress = m['win'] * config['horizon'] + 95 * m['main']
        value = 260 * m['third'] + 530 * m['floor']
        value += min(m['low'], 600) * 4 + min(m['mid'], 1100) * .82
        meet = 60 * (m['won'] == 15) + min(12, m['won']) * 110 if t < 72 else 0
        return (1 - m['risk']) * pay + future + progress + value + meet - 245 * m['risk'] - .4 * m['need']

    top = score(old) + config['threshold']
    if t < 72:
        top += config.get('prior_bar', 0)
    winner = prior
    for i, x in options.items():
        if i == prior or x['risk'] > old['risk']:
            continue
        if x['need'] > old['need'] and x['win'] <= old['win'] + .05:
            continue
        if x['win'] - old['win'] < .06 and old['raw'] > x['raw'] + 22:
            continue
        if old['need'] <= 33 and x['need'] > old['need'] and old['secured'] >= 1:
            continue
        if i < 50 and prior < 50 and x['win'] - old['win'] < .06 and senior._keep_target(o, prior, i) == prior:
            continue
        if old['raw'] >= 120 and old['raw'] > x['raw'] + 24:
            continue
        if t < 72 and (x['won'] < min(12, old['won']) or (old['won'] == 15 and x['won'] < 15)):
            continue
        if min(600, x['low']) < min(600, old['low']) or min(1100, x['mid']) < min(1100, old['mid']):
            continue
        if (old['need'] == 0 and x['need'] > 0) or x['win'] < old['win'] - config['slack']:
            continue
        if x['win'] - old['win'] < config.get('delta', -1):
            continue
        if prior < 50 and i >= 50 and old['raw'] >= 140:
            continue
        value = score(x)
        if value > top:
            winner, top = i, value
    return winner


def last(o, prior, config):
    if prior >= 50 or len(o['uaf_wins']) != 5:
        return prior
    def outcome(i):
        z = o['options'][i]
        c = list(o['colors'])
        c[z['color']] += z['net']
        pair = int(not changes.debt(c))
        count = sum(v >= 400 for v in c)
        pt = z['pt'] + 40 * (sum(c) >= 1200)
        def grade(reporter):
            stats = core.T.finish(o, z['gain'], reporter=reporter)[2]
            items = sum(x >= 1100 for x in stats)
            all_ok = int(min(stats) >= 600)
            rating = sum(core.stat_rating(transfer.raw(v)) for v in stats) + 2.08 * pt
            return (int(pair and items >= 3 and all_ok), all_ok, int(items >= 3), items, rating, sum(stats))
        return dict(pt=pt, colors=count, pair=pair, risk=z['fail'], lo=grade(0), hi=grade(3))

    def value(x):
        lo, hi = x['lo'], x['hi']
        extra = min(lo[3], 4) + .45 * min(hi[3], 4)
        return (config.get('rate', .06) * hi[4] + config.get('pt', 1.) * x['pt'] + lo[5] +
                config.get('tier', 20.) * extra + 210 * lo[0] + 180 * lo[2] + 35 * hi[0] +
                44 * x['colors'] + 180 * lo[1] + 180 * x['pair'] - config.get('risk', 4.) * x['risk'])

    old = outcome(prior)
    best, top = prior, value(old) + config['exit']
    for i, z in o['options'].items():
        if i == prior:
            continue
        x = outcome(i)
        slight = max(old['risk'], min(5, old['risk'] + config.get('slip', 0)))
        if x['risk'] > slight and not (x['lo'][0] > old['lo'][0] and x['risk'] <= config.get('rescue', 5)):
            continue
        if x['colors'] < old['colors'] or x['pair'] < old['pair']:
            continue
        if any(x[key][j] < old[key][j] for key in ('lo', 'hi') for j in (0, 1, 2)):
            continue
        if x['lo'][0] <= old['lo'][0]:
            loss = x['hi'][4] - old['hi'][4]
            change = x['lo'][5] - old['lo'][5] + .85 * (x['pt'] - old['pt'])
            if loss < 0 and x['lo'][3] <= old['lo'][3] and change < 12:
                continue
            if loss < -config.get('loss', 70) or x['lo'][3] < old['lo'][3]:
                continue
            if x['lo'][3] == old['lo'][3] and x['hi'][3] < old['hi'][3]:
                continue
        score = value(x)
        if score > top:
            best, top = i, score
    return best
