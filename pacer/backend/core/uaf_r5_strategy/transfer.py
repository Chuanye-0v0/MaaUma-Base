# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF lab policy. Public board, calendar and equipment only. No model runtime.

The caller computes its prior action and risk mask first. A complementary
linear price is used in the earlier seasons. The prior retains late career
planning, with a same-discipline exchange and a battle-horse closing quote.
"""
from . import bid, board, plan, demand, finish_pair, parent_gauge_ue as parent
from .uaf_r2.uaf_pair import terminal

ACE = {'close': 1.3,
 'demand': 1.5,
 'from_t': 36,
 'guard': 0.45,
 'linear': 60,
 'meet': 0.8,
 'min_pt': 1,
 'pivot': 15,
 'rebate': 0.45,
 'regret': 1.1,
 'shield': 1}
PARENT = {'add_link': 0.45,
 'check': 24,
 'closing': 0.1,
 'colors': 1.5,
 'due': 18,
 'lane': 21,
 'linear': 48,
 'meet': 0.85,
 'options': {'fourth': True, 'margin': 3},
 'prior': True,
 'rebate': 0.46,
 'supply': 1}


def use_early(o, rule, breeding):
    t = o['turn']
    if t >= rule.get('linear', 0) or t < rule.get('from_linear', 0):
        return False
    if breeding and rule.get('supply'):
        # Low-link decks have fewer independent sources of discipline levels.
        links = sum(bool(person.get('link')) for person in o['people'])
        if links <= 1 and t >= rule.get('solo', 0):
            return False
        if rule['supply'] >= 2 and t >= 36:
            late = sum(d not in o['goals'] for d in range(48, 78))
            if late < 15 or len(set(o['goals'])) >= 28:
                return False
    if breeding and rule.get('due') and t >= rule.get('check', 24):
        days = sum(d not in o['goals'] for d in range(t, 78))
        c = o['colors']
        owed = max(0, 400-c[0]) + max(0, 400-max(c[1:]))
        if owed > days * rule['due']:
            return False
    return True


def first(o, rule, old):
    values = board.ranked(o, bid.WEIGHTS)
    plan.protect(o, values, rule)
    if rule.get('demand'):
        demand.tilt(o, values, rule['demand'])
    train = max(o['options'], key=values.get)
    rest = 51 if o['mask'][51] else 50
    offset = bid.BIAS[board.phase(o['turn'])]
    relative = values[train] + offset - values[rest]
    if rule.get('regret'):
        current = values[old] + (offset if old < 50 else 0)
        if max(relative, 0.) + values[rest] < current + rule['regret']:
            return old
    if relative > 0. or not o['mask'][rest]:
        return train
    if rule.get('prior') and rest == 51:
        hp, mood = o['vital'], o['mood']
        valuable = any(z['fail'] <= 5 and (z['rainbow'] or sum(z['gain']) >= 54 or
                       sum(z['gain']) + .35*z['pt'] >= 58) for z in o['options'].values())
        if valuable and ((hp >= 58 and mood >= 4) or (hp >= 70 and mood >= 3)):
            return old
    return rest


def raw(x):
    return x + max(0, x-1200)


def display(x):
    return x - .5*max(0, x-1200)


def remaining(o):
    t = o['turn']
    f = o['friend']
    meets = o['uaf_wins']
    finale = 55 if min(meets, default=15) == 15 and t >= 72 and len(meets) == 5 else (
        30 if min(meets, default=15) >= 12 else 20)
    inc = sum(int(10*(1+o['race_bonus']/100)) for d in (73, 75, 77) if d > t) + 5 + finale
    friend = int((30 if f['used'] == 5 else 25)*f['stat_scale']) if f and f['stage'] >= 2 else 0
    return inc+friend, inc, inc, inc, inc+friend


def comparable(o, incumbent):
    z0 = o['options'][incumbent]
    hp = o['vital']
    for i, z in o['options'].items():
        if z['slot'] == z0['slot'] or z['color'] != z0['color'] or z['cost'] != z0['cost']:
            continue
        if z['disc'] != z0['disc'] or z['fail'] > z0['fail']:
            continue
        yield i, z, hp + z['hp'], hp + z0['hp']


def battle(o, b):
    if b >= 50:
        return b
    t = o['turn']
    if t == 76 and ACE.get('close'):
        return last(o, b, ACE['close'])
    if not (ACE.get('from_t', 36) <= t < 72 and ACE.get('pivot')):
        return b
    z0 = o['options'][b]
    res = remaining(o)
    best, top = b, ACE['pivot']
    for i, z, after, before in comparable(o, b):
        if after < 43 <= before or z['pt'] < z0['pt'] + ACE.get('min_pt', 1):
            continue
        diff = sum(z['gain'])-sum(z0['gain'])+.84*(z['pt']-z0['pt'])+1.10*(z['hp']-z0['hp'])
        if diff <= top:
            continue
        loss = 0.
        for x, g1, g0, inc, w, line, aim in zip(o['stats'], z['gain'], z0['gain'], res,
                                                o['weights'], o['floor'], o['target']):
            if g1 >= g0:
                continue
            paid = raw(x + g1) + inc
            if w >= 1.16 and raw(x + g0)-raw(x + g1) >= 12 and paid < raw(aim):
                loss = float('inf')
                break
            dest = display(paid)
            if dest < aim:
                loss += (1.5 if dest < line else .85)*min(g0-g1, aim-dest)*w
        diff -= ACE['guard']*loss
        if diff > top:
            best, top = i, diff
    return best


def breeding(o, b):
    if b >= 50 or not (24 <= o['turn'] < 76 and PARENT.get('lane')):
        return b
    z0 = o['options'][b]
    best, top = b, PARENT['lane']
    opts = PARENT['options']
    forecast = None
    for i, z, after, before in comparable(o, b):
        if z['pt'] < z0['pt']+opts['margin'] or after < before-1 or after < 45 <= before:
            continue
        diff = sum(z['gain'])-sum(z0['gain'])+.85*(z['pt']-z0['pt'])
        if diff <= top:
            continue
        if forecast is None:
            forecast = parent.GaugeUEHarvest(o, 'GaugeUE')
        predicted = forecast.ut['proj_int']
        if opts.get('fourth') and any(a>b1 and target >= 1100 and proj+b1 < 1100 <= proj+a
            for target, proj, a, b1 in zip(o['target'], predicted, z0['gain'], z['gain'])):
            continue

        def marks(opt, share):
            projected = sorted(min(raw(cap), raw(stat+gain)+credit+share*max(0., mid-credit-raw(stat)))
                for cap, stat, gain, credit, mid in zip(o['caps'], o['stats'], opt['gain'], forecast.passive, predicted))
            return min(projected[0], 640.), min(projected[2], 1135.)
        if any(old > new+4 for q in (.75, 1.) for old, new in zip(marks(z0, q), marks(z, q))):
            continue
        best, top = i, diff
    return best


def last(o, b, ratio):
    if len(o['uaf_wins']) != 5:
        return b
    Z = o['options']
    total = sum(o['colors'])
    def quote(i):
        z = Z[i]
        pt = z['pt'] + 40*(total < 1200 <= total+z['net'])
        gates, price = [], 0.
        for bonus in (0, 3, 5):
            u, miss, end = terminal.finish(o, z['gain'], reporter=bonus)
            core = all(x >= target for x, target, w in zip(end, o['target'], o['weights'])
                       if w >= .14*sum(o['weights']))
            ok = all(x >= target for x, target in zip(end, o['target']))
            gates.append((ok, core, miss, u+.55*pt))
            price += sum(end)+ratio*pt+.35*u-2*miss+160*ok+80*core
        return price, gates

    value, guard = quote(b)
    winner = b
    for i, z in Z.items():
        if i == b or z['fail'] > 0:
            continue
        price, result = quote(i)
        if price <= value:
            continue
        if any(ok < hit or new_core < old_core or miss > prev_miss or
               (new_u < old_u-.2 and not (ok and not hit and new_u >= old_u-10))
               for (hit, old_core, prev_miss, old_u), (ok, new_core, miss, new_u) in zip(guard, result)):
            continue
        value, winner = price, i
    return winner


def choose(o, role, old, cap):
    breeder = role == 'parent'
    rule = PARENT if breeder else ACE
    if not o['options'] or not rule:
        return old
    if use_early(o, rule, breeder):
        if not o.get('people') or o.get('friend') is None:
            return old
        return first(o, rule, old)
    if breeder:
        edited = breeding(o, old)
        if rule.get('closing') and o['turn'] in (72, 74):
            return finish_pair.close(o, edited, cap, parent, rule['closing'])
        return edited
    return battle(o, old)
