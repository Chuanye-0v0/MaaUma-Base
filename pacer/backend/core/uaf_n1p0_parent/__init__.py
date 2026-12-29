# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF N1. Price the supplied menu on a free training day; never dispatch an action."""
from __future__ import annotations
import math
from pathlib import Path
from . import guard, features, formula_eval, public
from .identity import VERSION, SOURCE
_NAMES={'ace':'Reserve','parent':'GaugeUE'}
def _v(o,role,cap,dynamic):
    if type(cap) is not int or not 0<=cap<=100:raise ValueError('integer risk limit required in [0,100]')
    if type(dynamic)is not bool:raise ValueError('dynamic_risk must be a boolean')
    # No fallback to a second policy. The caller owns scheduled races, treatments, and optional outings.
    if len(o['mask'])!=54 or any(o['mask'][52:]):raise ValueError('only a free training menu is supported')
    if o['mask'][51]and o['actions'][51]!='ryoka_outing':raise ValueError('ordinary outing must be removed by host')
    if o['turn']in o['goals']or not 0<=o['turn']<78:raise ValueError('not a free date')
    q=guard._normalize_obs(o,role)
    keep={i:z for i,z in q['options'].items() if 0<=i<50 and q['mask'][i] and
      0<=z['fail']<=cap and 0<=z['cost']<=q['consults']and i%5==z['slot']and z['cost']==int(i>=5)+int(i>=35)}
    q['options']=keep
    q['mask'][:50]=[i in keep for i in range(50)]
    if dynamic and cap>10:q=guard._apply_dynamic_risk(q,10,cap,role)
    return q
def _select(obs,role,risk_limit,variant,dynamic_risk,detail):
    r=guard._normalize_role(role)
    if r not in SOURCE:raise ValueError('requested role is not included in this package')
    if variant is not None and variant not in (_NAMES[r],'N1'):raise ValueError('unsupported N1 variant')
    q=_v(obs,r,risk_limit,dynamic_risk)
    legal=[i for i in range(52)if q['mask'][i]]
    if not legal:raise ValueError('no legal action')
    if len(legal)==1:return r,legal[0],{legal[0]:0.}
    if not q.get('people')or len(q['people'])!=6:raise ValueError('six support descriptions required')
    if q.get('free_left')is None:q['free_left']=sum(day not in q['goals']for day in range(q['turn'],78))
    if q.get('skill_pt')is None:q['skill_pt']=0
    if len(q.get('training_colors',[]))!=5:raise ValueError('five original training colors required')
    for p in q['people']:
        if p.get('kind')=='support'and p.get('typ')not in range(5):raise ValueError('unknown support type')
    g,x=features.encode(public.pack(q,risk_limit,r=='parent'))
    if list(x)!=legal:raise ValueError('action mapping changed')
    t=formula_eval.terms(Path(__file__).with_name(r+'_terms.json'))
    prices=formula_eval.price_terms(t,g,x)
    if r in CALIBRATION:
        from . import tree_eval
        prices=tree_eval.adjust(Path(__file__).with_name(r+'_adjust.json'),g,x,prices)
    if not all(math.isfinite(v)for v in prices.values()):raise ValueError('non-finite price')
    if q['turn']==76 and r in TAIL:
        from .closer import prices as final
        alt=final(q,r=='parent')
        top=max(prices,key=prices.get)
        if alt and set(alt)==set(prices)and max(alt.values())>alt[top]+TAIL[r]:
            prices=alt
    return r,max(prices,key=prices.get),prices
def choose(obs,role,risk_limit,variant=None,dynamic_risk=True):
    return _select(obs,role,risk_limit,variant,dynamic_risk,False)[1]
def decide(obs,role,risk_limit,variant=None,dynamic_risk=True):
    r,k,scores=_select(obs,role,risk_limit,variant,dynamic_risk,True)
    choices=[dict(index=i,action=obs['actions'][i],total=float(scores[i]))for i in sorted(scores,key=scores.get,reverse=True)]
    return dict(pick=k,action=obs['actions'][k],role=r,variant=variant or _NAMES[r],dynamic_risk=dynamic_risk,
                risk_limit=risk_limit,version=VERSION,source=SOURCE[r],choices=choices)

CALIBRATION=['parent']
TAIL={'parent':0}
from .meal import choose_meal
