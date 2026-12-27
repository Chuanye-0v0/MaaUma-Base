# SPDX-License-Identifier: GPL-3.0-or-later
"""Avoid spending a last consultation if ending below twelve is still likely."""
from . import changes, parent_gauge_ue as core


def protect(o, prior, cap):
    if min(o.get('uaf_wins') or [15]) < 12:
        return prior
    stock = o['consults']
    if changes.approvals(o, 50) >= 12 or changes.approvals(o, prior) >= 12:
        return prior
    slots = len(changes.room(o))
    old = o['options'].get(prior)
    if slots and (not old or stock > old['cost'] or not stock or slots > 4):
        return prior
    mode = 'Spend' if o['last_nontrain'] else 'GaugeUE'
    u = core.GaugeCompare(o, prior, mode, use_ue=True, pair_policy=core.PP.for_board(o, cap))
    gap = changes.debt(o['colors'])

    def account(i):
        a = core.SecureExact(o, u, i)
        miss = max(0, 12 - a.w)
        deficit = sum(sorted(a.cut - v for r in a.L for v in r if v < a.cut)[:miss])
        danger = a.exposure(12)
        z = o['options'].get(i)
        if not z:
            body = 155 + (12 if i == 51 else 0) + max(0, 65 - o['vital']) * 2
            return stock, miss, deficit, danger, body, 100
        color = z['color']
        paid = gap - changes.owed(o, i)
        raw = sum(z['gain']) + .85 * z['pt']
        hp = z['hp'] + u.hit(z)
        level = o['colors'][color]
        heat = ((level + z['net']) // 50 - level // 50) * (37 if color == 0 else 22 if color == 1 else 0)
        risk = z['fail'] * .01
        body = (raw + 1.9 * hp + heat + .76 * z['net'] + 1.9 * paid) * (1 - risk) - risk * 170
        return stock - z['cost'], miss, deficit, risk + (1 - risk) * danger, body, raw

    remaining, n, needed, risk, amount, gain = account(prior)
    best, top = prior, 10.
    for i, z in o['options'].items():
        if i == prior or z['fail'] > max(old['fail'] if old else 0, 5 if slots else 12):
            continue
        k, miss, short, danger, value, raw = account(i)
        if miss and (not slots or (k <= remaining and miss >= n) or short > needed + 5):
            continue
        if old and z['hp'] < old['hp'] - 4:
            continue
        extra = 0.
        if slots and k and not remaining:
            extra = 68. * (1. if slots <= 3 else .65) + 12 * (gap >= 45)
        change = risk - danger
        if slots and miss and change < -.10:
            continue
        if slots and raw < gain - 58 and change < .37:
            continue
        if slots and change <= .02 and miss and extra <= 0:
            continue
        quote = value - amount + 450 * change + extra + 23 * (n - miss) + 4 * (needed - short)
        if quote > top:
            best, top = i, quote
    return best
