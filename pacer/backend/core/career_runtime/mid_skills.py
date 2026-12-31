"""An exact-date skill visit using the established D1 startup inventory and transactional buyer."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import json

from core.auto_trainer.larc_support_skill_startup import (
    available_mid_pt, execution_options, startup_target, due_reasons)
from core.auto_trainer.mid_skill_triggers import evaluate_event_triggers, merge_skill_page_observations
from core.auto_trainer.skill_schedule import date_key, for_node, date_skill_owner, has_event_triggers
from core.shared_skill_list import selected_skills
from .screen import Hold

BACKEND=Path(__file__).resolve().parents[2]
D1=BACKEND/'bridges/skills/backend'


def skill_inputs(runner):
    from core.auto_trainer.larc_target_skills import scenario_skill_catalog
    catalog = scenario_skill_catalog(BACKEND, getattr(runner, 'scenario', None),
                                     fallback=D1/'data/skills/cn-20260916')
    db = catalog/'skill_database.json' if catalog.name == 'cn_uaf_end' else BACKEND/'data/skill_database.json'
    return catalog, db


@dataclass(frozen=True)
class Timing:
    mid_skill_learning: dict
    early_skill_allowlist: list
    arc_policy: dict
    min_pt: int=0


def planned_visit(plan,date,turn,points,ledger,*,run_id,race_day,hint_tracker=None,deck_profile=None,catalog=None):
    settings=plan.get('mid_skill_learning') or {}
    if not settings.get('enabled'):
        return None
    owner=date_skill_owner(settings,date,{})
    event_on=has_event_triggers(settings)
    if owner!='scheduled_date' and not event_on:
        return None
    if owner=='manual_handoff':
        return None
    common=plan.get('mid_list')
    allow=selected_skills(common)['skill_ids'] if common else plan.get('early_skill_allowlist') or []
    avoid=selected_skills(common)['avoid'] if common else []
    scheduled_active=(owner=='scheduled_date')
    timing=for_node(Timing(settings,allow,{'shared_skill_lists':{'mid':common}}),date) if scheduled_active else Timing(settings,allow,{'shared_skill_lists':{'mid':common}})
    chosen=timing.arc_policy['shared_skill_lists'].get('mid') if scheduled_active else common
    scheduled_reasons=[]
    if scheduled_active:
        target=startup_target(None,run_id,timing)
        if target.get('enabled'):
            scope=selected_skills(chosen) if chosen else {'skill_ids':allow,'avoid':avoid}
            if set(scope['skill_ids']).difference(scope['avoid']):
                scheduled_reasons=due_reasons(ledger,target,run_id=run_id,turn=turn,points=points,
                                              timing=timing,period=date,race_day=race_day or points is None,
                                              hint_tracker=hint_tracker,deck_profile=deck_profile,catalog=catalog,
                                              default_allowlist=allow,default_avoid=avoid)
    ev_reasons=[];trigger_plan=None
    if event_on:
        ev_reasons,trigger_plan=evaluate_event_triggers(
            settings,ledger,turn=turn,points=points,hint_tracker=hint_tracker,
            deck_profile=deck_profile,catalog=catalog,default_allowlist=allow,default_avoid=avoid,
            race_day=race_day or points is None,scheduled_firing=bool(scheduled_reasons))
    reasons=list(dict.fromkeys([*scheduled_reasons,*ev_reasons]))
    if not reasons:
        return None
    if isinstance(trigger_plan,dict) and any(r.startswith('date:') or r.startswith('race:') or r=='interval' for r in scheduled_reasons):
        trigger_plan['include_scheduled']=True
    target=startup_target(None,run_id,timing)
    if not target.get('enabled'):
        merged_allow=[]
        if isinstance(trigger_plan,dict):
            for key in ('support_unique','full_discount'):
                sub=trigger_plan.get(key)
                if isinstance(sub,dict):
                    merged_allow.extend(sub.get('allowlist') or ())
        if not merged_allow:
            return None
        merged_allow=list(dict.fromkeys(merged_allow))
        target={'enabled':True,'required':len(merged_allow),'mode':'allowlist_v1','basis':'event_trigger'}
        timing=Timing(settings,merged_allow,{'shared_skill_lists':{'mid':None}})
        chosen=None
    options=execution_options(timing,period=date)
    if not options['max_skills'] or not options['max_cost'] or not options['spend_fraction']:
        return None
    if type(points)is int and available_mid_pt(points,options)<=0:
        return None
    out=dict(run_session_id=run_id,options=options,early_skill_allowlist=timing.early_skill_allowlist,
             target=target,shared_mid_list=chosen,race_day=race_day,trigger_reasons=reasons,
             last_checked_turn=turn,owned_skill_ids=ledger.get('owned_skill_ids',[]))
    if trigger_plan is not None:
        out['trigger_plan']=trigger_plan
    return out


def launch(runner,folder,visit):
    from scripts.larc_autonomy_support_skills import launch_worker
    root=runner.log.root
    turn=runner.state['turn']
    endpoint=runner.dev.serial
    runner.log.save(str(folder.relative_to(root)/'progress.json'),
                    dict(device=endpoint,run_session_id=folder.name,next_turn=turn))
    # Use a separate journal root per visit so a stale receipt can never be
    # mistaken for an instruction to buy again on a later date.
    ledger=dict(visit['ledger'],run_session_id=folder.name)
    runner.log.save(str(folder.relative_to(root)/'ownership.json'),ledger)
    catalog, database = skill_inputs(runner)
    ctx=SimpleNamespace(root=folder,progress=dict(device=endpoint),
                        d1_skill_root=D1,adb_path=runner.dev.adb,
                        startup_skill_catalog_dir=catalog,external_skill_db_path=database)
    request=dict(year=visit['date']['year_index'],required=ledger['target']['required'],
                 max_purchase_count=min(ledger['target']['required'],ledger['options']['max_skills']),
                 ledger_path=folder/'ownership.json')
    return launch_worker(ctx,folder/'worker',request)


def verify_report(visit,result,folder,endpoint):
    if (result.get('ok') is not True or result.get('stage')!='complete'
            or result.get('endpoint')!=endpoint or result.get('run_session_id')!=folder.name
            or result.get('purpose')!='support_startup' or result.get('turn_index')!=visit['turn']
            or result.get('year')!=visit['date']['year_index']):
        raise Hold('中途学技未获得本回合的完成回执，已保留现场，不会重买')
    selected=result.get('selected_action_ids')
    before=(result.get('before') or {}).get('current_skill_points')
    remaining=result.get('remaining_skill_points')
    opts=visit['ledger']['options']
    if (not isinstance(selected,list) or len(selected)>opts['max_skills']
            or type(before)is not int or type(remaining)is not int or not 0<=remaining<=before
            or before-remaining>available_mid_pt(before,opts)
            or (not selected and before!=remaining)
            or (selected and (result.get('returned') is not True or
                              (result.get('learning_result') or {}).get('ok') is not True))):
        raise Hold('中途学技回执与数量、余额或预算不一致，已暂停')
    return remaining,selected


def _load_planner_catalog(runner):
    try:
        catalog_dir,_=skill_inputs(runner)
        path=catalog_dir/'cn_skill_planner_catalog.json'
        if path.is_file():
            return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError,TypeError):
        return None
    return None


def visit(runner,page,date,points,*,race_day,facts=None):
    turn=runner.state['turn']
    saved=runner.state.get('mid_ledger') or {}
    settings=runner.plan.get('mid_skill_learning') or {}
    event_on=has_event_triggers(settings)
    hint_tracker=(facts or {}).get('hint_tracker') if event_on else None
    if event_on and hint_tracker is None:
        hint_tracker=runner.state.get('hint_tracker')
    deck_profile=((facts or {}).get('locked_deck') or runner.state.get('locked_deck')) if event_on else None
    catalog=_load_planner_catalog(runner) if event_on else None
    job=planned_visit(runner.plan,date,turn,points,saved,run_id=runner.log.root.name,race_day=race_day,
                      hint_tracker=hint_tracker,deck_profile=deck_profile,catalog=catalog)
    if not job:
        return False
    folder=runner.log.root/'m'/f't{turn:02d}'
    if runner.state.get('mid_pending') or folder.exists():
        raise Hold('已有本回合学技记录，不会重复购买')
    point=runner.skill_entry(page,race_day)
    if not point:
        raise Hold('指定日期未能确认技能入口，已保留当前回合')
    record=dict(turn=turn,date=date,race_day=race_day,ledger=job,phase='opening',key=runner.state['key'])
    runner.save(mid_pending=record)
    runner.tap('mid-skill-open',point,limit=1)
    tags='+'.join(r.split(':')[0] for r in job.get('trigger_reasons',[])) or 'date'
    runner.log.event('mid-open',turn=turn,message=f"中途学技（{tags}）· {date_key(date)} · 最多 {job['options']['max_skills']} 个")
    runner.log.wait(.45)
    return True


def resume(runner,page,*,worker=launch):
    record=runner.state.get('mid_pending')
    if not record:
        return False
    turn=runner.state['turn']
    root=runner.log.root
    folder=root/'m'/f't{turn:02d}'
    if (record['turn']!=turn or record['key']!=runner.state['key'] or runner.state.get('pending')
            or record['date']!=runner.calendar_date(turn)):
        raise Hold('学技日期或原局记录不一致')
    phase=record['phase']
    if phase=='manual':
        if runner.restored_menu(page,turn,record['race_day']) is None:
            raise Hold('请人工核实学技结果，并回到原回合再继续')
        prior=runner.state.get('mid_ledger') or {}
        runner.save(mid_pending=None,mid_ledger={**prior,'last_checked_turn':turn,
                    'checked_dates':[*prior.get('checked_dates',[]),date_key(record['date'])]})
        runner.log.event('mid-manual',turn=turn,message='本日学技由人工核对，未重放上次购买')
        return True
    if phase=='opening':
        if not runner.on_skill_page(page):
            return runner.wait_visit('学技页尚未打开，停止重复点击')
        runner.log.check()
        if folder.exists():
            raise Hold('本次学技已有交易目录，停止重复提交')
        folder.mkdir(parents=True)
        record=dict(record,phase='worker')
        runner.save(mid_pending=record)
        try:
            result=worker(runner,folder,record)
        except Exception as error:
            runner.save(mid_pending=dict(record,phase='manual'))
            raise Hold('学技进程未返回，需人工确认并回到原回合，继续后不会重买') from error
    elif phase=='worker':
        report=folder/'worker/worker_report.json'
        if not report.is_file():
            runner.save(mid_pending=dict(record,phase='manual'))
            raise Hold('上次学技尚无完成回执，不会重放未确认的购买')
        result=json.loads(report.read_bytes())
    else:
        result=None
    if result is not None:
        try:
            remaining,selected=verify_report(record,result,folder,runner.dev.serial)
        except Hold:
            runner.save(mid_pending=dict(record,phase='manual'))
            raise
        ids=[x['skill_id'] for x in result.get('selected_skills',[]) if x.get('skill_id')]
        startup_diag=result.get('startup') if isinstance(result.get('startup'),dict) else {}
        record=dict(record,phase='return' if result.get('returned') else 'back',
                    remaining=remaining,selected=len(selected),learned=ids,
                    observed_candidates=startup_diag.get('observed_candidates'),
                    held_by_category=startup_diag.get('held_by_category'),
                    hint_revision=startup_diag.get('hint_revision'),
                    observed_hint_snapshot=startup_diag.get('observed_hint_snapshot'),
                    native_observation_covered=(startup_diag.get('held') or {}).get('native_observation_covered'))
        runner.save(mid_pending=record)
        runner.log.wait(.25)
        return True
    if phase=='back':
        if not runner.on_skill_page(page):
            return runner.wait_visit('未找到学技返回页，已暂停')
        point=runner.skill_back(page)
        if point is None:
            raise Hold('无法确认学技页返回按钮')
        runner.save(mid_pending=dict(record,phase='return'))
        runner.tap('mid-skill-back',point,limit=1)
        runner.log.wait(.45)
        return True
    if phase!='return':
        raise Hold('中途学技状态无效')
    restored=runner.restored_menu(page,turn,record['race_day'])
    if restored is None:
        return runner.wait_visit('学技后未能确认原回合，已暂停')
    balance=restored.get('skill_pt')
    if balance!=record['remaining']:
        runner.log.event('mid-balance-ocr',turn=turn,observed=balance,confirmed=record['remaining'],
                         message='主页技能点未读清或与购买回执不同，按回执继续')
    prior=runner.state.get('mid_ledger') or {}
    checked_dates=list(prior.get('checked_dates',[]))
    if any(r.startswith('date:') for r in (record.get('ledger') or {}).get('trigger_reasons',[])):
        dk=date_key(record['date'])
        if dk not in checked_dates:
            checked_dates.append(dk)
    ledger=dict(run_session_id=root.name,last_checked_turn=turn,
                checked_dates=checked_dates,
                owned_skill_ids=sorted(set(prior.get('owned_skill_ids',[])+record['learned'])),
                native_observation_covered=bool(prior.get('native_observation_covered') or record.get('native_observation_covered')))
    ledger=merge_skill_page_observations(
        {**prior,**ledger},
        record.get('observed_candidates'),
        revision=record.get('hint_revision'),
        turn=turn,
        held_by_category=record.get('held_by_category'),
    )
    if isinstance(record.get('observed_hint_snapshot'),dict):
        ledger['hint_baseline_increments']=dict(record['observed_hint_snapshot'])
    runner.save(mid_pending=None,mid_ledger=ledger)
    runner.log.event('mid-done',turn=turn,message=f"中途学习 {record['selected']} 项 · 剩余 {record['remaining']} Pt，继续本回合")
    return True
