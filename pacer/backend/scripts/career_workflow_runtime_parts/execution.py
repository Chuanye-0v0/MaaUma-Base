"""Run and resume careers under their existing workflow and cut owners."""
from copy import deepcopy
import logging
from pathlib import Path

from .state import DOCUMENT, WorkflowState, load_for_run, read
from .checkpoints import (
    checkpoint_restart_permission, checkpoint_restart_record, screening_node, screening_terminal,
)


def continue_after_cut_report(session, root, report, control, *, career_runner=None):
    from core.career_execution_guard import require_advanced, require_run
    require_advanced()
    require_run(root)
    if not (session.root / DOCUMENT).is_file():
        return None
    store = WorkflowState(session.root, endpoint=f'127.0.0.1:{session.config.device_port}')
    store.record_segment(report)
    screening_transfer = store.node['kind'] == 'cut' and screening_node(store) is not None
    if store.node['kind'] not in {'continue_current', 'career'} and not screening_transfer:
        if session.data.get('status') == 'found':
            store.data['status'] = 'preserved'; store.save()
        return None
    if report.get('stop_reason') not in {'cut_found', 'continuation_handoff'}:
        return None
    if control.stopping:
        return None
    if screening_transfer:
        proof = store.data.get('last_cut') or {}
        if (proof.get('state') != 'present' or proof.get('returned') is not True
                or proof.get('run_id') != Path(root).name):
            return None
    transfer_key = [Path(root).name, report.get('output'), report.get('stop_reason')]
    if screening_transfer and store.data.get('screening_transfer', {}).get('key') == transfer_key:
        return None
    if report.get('stop_reason') == 'continuation_handoff' and session.data['status'] != 'found':
        session.stop('handoff', reason='continuation_handoff', run_id=Path(root).name)
    from core.career_panel_presets import save_cut_handoff, RUN_MARKER
    from scripts.larc_umaa_host import PacerHost
    root = Path(root)
    if not (root / RUN_MARKER).is_file():
        origin = {'batch_root': str(session.root), 'attempt_id': root.name,
                  'status_at_handoff': session.data['status']}
        options = PacerHost.settings(None, root)
        save_cut_handoff(root, f'127.0.0.1:{session.config.device_port}', origin,
            session.config, session.data['attempts'][-1], options, root=session.root.parents[1],
            workflow_internal=screening_transfer)
    if store.node['kind'] == 'continue_current':
        store.choose('next', evidence={'same_attempt': root.name, 'new_attempt_created': False})
    store.bind(root)
    if screening_transfer:
        store.data['screening_transfer'] = {'key': transfer_key, 'run_id': root.name, 'status': 'started'}
        store.save()
    control.ss_planning_horizon=(read(root/'goal.json').get('larc_policy') or {}).get(
        'ss_planning_horizon','full_career')
    from scripts.larc_control_window import build_argv
    from scripts import larc_autonomous_run as career
    options = PacerHost.settings(None, root)
    args = career.parse_args(build_argv(root, options.get('max_actions', 72),
        device_port=session.config.device_port, career_options=options))
    args._keep_run_control = True
    args._player_live_takeover = True
    final, code = (career_runner or career.run)(args)
    store = load_for_run(root)
    store.record_segment(final)
    if final.get('career_complete') is True or final.get('status') == 'completed':
        if not screening_terminal(store, final):
            if store.node['kind'] == 'career':
                store.choose('completed', evidence={'normal_settlement_complete': True})
            store.data['status'] = 'completed'
        if getattr(args, 'training_records', 'discard') != 'keep':
            try:
                from core.auto_trainer.pacer_storage import prune_completed_attempt
                prune_completed_attempt(root, outcome='completed')
            except Exception:
                logging.getLogger(__name__).warning("Could not prune the completed attempt", exc_info=True)
    elif store.data.get('status') not in {'waiting', 'preserved'}:
        store.data['status'] = 'stopped'
    if screening_transfer:
        store.data['screening_transfer']['status'] = 'finished'
    store.data['last_career_result'] = {'reason': final.get('stop_reason'), 'code': code}
    store.save()
    if final.get('stop_reason') == 'continuation_gate_failed' and checkpoint_restart_permission(store, root) is not None:
        return {'status': 'workflow_restart_pending', 'resume_cut_restart': True, 'career_report': final,
                'same_attempt': root.name, 'automatic_career_started': True}
    completed = store.data['status'] == 'completed'
    return {'status': ('found' if store.data.get('cut_found') else 'completed') if completed else 'workflow_stopped',
            'normal_stop': completed or final.get('career_complete') is True or final.get('status') == 'completed',
            'workflow': deepcopy(store.data), 'career_report': final,
            'same_attempt': root.name, 'automatic_career_started': True}


def run_career(args):
    from scripts.career_batch_runtime import run_careers
    return run_careers(args, _run_single_career)


def _run_single_career(args):
    """Ordinary owner callback; graph completion follows real career completion."""
    from scripts.larc_autonomous_run import run
    previous=load_for_run(args.run_root)
    if previous is not None and previous.data.get('status')=='completed':
        return {'status':'completed','career_complete':True,'stop_reason':'workflow_already_completed',
                'run_session_id':Path(args.run_root).name,'consumed_turns_this_run':0},0
    if previous is not None and any(p.get('on_fail') == 'not_matched_branch'
            for n in previous.nodes.values() if n['kind'] == 'cut' and (n.get('screening') or {}).get('enabled') is True
            for p in n['screening']['checkpoints']):
        args._keep_run_control = True  # The panel factory still finishes it.
    if previous is not None and checkpoint_restart_permission(previous, args.run_root) is not None:
        restored = resume_checkpoint_restart(args, {'stop_reason': 'continuation_gate_failed',
            'run_session_id': Path(args.run_root).name})
        if restored is not None:
            return restored
    report, code = run(args)
    store = load_for_run(args.run_root)
    if store is not None:
        batching = (store.document.get('career_batch') or {}).get('max_careers', 1) > 1
        if batching and report.get('run_session_id') != Path(args.run_root).name:
            report = {**report, 'status': 'stopped', 'career_complete': False,
                'stop_reason': 'career_batch_result_run_mismatch'}
            store.data['status'] = 'stopped'
            store.save()
            return report, 2
        store.record_segment(report)
        if (report.get('career_complete') is True or report.get('status') == 'completed') and (not batching or code == 0):
            if not screening_terminal(store, report):
                if store.node['kind'] == 'career':
                    store.choose('completed', evidence={'normal_settlement_complete': True})
                from scripts.career_batch_runtime import record_completion
                record_completion(store, report, code)
        elif store.data.get('status') not in {'waiting', 'preserved'}:
            store.data['status'] = 'stopped'
        store.save()
        if report.get('stop_reason') == 'continuation_gate_failed' and checkpoint_restart_permission(store, args.run_root) is not None:
            restored = resume_checkpoint_restart(args, report)
            if restored is not None:
                return restored
    return report, code


def resume_checkpoint_restart(args, report):
    """Cold ordinary owner hands the same immutable batch back to its executor."""
    store = load_for_run(args.run_root)
    if checkpoint_restart_permission(store, args.run_root) is None:
        return None
    from core.career_execution_guard import require_advanced
    require_advanced()
    from core.auto_trainer.runtime_control import current
    control = getattr(args, '_run_control', None) or current()
    if control is None or control.stopping:
        return None
    from core.auto_trainer.cut_farming import CutSession, CutFarmingConfig
    from scripts.cut_farming import CutFarmingController
    data = read(store.root / 'cut_farming.json')
    if not data or Path(args.run_root).resolve().parent != store.root / 'attempts':
        return None
    session = CutSession(store.root, CutFarmingConfig.from_dict(data['config']))
    result = CutFarmingController(session, control=control).run(execute=True, resume=True,
        checkpoint_restart_report=report)
    result = {**result, 'stop_reason': 'workflow_checkpoint_restart_' + result.get('status', 'stopped'),
              'workflow_batch_root': str(store.root), 'run_session_id': Path(args.run_root).name}
    code = 0 if result.get('status') in {'found', 'completed', 'limit_reached'} or result.get('normal_stop') else 2
    return result, code


def segment_disposition(session, root, report):
    """Restart requires fresh absence or an explicit immutable checkpoint grant."""
    if not (session.root / DOCUMENT).is_file():
        return None
    store = load_for_run(root)
    store.record_segment(report)
    if screening_terminal(store, report):
        return 'hold'
    reasons = {'cut_cutoff_absent', 'cut_mei_unlock_failed', 'cut_character_event_absent',
               'cut_training_failed', 'cut_supporter_deadline_missed', 'continuation_gate_failed'}
    if report.get('stop_reason') not in reasons:
        return None
    if checkpoint_restart_permission(store, root) is not None:
        return 'restart'
    if checkpoint_restart_record(store, root) is not None:
        return 'hold'
    cut = store.data.get('last_cut') or {}
    progress = read(Path(root) / 'progress.json')
    if (store.data.get('cut_found') or cut.get('state') != 'absent' or cut.get('returned') is not True
            or cut.get('run_id') != Path(root).name or cut.get('turn') != progress.get('next_turn')):
        store.data.update(status='waiting', waiting_on=store.node['id'])
        store.save()
        return 'hold'
    if store.node['kind'] == 'cut':
        store.choose('not_matched', evidence={'cut_state': 'absent', 'reason': report['stop_reason']})
    if store.node['kind'] == 'restart':
        return 'restart'
    return 'hold' if store.node['kind'] == 'hold' else 'reobserve'


def finish_cut_state(session):
    if not (session.root/DOCUMENT).is_file():return None
    store=WorkflowState(session.root,endpoint=f'127.0.0.1:{session.config.device_port}')
    status=session.data['status']
    if status=='limit_reached':store.data['status']='limit_reached'
    elif status=='found' and store.data.get('status')!='completed':store.data['status']='preserved'
    elif store.data.get('status') not in {'waiting','preserved','completed'}:store.data['status']='stopped'
    store.data['batch_stop']=deepcopy(session.data.get('stop'))
    store.save()
    return deepcopy(store.data)
