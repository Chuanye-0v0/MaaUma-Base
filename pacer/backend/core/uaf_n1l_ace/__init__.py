# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF N1 with optional continuous Skill-Pt preference layer and elective race quoting.

Prices the supplied menu on a free training day; never dispatches an action.
- When ``pt_weight == 0`` and ``pt_target is None`` (default), decisions and
  scores are bit-for-bit identical to ``UAF-N1-Lite-Ace-20261229``.
- Elective race offers are strictly opt-in via host-verified ``available_races``
  (or ``decide_with_races``); the returned ``pick`` is always a valid free-menu
  fallback even for hosts that do not execute extra races.
"""
from __future__ import annotations
import math
from pathlib import Path
from . import guard, features, formula_eval, public, pt_layer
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
def _select(obs,role,risk_limit,variant,dynamic_risk,detail,pt_weight=None,pt_target=None,
            available_races=None,days_since_extra=None,allow_extra_races=None,pt_cfg=None):
    r=guard._normalize_role(role)
    if r not in SOURCE:raise ValueError('requested role is not included in this package')
    if variant is not None and variant not in (_NAMES[r],'N1'):raise ValueError('unsupported N1 variant')
    w,target=pt_layer.parse_pt_inputs(obs,pt_weight=pt_weight,pt_target=pt_target)
    if allow_extra_races is None:
        allow_race=bool(obs.get('extra_races',False) or available_races is not None)
    else:
        if type(allow_extra_races) is not bool:raise ValueError('allow_extra_races must be a boolean')
        allow_race=allow_extra_races
    raw_offers=obs.get('available_races') if available_races is None else available_races
    gap_days=obs.get('days_since_extra') if days_since_extra is None else days_since_extra
    q=_v(obs,r,risk_limit,dynamic_risk)
    legal=[i for i in range(52)if q['mask'][i]]
    if not legal:raise ValueError('no legal action')
    if len(legal)==1:
        meta=None
        if r=='ace' and (w>0.0 or target is not None):
            meta=dict(pt_weight=round(w,4),pt_target=target,est_pt=None,pt_pressure=None,
                      eff_w=0.0,active=False,overridden=False,extra_race_quoted=False,
                      base_pick=legal[0],skipped_reason='single_legal_action')
        return r,legal[0],{legal[0]:0.},None,meta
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
    if not all(math.isfinite(v)for v in prices.values()):raise ValueError('non-finite price')
    if q['turn']==76 and r in TAIL:
        from .closer import prices as final
        alt=final(q,r=='parent')
        top=max(prices,key=prices.get)
        if alt and set(alt)==set(prices)and max(alt.values())>alt[top]+TAIL[r]:
            prices=alt
    if r=='ace' and (w>0.0 or target is not None):
        verified=pt_layer.filter_verified_races(q['turn'],raw_offers) if allow_race else []
        pick,edits,race,pt_meta=pt_layer.rerank(
            q,prices,pt_weight=w,pt_target=target,
            offers=verified,days_since_extra=gap_days,cfg=pt_cfg,
        )
        if pick not in prices or not q['mask'][pick]:raise ValueError('pt_layer returned illegal pick')
        if edits:
            prices=dict(prices)
            prices.update(edits)
            if not all(math.isfinite(v)for v in prices.values()):raise ValueError('non-finite pt price')
        return r,pick,prices,race,pt_meta
    return r,max(prices,key=prices.get),prices,None,None
def choose(obs,role,risk_limit,variant=None,dynamic_risk=True,*,pt_weight=None,pt_target=None):
    return _select(obs,role,risk_limit,variant,dynamic_risk,False,pt_weight=pt_weight,pt_target=pt_target)[1]
def decide(obs,role,risk_limit,variant=None,dynamic_risk=True,*,pt_weight=None,pt_target=None,
           available_races=None,days_since_extra=None,allow_extra_races=None,_pt_cfg=None):
    r,k,scores,race,pt_meta=_select(
        obs,role,risk_limit,variant,dynamic_risk,True,
        pt_weight=pt_weight,pt_target=pt_target,
        available_races=available_races,days_since_extra=days_since_extra,
        allow_extra_races=allow_extra_races,pt_cfg=_pt_cfg,
    )
    if pt_meta is None:
        order=sorted(scores,key=scores.get,reverse=True)
    else:
        order=sorted(scores,key=lambda i:(scores[i],i==k),reverse=True)
    choices=[dict(index=i,action=obs['actions'][i],total=float(scores[i]))for i in order]
    out=dict(pick=k,action=obs['actions'][k],role=r,variant=variant or _NAMES[r],dynamic_risk=dynamic_risk,
             risk_limit=risk_limit,version=VERSION,source=SOURCE[r],choices=choices)
    if pt_meta is not None:
        out['pt_meta']=pt_meta
        out['race']=race
    return out
def decide_with_races(obs,role,risk_limit,*,enabled=False,verified=(),days_since_extra=None,
                      pt_weight=None,pt_target=None,variant=None,dynamic_risk=True):
    """Adapt optional race quote to external index 52 for hosts with live race execution."""
    free=dict(obs);free['mask']=list(obs['mask'])
    ok=enabled is True and bool(free['mask'][52]) and type(days_since_extra)is int and days_since_extra>=2
    free['mask'][52]=False
    z=decide(
        free,role,risk_limit,variant=variant,dynamic_risk=dynamic_risk,
        pt_weight=pt_weight,pt_target=pt_target,
        available_races=verified if ok else (),days_since_extra=days_since_extra,
        allow_extra_races=ok,
    )
    quote=z.get('race')
    return dict(free=z,index=52 if quote else z['pick'],race_id=quote['id']if quote else None,race=quote)

DEADLINE={}

TAIL={'ace': 0.0}

CALIBRATION=[]
