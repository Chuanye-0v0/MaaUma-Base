# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""One local public-board policy per role. No model, hidden rollout, RNG or ID routing."""
from __future__ import annotations
import math,itertools,functools
from . import ace_w3 as F,terminal
from .w2 import parent_v3 as v
VERSION='U2-Window-1'
FR=['speed','stamina','power','guts','wisdom']
def clip(x):return max(0.,min(1.,x))
def failure(h):
    d=max(0,50.4-h)
    return min(99.,int(1.25*d+.025*d*d+.5))
def fitness(h,cap):
    # Expected quality of a subsequent safe training opportunity. Some support stacks reduce failure.
    q=0.
    for p,reduce in ((.78,1.),(.22,.70)):
        f=failure(h)*reduce
        q+=p*(1-.022*f)*clip((cap+2-f)/3)
    return max(0.,q)
def hp_paths(o,i):
    h=o['vital'];m=o['max_vital'];f=o['friend']
    if i<50:
        z=o['options'][i];h=max(0,h+z['hp'])
        if f and f['stage']>0 and f['at']==z['slot']:
            return [(h,.6),(min(m,h+int(7*f['hp_scale'])),.4)]
        return [(h,1.)]
    if i==51 and f and f['stage']>=2 and f['used']<5:
        v=o['friend_rules']['outings'][f['used']]
        branches=[(v,1.)] if f['used']<4 else [(v['great'],v['great_prob']),(v['normal'],1-v['great_prob'])]
        return [(min(m,h+int(a['vital']*f['hp_scale'])),p) for a,p in branches]
    dl=[(40,1.)] if o['turn'] in (36,37,38,39,60,61,62,63) else [(30,.18),(50,.57),(70,.25)]
    return [(min(m,h+g),p)for g,p in dl]
def aftermath(o,i):
    levels=[row[:]for row in o['levels']]
    if i<50:
        z=o['options'][i];c=z['color']
        levels[c]=[a+b for a,b in zip(levels[c],z['disc'])]
    elif i==51:
        levels=[[min(100,x+1)for x in row]for row in levels]
    return levels
def span(o,i,cap,horizon=2):
    """Forecast known calendar transitions between consecutive free days. Never simulate a draw."""
    t=o['turn'];stop=[d for d in range(t+1,78) if d not in o['goals']][:horizon]
    remain=o['consults']-o['options'].get(i,{}).get('cost',0)
    L=aftermath(o,i);cols=list(map(sum,L))
    m=o['max_vital']
    heat=[max(0,b-int(i<50))+2*(x//50-a//50)for b,x,a in zip(o['heat'],cols,o['colors'])]
    # The forecast uses public event windows and a small expected drift before URA.
    dist=hp_paths(o,i);out=[];last=t
    for j,nxt in enumerate(stop):
        for d in range(last,nxt):
            if d>last and d in o.get('elective',()):
                dist=[(max(0,h-15),p)for h,p in dist]
            extra=0
            if d in (11,23,35,47,59,71):remain=3
            if d in (23,35,47,59,71) and min(map(min,L))>=10*(d//12):extra+=15
            if d==23:extra+=19
            if d==47:extra+=24
            if d==48:extra+=16
            dist=[(min(m,h+extra+1.25*(d<72)),p)for h,p in dist]
        quality=sum(p*fitness(h,cap) for h,p in dist)
        out.append((nxt,quality,remain))
        # If blocked at the next date, spend the recovery there before considering the following one.
        dist=[(min(m,h+46) if failure(h)>cap else max(0,h-17),p)for h,p in dist]
        last=nxt
    return cols,heat,out

def tail_ace(o,cap,ref,guard=False):
    # Compare the current marginal with the next one or two actions' usable HP, bursts and stock.
    if o['turn']==76:return terminal.choose(o,cap)
    if o['turn'] not in (72,74) or len(o['uaf_wins'])!=5:return ref
    left=(76-o['turn'])//2
    bonus=left*int(10*(1+.01*o['race_bonus']))
    def final(g):
        # Approximate one further average usable training allocation per remaining day.
        return terminal.finish(o,g,reporter=3+bonus+12*left)
    u0=final([0]*5)[0]
    def evaluate(i):
        cols,heat,after=span(o,i,cap)
        z=o['options'].get(i)
        if z:
            risk=z['fail']*.01
            u,loss,_=final(z['gain'])
            gain=(u-u0+.55*z['pt']+12*(not loss))*(1-risk)-risk*38
        else:
            gain=0.
            if i==51:
                f=o['friend'];z0=o['friend_rules']['outings'][f['used']]
                x=z0 if f['used']<4 else z0['normal']
                g=[int(f['stat_scale']*x.get(k,0)) for k in FR]
                gain=final(g)[0]-u0+8
        quality=sum(f[1] for f in after)
        slots=after[0][2];need=quality
        extra=quality*(119 if u0<5900 else 101)
        extra+=min(need,heat[0])*31+min(need,heat[1])*34
        extra+=31*min(need,slots)+12*min(need,max(0,slots-need))
        extra+=19*clip((sum(cols)+quality*31-1170)/45)
        return gain+extra
    values={i:evaluate(i)for i in range(52)if o['mask'][i]}
    if guard and ref<50:
        # Do not reopen a covered threshold to chase finishing rewards on an oversupplied stat.
        def after(i):
            z=o['options'].get(i)
            x=terminal.finish(o,z['gain']if z else [0]*5,reporter=bonus)[2]
            return [max(0,f-y) for f,y in zip(o['floor'],x)]
        gap=after(ref)
        for i in values:
            alt=after(i)
            values[i]-=sum(27+min(34,d)for d,g in zip(alt,gap)if d and g==0)
    best=max(values,key=values.get)
    return best if values[best]>values[ref]+7 else ref

# Conditional counts for a target color when the five facility colors are iid. A single change
# combines the target with *one* source color. Were that color absent, both sources can still merge.
def kernel():
    counts=[[0]*6 for _ in range(3)]
    for a in itertools.product(range(3),repeat=5):
        k=a.count(0)
        counts[0][k]+=1
        counts[1][k+max(a.count(1),a.count(2))]+=1
        counts[2][5]+=1
    return [[(j,n/243)for j,n in enumerate(row) if n]for row in counts]
COUNT=kernel()
@functools.lru_cache(2048)
def achieve(gap,cost):
    # Approximate per-slot level distribution after a non-training day. Not an identity guarantee.
    if gap<=0:return 1.
    return sum(p*clip(.5+(8.4*j-gap+.5)/(4+3*j)) for j,p in COUNT[cost] if j)

def odds(cols,stock,after):
    gaps=(max(0,400-cols[0]),max(0,400-max(cols[1:])))
    need=sorted(g for g in gaps if g)
    if not need:return 1.
    if len(after)<len(need):return 0.
    q=[f[1]for f in after]
    if len(after)==1:return q[0]*achieve(need[0],min(stock,2))
    best=0.
    for a in range(min(stock,2)+1):
        b=min(2,stock-a)
        if len(need)==2:
            p=q[0]*q[1]*achieve(need[0],a)*achieve(need[1],b)
        else:
            g=need[0]
            p=sum(pr*achieve(max(0,g-round(8.4*n)),b)for n,pr in COUNT[a])*q[0]*q[1]
            p+=(q[0]*(1-q[1])+q[1]*(1-q[0]))*achieve(g,min(2,stock))
        best=max(best,p)
    return best

def tail_parent(o,cap,ref,guard=False):
    if o['turn'] not in (72,74,76) or len(o['uaf_wins'])!=5:return ref
    day=o['turn'];n=(76-day)//2
    prev=terminal.finish(o,[0]*5,reporter=3+n*int(10*(1+.01*o['race_bonus'])))[2]
    def val(i):
        cols,heat,after=span(o,i,cap);q=sum(p for _,p,_ in after)
        z=o['options'].get(i)
        if z:g=z['gain'];pt=z['pt'];cost=z['cost'];risk=z['fail']*.01
        else:
            g=[0]*5;pt=cost=risk=0
            if i==51:
                f=o['friend'];a=o['friend_rules']['outings'][f['used']];v=a if f['used']<4 else a['normal']
                g=[int(v.get(k,0)*f['stat_scale'])for k in FR]
        stock=o['consults']-cost
        stats=terminal.finish(o,g,reporter=3+n*int(10*(1+.01*o['race_bonus'])))[2]
        bonus=sum((1 if x>=1100 else .65*clip((x+25*q-1080)/(22+30*q))) for x in stats)
        items=sum(x>=1100 for x in stats)
        attr=sum(x-y for x,y in zip(stats,prev))+.57*pt
        attr+=120*bonus+65*(items>=3)+750*(min(stats)>=600)
        color=560*odds(cols,stock,after)+64*sum(x>=400 for x in cols)+32*(cols[0]>=400)
        extra=151*q+29*min(q,stock)+10*min(q,max(0,stock-q))
        extra+=33*min(heat[1],q)+26*min(heat[0],q)+19*clip((sum(cols)+q*33-1185)/25)
        # Common terminal credits cannot disappear just because a training fails.
        unchanged=750*(min(prev)>=600)+120*sum(x>=1100 for x in prev)+560*(o['colors'][0]>=400 and max(o['colors'][1:])>=400)
        return (attr+color+extra-unchanged)*(1-risk)-risk*38
    values={i:val(i)for i in range(52)if o['mask'][i]}
    best=max(values,key=values.get)
    if guard:
        if n==0:
            def endkey(i):
                z=o['options'].get(i);cs=list(map(sum,aftermath(o,i)))
                score=terminal.finish(o,z['gain']if z else [0]*5)[2]
                return (int(cs[0]>=400 and max(cs[1:])>=400),int(min(score)>=600),sum(a>=1100 for a in score),sum(x>=400 for x in cs))
            return best if endkey(best)>endkey(ref) else ref
        def prob(i):
            co,_,av=span(o,i,cap)
            return odds(co,av[0][2],av)
        if prob(best)<prob(ref)+.16:return ref
    return best if values[best]>values[ref]+6 else ref

def ace_flow(o,cap,ref):
    # A large lesson is worth consideration even on a secondary attribute. Preserve the scarce
    # lower-bound value of the selected goal and the actual risk gate. No character or deck key.
    t=o['turn']
    ev=F.W3Race(o,F.D.RACE['HP'],cap)
    costs={}
    for i,z in o['options'].items():
        p=ev.evaluate_train(z)
        r=z['fail']*.01
        # Replace part of the training-specific scarcity spread; preserve average lesson scale.
        # Retain the price of a hard-to-cover gap. Over-cap previews already have zero gain.
        core=0.
        for j,v in enumerate(z['gain']):
            need=min(v,ev.defs[j]*(.5 if ev.stats[j]>1200 else 1))
            useful=min(v,ev.targ[j]*(.5 if ev.stats[j]>1200 else 1))
            core+=1.11*need+.88*(useful-need)+.45*(v-useful)
        # Absolute size matters more while there is still time to rebalance.
        prop=.80 if t<48 else .61 if t<60 else .44 if t<=64 else .16
        ab=(1-r)*(core-p['attributes'])*prop
        costs[i]=(sum(p.values()),ab,r*140,0)
    for i in (50,51):
        if o['mask'][i]:
            p=ev.recovery(i==51)
            future=span(o,i,cap)[2]
            gain=0
            if o['vital']<75 and future:
                busy=sum(n in (36,37,38,39,60,61,62,63,72,74,76)for n,q,c in future)
                gain=clip((78-o['vital'])/22)*(20+12*busy)
            costs[i]=(sum(p.values()),0,0,gain)

    new={i:base+.60*attr+1.5*(f-r) for i,(base,attr,r,f) in costs.items()}
    k=max(new,key=new.get)
    return k if new[k]>new[ref]+2 else ref

def choose(o,role,risk_limit):
    """Use only the visible current menu. Returns an action index. All G1 dates belong to the host."""
    if type(risk_limit)!=int or not 0<=risk_limit<=100:raise ValueError('integer cap required')
    if role not in ('ace','parent'):raise ValueError('unsupported research role')
    if any(o['mask'][52:])or any(not o['mask'][k]or z['fail']>risk_limit for k,z in o['options'].items()):
        raise ValueError('supply a risk-masked menu on an unscheduled day')
    if o['mask'][51]and o['actions'][51]!='ryoka_outing':raise ValueError('unsupported ordinary outing')
    ref=F.choose(o,risk_limit)if role=='ace'else v.decide(o,'late')['pick']
    t=o['turn']
    if t<24:pick=ref
    elif t>=72:
        pick=(tail_ace if role=='ace' else tail_parent)(o,risk_limit,ref,True)
    elif role=='ace':
        pick=ace_flow(o,risk_limit,ref)
    else:
        # Protect the named schedule and settle all five UAF meets before the new branch.
        pick=ref
    if not 0<=pick<52 or not o['mask'][pick]or o['options'].get(pick,{}).get('fail',0)>risk_limit:
        raise ValueError('bad decision')
    return pick
