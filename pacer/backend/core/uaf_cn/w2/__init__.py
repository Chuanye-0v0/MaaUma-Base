"""Current-menu API for W2. Nothing here reads an account, issues commands or runs a batch."""
import math
from . import _w1 as core
from . import decisions
from .spare import decide as race_decision
from .refine import parent as parent_decision
from .skills import choose,priority_gate,DATA

def decide(board,*,purpose,risk_limit,variant=None,detail=True):
    if type(risk_limit)not in (int,float) or not math.isfinite(risk_limit) or not 0<=risk_limit<=100:raise ValueError('risk limit in percent')
    if any(k in board for k in ('seed','rng','next_board','future_offers','actual_result')):raise ValueError('current observation only')
    x=dict(board)
    x['options']={int(k):v for k,v in board['options'].items()}
    if len(x['options'])!=len(board['options']) or len(x['mask'])!=54 or len(x['actions'])!=54:raise ValueError('bad menu')
    if x['mask'][52] or x['mask'][53] or set(x['options'])!={i for i in range(50) if x['mask'][i]}:raise ValueError('menu incomplete')
    if any(z['fail']>risk_limit for z in x['options'].values()):raise ValueError('use actual risk mask first')
    core.validate(x)
    if purpose=='ace':
        variant=variant or 'spare'
        if variant not in ('spare','HP'):raise ValueError('ace variant')
        ans=race_decision(x,variant,risk_limit,detail)
    elif purpose=='parent':
        variant=variant or 'energy'
        if variant not in ('energy','capacity'):raise ValueError('parent variant')
        if set(x['fixed'])&set(x['elective']) or set(x['goals'])!=set(x['fixed'])|set(x['elective']):raise ValueError('schedule')
        if any(type(x[k]) is not int or x[k]<0 for k in ('skill_pt','unique')):raise ValueError('unspent Pt and unique score')
        if type(x.get('earned_skill_score',0))is not int or x.get('earned_skill_score',0)<0:raise ValueError('paid skills only')
        ans=parent_decision(x,variant,detail)
    else:raise ValueError('purpose')
    if not x['mask'][ans['pick']]:raise ValueError('illegal recommendation')
    return dict(ans,action=x['actions'][ans['pick']],variant=variant,execution_allowed=False)

def parent_skills(*,turn,inventory,points,owned,after_list=False,style=2,distances=(2,3,4),avoid=(),protected=0,stats=None):
    """Early windows use verified current rows. Terminal fill runs AFTER a confirmed normal-list pass."""
    if (not after_list and turn not in DATA['windows']) or (after_list and turn!=78):raise ValueError('outside skill window')
    return choose(inventory,points,owned,stage='fill' if after_list else 'early',style=style,distances=distances,
                  avoid=avoid,protected=protected,stats=stats)
