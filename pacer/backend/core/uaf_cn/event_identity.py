"""Rare UAF fallback for a missing event title, using complete ordered effect rows."""
from functools import lru_cache
import json
import re

from .device import Hold, norm
from .event_routes import skill_library


def _line(text):
    text = norm(text)
    parts = re.findall(r'[^+-]+[+-]\d+', text)
    if not parts or ''.join(parts) != text:
        return None
    return tuple(sorted(parts))


def _expected(option, names, skills, labels):
    """Only deterministic effects with an explicit named skill and owner."""
    parts = []
    hints = []
    owners = set()
    for part in option.get('reference_effects') or ():
        if not isinstance(part, list) or len(part) not in (2, 3):
            return None
        code, value = part[:2]
        if not re.fullmatch(r'[+-]\d+', str(value)):
            return None
        if code == 'sk' and len(part) == 3:
            try:
                label = skills.get(part[2])['name_zh_cn'] + '启发等级'
            except (KeyError, ValueError):
                return None
            hints.append(str(part[2]))
        elif code == 'bo' and len(part) == 3 and str(part[2]) in names:
            label = names[str(part[2])] + '的友情槽'
            owners.add(str(part[2]))
        elif code in labels and len(part) == 2:
            label = labels[code]
        else:
            return None
        parts.append(norm(label + str(value)))
    if len(hints) != 1 or hints != list(map(str, option.get('skill_ids') or ())) or len(owners) != 1:
        return None
    return tuple(sorted(parts)), hints[0], owners.pop()


@lru_cache(maxsize=2)
def _index(folder):
    cards = json.loads((folder/'supports.json').read_bytes())['entries']
    names = {str(c['character_id']): c['character_name'] for c in cards
             if c.get('character_id') and c.get('character_name')}
    owners = {str(c['card_id']):str(c.get('character_id')) for c in cards}
    skills = skill_library()
    from .events import _EFFECT_LABELS, _REWARD_CODES
    labels = {code:_EFFECT_LABELS[key] for code,key in _REWARD_CODES.items() if code not in ('sk','bo')}
    index = {}
    for row in json.loads((folder/'events.json').read_bytes())['entries']:
        opts = row.get('options') or ()
        if len(opts) < 2 or not row.get('support_ids') or not all(
                isinstance(opt, dict) and opt.get('index') == i and opt.get('skill_ids')
                for i,opt in enumerate(opts,1)):
            continue
        parts = [_expected(opt,names,skills,labels) for opt in opts]
        if not all(parts) or len({p[1] for p in parts}) < 2:
            continue
        if {owners.get(str(card)) for card in row['support_ids']} != {p[2] for p in parts}:
            continue
        signature = tuple(p[0] for p in parts)
        # Do not use the user's choices to disambiguate the candidates.
        index.setdefault(tuple(sorted(signature)), []).append((signature,row))
    return index


def from_effects(assets, effects, state):
    if (len(effects)<2 or not all('启发等级' in text and '友情槽' in text for text in effects)):
        return None
    signature = tuple(_line(t) for t in effects)
    if not all(signature):
        return None
    try:
        matches = _index(assets.parent/'cn_uaf_end').get(tuple(sorted(signature)), ())
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if len(matches) != 1:
        return None
    expected, row = matches[0]
    if expected != signature:
        raise Hold('事件效果与资料中的选项顺序不一致，未点击')
    deck = state.get('locked_deck') or ()
    if deck and not set(str(c.get('card_id')) for c in deck).intersection(map(str,row['support_ids'])):
        return None
    return row
