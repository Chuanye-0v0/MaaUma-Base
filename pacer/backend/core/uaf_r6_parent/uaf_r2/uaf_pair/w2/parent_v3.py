# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Calendar-aware two-colour scoring. Input is the current W2 observation only."""
from __future__ import annotations
from dataclasses import dataclass
import math
from .decisions import Breed,BREED,BASE_PARENT,W,parent as baseline

@dataclass(frozen=True)
class Variant:
    price: float = 0.
    floor: float = 1.
    level: float = 0.
    clock: int = 48
    stage: float = 1.
    def __post_init__(self):
        if not(0<=self.price<=900 and .1<=self.floor<=1 and 0<=self.level<=4 and 18<=self.clock<=72 and .5<=self.stage<=2):
            raise ValueError('invalid projection coefficients')

ARMS={
  'W2':None,
  'budget':Variant(360,.86,0),
  'budget_plus':Variant(560,.72,1.05),
  'gate':Variant(340,.88,0,48,1.4),
  'pair':Variant(0,1,1.55,24),
  'late':Variant(430,.8,.55,60),
  'pair_plus':Variant(340,.86,1.35,24)
}

def entry(previous,ceiling,delta):
    return min(ceiling,max(0,previous+delta))

class CalendarBreed(Breed):
    def __init__(self,o,par,base):
        self.par=par
        super().__init__(o,BREED['energy'],base)
        self.goal_days=sum(t in self.opt for t in range(self.day+1,72))
        self.free_after=self.free[1:]
        self.usable=sum(1 for t in self.free_after if t-1 in self.goals)
        self.marks=[max(0,400-v)for v in self.o['colors']]
        self.missing_400=sum(0<g for g in self.marks)
        self.paid=sum(self.marks[k]for k in self.pair)
        self.price_cache={}
        self.limit=self.n-1

    def steps(self,hp):
        # Recovery occupies a free turn. A major race sequence can waste recovery above the cap.
        # Only planned free dates, fixed dates, and the visible HP after this action are known.
        if not self.free_after:return 0.
        if hp in self.price_cache:return self.price_cache[hp]
        h=hp;count=0.;prev=self.day
        for t in self.free_after:
            h=max(0,h-15*sum(prev<r<t for r in self.opt))
            if self.meet and prev<=self.meet<t and self.left==0:h=min(self.m,h+15)
            ready=W.clamp((h-32)/19.,0.,1.)
            count+=ready
            h=W.clamp(h-15*ready+(1-ready)*48+2,0,self.m)
            prev=t
        self.price_cache[hp]=count
        return count

    def potential(self,lv,hp,cost):
        # Allocate a finite count of projected lessons to the two desired colours.
        # Lost headroom from a discipline capped at 100 increases the price of the final points.
        n=self.steps(hp)
        gaps=[max(0,400-x)for x in lv]
        pair=self.pair
        if all(gaps[i]==0 for i in pair):return 1.
        if n<=0:return 0.
        demand=0.
        free=self.limit
        future_resets=sum(self.day<t<=self.free_after[-1]for t in (12,24,36,48,60,72))
        stock=self.supply-cost+3*future_resets
        coverage=min(1,stock/max(1.,n))
        pace=17+11*coverage+6*self.usable/max(1,free)
        for c in pair:
            if gaps[c]:
                space=sum(min(8,100-d)for d in self.levels[c])/40
                expected=pace*(.42+.58*space)
                demand+=max(1.,gaps[c]/expected)
        return .5+.5*math.tanh((n-demand)/(.72+.32*math.sqrt(n)))

    def evaluate_train(self,z):
        q=super().evaluate_train(z)
        if self.missing_400<=1 or self.n==1:return q
        c=z['color'];s=1-z['fail']*.01
        use=min(z['net'],self.marks[c])if c in self.pair else 0
        if self.par.level and use:
            urgency=W.clamp(self.paid/max(1,23*self.n),.4,1.4)
            q['pair_progress']=s*self.par.level*urgency*use
        if self.par.price:
            now=self.o['colors'];after=now[:];after[c]+=z['net']
            value=self.potential(after,entry(self.h,self.m,z['hp']),z['cost'])
            q['calendar']=s*self.par.price*(value-self.potential(now,self.h,0))
            q['color400']*=self.par.floor
        if self.par.stage!=1 and self.day>=60 and self.mi==4 and self.can_sweep and self.left<=3:
            q['meet']*=self.par.stage
        return q

    def recovery(self,friend):
        q=super().recovery(friend)
        if self.par.price and self.missing_400>=2 and self.n>1:
            now=self.o['colors']
            if friend:
                after=[a+sum(k<100 for k in row)for a,row in zip(now,self.levels)]
                expected=48
            else:
                after=now;expected=40 if self.day in (36,37,38,39,60,61,62,63)else 50
            gain=self.potential(after,min(self.m,self.h+expected),0)-self.potential(now,self.h,0)
            q['calendar']=self.par.price*gain
            if 'color400'in q:q['color400']*=self.par.floor
        return q

def decide(o,variant,detail=False):
    p=ARMS[variant]
    if p is None or o['turn']<p.clock:return baseline(o,'energy',detail)
    W.validate(o)
    if any(o['mask'][52:])or set(o['fixed'])&set(o['elective'])or set(o['fixed'])|set(o['elective'])!=set(o['goals']):
        raise ValueError('scheduled races are owned by the host')
    visible=dict(o,unique=o['unique']+o.get('earned_skill_score',0))
    return CalendarBreed(visible,p,BASE_PARENT).decide(detail)
