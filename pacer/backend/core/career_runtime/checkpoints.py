"""Evaluate the common continuation rules on a scenario's current, verified menu."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys
from time import time_ns
from core.auto_trainer import larc_continuation as rules
from .screen import Hold
from .notices import ManualHandoff
from .services import date_index
from .mid_skills import BACKEND, D1, skill_inputs


def due_checks(config,day,calendar):
    if not config or not config.get('enabled'):
        return []
    key=date_index(day['year_index'],day['month'],day['half'])
    nodes=[]
    for label,index in calendar.items():
        if index==key:
            section=config[label]
            if label not in ('junior','inheritance') and not any(section.get(k) for k in ('conditions','skills','distances')):
                continue
            nodes.append((label,section))
    for s in config.get('custom_dates',[]):
        if date_index(s['year'],s['month'],s['half'])==key:
            nodes.append((s['id'],s))
    return nodes


def evaluate(nodes,config,facts):
    results=[]
    for key,section in nodes:
        if key=='junior':
            result=rules.evaluate_junior(config,facts)
        elif key=='pre_expedition':
            result=rules.evaluate_pre_expedition(config,facts)
        elif key=='inheritance':
            result=rules.evaluate_inheritance(config,facts)
        elif key=='inheritance2':
            result=rules.evaluate_inheritance2(config,facts)
        else:
            result=rules.evaluate_custom_date(section,facts)
        results.append(result)
    return results


def readonly_inventory(runner,folder,turn):
    """Run the existing inspection-only inventory worker, which cannot buy or confirm."""
    from core.auto_trainer.controlled_process import run_controlled_process
    from scripts.larc_continuation_inspection import inventory_facts
    worker=folder/'scan'
    endpoint=runner.dev.serial
    runner.log.save(str(folder.relative_to(runner.log.root)/'progress.json'),
                    dict(run_session_id=folder.name,device=endpoint,next_turn=turn))
    catalog, database = skill_inputs(runner)
    argv=[sys.executable,'-B','-X','utf8',str(BACKEND/'scripts/larc_continuation_skill_worker.py'),
          '--run-root',str(folder),'--output-dir',str(worker),'--d1-root',str(D1),
          '--external-skill-db-path',str(database),'--catalog-dir',str(catalog),
          '--endpoint',endpoint,'--adb-path',str(runner.dev.adb),'--execute-readonly']
    child=run_controlled_process(argv,cwd=str(BACKEND),capture_output=True,text=True,
          encoding='utf-8',errors='replace',env={**os.environ,'UMA_ISOLATED_SKILL_WORKER':'1',
          'PYTHONDONTWRITEBYTECODE':'1'},startup_timeout=35,total_timeout=180,diagnostics_dir=folder,
          startup_probe=lambda:worker.is_dir() and any(worker.iterdir()))
    if child.returncode or not (worker/'report.json').is_file():
        return {}
    doc=json.loads((worker/'report.json').read_bytes())
    if not (doc.get('ok') and doc.get('endpoint')==endpoint and doc.get('purchase_executed') is False):
        return {}
    inventory=Path(doc['inventory_path']).resolve()
    if not inventory.is_relative_to(worker.resolve()):
        raise Hold('技能检查结果不属于当前育成')
    return dict(skills=inventory_facts(json.loads(inventory.read_bytes()),
                json.loads((catalog/'cn_skill_planner_catalog.json').read_bytes())),
                skills_complete=doc.get('complete') is True)


def monitor(runner,page,date,facts,*,race_day):
    cfg=runner.plan.get('continuation')
    if not cfg or not cfg.get('enabled'):
        return False
    turn=runner.state['turn']
    key=str(turn)
    recorded=runner.state.get('checkpoints',{})
    if key in recorded:
        return False
    nodes=due_checks(cfg,date,runner.checkpoint_days)
    if not nodes:
        return False
    facts=dict(facts)
    opened=False
    if any(s.get('distances') for _,s in nodes):
        page,distances=runner.inspect_distances(page,turn,race_day)
        facts['distances']=distances
        opened=True
    if any(s.get('skills') and not (s.get('distances') and
           evaluate([(k,s)],cfg,facts)[0]['status']=='passed') for k,s in nodes):
        point=runner.skill_entry(page,race_day)
        if point:
            folder=runner.log.root/'ci'/f'{turn}-{time_ns():x}'
            folder.mkdir(parents=True)
            runner.tap('check-skills',point)
            runner.wait_for_skill_page()
            facts.update(readonly_inventory(runner,folder,turn))
            runner.close_readonly_skills(turn,race_day)
            opened=True
    results=evaluate(nodes,cfg,facts)
    failed=[row for row in results if row['status'] in ('failed','unknown')]
    status='unknown' if any(q['status']=='unknown' for q in failed) else 'failed' if failed else 'passed'
    packet=dict(turn=turn,date=date,status=status,results=results,owner=runner.state['key'])
    runner.log.save(f'checkpoint-{turn:02d}.json',packet)
    runner.save(checkpoints={**recorded,key:status})
    text={'failed':'条件未达标','unknown':'可见证据不足','passed':'检查完成'}[status]
    message=f"第 {date['year_index']} 年 {date['month']} 月{'下' if date['half']=='second' else '上'} · {text}"
    runner.log.event('checkpoint',turn=turn,status=status,results=results,notify=bool(failed and cfg.get('notify')),message=('检查点通知 · ' if failed and cfg.get('notify') else '')+message)
    if failed:
        raise ManualHandoff(message+'，已保留本局。继续后跳过本次检查，不会自动放弃。',
                            point='checkpoint',turn=turn,notify=bool(cfg.get('notify')))
    return opened
