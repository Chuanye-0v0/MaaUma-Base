"""Common free finish and optionally delegated parent-factor settlement."""
from .screen import Hold, bright_green, home_portal
from .notices import ManualHandoff


def manual_finish_home(page):
    """A career date can replace the resume text above the lobby portal."""
    if (not home_portal(page)
            or page.has('继续|中断|[养育]成中|删除数据|新手操作|新手教程|新手引导|点击屏幕|'
                        '账号登录|登录确认|确认|确定|取消|关闭|重试|连接中|加载中|'
                        '选择剧本|选择[养育]成|开始[养育]成|[养育]成结束|技能获取|因子获取')
            or page.has('[0-9０-９]{1,2}月|[上下]半月|出道前|出道战|初级|经典|高级|资深|'
                        '总决赛|决赛周|预选赛|半决赛|剩余.*回合|比赛日',925,1055,385,705)):
        return False
    # The bright pink date bubble may survive even when OCR misses its text.
    # Keep clear of the ordinary 活动中 ribbon below the green portal.
    from .screen import vivid
    return vivid(page.im,(436,972,658,998),157,179,sat=110,val=170)<.45


def guard_gallery(page, *, returning=False, turn=None):
    """The gallery can open the same character sheet as the reward flow."""
    gallery = (page.has('名人堂.*一览', 0, 130)
               and page.has('统一收藏|特殊转队|报名数'))
    detail = (returning and page.has('^优俊少女详情$|^赛马娘详情$', 0, 135)
              and page.has('养成信息|育成信息|场地适应性|继承|^更改$'))
    if gallery or detail:
        raise ManualHandoff('已切到名人堂，已停止操作。请回游戏主页后点「继续本轮」核对进度。',
                            point='finish_return', turn=turn, notify=False)


def free_finish_button(p):
    # Require both distinct paths. The left option consumes a pass or jewels.
    if (p.has('^养成结束确认$',235,460) and p.has('确定要结束|确定结束|结束养成',350,600)
            and p.has('指定因子',540,902,23,360) and p.has('取消',796,1044)):
        return p.point('^完成$',720,840,413,662)


def initial_factor_button(p):
    if (p.has('^因子获取$',0,117) and p.has('因子一览|重新获得因子')
            and not p.has('确定因子确认|使用|是否|取消|确定重新') and bright_green(p.im,512,1180)):
        return 512,1180


def _designation_step(pilot, page):
    """Use the same single-page free-pass recognizer as daily harvest."""
    plan=pilot.plan.get('factor_plan') or {}
    target=(plan.get('factor_profile') or {}).get('designated_factor')
    if not target:return None
    previous=pilot.state.get('designation_action')
    if pilot.state.get('exit_training'):
        if page.has('^确认指定因子$|^因子选择$|指定因子后结束'):
            return False  # fade-out after the only confirmation
        return None
    if not page.has('指定因子|因子指定|^因子选择$'):
        return None
    from bridges.skills.backend.core import factor_designation as designation
    context=dict(mode='harvest',harvest_active=True,harvest_preset=plan,
                 finish_entry_verified=True,designation_action=previous)
    obs=dict(page='finish_confirm' if page.has('^养成结束确认$',230,460) else 'unknown',actions={})
    designation.observe((getattr(page,'info',None) or {}).get('tokens') or [],obs,context)
    if obs['page'] not in designation.PAGES.values():
        if previous or obs['page']=='finish_confirm':return False
        return None
    # A one-frame old modal may remain visible after switching to the chooser.
    if ((previous=='change_designation' and obs['page']=='designation_pass') or
            (previous=='apply_designation' and obs['page']=='designation_choices')):
        return False
    try:
        action=designation.choose(obs,context)
    except RuntimeError as exc:
        if obs.get('designation_pass_valid') is False:
            # The offer buttons can fade in ahead of the pass caption. Let
            # PortraitCareer._finish reobserve twice without saving or tapping.
            if (obs['page']=='designation_offer' and obs.get('designation_pass_unread')
                    and target in designation.KEY.values() and pilot.idle<2):
                return False
            raise Hold('未确认指定因子通行证免费有效，未消耗萝卜或指定券') from exc
        return False
    pos=tuple(obs['actions'][action]['point'])
    if action=='use_designation':
        pilot.log.shot(page.im,'designation-finish')
        pilot.save(exit_training=True,designation_action=action)
    else:
        pilot.save(designation_action=action)
    pilot.tap(action.replace('_','-'),pos,limit=1)
    pilot.log.wait(.63 if action=='use_designation' else .35)
    return True


class FreeFinish:
    def terminal(self,p):
        from .takeover import picker_page
        if (getattr(self,'scenario',None)=='uaf' and self.state.get('finishing') and self.state.get('entered')
                and self.state.get('turn')==self.final_turn and not self.state.get('factor_submitted')
                and manual_finish_home(p)):
            raise Hold('当前已在主页。若本局已由你结算，请点「已手动收尾」核对本局并接续本轮')
        if (self.plan.get('factor_plan') and not self.state.get('factor_submitted')
                and not self.state.get('factor_worker') and picker_page(p)):
            # Already inside the free carousel: do not synthesize skill, TP,
            # designation, rating, or reroll receipts.
            self.save(finishing=True, picker_only=True)
        if not self.state.get('finishing'):
            if not (self.can_finish() and p.has('^养成结束确认$',0,89)
                    and p.has('养成结束',957,1163,323,697)):
                return False
            self.log.shot(p.im,'finish-start')
            self.save(finishing=True)
            self.log.event('finish-start',message='已到育成结束确认，开始收尾')
        if self.state.get('factor_worker') or (self.state.get('picker_only') and not self.state.get('factor_submitted')):
            from .factors import execute_factors
            return execute_factors(self)
        if self.state.get('factor_submitted'):
            guard_gallery(p, returning=self.state.get('returning_home'), turn=self.state.get('turn'))
            # Only an observed, unobstructed lobby may seal a run. A stale
            # close button, a selected footer or a completed reward is not proof.
            if manual_finish_home(p):
                if self.state.get('pending') and self.state['turn']==self.final_turn:
                    self.advance(self.final_turn+1)
                self.save(done=True,final_page='home',endpoint=self.dev.serial,
                          owner_plan_key=self.owner_plan_key)
                self.log.event('complete',message='已确认返回游戏主页，本局结束')
                return True
        if (p.has('^指定因子确认$', 340, 480)
                and p.has('尚未指定因子|直接完成养成', 560, 750)):
            want_designation = bool(
                ((self.plan.get('factor_plan') or {}).get('factor_profile') or {}).get('designated_factor')
            )
            if want_designation:
                # The previous action was saved before input. It cannot prove
                # success or authorize discarding the requested factor.
                if self.state.get('designation_action'):
                    raise Hold('指定因子尚未生效，请核对当前页面。不会直接完成或重复指定')
                if pos := p.point('^取消$', 775, 915, 55, 355):
                    self.save(exit_training=False)
                    self.tap('cancel-unassigned-factor', pos, limit=2)
                    self.log.wait(.45)
                    return True
            elif not self.state.get('unassigned_factor_confirmed'):
                if (pos := p.point('^确定$', 775, 915, 365, 665)) and bright_green(p.im, *pos):
                    self.log.shot(p.im, 'confirm-unassigned-factor')
                    self.save(exit_training=True, unassigned_factor_confirmed=True)
                    self.tap('confirm-unassigned-factor', pos, limit=1)
                    self.log.wait(.63)
                    return True
            return False
        designation=_designation_step(self,p)
        if designation is not None:return designation
        if p.has('^确认指定因子$|^因子选择$|^确定重新获得因子$'):
            raise Hold('出现指定或重抽因子页面，已暂停')
        if (self.state.get('exit_training') and p.has('技能进化!?',766,1025)
                and (next_step:=p.point('^点击!?$',1080,1250,201,532))):
            self.tap('evolution-animation',next_step,limit=5)
            return True
        if p.has('^养成结束确认$',0,89) and p.has('养成结束',954,1165,341,697):
            if self.plan.get('finish')=='manual' and not self.state.get('manual_handoff'):
                self.save(manual_handoff=True)
                raise ManualHandoff('请手动学技。回到养成结束确认页后点继续，将直接收尾',
                                    point='terminal',turn=self.state.get('turn'))
            if self.state.get('exit_training'):
                return False
            if self.terminal_list() and not self.state.get('skills_done'):
                return self.run_terminal_session(p)
            if self.state.get('skills_started') and not self.state.get('skills_done'):
                raise Hold('请确认这次学技是否完成')
            self.tap('open-finish-confirm',(511,1069))
            return True
        # An interrupted read-only scan can leave the list open. Hand it to
        # the original worker, which alone can verify both cart and balance.
        if (self.state.get('skills_started') and not self.state.get('skills_done')
                and self.state.get('turn') == self.final_turn and self.state.get('entered')
                and not self.state.get('exit_training') and not self.state.get('factor_submitted')
                and self.plan.get('finish') == 'list'
                and (p.has('^技能获取$', 0, 95) or p.has('当前技能点数', 350, 470))
                and self.on_skill_page(p)):
            return self.run_terminal_session(p, resume_from_skills=True)
        if pos:=free_finish_button(p):
            if self.state.get('exit_training'):
                return False
            self.log.shot(p.im,'free-finish')
            self.save(exit_training=True)
            self.tap('finish-without-lock',pos,limit=1)
            self.log.wait(.63)
            return True
        if self.evolve(p):
            return True
        if (p.has('养成等级',0,140) and p.has('评分') and p.has('下一页',1060)
                and bright_green(p.im,360,1181)):
            self.log.shot(p.im,'rating')
            self.save(rating_seen=True)
            self.tap('rating-next',(360,1181))
            return True
        if (self.state.get('rating_seen') and not self.state.get('factor_submitted')
                and self.plan.get('factor_plan') and p.has('^因子获取$',0,117)
                and p.has('因子一览|重新获得因子') and not p.has('确定因子确认|购买|支付|取消')):
            from .factors import execute_factors
            return execute_factors(self)
        if (point:=initial_factor_button(p)) and self.state.get('rating_seen') and not self.state.get('factor_submitted'):
            self.log.shot(p.im,'initial-factors')
            self.save(factor_review=True)
            self.tap('keep-first-factor',point,limit=1)
            return True
        if (self.state.get('factor_review') and p.has('^确定因子确认$|^选择因子确认$',0,118)
                and p.has('确定获得该因子|将无法重新获得因子|将无法变更因子') and p.has('^取消$',1080)
                and p.has('^确定$',1080,1266,420,661) and bright_green(p.im,518,1180)):
            if self.state.get('factor_submitted'):
                return False
            self.log.shot(p.im,'keep-factors')
            self.save(factor_submitted=True)
            self.tap('confirm-initial-factor',(518,1181),limit=1)
            self.log.wait(1.3)
            return True
        if self.state.get('factor_submitted'):
            if p.has('^关注训练员$', 300, 530) and (pos := p.point('^取消$|^关闭$', 730, 950, 60, 530)):
                self.tap('dismiss-follow-trainer', pos)
                return True
            if (p.has('领取成功|活动剧情解锁|解锁角色剧情|获得嘉年华加成技能', 0, 960)
                    and not p.has('取消|购买|支付|宝石')
                    and (pos := p.point('^关闭$', 740, 1255, 75, 540))):
                self.tap('close-finish-unlock', pos)
                return True
            if (p.has('活动奖励|获得的活动积分|活动加成总计', 0, 840)
                    and (pos := p.point('^下一页$|^继续$|^确定$', 1080, 1273, 210, 510))
                    and bright_green(p.im, *pos)):
                self.tap('next-activity-points', pos, limit=3)
                return True
            if (p.has('^完成养成$') and p.has('活动首页|团队编成|编入队伍')
                    and (pos:=p.point('^取消$|^关闭$|^前往主页$',580,1002,55,355))):
                if not self.state.get('returning_home'):
                    self.save(returning_home=True)
                self.tap('dismiss-event-offer' if p.has('活动首页') else 'close-team-offer',pos)
                return True
            if (p.has('^获得誉名$|^获得称号$',0,150) and (pos:=p.point('^确定!?$',1070,1260,211,509))
                    and bright_green(p.im,*pos)):
                self.tap('accept-title',pos)
                return True
            if p.has('^关闭$',1065) and p.has('养成信息|继承|场地适应性|获得称号|获得誉名|育成信息|称号'):
                self.log.shot(p.im,'character-summary')
                self.tap('close-summary',p.point('^关闭$',1065))
                return True
            if (p.has('评分|总战绩|总成绩|主要获胜经历|战[0-9]+胜|获得奖励|获得道具') and
                    (pos:=p.point('^下一页$|^继续$|^确定$',1080,1273,232,491)) and bright_green(p.im,*pos)):
                self.log.shot(p.im,'career-result')
                phase=('rewards' if p.has('获得奖励|获得道具') else
                       'exam' if p.has('考试|总分|获得分数') else
                       'record' if p.has('历代评分|更新') else 'career')
                self.tap('next-'+phase,pos,limit=3)
                return True
        return False
