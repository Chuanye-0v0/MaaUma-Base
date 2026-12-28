# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
from .decisions import W, P, W1, BASE_PARENT
from .decisions import Race,RacePlan,Breed,BreedPlan
from dataclasses import replace
from . import decisions as D
from .color import Year3
from .endurance import limit_floor

class Targeted(Race):
    def heat_value(self,inc,training):
        val=super().heat_value(inc,training)
        if 32<=self.day<39:
            # Only pre-load when both an impending need for HP and a feasible late recovery exist.
            pre=36-self.day
            if (pre==2 and self.nextday==35 and self.left==0 and self.h<=79 and self.h>=50
                and (self.o['mask'][51] or self.o['mask'][50]) and not self.heat[1]
                and any(c==1 and (self.o['colors'][1]+sum(v))//50>self.o['colors'][1]//50 for c,v in inc)):
                val+=24
        return val
    def evaluate_train(self,z):
        q=super().evaluate_train(z)
        a=self.o['options'].get(z['slot'])
        if (self.day in (36,37,38,39,60,61,62,63) and self.heat[1] and self.supply>=2
            and z['cost']==1 and a and z['links']>=4 and z['links']>a['links'] and z['fail']<=a['fail']):
            diff=sum(z['gain'])-sum(a['gain'])+.55*(z['pt']-a['pt'])
            if diff>=20:
                q['reserve']*=1-.42*min(1,diff/30)
        return q
    def eligibility(self):
        return self.window==2 and self.supply==1 and self.nextday==self.day+1

class TightDeadline(Breed):
    """Save energy for long streaks, and never price phantom color slots on the final free days."""
    def evaluate_train(self,z):
        q=super().evaluate_train(z)
        if self.day<48 or self.n<=1:return q
        c=z['color'];colors=self.o['colors']
        if c not in self.pair or colors[c]>=400:return q
        need=sum(max(0,400-colors[j])for j in self.pair)
        left=self.n-int(self.future_rest)
        pressure=W.clamp((need/max(1,left)-16)/14,0,1.)
        useful=min(z['net'],400-colors[c])
        if pressure>0:
            q['pair_capacity']=pressure*useful*1.15*(1-z['fail']*.01)
        return q

def race(o,arm,limit,detail=False):
    if arm!='targeted':return D.race(o,arm,limit,detail)
    W.validate(o)
    t=Targeted(o,D.RACE['HP'],limit)
    m=t.decide(detail)
    # A lower price is available only for an upgrade to an already preferred lesson.
    if m['pick']<50 and 5<=m['pick'] and o['turn']in (36,37,38,39,60,61,62,63):
        other=D.race(o,'HP',limit,detail)
        if other['pick']>=50 or m['pick']%5!=other['pick']%5:return other
    return m

def parent(o,arm,detail=False):
    if arm!='capacity' or o['turn']<BASE_PARENT.protect:
        return D.parent(o,'energy' if arm=='capacity'else arm,detail)
    W.validate(o)
    if o['mask'][52] or o['mask'][53]or o['turn']in o['goals'] or set(o['fixed'])&set(o['elective']) or set(o['goals'])!=set(o['fixed'])|set(o['elective']):raise ValueError('calendar')
    obs=dict(o,unique=o['unique']+o.get('earned_skill_score',0))
    return TightDeadline(obs,D.BREED['energy'],BASE_PARENT).decide(detail)
