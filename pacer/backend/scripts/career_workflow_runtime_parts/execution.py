"""Run and resume supported careers under their original workflow owner."""
from copy import deepcopy
from pathlib import Path

from .state import DOCUMENT, WorkflowState, load_for_run, read
from .checkpoints import (
    checkpoint_restart_permission, checkpoint_restart_record, screening_terminal,
)


def continue_after_cut_report(session, root, report, control, *, career_runner=None):
    from core.career_execution_guard import reject_unsupported
    reject_unsupported()


def run_career(args):
    from scripts.career_batch_runtime import run_careers
    return run_careers(args, _run_single_career)


def _run_single_career(args):
    """Ordinary owner callback; graph completion follows real career completion."""
    from scripts.larc_autonomous_run import run
    from core.career_execution_guard import require_run
    require_run(args.run_root)
    previous=load_for_run(args.run_root)
    if previous is not None and previous.data.get('status')=='completed':
        return {'status':'completed','career_complete':True,'stop_reason':'workflow_already_completed',
                'run_session_id':Path(args.run_root).name,'consumed_turns_this_run':0},0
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
    """An old checkpoint cannot enable a restart."""
    store = load_for_run(args.run_root)
    if checkpoint_restart_permission(store, args.run_root) is None:
        return None
    from core.career_execution_guard import reject_unsupported
    reject_unsupported()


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
