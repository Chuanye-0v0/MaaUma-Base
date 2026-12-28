"""Current-account setup continuation, only before a proven zero-cost start."""
import json
import hashlib
from pathlib import Path

# Only page changes. Selection, toggles, overwrites, start and confirmations
# with side effects must never gain retry permission from an arrival page.
_FORWARD_SETUP = {
    'open_training', 'close_notice', 'continue_scenario', 'change_exam',
    'close_exams', 'confirm_mode', 'continue_trainee', 'continue_inheritance',
    'support_open_friend', 'support_settings', 'support_filter_tab', 'continue_support',
    'open_exam_event_home', 'continue_exam_tutorial', 'continue_exam_unlock',
    'continue_autonomous_tutorial',
}


def _setup_uncertainty(source, endpoint):
    """Bind one interrupted, acknowledged, pre-cost page change.

    The old uncertain receipt remains unchanged. This is a resume-only proof,
    not a permission to abandon the owner or to replay an unknown transaction.
    """
    from core.autonomous_training.live import ACTION_PAGES, authorize_action
    from core.autonomous_training.runner import NEXT_PAGES
    from core.autonomous_training.plant_plan import effective_scenario
    source = Path(source).resolve()
    if source.name != 'plant' or source.parent.parent.name != 'tasks' or not source.parent.name.isdigit():
        return None
    try:
        result = json.loads((source / 'adapter_result.json').read_text(encoding='utf8'))
        context = json.loads((source / 'context.json').read_text(encoding='utf8'))
        outcome = json.loads((source / 'recovery/last-action.json').read_text(encoding='utf8'))
        action = outcome.get('action_id')
        if action not in _FORWARD_SETUP:
            return None
        origin = ACTION_PAGES[action]
        blocked = ('start_submitted', 'start_confirmed', 'request_id', 'start_cost',
                   'pending', 'prior_submission', 'account_conflict', 'account_paused',
                   'tp_refill', 'passive_popup_receipts', 'account_held', 'pending_purchase',
                   'pending_refill', 'purchase_submitted', 'confirmation_submitted',
                   'finish_submitted', 'completion_submitted', 'harvest_skill_attempted',
                   'tp_spent', 'jewel_spent', 'carrots')
        if (result.get('ok') is not False or result.get('current_account_only') is not True
                or result.get('mode') != 'start' or result.get('start_submitted') is not False
                or result.get('start_confirmed') is not False or context.get('mode') != 'start'
                or result.get('last_observation', {}).get('endpoint') != endpoint
                or any(value.get(key) for value in (result, context) for key in blocked)
                or result.get('reason') == 'account_connection_conflict'
                or result.get('action_outcome') != outcome
                or context.get('endpoint', endpoint) != endpoint
                or context.get('plan_switching') or context.get('plan_restart')
                or outcome.get('execution_status') != 'uncertain'
                or type(outcome.get('input_attempts')) is not int or outcome['input_attempts'] != 1
                or type(outcome.get('acknowledged_inputs')) is not int or outcome['acknowledged_inputs'] != 1
                or outcome.get('source_page') != origin
                or outcome.get('observed_page') not in NEXT_PAGES[action] | {'unknown', 'loading', origin}
                or outcome.get('decision') not in {'stop', 'reconcile_original_progress'}):
            return None
        other_result = source / 'backend_result.json'
        if other_result.exists():
            backend = json.loads(other_result.read_text(encoding='utf8'))
            if (backend.get('action_outcome') != outcome or backend.get('records') != result['records']
                    or backend.get('last_observation', {}).get('endpoint') != endpoint
                    or any(backend.get(key) for key in blocked)):
                return None
        if (any(source.rglob('*-submitted.json')) or any(source.rglob('*.intent.json'))
                or any(source.rglob('popup-actions/*.json')) or (source / 'tp-refill').exists()):
            return None
        # Earlier successful, bound preparation steps are not retried.
        paths = set()
        for row in result['records']:
            path = Path(row.get('receipt_path', '')).resolve()
            if path.parent != source or path in paths:
                return None
            actual = json.loads(path.read_text(encoding='utf8'))
            if (setup_action_kind(actual.get('action_id')) not in ('navigation', 'selection') or actual.get('performed') is not True
                    or actual.get('endpoint') != endpoint or not actual.get('source_frame_sha256')
                    or any(actual.get(k) != row.get(k) for k in ('action_id', 'performed', 'endpoint', 'source_frame_sha256'))):
                return None
            paths.add(path)
        extras = {path.resolve() for path in source.rglob('*-receipt.json')} - paths
        if len(extras) != 1:
            return None
        receipt_path = extras.pop()
        if receipt_path.parent != source:
            return None
        receipt = json.loads(receipt_path.read_text(encoding='utf8'))
        frame_sha = outcome.get('source_frame_sha256')
        if (receipt.get('action_id') != action or receipt.get('endpoint') != endpoint
                or receipt.get('status') != 'dispatch_intent' or receipt.get('performed') is not None
                or Path(receipt.get('receipt_path', '')).resolve() != receipt_path
                or not isinstance(frame_sha, str) or len(frame_sha) != 64
                or any(c not in '0123456789abcdef' for c in frame_sha)
                or receipt.get('source_frame_sha256') != frame_sha):
            return None
        scenario = effective_scenario(context)
        if origin not in {'home', 'new_scenario', 'scenario'} and context.get('verified_scenario') != scenario:
            return None
        if origin in {'inheritance', 'support_deck', 'support_friend', 'support_settings', 'autonomous_tutorial'}:
            if (context.get('verified_trainee') != context.get('required_trainee')
                    or context.get('verified_variant') != context.get('required_variant')):
                return None
        observations = [json.loads(path.read_text(encoding='utf8')) for path in source.glob('*.json')
                        if not path.name.endswith('-receipt.json')]
        sources = [observed for observed in observations if isinstance(observed, dict)
                   and observed.get('frame_sha256') == frame_sha and observed.get('endpoint') == endpoint
                   and observed.get('page') == origin and action in observed.get('actions', {})]
        if not sources:
            return None
        for observed in sources:
            # Reuse the dispatcher's source checks, including selected variant,
            # full inheritance and the requested borrowed card / deck.
            authorize_action(action, observed, context)
            # Ordinary screenshot retention may have already removed the old
            # PNG. If still present, it must agree with its saved frame digest.
            if observed.get('screenshot_path'):
                png = Path(observed['screenshot_path']).resolve()
                if png.parent != source or (png.exists() and hashlib.sha256(png.read_bytes()).hexdigest() != frame_sha):
                    return None
        # A previous explicit retry cannot be sent again after another
        # unverified acknowledgement. An observed arrival may still resume.
        earlier = result.get('seed_scenario_reconciliation') or {}
        return dict(scenario=scenario, source=str(source), receipt_path=str(receipt_path),
                    action_id=action, before=sources[0], source_frame_sha256=frame_sha,
                    retry_used=earlier.get('retry_used') is True)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return None

def uncertain_setup_proven(source, endpoint):
    return _setup_uncertainty(source, endpoint) is not None

def uncertain_scenario_proven(source, endpoint):
    proof = _setup_uncertainty(source, endpoint)
    return proof is not None and proof['action_id'] == 'continue_scenario'

def _reobserve_setup(device, proof, stop):
    """Two matching fresh page readings, with no passive popup inputs."""
    from core.passive_popup_runtime import without_passive_popup
    from core.autonomous_training.runner import NEXT_PAGES
    action = proof['action_id']
    arrivals = NEXT_PAGES[action] - {proof['before']['page'], 'home'}
    capture = without_passive_popup(device.capture)
    prior_page = None
    observed = {}
    for attempt in range(5):
        if stop.is_set():
            break
        if attempt and stop.wait(0.5):
            break
        observed = capture()
        if observed.get('endpoint') != device.endpoint:
            break
        page = observed.get('page')
        # A fading source page is not permission to repeat a tap.
        if page in {'unknown', 'loading'} or (action != 'continue_scenario' and page == proof['before']['page']):
            prior_page = None
            continue
        if action == 'continue_scenario' and page == 'scenario':
            if (proof['retry_used'] or observed.get('scenario_id') != proof['scenario']
                    or 'continue_scenario' not in observed.get('actions', {})):
                break
            decision = 'retry_original'
        elif page in arrivals:
            if (page in {'final_confirm', 'final_autonomous'}
                    and observed.get('scenario_id') not in (None, proof['scenario'])):
                break
            decision = 'observed_arrival'
        else:
            break
        if not observed.get('actions') and not (page == 'training_status' and type(observed.get('remaining_seconds')) is int):
            prior_page = None
            continue
        if prior_page == page:
            return observed, decision
        prior_page = page
    return observed, None

def setup_action_kind(action_id):
    """Classify the live dispatcher's actions for both resume and abandonment."""
    from core.autonomous_training.live import START_ACTIONS, ACTION_PAGES
    if not isinstance(action_id, str):
        return "unknown"
    if action_id in {"start_autonomous", "confirm_autonomous_start"}:
        return "start"
    if action_id in {"return_title_after_disconnect", "return_home", "open_training_menu",
                     "cancel_training_status", "cancel_autonomous_start"}:
        return "existing"
    # These are generated from the exam list rather than the static map.
    if action_id.startswith("course_") and action_id[7:] in tuple("1234567"):
        return "selection"
    if action_id not in START_ACTIONS:
        return "unknown"
    if action_id in {"plan_save_races", "plan_accept_overwrite"} or action_id.startswith("plan_store_"):
        return "saved"
    if action_id == "toggle_event_boost" or ACTION_PAGES[action_id] in (
            "trainee", "inheritance", "inherit_confirm", "exam_detail", "exam_mode",
            "auto_support_confirm", "support_deck", "support_filter", "support_settings",
            "support_friend", "final_confirm", "plan_slots", "plan_calendar", "plan_races"):
        return "selection"
    return "navigation"


def proven(source, endpoint):
    source = Path(source).resolve()
    if source.name != 'plant' or source.parent.parent.name != 'tasks' or (not source.parent.name.isdigit()):
        return False
    try:
        result = json.loads((source / 'adapter_result.json').read_text(encoding='utf8'))
        context = json.loads((source / 'context.json').read_text(encoding='utf8'))
        if result.get('ok') is not False or result.get('current_account_only') is not True or context.get('mode') != 'start' or context.get('start_submitted') or context.get('request_id') or context.get('start_cost') or context.get('pending') or (result.get('last_observation', {}).get('endpoint') != endpoint) or result.get('account_conflict') or result.get('account_paused') or (result.get('action_outcome', {}).get('execution_status') == 'uncertain') or (result.get('action_outcome', {}).get('decision') == 'pause_account'):
            return False
        paths = []
        for row in result.get('records', []):
            path = Path(row.get('receipt_path', '')).resolve()
            if path.parent != source or path in paths:
                return False
            actual = json.loads(path.read_text(encoding='utf8'))
            if setup_action_kind(actual.get('action_id')) not in ('navigation','selection','saved') or actual.get('performed') is not True or actual.get('endpoint') != endpoint or (not actual.get('source_frame_sha256')) or any((actual.get(k) != row.get(k) for k in ('action_id', 'performed', 'endpoint', 'source_frame_sha256'))):
                return False
            paths.append(path)
        return bool(paths) and set(paths) == {path.resolve() for path in source.glob('*-receipt.json')}
    except (OSError, ValueError, KeyError, TypeError):
        return False

def resume(device, source, options, emit, stop):
    from core.autonomous_training.plant_plan import validate as plan
    from core.autonomous_training.plant_support import validate as support
    from core.autonomous_training.plant_inheritance import validate as inheritance
    from core.autonomous_training.plant_catalog import trainee_name, INITIAL_VARIANTS
    from core.autonomous_training.runner import AutonomousRunner
    source = Path(source).resolve()
    proof = _setup_uncertainty(source, device.endpoint)
    if proof is None and not proven(source, device.endpoint):
        raise RuntimeError('seed_unsubmitted_setup_not_proven')
    context = json.loads((source / 'context.json').read_text(encoding='utf8'))

    def inheritance_key(value):
        value = inheritance(value)
        selection = value.get('inheritance_selection', 'keep')
        return (selection, value.get('inheritance_borrow_friend', True))
    key = options['trainee']
    if type(context.get('event_boost', False)) is not bool or context.get('event_boost', False) != options.get('event_boost', False) or context.get('plant_options') != plan(options) or (context.get('support_options', {}) != support(options)) or (inheritance_key(context.get('inheritance_options', {})) != inheritance_key(options)) or (context.get('required_trainee') != trainee_name(key)) or (context.get('required_variant') != INITIAL_VARIANTS.get(key, key)):
        raise RuntimeError('seed_setup_options_changed')
    original = json.loads((source / 'adapter_result.json').read_text(encoding='utf8'))
    device.context.update(context)
    device.context['inheritance_options'] = inheritance(context.get('inheritance_options', {}))
    if proof is not None:
        emit(dict(type='progress', message='核实上次开种页面跳转；未提交开种，不重复消耗'))
        observed, decision = _reobserve_setup(device, proof, stop)
        if decision is None:
            page = observed.get('page')
            blocked = page in {'connection_conflict', 'auth_blocked', 'password', 'recent', 'records'}
            return dict(kind='autonomous_training', mode='start', ok=False,
                        start_submitted=False, start_confirmed=False, records=[],
                        reason='operator_stop' if stop.is_set() else 'seed_scenario_observation_unverified',
                        last_observation=observed, account_paused=blocked,
                        seed_scenario_reconcile_pending=True, seed_resume_setup_from=str(source))
        before = proof.pop('before')
        if decision == 'observed_arrival':
            from core.autonomous_training import plant_support
            from core.autonomous_training.runner import record_setup_selection
            plant_support.after_action(proof['action_id'], before, observed, device.context)
            record_setup_selection(proof['action_id'], before, device.context)
        reconciliation = {**proof, 'decision': decision, 'observed_page': observed['page'],
                          'observed_frame_sha256': observed.get('frame_sha256'),
                          'retry_used': proof['retry_used'] or decision == 'retry_original'}
        emit(dict(type='progress', message='开种页面已重新核实，继续原准备流程'))
        result = AutonomousRunner(device, emit, stop).run('start', initial_observation=observed)
        # Old uncertain/verified receipts remain attached to the original
        # child; only this child's receipts can authorize a later resume.
        result['seed_scenario_reconciliation'] = reconciliation
        result['seed_resume_setup_from'] = str(source)
        return result
    emit(dict(type='progress', message='承接原开种准备与指定卡组／借卡；尚未提交开种，不重置已核实的准备状态'))
    result = AutonomousRunner(device, emit, stop).run('start')
    if 'seed_scenario_reconciliation' in original:
        result['seed_scenario_reconciliation'] = original['seed_scenario_reconciliation']
    else:
        result['records'] = [*original.get('records', []), *result.get('records', [])]
    result['seed_resume_setup_from'] = str(source)
    return result
