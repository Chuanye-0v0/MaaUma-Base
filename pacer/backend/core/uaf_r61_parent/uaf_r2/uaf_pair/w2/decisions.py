# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""W2 pure decisions. Only current legal menu, earned state and public calendar are available."""
from dataclasses import dataclass
import json
from pathlib import Path
from . import _w1 as W
from . import parent as P
folder=Path(__file__).resolve().parent
W1=W.Config(**json.loads((folder/'W1.json').read_text(encoding='utf-8-sig')))
BASE_PARENT=P.Planner(**json.loads((folder/'W1-Parent.json').read_text(encoding='utf-8-sig')))

from .endurance import Entry, Plan, limit_floor
from .color import Year3, ARMS

@dataclass(frozen=True)
class RacePlan:
    energy: float=88.
    early_red: float=14.
    release: float=.36
    cutoff: int=32
    debit: float=.45
    late: float=104.

RACE={
    'HP':RacePlan(early_red=0.,release=0.),
    'HR':RacePlan(release=0.),
    'mixed':RacePlan(),
    'mild':RacePlan(64.,10.,.2),
    'push':RacePlan(104.,16.,.54),
    'last':RacePlan(98.,14.,.3,34),
}

class Race(Entry,Year3):
    def __init__(self,o,plan,limit):
        self.w=plan
        self.limit=limit
        self.opening=36 if o['turn']<48 else 60
        start=self.opening
        diff=start-o['turn']
        charge=(plan.energy if 0<diff<=36-plan.cutoff and start==36 else
                plan.late if 0<diff<=7 and start==60 else 0.)
        self.plan=Plan(price=charge,stage='camp')
        self.days_before=[t for t in range(o['turn']+1,start)if t not in o['goals']]
        self.summer=[t for t in range(start,start+4)if t not in o['goals']]
        self.hurdle=limit_floor(min(12,limit))+17*max(0,len(self.summer)-1)
        Year3.__init__(self,o,W1,ARMS['camp'])
    def heat_value(self,inc,training):
        val=super().heat_value(inc,training)
        if not self.w.early_red or not 32<=self.day<=38:return val
        red=self.o['colors'][1]
        raw=sum(sum(v)for c,v in inc if c==1)
        crossed=(red+raw)//50-red//50
        if not crossed:return val
        busy=max(0,self.heat[1]-training)
        upcoming=self.free[1+busy:1+busy+2*crossed]
        camp=sum(36<=t<=39 for t in upcoming)
        # A recovery before departure may preserve an additional use. Never value three uses per crossing.
        if self.day==34 and self.nextday==35 and self.h<78 and self.left==0:
            camp+=.70*(2*crossed-camp)
        return val+self.w.early_red*self.c.heat*camp
    def evaluate_train(self,z):
        v=super().evaluate_train(z)
        if self.w.release and z['cost'] and self.day in (36,37,38,39,60,61,62,63):
            a=self.o['options'].get(z['slot'])
            if a and z['links']>a['links']:
                advantage=sum(z['gain'])-sum(a['gain'])+.55*(z['pt']-a['pt'])
                size=W.clamp((advantage/z['cost']-7)/22,0,1)
                avail=min(1.,self.supply/2)
                extra=1.+.22*(self.heat[1]>0)
                v['reserve']*=1-min(.78,self.w.release*size*avail*extra)
        return v
    def recovery(self,friend):
        z=super().recovery(friend)
        # A non-cash hint may still make an outing useful, but cannot fund a purchase.
        if friend and self.f and self.f['used']==4 and 'pt'in z:
            z['hint_value']=z.pop('pt')*self.w.debit
        return z

def race(o,arm,limit,detail=False):
    if arm=='W1':return W.decide(o,W1,detail)
    if arm=='Camp':raise ValueError('comparison-only')
    W.validate(o)
    return Race(o,RACE[arm],limit).decide(detail)

@dataclass(frozen=True)
class BreedPlan:
    soft:float=.20
    value:float=70.
    shortage:float=1.
    first_step:int=60
    hp:float=0.
    fix_closing:bool=True
    def __post_init__(self):
        if not 0<=self.soft<=1 or self.value<0 or self.hp<0:raise ValueError('bad price')

BREED={'meet':BreedPlan(value=0.,shortage=0.),'item':BreedPlan(soft=1.,shortage=0.),
       'joint':BreedPlan(),'firm':BreedPlan(.08,105.,1.4),
       'soft':BreedPlan(.38,54.,.75),'energy':BreedPlan(.2,75.,1.,hp=65.)}

def promises(o):
    # Value already-learned skills separately from unspent Pt in the final estimate.
    return o.get('earned_skill_score',0)

class Breed(P.ParentTurn):
    def __init__(self,o,plan,base):
        self.w=plan
        super().__init__(o,base)
        self.can_sweep=self.possible_sweep()
        self.future_rest=False
        if 60<=self.day<72:
            # Work forward through the published races, price the last useful free actions.
            last=max([t for t in self.free if t<72],default=self.day)
            consecutive=sum(last<t<72 for t in self.opt)
            self.future_rest=consecutive>=3 and self.h<=95
        self.best_net=[max([0]+[z['net']for z in o['options'].values() if z['color']==c])for c in range(3)]
    def possible_sweep(self):
        if self.mi!=4 or self.left==0 or self.days>3:return True
        # Upper bound: the next training can touch one color. Outings can add one to each slot.
        remaining=self.days-1
        can_go=max(0,5-self.f['used']) if self.f and self.f['stage']>=2 else 0
        def possible(inc,used):
            after=[d[:]for d in self.missing]
            for c,lv in inc:
                after[c]=[max(0,d-v) for d,v in zip(after[c],lv)]
            for out in range(min(remaining,can_go-used)+1):
                if sum(any(d>out for d in row)for row in after)<=remaining-out:return True
            return False
        if possible([],0):return True
        if can_go and self.o['mask'][51] and possible([(c,[1]*5)for c in range(3)],1):return True
        return any(possible([(z['color'],z['disc'])],0) for z in self.o['options'].values())
    def marginal_1100(self,z):
        if self.n>6 or not self.w.value:return 0.
        value=0.
        # The last free date still has stat rewards. No access to a future offered lesson.
        for j,(now,g) in enumerate(zip(self.stats,z['gain'])):
            if not g or now>=1100:continue
            rest=self.n-1
            x=now+self.bonus[j]+12*rest
            width=7+7*rest
            proximity=lambda a:W.clamp(.5+(a-1100)/(2*width),0.,1.)
            value+=proximity(x+g)-proximity(x)
        return value*self.w.value/(1+.22*(self.n-1))*(1-z['fail']*.01)
    def apply_final(self,parts):
        # Apply AFTER W1 blending. Do not let the inherited 84% reintroduce credit.
        if (self.day>=self.w.first_step and self.mi==4 and self.left<=3 and
            (not self.can_sweep or min(self.o['uaf_wins'],default=15)<15)):
            parts['meet']=parts.get('meet',0)*self.w.soft
        return parts
    def evaluate_train(self,z):
        parts=self.apply_final(super().evaluate_train(z))
        parts['item1100']=self.marginal_1100(z)
        if self.n==1 and self.w.fix_closing:
            c=z['color']
            if self.o['colors'][c]+self.best_net[c]<400:
                parts['color400']=0.
            if sum(self.o['colors'])>=1200 or sum(self.o['colors'])+max(self.best_net)<1200:
                parts['levels']=0.
        if self.w.shortage and 60<=self.day<72:
            c=z['color'];col=self.o['colors']
            reached=[i for i,v in enumerate(col)if v>=400]
            if len(reached)==1 and c in self.pair and c not in reached:
                useful=min(z['net'],400-col[c])
                rate=(400-col[c])/max(1,self.n-int(self.future_rest))
                parts['remaining_color']=self.w.shortage*useful*W.clamp((rate-14)/10,0,1.8)*(1-z['fail']*.01)
        if self.w.hp and 52<=self.day<60:
            # Only the incremental contribution beyond normal W1 HP utility.
            parts['summer']=self.w.hp*(self.ready(self.h+z['hp'])-self.ready(self.h))*(1-z['fail']*.01)
        return parts
    def ready(self,hp):
        if self.left==0:hp+=15
        remaining=sum(self.day<d<60 for d in self.free)
        hp-=15*sum(self.day<d<60 for d in self.opt)
        keep=W.clamp((hp-remaining*16-65)/28,0,1)
        may_rest=W.clamp((hp+46-(remaining-1)*16-65)/28,0,1)-.58 if remaining else 0
        return max(keep,may_rest)
    def recovery(self,friend):
        parts=self.apply_final(super().recovery(friend))
        if friend and self.f and self.f['used']==4 and 'pt'in parts:
            parts['hint_value']=parts.pop('pt')*.45
            if 'close' in parts:
                v=self.o['friend_rules']['outings'][4]['normal']
                gain=[int(v.get(k,0)*self.f['stat_scale'])for k in ('speed','stamina','power','guts','wisdom')]
                parts['close']=self.closing(gain,0,sum(x<100 for row in self.levels for x in row))
        if self.w.hp and 52<=self.day<60:
            parts['summer']=self.w.hp*(self.ready(min(self.h+46,self.m))-self.ready(self.h))
        return parts

def parent(o,arm,detail=False,base=BASE_PARENT):
    if arm=='W1P' or o['turn']<base.protect:return base.decide(o,detail)
    W.validate(o)
    if o['mask'][52] or o['mask'][53] or set(o['goals'])!=set(o['fixed'])|set(o['elective']) or set(o['fixed'])&set(o['elective']):
        raise ValueError('free days only')
    obs=dict(o,unique=o['unique']+promises(o))
    return Breed(obs,BREED[arm],base).decide(detail)
