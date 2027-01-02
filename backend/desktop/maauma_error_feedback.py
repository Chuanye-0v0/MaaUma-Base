"""Preview first. Only the explicit submit action may send a bound game frame."""
from __future__ import annotations

from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler,ProxyHandler,Request,build_opener
import uuid

from desktop.product_updates import UpdateError,contained,read_json,write_json

SCHEMA='maauma.error_feedback.v1'
DEFAULT_ENDPOINT='https://api.maauma.top/v1/bug-feedback'
LEGACY_ENDPOINT='https://maauma-private.2234198378.workers.dev/v1/bug-feedback'
REPORT_FOLDER='logs/error-feedback'
TASK_FAILURE_POINTER='logs/task-failures/latest.json'
TASK_FAILURE_SCHEMA='maauma.task_failure_pointer.v1'
TASK_LAUNCH_FAILURE_SCHEMA='maauma.task_launch_failure_pointer.v1'
TASK_LAUNCH_FAILURE_POINTER='logs/task-failures/latest-launch.json'
TASK_NAMES={'plant':'开种','harvest':'收菜','jjc':'JJC','activities':'日常赛事',
    'daily_legend':'日常传奇赛事','limited_legend':'限时传奇赛','story_event':'活动领奖／转盘',
    'daily_rewards':'每日任务领奖／礼物箱','champions_registration':'大赛报名',
    'champions_race':'大赛','cleanup':'收尾','seed_cycle':'连续育成','free_gacha':'免费招募',
    'racing_carnival':'竞速嘉年华','strongest_team':'最强队伍','loh':'英雄谭','guild_daily':'社团日常',
    'monthly_match':'月度对抗赛常规赛'}
JOB_ID=re.compile(r'job-[A-Za-z0-9_-]{1,128}')
DIAGNOSTIC_ID=re.compile(r'[A-Za-z][A-Za-z0-9_.:-]{0,119}')
MAX_REQUEST=256*1024
MAX_REPORT=64*1024
FEEDBACK_ID=re.compile(r'BF-[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}',re.I)
PAYLOAD_FIELDS={'submission_id','app_version','area','title','steps','expected','actual','contact'}
NOTICE='文字已脱敏，不含配置和历史日志。截图需另行勾选。'

_CREDENTIAL_KEY=re.compile(
    r'''(?ix)(["']?(?:activation[_ -]?code|invite[_ -]?code|access[_ -]?token|refresh[_ -]?token|
        authorization|password|passwd|api[_ -]?key|secret(?:[_ -]?(?:key|id))?|
        pushplus[_ -]?token|token|encrypted|device[_ -]?id|binding[_ -]?id|client[_ -]?id|public[_ -]?key|
        user[_ -]?name|account[_ -]?name|(?:mirrorchyan[_ -]?)?cdk|user[_ -]?id|account[_ -]?id|uid|
        激活码|邀请码|密码|令牌|密钥|用户名|昵称|账号|训练员ID)["']?\s*[:=]\s*)
        (?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)''')
_TOKENS=re.compile(r'''(?ix)
    \bMI-[a-f0-9]{20,}\b|\b(?:md_|mc_)[A-Za-z0-9._~\-]{8,}|
    \bMU-(?:[0-9A-F]{4}-){3}[0-9A-F]{4}\b|
    \b(?:github_pat_|gh[pousr]_)[A-Za-z0-9_]{12,}|
    \bAKID[A-Za-z0-9]{16,}|\bsk-[A-Za-z0-9_\-]{16,}''')
_BEARER=re.compile(r'(?i)\bBearer\s+[A-Za-z0-9._~+/\-]+={0,2}')
_URL=re.compile(r'''https?://[^\s<>"']+''',re.I)
_WINDOWS_PATH=re.compile(r'''(?i)(?<!\w)(?:[a-z]:[\\/]|\\\\[^\\\r\n]+\\)[^\r\n<>"|]*''')
_UNIX_PATH=re.compile(r'''(?<![\w:])/(?:Users|home|root|mnt|tmp|var|opt|srv|workspace)(?:/[^\r\n<>"']*)?''')
_EMAIL=re.compile(r'(?i)\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b')


class FeedbackError(RuntimeError):
    pass


def _excerpt(value,limit):
    # The existing web endpoint counts JavaScript UTF-16 code units.
    raw=value.encode('utf-16-le')
    if len(raw)//2<=limit:return value
    marker='\n[已省略过长内容]\n'
    remaining=limit-len(marker);head=remaining*3//4
    return raw[:head*2].decode('utf-16-le',errors='ignore')+marker+raw[-(remaining-head)*2:].decode('utf-16-le',errors='ignore')


def _redacted_url(match):
    try:
        parsed=urlsplit(match[0])
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            return parsed.scheme+'://'+(parsed.hostname or '[HOST]')+parsed.path+'[URL_DETAILS_REDACTED]'
    except ValueError:return '[URL_REDACTED]'
    return match[0]


def _redacted_path(match):
    line=re.search(r':(?:line\s*)?(\d+)\s*$',match[0],re.I)
    return '[PATH]'+(':line '+line[1] if line else '')


def redact(value,limit=4000):
    if not isinstance(value,str):raise FeedbackError('error_feedback_invalid')
    value=value[:MAX_REQUEST]
    value=_URL.sub(_redacted_url,value)
    value=_BEARER.sub('Bearer [REDACTED]',value)
    value=_CREDENTIAL_KEY.sub(lambda match:match[1]+'[REDACTED]',value)
    value=_TOKENS.sub('[REDACTED]',value)
    value=_WINDOWS_PATH.sub(_redacted_path,value)
    value=_UNIX_PATH.sub(_redacted_path,value)
    value=_EMAIL.sub('[EMAIL]',value)
    value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]','',value)
    return _excerpt(value.strip(),limit)


def _report_id(value):
    if not isinstance(value,str):raise FeedbackError('error_feedback_invalid')
    try:parsed=uuid.UUID(value)
    except ValueError:raise FeedbackError('error_feedback_invalid') from None
    if str(parsed)!=value.lower():raise FeedbackError('error_feedback_invalid')
    return str(parsed)


def _path(root,report_id):
    return contained(Path(root).resolve(strict=True),REPORT_FOLDER+'/'+_report_id(report_id)+'.json')


def _payload(value,report_id,*,message_limit=800):
    actions=value.get('recent_actions',[])
    if not isinstance(actions,list) or not all(isinstance(item,str) for item in actions):
        raise FeedbackError('error_feedback_invalid')
    kind=redact(value.get('exception_type','Exception'),140) or 'Exception'
    message=redact(value.get('message',''),message_limit)
    stack=redact(value.get('stack_trace',''),4000)
    actual=_excerpt('\n'.join(part for part in (kind,message,stack) if part),4000)
    training=value.get('report_context')=='training'
    return {'submission_id':report_id,'app_version':redact(value.get('app_version','unknown'),100) or 'unknown',
        'area':'育成中心' if training else '界面异常','title':_excerpt(('育成中心：' if training else '界面异常：')+kind,160),
        'steps':'\n'.join(redact(item,300) for item in actions[-8:]),
        'expected':'育成按当前设置继续，或给出明确的停止原因。' if training else '界面正常响应并完成当前操作。',
        'actual':actual,'contact':''}


def _load(root,report_id):
    path=_path(root,report_id)
    if not path.is_file():raise FeedbackError('error_feedback_not_found')
    if path.stat().st_size>MAX_REPORT:raise FeedbackError('error_feedback_invalid')
    value=read_json(path)
    if (not isinstance(value,dict) or value.get('schema_version')!=SCHEMA or value.get('report_id')!=report_id
            or not isinstance(value.get('payload'),dict) or set(value['payload'])!=PAYLOAD_FIELDS
            or value['payload'].get('submission_id')!=report_id):
        raise FeedbackError('error_feedback_invalid')
    # Reapply text redaction if a local report was edited before submission.
    for field,limit in {'app_version':100,'area':80,'title':160,'steps':4000,'expected':2000,'actual':4000,'contact':200}.items():
        value['payload'][field]=redact(value['payload'][field],limit)
    return value


def _preview(report):
    body=report['payload']
    if report.get('task_failure') and report['task_failure'].get('job_id') is None:
        return '\n'.join(('MaaUma 日活失败报告','版本：'+body['app_version'],body['title'],
                          body['actual'],'仅提交上述文字，不含截图、配置或历史日志。'))
    return '\n'.join(('MaaUma 错误报告','版本：'+body['app_version'],body['title'],
        '最近操作：\n'+(body['steps'] or '未提供'), '异常详情：\n'+body['actual'],NOTICE))


def prepare(root,value):
    if not isinstance(value,dict):raise FeedbackError('error_feedback_invalid')
    if value.get('report_id') is not None:
        report_id=_report_id(value['report_id']);report=_load(root,report_id)
    else:
        report_id=str(uuid.uuid4())
        report={'schema_version':SCHEMA,'report_id':report_id,'created_at':datetime.now(timezone.utc).isoformat(),
                'payload':_payload(value,report_id)}
        write_json(_path(root,report_id),report)
    return {'ok':True,'report_id':report_id,'preview_text':_preview(report),'notice':NOTICE}


def _text(value,limit):
    return redact(value,limit) if isinstance(value,str) else ''


def _job_id(value):
    if not isinstance(value,str) or not JOB_ID.fullmatch(value):
        raise FeedbackError('error_feedback_invalid')
    return value


def _diagnostic_id(value):
    return value if isinstance(value,str) and DIAGNOSTIC_ID.fullmatch(value) else ''


def _failed(value):
    return isinstance(value,dict) and value.get('ok') is False and value.get('reason')!='operator_stop'


# These are codes, not client-provided descriptions. No exception text, ADB
# address, configuration, command line or arbitrary task name crosses this path.
_QUEUE_ID = re.compile(r"[0-9a-f]{32}")
_LAUNCH_REASONS = {
    "pipeline_load_failed": "加载日活任务列表失败",
    "queue_prepare_failed": "准备日活队列失败",
    "device_selection_failed": "未能确认当前模拟器",
    "adb_not_found": "找不到所选的 ADB 程序",
    "seed_preflight_failed": "开种检查失败，请核对连接并重新检测",
    "seed_previous_unverified": "上次开种尚未核实，请到「开种 → 上次育成」处理",
    "connection_save_failed": "保存本次连接信息失败",
    "task_options_failed": "准备任务选项失败",
    "startup_script_failed": "执行开始脚本失败",
    "device_connect_failed": "连接模拟器失败",
    "pretask_failed": "执行启动前检查失败",
    "resource_load_failed": "载入任务资源失败",
    "controller_init_failed": "初始化控制器失败",
    "controller_link_failed": "控制器连接失败",
    "agent_start_failed": "启动 Agent 失败",
    "capture_test_failed": "测试截图失败",
    "agent_parameters_invalid": "Agent 解析任务参数失败",
    "connection_config_failed": "读取本次连接信息失败",
    "worker_request_failed": "创建后台任务或写入请求失败",
    "worker_start_failed": "启动后台任务进程失败",
    "agent_receipt_failed": "传递任务回执失败",
    "worker_monitor_failed": "读取后台任务进度失败",
    "worker_result_invalid": "后台任务结果无法解析",
    "task_dispatch_failed": "任务执行失败，未取得本次后台结果",
    "queue_execution_failed": "日活队列执行异常",
    "post_script_failed": "执行结束脚本失败",
}
_ERROR_KINDS = {
    "permission": "访问受限", "missing": "找不到文件或目录", "io": "文件读写异常",
    "timeout": "操作超时", "invalid": "数据或设置无效", "process": "进程异常",
    "runtime": "运行异常",
}
# After dispatch we cannot infer from a lost receipt whether any input occurred.
_UNCERTAIN = {"agent_receipt_failed","worker_monitor_failed","worker_result_invalid",
              "task_dispatch_failed","queue_execution_failed","post_script_failed"}


def _queue_id(value):
    return value if isinstance(value,str) and _QUEUE_ID.fullmatch(value) else None


def record_launch_failure(root,task,reason,error,queue_id=None):
    if reason not in _LAUNCH_REASONS or task not in TASK_NAMES:
        raise FeedbackError("error_feedback_invalid")
    kind=next((name for cls,name in ((PermissionError,"permission"),(FileNotFoundError,"missing"),
              (TimeoutError,"timeout"),(OSError,"io"),(ValueError,"invalid"),(TypeError,"invalid"))
              if isinstance(error,cls)),"runtime")
    pointer={"schema_version":TASK_LAUNCH_FAILURE_SCHEMA,"stage":"launch","reason":reason,
             "failed_at":datetime.now(timezone.utc).isoformat(),"task":task,"error_kind":kind}
    if _queue_id(queue_id):pointer["queue_id"]=queue_id
    write_json(contained(Path(root).resolve(strict=True),TASK_LAUNCH_FAILURE_POINTER),pointer)


def record_task_failure(root,task,result,job_id,failed_at=None,*,queue_id=None):
    """Point at this completed failure only; the caller keeps reporting errors nonfatal."""
    if not _failed(result):return False
    if not isinstance(task,str) or task not in TASK_NAMES:raise FeedbackError('error_feedback_invalid')
    job_id=_job_id(job_id)
    fallback={key:_text(result.get(key),limit) for key,limit in
              (('reason',800),('error_type',140),('error',1200))}
    pointer={'schema_version':TASK_FAILURE_SCHEMA,'job_id':job_id,'task':task,
        'failed_at':_text(failed_at,100) or datetime.now(timezone.utc).isoformat(),
        'fallback':{key:text for key,text in fallback.items() if text}}
    if _queue_id(queue_id):pointer["queue_id"]=queue_id
    write_json(contained(Path(root).resolve(strict=True),TASK_FAILURE_POINTER),pointer)
    return True


def _event_tail(path):
    """Read only this job's small tail, never historical jobs or arbitrary log paths."""
    if not path.is_file():return []
    with path.open('rb') as stream:
        stream.seek(0,2);size=stream.tell();start=max(0,size-64*1024);stream.seek(start)
        raw=stream.read(64*1024)
    lines=raw.decode('utf8',errors='replace').splitlines()
    if start and lines:lines=lines[1:]
    events=[]
    for line in lines[-32:]:
        try:event=json.loads(line)
        except (ValueError,TypeError):continue
        if isinstance(event,dict):events.append(event)
    return events


def _recent_task_actions(result,events):
    actions=[]
    records=result.get('records')
    if isinstance(records,list):
        for record in records[-8:]:
            if not isinstance(record,dict):continue
            action=_diagnostic_id(record.get('action_id') or record.get('action'))
            if action:actions.append(action)
    for event in events:
        action=_diagnostic_id(event.get('action_id') or event.get('action'))
        phase=_diagnostic_id(event.get('phase') or event.get('stage'))
        # The shipped JJC progress event has no action field; keep only the
        # identifier pair in its known message, never free-form account text.
        message=event.get('message')
        transition=(re.search(r'\b([A-Za-z][A-Za-z0-9_]{0,79})\s*→\s*([A-Za-z][A-Za-z0-9_]{0,79})(?:[；;\s]|$)',message)
                    if isinstance(message,str) else None)
        # Keep only exact, known phase labels and bounded counters. No account names or OCR.
        seed=(re.fullmatch(r'种马 ([0-9]{1,5})/([0-9]{1,5})：(?:开种|检查成熟育成／收菜与因子|检测到已有育成已进入结算页，直接转入收菜与因子阶段)',message)
              if phase=='seed_cycle' and isinstance(message,str) else None)
        if seed:action=f'第 {seed[1]}/{seed[2]} 轮 · '+('开种' if message.endswith('开种') else '收菜与因子')
        elif message=='当前页面不属于本任务，先按已识别路径返回主页':action='识别任务入口并尝试返回主页'
        elif transition:action=transition[1]+' → '+transition[2]
        elif action and phase:action=phase+' → '+action
        if action and (not actions or actions[-1]!=action):actions.append(action)
    return actions[-8:]


def _failure_datetime(stamp):
    try:
        if not isinstance(stamp,str) or len(stamp)>100:return None
        # The panel uses .NET round-trip dates; Python 3.9 accepts at most six
        # fractional digits and expects an explicit UTC offset.
        if stamp.endswith("Z"):stamp=stamp[:-1]+"+00:00"
        date=datetime.fromisoformat(re.sub(r"(\.\d{6})\d(?=[+-])",r"\1",stamp))
        return date if date is not None and date.tzinfo is not None else None
    except ValueError:
        return None


def _latest_task_pointer(root):
    # Read only these two known files. A pre-worker failure cannot overwrite or
    # impersonate the latest real job. Select the newest complete failure; a
    # potentially newer interrupted write asks the user to retry instead of
    # silently sending an older task. No directory-wide log search.
    choices=[]
    for relative,schema in ((TASK_FAILURE_POINTER,TASK_FAILURE_SCHEMA),(TASK_LAUNCH_FAILURE_POINTER,TASK_LAUNCH_FAILURE_SCHEMA)):
        path=contained(root,relative)
        try:
            modified=path.stat().st_mtime
        except FileNotFoundError:
            continue
        try:
            pointer=read_json(path)
            if pointer.get('schema_version')!=schema:
                raise ValueError('invalid_failure_schema')
            date=_failure_datetime(pointer.get('failed_at'))
            rank=date.timestamp() if date is not None else modified
        except (OSError,ValueError,TypeError,OverflowError,UpdateError):
            pointer=None;rank=modified
        choices.append((rank,modified,pointer))
    if not choices:raise FeedbackError('error_feedback_no_task_failure')
    pointer=max(choices,key=lambda row:row[:2])[2]
    if pointer is None:raise FeedbackError('error_feedback_unavailable')
    return pointer


def _launch_failure(pointer):
    if not isinstance(pointer,dict) or pointer.get("schema_version")!=TASK_LAUNCH_FAILURE_SCHEMA:
        raise FeedbackError("error_feedback_no_task_failure")
    code=pointer.get("reason")
    stage=pointer.get("stage")
    date=_failure_datetime(pointer.get("failed_at"))
    stamp=date.isoformat() if date is not None else ""
    display_time=date.astimezone().strftime("%Y-%m-%d %H:%M:%S %z") if date else "未记录"
    task="preflight"
    if stage=="preflight" and code in ("daily_runtime_access_denied","daily_runtime_io_error"):
        scope=pointer.get("scope")
        if scope not in ("runs","runs/queue-generation.txt"):
            raise FeedbackError("error_feedback_no_task_failure")
        title="任务启动失败：运行目录不可写"
        details=["日活任务尚未启动（无任务记录）。","失败阶段：preflight",
                 "失败时间："+(stamp or "未记录"),"目录或文件："+scope,"原因："+code]
        actions=[]
    elif stage=="launch" and isinstance(code,str) and code in _LAUNCH_REASONS:
        requested=pointer.get("task")
        if isinstance(requested,str) and requested in TASK_NAMES:task=requested
        label=_LAUNCH_REASONS[code]
        uncertain=code in _UNCERTAIN
        title=("日活任务异常：" if uncertain else "任务启动失败：")+label
        details=["任务："+TASK_NAMES.get(task,"日活队列"),"失败时间："+display_time,"错误代码："+code]
        category=pointer.get("error_kind")
        if isinstance(category,str) and category in _ERROR_KINDS and category!="runtime":
            details.append("异常类别："+_ERROR_KINDS[category])
        advice={
            "adb_not_found":"请在连接设置中重新选择 ADB 程序。",
            "device_selection_failed":"请在连接设置中重新选择本机模拟器。",
            "seed_previous_unverified":"可继续原任务或重新检测游戏状态。已手动收完时，请回主页归档旧记录。",
            "agent_start_failed":"若提示 basePath，请将整套程序放入单独的文件夹后重开。若提示文件不存在，请检查是否完整解压。",
            "worker_start_failed":"请检查安装目录的权限及程序文件是否完整。",
        }
        if uncertain:details.append("请先核对游戏进度，再决定是否重试。")
        elif code in advice:details.append(advice[code])
        else:details.append("本次任务未进入后台执行。")
        actions=[label]
    else:
        raise FeedbackError("error_feedback_no_task_failure")
    generation=_queue_id(pointer.get("queue_id"))
    # Different attempts can fail the same step within one second.
    key=":".join(("launch",generation,stamp,code)) if generation else None
    return dict(task=task,job_id=None,failed_at=stamp,details="\n".join(details),
                recent_actions=actions,launch_title=title,launch_key=key)


def _task_failure(root,value):
    root=Path(root).resolve(strict=True)
    context=value.get("launch_context")
    if context is not None:
        # An in-memory snapshot also covers an unwritable pointer folder.
        # A more precise agent result must be from this dispatch in this queue.
        fallback=_launch_failure(context)
        generation=_queue_id(context.get("queue_id"))
        if not generation or context.get("reason")!="task_dispatch_failed":
            return fallback
        try:
            pointer=_latest_task_pointer(root)
            since=_failure_datetime(context.get("started_at"))
            failed=_failure_datetime(pointer.get("failed_at"))
            if pointer.get("queue_id")!=generation or (since and (not failed or failed<since)):
                return fallback
            return _pointer_failure(root,{},pointer)
        except (FeedbackError,UpdateError,OSError,ValueError,TypeError):
            return fallback
    pointer={} if value.get("job_id") is not None else _latest_task_pointer(root)
    return _pointer_failure(root,value,pointer)


def _pointer_failure(root,value,pointer):
    if value.get("job_id") is None:
        if pointer.get("schema_version")==TASK_LAUNCH_FAILURE_SCHEMA:
            return _launch_failure(pointer)
        if pointer.get("schema_version")!=TASK_FAILURE_SCHEMA:
            raise FeedbackError("error_feedback_no_task_failure")
    job_id=_job_id(value.get('job_id') or pointer.get('job_id'))
    task=value.get('task') or pointer.get('task')
    result_path=contained(root,'runs/jobs/'+job_id+'/result.json')
    if result_path.is_file():
        result=read_json(result_path)
        if not _failed(result):raise FeedbackError('error_feedback_no_task_failure')
        actual_task=result.get('kind') or result.get('task')
        if isinstance(actual_task,str) and actual_task in TASK_NAMES:
            if task and task!=actual_task:raise FeedbackError('error_feedback_no_task_failure')
            task=actual_task
    else:
        fallback=pointer.get('fallback')
        if not isinstance(fallback,dict) or not any(_text(fallback.get(key),800)
                for key in ('reason','error_type','error')):
            raise FeedbackError('error_feedback_no_task_failure')
        result={key:fallback.get(key) for key in ('reason','error_type','error')}
    if not isinstance(task,str) or task not in TASK_NAMES:raise FeedbackError('error_feedback_no_task_failure')
    failed_at=_text(pointer.get('failed_at'),100)
    if not failed_at and result_path.is_file():
        failed_at=datetime.fromtimestamp(result_path.stat().st_mtime,timezone.utc).isoformat()
    events=_event_tail(contained(root,'runs/jobs/'+job_id+'/events.jsonl'))
    observed=result.get('last_observation')
    outcome=result.get('action_outcome')
    stage=(_diagnostic_id(result.get('stage') or result.get('phase'))
           or (_diagnostic_id(observed.get('page')) if isinstance(observed,dict) else '')
           or next((_diagnostic_id(event.get('phase') or event.get('stage'))
                    for event in reversed(events) if _diagnostic_id(event.get('phase') or event.get('stage'))),'')
           or (_diagnostic_id(outcome.get('observed_page')) if isinstance(outcome,dict) else ''))
    details=['任务：'+TASK_NAMES[task]+' ('+task+')','失败时间：'+(failed_at or '未记录'),
             '任务记录：'+job_id]
    actions=_recent_task_actions(result,events)
    if task=='seed_cycle':
        phase={'plant':'开种','wait':'等待育成完成','harvest':'收菜与因子'}.get(_diagnostic_id(result.get('seed_phase')))
        number,total=result.get('seed_round'),result.get('seed_total')
        if phase and type(number) is int and type(total) is int and 1<=number<=total<=99999:
            stage=f'第 {number}/{total} 轮 · {phase}'
            if not actions:actions.append(stage)
        elif stage=='seed_cycle':
            stage=next((a for a in reversed(actions) if a.startswith('第 ')),stage)
    if stage:details.append('最后阶段：'+stage)
    for key,label,limit in (('reason','原因',800),('error_type','异常类型',140),
                            ('error','异常信息',1200),('traceback','调用栈',2400)):
        text=_text(result.get(key),limit)
        if text:details.append(label+'：'+text)
    if isinstance(outcome,dict):
        boundary='; '.join(key+'='+text for key in
            ('action_id','execution_status','source_page','observed_page','decision')
            if (text:=_diagnostic_id(outcome.get(key))))
        if boundary:details.append('最近动作状态：'+boundary)
    info=result.get('failure_frame')
    sha=info.get('sha256') if isinstance(info,dict) and info.get('job_id')==job_id else None
    return {'task':task,'job_id':job_id,'failed_at':failed_at,
            'frame_sha256':sha if isinstance(sha,str) and re.fullmatch('[a-f0-9]{64}',sha) else None,
            'details':'\n'.join(details),'recent_actions':actions}


def _daily_draft(failure,version):
    # Opening the same stop twice must not create two tickets. The queue ID is
    # local input only; the outgoing payload contains no queue or device IDs.
    key=failure["job_id"] or failure.get("launch_key") or failure["details"]
    report_id=str(uuid.uuid5(uuid.NAMESPACE_URL,"maauma:daily:"+key))
    task=failure["task"]
    payload={"submission_id":report_id,
        "app_version":_text(version,100) or "unknown",
        "area":"日活停机报告","title":_excerpt(failure.get("launch_title") or "任务失败："+TASK_NAMES[task],160),
        "steps":"\n".join(_text(action,300) for action in failure["recent_actions"]),
        "expected":"当前任务正常执行并返回完成结果。",
        "actual":_excerpt(failure["details"],4000),"contact":""}
    return {"schema_version":SCHEMA,"report_id":report_id,
            "created_at":datetime.now(timezone.utc).isoformat(),"payload":payload,
            "task_failure":{k:failure.get(k) for k in ("task","job_id","failed_at","frame_sha256")}}


def _unsaved_draft(context):
    # Reconstruct the fixed text only. Never trust client-supplied report text,
    # paths, receipts, screenshots or a reference to a different job.
    if not isinstance(context,dict) or not _queue_id(context.get("queue_id")):
        raise FeedbackError("error_feedback_invalid")
    return _daily_draft(_launch_failure(context),context.get("app_version"))


def prepare_task_failure(root,value):
    if not isinstance(value,dict):raise FeedbackError("error_feedback_invalid")
    if value.get("report_id") is not None:
        report=_load(root,_report_id(value["report_id"]))
    else:
        failure=_task_failure(root,value)
        draft=_daily_draft(failure,value.get("app_version"))
        try:
            report=_save_stop(root,draft)
        except OSError:
            # A read-only install can still preview and submit the panel's
            # in-memory launch snapshot through the existing report client.
            context=value.get("launch_context")
            if not isinstance(context,dict):raise
            report=_unsaved_draft({**context,"app_version":value.get("app_version")})
            return dict(_stop_preview(root,report),unsaved_launch=True)
    if not isinstance(report.get("task_failure"),dict):raise FeedbackError("error_feedback_invalid")
    return _stop_preview(root,report)


def _save_stop(root,report):
    path=_path(root,report['report_id'])
    if not path.exists():write_json(path,report)
    return _load(root,report['report_id'])


def _stop_preview(root,report):
    image=None
    if report.get('task_failure',{}).get('job_id') or 'uaf_failure' in report:
        from desktop.stop_evidence import image_for
        image=image_for(root,report)
    preview=_preview(report)
    result={'ok':True,'report_id':report['report_id'],'preview_text':preview,'notice':NOTICE,
            'preview_sha256':hashlib.sha256(preview.encode('utf8')).hexdigest(),
            'include_screenshot_default':False,'image':image,'network_requests':0}
    if 'task_failure' in report:
        if report['task_failure'].get('job_id') is None:result['launch_failure']=True
        result.update({key:report['task_failure'].get(key) for key in ('task','job_id','failed_at')})
    previous=report.get('acknowledgement')
    if isinstance(previous,dict) and FEEDBACK_ID.fullmatch(str(previous.get('feedback_id',''))):
        result['acknowledgement']=previous
    return result


def _uaf_reason(value):
    # Only the owner's one-line stop reason is part of the report. Trace rows,
    # stack frames, free-form diagnostics and file locations are never joined.
    if not isinstance(value,str) or not value.strip():
        return '未记录'
    reason = value.strip().splitlines()[0].encode('utf8','replace').decode('utf8')
    if re.search(r'Traceback \(most recent call last\)|^File ["\x27]',reason):
        return '未记录'
    reason = _text(_URL.sub('[URL]',reason),600)
    reason = re.sub(r'\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b|'
                    r'[0-9]{1,5}-[0-9]{8}-[0-9]{6}-[0-9]{3}|\b[0-9a-fA-F]{24,}\b|'
                    r'127\.0\.0\.1:\d+|(?<![\w.])uaf\.[a-z0-9_]+\.[a-z0-9_]+\b|'
                    r'(?<![0-9])[0-9]{5,}(?![0-9])','[已隐藏]',reason)
    return reason or '未记录'


def prepare_uaf_failure(root,value):
    from desktop.stop_evidence import uaf_failure
    try:
        info,reason,actions=uaf_failure(Path(root).resolve(strict=True),value.get('run_id'),value.get('round'),value.get('paused_at'))
    except (OSError,TypeError,ValueError,UpdateError,KeyError,RecursionError):
        raise FeedbackError('error_feedback_stop_changed') from None
    # Two rounds may have identical short traces (even the same pause second).
    # Honor a prior submission only when its own round also matches.
    key='maauma:uaf:'+info['run']+':'+info['trace_sha256']
    old_id=str(uuid.uuid5(uuid.NAMESPACE_URL,key))
    if _path(root,old_id).is_file():
        previous=_load(root,old_id)
        saved=previous.get('uaf_failure')
        ack=previous.get('acknowledgement')
        if (isinstance(saved,dict) and all(saved.get(k)==info[k] for k in ('run','round','at','trace_sha256'))
                and isinstance(ack,dict) and FEEDBACK_ID.fullmatch(str(ack.get('feedback_id','')))):
            return _stop_preview(root,previous)
    report_id=str(uuid.uuid5(uuid.NAMESPACE_URL,key+':'+str(info['round'])))
    details=[f"第 {info['round']} 局 · {info['at']}"]
    if info.get('strategy'):
        details.append('策略：'+info['strategy'])
    if info.get('turn'):
        details.append(f"第 {info['turn']}/78 回合")
    elif info.get('last_turn'):
        details.append(f"最近记录：第 {info['last_turn']}/78 回合")
    if reason == '已按要求暂停':
        # A pause marker says nothing about who requested it or why.
        details.append('停止类型：收到暂停请求，未判定为程序故障')
    elif info.get('stage'):
        details.append('失败阶段：'+info['stage'])
    details.append('停止原因：'+_uaf_reason(reason))
    sdiag = info.get('selection_diag')
    if isinstance(sdiag, dict):
        from desktop.stop_evidence import _clean_selection_diag
        clean = _clean_selection_diag(sdiag) or {}
        parts = []
        for label, key in (('失败码', 'code'), ('阶段', 'stage'), ('批次', 'batch'),
                           ('底层码', 'detail_code'),
                           ('目标技能', 'skill_name'), ('行核对', 'error_detail'), ('撤销状态', 'undo_status')):
            val = clean.get(key)
            if isinstance(val, str) and val:
                parts.append(f'{label}={val}')
        if type(clean.get('expected_pt')) is int:
            parts.append(f"预期Pt={clean['expected_pt']}")
        if type(clean.get('observed_pt')) is int:
            parts.append(f"实读Pt={clean['observed_pt']}")
        if type(clean.get('retry_count')) is int:
            parts.append(f"已重试={clean['retry_count']}")
        if type(clean.get('excluded_count')) is int and clean['excluded_count'] > 0:
            parts.append(f"已排除={clean['excluded_count']}")
        if parts:
            details.append('学技诊断：' + ' · '.join(parts))
    version=value.get('app_version')
    if not isinstance(version,str) or not re.fullmatch(r'v?\d{1,4}(?:\.\d{1,5}){1,3}',version):
        version='unknown'
    payload=_payload({'app_version':version,'exception_type':'UAF 育成暂停',
        'report_context':'training','recent_actions':actions,
        'message':'\n'.join(details)},report_id,message_limit=3500)
    payload['area']='Pacer 停机报告'
    report=_save_stop(root,{'schema_version':SCHEMA,'report_id':report_id,
        'created_at':datetime.now(timezone.utc).isoformat(),'payload':payload,'uaf_failure':info})
    return _stop_preview(root,report)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise FeedbackError('error_feedback_unavailable')


def submit(root,report_id,*,endpoint=DEFAULT_ENDPOINT,timeout=20,include_screenshot=False,
           screenshot_sha256=None,preview_sha256=None,unsaved_launch=None):
    report_id=_report_id(report_id)
    if unsaved_launch is not None:
        report=_unsaved_draft(unsaved_launch)
        if not preview_sha256 or report["report_id"]!=report_id or include_screenshot or screenshot_sha256 is not None:
            raise FeedbackError("error_feedback_stop_changed")
    else:
        report=_load(root,report_id)
    if type(include_screenshot) is not bool or (not include_screenshot and screenshot_sha256 is not None):
        raise FeedbackError('error_feedback_invalid')
    if preview_sha256 is not None and preview_sha256!=hashlib.sha256(_preview(report).encode('utf8')).hexdigest():
        raise FeedbackError('error_feedback_stop_changed')
    previous=report.get('acknowledgement')
    if (isinstance(previous,dict) and FEEDBACK_ID.fullmatch(str(previous.get('feedback_id','')))
            and previous.get('status') in {'open','triaged','fixed','closed'}):
        return {'ok':True,'feedback_id':previous['feedback_id'],'status':previous.get('status','open'),'idempotent':True,
                'submission_confirmed':True,'screenshot_count':int(previous.get('screenshot_count')==1)}
    payload=dict(report['payload'])
    if include_screenshot:
        from desktop.stop_evidence import image_for
        image=image_for(root,report)
        if not image or not preview_sha256 or image['sha256']!=screenshot_sha256:
            raise FeedbackError('error_feedback_stop_changed')
        payload['attachment']={'name':'runtime-stop.jpg','media_type':'image/jpeg','data_base64':image['data_base64']}
    data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode('utf8')
    targets=((DEFAULT_ENDPOINT,True),(LEGACY_ENDPOINT,False)) if endpoint==DEFAULT_ENDPOINT else ((endpoint,False),)
    answer=None
    for index,(target,direct) in enumerate(targets):
        last=index+1==len(targets)
        request=Request(target,data=data,headers={'Content-Type':'application/json','Accept':'application/json',
                        'User-Agent':'MaaUma-ErrorFeedback/1'},method='POST')
        handlers=(NoRedirect(),ProxyHandler({})) if direct else (NoRedirect(),)
        try:
            with build_opener(*handlers).open(request,timeout=timeout) as response:
                raw=response.read(16*1024+1)
                if len(raw)>16*1024:raise FeedbackError('error_feedback_unavailable')
                answer=json.loads(raw.decode('utf-8-sig'))
        except HTTPError as error:
            if error.code==429:raise FeedbackError('error_feedback_rate_limited') from None
            if error.code==408 or 500<=error.code<=599:
                if not last:continue
                raise FeedbackError('error_feedback_unavailable') from None
            if 400<=error.code<500:raise FeedbackError('error_feedback_rejected') from None
            if not last:continue
            raise FeedbackError('error_feedback_unavailable') from None
        except (OSError,ValueError,FeedbackError):
            if not last:continue
            raise FeedbackError('error_feedback_unavailable') from None
        if (isinstance(answer,dict) and answer.get('ok') is True
                and FEEDBACK_ID.fullmatch(str(answer.get('feedback_id','')))
                and answer.get('status') in {'open','triaged','fixed','closed'}):
            break
        if last:
            raise FeedbackError('error_feedback_unavailable')
    ack={key:answer[key] for key in ('feedback_id','status')}
    ack.update(submission_confirmed=True,screenshot_count=int(include_screenshot))
    report['acknowledgement']=ack
    if unsaved_launch is None:
        try:write_json(_path(root,report_id),report)
        except OSError:pass  # Keep the verified receipt visible even if the local disk is full.
    return {'ok':True,**ack,'idempotent':answer.get('idempotent') is True}


def dispatch(root,value):
    if not isinstance(value,dict):raise FeedbackError('error_feedback_invalid')
    if value.get('action')=='prepare':return prepare(root,value)
    if value.get('action')=='prepare_task_failure':return prepare_task_failure(root,value)
    if value.get('action')=='prepare_uaf_failure':return prepare_uaf_failure(root,value)
    if value.get('action')=='submit':
        if set(value)-{'action','report_id','include_screenshot','screenshot_sha256','preview_sha256','unsaved_launch'}:
            raise FeedbackError('error_feedback_invalid')
        return submit(root,value.get('report_id'),include_screenshot=value.get('include_screenshot',False),
                      screenshot_sha256=value.get('screenshot_sha256'),preview_sha256=value.get('preview_sha256'),
                      unsaved_launch=value.get('unsaved_launch'))
    raise FeedbackError('error_feedback_invalid')
