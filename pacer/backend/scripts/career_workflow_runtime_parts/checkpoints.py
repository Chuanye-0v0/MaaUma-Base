"""Validate screening and restart evidence against the immutable workflow."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time

from core.career_workflow import ss_sieve_node, ace_cycle_node, cycle_sieve_config
from .state import (
    CLASSIC_ARC_LOSS_RESTART, CONTINUATION_GATE_FAILURE, DOCUMENT, MEI_UNLOCK_FAILURE,
    SS_SIEVE_FAILURE, TRAINING_FAILURE_RESTART, load_for_run, read,
)


def sieve_source_matches(source, run_root, turn):
    if (not isinstance(source, dict) or source.get('run_session_id') != run_root.name
            or source.get('turn_index') != turn):
        return False
    try:
        path = Path(source['path']).resolve(strict=True)
        return (path.is_relative_to(run_root.resolve()) and path.stat().st_size <= 32 * 1024 * 1024
                and _file_sha256(path) == source.get('sha256'))
    except (OSError, KeyError, TypeError, ValueError):
        return False


def authorized_sieve_failure(store, run_root, report):
    run_root = Path(run_root).resolve()
    progress = read(run_root / 'progress.json')
    packet = report.get('ss_sieve')
    if (not isinstance(packet, dict) or report.get('stop_reason') != SS_SIEVE_FAILURE
            or report.get('run_session_id') != run_root.name or cycle_sieve_config(store.document) is None
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or packet.get('run_id') != run_root.name or packet.get('endpoint') != progress.get('device')
            or packet.get('turn') != progress.get('next_turn') or packet.get('turn_consumed') is not False
            or packet.get('decision') != 'screen_out' or packet.get('known') is not True
            or read(run_root / DOCUMENT) != store.document):
        return False
    saved = store.data.get('ss_sieve_checks', {}).get(run_root.name, {}).get(packet.get('checkpoint'))
    return packet == saved and sieve_source_matches(packet.get('source'), run_root, packet['turn'])


def authorized_continuation_restart(store, run_root, report):
    run_root = Path(run_root).resolve()
    progress = read(run_root / 'progress.json')
    packet = read(run_root / 'session/ace_continuation_failure.json')
    if (not isinstance(packet, dict) or not packet
            or report.get('stop_reason') != CONTINUATION_GATE_FAILURE
            or report.get('run_session_id') != run_root.name
            or (ss_sieve_node(store.document) is None and ace_cycle_node(store.document) is None)
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or packet.get('run_id') != run_root.name or packet.get('endpoint') != progress.get('device')
            or packet.get('turn') != progress.get('next_turn') or packet.get('turn_consumed') is not False
            or packet.get('decision') != 'screen_out' or packet.get('known') is not True
            or read(run_root / DOCUMENT) != store.document):
        return False
    saved = store.data.get('ace_continuation_checks', {}).get(run_root.name, {}).get(packet.get('node'))
    return packet == saved and sieve_source_matches(packet.get('source'), run_root, packet['turn'])


def authorized_mei_unlock_restart(store, run_root, report):
    from types import SimpleNamespace
    from core.auto_trainer.larc_mei_unlock_policy import failed_mei_gamble

    run_root = Path(run_root).resolve()
    progress = read(run_root / 'progress.json')
    if (report.get('stop_reason') != MEI_UNLOCK_FAILURE
            or report.get('run_session_id') != run_root.name
            or (ss_sieve_node(store.document) is None and ace_cycle_node(store.document) is None)
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or read(run_root / DOCUMENT) != store.document):
        return False
    failure = failed_mei_gamble(SimpleNamespace(root=run_root, run_id=run_root.name, progress=progress))
    return isinstance(failure, dict)


def authorized_training_failure_restart(store, run_root, report):
    from core.auto_trainer.cut_training_failure import training_failure_should_restart

    run_root = Path(run_root).resolve()
    progress = read(run_root / 'progress.json')
    if (report.get('stop_reason') != TRAINING_FAILURE_RESTART
            or report.get('run_session_id') != run_root.name
            or (ss_sieve_node(store.document) is None and ace_cycle_node(store.document) is None)
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or read(run_root / DOCUMENT) != store.document):
        return False
    packet = read(run_root / 'session/ace_training_failure.json')
    if (not isinstance(packet, dict) or packet.get('run_id') != run_root.name
            or packet.get('endpoint') != progress.get('device')):
        return False
    binding = read(run_root / 'session/ace_cycle_binding.json')
    tf_cfg = binding.get('training_failure_restart') if isinstance(binding, dict) else None
    if not isinstance(tf_cfg, dict) or tf_cfg.get('enabled') is not True:
        return False
    failure = packet.get('failure')
    return (isinstance(failure, dict)
            and failure.get('run_id') == run_root.name
            and training_failure_should_restart(
                failure,
                ignore_wisdom=bool(tf_cfg.get('ignore_wisdom', True)),
                stop_at_senior_expedition=bool(tf_cfg.get('stop_at_senior_expedition', True)),
                period=packet.get('period'),
            ))


def authorized_classic_arc_loss_restart(store, run_root, report):
    run_root = Path(run_root).resolve()
    progress = read(run_root / 'progress.json')
    if (report.get('stop_reason') != CLASSIC_ARC_LOSS_RESTART
            or report.get('run_session_id') != run_root.name
            or (ss_sieve_node(store.document) is None and ace_cycle_node(store.document) is None)
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or read(run_root / DOCUMENT) != store.document):
        return False
    packet = read(run_root / 'session/ace_classic_arc_loss.json')
    if (not isinstance(packet, dict) or packet.get('run_id') != run_root.name
            or packet.get('endpoint') != progress.get('device')):
        return False
    binding = read(run_root / 'session/ace_cycle_binding.json')
    if not isinstance(binding, dict) or binding.get('abandon_on_classic_arc_loss') is not True:
        return False
    arc_res = packet.get('classic_arc_result')
    return (isinstance(arc_res, dict)
            and arc_res.get('race_id') == 'classic_arc'
            and arc_res.get('won') is False)


def screening_node(store):
    node = store.node if store.node['kind'] == 'cut' else store.nodes.get(store.data.get('screening_node'))
    return node if node and node['kind'] == 'cut' and (node.get('screening') or {}).get('enabled') is True else None


def screening_due(point, provider, data):
    """Dates are lower bounds; a late attach observes the current home only."""
    timing = point['check_at']
    if timing in {'home', 'cut_checkpoint'}:
        return True
    period = provider.get('larc_period') or {}
    from core.auto_trainer.larc_calendar import period_ordinal
    actual = period_ordinal(period.get('value') or {}) if period.get('status') == 'verified' else None
    if actual is None:
        return None
    if timing == 'game_date':
        date = point['game_date']
        planned = (date['year'] - 1) * 24 + (date['month'] - 1) * 2 + (date['half'] == 'second')
        return actual >= planned
    if timing == 'junior':
        return actual >= 23
    return bool(data.get('inheritance_seen') or actual >= 32)


def screening_terminal(store, report):
    """A real game completion cannot fabricate an unobserved future checkpoint."""
    if (store.node['kind'] != 'cut' or screening_node(store) is None
            or not (report.get('career_complete') is True or report.get('status') == 'completed')):
        return False
    result = {'outcome': 'unknown', 'reason': 'career_completed_before_screening_checkpoints',
              'run_id': store.data.get('run_id'), 'source': report.get('output')}
    store.data['last_result'] = result
    store.choose('unknown', evidence=result)
    store.data.update(status='preserved', terminal_screening_unknown=True)
    store.save()
    return True


def checkpoint_restart_record(store, run_root):
    record = store.data.get('checkpoint_restart') or {}
    return record if isinstance(record, dict) and record.get('run_id') == Path(run_root).name else None


def screening_signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _file_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _checkpoint_signatures(document, point):
    return {
        'document_sha256': screening_signature(document),
        'checkpoint_sha256': screening_signature(point),
    }


def _matches_checkpoint_signatures(record, store_document, disk_document, point):
    if not isinstance(record, dict):
        return False
    doc_sig = screening_signature(store_document)
    if record.get('document_sha256') != doc_sig:
        return False
    if record.get('document_sha256') != screening_signature(disk_document):
        return False
    if record.get('checkpoint_sha256') != screening_signature(point):
        return False
    return True


def checkpoint_restart_permission(store, run_root):
    """An explicit failed-point action replaces absence proof, never its value."""
    run_root = Path(run_root).resolve()
    record = checkpoint_restart_record(store, run_root)
    if (not record or record.get('status') not in {'requested', 'authorized'} or store.node['kind'] != 'restart'
            or store.data.get('status') == 'manual_career' or store.data.get('manual_continue_current') is True):
        return None
    node = store.nodes.get(record.get('screen_id')) or {}
    if (node.get('screening') or {}).get('enabled') is not True:
        return None
    point = next((p for p in (node.get('screening') or {}).get('checkpoints', []) if p['id'] == record.get('checkpoint_id')), {})
    entry = store.data.get('screening', {}).get(run_root.name + ':' + node.get('id', ''), {})
    result = entry.get('checks', {}).get(point.get('id'), {})
    progress = read(run_root / 'progress.json')
    if (not _matches_checkpoint_signatures(record, store.document, read(run_root / DOCUMENT), point)
            or point.get('on_fail') != 'not_matched_branch' or result.get('outcome') != 'not_matched'
            or result.get('action') != 'not_matched_branch' or result.get('action_explicit') is not True
            or result.get('normal_home_verified') is not True
            or record.get('turn') != progress.get('next_turn')
            or progress.get('run_session_id') != run_root.name or progress.get('device') != store.data.get('endpoint')
            or store.data.get('run_id') != run_root.name or store.data.get('attempt_root') != str(run_root)
            or store.edges.get((node.get('id'), 'not_matched')) != store.node['id']):
        return None
    return record


def prepare_checkpoint_restart(session, run_root, report):
    """Release only this explicit decision to the existing batch restart owner."""
    if not (session.root / DOCUMENT).is_file():
        return None
    from core.career_execution_guard import require_advanced
    require_advanced()
    store = load_for_run(run_root)
    record = checkpoint_restart_record(store, run_root)
    if record is None:
        return None
    permission = checkpoint_restart_permission(store, run_root)
    attempt = (session.data.get('attempts') or [{}])[-1]
    if (permission is None or report.get('stop_reason') != 'continuation_gate_failed'
            or attempt.get('run_id') != Path(run_root).name or Path(attempt.get('run_root', '')).resolve() != Path(run_root).resolve()
            or session.data.get('pending_action') or session.data.get('tp_refill_pending')
            or session.data.get('status') == 'limit_reached' or attempt.get('status') in {'abandoned', 'abandoned_and_restarted'}):
        return False
    if permission['status'] == 'requested':
        permission.update(status='authorized', authorized_at=time.time())
        attempt.setdefault('workflow_restart_authorizations', []).append({
            'id': permission['id'], 'checkpoint_id': permission['checkpoint_id'],
            'cut_proof': deepcopy(store.data.get('last_cut')), 'previous_batch_status': session.data['status'],
            'tp_items_reserved': session.data['tp_items_reserved'], 'carrots_reserved': session.data['carrots_reserved']})
        store.save()
    # Do not clear cut_found/last_probe or reset configuration/reservations.
    session.data['status'] = 'running'
    attempt['status'] = 'workflow_restart_authorized'
    session.save()
    return True


def checkpoint_restart_started(session, run_root):
    if not (session.root / DOCUMENT).is_file():
        return None
    store = load_for_run(run_root)
    record = checkpoint_restart_record(store, run_root)
    if record is None:
        return None
    if checkpoint_restart_permission(store, run_root) is None or record['status'] != 'authorized':
        return False
    record.update(status='started', started_at=time.time())
    store.save()
    return True


def checkpoint_restart_finished(session, run_root, route):
    if not (session.root / DOCUMENT).is_file():
        return
    store = load_for_run(run_root)
    record = checkpoint_restart_record(store, run_root)
    if record and record.get('status') == 'started':
        record.update(status='consumed' if route.get('ok') is True else 'uncertain',
            completed_at=time.time(), route_reason=route.get('reason'))
        store.save()
