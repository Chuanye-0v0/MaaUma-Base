"""Persistent graph adapter around existing career, probe and restart owners."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time

from core.auto_trainer.cut_farming import atomic_json, at_cutoff
from core.career_workflow import normalize, evaluate, ss_sieve_node, ace_cycle_node, cycle_sieve_config

from scripts.career_workflow_runtime_parts.state import (
    DOCUMENT, STATE, CONTEXT, SS_SIEVE_FAILURE, CONTINUATION_GATE_FAILURE, MEI_UNLOCK_FAILURE,
    TRAINING_FAILURE_RESTART, CLASSIC_ARC_LOSS_RESTART, read, WorkflowState, load_for_run, attach_attempt,
)
from scripts.career_workflow_runtime_parts.checkpoints import (
    sieve_source_matches, authorized_sieve_failure, authorized_continuation_restart,
    authorized_mei_unlock_restart, authorized_training_failure_restart,
    authorized_classic_arc_loss_restart,
    screening_node, screening_due, screening_terminal, checkpoint_restart_record,
    screening_signature, _file_sha256, _checkpoint_signatures, _matches_checkpoint_signatures,
    checkpoint_restart_permission, prepare_checkpoint_restart, checkpoint_restart_started,
    checkpoint_restart_finished,
)
from scripts.career_workflow_runtime_parts.execution import (
    continue_after_cut_report, run_career, _run_single_career, resume_checkpoint_restart,
    segment_disposition, finish_cut_state,
)


def cut_observed(ctx, result, provider, *, cutoff=False):
    store = getattr(getattr(ctx, 'continuation_runtime', None), 'store', None) or load_for_run(ctx.root)
    if store is None:
        return
    ctx.workflow_continue_found = False
    state = result.get('state', 'unknown')
    store.data.update(turn=ctx.progress['next_turn'], last_cut={
        'state': state, 'returned': result.get('returned') is True,
        'turn': ctx.progress['next_turn'], 'run_id': ctx.run_id,
        'source': result.get('source')})
    enhanced = screening_node(store)
    if enhanced is not None:
        store.data.pop('screening_recheck_cut', None)
        if state == 'present':
            store.data.update(cut_found=True, cut_found_run_id=ctx.run_id)
            ctx.workflow_continue_found = (result.get('returned') is True and
                (store.node['kind'] in {'continue_current', 'career'} or store.node['id'] == enhanced['id']))
        store.save()
        if result.get('returned') is True and checkpoint_restart_permission(store, ctx.root) is not None:
            return 'restart'
        # Let an active explicit screening plan decide absent/unknown results.
        # A restart still uses the original owner's fail-closed probe handling.
        return store.node['id'] == enhanced['id']
    if state == 'present':
        store.data['cut_found'] = True
        # A confirmed hit outranks subsequent screening criteria and cannot restart.
        cut=(store.node if store.node['kind']=='cut' else
            store.nodes.get(store.data.get('screening_node')))
        if cut and store.node['kind'] not in {'career', 'finish'}:
            store.data['active_node'] = cut['id']
            store.choose('matched', evidence={'cut_state': 'present'})
        ctx.workflow_continue_found = (store.node['kind'] in {'continue_current', 'career'}
                                      and result.get('returned') is True)
    elif state != 'absent' or not result.get('returned'):
        if store.node['kind'] == 'cut':
            waiting = store.node['id']
            store.choose('unknown', evidence={'cut_state': 'unknown'})
            store.data.update(waiting_on=waiting, status='waiting')
    elif cutoff and store.node['kind'] == 'cut':
        store.choose('not_matched', evidence={'cut_state': 'absent', 'deadline': True})
    store.save()


def _facts(ctx, provider):
    from scripts.larc_continuation_collect import base_facts
    facts = base_facts(ctx, provider)
    state = provider.get('state_context') or {}
    stats = state.get('current_stats') or {}
    facts.update({key: stats.get(key) for key in ('speed', 'stamina', 'power', 'guts', 'wisdom', 'skill_pt')})
    values = [stats.get(key) for key in ('speed', 'stamina', 'power', 'guts', 'wisdom')]
    facts.update(vitality=state.get('vitality'), remaining_turns=state.get('remaining_turns'),
                 stat_sum=sum(values) if all(type(v) in {int, float} for v in values) else None)
    period = provider.get('larc_period') or {}
    date = period.get('value') or {} if period.get('status') == 'verified' else {}
    from core.auto_trainer.larc_calendar import period_ordinal
    ordinal = period_ordinal(date)
    facts.update(calendar_year=date.get('year_index'), calendar_month=date.get('month'),
                 calendar_turn=ordinal + 1 if ordinal is not None else None)
    return facts


def checkpoint_due(timing, provider, data):
    period=provider.get('larc_period') or {}
    date=period.get('value') or {}
    if timing=='home':return True
    if timing=='cut_checkpoint':
        return (data.get('last_cut') or {}).get('turn')==data.get('turn')
    if period.get('status')!='verified':return False
    if timing=='junior':
        return (date.get('year_index',0)>1 or
            (date.get('year_index'),date.get('month'),date.get('half'))==(1,12,'second'))
    return (date.get('year_index',0)>=2 and (data.get('inheritance_seen')
        or date.get('year_index',0)>2 or date.get('month',0)>=5))


def apply_policy(ctx, store, node):
    policy_id=node.get('policy',store.data.get('active_policy','default'))
    key=(ctx.run_id,node['id'],policy_id)
    policy=store.document['policies'][policy_id]
    phase=(node['kind'] if node['kind'] in {'cut','career'} else store.data.get('active_task',
        'cut' if any(row['kind']=='cut' for row in store.nodes.values()) else 'career'))
    options=policy.get('cut_options' if phase=='cut' else 'career_options',{})
    # The cut attempt has no terminal setting of its own. Keep the manual
    # finish choice of the bound career on both the transfer and a later resume.
    if phase == 'career' and options.get('terminal_skills') is False:
        ctx.terminal_skill_enabled=False
    # A transition to an unconfigured phase revokes any previous policy's
    # spend authorization. Resume uses the frozen document, never UI defaults.
    ctx.factor_plan = None
    if phase == 'career' and 'factor_plan' in options and getattr(ctx, 'terminal_skill_enabled', False):
        from core.larc_factor_plan import automatic_factor_plan
        ctx.factor_plan = automatic_factor_plan(options)
    if tuple(store.data.get('applied_policy',[]))==key:return
    goal=read(Path(ctx.root)/'goal.json')
    if goal:
        from core.auto_trainer.run_support_profile import freeze_declaration
        if 'support_profile' in options:ctx.support_profile=freeze_declaration(ctx.root,ctx.run_id,options['support_profile'])
        from scripts.larc_panel_setup import parse_targets,parse_strategy_options
        from core.auto_trainer.config import UGParentGoal,load_goal_config,validate_goal_config
        from core.auto_trainer.larc_policy import normalize_larc_policy
        from core.auto_trainer.larc_user_preferences import normalize as preferences
        if 'targets' in options:goal['target_stats']=parse_targets(options['targets'])
        if 'failure_limit' in options:
            _,goal['training_failure_rate_limit']=parse_strategy_options(options.get('strategy','baseline'),options['failure_limit'])
        # A null template uses the policy already frozen in this run.
        if options.get('larc_policy') is not None:
            supplied = options['larc_policy']
            policy = normalize_larc_policy(supplied, phase)
            saved = goal.get('larc_policy') or {}
            if policy.get('revision') == saved.get('revision') in ('1.9.5', '1.9.6', '1.9.7', '1.9.8', '1.9.9', '1.9.10', '1.9.11', '1.9.12', '2.0', '2.1', '2.2'):
                # Keep defaults already frozen by the ordinary Goal factory
                # when applying the same revision's unmaterialized UI snapshot.
                for key in ('year1_cycle_opportunity_enabled', 'after_target_credit'):
                    if key not in supplied and key in saved:
                        policy[key] = deepcopy(saved[key])
                policy['attribute_weights'] = {**saved.get('attribute_weights', {}),
                                               **policy.get('attribute_weights', {})}
            goal['larc_policy'] = policy
        configured=options.get('decision_preferences',(options.get('cut') or {}).get('decision_preferences'))
        if configured is not None:
            policy = goal.setdefault('larc_policy', {})
            inherited = policy.get('decision_preferences') or {}
            policy['decision_preferences'] = preferences({**inherited, **configured})
        configured_events=options.get('event_preferences',(options.get('cut') or {}).get('event_preferences'))
        if configured_events is not None:
            from core.auto_trainer.larc_event_library import normalize_preferences as normalize_event_preferences
            goal['event_preferences']=normalize_event_preferences(configured_events)
        if options.get('race_retry') is not None:
            from core.auto_trainer.race_retry_budget import normalize as normalize_retry
            goal['race_retry']=normalize_retry(options['race_retry'])
        if 'running_style' in options:
            from core.auto_trainer.larc_custom_race_catalog import normalize_running_style
            goal['running_style']=normalize_running_style(options.get('running_style'))
        if 'race_running_styles' in options:
            from core.auto_trainer.larc_custom_race_catalog import normalize_race_running_styles
            goal['race_running_styles']=normalize_race_running_styles(options.get('race_running_styles'))
        if phase=='career' and 'custom_races' in options:
            from core.auto_trainer.larc_custom_race_catalog import normalize_custom_races
            goal['custom_races']=normalize_custom_races(options.get('custom_races'))
        from core.shared_skill_list import bind_workflow_skills
        bind_workflow_skills(goal, options, phase)
        validate_goal_config(UGParentGoal.from_dict(goal))
        atomic_json(Path(ctx.root)/'goal.json',goal)
        ctx.goal=load_goal_config(Path(ctx.root)/'goal.json')
        if phase=='career' and 'manual_handoff' in options:
            from core.auto_trainer.larc_manual_handoff import apply_workflow_options
            apply_workflow_options(ctx.root,options['manual_handoff'],
                request_id='workflow:'+':'.join(str(v) for v in key))
        from core.auto_trainer.runtime_control import current
        control=current()
        if control is not None:
            control.ss_planning_horizon=(goal.get('larc_policy') or {}).get('ss_planning_horizon',
                'junior_cutoff_discard' if phase=='cut' else 'full_career')
    store.data.update(active_policy=policy_id,applied_policy=list(key),active_task=phase)
    store.save()


class WorkflowRuntime:
    def __init__(self, ctx, store, *, inspect=None, notify=None):
        self.ctx, self.store, self.path = ctx, store, store.root / STATE
        self.state = store.data
        self._direct_monitor = None
        if store.document.get('template_id') == 'direct_career':
            # Older runs saved an empty observe-only file over the real policy.
            # The bound workflow still has the user-selected rules for this batch.
            cfg = store.direct_continuation()
            if cfg['enabled']:
                from scripts.larc_continuation_runtime import ContinuationRuntime
                self._direct_monitor = ContinuationRuntime(
                    ctx, cfg, inspect=inspect or getattr(ctx, '_continuation_inspect', None),
                    notify=notify or getattr(ctx, '_continuation_notify', None))
        self.sync_career_flow()

    def _cycle_continuation_runtime(self):
        if self._direct_monitor is not None:
            return self._direct_monitor
        if ss_sieve_node(self.store.document) is None and ace_cycle_node(self.store.document) is None:
            return None
        opt_path = Path(self.ctx.root) / 'session/larc_continuation_options.json'
        if not opt_path.is_file():
            return None
        saved = read(opt_path)
        if saved.get('run_session_id') != self.ctx.run_id:
            raise ValueError('continuation_options_run_mismatch')
        cfg = saved.get('config') or {}
        if not cfg.get('enabled'):
            return None
        from scripts.larc_continuation_runtime import ContinuationRuntime
        return ContinuationRuntime(
            self.ctx, cfg,
            inspect=getattr(self.ctx, '_continuation_inspect', None),
            notify=getattr(self.ctx, '_continuation_notify', None),
        )

    def sieve_checkpoint_due(self, checkpoint):
        node = ss_sieve_node(self.store.document) or ace_cycle_node(self.store.document)
        if (node is None or self.store.node['id'] != node['id'] or self.state.get('status') != 'running'
                or checkpoint not in {'pre_debut_end', 'year1_end'}):
            return None
        config = node['ss_sieve'] if 'ss_sieve' in node else (node.get('ace_cycle') or {}).get('ss_sieve')
        if not config:
            return None
        if checkpoint == 'pre_debut_end' and not config['pre_debut']:
            return None
        if checkpoint in self.state.get('ss_sieve_checks', {}).get(self.ctx.run_id, {}):
            return None
        return dict(config)

    def before_ss_sieve(self, checkpoint, evidence):
        config = self.sieve_checkpoint_due(checkpoint)
        if config is None:
            return {}
        from core.auto_trainer.larc_ss_sieve import decide, needs_ready_count
        evidence = evidence if isinstance(evidence, dict) else {}
        root = Path(self.ctx.root).resolve()
        turn = self.ctx.progress['next_turn']
        endpoint = self.state['endpoint']
        source = evidence.get('source')
        ready = evidence.get('ready_count')
        count = evidence.get('full5_ss')
        period = evidence.get('period')
        period = period if isinstance(period, dict) else {}
        date = period.get('value')
        date = date if isinstance(date, dict) else {}
        if checkpoint == 'pre_debut_end':
            page_matches = (evidence.get('page_kind') == 'race_day' and date.get('pre_debut') is True
                            and evidence.get('target_id') == 'participate_in_debut_race')
        else:
            page_matches = (evidence.get('page_kind') == 'training_home'
                            and (date.get('year_index'), date.get('month'), date.get('half')) == (2, 1, 'first'))
        bound = (evidence.get('schema_version') == 'larc.ss_sieve_evidence.v1'
                 and evidence.get('checkpoint') == checkpoint and evidence.get('run_id') == self.ctx.run_id
                 and evidence.get('turn') == turn and evidence.get('endpoint') == endpoint
                 and page_matches and period.get('status') == 'verified' and isinstance(source, dict)
                 and period.get('source_frame_sha256') == source.get('sha256')
                 and sieve_source_matches(source, root, turn))
        ready_source = evidence.get('ready_source') if needs_ready_count(checkpoint, count, config) else None
        if not sieve_source_matches(ready_source, root, turn):
            ready, ready_source = None, None
        if bound:
            decision = decide(checkpoint=checkpoint, full5_ss=count, ready_count=ready, config=config)
        else:
            decision = {'decision': 'continue', 'known': False, 'reason': 'checkpoint_source_unverified'}
        packet = {**decision, 'checkpoint': checkpoint, 'run_id': self.ctx.run_id, 'turn': turn,
                  'endpoint': endpoint, 'turn_consumed': False, 'full5_ss': count, 'ready_count': ready,
                  'source': source if bound else None, 'ready_source': ready_source if bound else None,
                  'evidence_reason': evidence.get('evidence_reason')}
        self.state.setdefault('ss_sieve_checks', {}).setdefault(self.ctx.run_id, {})[checkpoint] = packet
        try:
            self.store.save()
        except OSError:
            # Without a persisted decision there is no abandonment authority.
            self.state['ss_sieve_record_error'] = 'checkpoint_record_unavailable'
            return {}
        if packet['known'] is True and packet['decision'] == 'screen_out':
            return {'stop_reason': SS_SIEVE_FAILURE, 'ss_sieve': packet}
        return {}

    def observe_report(self, report):
        cont = self._cycle_continuation_runtime()
        if cont is not None:
            cont.observe_report(report)
        def seen(value):
            if isinstance(value, dict):
                if value.get('performed') is True and (value.get('decision') or {}).get('reason') == 'inheritance_factor_confirm':
                    return True
                return any(seen(item) for item in value.values())
            return isinstance(value, list) and any(seen(item) for item in value)
        if seen(report):
            self.state['inheritance_seen'] = True
            self.store.save()

    def can_continue_junior(self):
        return (self.store.node['kind'] == 'cut' and screening_node(self.store) is not None
            or self.store.node['kind'] not in {'cut', 'restart'} or self.state.get('status') == 'manual_career')

    def sync_career_flow(self, period=None):
        if ss_sieve_node(self.store.document) is not None or ace_cycle_node(self.store.document) is not None:
            # The ordinary attempt already froze its full Goal and policy.
            self.state.update(active_task='career', owner_phase='career', career_flow='full_career')
            return True
        full = self.can_continue_junior()
        hook = getattr(self.ctx, 'cut_farming_hook', None)
        if hook is not None:
            if self.store.node['kind']=='cut' and self.state.get('owner_phase')!='cut':
                hook.pending=True;hook.pending_reasons.add('initial')
            hook.continuation_flow = full
        if self.store.node['kind']=='cut':
            self.state['screening_node']=self.store.node['id']
        if self.store.node['kind'] in {'career','cut','condition'}:
            apply_policy(self.ctx,self.store,self.store.node)
        self.state['owner_phase']=self.store.node['kind']
        self.state['career_flow'] = 'full_career' if full else 'cut_screening'
        return full

    def _resume_pending(self):
        if self.state.get('status') == 'waiting' and self.state.get('waiting_on'):
            self.state.update(active_node=self.state.pop('waiting_on'), status='running')
            if self.store.node['kind'] == 'cut' and screening_node(self.store) is not None:
                self.state['screening_recheck_cut'] = True
            self.store.save()
            return {'status': 'reobserve'}
        return None

    def _screening_home(self, node, source, provider, output):
        plan = node['screening']['checkpoints']
        key = self.ctx.run_id + ':' + node['id']
        entry = self.state.setdefault('screening', {}).setdefault(key,
            {'run_id': self.ctx.run_id, 'node_id': node['id'], 'cursor': 0, 'checks': {}})
        if entry['cursor'] >= len(plan):
            return {'status': 'not_due'}
        point = plan[entry['cursor']]
        due = screening_due(point, provider, self.state)
        if due is False:
            self.store.save()
            return {'status': 'not_due', 'checkpoint_id': point['id']}
        rows = next(iter(point['when'].values()))
        cut = self.state.get('last_cut') or {}
        known_found = self.state.get('cut_found') and self.state.get('cut_found_run_id', self.state.get('run_id')) == self.ctx.run_id
        needs_cut = point['check_at'] == 'cut_checkpoint' or any(row['kind'] == 'cut_present' for row in rows)
        fresh = (cut.get('run_id') == self.ctx.run_id and cut.get('turn') == self.ctx.progress['next_turn']
                 and cut.get('returned') is True and not self.state.get('screening_recheck_cut'))
        if due is True and needs_cut and not known_found and not fresh:
            hook = getattr(self.ctx, 'cut_farming_hook', None)
            if hook is not None:
                hook.pending = True; hook.pending_reasons.add('continuation_restart')
                self.store.save()
                return {'status': 'reobserve', 'checkpoint_id': point['id']}
        refresh = None
        if due is True:
            from scripts.larc_continuation_collect import refresh_checkpoint_stats
            source, provider, refresh = refresh_checkpoint_stats(self.ctx, source, provider, output, rows)
        facts = _facts(self.ctx, provider)
        facts['cut_state'] = 'present' if known_found else (cut.get('state') if fresh else 'unknown')
        collected_source, collected_provider, visited = source, provider, False
        failure = None
        if due is None:
            failure = 'screening_calendar_unknown'
        elif refresh and refresh['status'] == 'turn_changed':
            failure = 'checkpoint_stats_' + refresh['status']
        else:
            visited = bool(refresh and refresh['status'] == 'recovered')
            from core.auto_trainer.larc_continuation import defaults, KINDS
            from scripts.larc_continuation_collect import inspect_node
            config = defaults(); config['enabled'] = True
            config['junior']['mode'] = config['inheritance']['mode'] = 'observe'
            config['junior']['conditions'] = [row for row in rows if row['kind'] in KINDS]
            for row in rows:
                if row['kind'] == 'skill_count_min':
                    config['inheritance']['skills'].extend(row['skills'])
                elif row['kind'] == 'distance_min':
                    config['inheritance']['distances'][row['distance']] = row['rank']
            junior = any(row['kind'] in {'supporter_points_min', 'bond_ready_min', 'bond_card_min', 'friend_outing_unlocked'} for row in rows)
            inheritance = bool(config['inheritance']['skills'] or config['inheritance']['distances'])
            jobs = []
            if junior:
                jobs.append(('junior', {'supporter_points', 'friend_outing_unlocked', 'supports', 'support_profile_complete'}))
            if inheritance:
                jobs.append(('inheritance', {'skills', 'skills_complete', 'skills_abstentions', 'skills_unresolved_count', 'distances'}))
            for timing, keys in jobs:
                try:
                    collected = inspect_node(self.ctx, timing, collected_source, collected_provider,
                        Path(output) / point['id'] / timing, config)
                except (OSError, ValueError) as error:
                    failure = str(error) or type(error).__name__; break
                if not collected.get('ok'):
                    failure = collected.get('reason', 'screening_inspection_unknown'); break
                facts.update({k: v for k, v in collected['facts'].items() if k in keys})
                collected_source = collected.get('source', collected_source)
                collected_provider = collected.get('provider', collected_provider)
                visited = visited or collected.get('visited') is True
                if visited and (not collected_source or collected_provider.get('valid_for_training') is not True):
                    failure = 'screening_return_menu_unverified'; break
        result = ({'outcome': 'unknown', 'reason': failure, 'conditions': []} if failure
                  else evaluate(point, facts))
        if refresh:
            result['stat_refresh'] = refresh
        result.update(checkpoint_id=point['id'], check_at=point['check_at'],
            planned_game_date=deepcopy(point.get('game_date')) if point['check_at'] == 'game_date' else None,
            actual_game_date=deepcopy((provider.get('larc_period') or {}).get('value')),
            run_id=self.ctx.run_id, turn=self.ctx.progress['next_turn'], source=collected_source,
            normal_home_verified=collected_provider.get('valid_for_training') is True)
        field = 'on_pass' if result['outcome'] == 'matched' else 'on_fail'
        default = ('next_checkpoint' if entry['cursor'] + 1 < len(plan) else 'matched_branch') if field == 'on_pass' else 'not_matched_branch'
        action = point.get(field, default) if result['outcome'] != 'unknown' else 'hold'
        result.update(action=action, action_explicit=field in point and result['outcome'] != 'unknown')
        entry['checks'][point['id']] = deepcopy(result)
        self.state['last_result'] = deepcopy(result)
        self.state.setdefault('screening_receipts', []).append(deepcopy(result))
        if result['outcome'] != 'unknown' and action == 'next_checkpoint':
            entry['cursor'] += 1
            if entry['cursor'] < len(plan):
                self.store.save()
                return ({'status': 'reobserve', 'source': collected_source, 'checkpoint_id': point['id']}
                        if visited else {'status': 'screening_next'})
            action = 'hold'
            result['hold_reason'] = 'screening_no_next_checkpoint'
        if result['outcome'] != 'unknown' and action == 'hold':
            entry.update(selected_action='hold', hold_reason=result.get('hold_reason', 'screening_checkpoint_hold'))
            self.state.update(active_node=self.store.edges[(node['id'], 'unknown')], status='preserved',
                preservation_reason=entry['hold_reason'])
            self.state.pop('waiting_on', None)
            self.store.save()
            return {'status': 'screening_advanced'}
        branch = 'matched' if action == 'matched_branch' else 'not_matched' if action == 'not_matched_branch' else 'unknown'
        if branch == 'matched':
            entry['cursor'] += 1
        entry['selected_outcome'] = branch
        if branch == 'not_matched' and point.get('on_fail') == 'not_matched_branch' and result['outcome'] == 'not_matched':
            target = self.store.nodes[self.store.edges[(node['id'], 'not_matched')]]
            if target['kind'] == 'restart':
                self.state['checkpoint_restart'] = {'id': key + ':' + point['id'] + ':' + str(self.ctx.progress['next_turn']),
                    'run_id': self.ctx.run_id, 'screen_id': node['id'], 'checkpoint_id': point['id'],
                    'turn': self.ctx.progress['next_turn'], 'status': 'requested',
                    **_checkpoint_signatures(self.store.document, point)}
        self.store.choose(branch, evidence=result)
        if result['outcome'] == 'unknown':
            self.state.update(waiting_on=node['id'], status='waiting')
        self.store.save(); self.sync_career_flow()
        if visited:
            return {'status': 'reobserve', 'source': collected_source}
        return {'status': 'screening_advanced'}

    def before_home(self, source, provider, output):
        if self.state.get('status') == 'manual_career':
            return {'status': 'not_due'}
        self.state['turn'] = self.ctx.progress['next_turn']
        node = self.store.node
        kind = node['kind']
        changed_node=False
        if kind == 'cut' and screening_node(self.store) is not None:
            for _ in range(len(node['screening']['checkpoints']) + 1):
                value = self._screening_home(node, source, provider, output)
                if value['status'] != 'screening_next':
                    break
            if value['status'] != 'screening_advanced':
                return value
            node, kind, changed_node = self.store.node, self.store.node['kind'], True
        if kind=='career':
            cont = self._cycle_continuation_runtime()
            if cont is not None:
                outcome = cont.before_home(source, provider, output)
                if outcome.get('stop_reason') == CONTINUATION_GATE_FAILURE and isinstance(outcome.get('ace_continuation'), dict):
                    pkt = outcome['ace_continuation']
                    self.state.setdefault('ace_continuation_checks', {}).setdefault(self.ctx.run_id, {})[pkt['node']] = pkt
                    self.store.save()
                    return outcome
                if outcome.get('status') != 'not_due':
                    return outcome
            target=self.store.nodes[self.store.edges[(node['id'],'completed')]]
            checked_now=any(row['node']==node['id'] and row['outcome']=='completed'
                and row.get('run_id')==self.ctx.run_id and row.get('turn')==self.ctx.progress['next_turn']
                and (row.get('evidence') or {}).get('checkpoint_reached')
                for row in self.state['branches'])
            if target['kind']=='condition' and not checked_now and checkpoint_due(target['check_at'],provider,self.state):
                self.store.choose('completed',evidence={'checkpoint_reached':target['check_at'],
                    'career_complete':False})
                node,kind=self.store.node,self.store.node['kind']
        if kind == 'condition':
            timing = node['check_at']
            date = provider.get('larc_period', {}).get('value') or {}
            if not checkpoint_due(timing,provider,self.state):
                return {'status': 'not_due'}
            if any(row['kind']=='cut_present' for row in next(iter(node['when'].values()))):
                cut=self.state.get('last_cut') or {}
                if cut.get('run_id')!=self.ctx.run_id or cut.get('turn')!=self.ctx.progress['next_turn']:
                    hook=getattr(self.ctx,'cut_farming_hook',None)
                    if hook is not None:
                        hook.pending=True;hook.pending_reasons.add('continuation_restart')
                        return {'status':'reobserve'}
            historical_missing=timing=='junior' and date.get('year_index',0)>1
            refresh = None
            if not historical_missing:
                from scripts.larc_continuation_collect import refresh_checkpoint_stats
                source, provider, refresh = refresh_checkpoint_stats(
                    self.ctx, source, provider, output, next(iter(node['when'].values())))
            facts = _facts(self.ctx, provider)
            if refresh and refresh['status'] == 'turn_changed':
                self.state.update(status='waiting', waiting_on=node['id'],
                    last_result={'outcome': 'unknown', 'reason': 'checkpoint_stats_' + refresh['status'],
                                 'stat_refresh': refresh})
                self.store.save()
                return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
            if timing in {'junior', 'inheritance'} and not historical_missing:
                from core.auto_trainer.larc_continuation import defaults, KINDS
                from scripts.larc_continuation_collect import inspect_node
                config = defaults(); config['enabled'] = True
                config['junior']['mode'] = config['inheritance']['mode'] = 'observe'
                rows = next(iter(node['when'].values()))
                config['junior']['conditions'] = [row for row in rows if row['kind'] in KINDS]
                for row in rows:
                    if row['kind'] == 'skill_count_min':
                        config['inheritance']['skills'].extend(row.get('skills', []))
                    if row['kind'] == 'distance_min':
                        config['inheritance']['distances'][row['distance']] = row['rank']
                collected = inspect_node(self.ctx, timing, source, provider, Path(output), config)
                if collected.get('ok'):
                    facts.update(collected['facts'])
                else:
                    self.state.update(status='waiting', waiting_on=node['id'],
                        last_result={'outcome': 'unknown', 'reason': collected.get('reason')})
                    self.store.save()
                    return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
            result = ({'outcome':'unknown','reason':'junior_checkpoint_not_observed','conditions':[]}
                if historical_missing else evaluate(node, facts))
            if refresh:
                result['stat_refresh'] = refresh
            self.state['last_result'] = result
            self.store.choose(result['outcome'], evidence=result)
            changed_node=True
            if result['outcome'] == 'unknown':
                self.state.update(waiting_on=node['id'], status='waiting')
                self.store.save()
            node, kind = self.store.node, self.store.node['kind']
            self.sync_career_flow()
        if kind == 'restart':
            permission = checkpoint_restart_permission(self.store, self.ctx.root)
            if permission is not None:
                return {'status': 'failed', 'stop_reason': 'continuation_gate_failed', 'checkpoint_restart_id': permission['id']}
            if checkpoint_restart_record(self.store, self.ctx.root) is not None:
                return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
            cut = self.state.get('last_cut') or {}
            fresh_absent = (cut.get('state') == 'absent' and cut.get('returned') is True
                and cut.get('run_id') == self.ctx.run_id and cut.get('turn') == self.ctx.progress['next_turn'])
            hook = getattr(self.ctx, 'cut_farming_hook', None)
            if self.state.get('cut_found'):
                self.state.update(status='preserved', preservation_reason='confirmed_cut_screening_not_matched')
                self.store.save()
                return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
            if not fresh_absent:
                if hook is not None:
                    hook.pending = True; hook.pending_reasons.add('continuation_restart')
                    return {'status': 'reobserve'}
                return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
            return {'status': 'failed', 'stop_reason': 'continuation_gate_failed'}
        career_checkpoint=(kind=='career' and self.store.nodes[
            self.store.edges[(node['id'],'completed')]]['kind']=='condition')
        if kind=='continue_current' and getattr(self.ctx,'cut_farming_hook',None) is None:
            self.store.choose('next',evidence={'same_attempt':self.ctx.run_id,'new_attempt_created':False})
            self.sync_career_flow()
            return {'status':'reobserve'}
        if kind == 'continue_current' or (kind == 'career' and not career_checkpoint
                and getattr(self.ctx, 'cut_farming_hook', None) is not None):
            return {'status': 'handoff', 'stop_reason': 'continuation_handoff'}
        if kind=='cut':
            self.sync_career_flow()
            return ({'status':'reobserve'} if changed_node else {'status':'not_due'}) if getattr(self.ctx,'cut_farming_hook',None) is not None else {
                'status':'waiting','stop_reason':'continuation_hold'}
        if kind in {'hold', 'finish'}:
            if not (self.state.get('status') == 'waiting' and self.state.get('waiting_on')):
                self.state['status'] = 'preserved' if self.state.get('cut_found') else 'waiting'
            self.store.save()
            return {'status': 'waiting', 'stop_reason': 'continuation_hold'}
        return {'status': 'not_due'}
