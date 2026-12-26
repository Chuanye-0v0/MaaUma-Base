# SPDX-License-Identifier: GPL-3.0-or-later
"""Public, deterministic UAF training menu. One linear price per exercise relative to taking recovery.
No runtime environment or learnt network is needed. Scores have no meaning as spendable Pt.
"""
from math import sqrt
FIELDS="""base hp25 hp45 hp60 hp80 full mood camp next_forced next2_forced race_debt busy near_refill boost
rest_waste rest_waste2 can_date date_begin date_end date_needed date_gap date_mood chain_pending
global_heat_blue global_heat_red global_heat_yellow stock_rate empty_stock extra_stock global_win
shown raw extra_above redstat cap_loss close_cap skill hp_cost thirsty risk danger consume
gain_speed gain_stamina gain_power gain_guts gain_wisdom
slot_speed slot_stamina slot_power slot_guts slot_wisdom
rainbow people single_card early_contact bond crossed only_card clue clue_pts clue_double clue_stat
friend first_contact need_mood before_unlock before_green low_hp_friend ready_friend
cost two fee_early fee_late fee_last expire jam feered boosted_fee camp_fee cost_strength
discipline net_early link3 link5 boosted_link levelroom sum1200 yellow blue red ready_col low_col
go_red go_yellow go_blue near_red near_yellow near_blue heat_stack rebound warm
meet_gap reach cover urgent_reach remaining hit_sweep at_stake need_color stuck
early_meet fill_next next_cut red_growth blue_growth yellow_growth
""".split()
def bound(x):return min(1.,max(0.,x))
def raw(x):return x+max(0,x-1200)
def alternatives(o):
    t=o['turn'];options=o['options'];h=o['vital'];M=o['max_vital']
    f=o['friend'];s=o['consults'];m=o['mood'];goals=set(o['goals'])
    rest=51 if o['mask'][51]else 50
    camp=36<=t<40 or 60<=t<64
    heating=o['heat'];red,blue,yellow=[int(heating[j]>0)for j in (1,0,2)]
    boosted=int(o['last_nontrain'])
    win=next(d for d in (23,35,47,59,71,77)if d>=t)
    reset=11 if t<11 else win
    cut=(win//12)*10
    left=sum(d not in goals for d in range(t+1,win+1))
    free=sum(d not in goals for d in range(t+1,reset+1))
    busy=sum(d in goals for d in range(t+1,min(t+6,72)))
    after=sum(d not in goals for d in range(t+1,77))
    freq=s/(free+1)
    refill=free<=1
    heat_grade=1 if min(o.get('uaf_wins')or[15])==15 else 0
    friend=rest==51 and f['used']<5
    cure=40 if camp else (int((35,30,50,30,39)[f['used']]*f['hp_scale'])if friend else 52)
    waste=max(0,h+cure-M)
    urge=f['stage']>=2 and f['used']<5
    need=bound((5-f['used'])*4/(after+2)) if urge else 0
    pre=[1,(h-50)/35,min(0,h-46)/16,max(0,h-60)/30,max(0,h-82)/20,h+4>=M,
        (5-m)/2,camp,t+1 in goals,t+2 in goals, min(2,len([j for j in range(t+1,t+4)if j in goals]))/2,
        busy/4,refill,boosted,waste/35,(waste/35)**2,friend,friend and f['used']<2,friend and f['used']>=4,need,(cure-48)/20,
        (friend or camp)and m<5 and 1 or 0,urge and not friend,blue,red,yellow,min(2.,freq),s==0,s>free+1,heat_grade]
    levels=o['levels'];colors=o['colors']
    holes=[[max(0,cut-x)for x in a] for a in levels]
    color_debt=[max(hole)for hole in holes]
    all_debt=sum(sum(x>0 for x in row)for row in holes)
    available=sum(x>0 for x in color_debt)
    tight=bound((available+1)/(left+1))
    colors_sum=sum(colors)
    # Marginal value of level progress toward 1200, before deciding when to use consultation.
    near=bound(1-abs(colors_sum+after*18.8-1200)/max(40,10*sqrt(after+1)+after*2))
    average=colors_sum/3
    weight=bound((46-h)/20)
    stats=o['stats'];caps=o['caps']
    ppl=[[]for _ in range(5)];cnt=[0]*5
    for p in o['people']:
        if p['kind']!='support':continue
        tp=p['typ']
        if 0<=tp<5:cnt[tp]+=1
        at=p['at']
        if type(at)is int and 0<=at<5:ppl[at].append(p)
    feature=[]
    for j,party in enumerate(ppl):
        hints=[p for p in party if p.get('hint')];nh=max(1,len(hints))
        probs=[min(7+5*int(p['hint'])/nh,max(0,80-p['bond'])) for p in party]
        hb=[p.get('hint_bonus')or [0]*6 for p in hints]
        with_f=f['at']==j
        feature.append([*(j==d for d in range(5)),len(party)/3,cnt[j]==1,len([p for p in party if p['bond']<80])/3,
          sum(probs)/15,sum(p['bond']<80<=p['bond']+7+5*int(p['hint']) for p in party)/2,
          sum(q for p,q in zip(party,probs)if p['typ']<5 and cnt[p['typ']]==1)/10,
          bool(hints),sum(v[5]for v in hb)/nh/20,bool(hints)and bool(yellow),sum(sum(v[:5])for v in hb)/nh/15,
          with_f,with_f and f['stage']==0,with_f and m<5 and f['stage']==0,with_f and f['stage']<2,with_f and f['bond']<60,
          with_f and h<65,with_f and f['stage']>=2])
    for i,z in options.items():
        j=z['slot'];c=z['color'];cost=z['cost'];d=z['disc'];g=z['gain'];pt=z['pt']
        risks=z['fail']/20;hp=z['hp'];chain=sum(v>0 for v in d)
        total=sum(g);internal=sum(raw(x+y)-raw(x) for x,y in zip(stats,g))
        reserved=65+3*after
        dead=sum(min(raw(x+y)-raw(x),max(0,raw(x+y)+reserved-raw(k)))for k,x,y in zip(caps,stats,g))
        overflow=sum(max(0,min(y,(x+y)-(.5*k+.5*min(k,1300)))) for x,y,k in zip(stats,g,caps))
        current=[total/65,internal/85,(internal-total)/50,g[j]/55,dead/40,overflow/50,pt/40,
                 (hp+17)/7,(hp+17)/7*weight,risks,risks*risks,h+hp<44]
        gains=[q/50 for q in g]
        fee=[cost,cost==2,cost*min(1,free/6),cost*(free<=1),cost>=s>0,cost*max(0,s-free)/2,
             cost*bound((free-s)/3),cost*red,cost*boosted,cost*camp,cost*total/95]
        lv=z['net']
        dark=colors[c]%50
        cross=(dark+lv)//50
        gap=50-dark
        debt=holes[c]
        cap=sum(min(v,q)for v,q in zip(debt,d))
        done=sum(q>=v>0 for v,q in zip(debt,d))
        next_debt=sum(min(q,max(0,cut+10-v)) for q,v in zip(d,levels[c]))
        needs_color=sum(v>0 for v in debt)
        final_gap=sum(max(0,50-v) for v in levels[c])
        heating_now=heating[c]>1
        evolution=[lv/25,lv/25*refill,chain/5,chain==5,boosted*chain/5,min(lv,final_gap)/25,lv/25*near,
            c==2,c==0,c==1,(colors[c]-average)/60,max(0,average-colors[c])/50,
            cross*(c==1),cross*(c==2),cross*(c==0),min(lv,gap)/25*(c==1),min(lv,gap)/25*(c==2),min(lv,gap)/25*(c==0),
            heating_now*cross,lv/25*heating_now,cross*bool(left<2)]
        protect=[sum(debt)/50,cap/25,done/3,cap/25*tight,done/3*tight,
                 all_debt>0 and done==all_debt and left<3,
                 heat_grade*done/3*bound(2/max(1,left)),needs_color/5*int(left<=3),done>0 and needs_color==done and available>=left+1,
                 cap/25*int(left>3),next_debt/25,(next_debt-cap)/25,lv/25*(c==1),lv/25*(c==0),lv/25*(c==2)]
        row=pre+current+gains+feature[j][:5]+[z['rainbow']]+feature[j][5:]+fee+evolution+protect
        if len(row)!=len(FIELDS):raise ValueError((len(row),len(FIELDS)))
        yield i,row
    yield rest, [0.]*len(FIELDS)
def phase(t):
    return 0 if t<12 else 1 if t<24 else 2 if t<36 else 3 if t<48 else 4 if t<60 else 5 if t<72 else 6
def ranked(o,weights):
    coeff=weights[phase(o['turn'])]
    return {i:sum(k*f for k,f in zip(coeff,row))for i,row in alternatives(o)}
