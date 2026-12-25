# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Research-only, W1 54-action menu. Reuse all current previews, never assume the draw after this one."""
from dataclasses import dataclass
from . import _w1 as W

@dataclass(frozen=True)
class Heat:
    common:bool=True
    tail:bool=True
    red:float=0.
    summer:float=0.
    conserve:float=0.
    blue:float=1.

ARMS={'W1':None,'common':Heat(tail=False),'tail':Heat(),
      'red':Heat(red=12.),'camp':Heat(summer=14.),
      'save':Heat(summer=14.,conserve=15.),'blue_cut':Heat(blue=.55)}

class Year3(W.Turn):
    def __init__(self,o,c,h):
        self.exp=h
        super().__init__(o,c)

    def heat_value(self,contributions,training):
        if self.day<48:return super().heat_value(contributions,training)
        # Allocate the all-color threshold once and independently of existing heat.
        h=self.exp
        total=sum(self.o['colors'])
        cross=total<1200<=total+sum(sum(inc) for color,inc in contributions)
        v=29*self.c.pt if (h.common and self.day>=72 and cross) else 0.
        future=self.n-1
        if not future:return v*self.c.heat
        rates=[19+19*self.intensity,10+37*self.intensity,12-5*self.intensity]
        for color,inc in contributions:
            delta=sum(inc)
            base=self.o['colors'][color];end=base+delta
            busy=max(0,self.heat[color]-training)
            slots=max(0,future-busy)
            if not slots:continue
            unit=rates[color]
            now=min(slots,2*(end//50-base//50))
            prog=.40*((end%50)-(base%50))/25*min(1,slots/2)
            if h.tail and future==1:
                # Only a real new crossing can help the one remaining lesson. No fractional carry.
                prog=0.
            bonus=unit*(now*.60+prog)
            if self.c.ignition and now and color!=2:
                mult=1.25 if color==1 else .43
                if color==1 and self.nextday in (60,61,62,63):mult+=.25
                bonus+=self.c.ignition*unit*now*mult/(1+.5*busy)
            if color==1 and now:
                offsets=self.free[1+busy:1+busy+now]
                # A proxy for potential consumptions rather than knowledge of future training.
                camp=sum(60<=t<=63 for t in offsets)
                bonus+=h.red*now+h.summer*camp
            if color==0 and base>=350:bonus*=h.blue
            v+=bonus
        return v*self.c.heat

    def recovery(self,friend):
        v=super().recovery(friend)
        # Red storage is useful only if it buys a later camp charge. Test on depleted HP only.
        if (self.exp.conserve and 48<=self.day<60 and self.heat[1]>0 and self.h<60
            and self.n>self.heat[1] and 60<=self.free[self.heat[1]]<=63):
            v['store_for_camp']=self.exp.conserve*min(1,(60-self.h)/20)
        return v

def decide(o,c,arm,detail=False):
    if arm=='W1' or o['turn']<48:return W.decide(o,c,detail)
    W.validate(o)
    return Year3(o,c,ARMS[arm]).decide(detail)
