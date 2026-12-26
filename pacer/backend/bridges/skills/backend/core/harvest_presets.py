"""Named harvest lists. User preferences select verified candidates, not taps."""
from __future__ import annotations
import copy
import json
import math
import re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / 'runs/harvest-presets.json'
CATALOG = ROOT / 'data/harvest/catalog.json'
SELECTION = dict(skill_list_id='', factor_profile_id='', rerolls=0, tp_budget=0, jewel_budget=0)
REROLL_SOURCES = ('free', 'tp', 'jewel')
MAX_PAID_ROLLS = 4
MAX_WITH_BONUS = MAX_PAID_ROLLS + 1


def _max_rolls(preset):
    sources = preset.get('reroll_sources')
    return MAX_WITH_BONUS if isinstance(sources, dict) and sources.get('free') is True else MAX_PAID_ROLLS


def effective_rerolls(preset):
    """Allow the event slot for explicit free opt-ins. Never edit a stored receipt."""
    requested = preset.get('rerolls', 0)
    if type(requested) is not int or requested < 0 or requested > _max_rolls(preset):
        return 0
    return _max_rolls(preset) if requested == MAX_PAID_ROLLS else requested


def _validated_sources(value):
    if (not isinstance(value, dict) or set(value) != set(REROLL_SOURCES)
            or any(type(flag) is not bool for flag in value.values())):
        raise ValueError('harvest_reroll_sources_invalid')
    return {key: value[key] for key in REROLL_SOURCES}


def _limits(value):
    result = {k: value[k] for k in ('rerolls', 'tp_budget', 'jewel_budget')}
    # Missing is the legacy contract. Never synthesize an opt-in on read or
    # resume; the exact shape is also part of the immutable task receipt.
    if 'reroll_sources' in value:
        result['reroll_sources'] = _validated_sources(value['reroll_sources'])
    return result

def empty_store():
    return dict(version=1, skills=[], factors=[], selection=dict(SELECTION))

def catalog(path=CATALOG):
    value = json.loads(Path(path).read_text(encoding='utf8'))
    if value.get('version') != 1 or not isinstance(value.get('skills'), list) or (not isinstance(value.get('factors'), list)):
        raise ValueError('harvest_catalog_invalid')
    return value

def _text(value, reason):
    if not isinstance(value, str) or not value.strip() or len(value) > 160:
        raise ValueError(reason)
    return value.strip()


def _number(value):
    return type(value) in (int, float) and 0 <= value <= 1000000 and math.isfinite(value)


def _min_stars(value):
    if type(value) is not int or not 1 <= value <= 3:
        raise ValueError('harvest_factor_min_stars_invalid')
    return value


def _custom_key(key):
    return key.startswith('custom:') and bool(key[7:].strip())


def validate_requirements(value, factor_keys):
    """Each configured color is required. A white factor can satisfy only one group."""
    if not isinstance(value, dict) or set(value) - {'blue', 'pink', 'green', 'white'}:
        raise ValueError('harvest_factor_requirements_invalid')
    result = {}
    for color, rule in value.items():
        if not isinstance(rule, dict):
            raise ValueError('harvest_factor_requirements_invalid')
        if color == 'green':
            if set(rule) != {'min_stars'}:
                raise ValueError('harvest_factor_green_invalid')
            result[color] = dict(min_stars=_min_stars(rule['min_stars']))
        elif color in ('blue', 'pink'):
            keys = rule.get('keys')
            if set(rule) != {'keys', 'min_stars'} or not isinstance(keys, list) or not keys:
                raise ValueError('harvest_factor_alternatives_invalid')
            if (any(not isinstance(k, str) or not k.startswith(color + ':') or k not in factor_keys for k in keys)
                    or len(set(keys)) != len(keys)):
                raise ValueError('harvest_factor_alternatives_invalid')
            result[color] = dict(keys=list(keys), min_stars=_min_stars(rule['min_stars']))
        else:
            groups, minimum = rule.get('groups'), rule.get('min_groups')
            if (set(rule) != {'groups', 'min_groups'} or not isinstance(groups, list)
                    or type(minimum) is not int or not 1 <= minimum <= len(groups) <= 100):
                raise ValueError('harvest_factor_white_groups_invalid')
            seen, cleaned = set(), []
            for group in groups:
                if not isinstance(group, list) or not group:
                    raise ValueError('harvest_factor_white_group_empty')
                alternatives = []
                for item in group:
                    if not isinstance(item, dict) or set(item) != {'key', 'min_stars'}:
                        raise ValueError('harvest_factor_white_choice_invalid')
                    key = _text(item['key'], 'harvest_factor_white_choice_invalid')
                    if not (_custom_key(key) or (key.startswith('white:') and key in factor_keys)):
                        raise ValueError('harvest_factor_white_choice_invalid')
                    # The same OCR row may be named by a catalog or a custom key.
                    identity = re.sub(r'[\s○〇◎！!。，,、]', '', key.partition(':')[2])
                    if not identity or identity in seen:
                        raise ValueError('harvest_factor_white_choice_duplicate')
                    seen.add(identity)
                    alternatives.append(dict(key=key, min_stars=_min_stars(item['min_stars'])))
                cleaned.append(alternatives)
            if len(seen) > 2000:
                raise ValueError('harvest_factor_white_groups_invalid')
            result[color] = dict(groups=cleaned, min_groups=minimum)
    return result


def validate_store(value, library=None):
    library = library or catalog()
    if not isinstance(value, dict) or set(value) != {'version', 'skills', 'factors', 'selection'} or value['version'] != 1:
        raise ValueError('harvest_presets_invalid')
    result = empty_store()
    skill_ids = {s['id'] for s in library['skills']}
    factor_keys = {f['key'] for f in library['factors']}
    for kind in ('skills', 'factors'):
        rows = value[kind]
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError('harvest_presets_too_many')
        seen_ids, seen_names = (set(), set())
        for row in rows:
            fields = {'id', 'name', 'skill_ids'} if kind == 'skills' else {'id', 'name', 'weights', 'star_weights'}
            optional = {'requirements', 'designated_factor', 'score_scope'} if kind == 'factors' else set()
            if not isinstance(row, dict) or set(row) - optional != fields:
                raise ValueError('harvest_preset_fields_invalid')
            identity, name = (_text(row['id'], 'harvest_preset_id_invalid'), _text(row['name'], 'harvest_preset_name_invalid'))
            if not re.fullmatch('[A-Za-z0-9_-]{1,64}', identity) or identity in seen_ids or name.casefold() in seen_names:
                raise ValueError('harvest_preset_duplicate')
            seen_ids.add(identity)
            seen_names.add(name.casefold())
            if kind == 'skills':
                ids = row['skill_ids']
                if not isinstance(ids, list) or any((not isinstance(i, str) or i not in skill_ids for i in ids)) or len(ids) != len(set(ids)):
                    raise ValueError('harvest_skill_list_invalid')
                result[kind].append(dict(id=identity, name=name, skill_ids=list(ids)))
            else:
                stars = row['star_weights']
                if not isinstance(stars, list) or len(stars) != 3 or not all(map(_number, stars)) or stars != sorted(stars):
                    raise ValueError('harvest_star_weights_invalid')
                weights = row['weights']
                if not isinstance(weights, list) or len(weights) > 2000:
                    raise ValueError('harvest_factor_weights_invalid')
                seen, clean = (set(), [])
                for rule in weights:
                    if not isinstance(rule, dict) or set(rule) - {'scores'} != {'key', 'weight', 'min_stars'}:
                        raise ValueError('harvest_factor_rule_invalid')
                    key = _text(rule['key'], 'harvest_factor_key_invalid')
                    w, minimum = (rule['weight'], rule['min_stars'])
                    if key in seen or not (key in factor_keys or _custom_key(key)) or not _number(w) or type(minimum) is not int or not 1 <= minimum <= 3:
                        raise ValueError('harvest_factor_rule_invalid')
                    seen.add(key)
                    item = dict(key=key, weight=w, min_stars=minimum)
                    if 'scores' in rule:
                        scores = rule['scores']
                        if not isinstance(scores, list) or len(scores) != 3 or not all(map(_number, scores)):
                            raise ValueError('harvest_factor_scores_invalid')
                        item['scores'] = list(scores)
                    clean.append(item)
                profile = dict(id=identity, name=name, weights=clean, star_weights=list(stars))
                if 'score_scope' in row:
                    if row['score_scope'] != 'white':
                        raise ValueError('harvest_factor_score_scope_invalid')
                    profile['score_scope'] = 'white'
                if 'requirements' in row:
                    profile['requirements'] = validate_requirements(row['requirements'], factor_keys)
                # The pass selects one factor across both colors. The game rolls its stars.
                choice = row.get('designated_factor')
                if choice is not None:
                    if not isinstance(choice, str):
                        raise ValueError('harvest_designated_factor_invalid')
                    choice = choice.strip()
                    if choice:
                        if not choice.startswith(('blue:', 'pink:')) or choice not in factor_keys:
                            raise ValueError('harvest_designated_factor_invalid')
                        profile['designated_factor'] = choice
                result[kind].append(profile)
    selection = value['selection']
    if not isinstance(selection, dict) or set(selection) - {'reroll_sources'} != set(SELECTION):
        raise ValueError('harvest_selection_invalid')
    for kind, field in [('skills', 'skill_list_id'), ('factors', 'factor_profile_id')]:
        if selection[field] not in {''} | {r['id'] for r in result[kind]}:
            raise ValueError('harvest_selected_preset_missing')
    for field, maximum in [('rerolls', _max_rolls(selection)), ('tp_budget', 9999), ('jewel_budget', 9999)]:
        if type(selection[field]) is not int or not 0 <= selection[field] <= maximum:
            raise ValueError('harvest_resource_limit_invalid')
    limits = _limits(selection)
    if limits.get('reroll_sources', {}).get('jewel') and limits['jewel_budget'] > 100:
        raise ValueError('harvest_jewel_budget_exceeds_authorized_limit')
    result['selection'] = {**selection, **limits}
    return result

def load_store(path=STORE, library=None):
    path = Path(path)
    return validate_store(json.loads(path.read_text(encoding='utf8')), library) if path.exists() else empty_store()

def save_store(value, path=STORE, library=None):
    from uuid import uuid4
    result = validate_store(value, library)
    path = Path(path)
    # Profile selection and a new paid authorization are two separate saves.
    # Changing lists, editing a factor name, or reading legacy data does not
    # implicitly raise a previously saved amount.
    before = load_store(path, library)['selection']
    selected = result['selection']
    if selected['factor_profile_id'] != before['factor_profile_id']:
        free = bool(selected['factor_profile_id']) and selected.get('reroll_sources', {}).get('free', True)
        selected.update(reroll_sources=dict(free=free, tp=False, jewel=False),
                        rerolls=MAX_WITH_BONUS if free else 0, tp_budget=0, jewel_budget=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return result

def snapshot(value):
    """Freeze at dispatch. Later editor changes cannot enlarge a running budget."""
    selected = value['selection']
    return dict(version=1, skill_list=copy.deepcopy(next((r for r in value['skills'] if r['id'] == selected['skill_list_id']), None)), factor_profile=copy.deepcopy(next((r for r in value['factors'] if r['id'] == selected['factor_profile_id']), None)), **_limits(selected))

def validate_snapshot(value, library=None):
    if not isinstance(value, dict) or set(value) - {'reroll_sources','spend_down'} != {'version', 'skill_list', 'factor_profile', 'rerolls', 'tp_budget', 'jewel_budget'}:
        raise ValueError('harvest_snapshot_invalid')
    skill, factor = value['skill_list'], value['factor_profile']
    if any(item is not None and not isinstance(item, dict) for item in (skill, factor)):
        raise ValueError('harvest_snapshot_invalid')
    # New shared lists travel in the immutable task snapshot, not the old
    # editable v1 store. Keep the latter's factor and budget checks intact.
    shared = None
    if skill is not None and 'tiers' in skill:
        from core.shared_skill_list import normalize_skill_list
        shared = normalize_skill_list(skill)
        library = library or catalog()
        known = {item['id'] for item in library['skills']}
        entries = [s for tier in shared['tiers'] for s in tier['skills']]
        if not set(entries + shared['avoid']) <= known:
            raise ValueError('harvest_skill_list_invalid')
        skill = None
    store = dict(version=value['version'], skills=[skill] if skill is not None else [],
                 factors=[factor] if factor is not None else [],
                 selection=dict(skill_list_id=(skill or {}).get('id', ''),
                                factor_profile_id=(factor or {}).get('id', ''),
                                **_limits(value)))
    result = snapshot(validate_store(store, library))
    if shared is not None:
        result['skill_list'] = shared
    if 'spend_down' in value:
        if type(value['spend_down']) is not bool:
            raise ValueError('harvest_snapshot_invalid')
        result['spend_down']=value['spend_down']
    return result


def harvest_learning_request(context, prior):
    """Read the user option without giving a skipped run permission to spend."""
    actual = context.get('harvest_learn_skills')
    if actual is not False:
        return actual
    requested = context.get('harvest_learn_skills_requested')
    if requested is not None:
        return requested
    # Early list-only receipts recorded the reason in the result only.
    # An explicitly disabled historical job has no such reason.
    if prior.get('skill_learning_skipped_reason') == 'skill_list_empty':
        from core.shared_skill_list import resolve_skill_list
        saved = (context.get('harvest_preset') or {}).get('skill_list')
        if not resolve_skill_list(saved)['skill_ids']:
            return True
    return actual


SCENARIO_EVOLUTION_GOLDS = frozenset({
    'cn-db:210301', 'cn:全神贯注', 'cn:弧线大师', 'cn:好转一息',
    'cn:全身全灵', 'cn:脱颖而出', 'cn:疾风一文字', 'cn:一鼓作气', 'cn:领先一步',
})

MINOR_FILLER_GREENS = frozenset({
    'cn:阴天○', 'cn:雨天○', 'cn:雪天○', 'cn:晴天○', 'cn:路况不佳○',
    'cn:夏季优俊少女○', 'cn:冬季优俊少女○', 'cn:春季优俊少女○', 'cn:秋季优俊少女○',
    'cn:擅长外道○', 'cn:擅长内道○', 'cn:非标准距离○', 'cn:逆时针○',
})

_STYLE_NAME_TO_KEY = {'领跑': 'leader', '跟前': 'front', '居中': 'betweener', '后追': 'chaser'}
_DIST_FIELD_TO_KEY = {
    'short_distance': 'short',
    'mile': 'mile',
    'middle_distance': 'middle',
    'long_distance': 'long',
}
_HIGH_GRADES = frozenset({'A', 'S', 'SS'})


def _chain_eligible(skill, planner_catalog, avoid, held):
    pending, seen = [skill], set()
    while pending:
        current = pending.pop()
        if current in seen or current in held:
            continue
        if current in avoid:
            return False
        seen.add(current)
        row = planner_catalog.maybe_get(current)
        if row is None or not row.is_verified:
            return False
        pending.extend(row.relations.get('lower', []))
    return True


def _list_scope(skill_list):
    from core.shared_skill_list import resolve_skill_list
    if isinstance(skill_list, dict) and 'tiers' not in skill_list and 'skill_ids' in skill_list:
        avoid=list(skill_list.get('avoid',()))
        return dict(skill_ids=[s for s in skill_list['skill_ids'] if s not in avoid],avoid=avoid)
    return resolve_skill_list(skill_list)


def listed_targets(skill_list, planner_catalog, owned=()):
    """Allowed direct purchases, including only chains without banned new steps."""
    scope = _list_scope(skill_list)
    avoid, held = set(scope['avoid']), set(owned)
    return [sid for sid in scope['skill_ids'] if sid not in held and _chain_eligible(sid, planner_catalog, avoid, held)]


def spend_down_targets(skill_list, planner_catalog, owned=()):
    """All verified, non-avoid skills allowed for list-first + A+B spend-down."""
    scope = _list_scope(skill_list)
    avoid, held = set(scope['avoid']), set(owned)
    if not scope['skill_ids']:
        return []
    return [
        sid for sid, row in planner_catalog.rows.items()
        if sid not in held and row.is_verified and not row.name_zh_cn.endswith('×')
        and _chain_eligible(sid, planner_catalog, avoid, held)
    ]


def prioritize_skills(
    profile,
    skill_list,
    planner_catalog,
    *,
    spend_down=False,
    finish_summary=None,
    owned_skills=(),
    available_skills=(),
):
    """Keep the ordered list as top priority; optionally fill leftover Pt with A+B."""
    from dataclasses import asdict
    from core.skill_planner.preferences import parse_skill_preference_profile
    scope = _list_scope(skill_list)
    ids = scope['skill_ids']
    usable = [i for i in ids if planner_catalog.maybe_get(i) is not None]
    priorities = {identity: len(usable) - n for n, identity in enumerate(usable)}
    rules = [dict(selector=asdict(r.selector), mode=r.mode, priority=r.priority, weight=r.weight)
             for r in profile.rules if r.mode == 'avoid']
    banned = {rule['selector']['value'] for rule in rules if rule['selector']['kind'] == 'skill_id'}
    for sid in scope.get('avoid', ()):
        if sid not in banned:
            rules.append(dict(selector=dict(kind='skill_id', value=sid), mode='avoid', priority=100))
            banned.add(sid)
    for sid in banned:
        priorities.pop(sid, None)
    if not spend_down or not priorities:
        rules += [dict(selector=dict(kind='skill_id', value=sid), mode='avoid', priority=100)
                  for sid in planner_catalog.rows if sid not in priorities and sid not in banned]
        rules += [dict(selector=dict(kind='skill_id', value=i), mode='must_buy_if_safe', priority=p) for i, p in priorities.items()]
        return parse_skill_preference_profile(dict(schema_version=profile.schema_version, profile_id=profile.profile_id, base_profile=profile.base_profile, reserve_skill_pt=profile.reserve_skill_pt, filler_policy=profile.filler_policy, max_batch_size=profile.max_batch_size, rules=rules))

    list_distances = set()
    list_styles = set()
    for sid in usable:
        row = planner_catalog.maybe_get(sid)
        if row is None:
            continue
        for d in (row.conditions.get('distance') or ()):
            if d and d != 'any':
                list_distances.add(d)
        for s in (row.conditions.get('style') or ()):
            if s and s != 'any':
                list_styles.add(s)

    horse_styles = set()
    horse_distances = set()
    if isinstance(finish_summary, dict):
        if isinstance(finish_summary.get('finish_summary'),dict):
            finish_summary=finish_summary['finish_summary']
        run_styles = finish_summary.get('run_styles') or {}
        if isinstance(run_styles, dict):
            for cn_name, grade in run_styles.items():
                key = _STYLE_NAME_TO_KEY.get(cn_name)
                if key and grade in _HIGH_GRADES:
                    horse_styles.add(key)
        for field, key in _DIST_FIELD_TO_KEY.items():
            if finish_summary.get(field) in _HIGH_GRADES:
                horse_distances.add(key)

    allowed_styles = list_styles | horse_styles
    allowed_distances = list_distances | horse_distances
    owned_set = set(owned_skills or ())
    hint_map = {}
    for item in (available_skills or ()):
        if isinstance(item, dict) and item.get('skill_id'):
            hint_map[str(item['skill_id'])] = int(item.get('hint_level') or item.get('observed_hint_level') or 0)

    for sid, row in planner_catalog.rows.items():
        if sid in priorities or sid in banned:
            continue
        if not row.is_verified or row.name_zh_cn.endswith('×'):
            rules.append(dict(selector=dict(kind='skill_id', value=sid), mode='avoid', priority=100))
            continue
        dists = [d for d in (row.conditions.get('distance') or ('any',)) if d]
        styles = [s for s in (row.conditions.get('style') or ('any',)) if s]
        is_any_dist = 'any' in dists
        is_any_style = 'any' in styles
        is_universal = is_any_dist and is_any_style
        if allowed_styles and not is_any_style and not (set(styles) & allowed_styles):
            rules.append(dict(selector=dict(kind='skill_id', value=sid), mode='avoid', priority=90))
            continue
        if (
            allowed_distances
            and not is_any_dist
            and sid not in SCENARIO_EVOLUTION_GOLDS
            and not (set(dists) & allowed_distances)
        ):
            rules.append(dict(selector=dict(kind='skill_id', value=sid), mode='avoid', priority=90))
            continue

        w = 0
        if sid in SCENARIO_EVOLUTION_GOLDS:
            w += 340
        if row.rarity == 'gold':
            lowers = row.relations.get('lower', [])
            if lowers and any(low in owned_set for low in lowers):
                w += 150
            else:
                w += 55
        if is_universal:
            w += 40
        elif (set(dists) & list_distances) or (set(styles) & list_styles):
            w += 35
        else:
            w += 15
        if sid in MINOR_FILLER_GREENS:
            w -= 35
        w += hint_map.get(sid, 0) * 12
        if w > 0:
            rules.append(dict(selector=dict(kind='skill_id', value=sid), mode='prefer', priority=10, weight=float(int(w))))

    rules += [dict(selector=dict(kind='skill_id', value=i), mode='must_buy_if_safe', priority=p) for i, p in priorities.items()]
    return parse_skill_preference_profile(dict(schema_version=profile.schema_version, profile_id=profile.profile_id, base_profile=profile.base_profile, reserve_skill_pt=profile.reserve_skill_pt, filler_policy='spend_all_safe', max_batch_size=profile.max_batch_size, rules=rules))

def import_white_factors(skill_list, library, weight=10):
    by_id = {row['id']: row for row in library['skills']}
    result, seen = ([], set())
    for identity in skill_list['skill_ids']:
        key = by_id.get(identity, {}).get('factor_key')
        if key and key not in seen:
            seen.add(key)
            result.append(dict(key=key, weight=weight, min_stars=1))
    return result
