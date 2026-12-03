"""Discover idle installed runs and compress eligible JSON files."""


def _json_idle(hooks, workspace,shared_backend,endpoint):
    """Advisory busy probe; compression never changes logical file contents.

    A new career can start after a probe. Unlike deleting an image, that does
    not invalidate its readers; the background worker stays below normal.
    """
    base=hooks.os.environ.get('UMA_PUBLIC_LOCK_ROOT')or hooks.os.environ.get('LOCALAPPDATA')
    folders=[workspace/'runs/device-occupancy',shared_backend/'runs/device-occupancy']
    if base:folders.append(hooks.Path(base)/'UmaSuite/device-locks')
    try:
        for folder in folders:
            path=folder/(endpoint.replace(':','_')+'.lock')
            if not hooks._io(path).exists():continue
            if any(hooks._linked(p)for p in (path,*path.parents)if hooks._io(p).exists()):return False
            with hooks._io(path).open('rb')as stream:
                import msvcrt
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
        return True
    except OSError:return False


def _json_runs(hooks, runs,report,deadline,after,attempt_after):
    for owner in hooks._rotate(sorted(hooks._glob(runs,'*')),after,lambda p:p.name):
        if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
        report['_after_root']=owner.name
        if not hooks._io(owner).is_dir()or not hooks._owned_path(owner,runs,runs):continue
        if owner.name.startswith('larc_panel_'):
            possible=[owner]
        elif owner.name.startswith('cut_pacer_'):
            attempts=owner/'attempts'
            possible=sorted(hooks._glob(attempts,'*'))if hooks._io(attempts).is_dir()and hooks._owned_path(attempts,owner,runs)else[]
        else:continue
        for run in hooks._rotate(possible,attempt_after.get(owner.name,''),lambda p:p.name):
            if hooks.time.monotonic()>deadline:report['budget_exhausted']=True;return
            report['_after_attempts'][owner.name]=run.name
            if not hooks._io(run).is_dir()or not hooks._owned_path(run,owner,runs):continue
            progress_path=run/'progress.json';progress=hooks._read(progress_path)or{}
            endpoint=progress.get('device')
            if (progress.get('run_session_id')!=run.name or not isinstance(endpoint,str)
                    or not hooks.re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}',endpoint)
                    or not 1<=int(endpoint.rsplit(':',1)[1])<=65535):continue
            # Only physical encoding changes, so missing old summaries and old
            # absolute output paths are irrelevant to JSON read compatibility.
            yield run,progress_path,endpoint


def _maintain_json(hooks, workspace,*,shared_backend,now=None,dry_run=False,max_seconds=2.0,max_files=20000,min_interval=3600):
    report=dict(dry_run=dry_run,removed=0,removed_bytes=0,compressed_files=0,
                logical_bytes=0,allocated_bytes_saved=0,budget_exhausted=False,
                errors=0,protected_runs=0,visited_files=0,indexed_directories=0,
                candidate_files=0,compression_skips={},native_error_codes={},_after_root='',_after_attempts={})
    if hooks.os.name!='nt':return {**report,'skipped':'unsupported_platform'}
    lock=None;read_scope=hooks._READ_VERSIONS.set({})
    try:
        workspace=hooks.Path(workspace).absolute();shared_backend=hooks.Path(shared_backend).absolute()
        client=workspace.parent.parent
        if (workspace.name!='backend'or shared_backend!=client/'backend'
                or not hooks._owned_path(workspace,client,client)
                or not hooks._owned_path(shared_backend,client,client)):
            return {**report,'skipped':'invalid_compression_root'}
        manifest=hooks._read(workspace.parent/'product-package-manifest.json')or{}
        if manifest.get('product_id')!='uma-cut':return {**report,'skipped':'not_packaged_backend'}
        if any(hooks._io(p/'.git').exists()or hooks._io(p/'.worktrees').exists()for p in (workspace.parent,client)):
            return {**report,'skipped':'source_tree_not_a_client'}
        runs=workspace/'runs'
        if not hooks._io(runs).is_dir()or not hooks._owned_path(runs,workspace,workspace):return report
        state=runs/'maintenance/pacer-json-retention.json'
        if hooks._io(state.parent).exists()and not hooks._owned_path(state.parent,runs,runs):
            return {**report,'skipped':'linked_maintenance_state'}
        if not dry_run:
            hooks._io(state.parent).mkdir(parents=True,exist_ok=True)
            # Share exclusion with image maintenance, but not its scan cursor.
            lock=hooks._lock(state.parent/'pacer-png-retention.lock')
            if lock is None:return {**report,'skipped':'maintenance_busy'}
        now=hooks.time.time()if now is None else now
        previous=hooks._read(state)or{}
        if not dry_run and min_interval>0 and now<previous.get('retry_after',0):
            return {**report,'skipped':'recent_sweep'}
        walks=previous.get('_walks',{})if not dry_run else{}
        if not isinstance(walks,dict):walks={}
        after=previous.get('_after_root','')if not dry_run else''
        if not isinstance(after,str):after=''
        attempts=previous.get('_after_attempts',{})if not dry_run else{}
        if not isinstance(attempts,dict):attempts={}
        attempts={k:v for k,v in attempts.items()if isinstance(k,str)and isinstance(v,str)}
        report['_after_attempts']=dict(attempts)
        leaf=hooks._storage_leaf('pacer_log_compression.py')
        if not leaf:return {**report,'skipped':'compression_module_unavailable'}
        deadline=hooks.time.monotonic()+max_seconds
        for run,proof,endpoint in hooks._json_runs(runs,report,deadline,after,attempts):
            if not hooks._json_idle(workspace,shared_backend,endpoint):
                report['protected_runs']+=1;continue
            guard=hooks._read_token(proof);key=str(run.relative_to(runs));walk=walks.get(key)
            if not hooks._valid_walk(walk):
                walk={'dirs':['.'],'entries':[],'index':0,'direct':[]}
                walks[key]=walk
            iterator=iter(hooks._frames(run,walk,report,deadline,extensions={'.json'}))
            while report['candidate_files']<max_files:
                try:path=next(iterator)
                except StopIteration:break
                if path.name not in hooks._LARGE_JSON or not hooks._owned_path(path,run,runs):continue
                relative=path.relative_to(run)
                if (not relative.parts[0].startswith(hooks._GENERATED)
                        or any(part in hooks._EXCLUDED or part=='session'for part in relative.parts)):continue
                info=hooks._io(path).stat()
                if now-info.st_mtime<hooks.ORDINARY_RETENTION_SECONDS:continue
                if not leaf['MIN_BYTES']<=info.st_size<=leaf['MAX_BYTES']:continue
                if getattr(info,'st_file_attributes',0)&0x800:
                    counts=report['compression_skips']
                    counts['already_compressed']=counts.get('already_compressed',0)+1
                    continue
                report['candidate_files']+=1
                if dry_run:continue
                if hooks._token(proof)!=guard or not hooks._json_idle(workspace,shared_backend,endpoint):
                    report['protected_runs']+=1;break
                result=leaf['compress_file'](path,expected=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns))
                status=result.get('status','compression_unavailable')
                if status=='compressed':
                    report['compressed_files']+=1;report['logical_bytes']+=result['logical_bytes']
                    report['allocated_bytes_saved']+=result['allocated_bytes_saved']
                else:
                    counts=report['compression_skips'];counts[status]=counts.get(status,0)+1
                    if status in {'compression_unavailable','compression_size_unavailable'}:
                        report['errors']+=1
                        code=result.get('winerror');codes=report['native_error_codes']
                        if type(code)is int and(code in codes or len(codes)<8):codes[code]=codes.get(code,0)+1
            else:report['budget_exhausted']=True
            if not(walk.get('dirs')or walk.get('entries')):walks.pop(key,None)
            if report['budget_exhausted']:break
        if not dry_run:
            for name in ('compressed_files','allocated_bytes_saved','logical_bytes'):
                value=previous.get(name+'_total',0)
                report[name+'_total']=(value if type(value)is int and value>=0 else 0)+report[name]
            stored={**report,'_walks':walks,'checked_at':now,
                    'retry_after':now+(60 if report['budget_exhausted']else min_interval)}
            if not hooks._store(state,stored,runs):report['errors']+=1
    except Exception as error:
        report['errors']+=1
        hooks.logging.getLogger(hooks.__name__).warning('日志维护未完成：%s',type(error).__name__)
    finally:
        hooks._READ_VERSIONS.reset(read_scope)
        if lock is not None:lock.close()
    return report
