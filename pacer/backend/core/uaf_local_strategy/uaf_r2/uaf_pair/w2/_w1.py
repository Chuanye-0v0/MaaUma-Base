# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Pure UAF W1. The input is a current menu and public calendar, never a prediction, seed or hidden engine.
Numbers in Config are hypotheses in score units, not measured client rates.
"""
from dataclasses import dataclass,asdict,replace
import math

@dataclass(frozen=True)
class Config:
    pt:float=.53
    above1200:float=.55
    goal_credit:float=.54
    surplus:float=.13
    pace:float=1.4
    floor_urgency:float=1.35
    sweep:float=1.
    equipment:float=.90
    bond:float=1.
    reserve:float=1.
    heat:float=1.
    red_delay:float=1.
    energy:float=1.
    ryo:float=1.
    race:float=1.
    risk:float=1.
    force_pace:float=1.
    stamina_pace:float=1.
    speed_pace:float=1.
    wisdom_pace:float=1.
    lookahead:int=4
    allow_race:bool=True
    ryo_proc:float=.40
    flex:float=0.
    storage:float=0.
    race_pressure:float=0.
    ignition:float=0.
    extra_floor:float=0.
    horizon:float=0.
    consult_dp:float=0.
    trajectory:float=0.
    exceptional:float=0.
    def __post_init__(self):
        for key,v in asdict(self).items():
            if key=='allow_race':
                if type(v)!=bool:raise ValueError(key)
            elif not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) or v<0 or v>6:raise ValueError(key)
        if self.ryo_proc>1 or not isinstance(self.lookahead,int)or not 1<=self.lookahead<=6:raise ValueError('probability or horizon')

def clamp(x,a,b):return max(a,min(x,b))
def internal(x):return x+max(0,x-1200)
def display(x):return x-.5*max(0,x-1200)
def net_hp(h,d,m):return min(m,max(0,h+d))

def validate(o):
    if len(o['mask'])!=54 or not any(o['mask'][:53]):raise ValueError('mask')
    for field in ['stats','weights','target','floor','caps']:
        x=o[field]
        if len(x)!=5 or not all(type(v)in (float,int)and math.isfinite(v) and v>=0 for v in x):raise ValueError(field)
    if not sum(o['weights']) or any(l>h for l,h in zip(o['floor'],o['target'])):raise ValueError('goals')
    if o['turn']in o['goals'] or not 0<=o['turn']<78:raise ValueError('not a decision day')
    if not 0<=o['vital']<=o['max_vital'] or len(o['levels'])!=3 or any(len(a)!=5 for a in o['levels']):raise ValueError('state')
    if o['colors']!=list(map(sum,o['levels'])):raise ValueError('levels')
    if not 0<=o['consults']<=3:raise ValueError('consults')
    for i,z in o['options'].items():
        if not 0<=i<50 or z['i']!=i or i%5!=z['slot']or not o['mask'][i]:raise ValueError('bad action')
        if z['cost']!=int(i>=5)+int(i>=35)or z['cost']>o['consults']:raise ValueError('overspent')
        if len(z['gain'])!=5 or len(z['disc'])!=5 or sum(z['disc'])!=z['net']:raise ValueError('preview length')
        if z['color'] not in (0,1,2)or any(x<0 or x+v>100 for x,v in zip(z['disc'],o['levels'][z['color']])):raise ValueError('uncapped levels')
        if not all(math.isfinite(x)for x in z['gain']+z['disc']+[z['pt'],z['hp'],z['fail']])or not 0<=z['fail']<=100:raise ValueError('nonfinite')
        if z['hp']>0:raise ValueError('UAF training cannot directly recover HP')

MEETS=(23,35,47,59,71)
RESETS=(11,23,35,47,59,71,77)
class Turn:
    """All offers are evaluated relative to one state. Forecasts use the calendar; never next draws."""
    def __init__(self,o,c):
        self.o=o;self.c=c
        self.day=t=o['turn'];self.f=o['friend'];self.h=o['vital'];self.m=o['max_vital']
        self.stats=o['stats'];self.levels=o['levels'];self.heat=o['heat']
        self.cards=o['people'];self.goals=set(o['goals'])
        self.free=[d for d in range(t,78)if d not in self.goals]
        self.n=n=len(self.free)
        self.nextday=self.free[1] if n>1 else 78
        self.window=sum(d<=next(r for r in RESETS if r>=t) for d in self.free)
        self.mi=sum(t>day for day in MEETS)
        self.meet=MEETS[self.mi]if self.mi<5 else None
        self.days=sum(d<=self.meet for d in self.free) if self.meet else 0
        self.req=10*(self.mi+1) if self.meet else 0
        self.missing=[[max(0,self.req-v)for v in row]for row in self.levels]
        self.holes=[sum(d>0 for d in row) for row in self.missing]
        self.left=sum(self.holes)
        self.counts=[sum(p['kind']=='support'and p['typ']==i for p in self.cards)for i in range(5)]
        self.m_weights=[a*5/sum(o['weights'])for a in o['weights']]
        self.mood_price=17+min(17,n*2) if n>=4 else 2*n
        self.supply=o['consults']
        self.bonus=self.passive()
        self.defs=[max(0,internal(goal)-internal(x)-a)for goal,x,a in zip(o['floor'],self.stats,self.bonus)]
        self.targ=[max(0,internal(goal)-internal(x)-a)for goal,x,a in zip(o['target'],self.stats,self.bonus)]
        # Expected available training productivity. Attributes with no matching SSR still get linked gains.
        self.intensity=clamp((t-4)/52,0,1)
        rates=[.73+.25*min(2,k) for k in self.counts]
        self.load=[d/max(1,n*r)for d,r in zip(self.defs,rates)]
        avg=sum(self.load)/5
        self.pressure=clamp((sum(self.defs)/max(1,n)-68)/45.,-1,1)
        factors=[c.speed_pace,c.stamina_pace,c.force_pace,1.,c.wisdom_pace]
        self.priority=[]
        for j in range(5):
            scarcity=clamp((self.load[j]-avg)/(max(12,avg)*2.1),-.48,.85)
            # User preferences influence price but a missing major goal has independent value.
            p=.72+.28*self.m_weights[j]
            self.priority.append(factors[j]*max(.26,p+c.pace*scarcity))
        self.timing=self.energy_curve()
        self.hpbase=self.hp_value(self.h)
        self.contact=[self.contact_value(i) for i in range(5)]
        self.future_stock=self.stock_values() if c.consult_dp else None
        self.res=[self.consult_price(q)for q in range(3)]
    def passive(self):
        """Residual common rewards. Convert to internal units before comparing against the five floors."""
        t=self.day; winners=self.o['uaf_wins']
        minwin=min(winners,default=15)
        rb=1+self.o['race_bonus']/100
        ura=sum(d>t for d in (73,75,77))
        future_meets=sum(v for i,v in enumerate([5,10,15,20,25])if MEETS[i]>=t)
        finish=55 if minwin==15 else 30 if minwin>=12 else 20
        if len(winners)<5 and finish==55:finish=34
        shared=future_meets+ura*int(10*rb)+finish+5
        shared+=sum(t<d<72 for d in self.goals)*int(3*rb)
        shared+=max(0,72-t)*.99+3
        fr=self.f;extra=0.
        if fr and fr['stage']>=2:
            extra=int((30 if fr['used']>=5 else 25)*fr['stat_scale'])
        if self.day>=72:shared-=ura*.45
        return [shared+(extra if j in (0,4)else 0)for j in range(5)]
    def energy_curve(self):
        """Opportunity to train at low risk over the next visible free dates, after public recovery events."""
        if self.n<=1:return []
        steps=[];t=self.day
        for j,day in enumerate(self.free[1:self.c.lookahead+1]):
            rec=0.
            for k in MEETS:
                if t<=k<day:
                    rec+=15*(1 if self.left==0 and k==self.meet else .72)
            if t<=23<day:rec+=19+(15 if self.f and self.f['stage']>=2 else 0)
            if t<=47<day:rec+=28
            if t<=48<day:rec+=14
            need=51+15*j-rec
            steps.append((need,(.78**j)*(1.13 if day in (36,37,38,39,60,61,62,63,72,74,76)else 1)))
        return steps
    def hp_value(self,h):
        if not self.timing:return 0.
        # Smooth loss of future safe lessons. A capped recovery has no credit beyond its usable portion.
        cost=sum(w*(max(0,a+7-h)-.72*max(0,a-31-h))for a,w in self.timing)
        return -self.c.energy*(.54+.36*self.intensity)*cost
    def contact_value(self,slot):
        val=0.
        for p in self.cards:
            if p['at']!=slot or p['kind']!='support':continue
            b=p['bond']
            if b<80:
                reach=7+5*int(p['hint'])
                val+=(13+6*min(1,self.day/23)+5*(self.counts[p['typ']]==1))*min(1,self.n/15)*min(1,(80-b)/6)
                if b+reach>=80:val+=12*min(1,self.n/15)
            if p['hint']:val+=3.8 if self.heat[2]==0 else 7
        return self.c.bond*val
    def stock_values(self):
        """Finite-horizon inventory DP: after a menu is revealed, spend zero, one, or two tokens.
        Future menu types are explicit priors. Never query the game's random generator or next state.
        No carry after refill, even when the day immediately before it is a fixed race.
        """
        left=self.free[1:self.window];days=left[:self.c.lookahead]
        excess=max(0,len(left)-len(days))
        rate=15+16*self.intensity
        # A small residual option value for unmodelled dates in this window.
        values=[rate*sum(min(1.,excess/(2.5*j))for j in range(1,n+1)) for n in range(4)]
        for j in reversed(range(len(days))):
            d=days[j]
            red=int(self.heat[1]>1+j)
            boosted=int(d-1 in self.goals)
            urgency=0. if self.meet is None else min(1.,self.left/max(1,self.window-j-1))
            end=int(d==left[-1])
            strong=.20+.08*red+.06*self.intensity+.02*boosted
            good=.41+.08*boosted
            scale=rate*(1+.22*red+.12*boosted)
            # Values represent improvement over the best unconverted action, never its full score.
            offers=[(1-strong-good,.10*scale,.12*scale),(good,.77*scale,1.05*scale),(strong,1.60*scale,2.37*scale)]
            new=[0.]
            for n in range(1,4):
                v=0.
                for prob,one,two in offers:
                    credit=urgency*(5+6*end)
                    best=max(.945*values[n],one+credit+.945*values[n-1])
                    if n>=2:best=max(best,two+credit+.945*values[n-2])
                    v+=prob*best
                new.append(v)
            values=new
        return values
    def consult_price(self,cost):
        """Charge for *each* use from original stock. Expiring points and scarce last points differ."""
        if not cost:return 0.
        if cost>self.supply:return math.inf
        remaining=self.window-1
        if remaining<=0:return 0.
        price=0.
        danger=min(1,self.left/max(1,self.days))if self.meet else 0.
        for used in range(cost):
            stock=self.supply-used
            alt=min(1,remaining/(max(.6,stock-.3)*2.5))
            base=16+17*self.intensity
            urgent=8*danger+9*(self.heat[1]>0 or self.day>=48)
            unit=base+.9*urgent+(11 if stock==1 else 0)
            if remaining<stock:alt*=.42
            if self.c.flex:
                # Future supply of good consultation windows, discounted and limited by real free dates.
                until=self.free[1:self.window]
                forecasts=[]
                for j,d in enumerate(until):
                    rest_follow=d-1 in self.goals
                    camp=d in (36,37,38,39,60,61,62,63)
                    # Two- or more-link improvement is most valuable with a productive next target.
                    forecasts.append((.49+.15*rest_follow+.065*camp+.15*(self.heat[1]>j+1))*(.93**j))
                useful=min(1,sum(forecasts)/(stock*.93))
                scarcity=1+.20*(self.left>0 and stock<=1)-.18*(not self.left and self.meet is not None)
                unit*=max(.45,1-.20*self.c.flex*(self.heat[1]>0 and self.day>=23))
                alt=max(0,alt+(useful*scarcity-alt)*min(1,self.c.flex))
            price+=unit*alt
        if self.future_stock:
            factor=min(1.,self.c.consult_dp)
            dp=self.future_stock[self.supply]-self.future_stock[self.supply-cost]
            price=(1-factor)*price+factor*dp
        return self.c.reserve*price
    def stat_value(self,gain):
        """Only the corresponding portion of a training can close a deficit. No hidden attribute leakage."""
        n=self.n;close=0;value=0.;remain=0.
        path=0.;all_target=True
        for j,g in enumerate(gain):
            d=self.defs[j];target=self.targ[j]
            x=self.stats[j]
            inc=internal(min(x+g,self.o['caps'][j]))-internal(x)
            if target>inc:all_target=False
            if inc<=0:remain+=d;continue
            # Above 1200, use only partial conversion for price, full conversion for thresholds.
            effort=(g+(inc-g)*self.c.above1200)/inc
            f=min(d,inc);b=max(0,min(target,inc)-f);ex=max(0,inc-b-f)
            p=self.priority[j]
            floor_price=p*(1+self.c.floor_urgency*min(.6,d/max(60,48*n))*(.12+.88*self.intensity))
            value+=effort*(f*floor_price+b*self.c.goal_credit*(.8+.2*self.m_weights[j])+ex*self.c.surplus)
            if 0<d<=inc:close+=1
            if self.c.trajectory:
                # Deficient stats with low future supply get more credit when the remaining effort
                # is comparable to the available free training slots. Once covered, switch to goals.
                expected=(.72+.24*min(2,self.counts[j]))*(11+9*self.intensity)
                horizon=max(1,n-1)*expected
                confidence=min(1.,max(0.,(horizon*4-sum(self.defs))/max(80,horizon*3)))
                path+=.26*f*min(2.,d/horizon)+b*confidence*(.40+.20*min(2.,target/horizon))
                if target>0 and inc>=target:path+=14*confidence
            remain+=max(0,d-inc)
        if self.c.trajectory:
            value+=self.c.trajectory*(path+140*int(all_target and any(self.targ)))
        if n<=12:
            value+=self.c.floor_urgency*(17*close+(78 if not remain and any(self.defs)else 0))*(13-n)/12
            if self.c.extra_floor and sum(self.defs)>0:
                value+=self.c.extra_floor*(22*close+45*(0<remain<=max(0,n-1)*16)+64*(remain==0))*(13-n)/12
        return value
    def meet_value(self,contributions):
        if not self.meet:return 0.
        n=self.days;cut=self.req
        left=self.left;cross=0;v=0.
        near=max(0,1-n/10)
        for color,inc in contributions:
            for j,d in enumerate(inc):
                if not d:continue
                gap=self.missing[color][j]
                filled=min(d,gap)
                unserved=1.25 if not self.counts[j] else 1.
                if filled:
                    done=int(filled>=gap);cross+=done
                    v+=unserved*(filled*(1.1+1.0*near)+done*(2+9*near))
                    if n<=4:
                        v+=unserved*(3*filled+14*done)*(5-n)/4
                if n<=2 and left>0 and 0<gap and gap<=d:v+=23
                future=max(0,min(self.levels[color][j]+d,50)-max(cut,self.levels[color][j]))
                v+=future*.40*unserved
        if left>0:
            # Additional credit for resolving the remaining bottleneck, particularly the last eligible day.
            if cross==left:v+=clamp(90/n,7,96)
            if left>3 and left-cross<=3:v+=min(80,80/n)
        if self.c.horizon and left>0:
            # Matching a discipline becomes scarce once the number of remaining *training*
            # opportunities falls behind. A consumed charge cannot serve two future colors.
            budget=max(0,n-1)
            safe=max(0,budget-(1 if self.h<49 and n>1 else 0)-max(0,budget//5))
            for color,inc in contributions:
                for j,extra in enumerate(inc):
                    due=self.missing[color][j]
                    if not due or not extra:continue
                    per=(5.1 if self.counts[j] else 3.8)+1.1*int(n>=3)
                    need=math.ceil(due/per)
                    after=math.ceil(max(0,due-extra)/per)
                    # Expected number of available colors for this project; do not price a full sweep twice.
                    urgency=clamp((need-.27*safe)/max(1,need)+.2,.08,1.05)
                    v+=self.c.horizon*urgency*(need-after)*6.5
        return v*self.c.sweep
    def heat_value(self,contributions,training):
        """Price only NEW future heat. Current heat is already incorporated in the previews."""
        future=self.n-1
        if future<=0:return 0.
        t=self.day;late=self.intensity
        prices=[19+19*late,10+37*late,12-5*late]
        if t<48:prices[1]*=1-.33*self.c.red_delay
        v=0.
        for color,inc in contributions:
            delta=sum(inc)
            base=self.o['colors'][color];end=base+delta
            gap=50-base%50;nextgap=50-end%50
            busy=max(0,self.heat[color]-training)
            slots=max(0,future-busy)
            unit=prices[color]
            if not slots:continue
            now=min(slots,2*((end//50)-(base//50)))
            # Credit progress once. At a crossing, redeem the fractional part previously reserved.
            v+=unit*(now*.60+.40*(gap-nextgap)/25*min(1,slots/2))
            if self.c.ignition and now and color!=2:
                multiplier=(1.25 if t>=48 else .45) if color==1 else .43
                if color==1 and self.nextday in (36,37,38,39,60,61,62,63):multiplier+=.25
                v+=self.c.ignition*unit*now*multiplier/(1+.5*busy)
            if color==1 and t<48:
                v-=self.c.red_delay*max(0,end-max(base,235))*.96
            if t>=72 and sum(self.o['colors'])<1200<=sum(self.o['colors'])+delta:v+=29*self.c.pt
        return self.c.heat*v
    def meeting(self,inc,training=True):
        return self.meet_value(inc)+self.heat_value(inc,int(training))
    def evaluate_train(self,z):
        slot=z['slot'];x=self.o
        fail=z['fail']*.01;raw_hp=net_hp(self.h,z['hp'],self.m)
        fr=self.f;friend=bool(fr and fr['at']==slot)
        mood=extra=bond=0.
        if friend and fr['stage']==0:
            mood=self.mood_price*(x['mood']<5)
            extra=(32+8*self.ryo_scale('stat'))*min(1,self.n/12)
        elif friend:
            p=self.c.ryo_proc
            recovered=int(7*fr['hp_scale'])
            extra=p*self.c.ryo*(self.hp_value(min(self.m,raw_hp+recovered))-self.hp_value(raw_hp))
            if fr['bond']<60:bond=6
        energy=self.hp_value(raw_hp)-self.hpbase
        inc=[(z['color'],z['disc'])]
        level=self.meet_value(inc);heat=self.heat_value(inc,1)
        attr=self.stat_value(z['gain']);pts=z['pt']*self.c.pt
        link=self.c.equipment*z['net']*(.45 if self.day<48 else .25)
        rel=self.contact[slot]+bond
        # The failure case forfeits previews and charges. A leading career protects late gains.
        risk=fail*(attr+pts+rel+level+heat+link+max(0,extra)+mood+energy+
                   self.c.risk*(90-44*self.pressure+30*self.intensity))
        price=self.res[z['cost']]
        if z['cost'] and self.c.exceptional:
            # Compare against using this *same slot* unconverted. Soften the reserve only when
            # we can verify a scarce improvement; do not add its projected gain a second time.
            plain=x['options'].get(slot)
            if plain:
                marginal=(sum(z['gain'])-sum(plain['gain'])+.5*(z['pt']-plain['pt']))/z['cost']
                ramp=clamp((marginal-18)/36,0,1)
                if z['links']>=plain['links']+2:
                    price*=1-min(.6,self.c.exceptional*ramp*(.42+.13*(self.heat[1]>0)))
        return dict(attributes=attr,pt=pts,bond=rel,friend=extra,mood=mood,hp=energy,meet=level,heat=heat,levels=link,
                    reserve=-price,risk=-risk)
    def ryo_scale(self,k):
        return self.f[k+'_scale'] if self.f else 0
    def skip_price(self):
        # A rest, outing or race replaces rather than stacks the +3. A following fixed race grants it anyway.
        if self.n<=1:return 0.
        add=0. if self.nextday>self.day+1 else 13+3*(self.supply>0)
        retain=(8+16*self.intensity)*int(self.heat[1]>0)+13*int(self.heat[0]>0)
        return add+self.c.heat*retain*min(1,(self.n-1)/3)
    def recovery(self,friend):
        x=self.o;h=self.h
        if not friend:
            a=[(40,1.)]if self.day in (36,37,38,39,60,61,62,63)else [(30,.18),(50,.57),(70,.25)]
            mood=self.mood_price*(x['mood']<5 and len(a)==1)
            return dict(hp=sum(p*self.hp_value(min(h+k,self.m))for k,p in a)-self.hpbase,mood=mood,setup=self.skip_price())
        if self.f and self.f['stage']>=2 and self.f['used']<5:
            used=self.f['used'];z=x['friend_rules']['outings'][used]
            outcomes=[(z,1)] if used<4 else [(z['great'],z['great_prob']),(z['normal'],1-z['great_prob'])]
            inc=[(c,[int(v<100)for v in row])for c,row in enumerate(self.levels)]
            hp=attr=mood=pt=waste=0.
            for opt,p in outcomes:
                hp+=p*self.hp_value(min(self.m,h+int(opt['vital']*self.ryo_scale('hp'))))
                waste+=p*max(0,h+int(opt['vital']*self.ryo_scale('hp'))-self.m)
                bonus=[int(opt.get(k,0)*self.ryo_scale('stat'))for k in ('speed','stamina','power','guts','wisdom')]
                attr+=p*self.stat_value(bonus)
                pt+=p*opt.get('equivalent_pt',0)*self.c.pt
                mood+=p*min(opt.get('mood',0),5-x['mood'])*self.mood_price
            progress=8 if self.n>=5-used else 0
            if x['bad_skin'] and used==2:progress+=30
            if used==4:progress+=11
            storage=self.c.storage*min(1.,self.n/9)*(waste*.82+max(0,h-60)*.60)
            return dict(hp=hp-self.hpbase,attributes=attr,pt=pt,mood=mood,setup=self.skip_price(),meet=self.meet_value(inc),heat=self.heat_value(inc,0),chain=progress,storage=-storage)
        return dict(hp=.5*(self.hp_value(min(h+10,self.m))-self.hpbase),mood=self.mood_price*.5*(min(2,5-x['mood'])+min(1,5-x['mood'])),setup=self.skip_price())
    def race(self):
        x=self.o
        if not self.c.allow_race or not x['mask'][52] or not x['races']:return None,None
        # Never use simulator grades to claim reliable CN yield. Preference thresholds are heuristics.
        offers=[]
        for r in x['races']:
            grade=r['grade'];p=r['p']
            if p<(.32 if grade=='G1'else .52):continue
            if grade not in ('G1','G2','G3') and (self.h<70 or p<.8):continue
            quality={'G1':15,'G2':5,'G3':0}.get(grade,-10)
            pen=14*(1-p)+10*x['streak']+22*int(self.day+1 in self.goals)
            if x['streak']>=2 or x['streak']>=1 and self.day+1 in self.goals:pen+=72
            offers.append((quality-pen,p,r))
        if not offers:return None,None
        q,_,r=max(offers,key=lambda z:(z[0],z[1],z[2]['fans']))
        bonus=1+int(2*(1+.01*x['race_bonus']))
        setup=self.c.race_pressure*min(1,max(0,self.h-38)/29)*(0 if self.day+1 in self.goals else 1)*(1 if not self.o['last_nontrain'] else .4)
        return dict(race_reward=(40*self.c.pt+bonus*5)*self.c.race,quality=q,prep=setup*15,
             hp=self.hp_value(max(0,self.h-15))-self.hpbase,setup=self.skip_price()),r['id']
    def decide(self,detail=False):
        x=self.o;offers={i:self.evaluate_train(v)for i,v in x['options'].items()}
        if x['mask'][50]:offers[50]=self.recovery(False)
        if x['mask'][51]:offers[51]=self.recovery(True)
        rc,race=self.race()
        if rc:offers[52]=rc
        if not offers:raise ValueError('no eligible action')
        values={i:sum(parts.values())for i,parts in offers.items()}
        order=sorted(values,key=lambda i:(-values[i],i))
        pick=order[0]
        if not math.isfinite(values[pick]):raise ValueError('invalid score')
        out=dict(pick=pick,race=race if pick==52 else None)
        if detail:
            best=lambda k:next((i for i in order if x['options'].get(i,{}).get('cost')==k),None)
            keys=[i for i in dict.fromkeys(order[:3]+[best(k)for k in range(3)]+[50,51,52])if i in offers]
            out.update(score=round(values[pick],3),choices=[dict(i=i,total=round(values[i],3),action=x['actions'][i],parts={k:round(v,3)for k,v in offers[i].items()})for i in keys],
                  days=self.days,holes=self.left,window=self.window,forecast_reserved=[round(v,1) if math.isfinite(v)else None for v in self.res])
        return out

def decide(observation,config=None,detail=False):
    validate(observation)
    cfg=Config(**config) if isinstance(config,dict)else config or Config()
    return Turn(observation,cfg).decide(detail)
