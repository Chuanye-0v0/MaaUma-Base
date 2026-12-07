"""Read-only local adapter to the source-built reference Node simulation."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'engine'

def _node_executable() -> str | None:
    configured=os.environ.get('MAAUMA_SIMULATION_NODE')
    if configured and Path(configured).is_file():
        return configured
    return shutil.which('node')

def dispatch(request:dict) -> dict:
    """simulation.courses / simulation.skills / simulation.run -> explicit model JSON."""
    if not isinstance(request,dict):
        return {'ok':False,'error':'invalid_simulation_request','message':'模拟请求需要JSON对象。'}
    payload=dict(request)
    action=payload.get('action')or payload.get('operation')or payload.get('method')
    if action not in {'simulation.courses','simulation.skills','simulation.run','simulation.batch','simulation.checkup','courses','skills','run'}:
        return {'ok':False,'error':'unknown_simulation_action'}
    if action=='simulation.batch':
        return _dispatch_batch(payload)
    if action=='simulation.checkup':
        return _dispatch_checkup(payload)
    requested=str(payload.get('ruleset')or payload.get('server')or'cn').lower()
    ruleset='global'if requested in {'global','en','english','global-reference'}else'jp'
    if requested not in {'jp','ja','japan','global','en','english','global-reference'}:
        payload.setdefault('server',requested)
    else:
        payload.setdefault('server',ruleset)
    payload['action']=action
    executable=_node_executable()
    if not executable:
        return {'ok':False,'error':'simulation_runtime_unavailable',
            'message':'本机未找到Node运行时；资料查询和种马规划仍可使用。',
            'supported_runtime':'Node.js 20+; validated with24.15.0'}
    compiled=ENGINE/'dist'/f'simulation-{ruleset}.cjs'
    if not compiled.is_file():
        return {'ok':False,'error':'simulation_build_unavailable','message':'参考引擎尚未构建。',
            'build_entry':str(ENGINE/'build.mjs')}
    try:
        child=subprocess.run([executable,str(compiled)],input=json.dumps(payload,ensure_ascii=False),
            text=True,encoding='utf-8',capture_output=True,cwd=ENGINE,timeout=45,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result=json.loads(child.stdout)
        if not isinstance(result,dict):raise ValueError('non-object response')
        if result.get('ok')is True and isinstance(result.get('result'),dict):
            return {'ok':True,**result['result'],'metadata':result.get('metadata',{}),'action':result.get('action',action)}
        return result
    except subprocess.TimeoutExpired:
        return {'ok':False,'error':'simulation_timeout','message':'本地参考模拟超时；请减少样本或技能数量后重试，其他资料功能不受影响。'}
    except (OSError,ValueError,json.JSONDecodeError) as error:
        return {'ok':False,'error':'simulation_runtime_error','message':str(error)}

def _dispatch_batch(payload:dict) -> dict:
    from . import knowledge, sp as sp_mod
    raw_candidates=payload.get('candidate_skills')
    if not isinstance(raw_candidates,list) or not raw_candidates:
        return {'ok':False,'error':'candidate_skills_required','message':'请至少提供 1 个候选技能进行批量模拟。'}
    warnings=[]
    if len(raw_candidates)>12:
        warnings.append(f'候选技能超过 12 个（共 {len(raw_candidates)} 个），已截取前 12 个以控制本地计算耗时。')
        raw_candidates=raw_candidates[:12]

    server=knowledge.server_id(payload.get('server') or 'cn')
    cutting_edge=payload.get('cutting_edge') is True
    base_skills=list(payload.get('skills') or [])
    base_request={k:v for k,v in payload.items() if k not in {'action','candidate_skills','cutting_edge'}}
    base_request['action']='simulation.run'

    # Normalize candidate specs and remove duplicates while preserving order.
    candidates=[];seen_ids=set()
    for entry in raw_candidates:
        if isinstance(entry,dict):
            sid=str(entry.get('skill_id') or entry.get('db_id') or entry.get('id') or '').strip()
            name=entry.get('name')
            hint_level=entry.get('hint_level',0)
            learned=entry.get('learned') is True
        else:
            sid=str(entry or '').strip()
            name=None
            hint_level=0
            learned=False
        if not sid or sid in seen_ids:
            continue
        seen_ids.add(sid)
        candidates.append(dict(skill_id=sid,name=name,hint_level=hint_level,learned=learned))

    if not candidates:
        return {'ok':False,'error':'candidate_skills_required','message':'未找到有效的候选技能编号。'}

    # Obtain deterministic per-skill SP costs independently (ignoring learned baseline overlap except explicit learned).
    sp_lookup={}
    for cand in candidates:
        quote=sp_mod.dispatch({'action':'sp.quote','server':server,'cutting_edge':cutting_edge,
            'skills':[{'skill_id':cand['skill_id'],'hint_level':cand['hint_level'],'learned':cand['learned']}]})
        item=(quote.get('items') or [{}])[0]
        cost=item.get('cost') or {}
        sp_lookup[cand['skill_id']]={
            'name':cand['name'] or item.get('name') or cand['skill_id'],
            'low':cost.get('low'),
            'high':cost.get('high'),
            'sp_status':item.get('status'),
        }

    results=[];succeeded=0;failed=0
    for cand in candidates:
        sid=cand['skill_id']
        sp_info=sp_lookup.get(sid,{})
        single_req={**base_request,'compare_skill_id':sid,'skills':base_skills}
        res=dispatch(single_req)
        if res.get('ok') is True:
            succeeded+=1
            delta=res.get('skill_delta') or {}
            bashin=delta.get('bashin') or {}
            mean=bashin.get('mean')
            low=sp_info.get('low');high=sp_info.get('high')
            per_100=None
            if isinstance(mean,(int,float)) and isinstance(low,int) and isinstance(high,int) and low>0 and high>0:
                sp_mid=(low+high)/2.0
                per_100=round((float(mean)/sp_mid)*100.0,4)
            results.append({
                'skill_id':sid,
                'name':sp_info.get('name') or sid,
                'status':'ok',
                'bashin_mean':mean,
                'bashin_median':bashin.get('median'),
                'bashin_min':bashin.get('min'),
                'bashin_max':bashin.get('max'),
                'activated_samples':delta.get('activated_samples'),
                'sp_cost_low':low,
                'sp_cost_high':high,
                'bashin_per_100_sp':per_100,
                'sp_status':sp_info.get('sp_status'),
            })
        else:
            failed+=1
            results.append({
                'skill_id':sid,
                'name':sp_info.get('name') or sid,
                'status':'error',
                'error':res.get('message') or res.get('error') or '模拟未完成',
                'bashin_mean':None,
                'bashin_median':None,
                'bashin_min':None,
                'bashin_max':None,
                'activated_samples':None,
                'sp_cost_low':sp_info.get('low'),
                'sp_cost_high':sp_info.get('high'),
                'bashin_per_100_sp':None,
            })

    results.sort(key=lambda r:(0 if r['status']=='ok' else 1,-(float(r['bashin_mean']) if isinstance(r['bashin_mean'],(int,float)) else -9999.0)))
    return {
        'ok':True,
        'action':'simulation.batch',
        'results':results,
        'succeeded_count':succeeded,
        'failed_count':failed,
        'warnings':warnings,
        'inputs':{
            'course_id':payload.get('course_id'),
            'strategy':payload.get('strategy'),
            'ruleset':payload.get('ruleset') or 'jp',
            'samples':payload.get('samples'),
            'seed':payload.get('seed'),
            'stats':payload.get('stats'),
        },
        'assumptions':[
            '每项均为在相同面板、赛道与基础技能下的「单技能边际收益」，不可直接相加当作组合总收益。',
            '每 100 SP 收益仅在 SP 价格已知且 > 0 时计算，未知时显示 —。',
        ],
    }


def _stamina_verdict(baseline:dict|None) -> dict:
    if not isinstance(baseline,dict):
        return {'status':'unknown','label':'耐力状态未知','reason':'缺少有效模拟样本。'}
    hp_pos=baseline.get('hp_positive_finish_rate')
    full_spurt=baseline.get('full_spurt_rate')
    if not isinstance(hp_pos,(int,float))or not isinstance(full_spurt,(int,float)):
        return {'status':'unknown','label':'耐力状态未知','reason':'缺少有效模拟样本。'}
    if hp_pos>=0.95 and full_spurt>=0.90:
        return {'status':'sufficient','label':'耐力充裕','reason':'终点HP为正率 ≥ 95% 且全力冲刺率 ≥ 90%（经验参考阈值）。'}
    if hp_pos>=0.70:
        return {'status':'borderline','label':'耐力临界','reason':'终点HP为正率 ≥ 70%，但未达充裕线，建议适当补耐或增加回复技能（经验参考阈值）。'}
    return {'status':'insufficient','label':'明显缺耐','reason':'终点HP为正率 < 70%，高概率失速，建议显著补耐或配置金回/白回（经验参考阈值）。'}

def _dispatch_checkup(payload:dict) -> dict:
    from . import knowledge, sp as sp_mod
    raw_skills=payload.get('skills')
    warnings=[]
    if raw_skills is None:
        raw_skills=[]
    elif not isinstance(raw_skills,list):
        return {'ok':False,'error':'skills_must_be_list','message':'技能清单需为列表。'}
    if len(raw_skills)>30:
        warnings.append(f'技能清单超过 30 个（共 {len(raw_skills)} 个），已截取前 30 个进行合跑体检。')
        raw_skills=raw_skills[:30]

    normalized_skills=[];seen_ids=set()
    for entry in raw_skills:
        if isinstance(entry,dict):
            sid=str(entry.get('skill_id')or entry.get('db_id')or entry.get('id')or '').strip()
            name=entry.get('name')
            hint_level=entry.get('hint_level',0)
            learned=entry.get('learned')is True
        else:
            sid=str(entry or '').strip()
            name=None
            hint_level=0
            learned=False
        if not sid or sid in seen_ids:
            continue
        seen_ids.add(sid)
        normalized_skills.append(dict(skill_id=sid,name=name,hint_level=hint_level,learned=learned))

    server=knowledge.server_id(payload.get('server')or 'cn')
    base_request={k:v for k,v in payload.items()if k not in {'action','cutting_edge','skills','compare_skill_id'}}
    base_request['action']='simulation.run'
    skill_ids=[s['skill_id']for s in normalized_skills]

    with_res=dispatch({**base_request,'skills':skill_ids})
    if with_res.get('ok')is not True:
        return with_res
    if with_res.get('status')=='needs_course':
        return with_res

    if skill_ids:
        empty_res=dispatch({**base_request,'skills':[]})
        if empty_res.get('ok')is not True:
            return empty_res
    else:
        empty_res=with_res

    with_base=with_res.get('baseline')or{}
    empty_base=empty_res.get('baseline')or{}
    unavailable=list(with_res.get('unavailable_skills')or[])
    applied_skills=list((with_res.get('inputs')or{}).get('skills')or[])

    t_with=(with_base.get('finish_time_seconds')or{}).get('mean')
    t_empty=(empty_base.get('finish_time_seconds')or{}).get('mean')
    time_saved=round(float(t_empty)-float(t_with),4)if isinstance(t_with,(int,float))and isinstance(t_empty,(int,float))else None
    hp_with=(with_base.get('remaining_hp')or{}).get('mean')
    hp_empty=(empty_base.get('remaining_hp')or{}).get('mean')
    delta_hp=round(float(hp_with)-float(hp_empty),2)if isinstance(hp_with,(int,float))and isinstance(hp_empty,(int,float))else None
    spurt_with=with_base.get('full_spurt_rate');spurt_empty=empty_base.get('full_spurt_rate')
    delta_spurt_pp=round((float(spurt_with)-float(spurt_empty))*100.0,2)if isinstance(spurt_with,(int,float))and isinstance(spurt_empty,(int,float))else None
    hp_pos_with=with_base.get('hp_positive_finish_rate');hp_pos_empty=empty_base.get('hp_positive_finish_rate')
    delta_hp_pos_pp=round((float(hp_pos_with)-float(hp_pos_empty))*100.0,2)if isinstance(hp_pos_with,(int,float))and isinstance(hp_pos_empty,(int,float))else None

    sp_summary=None
    if normalized_skills:
        quote=sp_mod.dispatch({'action':'sp.quote','server':server,'cutting_edge':payload.get('cutting_edge')is True,
            'skills':[{'skill_id':s['skill_id'],'hint_level':s['hint_level'],'learned':s['learned']}for s in normalized_skills]})
        sp_summary={'total':quote.get('total'),'skill_count':len(normalized_skills)}

    if unavailable:
        warnings.append(f'以下技能未在当前参考模拟引擎快照中找到，本次合跑体检结果不完整：{", ".join(unavailable)}。')

    return {
        'ok':True,
        'action':'simulation.checkup',
        'course':with_res.get('course'),
        'inputs':with_res.get('inputs'),
        'requested_skill_count':len(skill_ids),
        'applied_skills':applied_skills,
        'unavailable_skills':unavailable,
        'incomplete_skill_coverage':bool(unavailable),
        'with_skills':with_base,
        'without_skills':empty_base,
        'comparison':{
            'finish_time_saved_seconds':time_saved,
            'delta_remaining_hp_mean':delta_hp,
            'delta_full_spurt_pp':delta_spurt_pp,
            'delta_hp_positive_pp':delta_hp_pos_pp,
        },
        'stamina_verdict':_stamina_verdict(with_base),
        'sp_summary':sp_summary,
        'warnings':warnings,
        'assumptions':[
            '耐力判定（充裕：终点HP为正率 ≥95% 且全力冲刺率 ≥90%；临界：≥70%；缺耐：<70%）为经验参考阈值，非游戏官方判定。',
            '仅报告精确完赛时间差（秒）、剩余HP与比例百分点差（pp），不近似换算马身，也不代表完整马群胜率。',
            '裸属性白板与整套技能为两次独立参考运行，仅作均值与样本比例对比。',
        ],
        'metadata':with_res.get('metadata',{}),
    }

def courses(query:str='',server:str='cn',**kwargs) -> dict:
    return dispatch({'action':'simulation.courses','query':query,'server':server,**kwargs})

def skills(query:str='',server:str='cn',**kwargs) -> dict:
    return dispatch({'action':'simulation.skills','query':query,'server':server,**kwargs})

def run(request:dict|None=None,**kwargs) -> dict:
    return dispatch({'action':'simulation.run',**(request or{}),**kwargs})

def checkup(request:dict|None=None,**kwargs) -> dict:
    return dispatch({'action':'simulation.checkup',**(request or{}),**kwargs})
