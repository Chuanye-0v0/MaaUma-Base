"""Walk capture directories and apply the bounded image retention policy."""


def _relative(hooks, value):
    if not isinstance(value,str):return None
    path=hooks.Path(value)
    return path if not path.is_absolute()and '..'not in path.parts else None


def _scan_directory(hooks, value):
    relative=hooks._relative(value)
    if relative is None or any(p in hooks._EXCLUDED for p in relative.parts):return None
    if relative==hooks.Path('.'):return relative
    return relative if(relative.parts[0].startswith(hooks._GENERATED)
                       or relative.parts[:2]==('session','stop_diagnostic'))else None


def _valid_walk(walk):
    return (isinstance(walk,dict)and isinstance(walk.get('dirs'),list)
            and isinstance(walk.get('entries'),list)and type(walk.get('index'))is int
            and 0<=walk['index']<=len(walk['entries'])
            and isinstance(walk.get('direct',[]),list))


def _frames(hooks, run,walk,report,deadline,extensions=None):
    """Persist one directory's names, then consume it without walking prior pages.

    Taking a single-directory name snapshot may exceed the soft time budget once.
    Saving that snapshot is essential: the next call must not pay that cost again.
    Image contents are never read and irrelevant top-level trees are never opened.
    """
    extensions=hooks._IMAGE if extensions is None else extensions
    while walk.get('dirs')or walk.get('entries'):
        if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
        if not walk.get('entries'):
            relative=hooks._scan_directory(walk['dirs'].pop(0))
            if relative is None:continue
            directory=run/relative
            if not hooks._io(directory).is_dir()or not hooks._owned_path(directory,run,run):continue
            root=relative==hooks.Path('.')
            entries=[]
            with hooks.os.scandir(hooks._io(directory))as iterator:
                for entry in iterator:
                    if entry.name in hooks._EXCLUDED or entry.is_symlink():continue
                    is_dir=entry.is_dir(follow_symlinks=False)
                    if root and not entry.name.startswith(hooks._GENERATED):continue
                    if is_dir or hooks.Path(entry.name).suffix.lower()in extensions:
                        entries.append([entry.name,is_dir])
            walk.update(directory=str(relative),entries=entries,index=0)
            report['indexed_directories']+=1
        entries=walk.get('entries')or[]
        while walk.get('index',0)<len(entries):
            if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
            entry=entries[walk['index']];walk['index']+=1
            if not isinstance(entry,list)or len(entry)!=2 or not isinstance(entry[0],str)or type(entry[1])is not bool:continue
            name,is_dir=entry
            relative=hooks._relative(name);directory=hooks._scan_directory(walk.get('directory'))
            if relative is None or len(relative.parts)!=1 or directory is None:continue
            child=run/directory/relative
            if is_dir:
                if hooks._scan_directory(str(child.relative_to(run)))is not None and hooks._io(child).is_dir()and hooks._owned_path(child,run,run):
                    walk['dirs'].append(str(child.relative_to(run)))
            else:
                report['visited_files']+=1
                yield child
        walk.update(entries=[],index=0)


def _lock(hooks, path):
    if hooks._io(path).exists()and hooks._linked(path):return None
    stream=hooks._io(path).open('a+b')
    try:
        if hooks.os.name=='nt':
            import msvcrt
            if not hooks._io(path).stat().st_size:stream.write(b'0');stream.flush()
            stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        return stream
    except OSError:stream.close();return None


def _maintain_images(hooks, workspace,*,now=None,dry_run=False,max_seconds=2.0,max_files=20000,min_interval=3600,_completed_run=None):
    """Bounded housekeeping for known terminal Pacer records; never fails a run."""
    report=dict(dry_run=dry_run,removed=0,removed_bytes=0,candidate_files=0,candidate_bytes=0,
                byte_count_basis='logical_file_lengths',physical_bytes_released=None,
                protected_runs=0,kept_runs=0,errors=0,budget_exhausted=False,runs=[],
                visited_files=0,indexed_directories=0,legacy_keep_runs_seen=0,
                policy={'ordinary_hours':4,'failure_hours':12,'legacy_keep_exempt':False})
    lock=None
    read_scope=hooks._READ_VERSIONS.set({})
    try:
        supplied=hooks.Path(workspace).absolute()
        if any(hooks._linked(p) for p in (supplied,*supplied.parents) if hooks._io(p).exists()):
            return {**report,'skipped':'linked_backend_path'}
        workspace=supplied.resolve();runs=workspace/'runs'
        manifest=hooks._read(workspace.parent/'product-package-manifest.json') or {}
        if workspace.name!='backend' or manifest.get('product_id')!='uma-cut':
            return {**report,'skipped':'not_packaged_backend'}
        if any((hooks._io(p/'.git')).exists()or(hooks._io(p/'.worktrees')).exists()for p in (workspace.parent,workspace.parent.parent)):
            return {**report,'skipped':'source_tree_not_a_client'}
        if not hooks._io(runs).is_dir() or hooks._linked(runs):return report
        now=hooks.time.time() if now is None else now
        state=runs/'maintenance/pacer-png-retention.json'
        if hooks._io(state.parent).exists() and hooks._linked(state.parent):return {**report,'skipped':'linked_maintenance_state'}
        if not dry_run:
            hooks._io(state.parent).mkdir(parents=True,exist_ok=True)
            lock=hooks._lock(state.with_suffix('.lock'))
            if lock is None:return {**report,'skipped':'maintenance_busy'}
        previous=hooks._read(state) if hooks._io(state).is_file() else {}
        previous=previous or {}
        review_cache=previous.get('_review_ownership_cache',{})
        report['_review_ownership_cache']=review_cache if isinstance(review_cache,dict)else{}
        only_run=None
        if _completed_run is not None:
            supplied_run=hooks.Path(_completed_run).absolute()
            if any(hooks._linked(p)for p in (supplied_run,*supplied_run.parents)if hooks._io(p).exists()):
                return {**report,'skipped':'linked_completed_run'}
            only_run=supplied_run.resolve()
        if only_run is not None and not only_run.is_relative_to(runs):return {**report,'skipped':'run_outside_backend'}
        if only_run is None and min_interval>0 and not dry_run and now<(previous or {}).get('retry_after',0):return {**report,'skipped':'recent_sweep'}
        walks=previous.get('_walks',{})if not dry_run else {}
        if not isinstance(walks,dict):walks={}
        after_root=previous.get('_after_root','')if not dry_run else ''
        if not isinstance(after_root,str):after_root=''
        attempts=previous.get('_after_attempts',{})if not dry_run else {}
        if not isinstance(attempts,dict):attempts={}
        attempts={k:v for k,v in attempts.items()if isinstance(k,str)and isinstance(v,str)}
        report['_after_root']=after_root;report['_after_attempts']=dict(attempts)
        segments=previous.get('_after_segments',{})if not dry_run else {}
        if not isinstance(segments,dict):segments={}
        segments={k:v for k,v in segments.items()if isinstance(k,str)and isinstance(v,str)}
        report['_after_segments']=dict(segments)
        deadline=hooks.time.monotonic()+max_seconds
        for run,proof,pinned,closed_kind,critical_refs,endpoint,scopes in hooks._units(runs,report,deadline,only_run,after_root,attempts,segments):
            if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;break
            if only_run is not None and closed_kind!='normal_settlement':report['protected_runs']+=1;continue
            if closed_kind not in {'consumed_history','failure_copies'}and hooks._pending(run):report['protected_runs']+=1;continue
            roster_path=run/'session/larc_member_roster.json'
            roster=hooks._read(roster_path)
            if hooks._read_token(roster_path) is not None:
                if roster is None:report['protected_runs']+=1;continue
                pinned|=set(hooks._refs(roster,roster_path.parent,run))
            pin_proof=[roster_path]
            if closed_kind in {'consumed_history','failure_copies'}:
                pending_path=run/'session/larc_autonomous_pending.json'
                pinned|=set(hooks._refs(hooks._read(pending_path),pending_path.parent,run))
                pin_proof.append(pending_path)
            guards={p:hooks._read_token(p)for p in [*proof,*pin_proof]}
            candidate_before=report['candidate_files'];bytes_before=report['candidate_bytes']
            key=str(run.relative_to(runs))
            if scopes:key+='::'+hooks.Path(scopes[0]).parts[0]
            walk=walks.get(key)
            if (not hooks._valid_walk(walk)or walk.get('scope')!=closed_kind
                    or(closed_kind=='consumed_history'and (walk.get('scope_revision')!=2
                        or walk.get('history_scopes')!=list(scopes)))):
                extra=[str(p.relative_to(run))for p in critical_refs
                       if not p.relative_to(run).parts[0].startswith(hooks._GENERATED)
                       and p.relative_to(run).parts[:2]!=('session','stop_diagnostic')
                       and not any(part in hooks._EXCLUDED for part in p.relative_to(run).parts)]
                walk={'dirs':list(scopes)if scopes is not None else['.','session/stop_diagnostic'],
                      'entries':[], 'index':0,'direct':extra,'scope':closed_kind,'scope_revision':2}
                if closed_kind=='consumed_history':walk['history_scopes']=list(scopes)
                walks[key]=walk
            def frames():
                while walk.get('direct'):
                    if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
                    relative=hooks._relative(walk['direct'].pop(0))
                    if relative is not None and(run/relative).resolve()in critical_refs:yield run/relative
                yield from hooks._frames(run,walk,report,deadline)
            iterator=frames()
            while report['candidate_files']<max_files:
                try:path=next(iterator)
                except StopIteration:break
                try:
                    if not hooks._io(path).is_file()or path.suffix.lower()not in hooks._IMAGE or not hooks._owned_path(path,run,runs):continue
                    relative=path.relative_to(run)
                    if any(part in hooks._EXCLUDED for part in relative.parts):continue
                    critical=relative.parts[:2]==('session','stop_diagnostic')or path.resolve()in critical_refs
                    generated=relative.parts[0].startswith(hooks._GENERATED)
                    if not(critical or generated)or path.resolve()in pinned:continue
                    info=hooks._io(path).stat()
                    lifetime=hooks.FAILURE_RETENTION_SECONDS if critical else hooks.ORDINARY_RETENTION_SECONDS
                    if now-info.st_mtime<lifetime:continue
                    report['candidate_files']+=1;report['candidate_bytes']+=info.st_size
                    if dry_run:continue
                    before=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)
                    if any(hooks._token(p)!=t for p,t in guards.items())or hooks._token(path)!=before:continue
                    if not hooks._owned_path(path,run,runs):
                        report['protected_runs']+=1;break
                    hooks._io(path).unlink();report['removed']+=1;report['removed_bytes']+=info.st_size
                except OSError:report['errors']+=1
            else:report['budget_exhausted']=True
            complete=not(walk.get('dirs')or walk.get('entries')or walk.get('direct'))
            if complete:walks.pop(key,None)
            report['runs'].append({'run':str(run.relative_to(workspace)),'closed_kind':closed_kind,
                                  'candidate_files':report['candidate_files']-candidate_before,
                                  'candidate_bytes':report['candidate_bytes']-bytes_before,'scan_complete':complete})
            if report['budget_exhausted']:break
        if not dry_run:
            if hooks._io(state.parent).exists() and hooks._linked(state.parent):return {**report,'skipped':'linked_maintenance_state'}
            hooks._io(state.parent).mkdir(parents=True,exist_ok=True)
            value={**report,'_walks':walks,'checked_at':now,
                   'retry_after':previous.get('retry_after',0)if only_run is not None else
                       now+(60 if report['budget_exhausted']or report['errors']else min_interval)}
            if not hooks._store(state,value,runs):report['errors']+=1
    except Exception as error:
        report['errors']+=1
        hooks.logging.getLogger(hooks.__name__).warning('截图维护未完成：%s',type(error).__name__)
    finally:
        hooks._READ_VERSIONS.reset(read_scope)
        if lock is not None:lock.close()
    report.pop('_after_attempts',None);report.pop('_after_root',None);report.pop('_after_segments',None)
    report.pop('_review_ownership_cache',None)
    return report
