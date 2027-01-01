"""Shared UAF fan and placement checks. An estimate never authorizes race entry."""
from __future__ import annotations

from ..career_runtime.races import FanReading, fan_reading, placement_gap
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


def _fan_goal(plan, state, turn):
    """Bind to the next objective only, not a later fan mission or a scheduled race."""
    if type(turn) is not int:
        return None
    conditions = [x for x in plan.get('condition_goals') or () if isinstance(x, dict)
                  and type(x.get('turn')) is int and x['turn'] >= turn]
    days = [d for d in plan.get('condition_days') or () if type(d) is int and d >= turn]
    fixed = [d for d in state.get('uaf_fixed', plan.get('goals') or ()) if type(d) is int and d >= turn]
    if not conditions:
        # Old snapshots without typed objectives still require an explicit fan banner.
        return None if plan.get('condition_goals') else (_deadline_for_type(plan, turn, 3), None)
    deadline = min([x['turn'] for x in conditions] + days + fixed)
    current = [x for x in conditions if x['turn'] == deadline]
    if len(current) != 1 or current[0].get('condition_type') != 3:
        return None
    target = current[0].get('condition_value')
    if type(target) is not int or target <= 0:
        return None
    return deadline, target


def read_fan_objective(p, plan, state, turn, *, hud=None, warning=False):
    goal = _fan_goal(plan, state, turn)
    if goal is None:
        return FanReading(conflict=True)
    last = state.get('fan_objective') or {}
    if (goal[1] and last.get('complete') and last.get('deadline') == goal[0]
            and last.get('total') == goal[1] and type(last.get('turn')) is int and last['turn'] <= turn):
        return FanReading(goal[1], complete=True)
    return fan_reading(p, hud=hud, target=goal[1], from_warning=warning)


def _fan_quota(reading, deadline):
    if not reading.gap or deadline is None:
        return None
    return dict(kind='fan', gap=reading.gap, total=reading.total, deadline=deadline,
                fans=reading.total-reading.gap if reading.total else None, need_races=1)


def active_quota_goal(p, plan, state, turn, *, hud=None):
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
        return dict(kind='placement', need_races=int(placement['count']),
                    placement=placement, deadline=deadline)

    goal = _fan_goal(plan, state, turn)
    if goal is None:
        return None
    reading = read_fan_objective(p, plan, state, turn, hud=hud)
    return _fan_quota(reading, goal[0])


def _busy(plan, state):
    fixed = state.get('uaf_fixed', plan.get('goals') or ())
    scheduled = state.get('uaf_schedule', plan.get('schedule') or {})
    return {int(d) for d in (*fixed, *scheduled) if type(d) is int or str(d).isdecimal()}


def _fan_windows(plan, state, turn, quota, calendar_map=None):
    """One opportunity per free date. No projected win can unlock a later race."""
    from .plan import race_map
    from ..uaf_n1l_ace.pt_layer import load_races
    limits = load_races()
    calendar = race_map() if calendar_map is None else calendar_map
    busy = _busy(plan, state)
    aptitude = plan.get('aptitude') or ()
    total = quota.get('total')
    if total is None:
        total = (_fan_goal(plan, state, turn) or (None, None))[1]
    fans = total - quota['gap'] if type(total) is int else None
    by_day = {}
    blocked = []
    # Do not postpone a race by assuming that the objective check itself
    # leaves a free action. If it actually does, today's HUD can still use it.
    last_day = turn if turn == quota['deadline'] else quota['deadline'] - 1
    if fans is not None and fans >= 0 and isinstance(aptitude,(list,tuple)) and len(aptitude) >= 6:
        for rid, (day, row) in calendar.items():
            if (type(day) is not int or not turn <= day <= last_day
                    or day in busy or in_summer_camp(day) or row.get('grade') not in _GRADE_RANK
                    or not _aptitude_ok(row, aptitude, _PRIMARY_APT)):
                continue
            # In the CN calendar fan_requirement is the first prize. Entry
            # thresholds come from the independent, date-bound eligibility data.
            rule = limits.get(rid)
            minimum = row.get('min_fans')
            if rule is not None:
                if rule['turn'] != day or rule['grade'] != row['grade']:
                    continue
                minimum = rule.get('min_fans')
            reward = row.get('fan_reward', row.get('fan_requirement'))
            if (type(minimum) is not int or minimum < 0 or type(reward) is not int
                    or reward <= 0 or row.get('eligible') is False or row.get('locked')):
                continue
            if minimum > fans:
                blocked.append(dict(turn=day, name=row['name_zh_cn'], min_fans=minimum))
                continue
            by_day.setdefault(day, []).append(dict(row, race_id=rid, min_fans=minimum, fan_reward=reward))
    days = sorted(by_day)
    best = []
    for day in days:
        by_day[day].sort(key=lambda x: (x['fan_reward'] >= quota['gap'], _GRADE_RANK[x['grade']],
                                        x['fan_reward']), reverse=True)
        row = max(by_day[day], key=lambda x: (x['fan_reward'], _GRADE_RANK[x['grade']]))
        best.append(dict(turn=day, name=row['name_zh_cn'], grade=row['grade'],
                         min_fans=row['min_fans'], reward=row['fan_reward']))
    future = sum(x['reward'] for x in best if x['turn'] > turn)
    needed = 0
    left = quota['gap']
    for reward in sorted((x['reward'] for x in best), reverse=True):
        needed += 1
        left -= reward
        if left <= 0:
            break
    return dict(days=days, today=by_day.get(turn, []), windows=best, below_threshold=blocked,
                future_covers=future >= quota['gap'], need_races=needed + int(left > 0))


def fan_warning_plan(p, plan, state, turn):
    """A reminder may cover the HUD before the preceding action is settled."""
    if type(turn) is not int or turn < 12:
        return None
    if (turn in state.get('uaf_fixed',plan.get('goals',())) or state.get('maiden_check_turn') == turn
            or (plan.get('condition_goals') and turn in _busy(plan, state))):
        return dict(cancel=True, reason='reserved_turn', turn=turn)
    goal = _fan_goal(plan, state, turn)
    if not goal:
        return None
    deadline, total = goal
    reading = read_fan_objective(p, plan, state, turn, warning=True)
    if reading.complete:
        return dict(cancel=True, reason='goal_complete', turn=turn)
    source = 'banner'
    last = state.get('fan_objective') or {}
    if (not reading.gap and not reading.conflict and total and last.get('total') == total
            and last.get('deadline') == deadline and last.get('turn') in (turn-1, turn)):
        if last.get('complete'):
            return dict(cancel=True, reason='goal_complete', turn=turn)
        gap = last.get('gap')
        if type(gap) is int and 0 < gap < total:
            # An adjacent reading is a conservative bound for postponement
            # only. Never use it to authorize a race or settle the pending turn.
            reading = FanReading(total, gap)
            source = 'prior_hud'
    quota = _fan_quota(reading, deadline)
    if not quota and total and turn < deadline-1 and state.get('fan_warning_cancelled_turn') != turn:
        # The modal may hide the only current read. This permits a fresh look
        # at home, never an entry based on a fabricated gap.
        return dict(cancel=True, reason='inspect_home', turn=turn, deadline=deadline)
    if not quota:
        return None
    windows = _fan_windows(plan, state, turn, quota)
    defer = windows['future_covers'] and state.get('fan_warning_cancelled_turn') != turn
    reason = ('later_graded_race' if defer else
              'warning_repeated' if windows['future_covers'] else 'insufficient_windows')
    return dict(turn=turn, cancel=defer, reason=reason, source=source, gap=quota['gap'],
                fans=quota['fans'], deadline=deadline, windows=windows['windows'],
                below_threshold=windows['below_threshold'])


def remember_fan_objective(p, plan, state, hud):
    turn = hud['turn']
    goal = _fan_goal(plan, state, turn)
    if not goal or not goal[1]:
        return None
    status = read_fan_objective(p, plan, state, turn, hud=hud)
    if not status.complete and not status.gap:
        return None
    return dict(turn=turn, deadline=goal[0], total=goal[1], gap=status.gap, complete=status.complete)


def followup_needs_list(p, plan, state, hud):
    """An unfilled backup race should not cause an unconditional second entry."""
    turn = hud['turn']
    quota = active_quota_goal(p, plan, state, turn, hud=hud)
    if not quota or quota['kind'] != 'fan' or turn in _busy(plan, state):
        return False
    window = _fan_windows(plan, state, turn, quota)
    return not window['today'] and not window['future_covers']


def list_fan_window(plan, state, turn, reading):
    """Recheck the preview after returning to the actual, dated race list."""
    goal = _fan_goal(plan, state, turn)
    if not goal or not goal[1] or reading.complete or reading.conflict:
        return None
    quota = _fan_quota(reading, goal[0])
    return _fan_windows(plan, state, turn, quota) if quota else None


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
    if quota['kind']=='fan':
        windows = _fan_windows(plan, state or {}, turn, quota, calendar_map)
        return windows['days'], windows['today']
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


def evaluate_proactive_quota_race(p, plan, state, hud, entry, *, last_day_meet_rescue=False, calendar_map=None, audit=None):
    """Decide whether to swap this turn for a proactive quota race."""
    turn = hud.get('turn') if isinstance(hud, dict) else None
    quota = active_quota_goal(p, plan, state, turn, hud=hud)
    if not quota:
        return None
    window = None
    if quota['kind'] == 'fan':
        window = _fan_windows(plan, state, turn, quota, calendar_map)
        eligible_turns, races_today = window['days'], window['today']
        quota['need_races'] = window['need_races']
        if audit is not None:
            audit.update(turn=turn, gap=quota['gap'], fans=quota['fans'], deadline=quota['deadline'],
                         windows=window['windows'], below_threshold=window['below_threshold'],
                         future_covers=window['future_covers'], today_eligible=bool(races_today))
    else:
        eligible_turns, races_today = eligible_quota_turns(plan, state, turn, quota, calendar_map=calendar_map)
    if window and not races_today and not window['future_covers'] and turn not in _busy(plan, state):
        # The graded calendar does not include ordinary OP races. Ask the
        # actual list only when a fan goal is still due and time is short.
        if (turn >= quota['deadline']-1 or state.get('fan_warning_cancelled_turn') == turn):
            return dict(run=True, urgency='deadline', reason='fan_emergency_list',
                        quota=quota, slack=-1, eligible_left=len(eligible_turns), race=None)
    if turn not in eligible_turns or not races_today:
        return None

    board = (entry or {}).get('board') or {}
    decision = (entry or {}).get('decision') or {}
    slack = len(eligible_turns) - quota['need_races']
    streak = int(board.get('race_streak') or 0)
    vital = int(board.get('vital') if board.get('vital') is not None else (hud.get('vital') or 0))

    # Tier 1: Mandatory survival window
    if (window is not None and not window['future_covers']) or slack <= 0 or (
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
    if type(decision.get('index')) is not int:
        return None
    action = decode_action(decision['index'])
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
            selected = decision.get('option') or {}
            shining = bool(selected.get('rainbow')) or bool(trow.get('shining')) or any(
                isinstance(c, dict) and c.get('shining') for c in (tab.get('cards') or ())
            )
            gains = tab.get('gain') or ()
            if window is not None and (len(gains) < 5 or any(type(x) is not int for x in gains[:5])):
                return None
            gain_sum = sum(int(v or 0) for v in gains[:5])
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
