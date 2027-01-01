"""Character roster identity resolution for ordinary careers and event catalogs."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re


CHARACTER_ROSTER = Path(__file__).resolve().parents[1] / 'autonomous_training/plant_roster.json'

# Known JP owner names for costume-specific character reference events.
CHARACTER_EVENT_OWNERS = {
    '101001': 'タイキシャトル（ワイルド・フロンティア）',
    '103102': 'アイネスフウジン（MELTYGIFT）',
    '106501': 'ダイタクヘリオス（Fun☆Fun☆ぱりない）',
}


@lru_cache(maxsize=1)
def _character_identities():
    """Exact local names/aliases, plus CN official & legacy aliases from name_match."""
    from core.name_match import _CHARACTER_ALIASES

    try:
        records = json.loads(CHARACTER_ROSTER.read_text(encoding='utf-8-sig')).get('records', [])
    except (OSError, ValueError, TypeError):
        records = []
    cards, names = {}, {}
    for row in records:
        card = str(row.get('id', ''))
        identifier = row.get('character_id')
        if identifier is None and re.fullmatch(r'\d{6}', card):
            identifier = int(card[:4])
        if type(identifier) is not int:
            continue
        cards[card] = identifier
        for name in [row.get('name'), *row.get('aliases', [])]:
            if isinstance(name, str) and name.strip():
                names.setdefault(re.sub(r'\s+', '', name), set()).add(identifier)
    for cid_str, alias_list in _CHARACTER_ALIASES.items():
        if cid_str.isdigit():
            cid_int = int(cid_str)
            for name in alias_list:
                if isinstance(name, str) and name.strip():
                    names.setdefault(re.sub(r'\s+', '', name), set()).add(cid_int)
    # 2026-10-20: exact alias verified from matching 107601 config and screenshots.
    for name in ('樱花劳蕾尔', '樱花桂冠'):
        names.setdefault(name, set()).add(1076)
    return cards, names


@lru_cache(maxsize=1)
def _canonical_character_names():
    try:
        records = json.loads(CHARACTER_ROSTER.read_text(encoding='utf-8-sig')).get('records', [])
    except (OSError, ValueError, TypeError):
        return {}
    canonical = {}
    for row in records:
        card = str(row.get('id', ''))
        identifier = row.get('character_id')
        if identifier is None and re.fullmatch(r'\d{6}', card):
            identifier = int(card[:4])
        name = row.get('name')
        if type(identifier) is int and isinstance(name, str) and name.strip():
            canonical.setdefault(identifier, name.strip())
    return canonical


def _configured_character_id(config):
    cards, names = _character_identities()
    character_id = str(getattr(config, 'character_id', '') or '')
    identifier = cards.get(character_id)
    if identifier is not None:
        return identifier
    name = (getattr(config, 'character_name', None)
            or getattr(config, 'validation_character_name', None) or '').strip()
    matches = names.get(re.sub(r'\s+', '', name), set())
    return next(iter(matches)) if len(matches) == 1 else None


def expected_character_name(config):
    cid = _configured_character_id(config)
    if cid == 1076:
        return '樱花桂冠'
    if cid is not None:
        canonical = _canonical_character_names().get(cid)
        if canonical:
            return canonical
    name = getattr(config, 'character_name', None) or getattr(config, 'validation_character_name', None)
    if isinstance(name, str) and name.strip():
        return name.strip()
    return str(getattr(config, 'character_id', '') or '').strip()


def character_identity_evidence(config, observed):
    expected = expected_character_name(config)
    expected_id = _configured_character_id(config)
    _, names = _character_identities()
    matches = names.get(re.sub(r'\s+', '', observed), set()) if isinstance(observed, str) else set()
    observed_id = next(iter(matches)) if len(matches) == 1 else None
    if expected_id is not None and observed_id is not None:
        status = 'matched' if expected_id == observed_id else 'mismatched'
        basis = 'canonical_character_id'
    elif isinstance(observed, str) and observed.strip() and re.sub(r'\s+', '', observed) == re.sub(r'\s+', '', expected):
        status, basis = 'matched', 'exact_name'
    else:
        status, basis = 'unknown', 'identity_not_resolved'
    configured_name = (getattr(config, 'character_name', None)
                       or getattr(config, 'validation_character_name', None)
                       or expected)
    return {
        'status': status,
        'basis': basis,
        'expected_character_id': expected_id,
        'observed_character_id': observed_id,
        'expected_game_name': expected,
        'configured_character_name': configured_name,
        'observed_name': observed,
    }
