"""Validate update tickets, device availability, and saved transaction results."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
from desktop import product_updates as updates
from .archives import state
from .files import (
    LAST_RESULT,
    MAX_ARCHIVE,
    TRANSACTION,
    _digest,
    _error,
    _logger,
    _utc_now,
    _write_last_result,
)

_PREPARED = 'updates/community-prepared.json'


def _ticket(root,path):
    root=Path(root).resolve(strict=True);path=Path(path).resolve(strict=True)
    if (path.name!='ticket.json' or path.parent.parent!=root/'updates/suite-staged'
            or not re.fullmatch('[0-9a-f]{32}',path.parent.name)):_error('invalid_update_ticket_path')
    updates.contained(root,path.relative_to(root).as_posix())
    ticket=updates.read_json(path)
    if ticket.get('schema_version')!='maauma.prepared_suite.v1':_error('invalid_update_ticket')
    return root,path.parent,ticket


def _assert_idle(root):
    updates.assert_device_idle(root)
    # All suite task families use existing one-byte OS lock files. Checking every
    # existing lease covers background jobs after their parent GUI has exited.
    folders=[root/'backend/runs/device-occupancy',root/'pacer/backend/runs/device-occupancy',
             root/'temp/UmaSuite/device-locks']
    local=os.environ.get('UMA_PUBLIC_LOCK_ROOT','').strip() or os.environ.get('LOCALAPPDATA')
    if local:folders.append(Path(local)/'UmaSuite/device-locks')
    for folder in dict.fromkeys(folders):
        for path in folder.glob('*.lock'):
            try:
                with path.open('r+b') as stream:
                    stream.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1);stream.seek(0)
                        msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
            except FileNotFoundError:continue  # Released between enumeration and open.
            except OSError:_error('device_busy')


def forget_prepared(root):
    """Forget only the UI selection, never the stage or its rollback journal."""
    path = updates.contained(Path(root).resolve(), _PREPARED)
    if path.is_file():
        path.unlink(missing_ok=True)


def _stamp(path):
    st = path.stat()
    return dict(volume=st.st_dev, file_id=st.st_ino, size=st.st_size,
                mtime_ns=st.st_mtime_ns, ctime_ns=st.st_ctime_ns)


def begin_preparation(root, manifest_name, cfg):
    # Retain exactly one candidate, in memory, for this catalog check only.
    # A failed request must never make an old ticket selectable again.
    try:
        candidate = _prepared_candidate(root, cfg)
    finally:
        forget_prepared(root)
    return _stamp(root / manifest_name), candidate


def _prepared_record(root, stage, ticket, cfg):
    """Identify one verified community download across short-lived service processes.

    This is a UI hint. Installation still revalidates the actual package and all
    reused files. Never guess a ticket from the contents of suite-staged.
    """
    from desktop.maauma_service import COMMUNITY_ORIGIN
    updates.require_primary_update()
    updates.require_base_ticket(ticket)
    row, = ticket['entries']
    entry = row['entry']
    version = ticket['base_version']
    channel = cfg['channel']
    if (cfg['base_url'] != COMMUNITY_ORIGIN or ticket['base_manifest'] != 'public-package-manifest.json'
            or entry['product_id'] != 'umaa-public' or entry['version'] != version
            or entry.get('channel', channel) != channel or row['from_version'] != ticket['from_version']
            or not updates.newer(version, ticket['from_version'])):
        return None
    if any((stage / name).exists() for name in ('journal.json', 'backup', 'incoming', 'retired')):
        return None
    tx_path = updates.contained(root, TRANSACTION)
    if tx_path.is_file():
        tx = updates.read_json(tx_path)
        if tx.get('phase') not in ('installed', 'rolled_back') or tx.get('ticket') == str(stage / 'ticket.json'):
            return None
    patch = row.get('delivery') == 'file_patch'
    if row['file'] != ('base-patch.zip' if patch else 'base.zip'):
        return None
    payload = row['patch_entry'] if patch else entry
    package = updates.contained(stage, row['file'])
    archive = _stamp(package)
    if payload.get('channel', channel) != channel or archive['size'] != payload['size_bytes']:
        return None
    return dict(stage=stage.name, root=str(root), channel=channel, source=cfg['download_source'],
                transport=cfg.get('api_transport', 'cn'), manifest=_stamp(updates.contained(root, ticket['base_manifest'])),
                transaction=_stamp(tx_path) if tx_path.is_file() else None, archive=archive,
                ticket_sha256=hashlib.sha256((stage / 'ticket.json').read_bytes()).hexdigest())


def remember_prepared(root, stage, ticket, cfg, original_manifest):
    try:
        record = _prepared_record(root, stage, ticket, cfg)
        if record and record['manifest'] == original_manifest:
            updates.write_json(updates.contained(root, _PREPARED), record)
    except (OSError, ValueError, TypeError, KeyError, updates.UpdateError) as exc:
        _logger.debug('Could not remember the prepared download (%s)', type(exc).__name__)


def _prepared_candidate(root, cfg):
    try:
        root = Path(root).resolve(strict=True)
        path = updates.contained(root, _PREPARED)
        if path.is_file():
            saved = updates.read_json(path)
            ticket_path = updates.contained(root, 'updates/suite-staged/' + saved['stage'] + '/ticket.json')
            _, stage, ticket = _ticket(root, ticket_path)
            if saved == _prepared_record(root, stage, ticket, cfg):
                return stage, ticket
    except (OSError, ValueError, TypeError, KeyError, AttributeError, updates.UpdateError) as exc:
        _logger.debug('Prepared download unavailable (%s)', type(exc).__name__)
    return None


def prepared_update(root, cfg):
    candidate = _prepared_candidate(root, cfg)
    if not candidate:
        return None, None
    stage, ticket = candidate
    return str(stage / 'ticket.json'), ticket['base_version']


def last_update_result(root):
    try:
        path=updates.contained(Path(root).resolve(),LAST_RESULT)
        return updates.read_json(path) if path.is_file() else None
    except Exception:
        return None


def retryable_ticket(root):
    try:
        resolved=Path(root).resolve(strict=True)
        tx_path=resolved/TRANSACTION
        if not tx_path.is_file():return None
        tx=updates.read_json(tx_path)
        if tx.get('phase')!='rolled_back' or not tx.get('ticket'):return None
        resolved,stage,ticket=_ticket(resolved,tx['ticket'])
        _,manifest_name,installed=updates.installation(resolved)
        if installed.get('version')!=ticket.get('from_version'):return None
        entries=ticket.get('entries')
        if not isinstance(entries,list) or not entries:return None
        if updates.community_installation(resolved):
            updates.require_base_ticket(ticket)
        elif 'pacer' in state(resolved).get('components',{}) and not any(row.get('kind')=='pacer' for row in entries):
            return None
        for row in entries:
            kind=row.get('kind')
            if kind not in {'base','pacer'}:return None
            file_path=updates.contained(stage,updates.relative_path(row['file']))
            if not file_path.is_file():return None
            delivery=row.get('delivery')
            if delivery is None:
                entry=row['entry']
                if kind=='pacer':
                    if file_path.stat().st_size!=row['personal_size_bytes'] or _digest(file_path)!=row['personal_sha256']:
                        return None
                else:
                    if file_path.stat().st_size!=entry['size_bytes'] or _digest(file_path)!=entry['sha256']:
                        return None
            elif delivery=='file_patch':
                patch_entry=row['patch_entry']
                expected_size=patch_entry['size_bytes']
                expected_sha=patch_entry['sha256']
                actual_size=file_path.stat().st_size
                if kind=='pacer':
                    if not (expected_size<actual_size<=MAX_ARCHIVE):return None
                    digest=hashlib.sha256();remaining=expected_size
                    with file_path.open('rb') as stream:
                        while remaining:
                            block=stream.read(min(1024**2,remaining))
                            if not block:return None
                            digest.update(block);remaining-=len(block)
                    if digest.hexdigest()!=expected_sha:return None
                else:
                    if actual_size!=expected_size or _digest(file_path)!=expected_sha:
                        return None
            else:
                return None
        return str(stage/'ticket.json')
    except Exception:
        return None


def record_apply_result(root,request,response):
    root_path=Path(root).resolve()
    ticket_str=str(response.get('ticket') or (request.get('ticket') if isinstance(request,dict) else None) or '') or None
    existing=last_update_result(root_path)
    if (isinstance(existing,dict) and ticket_str and existing.get('ticket')==ticket_str
            and existing.get('ok')==bool(response.get('ok'))
            and existing.get('code')==response.get('code')
            and (existing.get('error') or response.get('ok') is True)):
        return existing
    log_path=response.get('log_path')
    if log_path is None and ticket_str:
        try:
            _,stage,_=_ticket(root_path,ticket_str)
            if (stage/'update.log').is_file():log_path=str(stage/'update.log')
        except Exception as diagnostic_error:
            _logger.debug("Could not locate the update log for this ticket (%s)", type(diagnostic_error).__name__)
    payload={
        'schema_version':'maauma.update_result.v1',
        'ok':bool(response.get('ok')),
        'status':response.get('status') or ('installed' if response.get('ok') else 'failed'),
        'code':response.get('code'),
        'version':response.get('version'),
        'ticket':ticket_str,
        'failed_path':response.get('failed_path') or ((response.get('error') or {}).get('failed_path') if isinstance(response.get('error'),dict) else None),
        'error':response.get('error'),
        'log_path':log_path,
        'timestamp_utc':_utc_now(),
    }
    _write_last_result(root_path,payload)
    return payload


def pending_rollback_ticket(root):
    try:
        resolved=Path(root).resolve(strict=True)
        tx_path=resolved/TRANSACTION
        if not tx_path.is_file():return None
        tx=updates.read_json(tx_path)
        if tx.get('phase') not in {'applying','rollback_failed'} or not tx.get('ticket'):return None
        resolved,stage,_ticket_data=_ticket(resolved,tx['ticket'])
        if not (stage/'journal.json').is_file():return None
        return str(stage/'ticket.json')
    except Exception:
        return None
