"""Observe one CN turn, then execute its chosen operation at most once."""
from __future__ import annotations

from collections import Counter
import re
import numpy as np

from ..uaf_perception.color_classifier import classify_color
from ..uaf_capture.cn_probe import _CN_TRAINING, _STAT_NAMES
from ..uaf.actions import decode_action
from . import final_ue
from .device import Halt, Hold, Page, vivid
from .opening import bright_green
from .policy import assemble_board, pending_conversion, ryoka_unlocked
from .vision import CLOCKS, SLOT_X, SLOTS, COLORS, norm, restricted_training_slots


from ..career_runtime.presentation import visible_uaf_home


def expected_colors(before, source, target):
    return [target if source=='all' or c==source else c for c in before]


def dialog_colors(im,y):
    return [classify_color(im[y-6:y+6,x+20:x+35]).color for x in (112,236,360,484,608)]


def selected_slot(eyes, im):
    title,name = eyes.read(im,[(6,5,105,42),(93,232,290,275)])
    if '训练' not in title:
        return None
    course = _CN_TRAINING.get(name)
    if course:
        return course[0]
    choices=eyes.read(im,[(x-42,1111,x+43,1158) for x in SLOT_X])
    hits=[i for i,x in enumerate(choices) if '决定' in x]
    return hits[0] if len(hits)==1 else None


def candidate_discipline_grid(state, hud):
    """Return a tracked 3x5 grid only when HUD row sums and post-meet win counts match."""
    totals = hud.get('totals') or []
    if len(totals) != 3 or any(t is None for t in totals):
        return None
    raw = state.get('tracked_grid')
    if raw is None:
        if hud.get('turn') == 0 and not state.get('actions') and list(totals) == [5, 5, 5]:
            cand = [[1] * 5 for _ in range(3)]
        else:
            return None
    else:
        if len(raw) != 3 or any(len(row) != 5 for row in raw):
            return None
        cand = [[int(v) for v in row] for row in raw]
        diffs = [totals[c] - sum(cand[c]) for c in range(3)]
        if diffs in ([5, 5, 5], [10, 10, 10]):
            step = diffs[0] // 5
            cand = [[min(100, v + step) for v in row] for row in cand]
    if [sum(row) for row in cand] != list(totals):
        return None
    turn = hud.get('turn')
    wins = state.get('wins') or []
    if turn in CLOCKS and len(wins) == CLOCKS.index(turn) + 1:
        threshold = 10 * len(wins)
        if sum(sum(v >= threshold for v in row) for row in cand) != wins[-1]:
            return None
    return cand


def tabs_match_grid(tabs, grid):
    """Confirm visible tab LV readings agree with the tracked grid (at least 3 tabs readable)."""
    if grid is None or len(tabs) != 5:
        return False
    known = 0
    for slot, tab in enumerate(tabs):
        color = tab.get('color')
        lv = tab.get('level')
        if color not in COLORS:
            return False
        if lv is not None:
            known += 1
            if lv != grid[COLORS.index(color)][slot]:
                return False
    return known >= 3


def peer_level_evidence(eyes, im, tabs, current):
    """On a selected tile, a sparkle can cover Lv. Read only other visible labels.

    Linked tiles sit one step higher. Keep the original preview rows intact,
    and let any conflicting read send us to the ordinary detail view.
    """
    selected=current.get('slot')
    colors=current.get('colors') or []
    if (len(tabs)!=5 or len(colors)!=5 or selected not in range(5)
            or current.get('color') not in COLORS or not current.get('selected')
            or sum(t.get('level') is not None for t in tabs)>=3):
        return {}
    slots=[]
    boxes=[]
    for j,x in enumerate(SLOT_X):
        if (j==selected or tabs[j].get('level') is not None or colors[j] not in COLORS
                or colors[j]!=tabs[j].get('color')):
            continue
        y=1018 if colors[j]==current['color'] else 1034
        slots.append(j)
        boxes.append((x-31,y-14,x+31,y+15))
    readings={}
    if boxes:
        for j,value in zip(slots,eyes.read(im,boxes,.84)):
            match=re.fullmatch(r'LV\.?([1-9][0-9]?|100)',value)
            if match:
                readings[j]=int(match[1])
    return readings


def predict_next_grid(grid, decision):
    """Predict post-action 3x5 discipline grid for deterministic next-turn verification."""
    if not grid or len(grid) != 3 or any(len(row) != 5 for row in grid):
        return None
    base = [[int(v) for v in row] for row in grid]
    act = decode_action(decision['index'])
    if act.kind == 'outing':
        return [[min(100, v + 1) for v in row] for row in base]
    if act.kind == 'train':
        opt = decision.get('option')
        if (isinstance(opt, dict) and opt.get('color') in (0, 1, 2)
                and isinstance(opt.get('disc'), list) and len(opt['disc']) == 5):
            c = opt['color']
            base[c] = [min(100, base[c][s] + int(opt['disc'][s])) for s in range(5)]
            return base
        return None
    return base


def _detail_icon_visible(im):
    badge = im[311:343, 148:182]
    return float(np.mean((badge.min(axis=2) > 180) & (np.ptp(badge, axis=2) < 62))) > .43


def _detail_entry_unchanged(host, im, hud):
    """A retry is navigation only, bound to the same seated rail on the same turn."""
    turn = hud.get('turn')
    if (type(turn) is not int or turn != host.state.get('turn') or host.state.get('pending')
            or hud.get('race_day') or not _detail_icon_visible(im)):
        return False
    p = Page(im, host.eyes.scan(im))
    if (not visible_uaf_home(p) or not p.has('^项目$', 300, 351, 20, 139)
            or p.has('关闭|取消|确认|确定|购买|支付|消耗|断开|重试|竞技项目详情|比赛日')):
        return False
    fresh = host.eyes.hud(im)
    prev, current = hud['totals'], fresh['totals']
    # Use directly read totals only. Never guess an individual level from a sum.
    pairs = [(a,b) for a,b in zip(prev, current) if a is not None and b is not None]
    return (fresh['turn'] == turn and not fresh['race_day'] and fresh['vital'] is not None
            and len(pairs) >= 2 and all(a == b for a,b in pairs))


class Training:
    """Mixin used by Pilot. Only the expected tab can turn a preview into an action."""
    def inspect_home(self,p):
        for n in range(6):
            if n:
                p=self.page(.25)
                if not self.home_visible(p):
                    return p,None  # The next observation belongs to the page router.
            hud = self.eyes.hud(p.im,expected=self.state['turn'])
            if hud['turn'] is not None and hud['vital'] is not None:
                # The UAF rail slides in from the left after a tournament.
                # Its input target moves even after the date is legible.
                if _detail_icon_visible(p.im) or sum(v is not None for v in hud['totals'])>=2:
                    return p,hud
        raise Hold('育成日期、体力条或项目栏尚未就绪，请停留在育成主页')

    def read_detail(self,hud):
        self.tap('discipline-details',(165,326))
        rows = [None]*3
        opened = False
        for attempt in range(2):
            still_home = False
            for n in range(7):
                im = self.dev.capture(.44 if not n else .20)
                grid = self.eyes.detail(im, hud['totals'])
                if grid is not None:
                    opened = True
                    for i, row in enumerate(grid):
                        if row:
                            rows[i] = row
                    if None not in rows:
                        break
                elif not attempt and not opened and n >= 5:
                    # Inspect the last two existing reads only on a missed open.
                    if n == 5:
                        still_home = _detail_entry_unchanged(self, im, hud)
                    else:
                        still_home = still_home and _detail_entry_unchanged(self, im, hud)
            if None not in rows:
                break
            if opened:
                raise Hold('竞技详情尚未读全，不推测各项目等级')
            if attempt or not still_home:
                raise Hold('未确认竞技详情已打开，已保留当前回合，请从养成主页继续')
            self.log.check()
            self.log.event('discipline-details-retry', turn=hud['turn'],
                           message='仍在同回合养成主页，重新打开竞技详情')
            self.tap('discipline-details', (165,326), limit=2)
        self.log.shot(im,f"detail-{hud['turn']:02d}")
        self.tap('detail-back',(360,1182))
        for n in range(8):
            after=self.dev.capture(.42 if not n else .22)
            title,menu=self.eyes.read(after,[(4,4,104,41),(280,990,441,1041)])
            if '养成' in title and '训练' in menu:
                return rows
            if n == 4:
                detail_title = self.eyes.read(after, [(181, 39, 531, 91)])[0]
                if '竞技项目详情' in detail_title:
                    self.tap('detail-back-retry', (360, 1182), limit=1)
        raise Hold('关闭竞技详情后未回到训练主页')

    def _preview_timeout(self, im, slot, switched_from, message):
        """Prove the previous tab is still selected. Never retry a tile tap."""
        watch = getattr(self, '_stall_watch', None)
        if watch is None or switched_from is None or self.dev.last_frame is not im:
            return
        turn, source = switched_from
        old = source['slot']
        if (old == slot or source.get('selected') is not True or source.get('restricted_slots')
                or self.prev not in ('preview-' + SLOTS[slot], 'choose-' + SLOTS[slot])):
            return
        from ..career_runtime.stalls import NavigationLimit, eligible
        self.log.check()
        page = Page(im, self.eyes.scan(im))
        preview = (turn, self.prev)
        if not eligible(self, page, preview=preview) or selected_slot(self.eyes, im) != old:
            return
        visible = self.eyes.preview(im, old, with_cards=False)
        if (not visible or visible.get('selected') is not True or visible.get('slot') != old
                or visible.get('color') != source.get('color') or visible.get('risk') != source.get('risk')
                or visible.get('risk') is None or restricted_training_slots(im, visible)):
            return
        hud = self.eyes.hud(im)
        if hud.get('turn') != turn or hud.get('race_day'):
            return
        self.log.check()
        watch.observe(page, preview=preview)
        raise NavigationLimit(message)

    def wait_preview(self, slot=None, *, wait=.28, proof=None, check_restriction=False,
                     switched_from=None):
        # The first tap only opens the training menu. If a post-event
        # home animation swallowed it, re-enter once from the visible button.
        # A tab tap on the training screen could commit a turn: never replay it.
        previous = None
        for attempt in range(9):
            if attempt == 4 and slot is None and proof is None and not self.state.get('pending'):
                page = self.page(.20)
                if visible_uaf_home(page) and not page.has('^决定$|失败率|^返回$', 860, 1280):
                    point = page.point('^训练$', 955, 1065, 270, 454)
                    self.log.event('train-menu-retry', turn=self.state['turn'],
                                   message='仍在育成主页，重新打开训练预览')
                    self.tap('train-menu-retry', point, limit=1)
                    continue
                im = page.im
            else:
                im = self.dev.capture(wait if not attempt else .18)
            current = slot if slot is not None else selected_slot(self.eyes,im)
            if current is None:
                continue
            tab = self.eyes.preview(im,current)
            if not tab or tab.get('risk') is None:
                continue
            if proof is not None and (tab['color']!=proof[current] or
                    any(c is not None and c!=expected for c,expected in zip(tab['colors'],proof))):
                continue
            if not attempt and (None in tab['gain'] or tab['level_gain'] is None):
                continue
            if check_restriction:
                locked = restricted_training_slots(im, tab)
                if locked:
                    # Consecutive frames from this one menu opening only. A missed
                    # tap or unreadable failure rate is never evidence of a lock.
                    signature = (current, tuple(tab['colors']), tab['risk'])
                    if previous != (attempt - 1, signature):
                        previous = (attempt, signature)
                        continue
                    tab = dict(tab, restricted_slots=locked)
            return im,tab
        message = '训练预览尚未打开或失败率未读清，已保留当前回合，可从育成主页继续'
        self._preview_timeout(im, slot, switched_from, message)
        raise Hold(message)

    def gather(self, turn, *, peers=None):
        self.tap('train-menu',(357,999))
        tabs=[None]*5
        im,tab=self.wait_preview(wait=.44, check_restriction=True)
        locked = tab.get('restricted_slots', ())
        if locked:
            # Locked sports can still link and change colour. They have no
            # individual preview, so never copy the selected slot's gains or risk.
            for i in locked:
                tabs[i] = dict(slot=i, color=tab['colors'][i], restricted=True, selected=False,
                               level=None, level_gain=None, risk=None, gain=None, cards=[])
            self.log.event('training-restricted', turn=turn, available=tab['slot'], locked=list(locked),
                           message='本回合训练受限，仅可选择' + _STAT_NAMES[tab['slot']])
        for n in range(5):
            current=tab['slot']
            self.log.shot(im,f"train-{turn:02d}-{current}")
            tabs[current]=tab
            if locked or n==4:
                break
            nxt=tabs.index(None)
            if current==nxt:
                raise Hold('已在目标训练页，不重复点击')
            # This input must only change tabs; never issue it twice on timeout.
            self.tap('preview-'+SLOTS[nxt],(SLOT_X[nxt],1062))
            im,tab=self.wait_preview(nxt, switched_from=(turn, tab))
        if peers is not None:
            peers.update(peer_level_evidence(self.eyes,im,tabs,tab))
        return tabs,tab

    def refresh_detail_from_training(self, hud):
        self.tap('preview-return', (81, 1234))
        for n in range(8):
            after = self.dev.capture(.42 if not n else .22)
            title, menu = self.eyes.read(after, [(4, 4, 104, 41), (280, 990, 441, 1041)])
            if '养成' in title and '训练' in menu:
                break
            if n == 4 and selected_slot(self.eyes, after) is not None:
                self.tap('preview-return-retry', (81, 1234), limit=1)
        else:
            raise Hold('退出训练预览后未回到育成主页')
        grid = self.read_detail(hud)
        self.tap('train-menu', (357, 999))
        _, current = self.wait_preview(wait=.44)
        return grid, current

    def observe(self, hud):
        turn=hud['turn']
        cached=candidate_discipline_grid(self.state, hud)
        grid=cached if cached is not None else self.read_detail(hud)
        peers={}
        tabs,current=self.gather(turn,peers=peers if cached is not None else None)
        if cached is not None and not tabs_match_grid(tabs, grid):
            crosscheck=[dict(t,level=peers[j]) if j in peers else t for j,t in enumerate(tabs)]
            if not tabs_match_grid(crosscheck,grid):
                grid,current=self.refresh_detail_from_training(hud)
            elif peers:
                self.log.event('discipline-crosscheck',turn=turn,peer_slots=sorted(peers))
        # A resumed worker must not send a second consultation on this turn.
        # Reconcile only from the actual same-turn, five-slot preview.
        if pending_conversion(self.state, turn):
            receipt = self.state['conversion']
            expected = receipt.get('after')
            count = receipt.get('count')
            readings = [hud.get('consultation_remaining')] + [t.get('consults') for t in tabs]
            if (receipt.get('turn') == turn == self.state.get('turn')
                    and receipt.get('cost') == 1 and type(count) is int and 1 <= count <= 3
                    and isinstance(expected, list) and len(expected) == 5
                    and all(c in COLORS for c in expected) and receipt.get('before') != expected
                    and [t.get('color') for t in tabs] == expected
                    and all(v is None or v == count - 1 for v in readings)):
                self.save(conversion=None, converted_turn=turn)
                self.log.event('consult-reconciled', turn=turn,
                               message='原回合商量后的五格配色已核实，不重复商量')
        board=assemble_board(self.plan,self.state,hud,tabs,grid)
        if 'uaf_fixed' in self.state:
            board['goal_turns']=list(self.state['uaf_fixed'])
        if 'last_bet_info' in board and self.state.get('mid_ledger'):
            board['last_bet_info'] = final_ue.prep(self.plan, self.state, self.log.root)
        choice=self.policy.decide(board,self.state.get('wins',[]))
        if review := choice.get('last_bet_review'):
            self.log.event('last-bet-review', turn=turn, message=final_ue.explain(review), **review)
        entry=dict(hud=hud,tabs=tabs,board=board,decision=choice)
        self.log.save(f'board-{turn:02d}.json',entry)
        self.log.event('decision',turn=turn,raw=choice['raw_action'],chosen=choice['action'],
                       message=f"第 {turn+1} 回合 · {hud['date']} · 体力 {hud['vital']} · {choice['action']}")
        bonds={str(row['card_id']):row['bond'] for row in board['cards'] if row.get('bond') is not None}
        # A failed list blocks this turn only. Do not persist a badge by itself.
        persisted_unlocked = ryoka_unlocked(self.state)
        self.save(mood=board['mood'],hp=board['vital'],bad_skin=board['bad_skin'],unlocked=persisted_unlocked,bonds=bonds,
                  friend_badge_turn=(turn if hud.get('friend_badge') else self.state.get('friend_badge_turn')),
                  stats=list(board['stats']),wins_by_color=board['wins_by_color'],stat_caps=board['stat_caps'],tracked_grid=grid)
        return entry,current

    def conversion(self, entry, mode):
        """Read both preview rows and both confirmation rows before submitting."""
        before=[t['color'] for t in entry['tabs']]
        after=expected_colors(before,mode.source,mode.target)
        turn=entry['board']['turn']
        count=entry['board']['consultation_remaining']
        if count < mode.cost or before==after:
            raise Hold('商量次数或颜色不符')
        # The "all" head is a pair of individual conversions. Changing
        # the arrow in one dialog replaces the first selection on CN.
        sources=[c for c in COLORS if c!=mode.target] if mode.source=='all' else [mode.source]
        for step,color in enumerate(sources):
            changed=expected_colors(before,color,mode.target)
            if changed==before:
                raise Hold('下一次转色已不需要，未重复确认')
            tab=self.change_once(turn,before,changed,count-step,color,mode.target)
            if any(t.get('restricted') for t in entry['tabs']) and (
                    not tab.get('selected') or tab.get('slot') not in range(5)
                    or entry['tabs'][tab['slot']].get('restricted')):
                raise Hold('商量后未核实本回合可选的训练，未继续操作')
            before=changed
        if before!=after:
            raise Hold('转色后盘面不匹配')
        return tab

    def _same_consult_entry(self, page, turn, before, count):
        """Retry only the navigation button on an unchanged training preview."""
        if (self.state.get('turn')!=turn or self.state.get('pending') or pending_conversion(self.state, turn)
                or not page.has('^训练$',0,59,0,160) or not page.has('^返回$',1165,1279,0,179)
                or not page.has('失败率',880,1004)
                or page.has('取消|关闭|帮助|确定|确认|进行商量|可商量次数|更换|变更')
                or vivid(page.im,(22,687,139,725),9,35,val=158)<.27):
            return False
        slot=selected_slot(self.eyes,page.im)
        if slot is None:
            return False
        tab=self.eyes.preview(page.im,slot,with_cards=False)
        return bool(tab and tab['colors']==before and tab['consults']==count
                    and self.eyes.hud(page.im,expected=turn)['turn']==turn)

    def _open_consult(self, turn, before, count):
        self.tap('consult-open',(86,709))
        seen_dialog=False
        tutorial_closed=False
        previous_training=False
        retried=False
        for n in range(5):
            page=self.page(.47 if not n else .26)
            if page.has('商量内容确认|进行商量'):
                raise Hold('已在商量确认页，未重复操作')
            if (not tutorial_closed and page.has('帮助',1120) and page.has('商量')
                    and (pos:=page.point('关闭',1120,1270,245,478))):
                self.tap('consult-tutorial',pos)
                tutorial_closed=True
                previous_training=False
                continue
            if page.has('^商量$',0,129):
                seen_dialog=True
                if page.has('更换|变更') and dialog_colors(page.im,370)==before:
                    return
            # A tap during the rail entrance animation can be ignored. Never
            # send another input once the menu or the confirmation was seen.
            training=(not seen_dialog and not retried and n<4
                      and self._same_consult_entry(page,turn,before,count))
            if training and previous_training:
                self.tap('consult-open-retry',(86,709),limit=1)
                retried=True
            previous_training=training
        if seen_dialog:
            raise Hold('商量页未读到与训练预览相符的五色，未确认转色')
        raise Hold('商量菜单未打开，未消耗商量次数，请从训练页继续')

    def change_once(self, turn, before, after, count, color, target):
        self._open_consult(turn,before,count)
        col = COLORS.index(color)
        offset = -52 if [c for c in COLORS if c!=color].index(target)==0 else 52
        self.tap('convert-'+color,((133,360,587)[col]+offset,1020))
        # Inspect slow transitions without selecting the colour a second time.
        for n in range(10):
            p=self.page(.28 if not n else .24)
            if (p.has('^商量$',0,129) and not p.has('商量内容确认|进行商量')
                    and bright_green(p.im,518,1183) and p.has('确定',1125)
                    and dialog_colors(p.im,612)==after):
                break
        else:
            raise Hold('商量预览与目标不一致，未确认')
        self.log.shot(p.im,f'preview-change-{turn:02d}')
        self.tap('consult-review',(518,1183))
        for n in range(10):
            p=self.page(.34 if not n else .24)
            if (p.has('商量内容确认') and p.has('进行商量') and bright_green(p.im,514,922)
                    and dialog_colors(p.im,475)==before and dialog_colors(p.im,658)==after):
                break
        else:
            raise Hold('商量确认页未通过颜色核对')
        self.log.shot(p.im,f'confirm-change-{turn:02d}')
        self.save(conversion=dict(turn=turn,before=before,after=after,count=count,cost=1))
        self.tap('consult-confirm',(518,922),limit=1)
        return self._wait_consult_result(turn, after, count)

    def _wait_consult_result(self, turn, after, count):
        # A milestone toast can hide the training title after the result was
        # dismissed. Its text never proves the conversion. Wait without input.
        dismissed = False
        problem = '训练标题或当前项目未读清'
        for n in range(14):
            im = self.dev.capture(.62 if n==0 else .34)
            current = selected_slot(self.eyes,im)
            page = None
            if current is None and (n == 5 or (not dismissed and 1 <= n <= 4)):
                # Reuse the result/toast OCR. A still visible confirmation
                # under the connection badge must never be submitted again.
                from ..career_runtime.portrait import _guard_connection
                page = Page(im, self.eyes.scan(im))
                _guard_connection(page, False)
                page = self._await_connection(page, 'consult-result')
                if page.im is not im:
                    _guard_connection(page, False)
                    im = page.im
                    current = selected_slot(self.eyes, im)
            if current is not None:
                try:
                    im,tab = self.wait_preview(current,wait=.28,proof=after)
                except Halt:
                    raise
                except Hold:
                    problem = '训练预览未稳定，失败率或颜色未确认'
                    if n >= 5:
                        break
                    continue
                if tab.get('colors') != after:
                    colors = tab.get('colors') or []
                    problem = ('五格配色未读全' if len(colors) != 5 or None in colors
                               else '当前五格与目标配色不符')
                    if n >= 5:
                        break
                    continue
                if tab['consults'] is not None and tab['consults'] != count-1:
                    problem = '五格配色相符，商量剩余次数不符'
                    if n >= 5:
                        break
                    continue
                self.log.shot(im,f'changed-{turn:02d}')
                self.save(conversion=None,converted_turn=turn)
                return tab
            if page is not None and not dismissed and page.has('已更换竞技训练项目|获得了建议'):
                self.tap('consult-result',(357,1010))
                dismissed = True
                continue
            if n == 5:
                preview = (page.has('返回', 1165, 1279, 0, 179)
                           and page.has('失败率|决定|连携', 880, 1190))
                has_risk = not page.has('购买|支付|充值|消耗|取消|确认')
                course_hit = False
                if not preview and has_risk and (
                    page.has('训练|调练', 0, 55, 0, 120) or page.has('商量|等级', 300, 760, 0, 220)
                ):
                    if any(label in _CN_TRAINING for label, _, _ in page.labels):
                        course_hit = True
                    elif callable(getattr(self.eyes, 'read', None)):
                        vals = self.eyes.read(im, [(93, 232, 290, 275)])
                        course_hit = bool(vals and vals[0] in _CN_TRAINING)
                transitioning_training = bool(
                    has_risk and course_hit and (
                        page.has('失败率|决定|连携', 880, 1190)
                        or (callable(getattr(self.eyes, 'read', None))
                            and any('决定' in x for x in self.eyes.read(im, [(x-42, 1111, x+43, 1158) for x in SLOT_X])))
                    )
                )
                if not ((preview and (dismissed or page.has('完成|达成', 0, 125))) or transitioning_training):
                    break
                self.log.event('consult-preview-wait', turn=turn,
                               message='商量后训练标题暂不可见，等待提示消失再核对五格')
        raise Hold('商量已发送，' + problem + '，不重复发送')

    def execute_choice(self, entry, current):
        decision=entry['decision']
        action=decode_action(decision['index'])
        board=entry['board']
        turn=board['turn']
        if action.kind in ('rest','outing'):
            self.tap('leave-train',(83,1230))
            p=self.page(.49)
            self.rest_or_out(p,turn,action.kind,next_grid=board['discipline_levels'] if action.kind=='rest' else None)
            return
        if action.kind!='train':
            raise Hold('当前动作不属于训练或休息')
        cap = self.plan.get('max_risk', 28)
        if decision.get('final_bet'):
            try:
                cap = final_ue.execution_limit(self.plan, self.state.get('turn'), entry)
            except ValueError as error:
                raise Hold(str(error)) from error
        slot = action.slot
        restricted = any(t.get('restricted') for t in entry['tabs'])
        if restricted and (entry['tabs'][slot].get('restricted') or current['slot'] != slot
                           or self.state['turn'] != turn):
            raise Hold('本回合目标训练受限，未切换项目或消耗商量次数')
        expected=[t['color'] for t in entry['tabs']]
        if action.consult:
            if turn==self.state.get('converted_turn') or pending_conversion(self.state, turn):
                raise Hold('同一回合已有转色记录')
            current=self.conversion(entry,action.consult)
            expected=list(action.consult.project(expected))
        switched_from = None
        if slot!=current['slot']:
            self.tap('choose-'+SLOTS[slot],(SLOT_X[slot],1063))
            switched_from = (turn, current)
        im,tab=self.wait_preview(slot,wait=.35,proof=expected,switched_from=switched_from)
        if restricted and (tab.get('slot') != slot or not tab.get('selected')):
            raise Hold('未确认受限回合的训练选择，未执行')
        if decision.get('final_bet') and (type(tab.get('risk')) is not int or tab['risk'] < 0):
            raise Hold('末练失败率未核实，未执行')
        if tab['risk'] > cap:
            raise Hold('训练失败率超过上限，未执行')
        if decision.get('final_bet'):
            if self.state.get('turn') != turn or tab.get('slot') != slot or not tab.get('selected'):
                raise Hold('末练项目未核实，未执行')
            if not final_ue.recheck(board, decision, tab):
                self.log.event('last-bet-cancel', turn=turn, action=decision['action'],
                               message='末练复读未满足所选目标，回到休息')
                self.tap('leave-train', (83, 1230))
                self.rest_or_out(self.page(.49), turn, 'rest', next_grid=board['discipline_levels'])
                return
        self.log.shot(im,f'target-{turn:02d}')
        self.log.event('training-verified',turn=turn,slot=slot,gain=tab['gain'],risk=tab['risk'],
                       color=tab['color'],level_gain=tab['level_gain'],consults=tab['consults'])
        if any(c['card_id'] in (30188,10104) and slot in c['trainings'] for c in board['cards']):
            self.save(ryoka_contacted=True)
        self.mark_action(turn,decision['action'],next_grid=predict_next_grid(board['discipline_levels'],decision))
        self.tap('execute-'+SLOTS[slot],(SLOT_X[slot],1062), limit=1)
        self.log.wait(.53)

    def rest_or_out(self,p,turn,kind,*,next_grid=None):
        from ..career_runtime.modals import dismiss_unowned_reversible_modal
        for retry in range(8):
            if p.has('使用道具|购买|支付|训练值不足'):
                raise Hold('切回育成主页时出现消费弹窗，未重复操作')
            if dismiss_unowned_reversible_modal(self, p):
                # Cancellation can invalidate this choice. Recompute on a fresh page.
                return
            if visible_uaf_home(p):
                break
            if retry==7:
                raise Hold('尚未回到育成主页')
            p=self.page(.32)
        if kind=='outing':
            if (self.state.get('turn') != turn or self.state.get('pending')
                    or self.state.get('no_friend_outing_turn') == turn
                    or self.state.get('outing_requested') is not None):
                raise Hold('外出请求与当前回合不符或已处理，未重复打开')
            if (self.state.get('observed_only') and not self.plan.get('deck')
                    and not ryoka_unlocked(self.state)
                    and (self.state.get('non_ryoka_friend') is True
                         or self.state.get('friend_badge_turn') != turn)):
                raise Hold('接管后尚未确认凉花外出解锁，未打开外出')
            if not p.has('^外出$',1090,1210,185,365):
                raise Hold('当前没有外出入口')
            self.save(outing_requested=turn)
            self._outing_waits=0
            self.tap('outing-menu',(279,1122))
            self.log.wait(.45)
        else:
            if not p.has('休息|休养|外出',955,1060,0,234):
                raise Hold('当前没有休息入口')
            self.mark_action(turn,'rest',next_grid=next_grid)
            self.tap('rest',(125,1009))
            self.log.wait(.45)
