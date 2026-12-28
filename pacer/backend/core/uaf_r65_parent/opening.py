# SPDX-License-Identifier: GPL-3.0-or-later
"""First-year tie breaks on the same legal workouts as the incumbent."""
from . import changes, transfer


def first(o, prior, weights):
    if prior >= 50:
        return prior
    old = o['options'][prior]
    friend = o['friend']
    stage, slot = friend['stage'], friend.get('at')
    if not stage and slot == old['slot']:
        return prior
    days = len(changes.room(o))
    before = changes.approvals(o, prior)
    values = transfer.board.ranked(o, transfer.bid.WEIGHTS)
    transfer.plan.protect(o, values, transfer.PARENT)

    def premium(item):
        score = 0.
        if slot == item['slot']:
            if not stage:
                score += weights['first']
            if friend['bond'] < 60:
                score += weights.get('green', 0.) * (1. if stage < 2 else .45)
            if stage and o['vital'] <= 76:
                score += weights.get('recovery', 0.)
        for person in o['people']:
            if person.get('at') != item['slot'] or person['kind'] != 'support':
                continue
            bond = person['bond']
            if bond < 80:
                score += weights.get('bond', 0.) + weights.get('weak', 0.) * min(1., (80 - bond) / 35.)
                if bond + 7 + 5 * int(person['hint']) >= 80:
                    score += weights.get('cross', 0.)
        tint = weights.get('tint', (0, 0, 0))
        return score + tint[item['color']] * min(1., .4 + item['net'] / 30)

    current = premium(old)
    best, top = prior, values[prior] + current + .10
    for i, option in o['options'].items():
        if i == prior or option['fail'] > old['fail']:
            continue
        additional = premium(option)
        if additional <= current + .08:
            continue
        if days <= 2 and o['turn'] >= 12 and changes.approvals(o, i) < before:
            continue
        if option['cost'] > old['cost'] and days >= o['consults'] and option['net'] < old['net'] + 8:
            continue
        if o['turn'] >= 12 and option['net'] < old['net'] - 9:
            continue
        if values[i] + additional > top:
            best, top = i, values[i] + additional
    return changes.bank(o, best) if best != prior else prior
