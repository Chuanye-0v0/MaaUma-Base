# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Quote the remaining blue + one other 400-color pair from today's visible board."""
from __future__ import annotations
from typing import NamedTuple


class PairPolicy(NamedTuple):
    finish: float = 1.6
    loyalty: float = 2.0
    start: int = 36
    third: float = 1.0
    pressure: float = 0.0
    prudent: float = 0.0
    rating: float = 0.0
    pull: float = 0.0
    patience: float = 0.0
    shield: int = 320
    shield_start: int = 48
    calendar: int = 165
    capacity: int = 70
    edge: float = 1.5
    writeoff: float = 1.4
    cutoff: int = 48
    upside: float = 0.85
    sweep: float = 0.0
    protect: float = 0.0
    scarce_only: bool = False


DEFAULT = PairPolicy()


def unit(x):
    return min(1., max(0., x))


def secondary(levels, colors, turn, opt=DEFAULT):
    """The invested color is public progress, not a hidden remembered decision."""
    def bid(c):
        crowd = .30 * sum(max(0, x - 88) for x in levels[c])
        first = 24 * (1 - unit((turn-22)/26)) + 6 if c == 1 else 0
        lock = 22 if colors[c] >= 400 else 0
        if opt and opt.loyalty and turn >= 30 and colors[c] >= 140 and colors[c] > colors[3-c]:
            # Resist switching to chase a red ignition alone. Prefer available room in a tie.
            lock += opt.loyalty * unit((colors[c]-colors[3-c])/6.)
        return colors[c] - crowd + first + lock
    return 1 if bid(1) >= bid(2) else 2


def reprice(e, z, policy):
    """Value the harder half of the pair; use the real capped discipline gain."""
    if not policy or e.t < min(policy.start, 48) or not e.due:
        return 0.
    if z['color'] != 3-e.pair:
        return 0.
    c = z['color']
    if e.t < 48 or e.due <= 45 or not z['cost']:
        return 0.
    won = 15 - e.missing
    crossed = sum(x < e.cut <= x+y for x,y in zip(e.L[c],z['disc']))
    last = e.stock == z['cost']
    # Never suppress a necessary 12th event. A clean sweep that actually
    # closes all 15 right now also pays stats, 15 HP and a stronger finale.
    if won < 12 and (won < 11 or crossed) or (won+crossed == 15 and e.past==15 and won<15):
        return 0.
    if e.days == 0 and won < 12:
        return 0.
    return -policy.third * (305. if last else 62.) * (1. if e.t>=60 else .65)


def keep_rescue(o, comparison, selected, repair_cls, policy):
    """Trade a small risk of deferring a rescue for one productive paired-color lesson.

    Required: another free date, a low-risk natural lesson and a high
    modelled chance of making 12 with the unspent token. Only used when the
    prospective gaps are in the same color. No assumed future card draw.
    """
    if not policy or not policy.third or selected>=50:
        return selected
    u = comparison
    e = u.e
    z = o['options'][selected]
    if (e.t<48 or e.due<=45 or not e.days or not e.stock or z['cost']!=e.stock
            or z['color']!=3-e.pair or e.missing not in (4,5) or e.past<12):
        return selected
    holes = [e.cut-x for x in e.L[z['color']] if x<e.cut]
    if len(holes)!=e.missing:
        return selected
    alt = [i for i,v in o['options'].items() if not v['cost'] and v['color'] in (0,e.pair)
           and e.C[v['color']]<400 and v['net']>=10 and v['fail']<=3]
    if not alt:
        return selected
    i = max(alt,key=lambda j:u.mark(j)['score'])
    if u.mark(i)['score'] <= u.mark(selected)['score']+28 or u.after(i)['near'] < .85:
        return selected
    return i if repair_cls(o,u,i).exposure(12)<=.18 else selected


def tail_delta(home, z, policy):
    """Remaining days/stock determine how much of a 400 deficit can be recovered."""
    if not policy or not z:
        return 0.
    C = home.C
    pair = 1 if C[1]>=C[2] else 2
    g0,g1 = max(0,400-C[0]),max(0,400-C[pair])
    need = g0+g1
    if not need:
        return 0.
    c = z['color']
    gain = min(g0,z['net']) if c==0 else max(0,min(g1,z['net']+C[c]-C[pair]))
    # 5 disciplines, roughly 8-10 levels each after a race, fewer on a natural row.
    possible = 49*(home.n+1)
    if need > possible+6:
        return 0.
    left = home.stock-z['cost']
    fee = 0.
    if C[c] >= 400 and z['cost']:
        fee = 64*z['cost'] + 72*(left==0)
    # Avoid overriding Home's detailed continuation estimate when both colors are close.
    delta=policy.finish*(unit((need-36)/54.)*gain*(1-z['fail']*.01) - fee)
    if policy.pressure:
        front=unit((need - 10*home.n)/35)
        tax=8. if home.stock<=home.n else 3.5
        delta+=policy.pressure*(front*(gain - tax*z['cost'])-min(1,need/45)*z['fail']*1.3)
    return delta

def throughput(e, z, p):
    """Return split opportunity premiums, in the scale of the current menu."""
    if not p or e.t < p.start:
        return 0., 0.
    if ((e.days <= 2 and (e.missing > 3 or e.t < 36 and e.missing))
            or (e.t < 36 and max(e.C) < 140)):
        return 0., 0.
    penalty = p.prudent * max(0,z['fail']-3) * (1+.18*z['cost'])
    scale = unit((p.patience-e.room)/52.) if p.patience else 1.
    if p.scarce_only and e.past == 15 and e.room > 26 and e.proj_total > 1050:
        scale *= .25
    pivot = e.pivot
    value = 0.
    if pivot.active:
        value = pivot.cfg.pull * pivot.advance(z)
    return -penalty * scale, value * scale


def reserve_cut(o,u,action,repair,p):
    """Price the ability to make the next 12, including an HP gap before a race chain."""
    if not p or not p.shield or u.t<p.shield_start or u.reset>3 or u.past<12 or u.miss<=3:
        return action
    now=repair(o,u,action)
    if now.w>=12:
        return action
    loss=now.exposure(12)
    if loss<=.64:
        return action
    e=u.e
    candidates=[(action,loss)]
    base=u.mark(action)['score']
    for j in [*o['options'],u.rest]:
        if j==action or not o['mask'][j]:
            continue
        z=o['options'].get(j)
        if z and z['fail']>10:continue
        a=repair(o,u,j)
        if (z and z['cost']==u.stock>0 and e.due>45 and z['color']==3-e.pair
                and u.miss<=4 and a.w<12):
            continue
        if not u.reset and a.w<12:continue
        danger=a.exposure(12)
        if z:danger+=z['fail']*.01*(1-danger)
        if danger+.41<loss:
            candidates.append((j,danger))
    def score(item):
        j,danger=item
        if j==action:return 0.
        margin=u.mark(j)['score']-base
        if j<50 and action<50:
            margin=.45*margin+.55*(u.old(j)['score']-u.old(action)['score'])
        return margin+p.shield*(loss-danger)-45.
    return max(candidates,key=score)[0]


def landing(o,u,action,p,paths):
    # Last free date before URA. Budget the scheduled losses, not just today's HP.
    if not p or not p.calendar or u.reset or u.t<60 or action>=50 or not o['mask'][u.rest]:
        return action
    wins=15-u.miss
    if wins<12:
        return action
    z=o['options'][action]
    e=u.e
    after=wins+sum(x<e.cut<=x+y for x,y in zip(e.L[z['color']],z['disc']))
    if after==15 and wins<15:
        return action
    useful=min(z['net'], max(0,400-e.C[z['color']])) if z['color'] in (0,e.pair) else 0
    if (e.due and useful>=e.due) or useful>=32:
        return action
    drain=sum(15 for d in e.opt if e.t<d<72)
    bonus=1.6*(72-e.t)+15*(wins==15)
    def prob(i):
        return sum(prob*unit((h-drain+bonus-68)/13) for h,prob in paths(o,i))
    benefit=prob(u.rest)-prob(action)
    if benefit<.28:return action
    quality=sum(z['gain'])+.55*z['pt']
    if (quality+useful*2.9)*(1.-z['fail']*.01) < p.calendar*benefit:
        return u.rest
    return action


def next_lesson(o,i,n,p,paths):
    if not p or not p.capacity or n<=0:return 0.
    # A reachable final training day should not lose value merely because
    # a terminal reward is expressed on a different scale from a forecast.
    have=sum(prob*unit((h-41-16*(n-1))/7) for h,prob in paths(o,i))
    return p.capacity*have


def scarcer(o,z,policy):
    if not policy or not policy.edge or not z:return 0.
    c=z['color'];C=o['colors']
    due=max(0,400-C[0])+max(0,400-max(C[1:]))
    if not due:return 0.
    before=400-C[c]
    g=min(z['net'],max(0,before))
    if c and C[c]<max(C[1:]):
        g=max(0,g-max(C[1:])+C[c])
    return policy.edge*(g-.65*max(0,z['net']-g)) * unit((due-44)/30)

def real_sweep(o, u, action, p, aftermath):
    # Price an actual, immediate sweep of the contest on the last legal
    # window. Never spend the last token for speculative improvements.
    if (u.t<48 or u.reset>1 or not o['uaf_wins'] or u.past<15
            or u.miss not in (1,2,3) or u.e.room<12):
        return action
    def full(j):
        return all(min(row)>=u.cut for row in aftermath(o,j))
    if full(action):
        return action
    def gain(j):
        return u.mark(j)['score']+.40*(u.old(j)['score']-u.e.minprice*.5) if j<50 else u.mark(j)['score']
    alt=[j for j,z in o['options'].items() if z['fail']<=3 and full(j)
         and not (z['cost']==u.stock>0 and u.e.due>45 and z['color']==3-u.e.pair)]
    if u.rest==51 and o['mask'][51] and full(51):
        alt.append(51)
    if not alt:
        return action
    k=max(alt,key=gain)
    return k if gain(k)+p.sweep*(1 if not u.reset else .45)>gain(action) else action


# At a tight risk cap, a blocked workout cannot be replaced by a burst.
LATE_TIGHT = DEFAULT._replace(pressure=1.0, writeoff=0.7, cutoff=36, sweep=100.0, protect=0.68)
FLEXIBLE = DEFAULT._replace(loyalty=4, writeoff=1.1)
LATE_FLEXIBLE = DEFAULT._replace(loyalty=4, prudent=3.4, rating=0.16, pull=0.6, patience=72, writeoff=1.1, upside=0.72)
SWEEP_FLEXIBLE = DEFAULT._replace(loyalty=4, writeoff=0.0, cutoff=36, sweep=130, protect=0.85)

def for_board(o, cap):
    late = o["turn"] >= 60
    if cap <= 10:
        return LATE_TIGHT if late else DEFAULT
    if not late:
        return FLEXIBLE
    # A missing meet record leaves the sweep possible, not confirmed.
    c = o["colors"]
    gap = max(0,400-c[0]) + max(0,400-max(c[1:]))
    left = o.get("free_left")
    if left is None:
        left = sum(d not in o["goals"] for d in range(o["turn"],78))
    if min(o["uaf_wins"], default=15)==15 and gap <= 16*max(1,left)+8:
        return SWEEP_FLEXIBLE
    return LATE_FLEXIBLE
