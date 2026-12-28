"""Read a terminal identity in the current UI, then invoke D1 through the shared session."""
from __future__ import annotations

import re

from .screen import Hold


def terminal_identity(eyes, p, name):
    """The same visible HUD can supply D1's optional prior-identity cross-check."""
    boxes=[(471,723,582,756),(590,723,699,756),(471,756,582,790),(590,755,699,790)]
    crops=boxes+[(r-37,y+1,r-7,b-2) for _,y,r,b in boxes]
    values=eyes.read(p.im,crops,.77)
    grades={}
    for i,style in enumerate(('领跑','跟前','居中','后追')):
        full=re.fullmatch(style+r'(SS|[SABCDEFG])',values[i])
        if not full:
            return None
        grade=values[i+4]
        if not grade:
            # The grade sits left of the label box's right edge. Tighten only
            # an unreadable crop, never vote away a conflicting grade.
            _,y,r,b=boxes[i]
            cy=(y+b)//2
            narrow=eyes.read(p.im,[(r-d-12,cy-14,r-d+12,cy+14) for d in (31,33)],.82)
            if narrow!=[full[1],full[1]]:
                return None
        elif grade!=full[1]:
            return None
        grades[style]=full[1]
    if not p.has(re.escape(name),691,1000,0,345):
        return None
    return dict(name=name,run_styles=grades)


def _previous_pt_reading_only(report):
    """The last verified batch is authoritative over earlier HUD readings."""
    notes = report.get('diagnostics')
    left = report.get('remaining_skill_points')
    after = report.get('after')
    return (isinstance(notes, list) and bool(notes)
            and all(isinstance(item, dict) and set(item) == {'previous_points_reading'} for item in notes)
            and type(left) is int and left >= 0 and isinstance(after, dict)
            and after.get('current_skill_points') == left)


class TerminalSkills:
    def skill_rules(self):
        return self.plan.get('skill_rules')

    def run_terminal_session(self,p):
        from scripts.skill_learning_session import run_listed_terminal
        snapshot=self.terminal_list()
        target=self.skill_target()
        self.log.check()
        identity=terminal_identity(self.eyes,p,self.plan['name'])
        self.log.event('skill-session',message='终局学技 · 按清单扫描全表，购买后复核剩余 Pt')
        self.save(skills_started=True)
        def progress(batch,remaining):
            self.log.check()
            desc=f'剩余 {remaining} Pt' if remaining is not None else '核对当前技能点'
            self.log.event('skill-batch',batch=batch,message=f'共用技能执行器 · {batch} · {desc}')
        report,code=run_listed_terminal(
            self.log.root/'learn',scenario=self.scenario,endpoint=self.dev.serial,turn=self.state['turn'],
            skill_list=snapshot,adb_path=self.dev.adb,target=target,observed_identity=identity,
            rules=self.skill_rules(),on_batch=progress,
            spend_down=self.plan.get('spend_down') is True,
            retry_unconfirmed=getattr(self,'retry_unconfirmed',False))
        if code or not report.get('ready_to_finish'):
            msg=report.get('stop_reason','未收到可确认回执')
            self.log.event('skill-block',reason=msg)
            raise Hold('共用学技暂未完成，已保留现场和购买回执')
        if report.get('ready_reason')=='degraded_terminal_skill_selection_skipped':
            if report.get('unconfirmed_retry_available') is True:
                raise Hold('已撤销勾选且 Pt 未扣。点「继续原局」或「继续本轮」可核对余额并重扫一次')
            if report.get('unconfirmed_recoveries'):
                raise Hold('重扫后仍未确认技能行，请人工核对，不再重扫')
            raise Hold('技能行定位未通过，无法核实本批撤销与余额，请人工核对，不会重买')
        if report.get('degraded_reason') or (report.get('diagnostics') and not _previous_pt_reading_only(report)):
            raise Hold('技能结算出现不一致，留在当前页面核对，不自动作废点数')
        if report.get('diagnostics'):
            self.log.event('terminal-balance-ocr', message='先前的 Pt 读数有差异，按本次已核实的学技余额继续')
        left=report.get('remaining_skill_points')
        self.save(skills_done=True,remaining_pt=left)
        self.log.event('skill-done',message='技能核对完成'+(f' · 剩余 {left} Pt' if left is not None else ''))
        return True
