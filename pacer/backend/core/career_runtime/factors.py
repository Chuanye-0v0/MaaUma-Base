"""Bind a frozen parent factor plan to the same D1 settlement worker as L'Arc."""
from pathlib import Path
from hashlib import sha256
import json

from .screen import Hold


def freeze_factor_plan(request):
    from core.larc_factor_plan import automatic_factor_plan
    if request.get('mode')!='parent' or request.get('finish')=='manual':
        return None
    value=request.get('factor_plan')
    if not value:
        return None
    if not isinstance(value,dict):
        raise Hold('因子方案格式无效')
    if value.get('rerolls') and not isinstance(value.get('reroll_sources'),dict):
        raise Hold('请在因子方案重新确认每局重抽来源')
    return automatic_factor_plan(dict(terminal_skills=True,factor_plan=value))


def execute_factors(runner,worker=None):
    """Resume only the journal of this career. Never fall back to the initial result mid-roll."""
    root=runner.log.root
    plan=runner.plan['factor_plan']
    endpoint=runner.dev.serial
    turn=runner.state['turn']
    scope=sha256(f'{runner.owner_plan_key}|{root}|{turn}|{endpoint}'.encode()).hexdigest()
    progress=dict(run_session_id=root.name,device=endpoint,next_turn=turn,owner_plan_key=scope)
    entry=dict(run_session_id=root.name,device=endpoint,turn_index=turn,status='submitted',
               scope='factors',owner_plan_key=scope,factor_plan=plan)
    if runner.state.get('picker_only'):
        entry['picker_only']=True
    if not ((runner.state.get('picker_only') or runner.state.get('rating_seen') and runner.state.get('exit_training'))
            and not runner.state.get('factor_submitted') and runner.state.get('finishing')):
        raise Hold('尚未确认本局已结束并进入因子页')
    runner.log.check()
    (root/'session').mkdir(exist_ok=True)
    for name,record in [('progress.json',progress),('session/larc_terminal_finish.json',entry)]:
        path=root/name
        if path.exists():
            if json.loads(path.read_bytes())!=record:
                raise Hold('本局因子方案或进度已变化，已停止重抽')
        elif runner.state.get('factor_worker'):
            raise Hold('缺少本局的因子选择记录，不重试')
        else:
            runner.log.save(name,record)
    if not runner.state.get('factor_worker'):
        runner.save(factor_worker=True)
    if runner.state.get('picker_only'):
        message='逐组读取已有因子并评分，不再重抽'
    elif (plan.get('factor_profile') or {}).get('requirements'):
        message='按方案检查达标条件，达标即停'
    elif plan.get('rerolls'):
        message='按本局预算重抽，在选卡页逐组读全后评分'
    else:
        message='本局不重抽'
    runner.log.event('factor',message=message)
    if worker is None:
        from scripts.larc_autonomy_skills import run_settlement_stage
        worker=run_settlement_stage
    report,code=worker(run_root=root,output_dir=root/'f',d1_root=Path(__file__).resolve().parents[2]/'bridges/skills/backend',
                       adb_port=int(endpoint.rsplit(':',1)[1]),adb_path=runner.dev.adb,factors_only=True)
    if (code or report.get('ok') is not True or report.get('scope')!='factors'
            or report.get('owner_plan_key')!=scope or report.get('run_session_id')!=root.name
            or report.get('turn_index')!=turn or report.get('endpoint')!=endpoint
            or report.get('factor_plan')!=plan or report.get('final_page')!='factors_committed'):
        runner.log.event('factor-hold',reason=report.get('reason'))
        if report.get('reason') == 'RuntimeError:factor_picker_list_incomplete_after_retry':
            raise Hold('选卡页仍有因子没读全，尚未确定。继续原局可接着读，不会重复重抽')
        records = report.get('records') if isinstance(report.get('records'), list) else []
        any_dispatched = any(
            isinstance(r, dict) and r.get('status') != 'not_performed_reobserve'
            for r in records
        )
        if not any_dispatched:
            raise Hold(f"因子阶段暂未就绪（{report.get('reason') or '请检查当前画面'}），尚未点击或扣费，点「继续本轮」可接着处理")
        raise Hold('因子结果或扣费回执未确认，本局暂停，不会重复确认')
    state=report.get('factor_selection') or {}
    if state.get('pending') or not state.get('done'):
        raise Hold('因子方案尚未收尾，请保留本局记录')
    runner.save(factor_submitted=True,factor_worker=False,factor_result=state)
    why={'factor_list_not_fully_recognized':'因子列表未读全，保留原结果',
         'target_factors_met':'目标已达成','configured_reroll_limit':'达到本局上限',
         'reroll_unavailable_or_budget':'重抽不可用或超出本局预算'}.get(state.get('limit_reason'),'已确认保留结果')
    if state.get('limit_reason') == 'picker_scored':
        label='原因子' if state['best_roll']==0 else f"新因子 {state['best_roll']}"
        why=f"已比较 {len(state['picker_scores'])} 组，保留{label}（{state['retained']['score']:g} 分）"
    runner.log.event('factor-done',message=f"{why} · 重抽 {state.get('rolls',0)} 次 · TP {state.get('tp_spent',0)} · 萝卜 {state.get('jewel_spent',0)}")
    return True
