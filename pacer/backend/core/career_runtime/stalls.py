"""Opt-in, one-shot recovery at the portrait runner's existing navigation stops."""
from __future__ import annotations

import re
import time

from bridges.skills.backend.core.stall_watch import STALL_SECONDS, StallWatch, pixel_digest
from .screen import Hold, Halt, canonical, continue_career_modal_point, home_portal
from .races import fan_list_visible, race_home
from .presentation import training_visible


class NavigationLimit(Hold):
    """Unwind the handler first. Never resume in the middle of an input."""


# Only reversible navigation and result presentations. A recovery must never
# issue a training, consultation, purchase, clock or event decision.
_NAVIGATION = {
    'open-race', 'open-race-retry', 'select-planned', 'review-race',
    'meet-overview', 'meet-continue', 'meet-details-close', 'goal-continue',
    'preview-return', 'leave-train', 'detail-return', 'detail-back',
    'story-continue', 'tutorial-next', 'tutorial-close', 'result-next',
}
_BLOCK = ('支付|购买|消耗|充值|验证码|密码|登录|登陆|协议|切换账号|其他设备|'
          '连接冲突|网络错误|断开|重试|放弃|删除|重新挑战|闹钟|借用|确认|确定|取消|'
          '回复训练值|使用道具|重新获得因子|指定因子|技能获取|技能点不足|是否')
_STORY_NUDGES = ('story-nudge-3', 'story-nudge-6')


def story_reward(page):
    """A result bubble with a story footer, not a skill button or a choice."""
    return (page.has('跳过',1190) and page.has('缩短版|记录',1190)
            and page.has(r'(?:技能点数|友情槽|体力|速度|耐力|力量|毅力|智力)(?:提升|增加|回复|恢复|降低|减少)了?[0-9]+',920,1160)
            and not page.has(_BLOCK+'|选项效果|^选项$|^关闭$|连接中|加载中|通信错误')
            and not page.has('^(?:休息|休养|外出|技能|商量|医务室|保健室|赛事|训练|比赛|出赛)$',930,1190))


def may_nudge_story(page):
    if page.has(_BLOCK+'|选项效果|^选项$|^关闭$|连接中|加载中|通信错误'):
        return False
    return (not page.has('休息|休养|外出|技能|商量|医务室|保健室|赛事|训练',930,1190)
            or story_reward(page))


def eligible(career, page, *, preview=None):
    state = career.state
    if (not state.get('entered') or state.get('stall_restart')
            or any(state.get(k) for k in (
                'entry_pending', 'refill_flow', 'finishing', 'done', 'factor_worker',
                'mid_pending', 'conversion', 'outing_requested', 'exit_training'))
            or not page.labels or page.has(_BLOCK)):
        return False
    pending = state.get('pending')
    race = state.get('race') or {}
    if preview is not None:
        # Only a verified tab switch can supply this evidence. A purpose
        # string, an ordinary page timeout or a submitted turn cannot.
        return (preview == (state.get('turn'), career.prev) and pending is None
                and not race and not state.get('fan_search')
                and state.get('outing_requested') is None
                and state.get('converted_turn') != state['turn']
                and training_visible(page)
                and not page.has('关闭|帮助|进行商量|可商量次数|选择训练|连接中|加载中|通信错误'))
    if race.get('retry_phase') or (race and race.get('turn') != state.get('turn')):
        return False
    if career.prev in _STORY_NUDGES:
        # Only the post-action result is reversible. Preserve the pending
        # training receipt until the actual successor date is observed.
        if (career.scenario != 'uaf' or race or state.get('fan_search') or not story_reward(page)):
            return False
        return not pending or (
            pending.get('turn') == state['turn'] and isinstance(pending.get('action'),str) and
            re.fullmatch(r'(?:consult:(?:red|blue|yellow|all):(?:red|blue|yellow)\+)?train:[0-4]',
                         pending.get('action','')) is not None)
    if pending:
        # A race can still be on its list even after the confirmation input.
        # Never clear that receipt or authorize a second submission.
        if (pending.get('turn') != state['turn'] or not race
                or pending.get('action') != 'race:' + (race.get('name') or 'goal')):
            return False
        if race.get('phase') == 'submitted':
            return (career.prev in (None, 'confirm-race') and fan_list_visible(page)
                    and page.has('^参赛$', 970, 1160))
        if race.get('phase') not in ('ranked', 'result'):
            return False
    return career.prev in _NAVIGATION


class PortraitWatch:
    def __init__(self, career):
        self.career = career
        self.watch = StallWatch(career.dev.serial, None)
        self.banner_epoch = getattr(career.dev, 'banner_epoch', 0)
        self.page = None
        self.last_read = None
        self.preview = None

    def observe(self, page, *, preview=None):
        now = time.monotonic()
        # Time in a worker, a slow capture or a suspended process is not a
        # sequence of observations. Never carry the clock across such gaps.
        # Raw preview reads bypass page(). Start a new observation window at
        # their verified timeout, never count the pre-tap page or OCR time.
        epoch = getattr(self.career.dev, 'banner_epoch', 0)
        reset = (preview is not None or self.last_read is None or now - self.last_read > 5
                 or epoch != self.banner_epoch)
        self.banner_epoch = epoch
        self.last_read = now
        self.page = page
        self.preview = preview
        elapsed = self.watch.track(pixel_digest(page.im), now, waiting=reset)
        if elapsed >= STALL_SECONDS and eligible(self.career, page):
            raise NavigationLimit('局内画面长时间没有变化')

    def _verify(self):
        c = self.career
        c.log.check()
        if c.dev.serial != self.watch.endpoint:
            raise Halt('模拟器已变更，不重启游戏')
        c.dev.foreground()
        raw = c.dev.read_adb_frame()
        if raw.shape[1::-1] != c.dev.size:
            raise Halt('独立截图分辨率已变更，未重启游戏')
        image = canonical(raw)
        c.log.check()
        if pixel_digest(image) != self.watch.frame:
            raise Hold('独立截图与停滞画面不一致，未重启游戏，请核对截图通道')

    def recover(self, error):
        c = self.career
        page = self.page
        if (page is None or c.dev.last_frame is not page.im or not eligible(c, page, preview=self.preview)
                or time.monotonic() - self.last_read > 5):
            raise Hold(str(error)) from error
        self._verify()
        c.log.event('stall-observe', turn=c.state['turn'], message='页面未推进，暂停点击并复核画面是否连续静止 30 秒')
        # No inputs, including landscape skip. A changing frame is not a
        # confirmed freeze and does not grant another tap past the normal cap.
        while self.last_read - self.watch.since < STALL_SECONDS:
            c.log.check()
            frame = c.dev.capture(.75, allow_landscape_skip=False)
            now = time.monotonic()
            if now - self.last_read > 5 or pixel_digest(frame) != self.watch.frame:
                raise Hold(str(error)) from error
            self.last_read = now
        self._verify()
        c.log.check()
        if self.preview is not None and not eligible(c, page, preview=self.preview):
            raise Hold(str(error)) from error
        record = dict(turn=c.state['turn'], action=c.prev, seconds=round(self.last_read-self.watch.since, 2),
                      status='requested')
        # Save before force-stop. A lost ADB response, pause or process restart
        # cannot issue a second command sequence for this career.
        c.save(stall_restart=record)
        c.log.event('stall-restart', **record, message='已复核画面静止 30 秒，仅重启当前实例的游戏并尝试接回本局')
        c.dev.restart_game()
        c.save(stall_restart={**record, 'status': 'launched'})
        if self.preview is None:
            reconnect(c)
        else:
            reconnect(c, preview_turn=record['turn'])
        c.save(stall_restart={**record, 'status': 'resumed'})
        c.log.event('stall-resumed', turn=record['turn'], message='游戏已恢复到育成画面，按原局进度继续')


def reconnect(c, *, preview_turn=None):
    """Use the existing title, lobby and continue-career handlers, never setup."""
    from .modals import dismiss_date_change, resume_interrupted_career

    c.idle = c.repeats = 0
    c.prev = c._transition_budget = None
    c.last_story, c.unchanged_story = None, 0
    c._rollover_reads, c._title_started = 60, False
    c._opened_review = None
    race = c.state.get('race') or {}
    c._resumed_race_menu = race.get('phase') in ('menu', 'ready') and not c.state.get('pending')
    after_story = (c.state.get('stall_restart') or {}).get('action') in _STORY_NUDGES
    continued = False
    for _ in range(60):
        page = c.page(.7)
        if page.has('验证码|密码|切换账号|选择账号|重新登录|同意协议|其他设备|登录失效|确认支付|购买确认'):
            raise Halt('游戏已重启，需要手动核对账号或确认窗口')
        if dismiss_date_change(c, page):
            continue
        if page.has('选择养成模式|选择剧本|选择养成优俊少女|选择继承优俊少女|协助卡编成|最终确认', 0, 240):
            raise Hold('重启后未找到原局，未开始新养成')
        if continue_career_modal_point(page):
            if not continued:
                continued = resume_interrupted_career(c, page)
            continue
        if home_portal(page) or page.has('^公告$|^通知$', 0, 160):
            resume_interrupted_career(c, page)
            continue
        # The official title footer mentions real-name registration. On a
        # partially rendered title wait for the full title_page signature.
        if page.has('账号登录|登录游戏|同意并继续|实名认证|登录过期|切换区服', 0, 1100):
            raise Halt('重启后等待手动登录，未选择账号')
        if page.has('实名|登录体验', 1100, 1280):
            continue
        if preview_turn is not None:
            # Never adopt a new date after an ambiguous input, even on turn
            # zero. A restored training tab goes to the normal back-to-home
            # handler; the interrupted survey/decision stack is gone.
            c._align_resume = False
            if not (c.home_visible(page) or training_visible(page)) or page.has(_BLOCK):
                continue
            hud = c.eyes.hud(page.im)
            if hud.get('turn') is None:
                continue
            if (hud['turn'] != preview_turn or hud.get('race_day')
                    or c.state.get('turn') != preview_turn or c.state.get('pending')):
                raise Hold('重启后训练日期与原回合不符，未继续操作')
            c._rollover_reads = 0
            return
        if after_story and c.state.get('pending') and (c.home_visible(page) or race_home(page)):
            day = c.eyes.hud(page.im).get('turn')
            if day is None:
                continue
            if day != c.state['turn'] + 1:
                raise Hold('重启后未核实训练的下一回合，已保留原操作，不重复训练')
        if (c.in_career_screen(page) or race_home(page) or fan_list_visible(page)
                or (after_story and story_reward(page))):
            if fan_list_visible(page) and c.state.get('pending'):
                raise Hold('重启后仍停在已提交的赛事列表，未再次参赛，请核对原局')
            # Automatic restart is not authorization to skip intervening days
            # through the normal manual takeover alignment.
            c._align_resume = False
            c._rollover_reads = 0
            return
    raise Hold('游戏已重启，尚未确认返回原局，请手动进入育成后继续本轮')
