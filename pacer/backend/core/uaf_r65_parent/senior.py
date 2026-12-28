# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF parent exercises in the senior year and finals. Work on filtered choices."""
from . import changes, choice, transfer


def _training(o, original):
    current = o['options'][original]
    days = len(changes.room(o)) + 1
    left = o.get('free_left') or sum(d not in o['goals'] for d in range(o['turn'], 78))
    debt = changes.debt(o['colors'])
    urgency = min(1., max(0., (debt - 16 * left + 12) / 55))
    won = changes.approvals(o, 50)
    protected = changes.approvals(o, original)
    if o['turn'] >= 60 and won < 12 and protected > won and days <= 3:
        return original
    perfect_possible = bool(o.get('uaf_wins')) and min(o['uaf_wins']) == 15
    cut = changes.band(o) // 12 * 10
    passive = transfer.remaining(o)

    def contribution(z):
        row = o['levels'][z['color']]
        return sum(min(max(0, cut - x), g) for x, g in zip(row, z['disc']))

    def value(z):
        bonus = 0.
        color = z['color']
        if color < 2:
            level = o['colors'][color]
            triggers = (level + z['net']) // 50 - level // 50
            turns = max(0., min(2, left - 1 - max(0, o['heat'][color] - 1)))
            bonus = triggers * turns * (19. if color == 0 else 14.)
        return sum(z['gain']) + 1.22 * z['pt'] + .4 * bonus

    def floors(z):
        values = sorted(transfer.raw(x + g) + p for x, g, p in zip(o['stats'], z['gain'], passive))
        return min(values[0], 600), min(values[2], 1100)

    owed = changes.owed(o, original)
    base_value = value(current)
    low, third = floors(current)
    volume = sum(current['gain']) + .6 * current['pt']
    holes = contribution(current)
    hp = o['vital'] + current['hp']
    stock = o['consults'] - current['cost']
    winner, threshold = original, 8.
    for i, z in o['options'].items():
        if i == original or z['fail'] > current['fail'] or z['hp'] < current['hp'] - 2:
            continue
        paid = owed - changes.owed(o, i)
        if paid < 0 or z['cost'] > current['cost']:
            continue
        next_wins = changes.approvals(o, i)
        if next_wins < min(12, protected) or (protected == 15 and next_wins != 15):
            continue
        if perfect_possible and next_wins < protected:
            continue
        if won < 12 and (contribution(z) < holes or next_wins < protected):
            continue
        if hp >= 44 > o['vital'] + z['hp']:
            continue
        floor_new, third_new = floors(z)
        if floor_new < low:
            continue
        if third_new < third and (left <= 6 or third - third_new > 24 or
                                  (third_new < 1095 and third - third_new > 9)):
            continue
        if volume > 130 and sum(z['gain']) + .6 * z['pt'] < volume - 18:
            continue
        gain = value(z) - base_value
        if gain < -20 or (not paid and gain < threshold and z['cost'] == current['cost']):
            continue
        if won < 12 and not paid and gain < 24:
            continue
        diff = z['net'] - current['net']
        if diff < -6 or (not paid and diff < 0):
            continue
        if won < 12 and next_wins < 12 and days <= 2:
            continue
        # A saved consultation only earns credit if a later free date can use it.
        saved = min(o['consults'] - z['cost'], days - 1) - min(stock, days - 1)
        if not paid and z['pt'] < current['pt'] - 3 and not saved:
            continue
        hp_price = 2.4 if min(hp, o['vital'] + z['hp']) < 53 else 1.1
        quote = gain + paid * 2.6 * (.38 + .62 * urgency) + min(.75, .18 + .57 * (1 - urgency)) * diff
        quote += (current['fail'] - z['fail']) * 2.1 + min(next_wins - protected, 0) * 11 + saved * 16
        quote += hp_price * (z['hp'] - current['hp']) + min(0, third_new - third) * .33
        if quote > threshold:
            winner, threshold = i, quote
    return winner


def _rescue(o, original):
    """Final exercise only. Prefer a reachable missing gate to a failed combination."""
    if original >= 50 or len(o['uaf_wins']) != 5:
        return original
    options = o['options']

    def outcome(i):
        z = options[i]
        stats = transfer.parent.T.finish(o, z['gain'], reporter=0)[2]
        colors = list(o['colors'])
        colors[z['color']] += z['net']
        full = int(min(stats) >= 600)
        pair = int(not changes.debt(colors))
        three = int(sum(x >= 1100 for x in stats) >= 3)
        count = sum(x >= 400 for x in colors)
        return (full * pair * three, full, pair, three, count), sum(stats)

    flags, _ = outcome(original)
    if flags[0]:
        return original
    winner, best = original, None
    risk = min(5, options[original]['fail'] + 1)
    for i, z in options.items():
        if i == original or z['fail'] > risk:
            continue
        new, total = outcome(i)
        if new <= flags or any(x < y for x, y in zip(new[1:], flags[1:])):
            continue
        key = new, total + .82 * z['pt'] - 4 * z['fail']
        if best is None or key > best:
            winner, best = i, key
    return winner


def _like_for_like(o, original):
    """First two finals. Only compare identical discipline and token outcomes."""
    if original >= 50 or len(o['uaf_wins']) != 5:
        return original
    old = o['options'][original]
    passive = transfer.remaining(o)

    def floors(z):
        v = sorted(transfer.raw(x + g) + p for x, g, p in zip(o['stats'], z['gain'], passive))
        return min(600, v[0]), min(1100, v[2])

    low, third = floors(old)
    winner, threshold = original, 10.
    for i, z in o['options'].items():
        if i == original or z['fail'] > old['fail'] or z['hp'] < old['hp'] - 1:
            continue
        if z['color'] != old['color'] or z['disc'] != old['disc'] or z['cost'] != old['cost']:
            continue
        if o['vital'] + z['hp'] < 48 <= o['vital'] + old['hp']:
            continue
        new_low, new_third = floors(z)
        if new_low < low or new_third < third or z['pt'] < old['pt']:
            continue
        # Extra heat and crossing 1200 are identical since color and gain are fixed.
        delta = sum(z['gain']) - sum(old['gain']) + .88 * (z['pt'] - old['pt'])
        if delta > threshold:
            winner, threshold = i, delta
    return winner



def _keep_target(o, original, revised):
    """When a swap does not improve color coverage, protect an under-target stat."""
    if original == revised or original >= 50 or revised >= 50:
        return revised
    old, new = o['options'][original], o['options'][revised]
    if changes.owed(o, revised) < changes.owed(o, original) or new['cost'] < old['cost']:
        return revised
    if new['pt'] <= old['pt'] and sum(new['gain']) - sum(old['gain']) < 15:
        return original
    future = transfer.remaining(o)
    for x, target, extra, before, after in zip(o['stats'], o['target'], future, old['gain'], new['gain']):
        if before - after >= 20 and transfer.raw(x + after) + extra < transfer.raw(target):
            return original
    return revised


def pick(o, prior, cap):
    t = o['turn']
    if t < 48 or not o['options']:
        return prior
    if t == 76:
        return _rescue(o, prior)
    if 72 <= t < 76:
        return _keep_target(o, prior, _like_for_like(o, prior))
    if t >= 72 or prior == 51:
        return prior
    if prior == 50:
        return choice.recovery(o, prior, cap)
    return _keep_target(o, prior, _training(o, prior))
