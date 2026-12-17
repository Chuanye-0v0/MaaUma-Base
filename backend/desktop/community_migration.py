"""Opt-in, data-only import from an older unpacked installation.

Only inspect named JSON preferences. Never run an old helper or import Python
from the selected source. Existing settings at the destination always win.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile

from desktop import product_updates as updates

STORAGE = 'config/pacer-storage-policy.json'
HARVEST = 'backend/runs/harvest-presets.json'
WORKFLOWS = 'pacer/backend/runs/standalone-panel/career-workflow-library-v2.json'
SCHEMA = 'uma.career_workflow_library.v2'
MAX_JSON = 8 * 1024 * 1024


def _storage(data):
    minutes = data.get('retention_minutes')
    if (data.get('schema_version') != 'maauma.pacer_storage_policy.v1'
            or type(minutes) is not int or minutes not in (30, 120)):
        raise ValueError('storage_policy')
    return {'schema_version': data['schema_version'], 'retention_minutes': minutes}


def _harvest(root, data):
    from core.harvest_presets import catalog, validate_store
    store = validate_store(data, catalog(updates.contained(root, 'backend/data/harvest/catalog.json')))
    store['selection'].update(rerolls=0, tp_budget=0, jewel_budget=0)
    return store


def _panel_integer(value, minimum, maximum):
    # The desktop stores text-box numbers as strings, pickers as integers.
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,6}', value.strip()):
        value = int(value.strip())
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid_panel_number')
    return value


def _basic_build(row):
    """Rebuild an editable basic recipe, without exporting old policy internals."""
    if not isinstance(row, dict):
        return None
    identifier, name, recipe = row.get('id'), row.get('name'), row.get('recipe')
    if (not isinstance(identifier, str) or not re.fullmatch(r'[\w.-]{1,128}', identifier)
            or not isinstance(name, str) or not name.strip() or len(name) > 160
            or not isinstance(recipe, dict)):
        return None
    strategy = recipe.get('strategy')
    if strategy not in (None, 'baseline', 'default', 'auto', 'larc', 'grand_masters'):
        return None
    policy = recipe.get('larc_policy')
    if policy is not None:
        if (not isinstance(policy, dict) or policy.get('variant') != 'baseline'
                or policy.get('revision') not in ('2.1', '2.2', '2.3')
                or any(policy.get(key) for key in ('attribute_weights','decision_preferences',
                        'formula','overrides','weight_graph','weight_timeline','preset_id'))):
            return None
        policy = {'variant': 'baseline', 'revision': policy['revision']}
    if any(source.get(key) for source in (row, recipe) for key in (
            'pack_id', 'strategy_pack', 'preset_id', 'preset_source', 'decision_preferences',
            'attribute_weights', 'weight_graph', 'weight_timeline', 'formula', 'overrides')):
        return None
    setup = recipe.get('setup', {})
    if not isinstance(setup, dict):
        return None
    character = setup.get('character_id') or 'current'
    label = setup.get('character_name') or setup.get('validation_character_name') or ''
    if (not isinstance(character,str) or not isinstance(label,str) or len(label) > 100
            or (character not in ('current','validation') and not re.fullmatch(r'[0-9]{6}', character))
            or (character != 'current' and not label.strip())):
        return None
    safe_setup = {'character_id':character, 'character_name':label.strip()}
    fields = {'support_deck':(0,10), 'borrow_card_id':(0,999999),
              'borrow_min_level':(1,50), 'borrow_min_break':(0,4)}
    safe = {'setup':safe_setup, 'larc_policy':policy}
    targets = recipe.get('targets')
    try:
        for field, limits in fields.items():
            if setup.get(field) is not None:
                safe_setup[field] = _panel_integer(setup[field], *limits)
        if isinstance(targets,dict) and set(targets)=={'speed','stamina','power','guts','wisdom'}:
            safe['targets'] = {key:_panel_integer(value,0,3000) for key,value in targets.items()}
    except ValueError:
        return None
    if recipe.get('running_style') in ('keep','leader','front','middle','back'):
        safe['running_style'] = recipe['running_style']
    modes = {'direct_career': {'career_batch': {'max_careers': 1}}}
    for mode, field in (('cut_preserve','cut_params'),('cut_then_career','cut_params'),
                        ('ss_sieve_cycle','cycle_budget'),('ace_career_cycle','cycle_budget')):
        modes[mode] = {field: {'max_attempts': 1, 'max_tp_items': 0, 'max_carrots': 0}}
    return {'id':identifier, 'name':name, 'recipe':safe, 'mode_settings':modes}


def _workflows(data, skipped):
    if data.get('schema_version') != SCHEMA or not isinstance(data.get('builds'),list):
        raise ValueError('library_schema')
    result, ids = [], set()
    for row in data['builds']:
        build = _basic_build(row)
        if not build or build['id'] in ids:
            continue
        ids.add(build['id'])
        result.append(build)
    count = len(data['builds'])-len(result)
    if count:
        skipped.append({'file': WORKFLOWS, 'reason': f'{count} 套非基础或无法识别的方案保留在旧目录'})
    if not result:
        return None
    selected = data.get('selected_build_id')
    return {'schema_version':SCHEMA,'revision':1, 'selected_mode_id':'direct_career',
            'selected_build_id': selected if isinstance(selected,str) and selected in ids else result[0]['id'],
            'builds':result, 'custom_modes':[]}


def _install_new(target, value):
    """Install a complete file only if the destination is still free."""
    target.parent.mkdir(parents=True,exist_ok=True)
    handle = tempfile.NamedTemporaryFile('w',encoding='utf8',dir=target.parent,delete=False)
    try:
        with handle:
            json.dump(value,handle,ensure_ascii=False,indent=2,allow_nan=False)
            handle.write('\n')
        if os.name == 'nt':
            os.rename(handle.name, target)  # Windows rename never replaces a file.
        else:
            os.link(handle.name, target)
    finally:
        Path(handle.name).unlink(missing_ok=True)


def migrate(root, source, *, dry_run=True):
    """Preview by default. The old directory and any existing user files are read-only."""
    from desktop.maauma_components_parts.tickets import _assert_idle
    updates.require_primary_update()
    root=Path(root).resolve(strict=True)
    if not updates.community_installation(root):
        raise updates.UpdateError('community_package_required')
    if type(dry_run) is not bool or not isinstance(source,str) or not source.strip():
        raise updates.UpdateError('invalid_migration_source')
    try:
        old=Path(source).resolve(strict=True)
        if old.is_relative_to(root) or root.is_relative_to(old):
            raise updates.UpdateError('migration_source_overlaps')
        marker=updates.contained(old,'maauma-suite.json')
        if not marker.is_file() or updates.read_json(marker).get('base_product_id')!='umaa-public':
            raise updates.UpdateError('invalid_migration_source')
    except (OSError,ValueError):
        raise updates.UpdateError('invalid_migration_source') from None
    if not dry_run:
        _assert_idle(root)
    files, skipped = [], []
    for key in (STORAGE,HARVEST,WORKFLOWS):
        try:
            path=updates.contained(old,key)
            if not path.is_file():
                continue
            destination=updates.contained(root,key)
            if destination.exists():
                skipped.append({'file':key,'reason':'当前安装已有设置，保留现有内容'})
                continue
            if path.stat().st_size>MAX_JSON:
                raise ValueError('settings_too_large')
            raw=updates.read_json(path)
            if key == WORKFLOWS:
                clean=_workflows(raw,skipped)
                if clean is None:
                    continue
            elif key == HARVEST:
                clean=_harvest(root,raw)
            else:
                clean=_storage(raw)
            if not dry_run:
                _install_new(destination,clean)
            files.append(key)
        except (ValueError,TypeError,OSError,updates.UpdateError):
            skipped.append({'file':key,'reason':'格式不兼容或文件不可用，原文件未改动'})
    return {'ok':True,'status':'migration_preview' if dry_run else 'migration_complete',
            'files':files,'imported':0 if dry_run else len(files),'skipped':skipped,
            'restart_required':bool(files) and not dry_run}
