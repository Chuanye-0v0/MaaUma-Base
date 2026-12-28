# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF parent: compare real training offers, recovery dates and feasible colour pairs.

All options have already passed the host risk and availability filter. The only
future inputs are scheduled dates, known end rewards and aggregate reachability.
"""
from . import changes as C, finish_window as F, parent_gauge_ue as G, transfer as T


def _volume(z):
    return sum(z['gain']) + .55 * z['pt']


def _quality(o, z, *, scarce=False):
    # A post-1200 displayed point represents two internal points. Never count
    # progress beyond the cap, and keep the target premium bounded.
    progress = [min(T.raw(x+g), T.raw(c))-min(T.raw(x), T.raw(c))
                for x, g, c in zip(o['stats'], z['gain'], o['caps'])]
    score = sum(G.stat_rating(T.raw(x)+d)-G.stat_rating(T.raw(x))
                for x, d in zip(o['stats'], progress))
    targets = o.get('target') or (1100,) * 5
    useful = sum(max(0, min(d, T.raw(t)-T.raw(x)))
                 for x, t, d in zip(o['stats'], targets, progress))
    base = (.53 * sum(progress) + .095 * score + .16 * useful
            + .52 * z['pt'] + .75 * z['hp']) * (1-z['fail']*.01)
    if scarce:
        base += .43 * sum(max(0., min(1., (min(t,1100)-x)/480.)) * g
                          for t, x, g in zip(targets, o['stats'], z['gain']))
    return base


def _covered(o, z):
    paid = sorted(min(T.raw(x+d)+r, T.raw(c))
                  for x, d, r, c in zip(o['stats'], z['gain'], T.remaining(o), o['caps']))
    return min(600, paid[0]), min(1100, paid[2])


def same_cost(o, prior):
    """A materially stronger workout may win without changing discipline progress."""
    if prior >= 50 or not 36 <= o['turn'] < 72:
        return prior
    base = o['options'][prior]
    if base['fail'] > 10:
        return prior
    best = prior
    top = paid = None
    for i, z in o['options'].items():
        if (i == prior or z['color'] != base['color'] or z['cost'] != base['cost']
                or z['disc'] != base['disc'] or z['fail'] > base['fail']
                or z['hp'] < base['hp']-3 or z['pt'] < base['pt']-6):
            continue
        if _volume(z)-_volume(base) < 32 or o['vital']+z['hp'] < 45 <= o['vital']+base['hp']:
            continue
        if top is None:
            top = _quality(o, base, scarce=True) + .55 * 32
            paid = _covered(o, base)
        after = _covered(o, z)
        if (after[0] < paid[0] or
                (after[1] < paid[1] and (paid[1] >= 1100 or o.get('free_left',0) <= 5))):
            continue
        value = _quality(o, z, scarce=True)
        if value > top:
            best, top = i, value
    return best


def repeat(o, prior):
    """Require a prior non-training day without an intervening race."""
    if prior < 50 or not o.get('last_nontrain') or o.get('streak', 0):
        return prior
    t, hp = o['turn'], o['vital']
    missing = o['max_vital'] - hp
    if t < 48:
        if t < 12 or missing > 12:
            return prior
        # The outing itself can reach a meet requirement or trigger two heats.
        dual = False
        if prior == 51:
            if o['mood'] < 5 or o.get('bad_skin') or C.approvals(o,51) > C.approvals(o,50):
                return prior
            dual = sum(sum(min(100,v+1) for v in row)//50 > sum(row)//50 for row in o['levels']) >= 2
            if dual and (missing > 3 or C.approvals(o,50) < 15):
                return prior
        best, top = prior, (60. if prior == 51 and dual else 36.)
        for i, z in o['options'].items():
            if z['fail'] or C.approvals(o,i) < C.approvals(o,prior):
                continue
            color = o['colors'][z['color']]
            value = (_volume(z) + .55*z['net'] - 8*z['cost']
                     + 13 * ((color+z['net'])//50 > color//50))
            if value > top:
                best, top = i, value
        return best

    if prior != 50 or t >= 72 or hp < 75 or missing > 29:
        return prior
    future = C.room(o)
    until = future[0] if future else 72
    loss = 15 * sum(t < d < until for d in o.get('elective',()))
    if not future and hp-loss < 77:
        return prior
    best, top = prior, 25.
    before = C.approvals(o,50)
    start = C.debt(o['colors'])
    for i, z in o['options'].items():
        if z['fail'] or hp+z['hp']-loss < (43 if future else 61):
            continue
        won = C.approvals(o,i)
        bonus = 100 * (before < 12 <= won) + 75 * (before < 15 == won and min(o.get('uaf_wins') or [0]) == 15)
        value = (_quality(o,z) + 1.9*(start-C.owed(o,i)) + .22*z['net'] + bonus
                 - (16*z['cost'] if future else 0))
        if value > top:
            best, top = i, value
    return best


def secure_meet(o, prior):
    """The last consultation can buy a recovery date by covering item 12 now."""
    if not 60 <= o['turn'] < 72 or prior >= 50 or not o['consults']:
        return prior
    future = C.room(o)
    if len(future) != 1 or C.approvals(o,prior) >= 12 or min(o['uaf_wins']) < 12:
        return prior
    t = o['turn']
    if sum(d in o['goals'] for d in range(t+1,72)) < 3:
        return prior
    a = o['options'][prior]
    after = o['vital']+a['hp']-15*sum(t < r < future[0] for r in o.get('elective',()))
    if after > 76:
        return prior
    need, now = C.owed(o,prior), _volume(a)
    best, top = prior, 0.
    for i,z in o['options'].items():
        if z['fail'] or z['hp'] < a['hp']-3 or z['cost'] > o['consults'] or C.approvals(o,i) < 12:
            continue
        gap, income = C.owed(o,i), _volume(z)
        if gap > min(need+26,118) or income < now-8 or (a['rainbow'] >= 2 and income < now):
            continue
        value = income-now + .8*(need-gap) + .7*(z['hp']-a['hp']) + .55*(76-after)
        if value > top:
            best, top = i, value
    return best


def last_pair(o, prior, cap):
    """Price two colours together, including saturated disciplines and the remaining tokens."""
    t = o['turn']
    if (not 60 <= t < 76 or prior == 51 or (t < 72 and C.room(o))
            or not C.debt(o['colors']) or not o.get('people') or not o.get('friend')
            or not o.get('friend_rules')):
        return prior
    rows = F._options(o,cap)
    a = rows[prior]
    if not a['need'] or a['win'] >= .96 or (t < 72 and a['won'] < 12):
        return prior
    best, top = prior, 28.
    report = None
    for i,z in o['options'].items():
        if i == prior or z['fail'] > a['risk']*100+.01:
            continue
        b = rows[i]
        extra = b['win'] - a['win']
        if extra < .055 or b['won'] < min(12,a['won']):
            continue
        if t < 72 and a['won'] == 15 and min(o['uaf_wins']) == 15 and b['won'] < 15:
            continue
        if min(600,b['low']) < min(600,a['low']) or b['third'] < a['third']-.10:
            continue
        if (b['mid'] < 1100 <= a['mid'] and t >= 72) or b['floor'] < a['floor']-.02:
            continue
        if t < 72:
            if prior >= 50 and b['expected'] < a['expected']-.28:
                continue
            if prior < 50 and z['hp'] < o['options'][prior]['hp']-4:
                continue
            trade = b['now']-a['now'] + .6*(b['heat']-a['heat']) + 125*(b['expected']-a['expected'])
        else:
            if report is None:
                from . import workout_price
                report = workout_price.quote(o,prior,cap)
            x,y = report[prior],report[i]
            trade = (y['now_value']+y['next_value']-x['now_value']-x['next_value']) / 4.6
        if trade < -70:
            continue
        value = trade + 760*extra + 100*(b['third']-a['third'])
        if value > top:
            best,top = i,value
    return best


def choose(o,prior,cap):
    if (not 12<=o['turn']<=74 or not o.get('levels') or not o.get('colors')
            or not o.get('options') or not o.get('friend') or not o.get('people')):
        return prior
    i = repeat(o,prior)
    i = same_cost(o,i)
    if o['turn'] >= 60 and o.get('uaf_wins'):
        i = secure_meet(o,i)
        i = last_pair(o,i,cap)
    return i
