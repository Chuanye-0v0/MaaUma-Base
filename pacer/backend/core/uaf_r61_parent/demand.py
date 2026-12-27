# SPDX-License-Identifier: GPL-3.0-or-later
"""Estimate the cost of outstanding lessons in internal units from public progress."""
def raw(x):return x+max(0,x-1200)
def sat(x):return max(0.,min(1.,x))
def tilt(o,rank,scale):
    t=o['turn']
    if t<12:return
    remaining=sum(u not in o['goals']for u in range(t+1,77))
    k=max(1.,.84*remaining+.011*(o['vital']-62))
    # Future competition/URA and outing income are estimates. No unobserved draws or costs enter.
    rb=1+.01*o['race_bonus']
    passive=3*int(10*rb)+7+(41 if min(o.get('uaf_wins')or [15])==15 else 30)
    passive+=sum(int(3*rb)for d in o['goals']if t<d<72)+sum(v for d,v in zip((23,35,47,59,71),(5,10,15,20,25))if t<=d)
    f=o['friend'];people=o['people'];pressure=[]
    for j,(x,hi,lo,w,g) in enumerate(zip(o['stats'],o['target'],o['floor'],o['weights'],o['growth'])):
        count=sum(v['kind']=='support'and v['typ']==j for v in people)
        incidental=k*(11.,7.,10.,7.7,5.8)[j]
        pending=(0. if j not in (0,4) else f['stat_scale']*(28+(5-f['used'])*(19 if j==0 else 4)))
        penalty=raw(x)+incidental+passive+pending
        mean_primary=(55.+12*min(2,count))*(1+.01*g)
        opportunities=(.107+.045*min(2,count))*k
        gap_hi=(raw(hi)-penalty)/mean_primary
        gap_lo=(raw(lo)-penalty)/mean_primary
        scarcity=sat(.35+(gap_hi-opportunities)/(.7+.6*k**.5))
        floor=sat(.30+(gap_lo-opportunities)/(.8+.6*k**.5))
        missing_bonus=.23*(not count and w>.80)
        value=w*(.63*scarcity+floor+missing_bonus)
        if gap_hi<=0:value=-.18
        pressure.append(value)
    mean=sum(pressure)/5
    for i,z in o['options'].items():
        delta=sum((v-.72*mean)*(raw(x+g)-raw(x)) for v,x,g in zip(pressure,o['stats'],z['gain']))
        rank[i]+=scale*delta/44
