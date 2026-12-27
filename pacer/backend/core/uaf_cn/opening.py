"""Ordinary UAF start using the selected trainee, own parents and in-game deck."""
from difflib import SequenceMatcher
import re
from ..career_runtime.portrait import opening_tp_cost
from ..career_runtime.screen import bright_green, continue_career_modal_point, home_portal, sibling_home_tab_portal
from .device import Hold,vivid


def _alnum_cjk(text):
    return ''.join(re.findall(r'[0-9a-z\u4e00-\u9fff]+', str(text or '').lower()))


def final_trainee_matches(p, plan):
    if not (p.has('^最终确认$', 0, 114) and p.has('普通养成', 180, 260) and bright_green(p.im, 162, 215)):
        return False
    labels_band = [s for s, _, y in p.labels if 260 <= y <= 455]
    band_key = _alnum_cjk(''.join(labels_band))
    name_key = _alnum_cjk(plan.get('name'))
    if not name_key or name_key not in band_key:
        return False
    outfit_key = _alnum_cjk(plan.get('outfit'))
    if outfit_key:
        return outfit_key in band_key or any(
            SequenceMatcher(None, outfit_key, _alnum_cjk(lbl)).ratio() >= 0.75
            for lbl in labels_band if _alnum_cjk(lbl)
        )
    return True


def ready_to_spend(p, plan):
    """Only the standard UAF final entry, never double-reward, refill or rentals."""
    if not (p.has('^最终确认$',0,112) and p.has(r'U\.?A\.?F\.?READYGO|运动员闪耀',90,206)
            and p.has('普通养成',180,260) and bright_green(p.im,162,215)
            and p.has(re.escape(plan['name']),290,443) and p.has('^开始养成!?$',1120,1235,392)
            and bright_green(p.im,517,1181)):
        return False
    if p.has(r'宝石|购买|支付|回复训练值|训练值不足|确认放弃|使用道具'):
        return False
    if vivid(p.im,(49,929,106,985),23,86) > .012:
        return False
    price = opening_tp_cost(p)
    return bool(price in (15,30) and price <= plan.get('tp_limit',30))


def auto_plan_dismiss_action(p):
    """Dismiss the game's built-in auto-plan prompt/modal in any lifecycle phase."""
    if p.has('读取确认', 310, 480) and p.has('参赛计划') and (pos := p.point('^取消$', 760, 915, 25, 360)):
        return 'cancel-auto-plan', pos
    if p.has('^参赛计划$', 0, 114) and p.has('我的参赛计划', 1000, 1145) and (pos := p.point('^关闭$', 1110, 1260, 190, 530)):
        return 'close-auto-plan', pos
    return None


def normal_tab_action(p):
    """The built-in trainer remembers its tab between careers."""
    if not (p.has('^最终确认$',0,114) and p.has(r'U\.?A\.?F\.?READYGO|运动员闪耀',90,206)):
        return False
    if bright_green(p.im,162,215) or p.has('^开始养成!?$',1120,1250,392):
        return False
    auto = p.has('自主训练养成开始',1100,1255,355)
    return bool((p.has('普通养成',180,260) or auto)
                and (bright_green(p.im,530,215) or auto))


def setup_action(p, plan, assets, state):
    """Return a non-spending navigation action. TP submission is a distinct step."""
    if act := auto_plan_dismiss_action(p):
        return act
    if normal_tab_action(p):
        return 'switch-normal-career', (190, 215)
    if pos := continue_career_modal_point(p):
        name_key = _alnum_cjk(plan.get('name'))
        if not state.get('entered') and name_key and name_key not in _alnum_cjk(p.text):
            raise Hold('游戏内已有其他马娘的未完成养成存档，请先完成或手动处理后再开新局')
        return 'continue-career', pos
    if pos := home_portal(p):
        if state.get('entered'):
            raise Hold('本局已开始，已返回主页，禁止再开一局')
        return 'home', pos
    if pos := sibling_home_tab_portal(p):
        if state.get('entered'):
            raise Hold('本局已开始，已返回主菜单，禁止再开一局')
        return 'home-tab', pos
    if p.has('^新剧本$') and p.has('已追加新剧本') and (pos:=p.point('关闭',840,1010)):
        return 'new-scenario',pos
    if p.has('^选择养成模式$') and p.has('普通模式') and p.has('技能考试'):
        # Preserve the active event course, never navigate the store.
        # Tap the left-upper safe area of 确定 so a late frame cannot hit the 赛事 badge below.
        if p.has('确定',1100) and bright_green(p.im,518,1183) and bright_green(p.im,435,1162):
            return 'mode', (435,1162)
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
        if changed==2 and bright_green(p.im,360,1080) and not p.has('宝石|购买|支付|请选择'):
            return 'parents',(360,1080)
    return None
