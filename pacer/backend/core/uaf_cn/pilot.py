"""UAF's scenario adapter for the common CN portrait controller."""
from pathlib import Path
from ..career_runtime.portrait import PortraitCareer
from ..career_runtime.choices import tutorial_navigation, skip_button_state
from ..career_runtime.presentation import training_visible
from ..career_runtime.races import race_home
from .device import Hold, vivid
from ..career_runtime.screen import WaitRefresh
from .opening import (
    auto_plan_dismiss_action, borrow_list_visible, bright_green, evaluate_borrow_list_frame,
    final_trainee_matches, inheritance_summary_visible, normal_tab_action,
    parent_borrow_confirm_point, parent_rotation_opening_decision, ready_to_spend, setup_action,
)
from .policy import Policy, pending_conversion, ryoka_available
from .presets import ExistingDeck, deck_page
from .vision import Vision, clinic_point, in_summer_camp
from .training import Training,visible_uaf_home
from .turn_hooks import TurnHooks
from .events import Events
from .races import Races, due_race, meet_skip_button
from .finish import Finish

def home_visible(p):
    return visible_uaf_home(p)


def _needs_last_day_meet_rescue(route, state, turn, hud):
    meet = next((m for m in (23, 35, 47, 59, 71) if m >= turn), None)
    if meet is None:
        return False
    busy = set(route.get('goals') or ()) | {
        int(k) for k in (route.get('schedule') or {}) if type(k) is int or str(k).isdecimal()
    }
    free_days = sum(d not in busy for d in range(turn, meet + 1))
    if free_days != 1:
        return False
    cut = (meet // 12) * 10
    grid = state.get('tracked_grid')
    if (isinstance(grid, list) and len(grid) == 3
            and all(isinstance(r, list) and len(r) == 5 and None not in r for r in grid)):
        return sum(int(v) >= cut for r in grid for v in r) < 12
    totals = hud.get('totals')
    if isinstance(totals, list) and len(totals) == 3 and all(type(v) is int for v in totals):
        return sum(totals) < 15 * cut
    return False


class Pilot(TurnHooks,Training,Events,Races,Finish,ExistingDeck,PortraitCareer):
    scenario = 'uaf'
    home_visible = staticmethod(home_visible)
    ready_to_spend = staticmethod(ready_to_spend)
    def setup_action(self,p,plan,assets,state):
        if deck_page(p):
            return self.verified_deck_action(p)
        return setup_action(p,plan,assets,state)

    def __init__(self,plan,assets,log,device,*,fresh=False):
        policy=Policy(assets,plan)
        initial={'wins':[],'strategy_id':plan['strategy_id']}
        if fresh and plan.get('owned_ids'):
            from .adapter import _owned
            initial['owned_support_plan']=_owned(plan)
        vision=Vision([],Path(assets)/'cardDB.json')
        self.bind(plan,assets,log,device,policy,vision,fresh=fresh,initial=initial)
        pending = self.state.get('pending') or {}
        self._resumed_infirmary = (pending.get('turn') if not fresh and pending.get('action') == 'infirmary'
                                   else None)
        race = self.state.get('race') or {}
        self._resumed_race_menu = (not fresh and race.get('phase') in ('menu', 'ready')
                                   and not self.state.get('pending'))
        if self._resumed_race_menu and race.get('scroll', 0) != 0:
            self.save(race={**race, 'scroll': 0})
        self.restore_active_deck()

    def run_label(self):
        return 'UAF · '+self.plan['name']+' · '+self.policy.version+' · '+self.policy.strategy_id

    def _opening(self, p):
        if self.state.get('deck_inspection') or self.resume_open_formation(p):
            return self.inspect_deck_step(p)
        # Earlier builds could mistake the pre-start race-plan popup for
        # proof of a live career. Repair only an untouched turn-zero record
        # on this exact auto tab. Never clear a start or a spending receipt.
        st = self.state
        if (st.get('entered') and st.get('turn') == 0
                and not any(st.get(k) for k in ('entry_pending','spent_tp','opening','actions',
                                                'pending','finishing','done','refill_flow'))
                and normal_tab_action(p)):
            self.save(entered=False, verified_variant=None)
            self.log.event('restore-opening', message='仍在自主训练最终确认页，切回普通养成后重新核对')
        # A visible broadcast is still playing after the five-frame setup
        # timeout. Keep the original TP receipt until the first in-career page.
        if (st.get('entry_pending') and st.get('turn') == 0 and not self.in_career_screen(p)
                and not p.has('最终确认|选择剧本|协助卡编成|开始养成|^主页$|取消|购买|支付|确认执行|训练值不足|网络错误')):
            if p.has(r'SONONELFIE|艾尔菲频道|终于开赛'):
                self._intro_playing = True
            if getattr(self, '_intro_playing', False) or getattr(self, '_opening_skip_sent', False):
                if self.movie_skip(p):
                    return self._acted()
                return self._wait('等待 UAF 片头结束，已保留本局开局记录', 60, .4)
        return super()._opening(p)

    def in_career_screen(self, p):
        # The same plan dialog occurs before entry and in a live career.
        # Leave it to entry()/route(), never use it to infer entry.
        if auto_plan_dismiss_action(p) is not None:
            return False
        return bool(super().in_career_screen(p)
                    or self.recovery_screen(p)
                    or tutorial_navigation(p)
                    or training_visible(p)
                    or (p.has('^竞技项目详情$', 0, 120) and p.has('关闭', 1120))
                    or (p.has('^商量$', 0, 112) and p.has('可商量次数'))
                    or (p.has('可商量|次商量') and p.point('^关闭$', 775, 1010, 246, 480) is not None)
                    or p.has('^外出确认$|^休息确认$')
                    or (p.has('^外出$', 250, 424, 220, 540) and p.has('事件进度|都留岐[凉涼]花'))
                    or p.has('医务室确认|保健室确认|是否前往医务室|是否去医务室')
                    or p.has('选项效果|^选项$'))

    def _recover_sibling_deck(self):
        import json
        parent = self.log.root.parent
        port = self.dev.serial.rsplit(':', 1)[-1]
        prefix = f'{port}-'
        candidates = []
        for sibling in parent.glob(f'{prefix}*'):
            if sibling == self.log.root or not sibling.is_dir():
                continue
            state_file = sibling / 'state.json'
            if not state_file.is_file():
                continue
            try:
                mtime = state_file.stat().st_mtime
                st = json.loads(state_file.read_bytes())
            except Exception:
                continue
            if st.get('scenario') != 'uaf':
                continue
            deck = st.get('locked_deck')
            if not isinstance(deck, list) or len(deck) != 6:
                continue
            valid = True
            parsed = []
            for item in deck:
                if not isinstance(item, dict):
                    valid = False
                    break
                cid = item.get('card_id')
                lb = item.get('limit_break')
                if (str(cid) not in self.policy.forecast.cards
                        or type(lb) is not int or not 0 <= lb <= 4):
                    valid = False
                    break
                parsed.append(dict(card_id=int(cid), limit_break=lb))
            if not valid:
                continue
            if self.plan.get('owned_ids'):
                if [c['card_id'] for c in parsed[:5]] != [int(x) for x in self.plan['owned_ids']]:
                    continue
            if self.plan.get('borrow_card_id'):
                if parsed[5]['card_id'] != int(self.plan['borrow_card_id']):
                    continue
            candidates.append((mtime, st, parsed))
        candidates.sort(key=lambda item: item[0], reverse=True)
        for match_mode in (0, 1):
            for _, st, parsed in candidates:
                variant = st.get('verified_variant')
                if match_mode == 0 and variant != self.plan['uma_id']:
                    continue
                if match_mode == 1 and variant is not None:
                    continue
                return st, parsed
        return None, None

    def adopt_active_career(self, p):
        from ..career_runtime.takeover import picker_page, portrait_scene
        if portrait_scene(self,p)['state'] == 'finish':
            if picker_page(p):
                self.save(turn=self.final_turn, adopted_terminal=True, entered=True, entry_pending=False)
                return True
            self.save(turn=self.final_turn, adopted_terminal=True)
        if self.state.get('locked_deck'):
            self.bind_team(self.state['locked_deck'])
            if self.state.get('turn') == 0 and self.recovery_screen(p):
                self._align_resume = True
            self.save(entered=True, entry_pending=False, verified_variant=self.plan['uma_id'])
            self.log.event('entered', message='已识别局内画面，直接接管当前 UAF 育成')
            return True
        if self.plan.get('owned_ids') and len(self.plan['owned_ids']) == 5 and self.plan.get('borrow_card_id'):
            team = []
            for idx, cid in enumerate([*self.plan['owned_ids'], self.plan['borrow_card_id']]):
                meta = self.policy.forecast.cards.get(str(cid))
                if not meta:
                    raise Hold(f'方案支援卡 {cid} 尚未收录，无法直接接管局内进度')
                max_filled = next((lb for lb in range(4, -1, -1) if meta['cardValue'][lb].get('filled')), 0)
                lb = max(self.plan.get('borrow_min_break', 0), max_filled) if idx == 5 else max_filled
                team.append(dict(card_id=int(cid), limit_break=lb))
            self.bind_team(team)
            if self.state.get('turn') == 0 and self.recovery_screen(p):
                self._align_resume = True
            self.save(locked_deck=team, checked_deck=True, check_active_deck="plan", verified_variant=self.plan['uma_id'],
                      entered=True, entry_pending=False)
            self.log.event('entered', message='已按方案配卡接管当前 UAF 局内进度')
            return True
        # A sibling can identify the six cards, never the current career.
        # A real resume already owns state.json and takes the locked_deck path.
        _, deck = self._recover_sibling_deck()
        if deck is not None:
            self.bind_team(deck)
            if self.state.get('turn') == 0 and self.recovery_screen(p):
                self._align_resume = True
            self.save(locked_deck=deck, checked_deck=True, check_active_deck="history", verified_variant=self.plan['uma_id'],
                      entered=True, entry_pending=False)
            self.log.event('entered', message='已沿用本机最近核对的六张支援卡，本局进度独立记录')
            return True
        # Current preview gains already contain the real deck bonuses.
        # Do not invent card identities, break levels or friendship values.
        self.plan = dict(self.plan, deck=[])
        if self.state.get('turn') == 0 and self.recovery_screen(p):
            self._align_resume = True
        self.save(entered=True, entry_pending=False, observed_only=True)
        self.log.event('entered', message='已从局内接管，未读取六张支援卡，按当前训练预览和失败率继续')
        return True

    def movie_skip(self, p):
        if p.has('跳过确认'):
            return super().movie_skip(p)
        # The opening movie has the same double-triangle icon as UAF meets.
        # It can sit left of the generic movie hotspot. A plain white patch
        # or the toolbar on a setup screen is not a skip control.
        st = self.state
        inside_intro = (st.get('entered') and st.get('turn') == 0
                        and p.has(r'SONONELFIE|U\.A\.F\.|都留岐凉花'))
        if (not (st.get('entry_pending') or inside_intro) or st.get('refill_flow')
                or st.get('turn') != 0 or st.get('pending') or st.get('actions')
                or p.has('取消|确认|购买|支付|返回|主页|养成!|下载|加载|训练值不足|选择剧本|选项效果')):
            return False
        button = meet_skip_button(p.im, center_x=653, tolerance=18)
        if not button or getattr(self, '_opening_skip_sent', False):
            return False
        self._opening_skip_sent = True
        self.tap('film-control',button,limit=1)
        self.log.wait(.4)
        return True

    def entry(self,p,allow_start=False):
        if auto_act := auto_plan_dismiss_action(p):
            if self.state.get('entry_pending'):
                self.save(entered=True, entry_pending=False)
                self.log.event('entered', message='已识别局内画面，直接接管当前 UAF 育成')
            self.tap('setup-' + auto_act[0], auto_act[1], limit=3)
            self.log.wait(0.55)
            return True
        # After the one real start input, the outgoing deck and lobby are
        # briefly superimposed. Keep the pending receipt and only reobserve.
        if (self.state.get('entry_pending') and self.state.get('turn') == 0
                and self.state.get('checked_deck') and self.state.get('spent_tp') in (15, 30)
                and not self.state.get('refill_flow') and getattr(self,'idle',0) < 5
                and p.has('最终确认|选择剧本|协助卡编成|开始养成|^主页$')
                and not p.has('确认执行|余额不足|购买|支付|训练值不足|回复训练值|网络错误')):
            return None
        if not self.state.get('entry_pending'):
            pre = setup_action(p, self.plan, self.assets, self.state)
            if pre and pre[0] in ('cancel-auto-plan', 'close-auto-plan', 'switch-normal-career'):
                self.tap('setup-' + pre[0], pre[1], limit=3)
                self.log.wait(0.55)
                return True
            if pos := parent_borrow_confirm_point(p, self.plan, self.state):
                self.log.event('parent-borrow-confirm', message='确认借用已核对的好友种马。')
                self.tap('parent-borrow-confirm', pos, limit=2)
                self.log.wait(0.55)
                return True
            if self.plan.get('parent_rotation') and borrow_list_visible(p):
                obs = evaluate_borrow_list_frame(p, self.plan, self.state)
                if obs:
                    self.save(parent_rotation_state=self.state.get('parent_rotation_state'))
                    if obs['action'] == 'wait':
                        return self._wait(obs.get('message') or '借用列表加载中，暂不切换方案', 12, 0.5)
                    if obs['action'] == 'switch_tab':
                        self.save(parent_list_scrolls=0, parent_list_last_sig=None)
                        self.tap('parent-tab-' + obs.get('tab', 'other'), obs['point'], limit=3)
                        self.log.wait(0.55)
                        return True
                    if obs['action'] == 'toggle_factors_off':
                        self.tap('parent-toggle-factors', obs['point'], limit=3)
                        self.log.wait(0.55)
                        return True
                    if obs['action'] == 'scroll_parent_list':
                        self.save(parent_list_scrolls=int(self.state.get('parent_list_scrolls') or 0) + 1,
                                  parent_list_last_sig=obs.get('sig'),
                                  parent_fallback_card_tapped=False,
                                  parent_borrow_card_tapped=False,
                                  parent_borrow_tried_points=[])
                        self.dev.swipe('parent-list-scroll', *obs['gesture'])
                        self.log.wait(0.65)
                        return True
                    if obs['action'] == 'probe_borrow_card':
                        if obs.get('tried_key') is not None:
                            tried = list(self.state.get('parent_borrow_tried_points') or [])
                            if obs['tried_key'] not in tried:
                                tried.append(obs['tried_key'])
                            self.save(parent_borrow_probed=True,
                                      parent_borrow_tried_points=tried,
                                      parent_borrow_card_tapped=True)
                        else:
                            self.save(parent_borrow_probed=True)
                        self.tap('parent-probe-borrow', obs['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if obs['action'] == 'select_parent_card':
                        self.save(parent_fallback_card_tapped=True)
                        self.tap('parent-select-card', obs['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if obs['action'] == 'confirm_parent_card':
                        is_left = (obs.get('slot') == 'left' or self.state.get('parent_picking_slot') == 'left')
                        if is_left:
                            self.save(parent_picking_slot=None,
                                      parent_fallback_card_tapped=False,
                                      parent_borrow_card_tapped=False,
                                      parent_borrow_tried_points=[],
                                      parent_list_scrolls=0,
                                      parent_list_last_sig=None)
                        else:
                            rot_cfg = self.plan.get('parent_rotation') or {}
                            rot_st = dict(self.state.get('parent_rotation_state') or {})
                            rot_st['last_verified_role'] = ('fallback' if (rot_cfg.get('mode') == 'own_only' or rot_st.get('active_role') == 'fallback') else 'primary')
                            self.save(parent_picking_slot=None,
                                      parent_fallback_card_tapped=False,
                                      parent_borrow_card_tapped=False,
                                      parent_borrow_tried_points=[],
                                      parent_list_scrolls=0,
                                      parent_list_last_sig=None,
                                      parent_rotation_state=rot_st,
                                      parent_rotation_match='matched')
                        self.tap('parent-confirm-card', obs['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if obs['action'] == 'use_fallback':
                        self.save(active_parent_selection=obs['selection'],
                                  parent_rotation_match=None,
                                  parent_fallback_card_tapped=False,
                                  parent_borrow_card_tapped=False,
                                  parent_borrow_tried_points=[],
                                  parent_list_scrolls=0,
                                  parent_list_last_sig=None)
                        self.log.event('parent-rotation', reason=obs['reason'],
                                       message=obs.get('message') or '已切换到双自出备用方案。')
                        return True
                    if obs['action'] == 'wait_refresh':
                        self.log.event('parent-rotation', reason=obs.get('reason', 'exhausted_wait_refresh'),
                                       message=obs.get('message') or '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。')
                        raise WaitRefresh(
                            obs.get('message') or '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。',
                            rotation_state=self.state.get('parent_rotation_state'),
                        )
                    if obs['action'] == 'candidate_matched':
                        rot_cfg = self.plan.get('parent_rotation') or {}
                        rot_st = dict(self.state.get('parent_rotation_state') or {})
                        rot_st['last_verified_role'] = ('fallback' if (rot_cfg.get('mode') == 'own_only' or rot_st.get('active_role') == 'fallback') else 'primary')
                        self.save(parent_rotation_match='matched',
                                  parent_rotation_state=rot_st,
                                  matched_borrow_index=obs.get('index'),
                                  parent_borrow_outcome=dict(used_borrow=True,
                                                             observed_remaining_before=obs.get('remaining')))
                        self.log.event('parent-rotation', reason=obs['reason'],
                                       message=obs.get('message') or '已在借用列表核对到目标好友种马。')
                        if obs.get('point'):
                            self.save(parent_borrow_card_tapped=True)
                            self.tap('parent-select-borrow', obs['point'], limit=2)
                            self.log.wait(0.55)
                            return True
                        raise Hold('已在借用列表核对到目标好友种马，但未能确认卡片坐标，请手动点选后继续。')
                    raise Hold(obs.get('message') or '已识别借用列表，待核对目标候选。')
            if self.plan.get('parent_rotation') and inheritance_summary_visible(p):
                rot = parent_rotation_opening_decision(p, self.plan, self.state)
                if rot:
                    if rot['action'] == 'open_slot1':
                        self.save(parent_picking_slot='left',
                                  parent_borrow_probed=False,
                                  parent_fallback_card_tapped=False,
                                  parent_borrow_card_tapped=False,
                                  parent_borrow_tried_points=[],
                                  parent_list_scrolls=0,
                                  parent_list_last_sig=None)
                        self.tap('parent-open-slot1', rot['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if rot['action'] == 'open_slot2':
                        self.save(parent_picking_slot='right',
                                  parent_borrow_probed=False,
                                  parent_fallback_card_tapped=False,
                                  parent_borrow_card_tapped=False,
                                  parent_borrow_tried_points=[],
                                  parent_list_scrolls=0,
                                  parent_list_last_sig=None)
                        self.tap('parent-open-slot2', rot['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if rot['action'] == 'continue':
                        from ..auto_trainer.parent_rotation import beijing_game_day
                        rot_state = self.state.get('parent_rotation_state') or {}
                        used_borrow = (rot_state.get('active_role') != 'fallback'
                                       and not self.state.get('active_parent_selection'))
                        day = beijing_game_day()
                        before = rot.get('remaining')
                        if before is None and rot_state.get('remaining_game_day') == day:
                            before = rot_state.get('last_observed_remaining')
                        self.save(parent_borrow_outcome=dict(
                            used_borrow=used_borrow,
                            borrow_day=day,
                            observed_remaining_before=before,
                            summary_sig=rot.get('summary_sig') if used_borrow else None,
                        ))
                        self.tap('parents', rot['point'], limit=2)
                        self.log.wait(0.55)
                        return True
                    if rot['action'] == 'use_fallback':
                        self.save(active_parent_selection=rot['selection'],
                                  parent_rotation_state=self.state.get('parent_rotation_state'),
                                  parent_rotation_match=None)
                        self.log.event('parent-rotation', reason=rot['reason'],
                                       message=rot.get('message') or '已切换到双自出备用方案。')
                        return True
                    if rot['action'] == 'wait_refresh':
                        self.save(parent_rotation_state=self.state.get('parent_rotation_state'))
                        self.log.event('parent-rotation', reason=rot.get('reason', 'exhausted_wait_refresh'),
                                       message=rot.get('message') or '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。')
                        raise WaitRefresh(
                            rot.get('message') or '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。',
                            rotation_state=self.state.get('parent_rotation_state'),
                        )
                    if rot['action'] == 'needs_verify_current' and rot.get('reason') == 'verify_existing_parent':
                        slot2_change = p.point('^更改$', 860, 922, 360, 720) or (530, 890)
                        self.save(parent_picking_slot='right',
                                  parent_borrow_probed=False,
                                  parent_fallback_card_tapped=False,
                                  parent_borrow_card_tapped=False,
                                  parent_borrow_tried_points=[],
                                  parent_list_scrolls=0,
                                  parent_list_last_sig=None)
                        self.tap('parent-verify-slot2', slot2_change, limit=2)
                        self.log.wait(0.55)
                        return True
                    raise Hold(rot.get('message') or '请核对亲代轮换设置后继续。')
        if not self.state.get('entry_pending') and p.has('最终确认', 0, 114):
            if self.state.get('verified_variant') != self.plan['uma_id'] and final_trainee_matches(p, self.plan):
                self.save(verified_variant=self.plan['uma_id'])
            if ((self.plan.get('select_variant') and self.state.get('verified_variant') != self.plan['uma_id'])
                    or not self.state.get('locked_deck') or not self.state.get('checked_deck')):
                cancel = p.point('^取消$', 1110, 1255, 60, 360) or (202, 1183)
                self.log.event('back-from-final', message='最终确认尚未完成角色或卡组锁卡，自动退回核对')
                self.tap('back-from-final', cancel, limit=2)
                self.log.wait(0.65)
                return True
        if self.plan.get('select_variant') and not self.state.get('entry_pending'):
            if p.has('选择养成优俊少女|选择育成优俊少女',105,219):
                from ..auto_trainer.ordinary_trainee_selection import OrdinaryTraineeSelection
                if not hasattr(self,'selector'):
                    bridge=Path(__file__).resolve().parents[2]/'bridges/skills/backend'
                    self.selector=OrdinaryTraineeSelection(str(self.plan['uma_id']),bridge)
                candidate_path = (self.log.stage_trainee_candidate(p.im)
                                  if hasattr(self.log, 'stage_trainee_candidate')
                                  else (self.log.shots / self.log.shot(p.im, 'trainee-candidate')))
                result = self.selector.analyze(candidate_path, p.im, p.info.get('tokens', []))
                if not result or result['state']=='unknown':
                    raise Hold('当前列表未核实指定马娘和衣装，未继续开局')
                kind=result['state']
                if kind=='wait':
                    self.log.wait(.4)
                    return True
                if kind=='continue_trainee':
                    if result['trainee_observation'].get('selected_variant')!=str(self.plan['uma_id']):
                        raise Hold('选择的衣装不一致')
                    self.save(verified_variant=self.plan['uma_id'])
                    self.log.shot(p.im,'trainee')
                elif kind not in ('inspect_trainee','scroll_trainees'):
                    raise Hold('选人指令未识别')
                where=(*result['gesture'],result['duration_ms']) if result.get('gesture') else result['center']
                self.tap(kind,where,limit=36 if kind=='scroll_trainees' else 12)
                self.selector.submitted(result)
                self.log.wait(.56)
                return True
            if p.has('最终确认',0,114) and (self.state.get('verified_variant')!=self.plan['uma_id'] or not self.state.get('locked_deck')):
                raise Hold('缺少本局角色及衣装确认，未开局')
        return super().entry(p,allow_start)

    def before_settlement(self,state,action,observed_turn):
        # The confirmed next date closes the preceding colour-change receipt.
        # Do not infer whether a consult succeeded from its estimated costs.
        state.pop('conversion', None)
        state.pop('maiden_check_turn', None)
        prior = self.state.get('race') or {}
        if (prior.get('check_maiden') and prior.get('phase') == 'ranked'
                and prior.get('turn') == observed_turn - 1):
            state['maiden_check_turn'] = observed_turn
        if (prior.get('pt_extra') and prior.get('turn') == observed_turn - 1):
            state['last_pt_extra_race_turn'] = prior['turn']
            rid = prior.get('pt_race_id')
            if rid:
                ran = list(state.get('pt_races_run') or [])
                if rid not in ran:
                    ran.append(rid)
                state['pt_races_run'] = ran
        if action['action']=='ryoka_outing':
            state.pop('outing_confirmed_turn',None)
            nxt=state.pop('outing_next')
            state['outings']=nxt
            if nxt==3:
                state['bad_skin']=False
        elif action['action']=='infirmary':
            state['bad_skin']=False

    def story(self,p):
        text = getattr(p, 'text', '') or ''
        cur_tracker = self.state.get('hint_tracker')
        if ('启发等级提升了' in text) or (isinstance(cur_tracker, dict) and cur_tracker.get('active_popup_id')):
            from ..auto_trainer.mid_skill_triggers import observe_hint_frame
            from ..auto_trainer.skill_schedule import has_event_triggers
            if has_event_triggers(self.plan.get('mid_skill_learning')):
                tracker, added, changed = observe_hint_frame(
                    cur_tracker,
                    run_id=self.log.root.name,
                    turn=self.state.get('turn'),
                    text=text,
                )
                if added or changed:
                    self.save(hint_tracker=tracker)
        if self.movie_skip(p):
            return True
        if p.has('^帮助$',1130,1276,476) and (pos:=p.point('^关闭$',1110,1260,180,480)):
            self.tap('tutorial-help-close',pos)
            return True
        if p.has('可商量|次商量') and (pos:=p.point('^关闭$',775,1010,246,480)):
            self.tap('consult-grant',pos)
            return True
        if p.has('^获得歌曲$|^获得乐曲$|^解锁歌曲$', 80, 480) and (pos := p.point('^关闭$', 700, 1190, 220, 500)):
            self.tap('song-unlock-close', pos)
            return True
        if p.has('缩短事件设置') and p.has('缩短所有事件'):
            if vivid(p.im, (42,555,94,610),25,81)<.087:
                self.tap('shorten-all',p.point('^缩短所有事件'))
            elif bright_green(p.im,360,920):
                self.tap('shorten-ok',(360,920))
            else:
                return False
            return True
        if (p.has('上一页|上页',1130,1270,0,220) or
                p.has('可商量|商量次数|训练内容每回合|竞技等级|竞技训练|热情[进迸]发') and p.has('关闭',856)):
            if pos:=p.point('^继续$|下一页',1130):
                self.tap('tutorial-next',pos,limit=10)
                return True
            if pos:=p.point('^关闭$',886):
                self.tap('tutorial-close',pos)
                return True
        if p.has('选项效果|^选项$'):
            return False
        if p.has('继承完毕|觉醒等级提升|技能点数提升|友情槽|体力回复|干劲|牵绊|提升了|降低了|减少了|触发了|消除状态|启发等级|外出后|体力恢复|训练员|优俊少女|热情高涨|友情训练|训练效果|本局目标|引发|获得了|共创') or p.has('^养成$|^训练$|U.A.F',0,100):
            if (p.has('跳过|缩短版|记录',1190)
                    and not p.has('^返回$|^确定$|^决定$|^取消$|^参赛$|^结束$|^比赛$|^训练$|^实战$|^继续$|^获得!?$',895)
                    and not p.has('大赛期待[值位]|大赛结束|大赛成绩|结果详情|选拔赛第[123]轮')
                    and not p.has('商量内容确认|休息确认|外出确认|医务室确认|保健室确认|调查|因子选择|养成结束确认')):
                # Upgrade single/off 跳过 to double-arrow (▶▶), and never tap (234,1247) while already ▶▶!
                skip_state = skip_button_state(p.im)
                if skip_state == 'single' or (skip_state == 'off' and p.has('跳过|缩短版|记录', 1190, 1279, 165, 620)):
                    self.unchanged_story = 0
                    self.tap('skip-to-double', (256, 1248), limit=4)
                    self.log.wait(.25)
                    return True
                signature = tuple(s for s, x, y in p.labels if 210 < y < 1160)
                if getattr(self, 'last_story', None) == signature:
                    from ..career_runtime.stalls import NavigationLimit, may_nudge_story, story_reward
                    self.unchanged_story += 1
                    if self.unchanged_story > 9:
                        if getattr(self, '_stall_watch', None) is not None and story_reward(p):
                            raise NavigationLimit('剧情画面没有推进，保留现场')
                        raise Hold('剧情画面没有推进，保留现场')
                    # The next home grid can appear between capture and tap.
                    # Keep the nudge over the character, clear of both rows of actions.
                    if self.unchanged_story in (3, 6) and may_nudge_story(p):
                        self.tap(f'story-nudge-{self.unchanged_story}', (360, 600), limit=2)
                    self.log.wait(.24)
                    return True
                self.last_story = signature
                self.unchanged_story = 0
                self.log.wait(.20)
                return True
        return False

    def _active_turn(self,p):
        # Acknowledging a consecutive-race warning briefly reveals the old
        # training HUD before the race menu paints. Do not open it twice or
        # start a six-frame HUD scan across the transition.
        race=self.state.get('race') or {}
        if (race.get('phase') in ('menu','ready') and race.get('turn')==self.state.get('turn')
                and not self.state.get('pending')
                and not getattr(self, '_align_resume', False)
                and not getattr(self, '_resumed_race_menu', False)):
            if p.has('赛事一览|比赛一览|赛事列表|赛事选择',0,96):
                from ..career_runtime.flow import NEXT_HANDLER
                return NEXT_HANDLER
            if ((race.get('streak_ack') and p.has('^连续参赛$',280,510))
                    or self.home_visible(p) or race_home(p)):
                if (race.get('phase')=='menu' and not race.get('streak_ack')
                        and getattr(self,'idle',0) in (6,13)
                        and (self.home_visible(p) or race_home(p))
                        and not p.has('连续参赛|取消|确认|确定|赛事一览|比赛一览|赛事列表|赛事选择')
                        and (pos:=p.point('^(赛事|比赛|出赛)$',1010,1203,356,710))):
                    self.tap('open-race-retry',pos,limit=2)
                return self._wait('等待赛事列表加载，已保留选赛进度',20,.35)
        return super()._active_turn(p)

    def advance(self,turn):
        super().advance(turn)
        resumed=self.state.get('resumed_meet')
        if resumed and self.state['turn']==turn:
            from .vision import CLOCKS
            wins=resumed.get('wins')
            values=list(self.state.get('wins',[]))
            if (turn in CLOCKS and CLOCKS.index(turn)==len(values)
                    and type(wins) is int and 0<=wins<=15):
                values.append(wins)
                self.log.event('meet-result',stage=len(values)-1,wins=wins,
                               message=f'已按当前日期接回第 {len(values)} 届大赛，获胜 {wins} 项')
            self.save(resumed_meet=None,wins=values)

    def home(self,p):
        p,hud=self.inspect_home(p)
        if hud is None:
            return False
        if (isinstance(hud.get('stats'), list) and len(hud['stats']) >= 5
                and all(type(x) is int for x in hud['stats'][:5])):
            self.save(stats=list(hud['stats'][:5]))
        turn=hud['turn']
        self.advance(turn)
        # A resumed, unsubmitted selection may already have been left manually.
        if getattr(self, '_resumed_race_menu', False):
            self._resumed_race_menu = False
            stale_race = self.state.get('race') or {}
            if (stale_race.get('phase') in ('menu', 'ready')
                    and not self.state.get('pending') and not hud['race_day']):
                self.save(race=None)
        # Older clients clicked outside the summer button. A grey clinic on
        # the original camp home cannot have consumed the pending action.
        pending = self.state.get('pending') or {}
        if (getattr(self, '_resumed_infirmary', None) == turn and in_summer_camp(turn)
                and pending.get('turn') == turn and pending.get('action') == 'infirmary'
                and hud.get('clinic_bright') is False and not hud.get('race_day')
                and p.has('医务室|保健室', 1100, 1200, 120, 237)):
            self.save(pending=None, pending_grid=None, bad_skin=False)
            self._resumed_infirmary = None
            self.log.event('clinic-recovered', turn=turn, message='合宿医务室不可用，已从原回合恢复，未消耗回合')
        if self.state.get('pending'):
            self.log.wait(.7)
            return False
        from .quota_race import remember_fan_objective, evaluate_proactive_quota_race
        self._fan_cancel_waits = None
        self._fan_menu_sent = False
        observed_fans = remember_fan_objective(p, self.plan, self.state, hud)
        if observed_fans and observed_fans != self.state.get('fan_objective'):
            self.save(fan_objective=observed_fans)
            if observed_fans['complete']:
                self.log.event('fan-goal-met', turn=turn, message='粉丝目标已达成，不再主动补粉')
        if self.state.get('outing_requested') == turn:
            return self._wait_outing_transition()
        self.log.shot(p.im,f'home-{turn:02d}')
        if self.state.get('race') or hud['race_day']:
            raise Hold('参赛页面尚未确认，请检查当前赛程')
        if turn in self.state.get('uaf_fixed',self.plan['goals']):
            # Do not turn a genuine target race into a training action.
            if (turn not in self.plan.get('branch_days',[]) or not p.has('^训练$',970,1065,250,465)):
                raise Hold('请核对角色目标比赛日')
            self.save(uaf_fixed=[x for x in self.state.get('uaf_fixed',self.plan['goals']) if x!=turn],
                      uaf_schedule=self.state.get('uaf_schedule',self.plan['schedule']))
        if self.start_deck_inspection(p, turn):
            return True
        if self.before_action(p,turn,hud):
            return True
        route=self.plan
        if 'uaf_fixed' in self.state:
            route=dict(route,goals=self.state['uaf_fixed'],schedule=self.state['uaf_schedule'])
        # Losing the debut can still complete the "participate" goal.
        # React to the current locked eligibility, not to a predicted result.
        from ..auto_trainer.larc_first_win import first_win_required
        required = first_win_required(''.join(s for s,_,y in p.labels if y<152))
        badge = p.has('^零胜$|^未胜$',688,832,25,192)
        rescue = (self.plan.get('race_retry') or {}).get('rescue_maiden') is True
        inspect = (required or badge or self.state.get('maiden_check_turn')==turn)
        already_won = p.has('^[1-9][0-9]*胜$|^首胜$',688,832,25,192)
        if 12 <= turn < 72 and not already_won and ((required and badge) or (rescue and inspect)):
            scheduled = due_race(route,hud,p)
            if rescue:
                self.log.event('maiden-required',turn=turn,blocked=scheduled,
                               message='尚未首胜，优先核对本回合推荐零胜战的参赛资格和适性')
                self.open_race(p,turn,'零胜战')
                return True
            if scheduled:
                raise Hold('尚未取得首胜，无法报名'+scheduled+'。请先完成零胜战，再核对粉丝要求')
        # A conditional fan race is visible in the preview and in future W2 menus.
        # Never skip an explicitly selected race merely because a goal is complete.
        if route.get('fan_race') and route['schedule'].get(str(turn))==route['fan_race']:
            if (observed_fans and observed_fans['complete']) or p.has('目标达成|条件已达成|目标已达成',45,139):
                updated=dict(route['schedule'])
                updated.pop(str(turn))
                self.save(uaf_schedule=updated,uaf_fixed=list(route['goals']))
                route=dict(route,schedule=updated)
                self.log.event('fan-goal-met',turn=turn,message='粉丝目标已达成，取消本次建议补赛')
            elif not p.has('粉丝',45,139):
                self.log.event('fan-goal-unreadable', turn=turn, message='目标栏暂未读全，保留已排补赛')
        race=due_race(route,hud,p)
        if self.state.get('fan_check_after') is not None and turn>self.state['fan_check_after']:
            from .quota_race import followup_needs_list
            self.save(fan_check_after=None)
            if not race and followup_needs_list(p, self.plan, self.state, hud):
                if pos:=p.point('^(赛事|比赛|出赛)$',1010,1203,356,710):
                    self.save(fan_search=dict(turn=turn,reason='followup_no_graded_cover'))
                    self.tap('fan-race-menu',pos,limit=3)
                    self.log.wait(.55)
                    return True
        if race:
            self.open_race(p,turn,race)
            return True
        if hud.get('clinic_bright'):
            if (self.state.get('outings', 0) == 2 and ryoka_available(self.state, hud)
                    and p.has('^外出$', 1090, 1210, 185, 365)):
                self.log.event('decision', turn=turn, raw='ryoka_outing', chosen='ryoka_outing',
                               message=f"第 {turn+1} 回合 · {hud['date']} · 体力 {hud['vital']} · ryoka_outing（负面状态优先凉花第 3 次外出治疗）")
                self.save(bad_skin=True, outing_requested=turn)
                self._outing_waits=0
                self.tap('outing-menu', (279, 1122))
                return True
            mood_now = hud.get('mood') or self.state.get('mood') or 5
            if (turn < 66 or mood_now <= 2) and not _needs_last_day_meet_rescue(route, self.state, turn, hud):
                self.log.event('decision', turn=turn, raw='infirmary', chosen='infirmary',
                               message=f"第 {turn+1} 回合 · {hud['date']} · 体力 {hud['vital']} · infirmary")
                self.save(bad_skin=True)
                self.mark_action(turn, 'infirmary', next_grid=self.state.get('tracked_grid'))
                self.tap('infirmary', clinic_point(turn))
                return True
        elif self.state.get('bad_skin'):
            self.save(bad_skin=False)
        entry,current=self.observe(hud)
        meet_rescue = _needs_last_day_meet_rescue(route, self.state, turn, hud)
        audit = {}
        qdec = evaluate_proactive_quota_race(
            p, self.plan, self.state, hud, entry,
            last_day_meet_rescue=meet_rescue, audit=audit,
        )
        if audit:
            reason = (qdec or {}).get('reason') or ('keep_training' if audit['today_eligible'] else 'no_graded_race_today')
            days = '、'.join(f"T{x['turn']} {x['name']}" for x in audit['windows']) or '无已核实窗口'
            self.log.event('fan-quota', **audit, reason=reason,
                           message=f"粉丝差 {audit['gap']} 人 · {days} · "+('准备补赛' if qdec else '保留原决策'))
        if qdec and qdec.get('run'):
            q = qdec['quota']
            rname = (qdec['race'] or {}).get('name_zh_cn')
            label = f"粉丝差 {q['gap']} 人" if q['kind'] == 'fan' else f"战绩差 {q['need_races']} 场"
            tag = '保底必跑' if qdec['urgency'] == 'deadline' else '烂回合提前补赛'
            self.log.event(
                'proactive-quota-race', turn=turn, quota_kind=q['kind'], urgency=qdec['urgency'],
                slack=qdec['slack'], eligible_left=qdec['eligible_left'], race=rname, reason=qdec['reason'],
                message=f"第 {turn+1} 回合 · {label} · {tag}（余量 {qdec['slack']}，{rname or '核实可报赛事'}）",
            )
            self.tap('leave-train', (83, 1230))
            home_p = self.page(.49)
            for retry in range(8):
                if home_p.has('使用道具|购买|支付|训练值不足'):
                    raise Hold('切回育成主页时出现消费弹窗，未重复操作')
                if visible_uaf_home(home_p):
                    break
                if retry == 7:
                    self.save(quota_race_skipped_turn=turn)
                    return True
                home_p = self.page(.32)
            if pos := home_p.point('^(赛事|比赛|出赛)$', 1010, 1203, 356, 710):
                self.save(fan_search=dict(
                    turn=turn, proactive=True, gap=q.get('gap'),
                    placement=q.get('placement'), preferred_race=rname, reason=qdec['reason'],
                    future_covers=audit.get('future_covers',False),
                ))
                self.tap('fan-race-menu', pos, limit=3)
                self.log.wait(.55)
                return True
            self.save(quota_race_skipped_turn=turn)
            return True
        pt_quote = ((entry.get('decision') or {}).get('scores') or {}).get('race')
        if (isinstance(pt_quote, dict) and pt_quote.get('id')
                and not meet_rescue and self.state.get('pt_race_skipped_turn') != turn):
            from .plan import race_map
            row = race_map().get(pt_quote['id'])
            if row:
                rname = row[1]['name_zh_cn']
                self.log.event(
                    'pt-extra-race', turn=turn, race_id=pt_quote['id'], grade=pt_quote.get('grade'),
                    race=rname, expected_cash=pt_quote.get('expected_cash'), edge=pt_quote.get('edge'),
                    message=f"第 {turn+1} 回合 · Pt 优先加赛 · {pt_quote.get('grade','')} {rname}（预期收益 {pt_quote.get('expected_cash')}，优势 {pt_quote.get('edge')}）",
                )
                self.tap('leave-train', (83, 1230))
                home_p = self.page(.49)
                for retry in range(8):
                    if home_p.has('使用道具|购买|支付|训练值不足'):
                        raise Hold('切回育成主页时出现消费弹窗，未重复操作')
                    if visible_uaf_home(home_p):
                        break
                    if retry == 7:
                        self.save(pt_race_skipped_turn=turn)
                        return True
                    home_p = self.page(.32)
                if pos := home_p.point('^(赛事|比赛|出赛)$', 1010, 1203, 356, 710):
                    self.save(fan_search=dict(
                        turn=turn, proactive=True, pt_extra=True,
                        preferred_race=rname, race_id=pt_quote['id'],
                    ))
                    self.tap('fan-race-menu', pos, limit=3)
                    self.log.wait(.55)
                    return True
                self.save(pt_race_skipped_turn=turn)
                return True
        self.execute_choice(entry,current)
        return True

    def _wait_outing_transition(self):
        # The list can linger both before and after the confirmation fades.
        # Keep the single pending turn until its actual successor is observed.
        self._outing_waits=getattr(self,'_outing_waits',0)+1
        if self._outing_waits>30:
            raise Hold('凉花外出尚未切换画面，已保留本次选择，请核对后继续')
        self.log.wait(.45)
        return True

    def route(self,p):
        # These offers are ordinary story buttons but carry no skill or
        # attribute rewards. Use their visible label even during entry.
        tutorial = tutorial_navigation(p)
        if tutorial:
            action, point = tutorial
            if getattr(self, '_tutorial_choice', None) == action:
                self._tutorial_reads += 1
                if self._tutorial_reads % 4:
                    self.log.wait(.35)
                    return True
            else:
                self._tutorial_choice, self._tutorial_reads = action, 0
            self.tap(action, point)
            self.log.wait(.45)
            return True
        self._tutorial_choice = None
        if auto_act := auto_plan_dismiss_action(p):
            self.tap(auto_act[0], auto_act[1], limit=3)
            self.log.wait(0.45)
            return True
        if (self.state['turn'] in (29,30,53,54) and p.has('跳过|缩短版',1180) and
                (inherit:=p.point('^因子继承!?$',880,1150,224,480))):
            self.log.shot(p.im,'inherit')
            self.tap('inherit',inherit,limit=3)
            self.log.wait(.65)
            return True
        if self.state.get('outing_requested') is not None:
            from ..career_runtime.modals import dismiss_unowned_reversible_modal
            pending=self.state.get('pending') or {}
            turn = self.state['turn']
            requested = self.state['outing_requested']
            current = (type(requested) is int and requested == turn
                       and self.state.get('no_friend_outing_turn') != turn)
            selected = (current and pending.get('action') == 'ryoka_outing'
                        and type(pending.get('turn')) is int and pending['turn'] == turn)
            if p.has('^外出确认$'):
                # A fading confirmation can still expose the list underneath.
                if p.has('使用道具|购买|支付|训练值不足|宝石|萝卜'):
                    raise Hold('外出确认出现额外消耗，未执行')
                if not (p.has('是否外出') and p.has('消耗回合数') and bright_green(p.im,518,835)):
                    return self._wait_outing_transition()
                if not current or (pending and not selected):
                    raise Hold('外出确认与本回合请求不符，未确认')
                if not selected:
                    return dismiss_unowned_reversible_modal(self, p)
                if self.state.get('outing_confirmed_turn')==self.state['turn']:
                    return self._wait_outing_transition()
                node = self.state.get('outing_next')
                if type(node) is not int or not 1 <= node <= 5 or node != self.state.get('outings', 0)+1:
                    raise Hold('未确认当前回合选择的凉花外出节点')
                self.save(outing_confirmed_turn=self.state['turn'])
                self._outing_waits=0
                self.tap('outing-confirm',(518,835),limit=1)
                self.log.wait(.55)
                return True
            if p.has('^外出$',250,424,220,540) and p.has('事件进度|都留岐[凉涼]花'):
                if selected:
                    return self._wait_outing_transition()
                if pending or not current:
                    raise Hold('本回合没有可用的外出请求，未选择人物')
                fields = p.info.get('fields') or {}
                count = fields.get('凉花已完成次数')
                number = fields.get('凉花可选节点')
                ryoka = p.has('^都留岐[凉涼]花$', 365, 498)
                bad_list = (
                    type(count) is not int
                    or not 0 <= count < 5
                    or type(number) is not int
                    or number != count + 1
                    or not ryoka
                )
                if bad_list:
                    if cancel := p.point('^(取消|关闭)$', 960, 1265, 180, 540):
                        # A manual fifth outing can finish the chain between runs.
                        completed = self.state.get('outings', 0)
                        if type(count) is int and count == 5 and number is None and ryoka:
                            completed = 5
                        self.save(
                            outing_requested=None,
                            no_friend_outing_turn=self.state['turn'],
                            outings=completed, unlocked=completed > 0 or self.state.get('unlocked') is True,
                            **({'non_ryoka_friend': True}
                               if (not ryoka and self.state.get('observed_only') is True
                                   and not self.state.get('locked_deck')) else {}),
                        )
                        self.log.event(
                            'outing-list-fallback-cancel',
                            turn=self.state['turn'],
                            message='外出列表未见可用凉花节点，已自动取消并重算本回合',
                        )
                        self.tap('outing-list-cancel', cancel, limit=3)
                        self.log.wait(.55)
                        return True
                    if not ryoka:
                        raise Hold('外出首行不是都留岐凉花')
                    raise Hold('外出列表箭头和已完成次数不一致')
                if count != self.state.get('outings', 0):
                    self.save(outings=count)
                    self.log.event('outing-resync', turn=self.state['turn'], completed=count,
                                   message=f'外出进度已按本局列表同步，已完成 {count} 次')
                self.log.shot(p.im,f'ryoka-{number}')
                self._outing_waits=0
                self.state['outing_next']=number
                prev_grid = self.state.get('tracked_grid')
                next_grid = [[min(100, int(v) + 1) for v in row] for row in prev_grid] if prev_grid else None
                self.save(unlocked=True)
                self.mark_action(self.state['turn'], 'ryoka_outing', next_grid=next_grid)
                self.tap('select-ryoka',(311,450),limit=1)
                return True
        if self.meet_screen(p) or self.race_screen(p):
            return True
        if p.has('^商量$',0,112) and p.has('可商量次数') and not p.has('进行商量|商量内容确认') and not pending_conversion(self.state, self.state['turn']):
            self.tap('consult-dismiss',(200,1182))
            self.log.wait(.45)
            return True
        if training_visible(p) and not self.state.get('pending'):
            self.tap('preview-return',(81,1234))
            self.log.wait(.45)
            return True
        if p.has('^竞技项目详情$',0,120) and p.has('关闭',1120):
            self.tap('detail-return',(361,1184))
            self.log.wait(.45)
            return True
        if (self.state.get('pending') or {}).get('action')=='infirmary' and p.has('医务室确认|保健室确认|是否前往医务室|是否去医务室'):
            confirm_pos = (518, 835) if bright_green(p.im, 518, 835) else (
                pos if (pos := p.point('^确定$', 760, 990, 360, 680)) and bright_green(p.im, pos[0], pos[1]) else None
            )
            if confirm_pos is not None:
                if getattr(self, 'prev', None) in ('infirmary-confirm', 'infirmary-confirm-retry'):
                    self._infirmary_waits = getattr(self, '_infirmary_waits', 0) + 1
                    if self._infirmary_waits == 4:
                        self.tap('infirmary-confirm-retry', confirm_pos, limit=1)
                        self.log.wait(.55)
                        return True
                    if self._infirmary_waits > 8:
                        raise Hold('医务室已确认，尚未切换画面')
                    self.log.wait(.45)
                    return True
                self._infirmary_waits = 0
                self.save(bad_skin=False)
                self.tap('infirmary-confirm', confirm_pos, limit=1)
                self.log.wait(.55)
                return True
        pending = self.state.get('pending') or {}
        if (pending.get('action') == 'rest' and pending.get('turn') == self.state['turn']
                and p.has('休息确认|是否休息') and bright_green(p.im,518,835)):
            if pending.get('rest_confirmed'):
                # Let the original dialog fade. A reopened dialog is unowned.
                if getattr(self, 'prev', None) == 'rest-confirm' and getattr(self, '_rest_waits', 0) < 3:
                    self._rest_waits = getattr(self, '_rest_waits', 0) + 1
                    self.log.wait(.35)
                    return True
                return False
            self._rest_waits = 0
            self.save(pending={**pending, 'rest_confirmed': True})
            self.tap('rest-confirm',(518,835),limit=1)
            self.log.wait(.55)
            return True
        return False
