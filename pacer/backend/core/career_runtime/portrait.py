"""Common bounded CN portrait loop for new Pacer scenarios.

A scenario supplies the vision and model objects, setup recognizer, calendar,
home decision, event policy, settlement and optional modal handlers. Every
step that consumes a turn must call mark_action before input, then advance only
after another verified turn or a completed final result.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import time

from .flow import NEXT_HANDLER, REOBSERVE, PageRoute, save_consumption
from .notices import ManualHandoff
from .screen import Page, Hold, Halt, bright_green
from .races import manual_retry_prompt, race_home, race_transition_wait
from .support import advance_support, prepare_support, SupportRequest
from core.connection_wait import connecting, wait_for_clear, ConnectionWaitExpired


BLOCK = re.compile(r'确认支付|购买确认|购买宝石|确定购买|是否购买|购买通行证|确认充值|立即充值|前往充值|宝石充值|请充值|确认放弃|删除确认|'
                   r'转移账号|[帐账]号.*(别处|其他设备|异地)|密码登录|登录过期|重新登录|'
                   r'确认出售|回复训练值|使用道具确认|训练值不足|借用确认|确认借用')


def _friend_borrow_authorized(plan, state):
    """True only when this unstarted plan explicitly authorizes borrowing a friend parent."""
    if not isinstance(plan, dict) or (isinstance(state, dict) and state.get('entered')):
        return False
    rotation = plan.get('parent_rotation')
    if isinstance(rotation, dict):
        rot_state = (state or {}).get('parent_rotation_state') or {}
        return (rot_state.get('active_role') not in ('fallback','paused','waiting_refresh')
                and not (isinstance(state, dict) and state.get('active_parent_selection'))
                and (((rotation.get('primary') or {}).get('right') or {}).get('source') == 'friend'))
    selection = plan.get('parent_selection')
    if isinstance(selection, dict) and (selection.get('right') or {}).get('source') == 'friend':
        return True
    return False


def friend_borrow_dialog(p, plan, state):
    """The normal friend rental can quote in-game coins. No other payment is implied."""
    if not _friend_borrow_authorized(plan, state) or not p.has('借用确认|确认借用', 200, 560):
        return False
    if p.has('宝石|购买|充值|商城|商店|萝卜|使用道具|回复训练值|删除|放弃|人民币|付费|余额不足|金币不足'):
        return False
    # The OCR engine can split the number and the currency across tokens.
    text = p.text.replace('|','')
    return '支付' not in re.sub(r'支付(?:[0-9][0-9,]*[个枚]?金币|金币[×X:]?[0-9][0-9,]*)', '', text)


_UNSAFE_NETWORK_RE = re.compile(
    r'其他设备|别的设备|其他终端|别处|账号|登录|密码|验证码|购买|支付|充值|宝石|萝卜|删除|放弃|转移'
)


def _safe_network_recovery_action(p, text):
    """Return ('return_title'|'retry', point) only for safe, non-account network modals."""
    if _UNSAFE_NETWORK_RE.search(text):
        return None
    if ('连接已断开' in text or ('连接冲突错误' in text and '网络环境稳定' in text)):
        pt = p.point(r'^返回标题(?:页面|界面)?$', 610, 1100, 160, 560)
        if pt is not None:
            return 'return_title', pt
    if re.search(r'网络连接错误|网络错误|通信错误', text):
        pt = p.point(r'^重试$', 610, 1100, 160, 560)
        if pt is not None:
            return 'retry', pt
    return None


def _guard_connection(p, in_story, career=None):
    """Classify the overlay before the story or setup behind it can receive input."""
    text = p.text.replace('|', '').replace('登陆', '登录')
    if not re.search('登录|连接|通信|网络', text):
        return
    from core.session_recovery import conflict_button, disconnect_button
    tokens = p.info.get('tokens', ())
    return_button = p.has('^重试$|^返回标题(页面|界面)?$', 610, 1100)
    if '登录' in text:
        from ..auto_trainer.advance.handlers.setup_and_home import is_account_login_conflict_text
        # CN uses the same 连接冲突错误 heading for a network interruption.
        # Only the body can establish that another device logged in.
        conflict = is_account_login_conflict_text(text.replace('连接冲突', ''))
        if conflict_button(p.im, tokens) or (conflict and (
                not in_story or return_button or '连接冲突' in text
                or re.search('已在(其他设备|别的设备|其他终端|别处)登录', text)
                or p.has('其他设备登录|其他终端登录|别的设备登录|别处登录', 250, 750))):
            raise Halt('检测到账号在其他设备登录，已暂停，未重登或重试')
    # The story toolbar often remains visible underneath a modal. Its text
    # alone must not override a native error title or a retry/return button.
    network = r'网络连接错误|网络错误|通信错误|连接已断开|连接冲突错误'
    heading = ''.join(s for s, _, y in p.labels if 290 <= y <= 500)
    if (disconnect_button(p.im, tokens) or (re.search(network, text) and (
            not in_story or return_button or re.fullmatch(network, heading)
            or p.has('^(' + network + ')$', 250, 750)))):
        if (career is not None and _safe_network_recovery_action(p, text) is not None
                and getattr(career, '_network_recoveries', 0) < 3):
            return
        raise Hold('检测到网络连接异常，已暂停并保留现场，请在游戏内重试后点继续')


def opening_tp_cost(p):
    """Parse standard opening TP cost (15 or 30) for both own-parent and borrowed-parent screens."""
    from .screen import vivid
    m = re.search(r'消耗(\d{1,2})训练值开始养成', p.text)
    if m and int(m[1]) in (15, 30):
        return int(m[1])
    if re.search(r'是否消耗金币[、,，]?训练值开始养成', p.text) and p.has('训练值', 1070, 1145):
        row_tokens = sorted(
            (x, re.sub(r'[^0-9]', '', s))
            for s, x, y in p.labels
            if 1080 <= y <= 1140 and x >= 310
        )
        digits = ''.join(d for _, d in row_tokens if d)
        for k in range(1, len(digits)):
            a, b = int(digits[:k]), int(digits[k:])
            if a >= b and (a - b) in (15, 30):
                return a - b
        if vivid(p.im, (49, 929, 106, 985), 23, 86) <= .012:
            return 15 if p.has('半减|减半') else 30
    return None


def _navigation_limit(career, message):
    if getattr(career, '_stall_watch', None) is not None:
        from .stalls import NavigationLimit
        return NavigationLimit(message)
    return Hold(message)


class _ReobserveTurn(Exception):
    """Internal signal to re-read an unexpected forward turn once before realigning."""


class PortraitCareer:
    """A controller owns one frozen run. Subclasses supply facts, not round numbers."""
    scenario: str

    def bind(self, plan, assets, log, device, policy, vision, *, fresh, initial):
        from .series import plan_key
        self.owner_plan_key=plan_key(plan,device.serial)
        self.log, self.dev, self.plan, self.assets = log,device,plan,Path(assets)
        self.policy, self.eyes = policy,vision
        signature = json.dumps(dict(plan=plan,serial=device.serial,policy=self.policy.snapshot()),
                               sort_keys=True,ensure_ascii=False).encode('utf-8')
        key = hashlib.sha256(signature).hexdigest()
        state_path = self.log.root/'state.json'
        if fresh:
            if state_path.exists():
                raise Hold('已有同名试跑，请使用续跑')
            self.state = dict(initial, key=key, scenario=self.scenario, entered=False, turn=0, actions=[], version=1)
            self.log.save('plan.json',plan)
            self.log.save('policy.json',self.policy.snapshot())
            self.save()
        else:
            self.state = self.log.load('state.json')
            if self.state.get('key')!=key or self.state.get('scenario',self.scenario)!=self.scenario:
                raise Hold('设备、方案或策略已变化，禁止沿用其他局记录')
        if self.state.get('done'):
            raise Hold('本局已完成')
        self._align_resume = not fresh and self.state.get("entered") is True
        self.support=None
        self.prev = None
        self.repeats = 0
        self.unchanged_story = 0

    def save(self, **updates):
        candidate={**self.state,**updates}
        self.log.save('state.json',candidate)
        self.state=candidate

    def _watching_home(self):
        st=self.state
        return (st.get('returning_home') and st.get('finishing') and st.get('factor_submitted')
                and not st.get('factor_worker') and not st.get('done'))

    def _observe_route(self):
        if not self._watching_home():
            return self.page()
        # Use the existing transition wait to catch a brief visit to Home.
        # The footer only selects a frame for normal OCR and safety checks.
        from .screen import home_layout_anchors
        budget=.35 + getattr(self, '_return_wait', 0)
        self._return_wait=0
        deadline=time.monotonic()+budget
        for _ in range(5):
            left=max(0,deadline-time.monotonic())
            im=self.dev.capture(min(.15,left),allow_landscape_skip=False)
            self.log.check()
            if time.monotonic()>=deadline or home_layout_anchors(im)[1]:
                return self._read_page(im)
        im=self.dev.capture(max(0,deadline-time.monotonic()),allow_landscape_skip=False)
        return self._read_page(im)

    def page(self, wait=.35):
        return self._read_page(self.dev.capture(wait))

    def _read_page(self, im):
        return self._await_connection(self._guarded_page(im), 'career')

    def _await_connection(self, page, phase):
        if not connecting(page.info.get('tokens')):
            return page
        self.log.event('connection-wait', phase=phase, message='游戏连接中，等待画面恢复，未重复操作')

        def read():
            self.log.check()
            return self._guarded_page(self.dev.capture(0))

        try:
            fresh, reads = wait_for_clear(read, lambda p: connecting(p.info.get('tokens')),
                                          pause=self.log.wait)
        except ConnectionWaitExpired as exc:
            self.log.event('connection-timeout', phase=phase, message='游戏持续连接中，已保留当前进度')
            raise Hold('游戏连接等待超时，已保留当前进度，不重复发送') from exc
        self.log.event('connection-clear', phase=phase, reads=reads, message='连接提示消失，重新核对操作结果')
        return fresh

    def _guarded_page(self, im):
        # A pause can arrive during a capture or a full OCR pass. Check before
        # dispatching handlers, never between recording a choice and sending it.
        self.log.check()
        p=Page(im,self.eyes.scan(im))
        self.log.check()
        if (p.has(r'^放弃$', 320, 490, 170, 550)
                and (p.has(r'放弃[养育]成|当前数据会被删除|已消耗的训练值不会返还', 490, 800)
                     or (p.has(r'^取消$', 790, 929, 32, 346) and p.has(r'^放弃$', 790, 929, 365, 690)))):
            raise Hold('游戏正在确认放弃养成，脚本已暂停。请手动处理，若已放弃可点「结束本轮」。')
        protected=p.text
        from .tp import is_tp_prompt, strip_tp_prompt, may_refill
        if is_tp_prompt(p):
            if may_refill(self):
                # Route only the scoped TP modal to the opening recognizer.
                # Account, storefront, payment and deletion guards remain active.
                protected = strip_tp_prompt(protected)
                if self.state.get('refill_flow', {}):
                    protected = protected.replace('使用道具确认', '')
            elif not BLOCK.search(strip_tp_prompt(protected)):
                raise Hold('开局 TP 不足或不允许补给，已暂停，未重复消费')
        if ('借用确认' in protected or '确认借用' in protected) and friend_borrow_dialog(p, self.plan, self.state):
            protected = protected.replace('借用确认', '').replace('确认借用', '').replace('确认支付', '')
        if BLOCK.search(protected):
            raise Halt('出现账号、资源或需要人工确认的页面，未继续操作')
        in_story = p.has('跳过|缩短版|记录', 1180)
        _guard_connection(p, in_story, career=self)
        if '充值' in protected and (not in_story or p.has('宝石|购买|支付|商城|商店|余额|不足')):
            raise Halt('出现账号、资源或需要人工确认的页面，未继续操作')
        if not in_story:
            if re.search(r'育成失败|养成失败', protected):
                raise Hold('检测到本局养成目标未达成，已暂停并保留现场')
        watch = getattr(self, '_stall_watch', None)
        if watch is not None and not connecting(p.info.get('tokens')):
            watch.observe(p)
        return p

    def tap(self, purpose, pos, *, limit=3):
        self.repeats = self.repeats + 1 if purpose == self.prev else 1
        if self.repeats > limit:
            raise _navigation_limit(self, '同一页面没有推进：'+purpose)
        self.prev = purpose
        if len(pos)==2:
            self.dev.tap(purpose,*pos)
        else:
            self.dev.swipe(purpose,*pos)

    def entry(self, p, allow_start=False):
        """Called only before any in-career screen. TP is submitted once per run."""
        if self.state.get('entry_pending'):
            from .tp import is_tp_prompt
            if (p.has('^最终确认$',0,114) and p.has('开始养成',1080)
                    and not is_tp_prompt(p)
                    and not p.has('余额不足|购买|支付|训练值不足|回复训练值|网络错误')
                    and getattr(self,'idle',0)<5):
                # The accepted TP dialog may stay on screen behind the first
                # loading animation. Only read again, never resubmit entry.
                return None
            if p.has('最终确认|确认执行|选择剧本|协助卡编成|开始养成|^主页$'):
                if (self.state.get('entry_disconnected') and p.has('^主页$', 1170)
                        and not p.has('养成中|养成结束前|继续养成')):
                    self.save(entry_pending=False, entry_disconnected=False, spent_tp=None)
                    self.log.event(
                        'entry-reset-after-disconnect',
                        message='断线重连回到主页且无进行中养成存档，重置未确认开局标记并重新开局',
                    )
                    self.log.wait(0.6)
                    return True
                raise Hold('本次开局已经提交，未确认结果，不会重复消耗 TP')
            if p.has(r'缩短事件设置|参加初级新人战|初级出道前|继承完毕|养成优俊少女事件|跳过确认|初级新人战|觉醒等级提升'):
                self.save(entered=True, entry_pending=False)
                self.log.event('entered',message='已确认进入本局 '+self.scenario.upper())
                return False
            if self.movie_skip(p):
                return True
            return None
        if p.has('最终确认',0,114):
            if not self.ready_to_spend(p,self.plan) or not self.state.get('checked_deck'):
                raise Hold('最终确认未核实剧本、角色、卡组或标准训练值，已停下')
            if not allow_start:
                raise Hold('已到最终确认，等待开始本局')
            # Re-read the irreversible entry before consuming the only start receipt.
            q=self.page(.16)
            if not self.ready_to_spend(q,self.plan):
                raise Hold('二次核对时开局状态变化')
            price=opening_tp_cost(q)
            if price not in (15,30):
                raise Hold('二次核对时开局训练值未识别')
            self.save(entry_pending=True, spent_tp=price, opening=self.log.shot(q.im,'final'))
            self.tap('confirm-career',(517,1181),limit=1)
            self.log.event('start',message=f'确认 {self.scenario.upper()} 开局，标准训练值 {price}，未开双倍')
            self.log.wait(1.8)
            return True
        if (p.has('协助卡编成|支援卡编成|选择好友协助卡',0,217)
                or self.state.get('support_settings') and p.has('显示设置',0,124)):
            if self.support is None:
                cfg=SupportRequest(support_deck=self.plan.get('support_deck',0),
                                   borrow_card_id=self.plan.get('borrow_card_id',0),
                                   borrow_min_level=self.plan.get('borrow_min_level',1),
                                   borrow_min_break=self.plan.get('borrow_min_break',0))
                self.support=prepare_support(cfg,self.state,ocr=self.eyes.engine)
                if self.support and p.has('显示设置',0,124):
                    self.support.context['support_filter_open']=True
            decision=advance_support(self.support,p.im,p.info['tokens']) if self.support else None
            if decision and decision['state']=='unknown':
                raise Hold('协助卡选择暂停 · '+decision.get('message',decision.get('reason','请核对卡组')))
            if decision and decision['state']=='wait':
                self.log.wait(.7)
                return None
            if decision and decision.get('support_action'):
                label=decision['support_action']
                params=([*decision['gesture'],decision['duration_ms']] if decision.get('gesture')
                        else decision['center'])
                # Repeated searches are normal on a sparse friend list. The
                # selector owns the per-list limit and validates each refresh.
                if label in ('support_refresh', 'support_scroll'):
                    limit = self.support.api.SEARCH_ACTION_LIMITS[label]
                else:
                    limit = 3
                self.tap(label, params, limit=limit)
                self.support.submitted(label)
                if label in ('support_settings','support_filter_apply'):
                    self.save(support_settings=label=='support_settings')
                self.log.wait(.56)
                return True
        route=self.setup_action(p,self.plan,self.assets,self.state)
        if not route:
            return None
        label,where=route
        if label in ('trainee','parents','review-deck','mode','scenario'):
            self.log.shot(p.im,label)
        if label=='review-deck':
            self.save(checked_deck=True)
        if label=='scroll-trainee':
            self.save(trainee_scans=self.state.get('trainee_scans',0)+1)
        self.tap('setup-'+label,where,limit=16 if label.startswith('scroll') else 2)
        self.log.wait(1.05 if label in ('mode','scenario','home','home-tab','continue-career','trainee','parents','review-deck','own-only') else .47)
        return True

    def movie_skip(self,p):
        if p.has('跳过确认') and p.has('是否跳过|确定跳过') and p.has('取消') and bright_green(p.im,518,835):
            self.tap('skip-film',(518,835))
            return True
        if self.state.get('entry_pending') and not p.has('取消|确认|购买|返回|主页|养成!'):
            # Movie skip icon sits within a white circle at the bottom right.
            if (p.im[1188:1254,644:706].min(axis=2)>222).mean()>.43 and not p.has('下载|加载'):
                self.tap('film-control',(670,1222))
                return True
        return False

    def run(self, *, allow_start=False, until_home=False, max_steps=1850):
        self.log.event('run', message=self.run_label())
        for warning in getattr(self,'plan',{}).get('event_choice_warnings',()):
            self.log.event('event-preference-warning', message=warning)
        notice = getattr(self,'plan',{}).get('skill_learning_notice')
        if isinstance(notice, dict) and notice.get('message'):
            self.log.event('skill-learning-notice',
                           reason=notice.get('reason', 'skill_list_empty'),
                           detail=notice.get('detail', ''),
                           message=notice['message'])
        self.idle=0
        self._transition_budget=None
        self.allow_start=allow_start
        self.until_home=until_home
        def handler(fn):
            def dispatch(ctx,page):
                return ctx._acted() if fn(ctx,page) else NEXT_HANDLER
            return dispatch
        cls=type(self)
        from .modals import (dismiss_date_change, handle_passive_guide,
                             recover_network_disconnect,
                             dismiss_unowned_reversible_modal, resume_interrupted_career)
        route = PageRoute(
            checkpoint=lambda ctx: ctx.log.check(),
            observe=lambda ctx,index:ctx._observe_route(),limit=max_steps,
            handlers=(handle_passive_guide, cls._loading,
                      handler(recover_network_disconnect), handler(dismiss_date_change),
                      cls._opening, cls._mid_visit, cls._finish,
                      cls._active_turn, handler(cls.route),
                      handler(dismiss_unowned_reversible_modal),
                      handler(resume_interrupted_career),
                      handler(cls.handle_options),handler(cls.story)),
            on_unknown=cls._unrecognized,
            on_limit=cls._limit,
        )
        if getattr(self, 'plan', {}).get('uaf_restart_on_stall') is not True or self.state.get('stall_restart'):
            return route.run(self)
        from .stalls import NavigationLimit, PortraitWatch
        self._stall_watch = PortraitWatch(self)
        try:
            return route.run(self)
        except NavigationLimit as exc:
            watch, self._stall_watch = self._stall_watch, None
            watch.recover(exc)
        finally:
            self._stall_watch = None
        return route.run(self)

    def _limit(self):
        raise Hold('达到单次运行步数上限')

    def _wait(self,msg,limit,seconds):
        self.idle+=1
        if self.idle>limit:
            raise _navigation_limit(self, msg)
        if self._watching_home():
            self._return_wait=seconds
        else:
            self.log.wait(seconds)
        return REOBSERVE

    def _unrecognized(self, p):
        """Wait on transitions without guessing a target on an unknown page."""
        from ..auto_trainer.transition_wait import TransitionBudget, classify_gentle_transition_frame, observe_transition
        budget = getattr(self, '_transition_budget', None)
        if budget is None:
            budget = self._transition_budget = TransitionBudget(total_seconds=25)
        kind = classify_gentle_transition_frame(p.im, visible_text=p.text)
        changed = observe_transition(budget, p.im, kind)
        if budget.expired:
            raise _navigation_limit(self, '过场长时间没有结束，已保留当前进度')
        if kind or changed:
            self.idle = 0
        return self._wait('未识别到可安全推进的界面', 7, .4)

    def _acted(self):
        if getattr(self, '_transition_budget', None) is not None:
            self._transition_budget.reset()
        self.idle=0
        return None if self.state.get('done') else REOBSERVE

    def _loading(self,p):
        if p.has('正在下载|加载中|连接中') and not self.home_visible(p):
            return self._wait('等待加载超时，当前进度已保留',25,.6)
        race = self.state.get('race')
        if manual_retry_prompt(p, race):
            from .retry import decline_disabled_retry
            if decline_disabled_retry(self, p):
                return self._acted()
            if getattr(self, '_manual_retry_seen', False):
                raise ManualHandoff('请手动确认或取消重赛，再点继续原局',
                                    point='retry',turn=self.state.get('turn'))
            self._manual_retry_seen = True
            self.log.wait(.28)
            return REOBSERVE
        self._manual_retry_seen = False
        if reason := race_transition_wait(p, race):
            return self._wait(reason, 30, .4)
        return NEXT_HANDLER

    def in_career_screen(self, p):
        from .takeover import portrait_scene
        return portrait_scene(self,p)['owner'] != 'unknown'

    def adopt_active_career(self, p):
        self.save(entered=True, entry_pending=False)
        self.log.event('entered', message='已识别局内画面，直接接管当前 ' + self.scenario.upper())
        return True

    def return_from_lobby(self, p):
        """Allow daily navigation only before the first start/refill submission."""
        if any(self.state.get(k) for k in ('entered','entry_pending','spent_tp','refill_flow',
                                          'pending','actions','turn','finishing','done','support_settings')):
            return False
        from .home_entry import return_to_home
        def capture():
            fresh = self.page(.12)
            return fresh.im, fresh.info['tokens']
        def report(page,action):
            self.log.event('opening-navigation',page=page,action=action,
                           message='正在从局外页面返回主页，继续开局')
        return return_to_home(p.im,p.info.get('tokens',()),capture=capture,
                              tap=lambda action,point:self.tap('setup-'+action,point),
                              wait=self.log.wait,checkpoint=self.log.check,endpoint=self.dev.serial,
                              report=report,ocr=getattr(self.eyes,'engine',None))

    @staticmethod
    def _opening_unrecognized_message(p):
        base = '开局页面未识别，请检查当前页面'
        if not p.has(r'^(?:确认|提示|注意|通知|警告|错误)$', 260, 520):
            return base
        seen = []
        for s, _, y in getattr(p, 'labels', ()) or ():
            if not 450 <= y <= 790:
                continue
            token = s.strip()
            if not token or re.fullmatch(r'确认|取消|否|是|关闭|确定|回复|恢复|OK', token, re.IGNORECASE):
                continue
            if token not in seen:
                seen.append(token)
        snippet = ' '.join(seen).strip()
        if not snippet or re.search(r'\d{5}|账号|昵称|玩家|好友|登录|借用|ID|UID|@|[:：]//',snippet,re.I):
            return base
        if len(snippet) > 48:
            snippet = snippet[:48] + '…'
        return f'{base}（当前弹窗：{snippet}）'

    def _opening(self,p):
        if not self.state['entered']:
            if self.in_career_screen(p) and self.adopt_active_career(p):
                return NEXT_HANDLER
            from .tp import handle
            if handle(self,p):
                return self._acted()
            result=self.entry(p,self.allow_start)
            if result:
                return self._acted()
            if result is None:
                if self.allow_start and self.return_from_lobby(p):
                    return self._acted()
                return self._wait(self._opening_unrecognized_message(p),5,.5)
        return NEXT_HANDLER

    def _finish(self,p):
        if self.terminal(p):
            return self._acted()
        if self.state.get('finishing'):
            return self._wait('终局结算画面未确认',10,.45)
        return NEXT_HANDLER

    def _active_turn(self,p):
        try:
            if race_home(p):
                action=self.race_day(p)
            elif self.home_visible(p):
                if self.until_home:
                    self.log.shot(p.im,'home')
                    self.log.event('home',message='已到育成主页')
                    return None
                action=self.home(p)
            else:
                return NEXT_HANDLER
        except _ReobserveTurn:
            return self._wait('正在复核当前回合日期变化', 4, .4)
        return self._acted() if action else self._wait('上一手尚未确认，请核对本局日期',6,.35)

    def mark_action(self,turn,action,*,next_grid=None):
        self.log.check()
        if self.state.get('pending') or self.state.get('turn')!=turn:
            raise Hold('上一手尚未确认，不重复执行')
        updates={'pending':{'turn':turn,'action':action}}
        if next_grid is not None:
            updates['pending_grid']=next_grid
        self.save(**updates)
        self.log.event('submitted',turn=turn,action=action)

    def advance(self,turn):
        from .takeover import align_resume_day
        align_resume_day(self, turn, getattr(self,'final_turn',77))
        self._settle_turn(turn)
        if (turn not in self.plan.get('pause_turns',()) or self.state.get('pending')
                or turn in self.state.get('handoffs',())):
            return
        self.save(handoffs=[*self.state.get('handoffs',[]),turn])
        raise ManualHandoff('已到人工交接日期。请在当前回合处理，完成后回到此页继续。',
                            point='date',turn=turn)

    def _settle_turn(self,turn):
        old=self.state['turn']
        if turn==old:
            self._unplanned_turn_seen=None
            return
        pending=self.state.get('pending')
        if old==0 and not self.state.get('actions') and not pending and type(turn) is int and 0<=turn<78:
            self._unplanned_turn_seen=None
            self.save(turn=turn)
            self.log.event('adopted-turn', turn=turn, message=f'已同步当前局内第 {turn+1} 回合')
            return
        if turn!=old+1 or not pending or pending['turn']!=old:
            last_day=getattr(self,'final_turn',77)
            if (type(turn) is int and old < turn <= last_day
                    and not self.state.get('mid_pending')
                    and not self.state.get('finishing')
                    and not self.state.get('entry_pending')):
                if getattr(self,'_unplanned_turn_seen',None) != turn:
                    self._unplanned_turn_seen=turn
                    raise _ReobserveTurn()
                self._unplanned_turn_seen=None
                from .takeover import align_resume_day
                self._align_resume=True
                align_resume_day(self, turn, last_day)
                if self.state['turn']==turn:
                    return
            self._unplanned_turn_seen=None
            raise Hold(f'育成日期不连续，预期 {old}，读到 {turn}')
        self._unplanned_turn_seen=None
        action = pending['action']
        next_state=dict(self.state,pending=None,pending_grid=None,outing_requested=None,race=None,last_action=action,
                        race_streak=self.state.get('race_streak',0)+1 if action.startswith('race:') else 0,
                        actions=[*self.state['actions'],pending])
        if self.state.get('pending_grid') is not None:
            next_state['tracked_grid']=self.state['pending_grid']
        self.before_settlement(next_state,pending,turn)
        self.state=save_consumption(
            turn=old,receipt={**pending,'observed_next':turn},
            receipt_path=self.log.root/f'action-{old:02d}.json',
            progress=next_state,progress_path=self.log.root/'state.json',
            write=lambda path,payload:self.log.save(path.name,payload),turn_key='turn', count_key=None)
        self.log.event('settled',turn=old,action=action)


    def before_settlement(self,state,action,observed_turn):
        """Add scenario-specific ledger changes to the pending successor only."""

    def wait_visit(self,message):
        self.visit_waits=getattr(self,'visit_waits',0)+1
        if self.visit_waits>10:
            raise Hold(message)
        self.log.wait(.32)
        return True

    @staticmethod
    def on_skill_page(page):
        from core.skill_acquisition_parser import inspect_skill_acquisition_page
        return bool(inspect_skill_acquisition_page(page.im).get('accepted'))

    @staticmethod
    def skill_back(page):
        from core.auto_trainer.safe_advance import SafeAdvancePlanner
        return (SafeAdvancePlanner._skill_acquisition_back_button(page.im)
                or SafeAdvancePlanner._skill_acquisition_back_control(page.im))

    def await_menu(self,turn,race_day):
        for _ in range(10):
            page=self.page(.28)
            if self.restored_menu(page,turn,race_day) is not None:
                return page
        raise Hold('返回后没有识别到原来的育成日期')

    def wait_for_skill_page(self):
        for _ in range(9):
            page=self.page(.32)
            if self.on_skill_page(page):
                return page
        raise Hold('未能核实技能页，保留本局')

    def close_readonly_skills(self,turn,race_day):
        page=self.wait_for_skill_page()
        point=self.skill_back(page)
        if point is None:
            raise Hold('技能检查未确认返回按钮')
        self.tap('inspect-skills-back',point)
        return self.await_menu(turn,race_day)

    def _mid_visit(self,page):
        if self.state.get('mid_pending'):
            from .mid_skills import resume
            phase=self.state['mid_pending']['phase']
            if resume(self,page):
                if (self.state.get('mid_pending') or {}).get('phase')!=phase:
                    self.visit_waits=0
                return self._acted()
        return NEXT_HANDLER
