"""Standalone panel requests and run state for a configured connection."""
from copy import deepcopy
import json
import logging
from pathlib import Path

from scripts.larc_umaa_host import PacerHost
from core.career_execution_guard import current_sieve_attempt, require_advanced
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
        endpoint = self._connection_endpoint
        state=self.service.snapshot()['state'] if self.service else 'idle'
        from scripts.larc_umaa_host import ACTIVE
        mode=self.mode if state in ACTIVE else mode or self._view_mode
        if mode=='career' and self._career_presets is not None:
            active=self.run_root if state in ACTIVE else self._successful_career
            return self._career_presets.current_record(active_root=active)
        active=self.run_root if state in ACTIVE and self.mode=='cut' else self._successful_batch
        row=self._panel_presets.current_record(active_root=active)
        from core.career_access import advanced_mounted
        if self._center_enabled and row and advanced_mounted():
            row={**row,'can_continue_as_career':False}
            try:
                if state in ACTIVE:raise ValueError('请等待本局停止后再继续养成。')
                from core.career_panel_presets import handoff_candidate
                handoff_candidate(self.root,endpoint,batch_root=row.get('path'))
                row['can_continue_as_career']=True
            except (OSError,ValueError,TypeError,KeyError) as exc:row['career_handoff_reason']=str(exc)
        return row

    def continue_cut_as_career(self,request):
        require_advanced()
        endpoint = self._connection_endpoint
        from scripts.larc_umaa_host import ACTIVE
        if not self._center_enabled:raise ValueError('当前版本只提供刷切。')
        if self.closing or self.service and self.service.snapshot()['state'] in ACTIVE:
            raise ValueError('请等待原任务完成停止，不能在运行或暂停中交接。')
        if request.get('options') is not None or request.get('run_root') is not None:
            raise ValueError('继续养这局沿用当前保留局及原设置，不接受另一局或新参数。')
        busy=self.snapshot(endpoint,'cut')
        if busy['device_owner'] or busy['daily_pending']:
            raise ValueError('同设备仍被日活或其他任务占用，请停止原任务后再继续。')
        from core.career_panel_presets import handoff_candidate,save_cut_handoff
        path,origin,config,attempt=handoff_candidate(self.root,endpoint)
        options=self.settings(path)
        from scripts.larc_control_window import build_argv
        build_argv(path,options.get('max_actions',72),device_port=int(endpoint.rsplit(':',1)[1]))
        save_cut_handoff(path,endpoint,origin,config,attempt,options,root=self.root)
        result=super().start({'action':'start','mode':'career','endpoint':endpoint,
            'run_root':str(path),'request_id':request['request_id']})
        self._view_mode='career';self._successful_career=path
        result['current_record']=self._current_record('career')
        return result

    def start_cut(self,request,endpoint,options):
        require_advanced()
        if request.get('run_root') or not request.get('new_cycle'):
            return super().start_cut(request,endpoint,options)
        if request.get('new_cycle') is not True or request.get('take_over_current') is not True:
            raise ValueError('开始新一轮需要明确接手当前育成。')
        from scripts.larc_panel_setup import parse_strategy_options
        from scripts.larc_umaa_cut import cut_options,create_batch,create_cut_control_service,read_json
        from scripts.larc_panel_runner import submit_button
        strategy,_=parse_strategy_options(options.get('strategy','baseline'),25)
        requested_policy=options.get('larc_policy')
        if requested_policy is None and strategy!='baseline':requested_policy={'variant':strategy}
        strategy='baseline'
        # The explicit new-cycle request authorizes current-page takeover;
        # this flag is not a claim that the game is on its first turn.
        config,template=cut_options({**(options.get('cut') or {}),'setup_confirmed':True},
            endpoint=endpoint,strategy=strategy,root=self.root)
        previous=self._current_record('cut')
        transaction=None
        if previous and previous.get('path'):
            old=read_json(Path(previous['path'])/'cut_farming.json')
            pending=old.get('pending_action') or {}
            if pending.get('state') in {'confirm_tp_refill','continue_support','confirm_start','confirm_career_start'}:
                transaction={'batch_root':previous['path'],'pending_action':pending,
                    'status':'unconfirmed_previous_transaction; never_replayed'}
        path=create_batch(self.root,config,template=template,
            shared_skill_lists=options.get('shared_skill_lists'),
            decision_preferences=(options.get('cut') or {}).get('decision_preferences'),
            ai_options=(options.get('cut') or {}).get('ai_options'),larc_policy=requested_policy,support_profile=options.get('support_profile'),
            mid_skill_learning=options.get('mid_skill_learning'),
            early_skill_allowlist=options.get('early_skill_allowlist',[]),race_retry=options.get('race_retry'))
        if self.service:self.service.close()
        self.run_root,self.endpoint,self.mode=path,endpoint,'cut'
        port=int(endpoint.rsplit(':',1)[1])
        self.service=(self.cut_service_factory or create_cut_control_service)(
            self.root/'runs/umaa-panel-control'/str(port),{'current':{
                'batch_root':str(path),'config':config.public_dict(),'template_root':template,
                'resume':False,'entry_mode':'current_career','previous_transaction':transaction}},
            umaa_root=self.umaa_root,lease=self.lease)
        submit_button(self.service,'start',request_id=request['request_id'],profile_id='current')
        return self.snapshot()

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
                    from scripts.larc_umaa_cut import checked_batch,cut_snapshot
                    b_path,b_data,b_cfg=checked_batch(idle_root,root=self.root,endpoint=endpoint)
                    cand=cut_snapshot(b_path,b_data,b_cfg).get('current_attempt_root')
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
        result['can_continue_as_career']=bool(current and current.get('can_continue_as_career'))
        if current and current.get('career_handoff_reason'):result['career_handoff_reason']=current['career_handoff_reason']
        result['pacer_center']=self._center_enabled
        from core.career_access import advanced_mounted
        result['allowed_modes']=(['career'] if self._center_enabled else []) + (['cut'] if advanced_mounted() else [])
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
            if not self._center_enabled:raise ValueError('工作流仅用于私有育成中心。')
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
            require_advanced()
            identifier=request.get('request_id')
            if not isinstance(identifier,str) or not 8<=len(identifier)<=128:raise ValueError('request_id_required')
            canonical=json.dumps(request,sort_keys=True,ensure_ascii=False)
            if identifier in self.responses:
                old,result=self.responses[identifier]
                if old!=canonical:raise ValueError('request_id_conflict')
                return result
        state=self.service.snapshot()['state'] if self.service else 'idle'
        mode=request.get('mode',self.mode if state in ACTIVE else self._view_mode)
        if mode == 'cut' and action in {'start','resume','resume_manual_handoff'}:
            require_advanced()
        if mode not in (('career','cut') if self._center_enabled else ('cut',)):raise ValueError('当前安装版本只提供刷切。')
        if action in {'list','snapshot'} and state in ACTIVE:
            # A newly opened view discovers the owned task; it cannot switch it.
            mode=self.mode;request={**request,'run_root':str(self.run_root)}
        sieve_manual = False
        if (self._center_enabled and self.mode == 'cut' and request.get('run_root')
                and ((action == 'resume_manual_handoff' and mode == 'career' and state == 'paused')
                     or (action == 'end_manual_handoff_task' and state in {'paused','idle','stopped'}))
                and request.get('endpoint') == endpoint == self.endpoint):
            current = current_sieve_attempt(request['run_root'], root=self.root, endpoint=endpoint)
            if current is not None:
                attempt, batch, _ = current
                sieve_manual = batch == self.run_root and Path(request['run_root']).resolve() == attempt
        if state in ACTIVE and not sieve_manual and (mode!=self.mode or request.get('run_root') not in (None,str(self.run_root))):
            raise ValueError('当前任务运行或暂停中，请先结束本轮；不能更换模式或记录。')
        if request.get('endpoint',endpoint)!=endpoint:raise ValueError('设备与已保存连接配置不同。')
        request={**request,'mode':mode,'endpoint':endpoint}
        self._view_mode='cut' if sieve_manual else mode
        if action=='continue_cut_as_career':
            if mode!='cut':raise ValueError('请从刷切已保留局继续养成。')
            self._require_adb()
            result=self.continue_cut_as_career(request)
            self.responses[identifier]=canonical,result
            return result
        if action in {'pushplus_settings','save_pushplus_token','test_pushplus_notification'}:
            from desktop import pushplus_settings
            if action=='pushplus_settings':return pushplus_settings.status(self.root)
            if action=='save_pushplus_token':return pushplus_settings.save(self.root,request.get('token'))
            return pushplus_settings.test_notification(self.root)
        if request.get('action')=='validate_event_preferences':
            from core.auto_trainer.larc_event_library import normalize_preferences
            return {'preferences':normalize_preferences(request.get('preferences',{}))}
        if request.get('action')=='search_events':
            from core.auto_trainer.larc_event_catalog import search_events
            return search_events(request.get('query',''),keys=request.get('keys'),limit=request.get('limit',40))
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
        if (action in {'resume_manual_handoff','end_manual_handoff_task','update_manual_handoff_plan'}
                and (not self._center_enabled or mode!='career' and not sieve_manual)):
            raise ValueError('人工交接及暂停计划仅用于育成中心的普通育成。')
        # Editing a pause plan is record-only, including while input is in
        # flight. Only an actual start/continue needs the existing ADB gate.
        if request.get('action') in {'start','resume','resume_manual_handoff'}:self._require_adb()
        if request.get('action') not in {'list','snapshot','start','resume','resume_manual_handoff','end_manual_handoff_task','update_manual_handoff_plan','pause','stop','close','continuation_schema','decision_preferences_schema','validate_decision_preferences','preview_decision_preferences'}:
            raise ValueError('独立刷切不支持此操作。')
        if action in {'list','snapshot'}:
            from scripts.larc_umaa_cut import panel_history_read
            with panel_history_read():
                result = super().dispatch(request)
                if action == 'list':
                    result['current_record'] = result['snapshot']['current_record']
                    result['pacer_center'] = self._center_enabled
                    if mode == 'career':
                        result['career_presets'] = self._career_presets.payload(active_root=self._successful_career)
                    else:
                        result['cut_presets'] = self._panel_presets.payload(active_root=self._successful_batch)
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
