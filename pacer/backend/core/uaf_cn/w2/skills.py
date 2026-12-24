"""Pure skill proposals with no execution side effects. The caller supplies a current inventory."""
from pathlib import Path
import json,re
from dataclasses import dataclass
DATA=json.loads((Path(__file__).with_name('skills.json')).read_text(encoding='utf8'))
BY_NAME={v['name']:v for v in DATA['skills'].values()}
EARLY=DATA['early']
FILL=DATA['filler']
BLACKLIST={'回避失速优俊少女'} # kept out of the default filler until a destination is specified
def allowed(row,style,distances,surfaces=('turf','dirt')):
    s=row['trigger']
    for tag,ok in [('running_style',{style}),('distance_type',set(distances)),('ground_type',{1 if v=='turf' else 2 for v in surfaces})]:
        codes={int(x)for x in re.findall(r'\b'+tag+r'\s*==\s*(\d+)',s)}
        if codes and not (ok & codes):return False
    return True

def name(x):return x.removeprefix('cn:')

def choose(inventory,points,owned=(),*,stage='early',style=2,distances=(2,3,4),priorities=None,avoid=(),protected=0,limit=20,stats=None):
    """For parent trials only. Honor explicit avoid, owned groups and observed complete prices.
    An upgrade needs a fresh purchase row. This routine never chains an unseen upgrade."""
    if stage not in ('early','fill','listed') or any(type(v)is not int or v<0 for v in (points,protected,limit)):raise ValueError('skill inputs')
    if stage=='fill'and priorities is None: priorities=FILL
    if priorities is None:priorities=EARLY
    rank={name(k):i for i,k in enumerate(priorities)}
    seen={name(k)for k in owned}
    blocked={name(k) for k in avoid}
    groups={BY_NAME[k]['group']for k in seen if k in BY_NAME}
    options=[];conflicts=set();prices={}
    for v in inventory:
        if not v.get('complete') or v.get('disabled'):continue
        k=name(v['name']);row=BY_NAME.get(k);cost=v.get('cost')
        if not row or type(cost)is not int or cost<=0 or k not in rank or k in seen or k in blocked or row['group']in groups:continue
        if not allowed(row,style,distances):continue
        if stage=='fill'and (row['rarity']!='normal' or k not in FILL or k in BLACKLIST):continue
        if stage=='early'and k not in EARLY:continue
        if stage=='early' and 'base_speed>=1200' in row['trigger'] and (not stats or stats[0]<1200):continue
        if k in prices and prices[k]!=cost:conflicts.add(k)
        prices[k]=cost
        options.append((rank[k],k,cost))
    budget=max(0,points-protected)
    clean=[t for t in sorted(set(options)) if t[1]not in conflicts]
    proposal=[]
    if stage=='fill':
        # Small group-constrained knapsack. Prefer additional useful white skills, then priority.
        by={}
        for item in clean:by.setdefault(BY_NAME[item[1]]['group'],[]).append(item)
        states={0:[]}
        merit=lambda xs:(len(xs),-sum(z[0]for z in xs),sum(BY_NAME[z[1]]['rating'] for z in xs),-sum(z[2] for z in xs))
        for group in by.values():
            fresh=states.copy()
            for total,items in states.items():
                for entry in group:
                    n=total+entry[2]
                    if n<=budget and len(items)<limit and (n not in fresh or merit(items+[entry])>merit(fresh[n])):
                        fresh[n]=items+[entry]
            states=fresh
        proposal=sorted(max(states.values(),key=merit))
    else:
        for i,k,cost in clean:
            if len(proposal)>=limit:break
            group=BY_NAME[k]['group']
            if cost>budget or group in groups:continue
            groups.add(group);budget-=cost;proposal.append((i,k,cost))
    paid=sum(z[2] for z in proposal)
    return dict(stage=stage,requested=[dict(name=k,cost=cost,rating=BY_NAME[k]['rating'])for _,k,cost in proposal],
                total=paid,after=points-paid,conflicting=sorted(conflicts),execution_allowed=False)

def priority_gate(needed,owned,shadowed,complete,points,*,rechecks=0):
    """Do not spend the budget of a previously verified priority row while it is occluded.
    Caller owns a fresh targeted scan, never a click on stale coordinates or earlier prices."""
    missing={name(k)for k in shadowed}&{name(k)for k in needed}
    missing-={name(k)for k in owned}|{name(k)for k in complete}
    if not missing:return dict(status='ready',unresolved=[],reserved=0)
    reserve=min(points,sum(BY_NAME[k]['cost'] for k in missing if k in BY_NAME))
    return dict(status='recheck_rows' if rechecks<1 else 'unresolved_hold_budget',
                unresolved=sorted(missing),reserved=reserve)

