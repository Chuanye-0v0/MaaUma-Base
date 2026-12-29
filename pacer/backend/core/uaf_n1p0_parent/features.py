# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference encoder for pure Python deployments. No hidden indicators or scenario identifiers."""
from math import sqrt
from pathlib import Path
import json
_LUT=json.loads((Path(__file__).with_name('rating.json')).read_text('utf8'))
def raw(x):return x+max(0,x-1200)
def clip(x):return max(-2.,min(2.,x))
def prox(x):return max(0.,min(1.,x))
def grade(x):return _LUT[min(2800,max(0,x))]
def encode(o):
    t,h,m=o[:3];stock=o[11];free=o[19];rem=free-1;stop=next(q for q in (23,35,47,59,71,77)if t<=q)
    reset=11 if t<11 else stop;cut=stop//12*10 if stop<=71 else 0;parent=o[16]
    camp=36<=t<40 or 60<=t<64
    stats=o[20:25];limits=o[25:30];floors=o[30:35];goals=o[35:40];lv=o[50:65];heat=o[65:68];cal=o[78:156]
    window=cal[t+1:stop+1].count(0);until=cal[t+1:reset+1].count(0)
    until2=cal[t+1:36 if t<36 else 60 if t>=40 else 0].count(0)
    nextfree=next((i for i in range(t+1,78)if not cal[i]),0)
    nextcamp=sum(t<k and not cal[k]for k in (36,37,38,39,60,61,62,63))
    count=cal[t+1:t+5].count(2);nda=cal[t+1:stop+1].count(2);nrace=cal[t+1:].count(2);fraces=cal[t+1:72].count(1)
    colors=[sum(lv[c*5:c*5+5])for c in range(3)]
    total=sum(colors);loads=[o[73:78].count(c)for c in range(3)]
    nshort=[sum(v<cut for v in lv[5*c:5*c+5])for c in range(3)]
    dshort=[sum(max(0,cut-v)for v in lv[5*c:5*c+5])for c in range(3)]
    gaps=sum(dshort);needed=sum(nshort);opaque=sum(v>0 for v in nshort);must=sum(0<v<=12 for v in dshort)
    wins=o[68:68+o[18]];minwin=min(wins,default=15);prev=sum(15-v for v in wins)
    dd=[0]*5;ready=[0]*5;bond=[0]*5;slots=[[0]*9 for _ in range(5)];link=0
    for i in range(156,222,11):
        typ,b,a,hint,lk=o[i:i+5]
        if typ>=5:continue
        link+=lk;dd[typ]+=1;bond[typ]+=min(80,b);ready[typ]+=b>=80
        if a<0 or a>=5:continue
        v=slots[a];v[0]+=1;v[1]+=lk;v[2]+=hint;v[3]+=min(7,max(0,80-b));v[4]+=73<=b<80;v[5]+=55<=b<73;v[6]+=hint*(b<80);v[7]+=a==typ
        if hint:v[8]+=sum(o[i+5:i+10])
    common=sum(5*(i+1)for i in range(5)if t<=23+12*i)
    common+=fraces*int(3*(1+.01*o[13]))+nrace*(1+int(2*(1+.01*o[13])))+sum(t<=i for i in (73,75,77))*int(10*(1+.01*o[13]))
    common+=25 if minwin<12 else 35 if minwin<15 else 48
    now=[raw(x)for x in stats];space=[max(0,raw(x)-s)for s,x in zip(now,limits)];gap=[raw(x)-s for s,x in zip(now,floors)];tar=[raw(x)-s for s,x in zip(now,goals)]
    passive=[common+31*int(j in(0,4)and o[4]>=1)for j in range(5)]
    need=[];lack=[];chance=[];tail=[];uncert=27+sqrt(rem)*34
    for j,st in enumerate(now):
        expected=passive[j]+rem*(5.5+dd[j]*5)*(1+.01*o[40+j])
        need.append(clip((gap[j]-expected)/uncert));lack.append(clip((tar[j]-expected)/uncert));chance.append(clip((1100-st-expected)/uncert))
        tail.extend([(stats[j]-750)/700,(limits[j]-1500)/150,(floors[j]-1000)/500,(goals[j]-1100)/500,o[40+j]/20,o[45+j]/125,dd[j]*.5,ready[j]*.5,bond[j]/120,clip((space[j]-passive[j])/350),need[j],lack[j],chance[j],clip((gap[j]-passive[j])/110),clip((tar[j]-passive[j])/110),st>=1200])
    pct=(t+1)/78.
    g=[(t-36)/36,h/50-1,(m-105)/10,o[3]-4,o[4]==0,o[4]==1,o[4]==2,o[5]*.2,o[6]*.01,o[7]>=0,(o[8]-150)*.1,o[10]/28,stock/3,o[12],o[13]/45,o[14]*.33,o[15],parent,(o[17]-t*(44 if parent else 46))/500,free/65,total/700-1,clip((total+free*20-1200)/200),clip((total-1200)/60),
       needed/12,gaps/100,opaque/3,needed>3,needed>0,clip((needed-3)/(window+1)),clip((opaque-window)*.5),clip(gaps/(15*(window+1))),window/10,until/10,clip(stock/(1+until)),stock>until,stock>=until+2,not stock,(reset-t)/10,camp,nextcamp/8,t>=72,t==76,t<=11,t<24,30<=t<36 or 54<=t<60,clip(until2/6),t<36 or 40<=t<60,clip((nextfree-t if nextfree else 0)/4),clip(nda/4),clip(nrace/16),clip(count/2),clip(fraces/9),
       clip(prev*.25),minwin==15,minwin>=12,link*.33,sum(ready)*.2,sum(bond)*.0025,h<=50,h<30,h>80,clip((m-h-50)/25),o[4]==2 and o[5]<5,o[6]>=60,
       clip((sum(now)-(700+t*(68 if parent else 90)))/800),clip((sum(grade(x)for x in now)-(1000+(17500 if parent else 25000)*pct*(.38+.62*pct)))/3300),
       sum(v>0 for v in gap)*.2,sum(x>=1100 for x in stats)*.2,dd.count(0)*.5,clip(sum(stats)/3200-1),clip((h-15*count)/60),clip(free/12)]
    for j in range(1,7):g.extend([t+j<78 and cal[t+j]>0,t+j<78 and cal[t+j]==2])
    g.extend(t//12==j for j in range(7))
    g.extend([heat[0]>0 and heat[1]>0,not needed,max(colors[1:])>=400,colors[0]>=400,must/3])
    assert len(g)==96
    g.extend(tail)
    for c in range(3):
        v=colors[c]
        g.extend([(v-200)*.005,(v%50)/50,v>=400,clip((400-v)/60),heat[c]>0,heat[c]*.5,loads[c]/4,nshort[c]/5,dshort[c]/30,nshort[c]>0,clip((400-v-6.5*free)/(25+sqrt(free)*8))])
        g.extend(clip((x-cut)*.1)for x in lv[c*5:c*5+5])
    assert len(g)==224
    actions={}
    for i in range(52):
        off=224+18*i
        if not o[off]:continue
        z=o[off:off+18];j=i%5;c=z[1];tr=i<50;date=i==51;hp=z[5];pt=z[6];cost=z[2];links=z[3];risk=z[4]*.01
        inc=[0]*5;covers=close=nxt=blue=red=gold=0;touch=tr and o[7]==j
        if tr:
            inc=z[8:13];net=sum(z[13:18])
            for k in range(5):
                v=lv[c*5+k];a=z[13+k]
                close+=min(a,max(0,cut-v));nxt+=min(a,max(0,cut+10-v));covers+=v<cut<=v+a
            hit=(net+colors[c]%50)//50
            blue=hit*(c==0);red=hit*(c==1);gold=hit*(c==2)
            if touch and o[4]==0:
                inc[0]+=5*o[9]//100;inc[4]+=5*o[9]//100
        elif date:
            k=max(0,min(4,o[5]))
            hp=(35,30,50,30,39)[k]*o[8]//100
            inc[0]=(15,10,0,25,26)[k]*o[9]//100;inc[4]=(10 if k==1 else 0)*o[9]//100
            net=sum(v<100 for v in lv);close=needed;nxt=sum(v<cut+10 for v in lv);covers=sum(v+1==cut for v in lv)
            blue,red,gold=[v%50>=45 for v in colors]
        else:hp=40 if camp else 51;net=0
        capped=min(hp,m-h);after=h+capped;prob=1-risk
        n,l,ih,b,ne,mi,hi,at,hb=slots[j]if tr else [0]*9
        cv=colors[c]
        y=[tr,date,not tr and not date,capped*.02,after/50-1,prox((50-after)/32),prox((32-after)/25),prox((hp-capped)/35),
        risk*4,risk>0,risk>.1,cost*.5,cost==1,cost==2,stock==cost,bool(cost)and stock==cost,clip((stock-cost)/(until+1)),stock-cost>until,stock-cost<until and cost>0,links*.2,links>=4,links==5,z[7]*.5,touch,touch and o[4]==0,touch and o[6]<60,touch and o[4]>0,
        n/3,l*.5,ih*.5,b/14,ne,mi*.5,hi,at*.5,hb/14*(1+(heat[2]>0))/max(1,ih),
        net/30,close*.1,nxt*.06,covers*.5,needed>0 and covers==needed,needed>3 and needed-covers<=3,clip(covers/(window+1)),clip(close/(5*(window+1))),
        tr and nshort[c]>0 and nshort[c]==covers,clip((needed-covers-3)/(window+1)),blue,red,gold,bool(blue)and heat[0]<1+tr,bool(red)and heat[1]<1+tr,bool(gold)and heat[2]<1+tr,
        tr*(cv%50)/50,tr*((cv+net)%50)/50,tr*cv*.0025,tr and cv>=400,tr and cv<400<=cv+net,tr and c>0 and cv>=colors[3-c],min(net,max(0,400-cv))/30 if tr else 0,total<1200<=total+net,
        tr and c==0,tr and c==1,tr and c==2,pt/45]
        y.extend(tr and j==k for k in range(5))
        sm=ig=flo=tar1=sc=psc=up11=up6=drop=weighted=extra=press=p2=need11=0
        for k,a in enumerate(inc):
            ii=now[k];v=min(space[k],raw(stats[k]+a)-ii);sm+=a;ig+=v;weighted+=v*o[45+k];extra+=max(0,a-v)
            low=min(v,max(0,gap[k]-passive[k]));top=min(v,max(0,tar[k]-passive[k]));flo+=low;tar1+=top
            sc+=grade(ii+v)-grade(ii);pre=ii+min(space[k],passive[k]);psc+=grade(min(ii+space[k],pre+v))-grade(pre)
            press+=v*prox(need[k]*.5+.75);p2+=v*prox(lack[k]*.5+.75);need11+=v*prox(1.2-abs(chance[k]))
            up11+=pre<1100<=pre+v;up6+=pre<600<=pre+v;drop+=pre<raw(floors[k])<=pre+v
            y.extend([v/80,a/65,low/60,top/60,z[13+k]*.10,min(v,max(0,1100-pre))/55,need[k] if tr and j==k else 0,chance[k]if tr and j==k else 0])
        y.extend([sm/86,ig/92,weighted/10000,sc/425,psc/440,flo/72,tar1/72,press/65,p2/65,need11/66,up11,up6,drop,extra/35,(sc+2.25*pt)*prob/500,(ig+.55*pt)*prob/108,risk*(ig+.55*pt)/20,camp*prob*tr,not tr and(date or camp)and o[3]<5,
          tr and bool(o[12]),tr and heat[0]>0,tr and heat[1]>0,tr and heat[2]>0,not tr and window>0,lv[c*5+j]/75 if tr else 0,o[40+j]/20 if tr else 0,dd[j]*.5 if tr else 0,stats[j]/1500 if tr else 0,clip((space[j]-passive[j])/190)if tr else 0,lack[j]if tr else 0,clip((400-cv-6*free)/80)if tr else 0,tr and nshort[c]>0])
        assert len(y)==141
        y.extend([0.,0.,0.]);actions[i]=y
    return g,actions
