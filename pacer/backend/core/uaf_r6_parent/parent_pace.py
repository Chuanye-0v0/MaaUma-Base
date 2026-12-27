# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF parent pricing. Inputs are the filtered public workout menu and calendar only."""
import json
from pathlib import Path
from . import changes, finish_window

with Path(__file__).with_name('parent_prices.json').open(encoding='utf8') as stream:
    _PRICES = json.load(stream)


def choose(o, prior, cap):
    if not o['options'] or not o.get('friend') or not o.get('people'):
        return prior
    t = o['turn']
    low_link = sum(bool(a.get('link')) for a in o['people']) <= 1
    route = _PRICES['low_link' if low_link else 'standard']
    if t < 24:
        if route.get('opening'):
            from . import opening
            return opening.first(o, prior, route['opening'])
        return prior
    if t < 48:
        return prior
    style = route['default']
    if 'pressure_gate' in route:
        days = sum(j not in o['goals'] for j in range(t, 72))
        budget = 60 + 16.7 * days + .20 * min(0, 63 - o['vital'])
        if changes.debt(o['colors']) > budget + route['pressure_gate']:
            style = route['short']
    action = prior
    cache = {}
    for rule in _PRICES['rules'][style]:
        if not rule['start'] <= t < rule['end']:
            continue
        mode = rule['type']
        if mode == 'trade':
            from . import workout_value
            if _PRICES['fields'] != workout_value.FIELDS:
                raise ValueError('incompatible UAF pricing vector')
            weights = rule['coefficients'][str(t // 12)]
            action = workout_value.bid(o, action, rule, weights)
        elif mode == 'reserve':
            from . import last_token
            action = last_token.protect(o, action, cap)
        elif mode == 'finish':
            action = finish_window.reprice(o, action, cap, rule, cache)
        elif mode == 'final':
            action = finish_window.last(o, action, rule)
        else:
            raise ValueError('unexpected UAF price rule')
    return action
