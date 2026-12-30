"""Authorized Pacer overlays and coordinated base/module transactions."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time
import traceback
import subprocess
import sys
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, build_opener
import uuid
from zipfile import BadZipFile, ZipFile
from desktop import maauma_service as service
from desktop import product_updates as updates
from desktop.update_connectivity import observed_phase, transport_failure
from .maauma_components_parts.archives import (
    _anonymous_download,
    _archive_inventory,
    _base_entry,
    _entry_url,
    _inspect_component,
    _metadata,
    _public_download_url,
    _select_component,
    download,
    inspect_component,
    preserved,
    state,
)
from .maauma_components_parts.files import (
    LAST_RESULT,
    MANIFEST,
    MAX_ARCHIVE,
    MUTABLE,
    PUBLIC_DOWNLOAD_HOST,
    STATE,
    TRANSACTION,
    _STAGED_ARCHIVE_MANIFESTS,
    _clear_readonly,
    _digest,
    _error,
    _is_transient_lock_error,
    _logger,
    _replace_with_retry,
    _stage_logger,
    _terminate_installation_pacer_processes,
    _try_in_place_verified_overwrite,
    _utc_now,
    _write_last_result,
)
from .maauma_components_parts.installation import _restore, apply_prepared, rollback
from .maauma_components_parts.maintenance import (
    _CacheMaintenanceBusy,
    _cache_maintenance_lock,
    _cleanup_failure,
    _discard_failed_preparation,
    _download_owner_exited,
    _legacy_download_version,
    _live_suite_helpers,
    _stage_size,
    _unprepared_download_reason,
    cleanup_staged_updates,
)
from .maauma_components_parts.tickets import (
    _assert_idle,
    _ticket,
    begin_preparation,
    last_update_result,
    pending_rollback_ticket,
    prepared_update,
    record_apply_result,
    remember_prepared,
    retryable_ticket,
)


def _verify_prepared_base(root, stage, ticket, patch, progress):
    """Check the original archive and all local inputs against today's offer."""
    from desktop import maauma_file_patches as patches
    row, = ticket['entries']
    if (row.get('delivery') != ('file_patch' if patch else None)
            or row.get('patch_entry') != patch or (stage/'helper').exists()):
        return False
    if progress is not None:
        # No network bytes for this item. Verification still reports its own sizes.
        progress.transfer('base', 'file_patch' if patch else 'full', None)
    if patch:
        plan = patches.patch_plan(root, stage, row, verify=None, materialize=False, progress=progress)
    else:
        plan = patches.full_plan(updates.contained(stage, row['file']), row['entry'], kind='base', progress=progress)
    try:
        if plan['manifest_name'] != ticket['base_manifest']:
            return False
        updates.require_community_target(plan['manifest'])
        patches.validate_reuse(root, plan['sources'], progress=progress)
        return True
    finally:
        patches.close([plan])


def prepare(root,*,mode=None,progress=None,mirrorchyan_cdk=None,mirrorchyan_prefer_full=False,
            mirrorchyan_prefer_incremental=False):
    updates.require_primary_update()
    community=updates.community_installation(root)
    if mode is None:mode='update' if community else 'pacer'
    if community and mode!='update':_error('community_feature_unavailable')
    if progress is not None:progress.stage('checking')
    if mode not in {'pacer','update'}:_error('invalid_update_mode')
    root,name,installed=updates.installation(root)
    if installed['product_id']!='umaa-public':_error('wrong_product')
    candidate = None
    mirror = None
    if community:
        source_config = service.config(root)
        if mirrorchyan_cdk and (route := service.mirrorchyan_route(source_config)):
            from desktop.mirrorchyan import FullDownload
            if mirrorchyan_prefer_full is True and mirrorchyan_prefer_incremental is True:
                raise service.ServiceError('invalid_download_source')
            mirror = FullDownload(route, mirrorchyan_cdk, prefer_full=mirrorchyan_prefer_full,
                                  prefer_incremental=mirrorchyan_prefer_incremental)
        original_manifest, candidate = begin_preparation(root, name, source_config)
    cleanup_staged_updates(root)
    current={'components':{}} if community else state(root)
    has_pacer='pacer' in current['components']
    private_required=mode=='pacer' or has_pacer
    auth=None;warning=None
    if private_required:
        auth=service.credentials(root,'uma-cut')
        catalog=service.catalog(root)
    else:
        catalog=service.public_catalog(root)
    base_entry=_base_entry(catalog) if mode=='update' else None
    if base_entry and not updates.newer(base_entry.get('version'),installed['version']):base_entry=None
    target_version=base_entry['version'] if base_entry else installed['version']
    if private_required and base_entry:catalog=service.catalog(root,base_version=target_version)
    # An activation may have succeeded while its automatic first download
    # failed. The ordinary update action is also the visible retry path, so use
    # the already opened grant instead of requiring a previously installed module.
    component_entry=_select_component(catalog,target_version) if private_required else None
    if not community and not private_required and updates.contained(root,service.AUTH).is_file():
        try:
            auth=service.credentials(root)
            if 'uma-cut' in auth.get('products',[]):
                service.validate_receipt(auth.get('distribution_receipt'),kind='activation')
                component_entry=_select_component(service.catalog(root,base_version=target_version),target_version)
        except (service.ServiceError,updates.UpdateError,OSError,ValueError) as error:
            warning={'status':'failed','code':str(error) if isinstance(error,(service.ServiceError,updates.UpdateError))
                     else 'pacer_prepare_failed'}
    context={'public_base':not private_required}
    if mirror is not None:context['mirrorchyan_status']='not_needed'
    if warning:context['pacer_warning']=warning
    if mode=='update' and not base_entry and component_entry and has_pacer:
        installed_component=current['components']['pacer']
        if (installed_component.get('base_version')==target_version
                and not updates.newer(component_entry['version'],installed_component.get('version'))):
            return {'ok':True,'status':'current','version':installed['version'],'components':['pacer'],**context}
    if not base_entry and not component_entry:return {'ok':True,'status':'current','version':installed['version'],**context}
    if progress is not None:
        progress.set_items(([('base',base_entry.get('size_bytes'))] if base_entry else [])+
                           ([('authorized_extension',None)] if component_entry else []))
    from desktop import maauma_file_patches as patches
    selection = None
    if candidate and base_entry:
        old_stage, old_ticket = candidate
        if (old_ticket['from_version'] == installed['version'] and old_ticket['base_manifest'] == name
                and old_ticket['entries'][0]['entry'] == base_entry):
            # Resolve the live descriptor even on a cache hit. Catalog errors must
            # propagate, and an unusable cache must not trigger a second lookup.
            selection = patches.select_transfer(root, kind='base', full=base_entry, community=True,
                                                source_version=installed['version'],
                                                community_patches=catalog.get('patches'))
            try:
                reusable = _verify_prepared_base(root, old_stage, old_ticket, selection[0], progress)
            except patches.LocalMismatch:
                selection = (None, 'local_state_mismatch')
            except (updates.UpdateError, OSError, BadZipFile, ValueError, KeyError, TypeError) as exc:
                _logger.debug('Redownloading unusable community archive (%s)', type(exc).__name__)
            else:
                if reusable:
                    remember_prepared(root, old_stage, old_ticket, source_config, original_manifest)
                    if progress is not None:
                        progress.complete_item()
                        progress.stage('preparing')
                    return {'ok':True, 'status':'prepared', 'ticket':str(old_stage/'ticket.json'),
                            'version':target_version, 'components':[], 'requires_exit':True, 'reused':True, **context}
    stage=root/'updates/suite-staged'/uuid.uuid4().hex;stage.mkdir(parents=True)
    updates.write_json(stage/'download.json',{'schema_version':'maauma.suite_download.v1',
        'stage_id':stage.name,'owner_pid':os.getpid()})
    ticket={'schema_version':'maauma.prepared_suite.v1','from_version':installed['version'],'base_version':target_version,
            'base_manifest':name,'trace_id':auth['distribution_receipt']['trace_id'] if component_entry else None,'entries':[]}
    plans=[];prepared=False
    try:
        if base_entry:
            row,plan=patches.prepare_transfer(root,stage,kind='base',full=base_entry,
                source_version=installed['version'],trace_id=None,public=not private_required,progress=progress,
                community_patches=catalog.get('patches') if community else None,selection=selection,mirror=mirror)
            ticket['entries'].append(row);plans.append(plan)
            if plan['manifest_name']!=name:_error('manifest_name_changed')
            if progress is not None:progress.complete_item()
        if component_entry:
            try:
                previous_component=current['components'].get('pacer',{})
                row,plan=patches.prepare_transfer(root,stage,kind='pacer',full=component_entry,
                    source_version=previous_component.get('version'),trace_id=ticket['trace_id'],public=False,progress=progress)
                ticket['entries'].append(row);plans.append(plan)
                if progress is not None:progress.complete_item()
            except (service.ServiceError,updates.UpdateError,OSError,ValueError) as error:
                if progress is not None:progress.fail_item()
                if private_required:raise
                context['pacer_warning']={'status':'failed','code':str(error)
                    if isinstance(error,(service.ServiceError,updates.UpdateError)) else 'pacer_prepare_failed'}
                component_entry=None;ticket['trace_id']=None
        while True:
            try:
                if community:
                    updates.require_community_target(plans[0]['manifest'])
                patches.validate_reuse(root,patches.effective(plans),progress=progress)
                break
            except patches.LocalMismatch as error:
                kind=error.owner
                index=next(i for i,row in enumerate(ticket['entries']) if row['kind']==kind)
                previous_row=ticket['entries'][index]
                if previous_row.get('delivery')!='file_patch':raise
                patches.close([plans[index]])
                row,plan=patches.prepare_transfer(root,stage,kind=kind,full=previous_row['entry'],
                    source_version=previous_row['from_version'],trace_id=ticket['trace_id'],
                    public=kind=='base' and not private_required,progress=progress,
                    force_full=True,fallback_reason='local_state_mismatch',mirror=mirror)
                ticket['entries'][index]=row;plans[index]=plan
                if progress is not None:progress.complete_item()
        if not ticket['entries']:return {'ok':True,'status':'current','version':installed['version'],**context}
        if progress is not None:progress.stage('preparing')
        updates.write_json(stage/'ticket.json',ticket)
        prepared=True
        if community:
            remember_prepared(root, stage, ticket, source_config, original_manifest)
        if mirror is not None:
            context['mirrorchyan_status']=mirror.status
            if mirror.reason:context['mirrorchyan_reason']=mirror.reason
            if mirror.update_type:context['mirrorchyan_update_type']=mirror.update_type
        return {'ok':True,'status':'prepared','ticket':str(stage/'ticket.json'),'version':target_version,
                'components':['pacer'] if component_entry else [],'requires_exit':True,**context}
    finally:
        try:patches.close(plans)
        finally:
            if not prepared:_discard_failed_preparation(root,stage)


def _abandoned_helper(root, stage, parent_pid):
    """The GUI can cancel at its second idle check, before starting the helper."""
    try:
        request = updates.read_json(updates.contained(stage, 'helper/request.json'))
        owner = request.get('parent_pid')
        if (request.get('action') != 'apply' or request.get('ticket') != str(stage / 'ticket.json')
                or (owner != parent_pid and not _download_owner_exited(owner))):
            return False
        path, _ = prepared_update(root, service.config(root))
        return path == request['ticket']
    except (OSError, ValueError, updates.UpdateError, service.ServiceError):
        return False


def launch_install(root,ticket_path,*,parent_pid=None):
    updates.require_primary_update()
    root,stage,ticket=_ticket(root,ticket_path)
    community = updates.community_installation(root)
    if community:
        updates.require_base_ticket(ticket)
    if type(parent_pid) is not int or parent_pid<=0:_error('application_pid_required')
    # Check before telling the UI to close. apply_prepared checks again after
    # the parent exits, covering a task that starts during that interval.
    _assert_idle(root)
    helper=stage/'helper'
    if helper.exists():
        journal_file=stage/'journal.json'
        journal_phase=updates.read_json(journal_file).get('phase') if journal_file.is_file() else None
        live=_live_suite_helpers(root)
        if (live is not None and stage.name not in live and
                (journal_phase in {'rolled_back','rollback_failed'} or
                 (community and not live and journal_phase is None and _abandoned_helper(root, stage, parent_pid)))):
            shutil.rmtree(helper)
        else:
            _error('installer_already_prepared')
    # Installer/service code is standard-library-only. The embedded interpreter
    # keeps its stdlib ZIP and native DLL/PYD files at runtime's top level; game
    # OCR/scientific site-packages are unused here and can exceed Windows path
    # limits after adding a transaction/helper prefix.
    isolated_runtime=helper/'runtime';isolated_runtime.mkdir(parents=True)
    for source in (root/'runtime').iterdir():
        if source.is_file() and source.suffix not in {'.pyc','.pyo'}:
            shutil.copy2(source,isolated_runtime/source.name)
    for module in ('desktop/maauma_service.py','desktop/maauma_components.py','desktop/product_updates.py',
                   'desktop/maauma_file_patches.py','desktop/maauma_direct_delivery.py','desktop/service_transport.py',
                   'desktop/zip_recipe.py','desktop/update_progress.py','desktop/update_connectivity.py',
                   'desktop/__init__.py','scripts/maauma_service.py'):
        source=Path(__file__).resolve().parents[1]/module;target=helper/'backend'/module
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    parts_source = Path(__file__).resolve().with_name('maauma_components_parts')
    parts_target = helper / 'backend/desktop/maauma_components_parts'
    parts_target.mkdir()
    for filename in ('__init__.py', 'files.py', 'archives.py', 'maintenance.py', 'tickets.py', 'installation.py'):
        shutil.copy2(parts_source / filename, parts_target / filename)
    # The source tree uses a namespace package for scripts; an isolated helper
    # supplies its own empty package initializer instead of copying a missing file.
    (helper/'backend/scripts/__init__.py').write_text('',encoding='utf8')
    (helper/'runtime/python311._pth').write_text('python311.zip\n.\nLib/site-packages\n../backend\nimport site\n',encoding='utf8')
    request=helper/'request.json';updates.write_json(request,{'action':'apply','ticket':str(stage/'ticket.json'),
                                                            'parent_pid':parent_pid,'restart':True})
    arguments=['-B','-X','utf8',str(helper/'backend/scripts/maauma_service.py'),
               '--root',str(root),'--request-file',str(request)]
    return {'ok':True,'status':'installer_ready','helper_executable':str(helper/'runtime/python.exe'),
            'helper_arguments':arguments,'helper_working_directory':str(helper),
            'requires_exit':True,'ticket':str(stage/'ticket.json')}
