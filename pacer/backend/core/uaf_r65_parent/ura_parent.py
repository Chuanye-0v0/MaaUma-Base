# SPDX-License-Identifier: GPL-3.0-or-later
"""The R6 scorer retains the first URA move. Reprice the two remaining parent workouts."""
from . import parent_gauge_ue as core, transfer, finish_window as window

# The normal dynamic safety tier remains active on days 72 and 74.
# Day 76 prices the actual risk under the caller's original cap, including the failure outcome.
RULE = dict(energy=1.75, quote=1., focus=1., gap=20.)
DATES = (74, 76)

def ready(o):
    return (o['turn'] in DATES and len(o['uaf_wins']) == 5
            and o['turn'] not in o['goals']
            and not any(o['mask'][52:])
            and all(k in o for k in ('stats', 'levels', 'caps', 'colors', 'race_bonus',
                                     'consults', 'vital', 'max_vital', 'weights', 'target'))
            and all(k in o['goals'] for k in (73, 75, 77))
            and not any(k in o['goals'] for k in DATES if k > o['turn']))

def _ramp(x):
    return min(1., max(0., x))

def _grade(stats):
    return sum(core.stat_rating(transfer.raw(s)) for s in stats)

def _progress(o, i):
    levels = core.W.aftermath(o, i)
    c = [sum(row) for row in levels]
    return (int(c[0] >= 400 and max(c[1:]) >= 400), sum(x >= 400 for x in c), sum(c) >= 1200)

def _final_lines(o, i):
    """Public immediate changes and expected terminal points. Hints do not add cash."""
    z = o['options'].get(i)
    rows = [(1., z['gain'] if z else (0,)*5)]
    end = o
    if i == 51:
        f = o.get('friend')
        if f and 0 <= f['used'] < 5 and o.get('friend_rules', {}).get('outings'):
            data = o['friend_rules']['outings'][f['used']]
            parts = [(1.,data)] if f['used'] < 4 else [(data['great_prob'],data['great']),(1-data['great_prob'],data['normal'])]
            rows = [(p,[int(branch.get(k,0)*f['stat_scale']) for k in core.IP.SLOTS]) for p,branch in parts]
            end = dict(o, friend=dict(f,used=f['used']+1))
    return end, rows, z['pt'] if z else 0

def _last(o, prior, rule):
    low = min(o['uaf_wins'])
    bonus = 180 if low == 15 else 130 if low >= 12 else 70
    score_cash = o.get('skill_pt') or 0
    unique = o.get('unique') or 0
    def grade_end(obs, changes, cash, marker, slot=None, big=False, small=False):
        pair, count, crossing = marker
        totals, minimum, fourth = 0., 9, 0.
        for reporter, weight in ((0,.38),(3,.42),(5,.20)):
            end = core.T.finish(obs,changes,slot=slot,big=big,small=small,reporter=reporter)[2]
            items = sum(v>=1100 for v in end)
            minimum = min(minimum, items)
            all_ok = min(end)>=600
            protected = int(all_ok and items>=3)
            gain = _grade(end)
            # The comparison is soft around UE. Reporter tier and actual learning efficiency are uncertain.
            balance = cash + 40*crossing
            projected = gain + unique + 2.03*(score_cash + balance + 80 + bonus + 20 + 30 +
                (50 if obs.get('friend',{}).get('used',0) >= 5 else 30))
            useful = _ramp((projected - 28200)/1100)
            grade = gain + 2.03*balance + 195*useful
            fourth += weight*(items>=4)
            totals += weight*(grade + 2100*protected + 2450*all_ok + 1200*pair + 680*count
                              + 1700*int(pair and protected and low>=12) + 120*min(3,items))
        return totals + 125*rule['focus']*fourth, minimum
    idle = _progress(o,50)
    cache={}
    def failure(slot,big):
        key=(slot,big)
        if key not in cache:
            cache[key]=grade_end(o,(0,)*5,0,idle,slot=slot,big=big,small=not big)[0]
        return cache[key]
    choices=[*o['options'],*(i for i in (50,51) if o['mask'][i])]
    top=None; pick=prior
    for i in choices:
        if i==50 and not o['mask'][50]:continue
        z=o['options'].get(i)
        risk=(z['fail']*.01 if z else 0.)
        obs,rows,pt=_final_lines(o,i)
        marker=_progress(o,i)
        expected=0.; line=5
        for weight,gain in rows:
            x,n=grade_end(obs,gain,pt,marker)
            expected+=weight*x;line=min(line,n)
        if risk>0:
            loss=failure(z['slot'],False)
            if risk>=.2:loss=(1-risk)*loss+risk*failure(z['slot'],True)
            expected=(1-risk)*expected+risk*loss
        # Stable tie breaks. No vitality value remains beyond this workout.
        key=(expected+12*(i==prior),line,i==prior,-i)
        if top is None or key>top:top,pick=key,i
    return pick

def _capacity(o, action, cap):
    """Expected availability of remaining workouts after accounting for the visible drain.
    Between URA races there is no assumed refill. A Ryoka follow-up is a chance, never guaranteed.
    """
    def life(h):
        risk=core.W.failure(h)
        permission=.82*_ramp((cap+3-risk)/5)+.18*_ramp((cap+3-.7*risk)/5)
        return permission*max(0.,1.-.011*risk)
    q=0.
    for h,w in core.W.hp_paths(o,action):
        one=life(h)
        q+=w*one
    return q

def _preview(o, prior, cap, rule):
    if not o.get('friend')or not o.get('people')or not o.get('friend_rules'):return prior
    if prior==51:return prior
    z=o['options']
    options=window._options(o,cap)
    base=options[prior]
    passive=transfer.remaining(o)
    stats=o['stats']
    def thresholds(idx):
        gain=z[idx]['gain'] if idx<50 else (0,)*5
        post=[min(transfer.raw(a+v)+h,transfer.raw(c))for a,v,h,c in zip(stats,gain,passive,o['caps'])]
        # A final course generally repairs one major deficit. Keep two secured lines
        # if one workout remains, even if the sorted third-highest stat would rise.
        ready=sum(x>=1100 for x in post)
        fourth=sum(_ramp((x-1060.)/40.)for x in post)
        return min(3,ready),fourth
    prior_count,prior_four=thresholds(prior)
    def price(i,m):
        if i>=50:return 0.
        a=z[i];ratio=1.-m['risk']
        g=0.; use=0.
        for s,d,add,limit,aim in zip(stats,a['gain'],passive,o['caps'],o['target']):
            before=min(transfer.raw(s)+add,transfer.raw(limit))
            after=min(transfer.raw(s+d)+add,transfer.raw(limit))
            g+=core.stat_rating(after)-core.stat_rating(before)
            use+=max(0,min(after,transfer.raw(aim))-before)
        return ratio*(g+2.03*a['pt']+rule['focus']*.75*use) - 160*m['risk']
    def offer(i,m):
        p=price(i,m)
        life=_capacity(o,i,cap)
        ready= .55*life+.45*m['expected']
        resources=rule['energy']*ready*675 + 3.2*m['stock']+3.5*m['heat']
        chance=2500*m['win']+380*m['main']+1400*m['floor']+790*m['third']+80*m['gate']
        return rule['quote']*p+resources+chance-1.2*m['need']
    pick=prior;top=offer(prior,base)+rule['gap']
    for i,x in options.items():
        if i==prior or i>=50:continue
        if x['risk']>base['risk']+.0001:continue
        if x['win']+.003<base['win'] or x['secured']<base['secured']:continue
        if base['need']==0 and x['need']>0:continue
        if x['need']>base['need'] and x['win']<base['win']+.08:continue
        if min(600,x['low'])<min(600,base['low']) or min(1100,x['mid'])<min(1100,base['mid']):continue
        if prior>=50 and (x['risk']>0 or o['vital']+z[i]['hp']<48):continue
        count,four=thresholds(i)
        if count<prior_count:continue
        if prior<50:
            hp=o['vital']+z[i]['hp']
            if hp<48 and hp<o['vital']+z[prior]['hp']:continue
        val=offer(i,x)+100*rule['focus']*(four-prior_four)
        if val>top:pick,top=i,val
    return pick

def choose(o, prior, cap):
    if not o['options'] or not ready(o):return prior
    if o['turn']==76:return _last(o,prior,RULE)
    return _preview(o,prior,cap,RULE)
