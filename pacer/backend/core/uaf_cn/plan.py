"""Translate a saved public career into one portable, frozen UAF run.

The UI passes only IDs and ordinary settings. The runner resolves them again
against its own data before touching a device. No commands come from a plan.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from .assets import REFERENCE, is_versioned_strategy, resolve_strategy_spec
from .device import Hold

CATALOG = Path(__file__).resolve().parents[1]/'auto_trainer/assets/cn_larc_custom_races_v1.json'
MODES = ('regular','parent')
DEFAULTS = {
    'regular': ([1650,1450,1250,1050,1200],[1550,1350,1150,950,1100],[1.05,1.55,1.2,.75,1.0]),
    'parent': ([1100]*5,[600]*5,[1.]*5),
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def number(value,lo,hi,label):
    if type(value) is not int or not lo<=value<=hi:
        raise Hold(f'{label}应为 {lo} 到 {hi} 的整数')
    return value


def race_map():
    result={}
    data = read(CATALOG)
    for row in [*data['races'], *data.get('uaf_preop_races', ())]:
        turn=(row['year_index']-1)*24+2*(row['month']-1)+int(row['half']=='second')
        if 12<=turn<72:
            result[row['race_id']]=(turn,row)
    return result


def calendar(records,requested):
    fixed={r['turn'] for r in records if r['type'] in ('debut','race','final')}
    fixed.update((11,73,75,77))
    branches={r['turn'] for r in records if r['type']=='branch'}
    catalog=race_map()
    if not isinstance(requested,list) or not all(isinstance(r,str) for r in requested):
        raise Hold('请核对方案中的比赛')
    schedule={}
    for rid in requested:
        if rid not in catalog:
            raise Hold('赛程含有当前赛历中不存在的比赛')
        t,row=catalog[rid]
        if t in fixed:
            raise Hold('自选赛与个人目标赛冲突，请重新选择')
        if str(t) in schedule:
            raise Hold('同一日期只能选一场比赛')
        schedule[str(t)]=rid
    if not all(type(t)is int and 0<=t<78 for t in fixed|branches):
        raise Hold('目标赛日期不完整，请检查资料')
    return sorted(fixed),sorted(branches),schedule


def normalize_race_styles(value, *, goals=None, schedule=None):
    """Validate editable UAF keys, then narrow them to the frozen career at startup."""
    from ..auto_trainer.larc_custom_race_catalog import normalize_running_style, SCENARIO_RACE_KEYS
    if value is None or value=={}:
        return {}
    if not isinstance(value,dict):
        raise ValueError('单场跑法应按比赛设置')
    if goals is None and schedule is None:
        # The editor can still change outfits and presets. Retain legacy L'Arc
        # keys in shared documents, but never admit them into a UAF run.
        allowed=set(race_map()).union(SCENARIO_RACE_KEYS)
        turns=range(12,72)
    else:
        allowed=set(schedule.values())
        turns={g['turn'] for g in goals if g['type']=='race' and 12<=g['turn']<72}
        turns.difference_update(g['turn'] for g in goals if g['type']=='branch')
    allowed.update(f'goal.{t}' for t in turns)
    result={}
    for key,raw in value.items():
        if key not in allowed:
            raise ValueError('单场跑法与当前马娘的目标赛或自选赛程不匹配')
        style=normalize_running_style(raw)
        if style is not None:
            result[key]=style
    return result


def resolve_race_style(plan,turn,*,goal=False,race_id=None):
    """Only a verified fixed goal or exact planned ID overrides the global style."""
    from ..auto_trainer.larc_custom_race_catalog import SUPPORTED_RUNNING_STYLES
    if type(turn) is not int or not 0<=turn<78:
        return None
    default=plan.get('running_style')
    styles=plan.get('race_running_styles')
    if isinstance(styles,dict) and 12<=turn<72:
        key=None
        if (goal is True and race_id is None and turn in plan.get('goals',())
                and turn not in plan.get('branch_days',())
                and type(plan.get('uma_id')) is int and plan.get('race_style_uma_id')==plan['uma_id']):
            key=f'goal.{turn}'
        elif (goal is False and isinstance(race_id,str) and turn not in plan.get('goals',())
              and plan.get('schedule',{}).get(str(turn))==race_id):
            key=race_id
        if key is not None and styles.get(key) in SUPPORTED_RUNNING_STYLES:
            return styles[key]  # Explicit keep cancels a global choice.
    return default if default in SUPPORTED_RUNNING_STYLES else None


def profile_for(mode,request,*,strategy_id=None):
    base_target=list(DEFAULTS[mode][0])
    data=request.get('target')
    if data is not None:
        if not isinstance(data,list) or len(data)!=5:
            raise Hold('五维目标不完整')
        target=[number(v,0,3000,'目标值') for v in data]
    else:
        target=base_target
    if mode=='regular':
        sta=target[1]
        if sta<=880:
            weights=[1.15,0.30,1.35,0.95 if target[3]>=1250 else 0.85,1.05]
            floor=[max(0,t-b) for t,b in zip(target,(80,70,130,140,80))]
        elif sta<=1280:
            weights=[1.10,1.15,1.25,0.85,1.00]
            floor=[max(0,t-b) for t,b in zip(target,(100,100,120,120,100))]
        else:
            weights=[1.05,1.55,1.20,0.75,1.00]
            floor=[max(0,t-b) for t,b in zip(target,(100,100,100,100,100))]
    else:
        weights=[1.0]*5
        floor=[min(v,600) for v in target]
    raw_floor=request.get('floor')
    if raw_floor is not None:
        if not isinstance(raw_floor,list) or len(raw_floor)!=5:
            raise Hold('五维底线不完整')
        parsed_floor=[number(v,0,3000,'底线值') for v in raw_floor]
        if any(f>t for f,t in zip(parsed_floor,target)):
            raise Hold('五维底线不能高于目标值')
        floor=parsed_floor
    raw_weights=request.get('weights')
    if raw_weights is not None:
        if not isinstance(raw_weights,list) or len(raw_weights)!=5:
            raise Hold('五维权重不完整')
        weights=[]
        for w in raw_weights:
            if type(w) not in (int,float) or not math.isfinite(float(w)) or not 0.0<float(w)<=20.0:
                raise Hold('五维权重应为正数')
            weights.append(float(w))
    result=dict(target=target,floor=floor,weights=weights)
    if mode=='regular':
        raw_pt_w=request.get('pt_weight')
        if raw_pt_w is None:
            pt_weight=0.0
        else:
            if type(raw_pt_w) is bool or type(raw_pt_w) not in (int,float) or not math.isfinite(float(raw_pt_w)) or not 0.0<=float(raw_pt_w)<=4.0:
                raise Hold('Pt 优先度须在 0.0 到 4.0 之间')
            pt_weight=round(float(raw_pt_w),4)
        raw_pt_t=request.get('pt_target')
        if raw_pt_t in (None,'',0):
            pt_target=None
        else:
            if type(raw_pt_t) is bool or type(raw_pt_t) is not int or not 1000<=raw_pt_t<=6000:
                raise Hold('目标 Pt 须为 1000 到 6000 的整数')
            pt_target=raw_pt_t
        raw_extra=request.get('extra_races')
        if raw_extra is None:
            extra_races=False
        else:
            if type(raw_extra) is not bool:
                raise Hold('烂回合自主加赛刷 Pt 开关无效')
            extra_races=raw_extra
        result.update(pt_weight=pt_weight,pt_target=pt_target,extra_races=extra_races)
    if 'uaf_advanced' in request:
        from .advanced_settings import PUBLIC, PARENT, normalize
        sid = strategy_id or request.get('strategy_id')
        if sid in PUBLIC and ((mode=='parent') == (sid == PARENT)):
            try:
                preferences = normalize(request['uaf_advanced'])
            except ValueError as exc:
                raise Hold(str(exc)) from exc
            if preferences:
                result['uaf_advanced'] = preferences
    return result


def outfit_evolution(policy, card_id):
    """Translate this outfit's IDs to D1 names without changing a saved plan."""
    if 'by_card' not in policy:
        return policy
    from ..skill_planner.skill_evolution import freeze_evolution
    try:
        return freeze_evolution(policy, str(card_id))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise Hold('请核对当前衣装的技能进化设置和技能资料') from exc


def _event_skill_preferences(request, terminal):
    """Freeze event hints for this run without changing any purchase permission."""
    prefs=request.get('event_skill_preferences',{})
    fields=('mode','target_skills','ignored_skills','prioritize_target_routes','target_skill_break_chain_from')
    if not isinstance(prefs,dict) or set(prefs).difference(fields):
        raise Hold('请核对 UAF 事件技能偏好')
    mode=prefs.get('mode','auto')
    if mode not in ('auto','list','custom'):
        raise Hold('请核对 UAF 事件技能提示来源')
    prefs=dict(prefs,mode=mode)
    if ('prioritize_target_routes' in prefs and type(prefs['prioritize_target_routes']) is not bool
            or any(not isinstance(prefs.get(key,[]),list) for key in ('target_skills','ignored_skills'))):
        raise Hold('请核对 UAF 事件技能偏好')
    if mode=='auto':
        # Only the active end-of-career list participates, never the dated
        # mid-career list or a stale hint list from a different mode.
        from ..shared_skill_list import selected_skills
        selected=selected_skills(terminal)
        prefs.update(target_skills=selected['skill_ids'],ignored_skills=selected['avoid'])
    if not prefs.get('target_skills') and not prefs.get('ignored_skills'):
        return None
    from ..auto_trainer.larc_event_library import normalize_skill_preferences
    from .event_routes import skill_library
    try:
        library=skill_library()
    except FileNotFoundError:
        if mode=='auto':
            return None
        raise Hold('缺少 UAF 事件技能资料，请检查安装包') from None
    try:
        normalized=normalize_skill_preferences(prefs,library,from_list=mode!='custom')
    except (ValueError,TypeError) as exc:
        raise Hold(f'请核对 UAF 事件技能偏好：{exc}') from exc
    if normalized['target_skills'] or normalized['ignored_skills']:
        return {key:normalized[key] for key in fields}
    return None


def compile_request(request,reference=REFERENCE):
    if not isinstance(request,dict) or request.get('schema')!='maauma.uaf.request.v1':
        raise Hold('请从育成配置打开 UAF')
    mode=request.get('mode')
    if mode not in MODES:
        raise Hold('请选择常规育成或历战种马')
    try:
        strategy=resolve_strategy_spec(mode,request.get('strategy_id'))
    except ValueError:
        raise Hold('策略与方案用途不匹配，请重新确认本局')
    cid=str(request.get('character_id',''))
    roster={str(v['card_id']):v for v in read(reference/'roster.json')['entries']}
    if cid not in roster or not cid.isdecimal():
        raise Hold('请选择本次育成的马娘和衣装')
    row=roster[cid]
    goals=next((d['goals'] for d in read(reference/'goals.json')['entries'] if str(d['card_id'])==cid),None)
    if not goals:
        raise Hold('缺少该衣装的目标赛程')
    fixed,branch,schedule=calendar(goals,request.get('races',[]))
    fan_race=request.get('fan_race')
    if fan_race is not None:
        days=[int(t) for t,rid in schedule.items() if rid==fan_race]
        if len(days)!=1 or not any(g['type']=='condition' and g.get('condition_type')==3
                                  and g['turn']>=days[0] for g in goals):
            raise Hold('粉丝目标补赛没有对应的计划日期')
    finish=request.get('finish','skip')
    if finish not in ('skip','manual','list'):
        raise Hold('请选择育成结束时的处理方式')
    learn=None
    local={}
    chase=request.get('uaf_parent_ue_finish',False)
    if type(chase) is not bool:
        raise Hold('种马终局冲 UE 开关无效')
    use_chase=chase and mode=='parent' and finish=='list' and request.get('spend_down',True)
    if "spend_down" in request and type(request["spend_down"]) is not bool:
        raise Hold("终局补学开关无效")
    if finish=='list':
        from ..shared_skill_list import normalize_skill_list
        src=request.get('skill_list')
        if not isinstance(src,dict):
            raise Hold('请先选择终局技能清单')
        learn=normalize_skill_list(src)
        active_skills=[s for r in learn['tiers'][:learn['through']] for s in r['skills']]
        if not any(s not in learn.get('avoid',[]) for s in active_skills):
            detail='all_avoided' if active_skills else 'cutoff_empty'
            label='当前截止档位下候选技能已全部禁买' if active_skills else '当前截止档位下没有可买技能'
            # Non-blocking downgrade to skip: never purchase outside the list or halt on a valid empty cutoff.
            finish='skip'
            use_chase=False
            learn=None
            local['skill_learning_notice']=dict(
                reason='skill_list_empty',
                detail=detail,
                message=f'{label}，本次将仅收尾不购技。',
            )
    support=number(request.get('support_deck',0),0,10,'卡组编号')
    borrowed=number(request.get('borrow_card_id',0),0,99999,'好友支援卡')
    owned=request.get('owned_ids') or []
    if not isinstance(owned,list) or len(owned) not in (0,5):
        raise Hold('指定自有卡时需提供五张完整的卡')
    if owned:
        owned=[number(n,1,99999,'支援卡') for n in owned]
    ids={int(v['card_id']) for v in read(reference/'supports.json')['entries']}
    if (borrowed and borrowed not in ids) or set(owned)-ids:
        raise Hold('方案中含有未收录的支援卡')
    if owned and (not support or len(set(owned))!=5 or borrowed in owned):
        raise Hold('按方案配卡需指定游戏内卡组及五张不重复的自有卡，且不能与借卡重复')
    target=request.get('skill_target') or {}
    evolution=request.get('evolution_policy') or dict(enabled=True,default_branch='original')
    if not isinstance(target,dict) or not isinstance(evolution,dict):
        raise Hold('技能目标或进化设置有误')
    evolution=outfit_evolution(evolution,cid)
    style=target.get('style')
    if style not in ('leader','front','betweener','chaser'):
        style='any'
    dist=target.get('distance_type')
    if dist not in ('short','mile','middle','long'):
        dist='any'
    target=dict(target,style=style,distance_type=dist)
    events=request.get('event_choices') or {}
    if not isinstance(events,dict) or any(not str(k).isdecimal() or type(i)is not int or not 1<=i<=5 for k,i in events.items()):
        raise Hold('指定事件选项无效')
    from ..career_runtime.services import freeze_services
    from ..career_runtime.tp import freeze
    budget=freeze(request.get("tp_refill"))
    if 'uaf_extra_practice' in request:
        choice=request['uaf_extra_practice']
        if type(choice) is not int or choice not in (1,2):
            raise Hold('请核对追加自主训练设置')
        local['uaf_extra_practice']=choice
    if 'meal_gap' in request:
        gap=request['meal_gap']
        if type(gap) is not int or not 0<=gap<=120:
            raise Hold('请核对吃饭事件体力缺口')
        local['meal_gap']=gap
    if 'uaf_parent_last_bet' in request:
        from . import final_ue
        mode_bet = request[final_ue.KEY]
        if mode_bet not in final_ue.MODES or (mode != 'parent' and mode_bet != final_ue.OFF):
            raise Hold('末练冒险仅适用于 UAF 历战种马，请核对档位')
        if mode_bet != final_ue.OFF:
            local[final_ue.KEY] = mode_bet
    if is_versioned_strategy(strategy['id']):
        if type(request.get('dynamic_risk',True)) is not bool:
            raise Hold('动态风险开关无效')
        local.update(strategy_version=strategy['version'],dynamic_risk=request.get('dynamic_risk',True))
    has_strategy_meta = ('strategy_version' in local) or ('uaf_parent_last_bet' in local)
    default_risk = 28 if has_strategy_meta or strategy['name'] in ('R3', 'R3-Local') or mode=='regular' else 9
    if type(request.get('uaf_restart_on_stall', False)) is not bool:
        raise Hold('画面卡死重启开关无效')
    if request.get('uaf_restart_on_stall'):
        local['uaf_restart_on_stall'] = True
    if 'personal_event_choices' in request or 'unsupported_event_choice_count' in request:
        from .personal_events import resolve_choices
        events, metadata = resolve_choices(request, reference, roster, cid, events)
        local.update(metadata)
    if 'running_style' in request or 'race_running_styles' in request:
        from ..auto_trainer.larc_custom_race_catalog import normalize_running_style
        try:
            default=normalize_running_style(request.get('running_style'))
            styles=normalize_race_styles(request.get('race_running_styles'),goals=goals,schedule=schedule)
        except ValueError as exc:
            raise Hold('请核对比赛跑法、当前马娘的目标赛和自选赛程') from exc
        if default is not None:
            local['running_style']=default
        if styles:
            local['race_running_styles']=styles
            if any(k.startswith('goal.') for k in styles):
                local['race_style_uma_id']=int(cid)
    hints=_event_skill_preferences(request,learn)
    if hints:
        local['event_skill_preferences']=hints
    if 'parent_rotation' in request:
        from ..auto_trainer.parent_rotation import normalize_parent_rotation
        try:
            rotation=normalize_parent_rotation(request.get('parent_rotation'))
        except ValueError as exc:
            raise Hold(str(exc)) from exc
        if rotation is not None:
            local['parent_rotation']=rotation
    if 'acupuncture_policy' in request or 'acupuncture_choice' in request:
        from ..auto_trainer.larc_acupuncture_policy import configured_policy
        try:
            local['acupuncture_policy'] = configured_policy(request)
        except ValueError as exc:
            raise Hold(str(exc)) from exc
    return dict(**freeze_services(request),**local,schema='maauma.uaf.plan.v1',uma_id=int(cid),name=row['name'],outfit=row['outfit'],mode=mode,
                strategy=strategy['name'],strategy_id=strategy['id'],variant=strategy['variant'],
                profile=profile_for(mode,request,strategy_id=strategy['id']),
                goals=fixed,branch_days=branch,schedule=schedule,fan_race=fan_race,consult=True,select_variant=True,
                support_deck=support,borrow_card_id=borrowed,owned_ids=owned,
                borrow_min_level=number(request.get('borrow_min_level') or 1,1,50,'好友卡等级'),
                borrow_min_break=number(request.get('borrow_min_break',0),0,4,'好友卡突破'),
                max_risk=number(request.get('max_risk',default_risk),0,100,'失败率'),
                tp_limit=30,tp_budget=budget,use_items=any(budget.values()),finish=finish,skill_list=learn,
                spend_down=finish=='list' and request.get('spend_down',True),
                **({'uaf_parent_ue_finish':True} if use_chase else {}),
                skill_target=target,evolution_policy=evolution,event_choices=events,
                condition_days=[r['turn'] for r in goals if r['type']=='condition'],
                condition_goals=[
                    {k: r.get(k) for k in ('turn', 'condition_type', 'program_id', 'condition_value', 'count', 'name')}
                    for r in goals if r.get('type') == 'condition' and r.get('condition_type') in (2, 3)
                ],
                aptitude=list(row.get('aptitude') or []),
                label=str(request.get('label',''))[:80])
