"""Career review bundles with an optional saved abnormal-stop game frame.

Export never captures a device, changes a run, or reconstructs missing facts.
Only selected gameplay fields are copied; credentials and local source paths
are not part of the exchange format.
"""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

import logging as _logging
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.career_review_export_parts import (
    diagnostics as _diagnostics,
    turn_review as _turn_review,
    bundle as _bundle,
)

_hooks = _ModuleHooks(globals())
_logger = _logging.getLogger(__name__)

SCHEMA = 'uma.career_review.v1'
TABS = ('speed','stamina','power','guts','wisdom')
STATS = (*TABS,'skill_pt')
DROP = {'source','sources','path','absolute_path','output','image','image_path',
        'screenshot_path','source_path','report_path','sha256','source_sha256',
        'source_frame_sha256','bbox','portrait_source','portrait_sources','raw_data',
        'source_manifest','execution_root','traceback','stack_trace'}
ORDINARY_MARKER = 'session/pacer_center_run.json'


def _clean(value, depth=0):
    if depth > 9:return None
    if value is None or type(value) in (bool,int):return value
    if isinstance(value,float):return round(value,5) if math.isfinite(value) else None
    if isinstance(value,str):
        if value.startswith('data:image/'):return None
        text=re.sub(r'(?:[A-Za-z]:[\\/]|\\\\)[^\s\"\']+', '<local-path>', value)
        text=re.sub(r'https?://\S+', '<url>', text)
        text=re.sub(r'(?i)((?:token|password|secret|authorization|api[_ -]?key)\s*[=:]\s*)[^\s,;]+',r'\1<redacted>',text)
        text=re.sub(r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|\bsk-[A-Za-z0-9_-]{24,})','<credential-omitted>',text)
        return text[:4000]
    if isinstance(value,list):return [_clean(item,depth+1) for item in value[:250]]
    if isinstance(value,dict):
        return {str(key):_clean(item,depth+1) for key,item in value.items()
                if key not in DROP and not any(word in str(key).lower()
                    for word in ('token','password','cookie','secret','base64','api_key','apikey','authorization','credential'))}
    return None


def _pick(value, *fields):
    value=value if isinstance(value,dict) else {}
    return {field:_clean(value[field]) for field in fields if field in value}


def _read(path, issues=None):
    try:
        value=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        if issues is not None:issues.append({'file':Path(path).name,'reason':'record_unavailable'})
        return {}


def _owned_file(path, run):
    try:
        return Path(path).resolve().is_relative_to(Path(run).resolve())
    except (OSError, ValueError):
        return False


def _read_run(path, run, issues=None, *, check_run=True):
    if not _owned_file(path, run):
        if issues is not None:issues.append({'file':Path(path).name,'reason':'record_outside_run'})
        return {}
    value=_read(path,issues)
    if check_run and any(value.get(key) not in (None,Path(run).name) for key in ('run_id','run_session_id')):
        if issues is not None:issues.append({'file':Path(path).name,'reason':'record_run_mismatch'})
        return {}
    return value


def _ordinary_metadata(run, progress):
    metadata=_read_run(run/ORDINARY_MARKER,run)
    endpoint=metadata.get('endpoint')
    if (not re.fullmatch(r'larc_panel_[A-Za-z0-9_-]+',run.name)
            or metadata.get('schema_version')!='uma.pacer_center_run.v1'
            or metadata.get('source')!='private_pacer_center' or metadata.get('mode')!='career'
            or metadata.get('run_id')!=run.name or progress.get('run_session_id')!=run.name
            or not isinstance(endpoint,str) or not re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}',endpoint)
            or not 1<=int(endpoint.rsplit(':',1)[1])<=65535 or progress.get('device')!=endpoint
            or not isinstance(metadata.get('setup'),dict)):
        return None
    if 'cut_origin' in metadata:
        origin=metadata['cut_origin']
        # Restrict which files the shared operational validator may consult.
        # The validator remains the authority for found/current-attempt state.
        if (run.parent.name.casefold()!='attempts' or run.parent.parent.parent.name.casefold()!='runs'
                or not isinstance(origin,dict) or not isinstance(origin.get('batch_root'),str)
                or not _owned_file(run/'session/larc_terminal_settlement.json',run)):
            return None
        try:
            if Path(origin['batch_root']).resolve()!=run.parent.parent:return None
            from core.career_panel_presets import record_for_path
            record_for_path(run,root=run.parents[3],endpoint=endpoint,include_settings=False,review_only=True)
        except (ImportError,OSError,ValueError,TypeError,KeyError):
            return None
    elif run.parent.name.casefold()!='runs':
        return None
    return metadata


def _cut_origin_view(run, metadata):
    return {'batch_id':run.parent.parent.name,
            **_pick(metadata.get('cut_origin'),'attempt_id','status_at_handoff'),
            **_pick(metadata,'handed_off_at')}


def _review_source(run, progress):
    if run.parent.name.casefold()=='attempts':
        batch_root=run.parent.parent
        batch=_read_run(batch_root/'cut_farming.json',batch_root,check_run=False)
        attempts=batch.get('attempts') or []
        if not isinstance(attempts,list):attempts=[]
        attempt=next((a for a in attempts if isinstance(a,dict) and a.get('run_id')==run.name),None)
        if attempt is not None:
            metadata=_ordinary_metadata(run,progress)
            if metadata is not None and 'cut_origin' in metadata:
                return {'mode':'career','config':metadata['setup'],'attempt':attempt,
                    'metadata':metadata,'cut_origin':_cut_origin_view(run,metadata)}
            return {'mode':'cut','config':batch.get('config') or {},'attempt':attempt}
    if (run/ORDINARY_MARKER).exists():
        metadata=_ordinary_metadata(run,progress)
        if metadata is None:raise ValueError('普通育成记录归属不一致。')
        return {'mode':'career','config':metadata['setup'],'attempt':{},'metadata':metadata}
    # Explicit offline callers may inspect old unregistered records. They are
    # not added to the panel list or silently associated with a cut batch.
    return {'mode':'unknown','config':{},'attempt':{}}


def _diagnostic_owned(run):
    folder=run/'session/stop_diagnostic'
    return all(_owned_file(folder/name,run) for name in ('manifest.json','stop.jpg'))


def review_feedback_image(run):
    if not _diagnostic_owned(run):return None
    from core.auto_trainer.cut_stop_diagnostic import feedback_image
    return feedback_image(run)


def _review_diagnostic(run):
    if not _diagnostic_owned(run):return None,None
    from core.auto_trainer.cut_stop_diagnostic import read_stop_diagnostic
    return read_stop_diagnostic(run)


def _stats(value):
    value=value if isinstance(value,dict) else {}
    return {key:_clean(value.get(key,value.get('intelligence') if key=='wisdom' else None)) for key in STATS}


def _expectation_diagnostic(value, *fields):
    result = {}
    for key, item in _diagnostic_pick(value, *fields).items():
        if key in ('read_mode', 'reason'):
            if isinstance(item, str) and re.fullmatch(r'[a-z][a-z0-9_]{0,30}', item):
                result[key] = item
        elif key in ('text', 'raw_text') or (key == 'raw' and isinstance(item, str)):
            # Keep the short percentage crop, including common misread glyphs.
            if isinstance(item, str) and re.fullmatch(r'[0-9OoIlxX.,!?%％ +\-]{1,16}', item):
                result['raw_text' if key == 'text' else key] = item
        elif item is None or type(item) in (int, float):
            result[key] = item
    return result


def _growth_review(value):
    growth = _pick(value, 'status', 'supporter_points', 'expectation', 'expectation_percent', 'adaptation_points')
    if not isinstance(value, dict):
        return growth
    quarantine = _expectation_diagnostic(value.get('expectation_quarantine'), 'reason', 'raw', 'high_water')
    if quarantine:
        growth['expectation_quarantine'] = quarantine
    evidence = value.get('evidence')
    if isinstance(evidence, dict):
        read = _expectation_diagnostic(evidence.get('expectation'), 'read_mode', 'text', 'raw_text',
                                       'confidence', 'attempts')
        if read:
            growth['expectation_evidence'] = read
            if 'read_mode' in read:
                growth['expectation_read_mode'] = read['read_mode']
    return growth


def _state(value):
    value=value if isinstance(value,dict) else {}
    scenario=value.get('scenario_state') or {}
    period=value.get('period') or (scenario.get('larc_period') or {}).get('value')
    return {**_pick(value,'turn','turn_index','remaining_turns','target_text','vitality'),
            'stats':_stats(value.get('current_stats',value.get('stats'))),
            'period':_clean(period),'mood':scenario.get('mood',value.get('mood')),
            'larc_remaining_turns':_clean(scenario.get('larc_remaining_turns')),
            'growth':_growth_review(scenario.get('larc_growth_observation'))}


def _participant(value):
    return {
        **_pick(value,'slot','win_guaranteed','win_rate_band','win_guarantee_basis','member_match_reason'),
        'member':_pick(value.get('member_ref'),'status','member_id','identity_scope'),
        'identity':_pick(value.get('identity'),'status','matched_card_id','character_id','character_name','reason'),
        'role':_pick(value.get('role'),'status','kind','icon_type','confidence','reason'),
        'bond':{**_pick(value.get('bond'),'status','reason','fill_ratio_estimate','color','is_max'),
                'approximate':True},
        'charge':_pick(value.get('charge'),'status','reason','capacity','filled_cells','preview_cells','is_full'),
        'hint':_pick(value.get('training_hint'),'status','present','reason'),
        'reward':_pick(value.get('ss_reward') or value.get('current_reward'),
            'status','kind','amount','earned','reason'),
    }


def _diagnostic_pick(value, *fields):
    """Keep short scalar explanations, never nested solver/input objects."""
    return _diagnostics._diagnostic_pick(_hooks, value, *fields)


def _diagnostic_stats(value):
    return _diagnostics._diagnostic_stats(_hooks, value)


def _diagnostic_route(value):
    return _diagnostics._diagnostic_route(_hooks, value)


def _stateful_diagnostic(value):
    """Finite saved-model evidence, separate from actual game receipts.

    The solver has at most a two-step dynamic prefix. Three branch summaries
    and two before/after steps retain that explanation without exporting the
    full sampled layouts, recursive input packet, paths or source images.
    """
    return _diagnostics._stateful_diagnostic(_hooks, value)


def _close_training_diagnostic(value):
    return _diagnostics._close_training_diagnostic(_hooks, value)


def _wisdom_reserve_diagnostic(value):
    return _diagnostics._wisdom_reserve_diagnostic(_hooks, value)


def _recovery_policy_diagnostic(value):
    return _diagnostics._recovery_policy_diagnostic(_hooks, value)


def _purchase_coupling_diagnostic(value):
    return _diagnostics._purchase_coupling_diagnostic(_hooks, value)


def _focused_procurement_diagnostic(value):
    return _diagnostics._focused_procurement_diagnostic(_hooks, value)


def _ss_cycle_diagnostic(value):
    return _diagnostics._ss_cycle_diagnostic(_hooks, value)


def _departure18_diagnostic(value):
    """Planning values stay in diagnostics, never in observed five-stat fields."""
    return _diagnostics._departure18_diagnostic(_hooks, value)


def _strategy_identity(goal):
    return _diagnostics._strategy_identity(goal)


def _joint192_low_diagnostic(value):
    """Only quote counters, elapsed time and outcome; never solver rows/state."""
    return _diagnostics._joint192_low_diagnostic(_hooks, value)


def _career_joint_diagnostic(value):
    """Bounded quote explanation, not a full future route or payment record."""
    return _diagnostics._career_joint_diagnostic(_hooks, value)


def _segment_summary(value):
    return _turn_review._segment_summary(_hooks, value)


def _score(value):
    return _turn_review._score(_hooks, value)


def _ss_review(value, snapshot):
    """Keep SS's own comparison inputs, rather than an earlier capture state."""
    return _turn_review._ss_review(_hooks, value, snapshot)


def _training(value):
    return _turn_review._training(_hooks, value)


def _ai_review(run):
    return _turn_review._ai_review(_hooks, run)


def _information_review(value):
    return _turn_review._information_review(_hooks, value)


def _local_reference(value, run):
    """Rebind old absolute references after moving a portable folder."""
    return _turn_review._local_reference(value, run)


def _review_status(run, attempt, *, mode='cut'):
    status=attempt.get('status','unknown')
    labels={'abandoned':'已弃养','abandoned_and_restarted':'已弃养','stopped':'已停止',
        'found':'发现切','found_kept':'有切保留','found_for_validation':'发现切（测试）',
        'no_cut_at_cutoff':'截止未出切','no_cut_after_character_event':'小切事件未出切',
        'mei_unlock_failed':'黄帽解锁失败','training_failed':'训练失败待重开','classic_arc_lost':'首凯未胜弃养','classic_arc_loss_restart':'首凯未胜弃养','benchmark_cutoff':'测试截止',
        'supporter_deadline_missed':'期限积分不足待重开'}
    if mode!='cut':labels={'stopped':'已停止','paused':'已暂停','career_complete':'育成结束'}
    if isinstance(status,str) and status in labels:return labels[status]
    # A persisted attempt marked running is not evidence of a live worker.
    # Prefer its last recorded result, and otherwise say only unfinished.
    folders=sorted(run.glob('autonomous_*'),reverse=True)
    for folder in folders:
        path=folder/'summary.final.json'
        if not path.is_file():path=folder/'summary.json'
        if not path.is_file():continue
        summary=_read_run(path,run)
        if not summary:continue
        if summary.get('run_session_id') not in {None,run.name}:continue
        if summary.get('career_complete') is True:return '育成结束'
        last=summary.get('status')
        if last=='stopped':return '已停止' if summary.get('stop_reason')=='user_stop' else '已中断'
        if last in {'failed','error','handoff'}:return '已中断'
        if last=='paused':return '已暂停'
        if last=='batch_limit_reached':return '本轮已结束'
        break
    return '未结束' if status in {'running','unknown','ready'} else '待查看'


def _review_record(base, run, progress, config, attempt, *, mode, index=None, started=None):
    config=config if isinstance(config,dict) else {}
    name=config.get('character_name') or config.get('character_id') or '未知角色'
    status=attempt.get('status',progress.get('status','unknown'))
    if not isinstance(status,str):status='unknown'
    status_label=_review_status(run,{'status':status},mode=mode)
    timestamp=None
    if isinstance(started,str):
        try:timestamp=datetime.fromisoformat(started)
        except ValueError:
            timestamp = None  # Fall back to the timestamp in the run directory name.
    if timestamp is None:
        match=re.fullmatch(r'larc_panel_(\d{8}_\d{6}|\d{12})_.+',run.name)
        if match:
            stamp=match[1]
            try:timestamp=datetime.strptime(stamp,'%Y%m%d_%H%M%S') if '_' in stamp else datetime.strptime('20'+stamp,'%Y%m%d%H%M%S')
            except ValueError:
                timestamp = None  # An invalid directory date keeps the unknown-time label.
    label=f"{timestamp.strftime('%m-%d %H:%M') if timestamp else '时间未知'} · {name} · {status_label}"
    if mode=='career':label='自动育成 · '+label
    return {'id':run.relative_to(base).as_posix(),'run_id':run.name,'label':label,
        'started_at':timestamp.isoformat() if timestamp else None,'attempt_index':index,
        'status_label':status_label,'character_name':config.get('character_name'),
        'actions_completed':progress.get('actions_completed'),'next_turn':progress.get('next_turn'),
        'status':status,'character_id':config.get('character_id'),'mode':mode}


def list_career_reviews(root, *, mode=None):
    if mode not in (None,'cut','career'):raise ValueError('复盘模式应为刷切或自动育成。')
    root=Path(root).resolve();base=(root/'runs').resolve();records=[]
    for batch_file in base.glob('*/cut_farming.json'):
        if batch_file.resolve()!=batch_file:continue
        batch=_read(batch_file);config=batch.get('config') or {}
        attempts=batch.get('attempts') or []
        if not isinstance(attempts,list):continue
        for index,attempt in enumerate(attempts,1):
            if not isinstance(attempt,dict):continue
            run_id=attempt.get('run_id')
            if not isinstance(run_id,str) or run_id in {'.','..'} or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}',run_id):continue
            run=batch_file.parent/'attempts'/run_id
            if run.resolve()!=run or not run.is_dir():continue
            progress=_read_run(run/'progress.json',run)
            if progress.get('run_session_id')!=run.name:continue
            metadata=_ordinary_metadata(run,progress)
            if metadata is not None and 'cut_origin' in metadata:
                record=_review_record(base,run,progress,metadata['setup'],{},mode='career',index=index,
                    started=metadata.get('started_at'))
                record['cut_origin']=_cut_origin_view(run,metadata)
                record['label']=record['label'].replace('自动育成 ·','自动育成（刷切保留转入） ·',1)
                records.append(record)
            else:
                records.append(_review_record(base,run,progress,config,attempt,mode='cut',index=index))
    # Only explicit Pacer-center records directly below runs belong here. A
    # progress.json in an experiment/another task is not enrollment evidence.
    for run in base.glob('larc_panel_*'):
        if not run.is_dir() or run.resolve()!=run:continue
        progress=_read_run(run/'progress.json',run)
        metadata=_ordinary_metadata(run,progress)
        if metadata is None:continue
        records.append(_review_record(base,run,progress,metadata['setup'],{},mode='career',
            started=metadata.get('started_at')))
    return sorted((record for record in records if mode is None or record['mode']==mode),
                  key=lambda r:r['run_id'],reverse=True)


def checked_review_run(root, identifier):
    root=Path(root).resolve();base=(root/'runs').resolve()
    if not isinstance(identifier,str) or identifier not in {r['id'] for r in list_career_reviews(root)}:
        raise ValueError('请选择复盘列表中的一局。')
    run=(base/identifier).resolve()
    if not run.is_relative_to(base):raise ValueError('复盘记录超出本包目录。')
    return run


def build_career_review(run_root, *, package_root=None):
    from core.auto_trainer.pacer_storage import read_access_for_run
    with read_access_for_run(run_root):
        return _build_career_review(run_root,package_root=package_root)


def _build_career_review(run_root, *, package_root=None):
    return _bundle._build_career_review(_hooks, run_root, package_root=package_root)


def export_career_review(root, identifier):
    return _bundle.export_career_review(_hooks, root, identifier)


def _export_career_review(root, identifier):
    return _bundle._export_career_review(_hooks, root, identifier)
