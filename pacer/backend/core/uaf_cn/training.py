"""Observe one CN turn, then execute its chosen operation at most once."""
from __future__ import annotations

from collections import Counter
import re
import numpy as np

from ..uaf_perception.color_classifier import classify_color
from ..uaf_capture.cn_probe import _CN_TRAINING
from ..uaf.actions import decode_action
from .device import Hold, Page
from .opening import bright_green
from .policy import assemble_board
from .vision import CLOCKS, SLOT_X, SLOTS, COLORS, norm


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


class Training:
    """Mixin used by Pilot. Only the expected tab can turn a preview into an action."""
    def inspect_home(self,p):
        for n in range(6):
            if n:
                p=self.page(.25)
            hud = self.eyes.hud(p.im,expected=self.state['turn'])
            if hud['turn'] is not None and hud['vital'] is not None:
                # The UAF rail slides in from the left after a tournament.
                # Its input target moves even after the date is legible.
                badge = p.im[311:343,148:182]
                seated = float(np.mean((badge.min(axis=2)>180)&(np.ptp(badge,axis=2)<62)))>.43
                if seated or sum(v is not None for v in hud['totals'])>=2:
                    return p,hud
        raise Hold('育成日期、体力条或项目栏尚未就绪，请停留在育成主页')

    def read_detail(self,hud):
        self.tap('discipline-details',(165,326))
        rows = [None]*3
        for n in range(4):
            im = self.dev.capture(.44 if not n else .17)
            grid = self.eyes.detail(im,hud['totals'])
            if not grid:
                continue
            for i,row in enumerate(grid):
                if row:
                    rows[i]=row
            if None not in rows:
                break
        if None in rows:
            raise Hold('竞技详情尚未读全，不推测各项目等级')
        self.log.shot(im,f"detail-{hud['turn']:02d}")
        self.tap('detail-back',(360,1182))
        for n in range(4):
            after=self.dev.capture(.38 if not n else .20)
            title,menu=self.eyes.read(after,[(4,4,104,41),(280,990,441,1041)])
            if '养成' in title and '训练' in menu:
                return rows
        raise Hold('关闭竞技详情后未回到训练主页')

    def wait_preview(self, slot=None, *, wait=.28, proof=None):
        for attempt in range(4):
            im=self.dev.capture(wait if not attempt else .18)
            current = slot if slot is not None else selected_slot(self.eyes,im)
            if current is None:
                continue
            tab = self.eyes.preview(im,current)
            if not tab:
                continue
            if proof is not None and (tab['color']!=proof[current] or
                    any(c is not None and c!=expected for c,expected in zip(tab['colors'],proof))):
                continue
            if not attempt and (None in tab['gain'] or tab['level_gain'] is None):
                continue
            return im,tab
        raise Hold('没有取得稳定的训练预览或失败率，保留当前回合')

    def gather(self, turn):
        self.tap('train-menu',(357,999))
        tabs=[None]*5
        im,tab=self.wait_preview(wait=.44)
        for n in range(5):
            current=tab['slot']
            self.log.shot(im,f"train-{turn:02d}-{current}")
            tabs[current]=tab
            if n==4:
                break
            nxt=tabs.index(None)
            if current==nxt:
                raise Hold('已在目标训练页，不重复点击')
            # This input must only change tabs; never issue it twice on timeout.
            self.tap('preview-'+SLOTS[nxt],(SLOT_X[nxt],1062))
            im,tab=self.wait_preview(nxt)
        return tabs,tab

    def refresh_detail_from_training(self, hud):
        self.tap('preview-return', (81, 1234))
        for n in range(4):
            after = self.dev.capture(.38 if not n else .20)
            title, menu = self.eyes.read(after, [(4, 4, 104, 41), (280, 990, 441, 1041)])
            if '养成' in title and '训练' in menu:
                break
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
        tabs,current=self.gather(turn)
        if cached is not None and not tabs_match_grid(tabs, grid):
            grid,current=self.refresh_detail_from_training(hud)
        board=assemble_board(self.plan,self.state,hud,tabs,grid)
        if 'uaf_fixed' in self.state:
            board['goal_turns']=list(self.state['uaf_fixed'])
        choice=self.policy.decide(board,self.state.get('wins',[]))
        entry=dict(hud=hud,tabs=tabs,board=board,decision=choice)
        self.log.save(f'board-{turn:02d}.json',entry)
        self.log.event('decision',turn=turn,raw=choice['raw_action'],chosen=choice['action'],
                       message=f"第 {turn+1} 回合 · {hud['date']} · 体力 {hud['vital']} · {choice['action']}")
        bonds={str(row['card_id']):row['bond'] for row in board['cards'] if row.get('bond') is not None}
        self.save(mood=board['mood'],hp=board['vital'],bad_skin=board['bad_skin'],unlocked=board['ryoka_unlocked'],bonds=bonds,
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
            before=changed
        if before!=after:
            raise Hold('转色后盘面不匹配')
        return tab

    def change_once(self, turn, before, after, count, color, target):
        self.tap('consult-open',(86,709))
        p=self.page(.47)
        if p.has('帮助',1120) and p.has('商量') and (pos:=p.point('关闭',1120,1270,245,478)):
            self.tap('consult-tutorial',pos)
            p=self.page(.54)
        if not p.has('^商量$',0,129) or not p.has('更换|变更') or dialog_colors(p.im,370)!=before:
            raise Hold('商量前的五色与训练预览不一致')
        col = COLORS.index(color)
        offset = -52 if [c for c in COLORS if c!=color].index(target)==0 else 52
        self.tap('convert-'+color,((133,360,587)[col]+offset,1020))
        p=self.page(.28)
        if not p.has('^商量$',0,129):
            raise Hold('转色设置页发生变化')
        if (not bright_green(p.im,518,1183) or not p.has('确定',1125)
                or dialog_colors(p.im,612)!=after):
            raise Hold('商量预览与目标不一致，未确认')
        self.log.shot(p.im,f'preview-change-{turn:02d}')
        self.tap('consult-review',(518,1183))
        p=self.page(.34)
        if (not p.has('商量内容确认') or not p.has('进行商量') or not bright_green(p.im,514,922)
                or dialog_colors(p.im,475)!=before or dialog_colors(p.im,658)!=after):
            raise Hold('商量确认页未通过颜色核对')
        self.log.shot(p.im,f'confirm-change-{turn:02d}')
        self.save(conversion=dict(turn=turn,before=before,after=after,count=count,cost=1))
        self.tap('consult-confirm',(518,922),limit=1)
        for n in range(6):
            im = self.dev.capture(.62 if n==0 else .34)
            current = selected_slot(self.eyes,im)
            if current is not None:
                try:
                    im,tab = self.wait_preview(current,wait=.28,proof=after)
                except Hold:
                    continue
                if tab['consults'] is not None and tab['consults']!=count-1:
                    continue
                self.log.shot(im,f'changed-{turn:02d}')
                self.save(conversion=None,converted_turn=turn)
                return tab
            if n==1:
                p=Page(im,self.eyes.scan(im))
                if p.has('已更换竞技训练项目|获得了建议'):
                    self.tap('consult-result',(357,1010))
        raise Hold('商量已发送，未核实新配色，不重复发送')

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
        expected=[t['color'] for t in entry['tabs']]
        if action.consult:
            if turn==self.state.get('converted_turn') or self.state.get('conversion'):
                raise Hold('同一回合已有转色记录')
            current=self.conversion(entry,action.consult)
            expected=list(action.consult.project(expected))
        slot=action.slot
        if slot!=current['slot']:
            self.tap('choose-'+SLOTS[slot],(SLOT_X[slot],1063))
        im,tab=self.wait_preview(slot,wait=.35,proof=expected)
        if tab['risk']>self.plan.get('max_risk',28):
            raise Hold('训练失败率超过上限，未执行')
        self.log.shot(im,f'target-{turn:02d}')
        self.log.event('training-verified',turn=turn,slot=slot,gain=tab['gain'],risk=tab['risk'],
                       color=tab['color'],level_gain=tab['level_gain'],consults=tab['consults'])
        if any(c['card_id'] in (30188,10104) and slot in c['trainings'] for c in board['cards']):
            self.save(ryoka_contacted=True)
        self.mark_action(turn,decision['action'],next_grid=predict_next_grid(board['discipline_levels'],decision))
        self.tap('execute-'+SLOTS[slot],(SLOT_X[slot],1062), limit=1)
        self.log.wait(.53)

    def rest_or_out(self,p,turn,kind,*,next_grid=None):
        if not p.has('养成',0,54) or not p.has('^训练$',955,1065,270,454):
            raise Hold('尚未回到育成主页')
        if kind=='outing':
            if not p.has('外出',1090,1210):
                raise Hold('当前没有外出入口')
            self.save(outing_requested=turn)
            self.tap('outing-menu',(279,1122))
        else:
            if not p.has('休息|休养|外出',955,1060,0,234):
                raise Hold('当前没有休息入口')
            self.mark_action(turn,'rest',next_grid=next_grid)
            self.tap('rest',(125,1009))
