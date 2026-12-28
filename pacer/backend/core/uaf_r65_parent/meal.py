# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF standard meal. Only current public readings, no execution or plan edits."""
import re
import unicodedata
from .food_decision import food_advice

MEETS=(23,35,47,59,71)
CAMP=(36,37,38,39,60,61,62,63)
def _clean(s):
    if not isinstance(s,str):
        return ''
    t=unicodedata.normalize('NFKC',s).replace('體','体').replace('點','点').replace('數','数')
    return re.sub(r'\s+','',t).replace('長胖','长胖').replace('發胖','发胖')

def standard_meal(story_id, effects):
    """Only the usual two-portion reward order. No character or costume allow-list."""
    if not isinstance(effects,(list,tuple)) or len(effects)!=2:
        return False
    small,large=map(_clean,effects)
    if not re.search(r'体力\+10(?!\d)',small) or not re.search(r'体力\+30(?!\d)',large):
        return False
    if re.search(r'长胖|发胖|太胖|体力\+30|体力[-−]',small) or re.search(r'体力\+10(?!\d)|体力[-−]|事件终止|事件中断|不擅长训练',large):
        return False
    if set(re.findall(r'体力\+(\d+)',small))!={'10'} or set(re.findall(r'体力\+(\d+)',large))!={'30'}:
        return False
    sid=str(story_id or '')
    if sid and not re.fullmatch(r'50\d{4}516',sid):
        return False
    risk=re.search(r'长胖|发胖|太胖',large)
    if not sid and not risk:
        return False
    for text,amount in ((small,'5'),(large,'10')):
        pts=set(re.findall(r'(?:技能点数|技能点|[Pp][Tt])\+(\d+)',text))
        if pts and pts!={amount}:
            return False
        if not sid and not pts:
            return False
    return True

def _passed(grid,level):
    if not isinstance(grid,(tuple,list))or len(grid)!=3:
        return None
    if not all(isinstance(row,(tuple,list))and len(row)==5 for row in grid):
        return None
    if any(type(v)is not int or not 0<=v<=100 for row in grid for v in row):
        return None
    return sum(v>=level for row in grid for v in row)

def choose_meal(*, story_id, effects, vitality, capacity, turn, pending=None,
                race_turns=(), tracked_grid=None, pending_grid=None, mood=5):
    """Return a one-based option and audit fields, or None for all other events.
    A pending action has consumed the current date. Scheduled races are not recovery slots.
    """
    if not standard_meal(story_id,effects):
        return None
    info={'rule':'uaf.r63.meal','choice':None}
    def answer(i,reason):
        return dict(info,choice=i,reason=reason)
    if any(type(v)is not int for v in (vitality,capacity,turn))or not (0<=vitality<=capacity and capacity>0 and 0<=turn<=77):
        return answer(None,'missing_current_reading')
    info.update(hp=vitality,maximum=capacity,deficit=capacity-vitality)
    if pending is not None and (not isinstance(pending,dict) or pending.get('turn')!=turn):
        return answer(None,'uncertain_date')
    start=turn+int(pending is not None)
    if not isinstance(race_turns,(set,frozenset,list,tuple,dict)):
        return answer(None,'unknown_schedule')
    if not all(type(v)is int or (type(v)is str and v.isdecimal())for v in race_turns):
        return answer(None,'unknown_schedule')
    busy={int(v)for v in race_turns}
    meet=next((d for d in MEETS if d>=start),None)
    if meet is None:
        return answer(1,'after_last_meet')
    free=[d for d in range(start,meet+1)if d not in busy]
    cutoff=10*(meet//12)
    grid=tracked_grid;source='tracked'
    if pending and pending_grid is not None:
        grid=pending_grid;source='pending_estimate'
    won=_passed(grid,cutoff)
    info.update(next_free=free[0]if free else None,meet=meet,required=cutoff,
                free=len(free),passed=won,grid_source=source)
    if capacity-vitality<30:
        return answer(1,'partial_or_full')
    if not free:
        return answer(1,'no_free_date')
    if free[0]in CAMP or (free[0]>=66 and not(type(mood)is int and 1<=mood<=2)):
        return answer(1,'no_direct_clinic')
    if len(free)<3 and won is None:
        return answer(1,'late_progress_unknown')
    # With three or more dates the decision is independent of the competition count.
    if len(free)>=3:
        return answer(2,'free_dates')
    pick=food_advice(vitality=vitality,capacity=capacity,free_dates=len(free),items_at_level=won)
    return answer(pick,'meet_ready' if pick==2 else 'protect_meet')
