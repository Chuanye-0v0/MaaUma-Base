"""Panel adapter for the local parent library.

No Pacer authorization, device calls, file pickers or arbitrary request paths.
The UI owns import/export files; this adapter exchanges JSON values only.
"""
import json
import re
from pathlib import Path
from core import parent_library as store
ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'data/parent_library/factor_catalog.json'
SCAN_ACTIONS = frozenset({'parent_library_scan_start', 'parent_library_scan_status', 'parent_library_scan_stop'})
FIELDS = {'parent_library_list': {'query', 'requirements', 'scope', 'match_mode'}, 'parent_library_get': {'entry_id', 'requirements', 'scope', 'match_mode'}, 'parent_library_import': {'library', 'expected_revision'}, 'parent_library_export': set(), 'parent_library_planner_snapshot': {'requirements', 'scope', 'match_mode'}, 'parent_library_correct': {'entry_id', 'node', 'factor_index', 'changes', 'note', 'expected_revision'}, 'parent_library_delete': {'entry_id', 'expected_revision'}, 'parent_library_catalog': set()}

FIELDS['parent_library_picker_snapshot'] = {'entry_ids'}


def _picker_score(base, entry):
    """Read the score beside the scan page for this account and entry only."""
    # The library deliberately omits score. Its factor/portrait references
    # already point at the scan job, so no listing of old jobs is needed.
    def references():
        yield from (entry.get('portraits') or {}).values()
        for node in (entry['self'], *entry['parents']):
            for factor in (node or {}).get('factors', []):
                yield from factor.get('sources', [])

    for ref in references():
        match = re.fullmatch(r'scans/([a-f0-9]{32})/([A-Za-z0-9_-]+)/page-\d+\.png',
                             ref.get('screenshot') or '')
        if not match or match[2] != entry['entry_id']:
            continue
        path = base / 'scans' / match[1] / match[2] / 'scan-evidence.json'
        try:
            if not path.resolve().is_relative_to(base):
                return None
            evidence = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return None
        identity = evidence.get('identity') if isinstance(evidence, dict) else None
        if not isinstance(identity, dict):
            return None
        for field, key in [('character_name', 'name'), ('variant_name', 'outfit')]:
            if entry.get(field) and identity.get(key) and entry[field] != identity[key]:
                return None
        score = identity.get('score')
        return score if type(score) is int and 0 < score <= 999999 else None
    return None


# Same short keys as UmaParentLibraryView.ShortFactorName. These are display
# aliases, not permission to replace the OCR result or a saved factor key.
_BASIC_NAMES = {
    'blue': dict(speed='速度', stamina='耐力', power='力量', guts='毅力',
                 wisdom='智力', intelligence='智力'),
    'red': dict(turf='草地', dirt='泥地', short='短距离', sprint='短距离',
                mile='英里', middle='中距离', medium='中距离', long='长距离',
                nige='领跑', senko='跟前', senkou='跟前', sashi='居中', oikomi='后追'),
}


def _picker_factor_catalog(path):
    # The lightweight development tree can have just the derived planner
    # catalog. Never promote a raw OCR reading to a confirmed factor key.
    try:
        if path.is_file():
            rows = store.catalog_choices(path)
            scenarios = set(store.catalog_scenario_names(path))
        else:
            data = json.loads(path.with_name('planner_catalog.json').read_text(encoding='utf-8-sig'))
            rows = [row for row in data['targets'] if row['kind'] == 'factor']
            scenarios = set(data.get('scenario_names', []))
        names = {row['factor_key']: row['name'] for row in rows}
        scenarios.update(row['name'] for row in rows if row.get('is_scenario'))
        return names, scenarios
    except (OSError, ValueError, KeyError, TypeError):
        return {}, set()


def _picker_factors(node, catalog):
    """Project a single family member. Ignore repeated scans, never add stars twice."""
    names, scenarios = catalog
    merged = {}
    rows = []
    # Prefer a canonical row over its raw-only duplicate. White and green
    # factors can have the same name, so every alias is scoped to its color.
    aliases = {}
    for factor in node['factors']:
        kind, key, raw = factor['kind'], factor['factor_key'], factor['raw_name']
        short = key.partition(':')[2] if key else raw
        label = names.get(key) or _BASIC_NAMES.get(kind, {}).get(short, short)
        if key and raw:
            aliases.setdefault((kind, raw), set()).add(label)
        rows.append((factor, label))
    for i, (factor, label) in enumerate(rows):
        kind, key, raw = factor['kind'], factor['factor_key'], factor['raw_name']
        mapped = aliases.get((kind, raw))
        if not key and mapped and len(mapped) == 1:
            label = next(iter(mapped))
        # Unreadable labels are distinct unknown rows, not one shared factor.
        group = (kind, label or i)
        if group in merged:
            prior = merged[group]
            if prior['stars'] != factor['stars']:
                prior['stars'] = None
            if not prior['factor_key'] and key:
                prior['factor_key'] = key
            continue
        merged[group] = {**{k: factor[k] for k in store.FACTOR_FIELDS},
                         'display_name': label or None, 'is_scenario': kind == 'white' and label in scenarios}
    return list(merged.values())


def _picker_snapshot(library, base, *, entry_ids=None, catalog_path=None):
    """Project the already normalized library once; no ranking or pair comparisons."""
    selected = library['entries']
    catalog = None
    if entry_ids is not None:
        lookup = {entry['entry_id']: entry for entry in selected if entry['entry_id'] in entry_ids}
        selected = [lookup[key] for key in dict.fromkeys(entry_ids) if key in lookup]
        catalog = _picker_factor_catalog(Path(catalog_path) if catalog_path is not None else CATALOG)
    fields = ('character_id', 'character_name', 'variant_id', 'variant_name', 'trained_on')

    def identity(row):
        return {key: row[key] for key in fields if row.get(key)}

    def node(row):
        if row is None:
            return None
        if catalog is not None:
            factors = _picker_factors(row, catalog)
            missing = list(row['missing'])
            if any(f['stars'] is None for f in factors) and 'unknown_factor_stars' not in missing:
                missing.append('unknown_factor_stars')
            return {**identity(row), 'factors': factors, 'scope': row['scope'],
                    'status': 'partial' if missing else row['status'], 'missing': missing}
        factors = [{key: item[key] for key in store.FACTOR_FIELDS}
                   for item in row['factors'] if item['kind'] in ('blue', 'red', 'green')]
        return {**identity(row), 'factors': factors}

    entries = [{
        'entry_id': entry['entry_id'], **identity(entry),
        'score': _picker_score(base, entry),
        'self': node(entry['self']), 'parents': [node(row) for row in entry['parents']],
    } for entry in selected]
    return {'revision': library['revision'], 'entries': entries}


def supports(action):
    return action in FIELDS or action in SCAN_ACTIONS

def _success(payload):
    return {'ok': True, 'results': [payload]}

def _error(code, message):
    return {'ok': False, 'code': code, 'message': message, 'error': message, 'results': [{'code': code, 'message': message, 'error': {'code': code, 'message': message}}]}

def _metadata(library):
    return {key: library[key] for key in ('schema_version', 'library_id', 'name', 'revision')}

def _bound_account(request, root, *, write=False):
    return store.resolve_account_id(root, request.get('account_id'),
                                    expected_account_id=request.get('expected_account_id'), require_bound=write)


def _account_conflict():
    return _error('parent_library_account_conflict', '种马库账号已变化或未绑定，请刷新当前账号后重试。')


def _scan_status(root=None, account_id=None):
    from desktop.parent_library_jobs import scan_status
    return scan_status(root, account_id=account_id)

def dispatch_scan(request, *, root=None):
    from desktop.parent_library_jobs import start_scan, stop_scan, scan_status
    allowed = {'action', 'request_id', 'mode', 'endpoint', 'adb_path', 'scan_id', 'limit', 'owner_pid', 'account_id', 'expected_account_id'}
    if request['action'] == 'parent_library_scan_start':
        allowed.add('expected_revision')
    if set(request) - allowed:
        return _error('parent_library_invalid_request', '扫描只接受当前设备和数量参数。')
    try:
        action = request['action']
        account_id = _bound_account(request, root, write=action != 'parent_library_scan_status')
        request = {**request, 'account_id': account_id}
        if action == 'parent_library_scan_start':
            value = start_scan(request, root)
        elif action == 'parent_library_scan_stop':
            value = stop_scan(request, root)
        else:
            value = scan_status(root, account_id=account_id)
        return _success({'account_id': account_id, 'scan_status': value})
    except store.LibraryAccountConflict:
        return _account_conflict()
    except store.LibraryConflict:
        return _error('parent_library_revision_conflict', '扫描前种马库已被另一面板修改，请刷新。')
    except ValueError as error:
        return _error('parent_library_scan_unavailable', str(error))
    except OSError:
        return _error('parent_library_scan_unavailable', '无法保存扫描任务，请检查本机目录是否可写。')

def dispatch(request, *, root=None, catalog_path=None):
    """Return the shared panel result envelope."""
    if not isinstance(request, dict) or not isinstance(request.get('action'), str):
        return _error('parent_library_invalid_request', '种马库请求格式不正确。')
    action = request['action']
    if action in SCAN_ACTIONS:
        return dispatch_scan(request, root=root)
    if action not in FIELDS:
        return _error('parent_library_action_unknown', '不支持这项种马库操作。')
    allowed = FIELDS[action] | {'action', 'request_id', 'mode', 'endpoint', 'account_id', 'expected_account_id'}
    if set(request) - allowed:
        return _error('parent_library_invalid_request', '种马库仅接受对应操作的参数和 JSON 内容，不接受文件路径。')
    try:
        if action == 'parent_library_catalog':
            path = catalog_path if catalog_path is not None else CATALOG
            factors = store.catalog_choices(path)
            return _success({'factors': factors, 'count': len(factors), 'scenario_names': store.catalog_scenario_names(path)})
        account_id = _bound_account(request, root, write=action in ('parent_library_correct', 'parent_library_import', 'parent_library_delete'))
        library = store.load_library(root=root, account_id=account_id)
        if action == 'parent_library_list':
            return _success({'account_id': account_id, 'library': _metadata(library), 'version': library['revision'], 'entries': store.list_entries(library, request.get('query', ''), request.get('requirements'), request.get('scope', 'self'), request.get('match_mode', 'all')), 'scan_status': _scan_status(root, account_id=account_id)})
        if action == 'parent_library_get':
            from desktop.parent_library_images import entry_portraits
            entry = store.get_entry(library, request.get('entry_id'))
            portrait_root = store.store_path(root, account_id=account_id).parent
            return _success({'account_id': account_id, 'library': _metadata(library), 'version': library['revision'], 'entry': entry, 'score': _picker_score(portrait_root, entry), 'portraits': entry_portraits(entry, root=portrait_root), 'assessment': store.assess_entry(entry, request.get('requirements'), request.get('scope', 'self'), request.get('match_mode', 'all')), 'duplicate_candidates': store.duplicate_candidates(library, entry['entry_id'])})
        if action == 'parent_library_export':
            return _success({'account_id': account_id, 'library': store.export_library(library)})
        if action == 'parent_library_picker_snapshot':
            ids = request.get('entry_ids')
            if 'entry_ids' in request and (not isinstance(ids, list) or not 1 <= len(ids) <= 2
                    or any(not isinstance(key, str) or not key.strip() for key in ids)):
                return _error('parent_library_invalid_request', '因子详情只接受一至两条成品编号。')
            base = store.store_path(root, account_id=account_id).parent.resolve()
            return _success({'account_id': account_id, 'snapshot': _picker_snapshot(
                library, base, entry_ids=ids, catalog_path=catalog_path)})
        if action == 'parent_library_planner_snapshot':
            return _success({'account_id': account_id, 'snapshot': store.planner_snapshot(library, request.get('requirements'), request.get('scope', 'self'), request.get('match_mode', 'all'))})
        if type(request.get('expected_revision')) is not int or request['expected_revision'] < 0:
            return _error('parent_library_revision_required', '修改种马库前请先读取当前版本，再提交对应版本号。')
        if action == 'parent_library_import':
            updated = store.import_library(request.get('library'), catalog_path=catalog_path)
        elif action == 'parent_library_delete':
            updated = store.delete_entry(library, request.get('entry_id'))
        else:
            updated = store.correct_factor(library, request.get('entry_id'), request.get('node'), request.get('factor_index'), request.get('changes'), note=request.get('note'))
        saved = store.save_library(updated, root=root, expected_revision=request['expected_revision'], account_id=account_id)
        payload = {'account_id': account_id, 'library': saved, 'version': saved['revision']}
        if action == 'parent_library_correct':
            payload['entry'] = store.get_entry(saved, request['entry_id'])
        return _success(payload)
    except store.LibraryAccountConflict:
        return _account_conflict()
    except store.LibraryConflict:
        return _error('parent_library_revision_conflict', '种马库已被另一面板修改或正在保存，请重新读取后再提交。')
    except OSError:
        if action == 'parent_library_catalog':
            return _error('parent_library_catalog_unavailable', '因子目录暂不可用，未识别名称仍可保留为待校对。')
        return _error('parent_library_storage_unavailable', '本地种马库暂时无法读写，请检查存储位置是否可用。')
    except (ValueError, KeyError, TypeError, AttributeError):
        return _error('parent_library_invalid_data', '种马库数据或筛选条件不正确，请刷新后检查条目、因子和版本。')

def main():
    import json
    import sys
    raw = sys.stdin.read(32 * 1024 * 1024 + 1)
    try:
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError()
        value = dispatch(json.loads(raw))
    except (ValueError, TypeError):
        value = _error('parent_library_invalid_request', '种马库请求格式不正确或内容过大。')
    print(json.dumps(value, ensure_ascii=False))
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
