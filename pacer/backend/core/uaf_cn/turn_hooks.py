"""UAF supplies the date and the positions of verified controls, not purchase policy."""
from ..career_runtime.services import date_for_turn,visit_turn
from ..career_runtime.races import race_home
from .vision import parse_turn, numeric_stats, SLOTS
from .device import Hold
from .policy import ryoka_unlocked


def race_stats(image):
    # On the race-day layout the same stat and Pt strip sits 64 px lower.
    import numpy as np
    return numeric_stats(np.concatenate((image[64:],np.zeros_like(image[:64])),axis=0))


def race_turn(page,expected):
    date=''.join(s for s,x,y in page.labels if 25<y<132)
    return 11 if '出道前' in date and '比赛日' in date else parse_turn(date,None,expected=expected)


def _ue_race_panel(eyes, image, values):
    # Same frame, no new navigation. In the final-race layout some current-value
    # slots are slightly further left than on a normal training screen.
    if getattr(image, "shape", None) != (1280,720,3):
        return None
    raw=list(values[:5])
    if len(raw)!=5:
        return None
    try:
        boxes=[(x-d,y,x+61,b) for y,b,d in ((915,946,3),(918,947,1))
               for x in (71,185,297,410,523)]
        readings=eyes.read(image,boxes,.93)
        if len(readings)!=10:
            return None
        out=[]
        for j,old in enumerate(raw):
            candidates=[str(v) for v in (readings[j],readings[j+5]) if v]
            if any(not s.isascii() or not s.isdigit() or len(s)>4 for s in candidates):
                return None
            nums=[int(v) for v in candidates]+([old] if type(old) is int else [])
            if len(nums)<2 or len(set(nums))!=1 or not 1<=nums[0]<=2000:
                return None
            out.append(nums[0])
        return out
    except Exception:
        # Optional estimator. Do not block an unrelated scheduled race.
        return None


class TurnHooks:
    calendar_date=staticmethod(date_for_turn)
    checkpoint_days={'junior':23,'inheritance':30,'pre_expedition':35,'inheritance2':54}

    def before_action(self,page,turn,hud=None):
        race_day=hud is None
        values=race_stats(page.im) if race_day else hud.get('stats') or []
        numbers=dict(zip((*SLOTS,'skill_pt'),values))
        # Reuse this race-day observation, never the previous training preview.
        if (race_day and turn==77 and self.plan.get('mode')=='parent'
                and self.plan.get('uaf_parent_ue_finish') is True):
            raw=_ue_race_panel(self.eyes,page.im,values)
            self.save(ue_final_race=dict(turn=turn, stats=raw, key=self.state.get('key'))
                      if raw else None)
        rows=[]
        for slot,card in enumerate(self.state.get('locked_deck',[])):
            cid=card['card_id']
            meta=self.policy.forecast.cards.get(str(cid),{})
            row=dict(card_id=str(cid),role='training' if meta.get('cardType',99)<5 else 'friend')
            # A previously observed, bounded gauge is not an exact current value.
            observed=(self.state.get('bonds') or {}).get(str(cid))
            if type(observed)is int and 0<=observed<=100:
                row.update(bond_min=max(0,observed-5),bond_max=100)
            rows.append(row)
        facts=dict(stats={k:numbers.get(k)for k in SLOTS},skill_pt=numbers.get('skill_pt'),
                   friend_outing_unlocked=ryoka_unlocked(self.state,hud),
                   supports=rows,support_profile_complete=len(rows)==6,
                   locked_deck=list(self.state.get('locked_deck',[])),
                   hint_tracker=self.state.get('hint_tracker'))
        return visit_turn(self,page,turn,facts,race_day=race_day)

    @staticmethod
    def skill_entry(page,race_day):
        if page.has('取消|选项效果|关闭|确认购买'):
            return None
        if race_day:
            return page.point('^技能$',1030,1160,80,330) if race_home(page) else None
        return page.point('^技能$',967,1056,518,703) if page.has('^训练$',970,1070,270,446) else None

    def restored_menu(self,page,turn,race_day):
        if race_day:
            if not race_home(page) or race_turn(page,turn)!=turn:
                return None
            return dict(skill_pt=race_stats(page.im)[5])
        if not self.home_visible(page):
            return None
        hud=self.eyes.hud(page.im,expected=turn)
        if hud.get('turn')!=turn:
            return None
        values=hud.get('stats') or []
        return dict(skill_pt=values[5] if len(values)==6 else None)

    def inspect_distances(self,page,turn,race_day):
        from scripts.larc_continuation_inspection import read_aptitudes,_DETAIL_TITLE_TOKENS
        point=page.point('^能力详情$|^能力$',711,889,592,693)
        if not point:
            return page,{}
        self.tap('ability-inspect',point)
        for _ in range(7):
            detail=self.page(.28)
            if not any(t in _DETAIL_TITLE_TOKENS for t,_,_ in detail.labels):
                continue
            close=detail.point('^关闭$',860,1273,120,611)
            if close is None:
                continue
            result=read_aptitudes(detail.im,detail.info['tokens'])
            self.tap('ability-inspect-close',close)
            return self.await_menu(turn,race_day),result
        raise Hold('未确认能力详情，已保留进度')
