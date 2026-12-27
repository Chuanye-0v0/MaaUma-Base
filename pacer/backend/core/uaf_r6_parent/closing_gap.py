# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Robust final workout when the bridge omitted one or more UAF results.

The caller's win history is never filled in. Evaluate feasible reward
amounts explicitly, applying no synthetic points to the cash ledger.
"""
from __future__ import annotations
from .uaf_r2.uaf_pair import terminal as T


def rewards(wins):
    valid = [v for v in wins if type(v) is int and 0 <= v <= 15]
    worst = min(valid, default=15)
    if worst < 12:
        return (20,)
    if len(valid) == 5:
        return (55 if worst == 15 else 30,)
    return (20, 30, 55) if worst == 15 else (20, 30)


def shown(o, z):
    for prize in rewards(o.get("uaf_wins", ())):
        for reporter in (0, 3, 5):
            yield T.finish(o, z["gain"], reporter=reporter, finale=prize)[2]


def covers(o, x):
    return all(a >= f for a, f in zip(x, o["floor"]))


def cash(o, z):
    total = sum(o["colors"])
    return z["pt"] + 40 * (total < 1200 <= total + z["net"])


def ace(o, original, weights):
    opts = o["options"]
    if original not in opts:
        return original
    ref = opts[original]
    def score(x, z):
        value = .62 * cash(o, z)
        for j, (a, f, t, w) in enumerate(zip(x, o["floor"], o["target"], weights)):
            k = .05 if j == 1 and o["weights"][1] <= .50 else .38
            value += w * (min(a, t) + k * max(0, a-t))
            value -= 1.85 * max(.75, w) * max(0, f-a)
        return value + 45*covers(o, x) + 35*all(
            a >= t for a, t, w in zip(x, o["target"], weights) if w >= .70)
    def rank(x, z):
        return score(x, z), covers(o, x), x[1] >= o["floor"][1]
    protected = [rank(x, ref) for x in shown(o, ref)]
    best_gain, best = .25, original
    for i, z in opts.items():
        if i == original or z["fail"] > ref["fail"]:
            continue
        gain = float("inf")
        for x, (v, fl, sta) in zip(shown(o, z), protected):
            y, hit, stamina = rank(x, z)
            if (fl and not hit) or (sta and not stamina):
                gain = -1.
                break
            gain = min(gain, y-v)
            if gain <= best_gain:
                break
        if gain > best_gain:
            best_gain, best = gain, i
    return best


def parent(o, original):
    opts = o["options"]
    ref = opts.get(original)
    colors = o["colors"]
    if ref is None or (colors[0] >= 400 and max(colors[1:]) >= 400):
        return original
    def hit(z):
        new = list(colors)
        new[z["color"]] += z["net"]
        return new[0] >= 400 and max(new[1:]) >= 400
    if hit(ref):
        return original
    # Only change when this exact board can finish blue + another color.
    candidates = [(i,z) for i,z in opts.items() if z["fail"] == 0 and hit(z)]
    if not candidates:
        return original
    def goals(x):
        return covers(o, x), sum(a >= 1100 for a in x) >= 3
    protected = [goals(x) for x in shown(o, ref)]
    eligible = []
    for i,z in candidates:
        if all((not a or f) and (not b or g)
               for (a,b),(f,g) in zip(protected, map(goals, shown(o, z)))):
            eligible.append(i)
    return max(eligible, key=lambda i: sum(opts[i]["gain"])+.56*cash(o, opts[i]), default=original)
