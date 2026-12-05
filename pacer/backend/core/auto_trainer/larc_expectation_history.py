"""Run-local expectation observations and action-attributed growth history."""
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3
from statistics import median
from typing import NamedTuple

from core.auto_trainer.larc_calendar import FORCED_RACES, is_overseas, period_ordinal

TRANSITION_SCHEMA = 'larc.expectation_transition.v1'
EXPECTATION_FILE = 'larc_expectation.sqlite3'
DROP_TOLERANCE = 3.
ORDINARY_JUMP_LIMIT = 30.
PRE_DEBUT_CEILING = 40.
IMPLAUSIBLE_DOMESTIC_JUMP = 40.


class _Checkpoint(NamedTuple):
    turn: int
    day: int | None
    frame: str
    high_water: float | None
    pending: float | None
    low_anchor: float | None = None
    low_count: int = 0
    low_agreement: bool = False


def _number(value):
    return type(value) in {int, float} and isfinite(value) and 0 <= value <= 200


def _classify(value, turn, day, frame, agreement, previous, pre_debut):
    if previous is not None and turn < previous.turn:
        return 'older_turn'
    if pre_debut is None:
        pre_debut = day is not None and day < 12
    if pre_debut and value > PRE_DEBUT_CEILING:
        return 'above_pre_debut_ceiling'
    if previous is None or previous.high_water is None:
        return None
    high_water = previous.high_water
    if value < high_water - DROP_TOLERANCE:
        return 'below_high_water'
    if value <= high_water + ORDINARY_JUMP_LIMIT:
        return None
    special_interval = day is not None and (is_overseas(day) or day - 1 in FORCED_RACES)
    if not special_interval and value >= high_water + IMPLAUSIBLE_DOMESTIC_JUMP:
        return 'implausible_domestic_jump'
    pending = previous.pending
    if pending is not None and frame != previous.frame:
        if (turn == previous.turn + 1 and (day is None or previous.day is None or day > previous.day)
                and pending - DROP_TOLERANCE <= value <= pending + ORDINARY_JUMP_LIMIT):
            return None
        # An already available second home frame can settle an expedition or
        # major-race gain immediately. Two OCR crops of one frame can share
        # the same digit error, even on those dates.
        if (turn == previous.turn and special_interval and day == previous.day and agreement
                and value == pending):
            return None
    return 'unconfirmed_jump'


def _track_lower_read(previous, current, value, agreement):
    # low_anchor belongs to the checkpoint's turn. Replaying that turn cannot
    # supply a second vote, and conflicting reads break the streak.
    count = 1
    if previous.low_anchor is not None and current.turn == previous.turn:
        if value == previous.low_anchor:
            return previous._replace(low_agreement=previous.low_agreement or agreement), 'below_high_water'
        count = 0
    elif previous.low_count and current.turn == previous.turn + 1:
        if previous.low_anchor - DROP_TOLERANCE <= value <= previous.low_anchor + ORDINARY_JUMP_LIMIT:
            count = previous.low_count + 1
            if count >= 3 or (previous.low_agreement and agreement):
                return current._replace(high_water=value), None
        else:
            # The conflicting reading cannot also seed the next streak.
            count = 0
    return current._replace(low_anchor=value, low_count=count, low_agreement=agreement), 'below_high_water'


def _advance(previous, turn, day, frame, value, agreement=False, pre_debut=None):
    reason = _classify(value, turn, day, frame, agreement, previous, pre_debut)
    if reason == 'older_turn':
        return previous, reason
    high_water = previous.high_water if previous else None
    if not reason:
        high_water = value if high_water is None else max(high_water, value)
    pending = value if reason == 'unconfirmed_jump' else None
    current = _Checkpoint(turn, day, frame, high_water, pending)
    if reason == 'below_high_water':
        return _track_lower_read(previous, current, value, agreement)
    return current, reason


def _legacy_anchor(session, run, turn):
    """Resume from agreeing tab observations in older, run-bound career records."""
    path = session / 'larc_attribute_history.json'
    if not path.is_file() or any((session / 'live_takeover_history').glob('career_reset_*')):
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or data.get('run_session_id') != run
            or not isinstance(data.get('samples'), list)):
        return None
    from core.auto_trainer.larc_phase_memory_io import _planned
    samples = [s for s in data['samples'] if isinstance(s, dict)
               and type(s.get('turn_index')) is int and s['turn_index'] < turn
               and isinstance(s.get('forecast_metadata'), dict) and isinstance(s.get('period'), dict)
               and s.get('run_session_id', run) == run and not _planned(s)
               and not s.get('simulation') and 'simulation_truth' not in s]
    previous = None
    for sample in sorted(samples, key=lambda s: s['turn_index']):
        values = {m['expectation'] for m in sample['forecast_metadata'].values()
                  if isinstance(m, dict) and _number(m.get('expectation'))
                  and m.get('run_session_id', run) == run and not _planned(m)}
        if len(values) == 1:
            value = values.pop()
            index = sample['turn_index']
            day = period_ordinal(sample['period'])
            frame = f'legacy-turn-{index}'
            previous, _ = _advance(previous, index, day, frame, value,
                                   pre_debut=sample['period'].get('pre_debut'))
    return previous


def _record_read(session, run, turn, day, frame, value, agreement, pre_debut=None):
    # A retry in another process must see the same high-water mark. A single
    # transaction also prevents an older turn from overwriting a newer one.
    with closing(sqlite3.connect(session / EXPECTATION_FILE, timeout=.5)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS expectation (run TEXT PRIMARY KEY, turn INTEGER, '
                   'day INTEGER, frame TEXT, high_water REAL, pending REAL)')
        columns = {info[1] for info in db.execute('PRAGMA table_info(expectation)')}
        for name, kind in (('low_anchor', 'REAL'), ('low_count', 'INTEGER NOT NULL DEFAULT 0'),
                           ('low_agreement', 'INTEGER NOT NULL DEFAULT 0')):
            if name not in columns:
                db.execute(f'ALTER TABLE expectation ADD COLUMN {name} {kind}')
        fields = ', '.join(_Checkpoint._fields)
        row = db.execute(f'SELECT {fields} FROM expectation WHERE run=?', (run,)).fetchone()
        previous = _Checkpoint(*row) if row else _legacy_anchor(session, run, turn)
        current, reason = _advance(previous, turn, day, frame, value, agreement, pre_debut)
        if current != previous or row is None:
            db.execute(f'INSERT OR REPLACE INTO expectation (run, {fields}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       (run, *current))
    return reason, current.high_water


def guard_menu_expectation(report, session, run, turn):
    """Project only a current-frame, career-consistent percentage into decision state."""
    state = report.get('state_context') or {}
    scenario = state.get('scenario_state') or {}
    growth = scenario.get('larc_growth_observation') or {}
    value = growth.get('expectation')
    if (scenario.get('scenario') != 'larc' or report.get('valid_for_training') is not True
            or 'expectation' not in growth):
        return
    frame = (report.get('source') or {}).get('sha256')
    reason, high_water = 'observation_binding_unknown', None
    if session is None:
        reason = 'run_session_unavailable'
    elif (_number(value) and run and type(turn) is int and state.get('turn') == growth.get('turn_index') == turn
            and growth.get('status') == 'accepted' and frame and growth.get('source_frame_sha256') == frame
            and growth.get('run_session_id', run) == run):
        period = scenario.get('larc_period') or {}
        date = ((period.get('value') or {}) if period.get('status') == 'verified'
                and period.get('source_frame_sha256') == frame else {})
        day = period_ordinal(date)
        evidence = (growth.get('evidence') or {}).get('expectation') or {}
        try:
            reason, high_water = _record_read(Path(session), run, turn, day, frame, value,
                                              evidence.get('read_mode') == 'same_frame_agreement',
                                              pre_debut=date.get('pre_debut'))
        except (OSError, sqlite3.Error):
            reason = 'history_unavailable'
    if reason:
        growth.pop('expectation')
        growth['expectation_quarantine'] = {'reason': reason, 'raw': value, 'high_water': high_water}
        if 'adaptation_points' not in growth:
            growth['status'] = 'unknown'


def with_current_transition(reference, snapshot, turn, run_id, transition):
    """Attach an optional already-executed receipt to current factual snapshot.

    Only the attribution reader receives this extra row. It is not a future
    training layout, does not replace an existing receipt, and cannot use a
    selected-but-unexecuted action as evidence. Conflicting receipts collapse
    to an unknown point in `_points` rather than choosing one.
    """
    if not isinstance(transition, dict) or not _number(snapshot.get('expectation')):
        return reference
    row = {'forecast_metadata': {'period': snapshot.get('period'),
        'source_turn_index': turn, 'run_session_id': run_id,
        'expectation': snapshot['expectation'], 'expectation_transition': transition}}
    return {**reference, 'phase_layouts': [*reference.get('phase_layouts', []), [row]]}


def _points(reference, as_of_turn, as_of_day, run_id):
    """Collapse tabs of one observed layout, not outcomes of suggested actions."""
    grouped = {}
    ignored = []
    for layout in reference.get('phase_layouts', []):
        if not isinstance(layout, (list, tuple)):
            continue
        for row in layout:
            metadata = row.get('forecast_metadata', {}) if isinstance(row, dict) else {}
            if not isinstance(metadata, dict):
                continue
            period = metadata.get('period', {})
            day = period_ordinal(period) if isinstance(period, dict) else None
            value = metadata.get('expectation')
            turn = metadata.get('source_turn_index')
            if day is None or not _number(value):
                continue
            if ((type(as_of_turn) is int and type(turn) is int and turn > as_of_turn)
                    or (as_of_day is not None and day > as_of_day)):
                ignored.append('future_snapshot')
                continue
            key = (day, turn if type(turn) is int else None)
            point = grouped.setdefault(key, {'day': day, 'turn': key[1], 'period': period,
                'values': set(), 'transitions': [], 'run_ids': set()})
            point['values'].add(float(value))
            stated = metadata.get('run_session_id')
            if isinstance(stated, str) and stated:
                point['run_ids'].add(stated)
            transition = metadata.get('expectation_transition')
            if isinstance(transition, dict) and transition not in point['transitions']:
                point['transitions'].append(transition)
    result = []
    for point in grouped.values():
        point['valid'] = len(point['values']) == 1 and len(point['transitions']) <= 1
        point['value'] = next(iter(point['values'])) if len(point['values']) == 1 else None
        point['transition'] = point['transitions'][0] if len(point['transitions']) == 1 else None
        point['run_id'] = run_id or (next(iter(point['run_ids'])) if len(point['run_ids']) == 1 else None)
        if len(point['run_ids']) > 1 or (run_id and point['run_ids'] and point['run_ids'] != {run_id}):
            point['valid'] = False
        result.append(point)
    result.sort(key=lambda p: (p['turn'] if p['turn'] is not None else -1, p['day']))
    return result, ignored


def _action(transition, before, after, expected_run):
    if not isinstance(transition, dict):
        return None, 'action_attribution_missing'
    if transition.get('schema_version') != TRANSITION_SCHEMA:
        return None, 'action_attribution_schema_unknown'
    if transition.get('execution_confirmed') is not True or transition.get('calendar_advanced') is not True:
        return None, 'action_not_confirmed_executed'
    source = transition.get('source')
    if (not isinstance(source, dict) or source.get('kind') != 'executed_action_receipt'
            or not any(isinstance(source.get(k), str) and source[k] for k in ('path', 'receipt_id'))):
        return None, 'execution_receipt_source_unknown'
    run = transition.get('run_session_id')
    if not isinstance(run, str) or not run or not expected_run or run != expected_run:
        return None, 'action_run_binding_unknown_or_mismatch'
    if (type(transition.get('from_turn_index')) is not int or type(transition.get('to_turn_index')) is not int
            or before['turn'] is None or after['turn'] is None
            or transition.get('from_turn_index') != before['turn']
            or transition.get('to_turn_index') != after['turn']
            or after['turn'] != before['turn'] + 1):
        return None, 'action_turn_binding_unknown_or_mismatch'
    if ((source.get('run_session_id') is not None and source['run_session_id'] != run)
            or (source.get('turn_index') is not None and source['turn_index'] != before['turn'])):
        return None, 'receipt_source_scope_mismatch'
    first, last = transition.get('from_period'), transition.get('to_period')
    if (not isinstance(first, dict) or not isinstance(last, dict)
            or period_ordinal(first) != before['day'] or period_ordinal(last) != after['day']):
        return None, 'action_period_binding_unknown_or_mismatch'
    kinds = transition.get('action_types', [transition.get('action_type')])
    if not isinstance(kinds, list) or not kinds or any(not isinstance(k, str) for k in kinds):
        return None, 'executed_action_type_unknown'
    aliases = {'training': 'train', 'sss': 'ss', 'fixed_race': 'race', 'race_fixed': 'race',
        'fan_race': 'race', 'optional_race': 'race', 'normal_outing': 'outing', 'mei_outing': 'outing',
        'friend_outing': 'outing'}
    kinds = {aliases.get(k.lower(), k.lower()) for k in kinds}
    if len(kinds) != 1:
        return 'composite', 'multiple_executed_actions_not_decomposed'
    kind = next(iter(kinds))
    return (kind, None) if kind in {'train', 'ss', 'race', 'rest', 'outing'} else (None, 'executed_action_type_unknown')


def ordinary_expectation_report(reference, *, run_id=None, as_of_turn=None, as_of_period=None):
    """Estimate only confirmed contiguous domestic TRAIN-associated growth.

    SS/races/rest/outings are reported under their own executed action, not
    borrowed as an unconditional income of future training. This is observed
    net interval change, not proof of a separate natural-reward component.
    """
    reference = reference if isinstance(reference, dict) else {}
    day = period_ordinal(as_of_period) if isinstance(as_of_period, dict) else None
    points, ignored = _points(reference, as_of_turn, day, run_id)
    edges = []
    segment = 0
    high_water = None
    recovering = False
    for before, after in zip(points, points[1:]):
        entry = {'from_turn_index': before['turn'], 'to_turn_index': after['turn'],
            'from_ordinal': before['day'], 'to_ordinal': after['day'], 'action_type': None,
            'observed_delta': None, 'credited_to_training_growth': False, 'segment': segment}
        if not before['valid'] or not after['valid']:
            entry['reason'] = 'conflicting_snapshot_or_attribution';segment += 1;recovering = False;high_water = None
        elif (after['day'] != before['day'] + 1
                or after['period'].get('year_index') != before['period'].get('year_index')
                or is_overseas(before['day']) != is_overseas(after['day'])):
            entry['reason'] = 'noncontiguous_or_phase_boundary';segment += 1;recovering = False;high_water = after['value']
        else:
            delta = after['value'] - before['value'];entry['observed_delta'] = delta
            high_water = before['value'] if high_water is None else max(high_water, before['value'])
            if delta < 0:
                entry['reason'] = 'expectation_drop_quarantined';segment += 1;recovering = True
            elif recovering:
                entry['reason'] = 'rebound_not_credited_reanchor_only'
                if after['value'] >= high_water:
                    recovering = False;high_water = after['value']
            else:
                expected_run = run_id or before['run_id']
                kind, reason = _action(after['transition'], before, after, expected_run)
                entry['action_type'] = kind
                if reason:
                    entry['reason'] = reason
                elif is_overseas(before['day']):
                    entry['reason'] = 'overseas_interval_not_domestic_training_income'
                elif kind != 'train':
                    entry['reason'] = 'income_bound_to_' + kind + '_action'
                else:
                    entry['credited_to_training_growth'] = True;entry['reason'] = 'confirmed_contiguous_domestic_train'
                high_water = max(high_water, after['value'])
        entry['segment'] = segment;edges.append(entry)
    # Do not carry an earlier phase/ambiguous reset's slope into the latest
    # ordinary segment. Recovery from a dropped read only establishes an anchor.
    rates = [e['observed_delta'] for e in edges
        if e['credited_to_training_growth'] and e['segment'] == segment]
    status = 'observed_training_intervals' if len(rates) >= 2 else 'unknown_insufficient_attributed_training_intervals'
    estimate = min(1.25, median(rates) * .5) if len(rates) >= 2 else 0.
    return {'schema_version': 'larc.expectation_attribution.v1', 'status': status,
        'training_growth_per_action_estimate': estimate, 'credited_training_interval_count': len(rates),
        'training_interval_deltas': rates, 'forecast_credit': .5, 'forecast_cap': 1.25,
        'no_credit_is_not_a_measurement_of_zero_natural_growth': True,
        'no_credit_due_to_unknown_attribution': len(rates) < 2,
        'basis': 'executed-receipt-bound contiguous domestic training intervals; SS/race changes never naturalized',
        'other_action_income_is_not_added_to_future_training': True,
        'missing_or_ambiguous_attribution_does_not_block_execution': True,
        'action_associated_changes': {kind: [e['observed_delta'] for e in edges
            if e['action_type'] == kind and e['observed_delta'] is not None]
            for kind in ('train', 'ss', 'race', 'rest', 'outing', 'composite')},
        'ignored_snapshots': ignored, 'intervals': edges}
