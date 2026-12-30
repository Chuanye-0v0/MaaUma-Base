"""Turn-local UAF previews for the W2 advisory interface. No future draws or game access.

Port of U2's visible-offer math (jp_3rd_initial). Project the *change* from
the original offer, retaining the HUD reading for the untreated slot. A
projection is never used to fill an OCR receipt or to authorize any tap.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..uaf.actions import decode_action
from .assets import checked
from .vision import COLORS, CLOCKS

RULE_FILE = 'training.json'
BASE_CAPS = [1700, 1500, 1500, 1500, 1300]


def _shown(stat, n):
    raw = stat + max(0, stat-1200)
    if raw+n > 1200:
        n = 2 if n == 1 else (raw+n)//2*2-raw
    return raw+n - (max(0, raw+n-1200)+1)//2 - stat


def cumulative_wins(ledger, grid, turn, totals):
    """Only the first grid after each meet can document its per-colour wins."""
    ledger = [list(row) for row in ledger]
    if turn in CLOCKS and CLOCKS.index(turn) == len(ledger) and len(totals) == len(ledger)+1:
        threshold = len(totals)*10
        counts = [sum(v >= threshold for v in row) for row in grid]
        if sum(counts) == totals[-1]:
            ledger.append(counts)
    return ledger


class Forecast:
    def __init__(self, assets):
        self.rules = json.loads(checked(Path(assets)/RULE_FILE))
        self.cards = json.loads(checked(Path(assets)/'cardDB.json'))
        roster = json.loads((Path(assets).parent/'cn_uaf_end/roster.json').read_bytes())
        self.growth = {int(r['card_id']):r['stat_bonus'] for r in roster['entries']}

    def support(self, board):
        persons = []
        friend = None
        boosts = []
        for slot, card in enumerate(board['cards']):
            cid = card['card_id']
            meta = self.cards[str(cid)]
            lb = card['limit_break']
            v = meta['cardValue'][lb]
            if not v.get('filled') or len(card['trainings'])>1:
                raise ValueError('支援卡位置或突破数据不确定')
            ryoka = cid in (10104,30188)
            place = next(iter(card['trainings']),None)
            bond = card.get('bond',v.get('initialJiBan',0))
            people = dict(slot=slot,kind='ryoka' if ryoka else ('support' if meta['cardType']<5 else 'guest'),typ=meta['cardType'],
                          at=place,bond=bond,hint=card['hint'],
                          link=meta['charaId'] in self.rules['disciplines']['scenario_link_chara_ids'],
                          hint_bonus=list(v.get('hintBonus',[0]*6)))
            persons.append(people)
            if ryoka:
                prefix = 'ssr' if cid == 30188 else 'r'
                fr = self.rules['friend']
                friend = dict(at=place,bond=bond,stage=2 if board['ryoka_unlocked'] else
                              int(board.get('ryoka_contacted',False)),used=board['ryoka_outings_completed'],
                              hp_scale=fr[prefix+'_recovery_multipliers'][lb],
                              stat_scale=fr[prefix+'_event_stat_multipliers'][lb])
            boosts.append((v,meta.get('uniqueEffectType',0),meta.get('uniqueEffectParam',[])))
        if (not board['cards'] and board.get('observed_only') and board['ryoka_unlocked']
                and board['legal_controls']['outing']):
            # Price the visible chain only. No deck entry, bond, link or card bonus.
            friend = dict(at=None, bond=0, stage=2, used=board['ryoka_outings_completed'],
                          hp_scale=1., stat_scale=1.)
        return persons,friend,boosts

    @staticmethod
    def _effect(boost,p,persons,slot,board,levels,shining):
        # Same current-board inputs as the W1 reference. Effects depending on
        # hidden counters stay out of the delta. The measured offer is retained.
        v,typ,args=boost
        bonus=list(v.get('bonus',[0]*6))
        you=v.get('youQing',0)
        mood=v.get('ganJing',0)
        train=v.get('xunLian',0)
        cost=v.get('vitalCostDrop',0)
        wis=v.get('wizVitalBonus',0)
        def add(key,n):
            nonlocal you,mood,train,cost,wis
            if key==1:
                you=(100+you)*(100+n)/100-100
            elif key==2:
                mood+=n
            elif key==8:
                train+=n
            elif key==28:
                cost=100-(100-cost)*(100-n)/100
            elif key==31:
                wis+=n
            elif key==30:
                bonus[5]+=n
            elif key==41:
                bonus[:5]=[x+1 for x in bonus[:5]]
            elif 3<=key<=7:
                bonus[key-3]+=n
        if typ in (1,2) and p['bond']>=args[1]:
            for key,n in zip(args[2:6:2],args[3:6:2]):
                add(key,n)
            if board['cards'][p['slot']]['card_id']==30137:
                add(1,10)
                add(2,15)
        elif typ==3 and p['bond']>=args[1] and p['typ']!=slot:
            train+=20
        elif typ==4:
            t=board['turn']
            train+=args[2]*(0 if t<=33 else .2 if t<=40 else .25 if t<=42 else .7 if t<=58 else 1)
        elif typ==7:
            ratio=max(.3,min(1,board['vital']/board['max_vital']))
            add(1,int(args[5]+args[2]*(1-ratio)/.7))
        elif typ==8:
            train+=5+3*min(5,max(0,(board['max_vital']-100)//4))
        elif typ==9:
            train+=sum(s['bond'] for s in persons)/30
        elif typ==10:
            train+=args[2]*min(5,sum(s['at']==slot for s in persons))
        elif typ==11:
            train+=args[2]*levels[slot]
        elif typ==13 and shining:
            add(args[1],args[2])
        elif typ==14:
            train+=5+15*min(1,board['vital']/100)
        elif typ==16:
            t=board['turn']
            count=int({1:1+t//6,2:.7+t/12,3:.4+t/15}.get(args[1],0))
            add(args[2],args[3]*min(count,args[4]))
        elif typ==17:
            train+=sum(levels)/25*args[3]
        elif typ==20 and p['bond']>=80:
            for i in range(6):
                bonus[i]+=min(2,sum(min(5,q['typ'])==i for q in persons))
        elif typ==21 and len({q['typ'] for q in persons})>=args[1]:
            add(args[2],args[3])
        return bonus,you,mood,int(train),cost,wis

    def offers(self, board, mask, wins, caps):
        people,friend,boosts = self.support(board)
        growth = self.growth[board['uma_id']]
        t = board['turn']
        grid = board['discipline_levels']
        tabs = board['trainings']
        colors = tuple(z['color'] for z in tabs)
        tr = self.rules['training']
        camp = t in self.rules['calendar']['camp_turns']
        competition = self.rules['competitions']['cumulative_per_color_win_bonus_pct']
        by_meet = board.get('wins_by_color',[])
        known = len(by_meet)==len(wins) and all(len(r)==3 and sum(r)==w for r,w in zip(by_meet,wins))
        if known:
            by_color = [sum(r[i] for r in by_meet) for i in range(3)]
        else:
            # Only for legacy logs lacking per-colour receipts, never written to state.
            by_color = [(sum(wins)+i)//3 for i in range(3)]
        tournament = sum(competition[n] for n in by_color)
        nontrain = bool(t and 'train:' not in (board['last_action'] or ''))
        coef, level_gains = [], []
        levels=[5 if camp else 1+sum(grid[COLORS.index(color)][i]>=x for x in (20,30,40,50))
                for i,color in enumerate(colors)]
        for i,row in enumerate(tabs):
            group = [p for p in people if p['at']==i]
            rainbow = 0
            multiplier = cost = 1.
            train = mood = wis = 0
            extras = [0]*6
            shining=any(p['kind']=='support' and p['typ']==i and p['bond']>=80 for p in group)
            for p in group:
                boost = boosts[p['slot']]
                bonus,you,extra_mood,extra_train,discount,recovery = self._effect(boost,p,people,i,board,levels,shining)
                if p['kind']=='support' and p['typ']==i and p['bond']>=80:
                    rainbow+=1
                    multiplier *= 1+.01*you
                    if i==4:
                        wis += recovery
                extras = [a+b for a,b in zip(extras,bonus)]
                cost *= 1-.01*discount
                train += extra_train
                mood += extra_mood
            k = (1+.05*len(group))*(1+.01*train)*(1+.1*(board['mood']-3)*(1+.01*mood))*multiplier
            coef.append((extras,k,cost,wis,rainbow))
            raw = (3+tr['support_card_count_level_bonus'][len(group)])*(2 if rainbow else 1)
            raw += sum(p['link'] for p in group)+(3 if nontrain else 0)
            # MAX in the source colour does not imply zero gain in the destination.
            inc = row['level_gain']
            if not inc or row['selected_level']+inc>=100:
                inc = max(inc,raw)
            level_gains.append(inc)

        def preview(slot, mapped):
            color = COLORS.index(mapped[slot])
            same = [i for i in range(5) if mapped[i]==mapped[slot]]
            n = len(same)
            level = 5 if camp else 1+sum(grid[color][slot]>=x for x in (20,30,40,50))
            base = tr['base_table'][color][slot][level-1]
            extra,k,cost,wis,rainbow = coef[slot]
            vital = min(board['vital'],int(max(0,-base[6]+n-1-wis)*cost))
            lower = [(base[i]+extra[i] if base[i] else 0)*k*(1+.01*growth[i] if i<5 else 1)
                     for i in range(6)]
            total = lower[:]
            for i in same:
                if i==slot:
                    continue
                lv = grid[color][i]
                total[i] += (1 if lv<30 else 2 if lv<50 else 3)*k*(1+.01*growth[i] if base[i] else 1)
            total[5] += (n-1)*k
            total[slot] *= 1+.01*tr['camp_link_main_bonus_pct' if camp else 'link_main_bonus_pct'][n]
            total = [v*(1+.01*tournament) for v in total]
            if board['heat_remaining'][1]:
                total[slot] *= 1+.01*self.rules['heat_up']['red']['main_stat_bonus_pct_by_same_color_count'][n]
            if board['heat_remaining'][0]:
                for i in range(5):
                    total[i] += level_gains[i]//2+1
                total[5] += 20
            vals = []
            for i,v in enumerate(total):
                lo = min(int(lower[i]),100)
                if i<5 and board['stats'][i]+lo>1200:
                    stat = board['stats'][i]
                    lo = 2 if lo==1 else (stat+max(0,stat-1200)+lo)//2*2-stat-max(0,stat-1200)
                raw = lo+min(int(v-lo),100)
                vals.append(_shown(board['stats'][i],raw) if i<5 else raw)
            disc = [min(100-grid[color][j],level_gains[j]) if j in same else 0 for j in range(5)]
            return dict(slot=slot,color=color,links=n,rainbow=rainbow,disc=disc,net=sum(disc),
                        hp=-vital,fail=tabs[slot]['failure_rate'],gain=vals[:5],pt=vals[5])

        originals = [preview(i,colors) for i in range(5)]
        options = {}
        for idx,allowed in enumerate(mask[:50]):
            if not allowed:
                continue
            action = decode_action(idx)
            i = action.slot
            row = dict(originals[i])
            cost = 0
            if action.consult:
                row = preview(i,action.consult.project(colors))
                cost = action.consult.cost
            actual = tabs[i]['gains']
            base = originals[i]
            row['gain'] = [max(0,min(caps[j]-board['stats'][j],actual[j]+v-base['gain'][j]))
                           for j,v in enumerate(row['gain'])]
            row['pt'] = max(0,actual[5]+row['pt']-base['pt'])
            options[idx] = dict(row,i=idx,cost=cost)
        return dict(options=options,people=people,friend=friend,growth=growth,
                    friend_rules=self.rules['friend'],last_nontrain=nontrain,
                    training_colors=[COLORS.index(t) for t in colors],
                    race_bonus=sum(int(v.get('saiHou',0)) for v,_,_ in boosts))
