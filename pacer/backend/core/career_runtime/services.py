"""Settings shared by ordinary careers. Only the holder of a verified turn may call them."""
from __future__ import annotations
from copy import deepcopy

from core.career_batch import normalize as batch_settings
from core.auto_trainer.larc_continuation import enforce_pause_only, coerce_continuation_numbers
from core.auto_trainer.larc_support_skill_startup import new_mid_skill_learning
from core.shared_skill_list import normalize_skill_list
from .factors import freeze_factor_plan
from .screen import Hold


def freeze_services(request):
    from ..auto_trainer.larc_manual_handoff import normalize as normalize_handoff
    handoff=normalize_handoff(request.get('manual_handoff'))
    stops=sorted({(d['year_index']-1)*24+(d['month']-1)*2+int(d['half']=='second')
                  for d in handoff['dates'] if d['enabled']})
    conserve=request.get('conserve_energy',True)
    if type(conserve)is not bool:
        raise Hold('事件体力偏好无效')
    batch=batch_settings(request.get('career_batch'))
    raw=deepcopy(request.get('mid_skill_learning') or {})
    if not isinstance(raw,dict):
        raise ValueError('中途学技配置无效')
    # The current public editor offers dated purchases only. Do not inherit
    # deprecated intervals, first-Arc triggers, or a terminal allowlist.
    raw['interval_enabled']=False
    raw.pop('before_race',None)
    raw['mode']='allowlist_v1'
    timing=new_mid_skill_learning(raw)
    common=request.get('mid_list')
    if common:
        common=normalize_skill_list(common)
    allow=request.get('early_skill_allowlist') or []
    if not isinstance(allow,list) or any(not isinstance(item,str) or not item.strip() for item in allow):
        raise ValueError('请检查中途学习的技能清单')
    continuation=enforce_pause_only(coerce_continuation_numbers(request.get('continuation')))
    from ..auto_trainer.race_retry_budget import normalize as normalize_retry
    retry = normalize_retry(request.get('race_retry'))
    # Omit an absent option so existing run keys stay compatible on resume.
    return dict(**({'race_retry': retry} if retry is not None else {}),
                career_batch=batch,continuation=continuation,pause_turns=stops,conserve_energy=conserve,
                factor_plan=freeze_factor_plan(request),mid_skill_learning=timing,
                early_skill_allowlist=allow,mid_list=common)


def date_index(year,month,half):
    return (year-1)*24+(month-1)*2+int(half=='second')


def date_for_turn(turn):
    if type(turn)is not int or not 0<=turn<78:
        return None
    return dict(year_index=turn//24+1,month=turn%24//2+1,half='second' if turn%2 else 'first')


def visit_turn(runner, page, turn, facts, *, race_day=False):
    """Manual handoff > observation gate > learning > scenario. Never spend a turn here."""
    from .checkpoints import monitor
    from .mid_skills import visit
    if runner.state.get('pending') or runner.state.get('turn')!=turn:
        raise ValueError('不能在尚未确认的回合执行检查点')
    if turn in runner.state.get('handoffs',()):
        return False
    date=runner.calendar_date(turn)
    if date is None:
        return False
    runner.log.check()
    if monitor(runner,page,date,facts,race_day=race_day):
        return True
    return visit(runner,page,date,facts.get('skill_pt'),race_day=race_day,facts=facts)
