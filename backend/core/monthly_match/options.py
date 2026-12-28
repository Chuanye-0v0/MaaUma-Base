"""Monthly Match uses the game's free counter first, then explicitly capped RP."""

TRACKS = {'sprint':'短距离', 'mile':'英里', 'medium':'中距离', 'long':'长距离', 'dirt':'泥地'}


def normalize_options(options=None):
    raw = {} if options is None else options
    if not isinstance(raw, dict) or set(raw) - {'track','max_rp'}:
        raise ValueError('monthly_match_options_invalid')
    target = raw.get('track', 'highest')
    if type(target) is not str or target not in ('highest', *TRACKS):
        raise ValueError('monthly_match_track_invalid')
    cap = raw.get('max_rp', 0)
    if type(cap) is not int or not 0 <= cap <= 5:
        raise ValueError('monthly_match_max_rp_invalid')
    return dict(track=target, max_rp=cap)
