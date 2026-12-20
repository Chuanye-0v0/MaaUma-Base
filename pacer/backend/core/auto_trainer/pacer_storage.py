"""Expire generated work images after four hours, stop copies after twelve.

Journals, exports, identities and current recovery frames remain. Recoverable
careers expose only older, confirmed-consumed captures; retention is not a game
input or a declaration that the whole career has ended.
"""
import json
import hashlib
import logging
import os
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
import re
import stat
import time
import threading
import uuid

_logger = logging.getLogger(__name__)

ORDINARY_RETENTION_SECONDS = 4 * 3600
FAILURE_RETENTION_SECONDS = 12 * 3600
_IMAGE = {'.png', '.jpg', '.jpeg', '.webp'}
_GENERATED = ('autonomous_', 'turn_', 'training_review', 'cut_restart')
_EXCLUDED = {'exports','review_exports','member_portraits','fixtures','source'}
_READ_VERSIONS = ContextVar('pacer_retention_read_versions', default=None)
_UNSTABLE_READ = object()
LOG_COMPRESSION_VERSION = 1
_RUN_READ_ACCESS = ContextVar('pacer_run_read_access',default=None)
_LARGE_JSON = {'pipeline_report.json','state.json','candidates.json','decision.json',
               'report.json','training_options.generated.json','training_page_observation.json',
               'state_context.json','ss_comparison_snapshot.json','回合记录.json'}

def _io(path):
    """Windows extended spelling at I/O only; ownership stays lexical."""
    path=Path(path)
    if os.name!='nt':return path
    value=str(path.absolute())
    if not value.startswith('\\\\?\\'):
        value='\\\\?\\UNC\\'+value[2:]if value.startswith('\\\\')else'\\\\?\\'+value
    return Path(value)


def _glob(path,pattern):
    path=Path(path);native=_io(path)
    for child in native.glob(pattern):yield path/child.relative_to(native)


def _rglob(path,pattern):
    path=Path(path);native=_io(path)
    for child in native.rglob(pattern):yield path/child.relative_to(native)


def _read(path):
    path=Path(path)
    versions=_READ_VERSIONS.get()
    before=None
    try:
        before=_token(path)
        if versions is not None:
            if path in versions and versions[path]!=before:
                versions[path]=_UNSTABLE_READ
            else:versions.setdefault(path,before)
        if before is None or _linked(path):return None
        value=json.loads(_io(path).read_text(encoding='utf-8-sig'))
        if _token(path)!=before:
            if versions is not None:versions[path]=_UNSTABLE_READ
            return None
        if versions is not None and versions[path] is _UNSTABLE_READ:return None
        return value if isinstance(value,dict) else None
    except (OSError,ValueError):
        if versions is not None:versions[path]=_UNSTABLE_READ
        return None


def _read_token(path):
    """Bind guards to bytes already interpreted, including observed absence."""
    versions=_READ_VERSIONS.get()
    return versions[path]if versions is not None and path in versions else _token(path)

def _linked(path):
    info=_io(path).lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400)

def _token(path):
    try:
        info=_io(path).stat()
        return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)
    except FileNotFoundError:return None

def _owned_path(path,owner,managed):
    """The lexical path and every managed ancestor must remain ordinary."""
    try:
        supplied=Path(path).absolute();resolved=supplied.resolve()
        if resolved!=supplied or not resolved.is_relative_to(owner)or not resolved.is_relative_to(managed):return False
        chain=[supplied,*supplied.parents]
        return not any(_linked(p)for p in chain[:chain.index(managed)+1])
    except (OSError,ValueError):return False

def _refs(value,base,run):
    if isinstance(value,dict):
        for child in value.values():yield from _refs(child,base,run)
    elif isinstance(value,list):
        for child in value:yield from _refs(child,base,run)
    elif isinstance(value,str) and Path(value).suffix.lower() in _IMAGE:
        path=Path(value)
        path=(path if path.is_absolute() else base/path).resolve()
        if path.is_relative_to(run):yield path

def _closed(run,endpoint):
    if (_io(run/'session')).exists() and _linked(run/'session'):return None
    progress=_read(run/'progress.json')
    terminal=_read(run/'session/larc_terminal_settlement.json')
    if (not progress or not terminal or progress.get('run_session_id')!=run.name
            or progress.get('device')!=endpoint or terminal.get('run_session_id')!=run.name
            or terminal.get('device')!=endpoint or terminal.get('status')!='complete'
            or type(progress.get('next_turn')) is not int
            or terminal.get('turn_index')!=progress['next_turn']):
        return None
    report_path=terminal.get('report_path')
    if not isinstance(report_path,str):return None
    report_path=Path(report_path).absolute()
    if not report_path.is_relative_to(run):return None
    owned=[report_path,*report_path.parents]
    owned=owned[:owned.index(run)+1]
    try:
        if any(_linked(p)for p in reversed(owned)):return None
    except OSError:return None
    report_path=report_path.resolve()
    if not report_path.is_relative_to(run):return None
    report=_read(report_path)
    if (not report or report.get('run_session_id')!=run.name or report.get('endpoint')!=endpoint
            or report.get('ok') is not True or report.get('final_page')!='home'
            or report.get('turn_index')!=progress['next_turn']):
        return None
    # All terminal/result frames remain exportable, even after ordinary pages expire.
    return [run/'progress.json',run/'session/larc_terminal_settlement.json',report_path],set(_refs(report,report_path.parent,run))

def _pending(run):
    session=run/'session'
    if not _io(session).is_dir() or _linked(session):return True
    for path in _glob(session,'*.json'):
        value=_read(path)
        if value is None:return True
        if (value.get('status')=='pending_purchase' or value.get('pending_purchase') is True
                or value.get('pending_action') is not None or value.get('input_in_flight') is True):return True
    # These are the runner's in-flight intentions, not historical receipt fields.
    return any(_io(p).is_file() for p in _glob(run,'autonomous_*/pending.json'))

def _lease_free(workspace,endpoint):
    """Probe existing native locks; never create, alter, or remove lock files."""
    base=os.environ.get('UMA_PUBLIC_LOCK_ROOT') or os.environ.get('LOCALAPPDATA')
    if not base:return False
    folders=(Path(base)/'UmaSuite/device-locks',workspace/'runs/device-occupancy')
    try:
        for folder in folders:
            path=folder/(endpoint.replace(':','_')+'.lock')
            if not _io(path).exists():continue
            if any(_linked(p)for p in (path,*path.parents)if _io(p).exists()):return False
            with _io(path).open('rb')as stream:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                    stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
        return True
    except OSError:return False

def _manual_closed(run,endpoint,workspace):
    session=run/'session'
    if not _io(session).is_dir()or _linked(session):return None
    state_path=session/'larc_manual_pause_state.json';schema='larc_manual_pause_state.v1'
    if not _io(state_path).is_file():state_path=session/'larc_manual_handoff_state.json';schema='larc_manual_handoff_state.v1'
    state=_read(state_path);progress=_read(run/'progress.json')
    if (not state or not progress or state.get('schema_version')!=schema
            or state.get('run_session_id')!=run.name or state.get('device')!=endpoint
            or progress.get('run_session_id')!=run.name or progress.get('device')!=endpoint
            or state.get('stage')!='final_arc' or state.get('status')!='handed_off'
            or state.get('reason')!='manual_final_arc_finish_handoff'
            or state.get('input_performed') is not False):return None
    control_dir=workspace/'runs/umaa-panel-control'/endpoint.rsplit(':',1)[1]
    for directory in (control_dir.parent,control_dir):
        if _io(directory).exists()and _linked(directory):return None
    control_path=control_dir/'control_state.json';control=_read(control_path)
    if (not control or control.get('schema_version')!='ug_parent_dashboard.v2.control_state'
            or control.get('state') not in {'idle','stopped'}
            or control.get('tap_in_flight') is not False or(_io(control_dir/'runner.lock')).exists()
            or not _lease_free(workspace,endpoint)):return None
    return [run/'progress.json',state_path,control_path],set(_refs(state,session,run))

def record_retention(run,endpoint,mode):
    """Remember an explicit runner option without changing the user's config."""
    run=Path(run).absolute()
    if mode not in {'keep','discard'}or not _owned_path(run,run,run):return
    progress=_read(run/'progress.json') or {}
    if progress.get('run_session_id')!=run.name or progress.get('device')!=endpoint:return
    session=run/'session'
    if not _io(session).is_dir()or not _owned_path(session,run,run):return
    path=session/'pacer_image_retention.json'
    if _io(path).exists()and _linked(path):return
    value={'schema_version':'pacer.image_retention.v1','run_session_id':run.name,
           'device':endpoint,'training_records':mode}
    _store(path,value,run)

def _store(path,value,owner):
    if not _owned_path(path.parent,owner,owner)or(_io(path).exists()and _linked(path)):return False
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with _io(temporary).open('x',encoding='utf8')as stream:json.dump(value,stream,ensure_ascii=False)
        if not _owned_path(temporary,owner,owner)or not _owned_path(path.parent,owner,owner):return False
        _io(temporary).replace(_io(path));return True
    finally:
        if _io(temporary).exists()and _owned_path(temporary,owner,owner):_io(temporary).unlink()

def _retention_mode(run,endpoint):
    policy=_read(run/'session/pacer_image_retention.json') or {}
    if (policy.get('schema_version')=='pacer.image_retention.v1'
            and policy.get('run_session_id')==run.name and policy.get('device')==endpoint):
        return policy.get('training_records')

def _keep(run,endpoint):
    options=_read(run/'session/umaa_panel_options.json') or {}
    if options.get('retain_training') is True:return True
    return _retention_mode(run,endpoint)=='keep'

def _rotate(items,after,key):
    return [v for v in items if key(v)>after]+[v for v in items if key(v)<=after]


def _history_skip(report,reason):
    return _history._history_skip(report, reason)


def _receipt_digest(receipt):
    return _history._receipt_digest(_hooks, receipt)


def _review_owned(record_path,run,row,receipt,cache):
    """Remember only the identity read from a possibly large review JSON.

    The cache never substitutes a new token for old interpreted bytes. Even a
    cache hit joins this sweep's read-version guards before it owns any image.
    """
    return _history._review_owned(_hooks, record_path, run, row, receipt, cache)


def _consumed_scopes(run,segment,output,row,receipt,review_cache=None):
    """Dispose a proven older action's work, not another turn's recovery files.

    Older custom output layouts retain their original capture-only handling.
    A native turn directory also owns after/growth/navigation work and its
    separately copied five-page review, whose own receipt must still agree.
    """
    return _history._consumed_scopes(_hooks, run, segment, output, row, receipt, review_cache)


def _consumed_histories(run,endpoint,deadline,report,after):
    """Yield old work images from consumption rows, one segment at a time.

    The latest consumed turn and every unconfirmed/pending turn remain intact.
    Segment rotation prevents a large historical prefix consuming every sweep.
    """
    yield from _history._consumed_histories(_hooks, run, endpoint, deadline, report, after)


def _failure_copies(run,endpoint):
    """Stop-report copies expire separately from a recoverable source frame."""
    return _history._failure_copies(_hooks, run, endpoint)


def _units(runs,report,deadline,only_run=None,after_root='',attempt_after=None,segment_after=None):
    yield from _history._units(
        _hooks, runs, report, deadline, only_run, after_root, attempt_after, segment_after,
    )

def _relative(value):
    return _images._relative(_hooks, value)

def _scan_directory(value):
    return _images._scan_directory(_hooks, value)

def _valid_walk(walk):
    return _images._valid_walk(walk)

def _frames(run,walk,report,deadline,extensions=None):
    """Persist one directory's names, then consume it without walking prior pages.

    Taking a single-directory name snapshot may exceed the soft time budget once.
    Saving that snapshot is essential: the next call must not pay that cost again.
    Image contents are never read and irrelevant top-level trees are never opened.
    """
    yield from _images._frames(_hooks, run, walk, report, deadline, extensions)

def _lock(path):
    return _images._lock(_hooks, path)

def _maintain_images(workspace,*,now=None,dry_run=False,max_seconds=2.0,max_files=20000,min_interval=3600,_completed_run=None):
    """Bounded housekeeping for known terminal Pacer records; never fails a run."""
    return _images._maintain_images(
        _hooks, workspace, now=now, dry_run=dry_run, max_seconds=max_seconds, max_files=max_files,
        min_interval=min_interval, _completed_run=_completed_run,
    )


def _storage_leaf(filename):
    """Base loads this file outside Pacer's import namespace."""
    path=Path(__file__).resolve().with_name(filename)
    return _read_storage_source(path, path.parent)


def _read_storage_source(path, managed):
    if not _io(path).is_file() or not _owned_path(path, managed, managed):
        return None
    values={'__file__':str(path),'__name__':'maauma_'+path.stem}
    exec(compile(_io(path).read_bytes(),str(path),'exec'),values)
    return values


def _json_idle(workspace,shared_backend,endpoint):
    """Advisory busy probe; compression never changes logical file contents.

    A new career can start after a probe. Unlike deleting an image, that does
    not invalidate its readers; the background worker stays below normal.
    """
    return _compression._json_idle(_hooks, workspace, shared_backend, endpoint)


def _json_runs(runs,report,deadline,after,attempt_after):
    yield from _compression._json_runs(_hooks, runs, report, deadline, after, attempt_after)


def _maintain_json(workspace,*,shared_backend,now=None,dry_run=False,max_seconds=2.0,max_files=20000,min_interval=3600):
    return _compression._maintain_json(
        _hooks, workspace, shared_backend=shared_backend, now=now, dry_run=dry_run,
        max_seconds=max_seconds, max_files=max_files, min_interval=min_interval,
    )


@contextmanager
def read_access_for_run(run_root,*,max_wait_seconds=10.0):
    """Serialize installed-run export reads with a retention slice.

    Source trees do not enable installed housekeeping and need no read mutex.
    Nested export/feedback readers on the same thread share one native handle.
    """
    workspace=Path(__file__).absolute().parents[2]
    leaf=_storage_leaf('pacer_run_retention.py')
    run=Path(run_root).absolute()
    if (leaf is None or not leaf['_installed'](workspace,workspace.parent.parent/'backend')
            or not run.is_relative_to(workspace/'runs')):
        yield
        return
    if not leaf['_plain'](run):raise ValueError('linked_run_read_path')
    path=workspace/'runs/maintenance/pacer-run-retention.lock'
    held=_RUN_READ_ACCESS.get()or{}
    key=str(path)
    existing=held.get(key)
    if existing is not None and existing[0]==threading.get_ident()and not existing[1].closed:
        opened=os.fstat(existing[1].fileno());named=leaf['_stat'](path)
        if (opened.st_dev,opened.st_ino)!=(named.st_dev,named.st_ino)or not leaf['_plain'](path):
            raise ValueError('run_read_mutex_changed')
        yield
        return
    deadline=time.monotonic()+max(0,max_wait_seconds)
    while True:
        try:
            stream=leaf['_take_lock'](path)
            break
        except OSError:
            if time.monotonic()>=deadline:raise RuntimeError('pacer_run_maintenance_busy')from None
            time.sleep(min(.02,max(0,deadline-time.monotonic())))
    token=_RUN_READ_ACCESS.set({**held,key:(threading.get_ident(),stream)})
    try:yield
    finally:
        _RUN_READ_ACCESS.reset(token)
        stream.close()


_PRUNE_NORMAL_OUTCOMES = frozenset({
    'completed',
    'graduated',
    'unqualified',
    'screened_out',
    'abandoned',
    'mei_unlock_failed',
    'training_failed',
    'classic_arc_lost',
})
_PRUNE_JSON_RE = re.compile(r'^(?:frame|ocr)_.*\.json$')


def prune_completed_attempt(attempt_root, *, outcome='completed', dry_run=False):
    """Prune intermediate turn PNGs and large JSONs after a normal/screened attempt ends.

    Abnormal stops/failures are intentionally preserved for post-mortem triage.
    """
    return _prune.prune_completed_attempt(_hooks, attempt_root, outcome=outcome, dry_run=dry_run)


def maintain(workspace,*,now=None,dry_run=False,max_seconds=2.0,max_files=20000,min_interval=3600,
             _completed_run=None,json_only=False,shared_backend=None,background_json=False,
             exclude_run=None,exclude_batch=None,runtime_owner=None):
    if json_only:
        # Compatibility for an already-started legacy compression worker. The
        # whole-run expiry has a single foreground owner, so the displayed
        # deletion counters cannot lose removals made by a second process.
        return _maintain_json(workspace,shared_backend=shared_backend,now=now,dry_run=dry_run,
            max_seconds=max_seconds,max_files=max_files,min_interval=min_interval)
    deadline=time.monotonic()+max(0,max_seconds)
    report={'removed':0,'removed_bytes':0,'errors':0,'budget_exhausted':False,
            'byte_count_basis':'logical_file_lengths','physical_bytes_released':None}
    try:
        leaf=_storage_leaf('pacer_run_retention.py')
        retention=leaf['maintain'](workspace,shared_backend=shared_backend,now=now,dry_run=dry_run,
            max_seconds=max(0,deadline-time.monotonic()),max_files=max_files,min_interval=min_interval,
            exclude_run=exclude_run,exclude_batch=exclude_batch,_deadline=deadline,runtime_owner=runtime_owner,
            _claim_ui_counts=bool(background_json and shared_backend is not None and runtime_owner is None)) if leaf else {
                'status':'unavailable','errors':1,'budget_exhausted':False}
    except Exception:
        retention={'status':'unavailable','errors':1,'budget_exhausted':False}
    report['run_retention']=retention
    # These legacy fields count image-only deletion. All new whole-run files
    # and bytes are counted exactly once under run_retention.
    report['errors']=retention.get('errors',0)
    report['budget_exhausted']=retention.get('budget_exhausted',False)
    # The old four/twelve-hour image-only deleter is superseded by the run
    # policy. In particular unavailable policy data authorizes no deletion.
    # Four-hour compression is redundant for ordinary evidence that now
    # expires after two hours. Existing foreground lifecycle/watch callbacks
    # keep expiry moving without launching another maintenance process.
    return report


if __package__:
    from ._split_hooks import ModuleHooks as _ModuleHooks
    from .pacer_storage_parts import (
        history as _history,
        images as _images,
        compression as _compression,
        prune as _prune,
    )

    _hooks = _ModuleHooks(globals())
else:
    # The base desktop executes checked source outside the Pacer package.
    # Resolve only the helper actually used, without importing game code.
    from functools import cache as _cache

    @_cache
    def _standalone_part(name):
        root = Path(__file__).resolve().parent
        source = _read_storage_source(root / "pacer_storage_parts" / (name + ".py"), root)
        if source is None:
            raise ImportError(f"Storage helper unavailable: {name}")
        return source

    class _StandaloneBindings:
        def __init__(self, part=None):
            self._part = part

        def __getattr__(self, name):
            namespace = globals() if self._part is None else _standalone_part(self._part)
            try:
                return namespace[name]
            except KeyError:
                raise AttributeError(name) from None

    _hooks = _StandaloneBindings()
    _history = _StandaloneBindings("history")
    _images = _StandaloneBindings("images")
    _compression = _StandaloneBindings("compression")
    _prune = _StandaloneBindings("prune")
