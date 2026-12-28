# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Late-only test. Everything before the last menu follows frozen W3 with the M1 duplicate credit removed."""
from __future__ import annotations
from . import ace_w3 as old
VERSION='u2-branch-late-stable'
def finish(o,gain,slot=None,big=False,small=False,reporter=3,finale=None):
    # Visible caps and fixed closing gains. Do not inspect simulated RNG or hidden people.
    def raw(a):return a+max(0,a-1200)
    y=[raw(min(cap,v+g))for cap,v,g in zip(o['caps'],o['stats'],gain)]
    def add(i,d):
        x=max(1,min(raw(o['caps'][i]),y[i]+int(d)))
        y[i]=x if x<=1200 else x//2*2
    if big or small:
        add(slot,(-10 if big else -5)*(2 if y[slot]>1200 else 1))
        if big:
            for j in range(5):add(j,-4*(2 if y[j]>1200 else 1))
    for j in range(5):add(j,int(10*(1+o['race_bonus']/100)))
    for j in range(5):add(j,reporter)
    if finale is None:
        lo=min(o['uaf_wins'])
        finale=55 if lo==15 else 30 if lo>=12 else 20
    for j in range(5):add(j,finale)
    f=o['friend']
    if f and f['stage']>=2:
        for j in (0,4):add(j,(30 if f['used']==5 else 25)*f['stat_scale'])
    for j in range(5):add(j,5)
    shown=[x-max(0,x-1200)//2 for x in y]
    loose=sum(max(0,g-a)for g,a in zip(o['floor'],shown))
    u=sum(min(a,t)+.25*max(0,a-t) for a,t in zip(shown,o['target']))-1.5*loose
    return u,loose,shown

def choose(o,limit):
    base=old.choose(o,limit)
    if o['turn']!=76 or base>=50 or len(o['uaf_wins'])!=5:return base
    if len(o['goals'])==0 or o['mask'][52] or o['mask'][53]:return base
    floor_score=finish(o,[0]*5)[0]
    def utility(z):
        val,miss,_=finish(o,z['gain'])
        pt=z['pt']+40*int(sum(o['colors'])<1200<=sum(o['colors'])+z['net'])
        r=z['fail']/100
        nominal=val-floor_score+.55*pt+14*(miss==0)
        if not r:return nominal
        fail=finish(o,[0]*5,z['slot'],small=True)[0]-floor_score
        if r>=.2:fail=(1-r)*fail+r*(finish(o,[0]*5,z['slot'],big=True)[0]-floor_score)
        return (1-r)*nominal+r*fail
    scores={i:utility(z) for i,z in o['options'].items() if o['mask'][i] and z['fail']<=limit}
    # Protect a reachable line under an adverse reporter roll. The goal is marginal value, not overfitting exact grade.
    def shortfalls(i,reporter):
        _,_,end=finish(o,o['options'][i]['gain'],reporter=reporter)
        return [max(0,low-y) for low,y in zip(o['floor'],end)]
    for reporter in [0,3]:
        gaps=shortfalls(base,reporter)
        for i in scores:
            candidate=shortfalls(i,reporter)
            if not any(gaps) and any(candidate):
                scores[i]-=24
            if not gaps[1] and candidate[1]:
                scores[i]-=10
    best=max(scores,key=scores.get)
    return best if scores[best]>scores[base]+2 else base
