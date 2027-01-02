"""Current-account monthly regular matches. The runner owns the original RP ledger."""
import json
from pathlib import Path

from core.monthly_match.options import normalize_options, valid_counts
from core.monthly_match.supplies import valid_pending


STATE_FILE = 'monthly-match-state.json'


def validate_options(options):
    if not isinstance(options, dict):
        raise ValueError('monthly_match_options_invalid')
    return normalize_options(options)


def _counts_valid(record, options):
    return valid_counts(record, options)


def _conflict(record):
    outcome = record.get('action_outcome') or {}
    return (record.get('account_conflict') or record.get('account_paused')
            or record.get('reason') == 'account_connection_conflict'
            or not isinstance(outcome, dict) or outcome.get('decision') == 'pause_account')


def resumable(output, marker, result):
    """Inspect only a validated public attempt directory, without touching the device."""
    if not output or _conflict(result) or result.get('ok') is True:
        return False
    try:
        if not result and (output/'adapter_result.json').exists():
            return False
        path = output / STATE_FILE
        if path.resolve() != path:
            return False
        state = json.loads(path.read_bytes())
        options = validate_options(marker.get('options'))
        return (isinstance(state, dict) and state.get('endpoint') == marker['endpoint']
                and validate_options(state.get('options')) == options
                and _counts_valid(state, options) and valid_pending(state)
                and 'pending' in state and (state['pending'] is None or isinstance(state['pending'], dict)))
    except (OSError, TypeError, ValueError, KeyError, RuntimeError):
        return False


def active_source(root, options, endpoint):
    from desktop.mfa_attempt_review import _load
    try:
        loaded = _load(root)
        if loaded is None:
            return None
        view, output, marker = loaded
        if (view['task'] == 'monthly_match' and view['can_resume'] and marker['endpoint'] == endpoint
                and validate_options(marker.get('options')) == options):
            return output
    except (OSError, TypeError, ValueError, RuntimeError) as error:
        raise RuntimeError('monthly_match_active_source_mismatch') from error
    raise RuntimeError('monthly_match_active_source_mismatch')


def execute(options, *, endpoint, adb_path, output, emit, stop, resume_from=None):
    from core.monthly_match.runner import run
    if resume_from is not None and Path(resume_from).resolve() != Path(output).resolve():
        raise RuntimeError('monthly_match_active_source_mismatch')
    return run(validate_options(options), endpoint=endpoint, adb_path=adb_path, output=output,
               emit=emit, stop=stop, resume_from=resume_from)


def classify(result, endpoint, options):
    observed = result.get('last_observation') or {}
    outcome = result.get('action_outcome') or {}
    verified = (result.get('kind') == 'monthly_match' and result.get('ok') is True
                and not result.get('dry_run') and result.get('pending') is False
                and result.get('reason') == 'monthly_match_home_verified'
                and not _conflict(result) and outcome.get('execution_status') not in ('unknown', 'uncertain', 'partial')
                and isinstance(observed, dict) and observed.get('page') == 'home' and observed.get('endpoint') == endpoint
                and _counts_valid(result, options) and not result.get('refill_pending'))
    done = (verified and result.get('status') == 'done' and not result.get('skipped')
            and not result.get('skip_reason') and
            (not options.get('max_races') or result.get('exhausted') is True
             or result['free_completed'] + result['rp_used'] == options['max_races']))
    skipped = (verified and result.get('status') == 'skipped' and result.get('skip_reason') == 'event_unavailable'
               and result['free_completed'] == result['rp_used'] == result.get('jelly_used', 0) == 0)
    return dict(ok=bool(done or skipped), game_task_complete=bool(done),
                skipped=bool(skipped), skip_verified=bool(skipped))
