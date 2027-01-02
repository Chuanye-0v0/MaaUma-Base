"""Clock decisions for a portrait host with an already submitted race.

Use the same result reader, cost preview and run ledger as L'Arc. Opening the
dialog is distinct from consuming a clock. No shop or currency route exists.
"""
from __future__ import annotations

import hashlib
import re

from ..auto_trainer import race_clock_retry as clock
from ..auto_trainer.race_retry_budget import ClockBudget, retry_mode
from .screen import Hold, bright_green


def _wait(host, message, limit=6):
    host._retry_reads = getattr(host, '_retry_reads', 0) + 1
    if host._retry_reads > limit:
        raise Hold(message)
    host.log.wait(.38)
    return True


def _log(host, role, cause, detail, **extra):
    host.log.event('race-retry', turn=host.state['turn'], category=role, reason=cause,
                   message=detail, **extra)


def _dispatch(host, page, race, budget, role, proof):
    # Bind the checked resource and cap to the same pending receipt, even
    # when the host is restarted before the result animation completes.
    cost = proof['before'] - proof['after']
    point = clock.retry_point(proof)
    if not (clock.valid_cost(proof) and cost in (0, 1) and cost <= budget.allowed_remaining
            and type(proof.get('rank')) is int and proof['rank'] > 1
            and type(proof.get('remaining')) is int and proof['remaining'] > 0
            and bright_green(page.im, *point)):
        raise Hold('未确认本场重赛的名次、次数或闹钟消耗，未提交')
    digest = hashlib.sha256(page.im.tobytes()).hexdigest()
    tap = dict(coordinate_name=clock.ACTION_ID, x=point[0], y=point[1], scaled=False)
    receipt = dict(source_sha256=digest, x=point[0], y=point[1], scaled=False)
    decision = dict(reason='retry_lost_race', tap=tap, evidence={'clock_retry': proof})
    host.log.check()
    budget.observe(dict(receipt, outcome='pending'), decision)
    host.save(race={**race, 'phase':'submitted', 'retry_phase':'sent',
                    'last_retry_remaining':proof['remaining'], 'attempts':race.get('attempts',0)+1})
    host._retry_reads = 0
    host.tap('confirm-race-retry', point, limit=1)
    budget.observe(dict(receipt, outcome='confirmed'), decision)
    host.save(clock_budget=budget.snapshot())
    _log(host, role, 'clock' if cost else 'free',
         f"第 {host.state['turn']+1} 回合 · " + ('已用 1 个闹钟重赛' if cost else '免费重赛')
         + f" · 本局已用 {budget.used}/{budget.config['max_clock_uses']}",
         cost=cost, remaining=budget.remaining)
    host.log.wait(.70)
    return True


def decline_disabled_retry(host, page):
    """Only a saved explicit off rule may dismiss an unsolicited dialog."""
    race = host.state.get('race') or {}
    config = host.plan.get('race_retry')
    if not race or not config or race.get('phase') != 'ranked':
        return False
    role = host._clock_category()
    if not role or retry_mode(config, role) != 'off':
        return False
    # A ranked page never authorizes an additional retry or clock use.
    return handle_retry(host, page, role, decline_only=True)


_RESOURCE = re.compile('萝卜|宝石|钻石|购买|充值|支付|商店|补充道具|兑换')
_COST_WORD = re.compile('购买|充值|支付|商店|补充|兑换|消耗|使用|持有|余额|不足|需要|付费|确认|扣除')


def _standings_text(labels):
    """Disambiguate the race title and runner names on a paired result page.

    Result OCR can drop characters inside a name. Keep amounts, standalone
    currencies and purchase language even where a dialog could overlap a row.
    """
    popularity = [y for s, x, y in labels if x >= 520 and re.search('人气第', s)]
    # 钻石 is also currency. Only drop the complete Diamond Stakes title in
    # the title strip with its course and standings, never on a retry prompt.
    left, top, right, bottom = clock.RESULT_TITLE_ROIS[0]
    title = next(((s, x, y) for s, x, y in labels
                  if s == '钻石锦标赛' and left <= x < right and top <= y < bottom), None)
    if (title and any(625 <= y <= 1100 for y in popularity)
            and any(550 <= y < 610 and s.startswith('东京草地3400米') for s, _, y in labels)
            and not any(_COST_WORD.search(s) for s, _, _ in labels)):
        labels = [row for row in labels if row != title]
    return '\n'.join(s for s, x, y in labels if not (
        265 <= x <= 505 and 610 <= y <= 1125
        and len(s) > 2 and s.isalpha() and _RESOURCE.search(s) and not _COST_WORD.search(s)
        and any(abs(row - y) <= 56 for row in popularity)))


def handle_retry(host, page, role, *, decline_only=False):
    """Return True only when this frame is owned by retry handling."""
    state = host.state
    race, pending = state.get('race') or {}, state.get('pending') or {}
    config = host.plan.get('race_retry')
    if (not race or not pending or race.get('turn') != state['turn'] or pending.get('turn') != state['turn']
            or pending.get('action') != 'race:' + (race.get('name') or 'goal')
            or race.get('phase') not in (('ranked',) if decline_only else ('submitted','result'))):
        return False
    phase = race.get('retry_phase')
    text = '\n'.join(s for s, _, _ in page.labels)
    prompt = clock.retry_prompt_visible(text)
    if decline_only and (not prompt or not config or retry_mode(config, role) != 'off'):
        return False
    paired = page.has('重新挑战', 1050, 1265, 0, 360) and page.has('下一页', 1060, 1265, 361, 704)
    if phase == 'sent' and not prompt:
        if paired and not page.has('首战告捷|^第?1名$', 0, 431):
            return _wait(host, '重赛已提交，等待比赛画面更新')
        if page.has('查看结果|观看结果|直接显示结果|点击画面|^点击!?$|比赛开始'):
            if (page.has('查看结果|观看结果|直接显示结果', 1090)
                    and page.has('前往赛事|参赛优俊少女|前往比赛')):
                budget = ClockBudget(host.log.root, config, portrait=(host.dev.serial, state['turn']))
                if budget.retry_pending:
                    budget.observe_page(
                        dict(reason='view_race_result', route_state='race_preview'),
                        dict(text_status='ok', visible_text=text,
                             source_image_sha256=hashlib.sha256(page.im.tobytes()).hexdigest()))
                    host.save(clock_budget=budget.snapshot())
            host.save(race={**race, 'retry_phase': None})
            host._retry_reads = 0
        return False
    if phase == 'declined':
        return _wait(host, '已取消重赛，等待返回结果页') if prompt else False
    if not (paired or prompt):
        return False

    mode = retry_mode(config, role)
    if not prompt and mode == 'off':
        return False
    if phase == 'opening' and not prompt:
        return _wait(host, '重赛窗口尚未打开，请查看比赛结果')
    if paired and not prompt:
        text = _standings_text(page.labels)
    if _RESOURCE.search(text):
        raise Hold('重赛画面涉及购买或其他资源，已保留现场')
    reader = getattr(host.eyes, 'ocr', None)
    if prompt:
        # The saved race and pending turn already identify this result, even
        # after a restart. The current prompt is sufficient to price the retry.
        proof = clock.read_retry(page.im, text, reader=reader) if mode != 'off' else None
        previous = race.get('last_retry_remaining')
        if (phase == 'sent' and proof is None or
                previous is not None and proof and proof['remaining'] >= previous):
            return _wait(host, '闹钟重赛已提交，等待次数更新')
        if proof:
            # A ledger reservation affects only a new confirmation, never
            # the winner's Next button or declining an unwanted retry.
            budget = ClockBudget(host.log.root, config, portrait=(host.dev.serial, state['turn']))
            budget.for_race(role)
            budget.observe_retry_progress(proof['remaining'])
            if proof['before'] - proof['after'] <= budget.allowed_remaining:
                if budget.retry_pending:
                    raise Hold('上次闹钟使用结果未确认，未重复提交')
                return _dispatch(host, page, race, budget, role, proof)
        if mode != 'off' and proof is None and getattr(host, '_retry_reads', 0) < 2:
            return _wait(host, '等待闹钟消耗信息')
        cancel = clock.decline_retry(page.im, text)
        if not cancel or not page.has('^取消$', 730, 1250, 38, 368):
            raise Hold('重赛弹窗未核实，未消耗闹钟')
        host.save(race={**race, 'retry_phase':'declined'})
        host.tap('cancel-race-retry', clock.decline_point(cancel), limit=1)
        reason = ('本类赛事已关闭重赛' if mode == 'off' else '没有可用的免费机会、预算不足或价格未确认')
        _log(host, role, 'declined', reason + '，保留本场结果')
        host._retry_reads = 0
        host.log.wait(.45)
        return True

    if race.get('last_retry_remaining') == 1:
        return False
    entry, candidate = clock.read_result_entry_and_candidate(page.im, text, reader=reader, ordinary=True)
    if entry is None and role == 'debut':
        # Some early result frames lack the full standings. The original
        # debut-only recognizer still requires the title and a losing rank.
        entry = clock.read_result_entry(page.im, text, reader=reader)
    if entry is None:
        # The right button may become legible before the losing rank and
        # left button have finished painting. Never spend on a partial read.
        first_win = role in ('debut', 'maiden')
        won = page.has('首战告捷|^第?1名$', 0, 431)
        uncertain = candidate.get('retry_enabled') if candidate else first_win and not won
        if uncertain and getattr(host, '_retry_reads', 0) < 2:
            return _wait(host, '等待重赛入口可用')
        host._retry_reads = 0
        if candidate or first_win and not won:
            _log(host, role, 'no_entry', '未确认可重赛的失利名次及可用按钮，继续核对下一回合资格',
                 rank=(candidate or {}).get('rank'), button_enabled=(candidate or {}).get('retry_enabled'))
        return False
    host.save(race={**race, 'retry_phase':'opening'})
    host._retry_reads = 0
    host.tap('open-race-retry',clock.entry_point(entry),limit=1)
    _log(host, role, 'open', '已识别失利结果，打开重赛窗口核对消耗', rank=entry.get('rank'))
    host.log.wait(.5)
    return True
