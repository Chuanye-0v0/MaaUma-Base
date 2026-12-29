# SPDX-License-Identifier: GPL-3.0-or-later
"""Parent-only terminal decision. Inputs are the current public offers and settled receipts only."""
from __future__ import annotations
from pathlib import Path
import json
from .parent_ue import GOAL, stat_rating

KEY = 'uaf_parent_last_bet'
OFF = 'off'
UE = 'ue'
COLOR = 'ue_or_color'
MODES = (OFF, UE, COLOR)
TURN = 76
MAX_RISK = 50
# Ten prior end-of-career valuations, after removing stats and the unique allowance.
# They include the effect of ordinary skills, discounts, unused Pt, and the typical scenario residual.
QUOTES = (1.95256, 1.97433, 2.01750, 2.00183, 2.05317, 2.10891, 1.84514, 1.78101, 2.01951, 1.96670)

def choice(plan):
    mode = plan.get(KEY, OFF)
    return mode if plan.get('mode') == 'parent' and mode in MODES else OFF


def extra_slots(board, ordinary):
    """A separate mask may add only observed, unlocked training above the ordinary cap."""
    if (board['turn'] != TURN or not 0 <= ordinary < MAX_RISK
            or TURN in board['goal_turns'] or TURN in board.get('scheduled', ())):
        return None
    controls = board['legal_controls']
    if (not controls['rest'] or controls['outing'] or any(controls['train'])
            or controls['race'] or controls['infirmary'] or len(board['trainings']) != 5):
        return None
    allowed = []
    for slot, row in enumerate(board['trainings']):
        risk = row.get('failure_rate')
        if row.get('restricted'):
            allowed.append(False)
            continue
        if type(risk) is not int or not ordinary < risk <= 100:
            return None
        missing = any(k.startswith(f'trainings[{slot}].gains[') for k in board['estimated_fields'])
        allowed.append(risk <= MAX_RISK and not missing)
    return allowed if any(allowed) else None


def spent_before(root, state):
    """Do not count spent points twice. One verified worker receipt per completed visit."""
    if state.get('mid_pending'):
        return None
    book=state.get('mid_ledger') or {}
    if not book:
        return 0
    if root is None or not isinstance(book,dict):
        return None
    base=Path(root)
    if book.get('run_session_id')!=base.name or not isinstance(book.get('checked_dates'),list):
        return None
    try:
        reports=sorted((base/'m').glob('t[0-9][0-9]/worker/worker_report.json'))
        if len(reports)!=len(book['checked_dates']) or not reports:
            return None
        from ..auto_trainer.skill_schedule import date_key
        from ..career_runtime.services import date_for_turn
        total=0
        for f, recorded in zip(reports, book['checked_dates']):
            if not f.resolve().is_relative_to(base.resolve()):
                return None
            r=json.loads(f.read_bytes())
            day=int(f.parents[1].name[1:])
            if not (isinstance(r,dict) and r.get('ok') is True and r.get('stage')=='complete'
                    and r.get('purpose')=='support_startup' and r.get('turn_index')==day
                    and r.get('run_session_id')==f't{day:02d}' and day<=TURN
                    and recorded == date_key(date_for_turn(day))):
                return None
            a=(r.get('before') or {}).get('current_skill_points')
            b=r.get('remaining_skill_points')
            if type(a) is not int or type(b) is not int or not 0<=b<=a:
                return None
            if a!=b and (not r.get('selected_action_ids') or r.get('returned') is not True
                         or (r.get('learning_result') or {}).get('ok') is not True):
                return None
            total+=a-b
        return total
    except (OSError,ValueError,TypeError,AttributeError):
        return None

def prep(plan, state, root):
    # Terminal spend is estimated only when the user has enabled automatic skill spend-down.
    # Without a spend plan only confirmed past spending earns credit.
    return dict(spent=spent_before(root,state),spend=plan.get('finish')=='list' and plan.get('spend_down') is True)

def _raw(x):
    return x+max(0,x-1200)

def forecast(o, info):
    """Estimate the settlement panel in internal units. Never load a later picture."""
    if not isinstance(info,dict) or type(info.get('spent')) is not int or info['spent']<0 or type(info.get('spend'))is not bool:
        return None
    v=o.get('stats');caps=o.get('caps');wins=o.get('uaf_wins')
    if not all(isinstance(row,(list,tuple))and len(row)==5 and all(type(x)is int for x in row)for row in (v,caps,wins)):
        return None
    if any(not 0<x<=cap<=2500 for x,cap in zip(v,caps)) or not all(0<=w<=15 for w in wins):
        return None
    rb=o.get('race_bonus');pt=o.get('skill_pt')
    if type(rb)is not int or not 0<=rb<=200 or type(pt)is not int or not 0<=pt<=20000:
        return None
    meet,award=(55,140)if min(wins)==15 else (30,90)if min(wins)>=12 else (20,70)
    f=o.get('friend')or{}
    done=f.get('used',0)==5
    scale=f.get('stat_scale',1.)if f.get('stage',0)>=2 else 0.
    if type(scale)not in (int,float) or not 0<=scale<=2:
        return None
    # Assume a middle reporter reward and the fixed URA final, then apply observed caps.
    shared=10*(100+rb)//100+5+3+meet
    bonus=int((30 if done else 25)*scale+1e-6)
    tail=80*(100+rb)//100+award+20+10+int((45 if done else 35)*scale+1e-6)
    return dict(stats=list(v),caps=list(caps),extra=[shared+bonus,shared,shared,shared,shared+bonus],
                remaining_pt=tail,spend=info['spend'],priced=info['spent']+(pt+tail if info['spend']else 0))

def rate(plan, bonus, pt):
    attrs=sum(stat_rating(min(_raw(cap),_raw(max(1,x+extra))+after))
              for cap,x,extra,after in zip(plan['caps'],plan['stats'],bonus,plan['extra']))
    # Fixed allowance for the inherent skill is not part of the historical Pt quote.
    fixed=attrs+850
    paid=plan['priced']+(pt if plan['spend']else 0)
    return fixed+paid*197//100, tuple(fixed+int(paid*r) for r in QUOTES)

def predicted_colors(o,z):
    after=list(o['colors']);c=z['color']
    after[c]+=sum(max(0,min(100-x,d)) for x,d in zip(o['levels'][c],z['disc']))
    return after

def estimate(o, z, plan, base):
    slot=z['slot'];p=z['fail']/100.
    success=rate(plan,z['gain'],z['pt'])
    light=rate(plan,[-5*int(i==slot)for i in range(5)],0)
    heavy=rate(plan,[-4-10*int(i==slot)for i in range(5)],0)
    n=len(QUOTES);gain=sum(x<GOAL<=y for x,y in zip(base[1],success[1]))/n
    drop1=sum(y<GOAL<=x for x,y in zip(base[1],light[1]))/n
    drop2=sum(y<GOAL<=x for x,y in zip(base[1],heavy[1]))/n
    net=(1-p)*gain-p*((1-p)*drop1+p*drop2)
    ev=(1-p)*(success[0]-base[0])+p*((1-p)*(light[0]-base[0])+p*(heavy[0]-base[0]))
    after=predicted_colors(o,z)
    cross=sum(a>=400 for a in o['colors'])==1 and sum(a>=400 for a in after)>=2
    protect=base[0]>=GOAL and heavy[0]<GOAL
    ue=base[0]<GOAL<=success[0] and net>0 and ev>0
    return dict(ordinary=base[0],success=success[0],small=light[0],large=heavy[0],
                ue_gain=round(net,6),score_gain=round(ev,2),cross_ue=ue,
                second_color=cross,protect_ue=protect,colors=after,risk=z['fail'])

def reason(row,mode):
    if not isinstance(row,dict) or not {'protect_ue','cross_ue','second_color'} <= row.keys() or row['protect_ue']:
        return None
    if row['cross_ue']:
        return 'ue_and_color' if mode==COLOR and row['second_color'] else 'ue'
    if mode==COLOR and row['second_color']:
        return 'second_color'
    return None

def pick(obs,ordinary,mode,info):
    """Rank only proposals that belong to the explicitly enabled mode."""
    note=dict(mode=mode,threshold=GOAL,selected=None)
    if (mode not in (UE,COLOR) or obs.get('turn')!=TURN or obs.get('free_left')!=1
            or TURN in obs.get('goals',()) or not obs['mask'][50] or obs['mask'][51]
            or not 0<=ordinary<MAX_RISK):
        return dict(note,reason='not_last_forced_rest')
    plan=forecast(obs,info)
    if plan is None:
        return dict(note,reason='missing_estimate')
    base=rate(plan,[0]*5,0)
    note.update(ordinary=base[0],priced_pt=plan['priced'],settlement_pt=plan['remaining_pt'],
                spent_pt=info['spent'],assume_spend=info['spend'])
    decisions=[];optimistic=0;protected=False
    for k,z in obs['options'].items():
        if not (0<=k<50 and obs['mask'][k] and k%5==z['slot']
                and int(k>=5)+int(k>=35)==z['cost']<=obs['consults']):
            continue
        if z['fail']<=ordinary:
            return dict(note,reason='regular_training_available')
        if z['fail']>MAX_RISK:continue
        row=estimate(obs,z,plan,base)
        optimistic=max(optimistic,row['success'])
        protected |= row['protect_ue'] and row['second_color']
        why=reason(row,mode)
        if not why:continue
        # Relative priority is lexicographic, never add arbitrary rating to a colour.
        key=(int(row['cross_ue']),int(mode==COLOR and row['second_color']),
             row['ue_gain'] if row['cross_ue'] else 1-z['fail']/100.,row['score_gain'],-z['cost'],-k)
        decisions.append((key,dict(row,index=k,action=obs['actions'][k],reason=why)))
    note['peak']=optimistic
    if not decisions:
        return dict(note,reason='protect_ue'if protected or base[0]>=GOAL else 'not_reachable')
    decisions.sort(key=lambda pair:pair[0],reverse=True)
    rows=[dict(r,total=float(len(decisions)-i))for i,(_,r)in enumerate(decisions)]
    return dict(note,selected=rows[0]['index'],reason=rows[0]['reason'],candidate=rows[0],choices=rows)

def execution_limit(plan, state_turn, entry):
    """Check the exception before any consultation or training input."""
    board, d = entry['board'], entry['decision']
    ordinary = plan.get('max_risk', 28)
    if not d.get('final_bet'):
        return ordinary
    mode = choice(plan)
    review = d.get('last_bet_review') or {}
    candidate = review.get('candidate') or {}
    k = d.get('index')
    if (mode == OFF or mode != review.get('mode') or state_turn != TURN
            or d.get('turn') != TURN or d.get('strategy_id') != plan['strategy_id']
            or d.get('risk_limit') != MAX_RISK or d.get('regular_limit') != ordinary
            or d.get('raw_index') != 50 or type(k) is not int or not 0 <= k < 50
            or k not in d['legal'] or review.get('selected') != k or candidate.get('index') != k
            or candidate.get('action') != d.get('action') or not reason(candidate, mode)):
        raise ValueError('当前方案未授权此末练目标')
    extra = extra_slots(board, ordinary)
    cost = int(k >= 5) + int(k >= 35)
    offer = d.get('option') or {}
    if (not extra or not extra[k % 5] or offer.get('slot') != k % 5
            or offer.get('fail') != board['trainings'][k % 5]['failure_rate']
            or offer.get('cost') != cost or cost > board['consultation_remaining']
            or (cost and not board['legal_controls']['consultation'])):
        raise ValueError('末练冒险与当前训练或商量条件不一致')
    return MAX_RISK


def recheck(board,decision,tab):
    """Re-read the chosen course after conversion. Never go ahead solely on an optimistic forecast."""
    meta=decision.get('last_bet_review')or{}
    mode=meta.get('mode')
    if mode not in (UE,COLOR):return False
    ctx=decision.get('last_bet_basis')or{}
    plan=ctx.get('plan');saved=decision.get('option')or{}
    gains=tab.get('gain')
    if (not plan or tab.get('slot')!=saved.get('slot') or not isinstance(gains,(list,tuple))
            or saved.get('color')not in (0,1,2) or tab.get('color')!=('blue','red','yellow')[saved['color']]
            or len(gains)!=6 or not all(type(z) is int and z>=0 for z in gains)
            or type(tab.get('risk'))is not int or not 0<=tab['risk']<=MAX_RISK):
        return False
    levels=board['discipline_levels'];o=dict(levels=levels,colors=list(map(sum,levels)))
    z=dict(saved,gain=list(gains[:5]),pt=gains[5],fail=tab['risk'])
    # The selected discipline has a direct numeric preview. The rest are estimates.
    if type(tab.get('level_gain')) is int:
        z['disc']=list(saved['disc']);z['disc'][z['slot']]=max(0,tab['level_gain'])
    else:
        # A missing level increment cannot prove a second colour. UE can
        # still be independently established by the six numeric gains.
        z['disc']=[0]*5
    return bool(reason(estimate(o,z,plan,rate(plan,[0]*5,0)),mode))

def explain(result):
    labels={'protect_ue':'预计已达 UE，保分','not_reachable':'预计够不到所选目标，按原方案休息',
            'missing_estimate':'缺少可靠的终局估分，按原方案休息',
            'second_color':'争第二个 400 色','ue':'有机会跨过 UE','ue_and_color':'同时争 UE 和第二色'}
    target='只冲 UE' if result.get('mode')==UE else '冲 UE 或补色'
    why=labels.get(result.get('reason'),'按原方案处理')
    before=result.get('ordinary');chosen=result.get('candidate') or {}
    desc=['末练冒险',target,why]
    if before is not None:
        desc.append(f'休息估分 {before}')
    if chosen:
        desc.append(f"成功估分 {chosen['success']}，失败率 {chosen['risk']}%")
    elif result.get('peak'):
        desc.append(f"最高成功估分 {result['peak']}")
    return ' · '.join(desc)
