# SPDX-License-Identifier: GPL-3.0-or-later
"""Value the next competition on the same roster, workout list and legal mask."""
from . import changes as C

def volume(z):
    return sum(z['gain']) + .55*z['pt']

def final_meet(o,prior):
    """A sure 75th item buys the last meet recovery as well as the finale reward."""
    if prior<50 or C.room(o) or len(o['uaf_wins'])!=4 or min(o['uaf_wins'])<15:
        return prior
    if not 12<=C.approvals(o,prior)<15:
        return prior
    t=o['turn']
    after_races=15*sum(t<d<72 for d in o.get('elective',()))
    before=C.debt(o['colors'])
    winner,top=prior,0.
    for i,z in o['options'].items():
        if z['fail']!=0 or C.approvals(o,i)!=15:continue
        # No heal from random events is assumed. Winning all items restores 15.
        hp=o['vital']+z['hp']-after_races+15
        need=C.owed(o,i)
        if hp<32 or need>min(91,57+max(0,hp-30)):continue
        if need>70 and before-need<12:continue
        reward=volume(z)
        if hp<48 and reward<105:continue
        if reward<77:continue
        quote=reward+1.4*(before-need)+.8*min(72,hp)+.25*z['net']
        if quote>top:winner,top=i,quote
    return winner

def before_camp(o,prior):
    """Once twelve are covered, reject a costly fight for a marginal item."""
    if prior>=50 or C.approvals(o,prior)<12:return prior
    z=o['options'][prior];left=len(C.room(o));qty=volume(z)
    won=C.approvals(o,prior)
    if left<=1 and C.approvals(o,50)>=12 and z['fail']>10 and qty<90 and o['vital']<=49:
        rest=51 if o['mask'][51]else 50
        if (o['mask'][rest] and C.approvals(o,rest)>=12 and
                C.debt(o['colors'])-C.owed(o,prior)<16):
            return rest
    if won>=15 and min(o['uaf_wins']or [15])==15:return prior
    if left==1 and C.approvals(o,50)>=12 and qty<=58:
        # A weak workout that does not actually finish the sweep competes on its
        # usable gains. Never lower the twelve-item floor or spend another change.
        start=C.owed(o,prior)
        winner,top=prior,0.
        for i,v in o['options'].items():
            if v['fail']>z['fail'] or v['cost']>z['cost'] or v['hp']<z['hp']-4:continue
            if C.approvals(o,i)<12 or C.owed(o,i)>start+8:continue
            if v['net']<z['net']-3 or volume(v)<qty+24:continue
            if o['vital']+v['hp']<35:continue
            c=v['color']
            fire=(o['colors'][c]+v['net'])//50-o['colors'][c]//50
            score=volume(v)+.6*v['net']+.85*(start-C.owed(o,i))+11*fire+8*int(bool(v['rainbow']))+.45*v['hp']
            if score>top:top,winner=score,i
        if winner!=prior:return winner
    # A limited same-merge tie break, not a standing bonus for every power exercise.
    if (not o.get('target') or z['slot']!=4 or o['stats'][2]>=min(950,o['target'][2]-135)
            or o['stats'][2]+75>=o['stats'][4]or o['vital']<80 or z['rainbow']>=2):
        return prior
    best,extra=prior,9.
    for i,v in o['options'].items():
        if v['slot']!=2 or v['color']!=z['color']or v['cost']!=z['cost']or v['disc']!=z['disc']:continue
        if v['fail']>z['fail']or v['hp']<z['hp']-6 or v['pt']<z['pt']:continue
        if v['gain'][2]<max(40,z['gain'][2]+30)or v['net']!=z['net']:continue
        if volume(v)>qty+extra:extra,best=volume(v)-qty,i
    return best

def resolve(o,prior):
    if not o.get('options')or not o.get('levels')or not o.get('colors')or not o.get('uaf_wins'):return prior
    if o['turn']<60:return before_camp(o,prior)
    return final_meet(o,prior)
