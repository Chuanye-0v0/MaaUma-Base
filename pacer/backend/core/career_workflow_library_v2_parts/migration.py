"""Migrate V1 profiles and validate V2 build libraries."""
from __future__ import annotations

from copy import deepcopy
import json
import re
from core.auto_trainer.ace_graduation import normalize_ace_cycle
from core.career_workflow import (
    ACE_CYCLE_MODE,
    SS_SIEVE_MODE,
    normalize as normalize_document,
    normalize_ss_sieve,
)
from core.auto_trainer import larc_strategy_versions as _strategy_versions
from core.career_workflow_library import _normalize_library, _profile_document
from .compiler import _preview_document
from .typed_plans import migrate_shared_builds, detach_recipe_plans, purpose_id
from .recipes import (
    BUILTIN_MODE_IDS,
    BUILTIN_MODE_NAMES,
    MODE_SHORT_SUFFIX,
    SCHEMA_V2,
    _MIGRATION_PRIORITY,
    _clean_cycle_budget,
    _coerce_int_opt,
    default_mode_settings,
    extract_from_v1_document,
    same_builtin_topology,
    scenario_id,
)


def _policy_slots(node, path=()):
    """Keep unknown revisions tied to their original build/profile, even after reordering."""
    if isinstance(node, dict):
        if isinstance(node.get('larc_policy'), dict):
            yield path, node['larc_policy']
        for key, child in node.items():
            # Imported slot snapshots are provenance, never executable policies.
            if key != 'legacy_slots':
                yield from _policy_slots(child, (*path, key))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            key = index
            if path and path[-1] in ('builds', 'custom_modes', 'profiles') and isinstance(child, dict):
                if isinstance(child.get('id'), str):
                    key = child['id']
            yield from _policy_slots(child, (*path, key))


def _missing_revisions(value):
    known = _strategy_versions.REVISION_POLICY_VERSIONS
    return {path: policy['revision'] for path, policy in _policy_slots(value)
            if isinstance(policy.get('revision'), str) and policy['revision'] not in known}


def _sanitize_unregistered_revisions(value: dict) -> tuple[dict, list[str]]:
    """Use a separate copy for validation and preview, never as an editable snapshot."""
    copied = deepcopy(value)
    missing = _missing_revisions(copied)
    for path, policy in _policy_slots(copied):
        if path in missing:
            policy['revision'] = _strategy_versions.CURRENT_REVISION
    return copied, sorted(set(missing.values()))


def _validate_editable(value, normalizer, *, existing=None):
    """Validate the whole library, tolerating only already-stored missing strategies on save."""
    # Profile-only policies in custom graphs are not always reachable from
    # their template. Check every persisted identity, including those profiles.
    missing = _missing_revisions(value)
    if not missing:
        return normalizer(value), []
    if existing is not None and not missing.items() <= _missing_revisions(existing).items():
        raise ValueError('larc_policy_revision_unknown')
    preview, versions = _sanitize_unregistered_revisions(value)
    normalized = normalizer(preview)
    for path, policy in _policy_slots(normalized):
        if path in missing:
            policy['revision'] = missing[path]
    return normalized, versions


def _editable_profile(mode, profile):
    # Materialize inherited/default and legacy document policies first. Only a
    # validation copy is sanitized, so fingerprints always see the real revision.
    doc = _profile_document(mode, profile)
    return _validate_editable(doc, normalize_document)[0]


def _v1_for_migration(stored):
    return migrate_v1_to_v2(_normalize_library(stored, _editable_profile))


def recipe_fingerprint(recipe: dict) -> str:
    """Canonical fingerprint comparing core training recipe equivalence across v1 modes."""
    norm = deepcopy(recipe) if isinstance(recipe, dict) else {}
    setup = norm.get('setup') if isinstance(norm.get('setup'), dict) else {}
    cleaned_setup = {}
    for k, v in setup.items():
        if k == 'support_deck' and v in (None, 0, '0'):
            continue
        if k == 'borrow_card_id' and v in (None, 0, '0'):
            continue
        if k == 'borrow_min_level' and v in (None, 1, '1', ''):
            continue
        if k == 'borrow_min_break' and v in (None, 0, '0', ''):
            continue
        if k == 'character_id' and v in (None, '', 'current'):
            continue
        if k == 'character_name' and not v:
            continue
        if k == 'validation_character_name' and not v:
            continue
        cleaned_setup[k] = v
    canonical = {'setup': cleaned_setup}
    for key in sorted(k for k in norm if k != 'setup'):
        val = norm[key]
        if key == 'larc_policy' and val is None:
            continue
        if key == 'strategy' and val == 'baseline':
            continue
        canonical[key] = val
    return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def is_empty_skeleton_recipe(recipe: dict) -> bool:
    """True when recipe holds no explicit trainee, deck, strategy, targets, or preferences."""
    return recipe_fingerprint(recipe) == '{"setup":{}}'


def _slug_build_id(raw_id: str, used: set[str], index: int) -> str:
    stem = re.sub(r'[^0-9A-Za-z_-]+', '-', str(raw_id or '').strip()).strip('-')
    if not stem:
        stem = f'build_{index}'
    candidate = stem
    suffix = 2
    while candidate in used:
        candidate = f'{stem}_{suffix}'
        suffix += 1
    used.add(candidate)
    return candidate


def migrate_v1_to_v2(v1_library: dict) -> dict:
    """Deterministic, idempotent lossless migration from v1 workflow library to V2 Build-first model."""
    modes = v1_library.get('modes') if isinstance(v1_library.get('modes'), list) else []
    old_selected_mode = v1_library.get('selected_mode_id')
    builtin_by_id: dict[str, dict] = {}
    custom_modes: list[dict] = []

    for mode in modes:
        if not isinstance(mode, dict):
            continue
        mid = mode.get('id')
        doc = mode.get('document') or {}
        if mid in BUILTIN_MODE_NAMES and mid not in builtin_by_id and same_builtin_topology(doc, mid):
            builtin_by_id[mid] = mode
        else:
            custom_modes.append(deepcopy(mode))

    # Resolve built-in modes in priority order; merge identical-name identical-content recipes,
    # and disambiguate same-name different-content names (never merge distinct identities silently).
    ordered_mode_ids = [mid for mid in _MIGRATION_PRIORITY if mid in builtin_by_id]
    entries = []
    for mid in ordered_mode_ids:
        mode = builtin_by_id[mid]
        for profile in mode.get('profiles') or []:
            pid = profile['id']
            pname = str(profile.get('name') or '默认配置').strip() or '默认配置'
            resolved_doc = _editable_profile(mode, profile)
            recipe, setting = extract_from_v1_document(mid, resolved_doc)
            if mid == ACE_CYCLE_MODE:
                raw_nodes = _profile_document(mode, profile)['run_graph']['nodes']
                raw_cycle = next((n['ace_cycle'] for n in raw_nodes if 'ace_cycle' in n), None)
                if isinstance(raw_cycle, dict) and 'ss_sieve' not in raw_cycle:
                    setting['ace_cycle'].pop('ss_sieve', None)
            entries.append({
                'mode_id': mid,
                'scenario_id': scenario_id(resolved_doc),
                'profile_id': pid,
                'name': pname,
                'recipe': recipe,
                'setting': setting,
                'fp': recipe_fingerprint(recipe),
                'origin_slot': deepcopy(profile.get('legacy_slots')) if 'legacy_slots' in profile else None,
            })

    builds: list[dict] = []
    used_build_ids: set[str] = set()
    source_map: dict[str, str] = {}

    for item in entries:
        src_key = f"{item['mode_id']}/{item['profile_id']}"
        matched = None
        for b in builds:
            if b['base_name'] != item['name'] or b['build']['scenario_id'] != item['scenario_id']:
                continue
            has_mode = item['mode_id'] in b['filled_modes']
            if not has_mode and b['fp'] == item['fp']:
                matched = b
                break
        if matched is not None:
            matched['build']['mode_settings'][item['mode_id']] = deepcopy(item['setting'])
            matched['filled_modes'].add(item['mode_id'])
            if item['origin_slot'] is not None:
                matched['build'].setdefault('legacy_slots', {})[src_key] = item['origin_slot']
            source_map[src_key] = matched['build']['id']
            continue

        bid = _slug_build_id(item['profile_id'], used_build_ids, len(builds) + 1)
        # Complete defaults only after old-mode provenance has been resolved.
        settings = {item['mode_id']: deepcopy(item['setting'])}
        build_obj = {
            'id': bid,
            'name': item['name'],
            'scenario_id': item['scenario_id'],
            'recipe': deepcopy(item['recipe']),
            'mode_settings': settings,
        }
        if item['origin_slot'] is not None:
            build_obj['legacy_slots'] = {src_key: item['origin_slot']}
        builds.append({
            'base_name': item['name'],
            'mode_id': item['mode_id'],
            'fp': item['fp'],
            'filled_modes': {item['mode_id']},
            'build': build_obj,
        })
        source_map[src_key] = bid

    # Disambiguate colliding display names that hold distinct content.
    by_base_name: dict[str, list[dict]] = {}
    for b in builds:
        by_base_name.setdefault(b['base_name'], []).append(b)
    used_names: set[str] = set()
    for base_name, group in by_base_name.items():
        if len(group) == 1:
            used_names.add(group[0]['build']['name'])
            continue
        for entry in group:
            suffix = MODE_SHORT_SUFFIX.get(entry['mode_id'], entry['mode_id'])
            candidate = f'{base_name}〔{suffix}〕'
            n = 2
            while candidate in used_names:
                candidate = f'{base_name}〔{suffix} {n}〕'
                n += 1
            entry['build']['name'] = candidate
            used_names.add(candidate)

    result_builds = [b['build'] for b in builds]
    if not result_builds:
        result_builds = [{
            'id': 'default',
            'name': '默认配置',
            'scenario_id': 'larc',
            'recipe': {'setup': {}, 'larc_policy': None},
            'mode_settings': default_mode_settings(),
        }]

    selected_build_id = result_builds[0]['id']
    if old_selected_mode in builtin_by_id:
        old_profile = builtin_by_id[old_selected_mode].get('selected_profile_id')
        mapped = source_map.get(f'{old_selected_mode}/{old_profile}')
        if mapped:
            selected_build_id = mapped
        selected_mode_id = old_selected_mode
    elif any(m.get('id') == old_selected_mode for m in custom_modes):
        selected_mode_id = old_selected_mode
    else:
        selected_mode_id = 'direct_career'

    revision = v1_library.get('revision', 0)
    if type(revision) is not int or revision < 0:
        revision = 0

    result = {
        'schema_version': SCHEMA_V2,
        'revision': revision,
        'selected_build_id': selected_build_id,
        'selected_mode_id': selected_mode_id,
        'builds': result_builds,
        'custom_modes': custom_modes,
        'migration_meta': {
            'migrated_from_schema': v1_library.get('schema_version'),
            'source_map': source_map,
        },
    }
    return _validate_editable(migrate_shared_builds(result), normalize_library_v2)[0]


def normalize_library_v2(value: dict) -> dict:
    """Validate V2 library integrity, mode settings isolation, and compilability."""
    if not isinstance(value, dict) or value.get('schema_version') != SCHEMA_V2:
        raise ValueError('V2培养方案配置库版本不受支持。')
    result = deepcopy(migrate_shared_builds(value))
    try:
        json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as error:
        raise ValueError('V2培养方案配置库需要有效JSON数据。') from error

    if 'revision' in result:
        if type(result['revision']) is not int or result['revision'] < 0:
            raise ValueError('配置库修订号应为非负整数。')
    else:
        result['revision'] = 0

    builds = result.get('builds')
    if not isinstance(builds, list) or not builds:
        raise ValueError('至少需要一套培养方案。')

    def_settings = default_mode_settings()
    build_ids: set[str] = set()
    names = set()
    for build in builds:
        if not isinstance(build, dict):
            raise ValueError('培养方案条目应为对象。')
        bid = build.get('id')
        bname = build.get('name')
        if not isinstance(bid, str) or not bid.strip():
            raise ValueError('培养方案标识不能为空。')
        if not isinstance(bname, str) or not bname.strip():
            raise ValueError('培养方案名称不能为空。')
        if bid in build_ids:
            raise ValueError('培养方案标识重复：' + bid)
        build_ids.add(bid)
        build['scenario_id'] = scenario_id(build)
        purpose = purpose_id(build)
        name_key = (build['scenario_id'], purpose, bname.strip().casefold())
        if name_key in names:
            raise ValueError('同一剧本、同一用途下已有同名培养方案，请修改名称。')
        names.add(name_key)

        if build.get('recipe') is None:
            build['recipe'] = {'setup': {}}
        if not isinstance(build['recipe'], dict):
            raise ValueError('培养方案 recipe 应为对象。')

        raw_ms = build.get('mode_settings')
        if raw_ms is None:
            raw_ms = {}
        if not isinstance(raw_ms, dict):
            raise ValueError('培养方案 mode_settings 应为对象。')
        ms = deepcopy(def_settings)
        for mid, val in raw_ms.items():
            if not isinstance(val, dict):
                raise ValueError('模式专属参数应为对象：' + str(mid))
            if mid in BUILTIN_MODE_NAMES:
                # Finite budget default protection for cycle modes
                merged = deepcopy(val)
                if isinstance(merged.get('continuation'), dict):
                    from core.auto_trainer.larc_continuation import coerce_continuation_numbers
                    coerce_continuation_numbers(merged['continuation'])
                if isinstance(merged.get('cut_params'), dict):
                    for bkey in ('max_attempts', 'max_tp_items', 'max_carrots', 'refill_operation_limit'):
                        if bkey in merged['cut_params']:
                            coerced = _coerce_int_opt(merged['cut_params'][bkey])
                            if coerced is not None:
                                merged['cut_params'][bkey] = coerced
                if mid in (SS_SIEVE_MODE, ACE_CYCLE_MODE):
                    merged['cycle_budget'] = _clean_cycle_budget(
                        merged.get('cycle_budget'), def_settings[mid]['cycle_budget']
                    )
                    if mid == SS_SIEVE_MODE:
                        merged['ss_sieve'] = normalize_ss_sieve(
                            merged.get('ss_sieve') or def_settings[SS_SIEVE_MODE]['ss_sieve']
                        )
                    else:
                        merged['ace_cycle'] = normalize_ace_cycle(merged.get('ace_cycle'))
                ms[mid] = merged
            else:
                ms[mid] = deepcopy(val)
        # Only an explicitly supplied legacy sieve may seed a *missing*
        # field. A null ACE field records the user's decision to disable it.
        legacy = raw_ms.get(SS_SIEVE_MODE, {}).get('ss_sieve')
        original_cycle = raw_ms.get(ACE_CYCLE_MODE, {}).get('ace_cycle')
        if isinstance(legacy, dict) and (original_cycle is None or 'ss_sieve' not in original_cycle):
            ace, old = ms[ACE_CYCLE_MODE], ms[SS_SIEVE_MODE]
            ace['ace_cycle']['ss_sieve'] = deepcopy(old['ss_sieve'])
            if 'continuation' not in ace and isinstance(old.get('continuation'), dict):
                ace['continuation'] = deepcopy(old['continuation'])
        build['mode_settings'] = {k: v for k, v in ms.items() if k == purpose or k not in BUILTIN_MODE_IDS}
        detach_recipe_plans(build)
        # Only this plan's own mode can run. Hidden records are still validated
        # for storage and preview without granting permission to start them.
        _preview_document(build, purpose)

    custom_modes = result.get('custom_modes')
    if custom_modes is None:
        custom_modes = []
        result['custom_modes'] = custom_modes
    if not isinstance(custom_modes, list):
        raise ValueError('自定义流程列表应为数组。')
    custom_ids: set[str] = set()
    for cm in custom_modes:
        if not isinstance(cm, dict):
            raise ValueError('自定义流程应为对象。')
        cid = cm.get('id')
        cname = cm.get('name')
        if not isinstance(cid, str) or not cid.strip() or not isinstance(cname, str) or not cname.strip():
            raise ValueError('自定义流程标识或名称不能为空。')
        if cid in custom_ids or cid in BUILTIN_MODE_NAMES:
            raise ValueError('自定义流程标识冲突：' + cid)
        custom_ids.add(cid)
        if not isinstance(cm.get('document'), dict) or not isinstance(cm.get('profiles'), list) or not cm['profiles']:
            raise ValueError('自定义流程需要执行文档和至少一套配置。')
        normalize_document(cm['document'])

    if result.get('selected_build_id') not in build_ids:
        result['selected_build_id'] = builds[0]['id']

    sel_mode = result.get('selected_mode_id')
    if sel_mode not in custom_ids:
        selected = next(b for b in builds if b['id'] == result['selected_build_id'])
        result['selected_mode_id'] = selected['purpose_id']

    return result
