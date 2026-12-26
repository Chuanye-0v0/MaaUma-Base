# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Marginal price corrections for low stamina targets, not character-specific."""
from __future__ import annotations
from typing import NamedTuple
from .uaf_r2.uaf_pair import terminal
from . import ace_progress as progress

DEFAULT = progress.Safeguard()
from .uaf_r2.ace.incumbent import raw, shown, sat


class SprintPolicy(NamedTuple):
    tilt: float
    absent: float
    overflow: float
    recover: float
    points: float
    tail: float
    start: int
    margin: float
    cash: float
    hedge: float = 0.
    tandem: float = 0.
    reserve_late: float = 0.
    end_mix: float = 0.
    close_only: float = 0.
    pareto: bool = False


# Same board features for every character. In an unsupported power slot,
# require a tangible simultaneous power gain instead of chasing the lesson label.
SPECIALIST = SprintPolicy(.31, .38, .84, 12., .18, .85, 24, 4., 1.25)
UNBACKED = SprintPolicy(.17, .20, .90, 12., .05, 0., 50, 7., .15, .5, 1., .45, .28, 11., True)


def plan(o):
    return SPECIALIST if any(p["kind"] == "support" and p["typ"] == 2
                             for p in o["people"]) else UNBACKED


def short_mile(o):
    return o['target'][1] <= 880 or o['weights'][1] <= .60


def weights(o):
    s=sum(o['weights'])/5.
    return tuple(w/s for w in o['weights'])


def reserve(o):
    """Known closing rewards in internal units. Do not count an unearned sweep."""
    t=o['turn']
    ratio=1+o['race_bonus']/100.
    won=min(o['uaf_wins'],default=15)
    finale=55 if won==15 and t>=72 and len(o["uaf_wins"])==5 else 30 if won>=12 else 20
    common=sum(int(10*ratio) for d in (73,75,77) if d>t)+5+finale
    friend=o['friend']
    extra=0
    if friend and friend['stage']>=2:
        extra=int((30 if friend['used']==5 else 25)*friend['stat_scale'])
    return (common+extra,common,common,common,common+extra)


def final(o, original, mix=0.,pareto=False):
    """Exact terminal receipts under two reporter scenarios, including possible training failure."""
    if original>=50:
        return original
    if len(o['uaf_wins'])!=5:
        from . import closing_gap
        return closing_gap.ace(o, original, weights(o))
    wn=weights(o)
    ws=o['weights']
    total=sum(o['colors'])
    stats={}
    def value(g, reporter, slot=None, failure=0):
        key=(tuple(g),reporter,slot,failure)
        if key in stats:return stats[key]
        u,_,end=terminal.finish(o,g,slot=slot,small=(failure==1),big=(failure==2),reporter=reporter)
        miss=tuple(max(0,f-a) for a,f in zip(end,o['floor']))
        core=all(a>=t for a,t,w in zip(end,o['target'],wn) if w>=.70)
        score=45.*(not any(miss))+35.*core
        if DEFAULT.completion and plan(o) is SPECIALIST:
            score+=DEFAULT.completion*all(a>=t for a,t in zip(end,o['target']))
        for j,(a,t,w,gap) in enumerate(zip(end,o['target'],wn,miss)):
            excess=.05 if j==1 and ws[1]<=.5 else .38
            score+=w*(min(a,t)+excess*max(0,a-t))-1.85*max(.75,w)*gap
        if mix:
            score=(1.-mix)*score+mix*(u+45.*(not any(miss))+22.*core)
        stats[key]=score,miss
        return score,miss
    opts=o['options']
    incumbent=opts[original]
    protected=[value(incumbent['gain'],p)[1] for p in (0,3)]
    def joint(z,rep):
        q,miss,end=terminal.finish(o,z['gain'],reporter=rep)
        pts=z['pt']+40*(total<1200<=total+z['net'])
        return q+.55*pts,not miss,all(x>=t for x,t in zip(end,o['target']))
    safe=[joint(incumbent,p) for p in (0,3,5)] if pareto else []
    def score(i):
        z=opts[i]; r=.01*z['fail']
        v=0.
        pts=z['pt']+40*(total<1200<=total+z['net'])
        if safe and i!=original:
            if z['fail']>incumbent['fail']:
                return float('-inf')
            for p,(out,floor,hit) in zip((0,3,5),safe):
                u,f,g=joint(z,p)
                if (floor and not f) or (hit and not g):
                    return float('-inf')
                if u<out and not ((not floor and f) or (not hit and g and u+10>=out)):
                    return float('-inf')
        for p,ref in zip((0,3),protected):
            u,miss=value(z['gain'],p)
            if (not any(ref) and any(miss)) or (not ref[1] and miss[1]):
                return float('-inf')
            payoff=(u+.62*pts)*(1-r)
            if r:
                small=value((0,)*5,p,z['slot'],1)[0]
                large=value((0,)*5,p,z['slot'],2)[0] if r>=.20 else small
                payoff+=r*((1-r)*small+r*large)
            v+=.5*payoff
        return v
    best=max(opts,key=score)
    return best if score(best)>score(original)+.25 else original


def finish_window(o, original, policy):
    t=o['turn']
    if t==76:
        return final(o,original,policy.end_mix,policy.pareto)
    if t not in (72,74) or original>=50 or not policy.tail:
        return original
    w=weights(o); res=reserve(o)
    opts=o['options']; b=opts[original]
    xs=[raw(x) for x in o['stats']]
    lim=[raw(x) for x in o['caps']]
    before=[shown(min(c,x+q)) for c,x,q in zip(lim,xs,res)]
    total=sum(o['colors'])
    late = DEFAULT.end_price and policy is SPECIALIST and len(o['uaf_wins'])==5
    idle = progress.terminal_need(o,{'gain':(0,)*5,'hp':0},w,res,DEFAULT) if late else 0.
    def net(i):
        z=opts[i]
        if z['fail']>b['fail']+2 or z['cost']>b['cost']+1 or o['vital']+z['hp']<43<=o['vital']+b['hp']:
            return -1e8
        pts=z['pt']+40*(total<1200<=total+z['net'])
        v=.62*pts
        for j,g in enumerate(z['gain']):
            if not g:continue
            a=before[j]; c=shown(min(lim[j],raw(o['stats'][j]+g)+res[j]))
            fl=o['floor'][j];tar=o['target'][j]
            v+=w[j]*(min(tar,c)-min(a,tar)+(.05 if j==1 else .38)*max(0,c-max(tar,a)))
            v+=(.55+1.2*policy.hedge)*max(.75,w[j])*(min(c,fl)-min(a,fl))
            if policy.hedge and w[j]>=.90 and a<fl:
                # Fewer opportunities remain than missing raw training points.
                v+=policy.hedge*min(c-a,fl-a)*sat((fl-a)/(16 if t==74 else 34))
            if policy.reserve_late and j==2 and a<fl+18:
                v+=policy.reserve_late*min(c-a,fl+18-a)
        # Preserve inventory and valuable heat for remaining workouts.
        v+=.70*z['hp']-10*z['cost']+4*min(1,z['net']/25)
        if z['color']<=1 and not o['heat'][z['color']]:
            v+=12*int(o['colors'][z['color']]%50+z['net']>=50)
        if late:
            v+=progress.terminal_need(o,z,w,res,DEFAULT)-idle
        return v*(1-z['fail']*.01)-2.2*z['fail']
    i=max(opts,key=net)
    return i if net(i)>net(original)+12/policy.tail else original


def rescue(e, policy):
    """A good lesson may beat an overflowing outing. Preserve camp entry and +1 rescue."""
    if e.rest!=51 or e.o['mood']<4 or e.o['bad_skin'] or e.h<60 or not policy.recover:
        return False
    if e.f['hp_scale']>=1.5 or e.f['stage']<2 or not e.outings:
        return False
    waste=sum(p*max(0,e.h+v-e.m) for v,p in e.outings[0])
    if waste<3 or (e.meet in (35,59) and len(e.dates)<=2 and e.h<84):
        return False
    k,margin,_=e.evidence['start']
    z=e.z[k]
    if z['fail'] or e.h+z['hp']<43 or sum(z['gain'])+.6*z['pt']<70:
        return False
    if not e.dates and e.base.left and all(x>=e.cut-1 for row in e.o['levels'] for x in row):
        return False
    return margin+policy.recover*min(1.8,.6+waste/12)>0


def rerank(e, b, policy):
    if e.t<policy.start:
        return b
    cfg=DEFAULT
    if b>=50:
        if not policy.tandem and (e.h<74 or min(e.attr.prob0)<.90):
            return b
        if not rescue(e,policy):
            return b
        b=e.choose_training('Vote')
    o=e.o;z0=e.z[b]
    w=weights(o);cnt=e.base.counts
    # Price only the part that can actually fit, including the known post-season rewards.
    ramp=(.40+.60*sat((e.t-50)/22.)) if e.t>=50 else 0.
    res=reserve(o) if ramp else (0,)*5
    coeff=[]
    for j,x in enumerate(o['stats']):
        cap=o['caps'][j]
        start=raw(x)+ramp*res[j]
        # A missing power card raises the *collateral* price, not the power-slot label.
        empty=cnt[j]==0 and w[j]>=.9
        boost=policy.absent*(1.25 if x<o['floor'][j] else 1.) if empty else 0.
        coeff.append((start,raw(cap),w[j],boost,o['target'][j]))
    offers=e.scores()
    top=[max(q[k] for q in offers.values()) for k in range(3)]
    def covered(z):
        row=o['levels'][z['color']]
        return (sum(v<e.cut<=v+d for v,d in zip(row,z['disc'])),
                sum(min(max(0,e.cut-v),d) for v,d in zip(row,z['disc'])))
    if policy.tandem and not cnt[2]:
        return _tandem(e,b,policy,offers,top,covered)

    def score(i):
        z=e.z[i]
        if i!=b:
            if z['fail']>max(10,z0['fail']+2):
                return -1e9
        v=offers[i]
        regret=max(top[0]-v[0],top[1]-v[1],top[2]-v[2])
        adjust=0.
        for j,g in enumerate(z['gain']):
            if g<=0:continue
            a,c,m,boost,t=coeff[j]
            x=o['stats'][j]
            display=min(c,a+raw(x+g)-raw(x))
            useful=min(g,max(0,shown(display)-shown(min(a,c))))
            under=min(useful,max(0,t-shown(a)))
            adjust+=policy.tilt*((m-1)*under+((.05 if j==1 else .32)*m-1)*(useful-under))
            adjust+=boost*under-policy.overflow*(g-useful)
        if i!=b:
            adjust-=max(0,z['cost']-z0['cost'])*4.*min(1.,len(e.dates)/3)
            adjust-=min(18.,.35*max(0,z0['pt']-z['pt']))
            if z['fail']>z0['fail'] or (e.base.left and len(e.dates)<=5 and covered(z)<covered(z0)):
                return -1e9
        if i!=b:
            adjust+=progress.price(e,w,b,i,cfg)
        return -regret+adjust*(1-.01*z['fail'])-.4*max(0,z['fail']-10)
    # Respect the original zero-failure Pt swap unless there is a real scoring improvement.
    values={i:score(i)for i in e.z}
    i=max(e.z,key=values.get)
    selected=i if values[i]>values[b]+cfg.threshold else b
    # Compare the extra Pt price with the already chosen core workout, not the original offer.
    base=e.z[selected]
    gain_best=cfg.threshold
    pos=selected
    price=cfg.cash
    for i,z in e.z.items():
        if i==selected or values[i]<-1.e6:continue
        coins=policy.cash*max(-24.,min(24.,offers[i][3]-offers[selected][3]))
        cash=price*(coins+policy.points*(z['pt']-base['pt']))
        improvement=values[i]-values[selected]+cash
        if cash<=0 or improvement<=gain_best:continue
        if not progress.rebate_allowed(e,w,selected,i,cfg):continue
        burden=max(0.,e.quote('target',i)-e.quote('target',selected))
        improvement-=cfg.demand_cost*burden
        if improvement>gain_best:
            pos,gain_best=i,improvement
    return pos


def _tandem(e, b, p, table, top, covered):
    """Reprice collateral power from a scarce deck without bidding for an empty slot."""
    o=e.o; z0=e.z[b]; c0=covered(z0)
    w=weights(o)
    if w[2]<.85:return b
    xs=o['stats']
    left=max(0,raw(o['target'][2])-raw(xs[2])-reserve(o)[2])
    need=min(1.,left/float(30+6*e.n))
    risk_scale=sat((raw(o['floor'][2])+48-e.attr.mid[2])/80.)
    cash_scale = 1. if e.attr.prob0[2] > .8 else .30
    bank=reserve(o) if e.t>=50 else (0,)*5
    def bid(i):
        z=e.z[i];g=z['gain']
        if i!=b:
            if z['fail']>z0['fail'] or z['cost']>z0['cost']+1:return -1e9
            if e.base.left and (len(e.dates)<=4 or e.intact) and covered(z)<c0:return -1e9
            if e.h+z['hp']<45<=e.h+z0['hp']:return -1e9
            if z['pt']+24<z0['pt'] and g[2]<=z0['gain'][2]+8:return -1e9
        q=table[i]; regret=max(u-v for u,v in zip(top,q))
        cross=raw(xs[2]+g[2])-raw(xs[2])
        share=min(left,cross)
        eff=sat((sum(g)+.6*z['pt']-54)/48)
        material=share*(.38+.62*eff) if z['slot']!=2 else share*(.19+.38*risk_scale)
        desire=material*need*(.60+.40*risk_scale)
        if z['slot']!=2 and z['rainbow']:desire+=.14*need*share
        cash=max(-25,min(25,q[3]-table[b][3]))
        delta=0.
        for j,gain in enumerate(g):
            if not gain:continue
            cap=raw(o['caps'][j])
            lo=shown(min(cap,raw(xs[j])+bank[j]))
            hi=shown(min(cap,raw(xs[j]+gain)+bank[j]))
            under=min(hi-lo,max(0,o['target'][j]-lo))
            inc=under+(.05 if j==1 else .38)*(hi-lo-under)
            delta+=w[j]*inc-gain
        return (-regret + (p.tandem*desire+p.tilt*delta)*(1-.01*z['fail'])
                + p.cash*cash_scale*cash + p.points*z['pt'] - 3*max(0,z['cost']-z0['cost']))
    if p.close_only:
        if b>=50:return b
        def compatible(i):
            if i==b:return True
            z=e.z[i]
            if (z['cost']>z0['cost'] or z['fail'] or z['pt']+8<z0['pt'] or
                    z['gain'][2]<z0['gain'][2]+p.close_only or z['slot']==2):
                return False
            if e.base.left and covered(z)<c0:return False
            if p.close_only>=11 and (z['net']<z0['net'] or z['pt']+3<z0['pt'] or z['hp']<z0['hp']-2):
                return False
            return sum(z['gain'])+.55*z['pt']>=sum(z0['gain'])+.55*z0['pt']-(6 if p.close_only<11 else 0)
        best=max((i for i in e.z if compatible(i)),key=bid)
    else:
        best=max(e.z,key=bid)
    return best if bid(best)>bid(b)+p.margin else b
