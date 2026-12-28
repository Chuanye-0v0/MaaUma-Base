# SPDX-License-Identifier: GPL-3.0-or-later
"""Opportunity-weighted exercise prices. Uses current observations, no runtime simulation."""
from . import ura_parent as U, parent_gauge_ue as G, finish_window as F, transfer as T, changes as C
MEAN = {'740': [562.0, 752.2, 809.1], '741': [723.5, 913.3, 970.7], '742': [685.8, 970.8, 1042.9], '743': [845.9, 1120.6, 1188.8], '760': [545.0, 725.4, 780.8], '761': [705.6, 887.1, 942.4], '762': [674.7, 948.7, 1018.7], '763': [834.9, 1101.6, 1165.8]}
def smooth(x):return min(1.,max(0.,x))
def expected(hp,limit):
    d=max(0,50.4-hp)
    risk=min(99,.025*d*d+1.25*d)
    total=0.
    for w,amt in ((.82,risk),(.18,.7*risk)):
        total+=w*sum((1-(amt+k)/100)*smooth((limit+1.5-amt-k)/3)for k in (0,1.5,3))/3.
    return smooth(total)
def landing(hp,cap,n,s,b,r):
    """Mean incremental grade of one or two remaining opportunities.
    At two dates, reserve the 2nd token for a different exercise if that is preferable.
    """
    v=MEAN['76'+str(int(b>0)+2*int(r>0))]
    if n==1:return expected(hp,cap)*v[min(2,s)]
    a=MEAN['74'+str(int(b>0)+2*int(r>0))]
    y=MEAN['76'+str(int(b>1)+2*int(r>1))]
    chance=expected(hp,cap)
    both=max(chance*a[q]+(.75*expected(hp-17,cap)+.25*expected(hp-12,cap))*y[min(2,s-q)] for q in range(min(s,2)+1))
    skip=expected(hp+48,cap)*v[min(2,s)]
    return max(both,skip)
def earned(o,i):
    obs,rows,pt=U._final_lines(o,i)
    eff=0.
    for prob,step in rows:
        v=0.
        for a,b,c,k in zip(o['stats'],step,T.remaining(obs),o['caps']):
            high=T.raw(k)
            bef=min(T.raw(a)+c,high)
            aft=min(T.raw(a+b)+c,high)
            v+=G.stat_rating(aft)-G.stat_rating(bef)
        eff+=prob*v
    if i==51 and o['friend']['used']==4:eff+=87
    return eff+pt*2.03
def quote(o,prior,cap):
    n=(76-o['turn'])//2;menu=o['options']
    rows=F._options(o,cap)
    for i,z in menu.items():
        if z['cost']>o['consults']:raise ValueError('consultation mismatch')
    for i,x in rows.items():
        z=menu.get(i)
        left=o['consults']-z['cost']if z else o['consults']
        lv=G.W.aftermath(o,i)
        b,r=[max(0,o['heat'][c]-(i<50))+2*(sum(lv[c])//50-o['colors'][c]//50) for c in (0,1)]
        current=earned(o,i)
        outcome=sum(w*landing(h,cap,n,left,b,r) for h,w in G.W.hp_paths(o,i))
        x['now_value']=current*(1-x['risk'])-150*x['risk']
        x['next_value']=outcome
        x['safe']=min((h for h,w in G.W.hp_paths(o,i)),default=0)
        x['four']=0
        if i<50:
            leftstats=[T.raw(a+g)+p for a,g,p in zip(o['stats'],z['gain'],T.remaining(o))]
            x['four']=min(4,sum(v>=1100 for v in leftstats))
    return rows

def improve(o,prior,cap):
    t=o['turn']
    if (t not in (72,74) or prior>=50 or len(o.get('uaf_wins',()))!=5 or
        not o.get('options')or not o.get('people')or not o.get('friend')or not o.get('friend_rules')or
        any(day not in o.get('goals',())for day in (73,75,77))):
        return prior
    tab=quote(o,prior,cap)
    a=tab[prior]
    def val(x):
        return x['now_value']+x['next_value']+2500*x['win']+820*x['third']+1480*x['floor']+75*x['gate']+65*x['main']-1.2*x['need']+38*x['four']
    best=prior
    top=val(a)+45.
    for j,y in tab.items():
        if prior==j or j>=50:continue
        if y['risk']>a['risk']or y['secured']<a['secured']:continue
        if a['need']==0 and y['need']>0:continue
        if y['win']<a['win']-.003:continue
        if min(y['low'],600)<min(a['low'],600)-1 or min(y['mid'],1100)<min(a['mid'],1100)-2:continue
        if y['four']<min(a['four'],3):continue
        if y['safe']<35<=a['safe']and t==74:continue
        if y['safe']<a['safe']and y['safe']<43 and t==72 and a['safe']>=50:continue
        if t==72 and a['need']>0 and y['need']>a['need']+5:continue
        if val(y)>top:best=j;top=val(y)
    return best
