"""Offline missions. An acknowledged tap is not a second chance to claim."""
import json
import time
from pathlib import Path

import pytest


class Clock:
    def __init__(self):
        self.now = 100
        self.stopped = False

    def wait(self, seconds):
        self.now += seconds
        return self.stopped

    def is_set(self):
        return self.stopped


def frame(page, tab=0):
    actions = {}
    if page == 'missions':
        actions['claim'] = {'point': [359, 1083]}
    if page == 'claim':
        actions['close'] = {'point': [360, 1170]}
    return dict(page=page, tab=tab, actions=actions, frame_sha256='f' * 64,
                endpoint='127.0.0.1:16416')


def replay(api, tmp_path, monkeypatch, sequence, *, uncertain=False):
    runner, cycle = api
    from core.passive_popup_runtime import PassivePopupSession, _active

    clock = Clock()
    monkeypatch.setattr(time, 'monotonic', lambda: clock.now)
    device = runner.EventDevice.__new__(runner.EventDevice)
    device.output_dir = tmp_path
    device.endpoint = frame('missions')['endpoint']
    device.context = dict(target_event_id='farewell', activity_id='farewell',
                          event_phase='missions', event_verified=True)
    inputs = []
    frames = iter(sequence)

    def capture():
        if device.context.get('pending_claim'):
            assert _active.get() is None
        return dict(next(frames), captured_monotonic=clock.now)

    def command(*args):
        assert 'tap' in args
        saved = json.loads((tmp_path/'context.json').read_text(encoding='utf8'))
        if not inputs:
            assert saved['pending_claim']['owner']['tab'] == 0
            assert saved['pending_claim']['owner']['event'] == 'farewell'
        inputs.append(saved['stage'])
        if uncertain:
            raise RuntimeError('simulated_dispatch_unknown')
        if saved['stage'] == 'close':
            clock.stopped = True

    device.capture, device.command = capture, command
    with PassivePopupSession(device.endpoint, clock):
        report = runner.EventRunner(device, lambda _: None, clock).run(initial=frame('missions'))
    return report, inputs, device


@pytest.mark.parametrize('delay', [[], ['missions'], ['missions', 'loading', 'unknown', 'missions']])
def test_delayed_claim_has_exactly_one_dispatch(api, tmp_path, monkeypatch, delay):
    sequence = [frame(p) for p in ['missions', *delay, 'claim', 'claim', 'missions']]
    out, inputs, dev = replay(api, tmp_path, monkeypatch, sequence)
    assert inputs == ['claim', 'close']
    assert dev.context['claimed_tabs'] == [0]
    assert not api[1].pending(dev.context)
    assert out['device_actions'] == 2


def test_zero_input_drift_can_reobserve(api, tmp_path, monkeypatch):
    out, inputs, dev = replay(api, tmp_path, monkeypatch,
        [frame(p) for p in ('loading', 'missions', 'missions', 'claim', 'claim', 'missions')])
    assert inputs == ['claim', 'close']
    assert not api[1].pending(dev.context)


@pytest.mark.parametrize('other', [frame('home'), frame('missions', 1), frame('roulette')])
def test_changed_destination_preserves_claim(api, tmp_path, monkeypatch, other):
    out, inputs, dev = replay(api, tmp_path, monkeypatch, [frame('missions'), other])
    assert inputs == ['claim']
    assert out['reason'].startswith('event_claim_unexpected_destination')
    assert api[1].pending(dev.context)


def test_timeout_never_resubmits_or_moves_tabs(api, tmp_path, monkeypatch):
    out, inputs, dev = replay(api, tmp_path, monkeypatch,
        [frame('missions')] + [frame('loading'), frame('missions')]*100)
    assert out['reason'] == 'event_claim_receipt_timeout'
    assert inputs == ['claim']
    assert api[1].pending(dev.context)
    with pytest.raises(RuntimeError, match='event_claim_pending'):
        api[0].authorize('claim', frame('missions'), frame('missions'), dev.context)
    restored = json.loads((tmp_path/'context.json').read_text(encoding='utf8'))
    assert api[1].pending(restored)
    assert 'pending_claim' in api[0].EVENT_FIELDS
    dev.context = restored
    dev.capture = lambda: pytest.fail('must not enter another event during recovery')
    result = api[0].MultiEventRunner(dev, lambda _: None, Clock()).run()
    assert result['reason'] == 'event_pending_requires_reconciliation'
    assert result['pending'] and result['pending_claim']


def test_uncertain_dispatch_stays_pending(api, tmp_path, monkeypatch):
    out, inputs, dev = replay(api, tmp_path, monkeypatch, [frame('missions')], uncertain=True)
    assert inputs == ['claim']
    assert out['action_outcome']['execution_status'] == 'uncertain'
    assert api[1].pending(dev.context)


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def api(request, monkeypatch):
    from _backend_isolation import backend_imports
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', frame('missions')['endpoint'])
    with backend_imports(Path(__file__).resolve().parents[1]/request.param):
        from core.story_event import runner, cycle
        yield runner, cycle


@pytest.mark.parametrize('detected_by', ['full', 'footer', 'both', 'neither'])
def test_tutorial_veto_visible_to_both_owners(api, tmp_path, detected_by):
    import cv2
    import numpy as np
    from core.passive_tutorial import button_template, pager_identity
    from core.passive_popup_runtime import PassivePopupSession, install_passive_popup_recovery
    runner, _ = api
    img = np.full((1280, 720, 3), 226, dtype=np.uint8)
    for x in (344, 360, 376):
        cv2.circle(img, (x, 1156), 4, (24, 222, 156) if x == 344 else (22, 64, 121), -1)
    button = button_template('continue')
    h, w = button.shape[:2]
    img[1170:1170+h, 360-w//2:360-w//2+w] = button
    assert pager_identity(img)
    raw = cv2.imencode('.png', img)[1].tobytes()
    dev = runner.EventDevice.__new__(runner.EventDevice)
    dev.endpoint = frame('missions')['endpoint']
    dev.context = {}
    dev.output_dir = tmp_path
    dev._banner_sample = dev._banner_transition_anchor = dev._banner_switched_at = None
    reads = []

    def command(*args):
        assert 'screencap' in args and 'shell' not in args
        return raw

    def ocr(image):
        region = 'full' if len(image) == 1280 else 'footer'
        reads.append(region)
        if detected_by not in (region, 'both'):
            return [], None
        y = 1175 if region == 'full' else 15
        return [(((100,y), (420,y), (420,y+25), (100,y+25)), '是否消耗萝卜购买', .99)], None

    dev.command, dev.ocr = command, ocr
    with PassivePopupSession(dev.endpoint, Clock()):
        original = dev.capture
        install_passive_popup_recovery(dev)
        assert dev.capture != original
        observed = dev.capture()
    assert reads == ['full', 'footer']
    if detected_by == 'neither':
        assert observed['page'] == 'tutorial_help' and 'dismiss_tutorial' in observed['actions']
    else:
        assert observed['page'] == 'loading' and not observed['actions']
        assert any(t['bbox'][1] == 1175 and '购买' in t['text'] for t in observed['tokens'])


def test_tutorial_caption_and_illustration_risk_words_do_not_block_close(api):
    import cv2
    import numpy as np
    from core.passive_tutorial import button_template, detect as detect_tutorial, pager_identity
    from core.story_event.observer import observe

    img = np.full((1280, 720, 3), 226, dtype=np.uint8)
    for idx in range(7):
        x = 360 - 6 * 8 + idx * 16
        cv2.circle(img, (x, 1156), 4, (24, 222, 156) if idx == 6 else (22, 64, 121), -1)
    button = button_template('close')
    h, w = button.shape[:2]
    img[1170:1170 + h, 360 - w // 2:360 - w // 2 + w] = button
    assert pager_identity(img) == {'page_index': 7, 'page_count': 7}
    raw = cv2.imencode('.png', img)[1].tobytes()

    tokens = [
        {'text': '最终确认', 'confidence': 0.99, 'bbox': [182, 55, 239, 72]},
        {'text': '消耗60训练值开始养成。是否确认执行？', 'confidence': 0.99, 'bbox': [116, 505, 302, 522]},
        {'text': '利用活动加速功能，开始养成优俊少女时消耗双倍的训练值，', 'confidence': 0.99, 'bbox': [39, 992, 599, 1019]},
        {'text': '完成养成时获得的活动积分和轮盘币将变为两倍。', 'confidence': 0.99, 'bbox': [40, 1021, 496, 1046]},
        {'text': '关闭', 'confidence': 0.99, 'bbox': [322, 1191, 398, 1226]},
        {'text': '上一页', 'confidence': 0.99, 'bbox': [51, 1192, 127, 1226]},
        {'text': '帮助', 'confidence': 0.99, 'bbox': [589, 1192, 652, 1220]},
    ]
    found = detect_tutorial(img, tokens)
    assert found is not None and found['button'] == '关闭'
    assert found['page_index'] == 7 and found['page_count'] == 7
    observed = observe(raw, tokens)
    assert observed['page'] == 'tutorial_help'
    assert 'dismiss_tutorial' in observed['actions']

    footer_risk_tokens = tokens + [
        {'text': '是否消耗萝卜购买', 'confidence': 0.99, 'bbox': [100, 1175, 420, 1200]},
    ]
    assert detect_tutorial(img, footer_risk_tokens) is None
    blocked = observe(raw, footer_risk_tokens)
    assert blocked['page'] == 'loading' and not blocked['actions']
