# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
from .decisions import W, W1
from . import refine as F, decisions as D
class Spare(F.Targeted):
    def evaluate_train(self,z):
        q=D.Race.evaluate_train(self,z)
        # Credit a real primary gain only. Keep enough stock to target each deficient color.
        if not 36<=self.day<=39 or not self.heat[1] or z['cost']!=1 or z['links']<4 or self.supply<2:return q
        plain=self.o['options'].get(z['slot'])
        if not plain or plain['links']>=z['links'] or z['fail']>plain['fail']:return q
        if sum(h>0 for h in self.holes)>=self.supply:return q
        if sum(z['gain'])-sum(plain['gain'])+.55*(z['pt']-plain['pt'])<22:return q
        if z['gain'][z['slot']]<plain['gain'][z['slot']]+12:return q
        if sum(self.missing[plain['color']]) and z['color']!=plain['color']:return q
        q['reserve']*=.60
        return q

def decide(o,candidate,limit,detail=False):
    if o['turn']<32:return W.decide(o,W1,detail)
    if candidate in ('HP','W1','Camp'):return D.race(o,candidate,limit,detail)
    if candidate not in ('redOnly','spare'):raise ValueError(candidate)
    W.validate(o)
    if o['turn']==34 or (candidate=='spare' and 36<=o['turn']<=39 and o['consults']>=2 and o['heat'][1]):
        new=Spare(o,D.RACE['HP'],limit).decide(detail)
        if o['turn']==34:return new
        old=D.race(o,'HP',limit,detail)
        if old['pick']<50 and new['pick']<50 and old['pick']%5==new['pick']%5:return new
        return old
    return D.race(o,'HP',limit,detail)

