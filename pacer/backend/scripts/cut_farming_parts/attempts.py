"""Track career segments and advance the immutable cut batch after a restart."""
import logging
from pathlib import Path
import time
from types import SimpleNamespace

from core.auto_trainer.cut_farming import atomic_json


logger = logging.getLogger(__name__)


def maintain_attempt(backend_root, session, root, template_root):
    try:
        from core.auto_trainer import pacer_storage
        pacer_storage.maintain(
            backend_root, exclude_run=root, exclude_batch=session.root,
            runtime_owner={
                'run_root': Path(root).absolute(),
                'batch_root': session.root.absolute(),
                'endpoint': f'127.0.0.1:{session.config.device_port}',
                'pins': [Path(template_root).absolute()] if template_root else [],
            },
        )
    except Exception as error:
        logger.warning("截图维护未完成：%s", type(error).__name__)


def record_career_run(attempt, report, call_started, call_clock):
    attempt.setdefault('career_runs',[]).append({'started_at_unix_ms':call_started,
        'stopped_at_unix_ms':int(time.time()*1000),'elapsed_seconds':max(0.,time.monotonic()-call_clock),
        'stop_reason':report.get('stop_reason')})
    attempt['career_execution_seconds']=sum(item['elapsed_seconds'] for item in attempt['career_runs'])
    usage=attempt.setdefault('race_clock_usage',{})
    for race in report.get('race_reports',[]):
        if not race.get('cut_debut_race'):continue
        key=str(race.get('race_turn'));previous=usage.setdefault(key,{})
        for field in ('clock_retries_used','clock_items_committed','clock_free_retries'):
            previous[field]=max(previous.get(field,0),race.get(field,0))
    for field in ('clock_retries_used','clock_items_committed','clock_free_retries'):
        attempt[field]=sum(item.get(field,0) for item in usage.values())


def complete_feedback(root, outcome):
    try:
        from core.auto_trainer.recognition_failure_archive import complete_run_feedback
        complete_run_feedback(root, outcome)
    except Exception:
        logger.warning("Could not complete %s feedback", outcome, exc_info=True)


def restart_attempt(controller, root, attempt, release_images):
    """Return True only when the next attempt may be created."""
    session = controller.session
    config = session.config
    final_attempt = len(session.data['attempts']) >= config.max_attempts
    controller.control.checkpoint('cut_restart')
    ctx = SimpleNamespace(root=root, run_id=root.name, port=config.device_port)
    restart_clock = time.monotonic()
    attempt['restart_started_at_unix_ms'] = int(time.time() * 1000)
    session.save()
    if (session.root / 'session/career_workflow.json').is_file():
        from scripts.career_workflow_runtime import checkpoint_restart_started
        if checkpoint_restart_started(session, root) is False:
            session.stop('stopped', reason='checkpoint_restart_already_submitted', run_id=root.name)
            return False
    try:
        if final_attempt:
            route = controller.restart(ctx, root / 'cut_restart', stop_after_abandon=True)
        else:
            route = controller.restart(ctx, root / 'cut_restart')
    finally:
        attempt['restart_stopped_at_unix_ms'] = int(time.time() * 1000)
        attempt['restart_elapsed_seconds'] = max(0., time.monotonic() - restart_clock)
        session.save()
    atomic_json(root / 'cut_restart_report.json', route)
    if (session.root / 'session/career_workflow.json').is_file():
        from scripts.career_workflow_runtime import checkpoint_restart_finished
        checkpoint_restart_finished(session, root, route)
    release_images(closed=route.get('ok') is True)
    if not route.get('ok'):
        normal_stop = route.get('normal_stop') is True
        evidence = {'reason': route.get('reason', 'restart_failed'), 'run_id': root.name}
        if normal_stop:
            evidence.update(normal_stop=True, resource_status=route.get('resource_status'), message=route.get('message'))
        session.stop('stopped' if normal_stop else 'route_failed', **evidence)
        return False
    if route.get('reason') in {'ordinary_abandon_confirmed', 'ordinary_start_confirmed'}:
        complete_feedback(root, 'abandoned')
    if final_attempt:
        if route.get('reason') != 'ordinary_abandon_confirmed':
            session.stop('route_failed', reason='final_abandon_unverified', run_id=root.name)
            return False
        attempt['status'] = 'abandoned'
    if not config.retain_screenshots:
        try:
            from core.auto_trainer.pacer_storage import prune_completed_attempt
            prune_completed_attempt(root, outcome='abandoned')
        except Exception:
            logger.warning("Could not prune abandoned attempt", exc_info=True)
    if final_attempt:
        session.stop('limit_reached', reason='attempt_limit_after_abandon')
        return False
    session.data['attempts'][-1]['status'] = 'abandoned_and_restarted'
    session.save()
    return True
