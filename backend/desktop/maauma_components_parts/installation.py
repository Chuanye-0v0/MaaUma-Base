"""Apply prepared components and restore journaled files after a failure."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import traceback
import uuid
from desktop import maauma_service as service
from desktop import product_updates as updates
from .archives import preserved, state
from .files import (
    MUTABLE,
    STATE,
    TRANSACTION,
    _clear_readonly,
    _digest,
    _error,
    _logger,
    _replace_with_retry,
    _stage_logger,
    _terminate_installation_pacer_processes,
    _utc_now,
    _write_last_result,
)
from .maintenance import cleanup_staged_updates
from .tickets import _assert_idle, _ticket


def _installation_payloads(root, new_state, component_record, mutable_payloads):
    generated={STATE:(json.dumps(new_state,ensure_ascii=False,indent=2)+'\n').encode('utf8')}
    if component_record:
        for name in component_record.get('receipt_targets',[]):
            generated[name]=(json.dumps(component_record['receipt'],ensure_ascii=False,indent=2)+'\n').encode('utf8')
        connection_path=root/'config/public-connection.json'
        connection=updates.read_json(connection_path) if connection_path.is_file() else {}
        selected=connection.get('endpoint');adb=connection.get('adb_path','')
        if selected:
            match=re.fullmatch(r'127\.0\.0\.1:([0-9]{1,5})',str(selected))
            if not match or not 1<=int(match[1])<=65535:_error('invalid_saved_connection')
        # Mutable defaults are validated payloads but never overwrite
        # an existing user-selected connection, even across updates.
        for name,raw in mutable_payloads.items():
            if (root/name).exists():continue
            cfg=json.loads(raw.decode('utf-8-sig'))
            if not isinstance(cfg,dict):_error('invalid_mutable_defaults')
            if selected:
                if name=='local_backend.json':cfg.update(endpoint=selected,adb_path=adb)
                else:cfg.update(adb_port=int(match[1]),adb_path=adb)
            generated[name]=(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n').encode('utf8')
        if not (root/'local_backend.json').exists() and 'local_backend.json' not in generated:
            cfg=dict(portable=True,python='runtime/python.exe',repo='backend',worker='backend/scripts/mfa_worker.py',
                skill_database='backend/data/skill_database.json',tesseract_dir='ocr',tessdata='ocr/tessdata',
                pacer_repo='pacer/backend',pacer_python='pacer/runtime/python.exe',endpoint=selected or '127.0.0.1:16416',adb_path=adb)
            generated['local_backend.json']=(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n').encode('utf8')
        book=root/'backend/runs/mfa-accounts.json'
        if not book.exists():generated['backend/runs/mfa-accounts.json']=b'{"next_number":1,"accounts":[]}\n'
    return generated


def _restore(root,stage,journal,*,attempted_count=None,error=None,log=None):
    ops=journal['operations'][:attempted_count] if attempted_count is not None else journal['operations']
    for item in reversed(ops):
        name=updates.relative_path(item['path']);target=updates.contained(root,name)
        if item['existed']:
            backup=updates.transaction_io_path(updates.contained(stage/'backup',name))
            if not backup.is_file():_error('rollback_backup_missing')
            try:
                if target.is_file() and target.stat().st_size==backup.stat().st_size and _digest(target)==_digest(backup):
                    if log:log(f'rollback skipped unchanged file {name}')
                    continue
            except OSError as diagnostic_error:
                _logger.debug("Could not compare the rollback target with the backup, restoring it (%s)", type(diagnostic_error).__name__)
            target.parent.mkdir(parents=True,exist_ok=True)
            tmp=updates.transaction_io_path(target.with_name(f'.{target.name}.{uuid.uuid4().hex[:8]}.restore'))
            shutil.copy2(backup,tmp)
            try:_replace_with_retry(tmp,target,log=log)
            except Exception:
                try:tmp.unlink(missing_ok=True)
                except OSError as diagnostic_error:
                    _logger.debug("Could not remove the temporary rollback file (%s)", type(diagnostic_error).__name__)
                raise
        elif target.is_file():
            retired=updates.transaction_io_path(updates.contained(stage/'retired',name));retired.parent.mkdir(parents=True,exist_ok=True)
            _replace_with_retry(target,retired,log=log)
    journal['phase']='rolled_back'
    if error is not None:journal['error']=error
    updates.write_json(stage/'journal.json',journal)
    tx={'phase':'rolled_back','ticket':str(stage/'ticket.json')}
    if error is not None:tx['error']=error
    updates.write_json(root/TRANSACTION,tx)
    if log:log(f'rollback completed phase=rolled_back failed_path={error.get("failed_path") if isinstance(error,dict) else None}')


def apply_prepared(root,ticket_path,*,parent_pid=None):
    updates.require_primary_update()
    root,stage,ticket=_ticket(root,ticket_path)
    community=updates.community_installation(root)
    if community:
        updates.require_base_ticket(ticket)
    log=_stage_logger(stage)
    log(f'apply_prepared start ticket={stage/"ticket.json"} parent_pid={parent_pid} base_version={ticket.get("base_version")}')
    if parent_pid is not None:
        log(f'waiting for parent_pid={parent_pid} exit')
        try:updates.wait_for_exit(int(parent_pid))
        except Exception as exc:
            log(f'wait_for_exit failed: {type(exc).__name__}: {exc}')
            if isinstance(exc,updates.UpdateError):
                exc.ticket=str(stage/'ticket.json');exc.log_path=str(stage/'update.log')
            raise
    with updates.installation_lock(root):
        log('acquired installation_lock')
        try:
            _assert_idle(root)
            log('device occupancy idle confirmed')
            _terminate_installation_pacer_processes(root,log=log)
            transaction=updates.read_json(root/TRANSACTION) if (root/TRANSACTION).is_file() else {}
            if transaction.get('phase') in {'applying','rollback_failed'}:_error('rollback_required')
            _,manifest_name,installed=updates.installation(root);previous=state(root)
            if installed['version']!=ticket.get('from_version'):_error('stale_update_ticket')
            journal_path=stage/'journal.json'
            if journal_path.exists() and updates.read_json(journal_path).get('phase') in {'applying','rollback_failed'}:_error('rollback_required')
            entries=ticket.get('entries')
            if not isinstance(entries,list) or not entries:_error('invalid_update_ticket')
            if not community and 'pacer' in previous['components'] and not any(row.get('kind')=='pacer' for row in entries):_error('compatible_pacer_required')
        except updates.UpdateError as exc:
            log(f'preflight rejected: {exc}')
            exc.ticket=str(stage/'ticket.json');exc.log_path=str(stage/'update.log')
            raise
        old_managed=set(installed['files'])|{manifest_name}
        component_record=previous['components'].get('pacer')
        if community:
            # Journal and retire old managed extension files only, never an
            # unlisted user directory, configuration or workflow library.
            if isinstance(component_record,dict):
                managed=set(previous.get('managed_files',[])) & set(component_record.get('managed_files',[]))
                old_managed.update(name for name in managed if name.startswith('pacer/strategy_pack/'))
                if 'pacer/distribution-receipt.json' in component_record.get('receipt_targets',[]):
                    old_managed.add('pacer/distribution-receipt.json')
            component_record=None
        else:
            old_managed.update(previous.get('managed_files',[]))
        incoming={};mutable_payloads={};base_manifest=installed
        from desktop import maauma_file_patches as patches
        archives=[];plans=[]
        try:
            for row in entries:
                path=updates.contained(stage,updates.relative_path(row['file']));entry=row['entry']
                if row['kind'] not in {'base','pacer'}:_error('invalid_update_ticket')
                if row['kind']=='pacer':
                    auth=service.credentials(root,'uma-cut')
                    if auth['distribution_receipt']['trace_id']!=ticket['trace_id']:_error('distribution_receipt_mismatch')
                    if entry['base_version']!=ticket['base_version']:_error('component_base_mismatch')
                    # A file patch checks this same personal ZIP in patch_plan below.
                    # Keep one complete hash at that guard; full components keep this guard.
                    if row.get('delivery')!='file_patch' and (path.stat().st_size!=row['personal_size_bytes'] or _digest(path)!=row['personal_sha256']):_error('package_integrity_failed')
                if row.get('delivery')=='file_patch':
                    if row['kind']=='base' and _digest(root/manifest_name)!=row['patch_entry']['from_manifest_sha256']:
                        patches.mark_full(root,'base',row['from_version'],entry)
                        _error('incremental_source_changed')
                    plan=patches.patch_plan(root,stage,row,verify=lambda value:value==row.get('receipt'),
                        personal_integrity_error='package_integrity_failed')
                elif row.get('delivery') is None:
                    plan=patches.full_plan(path,entry,kind=row['kind'],trace_id=ticket['trace_id'],
                                           verify=lambda value:value==row.get('receipt'))
                else:_error('invalid_update_ticket')
                plans.append(plan);archives.extend(plan['archives'])
                if row['kind']=='base':
                    base_manifest=plan['manifest']
                    if community:updates.require_community_target(base_manifest)
                    if plan['manifest_name']!=manifest_name or base_manifest['version']!=ticket['base_version']:_error('component_base_mismatch')
                elif row['kind']=='pacer':
                    manifest=plan['manifest'];receipt=plan['receipt']
                    mutable=set(manifest.get('mutable_files',[]))
                    mutable_payloads.update(plan['mutable_payloads'])
                    component_record={'product_id':'uma-cut','version':manifest['version'],'base_version':manifest['base_version'],
                                      'receipt':receipt,'managed_files':[n for n in manifest['files'] if not preserved(n) and n not in mutable],
                                      'receipt_targets':manifest.get('receipt_targets',[]),'mutable_files':sorted(mutable),
                                      'manifest_sha256':row['patch_entry']['target_manifest_sha256'] if row.get('delivery')=='file_patch' else None}
            if base_manifest['version']!=ticket['base_version']:_error('component_base_mismatch')
            effective=patches.effective(plans)
            log('validating incremental reuse')
            try:patches.validate_reuse(root,effective)
            except patches.LocalMismatch as error:
                for row in entries:
                    if row.get('delivery')=='file_patch' and row['kind']==error.owner:
                        patches.mark_full(root,row['kind'],row['from_version'],row['entry'])
                _error('incremental_source_changed')
            for name,value in effective.items():
                if value['source'] is None:continue
                target=updates.contained(root,name)
                if (value['sha256'] is None and name not in old_managed and target.is_file() and
                        target.stat().st_size==value['size_bytes']):
                    # Full base manifests do not carry per-file hashes. A bridge
                    # may already have installed a newly managed updater module;
                    # compare only this unowned candidate with its authenticated
                    # full-ZIP member instead of rejecting an identical file.
                    _,source_archive,source_member=value['source']
                    with source_archive.open(source_member) as source:
                        value['sha256']=hashlib.file_digest(source,'sha256').hexdigest()
                if (value['sha256'] and target.is_file() and target.stat().st_size==value['size_bytes'] and
                        _digest(target)==value['sha256']):
                    continue
                incoming[name]=value['source']
            new_managed=set(base_manifest['files'])|{manifest_name}
            if component_record:new_managed.update(component_record['managed_files'])
            changes=sorted((set(incoming)|(old_managed-new_managed))-{STATE})
            changes=[name for name in changes if not preserved(name) and name not in MUTABLE]
            new_state={'schema_version':'maauma.modules.v1','base_version':ticket['base_version'],
                       'components':{'pacer':component_record} if component_record else {},
                       'managed_files':component_record['managed_files'] if component_record else []}
            generated = _installation_payloads(root, new_state, component_record, mutable_payloads)
            changes+=list(generated)
            log(f'backing up {len(changes)} operations')
            journal={'schema_version':'maauma.suite_transaction.v1','phase':'preparing','operations':[]}
            for name in changes:
                target=updates.contained(root,name)
                if target.exists() and name not in old_managed and name not in generated:_error('unmanaged_file_collision')
                if target.exists() and not target.is_file():_error('managed_path_not_file')
                item={'path':name,'existed':target.is_file()}
                if item['existed']:
                    backup=updates.transaction_io_path(updates.contained(stage/'backup',name));backup.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(target,backup)
                journal['operations'].append(item)
            journal['phase']='applying';updates.write_json(journal_path,journal)
            updates.write_json(root/TRANSACTION,{'phase':'applying','ticket':str(stage/'ticket.json')})
            log(f'applying {len(journal["operations"])} operations')
            current_path=None
            attempted_count=0
            try:
                for item in journal['operations']:
                    attempted_count+=1
                    name=item['path'];current_path=name;target=updates.contained(root,name)
                    _clear_readonly(target)
                    if name in incoming or name in generated:
                        temporary=updates.transaction_io_path(updates.contained(stage/'incoming',name));temporary.parent.mkdir(parents=True,exist_ok=True)
                        if name in generated:temporary.write_bytes(generated[name])
                        else:
                            incoming_source=incoming[name]
                            if incoming_source[0]=='file':shutil.copy2(incoming_source[1],temporary)
                            else:
                                _,archive,member=incoming_source
                                with archive.open(member) as source,temporary.open('wb') as output:shutil.copyfileobj(source,output)
                        target.parent.mkdir(parents=True,exist_ok=True);_replace_with_retry(temporary,target,log=log)
                    elif target.exists() and name not in new_managed:
                        retired=updates.transaction_io_path(updates.contained(stage/'retired',name));retired.parent.mkdir(parents=True,exist_ok=True);_replace_with_retry(target,retired,log=log)
                journal['phase']='installed';updates.write_json(journal_path,journal)
                updates.write_json(root/TRANSACTION,{'phase':'installed','ticket':str(stage/'ticket.json'),
                    'base_version':ticket['base_version']})
                log(f'apply_prepared installed version={ticket["base_version"]}')
                _write_last_result(root,{
                    'schema_version':'maauma.update_result.v1',
                    'ok':True,
                    'status':'installed',
                    'code':'installed',
                    'version':ticket['base_version'],
                    'components':list(new_state['components']),
                    'ticket':str(stage/'ticket.json'),
                    'failed_path':None,
                    'error':None,
                    'log_path':str(stage/'update.log'),
                    'timestamp_utc':_utc_now(),
                })
            except Exception as exc:
                error_info={
                    'type':type(exc).__name__,
                    'message':str(exc)[:500],
                    'errno':getattr(exc,'errno',None),
                    'winerror':getattr(exc,'winerror',None),
                    'failed_path':current_path,
                    'traceback':traceback.format_exc()[-4000:],
                }
                log(f'apply failed at path={current_path}: {error_info["type"]}: {error_info["message"]} (errno={error_info["errno"]}, winerror={error_info["winerror"]})')
                try:_restore(root,stage,journal,attempted_count=attempted_count,error=error_info,log=log)
                except Exception as rb_exc:
                    log(f'rollback failed: {type(rb_exc).__name__}: {rb_exc}')
                    journal['phase']='rollback_failed';journal['error']=error_info
                    journal['rollback_error']=f'{type(rb_exc).__name__}: {rb_exc}'
                    updates.write_json(journal_path,journal)
                    updates.write_json(root/TRANSACTION,{'phase':'rollback_failed','ticket':str(stage/'ticket.json'),'error':error_info})
                    _write_last_result(root,{
                        'schema_version':'maauma.update_result.v1',
                        'ok':False,
                        'status':'rollback_failed',
                        'code':'rollback_required',
                        'version':ticket.get('base_version'),
                        'ticket':str(stage/'ticket.json'),
                        'failed_path':current_path,
                        'error':error_info,
                        'log_path':str(stage/'update.log'),
                        'timestamp_utc':_utc_now(),
                    })
                    err=updates.UpdateError('rollback_required')
                    err.error_info=error_info;err.failed_path=current_path
                    err.ticket=str(stage/'ticket.json');err.log_path=str(stage/'update.log')
                    raise err from rb_exc
                _write_last_result(root,{
                    'schema_version':'maauma.update_result.v1',
                    'ok':False,
                    'status':'rolled_back',
                    'code':'install_failed_rolled_back',
                    'version':ticket.get('base_version'),
                    'ticket':str(stage/'ticket.json'),
                    'failed_path':current_path,
                    'error':error_info,
                    'log_path':str(stage/'update.log'),
                    'timestamp_utc':_utc_now(),
                })
                err=updates.UpdateError('install_failed_rolled_back')
                err.error_info=error_info;err.failed_path=current_path
                err.ticket=str(stage/'ticket.json');err.log_path=str(stage/'update.log')
                raise err from exc
        finally:
            for archive in archives:archive.close()
    return {'ok':True,'status':'installed','version':ticket['base_version'],'components':list(new_state['components']),
            'cache_cleanup':cleanup_staged_updates(root)}


def rollback(root,ticket_path,*,parent_pid=None):
    updates.require_primary_update()
    root,stage,ticket=_ticket(root,ticket_path)
    if parent_pid is not None:updates.wait_for_exit(int(parent_pid))
    with updates.installation_lock(root):
        _assert_idle(root);journal=updates.read_json(stage/'journal.json')
        transaction=updates.read_json(root/TRANSACTION) if (root/TRANSACTION).is_file() else {}
        if transaction.get('ticket')!=str(stage/'ticket.json'):_error('stale_rollback_ticket')
        if journal.get('phase') not in {'installed','applying','rollback_failed'}:_error('stale_rollback_ticket')
        _restore(root,stage,journal)
    return {'ok':True,'status':'rolled_back'}
