import logging
from desktop.umaa_public_context import endpoint as _public_endpoint
from desktop.umaa_public_context import lock_root as _public_lock_root
'Current-account MFA routes. No account switching or automatic task replay.'
import json
import time
from pathlib import Path
from desktop.mfa_preflight import check_device_idle
from desktop.mfa_attempt_review import blocked, champions_source, same_endpoint
from core.action_recovery import failure_details

_logger = logging.getLogger(__name__)

def _wait_training_home(device, stop, observed, endpoint):
    """Read a cancelled training status without repeating its navigation input."""
    from core.location_navigation import wait_for_transition, NavigationFailure
    try:
        return (wait_for_transition(device, stop, observed, lambda state: state.get('page') == 'home', waiting_pages={'training_status', 'home', 'unknown', 'loading'}, endpoint=endpoint), None)
    except NavigationFailure as error:
        return (error.observation, error)

def retryable_failure(task, result, output, endpoint):
    """Only evidenced non-consuming navigation may be retried."""
    if task == 'limited_legend':
        from core.limited_legend.recovery import navigation_only_failure
        return result.get('pending') is False and navigation_only_failure(result, output, endpoint)
    if result.get('action_outcome', {}).get('execution_status') == 'uncertain':
        return False
    try:
        if any((json.loads(path.read_text(encoding='utf8')).get('execution_status') == 'uncertain' for path in Path(output).rglob('recovery/last-action.json'))):
            return False
    except (OSError, ValueError):
        return False
    if task == 'plant':
        if result.get('ok') is not False or result.get('start_submitted') is not False or result.get('start_confirmed') is not False or (result.get('last_observation', {}).get('page') not in ('trainee', 'plan_races')) or (result.get('last_observation', {}).get('endpoint') != endpoint):
            return False
        allowed = {'open_training', 'close_notice', 'continue_scenario', 'scenario_next', 'scroll_trainees', 'scroll_trainees_up', *('inspect_trainee_' + str(i) for i in range(15))}
        if result.get('last_observation', {}).get('page') == 'plan_races':
            allowed.update({'continue_trainee', 'auto_inheritance', 'continue_inheritance', 'toggle_borrow', 'confirm_inheritance', 'auto_support', 'confirm_auto_support', 'continue_support', 'select_autonomous', 'continue_autonomous_tutorial', 'plan_edit', 'plan_open_date', 'plan_select_race', 'plan_save_races', 'plan_cancel_races', 'plan_races_down', 'plan_dismiss_consecutive', 'plan_next_half', 'plan_deselect_race', 'plan_close_calendar', 'plan_cancel_final', 'plan_back_support_deck', 'plan_back_inheritance', 'plan_back_trainee', 'plan_back_exam_mode', 'select_scarlet', 'select_bakushin', 'select_urara', 'select_vodka', 'select_gold_ship', 'plan_year_0', 'plan_year_1', 'plan_year_2'})
        try:
            receipts = [json.loads(p.read_text(encoding='utf8')) for p in output.glob('*-receipt.json')]
            if result.get('last_observation', {}).get('page') == 'plan_races':
                receipts = [r for r in receipts if not (r.get('status') == 'dispatch_intent' and r.get('action_id') == 'plan_races_down' and r.get('source_frame_sha256') and (r.get('endpoint') == endpoint))]
            recorded = [r for r in result.get('records', []) if r.get('performed') is True]
            return bool(receipts) and len(receipts) == len(recorded) and ({r.get('receipt_path') for r in receipts} == {r.get('receipt_path') for r in recorded}) and all((r.get('action_id') in allowed and r.get('performed') is True and r.get('source_frame_sha256') and (r.get('endpoint') == endpoint) and (r.get('observation', {}).get('endpoint') == endpoint) for r in receipts)) and (not any(output.glob('*-submitted.json')))
        except (OSError, ValueError, TypeError, AttributeError):
            return False
    if task != 'daily_legend' or result.get('ok') is not False or result.get('pending') is not False or (result.get('completed_races') != 0) or (result.get('races') != []) or (result.get('device_action_count_complete') is False):
        return False
    observed = result.get('last_observation') or {}
    if observed.get('endpoint') != endpoint or observed.get('page') not in ('home', 'races', 'events', 'legend', 'daily_legend_list', 'details'):
        return False
    allowed = {'open_races', 'open_events', 'open_legend', 'back_to_opponents', 'scroll_opponents', 'choose_opponent', 'open_details', 'cancel_details'}
    try:
        if any(output.rglob('*-submitted.json')):
            return False
        receipts = [json.loads(p.read_text(encoding='utf8')) for p in output.rglob('*-receipt.json')]
        return type(result.get('device_actions')) is int and len(receipts) == result['device_actions'] and all((r.get('action_id') in allowed and r.get('source_frame_sha256') and (r.get('observation', {}).get('endpoint') == endpoint) for r in receipts))
    except (OSError, ValueError, TypeError, AttributeError):
        return False

def verified_checkpoint_yield(options, result, endpoint):
    """A current-account task cannot certify a named batch checkpoint."""
    return False

def failed_checkpoint_retry(options, result, endpoint):
    """A current-account task cannot retry a named batch checkpoint."""
    return False

def _settled_daily_output(task, result, output, endpoint):
    # Both daily buttons share one runner kind. Never infer settlement from
    # that label alone, and never turn a stopped run into a successful run.
    done = {'activities': 'daily_races_home_verified', 'daily_rewards': 'daily_rewards_home_verified'}
    observed = result.get('last_observation') or {}
    outcome = result.get('action_outcome') or {}
    if (task not in done or result.get('pending_race') is not False
            or result.get('pending_exchange') is not False or result.get('pending')
            or result.get('dry_run') or result.get('account_conflict')
            or result.get('reason') in {'account_connection_conflict', 'daily_previous_run_unsettled'}
            or not same_endpoint(observed.get('endpoint'), endpoint)):
        return False
    last = output / 'recovery/last-action.json'
    journal = json.loads(last.read_bytes()) if last.exists() else {}
    if any(row.get('execution_status') == 'uncertain' or row.get('decision') == 'pause_account'
           for row in (outcome, journal)):
        return False
    if observed.get('page') == 'home':
        return ((result.get('ok') is True and result.get('game_task_complete') is True
                 and result.get('reason') == done[task])
                or (result.get('ok') is False and result.get('game_task_complete') is False
                    and result.get('recovered_home') is True))
    # Stopped after opening the races menu. Check the sole input against
    # the matching journal, not just the last visible page.
    receipts = list(output.glob('*-receipt.json'))
    if (task != 'activities' or result.get('ok') is not False or result.get('game_task_complete') is not False
            or observed.get('page') != 'races' or result.get('device_actions') != 1 or len(receipts) != 1):
        return False
    receipt = json.loads(receipts[0].read_bytes())
    after = receipt.get('observation') or {}
    return (receipt.get('performed') is True and receipt.get('source_page') == 'home'
            and receipt.get('action_id') == journal.get('action_id') == 'open_races'
            and journal.get('execution_status') == 'executed' and journal.get('decision') == 'verify_postcondition'
            and receipt.get('source_frame_sha256') and receipt['source_frame_sha256'] == journal.get('source_frame_sha256')
            and journal.get('observed_page') == after.get('page') == 'races'
            and same_endpoint(receipt.get('endpoint'), endpoint) and same_endpoint(after.get('endpoint'), endpoint))

def release_retryable_attempt(root, endpoint, *, request_task=None, request_options=None):
    """Archive a finished failed attempt's occupancy marker, preserving evidence.

    Caller must first exclude other worker processes. Missing/uncertain results
    still retain occupancy; completed adapter output is required. A new request
    observes the current game state rather than replaying the previous actions.
    """
    root = Path(root).resolve()
    active = root / 'active.json'
    if not active.exists():
        return False
    from desktop.mfa_retry_lock import retry_cleanup_guard
    try:
        with retry_cleanup_guard(root) as acquired:
            if not acquired:
                return False
            original = active.read_bytes()
            attempt = json.loads(original)
            output = Path(attempt['output']).resolve()
            relative = output.relative_to(root)
            if len(relative.parts) != 2 or relative.parts[-1] != attempt.get('task') or not same_endpoint(attempt.get('endpoint'), endpoint):
                return False
            result = json.loads((output / 'adapter_result.json').read_text(encoding='utf8'))
            if result.get('kind') == 'daily_activities':
                if not _settled_daily_output(attempt['task'], result, output, endpoint):
                    return False
            elif result.get('kind', attempt['task']) != attempt['task']:
                return False
            if attempt['task'] == 'monthly_match':
                from desktop.mfa_monthly_match import classify
                proof = classify(result, endpoint, validate_options('monthly_match', attempt['options']))
                if not proof['ok'] or not (result.get('game_task_complete') is proof['game_task_complete']
                                          and result.get('skip_verified') is proof['skip_verified']):
                    return False
            # A crash can fall between writing the terminal receipt and
            # removing the marker. Retire only an unambiguous final result.
            if (result.get('ok') is True and result.get('pending') is not True
                    and (result.get('game_task_complete') is True or result.get('skip_verified') is True)):
                destination = output / 'completed-released.json'
                if destination.exists() or active.read_bytes() != original:
                    return False
                active.rename(destination)
                return True
            if attempt.get('task') in {'loh', 'guild_daily', 'strongest_team'}:
                return False
            if attempt.get('task') == 'racing_carnival':
                from desktop.mfa_racing_carnival import _source_has_pending_mutation
                if _source_has_pending_mutation(output) or any(result.get(key) for key in ('pending_entry', 'pending_operation', 'entry_pending', 'operation_pending')):
                    return False
            if attempt.get('task') == 'batch' and attempt.get('options', {}).get('settle_current_checkpoint_then_yield') is True and (not verified_checkpoint_yield(attempt.get('options', {}), result, endpoint)) and (not (request_task == 'batch' and request_options == attempt.get('options') and failed_checkpoint_retry(request_options, result, endpoint))):
                return False
            if attempt.get('task') in {'limited_legend', 'champions_registration', 'champions_race', 'loh'} and result.get('pending') is not False:
                return False
            if result.get('game_task_complete') is not False or result.get('ok') is not False or active.read_bytes() != original:
                return False
            destination = output / 'retry-released.json'
            if destination.exists():
                return False
            active.rename(destination)
            return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
TASK_OPTIONS = {'free_gacha': {'scope': 'auto'}, 'racing_carnival': {}, 'monthly_match': {}, 'strongest_team': {}, 'story_event': {}, 'daily_rewards': {}, 'cleanup': {}, 'plant': {'trainee': 'scarlet'}, 'harvest': {'learn_skills': True, 'update_team': True, 'return_home': False, 'refine_skills': False, 'skill_recheck_min_pt': 60, 'skill_evolution': 'branch_1'}, 'jjc': {'prefer_rematch': True, 'prefer_gift': False}, 'activities': {'races': True}, 'daily_legend': {'opponent_number': 0}, 'limited_legend': {'skip_when_unavailable': True}, 'loh': {'max_entries': None, 'fill_empty_team': False}, 'champions_registration': {'division': None}, 'champions_race': {'rounds': 4, 'normal_only': False, 'allow_final_jewels': False, 'allow_jewels': False, 'division': None}, 'guild_daily': {'donate': True, 'request_item': 'short'}}


def evolution_policy_from_mode(mode='branch_1'):
    if mode == 'branch_1':
        return {'enabled': True, 'default_branch': 'original'}
    if mode == 'branch_2':
        return {'enabled': True, 'default_branch': 'scenario'}
    if mode == 'skip':
        return {'enabled': False, 'default_branch': 'skip'}
    raise ValueError('mfa_skill_evolution_invalid')

def resolve_daily_legend_options(options, account_number=None):
    number = options.get('opponent_number', 0)
    if account_number is not None:
        per_account = options.get('opponent_numbers')
        if isinstance(per_account, dict) and str(account_number) in per_account:
            number = per_account[str(account_number)]
    return {'opponent_number': number}


def validate_options(task, options):
    if task == 'monthly_match':
        from desktop.mfa_monthly_match import validate_options as validate_monthly
        return validate_monthly(options)
    if task == 'racing_carnival':
        from desktop.mfa_racing_carnival import validate_options as validate_carnival
        return validate_carnival(options)
    if task == 'strongest_team':
        from desktop.mfa_strongest_team import validate_options as validate_team
        return validate_team(options)
    if task == 'free_gacha':
        from core.free_gacha import validate_options as validate_free_gacha
        return validate_free_gacha(options)
    if task == 'guild_daily':
        from core.guild_daily import validate_options as validate_guild
        return validate_guild(options)
    if task == 'loh':
        from desktop.mfa_loh import validate_options as validate_loh
        return validate_loh(options)
    if task not in TASK_OPTIONS or not isinstance(options, dict):
        raise ValueError('mfa_task_invalid')
    defaults = TASK_OPTIONS[task]
    if task == 'champions_race':
        if set(options) - set(defaults) or type(options.get('rounds', 4)) is not int or options.get('rounds', 4) not in (1, 2, 3, 4) or (type(options.get('normal_only', True)) is not bool) or (type(options.get('allow_final_jewels', False)) is not bool) or (type(options.get('allow_jewels', False)) is not bool) or (options.get('division') not in (None, 'intermediate', 'advanced')):
            raise ValueError('大赛最多每日4轮；宝石需明确授权，每次报名最多30')
        return dict(defaults, **options)
    if task == 'champions_registration':
        if set(options) - {'division', 'preserve_existing'} or options.get('division') not in ('intermediate', 'advanced') or type(options.get('preserve_existing', False)) is not bool:
            raise ValueError('请先选择大赛报名组别：中级或高级')
        return dict(division=options['division'], **{'preserve_existing': True} if options.get('preserve_existing') else {})
    if task == 'plant':
        from core.autonomous_training.plant_catalog import resolve_trainee_key
        from core.autonomous_training.plant_plan import DEFAULTS, validate
        from core.autonomous_training.plant_support import OPTION_KEYS, validate as validate_support
        from core.autonomous_training.plant_inheritance import validate as validate_inheritance
        if set(options) - set(defaults) - set(DEFAULTS) - OPTION_KEYS - {'inheritance_selection', 'inheritance_borrow_friend', 'event_boost'}:
            raise ValueError('mfa_task_options_invalid')
        boost = options.get('event_boost', False)
        if type(boost) is not bool:
            raise ValueError('mfa_task_options_invalid')
        key = resolve_trainee_key(options.get('trainee', 'scarlet'))
        return {'trainee': key, **validate(options), **validate_support(options), **validate_inheritance(options), 'event_boost': boost}
    if task == 'daily_legend':
        import re
        from core.daily_legend.catalog import opponent
        if set(options) - (set(defaults) | {'opponent_numbers'}):
            raise ValueError('mfa_task_options_invalid')
        number = options.get('opponent_number', 0)
        opponent(number)
        validated = {'opponent_number': number}
        raw_map = options.get('opponent_numbers')
        if raw_map is not None:
            if not isinstance(raw_map, dict):
                raise ValueError('mfa_task_options_invalid')
            normalized_map = {}
            for raw_account, opp in raw_map.items():
                if isinstance(raw_account, bool) or not isinstance(raw_account, (str, int)):
                    raise ValueError('mfa_task_options_invalid')
                key_text = str(raw_account)
                if not re.fullmatch(r'[1-9][0-9]*', key_text):
                    raise ValueError('mfa_task_options_invalid')
                opponent(opp)
                normalized_map[str(int(key_text))] = opp
            if normalized_map:
                validated['opponent_numbers'] = normalized_map
        return validated
    if task == 'harvest':
        threshold = options.get('skill_recheck_min_pt', 60)
        if type(threshold) is not int or not 0 <= threshold <= 9999:
            raise ValueError('mfa_skill_recheck_threshold_invalid')
        evo_mode = options.get('skill_evolution', 'branch_1')
        evolution_policy_from_mode(evo_mode)
        from core.harvest_presets import validate_snapshot
        if set(options) - (set(defaults) | {'preset'}):
            raise ValueError('mfa_task_options_invalid')
        if any((type(v) is not bool for k, v in options.items() if k not in {'skill_recheck_min_pt', 'preset', 'skill_evolution'})):
            raise ValueError('mfa_task_options_invalid')
        result = {**defaults, **options}
        if options.get('preset') is not None:
            result['preset'] = validate_snapshot(options['preset'])
        return result
    if set(options) - set(defaults) or any((type(v) is not bool for k, v in options.items() if not (task == 'harvest' and k == 'skill_recheck_min_pt'))):
        raise ValueError('mfa_task_options_invalid')
    return {**defaults, **options}

def execute_current(task, options, **kwargs):
    if kwargs.get('resume_deferred_harvest'):
        raise RuntimeError('public_private_deferred_harvest_not_supported')
    if task in {'loh', 'guild_daily', 'strongest_team', 'racing_carnival', 'monthly_match'}:
        return _execute_current(task, options, **kwargs)
    if task == 'champions_race' and kwargs.get('resume_champions_race_from') == kwargs.get('output') and kwargs.get('output') is not None:
        # An explicit retry only finishes an existing round. No stall-restart
        # fallback may turn an incomplete receipt into a second admission.
        return _execute_current(task, options, **kwargs)
    if any((kwargs.get(key) is not None for key in ('resume_factor_choice_proof', 'verify_factor_choice_owner', 'verify_factor_choice_account'))):
        raise RuntimeError('public_private_resume_proof_not_supported')
    auto_restart = kwargs.get('auto_restart_game', True)
    if not auto_restart and kwargs.get('recover_connection') is None:
        return _execute_current(task, options, **kwargs)
    from core.stall_watch import StallWatch, recover_stall
    from desktop.mfa_restart_resume import RestartScope, continue_task, continue_session_task
    from core.game_runtime import GameRuntime
    endpoint, stop, output = (kwargs['endpoint'], kwargs['stop'], kwargs['output'])
    with RestartScope(task, kwargs) as restart_scope:
        if not auto_restart:
            result = _execute_current(task, options, **kwargs)
        else:
            with StallWatch(endpoint, stop) as watch:
                try:
                    result = _execute_current(task, options, **kwargs)
                except RuntimeError as error:
                    if watch.last is None:
                        raise
                    result = dict(ok=False, reason=str(error), last_observation=watch.last, device_action_count_complete=False, **failure_details(error))
        if auto_restart and (not result.get('ok')) and (not stop.is_set()):
            try:
                recovery = recover_stall(result, lambda: GameRuntime(endpoint, kwargs['adb_path'], output / 'stall-recovery', agree_startup=True, emit=kwargs['emit'], stop=stop), stop, watch.last)
                if recovery is not None:
                    result['stall_recovery'] = recovery
                    if task == 'daily_legend':
                        result.setdefault('legend_output_dir', str(output))
                    if recovery.get('ok') is True:
                        result = continue_task(task, options, result, recovery, kwargs, _execute_current, restart_scope)
                        if result.get('ok') is not True:
                            result['pending'] = True
                    else:
                        result['pending'] = True
            except (RuntimeError, OSError) as error:
                result.update(stall_recovery=dict(ok=False, reason=str(error)), pending=True)
        reconnect = kwargs.get('recover_connection')
        if not result.get('ok') and (not stop.is_set()) and (reconnect is not None) and (task != 'daily_legend') and ('restart_resume' not in result) and (result.get('reason') != 'account_connection_conflict') and (not result.get('account_conflict')) and (not result.get('account_paused')) and (result.get('action_outcome', {}).get('decision') != 'pause_account'):
            try:
                recovery = reconnect()
                if recovery is not None:
                    result = continue_session_task(task, options, result, recovery, kwargs, _execute_current, restart_scope)
            except (RuntimeError, OSError, ValueError) as error:
                result['session_recovery'] = dict(ok=False, reason=str(error))
    return result

def _execute_current(task, options, *, endpoint, adb_path, output, skill_database, emit, stop, resume_finish_result=None, resume_harvest_summary=None, resume_harvest_from=None, resume_deferred_harvest=False, resume_activities_from=None, resume_plant_from=None, resume_plant_setup_from=None, recovery_harvest_options=None, resume_jjc_from=None, resume_story_event_from=None, resume_settlement_from=None, resume_legend_from=None, resume_registration_from=None, resume_limited_from=None, resume_champions_race_from=None, recover_connection=None, auto_restart_game=True, verify_limited_account=None, verify_restart_account=None, verify_resume_owner=None, restart_from=None, restart_account_verified=False, resume_factor_choice_proof=None, resume_loh_from=None, resume_guild_from=None, resume_strongest_team_from=None, resume_racing_carnival_from=None, resume_monthly_match_from=None):
    if resume_deferred_harvest:
        raise RuntimeError('public_private_deferred_harvest_not_supported')
    if resume_factor_choice_proof is not None:
        raise RuntimeError('public_private_resume_proof_not_supported')
    from core.task_entry import prepare_task_entry as prepare_entry

    def prepare_task_entry(*args, **values):
        result = prepare_entry(*args, **values)
        from desktop.mfa_restart_resume import checkpoint
        checkpoint()
        return result
    if restart_from is not None:
        if restart_account_verified is not True:
            raise RuntimeError('restart_account_unverified')
        from desktop.mfa_restart_owners import resume_owner
        return resume_owner(task, options, restart_from, endpoint=endpoint, adb_path=adb_path, output=output, skill_database=skill_database, emit=emit, stop=stop, account_verified=restart_account_verified, verify_account=verify_restart_account, verify_resume_owner=verify_resume_owner, recovery_harvest_options=recovery_harvest_options, original_sources=dict(plant=resume_plant_from, daily_legend=resume_legend_from, limited_legend=resume_limited_from, champions_registration=resume_registration_from, champions_race=resume_champions_race_from, jjc=resume_jjc_from, activities=resume_activities_from))
    if task == 'plant':
        from core.autonomous_training.live import AutonomousDevice
        from core.autonomous_training.runner import AutonomousRunner
        device = AutonomousDevice(endpoint, adb_path, output)
        from core.autonomous_training.plant_plan import validate
        device.context['plant_options'] = validate(options)
        device.context['event_boost'] = options.get('event_boost') is True
        from core.autonomous_training.plant_inheritance import validate as validate_inheritance
        device.context['inheritance_options'] = validate_inheritance(options)
        from core.autonomous_training.plant_support import validate as validate_support
        support = validate_support(options)
        if support:
            device.context['support_options'] = support
        from core.autonomous_training.plant_catalog import INITIAL_VARIANTS, trainee_name
        trainee = options.get('trainee', 'scarlet')
        device.context['required_trainee'] = trainee_name(trainee)
        device.context['required_variant'] = INITIAL_VARIANTS.get(trainee, trainee)
        emit(dict(type='progress', message='开种目标：' + device.context['required_trainee']))
        device.connect()
        if resume_plant_setup_from is not None:
            from desktop.umaa_plant_setup_resume import resume
            result = resume(device, resume_plant_setup_from, options, emit, stop)
        elif resume_plant_from is not None:
            from desktop.mfa_plant_resume import resume_submitted_plant
            result = resume_submitted_plant(device, resume_plant_from, recovery_harvest_options or {}, skill_database, emit, stop, verify_account=verify_restart_account, verify_owner=verify_resume_owner)
        else:
            prepare_task_entry(device, stop, emit, task=task)
            result = AutonomousRunner(device, emit, stop).run('start')
        if result.get('reason') in ('still_running', 'harvest_required') and (not result.get('start_submitted')):
            device.context['preserve_existing_training'] = True
            receipt = device.step('cancel_training_status', stop)
            result['records'].append({k: v for k, v in receipt.items() if k != 'observation'})
            arrival, navigation_failure = _wait_training_home(device, stop, receipt['observation'], endpoint)
            observed = arrival
            if navigation_failure is None:
                observed, navigation_failure = _wait_training_home(device, stop, device.capture(), endpoint)
            preserved = navigation_failure is None and arrival.get('page') == observed.get('page') == 'home'
            reason = 'operator_stop' if navigation_failure is not None and navigation_failure.kind == 'operator_stop' else 'existing_training_preserved' if preserved else 'home_not_verified'
            result.update(ok=preserved, reason=reason, last_observation=observed, skipped=True)
            if navigation_failure is not None:
                result['navigation_trace'] = navigation_failure.trace
            emit(dict(type='progress', message='保留已有育成，未重复开种'))
    elif task == 'harvest':
        from core.autonomous_training.live import AutonomousDevice
        from core.autonomous_training.harvest import HarvestRunner
        device = AutonomousDevice(endpoint, adb_path, output)
        capture = device.capture
        latest = None

        def capture_latest(*args, **kwargs):
            nonlocal latest
            observed = capture(*args, **kwargs)
            latest = observed
            return observed
        device.capture = capture_latest
        prior_harvest = None
        factor_handoff = None
        if resume_harvest_from is not None:
            source = Path(resume_harvest_from).resolve()
            prior_harvest = json.loads((source / 'adapter_result.json').read_text(encoding='utf8'))
            from desktop.mfa_harvest_restart import resume_context
            context = resume_context(prior_harvest, source)
            owner = Path(prior_harvest.get('harvest_output_dir') or source).resolve()
            from desktop.mfa_harvest_factor_handoff import inspect as inspect_factor_handoff
            if prior_harvest.get('action_outcome', {}).get('execution_status') == 'uncertain':
                factor_handoff = inspect_factor_handoff(source, endpoint)
            parts = source.parts
            from core.harvest_presets import harvest_learning_request
            requested = harvest_learning_request(context, prior_harvest)
            if (len(parts) < 5 or source.name != 'harvest' or not source.parent.name.isdigit()
                    or source.parent.parent.name != 'tasks' or not owner.is_relative_to(source.parents[3])
                    or owner.name != 'harvest' or source == Path(output).resolve()
                    or prior_harvest.get('ok') is not False or prior_harvest.get('current_account_only') is not True
                    or context.get('mode') != 'harvest' or prior_harvest.get('last_observation', {}).get('endpoint') != endpoint
                    or (prior_harvest.get('action_outcome', {}).get('execution_status') == 'uncertain' and factor_handoff is None)
                    or (requested is not None and requested != options['learn_skills'])
                    or (context.get('harvest_update_team') is not None and context['harvest_update_team'] != options['update_team'])
                    or (requested is True and context.get('harvest_learn_skills') is False
                        and context.get('harvest_preset') != options.get('preset'))):
                raise RuntimeError('harvest_resume_owner_unverified')
            for path in owner.rglob('last-action.json'):
                if json.loads(path.read_text(encoding='utf8')).get('execution_status') == 'uncertain':
                    admitted_handoff = None or factor_handoff
                    if admitted_handoff is not None and path.resolve() == Path(admitted_handoff['unresolved_action_path']).resolve() and (json.loads(path.read_text(encoding='utf8')) == admitted_handoff['original_outcome']):
                        continue
                    raise RuntimeError('harvest_pause_input_uncertain')
            device.context.update(context)
            device.output_dir = owner / ('pause-' + str(time.time_ns()))
            device.output_dir.mkdir()
        if resume_harvest_summary is not None:
            device.context['harvest_summary'] = dict(resume_harvest_summary)
        device.connect()
        original_tutorial = None
        completed_purchase_return = None
        if resume_harvest_from is None and resume_harvest_summary is None and (resume_finish_result is None) and (resume_settlement_from is None):
            from core.autonomous_training.purchase_return_resume import restore_latest_purchase_return
            completed_purchase_return = restore_latest_purchase_return(output, device, stop, options)
            if completed_purchase_return is not None:
                resume_finish_result = completed_purchase_return
                emit(dict(type='progress', message='收菜：原技能已确认购买，只继续关闭提示和结算，不重新学习'))
            else:
                from core.autonomous_training.tutorial_resume import restore_latest_tutorial
                original_tutorial = restore_latest_tutorial(output, device, stop, options.get('preset'))
            if original_tutorial is not None:
                emit(dict(type='progress', message='收菜：技能教程已完成；恢复角色元数据，按当前技能页继续，不重开育成或重放购买'))
        completed_at_home = False
        restart_entry_operation_verified = False
        if prior_harvest is not None and True:
            if factor_handoff is not None:
                from desktop.mfa_harvest_factor_handoff import verify_current
                verify_current(factor_handoff, device, stop)
                emit(dict(type='progress', message='原查看因子点击已承接：确认框与因子清单已重新核实，仅继续最终确认和收尾'))
            observed = device.capture()
            from core.training_continuation import OWNED_HARVEST_PAGES, continuation_phase
            allowed = OWNED_HARVEST_PAGES | {'home', 'training_status'}
            if continuation_phase(observed, device.context) == 'harvest':
                allowed = allowed | {observed.get('page')}
            if observed.get('endpoint') != endpoint or observed.get('page') not in allowed:
                raise RuntimeError('harvest_pause_current_page_unverified')
            from core.autonomous_training.harvest_direct_settlement import is_direct_candidate, restore_direct_settlement
            direct_settlement = is_direct_candidate(prior_harvest) or bool(device.context.get('direct_settlement_entry'))
            if direct_settlement:
                observed = restore_direct_settlement(prior_harvest, source, device, stop)
                emit(dict(type='progress', message='收菜：原前往养成已到评级结算，只承接评级、因子及收尾，不重放开种、结束育成或技能购买'))
            if device.context.get('completion_submitted'):
                from desktop.mfa_harvest_restart import completion_receipt, completion_submission_receipt
                try:
                    completion_receipt(prior_harvest, owner, endpoint)
                except RuntimeError:
                    completion_submission_receipt(prior_harvest, owner, endpoint)
                    if verify_resume_owner is None or verify_resume_owner() is not True or stop.is_set():
                        raise RuntimeError('restart_training_entry_operation_unverified')
                    restart_entry_operation_verified = True
                    observed = device.capture()
                    completed_at_home = True
                if observed['page'] in {'skills', 'finish_ready', 'finish_confirm', 'history', 'history_summary', 'history_races', 'training_status'}:
                    raise RuntimeError('harvest_pause_training_changed')
                completed_at_home = completed_at_home or observed['page'] == 'home'
            elif observed['page'] == 'home' and (not direct_settlement):
                unstarted = prior_harvest.get('last_observation', {}).get('page') == 'home' and prior_harvest.get('records') == [] and (prior_harvest.get('device_actions') == 0) and (not any((device.context.get(key) for key in ('harvest_skill_attempted', 'finish_submitted', 'formation_requested'))))
                if not unstarted:
                    raise RuntimeError('harvest_pause_original_training_unverified')
            skill = prior_harvest.get('skill_result') or {}
            if not device.context.get('finish_submitted') and skill.get('ok') is True and (observed['page'] == 'finish_ready'):
                resume_finish_result = skill
        if resume_settlement_from is not None:
            from core.autonomous_training.harvest import verify_score_record_resume
            verify_score_record_resume(resume_settlement_from, device, stop)
        if resume_settlement_from is None and resume_finish_result is None and (resume_harvest_summary is None) and (prior_harvest is None) and (original_tutorial is None):
            prepare_task_entry(device, stop, emit, task=task)
        if not isinstance(device.context.get('evolution_policy'), dict):
            device.context['evolution_policy'] = evolution_policy_from_mode(options.get('skill_evolution', 'branch_1'))
        runner = HarvestRunner(device, emit, stop, external_skill_db_path=skill_database, resume_finish_result=resume_finish_result, preset=options.get('preset'), refine_skills=options.get('refine_skills', False), skill_recheck_min_pt=options.get('skill_recheck_min_pt', 60))
        if completed_at_home:
            from desktop.mfa_harvest_restart import resume_completed_training
            if not restart_entry_operation_verified and verify_resume_owner is not None:
                if verify_resume_owner() is not True or stop.is_set():
                    raise RuntimeError('restart_training_entry_operation_unverified')
                restart_entry_operation_verified = True
            result = resume_completed_training(device, prior_harvest, emit, stop, options, operation_verified=restart_entry_operation_verified, skill_database=skill_database)
        else:
            result = runner.run(execute=True, learn_skills=options['learn_skills'], update_team=options['update_team'])
        if completed_purchase_return is not None:
            result['completed_purchase_resume'] = completed_purchase_return
            result['device_actions'] = result.get('device_actions', 0) + completed_purchase_return.get('device_action_count', 0)
        if prior_harvest is not None:
            previous_records = prior_harvest.get('records', [])
            current_records = result.get('records', [])
            if previous_records and current_records[:len(previous_records)] != previous_records:
                result['records'] = [*previous_records, *current_records]
                result['device_actions'] = prior_harvest.get('device_actions', 0) + result.get('device_actions', 0)
            for key in ('skill_result', 'skill_batches', 'finish_result'):
                if key in prior_harvest:
                    result.setdefault(key, prior_harvest[key])
            result.update(harvest_output_dir=str(owner), harvest_resume_from=str(source))
            continuation_context = Path(device.output_dir) / 'context.json'
            continuation_context.write_text(json.dumps(device.context, ensure_ascii=False, indent=2), encoding='utf8')
            result['harvest_continuation_context'] = str(continuation_context)
            if factor_handoff is not None:
                result['factor_handoff_path'] = str(device.output_dir / 'factor-handoff.json')
        if result.get('ok') is not True and isinstance(latest, dict):
            result['last_observation'] = latest
        if resume_settlement_from is not None:
            result['resumed_from'] = str(resume_settlement_from)
        if result.get('reason') in ('no_completed_training_at_entry', 'still_running') and (not stop.is_set()):
            result['skip_reason'] = result['reason']
            observed = result.get('last_observation', {})
            result['remaining_seconds'] = observed.get('remaining_seconds')
            action = {'scenario': 'leave_empty_scenario', 'training_status': 'cancel_training_status'}.get(observed.get('page'))
            navigation_failure = None
            if action:
                device.context.update(empty_harvest=True, mode='harvest' if action == 'leave_empty_scenario' else 'start', preserve_existing_training=True)
                receipt = device.step(action, stop)
                result.setdefault('records', []).append(receipt)
                if isinstance(result.get('device_actions'), int) and receipt.get('performed'):
                    result['device_actions'] += 1
                observed = receipt.get('observation', {})
                if action == 'cancel_training_status':
                    observed, navigation_failure = _wait_training_home(device, stop, observed, endpoint)
                    if navigation_failure is not None:
                        result.update(ok=False, reason='operator_stop' if navigation_failure.kind == 'operator_stop' else 'home_not_verified', navigation_trace=navigation_failure.trace)
                result['last_observation'] = observed
            if navigation_failure is None and observed.get('page') == 'home' and (observed.get('endpoint') == endpoint) and (not stop.is_set()):
                result.update(ok=True, skipped=True, reason='harvest_empty_home_verified')
    elif task == 'jjc':
        from core.jjc.live import JjcDevice
        from core.jjc.runner import JjcRunner
        if resume_jjc_from is not None:
            try:
                if stop.is_set():
                    raise RuntimeError('operator_stop')
                from core.game_runtime import GameRuntime
                runtime = GameRuntime(endpoint, adb_path, output / 'resume-startup', agree_startup=True, emit=emit, stop=stop)
                launched = runtime.launch_if_exited()
                startup = runtime.prepare(after_restart=bool(launched and launched['process_absent']), allow_restart=False)
                runtime.save('startup-result.json', startup)
                if not startup['ok']:
                    raise RuntimeError(startup['reason'])
                if launched and launched.get('process_absent') and (verify_restart_account is None or verify_restart_account() is not True):
                    raise RuntimeError('restart_account_unverified')
            except RuntimeError as error:
                return dict(kind='jjc', ok=False, reason=str(error), pending_race=True, completed_races=0, records=[], resume_unstarted=True, resumed_from=str(resume_jjc_from))
        device = JjcDevice(endpoint, adb_path, output)
        device.connect()
        prepare_task_entry(device, stop, emit)
        result = JjcRunner(device, emit, stop, prefer_rematch=options['prefer_rematch'], prefer_gift=options['prefer_gift'], verify_resume_account=verify_restart_account).run(resume_from=resume_jjc_from)
    elif task == 'story_event':
        from core.story_event.runner import EventDevice, MultiEventRunner
        from core.story_event.cycle import read_resume, pending
        restored = read_resume(resume_story_event_from, endpoint) if resume_story_event_from is not None else {}
        cycle = restored.get('event_cycle', {})
        saved_owner = cycle.get('events', {}).get(cycle.get('active_event_id'), {}).get('context', {})
        unsafe = restored if pending(restored) else saved_owner if pending(saved_owner) else None
        if restored and unsafe is not None:
            return dict(ok=False, reason='event_pending_requires_reconciliation', pending=True, activity_cycle_version=1, event_output_dir=str(Path(resume_story_event_from).parent), events=restored['event_cycle']['events'], pending_spin=bool(unsafe.get('pending_spin')), pending_setting=bool(unsafe.get('pending_setting')), action_outcome=unsafe.get('action_outcome', {}), resumed_from=str(resume_story_event_from), device_actions=0)
        if restored and (verify_restart_account is None or verify_restart_account() is not True):
            raise RuntimeError('event_resume_account_unverified')
        device = EventDevice(endpoint, adb_path, output)
        device.context.update(restored)
        device.connect()
        if not restored:
            prepare_task_entry(device, stop, emit)
        result = MultiEventRunner(device, emit, stop).run()
        if restored:
            result['resumed_from'] = str(resume_story_event_from)
    elif task == 'champions_registration':
        from core.champions_registration.live import ChampionsRegistrationDevice
        from core.champions_registration.runner import ChampionsRegistrationRunner
        device = ChampionsRegistrationDevice(endpoint, adb_path, output, options['division'])
        device.connect()
        result = ChampionsRegistrationRunner(device, emit, stop, prepare_entry=lambda: prepare_task_entry(device, stop, emit), preserve_existing=options.get('preserve_existing', False)).run(resume_from=resume_registration_from)
    elif task == 'champions_race':
        from core.champions_race.live import ChampionsRaceDevice
        from core.champions_race.runner import ChampionsRaceRunner
        device = ChampionsRaceDevice(endpoint, adb_path, output)
        device.connect()
        result = ChampionsRaceRunner(device, emit, stop, prepare_entry=lambda: prepare_task_entry(device, stop, emit), max_rounds=options['rounds'], allow_final_jewels=options['allow_final_jewels'], allow_jewels=options['allow_jewels'], verify_resume_account=verify_restart_account).run(resume_from=resume_champions_race_from, restart_task=resume_champions_race_from != output)
    elif task == 'strongest_team':
        from desktop.mfa_strongest_team import execute as execute_team
        return execute_team(options,endpoint=endpoint,adb_path=adb_path,output=output,emit=emit,stop=stop,resume_from=resume_strongest_team_from)
    elif task == 'racing_carnival':
        from desktop.mfa_racing_carnival import execute as execute_carnival
        return execute_carnival(options, endpoint=endpoint, adb_path=adb_path, output=output, emit=emit, stop=stop, resume_from=resume_racing_carnival_from)
    elif task == 'monthly_match':
        from desktop.mfa_monthly_match import execute as execute_monthly
        return execute_monthly(options, endpoint=endpoint, adb_path=adb_path, output=output, emit=emit, stop=stop, resume_from=resume_monthly_match_from)
    elif task == 'free_gacha':
        from core.free_gacha.live import FreeGachaDevice
        from core.free_gacha.runner import FreeGachaRunner
        device = FreeGachaDevice(endpoint, adb_path, output)
        device.connect()
        prepare_task_entry(device, stop, emit)
        result = FreeGachaRunner(device, emit, stop, options=options).run()
    elif task == 'guild_daily':
        from desktop.mfa_guild_daily import execute as execute_guild
        return execute_guild(options, endpoint=endpoint, adb_path=adb_path, output=output, emit=emit, stop=stop, resume_from=resume_guild_from)
    elif task == 'loh':
        from desktop.mfa_loh import execute as execute_loh
        return execute_loh(options, endpoint=endpoint, adb_path=adb_path, output=output, emit=emit, stop=stop, resume_from=resume_loh_from)
    elif task == 'limited_legend':
        from core.limited_legend.live import LimitedLegendDevice
        from core.limited_legend.runner import LimitedLegendRunner
        device = LimitedLegendDevice(endpoint, adb_path, output)
        device.connect()
        result = LimitedLegendRunner(device, emit, stop, verify_resume_account=verify_limited_account, skip_when_unavailable=bool(options.get('skip_when_unavailable', True)), prepare_entry=lambda: prepare_task_entry(device, stop, emit)).run(resume_from=resume_limited_from)
    elif task == 'daily_legend':
        from core.daily_legend.live import DailyLegendDevice
        from core.daily_legend.runner import DailyLegendRunner
        device = DailyLegendDevice(endpoint, adb_path, output, options['opponent_number'])
        device.connect()
        runner = DailyLegendRunner(device, emit, stop, recover_connection=recover_connection, prepare_entry=lambda: prepare_task_entry(device, stop, emit))
        result = runner.run(resume_from=resume_legend_from) if resume_legend_from is not None else runner.run()
        device.context = dict(target=device.target, event=device.event, target_verified=device.target_verified)
    else:
        from core.daily_tasks.live import DailyDevice
        from core.daily_tasks.runner import DailyTasksRunner
        daily_output = Path(resume_activities_from).parent / ('activities-resume-' + str(time.time_ns())) if resume_activities_from is not None else output
        daily_output.mkdir(parents=True, exist_ok=True)
        device = DailyDevice(endpoint, adb_path, daily_output)
        device.connect()
        if resume_activities_from is None:
            prepare_task_entry(device, stop, emit)
        runner = DailyTasksRunner(device, emit, stop)
        reward_resume_kwargs = {'verify_resume_account': verify_restart_account} if task == 'daily_rewards' and resume_activities_from is not None and (verify_restart_account is not None) else {}
        result = runner.cleanup() if task == 'cleanup' else runner.run(races=task != 'daily_rewards' and options['races'], rewards=task == 'daily_rewards', resume_from=resume_activities_from, **reward_resume_kwargs)
        if resume_activities_from is not None:
            (daily_output / 'context.json').write_text(json.dumps(device.context, ensure_ascii=False, indent=2), encoding='utf8')
            result.setdefault('daily_output_dir', str(daily_output))
    # The champions runner owns its context. A failed resume may have no
    # device context at all and must not overwrite the saved book.
    if task != 'champions_race' or resume_champions_race_from != output:
        (output / 'context.json').write_text(json.dumps(device.context, ensure_ascii=False, indent=2), encoding='utf8')
    return result

class CurrentAccountBackend:
    """Internal adapter; distributed preview never enables this live route.

    active.json prevents overlapping MFA calls, not new requests after finished failures.
    The outer run additionally uses the UMAA/Pacer OS device lease. Unmodified
    external controllers are still checked separately and are not claimed locked.
    """

    def __init__(self, output_root, *, endpoint=_public_endpoint(), adb_path='', skill_database=None, live_enabled=False, executor=execute_current, device_check=check_device_idle, account_number=None):
        self.root = Path(output_root)
        self.endpoint, self.adb_path = (endpoint, adb_path)
        self.skill_database, self.live_enabled = (skill_database, live_enabled)
        self.executor = executor
        self.device_check = device_check
        self.account_number = account_number

    def run(self, task, options, emit, stop, *, execute=False):
        from core.device_occupancy import DeviceBusy, hold
        from contextlib import nullcontext
        from core.screenshot_retention import ScreenshotSession
        scope = hold(_public_lock_root(), self.endpoint, 'umaa_daily') if execute and self.live_enabled and (self.endpoint == _public_endpoint()) else nullcontext()
        try:
            with scope, ScreenshotSession() as screenshots:
                result = self._run(task, options, emit, stop, execute=execute)
                screenshots.finish(result, complete=result.get('game_task_complete') is True)
        except DeviceBusy as error:
            return dict(kind=task, ok=False, game_task_complete=False, reason='device_busy', device_actions=0, device_owner=error.owner)
        if task == 'harvest' and execute and result.get('game_task_complete') is True:
            from desktop.umaa_seed_cycle import notify_harvest_factors
            notify_harvest_factors(result, options.get('preset'))
        return result

    def _run(self, task, options, emit, stop, *, execute=False):
        base = dict(kind=task, ok=False, game_task_complete=False, current_account_only=True)
        validation_stage = 'options_validation'
        try:
            options = validate_options(task, options)
            if task == 'daily_legend':
                validation_stage = 'asset_validation'
                from core.daily_legend.catalog import NAMES
                from core.daily_legend.listing import template
                for number in {options['opponent_number'], *range(1, len(NAMES) + 1, 3)}:
                    template(number)
        except (ValueError, RuntimeError) as error:
            if validation_stage == 'options_validation' and (not isinstance(error, ValueError)) or (validation_stage == 'asset_validation' and str(error) != 'daily_legend_template_missing'):
                raise
            try:
                from core.action_recovery import exception_details
                diagnostic = exception_details(error)
            except Exception:
                diagnostic = dict(error_type=type(error).__name__, error='exception_details_unavailable', traceback='')
            message = '传奇对手模板资源不可用，本项未执行' if validation_stage == 'asset_validation' else '请先选择每日传奇对手' if task == 'daily_legend' and diagnostic.get('error') == 'daily_legend_opponent_invalid' else '本项任务配置无效，请检查设置'
            result = dict(base, **diagnostic, reason='task_assets_invalid' if validation_stage == 'asset_validation' else 'task_options_invalid', failure_stage=validation_stage, configuration_message=message, device_actions=0, device_action_count_complete=True)
            try:
                emit(dict(type='error', message=message, reason=result['reason']))
            except Exception as diagnostic_error:
                _logger.debug("Could not emit the task configuration error (%s)", type(diagnostic_error).__name__)
            return result
        if stop.is_set():
            return {**base, 'reason': 'operator_stop', 'device_actions': 0}
        if not execute:
            emit(dict(type='progress', message='[预演] ' + json.dumps(options, ensure_ascii=False)))
            return {**base, 'ok': True, 'dry_run': True, 'device_actions': 0, 'reason': 'dry_run_plan_only', 'options': options, 'stop_queue': task == 'harvest' and options.get('return_home') is True}
        if self.live_enabled is not True:
            return {**base, 'reason': 'mfa_live_not_enabled', 'device_actions': 0}
        if self.endpoint != _public_endpoint():
            return {**base, 'reason': 'device_endpoint_not_allowed', 'device_actions': 0}
        if task == 'harvest' and options['learn_skills'] and (not (self.skill_database and Path(self.skill_database).is_file())):
            return {**base, 'reason': 'external_skill_database_missing', 'device_actions': 0}
        try:
            self.device_check()
        except RuntimeError as error:
            return {**base, 'reason': str(error), 'device_actions': 0}
        self.root.mkdir(parents=True, exist_ok=True)
        release_retryable_attempt(self.root, self.endpoint, request_task=task, request_options=options)
        try:
            loh_source = None
            if task == 'loh':
                from desktop.mfa_loh import active_source
                loh_source = active_source(self.root, options, self.endpoint)
            strongest_source = None
            if task == 'strongest_team':
                from desktop.mfa_strongest_team import active_source as team_active_source
                strongest_source=team_active_source(self.root,options,self.endpoint)
            carnival_source = None
            if task == 'racing_carnival':
                from desktop.mfa_racing_carnival import active_source as carnival_active_source
                carnival_source = carnival_active_source(self.root, options, self.endpoint)
            monthly_source = None
            if task == 'monthly_match':
                from desktop.mfa_monthly_match import active_source as monthly_active_source
                monthly_source = monthly_active_source(self.root, options, self.endpoint)
            guild_source = None
            if task == 'guild_daily':
                from desktop.mfa_guild_daily import active_source as guild_active_source
                guild_source = guild_active_source(self.root, options, self.endpoint)
        except RuntimeError as error:
            if (self.root / 'active.json').is_file():
                return {**base, **blocked(self.root), 'pending': True, 'resume_reason': str(error)}
            return {**base, 'reason': str(error), 'pending': True, 'device_actions': 0}
        race_source = champions_source(self.root, options, self.endpoint, validate_options) if task == 'champions_race' else None
        owner_source = race_source or carnival_source or monthly_source or strongest_source or loh_source or guild_source
        output = owner_source or self.root / str(time.time_ns()) / task
        active = self.root / 'active.json'
        if owner_source is None:
            try:
                with active.open('x', encoding='utf8') as stream:
                    json.dump(dict(task=task, endpoint=self.endpoint, output=str(output), options=options), stream)
            except FileExistsError:
                return {**base, **blocked(self.root)}
        elif (output / 'backend_result.json').is_file():
            (output / ('previous-result-' + str(time.time_ns()) + '.json')).write_bytes((output / 'backend_result.json').read_bytes())
        output.mkdir(parents=True, exist_ok=owner_source is not None)
        if (race_source is not None or monthly_source is not None) and (output/'adapter_result.json').is_file():
            (output / ('previous-adapter-' + str(time.time_ns()) + '.json')).write_bytes((output/'adapter_result.json').read_bytes())
        from contextlib import nullcontext
        from core.passive_popup_runtime import PassivePopupSession
        popup_scope = PassivePopupSession(self.endpoint, stop) if task != 'batch' else nullcontext()
        try:
            with popup_scope as popups:
                resume_options = {'resume_loh_from': loh_source} if loh_source is not None else {}
                if strongest_source is not None:
                    resume_options['resume_strongest_team_from']=strongest_source
                if carnival_source is not None:
                    resume_options['resume_racing_carnival_from'] = carnival_source
                if monthly_source is not None:
                    resume_options['resume_monthly_match_from'] = monthly_source
                if guild_source is not None:
                    resume_options['resume_guild_from'] = guild_source
                if race_source is not None:
                    resume_options['resume_champions_race_from'] = race_source
                result = self.executor(task, options, endpoint=self.endpoint, adb_path=self.adb_path, output=output, skill_database=self.skill_database, emit=emit, stop=stop, **resume_options)
                if popups is not None:
                    popups.annotate(result)
            (output / 'backend_result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
            complete = result.get('ok') is True and (not result.get('dry_run')) and (not stop.is_set())
            accepted_skip = False
            if task == 'harvest':
                expected = 'harvest_and_formation_home_verified' if options['update_team'] else 'harvest_home_verified'
                observed = result.get('last_observation', {})
                complete = complete and result.get('reason') == expected and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
                if result.get('skipped') is True and result.get('reason') == 'harvest_empty_home_verified':
                    complete = result.get('ok') is True and (not stop.is_set()) and (not result.get('dry_run')) and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
            elif task == 'plant':
                observed = result.get('last_observation', {})
                complete = complete and result.get('reason') in ('started_home_verified', 'existing_training_preserved') and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
            elif task == 'story_event':
                from core.story_event.cycle import no_reward_activity_verified
                accepted_skip=complete and no_reward_activity_verified(result,self.endpoint)
                observed = result.get('last_observation', {})
                complete = complete and (not result.get('skipped')) and (result.get('reason') == 'event_home_verified') and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
                if result.get('activity_cycle_version') == 1:
                    complete = complete and result.get('carousel_scan', {}).get('complete') is True and (not result.get('carousel_scan', {}).get('unrecognized_slots') and bool(result.get('events')) and all((event.get('ok') is True for event in result['events'].values())) and (not result.get('pending')))
            elif task == 'daily_rewards':
                observed = result.get('last_observation', {})
                complete = complete and result.get('reason') == 'daily_rewards_home_verified' and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
            elif task == 'cleanup':
                observed = result.get('last_observation', {})
                complete = complete and result.get('reason') == 'account_cleanup_home_verified' and (observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
            elif task == 'champions_registration':
                from core.event_menu import unavailable
                accepted_skip=(complete and result.get('skipped') is True and result.get('skip_verified') is True
                    and result.get('reason')=='champions_registration_closed_home_verified'
                    and result.get('pending') is False and not result.get('resumed_from')
                    and not result.get('registration') and not result.get('already_registered')
                    and (result.get('last_observation')or{}).get('page')=='home'
                    and (result.get('last_observation')or{}).get('endpoint')==self.endpoint
                    and (result.get('action_outcome')or{}).get('execution_status')!='uncertain'
                    and unavailable(result.get('unavailable_observation')or{},'champions',self.endpoint))
                observed = result.get('last_observation', {})
                registration = result.get('registration') or {}
                complete = complete and result.get('reason') == 'champions_registration_home_verified' and (result.get('pending') is False and (registration.get('division') == options['division'] or (options.get('preserve_existing') is True and result.get('already_registered') is True and (registration.get('division') in {'intermediate', 'advanced'}))) and (bool(registration.get('period')) or registration.get('identity_basis') == 'visible_registered_league') and bool(registration.get('frame_sha256')) and (registration.get('endpoint') == self.endpoint) and (observed.get('page') == 'home') and (observed.get('endpoint') == self.endpoint))
            elif task == 'champions_race':
                observed = result.get('last_observation', {})
                finished = result.get('completed_rounds')
                if race_source is not None:
                    settled = (result.get('reason') == 'champions_pending_round_home_verified'
                               and result.get('resumed_pending_round') is True and type(finished) is int
                               and 1 <= finished <= options['rounds'])
                else:
                    settled = (type(finished) is int and 0 <= finished <= 4 and
                               (result.get('reason') in {'champions_race_home_verified', 'champions_race_available_entries_finished'}
                                and (finished >= options['rounds'] or
                                     (result.get('reason') == 'champions_race_available_entries_finished'
                                      and result.get('skipped') is True and result.get('limit_reason') == 'free_tickets_exhausted'))))
                complete = (complete and settled and result.get('pending') is False and result.get('pending_matches') == 0
                            and observed.get('page') == 'home' and observed.get('endpoint') == self.endpoint)
            elif task == 'strongest_team':
                from desktop.mfa_strongest_team import classify as classify_team
                proof=classify_team(result,self.endpoint)
                complete=complete and proof['game_task_complete']
                accepted_skip=proof['skip_verified']
                result.update(proof)
            elif task == 'racing_carnival':
                from desktop.mfa_racing_carnival import classify as classify_carnival
                proof = classify_carnival(result, self.endpoint)
                complete = complete and proof['game_task_complete']
                accepted_skip = proof['skip_verified']
                result.update(proof)
            elif task == 'monthly_match':
                from desktop.mfa_monthly_match import classify as classify_monthly
                proof = classify_monthly(result, self.endpoint, options)
                accepted_skip = complete and proof['skip_verified']
                complete = complete and proof['game_task_complete']
                result['kind'] = task
                result['skipped'] = accepted_skip
                if not (complete or accepted_skip) and result.get('ok') is True:
                    result.update(reason='monthly_match_receipt_invalid', pending=True)
            elif task == 'free_gacha':
                observed = result.get('last_observation', {})
                complete = complete and not result.get('pending') and (observed.get('page') == 'home') and (observed.get('endpoint') == self.endpoint)
            elif task == 'guild_daily':
                from desktop.mfa_guild_daily import classify as classify_guild
                guild_receipt = classify_guild(result, self.endpoint)
                complete = complete and guild_receipt['game_task_complete']
                accepted_skip = guild_receipt['skip_verified']
                result.update(guild_receipt)
            elif task == 'loh':
                from desktop.mfa_loh import classify
                loh_receipt = classify(result, self.endpoint)
                complete = complete and loh_receipt['game_task_complete']
                accepted_skip = loh_receipt['skip_verified']
                result.update(loh_receipt)
            elif task == 'limited_legend':
                from core.limited_legend.completion import completion_verified
                complete = complete and completion_verified(result, self.endpoint)
            elif task == 'daily_legend':
                observed = result.get('last_observation', {})
                complete = complete and result.get('reason') in ('all_remaining_finished', 'no_remaining_tickets') and (result.get('tickets_after') == 0 and (not result.get('pending')) and (observed.get('page') == 'home') and (observed.get('endpoint') == self.endpoint))
            if race_source is None and task in {'limited_legend', 'champions_race'} and (not stop.is_set()) and (not result.get('dry_run')):
                from core.event_menu import skipped_result_verified
                accepted_skip = skipped_result_verified(result, task, self.endpoint)
                if task == 'limited_legend':
                    accepted_skip = accepted_skip and bool(options.get('skip_when_unavailable', True))
            if task in ('harvest', 'plant') and result.get('ordinary_career_preserved'):
                from core.autonomous_training.runner import ordinary_skip_verified
                complete = False
                accepted_skip = not stop.is_set() and ordinary_skip_verified(result, self.endpoint)
            result = {**base, **result, 'ok': bool(complete or accepted_skip), 'game_task_complete': bool(complete), 'skip_verified': bool(accepted_skip), 'output_dir': str(output)}
            if stop.is_set():
                result['reason'] = 'operator_stop'
            elif not complete and result.get('ok') is False and (not result.get('reason')):
                result['reason'] = 'mfa_completion_not_verified'
            if task == 'harvest' and complete:
                result['stop_queue'] = options['return_home']
        except Exception as error:
            entry_failure = isinstance(error, RuntimeError) and str(error).startswith(
                ('task_entry_page_unverified:', 'return_home_', 'unsupported_resolution:')
            )
            try:
                from core.action_recovery import exception_details
                diagnostic = exception_details(error)
            except Exception:
                diagnostic = dict(error_type=type(error).__name__, error='exception_details_unavailable', traceback='')
            result = {**base, **failure_details(error), **diagnostic, 'reason': str(error) if entry_failure else 'mfa_backend_exception', 'output_dir': str(output), 'device_action_count_complete': False}
            if not entry_failure:
                try:
                    emit(dict(type='error', message=f"{task}: {result['error_type']}: {result['error']}", reason=result['reason'], error_type=result['error_type'], phase=(result.get('action_outcome') or {}).get('source_page')))
                except Exception as diagnostic_error:
                    _logger.debug("Could not emit the task failure event (%s)", type(diagnostic_error).__name__)
        if isinstance(popup_scope, PassivePopupSession):
            popup_scope.annotate(result)
            if popup_scope.failure:
                result.update(ok=False, game_task_complete=False, reason=popup_scope.failure)
        outcome = result.get('action_outcome', {})
        if outcome.get('decision') == 'pause_account':
            result.update(ok=False, game_task_complete=False, reason='account_connection_conflict')
        if outcome.get('execution_status') == 'uncertain':
            result['device_action_count_complete'] = False
        if task == 'limited_legend' and (not result.get('game_task_complete')) and (not (result.get('ok') and result.get('skip_verified'))):
            from core.limited_legend.recovery import navigation_only_failure
            result['pre_entry_verified'] = navigation_only_failure(result, output, self.endpoint)
            result['pending'] = not result['pre_entry_verified']
        if task in {'champions_registration', 'champions_race'} and not result.get('game_task_complete'):
            if race_source is not None:
                result['pending'] = True
            else:
                result.setdefault('pending', True)
        if task in {'loh', 'guild_daily', 'strongest_team', 'racing_carnival', 'monthly_match'}:
            result.setdefault('pending', True)
            if result.get('pending') or result.get('account_conflict') or stop.is_set():
                result['queue_continue'] = False
        result['retry_allowed'] = retryable_failure(task, result, output, self.endpoint)
        if isinstance(popup_scope, PassivePopupSession) and popup_scope.failure:
            result['retry_allowed'] = False
        (output / 'adapter_result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        if result['game_task_complete'] or (result.get('ok') and result.get('skip_verified')) or (task == 'loh' and result.get('queue_continue') is True):
            active.unlink()
        else:
            release_retryable_attempt(self.root, self.endpoint)
        return result
