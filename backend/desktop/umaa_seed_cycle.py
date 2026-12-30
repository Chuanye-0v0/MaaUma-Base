"""Finite current-account seed farming, backed by the existing task owners.

No login, account switching, resource refill, or blind game inputs. A stopped
attempt is kept and explicitly resumed; a completed run never restarts itself.
"""
import logging
from copy import deepcopy
import json
from pathlib import Path
import sys
import time
from core.factor_goals import SEED_OBSERVER_ID, cycle_match_keys, seed_policy, validate_targets
from core.harvest_presets import catalog, validate_snapshot

_logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / 'runs/seed-cycle-settings.json'
DEFAULTS = dict(max_cycles=1, targets=[], total_tp_budget=0, total_jewel_budget=0,
                resume=False, adopt_existing=False, harvest_after_single=False, integrated=False)
REASONS = dict(operator_stop='已手动停止，进度已保存', seed_total_tp_budget_exhausted='本次TP总预算已用尽，未再次开种', seed_factor_result_incomplete='因子结果尚未完整核实，保留现场与进度', seed_crop_missing_not_a_completed_cycle='没有找到原育成，不计入已完成轮数', seed_current_account_changed='当前账号已改变，停止操作', seed_uncertain_input_or_account_pause='存在未确认操作或账号暂停，需要先核实')
REASONS['seed_scenario_observation_unverified'] = '开种页面尚未切换到预期步骤，请等画面稳定后点「继续原任务」。原进度已保留。'
REASONS['seed_new_start_previous_transaction_unverified'] = '上次开种尚未核实。请到「开种 → 上次育成」继续原任务，已手动处理完的可回主页后归档。'
REASONS['seed_already_collected'] = '已确认空仓并返回主页。旧批次已结束，本次不计收菜轮数，也没有自动开新局。'
REASONS['seed_crop_missing_not_a_completed_cycle'] = '没有找到原育成。若已手动收完，请回主页，在「开种 → 上次育成」归档旧记录。'
REASONS['seed_uncertain_input_or_account_pause'] = '上次操作结果未确认，请先检查游戏和消耗。已手动处理的，可回主页到「开种 → 上次育成」归档。'
REASONS['seed_input_unconfirmed'] = '上次点击结果未确认，请核对游戏进度和消耗，未重复点击。手动收尾后可回主页，在「开种 → 上次育成」归档。'
REASONS['seed_child_endpoint_unverified'] = '未确认当前画面来自原模拟器，已保留原批次。请切回原设备后点「继续原任务」。'
REASONS['seed_input_without_result_requires_review'] = '上次操作缺少结果回执，已保留原批次。请核对游戏进度和消耗，手动收尾后才可回主页归档。'
REASONS['seed_previous_navigation_home_required'] = '上次开种准备尚未完成。请到「开种 → 上次育成」继续原任务，或回游戏主页后放弃旧准备。'
REASONS['operator_abandon_preparation'] = '已放弃未提交的开种准备，原记录和累计消耗保留'
REASONS['seed_resume_target_changed'] = '上次开种记录已变化或不存在。请核对设备，在「开种 → 上次育成」重新选择「继续原任务」。未启动新一局。'
REASONS['seed_training_wait_timeout'] = '等待成熟超过 6 小时，进度已保存。点「继续原任务」可重新检查成熟状态。'
REASONS['seed_account_requires_user'] = '账号状态未确认。请先恢复原账号。若收菜前中断且尚未手动收菜，请回主页，在「开种 → 上次育成」核实收菜账号冲突。'
REASONS['account_connection_conflict'] = REASONS['seed_account_requires_user']
REASONS['seed_harvest_conflict_reviewed'] = '已核实收菜入口中断，原批仍暂停，可点「继续原任务」。'
WAIT_LIMIT = 6 * 3600

_ABANDON_MESSAGES = {
    'seed_previous_setup_abandoned': '已归档上次未提交的开种准备，原回执和累计消耗保留；未执行游戏操作。确认游戏状态后可另点开始。',
    'seed_abandon_previous_not_preparation': '没有可放弃的未提交开种准备；如有育成或收菜，请继续原批。',
    'seed_abandon_previous_unverified': '上次可能存在未确认操作、资源消耗或账号异常，不能直接放弃。请继续原批或核实现场。',
    'seed_abandon_observation_unverified': '请先手动回到游戏主页，确认当前账号及育成状态，再试放弃准备；若已有育成请继续原任务或收菜。',
    'seed_abandon_owner_changed': '上次任务记录已变化，未放弃；请刷新后重试。',
    'device_busy': '当前设备正在运行任务；请先停止并确认，再试放弃准备。',
    'seed_abandon_read_failed': '未能核实上次准备或游戏页面，原记录未放弃；请继续原任务或重试。',
}

REASONS['ordinary_career_in_progress'] = '已返回主页并保留普通育成，不计收菜或开种次数。请先完成原局。'


def _save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    temporary.replace(path)

def settings(value, library=None, *, require_targets=True):
    library = library or catalog()
    if not isinstance(value, dict) or set(value) - set(DEFAULTS):
        raise ValueError('连续刷种马设置无效')
    result = {**DEFAULTS, **deepcopy(value)}
    for key, low, high in [('max_cycles', 1, 100), ('total_tp_budget', 0, 9999), ('total_jewel_budget', 0, 9999)]:
        if type(result[key]) is not int or not low <= result[key] <= high:
            raise ValueError('轮数或本次资源总上限无效')
    if any(type(result[key]) is not bool for key in ('resume', 'adopt_existing', 'harvest_after_single', 'integrated')):
        raise ValueError('连续任务启动方式无效')
    if result['targets'] or (require_targets and (not result['integrated'])):
        result['targets'] = validate_targets(result['targets'], {r['key'] for r in library['factors']})
    elif result['targets'] != []:
        raise ValueError('目标因子无效')
    return result

def _resume_target(value):
    """Request-only identity. A client cannot supply a filesystem path."""
    from desktop.umaa_public_context import normalize_endpoint
    error = REASONS['seed_resume_target_changed']
    if not isinstance(value, dict) or set(value) != {'endpoint', 'batch_id'}:
        raise ValueError(error)
    batch_id = value['batch_id']
    if not isinstance(batch_id, str) or not batch_id.isascii() or not batch_id.isdigit():
        raise ValueError(error)
    if normalize_endpoint(value['endpoint']) != value['endpoint']:
        raise ValueError(error)
    return dict(value)


def validate(options, library=None):
    from desktop.mfa_backend import validate_options
    if not isinstance(options, dict) or set(options) - {'cycle', 'plant', 'harvest', 'resume_target'}:
        raise ValueError('seed_cycle_options_invalid')
    result = dict(cycle=settings(options.get('cycle', {}), library), plant=validate_options('plant', options.get('plant', {})), harvest=validate_options('harvest', options.get('harvest', {})))
    if result['cycle']['resume']:
        result['resume_target'] = _resume_target(options.get('resume_target'))
    elif 'resume_target' in options:
        raise ValueError('seed_cycle_options_invalid')
    result['harvest']['return_home'] = False
    preset = result['harvest'].get('preset')
    if preset is None:
        preset = dict(version=1, skill_list=None, factor_profile=None, rerolls=0, tp_budget=0, jewel_budget=0)
    if preset['factor_profile'] is None:
        # Observation only, including on resume of old snapshots. Keep the
        # saved limits in place but never authorize spending from them.
        preset['factor_profile'] = dict(id=SEED_OBSERVER_ID, name='连续种马目标', star_weights=[1, 2, 3], weights=[dict(**row, weight=1) for row in result['cycle']['targets']])
    result['harvest']['preset'] = validate_snapshot(preset, library)
    return result


def notify_harvest_factors(result, preset, *, dedupe_key=None, index=None, total=None):
    """A completed round owns one detailed push, including a zero-draw target hit."""
    try:
        selection = result.get('factor_selection') or {}
        if (result.get('ok') is not True or result.get('dry_run') or result.get('skipped')
                or result.get('pending') or (result.get('action_outcome') or {}).get('execution_status') == 'uncertain'
                or selection.get('done') is not True
                or any(selection.get(k) for k in ('pending', 'confirmation_submitted', 'await_selection', 'needs_comparison'))):
            return False
        if not (selection.get('rolls') or selection.get('picker_last')
                or any(row.get('roll') for row in selection.get('history', []))):
            from core.factor_goals import allows_factor_reroll
            from core.harvest_presets import effective_rerolls
            if (not preset or not effective_rerolls(preset)
                    or not allows_factor_reroll(preset.get('factor_profile'))
                    or 'reroll_sources' in preset and not any(preset['reroll_sources'].values())):
                return False
        from desktop.notifications import send_factor_result
        if dedupe_key is None:
            dedupe_key = f"harvest:{Path(result['output_dir']).parent.name}:factors"
        receipt = send_factor_result(selection, scenario='harvest', dedupe_key=dedupe_key,
                                     index=index, total=total)
        # Muting career summaries should not suppress the separate seed hit opt-in.
        # A failed or ambiguous delivery must not trigger a second provider request.
        return receipt is not None and receipt.get('status') != 'muted'
    except Exception as error:
        _logger.debug("Factor notification unavailable (%s)", type(error).__name__)
        return True


def _can_count_unrecognized_factors(config, result, factors):
    """For an explicitly no-learn, no-target, no-reroll cycle only.

    Called after the normal verified harvest completion check. An unreadable
    factor list is not a failed settlement, but must never count as a goal hit
    or conceal a pending factor transaction.
    """
    harvest = config['harvest']
    preset = harvest.get('preset') or {}
    outcome = result.get('action_outcome') or {}
    return (
        harvest.get('learn_skills') is False
        and config['cycle']['targets'] == []
        and not (preset.get('factor_profile') or {}).get('requirements')
        and type(preset.get('rerolls')) is int and (preset['rerolls'] == 0
            or 'reroll_sources' in preset and not any(preset['reroll_sources'].values()))
        and result.get('current_account_only') is True
        and outcome.get('execution_status') in (None, 'executed', 'not_executed')
        and not result.get('account_conflict') and not result.get('account_paused')
        and outcome.get('decision') != 'pause_account'
        and factors.get('done') is True
        and factors.get('limit_reason') == 'factor_list_not_fully_recognized'
        and not any(factors.get(k) for k in ('pending', 'await_selection', 'needs_comparison', 'confirmation_submitted'))
        and all(type(factors.get(k)) is int and factors[k] == 0 for k in ('rolls', 'tp_spent', 'jewel_spent'))
    )

def editor_request(value):
    if not isinstance(value, dict) or value.get('action') not in {'load', 'save', 'preflight_start', 'inspect_current', 'abandon_setup', 'archive_handled', 'review_harvest_conflict'}:
        raise ValueError('seed_editor_request_invalid')
    if value['action'] == 'preflight_start':
        return _public_preflight_start(value)
    if value['action'] == 'inspect_current':
        return _inspect_current(value)
    if value['action'] == 'archive_handled':
        return _archive_handled(value)
    if value['action'] == 'abandon_setup':
        return _public_abandon_setup(value)
    if value['action'] == 'review_harvest_conflict':
        return _review_harvest_conflict(value)
    library = catalog()
    stored = json.loads(SETTINGS.read_text(encoding='utf8')) if SETTINGS.exists() else DEFAULTS
    draft = settings(value['settings'] if value['action'] == 'save' else stored, library, require_targets=value['action'] == 'save')
    if value['action'] == 'save':
        _save(SETTINGS, draft)
    return dict(ok=True, results=[dict(settings=draft, factors=library['factors'])])

def _public_start_unresolved(value):
    if isinstance(value, list):
        return any((_public_start_unresolved(row) for row in value))
    if not isinstance(value, dict):
        return False
    flags = {'pending', 'pending_race', 'pending_exchange', 'pending_purchase', 'pending_confirmation', 'pending_refill', 'pending_spin', 'purchase_pending', 'await_selection', 'needs_comparison', 'account_conflict', 'account_paused', 'account_held', 'conflict_check_error', 'active_consumption', 'active_transaction', 'needs_reconciliation', 'unsettled'}
    protected = {'seed_account_requires_user', 'seed_uncertain_input_or_account_pause', 'seed_input_unconfirmed', 'account_connection_conflict'}
    for key, item in value.items():
        if key in flags and item is not None and (item is not False) and (item != {}):
            return True
        if key == 'execution_status' and item not in ('not_executed', 'executed', None):
            return True
        if key == 'decision' and (not isinstance(item, (str, type(None))) or item == 'pause_account'):
            return True
        if key == 'reason' and (not isinstance(item, (str, type(None))) or item in protected):
            return True
        if _public_start_unresolved(item):
            return True
    return False

def _public_start_input_evidence(value):
    if isinstance(value, list):
        return any((_public_start_input_evidence(row) for row in value))
    if not isinstance(value, dict):
        return False
    submitted = {'start_submitted', 'start_confirmed', 'finish_submitted', 'completion_submitted', 'factors_requested', 'factor_choice_submitted', 'purchase_submitted', 'confirmation_submitted', 'harvest_skill_attempted'}
    for key, item in value.items():
        if key in submitted and item:
            return True
        if key in {'input_attempts', 'acknowledged_inputs', 'device_actions', 'device_action_count', 'tp_spent', 'jewel_spent', 'carrots'}:
            if type(item) is not int or item != 0:
                return True
        if key == 'performed' and item is True:
            return True
        if key == 'status' and item == 'dispatch_intent':
            return True
        if key in {'request_id', 'finish_submission', 'start_cost'} and item:
            return True
        if _public_start_input_evidence(item):
            return True
    return False


def _public_start_consuming_evidence(value):
    """Resource/commit evidence, distinct from a confirmed navigation tap."""
    if isinstance(value, list):
        return any(_public_start_consuming_evidence(row) for row in value)
    if not isinstance(value, dict):
        return False
    submitted = {'start_submitted', 'start_confirmed', 'finish_submitted', 'completion_submitted',
                 'factors_requested', 'factor_choice_submitted', 'purchase_submitted', 'purchase_performed',
                 'confirmation_submitted', 'harvest_skill_attempted', 'refill_purchased', 'start_cost',
                 'finish_submission', 'request_id', 'prior_submission'}
    counters = {'tp_spent', 'jewel_spent', 'carrots', 'tp_items', 'tp_items_used', 'rolls'}
    for key, item in value.items():
        if key in submitted and item:
            return True
        if key in counters and (type(item) is not int or item != 0):
            return True
        if _public_start_consuming_evidence(item):
            return True
    return False

def _without_verified_navigation_counters(value, records, *, require_bound_records=False):
    """Drop only aggregate counts (or a repeated, fully bound receipt list)."""
    if not isinstance(value, dict):
        return value
    if 'endpoint' in value and (not records or value['endpoint'] != records[0].get('endpoint')):
        return value
    clean = deepcopy(value)
    if require_bound_records:
        if clean.get('records') != records:
            return value  # unknown/unbound metadata is not a receipt summary
        clean.pop('records')
    count = len(records)
    for field in ('device_actions', 'device_action_count', 'input_attempts', 'acknowledged_inputs'):
        if type(clean.get(field)) is int and clean[field] == count:
            clean.pop(field)
    return clean


def _public_start_navigation_proven(source, prior, context, documents, endpoint):
    from desktop.umaa_plant_setup_resume import proven
    records = prior.get('records')
    if not isinstance(records, list) or not records or any((not isinstance(row, dict) or not isinstance(row.get('receipt_path'), str) for row in records)):
        return False
    if not proven(source, endpoint):
        return False
    if context.get('endpoint', endpoint) != endpoint:
        return False
    if _public_start_consuming_evidence(prior) or any(_public_start_consuming_evidence(value) for _, value in documents):
        return False
    if _public_start_input_evidence(_without_verified_navigation_counters(context, records)):
        return False
    receipts = {Path(row['receipt_path']).resolve() for row in records}
    recognized = receipts | {source / name for name in ('adapter_result.json', 'backend_result.json', 'context.json', 'recovery/last-action.json')}
    for path, value in documents:
        if path.resolve() not in recognized:
            if path.name.endswith('-receipt.json') or any(word in path.name.lower() for word in ('intent', 'ledger', 'submission')):
                return False
            # A sidecar with the *same* verified receipt list and matching
            # totals is redundant evidence, not a fresh game operation.
            if _public_start_input_evidence(_without_verified_navigation_counters(value, records, require_bound_records=True)):
                return False
    return True

def _reviewed_conflict_fields(value):
    """Ignore just the acknowledged login interruption, never input or resource state."""
    clean = dict(value)
    if clean.get('reason') == 'account_connection_conflict':
        clean.pop('reason')
    for key in ('account_conflict', 'account_paused'):
        if clean.get(key) is True:
            clean.pop(key)
    if clean.get('decision') == 'pause_account' and clean.get('execution_status') == 'not_executed':
        clean.pop('decision')
    if isinstance(clean.get('action_outcome'), dict):
        clean['action_outcome'] = _reviewed_conflict_fields(clean['action_outcome'])
    return clean


def _scenario_child_readonly(source, result, *, reviewed_conflict=False):
    """A failed reconciliation read may keep its old owner, never hide inputs."""
    source = Path(source)
    if reviewed_conflict:
        result = _reviewed_conflict_fields(result)
        if _public_start_consuming_evidence(result):
            return False
    if result and (result.get('ok') is True or result.get('records') not in (None, [])
                   or any(result.get(key) for key in ('account_conflict', 'account_paused', 'passive_popup_receipts', 'tp_refill'))
                   or _public_start_input_evidence(result) or _public_start_unresolved(result)):
        return False
    if (any(source.rglob('*-receipt.json')) or any(source.rglob('*-submitted.json'))
            or any(source.rglob('*.intent.json')) or any(source.rglob('popup-actions/*.json'))
            or (source / 'tp-refill').exists()):
        return False
    try:
        for path in (source / 'context.json', source / 'recovery/last-action.json'):
            if path.exists():
                value = json.loads(path.read_text(encoding='utf8'))
                if reviewed_conflict and isinstance(value, dict):
                    value = _reviewed_conflict_fields(value)
                    if _public_start_consuming_evidence(value):
                        return False
                if not reviewed_conflict and isinstance(value, dict) and _account_interrupted(value):
                    return False
                if not isinstance(value, dict) or _public_start_input_evidence(value) or _public_start_unresolved(value):
                    return False
    except (OSError, ValueError, TypeError):
        return False
    return True

def _public_fresh_start_guard(engine, state, directory):
    """Read only the old current owner before admitting a different new plan."""
    reason = 'seed_new_start_previous_transaction_unverified'
    if not isinstance(state, dict) or type(state.get('version')) is not int or state['version'] != 1 or (state.get('endpoint') != engine.endpoint) or (state.get('status') not in {'running', 'paused', 'completed', 'ended'}) or (not isinstance(state.get('config'), dict)) or (not isinstance(state.get('history'), list)) or any((type(state.get(key)) is not int or state[key] < 0 for key in ('completed_cycles', 'tp_spent', 'jewel_spent'))):
        raise RuntimeError('seed_new_start_previous_journal_unverified')
    if _public_start_unresolved(state):
        raise RuntimeError(reason)
    current = state.get('current')
    # Earlier local builds persisted a terminal 'completed' phase and kept
    # the last (already counted) harvest attempt for review.
    if (state['status']=='completed' and isinstance(current, dict)
            and current.get('phase')=='completed' and state['completed_cycles']>0
            and current.get('number')==state['completed_cycles']==len(state['history'])):
        return
    if not isinstance(current, dict) or type(current.get('number')) is not int or current['number'] < 1 or (current.get('phase') not in {'plant', 'wait', 'harvest'}):
        raise RuntimeError('seed_new_start_previous_owner_unverified')
    attempt = current.get('attempt')
    if attempt is None:
        return
    if not isinstance(attempt, dict) or not isinstance(attempt.get('output'), str):
        raise RuntimeError('seed_new_start_previous_owner_unverified')
    if attempt.get('seed_resume_setup_from') is not None:
        # A fresh read child can still own an earlier uncertain navigation.
        # Only same-batch resume may reconcile it.
        raise RuntimeError(reason)
    task = 'plant' if current.get('phase') == 'plant' else 'harvest'
    source = Path(attempt['output']).resolve()
    if not source.is_relative_to(directory.resolve()) or source.name != task or source.parent.parent.name != 'tasks' or (not source.parent.name.isdigit()):
        raise RuntimeError('seed_new_start_previous_owner_unverified')

    def read(path):
        value = json.loads(path.read_text(encoding='utf8'))
        if not isinstance(value, dict):
            raise RuntimeError(reason)
        return value
    try:
        result_path = source / 'adapter_result.json'
        prior = read(result_path) if result_path.exists() else None
        context_path = source / 'context.json'
        context = read(context_path) if context_path.exists() else {}
        boundary_path = source / 'recovery/last-action.json'
        boundary = read(boundary_path) if boundary_path.exists() else {}
        if any((_public_start_unresolved(row) for row in (prior, context, boundary))):
            raise RuntimeError(reason)
        # An identity interruption may have no receipt and zero input attempts.
        # That is still an unresolved owner, not evidence for starting over.
        if any(_account_interrupted(row) for row in (prior or {}, context, boundary)):
            raise RuntimeError(reason)
        if prior is not None:
            if prior.get('current_account_only') is not True:
                raise RuntimeError('seed_new_start_previous_owner_unverified')
            observed = prior.get('last_observation') or {}
            if not isinstance(observed, dict) or observed.get('endpoint', engine.endpoint) != engine.endpoint:
                raise RuntimeError('seed_new_start_previous_owner_unverified')
            for key in ('action_outcome', 'factor_selection', 'tp_refill'):
                if key in prior and prior[key] is not None and (not isinstance(prior[key], dict)):
                    raise RuntimeError(reason)
        documents = []
        for path in source.rglob('*.json'):
            if not path.resolve().is_relative_to(source):
                raise RuntimeError('seed_new_start_previous_owner_unverified')
            value = json.loads(path.read_text(encoding='utf8'))
            if not isinstance(value, (dict, list)):
                raise RuntimeError(reason)
            documents.append((path, value))
        if any((_public_start_unresolved(row) for _, row in documents)):
            raise RuntimeError(reason)
        if prior is not None and engine._verified(task, prior):
            return
        evidence = any((_public_start_input_evidence(row) for _, row in documents))
        evidence = evidence or any((path.name.endswith('-receipt.json') or any((word in path.name.lower() for word in ('intent', 'ledger', 'submission'))) for path, _ in documents))
        if prior is None:
            if evidence:
                raise RuntimeError(reason)
            return
        if prior.get('device_actions') == 0 and type(prior.get('device_actions')) is int and (prior.get('device_action_count_complete') is True) and (prior.get('records') == []) and (not evidence):
            return
        if task == 'plant' and _public_start_navigation_proven(source, prior, context, documents, engine.endpoint):
            return 'verified_navigation'
        raise RuntimeError(reason)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(reason) from error

def _public_latest_state(selected):
    """Read only the selected device's existing seed owner."""
    root = Path(ROOT).resolve()
    scope = (root / 'runs/seed-cycles' / selected.rpartition(':')[2]).resolve()
    if not scope.is_relative_to(root):
        raise RuntimeError('seed_journal_scope_invalid')
    return _latest_state(scope)


def _latest_state(scope, *, expected_batch=None):
    latest = scope / 'latest.json'
    if not latest.exists():
        return None, None
    if not latest.is_file() or not latest.resolve().is_relative_to(scope):
        raise RuntimeError('seed_journal_scope_invalid')
    saved = json.loads(latest.read_text(encoding='utf-8-sig'))
    if not isinstance(saved, dict) or set(saved) != {'directory'} or (not isinstance(saved.get('directory'), str)):
        raise RuntimeError('seed_journal_scope_invalid')
    supplied = Path(saved['directory'])
    directory = supplied.resolve()
    if not supplied.is_absolute() or directory.parent != scope or (not directory.name.isdigit()) or (not directory.is_dir()):
        raise RuntimeError('seed_journal_scope_invalid')
    if expected_batch is not None and (supplied.name != expected_batch or directory.name != expected_batch):
        raise RuntimeError('seed_resume_target_changed')
    state_path = directory / 'state.json'
    if not state_path.is_file() or not state_path.resolve().is_relative_to(directory):
        raise RuntimeError('seed_journal_scope_invalid')
    state = json.loads(state_path.read_text(encoding='utf-8-sig'))
    return directory, state


def _public_preflight_start(value):
    """Selected-connection, file-only admission before any queued game task."""
    from desktop.umaa_public_context import bind, endpoint
    from types import SimpleNamespace, MethodType
    if set(value) != {'action', 'connection'}:
        raise ValueError('seed_start_preflight_request_invalid')
    bind(value['connection'])
    selected = endpoint()
    directory, state = _public_latest_state(selected)
    if directory is None:
        return dict(ok=True, results=[dict(ready=True)])
    engine = SimpleNamespace(endpoint=selected)
    engine._verified = MethodType(SeedCycle._verified, engine)
    recovery = _public_fresh_start_guard(engine, state, directory)
    return dict(ok=True, results=[dict(ready=True, recovery=recovery)])


def _abandon_reply(code):
    return dict(ok=True, results=[dict(abandoned=code == 'seed_previous_setup_abandoned',
                                     reason_code=code, message=_ABANDON_MESSAGES[code])])


def _scene_of(observed):
    """Describe a page without turning it into permission to spend or start."""
    from core.training_continuation import continuation_phase
    page = observed.get('page') or ''
    phase = continuation_phase(observed)
    if phase == 'protected' or observed.get('account_conflict') or observed.get('account_paused'):
        return 'account'
    if observed.get('autonomous_active') is True or page == 'training_menu':
        return 'mature' if observed.get('remaining_seconds') == 0 else 'growing'
    if page == 'home' and 'open_training' in (observed.get('actions') or {}):
        return 'home'
    if page == 'training_status':
        return {'navigation':'growing','harvest':'mature'}.get(phase,'unknown')
    if page == 'scenario':
        return 'empty'
    if page in {'history', 'history_summary', 'history_races', 'finish_ready'}:
        return 'mature'
    if page in {'skills','skill_confirmation','skill_tutorial','skill_success'}:
        return 'skills'
    if page in {'factor_result','factor_confirm','factor_reroll_confirm',
                'designation_offer','designation_pass','designation_choices'}:
        return 'factors'
    if phase == 'harvest' or page.startswith('skill_evolution'):
        return 'settlement'
    if page in {'new_scenario','exam_mode','exam_list','exam_detail','trainee','inheritance',
                'inherit_confirm','final_confirm','final_autonomous','autonomous_tutorial',
                'auto_support_confirm'} or page.startswith(('support_', 'plan_')):
        return 'preparation'
    return 'unknown'


def _observe_current(endpoint, adb_path, directory, stop=None, *, require_home=False):
    from core.autonomous_training.live import AutonomousDevice
    from core.passive_popup_runtime import without_passive_popup
    import re
    device=AutonomousDevice(endpoint,adb_path,Path(directory)/'preparation-review'/str(time.time_ns()))
    try:
        device.connect()
        capture=without_passive_popup(device.capture)
        previous=None
        for attempt in range(4):
            if stop is not None and stop.is_set():
                return None
            if attempt:
                if stop is None:
                    time.sleep(.35)
                elif stop.wait(.35):
                    return None
            observed=capture()
            if observed.get('endpoint')!=endpoint:
                return None
            scene=_scene_of(observed)
            if require_home and scene not in ('home','unknown'):
                return None
            if scene=='account':
                return dict(scene=scene)
            digest=observed.get('frame_sha256')
            valid = isinstance(digest,str) and re.fullmatch('[0-9a-f]{64}',digest)
            if scene!='unknown' and valid and (not require_home or previous=='home'):
                return dict(page=observed['page'],scene=scene,frame_sha256=digest,
                            remaining_seconds=observed.get('remaining_seconds'),observed_at=time.time())
            previous=scene if valid else None
        return None
    finally:
        device.close()


def _read_preparation_home(endpoint, adb_path, directory, stop=None):
    # The home page alone cannot prove there is no autonomous career.
    return _observe_current(endpoint,adb_path,directory,stop,require_home=True)


def _inspect_current(value):
    from core.device_occupancy import hold, DeviceBusy
    from desktop.umaa_public_context import bind, endpoint, lock_root
    if set(value)!={'action','connection'}:
        raise ValueError('seed_inspect_request_invalid')
    bind(value['connection'])
    selected=endpoint()
    try:
        with hold(lock_root(),selected,'umaa_seed_cycle'):
            result=_observe_current(selected,value['connection']['adb_path'],ROOT/'runs/seed-review') or {}
            scene=result.get('scene','unknown')
    except DeviceBusy:
        scene='busy'
    except (OSError,ValueError,RuntimeError):
        scene='unknown'
    messages={
        'home':'游戏主页。仅凭主页无法判断是否空仓。开种会先检查已有育成，已手动处理旧批次时可归档。',
        'empty':'已到剧本选择页。可继续开种准备。若已手动收完，请先返回游戏主页再归档旧记录。',
        'growing':'已有自主育成进行中。继续原任务会按原设置等待或保留已有育成，不会重复开种。',
        'mature':'已有育成可以收菜。可继续原任务，或单独选择「收菜」。',
        'skills':'已到技能页。请继续原任务接手学技，手动学完后可回到养成结束确认页。',
        'factors':'已到因子页。请继续原任务接手结算，已提交的重抽不会重复执行。',
        'settlement':'正在结算。请继续原任务，从当前画面收尾。',
        'preparation':'正在开种准备。可继续原任务，或回主页后放弃未消耗的准备。',
        'account':'请先在游戏中恢复原账号，确认当前育成状态。',
        'busy':'设备正在执行任务，请等待当前任务结束。',
        'unknown':'没有认出当前画面。请等动画结束后重新检测，原记录已保留。'}
    return dict(ok=True, results=[dict(scene=scene,message=messages[scene])])


def _account_interrupted(prior):
    # last-action.json stores the outcome directly, adapter results nest it.
    outcome = prior.get('action_outcome') or prior
    observed = prior.get('last_observation') or {}
    return (prior.get('reason') == 'account_connection_conflict'
            or prior.get('account_conflict') or prior.get('account_paused')
            or isinstance(observed, dict) and observed.get('page') in ('auth_blocked', 'connection_conflict')
            or isinstance(outcome, dict) and (
                outcome.get('decision') in ('pause_account', 'identity_required')
                or outcome.get('observed_page') in ('auth_blocked', 'connection_conflict')))


def _unconfirmed_input(result):
    outcome = result.get('action_outcome')
    return outcome is not None and (not isinstance(outcome, dict)
        or outcome.get('execution_status') not in (None, 'not_executed', 'executed'))


def _review_harvest_conflict(value):
    """Acknowledge a login interruption before harvest input. Never start a task."""
    from core.device_occupancy import hold, DeviceBusy
    from desktop.umaa_public_context import bind, endpoint, lock_root

    def reply(message, reviewed=False):
        return dict(ok=True, results=[dict(reviewed=reviewed, message=message)])

    changed = '记录或设备已变化，未处理。请重新核对原批次。'
    if (set(value) != {'action', 'connection', 'resume_target', 'attempt_id', 'confirmed'}
            or value['confirmed'] is not True):
        raise ValueError('请先确认已经回到原账号，尚未手动收菜。')
    bind(value['connection'])
    selected = endpoint()
    target = _resume_target(value['resume_target'])
    if selected != target['endpoint']:
        return reply(changed)
    phase = 'load_batch'
    try:
        with hold(lock_root(), selected, 'umaa_seed_cycle'):
            directory, state = _public_latest_state(selected)
            if (not directory or directory.name != target['batch_id'] or state.get('endpoint') != selected
                    or state.get('status') != 'paused'):
                return reply(changed)
            current = state['current']
            attempt = current.get('attempt')
            if current.get('phase') != 'harvest' or not attempt:
                return reply('当前批次没有中断的收菜任务。')
            source = Path(attempt['output']).resolve()
            if (source.name != 'harvest' or source.parent.parent != directory / 'tasks'
                    or not source.parent.name.isdigit() or source.parent.name != value['attempt_id']):
                return reply(changed)
            phase = 'check_harvest_receipt'
            prior = json.loads((source / 'adapter_result.json').read_bytes())
            if not _account_interrupted(prior):
                return reply('本次收菜没有记录账号冲突，请按原提示处理。')
            if (prior.get('ok') is not False or prior.get('current_account_only') is not True
                    or Path(prior.get('output_dir') or source).resolve() != source
                    or (prior.get('last_observation') or {}).get('endpoint', selected) != selected
                    or attempt.get('resume_harvest_from') or prior.get('harvest_resume_from')
                    or prior.get('harvest_output_dir') or current.get('factor_tp_accounted')
                    or current.get('factor_jewel_accounted')
                    or not _scenario_child_readonly(source, prior, reviewed_conflict=True)):
                return reply('本次收菜已有操作或存在未确认的消耗，已保留原记录。请先核对游戏进度及消耗。')
            phase = 'verify_home'
            proof = _read_preparation_home(selected, value['connection']['adb_path'], directory)
            if proof is None:
                return reply('未确认游戏主页。请手动恢复原账号并回到主页后重试。')
            phase = 'recheck_owner'
            if _public_latest_state(selected) != (directory, state):
                return reply(changed)
            state.setdefault('reviewed_harvest_entries', []).append(dict(
                number=current['number'], attempt_output=str(source), observed=proof, reviewed_at=time.time()))
            current.pop('attempt')
            state['reason'] = 'seed_harvest_conflict_reviewed'
            phase = 'save_review'
            _save(directory / 'state.json', state)
            return reply('已归档收菜入口的账号中断，原批仍暂停。可点「继续原任务」，或另选日活。未执行游戏操作。', True)
    except DeviceBusy:
        return reply('设备仍有任务运行，请等任务结束后再核实。')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        _logger.debug('seed_harvest_conflict_review failed phase=%s error=%s errno=%s',
                      phase, type(exc).__name__, getattr(exc, 'errno', None))
        return reply('无法核对原批次或画面，未处理原记录。请检查设备连接与任务记录。')


def _archive_handled(value):
    """Detach a manually resolved batch. Keep its journal and all uncertain receipts intact."""
    from core.device_occupancy import hold, DeviceBusy
    from desktop.umaa_public_context import bind, endpoint, lock_root
    import hashlib
    import re

    def reply(ok, message):
        return dict(ok=True, results=[dict(archived=ok, message=message)])

    if (set(value) != {'action', 'connection', 'batch_id', 'state_sha256', 'confirmed'}
            or value['confirmed'] is not True
            or not isinstance(value['batch_id'], str) or not re.fullmatch('[0-9]+', value['batch_id'])
            or not isinstance(value['state_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['state_sha256'])):
        raise ValueError('seed_archive_request_invalid')
    bind(value['connection'])
    selected = endpoint()
    changed = '上次开种记录已变化，未归档。请刷新后核对。'
    try:
        with hold(lock_root(), selected, 'umaa_seed_cycle'):
            directory, state = _public_latest_state(selected)
            if (directory is None or directory.name != value['batch_id'] or not isinstance(state,dict)
                    or state.get('version') != 1 or state.get('endpoint') != selected
                    or state.get('status') not in ('paused','running')):
                return reply(False, changed)
            latest = directory.parent / 'latest.json'
            journal = directory / 'state.json'
            if (directory.is_symlink() or latest.is_symlink() or journal.is_symlink()
                    or hashlib.sha256(journal.read_bytes()).hexdigest()!=value['state_sha256']):
                return reply(False, changed)
            if _read_preparation_home(selected, value['connection']['adb_path'], directory) is None:
                return reply(False, '未确认游戏主页。请先处理完旧育成并回到主页，原记录已保留。')
            if (_public_latest_state(selected) != (directory,state)
                    or hashlib.sha256(journal.read_bytes()).hexdigest()!=value['state_sha256']):
                return reply(False, changed)
            # A single same-volume rename leaves the old state, costs and action
            # receipts byte-identical. Only an explicit new start creates a batch.
            archived = directory / ('manual-archive-' + str(time.time_ns()) + '.json')
            if archived.exists():
                return reply(False, changed)
            latest.rename(archived)
            return reply(True, '上次开种已归档，记录和已用资源保留。可重新勾选任务并开始。')
    except DeviceBusy:
        return reply(False, '当前设备仍在使用，停止任务后再归档。')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return reply(False, '无法核对原批次或游戏主页，原记录未归档。')


def _public_abandon_setup(value):
    """Explicitly archive only a proven unsubmitted preparation; do not start."""
    from core.device_occupancy import hold, DeviceBusy
    from desktop.umaa_public_context import bind, endpoint, lock_root
    from types import SimpleNamespace, MethodType
    if set(value) not in ({'action', 'connection'}, {'action', 'connection', 'batch_id'}):
        raise ValueError('seed_abandon_request_invalid')
    bind(value['connection'])
    selected = endpoint()
    try:
        with hold(lock_root(), selected, 'umaa_seed_cycle'):
            directory, state = _public_latest_state(selected)
            if directory is None or not isinstance(state, dict):
                return _abandon_reply('seed_abandon_previous_not_preparation')
            if 'batch_id' in value and value['batch_id'] != directory.name:
                return _abandon_reply('seed_abandon_owner_changed')
            current = state.get('current') or {}
            if (state.get('endpoint') == selected and state.get('status') == 'ended'
                    and state.get('reason') == 'operator_abandon_preparation'
                    and current.get('attempt') is None and state.get('abandoned_preparations')):
                return _abandon_reply('seed_previous_setup_abandoned')
            if (state.get('status') not in {'paused', 'running'} or current.get('phase') != 'plant'
                    or not isinstance(current.get('attempt'), dict)):
                return _abandon_reply('seed_abandon_previous_not_preparation')
            if any(current.get(key) for key in ('plant_cost_accounted', 'factor_tp_accounted', 'factor_jewel_accounted')):
                return _abandon_reply('seed_abandon_previous_unverified')
            engine = SimpleNamespace(endpoint=selected)
            engine._verified = MethodType(SeedCycle._verified, engine)
            try:
                if _public_fresh_start_guard(engine, state, directory) != 'verified_navigation':
                    return _abandon_reply('seed_abandon_previous_unverified')
            except RuntimeError:
                return _abandon_reply('seed_abandon_previous_unverified')
            source = Path(current['attempt']['output']).resolve()
            prior = json.loads((source / 'adapter_result.json').read_text(encoding='utf8'))
            # Only non-submitting preparation actions qualify. In particular,
            # a race-plan save/overwrite or other committed change does not
            # become a zero-change preparation just because it did not cost TP.
            from desktop.umaa_plant_setup_resume import setup_action_kind
            if any(setup_action_kind(row.get('action_id')) not in ('navigation','selection')
                   for row in prior['records']):
                return _abandon_reply('seed_abandon_previous_unverified')
            proof = _read_preparation_home(selected, value['connection']['adb_path'], directory)
            if proof is None:
                return _abandon_reply('seed_abandon_observation_unverified')
            latest_directory, latest_state = _public_latest_state(selected)
            if latest_directory != directory or latest_state != state:
                return _abandon_reply('seed_abandon_owner_changed')
            # Preserve the original attempt entry and journal paths. Only a
            # proven preparation is archived; unknown receipts are untouched.
            archives = state.setdefault('abandoned_preparations', [])
            if not isinstance(archives, list):
                return _abandon_reply('seed_abandon_previous_unverified')
            archives.append(dict(number=current['number'], phase='plant', attempt_output=str(source),
                                 previous_reason=state.get('reason'), abandoned_at=time.time(),
                                 observed=proof, reason='operator_abandon_preparation'))
            current.pop('attempt')
            state.update(status='ended', reason='operator_abandon_preparation')
            _save(directory / 'state.json', state)
            return _abandon_reply('seed_previous_setup_abandoned')
    except DeviceBusy:
        return _abandon_reply('device_busy')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return _abandon_reply('seed_abandon_read_failed')

class SeedCycle:

    def __init__(self, root, *, endpoint, adb_path, skill_database, executor=None, identity=None, clock=time.time, sleeper=None):
        from desktop.mfa_backend import execute_current
        self.root, self.endpoint, self.adb_path = (Path(root), endpoint, adb_path)
        self.skill_database = skill_database
        self.executor = executor or execute_current
        self.clock, self.sleeper = (clock, sleeper)

    def run(self, options, emit, stop, *, execute=False):
        options = validate(options)
        if not execute:
            return dict(ok=True, dry_run=True, game_task_complete=False, device_actions=0, kind='seed_cycle', options=options)
        from core.device_occupancy import hold, DeviceBusy
        from desktop.umaa_public_context import lock_root, normalize_endpoint
        if normalize_endpoint(self.endpoint) != self.endpoint:
            raise ValueError('seed_selected_endpoint_not_canonical')
        try:
            with hold(lock_root(), self.endpoint, 'umaa_seed_cycle'):
                return self._run(options, emit, stop)
        except DeviceBusy:
            return dict(ok=False, kind='seed_cycle', game_task_complete=False, reason='device_busy')

    def _run(self, options, emit, stop):
        scope = (self.root / self.endpoint.rpartition(':')[2]).resolve()
        latest = scope / 'latest.json'
        config = deepcopy(options)
        resume = config['cycle'].pop('resume')
        if resume:
            # run() holds the device lease here. Only the originally selected
            # owner may continue, even when another batch has identical settings.
            try:
                target = _resume_target(config.pop('resume_target', None))
                if target['endpoint'] != self.endpoint:
                    raise RuntimeError('seed_endpoint_changed')
                directory, state = _latest_state(scope, expected_batch=target['batch_id'])
                if (not isinstance(state, dict) or state.get('endpoint') != self.endpoint
                        or state.get('status') not in ('paused', 'running', 'completed', 'ended')
                        or not isinstance(state.get('config'), dict)
                        or not isinstance(state['config'].get('cycle'), dict)):
                    raise RuntimeError('seed_resume_target_changed')
            except (OSError, RuntimeError, ValueError):
                return dict(ok=False, kind='seed_cycle', stop_queue=True, game_task_complete=False,
                            reason='seed_resume_target_changed', reason_text=REASONS['seed_resume_target_changed'],
                            device_actions=0, device_action_count_complete=True)
            old = deepcopy(state['config'])
            old['cycle'].setdefault('integrated', False)
            # A saved run predating single-round collection only authorized planting.
            old['cycle'].setdefault('harvest_after_single', False)
            compatible = deepcopy(old)
            compatible['cycle']['integrated'] = config['cycle']['integrated']
            compatible['cycle']['adopt_existing'] = config['cycle']['adopt_existing']
            if compatible == config:
                state['config'] = config
            elif state['config'] != config:
                raise ValueError('本次连续任务的设置已固定；继续时请沿用原设置')
            if state['status'] in {'completed', 'ended'}:
                return self._summary(state, directory)
        else:
            # The owner can change between the desktop's preflight and this
            # worker acquiring its lease. This branch sends no game inputs.
            def blocked(code):
                message = REASONS.get(code,'上次开种记录待核对，请到「开种 → 上次育成」处理。')
                return dict(ok=False, kind='seed_cycle', game_task_complete=False,
                            reason=code, reason_text=message, failure_stage='seed_admission',
                            queue_continue=True, pending=False, device_actions=0,
                            device_action_count_complete=True)

            try:
                directory, state = _latest_state(scope)
                if directory is not None:
                    if not isinstance(state, dict) or state.get('endpoint') != self.endpoint:
                        return blocked('seed_new_start_previous_owner_unverified')
                    if _public_fresh_start_guard(self, state, directory) == 'verified_navigation':
                        if _read_preparation_home(self.endpoint, self.adb_path, directory, stop) is None:
                            if stop.is_set():
                                raise RuntimeError('operator_stop')
                            return blocked('seed_previous_navigation_home_required')
                        if _latest_state(scope) != (directory, state):
                            return blocked('seed_new_start_previous_owner_unverified')
            except RuntimeError as error:
                if str(error) not in {'seed_new_start_previous_transaction_unverified',
                                      'seed_new_start_previous_owner_unverified',
                                      'seed_new_start_previous_journal_unverified','seed_journal_scope_invalid'}:
                    raise
                return blocked(str(error))
            except (OSError,ValueError,TypeError,KeyError):
                return blocked('seed_new_start_previous_journal_unverified')
            if not config['cycle']['integrated'] and config['cycle']['total_tp_budget'] == 0 and (not config['cycle']['adopt_existing']):
                raise ValueError('本次TP总上限为0，尚未授权开种；请设置TP总上限并保存')
            directory = scope / str(time.time_ns())
            state = dict(version=1, endpoint=self.endpoint, config=config, status='running', completed_cycles=0, tp_spent=0, jewel_spent=0, history=[], current=dict(number=1, phase='plant'))
            _save(directory / 'state.json', state)
            _save(latest, dict(directory=str(directory)))
        cycle = state['config']['cycle']

        def save():
            _save(directory / 'state.json', state)

        def progress(message):
            emit(dict(type='progress', phase='seed_cycle', message=f"种马 {state['current']['number']}/{cycle['max_cycles']}：{message}"))
        try:
            # A manual continuation may recheck an expired wait once. A job
            # still running at the deadline must stop as before.
            recheck_expired = (resume and state['current']['phase'] == 'wait'
                               and self.clock() > state['current']['wait_deadline'])
            state['status'] = 'running'
            save()
            while state['completed_cycles'] < cycle['max_cycles']:
                if stop.is_set():
                    raise RuntimeError('operator_stop')
                current = state['current']
                task = 'plant' if current['phase'] == 'plant' else 'harvest'
                if current['phase'] == 'wait':
                    due = current.get('due_at', 0)
                    while self.clock() < due:
                        delay = min(5, due - self.clock())
                        if self.sleeper:
                            self.sleeper(delay)
                        elif stop.wait(delay):
                            raise RuntimeError('operator_stop')
                        if stop.is_set():
                            raise RuntimeError('operator_stop')
                    if self.clock() > current['wait_deadline'] and not recheck_expired:
                        raise RuntimeError('seed_training_wait_timeout')
                from core.task_failure_frame import forget
                forget()  # No frame from the previous phase/round in a new failure.
                attempt = current.get('attempt')
                if attempt:
                    source = Path(attempt['output']).resolve()
                    if not source.is_relative_to(directory.resolve()) or source.name != task or source.parent.parent.name != 'tasks':
                        raise RuntimeError('seed_attempt_scope_invalid')
                    result_path = source / 'adapter_result.json'
                    prior = json.loads(result_path.read_text(encoding='utf8')) if result_path.exists() else None
                    if prior and self._verified(task, prior):
                        result = prior
                    else:
                        result = self._attempt(state, directory, task, attempt['options'], source, prior, emit, stop)
                else:
                    child = deepcopy(state['config'][task])
                    if task == 'harvest':
                        preset = child['preset']
                        if not cycle['integrated']:
                            preset['tp_budget'] = min(preset['tp_budget'], cycle['total_tp_budget'] - state['tp_spent'])
                            preset['jewel_budget'] = min(preset['jewel_budget'], cycle['total_jewel_budget'] - state['jewel_spent'])
                    source = directory / 'tasks' / str(time.time_ns()) / task
                    if task == 'harvest':
                        current['phase'] = 'harvest'
                    current['attempt'] = dict(output=str(source), options=child)
                    save()
                    progress('开种' if task == 'plant' else '检查成熟育成／收菜与因子')
                    result = self._attempt(state, directory, task, child, source, None, emit, stop)
                source = Path(result.get('output_dir', source))
                self._account_cost(state, task, source, result)
                collected_during_plant = task == 'plant' and result.get('submitted_training_collected') is True
                if collected_during_plant:
                    self._account_cost(state, 'harvest', source, result)
                save()
                if stop.is_set():
                    raise RuntimeError('operator_stop')
                if _account_interrupted(result):
                    if result.get('reason') == 'account_connection_conflict':
                        raise RuntimeError('account_connection_conflict')
                    raise RuntimeError('seed_account_requires_user')
                if _unconfirmed_input(result):
                    raise RuntimeError('seed_input_unconfirmed')
                if task == 'plant' and cycle['adopt_existing'] and current['number'] == 1 and (not collected_during_plant):
                    observed = result.get('last_observation') or {}
                    if (result.get('ok') is False and observed.get('page') in {
                            'history_summary', 'skill_learn', 'training_complete', 'factor_result'}
                            and result.get('device_actions') == 0 and not result.get('records')):
                        if observed.get('endpoint') != self.endpoint:
                            raise RuntimeError('seed_child_endpoint_unverified')
                        if result.get('device_action_count_complete') is False or not _scenario_child_readonly(source, result):
                            raise RuntimeError('seed_input_unconfirmed')
                        current['adopted_existing'] = True
                        current.update(phase='harvest')
                        current.pop('attempt', None)
                        save()
                        progress('检测到已有育成已进入结算页，直接转入收菜与因子阶段')
                        continue
                if result.get('ordinary_career_preserved'):
                    from core.autonomous_training.runner import ordinary_skip_verified
                    if ordinary_skip_verified(result, self.endpoint):
                        state.update(status='ended', reason='ordinary_career_in_progress', target_met=False)
                        save()
                        progress(REASONS[state['reason']])
                        return self._summary(state, directory)
                if task == 'plant' and self._verified(task, result) and (not collected_during_plant):
                    adopting = result.get('skipped') is True and cycle['adopt_existing'] and current['number'] == 1
                    if cycle['integrated'] and cycle['max_cycles'] == 1 and not adopting:
                        # This opt-in covers only a new, verified start. Waiting on an
                        # existing training is still controlled by adopt_existing.
                        if (not cycle.get('harvest_after_single') or result.get('skipped')
                                or result.get('reason') != 'started_home_verified'):
                            state.update(status='completed', reason='single_plant_complete', target_met=False)
                            save()
                            return self._summary(state, directory)
                    if result.get('skipped') and not adopting:
                        raise RuntimeError('已有育成已保留；请先收菜或在开种设置勾选等待已有自主育成完成后收菜并继续')
                    if adopting:
                        current['adopted_existing'] = True
                    current.update(phase='wait', due_at=self.clock(), wait_deadline=self.clock() + WAIT_LIMIT)
                    current.pop('attempt')
                    save()
                    continue
                if collected_during_plant:
                    task = 'harvest'
                if task == 'harvest' and result.get('ok') and result.get('skipped'):
                    if result.get('skip_reason') != 'still_running':
                        # No crop is not a successful harvest. A confirmed empty
                        # scenario followed by Home closes this old batch only.
                        last = result.get('last_observation') or {}
                        if (resume and result.get('skip_reason') == 'no_completed_training_at_entry'
                                and result.get('reason') == 'harvest_empty_home_verified'
                                and last.get('page') == 'home' and last.get('endpoint') == self.endpoint
                                and not _public_start_unresolved(result)
                                and not _public_start_consuming_evidence(result)):
                            current['empty_harvest_output'] = str(source)
                            current.pop('attempt',None)
                            state.update(status='ended', reason='seed_already_collected', target_met=False)
                            save()
                            progress(REASONS[state['reason']])
                            return self._summary(state,directory)
                        raise RuntimeError('seed_crop_missing_not_a_completed_cycle')
                    seconds = result.get('remaining_seconds')
                    if type(seconds) is not int or seconds <= 0:
                        raise RuntimeError('seed_training_time_unverified')
                    if recheck_expired or 'wait_deadline' not in current:
                        current['wait_deadline'] = self.clock() + WAIT_LIMIT
                    recheck_expired = False
                    current.update(phase='wait', due_at=self.clock() + min(seconds, 300))
                    current.pop('attempt')
                    save()
                    progress(f'育成仍在进行，约 {max(1, seconds // 60)} 分钟；到期再核实')
                    continue
                if not self._verified(task, result):
                    raise RuntimeError(result.get('reason') or 'seed_child_not_verified')
                factors = result.get('factor_selection') or {}
                retained = factors.get('retained') or {}
                if factors.get('done') is not True or factors.get('pending') or factors.get('await_selection') or factors.get('needs_comparison') or (not retained.get('rows')) or (not retained.get('frame_sha256')):
                    if not _can_count_unrecognized_factors(state['config'], result, factors):
                        raise RuntimeError('seed_factor_result_incomplete')
                    hit = False
                    state['history'].append(dict(number=current['number'], harvest_source=str(source), target_met=False, factors={}, factor_data_unavailable=True, factor_data_reason='factor_list_not_fully_recognized'))
                else:
                    hit = bool(cycle_match_keys(retained['rows'], state['config']))
                    state['history'].append(dict(number=current['number'], harvest_source=str(source), target_met=hit, factors=deepcopy(retained)))
                state['completed_cycles'] += 1
                recheck_expired = False
                current.pop('attempt')
                finished = hit or state['completed_cycles'] == cycle['max_cycles']
                if finished:
                    state.update(status='completed', reason='target_factors_met' if hit else 'max_cycles_reached', target_met=hit)
                else:
                    state['current'] = dict(number=state['completed_cycles'] + 1, phase='plant')
                save()
                # The durable history only retains the winner. Pass the full child
                # selection now, once per completed round, including recovered ones.
                number = state['completed_cycles']
                handled = notify_harvest_factors(result, state['config']['harvest'].get('preset'),
                    dedupe_key=f"seed:{directory.name}:cycle:{number}:factors", index=number,
                    total=cycle['max_cycles'])
                if finished:
                    if hit and not handled:
                        self._notify_factor_hit(state, directory)
                    progress('目标因子全部达标，停止开种' if hit else '已达到最大轮数，停止开种')
                    return self._summary(state, directory)
            raise RuntimeError('seed_progress_invalid')
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
            state.update(status='paused', reason=str(error))
            if str(error) == 'seed_total_tp_budget_exhausted' and state['current']['phase'] == 'plant':
                from desktop.umaa_plant_setup_resume import proven
                attempt = state['current'].get('attempt')
                if attempt and proven(attempt['output'], self.endpoint):
                    state['status'] = 'ended'
            save()
            progress('已停止，进度和原回执保留：' + REASONS.get(str(error), str(error)))
            return self._summary(state, directory)

    def _verified(self, task, result):
        if result.get('ok') is not True or result.get('dry_run') or result.get('pending'):
            return False
        page = result.get('last_observation', {})
        if page.get('page') != 'home' or page.get('endpoint') != self.endpoint:
            return False
        if task == 'plant':
            return result.get('reason') in {'started_home_verified', 'existing_training_preserved'}
        regular = result.get('reason') in {'harvest_home_verified', 'harvest_and_formation_home_verified'}
        plant_collected = result.get('submitted_training_collected') is True and result.get('reason') == 'started_home_verified' and any((r.get('action_id') == 'close_completed_training' and r.get('performed') is True and (r.get('endpoint') == self.endpoint) for r in result.get('records', [])))
        return not result.get('skipped') and (regular or plant_collected)

    def _resume_operation_verifier(self, state, directory, task, source, prior, stop):
        """Selected-device operation evidence, never a Trainer-ID assertion."""
        directory, source = (Path(directory).resolve(), Path(source).resolve())
        endpoint = self.endpoint
        snapshot = deepcopy(state['current'].get('attempt'))
        prior = deepcopy(prior)
        context = json.loads((source / 'context.json').read_text(encoding='utf8'))

        def verify():
            try:
                if stop.is_set() or self.endpoint != endpoint or (not isinstance(snapshot, dict)) or (Path(snapshot.get('output', '')).resolve() != source) or (source.name != task) or (not source.parent.name.isdigit()) or (source.parent.parent != directory / 'tasks') or (json.loads((source / 'adapter_result.json').read_text(encoding='utf8')) != prior) or (json.loads((source / 'context.json').read_text(encoding='utf8')) != context):
                    return False
                if task == 'plant':
                    from desktop.mfa_plant_resume import submission_source
                    actual = submission_source(prior, directory, endpoint)
                    if actual is None or actual.resolve().parent.parent.parent != directory / 'tasks':
                        return False
                    from core.autonomous_training.runner import load_submission
                    operation = load_submission(actual, endpoint)
                    return context.get('request_id') in (None, operation['request_id']) and (not context.get('prior_submission') or Path(context['prior_submission']).resolve() == actual.resolve())
                from desktop.mfa_harvest_restart import completion_receipt, completion_submission_receipt
                owner = Path(prior.get('harvest_output_dir') or source).resolve()
                if owner.name != 'harvest' or not owner.parent.name.isdigit() or owner.parent.parent != directory / 'tasks':
                    return False
                try:
                    completion_receipt(prior, owner, endpoint)
                except RuntimeError:
                    completion_submission_receipt(prior, owner, endpoint)
                return True
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                return False
        return verify

    def _attempt(self, state, directory, task, options, source, prior, emit, stop, refill_depth=0):
        kwargs = {}
        setup_origin = None
        attempt = state['current']['attempt']
        if task == 'plant' and attempt.get('seed_resume_setup_from') and _scenario_child_readonly(source, prior):
            # Recover a crash or interruption before the read-only child
            # acquired any input. The original owner remains authoritative.
            from desktop.umaa_plant_setup_resume import uncertain_setup_proven
            original = Path(attempt['seed_resume_setup_from']).resolve()
            if (original.name != 'plant' or not original.parent.name.isdigit()
                    or original.parent.parent != Path(directory).resolve() / 'tasks'
                    or original == source.resolve() or not uncertain_setup_proven(original, self.endpoint)):
                raise RuntimeError('seed_attempt_scope_invalid')
            prior = json.loads((original / 'adapter_result.json').read_text(encoding='utf8'))
            source = original
            attempt.update(output=str(original))
            attempt.pop('seed_resume_setup_from')
            _save(directory / 'state.json', state)
        if prior and prior.get('tp_refill', {}).get('pending'):
            raise RuntimeError('tp_refill_result_unverified')
        if source.exists():
            receipts = list(source.rglob('*-receipt.json'))
            boundary_path = source / 'recovery/last-action.json'
            if boundary_path.exists():
                boundary = json.loads(boundary_path.read_bytes())
                if not isinstance(boundary, dict):
                    raise RuntimeError('seed_input_unconfirmed')
                if _account_interrupted(boundary):
                    raise RuntimeError('seed_account_requires_user')
            if prior is None and (receipts or not _scenario_child_readonly(source, None)):
                raise RuntimeError('seed_input_without_result_requires_review')
            if prior:
                if _account_interrupted(prior):
                    raise RuntimeError('seed_account_requires_user')
                if _unconfirmed_input(prior):
                    from desktop.umaa_plant_setup_resume import uncertain_setup_proven
                    if (task != 'plant' or not isinstance(prior.get('action_outcome'), dict)
                            or prior['action_outcome'].get('execution_status') != 'uncertain'
                            or not uncertain_setup_proven(source, self.endpoint)):
                        raise RuntimeError('seed_input_unconfirmed')
                    setup_origin = source
                context_path = source / 'context.json'
                if not context_path.exists():
                    raise RuntimeError('seed_task_context_missing')
                context = json.loads(context_path.read_text(encoding='utf8'))
                if task == 'harvest':
                    attempt['resume_harvest_from'] = str(source)
                    kwargs['resume_harvest_from'] = source
                    kwargs['verify_resume_owner'] = self._resume_operation_verifier(state, directory, task, source, prior, stop)
                elif context.get('start_submitted'):
                    harvest = deepcopy(state['config']['harvest'])
                    if not state['config']['cycle']['integrated']:
                        harvest['preset']['tp_budget'] = min(harvest['preset']['tp_budget'], state['config']['cycle']['total_tp_budget'] - state['tp_spent'])
                        harvest['preset']['jewel_budget'] = min(harvest['preset']['jewel_budget'], state['config']['cycle']['total_jewel_budget'] - state['jewel_spent'])
                    submitted = Path(prior.get('prior_submission') or source / 'backend_result.json').resolve()
                    if submitted.name != 'backend_result.json' or not submitted.is_file() or submitted.parent.name != 'plant' or (not submitted.parent.parent.name.isdigit()) or (submitted.parent.parent.parent != Path(directory).resolve() / 'tasks'):
                        raise RuntimeError('seed_submitted_plant_source_unverified')
                    kwargs.update(resume_plant_from=submitted, recovery_harvest_options=harvest, verify_resume_owner=self._resume_operation_verifier(state, directory, task, source, prior, stop))
                elif receipts:
                    from desktop.umaa_plant_setup_resume import proven
                    if setup_origin is None and not proven(source, self.endpoint):
                        raise RuntimeError('seed_plant_preparation_requires_review')
                    kwargs['resume_plant_setup_from'] = source
                elif prior.get('device_action_count_complete') is False or not _scenario_child_readonly(source, prior):
                    # No submission or navigation receipt to reconcile. A pending
                    # operation cannot become permission for a second start.
                    raise RuntimeError('seed_input_unconfirmed')
                fresh = directory / 'tasks' / str(time.time_ns()) / task
                state['current']['attempt'].update(output=str(fresh), options=options)
                if setup_origin is not None:
                    state['current']['attempt']['seed_resume_setup_from'] = str(setup_origin)
                else:
                    state['current']['attempt'].pop('seed_resume_setup_from', None)
                _save(directory / 'state.json', state)
                source = fresh
        source.mkdir(parents=True, exist_ok=True)
        cycle = state['config']['cycle']
        from core.passive_popup_runtime import PassivePopupSession
        from core.screenshot_retention import ScreenshotSession
        with ScreenshotSession() as screenshots:
            try:
                with seed_policy(cycle['targets'], None if cycle['integrated'] else cycle['total_tp_budget'] - state['tp_spent']), PassivePopupSession(self.endpoint, stop) as popups:
                    result = self.executor(task, options, endpoint=self.endpoint, adb_path=self.adb_path, output=source, skill_database=self.skill_database, emit=emit, stop=stop, auto_restart_game=False, **kwargs)
                    popups.annotate(result)
                    if popups.failure:
                        result.update(ok=False, reason=popups.failure)
            except Exception as error:
                result = dict(ok=False, reason=str(error), device_action_count_complete=False)
            context_path = source / 'context.json'
            if (task == 'harvest' or result.get('submitted_training_collected')) and 'factor_selection' not in result and context_path.exists():
                context = json.loads(context_path.read_text(encoding='utf8'))
                if (context.get('factor_goal') or []) == cycle['targets'] and context.get('factor_selection'):
                    result['factor_selection'] = deepcopy(context['factor_selection'])
            result.update(current_account_only=True, output_dir=str(source))
            if result.get('ok') is True and result.get('last_observation', {}).get('endpoint') != self.endpoint:
                result.update(ok=False, reason='seed_child_endpoint_unverified')
            _save(source / 'backend_result.json', result)
            _save(source / 'adapter_result.json', result)
            try:
                screenshots.finish(result, complete=not stop.is_set() and self._verified(task, result))
            except Exception as diagnostic_error:
                _logger.debug("Screenshot retention could not finalize the attempt (%s)", type(diagnostic_error).__name__)
        if setup_origin is not None and _scenario_child_readonly(source, result):
            # Keep the unverified child output for diagnosis, but do not turn
            # an unsuccessful observation into authority for a new setup.
            state['current']['attempt'].update(output=str(setup_origin), options=options)
            state['current']['attempt'].pop('seed_resume_setup_from', None)
            _save(directory / 'state.json', state)
        if task == 'plant' and cycle['integrated'] and (result.get('ok') is not True) and (not stop.is_set()):
            from desktop.umaa_plant_setup_resume import proven
            observed = result.get('last_observation', {})
            available = observed.get('tp_before')
            if available is None and observed.get('page') == 'final_autonomous' and observed.get('screenshot_path'):
                import cv2
                from core.autonomous_training.tp_refill import hud_plus
                frame = cv2.imread(observed['screenshot_path'])
                if frame is not None and frame.shape[1::-1] in {(720, 1280), (1440, 2560)}:
                    hud = hud_plus(cv2.resize(frame, (720, 1280)))
                    if hud:
                        available = hud['tp']
            shortage = type(available) is int and type(observed.get('tp_cost')) is int and (available < observed['tp_cost'])
            if shortage and refill_depth == 0 and proven(source, self.endpoint):
                from core.autonomous_training.live import AutonomousDevice
                from core.autonomous_training.tp_refill import TpRefill
                refill_dir = Path(prior.get('tp_refill_output')) if prior and prior.get('tp_refill_output') else source / 'tp-refill'
                if not refill_dir.resolve().is_relative_to(directory.resolve()):
                    raise RuntimeError('tp_refill_source_outside_cycle')
                device = AutonomousDevice(self.endpoint, self.adb_path, refill_dir)
                device.connect()
                refill = TpRefill(device, refill_dir).run(observed['tp_cost'], emit, stop)
                result.update(tp_refill=refill, tp_refill_output=str(refill_dir))
                _save(source / 'adapter_result.json', result)
                if not refill['ok']:
                    result.update(ok=False, reason=refill.get('reason', 'tp_refill_not_verified'))
                    _save(source / 'adapter_result.json', result)
                    return result
                restored = state.setdefault('tp_refills', [])
                if not any((row['source'] == str(refill_dir) for row in restored)):
                    restored.append(dict(source=str(refill_dir), tp_items=refill['tp_items'], carrots=refill['carrots']))
                    state['jewel_spent'] += refill['carrots']
                    state['tp_items_used'] = state.get('tp_items_used', 0) + refill['tp_items']
                    _save(directory / 'state.json', state)
                return self._attempt(state, directory, task, options, source, result, emit, stop, refill_depth=1)
        return result

    def _account_cost(self, state, task, source, result):
        current = state['current']
        if task == 'plant':
            context_path = Path(result.get('output_dir', source)) / 'context.json'
            context = json.loads(context_path.read_text(encoding='utf8')) if context_path.exists() else {}
            cost = context.get('start_cost', {}).get('cost', 0)
            if context.get('start_submitted') and (not current.get('plant_cost_accounted')):
                if type(cost) is not int or cost <= 0:
                    raise RuntimeError('seed_plant_cost_unverified')
                state['tp_spent'] += cost
                current['plant_cost_accounted'] = True
        else:
            factors = result.get('factor_selection') or {}
            for field, counter in [('tp_spent', 'factor_tp_accounted'), ('jewel_spent', 'factor_jewel_accounted')]:
                spent, old = (factors.get(field, 0), current.get(counter, 0))
                if type(spent) is not int or spent < old:
                    raise RuntimeError('seed_factor_budget_not_monotonic')
                state[field] += spent - old
                current[counter] = spent
        cycle = state['config']['cycle']
        if not cycle['integrated'] and (state['tp_spent'] > cycle['total_tp_budget'] or state['jewel_spent'] > cycle['total_jewel_budget']):
            raise RuntimeError('seed_total_budget_exceeded')

    @staticmethod
    def _notify_factor_hit(state, directory):
        """Best-effort notification after the confirmed result is committed."""
        marker = None
        try:
            if state.get('status') != 'completed' or state.get('target_met') is not True:
                return
            latest = state['history'][-1]
            retained = latest['factors']
            hits = cycle_match_keys(retained.get('rows'), state['config'])
            if latest.get('target_met') is not True or not retained.get('frame_sha256') or not hits:
                return
            notices = state.setdefault('notifications', {})
            if not isinstance(notices, dict) or 'seed_factor_hit' in notices:
                return
            key = f"seed:{Path(directory).name}:cycle:{latest['number']}:target_met"
            marker = dict(dedupe_key=key, status='attempted')
            notices['seed_factor_hit'] = marker
            # Never attempt external I/O unless the business dedupe is durable.
            _save(Path(directory) / 'state.json', state)
            rows = {row['key']: row for row in retained['rows']}
            summary = []
            for identity in hits:
                row = rows[identity]
                name = row.get('name')
                name = name.strip() if isinstance(name, str) and name.strip() else row['key']
                summary.append(f"{name} {row['stars']}★")
            content = (
                f"第{latest['number']}轮已确认目标因子全部达标。\n"
                f"保留目标因子：{'、'.join(summary)}\n"
                f"本次累计消耗：TP {state['tp_spent']}，宝石 {state['jewel_spent']}。"
            )
            from desktop.notifications import send_event
            result = send_event(event_id='seed_factor_hit', title='MaaUma 种马因子命中', content=content, dedupe_key=key)
            status = result.get('status') if isinstance(result, dict) else None
            marker['status'] = status if status in {
                'accepted', 'rejected', 'failed', 'disabled', 'muted',
                'not_configured', 'saved_token_unreadable',
                'token_file_unreadable', 'duplicate',
            } else 'failed'
        except Exception:
            # Notification/storage failures cannot change a completed game task.
            if marker is None:
                return
            marker['status'] = 'failed'
        try:
            _save(Path(directory) / 'state.json', state)
        except Exception as diagnostic_error:
            _logger.debug("Could not save the factor notification status (%s)", type(diagnostic_error).__name__)

    @staticmethod
    def _summary(state, directory):
        complete = state['status'] == 'completed'
        empty = state['status'] == 'ended' and state.get('reason') in ('seed_already_collected', 'ordinary_career_in_progress')
        cycle = state['config']['cycle']
        single_collected = (complete and cycle['integrated'] and cycle['max_cycles'] == 1
                            and state['completed_cycles'] == 1)
        return dict(kind='seed_cycle', ok=complete or empty, skipped=empty, game_task_complete=complete,
                    seed_phase=state['current'].get('phase'), seed_round=state['current'].get('number'),
                    seed_total=cycle['max_cycles'], stop_queue=not empty and state.get('reason') != 'single_plant_complete' and not single_collected,
                    reason=state.get('reason'), reason_text=REASONS.get(state.get('reason'), state.get('reason')), completed_cycles=state['completed_cycles'], target_met=state.get('target_met', False), tp_spent=state['tp_spent'], jewel_spent=state['jewel_spent'], output_dir=str(directory), history=state['history'])

def main():
    try:
        result = editor_request(json.loads(sys.stdin.read()))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        result = dict(ok=False, error=str(error))
        if str(error) in {'seed_new_start_previous_transaction_unverified', 'seed_previous_navigation_home_required'}:
            result['message'] = REASONS[str(error)]
    print(json.dumps(result, ensure_ascii=False))
if __name__ == '__main__':
    main()
