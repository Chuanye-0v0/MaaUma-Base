"""Build the career review bundle and export its saved artifacts."""

from .turn_review import _training


def _build_career_review(hooks, run_root, *, package_root=None):
    from core.auto_trainer.run_support_profile import evidence as support_evidence
    run=hooks.Path(run_root).resolve();issues=[]
    def read(path, issues=None, *, check_run=True):
        return hooks._read_run(path,run,issues,check_run=check_run)
    progress=read(run/'progress.json',issues,check_run=False)
    if progress.get('run_session_id')!=run.name:raise ValueError('复盘局号与记录不一致。')
    goal=read(run/'goal.json',issues)
    source=hooks._review_source(run,progress)
    config=source['config'];attempt=source['attempt'];mode=source['mode']
    profile_path=run/'session/support_card_profile.json'
    profile=read(profile_path,check_run=False)
    profile_status=('missing' if not profile_path.exists() else 'unreadable' if not profile else
        'run_mismatch' if profile.get('run_session_id')!=run.name else
        'recorded' if profile.get('cards') else 'empty')
    if profile_status!='recorded':profile={}
    roster=read(run/'session/larc_member_roster.json')
    summaries=[];rows={}
    for folder in sorted(run.glob('autonomous_*')):
        path=folder/'summary.final.json'
        if not path.is_file():path=folder/'summary.json'
        if not path.is_file():continue
        summary=read(path,issues)
        if not summary:continue
        summaries.append(summary)
        for row in summary.get('turns',[]):
            local=hooks._local_reference(row.get('output',''),run)
            if local is not None:rows[local]=row
    observations=[]
    for path in sorted(run.glob('autonomous_*/turn_*/pipeline_report.json')):
        wrapper=read(path,issues);report=wrapper.get('report') or {}
        if not wrapper:continue
        if any(report.get(key) not in (None,run.name) for key in ('run_id','run_session_id')):
            issues.append({'file':path.name,'reason':'record_run_mismatch'});continue
        stages=report.get('stages') or {};live=stages.get('live_loop') or {}
        sidecar=read(path.parent/'capture/training_options.generated.json')
        decision_state=read(path.parent/'decision/turns/turn_000/state.json')
        row=rows.get(path.parent.resolve(),{})
        match=hooks.re.match(r'turn_(\d+)',path.parent.name)
        turn=row.get('turn_index',int(match[1]) if match else None)
        decision=live.get('decision') or {}
        ss=(stages.get('larc_ss') or {}).get('comparison') or {}
        ss_snapshot=read(path.parent/'capture/ss_comparison_snapshot.json')
        ss_state=ss_snapshot.get('state') or {}
        ss_source=(ss_snapshot.get('preview') or {}).get('source') or {}
        if (ss_state.get('turn')!=turn or ss_source.get('run_session_id',run.name)!=run.name):
            ss_snapshot={}
        if not ss and ss_snapshot:ss=ss_snapshot.get('decision') or {}
        scored=[s for s in (decision.get('scored_candidates') or ss.get('training_candidates') or []) if isinstance(s,dict)]
        selected_state=decision_state or (ss_snapshot.get('state') if ss.get('selected') else None) or {}
        options=selected_state.get('training_options') or sidecar.get('training_options') or []
        if isinstance(options,dict):options=list(options.values())
        state_before=hooks._state(selected_state or sidecar.get('state_context') or row.get('before'))
        page=stages.get('training_page_observation') or {}
        current_stats=state_before['stats']
        if (page.get('is_valid') is True and page.get('consensus_complete') is True
                and page.get('turn_index')==turn and page.get('run_session_id',run.name)==run.name
                and isinstance(page.get('current_stats'),dict)):
            current_stats={**page['current_stats'], **{key: value for key,value in current_stats.items() if value is not None}}
        previews=[_training(hooks,o,current_stats=current_stats) for o in options if isinstance(o,dict)]
        existing={o.get('training_type') for o in previews}
        missing=[tab for tab in hooks.TABS if tab not in existing]
        execution=row.get('execution') or live.get('execution') or {}
        selected=hooks._pick(decision,'action','target','reason','confidence','risk_flags')
        if not selected and ss:
            selected={'action':'ss' if ss.get('selected') else ss.get('local_action'),
                      'target':ss.get('local_target'),'reason':ss.get('reason')}
        observations.append({'observation_id':path.parent.relative_to(run).as_posix(),
            'turn_index':turn,'status':report.get('status'),'pipeline_code':wrapper.get('code'),
            'policy_version':row.get('policy_version') or ss.get('policy_version') or next((s.get('policy_version') for s in scored if s.get('policy_version')),None),
            'state_before':state_before,
            'training_basis':('decision_state' if decision_state.get('training_options') else
                'ss_comparison_snapshot' if selected_state.get('training_options') else 'capture_sidecar'),
            'trainings':previews,'missing_training_tabs':missing,
            'candidates':[hooks._score(s) for s in scored if isinstance(s,dict)],
            'ss_comparison':hooks._ss_review(ss,ss_snapshot),
            'ss_information':hooks._information_review(stages.get('larc_ss_information')
                or (stages.get('capture') or {}).get('larc_ss_information')),
            'selected':selected,'consumed':row.get('turn_consumed'), 'kind':row.get('kind'),
            'execution':hooks._pick(execution,'performed','tap_performed','is_valid','reason','target','confirmation_mode','required_event_choice'),
            'timing':hooks._clean(report.get('pipeline_timing')),
            'home_preparation':hooks._pick(row.get('home_preparation'),'provider_seconds','cut_check_seconds',
                'outing_prepare_seconds','total_seconds','scope'),
            'ss_preview_reading':{'unchanged_ui_cache_hits':sum(
                (step.get('result') or {}).get('frame_safety',{}).get('text_source')=='larc_ss_unchanged_ui_cache'
                for step in (stages.get('larc_ss') or {}).get('step_reports',[])),
                'steps':[{'reason':(step.get('result') or {}).get('reason'),
                    **hooks._pick((step.get('result') or {}).get('reader_timing'),'connection_size_seconds',
                        'capture_seconds','text_seconds','planning_seconds','text_source')}
                    for step in (stages.get('larc_ss') or {}).get('step_reports',[])]},
            'capture':hooks._pick(stages.get('capture'),'capture_transport','capture_backend_details','capture_timings',
                'candidate_quality_refresh','primary_gain_occlusion','is_valid','errors','reason','stop_reason')})
    choices=[]
    for path in sorted(run.glob('autonomous_*/**/event_*/report.json')):
        report=read(path,issues)
        event_turn=next((hooks.re.match(r'turn_(\d+)',part) for part in path.relative_to(run).parts if hooks.re.match(r'turn_(\d+)',part)),None)
        for index,step in enumerate(report.get('step_reports',[])):
            result=step.get('result') or {};decision=result.get('decision') or {};evidence=decision.get('evidence') or {}
            selection=evidence.get('event_selection') or {}
            choices.append({'observation_id':path.parent.relative_to(run).as_posix()+f'/step{index+1}',
                'turn_index':int(event_turn[1]) if event_turn else None,'turn_basis':'action_turn_from_report_folder',
                'performed':result.get('performed'),'reason':result.get('reason'),
                'observed_text':hooks._clean((evidence.get('screen_text') or {}).get('normalized_text')),
                'selection':hooks._pick(selection,'status','reason','choice_index','expected_event','event_id','story_id',
                    'event_policy_version','effect_basis','candidates','vitality','vitality_basis','matched_rule_ids',
                    'unknown_fields','training_basis','energy_comparison','effective_preferences','preference_read','title_match','title_resolution','identity_basis','trainee_identity_basis','acupuncture_policy','acupuncture_decision',
                    'last_training_basis','last_training_action','energy_gap_reference_points','capacity_basis',
                    'recovery_priority_basis','catalog_reference','mei_unlock_policy','mei_unlock_decision','meal_preference')})
    events=read(run/'session/event_progress.json')
    mei_session=read(run/'session/larc_friend_outing.json')
    if mei_session.get('run_session_id')!=run.name:mei_session={}
    menu_files=list(run.glob('autonomous_*/menu_*.json'))
    latest_menu=read(max(menu_files,key=lambda p:p.stat().st_mtime)) if menu_files else {}
    ss_matches=[]
    for entry in roster.get('ss_execution_participants',[]):
        receipt=entry.get('receipt') or {};people=entry.get('participants_observation') or {}
        comparison=next((o['ss_comparison'] for o in observations if o['turn_index']==receipt.get('turn_index')
                         and o['kind']=='ss' and o.get('consumed') is True),{})
        ss_matches.append({'turn_index':receipt.get('turn_index'),'tap_performed':receipt.get('tap_performed'),
            'kind':comparison.get('kind'),'expected_count':people.get('expected_count'),
            'visible_portrait_count':people.get('visible_portrait_count'),
            'participants':[hooks._participant(p) for p in people.get('participants',[])]})
    latest=summaries[-1] if summaries else {}
    closed=(latest.get('career_complete') is True or mode=='cut' and attempt.get('status') in
            {'abandoned','abandoned_and_restarted','completed','career_complete'})
    result={'schema_version':hooks.SCHEMA,'created_at_utc':hooks.datetime.now(hooks.timezone.utc).isoformat(),
        'scope':'one career; existing observations and optional saved stop diagnostic; no credentials',
        'units':{'vitality':'bar percent','vitality_delta':'game points unless preview says percent',
            'bond':'approximate observed bar ratio, not an exact bond value','charge':'filled cells and current training preview cells',
            'unknown':'null/unknown stays unknown; no retroactive recognition from deleted screenshots'},
        'run':{'run_id':run.name,'mode':mode,'character':hooks._pick(config,'character_id','character_name','support_deck','borrow_card_id'),
            **({'cut_origin':source['cut_origin']} if source.get('cut_origin') else {}),
            'progress':hooks._pick(progress,'next_turn','actions_completed'),
            'status':latest.get('status'),'stop_reason':hooks._clean(latest.get('stop_reason')),'error':hooks._clean(latest.get('error')),
            'observed_policy_versions':sorted({str(s['policy_version']) for s in [*summaries,*observations] if s.get('policy_version')}),
            'career_complete':latest.get('career_complete'), 'attempt_status':attempt.get('status'),
            'partial_snapshot':not closed},
        'goal':hooks._pick(goal,'scenario','target_stats','risk_tolerance','training_failure_rate_limit','larc_policy','event_preferences'),
        'strategy_identity':hooks._strategy_identity(goal),
        'supports':[hooks._pick(card,'slot','card_id','character_id','name','title','type','rarity','level','limit_breaks','actual_effects','source','actual_effects_source')
                    for card in profile.get('cards',[])],
        'support_profile_status':profile_status,
        'support_profile_evidence':hooks._clean(support_evidence(run,run.name)),
        'final_roster_labels':[hooks._pick(member,'member_id','character_id','character_name','appearance_id','member_kind','matched_card_id')
                               for member in roster.get('members',[])],
        'observations':observations,'event_choices':choices,
        'ai_decision':hooks._ai_review(run),
        'cut_checks':[{'turn_index':int(match[1]),**hooks._pick(check,'state','check_reason')}
            for summary in summaries for check in summary.get('cut_farming_checks',[])
            if check.get('state') in {'present','absent','unknown'}
            and (match:=hooks.re.search(r'(?:^|[\\/])cut_status_(\d+)(?:[\\/]|$)',str(check.get('source',''))))] if mode=='cut' or source.get('cut_origin') else [],
        'training_failure_event':hooks._clean(attempt.get('training_failure_event')),
        'supporter_deadline_failure':hooks._clean(attempt.get('supporter_deadline_failure')),
        'mei_contact':hooks._clean(read(run/'session/larc_mei_contact.json')),
        'character_cut_event':hooks._pick(attempt,'character_cut_event_pending','character_cut_event_result'),
        'mei_outing':{**hooks._pick(mei_session,'unlocked','completed'),
            'unlock_event':hooks._pick(mei_session.get('unlock_event'),'event_id','option_id','selected_option_index',
                'status','gamble_armed','tap_performed','gamble_policy','gamble_decision','result_basis',
                'result_observation','menu_result_check','gamble_confounded','confounded_by')},
        'event_history':[hooks._pick(e,'turn_index','turn_basis','phase','title','event_id','story_id','owner','option_count',
            'match_status','selected_option_text','selected_option_index','visible_option_texts','result_observed','observed_effects')
            for e in events.get('occurrences',[])],
        'ss_matches':ss_matches,
        'latest_observed_state':hooks._state(latest_menu.get('state_context')),
        'run_segments':[hooks._segment_summary(s) for s in summaries],
        'coverage':{'training_observations':len(observations),
            'five_tab_observations':sum(not o['missing_training_tabs'] for o in observations),
            'recorded_consumed_actions':sum(o.get('consumed') is True for o in observations),
            'event_choices':len(choices),'ss_receipts':len(ss_matches),'issues':issues}}
    diagnostic,_=hooks._review_diagnostic(run)
    if diagnostic:result['stop_diagnostic']=hooks._clean(diagnostic)
    from core.auto_trainer.larc_candidate_quality import OCCLUSION_FILE
    tracker=read(run/'session'/OCCLUSION_FILE)
    if tracker.get('run_session_id')!=run.name:
        tracker=latest.get('primary_gain_occlusion') or next((o['capture']['primary_gain_occlusion']
            for o in reversed(observations) if o['capture'].get('primary_gain_occlusion')),None)
    if tracker:result['primary_gain_occlusion']=hooks._clean(tracker)
    from core.auto_trainer.candidate_failure_archive import review_candidate_failures
    failures,_=review_candidate_failures(run)
    if failures['records']:result['candidate_failure_evidence']=hooks._clean(failures)
    from desktop.cut_package_profile import continuation_enabled
    if continuation_enabled(package_root):
        from core.auto_trainer.larc_career_assessment import assess_career_review
        result['continuation_assessment']=assess_career_review(result)
    return result


def export_career_review(hooks, root, identifier):
    from core.auto_trainer.pacer_storage import read_access_for_run
    run=hooks.checked_review_run(root,identifier)
    with read_access_for_run(run):
        return hooks._export_career_review(root,identifier)


def _export_career_review(hooks, root, identifier):
    from desktop.distribution_identity import export_distribution
    root=hooks.Path(root).resolve();run=hooks.checked_review_run(root,identifier)
    package_root=root.parent if root.name.casefold()=='backend' else root
    review=hooks.build_career_review(run,package_root=package_root)
    review['export_distribution']=export_distribution(package_root)
    from desktop.cut_package_profile import continuation_enabled
    report_html=None
    if continuation_enabled(package_root):
        from core.auto_trainer.larc_career_assessment import assess_career_review
        from core.auto_trainer.larc_assessment_report import render_assessments
        assessment=review.get('continuation_assessment') or assess_career_review(review)
        report_html=render_assessments([(run.name,assessment)],export_trace_id=review['export_distribution'].get('trace_id'))
    folder=root.parent/'exports' if root.name.casefold()=='backend' else root/'runs/review_exports'
    folder.mkdir(parents=True,exist_ok=True)
    name=f"复盘_{run.name}_{hooks.datetime.now(hooks.timezone.utc):%Y%m%d_%H%M%S}_{hooks.uuid.uuid4().hex[:4]}.zip"
    target=folder/name
    diagnostic,stop_image=hooks._review_diagnostic(run)
    from core.auto_trainer.candidate_failure_archive import review_candidate_failures
    failures,failure_images=review_candidate_failures(run,include_previews=True)
    if failures['records']:review['candidate_failure_evidence']=hooks._clean(failures)
    with hooks.ZipFile(target,'x',hooks.ZIP_DEFLATED,compresslevel=6) as archive:
        archive.writestr('review.json',hooks.json.dumps(review,ensure_ascii=False,separators=(',',':')).encode('utf8'))
        if stop_image is not None:
            cached=(diagnostic or {}).get('scope')=='game_screen_before_abnormal_stop'
            archive.writestr('停机前最近游戏画面_非实时.jpg' if cached else '异常停机现场.jpg',stop_image)
        if report_html is not None:archive.writestr('续养评估.html',report_html.encode('utf8'))
        for attachment,raw in failure_images.items():archive.writestr(attachment,raw)
        diagnostic_note=(diagnostic or {}).get('note','')
        archive.writestr('说明.txt','本包包含一局文字复盘；如已保存异常停机画面，会附上异常停机现场.jpg；实时截图失败时可能附停机前最近游戏画面_非实时.jpg。具体来源、原时间和距停机秒数见review.json的stop_diagnostic。截图为压缩预览，原始PNG保留在本局session/stop_diagnostic中。未知信息保留未知；羁绊是读条估计。\n'+diagnostic_note+'\n不包含推送令牌或完整本地日志。observations保留重复识别/重采样，consumed只按原执行记录标注。\n'
            'export_distribution 仅标记本次导出所在程序的公开来源编号，不代表历史育成的实际运行者；客户端未校验凭证签名。\n'
            '如有已保存的局部训练识别异常，会另附有限压缩预览；索引见review.json的candidate_failure_evidence。它们是当时失败候选帧，不是新截图或停机画面。\n')
    extra={}
    if report_html is not None:
        assessment_path=target.with_suffix('.html');assessment_path.write_text(report_html,encoding='utf8')
        extra['assessment_path']=str(assessment_path)
    return {'path':str(target),'size_bytes':target.stat().st_size,**extra,
            'run_id':run.name,'coverage':review['coverage'],'partial_snapshot':review['run']['partial_snapshot']}
