"""Moon Prize binding on a scrolled daily-race list and across fresh captures."""
import json
from pathlib import Path
import threading
import time
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ENDPOINT = '127.0.0.1:16384'
REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module', autouse=True, params=['backend', 'pacer/backend/bridges/skills/backend'])
def selected_backend(request):
    with backend_imports(REPO / request.param), pytest.MonkeyPatch.context() as patch:
        patch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
        yield


def token(text, bbox, confidence=0.99):
    return dict(text=text, bbox=bbox, confidence=confidence)


def cropped_card(*, confidence=0.847, reward_y=614, disabled=False, conflicting=False):
    # The track line above the first title is outside the scroll viewport.
    image = np.full((1280, 720, 3), 235, np.uint8)
    tokens = [token('日常赛事', [22, 14, 111, 44]), token('6/6', [631, 12, 675, 44])]
    for offset, label in [(0, '困难'), (145, '普通'), (290, '简单')]:
        surface = 110 if disabled and offset == 0 else 200
        image[615+offset:696+offset, 41:249] = (25, surface, 95)
        image[626+offset:645+offset, 110:185] = 245
        tokens.append(token('月光奖', [102, 619+offset, 193, 657+offset]))
        tokens.append(token(label, [123, 669+offset, 169, 694+offset], confidence if offset == 0 else 0.99))
    if reward_y is not None:
        tokens.append(token('主要奖励', [261, reward_y, 338, reward_y+26]))
    if conflicting:
        tokens.append(token('普通', [123, 669, 169, 694], 0.89))
    return cv2.imencode('.png', image)[1].tobytes(), tokens


@pytest.mark.parametrize('options,top', [
    ({}, '困难'),
    ({'confidence': 0.8163}, '困难'),
    ({'reward_y': None, 'confidence': 0.96}, '困难'),
    ({'reward_y': None}, '普通'),
    ({'reward_y': 764}, '普通'),
    ({'disabled': True}, '普通'),
    ({'conflicting': True}, '普通'),
    ({'confidence': 0.60}, '普通'),
])
def test_cropped_moon_card(options, top):
    from core.daily_tasks.observer import observe

    observed = observe(*cropped_card(**options))
    assert (observed['page'], observed['tickets']) == ('daily_races', 6)
    actions = observed['actions']
    assert ('course_困难' in actions) == (top == '困难')
    assert actions['open_daily_details'] == actions['course_' + top]
    assert actions['open_daily_details']['point'] == [147, 638 if top == '困难' else 783]


def course_frame(difficulty, y, *, action='open_daily_details', tickets=6, course='月光奖'):
    return dict(page='daily_races', endpoint=ENDPOINT, frame_sha256=str(y), tickets=tickets,
                captured_monotonic=time.monotonic(),
                actions={action: dict(course=course, difficulty=difficulty, point=[147, y])})


@pytest.mark.parametrize('action', ['open_daily_details', 'course_困难'])
@pytest.mark.parametrize('previous,current', [('困难', '普通'), ('普通', '困难')])
def test_authorize_reobserves_only_difficulty_flip(action, previous, current):
    from core.action_recovery import ReobserveRequired
    from core.daily_tasks.live import authorize

    before = course_frame(previous, 783, action=action)
    fresh = course_frame(current, 638, action=action)
    with pytest.raises(ReobserveRequired) as caught:
        authorize(action, fresh, before, {})
    assert caught.value.observation is fresh


@pytest.mark.parametrize('side,updates', [
    ('current', {'course': '木星杯'}), ('expected', {'course': '木星杯'}),
    ('current', {'difficulty': '未知'}), ('expected', {'difficulty': None}),
    ('current', {'tickets': 0}), ('current', {'tickets': 5}), ('expected', {'tickets': None}),
    ('current', {'tickets': 6.0}), ('expected', {'tickets': 6.0}),
    ('expected', {'actions': {}}),
    ('expected', {'actions': {'open_daily_details': None}}),
])
def test_invalid_binding_is_fatal_even_with_difficulty_flip(side, updates):
    from core.daily_tasks.live import authorize

    before = course_frame('困难', 638)
    fresh = course_frame('普通', 783)
    frame = fresh if side == 'current' else before
    if 'course' in updates or 'difficulty' in updates:
        frame['actions']['open_daily_details'].update(updates)
    else:
        frame.update(updates)
    with pytest.raises(RuntimeError, match='^daily_course_not_bound$'):
        authorize('open_daily_details', fresh, before, {})


@pytest.mark.parametrize('updates,reason', [
    ({'endpoint': '127.0.0.1:10001'}, 'daily_endpoint_not_bound'),
    ({'page': 'daily_details'}, 'daily_page_not_bound'),
    ({'frame_sha256': ''}, 'daily_page_not_bound'),
])
def test_flip_still_requires_bound_endpoint_and_page(updates, reason):
    from core.daily_tasks.live import authorize

    fresh = dict(course_frame('困难', 638), **updates)
    with pytest.raises(RuntimeError, match=reason):
        authorize('open_daily_details', fresh, course_frame('普通', 783), {})


def test_explicit_course_cannot_dispatch_another_difficulty():
    from core.daily_tasks.live import authorize

    wrong = course_frame('普通', 783, action='course_困难')
    with pytest.raises(RuntimeError, match='^daily_course_not_bound$'):
        authorize('course_困难', wrong, wrong, {})


def offline_runner(tmp_path, frames):
    from core.daily_tasks.live import DailyDevice
    from core.daily_tasks.runner import DailyTasksRunner

    device = DailyDevice.__new__(DailyDevice)
    device.endpoint, device.output_dir, device.context = ENDPOINT, tmp_path, {}
    device.capture = Mock(side_effect=frames)
    device.command = Mock()
    runner = DailyTasksRunner(device, Mock(), threading.Event())
    runner.current = course_frame('普通', 783)
    return runner


def test_runner_reauthorizes_on_next_capture_before_tapping(tmp_path):
    runner = offline_runner(tmp_path, [course_frame('困难', 638), course_frame('困难', 639),
                                       {'page': 'daily_details'}])
    runner._act('open_daily_details', {'daily_details'})
    runner.device.command.assert_called_once_with('-s', ENDPOINT, 'shell', 'input', 'tap', '147', '639')
    assert runner.current['page'] == 'daily_details' and runner.actions == 1
    receipt, = tmp_path.glob('*-receipt.json')
    proof = json.loads(receipt.read_text(encoding='utf8'))
    assert (proof['expected_frame_sha256'], proof['source_frame_sha256']) == ('638', '639')


def test_runner_stops_on_persistent_difficulty_flips_without_input(tmp_path):
    frames = [course_frame('普通' if i % 2 else '困难', 640+i) for i in range(7)]
    runner = offline_runner(tmp_path, frames)
    with pytest.raises(RuntimeError, match='^action_reobserve_limit$') as caught:
        runner._act('open_daily_details', {'daily_details'})
    assert caught.value.action_outcome['input_attempts'] == 0
    assert runner.actions == 0 and runner.device.capture.call_count == len(frames)
    runner.device.command.assert_not_called()


def test_ticket_change_after_reobserve_stops_before_dispatch(tmp_path):
    runner = offline_runner(tmp_path, [course_frame('困难', 638), course_frame('困难', 639, tickets=5)])
    with pytest.raises(RuntimeError, match='^daily_course_not_bound$'):
        runner._act('open_daily_details', {'daily_details'})
    runner.device.command.assert_not_called()
    assert runner.actions == 0


def test_difficulty_flip_after_auxiliary_input_cannot_replan(tmp_path):
    from core.action_recovery import ReobserveRequired

    runner = offline_runner(tmp_path, [])

    def capture_after_input():
        runner.device.command('-s', ENDPOINT, 'shell', 'input', 'tap', '1', '2')
        return course_frame('困难', 638)

    runner.device.capture.side_effect = capture_after_input
    with pytest.raises(RuntimeError) as caught:
        runner._act('open_daily_details', {'daily_details'})
    assert not isinstance(caught.value, ReobserveRequired)
    assert caught.value.action_outcome['execution_status'] == 'uncertain'
    assert caught.value.action_outcome['input_attempts'] == 1
    runner.device.capture.assert_called_once()
    runner.device.command.assert_called_once_with('-s', ENDPOINT, 'shell', 'input', 'tap', '1', '2')
