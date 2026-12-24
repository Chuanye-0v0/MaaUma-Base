"""Event control takes priority over story playback. Never tap through a choice."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import json
import re

from ..career_runtime.choices import button_points, effects, _bar, _offset
from ..auto_trainer.larc_additional_training_event import resolve_additional_training
from ..auto_trainer.larc_scenario_events import (
    NEEDLE_REFUSE, NEEDLE_PROCEED, acupuncture_title, acupuncture_followup_options)
from .device import Hold, norm
from .vision import vitality


@lru_cache(maxsize=2)
def _index(path):
    rows = json.loads(Path(path).read_bytes())['entries']
    result = {}
    for row in rows:
        for text in (row.get('name'), *(row.get('aliases') or [])):
            if text:
                result.setdefault(_key(text), []).append(row)
    return result


def _key(text):
    return re.sub(r'[\W_]+','',norm(text))


def lookup(assets, page, plan, size):
    path = assets.parent/'cn_uaf_end/events.json'
    if not path.exists():
        return None
    index = _index(path)
    options = {}
    for s,_,y in page.labels:
        if 173<y<316 and len(_key(s))>=2:
            for row in index.get(_key(s),[]):
                if row['trainee_ids'] and str(plan['uma_id']) not in row['trainee_ids']:
                    continue
                owners = row.get('character_ids',[])
                if not row.get('support_ids') and not row.get('trainee_ids') and owners and str(plan['uma_id']//100) not in owners:
                    continue
                if not row['options'] or len(row['options']) == size:
                    options[row['story_id']] = row
    if len(options)>1:
        linked = {k:v for k,v in options.items() if set(map(str,v.get('support_ids',[]))).intersection(
                  str(c['card_id']) for c in plan['deck'])}
        if len(linked)==1:
            return next(iter(linked.values()))
    return next(iter(options.values())) if len(options)==1 else None


def rank_effect(text, mood, hp, weights, cap=100):
    """Only actual visible reward text influences an unreviewed CN event."""
    if re.search('一起外出|可以.*外出|开启外出|外出变得可', text):
        return 500.
    if not text.strip():
        raise Hold('选项效果缺失，不能按零分处理')
    outcomes = [v.strip() for v in re.split(r'分[歧岐支]\s*[1-9]',text) if v.strip()]
    if len(outcomes)>1:
        values=[rank_effect(v,mood,hp,weights,cap) for v in outcomes]
        return round(.5*min(values)+.5*sum(values)/len(values),2)
    total=0.
    coeff = dict(zip(('速度','耐力','力量','毅力','智力'), weights))
    coeff.update({'体力':2.0 if hp<63 else 1.3 if hp<82 else .65,
                  '体力最大值':2., '干劲':22. if mood<5 else 0.,
                  '友情槽':1.45, '技能点数':.54, '启发等级':4.5})
    for word,sign,value in re.findall(r'(体力最大值|体力|速度|耐力|力量|毅力|智力|技能点数|干劲|友情槽|启发等级)([+\-])(\d{1,3})',text):
        number = min(int(value),100)
        if word=='体力' and sign=='+':
            number=min(number,max(0,cap-hp))
        if word=='体力' and sign=='-':
            total -= 2.8*number
            continue
        if word=='友情槽' and ('未编入卡组'in text or '理事长'in text):
            continue
        total += (1 if sign=='+' else -1)*number*coeff[word]
    if '长距离' in text:
        total+=6
    if re.search('长胖|皮肤异常|不擅长训练|懒惰|夜不能寐|中断|事件结束|事件终止|失败时',text):
        total-=66
    return round(total,2)


def select_effects(opts, mood, hp, weights, cap=100, conserve=True):
    scores=[rank_effect(t,mood,hp,weights,cap) for t in opts]
    allowed=list(range(len(scores)))
    if conserve:
        safe=[i for i,t in enumerate(opts) if not re.search(r'体力[-−ー]\d+',t)
              and not re.search('长胖|事件终止|事件中断|不擅长训练',t)]
        if safe:
            allowed=safe
    return max(allowed,key=scores.__getitem__),scores


class Events:
    def handle_options(self,p):
        if p.has('^选项$') and (pos:=p.point('^关闭$',670)):
            self.tap('effects-return',pos)
            return True
        if not (p.has('选项效果') or p.has('记录|跳过|缩短版',1180)):
            return False
        points = button_points(p)
        if not points and p.has('选项效果'):
            p=self.page(.43)
            points=button_points(p)
        if not points:
            if p.has('选项效果'):
                raise Hold('有事件选项但按钮位置尚未确认，已禁止跳过')
            return False
        if p.has('确定|取消|关闭|是否|商量次数|购物|支付',820,1208):
            return False
        known = lookup(self.assets,p,self.plan,len(points))
        title = next((s for s,x,y in p.labels if 239<=y<=282 and 74<=x<542), '')
        extra=resolve_additional_training(title,len(points),{})
        names = [''.join(s for s,_,yy in p.labels if abs(yy-y)<39) for x,y in points]
        opts=[]
        source='仅一个可选项'
        forced = self.plan.get('event_choices',{}).get(str(known['story_id'])) if known else None
        if acupuncture_title([title]) and len(points)==2:
            pair=acupuncture_followup_options(names)
            if pair not in (NEEDLE_REFUSE,NEEDLE_PROCEED):
                raise Hold('针灸确认文字未读全，不按位置猜测')
            # Opposite button orders. This trial has no opt-in to risky acupuncture.
            choice=0 if pair==NEEDLE_REFUSE else 1
            self.log.event('event',title=title,story_id=known and known['story_id'],options=names,
                           visible_effects=[],scores=[],chosen=choice+1,source='针灸确认',
                           message='针灸确认 · '+pair[choice])
            self.tap('needle-decline',points[choice],limit=1)
            self.log.wait(.47)
            return True
        if acupuncture_title([title]) and len(points)==5 and forced is None:
            forced=5
        if forced is not None and (type(forced)is not int or not 1<=forced<=len(points)):
            raise Hold('指定事件选项不在当前可选范围')
        if len(points)>1 and forced is None and not extra and (button:=p.point('选项效果',790,1185)):
            self.tap('event-effects',button)
            detail=self.page(.5)
            if not detail.has('^选项$') or not (back:=detail.point('^关闭$',680)):
                raise Hold('未打开选项效果，停止推进')
            self.log.shot(detail.im,'effects')
            more=[]
            while bar:=_bar(more[-1] if more else detail):
                if bar[1]>=447:
                    break
                if len(more)>=5:
                    raise Hold('选项效果未完整显示，禁止按半页内容选项')
                self.dev.swipe('scroll-effects',473,757,473,540,500)
                tail=self.page(.60)
                if not tail.has('^选项$') or not tail.has('^关闭$'):
                    raise Hold('滚动后未能确认选项效果框')
                self.log.shot(tail.im,'effects-more')
                _offset(more[-1] if more else detail,tail)
                more.append(tail)
            opts=effects(detail,more)
            self.tap('hide-effects',back)
            current=self.page(.42)
            fresh=button_points(current)
            if not fresh and current.has('选项效果'):
                current=self.page(.46)
                fresh=button_points(current)
            if len(fresh)!=len(points) or any(abs(a[1]-b[1])>18 for a,b in zip(points,fresh)):
                raise Hold('返回事件后选项布局变化')
            if not any(_key(v) and _key(v) in _key(current.text) for v in [title,*names]):
                raise Hold('返回事件后标题或选项变化')
            points=fresh
        scores=[]
        idx=0
        if forced:
            idx,source=forced-1,'针灸 · 默认拒绝' if forced==5 and acupuncture_title([title]) else '方案指定'
        elif extra:
            idx,source=1,'追加的自主训练 · 保留体力'
        elif any('攻击BOSS' in s for s in names):
            idx=next(i for i,s in enumerate(names) if '攻击BOSS' in s)
            source='解锁凉花外出'
        elif len(opts)==len(points) and opts:
            hp,cap,_=vitality(p.im)
            idx,scores=select_effects(opts,self.state.get('mood',3),self.state.get('hp',70) if hp is None else hp,
                                      self.policy.profile.get('weights',[1.,1.25,1.,.85,1.]),cap or 100,
                                      self.plan.get('conserve_energy',True))
            source='游戏内选项效果'
        elif len(points)>1:
            raise Hold('选项和收益没有逐项对应，已停止跳过')
        self.log.event('event',title=title,story_id=known and known['story_id'],options=names,
                       visible_effects=opts,scores=scores,chosen=idx+1,source=source,
                       message=f'事件 {title[:19]} · 第 {idx+1} 项 · {source}')
        self.tap('event-'+str(points[idx][1]),points[idx],limit=2)
        self.log.wait(.37)
        return True
