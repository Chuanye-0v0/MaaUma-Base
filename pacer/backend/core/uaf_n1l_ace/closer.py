# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional last-date expected payoff. Uses only current displays and uncertain reporter/unique estimates."""
from .features import grade,raw
def _u(stats,mark,lv,ok,limits,goals,parent):
    if parent:
        c=sum(q>=1100 for q in stats)
        two=lv[0]>=400 and max(lv[1:])>=400
        small=min(stats)
        joint=two and ok and c>=3 and small>=600
        ue=mark>=28800
        return mark+800*ue+1550*two+1300*joint+1550*(ue and joint)+220*c+500*(c>=3)+1200*(small>=600)+60*sum(x>=400 for x in lv)
    debt=sum(max(0,a-b)for a,b in zip(limits,stats))
    target=sum(max(0,a-b)for a,b in zip(goals,stats))
    return mark-10*min(400,debt)-1.5*min(700,target)+600*(debt==0)+360*(target==0)+450*(mark>=34400 and not debt)+1300*(mark>=37500 and not debt)+200*(mark>=37500 and not target)
def prices(o,parent):
    if o['turn']!=76 or len(o.get('uaf_wins',()))!=5:return {}
    f=o.get('friend') or dict(stage=0,used=0,at=None,stat_scale=1.,hp_scale=1.)
    base=o['stats'];maxraw=list(map(raw,o['caps']));pt=o.get('skill_pt',0)
    floors=o['floor'];goals=o['target'];current=o['colors']
    good=min(o['uaf_wins'])>=12;great=min(o['uaf_wins'])==15
    fixed=(55 if great else 30 if good else 20);race=int(10*(1+.01*o['race_bonus']))
    common_pt=80+30+(180 if great else 130 if good else 70)
    scale=f['stat_scale']
    # Reporter friendship and actual unique level are not resolved by the training menu.
    credits=[(0,7,680,.20),(3,10,850 if parent else 1020,.50),(5,20,1020,.30)]
    def score(i,opt,hint,success,big,gr):
        train=i<50;outing=i==51
        a=[raw(x)for x in base]
        def inc(j,v):
            n=min(maxraw[j],max(1,a[j]+v));a[j]=n if n<=1200 else n//2*2
        def allgain(v):
            for j in range(5):inc(j,v)
        lv=list(current);sp=pt+common_pt
        if train:
            if success:
                a[:]=[min(raw(x+y),z)for x,y,z in zip(base,opt['gain'],maxraw)]
                sp+=opt['pt'];lv[opt['color']]+=opt['net']
                if hint:
                    for k in range(2 if o['heat'][2]else 1):
                        for j,v in enumerate(hint[:5]):inc(j,v)
                if not f['stage']and f.get('at')==i%5:
                    inc(0,int(scale*5));inc(4,int(scale*5))
            else:
                loss=-10 if big else -5
                inc(i%5,loss)
                if a[i%5]>1200:inc(i%5,loss)
                if big:
                    for j in range(5):
                        inc(j,-4)
                        if a[j]>1200:inc(j,-4)
        elif outing:
            k=f['used'];inc(0,int(scale*(15,10,0,25,30 if gr else 15)[k]+1e-8))
            if k==1:inc(4,int(scale*10+1e-8))
            lv=[v+sum(t<100 for t in o['levels'][c])for c,v in enumerate(lv)]
        allgain(race);sp+=60 if sum(lv)>=1200 else 20
        trained=a[:];answer=0.
        for reward,rpt,uniq,prob in credits:
            a[:]=trained
            allgain(reward);allgain(fixed)
            balance=sp+rpt
            if f['stage']>=2:
                done=f['used']+int(outing)==5
                n=int((30 if done else 25)*scale+1e-8);inc(0,n);inc(4,n)
                balance+=int((45 if done else 35)*scale+1e-8)
            allgain(5)
            mark=sum(grade(v)for v in a)+uniq+balance*(208 if parent else 230)//100
            answer+=prob*_u([v if v<=1200 else 1200+(v-1200)//2 for v in a],mark,lv,good,floors,goals,parent)
        return answer
    ret={}
    for i,z in o['options'].items():
        hints=[p.get('hint_bonus') for p in o['people'] if p['kind']=='support' and p['at']==i%5 and p.get('hint') and any(p.get('hint_bonus',[0]*6)[:5])]
        hs=[p for p in o['people']if p['kind']=='support' and p['at']==i%5 and p.get('hint')]
        if hints:
            val=sum(score(i,z,p.get('hint_bonus'),True,False,False)for p in hs)/len(hs)
        else:val=score(i,z,None,True,False,False)
        if z['fail']:
            risk=z['fail']*.01;big=risk if risk>=.2 else 0.
            val=(1-risk)*val+risk*((1-big)*score(i,z,None,False,False,False)+big*score(i,z,None,False,True,False))
        ret[i]=val
    if o['mask'][51]:
        ret[51]=.75*score(51,None,None,True,False,True)+.25*score(51,None,None,True,False,False)
    if o['mask'][50]:ret[50]=score(50,None,None,True,False,False)
    return ret
