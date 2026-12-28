"""Career notifications use the shared opt-in and durable delivery ledger."""
from __future__ import annotations

from hashlib import sha256
from .screen import Hold


class ManualHandoff(Hold):
    """A request for user intervention, distinct from a technical failure."""
    def __init__(self, message, *, point, turn, notify=True):
        super().__init__(message)
        self.point, self.turn, self.notify = point, turn, notify


def send_outcome(event, *, dedupe_key, scenario, selection=None, index=None, total=None,
                 finished_at=None, require_factors=False):
    """One completion (possibly enriched) or one stop. No screenshots or raw errors."""
    from desktop.notifications import factor_result_message, send_event
    scope = f'UAF · 第 {index}/{total} 局\n' if scenario=='uaf' else ''
    if event=='career_completed':
        detail = factor_result_message(selection,scenario=scenario,index=index,total=total,
                                       finished_at=finished_at) if selection else None
        if require_factors and not detail:
            return None
        title,content = detail or ('MaaUma 育成完成',scope+'本局已正常结算，请查看面板记录。')
    elif event=='career_stopped':
        title,content = 'MaaUma 育成异常停止',scope+'育成遇到技术停点，已保留现场，请查看面板。'
    else:
        raise ValueError('unknown_career_notice')
    return send_event(event_id=event,title=title,content=content,dedupe_key=dedupe_key)


def send_handoff(date, dedupe_key, *, prefix='', reason='指定节点'):
    from desktop.notifications import send_event
    grade = {1:'初级',2:'经典',3:'高级'}.get(date.get('year_index'))
    half = {'first':'上半月','second':'下半月'}.get(date.get('half'))
    label = f"{grade}年{date['month']}月{half}" if grade and half and date.get('month') else reason
    return send_event(event_id='manual_takeover',title='MaaUma 需要人工处理',
                      content=f'{prefix}已到育成停点（{label}），请查看面板并确认安全暂停后接管。',
                      dedupe_key=dedupe_key)


def notify_paused(owner, error, runner=None):
    """Call only after the pause is recorded. User pauses and opted-out checks stay quiet."""
    try:
        if owner is None or (owner.root/'pause.flag').exists():
            return
        batch=owner.current()
        if batch['runs'][-1]['status']=='completed':
            return
        index=batch['started']
        key=f'career:{owner.root.name}:{index}'
        if isinstance(error,ManualHandoff):
            if not error.notify:
                return
            from .services import date_for_turn
            date=date_for_turn(error.turn) if error.point!='terminal' else {}
            reason={'terminal':'终局手动学技','checkpoint':'条件检查','date':'指定日期',
                    'retry':'请手动确认或取消重赛'}[error.point]
            prefix=f'UAF · 第 {index}/{owner.limit} 局 · {reason}\n'
            send_handoff(date or {},f'{key}:manual:{error.point}:{error.turn}',prefix=prefix,reason=reason)
        else:
            turn=(getattr(runner,'state',None) or {}).get('turn')
            # Distinguish different stops without sending an exception or a filename.
            fingerprint=sha256(f'{type(error).__name__}:{error}'.encode('utf-8')).hexdigest()[:20]
            send_outcome('career_stopped',dedupe_key=f'{key}:stop:{turn}:{fingerprint}',
                         scenario='uaf',index=index,total=owner.limit)
    except Exception:
        # Notification failures must not supersede the existing pause and its evidence.
        return
