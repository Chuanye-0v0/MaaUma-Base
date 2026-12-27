# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""W1-Parent. Deterministic valuation over the current visible menu. No neural features, paths or RNG."""
import math,itertools
from dataclasses import dataclass
from . import _w1 as W
from ._w1 import clamp,internal,display,MEETS
C=('blue','red','yellow')
@dataclass(frozen=True)
class Planner:
    preferred:tuple=('blue',)
    mode:str='dual'
    focus:float=3.6
    finish:float=95.
    grade:float=1.
    third:float=.24
    urgency:float=1.
    hue_start:float=.42
    shortage:float=1.
    rescue:float=1.
    trip:float=.55
    reserve:float=2.25
    sweep:float=2.
    flexible:float=.42
    pace:float=1.
    energy:float=1.
    equipment:float=1.6
    pt:float=.72
    heat:float=.95
    amount:float=1.
    risk:float=1.1
    bond:float=1.1
    trip_cut:float=14.
    keep:float=.7
    stages:float=0.
    guard:float=0.
    timing:float=0.
    drift:float=0.
    boost:float=0.
    balance:float=0.
    endgame:float=0.
    focus_late:float=0.
    rhythm:float=0.
    loyalty:float=1.
    anchor:float=0.
    harvest:float=0.
    rating_gate:float=0.
    protect:int=0
    use_general:bool=False
    frontier:float=0.
    release:float=0.
    def __post_init__(self):
        if self.mode not in ('dual','triple','adaptive','all15'):raise ValueError('mode')
        pr=tuple(self.preferred)
        if len(set(pr))!=len(pr) or len(pr)>2 or any(c not in C for c in pr):raise ValueError('preferred')
        object.__setattr__(self,'preferred',pr)
        for k,v in vars(self).items():
            if k=='protect':
                if type(v)!=int or v not in (0,12,18,24,30,36,42,48):raise ValueError(k)
                continue
            if k=='use_general':
                if type(v)!=bool:raise ValueError(k)
                continue
            if k not in ('preferred','mode')and (type(v)not in (float,int)or not math.isfinite(v) or not 0<=v<=(800 if k in ('finish','trip_cut')else 10)):raise ValueError(k)
        if self.flexible>1 or self.third>1 or self.hue_start>1:raise ValueError('fractions')
    def decide(self,obs,detail=False):
        W.validate(obs)
        if obs['mask'][52] or obs['mask'][53]:raise ValueError('parent host must bind all race dates')
        if set(obs['goals'])!=set(obs['fixed'])|set(obs['elective']):raise ValueError('schedule')
        if obs['turn']<self.protect:
            return W.decide(obs,ACE_START,detail)
        return ParentTurn(obs,self).decide(detail)
ACE_START=W.Config(pt=.67,goal_credit=.54,pace=1.58,floor_urgency=1.65,sweep=2.65,equipment=.9,reserve=2.48,
   heat=.88,energy=.83,force_pace=1.03,storage=1.05,ignition=.22,extra_floor=.65,horizon=.75,allow_race=False)
class ParentTurn(W.Turn):
    def __init__(self,obs,p):
        self.p=p
        self.opt=set(obs['elective']);self.fixed=set(obs['fixed'])
        self.pinned=[C.index(x)for x in p.preferred]
        conf=W.Config(pt=p.pt,sweep=p.sweep,reserve=p.reserve,heat=p.heat,energy=p.energy,bond=p.bond,
            equipment=p.equipment,risk=p.risk,horizon=.72,extra_floor=1.,storage=.96,allow_race=False,lookahead=5,ignition=.21,
            flex=.36,pace=.85,consult_dp=.22)
        super().__init__(obs,conf)
        self.progress=1-self.n/50
        self.pace_est=self.rating_estimate()
        self.pt_grade=clamp((29700-self.pace_est)/2200,.12,1.)
        self.triple=False
        self.pair=self.select_pair()
        self.hue_values=self.hues()
        self.expected_other=[self.future_yield(i)for i in range(5)] if self.p.drift else None
        self.base=W.Turn(obs,ACE_START)if self.p.anchor else None
    def future_yield(self,i):
        """Estimate available stat gains excluding the current decision and passive receipts."""
        return sum((.5 if d<20 else 1.0 if d<48 else 1.5)for d in self.free[1:])*(20.,12.,16.,12.,15.)[i]*(.83+.17*min(2,self.counts[i]))
    def passive(self):
        # Replace fixed-event earnings of elective dates with their smaller scheduled reward.
        gain=super().passive()
        t=self.day
        n=sum(d>t for d in self.opt)
        rb=1+self.o['race_bonus']/100
        delta=n*(1+int(2*rb)-int(3*rb))
        if self.mi<5:
            delta-=5
        return [v+delta for v in gain]
    def energy_curve(self):
        # Race-heavy calendar: a scheduled start takes 15, current physical model treats career goals separately.
        curve=super().energy_curve()
        out=[]
        for (th,rate),day in zip(curve,self.free[1:]):
            runs=sum(self.day<d<day for d in self.opt)
            out.append((min(self.m+6,th+15*runs),rate))
        return out
    def rating_estimate(self):
        # Estimate usable grade *now*, before scoring the next action. Nominal learned skill value is a proxy.
        t=self.day
        future=self.free[1:]
        amt=sum((.43 if d<12 else .66 if d<24 else .88 if d<36 else 1.14 if d<48 else 1.36 if d<60 else 1.6)for d in future)
        stat=0.
        for i,x in enumerate(self.stats):
            slope=(20.,12.,16.,12.,15.)[i]*(.83+.17*min(2,self.counts[i]))
            z=min(self.o['caps'][i],display(internal(x)+self.bonus[i]+slope*amt))
            stat+=rating(z)
        points=self.o['skill_pt']+amt*40+40*sum(d>t for d in self.opt)+45*sum(t<d<=71 for d in self.fixed)
        points+=sum(v for d,v in zip([73,75,77],[40,60,80]) if t<d)+sum(v for d,v in zip(MEETS,[40,50,60,70,80])if t<=d)
        points+=200
        return stat+2.3*points+self.o['unique']+170*sum(t<=v for v in (49,53,70))
    def stat_value(self,gain):
        if self.p.use_general:
            return super().stat_value(gain)
        # Split the projected marginal by real thresholds, leaving room for unavoidable end gains.
        n=self.n;total=0
        for j,d in enumerate(gain):
            if not d:continue
            a=self.stats[j];b=min(a+d,self.o['caps'][j])
            start=display(internal(a)+self.bonus[j]);end=display(internal(b)+self.bonus[j])
            need=max(0.,600-start);use=min(need,end-start)
            to1100=max(0.,min(end,1100)-min(start,1100))
            rate=(rating(end)-rating(start))/5.25
            # A permanent premium for protecting 600, bonus for crossing a reachable 1100.
            total+=self.p.amount*(.47*d+self.p.grade*(.40+.27*self.pt_grade)*rate)
            total+=use*self.p.shortage*(.52+min(12.,42/n))*(1.22 if self.counts[j]==0 else 1.)
            total+=to1100*self.p.pace*(.085+min(.48,3/n))*clamp(1.55-(1100-start)/max(75,21*n),.25,1.)
            if start<600<=end:total+=self.p.shortage*min(390,650/n)
            if start<1100<=end:total+=self.p.pace*min(80,200/n)
            if self.p.drift:
                cap=self.o['caps'][j]
                pre=min(cap,display(internal(a)+self.bonus[j]+self.expected_other[j]))
                post=min(cap,display(internal(b)+self.bonus[j]+self.expected_other[j]))
                total+=self.p.drift*((rating(post)-rating(pre))/5.25-rate)*.55
        return total
    def select_pair(self):
        col=self.o['colors']
        n=self.n
        # Slot saturation and the number of remaining races bound initiative; never rely on a future layout.
        future=sum(24+(6 if d-1 in self.goals else 0) for d in self.free)
        total_gap=sum(max(0,400-v)for v in col)
        if (self.p.mode=='triple' and total_gap<=future*1.17) or (self.p.mode=='adaptive' and n<self.p.trip_cut and total_gap<=future*.95):
            self.triple=True
        def rank(c):
            priority=self.p.loyalty*((65 if self.pinned.index(c)==0 else 50)if c in self.pinned else 0)
            if col[c]>=400:return 10000+priority
            if 400-col[c]>max(55,46*n):priority*=.18
            return col[c]+priority-6*sum(v>=96 for v in self.levels[c])
        return sorted(range(3),key=rank,reverse=True)[:2]
    def hues(self):
        n=self.n
        day=self.day
        stage=clamp(self.p.hue_start+(1-self.p.hue_start)*(day-12)/37.,.08,1.)
        stage*=1+self.p.stages*(-.45 if day<22 else -.24 if day<35 else .12 if day<58 else .54 if day<72 else .88)
        colors=self.o['colors'];attained=sum(z>=400 for z in colors)
        # Required average yield of the remaining free lessons for the two chosen colors.
        avg=sum(max(0,400-colors[c]) for c in self.pair)/max(1,n)
        pace=clamp((avg-10)/13,.1,1.)
        ans=[]
        for c,lv in enumerate(colors):
            a=1. if c in self.pair else self.p.third
            if self.triple or attained>=2:a=max(a,self.p.trip if self.p.mode!='triple'else .99)
            if c in self.pinned:a*=1.19 if self.pinned[0]==c else 1.12
            if c not in self.pair and lv>=255 and not self.triple and attained<2:a*=.35
            if 400-lv>max(55,n*48):a*=.25
            # Account for the harder unfilled color when both are plausible.
            if c in self.pair and attained==0:
                other=next(k for k in self.pair if k!=c)
                a*=clamp(1+(colors[other]-lv)*.0025,.80,1.25)
            # Late prices depend on actual remaining decisions. Never use a future color draw.
            ratio=1.
            if self.p.release:
                slack=(n-1)*26-sum(max(0,400-colors[z])for z in self.pair)
                ratio=1+self.p.release*clamp((48-slack)/170,-.67,.50)
            ans.append(self.p.focus*stage*a*(.73+.40*pace)*max(.12,ratio))
        return ans
    def meet_value(self,contributions):
        # Preserve early tournament throughput; the last tournament can yield to the second color.
        if not self.meet:return 0.
        raw=super().meet_value(contributions)
        if self.p.guard:
            # Do not throw away an attainable sweep when the last gap is cheap. Once lost,
            # weight the remaining gates by their actual tournament and HP impact.
            intact=min(self.o['uaf_wins'],default=15)>=15
            end=min(1.,1.8/self.days)
            count=sum(1 for c,arr in contributions for i,v in enumerate(arr)if 0<self.missing[c][i]<=v)
            raw*=1+self.p.guard*end*(.58 if intact else -.13)
            if count==self.left and self.left>0 and intact:raw+=self.p.guard*85*end
        if self.p.frontier:
            # An earlier miss removes the five-sweep premium. A single cheap missing item can still be worth filling.
            intact=min(self.o['uaf_wins'],default=15)>=15
            sweep_pressure=1. if intact else .43
            if self.left>3:sweep_pressure=max(sweep_pressure,.86)
            raw*=1+self.p.frontier*(sweep_pressure-.46)
        if self.p.mode=='all15':return raw*1.35
        if self.mi<2:return raw
        closed=sum(1 for c,arr in contributions for i,v in enumerate(arr)if 0<self.missing[c][i]<=v)
        preserved=self.left<=3 or self.left-closed<=3
        scale=(1.,1.,.94,.78,.46)[self.mi]
        if self.left<=3 and self.mi>=3:
            scale*=self.p.keep
            if min(self.o['uaf_wins'],default=15)<15:scale*=.68
        if self.left>3 and self.days<=3 and preserved:return max(1.,scale)*raw
        return raw*max(.08,scale)
    def consult_price(self,cost):
        if not cost:return 0.
        price=super().consult_price(cost)
        if not math.isfinite(price):return price
        # When the next useful action is after a race, hold a point for the higher-yield menu.
        boosted=sum(d-1 in self.goals for d in self.free[1:self.window])
        later=1+.20*min(1,boosted/max(1,self.supply))
        now=.73 if self.o['last_nontrain']else 1.04
        if self.window<=self.supply:later=min(later,1.)
        if self.p.timing:
            now*=1+self.p.timing*(-.25 if self.o['last_nontrain'] and self.window<=self.supply+2 else .13 if boosted>=self.supply else 0.)
        if self.p.rhythm:
            # Non-productive calls are particularly costly before known post-race opportunities.
            now*=1+self.p.rhythm*(.20 if boosted and not self.o['last_nontrain'] else -.17 if self.o['last_nontrain']else 0.)
        return price*later*now
    def color_value(self,contributions):
        val=0.;n=self.n
        next_lv=self.o['colors'][:]
        for c,arr in contributions:
            raw=sum(arr);lv=self.o['colors'][c];gap=max(0,400-lv)
            next_lv[c]+=raw
            if not raw or not gap:continue
            use=min(raw,gap)
            crossed=raw>=gap
            # Travel value approaches zero if the color is no longer attainable.
            near=clamp((lv-280)/120,0,1.)
            val+=use*self.hue_values[c]*(1+.55*near)
            if crossed:
                pref=1+(.28 if c in self.pinned else 0)
                val+=self.p.finish*pref*(1+min(2.,4./n))
            if n<=4 and not crossed and gap<=52*n:
                after=gap-use
                left=n-1
                if left and after<=left*37 and gap>left*37:val+=self.p.rescue*42
                if left and after<=left*49 and gap>left*49:val+=self.p.rescue*30
        if self.p.balance and n>1:
            before=self.o['colors']
            after=before[:]
            for c,arr in contributions:after[c]+=sum(arr)
            def spread(l):
                # A marginal push for the *second* partially saturated color.
                reachable=[min(400,l[c]) for c in self.pair]
                third=next(i for i in range(3) if i not in self.pair)
                return min(reachable)*.75-max(0,l[third]-265)*.33
            val+=self.p.balance*(spread(after)-spread(before))*min(1,self.day/35)
        if self.p.focus_late:
            # Price the residual requirement after today's action, accounting for near-cap waste.
            def distance(vs):
                r=sorted([max(0,400-y)for y in vs])
                need=r[0]+r[1]
                if self.pinned:
                    locked=max(0,400-vs[self.pinned[0]])
                    if locked<=max(55,n*46):need=max(need,locked+min(max(0,400-vs[i]) for i in range(3)if i!=self.pinned[0]))
                return need
            before=distance(self.o['colors']);after=distance(next_lv)
            if before>0:
                # A step closing the last two missing points is more useful than 20 wasted points.
                val+=self.p.focus_late*min(1,9/n)*(1.25*(before-after)+
                  (120 if not after else 34 if after<=27*(n-1)<before else 0))
        return val
    def closing(self,gain,pt,extra_levels):
        """Approximate grade threshold after remaining automatic rewards, not a hidden rollout."""
        if not self.p.endgame or self.n>5:return 0.
        room=self.n-1
        adds=[self.bonus[i] for i in range(5)]
        pred=[min(self.o['caps'][i],display(internal(v+dv)+adds[i]))for i,(v,dv) in enumerate(zip(self.stats,gain))]
        # For t=76, URA + finale + friendship are all public checkpoints.
        past=min(self.o['uaf_wins'],default=0)
        earned=self.o['skill_pt']+pt
        if self.day>=72:
            earned+=sum(v for d,v in zip((73,75,77),(40,60,80))if d>self.day)
            earned+=180 if past==15 else 130 if past>=12 else 70
            earned+=(60 if sum(self.o['colors'])+extra_levels>=1200 else 20)+30
            if self.f and self.f['stage']>=2:
                earned+=int((45 if self.f['used']>=5 else 35)*self.f['stat_scale'])
            score=sum(rating(v) for v in pred)+self.o['unique']+2.3*earned+room*635
        else:
            score=self.pace_est+sum(gain)*5+pt*2.3
        edge=clamp((score-28800+70+145*room)/(140+290*room),0.,1.)
        items=sum(v>=1100 for v in pred)
        return self.p.endgame*((170*edge+14*items+32*int(items>=3)-360*int(min(pred)<600))/(room+1))
    def evaluate_train(self,z):
        q=super().evaluate_train(z)
        credit=self.color_value([(z['color'],z['disc'])])
        q['color400']=(1-z['fail']*.01)*credit
        if self.p.endgame and self.n<=5:
            q['close']=self.closing(z['gain'],z['pt'],z['net'])*(1-z['fail']*.01)
        # Higher-value full links when a boost is already priced into the current preview.
        q['pt']+=self.p.grade*(self.pt_grade-.5)*.16*z['pt']*(1-z['fail']*.01)
        if self.p.boost:
            # The incremental *rating* becomes particularly valuable near the UE cutoff.
            room=clamp((30000-self.pace_est)/1400,.10,1.)
            projected=sum(rating(display(internal(min(self.o['caps'][i],x+g))+self.bonus[i]))-rating(display(internal(x)+self.bonus[i]))for i,(x,g)in enumerate(zip(self.stats,z['gain'])))+2.3*z['pt']
            q['ue']=self.p.boost*room*(projected/14.)*(1-z['fail']*.01)
        if self.p.anchor:
            base=self.base.evaluate_train(z)
            m=clamp(self.p.anchor,0,1)
            q={tag:q.get(tag,0)*(1-m)+base.get(tag,0)*m for tag in sorted(set(q)|set(base))if tag not in ('color400','close')}|{tag:q[tag]for tag in ('color400','close')if tag in q}
        if self.p.harvest and self.day<72:
            # Price useful growth in the two colors on post-race menus, without re-adding the +3 levels.
            leading=z['color'] in self.pair and self.o['colors'][z['color']]<400
            caploss=max(0,5-z['links'])
            q['boost_window']=self.p.harvest*(1.6 if self.o['last_nontrain'] else .18)*(z['net']-3*caploss) if leading else 0.
        self.apply_rating(q)
        return q
    def apply_rating(self,q):
        if self.p.rating_gate and 'color400' in q:
            # Back off a pure color upgrade when still short of a valuable rating, except at a confirmed crossing.
            f=clamp((self.pace_est-28400)/1700,-.7,.5)
            if self.n>3:q['color400']*=clamp(1+self.p.rating_gate*f,.32,1.55)
    def recovery(self,friend):
        q=super().recovery(friend)
        if friend and self.f and self.f['stage']>=2 and self.f['used']<5:
            q['color400']=self.color_value([(c,[int(v<100)for v in row])for c,row in enumerate(self.levels)])
        # Between races the next +3 was already supplied by the schedule.
        if self.nextday>self.day+1:q['setup']=min(q.get('setup',0),4.)
        if self.p.endgame and self.n<=5:
            bonus=[0]*5;gain=0;points=0
            if friend and self.f and self.f['stage']>=2 and self.f['used']<5:
                slot=self.f['used'];z=self.o['friend_rules']['outings'][slot]
                if slot==4:z=z['normal']
                bonus=[int(z.get(k,0)*self.f['stat_scale'])for k in ('speed','stamina','power','guts','wisdom')]
                points=z.get('equivalent_pt',0)
                gain=sum(v<100 for row in self.levels for v in row)
            q['close']=self.closing(bonus,points,gain)
        if self.p.anchor:
            base=self.base.recovery(friend)
            m=clamp(self.p.anchor,0,1)
            q={tag:q.get(tag,0)*(1-m)+base.get(tag,0)*m for tag in sorted(set(q)|set(base))if tag not in ('color400','close')}|{tag:q[tag]for tag in ('color400','close')if tag in q}
        self.apply_rating(q)
        return q
    def decide(self,detail=False):
        m=super().decide(detail)
        if detail:m.update(primary=[C[i]for i in self.pair],triple=self.triple,projected_rating=round(self.pace_est),color_prices=[round(v,2)for v in self.hue_values])
        return m

# Compact piecewise interpolation of the pinned simulator's single-stat rating curve, not a learned scorer.
RATING=[0,13,25,45,66,91,116,148,181,221,261,306,352,404,457,517,577,642,707,777,847,920,993,1068,1143,1220,1298,1380,1463,1548,1633,1721,1808,1906,2004,2106,2209,2314,2419,2526,2635,2765,2895,3033,3171,3336,3501,3671,3841,4041,4249,4464,4688,4920,5160,5409,5665,5930,6203,6484,6773,7071,7377,7691,8013,8343,8681,9028,9383,9746,10117,10496,10884,11280,11684,12096,12516]
def rating(v):
    j=min(len(RATING)-2,max(0,int(v//25)))
    return RATING[j]+(RATING[j+1]-RATING[j])*min(1,max(0,v/25-j))
