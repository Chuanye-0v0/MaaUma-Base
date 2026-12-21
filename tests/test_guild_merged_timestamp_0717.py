"""Donation rows whose nickname and relative age share one OCR token."""
import hashlib

import cv2
import numpy as np
import pytest


@pytest.fixture(scope="module")
def observe():
    from pathlib import Path
    from _backend_isolation import backend_imports

    with backend_imports(Path(__file__).resolve().parents[1] / "backend"):
        from core.guild_daily.observer import observe
        yield observe


def observe_donation(observe, label, *, member_name=None):
    image = np.zeros((1280, 720, 3), np.uint8)
    image[315:385, 520:680] = (45, 218, 72)
    tokens = [
        dict(text="道具捐赠请求", bbox=[100, 50, 620, 83], confidence=1),
        dict(text="短距离跑鞋", bbox=[70, 285, 230, 315], confidence=1),
        dict(text="捐赠", bbox=[550, 330, 640, 365], confidence=1),
        dict(text=label, bbox=[40, 397, 304, 426], confidence=1),
    ]
    if member_name:
        tokens[-1]["member_name"] = member_name
    return observe(cv2.imencode(".png", image)[1].tobytes(), image, tokens)


@pytest.mark.parametrize("age", ["31分前", "3分钟前", "2小时以内", "12秒前", "1天前"])
def test_merge_preserves_donation_key(observe, age):
    expected_key = hashlib.sha256("小小川叶|short".encode()).hexdigest()[:24]
    result = observe_donation(observe, "小小川叶" + age)
    assert result["requests"][0]["key"] == expected_key
    assert "donate_" + expected_key in result["actions"]
    assert not result.get("unresolved_requests")


def test_refined_name_beats_text_suffix(observe):
    result = observe_donation(observe, "小小川叶131分前", member_name="小小川叶1")
    key = hashlib.sha256("小小川叶1|short".encode()).hexdigest()[:24]
    assert result["requests"][0]["key"] == key
    assert "donate_" + key in result["actions"]


def test_time_only_is_not_a_member(observe):
    result = observe_donation(observe, "31分前")
    assert not result["requests"]
    assert not any(key.startswith("donate_") for key in result["actions"])
    assert result["unresolved_requests"] == 1


def _donation_list(observe, *cards, thumb=None):
    image = np.full((1280, 720, 3), 240, np.uint8)
    if thumb:
        # Observed geometry of the 720x1280 list and the right-hand shortcut.
        image[113:1047, 690:697] = (219, 209, 211)
        image[thumb[0]:thumb[1]+1, 690:697] = (142, 120, 125)
        image[366:431, 690:697] = (222, 242, 252)
    rows = [('道具捐赠请求', [100, 50, 620, 83]), ('关闭', [300, 1160, 420, 1200])]
    for index, (item, sender) in enumerate(cards):
        y = 330 + index * 260
        image[y-15:y+55, 520:680] = (40, 190, 80)
        rows.extend([(item, [70, y-45, 460, y-15]), ('捐赠', [550, y, 640, y+35]),
                     (sender, [40, y+67, 304, y+96])])
    tokens = [dict(text=title, bbox=box, confidence=1) for title, box in rows]
    return observe(cv2.imencode('.png', image)[1].tobytes(), image, tokens)


def test_pennants_are_not_donation_candidates(observe):
    result = _donation_list(observe, ('全国育成杯短途赛优胜锦旗', '团友甲3分前'),
                            ('短距离跑鞋', '小小川叶31分前'), ('全国初级优俊优胜锦旗', '团友乙2小时前'))
    assert result['skipped_pennants'] == 2 and not result.get('unresolved_requests')
    key = hashlib.sha256('小小川叶|short'.encode()).hexdigest()[:24]
    assert [r['key'] for r in result['requests']] == [key]
    assert [k for k in result['actions'] if k.startswith('donate_')] == ['donate_' + key]
    assert result['actions']['donate_' + key]['point'] == [595, 607]


def test_unknown_request_still_blocks(observe):
    result = _donation_list(observe, ('全国初级优俊优胜锦旗', '团友甲3分前'),
                            ('未知道具', '锦旗爱好者2小时前'), ('英里跑鞋', '31分前'))
    assert result['skipped_pennants'] == 1 and result['unresolved_requests'] == 2
    assert not any(key.startswith('donate_') for key in result['actions'])


def test_pennants_only_can_exit_without_scrollbar(observe, tmp_path):
    from core.guild_daily.runner import GuildDailyRunner
    from threading import Event

    listing = _donation_list(observe, ('全国育成杯短途赛优胜锦旗', '团友甲3分前'),
                             ('全国初级优俊优胜锦旗', '团友乙2小时前'))
    assert listing.get('list_bottom') is None and not listing['requests']
    hub = dict(page='guild_hub', actions={'open_requests': {}, 'return_home': {}})
    home = dict(page='home', actions={'open_guild': {}})

    class Device:
        output_dir = tmp_path
        endpoint = '127.0.0.1:16416'
        current = hub

        def __init__(self):
            self.inputs = []

        def capture(self):
            return self.current

        def step(self, action, stop, expected):
            self.inputs.append(action)
            self.current = {'open_requests': listing, 'scroll_requests_top': listing,
                            'scroll_requests': listing, 'close': hub, 'return_home': home}[action]
            return dict(action_id=action, performed=True, endpoint=self.endpoint,
                        source_frame_sha256=expected['frame_sha256'],
                        action_outcome=dict(action_id=action, execution_status='executed',
                                            input_attempts=1, acknowledged_inputs=1),
                        observation=self.current)

    device = Device()
    for frame in (listing, hub, home):
        frame.update(endpoint=device.endpoint, frame_sha256=hashlib.sha256(frame['page'].encode()).hexdigest())
        frame.setdefault('guild_locked', False)
    result = GuildDailyRunner(device, lambda _: None, Event(), options={'request_item': None}).run()
    assert result['ok'] and result['game_task_complete'] and result['donated_requests'] == 0
    assert device.inputs == ['open_requests', 'scroll_requests_top', 'scroll_requests', 'close', 'return_home']


@pytest.mark.parametrize('thumb,top,bottom', [
    ((113, 883), True, False),
    ((277, 1046), False, True),
    ((196, 965), False, False),
])
def test_split_donation_scrollbar(observe, thumb, top, bottom):
    listing = _donation_list(observe, ('短距离跑鞋', '团友甲1小时前'),
                             ('全国初级优俊优胜锦旗', '团友乙3小时前'), thumb=thumb)
    assert listing['list_top'] is top and listing['list_bottom'] is bottom
    assert listing['skipped_pennants'] == 1
    assert [row['item'] for row in listing['requests']] == ['short']


@pytest.mark.parametrize("phase", ["select_then_fade", "long_ripple", "resume_confirm", "picker_stuck",
                                   "already_submitted", "already_active", "wrong_item"])
def test_request_after_fading_shoe_selection(observe, tmp_path, phase):
    from core.guild_daily.runner import GuildDailyRunner

    class Stop:
        def is_set(self):
            return False

        def wait(self, seconds):
            return False

    def frame(page, *actions, **fields):
        return dict(page=page, actions={action:{} for action in actions},
                    frame_sha256=hashlib.sha256(page.encode()).hexdigest(), **fields)

    picker = frame('guild_request_picker', 'select_short', 'select_mile', selected_item=None)
    fading = frame('guild_request_picker', 'select_mile', selected_item=None)
    confirm = frame('guild_request_confirm', 'confirm_request', 'close', item='short')
    confirm['actions']['confirm_request'] = {'item':'short','effect':'request'}
    accepted = frame('guild_request_success', 'close', item='short')
    hub = frame('guild_hub', 'return_home')
    home = frame('home')

    class Device:
        output_dir = tmp_path
        endpoint = 'offline'

        def __init__(self):
            self.actions = []
            self.reads = 0

        def capture(self):
            self.reads += 1
            if phase == 'already_active':
                return frame('guild_request_active', 'close', request_active=True)
            if phase == 'wrong_item':
                return frame('guild_request_confirm', 'close', 'confirm_request', item='mile')
            if phase in ('picker_stuck', 'select_then_fade', 'long_ripple'):
                if self.reads == 1:
                    return picker
                if phase == 'picker_stuck' or self.reads == 2 or (phase == 'long_ripple' and self.reads <= 6):
                    return fading
            return confirm

        def step(self, action, stop, expected):
            self.actions.append(action)
            after = {'select_short': fading, 'confirm_request': accepted, 'close':hub, 'return_home':home}
            return dict(action_id=action, performed=True, observation=after[action])

    device = Device()
    runner = GuildDailyRunner(device, lambda _: None, Stop(), options={'request_item':'short'})
    runner.book.state.update(donated=list(range(6)), donation_done=True, claims_checked=phase != 'already_active',
                             selection_attempted=phase in ('resume_confirm', 'already_submitted', 'wrong_item'))
    if phase == 'already_submitted':
        runner.book.state['pending'] = dict(action_id='confirm_request', status='submitted', item='short')
    runner.book.save()
    result = GuildDailyRunner(device, lambda _: None, Stop(), options={'request_item':'short'}).run()
    assert device.guild_state['donated'] == list(range(6))
    if phase == 'already_submitted':
        assert not result['ok'] and not device.actions and device.guild_state['pending']
    elif phase == 'already_active':
        assert result['ok'] and result['request_status'] == 'active'
        assert device.actions == ['close', 'return_home']
    elif phase == 'wrong_item':
        assert result['reason'] == 'guild_request_selection_unverified'
        assert not device.actions and device.reads == 1
    elif phase == 'picker_stuck':
        assert result['reason'] == 'guild_request_selection_unverified'
        assert device.reads == 7 and device.actions == ['select_short']
    else:
        assert result['ok'] and result['request_status'] == 'requested', result['reason']
        prefix = ['select_short'] if phase in ('select_then_fade', 'long_ripple') else []
        assert device.actions == prefix + ['confirm_request','close','return_home']
