"""Proactive engineering-layer quota racing for UAF fan and graded-placing objectives.

Pure white-box helper that works identically across every strategy (R3/R5/N1/N2/N3T/N3L/N1L).
Never schedules a race when the objective banner already shows completion or is unreadable.
"""
from __future__ import annotations

from ..career_runtime.races import fan_gap, placement_gap
from ..uaf.actions import decode_action
from .races import placement_requirement_for_turn
from .vision import in_summer_camp

_SURFACE_INDEX = {'turf': 0, 'dirt': 1}
_DISTANCE_INDEX = {'sprint': 2, 'mile': 3, 'medium': 4, 'long': 5}
_GRADE_RANK = {'G1': 3, 'G2': 2, 'G3': 1}
_PRIMARY_APT = frozenset({'S', 'A', 'B'})
_FALLBACK_APT = frozenset({'S', 'A', 'B', 'C'})


def _deadline_for_type(plan, turn, condition_type):
    for row in plan.get('condition_goals') or ():
        if (isinstance(row, dict)
                and row.get('condition_type') == condition_type
                and type(row.get('turn')) is int
                and row['turn'] >= turn):
            return row['turn']
    candidates = [
        int(d) for d in (plan.get('condition_days') or ())
        if (type(d) is int or str(d).isdecimal()) and int(d) >= turn
    ]
    if not candidates:
        candidates = [
            int(d) for d in (plan.get('goals') or ())
            if (type(d) is int or str(d).isdecimal()) and int(d) >= turn
        ]
    return min(candidates) if candidates else None


def active_quota_goal(p, plan, state, turn):
    """Return active unmet fan or placement quota for this turn, or None."""
    if type(turn) is not int or turn < 12 or in_summer_camp(turn):
        return None
    if isinstance(state, dict) and state.get('quota_race_skipped_turn') == turn:
        return None
    if p.has('目标达成|条件已达成|目标已达成', 45, 145):
        return None

    placement = placement_requirement_for_turn(plan, turn, placement_gap(p))
    if placement and int(placement.get('count') or 0) > 0:
        deadline = _deadline_for_type(plan, turn, 2)
        if deadline is None:
            return None
        return dict(
            kind='placement',
            need_races=int(placement['count']),
            placement=placement,
            deadline=deadline,
        )

    gap = fan_gap(p)
    if gap and gap > 0:
        deadline = _deadline_for_type(plan, turn, 3)
        if deadline is None:
            return None
        need_races = 1 if gap <= 6500 else 2
        return dict(
            kind='fan',
            gap=int(gap),
            need_races=need_races,
            deadline=deadline,
        )
    return None


def _allowed_grades(quota):
    if quota['kind'] != 'placement':
        return frozenset({'G1', 'G2', 'G3'})
    need = quota['placement']
    grade = need.get('grade')
    higher = bool(need.get('higher'))
    if grade == 'G1':
        return frozenset({'G1'})
    if grade == 'G2':
        return frozenset({'G1', 'G2'}) if higher else frozenset({'G2'})
    if grade == 'graded' or (grade == 'G3' and higher):
        return frozenset({'G1', 'G2', 'G3'})
    return frozenset({'G3'})


def _aptitude_ok(row, aptitude, allowed_dist):
    if not isinstance(aptitude, (list, tuple)) or len(aptitude) < 6:
        return True
    s_idx = _SURFACE_INDEX.get(row.get('surface'))
    d_idx = _DISTANCE_INDEX.get(row.get('distance_category'))
    if s_idx is None or d_idx is None:
        return False
    return str(aptitude[s_idx]).upper() in _PRIMARY_APT and str(aptitude[d_idx]).upper() in allowed_dist


def eligible_quota_turns(plan, state, turn, quota, *, calendar_map=None):
    """Return (sorted_eligible_turns, races_today_sorted_by_grade)."""
    if not quota or quota.get('deadline') is None:
        return [], []
    if calendar_map is None:
        from .plan import race_map
        calendar_map = race_map()

    deadline = int(quota['deadline'])
    fixed = {int(d) for d in (state.get('uaf_fixed') if state and 'uaf_fixed' in state else plan.get('goals') or ())}
    sched_src = state.get('uaf_schedule') if state and 'uaf_schedule' in state else (plan.get('schedule') or {})
    scheduled = {int(k) for k in sched_src if type(k) is int or str(k).isdecimal()}
    busy = fixed | scheduled
    grades = _allowed_grades(quota)
    aptitude = plan.get('aptitude') or ()

    def _collect(allowed_dist):
        by_turn = {}
        for day, row in calendar_map.values():
            if type(day) is not int or day < turn or day > deadline:
                continue
            if day in busy or in_summer_camp(day):
                continue
            if row.get('grade') not in grades:
                continue
            if not _aptitude_ok(row, aptitude, allowed_dist):
                continue
            by_turn.setdefault(day, []).append(row)
        return by_turn

    by_turn = _collect(_PRIMARY_APT)
    if not by_turn and isinstance(aptitude, (list, tuple)) and len(aptitude) >= 6:
        by_turn = _collect(_FALLBACK_APT)

    sorted_turns = sorted(by_turn)
    today = sorted(
        by_turn.get(turn, ()),
        key=lambda r: (_GRADE_RANK.get(r.get('grade'), 0), r.get('fan_requirement') or 0),
        reverse=True,
    )
    return sorted_turns, today


def evaluate_proactive_quota_race(p, plan, state, hud, entry, *, last_day_meet_rescue=False, calendar_map=None):
    """Decide whether to swap this turn for a proactive quota race."""
    turn = hud.get('turn') if isinstance(hud, dict) else None
    quota = active_quota_goal(p, plan, state, turn)
    if not quota:
        return None
    eligible_turns, races_today = eligible_quota_turns(plan, state, turn, quota, calendar_map=calendar_map)
    if turn not in eligible_turns or not races_today:
        return None

    board = (entry or {}).get('board') or {}
    decision = (entry or {}).get('decision') or {}
    slack = len(eligible_turns) - quota['need_races']
    streak = int(board.get('race_streak') or 0)
    vital = int(board.get('vital') if board.get('vital') is not None else (hud.get('vital') or 0))
    action = decode_action(decision['index'])

    # Tier 1: Mandatory survival window
    if slack <= 0 or (
        quota['kind'] == 'placement'
        and quota['need_races'] >= 2
        and slack <= 1
        and streak < 2
        and not last_day_meet_rescue
    ):
        return dict(
            run=True,
            urgency='deadline',
            reason='quota_deadline_must_race',
            quota=quota,
            slack=slack,
            eligible_left=len(eligible_turns),
            race=races_today[0],
        )

    # Tier 2: Opportunistic weak training turn
    if slack >= 1 and streak < 2 and vital >= 28 and not last_day_meet_rescue:
        if action.kind in ('rest', 'outing') and vital >= 50:
            return dict(
                run=True,
                urgency='weak_turn',
                reason='weak_turn_rest_with_high_vital',
                quota=quota,
                slack=slack,
                eligible_left=len(eligible_turns),
                race=races_today[0],
            )
        if action.kind == 'train' and not action.consult:
            tabs = (entry or {}).get('tabs') or ()
            trainings = board.get('trainings') or ()
            tab = (tabs[action.slot] if action.slot < len(tabs) else None) or {}
            trow = (trainings[action.slot] if action.slot < len(trainings) else None) or {}
            shining = bool(trow.get('shining')) or any(
                isinstance(c, dict) and c.get('shining') for c in (tab.get('cards') or ())
            )
            gain_sum = sum(int(v or 0) for v in (tab.get('gain') or ())[:5])
            card_count = len(tab.get('cards') or ())
            level_gain = int(tab.get('level_gain') or trow.get('level_gain') or 0)
            weak_cap = 24 if turn < 36 else 34
            if not shining and gain_sum <= weak_cap and card_count <= 1 and level_gain <= 6:
                return dict(
                    run=True,
                    urgency='weak_turn',
                    reason='weak_training_turn',
                    quota=quota,
                    slack=slack,
                    eligible_left=len(eligible_turns),
                    race=races_today[0],
                )
    return None
