"""One zero-cost Free Gacha visit with durable journal and strict spend locks."""
from __future__ import annotations

import json
from pathlib import Path
import time
from uuid import uuid4

from core.action_recovery import ReobserveBudget, ReobserveRequired, failure_details
from core.free_gacha import validate_options

MUTATIONS = {'confirm_free_pull'}
MAX_PULLS_PER_VISIT = 4
MAX_BANNER_SWIPES = 24
MAX_SETTLEMENT_TAPS = 45


def atomic_save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    for attempt in range(6):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


class Journal:
    def __init__(self, path, endpoint, options):
        self.path = Path(path)
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding='utf8'))
            if (self.state.get('version') != 1
                    or self.state.get('endpoint') != endpoint
                    or self.state.get('options') != options):
                raise RuntimeError('free_gacha_source_mismatch')
        else:
            self.state = dict(
                version=1,
                endpoint=endpoint,
                options=options,
                status='running',
                entered=False,
                finished=False,
                pending=None,
                selected_pull=None,
                pulls_completed=0,
                total_drawn=0,
                visited_banners=[],
                seen_kinds=[],
                cancelled_banners=[],
                skip_reason=None,
                history=[],
            )
            self.save()

    def save(self):
        atomic_save(self.path, self.state)

    def settle(self, observed):
        pending = self.state.get('pending')
        if not pending:
            return True
        if observed.get('page') == 'gacha_results':
            pull_count = int(pending.get('pull_count') or 0)
            self.state['pulls_completed'] += 1
            self.state['total_drawn'] += pull_count
            self.state['history'].append(
                dict(**pending, resolution='results_observed', observed_frame=observed.get('frame_sha256'))
            )
            self.state['pending'] = None
            self.state['selected_pull'] = None
            self.save()
            return True
        return False


class FreeGachaRunner:
    def __init__(self, device, emit, stop, *, options=None, journal=None):
        self.device, self.emit, self.stop = device, emit, stop
        self.options = validate_options(options)
        self.book = Journal(journal or Path(device.output_dir) / 'free-gacha-state.json', device.endpoint, self.options)
        device.gacha_state = self.book.state
        device.gacha_options = self.options

    def run(self):
        state = self.book.state
        result = dict(
            kind='free_gacha',
            ok=False,
            game_task_complete=False,
            records=[],
            state_path=str(self.book.path.resolve()),
            pending=bool(state['pending']),
        )
        observed = None
        reads = 0
        badge_wait_done = False
        settlement_taps = 0
        no_badge_streak = None  # (page_key, consecutive_false_count)
        last_swiped_sig = None
        replans = ReobserveBudget()

        def need_second_no_badge_frame(page_key):
            nonlocal observed, no_badge_streak
            count = (no_badge_streak[1] + 1) if (no_badge_streak is not None and no_badge_streak[0] == page_key) else 1
            no_badge_streak = (page_key, count)
            if count < 2:
                if self.stop.wait(0.25):
                    raise RuntimeError('operator_stop')
                observed = self.device.capture()
                return True
            return False

        def step(action):
            nonlocal observed, reads, no_badge_streak, last_swiped_sig
            no_badge_streak = None
            prev_sig = observed.get('banner_signature')
            candidate = observed['actions'][action]
            if action == 'open_free_pull':
                state['selected_pull'] = dict(
                    pull_count=candidate.get('pull_count'),
                    banner_kind=observed.get('banner_kind'),
                    banner_signature=observed.get('banner_signature'),
                )
            if action in MUTATIONS:
                if state['pending']:
                    raise RuntimeError('free_gacha_transaction_pending')
                selected = state.get('selected_pull') or {}
                state['pending'] = dict(
                    action_id=action,
                    status='intent',
                    transaction_id=uuid4().hex,
                    frame_sha256=observed['frame_sha256'],
                    pull_count=selected.get('pull_count'),
                    banner_kind=selected.get('banner_kind'),
                    jewels_before=observed.get('free_jewels'),
                )
            self.book.save()
            self.emit(dict(
                type='progress',
                phase='free_gacha',
                action_id=action,
                message={
                    'open_gacha': '免费招募：打开招募页面',
                    'open_free_pull': '免费招募：点击免费招募按钮',
                    'open_pickup_settings': '免费招募：打开十选二精选设置',
                    'confirm_pickup': '免费招募：确认精选对象',
                    'cancel_pickup': '免费招募：取消精选对象设置',
                    'confirm_free_pull': '免费招募：确认零消耗免费抽取',
                    'cancel_confirm': '免费招募：取消非免费确认弹窗',
                    'next_banner': '免费招募：切换下一个卡池横幅',
                    'back_to_hub': '免费招募：从招募结果返回卡池',
                    'return_home': '免费招募：返回主页',
                    'skip_promotion': '免费招募：跳过精选招募展示',
                }.get(action, '免费招募：勾选精选槽位' if action.startswith('pickup_slot_') else '免费招募：读取并推进'),
            ))
            try:
                receipt = self.device.step(action, self.stop, observed)
            except Exception as error:
                outcome = getattr(error, 'action_outcome', {})
                if (action in MUTATIONS and outcome.get('execution_status') == 'not_executed'
                        and outcome.get('input_attempts') == 0 and outcome.get('acknowledged_inputs') == 0):
                    state['history'].append(dict(**state['pending'], resolution='explicit_zero_input', outcome=outcome))
                    state['pending'] = None
                    self.book.save()
                elif action in MUTATIONS and state['pending']:
                    state['pending']['outcome'] = outcome
                    if outcome.get('execution_status') == 'uncertain':
                        state['pending']['status'] = 'uncertain'
                    self.book.save()
                raise
            result['records'].append(receipt)
            outcome = receipt.get('action_outcome') or {}
            if receipt.get('performed') is not True or outcome.get('execution_status') not in (None, 'executed'):
                raise RuntimeError('free_gacha_input_not_acknowledged')
            if action in MUTATIONS:
                state['pending'].update(status='submitted', outcome=outcome)
            if action == 'cancel_confirm':
                sig = (state.get('selected_pull') or {}).get('banner_signature')
                if sig and sig not in state['cancelled_banners']:
                    state['cancelled_banners'].append(sig)
                state['selected_pull'] = None
            state['history'].append(dict(
                action_id=action,
                receipt_path=receipt.get('receipt_path'),
                source_frame_sha256=receipt.get('source_frame_sha256'),
            ))
            self.book.save()
            observed = receipt['observation']
            last_swiped_sig = prev_sig if action == 'next_banner' else None
            reads = 0

        try:
            observed = self.device.capture()
            for _ in range(200):
                if self.stop.is_set():
                    raise RuntimeError('operator_stop')
                result['last_observation'] = observed
                page = observed.get('page')
                if page in {'connection_conflict', 'connection_interrupted'}:
                    raise RuntimeError('account_connection_conflict' if page == 'connection_conflict' else 'connection_interrupted')

                if not self.book.settle(observed):
                    no_badge_streak = None
                    if page == 'promotion' and 'skip_promotion' in observed.get('actions', {}):
                        action = 'skip_promotion'
                    elif page == 'popup' and 'close_popup' in observed.get('actions', {}):
                        action = 'close_popup'
                    elif page == 'notice' and 'close_notice' in observed.get('actions', {}):
                        action = 'close_notice'
                    elif page == 'story_unlock' and 'close_story' in observed.get('actions', {}):
                        action = 'close_story'
                    elif page == 'date_change' and 'confirm_date_change' in observed.get('actions', {}):
                        action = 'confirm_date_change'
                    elif page == 'unknown' and 'advance_draw' in observed.get('actions', {}) and settlement_taps < MAX_SETTLEMENT_TAPS:
                        settlement_taps += 1
                        action = 'advance_draw'
                    else:
                        if reads >= 12 or self.stop.wait(0.3):
                            raise RuntimeError('operator_stop' if self.stop.is_set() else 'free_gacha_settlement_timeout')
                        reads += 1
                        observed = self.device.capture()
                        continue
                    try:
                        step(action)
                        replans.executed()
                    except ReobserveRequired as error:
                        observed = replans.accept(error)
                    continue

                settlement_taps = 0
                if page in {'unknown', 'loading'}:
                    no_badge_streak = None
                    if reads >= 12 or self.stop.wait(0.3):
                        raise RuntimeError('operator_stop' if self.stop.is_set() else 'free_gacha_state_not_observed')
                    reads += 1
                    observed = self.device.capture()
                    continue

                action = None
                if page == 'promotion':
                    action = 'skip_promotion'
                elif page == 'notice':
                    action = 'close_notice'
                elif page == 'story_unlock':
                    action = 'close_story'
                elif page == 'popup':
                    action = 'close_popup'
                elif page == 'date_change':
                    action = 'confirm_date_change'
                elif page == 'gacha_results':
                    action = 'back_to_hub'
                elif page == 'home':
                    scope = self.options['scope']
                    if (
                        not state['finished']
                        and state.get('status') != 'complete'
                        and not state['entered']
                        and scope == 'auto'
                        and observed.get('footer_free_badge') is False
                    ):
                        if need_second_no_badge_frame(('home', None)):
                            continue
                        state['finished'] = True
                        state['skip_reason'] = 'no_free_pull_available'
                    else:
                        no_badge_streak = None
                    if state['finished'] or state.get('status') == 'complete':
                        state['status'] = 'complete'
                        self.book.save()
                        skipped = state['pulls_completed'] == 0
                        return dict(
                            result,
                            ok=True,
                            game_task_complete=not skipped,
                            skipped=skipped,
                            skip_verified=skipped,
                            skip_reason=state['skip_reason'] if skipped else None,
                            pending=False,
                            pulls_completed=state['pulls_completed'],
                            total_drawn=state['total_drawn'],
                            reason='free_gacha_skipped_home_verified' if skipped else 'free_gacha_home_verified',
                            last_observation=observed,
                        )
                    action = 'open_gacha'
                elif page == 'gacha_confirm':
                    no_badge_streak = None
                    if (observed.get('verified_free_confirm') is True
                            and not observed.get('cost_detected')
                            and 'confirm_free_pull' in observed.get('actions', {})
                            and state.get('selected_pull')):
                        action = 'confirm_free_pull'
                    else:
                        action = 'cancel_confirm'
                elif page == 'gacha_pickup_select':
                    from core.free_gacha import DEFAULT_PICKUP_SLOTS
                    slots = list(self.options.get('pickup_slots') or DEFAULT_PICKUP_SLOTS)
                    clicked = state.setdefault('pickup_slots_clicked', [])
                    if self.options.get('auto_custom_pickup', True) is False or state.get('custom_pickup_configured'):
                        action = 'cancel_pickup'
                    else:
                        next_slot = next((s for s in slots if s not in clicked), None)
                        if next_slot is not None:
                            action = f'pickup_slot_{next_slot}'
                        elif 'confirm_pickup' in observed.get('actions', {}):
                            state['custom_pickup_configured'] = True
                            action = 'confirm_pickup'
                        elif reads < 4:
                            reads += 1
                            if self.stop.wait(0.3):
                                raise RuntimeError('operator_stop')
                            observed = self.device.capture()
                            continue
                        else:
                            state['custom_pickup_configured'] = True
                            action = 'cancel_pickup'
                elif page == 'gacha_hub':
                    state['entered'] = True
                    sig = observed.get('banner_signature')
                    kind = observed.get('banner_kind', 'unknown')
                    if kind not in state['seen_kinds']:
                        state['seen_kinds'].append(kind)

                    # Sparkle overlay can briefly hide the bottom-right `免费` badge on first hub frame.
                    if (not state['visited_banners']
                            and 'open_free_pull' not in observed.get('actions', {})
                            and not observed.get('footer_free_badge')
                            and not badge_wait_done):
                        no_badge_streak = None
                        badge_wait_done = True
                        if self.stop.wait(0.25):
                            raise RuntimeError('operator_stop')
                        observed = self.device.capture()
                        continue

                    scope = self.options['scope']
                    scope_ok = scope == 'auto' or kind == scope
                    can_pull = (
                        'open_free_pull' in observed.get('actions', {})
                        and scope_ok
                        and state['pulls_completed'] < MAX_PULLS_PER_VISIT
                        and sig not in state['cancelled_banners']
                    )
                    if can_pull:
                        no_badge_streak = None
                        last_swiped_sig = None
                        state['same_banner_retries'] = 0
                        action = 'open_free_pull'
                    elif (
                        self.options.get('auto_custom_pickup', True) is not False
                        and not state.get('custom_pickup_configured')
                        and 'open_free_pull' not in observed.get('actions', {})
                        and (scope == 'auto' or kind in {scope, 'unknown'})
                        and 'open_pickup_settings' in observed.get('actions', {})
                    ):
                        state['pickup_slots_clicked'] = []
                        action = 'open_pickup_settings'
                    elif (
                        scope == 'auto'
                        and state['pulls_completed'] > 0
                        and observed.get('footer_free_badge') is False
                    ):
                        if need_second_no_badge_frame(('gacha_hub', sig)):
                            continue
                        state['finished'] = True
                        action = 'return_home'
                    else:
                        visited = state['visited_banners']
                        last_sig = visited[-1] if visited else None
                        same_as_last = bool(sig and last_sig == sig)
                        wrapped_to_earlier = bool(sig and sig in visited[:-1])
                        if same_as_last:
                            retries = int(state.get('same_banner_retries') or 0)
                            if last_swiped_sig == sig:
                                retries += 1
                                last_swiped_sig = None
                        else:
                            retries = 0
                            last_swiped_sig = None
                            if sig and not wrapped_to_earlier:
                                visited.append(sig)
                        state['same_banner_retries'] = retries
                        already_visited = wrapped_to_earlier or (same_as_last and retries > 2)
                        should_swipe = (
                            not already_visited
                            and len(visited) < MAX_BANNER_SWIPES + 1
                            and (
                                observed.get('footer_free_badge') is not False
                                or (scope in {'support', 'uma'} and scope not in state['seen_kinds'])
                            )
                        )
                        if should_swipe:
                            no_badge_streak = None
                            action = 'next_banner'
                        else:
                            if (
                                not already_visited
                                and len(visited) < MAX_BANNER_SWIPES + 1
                                and scope == 'auto'
                                and observed.get('footer_free_badge') is False
                            ):
                                if need_second_no_badge_frame(('gacha_hub', sig)):
                                    continue
                            else:
                                no_badge_streak = None
                            state['finished'] = True
                            if state['pulls_completed'] == 0:
                                state['skip_reason'] = 'no_free_pull_available'
                            action = 'return_home'
                else:
                    raise RuntimeError('free_gacha_page_not_supported:' + str(page))

                self.book.save()
                if action not in observed.get('actions', {}):
                    no_badge_streak = None
                    if reads >= 8 or self.stop.wait(0.3):
                        raise RuntimeError('free_gacha_action_not_observed:' + str(action))
                    reads += 1
                    observed = self.device.capture()
                    continue
                try:
                    step(action)
                    if action.startswith('pickup_slot_'):
                        slot_num = int(action.rsplit('_', 1)[1])
                        clicked = state.setdefault('pickup_slots_clicked', [])
                        if slot_num not in clicked:
                            clicked.append(slot_num)
                        self.book.save()
                    replans.executed()
                except ReobserveRequired as error:
                    no_badge_streak = None
                    observed = replans.accept(error)
            raise RuntimeError('free_gacha_step_limit')
        except (RuntimeError, OSError, ValueError) as error:
            state['status'] = 'paused'
            self.book.save()
            return dict(
                result,
                reason=str(error),
                pending=bool(state['pending']) or (observed or {}).get('page') != 'home',
                pending_kind='free_gacha_transaction' if state['pending'] else 'free_gacha_navigation',
                pulls_completed=state.get('pulls_completed', 0),
                total_drawn=state.get('total_drawn', 0),
                last_observation=observed or {},
                device_action_count_complete=False,
                **failure_details(error),
            )
