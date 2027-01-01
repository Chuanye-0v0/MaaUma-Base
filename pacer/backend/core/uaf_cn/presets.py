"""Read the six actual cards on the game deck page and lock them for one run."""
import re

import cv2
import numpy as np

from ..career_runtime.screen import Hold,bright_green
from ..career_runtime.support import deck_page
from ..auto_trainer import larc_deck_inspect as inspection

_BLOCK = '是否|确定|确认|取消|支付|消耗|充值|购买|登录|密码|验证码|重试|删除数据|账号转移'


def _formation_region(p):
    """Align only the read-only card parser. Tap coordinates stay on the original frame."""
    tokens = p.info.get('tokens', ())
    anchor = p.point('^(协助卡|支援卡)$', 530, 881, 24, 198)
    if not anchor or p.im.shape[:2] != (1280,720):
        return p.im, tokens
    # The inherited parents section changes height. Use the green section
    # bar at the label, excluding the text and the effects button.
    top = anchor[1]-28
    band = cv2.cvtColor(p.im[top:top+57,115:520],cv2.COLOR_BGR2HSV)
    green = cv2.inRange(band,(30,105,115),(65,255,255))
    rows = np.flatnonzero(np.count_nonzero(green,axis=1) >= 352)
    if not (17 <= len(rows) <= 32 and rows[0] <= 28 <= rows[-1]
            and rows[-1]-rows[0]+1 == len(rows)):
        return p.im, tokens
    # The shared parser expects the row of portraits 40 px below the bar.
    dy = top + int(rows[0]) + 40 - inspection._ART_Y0
    if abs(dy) <= 2:
        return p.im, tokens
    aligned = np.zeros_like(p.im)
    aligned[max(0,-dy):min(1280,1280-dy)] = p.im[max(0,dy):min(1280,1280+dy)]
    shifted = []
    for token in tokens:
        x,y,r,b = token['bbox']
        shifted.append(dict(token,bbox=[x,y-dy,r,b-dy]))
    return aligned, shifted


def confirmed_team(rows,plan,catalog):
    if len(rows)!=6:
        raise Hold('未读全六张支援卡，请停在编成页')
    team=[]
    for n,card in enumerate(rows):
        match=card.get('match') or {}
        cid=card.get('card_id')
        lb=card.get('limit_break')
        level=card.get('level')
        if not cid or match.get('status')!='matched' or card.get('slot')!=n:
            if n==5 and not plan.get('borrow_card_id'):
                raise Hold('请在游戏里选好好友卡，回到编成页后点继续')
            raise Hold(f'未认出第 {n+1} 张卡，请确认卡面可见后继续')
        meta=catalog.get(str(cid))
        if not meta:
            raise Hold(f'第 {n+1} 张卡尚未收录，未消耗训练值')
        if type(lb)is not int or not 0<=lb<=4 or not meta['cardValue'][lb].get('filled'):
            raise Hold(f'未能确认第 {n+1} 张卡的突破数')
        if n==5 and plan.get('borrow_card_id'):
            if (plan['borrow_card_id']!=cid or type(level)is not int
                    or level<plan['borrow_min_level'] or lb<plan['borrow_min_break']):
                raise Hold('好友卡与指定的卡片、等级或突破要求不符')
        team.append(dict(card_id=int(cid),limit_break=lb))
    if len({c['card_id']for c in team})!=6:
        raise Hold('存在重复识别的卡片，请检查当前编成')
    if plan.get('owned_ids') and [c['card_id'] for c in team[:5]]!=plan['owned_ids']:
        raise Hold('游戏卡组与方案指定的五张自有卡不一致，请核对后继续')
    return team


class ExistingDeck:
    def resume_open_formation(self, p):
        """An already open in-career formation is not the new-run deck picker."""
        st = self.state
        if (not p.has('^编成信息$',0,122) or not p.has('^(协助卡|支援卡)$',530,881)
                or not p.has('^关闭$',1100,1250,195,525)
                or not p.has(r'U\.?A\.?F|运动员闪耀时刻',96,205)
                or p.has(_BLOCK+'|开始养成|选择剧本|预约赛事')
                or any(st.get(k) for k in ('entry_pending','refill_flow','race','pending',
                                            'conversion','mid_pending','finishing','done','outing_requested'))):
            return False
        if not st.get('entered'):
            name=self.plan.get('name')
            if (st.get('turn') != 0 or st.get('actions') or not name
                    or not p.has('^'+re.escape(name)+'$',245,395,135,641)):
                return False
        self._formation_rows = {}
        self.save(deck_inspection=dict(turn=st['turn'],phase='formation',adopting=not st.get('entered')))
        return True

    def restore_active_deck(self):
        """A failed inspection belongs to a visit, not the rest of the career."""
        if self.state.get('locked_deck'):
            self.bind_team(self.state['locked_deck'])
        elif self.state.get('entered') or self.state.get('entry_pending'):
            self.eyes.matcher = None
            self.plan = dict(self.plan, deck=[])
            self.save(observed_only=True, deck_inspected=False)

    def bind_team(self,team):
        if not team or len(team)!=6:
            raise Hold('本局卡组没有完整记录')
        self.eyes.bind_deck([c['card_id'] for c in team],self.assets/'cardDB.json')
        self.plan=dict(self.plan,deck=team)

    def verified_deck_action(self,p):
        from ..auto_trainer.support_selection import read_deck_cards
        if not deck_page(p):
            return None
        rows=read_deck_cards(p.im,p.info['tokens'],self.eyes.engine)
        team=confirmed_team(rows,self.plan,self.policy.forecast.cards)
        if not bright_green(p.im,385,1080) or not p.has('开始养成',1020,1128):
            raise Hold('请确认编成页全部卡位和好友卡')
        self.bind_team(team)
        self.save(locked_deck=team)
        self.log.event('deck',deck=team,message='六张支援卡已核对，本局使用当前编成')
        return 'review-deck',(386,1080)

    def start_deck_inspection(self, p, turn):
        """Only after the active UAF home and its date have been verified."""
        st = self.state
        if (st.get('deck_inspected') or st.get('deck_inspection')
                or not (st.get('check_active_deck') or st.get('observed_only'))
                or not st.get('entered') or st.get('turn') != turn
                or any(st.get(k) for k in ('pending','entry_pending','mid_pending','finishing',
                                           'done','race','conversion','refill_flow','outing_requested'))
                or not self.home_visible(p) or p.has(_BLOCK)):
            return False
        point = inspection.home_menu_point(p.im)
        if point is None:
            return False
        self._formation_rows = {}
        self.save(deck_inspection={'turn': turn, 'phase': 'menu'})
        self.tap('inspect-deck-menu', point, limit=1)
        return True

    def _inspect_slots(self, p):
        """Adapt the in-career reader, never the pre-start '开始养成' action."""
        frame,tokens = _formation_region(p)
        data = inspection.parse_formation_info(frame, tokens=tokens, line_reader=self.eyes.ocr)
        rows = []
        conflicts = False
        previous = self.state.get('locked_deck') or []
        # Only reuse a complete observation of this slot from the same open
        # formation dialog. Never fill in a missing break from the plan/history.
        seen = getattr(self,'_formation_rows',{}) if self.state['deck_inspection'].get('read_once') else {}
        inconsistent = False
        for i, slot in enumerate(data['slots']):
            cid = slot.get('card_id')
            cid = int(cid) if str(cid).isdigit() else None
            match = slot.get('art_match') or {}
            lb = slot.get('limit_breaks')
            if i < len(previous) and cid and match.get('status') == 'matched':
                old = previous[i]
                conflicts |= cid != old['card_id'] or (lb is not None and lb != old['limit_break'])
            row = dict(slot=slot['slot'], card_id=cid, level=slot.get('level'),
                       limit_break=lb, match=match)
            prior = seen.get(i)
            identified = bool(cid and match.get('status') == 'matched')
            if slot['slot'] != i:
                inconsistent = True
            elif prior and ((identified and cid != prior['card_id'])
                            or (lb is not None and lb != prior['limit_break'])):
                inconsistent = True
            elif identified and type(lb) is int and 0 <= lb <= 4:
                seen[i] = row
            rows.append(seen.get(i,row))
        self._formation_rows = seen
        if inconsistent:
            return None, True
        try:
            # The current game's formation, not a new-career deck request, is
            # authoritative. Reject ambiguous IDs, duplicate cards and unknown LB.
            return confirmed_team(rows, {}, self.policy.forecast.cards), conflicts
        except Hold:
            return None, conflicts

    def inspect_deck_step(self, p):
        """Continue a bounded modal visit; commit the deck only on the same home."""
        visit = self.state['deck_inspection']
        turn, phase = visit['turn'], visit['phase']
        if self.state['turn'] != turn or p.has(_BLOCK):
            raise Hold('编成信息核对中断，请返回原局育成主页继续')
        page = inspection.classify_page(p.im, p.text)
        if page == 'career_menu':
            close = p.point('^关闭$', 830, 1030, 195, 525)
            if phase == 'menu':
                target = p.point('^编成信息$', 410, 860, 40, 680)
                if target and close:
                    self.save(deck_inspection={**visit, 'phase': 'formation'})
                    self.tap('inspect-deck-formation', target, limit=1)
                    return self._acted()
            # If a label or transition is missing, leave via a verified close
            # instead of guessing where a menu item is.
            if close and (phase == 'closing' or (phase in ('menu','formation') and self.idle >= 5)):
                self.save(deck_inspection={**visit, 'phase':'return'})
                self.tap('inspect-deck-close-menu', close, limit=1)
                return self._acted()
        elif page == 'formation_info':
            close = p.point('^关闭$', 1100, 1250, 195, 525)
            if phase in ('menu','formation') and close:
                team, conflicts = self._inspect_slots(p)
                if not team and not visit.get('read_once'):
                    self.save(deck_inspection={**visit, 'read_once': True})
                    return self._wait('等待编成信息显示', 10, .25)
                if not team:
                    # In the normal low-storage mode only error shots survive
                    # the short rolling buffer. Keep the unresolved formation.
                    frame = self.log.shot(p.im, f'deck-read-failed-{turn:02d}')
                    missing = [i+1 for i in range(6) if i not in self._formation_rows]
                    self.log.event('deck-incomplete', turn=turn, missing_slots=missing,
                                   conflicts=conflicts, frame=frame,
                                   message='编成信息未核实，按本局可见信息继续')
                self._formation_rows = {}
                self.save(deck_inspection={**visit, 'phase':'closing', 'team':team, 'conflicts':conflicts})
                self.tap('inspect-deck-close', close, limit=1)
                return self._acted()
        elif self.home_visible(p) and (phase in ('closing','return') or self.idle >= 4):
            if visit.get('adopting'):
                # No date was known on entry. The usual takeover handler
                # will verify the home date before the first decision.
                team = visit.get('team')
                if team:
                    self.save(deck_inspection=None, locked_deck=team, checked_deck=True,
                              observed_only=False, deck_inspected=True, check_active_deck=False)
                    self.log.event('deck-inspection',turn=None,verified=True,
                                   message='已核实当前编成的六张支援卡，返回原局核对日期')
                else:
                    self.save(deck_inspection=None)
                return self._acted()
            hud = self.eyes.hud(p.im, expected=turn)
            if hud.get('turn') is not None and hud['turn'] != turn:
                raise Hold('查看编成信息后育成日期变化，请核对原局')
            if hud.get('turn') == turn and hud.get('vital') is not None:
                team = visit.get('team')
                updates = dict(deck_inspection=None, deck_inspected=True, check_active_deck=False)
                if team:
                    self.bind_team(team)
                    updates.update(locked_deck=team, checked_deck=True, observed_only=False)
                    message = '已从本局编成信息核对六张支援卡'
                elif visit.get('conflicts') or self.state.get('check_active_deck') == 'history':
                    self.eyes.matcher = None
                    self.plan = dict(self.plan, deck=[])
                    updates.update(locked_deck=[], checked_deck=False, observed_only=True)
                    message = '本局编成未读全，不沿用存疑的卡组，按训练预览继续'
                else:
                    message = '未读全本局编成，沿用原接管方式'
                self.save(**updates)
                self.log.event('deck-inspection', turn=turn, verified=bool(team), message=message)
                return self._acted()
        return self._wait('未核实编成窗口，请手动返回原局育成主页后继续', 10, .35)
