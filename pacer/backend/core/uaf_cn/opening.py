"""Ordinary UAF start using the selected trainee, own parents and in-game deck."""
import re
from ..career_runtime.screen import bright_green,home_portal
from .device import Hold,vivid


def ready_to_spend(p, plan):
    """Only the standard UAF final entry, never double-reward, refill or rentals."""
    if not (p.has('^最终确认$',0,112) and p.has(r'U\.?A\.?F\.?READYGO|运动员闪耀',90,206)
            and p.has('普通养成',180,260) and bright_green(p.im,162,215)
            and p.has(re.escape(plan['name']),290,443) and p.has('^开始养成!?$',1120,1235,392)
            and bright_green(p.im,517,1181)):
        return False
    if p.has(r'租借|金币|借用费用|宝石|购买|支付|回复训练值|训练值不足|放弃|道具'):
        return False
    if vivid(p.im,(49,929,106,985),23,86) > .012:
        return False
    price = re.search(r'消耗(\d{1,2})训练值开始养成',p.text)
    return bool(price and int(price[1]) in (15,30) and int(price[1]) <= plan.get('tp_limit',30))


def setup_action(p, plan, assets, state):
    """Return a non-spending navigation action. TP submission is a distinct step."""
    if pos := home_portal(p):
        if state.get('entered'):
            raise Hold('本局已开始，已返回主页，禁止再开一局')
        return 'home', pos
    if p.has('^新剧本$') and p.has('已追加新剧本') and (pos:=p.point('关闭',840,1010)):
        return 'new-scenario',pos
    if p.has('^选择养成模式$') and p.has('普通模式') and p.has('技能考试'):
        # Preserve the active event course, never navigate the store.
        if p.has('确定',1100) and bright_green(p.im,518,1183):
            return 'mode', (518,1183)
    if p.has('选择剧本',120,214) and p.has('继续',1030,1132) and bright_green(p.im,360,1080):
        if not (p.has(r'U\.?A\.?F\.?|运动员闪耀',484,992) and p.has('15项|运动会',785,990)):
            raise Hold('请先选中 UAF 剧本，未进入其他剧本')
        return 'scenario', (360,1080)
    if p.has('自动选择确认') and p.has('包含借用'):
        if vivid(p.im,(279,689,331,742),26,82) > .005:
            return 'uncheck-rental',(305,711)
        if bright_green(p.im,518,835):
            return 'own-only',(518,835)
    if p.has('选择继承优俊少女|契合度',136,218) and p.has('因子一览',1020,1130):
        if p.has('请选择',690,855) and p.has('自动选择',910,1030) and bright_green(p.im,518,973):
            return 'auto-parents',(518,973)
        changed = sum(s=='更改' and 860<y<922 for s,_,y in p.labels)
        if changed==2 and bright_green(p.im,360,1080) and not p.has('租借|消耗|借用|请选择'):
            return 'parents',(360,1080)
    return None
