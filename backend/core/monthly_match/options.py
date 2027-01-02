"""Monthly regular races. Only an explicit total opts in to using existing jelly."""

TRACKS = {'sprint':'短距离', 'mile':'英里', 'medium':'中距离', 'long':'长距离', 'dirt':'泥地'}


def normalize_options(options=None):
    raw = {} if options is None else options
    if not isinstance(raw, dict) or set(raw) - {'track','max_rp','max_races'}:
        raise ValueError('monthly_match_options_invalid')
    target = raw.get('track', 'highest')
    if type(target) is not str or target not in ('highest', *TRACKS):
        raise ValueError('monthly_match_track_invalid')
    cap = raw.get('max_rp', 0)
    if type(cap) is not int or not 0 <= cap <= 5:
        raise ValueError('monthly_match_max_rp_invalid')
    total = raw.get('max_races', 0)
    if type(total) is not int or not 0 <= total <= 100 or ('max_races' in raw and cap):
        raise ValueError('monthly_match_max_races_invalid')
    if total:
        return dict(track=target, max_races=total)
    # Preserve old active attempts and their original natural-RP-only limits.
    return dict(track=target, max_rp=cap)


def races_left(record):
    """None means legacy allowances (including the free-only default)."""
    total = record['options'].get('max_races')
    return total - record['free_completed'] - record['rp_used'] if total else None


def valid_counts(record, options):
    free, rp = record.get('free_completed'), record.get('rp_used')
    jellies = record.get('jelly_used', 0)
    if not all(type(n) is int and n >= 0 for n in (free, rp, jellies)) or free > 5:
        return False
    if record.get('races_completed', free + rp) != free + rp:
        return False
    total = options.get('max_races')
    if total:
        return free + rp <= total and free + jellies <= total
    return rp <= options['max_rp'] and jellies == 0
