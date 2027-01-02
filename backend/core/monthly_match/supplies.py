"""RP top-ups for a verified monthly race, separate from the race admission."""
from .options import races_left

PAGES = {'refill_select', 'refill_count', 'refill_done'}
ACTIONS = {'open_refill', 'select_jelly', 'plus_refill', 'minus_refill', 'cancel_refill',
           'confirm_refill', 'close_refill_done', 'close_refill'}


def _require(condition):
    if not condition:
        raise RuntimeError('monthly_match_refill_unverified')


def _can_refill(s):
    left = races_left(s)
    return (left is not None and left > 0 and not s.get('pending')
            and s.get('jelly_used', 0) <= s['rp_used'] and not s.get('awaiting_rp')
            and s.get('phase') == 'lineup' and s.get('horse') and s.get('track')
            and s.get('free_at_hub') == 0 and not s.get('exhausted'))


def begin(obs, s):
    """Only from zero RP and an already selected, non-free regular race."""
    _require(_can_refill(s) and not s.get('refill') and obs.get('slots_empty') is True
             and all(type(obs.get(k)) is int for k in ('price','rp','rp_after'))
             and obs['price'] == 1 and obs['rp'] == obs['rp_after'] == 0
             and 'enter_race' not in obs['actions'])
    return 'open_refill'


def _verified_use(obs, ref):
    n = obs.get('quantity')
    stock = obs.get('stock_before')
    remaining = obs.get('stock_after')
    rp = obs.get('rp_after')
    return (all(type(v) is int for v in (n, stock, remaining, rp))
            and 1 <= n <= 5 and n == rp and stock == ref.get('stock')
            and stock - remaining == n and remaining >= 0)


def choose_refill(obs, s):
    ref = s.get('refill')
    _require(_can_refill(s) and isinstance(ref,dict))
    page = obs['page']
    actions = obs['actions']
    stage = ref.get('stage')
    if page not in PAGES:
        if stage == 'submitted' and page == 'items' and obs.get('rp'):
            raise RuntimeError('monthly_match_refill_receipt_missing')
        return None
    _require(obs.get('item') == 'mini_jelly')
    if page == 'refill_select':
        if stage == 'natural':
            return 'close_refill' if 'close_refill' in actions else None
        if stage != 'opening':
            return None
        stock = obs.get('stock_before')
        if stock in (0,None):
            return 'close_refill' if 'close_refill' in actions else None
        _require(type(stock) is int and stock > 0)
        return 'select_jelly' if 'select_jelly' in actions else None
    if page == 'refill_done':
        _require(stage == 'submitted' and _verified_use(obs, ref)
                 and obs['quantity'] == ref['quantity'] and obs.get('rp_before') == 0)
        return 'close_refill_done' if 'close_refill_done' in actions else None
    # The same dialog can linger after pressing Confirm. Never send it twice.
    if stage in ('submitted','natural'):
        return None
    if obs.get('quantity') is None:
        # RP may regenerate during the dialog. Exit the picker and verify the
        # current balance again on the actual entry screen instead of refilling.
        before, after, rp = (obs.get(k) for k in ('stock_before','stock_after','rp_after'))
        if (stage == 'selected' and 'cancel_refill' in actions
                and all(type(v) is int for v in (before,after,rp))
                and before == ref['stock'] and 0 <= after < before and 0 < before-after < rp <= 5):
            return 'cancel_refill'
        return None
    _require(stage == 'selected' and _verified_use(obs,ref))
    n = obs['quantity']
    target = min(5, races_left(s), ref['stock'])
    if n == target:
        if 'confirm_refill' not in actions:
            return None
        offer = actions['confirm_refill']
        _require(offer.get('resource_kind') == 'mini_jelly'
                 and offer.get('effect') == 'resource'
                 and all(offer.get(k)==obs[k] for k in ('quantity','stock_before','stock_after')))
        return 'confirm_refill'
    if n == ref.get('last_quantity'):
        return None
    return 'plus_refill' if n < target else 'minus_refill'


def record_refill(s, action, fresh):
    """Write the intent before dispatch. Only a matching inventory receipt settles it."""
    if action == 'open_refill':
        s['refill'] = dict(stage='opening')
    elif action == 'select_jelly':
        s['refill'] = dict(stage='selected',stock=fresh['stock_before'])
    elif action in ('plus_refill','minus_refill'):
        s['refill']['last_quantity'] = fresh['quantity']
    elif action == 'cancel_refill':
        s['refill']['stage'] = 'natural'
    elif action == 'confirm_refill':
        s['refill'].update(stage='submitted', quantity=fresh['quantity'], frame=fresh['frame_sha256'])
    elif action == 'close_refill_done':
        s['jelly_used'] = s.get('jelly_used',0) + fresh['quantity']
        s['awaiting_rp'] = fresh['rp_after']
        s['refill'] = None
    elif action == 'close_refill':
        s.update(refill=None, exhausted=s['refill']['stage'] != 'natural')
    else:
        raise RuntimeError('monthly_match_refill_action_invalid')


def valid_pending(s):
    ref = s.get('refill')
    if ref is None:
        expected = s.get('awaiting_rp')
        return expected is None or (type(expected) is int and 1 <= expected <= 5
                                    and not s.get('pending') and s.get('phase') == 'lineup'
                                    and s.get('jelly_used',0) >= expected)
    if not isinstance(ref,dict) or not _can_refill(s):
        return False
    if ref.get('stage') == 'opening':
        return True
    if type(ref.get('stock')) is not int or ref['stock'] <= 0:
        return False
    if ref.get('stage') in ('selected','natural'):
        return True
    return (ref.get('stage') == 'submitted' and type(ref.get('quantity')) is int
            and ref['quantity'] == min(5,ref['stock'],races_left(s))
            and bool(ref.get('frame')))
