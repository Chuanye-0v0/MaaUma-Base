"""Pure finished-horse identity matching for the Pacer inheritance picker.

entry_id identifies a local record only. Match the evidence visible in the
game, keeping the two grandparents' factors separate from the parent's.
"""
from functools import lru_cache
import json
from pathlib import Path
import re
from unicodedata import normalize


_STATS = ('speed', 'stamina', 'power', 'guts', 'wisdom')
_KIND = {'pink': 'red', '蓝': 'blue', '红': 'red', '绿': 'green', '白': 'white'}
_FACTOR = dict(zip(_STATS, '速度 耐力 力量 毅力 智力'.split()))
_FACTOR.update(wit='智力', intelligence='智力', turf='草地', dirt='泥地', short='短距离',
               sprint='短距离', mile='英里', middle='中距离', medium='中距离', long='长距离',
               nige='领跑', senko='跟前', sashi='居中', oikomi='后追')


def _text(value):
    if not isinstance(value, str):
        return ''
    return ''.join(normalize('NFKC', value).split()).strip('[]【】「」')


def _number(value):
    if type(value) is int:
        return value if value > 0 else None
    raw = _text(value)
    if re.fullmatch(r'(?:\d{1,6}|\d{1,3},\d{3})', raw):
        return int(raw.replace(',', '')) or None
    return None


def _outfit_key(value):
    # OCR can lose Latin accents and read the decorative star as ★, ☆ or blank.
    # This lookup key is never used for names, scores or factor keys.
    text = normalize('NFD', _text(value).casefold()).replace('★', '').replace('☆', '')
    return re.sub(r'(?<=[a-z])[\u0300-\u036f]+', '', text)


def _unique(index):
    return {key: next(iter(ids)) for key, ids in index.items() if len(ids) == 1}


@lru_cache(maxsize=1)
def _roster():
    root = Path(__file__).resolve().parents[2]
    path = root / 'bridges/skills/backend/core/autonomous_training/plant_roster.json'
    records = json.loads(path.read_text(encoding='utf-8-sig'))['records']
    by_id, names, outfits, ocr_outfits = {}, {}, {}, {}
    for row in records:
        # The wardrobe resource number can differ from the trainee variant.
        cid, vid = str(row['character_id']), str(row['id'])
        by_id[vid] = row
        for name in (row['name'], *row.get('aliases', [])):
            names.setdefault(_text(name), set()).add(cid)
        for outfit in (row['outfit'], *row.get('outfit_aliases', [])):
            if _text(outfit):
                outfits.setdefault((cid, _text(outfit)), set()).add(vid)
            if key := _outfit_key(outfit):
                ocr_outfits.setdefault((cid, key), set()).add(vid)
    return by_id, _unique(names), _unique(outfits), _unique(ocr_outfits)


def _clean_factors(rows):
    if isinstance(rows, dict):
        rows = [dict(value, factor_key=key) if isinstance(value, dict)
                else dict(factor_key=key, stars=value) for key, value in rows.items()]
    result = []
    for row in rows or []:
        if not isinstance(row, dict) or row.get('clipped'):
            continue
        key = row.get('factor_key') or row.get('key') or row.get('raw_name') or row.get('name')
        if not key:
            continue
        prefix, sep, name = _text(key).partition(':')
        if not sep:
            name, prefix = prefix, row.get('kind') or row.get('type')
        kind = _KIND.get(prefix, prefix)
        if kind not in ('blue', 'red', 'green', 'white') or not name:
            continue
        if kind in ('blue', 'red'):
            name = _FACTOR.get(name, name)
        stars = _number(row.get('stars'))
        result.append({'kind': kind, 'factor_key': kind + ':' + name,
                       'stars': stars if stars in (1, 2, 3) else None})
    return result


def _node(raw):
    """Accept both the library snapshot and the game's detail observation."""
    by_id, names, outfits, ocr_outfits = _roster()
    values = {}
    for src in (raw, raw.get('self'), raw.get('identity')):
        if isinstance(src, dict):
            values.update((k, v) for k, v in src.items() if v is not None and v != '')
    name = _text(values.get('character_name') or values.get('name'))
    outfit = _text(values.get('variant_name') or values.get('outfit_name') or values.get('outfit'))
    cid = str(_number(values.get('character_id') or values.get('chara_id')) or names.get(name) or '')
    vid = str(_number(values.get('variant_id') or values.get('outfit_id')) or '')
    if len(cid) == 6:
        vid, cid = vid or cid, cid[:4]
    if not vid and cid and outfit:
        vid = outfits.get((cid, outfit)) or ocr_outfits.get((cid, _outfit_key(outfit)))
    if vid in by_id:
        record = by_id[vid]
        cid = str(record['character_id'])
        name, outfit = record['name'], record['outfit']
    result = {k: v for k, v in (('character_id', cid), ('character_name', name),
                                ('variant_id', vid), ('variant_name', outfit)) if v}
    score = _number(values.get('score') or values.get('training_rating_score'))
    if score and score <= 999999:
        result['score'] = score
    date = values.get('trained_on') or values.get('training_date')
    date = _text(date.get('raw') if isinstance(date, dict) else date)
    if date:
        result['trained_on'] = date
    stats = values.get('stats') or values.get('final_stats')
    if isinstance(stats, (list, tuple)):
        stats = dict(zip(_STATS, stats))
    if isinstance(stats, dict):
        seen = {k: v for k in _STATS if (v := _number(stats.get(k) or stats.get(_FACTOR[k])))}
        if seen:
            result['stats'] = seen
    factors = _clean_factors(values.get('factors'))
    if factors:
        result['factors'] = factors
    return result


def _fingerprint(raw):
    node = _node(raw)
    parents = raw.get('parents')
    if isinstance(parents, (tuple, list)):
        pair = [(_node(value) or None) if isinstance(value, dict) else None for value in parents[:2]]
        if any(pair):
            node['parents'] = pair + [None] * (2 - len(pair))
    return node


def prepare_parent_target(entry, *, source='own', evidence=None):
    """Return a path-free target. Never attach an imported picture or raw OCR tokens."""
    if not isinstance(entry, dict) or source not in ('own', 'friend'):
        raise ValueError('请从自有或已有好友中指定种马。')
    target = _fingerprint(entry)
    is_lightweight = (
        entry.get('capture_mode') == 'picker_lightweight'
        and isinstance(target.get('score'), int)
        and 1 <= target['score'] <= 999999
    )
    if not (target.get('variant_id') or target.get('character_id') or target.get('character_name') or is_lightweight):
        raise ValueError('请指定种马角色或衣装，本地成品编号不能单独用于游戏选马。')
    target['source'] = source
    if is_lightweight:
        target['capture_mode'] = 'picker_lightweight'
        slot_idx = entry.get('preferred_slot_index')
        if type(slot_idx) is int and 0 <= slot_idx < 100:
            target['preferred_slot_index'] = slot_idx
        if source == 'friend':
            owner_name = _text(entry.get('owner_name'))
            if owner_name:
                target['owner_name'] = owner_name[:64]
    if entry.get('entry_id'):
        identifier = str(entry['entry_id'])
        if re.fullmatch(r'[a-zA-Z0-9_-]{1,96}', identifier):
            target['entry_id'] = identifier
    if evidence:
        identity = _node(evidence.get('identity') or {})
        if identity.get('score') and _compare(target, identity) is not None:
            target.setdefault('score', identity['score'])
    return target


def normalize_parent_selection(value):
    """Only supplied slots are changed. An absent plan retains the old setup."""
    if value is None or value == {}:
        return None
    if not isinstance(value, dict) or set(value) - {'left', 'right'}:
        raise ValueError('种马选择仅支持左、右两位。')
    result = {}
    for side, raw in value.items():
        if raw in (None, {}):
            continue
        if not isinstance(raw, dict):
            raise ValueError('种马选择需填写成品信息。')
        source = raw.get('source', 'own')
        if side == 'left' and source != 'own':
            raise ValueError('左侧种马必须为自有，好友借用请选择右侧。')
        result[side] = prepare_parent_target(raw, source=source)
    left, right = result.get('left', {}), result.get('right', {})
    if (right.get('source') == 'own' and left.get('entry_id')
            and left['entry_id'] == right.get('entry_id')):
        raise ValueError('左右两侧不能选择同一匹自有成品。')
    return result or None


def _compare(want, seen):
    """Return shared facts or None on a direct contradiction. Unknown stays unknown."""
    common = set()
    for id_key, label_key in (('character_id', 'character_name'), ('variant_id', 'variant_name')):
        key = id_key if want.get(id_key) and seen.get(id_key) else label_key
        if want.get(key) and seen.get(key):
            if _text(want[key]) != _text(seen[key]):
                return None
            common.add(id_key)
    if want.get('score') and seen.get('score'):
        if want['score'] != seen['score']:
            return None
        common.add('score')
    if want.get('trained_on') and seen.get('trained_on'):
        # Printed dates can use different separators. No time is inferred.
        dates = [tuple(map(int, re.findall(r'\d+', value['trained_on'])))[:3] for value in (want, seen)]
        if len(dates[0]) == len(dates[1]) == 3:
            if dates[0] != dates[1]:
                return None
            common.add('date')
    for stat, expected in want.get('stats', {}).items():
        if stat in seen.get('stats', {}):
            if seen['stats'][stat] != expected:
                return None
            common.add(stat)
    for factor in want.get('factors', []):
        for item in seen.get('factors', []):
            if item['factor_key'] != factor['factor_key']:
                # Only blue and red are unique per finished horse.
                if item['kind'] == factor['kind'] and item['kind'] in ('blue', 'red'):
                    return None
                continue
            if factor['stars'] and item['stars']:
                if factor['stars'] != item['stars']:
                    return None
                common.add(factor['factor_key'])
    return common


def _blue_red(common):
    return all(any(k.startswith(prefix) for k in common) for prefix in ('blue:', 'red:'))


def _pair(want, seen):
    """The order of the two ancestor portraits is not part of the identity."""
    if not want or not seen:
        return 0
    best = None
    for order in (seen, seen[::-1]):
        matches = [_compare(a or {}, b or {}) for a, b in zip(want, order)]
        if None not in matches:
            known = sum(bool('variant_id' in common or 'character_id' in common or _blue_red(common))
                        for common in matches)
            best = max(best or 0, known)
    return best


def match_parent(target, observed, *, require_score=False):
    """Compare one candidate; a portrait, slot, nickname or local ID alone never suffices."""
    if not isinstance(observed, dict):
        return 'possible'
    source = observed.get('source')
    if source in ('own', 'friend') and source != target.get('source', 'own'):
        return 'mismatch'
    if observed.get('is_followed') is False and target.get('source') == 'friend':
        return 'mismatch'
    want, seen = _fingerprint(target), _fingerprint(observed)
    common = _compare(want, seen)
    ancestors = _pair(want.get('parents'), seen.get('parents'))
    if common is None or ancestors is None:
        return 'mismatch'
    if 'character_id' not in common:
        return 'possible'
    if ('variant_id' in want or 'variant_name' in want) and 'variant_id' not in common:
        return 'possible'
    if require_score and 'score' not in common:
        return 'possible'
    if 'score' in common or set(_STATS).issubset(common):
        return 'match'
    if _blue_red(common) and (ancestors == 2 or 'date' in common):
        return 'match'
    return 'possible'


def select_parent(target, candidates):
    """Return an index into the supplied rows, never a remembered game position."""
    # The in-game list requires an exact visible score; five stats and pedigree
    # remain useful for offline comparisons, never as a substitute here.
    statuses = [match_parent(target, row, require_score=True) for row in candidates]
    if statuses.count('match') == 1:
        return {'status': 'matched', 'index': statuses.index('match')}
    if statuses.count('match') > 1:
        return {'status': 'ambiguous', 'index': None}
    return {'status': 'insufficient' if 'possible' in statuses else 'not_found', 'index': None}
