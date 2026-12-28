# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""HP before the senior camp. Differentiate extra dates from explicit lost camp lessons."""
import math
from dataclasses import dataclass,replace
from . import _w1 as W
from .color import Year3,ARMS,decide as colour

@dataclass(frozen=True)
class Plan:
    extend:bool=False
    price:float=0.
    stage:str='W1'
    flex:bool=True
    fixed_need:float=0.

PLANS={
    'W1':Plan(),
    'long':Plan(True),
    'budget':Plan(price=64.),
    'heavy':Plan(price=104.),
    'deadline':Plan(price=85.,flex=False),
    'combined':Plan(price=64.,stage='camp'),
    'camp':Plan(stage='camp')
}
def limit_floor(limit):
    return 50.4-(-1.25+math.sqrt(1.25**2+.1*limit))/.05
def cl(x):
    return max(0,min(1,x))

class Entry:
    def __init__(self,obs,c,mode,limit):
        self.plan=mode;self.limit=limit
        self.days_before=[d for d in range(obs['turn']+1,60) if d not in obs['goals']]
        self.summer=[d for d in range(60,64)if d not in obs['goals']]
        if mode.extend:c=replace(c,lookahead=6)
        self.hurdle=mode.fixed_need or limit_floor(min(12,limit))+17*max(0,len(self.summer)-1)
        if mode.stage=='W1':super().__init__(obs,c)
        else:super().__init__(obs,c,ARMS[mode.stage])

    def entry_value(self,hp):
        if not self.plan.price or not self.summer:return 0.
        left=len(self.days_before)
        if left and not self.plan.flex:return 0.
        # Estimate the chance of completing a full block; treat random recovery as upside.
        # This is a smooth value function and not a fitted probability.
        meet=15 if self.left==0 else 0
        def endpoint(h):
            h=min(self.m,h+meet)
            return .72*cl((h-self.hurdle+23)/25)+.28*cl((h-self.hurdle+6)/15)
        # Take the better of training through or buying a recovery day before departure.
        # Lay the recovery as late as possible, avoiding fictitious overflow credit.
        # Limit additional value of a future recovery to avoid counting the W1 energy price twice.
        keep=endpoint(hp-15*left)
        if not left:return keep
        pre=hp-15*(left-1)
        post=sum(p*endpoint(pre+d)for d,p in ((30,.18),(50,.57),(70,.25)))
        late=max(0.,post-.49)
        return max(keep,late)*.91**left

    def hp_value(self,h):
        return super().hp_value(h)+self.plan.price*self.entry_value(h)

class Basic(Entry,W.Turn):pass
class Plus(Entry,Year3):pass

def choose(o,c,arm,limit,detail=False):
    p=PLANS[arm]
    if not (53<=o['turn']<60) or not (p.extend or p.price):
        return colour(o,c,p.stage,detail)
    W.validate(o)
    t=(Basic if p.stage=='W1' else Plus)(o,c,p,limit)
    ans=t.decide(detail)
    if detail:
        ans.update(through_camp=t.summer,other_days=t.days_before,soft_goal=t.hurdle,priced_window=t.timing)
    return ans
