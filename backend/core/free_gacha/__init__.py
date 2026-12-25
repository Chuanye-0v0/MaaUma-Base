"""Zero-cost free gacha pull options validation."""
from __future__ import annotations

SCOPES = ('auto', 'support', 'uma')
DEFAULT_PICKUP_SLOTS = (1, 9)


def validate_options(options):
    if options is None:
        return dict(scope='auto')
    allowed = {'scope', 'pickup_slots', 'auto_custom_pickup'}
    if not isinstance(options, dict) or set(options) - allowed:
        raise ValueError('free_gacha_options_invalid')
    scope = options.get('scope', 'auto')
    if not isinstance(scope, str) or scope not in SCOPES:
        raise ValueError('free_gacha_options_invalid')
    result = dict(scope=scope)
    if 'auto_custom_pickup' in options:
        auto = options['auto_custom_pickup']
        if type(auto) is not bool:
            raise ValueError('free_gacha_options_invalid')
        result['auto_custom_pickup'] = auto
    if 'pickup_slots' in options:
        slots = options['pickup_slots']
        if (not isinstance(slots, (list, tuple)) or len(slots) != 2
                or any(type(s) is not int or not 1 <= s <= 10 for s in slots)
                or slots[0] == slots[1]):
            raise ValueError('free_gacha_options_invalid')
        result['pickup_slots'] = [slots[0], slots[1]]
    return result
