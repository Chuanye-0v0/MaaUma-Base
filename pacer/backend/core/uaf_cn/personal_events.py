"""Resolve saved character choices once, for this UAF outfit and no other."""
from __future__ import annotations

import json
import re
import unicodedata

from ..event_titles import title_key
from ..auto_trainer.larc_additional_training_event import family_title, reference_effects
from .device import Hold


def _owner_key(text):
    # The source drops accents on some Latin outfit names. Preserve kana marks.
    return re.sub(r'[\u0300-\u036f]', '', unicodedata.normalize('NFD', title_key(text or '')))


def _owners(roster):
    result = {}
    for card_id, row in roster.items():
        name, outfit = row.get('name_ja'), row.get('outfit_ja')
        if name and outfit:
            result.setdefault(_owner_key(f'{name}（{outfit}）'), set()).add(card_id)
    return result


def _outfit_evidence(sources, by_story, selected):
    """Use independent, outfit-exclusive stories when an outfit label changed."""
    evidence = {}
    for src in sources:
        if not isinstance(src, dict) or src.get('owner_type') != 'character':
            continue
        owner = src.get('owner_name_ja')
        if not owner or owner not in selected:
            continue
        ids = (src.get('cn_title_alignment') or {}).get('candidate_story_ids')
        if not isinstance(ids, list) or len(ids) != 1:
            continue
        rows = by_story.get(str(ids[0]), ())
        if len(rows) != 1:
            continue
        row = rows[0]
        variants = row.get('trainee_ids') or []
        title = (src.get('titles') or {}).get('ja')
        if (row.get('source') != 'cn' or row.get('support_ids') or len(variants) != 1
                or not title or row.get('name_ja') != title or not row.get('options')
                or len(row['options']) != len(src.get('options') or [])):
            continue
        evidence.setdefault(owner, {})[str(ids[0])] = (variants[0],row.get('character_ids'))
    return evidence


def _confirmed_outfit(owner, evidence, roster):
    stories = evidence.get(owner, {})
    if len(stories) < 2:
        return set()
    cards = {card for card,_ in stories.values()}
    if len(cards) != 1:
        return set()
    row = roster.get(next(iter(cards))) or {}
    name = re.split(r'[（(]', owner, maxsplit=1)[0]
    if (not row.get('name_ja') or title_key(name) != title_key(row['name_ja'])
            or any(ids != [row.get('character_id')] for _,ids in stories.values())):
        return set()
    return cards


def _regional_training(src, by_story, character):
    """Only the verified two-option training family has a shared regional order."""
    title = (src.get('titles') or {}).get('ja')
    if not title or not family_title(title) or not reference_effects(src['options']):
        return []
    rows = [row for group in by_story.values() for row in group
            if row.get('character_ids') == [character] and not row.get('support_ids')
            and not row.get('trainee_ids') and row.get('name_ja') == title]
    if len(rows) != 1:
        return []
    row = rows[0]
    sid = str(row['story_id'])
    if (row.get('source') != 'tw' or row.get('options') != []
            or not family_title(row.get('name')) or not sid.isdecimal() or len(by_story[sid]) != 1):
        return []
    return [sid]


def _matches(row, titles, card, character, count):
    # A personal title can also be used by support cards, other characters
    # or a different outfit of the same character.
    variants = row.get('trainee_ids') or []
    owners = row.get('character_ids') or []
    if (not isinstance(variants, list) or not isinstance(owners, list)
            or row.get('support_ids') or not (variants or owners)
            or (variants and card not in variants)
            or (owners and character not in owners)):
        return False
    # Some CN records only carry the title. In that case the live handler
    # must still check the option count from the personal source.
    options = row.get('options')
    if not isinstance(options, list) or (options and len(options) != count):
        return False
    names = [row.get('name'), row.get('name_ja'), row.get('name_tw'), *(row.get('aliases') or [])]
    return any(title_key(n) in titles for n in names if n)


def _catalogs(reference, personal):
    sources = json.loads((reference.parent/'event_knowledge'/'umaassistant_personal_v1.json').read_bytes())['events']
    entries = json.loads((reference/'events.json').read_bytes())['entries']
    if not (isinstance(sources, list) and sources and isinstance(entries, list) and entries):
        raise ValueError('empty event catalog')
    by_key, by_story = {}, {}
    for src in sources:
        if isinstance(src, dict) and src.get('source_id') in personal and src.get('owner_type') == 'character':
            by_key.setdefault(src['source_id'], []).append(src)
    for row in entries:
        if isinstance(row, dict) and row.get('story_id'):
            by_story.setdefault(str(row['story_id']), []).append(row)
    selected = {src.get('owner_name_ja') for group in by_key.values() for src in group}
    return by_key, by_story, _outfit_evidence(sources, by_story, selected)


def _resolve_personal(personal, reference, roster, card, events, warnings):
    counts = {}
    try:
        by_key, by_story, evidence = _catalogs(reference, personal)
    except (OSError, ValueError, TypeError, KeyError):
        warnings.append('无法读取 UAF 角色事件资料，已跳过角色专属指定')
        return counts
    owners = _owners(roster)
    character = str(roster[card].get('character_id') or '')
    for key, index in personal.items():
        found = by_key.get(key, [])
        if len(found) != 1:
            warnings.append('未能唯一识别保存的角色事件，已跳过该项指定')
            continue
        src = found[0]
        owner = src.get('owner_name_ja')
        variants = owners.get(_owner_key(owner)) or _confirmed_outfit(owner, evidence, roster)
        if variants and card not in variants:
            continue  # A valid choice for a different saved outfit.
        labels = src.get('titles') or {}
        label = labels.get('zh_cn') or labels.get('ja') or '未命名事件'
        if variants != {card} or not character.isdecimal():
            warnings.append(f'角色事件「{label}」未能确认对应衣装，已跳过该项指定')
            continue
        slots = src.get('options') or []
        count = len(slots)
        if (not 2 <= count <= 5 or index > count
                or any(not isinstance(o, dict) or type(o.get('index')) is not int or o['index'] != i
                       for i, o in enumerate(slots, 1))):
            warnings.append(f'角色事件「{label}」的选项编号不匹配，已跳过该项指定')
            continue
        titles = {title_key(t) for t in labels.values() if isinstance(t, str) and title_key(t)}
        candidates = (src.get('cn_title_alignment') or {}).get('candidate_story_ids') or []
        if not isinstance(candidates, list):
            candidates = []
        matches = [sid for sid in {str(value) for value in candidates} if sid.isdecimal()
                   for row in by_story.get(sid, ()) if _matches(row, titles, card, character, count)]
        if not matches and titles:
            matches = [sid for sid, group in by_story.items() if sid.isdecimal()
                       for row in group if _matches(row, titles, card, character, count)]
        if not matches and roster[card].get('source') == 'tw':
            matches = _regional_training(src, by_story, character)
        if len(matches) != 1:
            warnings.append(f'角色事件「{label}」未能唯一匹配当前衣装的事件资料，已跳过该项指定')
            continue
        sid = matches[0]
        if (sid in events and events[sid] != index) or (sid in counts and counts[sid] != count):
            raise Hold(f'事件「{label}」的指定选项冲突，请在事件偏好中统一设置')
        events[sid] = index
        counts[sid] = count
    return counts


def resolve_choices(request, reference, roster, card, events):
    """Return the merged numeric choices and optional, non-sensitive plan metadata."""
    personal = request.get('personal_event_choices', {})
    unsupported = request.get('unsupported_event_choice_count', 0)
    if (type(unsupported) is not int or unsupported < 0 or not isinstance(personal, dict)
            or any(not isinstance(k, str) or not re.fullmatch(r'umaassistant:[0-9a-f]{16}', k)
                   or type(i) is not int or not 1 <= i <= 5 for k, i in personal.items())):
        raise Hold('请核对 UAF 角色事件偏好及选项编号')
    warnings, counts = [], {}
    if unsupported:
        warnings.append(f'有 {unsupported} 项事件偏好无法识别，已跳过这些指定')
    if personal:
        events = {str(k): v for k, v in events.items()}
        counts = _resolve_personal(personal, reference, roster, card, events, warnings)
    metadata = {}
    if warnings:
        metadata['event_choice_warnings'] = list(dict.fromkeys(warnings))
    if counts:
        metadata['personal_event_option_counts'] = counts
    return events, metadata
