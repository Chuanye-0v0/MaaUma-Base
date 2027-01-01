"""Shared non-consuming reversible modal dismissal and interrupted-career re-entry."""
from __future__ import annotations

import re

from .screen import Hold, bright_green, continue_career_modal_point, home_portal, sibling_home_tab_portal

_SPEND_OR_ERROR = (
    '购买|支付|宝石|萝卜|训练值不足|回复训练值|使用闹钟|闹钟|网络错误|返回标题|标题画面'
)


def _has_spend_or_error(p):
    from .tp import is_tp_prompt
    return bool(p.has(_SPEND_OR_ERROR) or is_tp_prompt(p))


def passive_guide(image, tokens, *, ocr=None):
    """Return only a verified guide control, never a button in the illustration."""
    from bridges.skills.backend.core.passive_tutorial import detect
    guide = detect(image, tokens, ocr=ocr)
    if not guide:
        return None
    # The illustration can describe purchases or ask a question. Block actual
    # confirmation controls and account dialogs, not ordinary explanatory text.
    for t in tokens:
        if t.get('confidence', 0) < .56:
            continue
        word = re.sub(r'\s+', '', t['text'])
        if (re.fullmatch(r'取消|确认|确定|支付|购买|充值|重试|验证码|密码|登录|回复训练值|使用道具确认|借用确认', word)
                or re.search(r'确认支付|是否购买|账号在.*登录|重新登录|网络连接错误|连接已断开', word)):
            return None
    return guide


def handle_passive_guide(career, p):
    """Run before setup recognition, including a guide covering the deck."""
    from .flow import NEXT_HANDLER
    from bridges.skills.backend.core.passive_tutorial import pager_identity
    guide = passive_guide(p.im, p.info.get('tokens', ()),
                          ocr=getattr(getattr(career, 'eyes', None), 'engine', None))
    if not guide:
        if pager_identity(p.im):
            # No click through a partially visible or contradictory footer.
            return career._unrecognized(p)
        career._last_guide = None
        return NEXT_HANDLER
    key = guide['content_key']
    if getattr(career, '_last_guide', None) == key and career._guide_waits < 5:
        # Don't re-tap during the slide/fade or reuse this frame for setup.
        career._guide_waits += 1
        career.log.wait(.25)
        return career._acted()
    career.tap(guide['action_id'], tuple(guide['point']), limit=max(3,guide['page_count']))
    career._last_guide, career._guide_waits = key, 0
    career.log.event('tutorial', page=guide['page_index'], pages=guide['page_count'],
                     message=f"功能说明 {guide['page_index']}/{guide['page_count']} · {guide['button']}")
    return career._acted()


def recover_network_disconnect(career, p) -> bool:
    """Safely retry or return-to-title on transient network disconnects (capped at 3 consecutive)."""
    from .portrait import _safe_network_recovery_action
    text = p.text.replace('|', '').replace('登陆', '登录')
    action = _safe_network_recovery_action(p, text)
    if action is None:
        if p.labels and not p.has('加载中|连接中|正在启动游戏') and not getattr(career, '_rollover_reads', 0):
            career._network_recoveries = 0
        return False
    kind, pt = action
    attempt = getattr(career, '_network_recoveries', 0) + 1
    career._network_recoveries = attempt
    if kind == 'return_title':
        if career.state.get('entry_pending') and not career.state.get('entered'):
            career.save(entry_disconnected=True)
        career.log.event(
            'network-reconnect',
            kind='return_title',
            attempt=attempt,
            message='检测到网络断开弹窗，已自动点击返回标题页面并重新进入',
        )
        career.tap('network-return-title', pt, limit=3)
        career._rollover_reads = 60
        career._title_started = False
        career.log.wait(1.0)
        return True
    career.log.event(
        'network-reconnect',
        kind='retry',
        attempt=attempt,
        message='检测到网络错误弹窗，已自动点击重试',
    )
    career.tap('network-retry', pt, limit=3)
    career.log.wait(1.2)
    return True


def dismiss_date_change(career, p):
    """Follow only the rollover we just observed. Never choose an account."""
    if not _has_spend_or_error(p) and not p.has('密码|验证码|账号.*其他设备|同意协议'):
        if (p.has('^兑换积分到期通知$', 300, 500) and p.has('^前往招募$', 750, 935, 390, 685)
                and (close := p.point('^关闭$', 750, 935, 60, 340))):
            career.tap('rollover-close-expiry', close, limit=2)
            career.log.wait(.65)
            return True
        if (p.has('^优俊月享$', 300, 500) and p.has('^购买$', 750, 935, 390, 685)
                and (cancel := p.point('^取消$', 750, 935, 60, 340))):
            career.tap('rollover-cancel-offer', cancel, limit=2)
            career.log.wait(.65)
            return True
        if (not career.state.get('entered') and p.has('^公告$|^通知$', 0, 150)
                and (close := p.point('^关闭$', 1070, 1265, 195, 520))):
            career.tap('rollover-close-notice', close, limit=2)
            career.log.wait(.65)
            return True
    if (p.has('^日期变化$', 300, 500) and p.has('^日期发生了变化$', 510, 745)
            and not _has_spend_or_error(p) and not p.has('取消|消耗|登录|账号|删除|放弃|确认开局')):
        ok = p.point('^确定$', 740, 960, 220, 500)
        if not ok or not bright_green(p.im, *ok):
            return False
        career.tap('resume-date-rollover', ok, limit=2)
        career._rollover_reads = 60
        career._title_started = False
        career.log.wait(.85)
        return True
    if not getattr(career, '_rollover_reads', 0):
        return False
    career._rollover_reads -= 1
    if p.has('切换账号|选择账号|密码|验证码|重新登录|账号.*其他设备|同意协议'):
        return False
    # Reuse the full title signature. The copyright footer mentions login
    # even on a normal title page, and the start caption blinks.
    from bridges.skills.backend.core.title_screen import title_page
    from bridges.skills.backend.core.passive_skip import continue_point
    title = title_page(p.im, p.info.get('tokens', []))
    if title and not p.has('支付|购买|消耗|取消|确认|退出'):
        if not career._title_started:
            career.tap('rollover-title', tuple(title['point']), limit=1)
            career._title_started = True
        career.log.wait(.7)
        return True
    if p.has('^公告$|^通知$', 0, 150) and (close := p.point('^关闭$', 1070, 1265, 195, 520)):
        career.tap('rollover-close-notice', close, limit=2)
    elif (p.has('^优俊月享$', 300, 500) and p.has('^购买$', 750, 935, 390, 685)
          and (cancel := p.point('^取消$', 750, 935, 60, 340))):
        career.tap('rollover-cancel-offer', cancel, limit=2)
    elif (p.has('^兑换积分到期通知$', 300, 500) and p.has('^前往招募$', 750, 935, 390, 685)
          and (close := p.point('^关闭$', 750, 935, 60, 340))):
        career.tap('rollover-close-expiry', close, limit=2)
    elif (p.has('^获得了$|^登录奖励$|^登陆奖励$')
          and not p.has('消耗|购买|支付|充值|使用|确认|取消|是否|兑换|前往')
          and (skip := continue_point(p.im))):
        career.tap('rollover-skip-reward', tuple(skip), limit=3)
    elif home_portal(p) or p.has('选择养成模式|选择剧本|协助卡编成|支援卡编成|最终确认', 0, 240):
        career._rollover_reads = 0
        return False
    elif (not p.labels or p.has('健康游戏忠告|抵制不良游戏|正在启动游戏|加载中|游戏忠告')):
        career.log.wait(.55)
        return True
    else:
        return False
    career.log.wait(.65)
    return True


def dismiss_unowned_reversible_modal(career, p) -> bool:
    """Safely cancel reversible confirmation/info modals not owned by pending state.

    Never taps confirm/purchase/spend controls. Returns True when a tap was sent.
    """
    if _has_spend_or_error(p):
        return False

    st = career.state
    turn = st.get('turn')
    pending = st.get('pending') or {}
    p_act = pending.get('action') if pending.get('turn') == turn else None

    if p.has('^外出确认$') and p.has('是否外出') and p_act not in ('ryoka_outing', 'outing'):
        cancel = p.point('^取消$', 740, 930, 50, 360) or (202, 835)
        updates = dict(outing_requested=None, outing_confirmed_turn=None, no_friend_outing_turn=turn)
        if getattr(career, 'scenario', None) != 'uaf' and (st.get('outings') or 0) == 0:
            updates['unlocked'] = False
        career.save(**updates)
        career.log.event(
            'outing-fallback-cancel',
            turn=turn,
            message='未确认好友外出节点，已自动取消普通外出并重算本回合',
        )
        career.tap('outing-cancel', cancel, limit=3)
        career.log.wait(.55)
        return True

    if (p.has('^休息确认$|是否休息') and p.has('消耗回合数|休息')
            and (p_act != 'rest' or pending.get('rest_confirmed'))):
        if cancel := p.point('^取消$', 740, 930, 50, 360):
            career.log.event(
                'modal-cancel-rest',
                turn=turn,
                message='发现未登记的休息确认弹窗，已安全取消',
            )
            career.tap('rest-cancel', cancel, limit=3)
            career.log.wait(.55)
            return True

    if p.has('医务室确认|保健室确认|是否前往医务室|是否去医务室') and p_act != 'infirmary':
        if cancel := p.point('^取消$', 740, 930, 50, 360):
            career.log.event(
                'modal-cancel-infirmary',
                turn=turn,
                message='发现未登记的医务室确认弹窗，已安全取消',
            )
            career.tap('infirmary-cancel', cancel, limit=3)
            career.log.wait(.55)
            return True

    if p.has('^(能力详情|养成信息|菜单|赛程|目标详情|选项)$', 0, 260) and (
        close := p.point('^(关闭|取消)$', 920, 1265, 180, 540)
    ):
        career.tap('modal-info-close', close, limit=3)
        career.log.wait(.50)
        return True

    return False


def resume_interrupted_career(career, p) -> bool:
    """Re-enter an already-started career if the game returned to Title/Lobby/继续养成."""
    st = career.state
    if not st.get('entered') or st.get('finishing') or st.get('done'):
        return False
    if _has_spend_or_error(p) or p.has('删除确认|确认放弃|确定要删除|无法恢复'):
        return False

    # Safety boundary: if tapping 养成 landed on new-career setup instead of 继续养成,
    # the in-game career save no longer exists — never start or spend TP under an old round.
    if p.has('^选择养成模式$|选择剧本|选择养成优俊少女|选择继承优俊少女|协助卡编成|支援卡编成|^最终确认$', 0, 240):
        raise Hold('本局记录已开始，但游戏内无进行中养成存档，请点「开始新一轮」重新开局')

    if pos := continue_career_modal_point(p):
        career._align_resume = True
        career.log.event(
            'resume-continue-career',
            turn=st.get('turn'),
            message='确认继续进行中的养成存档',
        )
        career.tap('continue-career', pos, limit=3)
        career.log.wait(1.2)
        return True

    if pos := home_portal(p):
        career._align_resume = True
        career.log.event(
            'resume-from-lobby',
            turn=st.get('turn'),
            message='游戏已回到主页，点击养成恢复当前对局',
        )
        career.tap('resume-lobby-career', pos, limit=3)
        career.log.wait(1.05)
        return True

    if pos := sibling_home_tab_portal(p):
        career._align_resume = True
        career.log.event(
            'resume-lobby-tab',
            turn=st.get('turn'),
            message='游戏在主菜单其他页签，切回主页恢复当前对局',
        )
        career.tap('resume-home-tab', pos, limit=3)
        career.log.wait(1.05)
        return True

    if p.has('^公告$|^通知$', 0, 160) and (close := p.point('^关闭$', 1060, 1268, 190, 530)):
        career.tap('resume-close-notice', close, limit=3)
        career.log.wait(.65)
        return True

    if p.has('日期已变更', 260, 620) and (ok := p.point('^(确定|关闭)$', 740, 960, 220, 500)):
        career.tap('resume-date-rollover', ok, limit=2)
        career.log.wait(.85)
        return True

    if (
        p.has('CRIWARE|著作权|游戏版号|适龄提示|点击屏幕', 940, 1280)
        and not p.has('取消|确定|购买|支付|删除|转移|密码|账号|登录')
    ):
        career.tap('resume-title-start', (360, 1020), limit=3)
        career.log.wait(1.5)
        return True

    return False
