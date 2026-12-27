# SPDX-License-Identifier: GPL-3.0-or-later
"""Parent-only choices within the host's already filtered UAF menu."""
from . import transfer


def band(o):
    return next(t for t in (11, 23, 35, 47, 59, 71, 77) if t >= o['turn'])


def room(o):
    return [d for d in range(o['turn'] + 1, band(o) + 1) if d not in o['goals']]


def debt(colors):
    return max(0, 400 - colors[0]) + max(0, 400 - max(colors[1:]))


def owed(o, i):
    colors = list(o['colors'])
    z = o['options'][i]
    colors[z['color']] += z['net']
    return debt(colors)


def approvals(o, i, plus=False):
    cut = max(1, band(o) // 12) * 10
    total = 0
    z = o['options'].get(i)
    for c, row in enumerate(o['levels']):
        gains = z['disc'] if z and z['color'] == c else (0,) * 5
        total += sum(x + k + int(plus or i == 51) >= cut for x, k in zip(row, gains))
    return total


def ready(o):
    f = o.get('friend') or {}
    return bool(o['mask'][51] and f.get('stage', 0) >= 2 and f.get('used', 5) < 5)


def value(z):
    return sum(z['gain']) + .68 * z['pt']


def postpone(o, prior, price=139.):
    """Next day's unlocked outing must independently secure the missing win."""
    if prior != 51 or not ready(o) or not 24 <= o['turn'] < 72:
        return prior
    next_day = o['turn'] + 1
    if next_day > band(o) or next_day in o['goals'] or next_day in (36, 37, 38, 39, 60, 61, 62, 63):
        return prior
    if approvals(o, 50) >= 12 or approvals(o, 51) < 12:
        return prior
    best, top = prior, price
    for i, z in o['options'].items():
        if z['fail'] or not z['rainbow'] or o['vital'] + z['hp'] < 32:
            continue
        if approvals(o, i, True) < 12:
            continue
        if z['cost'] and (z['net'] < 23 or z['rainbow'] < 2):
            continue
        quote = value(z) - 12 * z['cost']
        if quote > top:
            best, top = i, quote
    return best


def meet(o, prior, limit=20):
    """After losing the sweep, allow 14 instead of 15 against real pair progress."""
    history = o.get('uaf_wins') or []
    if prior >= 50 or not 24 <= o['turn'] < 72 or not history or min(history) < 12 or min(history) == 15:
        return prior
    if room(o):
        return prior
    old = o['options'][prior]
    if approvals(o, prior) != 15 or not owed(o, prior) or o['mood'] < 4 or o['vital'] + old['hp'] < 45:
        return prior
    top, best = 0., prior
    for i, z in o['options'].items():
        if z['slot'] != old['slot'] or z['cost'] > old['cost'] or z['fail'] > old['fail']:
            continue
        if z['hp'] < old['hp'] - 2 or approvals(o, i) < 14:
            continue
        gain = owed(o, prior) - owed(o, i)
        if gain < limit or value(z) < value(old) - 10:
            continue
        quote = gain + value(z) - value(old) + .5 * (z['net'] - old['net'])
        if quote > top:
            best, top = i, quote
    return best


def bank(o, prior):
    """Spend an expiring consultation without changing the lesson or raising risk."""
    t = o['turn']
    if prior >= 50 or t >= 72:
        return prior
    old = o['options'][prior]
    stock = o['consults'] - old['cost']
    if stock < 1:
        return prior
    future = room(o)
    if len(future) > 1:
        return prior
    after = o['vital'] + old['hp']
    threshold = 1.
    if future:
        day = future[0]
        elective = o.get('elective') or ()
        h = after - 15 * sum(j in elective for j in range(t + 1, day))
        f = o.get('friend') or {}
        if f.get('stage', 0) >= 1 and f.get('at') == old['slot']:
            h += 4
        target = 57 if day in (35, 59) and ready(o) else 38
        if day >= 60 and sum(j in o['goals'] for j in range(day + 1, min(72, day + 4))) >= 3:
            target = 69
        if stock == 1 and (h > target or (t >= 12 and approvals(o, prior) < 12)):
            return prior
        if not (t < 11 and h <= 35):
            threshold = 7. if h + 6 < target else 12.
    best = prior
    for i, z in o['options'].items():
        cost = z['cost'] - old['cost']
        if z['slot'] != old['slot'] or not 1 <= cost <= max(1, stock - len(future)):
            continue
        if z['fail'] > old['fail'] or z['hp'] < old['hp'] - 2 or o['vital'] + z['hp'] < 45 <= after:
            continue
        if approvals(o, i) < approvals(o, prior) or z['net'] < old['net']:
            continue
        benefit = value(z) - value(old)
        if benefit < 0 and (t >= 12 or benefit < -2):
            continue
        gain = owed(o, prior) - owed(o, i)
        if t >= 24 and (gain < 0 or (gain == 0 and z['net'] == old['net'] and benefit < 9)):
            continue
        quote = benefit + .46 * (z['net'] - old['net']) + 1.2 * (z['hp'] - old['hp'])
        if t >= 12:
            quote += .45 * gain
        if quote > threshold:
            best, threshold = i, quote
    return best


def quote(o, prior):
    """Above the old cutoff, keep comparing training alternatives that cover the debt."""
    if prior >= 50 or not 24 <= o['turn'] < 48 or not o.get('people') or not o.get('friend'):
        return prior
    left = o.get('free_left')
    if left is None:
        left = sum(d not in o['goals'] for d in range(o['turn'], 78))
    rate = debt(o['colors']) / max(1, left)
    if rate <= 18:
        return prior
    scores = transfer.board.ranked(o, transfer.bid.WEIGHTS)
    transfer.plan.protect(o, scores, transfer.PARENT)
    old = o['options'][prior]
    have = approvals(o, prior)
    pressure = min(1., (rate - 18) / 5.5)
    sweep = min(o.get('uaf_wins') or [15]) == 15
    n, spare = len(room(o)), o['consults'] - old['cost']
    winner, threshold = prior, .85 + 1.4 * pressure
    for i, z in o['options'].items():
        if i == prior or z['fail'] > old['fail'] or approvals(o, i) < min(15 if sweep else 14, have):
            continue
        paid = owed(o, prior) - owed(o, i)
        swing = value(z) - value(old)
        if paid < 0 or swing < -9 or z['hp'] < old['hp'] - 3:
            continue
        if o['vital'] + z['hp'] < 43 <= o['vital'] + old['hp']:
            continue
        take = z['cost'] - old['cost']
        if take > 0 and n >= spare and swing + paid < 15:
            continue
        advantage = scores[i] - scores[prior]
        if advantage < -.3:
            continue
        advantage += swing * .033 + (z['pt'] - old['pt']) * .017
        advantage += paid * (.019 + .055 * pressure) - max(0, take) * .42
        if advantage > threshold:
            winner, threshold = i, advantage
    return winner


def close_pair(o, prior, price=4.):
    """When either target can finish now, prefer the one leaving less work."""
    if prior >= 50 or o['turn'] not in (72, 74):
        return prior
    c = o['colors']
    if c[0] >= 400 or max(c[1:]) >= 400:
        return prior
    old = o['options'][prior]
    color = old['color']
    if c[color] + old['net'] < 400:
        return prior
    remaining = owed(o, prior)
    line = [transfer.raw(a) + p for a, p in zip(o['stats'], transfer.remaining(o))]

    def protected(z):
        v = sorted(a + transfer.raw(x + g) - transfer.raw(x) for a, x, g in zip(line, o['stats'], z['gain']))
        return min(v[0], 600), min(v[2], 1100)

    best, top = prior, 0.
    for i, z in o['options'].items():
        dest = z['color']
        if z['slot'] != old['slot'] or (color == 0) == (dest == 0):
            continue
        if z['cost'] != old['cost'] or z['fail'] > old['fail'] or z['hp'] < old['hp']:
            continue
        if c[dest] + z['net'] < 400:
            continue
        progress = remaining - owed(o, i)
        quality = value(z) - value(old)
        if progress <= 0 or quality < -10:
            continue
        if any(v < u for v, u in zip(protected(z), protected(old))):
            continue
        merit = quality + price * progress
        if merit > top:
            best, top = i, merit
    return best


def pick(o, prior):
    if not o['options']:
        return prior
    i = postpone(o, prior)
    i = quote(o, i)
    i = meet(o, i)
    i = bank(o, i)
    return close_pair(o, i)
