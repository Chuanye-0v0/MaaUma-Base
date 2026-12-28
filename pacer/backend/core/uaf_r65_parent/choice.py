# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare a proposed ordinary rest to the entire currently legal training menu."""
from . import changes, parent_gauge_ue as core

# Same event-drift and workout-cost assumptions as Window.project, but draw
# ordinary rest separately using the simulator's discrete restoration outcomes.
_PATHS = ((-3, 1.0, 17.5, 45.0, .22),
          (0, 1.9, 15.3, 44.0, .53),
          (3, 3.0, 13.8, 42.8, .25))


def delayed(window, workout, index):
    """Future score for training now, resting at the next free date.

    Applies when exactly one free date remains in the band before a race chain.
    A future workout uses the same prior as the incumbent and never its actual
    future layout. The intervening rest forfeits any unused consultations.
    """
    w = window
    if w.reset != 1 or w.stockleft or not 2 <= len(w.days) <= w.depth:
        return None
    next_day = w.days[0]
    if next_day in core.IP.CAMPS or (w.active and w.first < 5):
        return None
    if len(w.future[1][3]) < 2:
        return None

    sweep = w.sweep_after(index)
    rests = core.W.hp_paths(dict(w.o, turn=next_day, vital=0), 50)
    value = 0.
    for start, drift, cost, need, p0 in _PATHS:
        for rest, p1 in rests:
            hp = max(0, min(w.m, w.hp + workout['hp'] + w.hit(workout) + start))
            hp = min(w.m, w.next_hp(hp, 0, sweep, drift) + rest)
            subtotal = 0.
            bids = []
            refreshed = True
            for n, (day, race, _, _) in enumerate(w.future[1:], 1):
                hp = w.next_hp(hp, n, sweep, drift)
                if day // 12 != w.future[n - 1][0] // 12:
                    subtotal += sum(sorted(bids, reverse=True)[:3])
                    bids = []
                if hp >= need:
                    pay, v, extra = w.class_value(day, race or refreshed)
                    subtotal += pay
                    bids.extend((v, extra))
                    hp = max(0, hp - cost)
                    refreshed = False
                else:
                    hp = min(w.m, hp + (40 if day in core.IP.CAMPS else 51))
                    refreshed = True
            value += p0 * p1 * (subtotal + sum(sorted(bids, reverse=True)[:3]))
    return value - w.center['score'][w.stock]


def recovery(o, prior, cap, diagnostic=None):
    """Retain recovery if a tournament, energy, risk or schedule makes it necessary."""
    if prior != 50 or not 48 <= o['turn'] < 72 or not o['mask'][50] or o['mask'][51]:
        return prior
    if o['vital'] < 50 or not o.get('friend') or not o.get('people'):
        return prior
    if not any(z['fail'] == 0 and z['rainbow'] and sum(z['gain']) + .6 * z['pt'] >= 92
               for z in o['options'].values()):
        return prior

    pp = core.PP.for_board(o, cap)
    mode = 'Spend' if o['last_nontrain'] else 'GaugeUE'
    w = core.GaugeCompare(o, prior, mode, use_ue=True, pair_policy=pp)
    if not w.reset or 15 - w.miss < 12:
        return prior
    winner = prior
    threshold = w.mark(prior)['score'] + 44
    before = changes.debt(o['colors'])
    for i, z in o['options'].items():
        if z['fail'] != 0 or (sum(z['gain']) + .6 * z['pt'] < 92 and z['net'] < 28):
            continue
        mark = w.mark(i)
        paid = before - changes.owed(o, i)
        alt = delayed(w, z, i)
        quote = mark['score'] if alt is None else mark['now'] + max(mark['future'], alt)
        if before > 50:
            if not paid and z['cost'] and changes.approvals(o, i) <= changes.approvals(o, prior):
                continue
            quote -= max(0, z['net'] - paid) * 1.6
        if diagnostic is not None:
            diagnostic[i] = (round(mark['score'], 3), None if alt is None else round(alt, 3), round(quote, 3))
        if quote > threshold:
            threshold, winner = quote, i
    return winner
