"""Standalone panel requests and run state for a configured connection."""
from copy import deepcopy
import json
import logging
from pathlib import Path

from scripts.larc_umaa_host import PacerHost
from core.career_execution_guard import reject_unsupported
from .diagnostics import capture_probe, runtime_capture_info, runtime_race_error


logger = logging.getLogger(__name__)


class StandaloneHost(PacerHost):
    def _sync_workflow_career(self):
        if self.run_root and self.mode == 'career':
            from scripts.career_batch_runtime import current_run
            self.run_root = current_run(self.run_root, self.endpoint)
            if self._successful_career:
                self._successful_career = current_run(self._successful_career, self.endpoint)

    def _require_adb(self):
        path = self._connection['adb_path']
        if not path or not Path(path).is_file():
            raise ValueError('请先选择本机模拟器自带的adb.exe，保存连接配置。')

    def records(self,endpoint,mode='career'):
        if mode=='career' and self._center_enabled:
            from core.career_panel_presets import records
            return records(self.root,endpoint)
        return super().records(endpoint,mode)

    def checked_run(self,value,endpoint=None):
        if self._center_enabled:
            from core.career_panel_presets import record_for_path
            row=record_for_path(value,root=self.root,endpoint=endpoint or self.endpoint)
            if not row['can_resume']:raise ValueError(row['resume_reason'])
            return Path(row['path'])
        return super().checked_run(value,endpoint)

    def _current_record(self,mode=None):
        state=self.service.snapshot()['state'] if self.service else 'idle'
        from scripts.larc_umaa_host import ACTIVE
        mode=self.mode if state in ACTIVE else mode or self._view_mode
        if mode=='career' and self._career_presets is not None:
            active=self.run_root if state in ACTIVE else self._successful_career
            return self._career_presets.current_record(active_root=active)
        if self._panel_presets is None:
            return None
        active=self.run_root if state in ACTIVE and self.mode=='cut' else self._successful_batch
        record=self._panel_presets.current_record(active_root=active)
        return dict(record, can_continue_as_career=False) if record else record

    def continue_cut_as_career(self,request):
        reject_unsupported()

    def start_cut(self,request,endpoint,options):
        reject_unsupported()

    def snapshot(self, endpoint=None,mode=None,selected_run_root=None):
        self._sync_workflow_career()
        # History is display-only. A new start never receives its run_root.
        current=self._current_record(mode or self._view_mode)
        result=super().snapshot(endpoint,mode or self._view_mode,selected_run_root)
        if result.get('mode')!=self.mode:
            # A stopped service belongs to its original mode. Its old
            # counters/error must not become the other mode's live status.
            result['control']={'state':'idle','runtime':None,'tap_in_flight':False}
        # Historical diagnostics alone do not establish a current run.
        from scripts.larc_umaa_host import ACTIVE
        if (result.get('mode')=='career' and result.get('control',{}).get('state') not in ACTIVE
                and isinstance(result.get('record'),dict) and not result['record']
                and isinstance(current,dict) and current.get('path')):
            try:
                diagnostic_root=Path(current['path']).resolve(strict=True)
                if (diagnostic_root.parent==(self.root/'runs').resolve()
                        and diagnostic_root.name.startswith('larc_panel_') and diagnostic_root.is_dir()):
                    summaries=[path for path in diagnostic_root.glob('autonomous_*/summary.json')
                        if path.resolve().parent.parent==diagnostic_root]
                    if summaries:
                        from scripts.larc_umaa_host import read_json,entry_diagnostics
                        from scripts.pacer_stop_diagnostics import extract_stop_diagnostics
                        summary_path=max(summaries,key=lambda path:path.stat().st_mtime)
                        try:
                            st=summary_path.stat()
                            diag_key=(str(summary_path),st.st_mtime_ns,st.st_size)
                        except OSError:
                            diag_key=None
                        diag_cache=getattr(self,'_history_diagnostic_cache',None)
                        if diag_key is not None and isinstance(diag_cache,tuple) and diag_cache[0]==diag_key:
                            result['record']=deepcopy(diag_cache[1])
                        else:
                            summary=read_json(summary_path)
                            if isinstance(summary,dict) and summary:
                                diagnostic={'diagnostic_run_id':diagnostic_root.name}
                                if isinstance(summary.get('status'),str):diagnostic['summary_status']=summary['status']
                                if summary.get('status') not in {'running','dry_run','completed','batch_limit_reached',
                                        'year_checkpoint','continuation_checkpoint','cut_farming_checkpoint','reattach'}:
                                    for key in ('stop_reason','error','error_type'):
                                        if isinstance(summary.get(key),str):diagnostic[key]=summary[key]
                                diagnostic['entry_diagnostics']=entry_diagnostics(summary)
                                diagnostic['stop_diagnostics']=extract_stop_diagnostics(summary,summary_path)
                                try:
                                    from desktop.native_stop_diagnostics import augment_stop_record
                                    augment_stop_record(diagnostic,summary,summary_path)
                                except Exception:
                                    logger.debug("Native stop details are unavailable", exc_info=True)
                                if diag_key is not None:
                                    self._history_diagnostic_cache=(diag_key,diagnostic)
                                result['record']=deepcopy(diagnostic)
            except Exception:
                logger.debug("Could not read the historical career summary", exc_info=True)
        if (self._realtime_luck is not None and selected_run_root is None
                and result.get('control',{}).get('state') not in ACTIVE
                and isinstance(current,dict) and current.get('path')):
            try:
                from scripts.larc_umaa_host import read_json
                idle_mode=result.get('mode')
                idle_root=Path(current['path']).resolve(strict=True)
                if idle_mode=='cut':
                    from core.panel_history import read_legacy_archive, legacy_archive_snapshot
                    b_path,b_data,b_cfg=read_legacy_archive(idle_root,root=self.root,endpoint=endpoint)
                    cand=legacy_archive_snapshot(b_path,b_data,b_cfg).get('current_attempt_root')
                    idle_root=Path(cand).resolve(strict=True) if cand else None
                if (idle_root is not None and idle_root.is_relative_to((self.root/'runs').resolve())
                        and (result.get('realtime_luck') or {}).get('run_id')!=idle_root.name):
                    idle_rec={**read_json(idle_root/'progress.json')}
                    if isinstance(result.get('record'),dict) and result['record'].get('summary_status'):
                        idle_rec['summary_status']=result['record']['summary_status']
                    result['realtime_luck']=self._realtime_luck.snapshot(idle_root,idle_rec,idle_mode,live=False)
            except Exception:
                logger.debug("Could not read the historical luck snapshot", exc_info=True)
        from scripts.career_workflow_host import cold_handoff, snapshot as workflow_snapshot
        result['workflow']=workflow_snapshot(self)
        if (self._center_enabled and self.service is None and self.run_root is None
                and not selected_run_root and endpoint == self._connection_endpoint
                and result['control']['state']=='idle'):
            manual=cold_handoff(result,current,result['workflow'])
            if manual:
                # Display only. No controller ownership or acknowledgement on a read.
                result.update(run_root=current['path'],manual_handoff=manual,cut=current.get('cut'))
                result['record']['manual_handoff']=manual
                result['workflow'].update(can_resume=False,resume_reason='请完成人工交接后确认继续本局。')
        result['current_record']=current
        result['can_continue_as_career']=False
        if current and current.get('career_handoff_reason'):result['career_handoff_reason']=current['career_handoff_reason']
        result['pacer_center']=self._center_enabled
        result['allowed_modes']=['career'] if self._center_enabled else []
        result['runtime_capture']=runtime_capture_info(result,self.root)
        if error:=runtime_race_error(result,self.root):result['record']['error']=error
        try:
            from desktop.larc_ai_status import for_host
            result['ai_status']=for_host(self,self.root,snapshot=result)
        except Exception:
            logger.debug("AI status display is unavailable", exc_info=True)
        try:
            from desktop.pacer_stop_context import annotate
            annotate(result,self.root)
        except Exception:
            logger.debug("Could not annotate the stop context", exc_info=True)
        return result

    def dispatch(self,request):
        endpoint = self._connection_endpoint
        if request.get('action') == 'snapshot' and request.get('update_check') is True:
            # Local update checks require only live control state. Do not read
            # historical runs, load presets, select a device or change the view.
            if request.get('endpoint', endpoint) != endpoint:
                raise ValueError('设备与已保存连接配置不同。')
            control = self.service.snapshot() if self.service else {'state': 'idle'}
            return {'control': {'state': control['state'], 'tap_in_flight': control.get('tap_in_flight', False)},
                    'closing': self.closing}
        self._sync_workflow_career()
        from scripts.larc_umaa_host import ACTIVE
        action=request.get('action')
        from scripts.career_workflow_host import ACTIONS as WORKFLOW_ACTIONS,dispatch as workflow_dispatch
        if action in WORKFLOW_ACTIONS:
            if not self._center_enabled:raise ValueError('当前安装不支持育成工作流。')
            if request.get('endpoint',endpoint)!=endpoint:raise ValueError('设备与已保存连接配置不同。')
            if action=='start_workflow':
                self._require_adb()
                identifier=request.get('request_id')
                canonical=json.dumps(request,sort_keys=True,ensure_ascii=False)
                if identifier in self.responses:
                    old,result=self.responses[identifier]
                    if old!=canonical:raise ValueError('request_id_conflict')
                    return result
            result=workflow_dispatch(self,request,endpoint=endpoint)
            if action=='start_workflow':
                self._view_mode = self.mode
                self._sync_workflow_career()
                if self.mode == 'career':self._successful_career = self.run_root
                self.responses[identifier]=canonical,result
            return result
        from desktop.larc_panel_local_actions import LOCAL_ACTIONS,handle
        if action in LOCAL_ACTIONS:
            return handle(self,request,root=self.root,center_enabled=self._center_enabled)
        if action in {'runtime_stop_evidence','prepare_runtime_stop_report','submit_runtime_stop_report'}:
            from desktop.runtime_stop_reports import dispatch_for_host
            return dispatch_for_host(self,request)
        if action=='export_stop_diagnostics':
            from desktop.native_stop_diagnostics import export_for_host
            return export_for_host(self,request)
        if action=='continue_cut_as_career':
            reject_unsupported()
        state=self.service.snapshot()['state'] if self.service else 'idle'
        mode=request.get('mode',self.mode if state in ACTIVE else self._view_mode)
        if mode == 'cut' and action in {'start','resume','resume_manual_handoff'}:
            reject_unsupported()
        if mode not in (('career','cut') if self._center_enabled else ('cut',)):raise ValueError('当前不支持该模式。')
        if action in {'list','snapshot'} and state in ACTIVE:
            # A newly opened view discovers the owned task; it cannot switch it.
            mode=self.mode;request={**request,'run_root':str(self.run_root)}
        if state in ACTIVE and (mode!=self.mode or request.get('run_root') not in (None,str(self.run_root))):
            raise ValueError('当前任务运行或暂停中，请先结束本轮；不能更换模式或记录。')
        if request.get('endpoint',endpoint)!=endpoint:raise ValueError('设备与已保存连接配置不同。')
        request={**request,'mode':mode,'endpoint':endpoint}
        self._view_mode=mode
        if action in {'pushplus_settings','save_pushplus_token','test_pushplus_notification'}:
            from desktop import pushplus_settings
            if action=='pushplus_settings':return pushplus_settings.status(self.root)
            if action=='save_pushplus_token':return pushplus_settings.save(self.root,request.get('token'))
            return pushplus_settings.test_notification(self.root)
        if request.get('action')=='validate_event_preferences':
            from core.auto_trainer.larc_event_library import normalize_preferences
            return {'preferences':normalize_preferences(
                request.get('preferences',{}),scenario_id=request.get('scenario_id'))}
        if request.get('action')=='search_events':
            from core.auto_trainer.larc_event_catalog import search_events
            return search_events(request.get('query',''),keys=request.get('keys'),limit=request.get('limit',40))
        if request.get('action')=='deck_main_events':
            from core.auto_trainer.larc_event_catalog import deck_main_events
            return deck_main_events(request.get('card_ids') or [])
        if request.get('action')=='list_reviews':
            from core.auto_trainer.career_review_export import list_career_reviews
            return {'records':list_career_reviews(self.root,mode=mode)}
        if request.get('action')=='export_review':
            from core.auto_trainer.career_review_export import export_career_review
            return export_career_review(self.root,request.get('run_id'))
        if request.get('action')=='compare_review_preferences':
            from core.auto_trainer.larc_preferences_review import export_comparison
            preferences=request.get('preferences')
            if 'profile' in request:
                from desktop.scoring_exchange import checked_profile
                if 'preferences' in request:raise ValueError('请提供完整评分方案或本机设置，不要同时提供两份。')
                preferences=checked_profile(request['profile'])['preferences']
            return export_comparison(self.root,request.get('run_id'),preferences)
        if request.get('action')=='probe_device':
            self._require_adb()
            return capture_probe(self._connection)
        if request.get('action')=='capture_parent_picker_slot':
            if state in ACTIVE:
                return {'ok':False,'message':'当前育成正在运行，请暂停或结束后再读取当前种马画面。'}
            self._require_adb()
            from .diagnostics import capture_parent_picker_slot
            return capture_parent_picker_slot(self._connection, expected_source=request.get('expected_source'))
        if (action in {'resume_manual_handoff','end_manual_handoff_task','update_manual_handoff_plan'}
                and (not self._center_enabled or mode!='career')):
            raise ValueError('人工交接及暂停计划仅用于育成中心的普通育成。')
        # Editing a pause plan is record-only, including while input is in
        # flight. Only an actual start/continue needs the existing ADB gate.
        if request.get('action') in {'start','resume','resume_manual_handoff'}:self._require_adb()
        if request.get('action') not in {'list','snapshot','start','resume','resume_manual_handoff','end_manual_handoff_task','update_manual_handoff_plan','pause','stop','close','continuation_schema','decision_preferences_schema','validate_decision_preferences','preview_decision_preferences'}:
            raise ValueError('当前不支持此操作。')
        if action in {'list','snapshot'}:
            from core.panel_history import panel_history_read
            with panel_history_read():
                result = super().dispatch(request)
                if action == 'list':
                    result['current_record'] = result['snapshot']['current_record']
                    result['pacer_center'] = self._center_enabled
                    if mode == 'career':
                        result['career_presets'] = self._career_presets.payload(active_root=self._successful_career)
                    elif self._panel_presets is not None:
                        result['cut_presets'] = self._panel_presets.payload(active_root=self._successful_batch)
                    else:
                        result['cut_presets'] = {'selected_id': 1, 'slots': [], 'read_only': True}
                return result
        replayed=request.get('request_id') in self.responses
        result=super().dispatch(request)
        if action in {'resume_manual_handoff','end_manual_handoff_task'} and result.get('mode') == 'cut':
            mode = self._view_mode = 'cut'
        if action in {'start','resume','resume_manual_handoff'} and not replayed and result.get('run_root'):
            if mode=='career':self._successful_career=Path(result['run_root']).resolve()
            else:self._successful_batch=Path(result['run_root']).resolve()
        result['current_record']=self._current_record(mode)
        result['pacer_center']=self._center_enabled
        return result
