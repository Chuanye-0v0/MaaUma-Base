"""Identify acknowledged review histories and eligible retention units."""


def _history_skip(report,reason):
    counts=report.setdefault('history_skips',{})
    counts[reason]=counts.get(reason,0)+1


def _receipt_digest(hooks, receipt):
    if not isinstance(receipt,dict):return None
    return hooks.hashlib.sha256(hooks.json.dumps(receipt,sort_keys=True,ensure_ascii=False,
        separators=(',',':')).encode('utf8')).hexdigest()


def _review_owned(hooks, record_path,run,row,receipt,cache):
    """Remember only the identity read from a possibly large review JSON.

    The cache never substitutes a new token for old interpreted bytes. Even a
    cache hit joins this sweep's read-version guards before it owns any image.
    """
    key=str(record_path)
    if not hooks._owned_path(record_path,run,run):cache.pop(key,None);return False
    before=hooks._token(record_path)
    cached=cache.get(key)
    if (isinstance(cached,dict)and isinstance(cached.get('token'),list)
            and tuple(cached['token'])==before):
        versions=hooks._READ_VERSIONS.get()
        if versions is not None:
            if record_path in versions and versions[record_path]!=before:
                versions[record_path]=hooks._UNSTABLE_READ
            else:versions.setdefault(record_path,before)
    else:
        cache.pop(key,None)
        record=hooks._read(record_path)
        after=hooks._token(record_path)
        if before is None or before!=after:return False
        # A stable unreadable/malformed record is a negative cache entry only.
        # It can avoid repeated expensive reads but can never own review pages.
        cached={'token':list(before),'turn':None,'execution_sha256':None}
        read_version=hooks._read_token(record_path)
        if isinstance(record,dict)and read_version==before:
            cached.update(turn=record.get('回合')if type(record.get('回合'))is int else None,
                execution_sha256=hooks._receipt_digest(record.get('执行记录')))
        cache[key]=cached
    return (cached.get('turn')==row['turn_index']and cached.get('execution_sha256')is not None
            and cached['execution_sha256']==hooks._receipt_digest(receipt))


def _consumed_scopes(hooks, run,segment,output,row,receipt,review_cache=None):
    """Dispose a proven older action's work, not another turn's recovery files.

    Older custom output layouts retain their original capture-only handling.
    A native turn directory also owns after/growth/navigation work and its
    separately copied five-page review, whose own receipt must still agree.
    """
    native=(output.parent==segment and hooks.re.match(
        rf'^turn_{row["turn_index"]:03d}(?:_|$)',output.name) is not None)
    scope=output if native else output/'capture'
    if not hooks._io(scope).is_dir()or not hooks._owned_path(scope,run,run):return [],[]
    scopes=[str(scope.relative_to(run))];proof=[]
    if native:
        review=run/'training_review'/f'turn_{row["turn_index"]:03d}'
        record_path=review/'回合记录.json'
        if hooks._io(review).is_dir()and hooks._owned_path(review,run,run):
            if hooks._review_owned(record_path,run,row,receipt,review_cache if review_cache is not None else {}):
                scopes.append(str(review.relative_to(run)));proof.append(record_path)
    return scopes,proof


def _consumed_histories(hooks, run,endpoint,deadline,report,after):
    """Yield old work images from consumption rows, one segment at a time.

    The latest consumed turn and every unconfirmed/pending turn remain intact.
    Segment rotation prevents a large historical prefix consuming every sweep.
    """
    progress_path=run/'progress.json';progress=hooks._read(progress_path)or{}
    if (progress.get('run_session_id')!=run.name or progress.get('device')!=endpoint
            or type(progress.get('next_turn'))is not int):
        hooks._history_skip(report,'progress_unavailable');return
    pending_path=run/'session/larc_autonomous_pending.json'
    pending=hooks._read(pending_path)
    if pending is None and hooks._read_token(pending_path) is not None:
        hooks._history_skip(report,'pending_unavailable');return
    pending=pending or {}
    # Absence is a token too: a newly created pending action must invalidate
    # this sweep before any of its recovery pages can be removed.
    initial=[progress_path,pending_path]
    segments=sorted(hooks._glob(run,'autonomous_*'))
    for segment in hooks._rotate(segments,after,lambda p:p.name):
        if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
        report['_after_segments'][str(run)]=segment.name
        if not hooks._io(segment).is_dir()or not hooks._owned_path(segment,run,run):continue
        summary_path=segment/'summary.final.json'
        if not hooks._io(summary_path).is_file():summary_path=segment/'summary.json'
        summary=hooks._read(summary_path)or{}
        if (summary.get('run_session_id')!=run.name or summary.get('device')!=endpoint
                or not isinstance(summary.get('turns'),list)):
            hooks._history_skip(report,'summary_unavailable');continue
        proof=list(initial);scopes=[];seen=set()
        for row in summary['turns']:
            if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;break
            if (not isinstance(row,dict)or row.get('turn_consumed')is not True
                    or type(row.get('turn_index'))is not int
                    or row['turn_index']>=progress['next_turn']-1
                    or not isinstance(row.get('output'),str)):continue
            output=hooks.Path(row['output']).absolute()
            if not output.is_relative_to(segment)or not hooks._owned_path(output,run,run):
                hooks._history_skip(report,'output_not_owned');continue
            if (pending.get('output')==str(output)
                    or pending.get('turn_index')==row['turn_index']):continue
            receipt_path=output/'action_receipt.json';receipt=hooks._read(receipt_path)
            if not receipt or receipt!=row.get('execution'):
                hooks._history_skip(report,'consumption_receipt_changed');continue
            if output in seen:continue
            seen.add(output)
            owned_scopes,review_proof=hooks._consumed_scopes(run,segment,output,row,receipt,
                report.setdefault('_review_ownership_cache',{}))
            scopes.extend(owned_scopes)
            proof.extend((summary_path,receipt_path,*review_proof))
            if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;break
        if scopes:yield list(dict.fromkeys(proof)),scopes


def _failure_copies(hooks, run,endpoint):
    """Stop-report copies expire separately from a recoverable source frame."""
    progress_path=run/'progress.json';progress=hooks._read(progress_path)or{}
    folder=run/'session/stop_diagnostic'
    if (progress.get('run_session_id')!=run.name or progress.get('device')!=endpoint
            or not hooks._io(folder).is_dir()or not hooks._owned_path(folder,run,run)):return None
    manifest=folder/'manifest.json'
    return [progress_path,*([manifest]if hooks._io(manifest).is_file()else[])]


def _units(hooks, runs,report,deadline,only_run=None,after_root='',attempt_after=None,segment_after=None):
    attempt_after=attempt_after or {}
    segment_after=segment_after or {}
    paths=sorted(hooks._glob(runs,'*'))
    for path in hooks._rotate(paths,after_root,lambda p:p.name):
        if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
        report['_after_root']=path.name
        if not hooks._io(path).is_dir() or hooks._linked(path):continue
        if only_run is not None and not only_run.is_relative_to(path):continue
        if path.name.startswith('larc_panel_'):
            if (hooks._io(path/'session')).exists() and hooks._linked(path/'session'):
                report['protected_runs']+=1;continue
            marker_path=path/'session/pacer_center_run.json'
            marker=hooks._read(marker_path)if hooks._io(marker_path).exists()else None
            endpoint=(hooks._read(path/'progress.json') or {}).get('device')
            if (not isinstance(endpoint,str)or not hooks.re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}',endpoint)
                    or not 1<=int(endpoint.rsplit(':',1)[1])<=65535):continue
            if hooks._io(marker_path).exists()and (not marker or marker.get('source')!='private_pacer_center'
                    or marker.get('mode')!='career' or marker.get('run_id')!=path.name
                    or marker.get('endpoint')!=endpoint):
                report['protected_runs']+=1
                continue
            failure=hooks._failure_copies(path,endpoint)
            if failure:yield path,failure,set(),'failure_copies',set(),endpoint,['session/stop_diagnostic']
            if hooks._keep(path,endpoint):report['legacy_keep_runs_seen']+=1
            proof=hooks._closed(path,endpoint)
            if proof:yield path,*proof,'normal_settlement',set(),endpoint,None
            else:
                manual=hooks._manual_closed(path,endpoint,runs.parent)
                if manual:yield path,manual[0],set(),'manual_terminal_handoff',manual[1],endpoint,None
                else:
                    report['protected_runs']+=1
                    for proof,scopes in hooks._consumed_histories(path,endpoint,deadline,report,segment_after.get(str(path),'')):
                        yield path,proof,set(),'consumed_history',set(),endpoint,scopes
        elif path.name.startswith('cut_pacer_'):
            batch_path=path/'cut_farming.json';batch=hooks._read(batch_path)
            if (not batch or batch.get('schema_version')!='uma.cut_farming_session.v1'
                    or batch.get('pending_action') is not None):
                report['protected_runs']+=1;continue
            config=batch.get('config') or {}
            if not isinstance(config,dict) or not isinstance(batch.get('attempts'),list):
                report['protected_runs']+=1;continue
            legacy_keep=config.get('retain_screenshots')is True
            if legacy_keep:report['legacy_keep_runs_seen']+=1
            port=config.get('device_port')
            if type(port) is not int or not 1<=port<=65535:continue
            attempts=path/'attempts'
            if not hooks._io(attempts).is_dir()or not hooks._owned_path(attempts,path,runs):
                report['protected_runs']+=1;continue
            listed=[a for a in batch['attempts']if isinstance(a,dict)and isinstance(a.get('run_id'),str)]
            listed=sorted(listed,key=lambda a:a['run_id'])
            for attempt in hooks._rotate(listed,attempt_after.get(path.name,''),lambda a:a['run_id']):
                if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
                report['_after_attempts'][path.name]=attempt['run_id']
                if not isinstance(attempt,dict):continue
                name=attempt.get('run_id');supplied=attempt.get('run_root')
                if not isinstance(name,str) or hooks.Path(name).name!=name or not isinstance(supplied,str):continue
                run=(path/'attempts'/name)
                if only_run is not None and run!=only_run:continue
                if not hooks._io(run).is_dir()or not hooks._owned_path(run,attempts,runs)or hooks.Path(supplied).resolve()!=run.resolve():continue
                run=run.resolve();endpoint=f'127.0.0.1:{port}'
                failure=hooks._failure_copies(run,endpoint)
                if failure:yield run,[batch_path,*failure],set(),'failure_copies',set(),endpoint,['session/stop_diagnostic']
                if not legacy_keep and hooks._keep(run,endpoint):report['legacy_keep_runs_seen']+=1
                normal=hooks._closed(run,endpoint)
                if normal:yield run,[batch_path,*normal[0]],normal[1],'normal_settlement',set(),endpoint,None;continue
                manual=hooks._manual_closed(run,endpoint,runs.parent)
                if manual:yield run,[batch_path,*manual[0]],set(),'manual_terminal_handoff',manual[1],endpoint,None;continue
                progress=hooks._read(run/'progress.json') or {}
                restart_path=run/'cut_restart_report.json';restart=hooks._read(restart_path) or {}
                if (attempt.get('status') not in {'abandoned','abandoned_and_restarted'}
                        or progress.get('run_session_id')!=run.name or progress.get('device')!=endpoint
                        or restart.get('ok') is not True or restart.get('reason') not in
                        {'ordinary_abandon_confirmed','ordinary_start_confirmed'}):
                    report['protected_runs']+=1
                    for proof,scopes in hooks._consumed_histories(run,endpoint,deadline,report,segment_after.get(str(run),'')):
                        yield run,[batch_path,*proof],set(),'consumed_history',set(),endpoint,scopes
                    continue
                yield run,[batch_path,run/'progress.json',restart_path],set(),'confirmed_abandon',set(),endpoint,None
