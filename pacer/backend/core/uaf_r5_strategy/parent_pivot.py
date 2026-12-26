# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Internal-unit progress at the third 1100 threshold on a public parent board."""
from __future__ import annotations
from typing import NamedTuple
from .uaf_r2.parent import incumbent as IP


class PivotPolicy(NamedTuple):
    pull: float = .76
    swap: float = 2.0
    buffer: float = 12.
    window: float = 94.
    final_price: float = 12.
    limit_hp: float = 3.
    bank: float = 210.


DEFAULT = PivotPolicy()


class Pivot:
    def __init__(self, e, policy):
        self.cfg = policy
        self.stats = stats = e.o['stats']
        self.caps = caps = e.o['caps']
        self.paid = tuple(min(IP.internal(c), IP.internal(x)+a)
                          for x,c,a in zip(stats,caps,e.passive))
        u = e.ut
        self.proj = proj = tuple(min(IP.internal(c),v) for c,v in zip(caps,u['proj_int']))
        order = sorted(range(5),key=proj.__getitem__,reverse=True)
        self.third = order[2]
        self.secure = proj[self.third]>=1125 or u['focus_secure']
        self.active = not self.secure and e.pair_policy.pull > 0
        self.slot = None
        self.gap = self.weight = 0.
        if not self.active:
            return
        focus = sorted((j for j in u['focus_1100'] if u['target'][j]>=1100),key=lambda j:(proj[j],j))
        # Respect the player's focus, ignoring explicitly low secondary targets.
        if len(focus)>=3:
            j=focus[0]
        elif u['target'][self.third]>=1100:
            j=self.third
        else:
            return
        if self.paid[j]>=1100:
            return
        self.slot = j
        self.gap = max(0.,min(1100-self.paid[j],1100+policy.buffer-proj[j]))
        self.weight = max(0.,min(1.,(proj[j]-1100+policy.window+55)/55))

    def advance(self, z):
        j=self.slot
        if j is None or not self.gap:
            return 0.
        raw=IP.internal(min(self.caps[j],self.stats[j]+z['gain'][j]))-IP.internal(self.stats[j])
        return self.weight*min(max(0.,raw),self.gap)*(1.-.01*z['fail'])

    def floor_safe(self,z,old):
        for j,(a,b) in enumerate(zip(z['gain'],old['gain'])):
            if self.paid[j] < 600 and min(self.paid[j]+a,600)<min(self.paid[j]+b,600):
                return False
            if (self.proj[j]+b >= 1100 > self.proj[j]+a and j!=self.slot):
                return False
        return True


def protect_slot(menu, selected, first):
    """Do not pay for a third-stat swap by sacrificing a different near-threshold stat."""
    e=menu.e
    w=e.pivot
    if not w.active or w.slot is None or not w.gap:
        return selected
    opts=menu.z
    def same(a,b):
        return a['cost']==b['cost'] and a['color']==b['color'] and a['disc']==b['disc']
    if first!=selected and same(opts[first],opts[selected]):
        if (w.advance(opts[selected])+2 < w.advance(opts[first]) and
                opts[first]['fail']<=opts[selected]['fail'] and w.floor_safe(opts[first],opts[selected])):
            selected=first
    old=opts[selected]
    have=w.advance(old)
    if have>=w.gap:return selected
    result=selected
    best=menu.old(selected)['score']
    for i,z in opts.items():
        if i==selected or not same(z,old) or z['fail']>old['fail']:continue
        if e.hp+z['hp']<44<=e.hp+old['hp'] or not w.floor_safe(z,old):continue
        if not free_swap(e,old,z):continue
        gain=w.advance(z)-have
        if gain<=2:continue
        # Reprice the same marginal progress once, replacing the embedded pull.
        v=menu.old(i)
        old_quote=menu.old(selected)
        price=v['score']-(v.get('weak_pull',0)-old_quote.get('weak_pull',0))+w.cfg.swap*gain
        if price>best+1.e-6:
            best,result=price,i
    return result

def free_swap(e, old, new):
    # Later URA training is a real option when the next workout is close to
    # the risk threshold, particularly if the friend is on the quoted slot.
    def after(z):
        contact=e.f and e.f['at']==z['slot'] and e.f['stage']>=1
        return e.hp+z['hp']+(int(7*e.f['hp_scale'])*.4 if contact else 0.)
    before, now = after(old), after(new)
    return (now>=before or now>=50 and not (e.t==72 and now<63<=before))


def secure_third(e, pick, policy, rating):
    """Last few workouts: buy a reachable third stat on the exact same color plan."""
    o=e.o
    if not policy.final_price or e.t<72 or pick>=50:return pick
    opts=o['options']
    b=opts[pick]
    xs=o['stats']
    # Common receipts are pre-halving units. Never book predicted growth as paid.
    x=[min(IP.internal(cap),IP.internal(v)+a) for cap,v,a in zip(o['caps'],xs,e.passive)]
    if sorted(x)[-3]>=1100:return pick
    means=[a+min(e.n*.72, e.mean_train)*d for a,d in zip(x,e.grow)]
    if sorted(means)[-3]>1130:return pick
    focus=e.ut['focus_1100']
    order=sorted(range(5),key=lambda j:(means[j],j),reverse=True)
    j=min(focus,key=lambda j:(means[j],j)) if len(focus)>=3 else order[2]
    if o['target'][j]<1100 or x[j]>=1100 or means[j]<1100-policy.window-42:
        return pick
    def calc(z):
        raw=[IP.internal(min(a+d,c))-IP.internal(a) for a,d,c in zip(xs,z['gain'],o['caps'])]
        now=[a+d for a,d in zip(x,raw)]
        projected=[a+d for a,d in zip(means,raw)]
        income=rating(xs,o['caps'],e.passive,z['gain'])+2.08*z['pt']
        anchor=min(1100,x[j]+raw[j])+0.5*min(1100,sorted(projected)[-3])
        return now,projected,income,anchor
    old,forecast,old_income,old_anchor=calc(b)
    if sorted(old)[-3]>=1100:
        return pick
    best=pick
    top=0.
    for i,z in opts.items():
        if z['disc'] != b['disc'] and z['net'] < b['net']:
            continue
        if (i==pick or z['color']!=b['color'] or z['cost']!=b['cost']
                or z['fail']>b['fail'] or z['gain'][j]<=b['gain'][j]):
            continue
        if e.hp+z['hp']<44<=e.hp+b['hp'] or z['hp']+policy.limit_hp<b['hp']:
            continue
        if not free_swap(e,b,z):continue
        cur,est,pay,anchor=calc(z)
        if any(min(600,a)<min(600,v) for a,v in zip(cur,old)):continue
        if any(a<1100<=v for a,v in zip(est,forecast)):continue
        extra=anchor-old_anchor
        if extra<4:continue
        secured=sorted(cur)[-3]>=1100
        gain=pay-old_income+policy.final_price*(extra+20*secured)
        if gain>top+1e-6:best,top=i,gain
    return best

def lock_paid(e, pick, policy, rating):
    """Prefer an attainable third line over relying on a future workout.
    Restrict to the identical level row, cost and color. Passive is a forecast.
    """
    if not policy.bank or e.t<60 or pick>=50:
        return pick
    o=e.o
    x=[IP.internal(v)+r for v,r in zip(o['stats'],e.passive)]
    if not 1020<=sorted(x)[2]<1100:return pick
    opts=o['options'];old=opts[pick]
    # Preserve an exceptional multi-support workout while its own main
    # stat is below the requested target. A projected receipt is uncertain.
    j=old['slot']
    if old['rainbow']>=2 and old['gain'][j]>=90 and o['stats'][j]<o['target'][j]:
        return pick
    def calc(z):
        post=[a+IP.internal(min(v+g,c))-IP.internal(v)
              for a,v,g,c in zip(x,o['stats'],z['gain'],o['caps'])]
        value=rating(o['stats'],o['caps'],e.passive,z['gain'])+2.08*z['pt']
        return post,value
    baseline,income=calc(old)
    if sorted(baseline)[2]>=1100:return pick
    best,delta=pick,0.
    for i,z in opts.items():
        if (i==pick or z['color']!=old['color'] or z['cost']!=old['cost']
                or z['disc']!=old['disc'] or z['fail']>old['fail'] or z['hp']+3<old['hp']):continue
        if e.hp+z['hp']<44<=e.hp+old['hp']:continue
        if not free_swap(e,old,z):continue
        post,pay=calc(z)
        if sorted(post)[2]<1100:continue
        if any(min(600,p)<min(600,q) for p,q in zip(post,baseline)):continue
        if not any(p>=1100>q and o['target'][j]>=1100 for j,(p,q) in enumerate(zip(post,baseline))):continue
        gap=1100-sorted(baseline)[2]
        v=pay-income+policy.bank*min(1.,.4+gap/40.)+min(0,z['hp']-old['hp'])*7
        if v>delta:
            best,delta=i,v
    return best
