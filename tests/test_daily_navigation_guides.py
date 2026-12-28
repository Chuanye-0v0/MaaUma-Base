"""Exercise daily navigation and popup receipts together without any device transport."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def daily(request, monkeypatch, tmp_path):
    endpoint = '127.0.0.1:65535'
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', endpoint)
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core import passive_tutorial
        from core.daily_tasks import live
        from core.daily_tasks.runner import DailyTasksRunner
        from core.passive_popup_runtime import tutorial_scope

        assets = Path(passive_tutorial.__file__).parent / 'story_event' / 'assets'
        if (assets / 'help-close.png').is_file() or (assets / 'help-continue.png').is_file():
            buttons = [passive_tutorial.button_template(name) for name in ('close', 'continue')]
        else:
            # Source-only checkouts inherit these two images at assembly time.
            buttons = np.random.default_rng(91).integers(0, 256, (2, 62, 240, 3), dtype=np.uint8)
            monkeypatch.setattr(passive_tutorial, 'button_template', lambda name: buttons[int(name == 'continue')])
        device = live.DailyDevice.__new__(live.DailyDevice)
        device.endpoint, device.output_dir, device.context = endpoint, tmp_path, {}
        device.ocr = lambda *args, **kwargs: ([], None)
        stop = SimpleNamespace(is_set=lambda: False, wait=lambda seconds: False)
        runner = DailyTasksRunner(device, lambda event: None, stop)
        state = SimpleNamespace(index=1, pages=1, overlay='unknown', target=False, stuck=False,
                                taps=[], runner=runner, device=device, reads=0, footer=[])

        def command(*args):
            assert args[:2] == ('-s', endpoint)
            if args[2:] == ('exec-out', 'screencap', '-p'):
                state.reads += 1
                assert state.reads < 25, 'guide was never dismissed'
                image = np.full((1280, 720, 3), 240, np.uint8)
                if state.index:
                    for i in range(state.pages):
                        color = (24, 222, 156) if state.index == i+1 else (25, 80, 135)
                        cv2.circle(image, (360+16*i-8*(state.pages-1), 1156), 5, color, -1)
                    image[1194:1218, 595:645] = (20, 52, 110)
                    button = buttons[int(state.index < state.pages)]
                    h, w = button.shape[:2]
                    x, y = 361-w//2, 1207-h//2
                    image[y:y+h, x:x+w] = button
                else:
                    image[10, 10] = int(state.target)
                return cv2.imencode('.png', image)[1].tobytes()
            assert args[2:5] == ('shell', 'input', 'tap')
            point = tuple(map(int, args[5:]))
            state.taps.append(point)
            if point == (361, 1207):
                if not state.stuck:
                    state.index = state.index + 1 if state.index < state.pages else 0
            else:
                state.target = True
                if state.late:
                    state.index = 1
            return b''

        def observe(raw, tokens):
            page = state.overlay if state.index else state.destination if state.target else state.source
            return dict(page=page, frame_sha256=hashlib.sha256(raw).hexdigest(), tokens=tokens,
                        actions={state.action: dict(point=[99 if state.index else 120, 441])}
                        if page == state.source else {})

        def act(action, source, destination, *, late=False, pages=1, overlay='unknown'):
            state.action, state.source, state.destination = action, source, destination
            state.late, state.index, state.pages, state.overlay = late, int(not late), pages, overlay
            runner.current = dict(page=source, endpoint=endpoint, frame_sha256='expected',
                                  actions={action: dict(point=[115, 441])})
            return runner._act(action, {destination})

        device.command = command
        monkeypatch.setattr(live, 'read_tokens', lambda *args: [
            dict(text='帮助', confidence=.99, bbox=[587, 1195, 658, 1222]), *state.footer])
        monkeypatch.setattr(live, 'observe', observe)
        monkeypatch.setattr(live, 'supplement_missing_fields', lambda im, tokens, *args: tokens)
        state.act = act
        with tutorial_scope(device, stop) as session:
            state.session = session
            yield state


@pytest.mark.parametrize('action,source,destination', [
    ('open_missions', 'home', 'missions'),
    ('open_gifts', 'home', 'gifts'),
    ('open_shop', 'home', 'shop_menu'),
    ('open_sale_from_menu', 'shop_menu', 'limited_shop'),
    ('open_races', 'home', 'races'),
])
def test_guide_before_navigation_is_a_separate_action(daily, action, source, destination):
    daily.act(action, source, destination)
    assert daily.taps == [(361, 1207), (120, 441)]
    path, = daily.session.receipts
    popup = json.loads(Path(path).read_bytes())
    assert popup['ok'] and popup['action_id'] == 'dismiss_passive_tutorial'
    assert daily.device.last_action_outcome['input_attempts'] == daily.runner.actions == 1
    assert daily.runner.current['page'] == destination


@pytest.mark.parametrize('late', [False, True])
def test_guide_illustration_is_not_a_navigation_control_or_reason_to_replay(daily, late):
    daily.act('open_missions', 'home', 'missions', late=late, pages=3, overlay='home')
    popup = [(361, 1207)] * 3
    navigation = [(120, 441)]
    assert daily.taps == (navigation + popup if late else popup + navigation)
    assert [json.loads(Path(path).read_bytes())['page_index'] for path in daily.session.receipts] == [1, 2, 3]
    assert daily.device.last_action_outcome['input_attempts'] == daily.runner.actions == 1
    assert daily.runner.current['page'] == 'missions'


@pytest.mark.parametrize('action,source,overlay', [
    ('claim_missions', 'missions', 'home'),
    ('claim_gifts', 'gifts', 'home'),
    ('exchange_shop', 'shop_confirm', 'shop_menu'),
    ('enter_multi', 'multi_confirm', 'daily_races'),
    ('enter_race', 'items', 'daily_races'),
    ('open_missions', 'home', 'shop_confirm'),
    ('open_gifts', 'home', 'multi_confirm'),
    ('open_shop', 'home', 'connection_conflict'),
])
def test_no_guide_recovery_for_submissions_or_protected_pages(daily, action, source, overlay):
    with pytest.raises(RuntimeError, match='action_page_changed'):
        daily.act(action, source, 'unused', overlay=overlay)
    assert daily.device.last_action_outcome['input_attempts'] == 0
    assert not daily.taps and not daily.session.receipts and not daily.device.context


def test_conflicting_footer_blocks_illustrated_controls(daily):
    daily.footer.append(dict(text='确认购买', confidence=.99, bbox=[40, 1195, 198, 1222]))
    daily.runner.stop.wait = lambda seconds: True
    with pytest.raises(RuntimeError, match='operator_stop'):
        daily.act('open_missions', 'home', 'missions', overlay='home')
    assert not daily.taps and not daily.session.receipts


def test_failed_dismiss_after_dispatch_cannot_repeat_navigation(daily):
    daily.stuck = True
    with pytest.raises(RuntimeError, match='passive_popup_transition_unverified'):
        daily.act('open_gifts', 'home', 'gifts', late=True)
    assert daily.device.last_action_outcome['input_attempts'] == daily.runner.actions == 1
    assert daily.taps == [(120, 441), (361, 1207)]
    path, = daily.session.receipts
    assert json.loads(Path(path).read_bytes())['ok'] is False
