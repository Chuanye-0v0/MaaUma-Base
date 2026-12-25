"""CN finish sequence. No paid retry, factor selection, reroll, retirement or shop routes."""
from bridges.skills.backend.core.autonomous_training.skill_evolution import resolve_skill_evolution_page
from .device import Hold
from ..career_runtime.finish import FreeFinish, free_finish_button, initial_factor_button
from .opening import bright_green
from .skills import Skills


class Finish(Skills,FreeFinish):
    final_turn = 77

    def can_finish(self):
        return self.state['turn']==self.final_turn and bool(self.state.get('pending'))

    def evolve(self,p):
        if p.has('^(?:觉醒)?技能进化选择$',0,115):
            policy=self.plan.get('evolution_policy') or dict(enabled=True,default_branch='original')
            decision=resolve_skill_evolution_page(p.im,p.info.get('tokens',[]),policy,
                evolution_anchor=self.state.get('evolution_anchor'),
                awakening=p.has('^觉醒技能进化选择$',0,115)) or {}
            actions=decision.get('actions',{})
            self.log.event('evolution-page',groups=decision.get('evolution_sections',[]),
                           pending=decision.get('evolution_pending'),actions=list(actions))
            if scroll:=actions.get('scroll_skill_evolution'):
                n=self.state.get('evolution_scrolls',0)
                if n>=4:
                    raise Hold('未能完整显示技能进化选项')
                self.log.shot(p.im,'reveal-evolution')
                self.save(evolution_anchor=scroll['focus'],evolution_scrolls=n+1)
                self.tap('reveal-awakening',(*scroll['point'],*scroll['end'],520),limit=2)
                self.log.wait(.51)
                return True
            if pick:=actions.get('select_skill_evolution'):
                self.log.shot(p.im,'choose-evolution')
                self.tap('pick-awakening',pick['point'],limit=3)
                self.log.wait(.35)
                return True
            confirm=actions.get('confirm_skill_evolution_selection')
            if confirm and bright_green(p.im,*confirm['point']):
                self.log.shot(p.im,'review-awakening')
                self.tap('review-awakening',confirm['point'],limit=1)
                return True
            raise Hold('觉醒进化分支未确认，已保留选择')
        if p.has('^剧本技能进化选择$',0,115) and bright_green(p.im,519,1183):
            # An unselected scenario evolution is preferable to overriding a
            # long-distance skill with a restricted short/medium variant.
            self.tap('review-scenario-evolution',(519,1183))
            return True
        if (p.has('^技能进化确认$', 0, 480)
                and p.has('是否确定进化技能|进化后将覆盖|进化技能|未选择')
                and (pos := p.point('^确定$', 740, 1255, 360, 670))
                and bright_green(p.im, *pos)):
            self.log.shot(p.im, 'evolution')
            self.tap('evolution-submit', pos, limit=2)
            return True
        return False
