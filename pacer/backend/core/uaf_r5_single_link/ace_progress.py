# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Admissible Pt swaps for low stamina plans with a power support."""
from __future__ import annotations
from typing import NamedTuple
from .uaf_r2.ace.incumbent import raw
from .uaf_r2.ace.candidate import chance


class Safeguard(NamedTuple):
    probability: float = 0.78
    quote: float = 0.035
    tolerated: float = 0.02
    cash: float = 1.06
    scarcity: float = 52.0
    threshold: float = 4.0
    floor: float = 0.86
    high: float = 0.1
    target_guard: float = 0.13
    core_guard: float = 0.06
    completion: float = 60.0
    slack: float = 0.07
    grade: float = 1.25
    demand_cost: float = 21.0
    axis: float = 0.84
    buffer: float = 0.21
    end_price: float = 35.0
    receipt_lock: float = 30.0


def headroom(e,w,b,i,cfg):
    """A fraction of a course is borrowable only above an insured five-stat floor."""
    if not cfg.buffer:return 0.
    from math import prod
    confidence=max(0.,min(1.,(prod(e.attr.prob0)-cfg.floor)/max(.05,.975-cfg.floor)))
    if not confidence:return 0.
    for j,base in enumerate(e.z[b]['gain']):
        new=e.z[i]['gain'][j]
        if new>=base:continue
        x=e.o['stats'][j]
        low=e.attr.mid[j]-e.attr.lo[j]
        loss=(chance((low+raw(x+base)-raw(x))/e.attr.sd[j])-
              chance((low+raw(x+new)-raw(x))/e.attr.sd[j]))
        if loss>.012:return 0.
    return cfg.buffer*confidence*min(1.,e.n/10.)


def rebate_allowed(e, w, b, i, cfg):
    """The incremental cash is earned only by a feasible safe exchange."""
    from math import prod
    if i==b or e.z[i]['fail']!=0:
        return False
    if prod(e.attr.prob0)<cfg.floor or prod(e.attr.prob1)<cfg.high:
        return False
    allowance=cfg.quote
    if cfg.slack:
        core=[e.attr.prob1[k] for k,a in enumerate(w) if a>=.90]
        room=min(1.,max(0.,(min(core,default=0.)-.4)/.5))
        if cfg.axis:
            exposed=[e.attr.prob1[k] for k,wk in enumerate(w)
                     if wk>=.9 and e.z[i]['gain'][k]<e.z[b]['gain'][k]]
            room=max(room,cfg.axis*min(exposed,default=1.0))
        allowance+=cfg.slack*room
    if cfg.buffer:
        allowance+=headroom(e,w,b,i,cfg)*.40
    if e.quote("floor",i)>e.quote("floor",b)+.0001+headroom(e,w,b,i,cfg) or e.quote("target",i)>e.quote("target",b)+allowance:
        return False
    g=e.z[i]['gain']
    prior=e.z[b]['gain']
    for j,weight in enumerate(w):
        if weight<.90 or g[j]>=prior[j]:continue
        p=e.attr.prob1[j]
        dx=raw(e.o['stats'][j]+g[j])-raw(e.o['stats'][j])
        dy=raw(e.o['stats'][j]+prior[j])-raw(e.o['stats'][j])
        new=chance((e.attr.mid[j]+dx-e.attr.hi[j])/e.attr.sd[j])
        old=chance((e.attr.mid[j]+dy-e.attr.hi[j])/e.attr.sd[j])
        if p<cfg.probability and old-new>cfg.tolerated:return False
        if old-new>max(cfg.core_guard,2*cfg.tolerated):return False
    return True


def price(e, w, b, i, cfg):
    """Signed course-count and per-axis change, from exactly the same menu."""
    if i==b:return 0.
    safe=headroom(e,w,b,i,cfg)
    if e.quote("floor",i)>e.quote("floor",b)+.01+safe or e.quote("target",i)>e.quote("target",b)+cfg.target_guard+.5*safe:
        return -1.e8
    value=0.
    g=e.z[i]['gain']
    base=e.z[b]['gain']
    for j,weight in enumerate(w):
        if weight<.90:continue
        x=e.o['stats'][j]
        margin=e.attr.mid[j]-e.attr.hi[j]
        a=chance((margin+raw(x+g[j])-raw(x))/e.attr.sd[j])
        ref=chance((margin+raw(x+base[j])-raw(x))/e.attr.sd[j])
        if ref-a>cfg.core_guard and e.attr.prob1[j]<cfg.probability:
            return -1.e8
        value+=(weight+cfg.grade*max(0.,weight-1.))*(a-ref)
    return cfg.scarcity*value

def terminal_need(o, z, w, reserve, cfg):
    """Remaining useful training after netting the visible closing rewards once."""
    remaining=(76-o['turn'])//2
    after=o['vital']+z['hp']
    if after<44: remaining=max(0,remaining-1)
    elif remaining==2 and after<60: remaining=1
    debt=0.
    close=0
    for j,(a,tr,g) in enumerate(zip(o['stats'],o['target'],z['gain'])):
        gap=max(0.,raw(tr)-raw(a+g)-reserve[j])
        if not gap:continue
        close+=1
        # A little collateral is likely, but do not assume another rainbow.
        incidental=(10.,5.,8.,6.,6.)[j]*remaining
        due=max(0.,gap-incidental)/(50+0.5*o['growth'][j])
        debt+=min(1.6,due)*max(.68,w[j])
    pressure=min(1.25,debt)+.65*min(1.,max(0.,debt-remaining+.25))
    return -cfg.end_price*pressure+cfg.receipt_lock*(not close)
