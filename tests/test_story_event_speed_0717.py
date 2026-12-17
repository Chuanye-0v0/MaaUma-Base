"""Local wheel/bingo transitions using the public and skill-bridge assets."""
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from _backend_isolation import backend_imports


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def wheel(request, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1] / request.param
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:65535')
    with backend_imports(root):
        from core.story_event import runner, observer
        device = runner.EventDevice.__new__(runner.EventDevice)
        device.endpoint = '127.0.0.1:65535'
        device.output_dir = tmp_path
        device.context = dict(event_verified=True, pending_spin=True)
        device.ocr = Mock(return_value=([], None))
        device.command = Mock()
        yield device, runner, observer


def set_frame(device, image):
    raw = cv2.imencode('.png', image)[1].tobytes()
    device.command.return_value = raw
    return sha256(raw).hexdigest()


def paste(image, label, x, y):
    h, w = label.shape[:2]
    image[y:y+h, x:x+w] = label


def test_bingo_progress_reads_the_current_frame(wheel):
    device, runner, observer = wheel
    image = np.zeros((1280, 720, 3), np.uint8)
    paste(image, observer.template('bingo-title'), 120, 317)
    first = set_frame(device, image)
    advance = device.capture()
    assert advance['frame_sha256'] == first
    assert set(advance['actions']) == {'advance_bingo'}
    paste(image, observer.template('bingo-close'), 321, 1068)
    second = set_frame(device, image)
    closed = device.capture()
    assert closed['frame_sha256'] == second != first
    assert closed['actions'] == {'close_bingo': {'point': [361, 1087]}}
    assert device.command.call_count == 2
    device.ocr.assert_not_called()
    assert device.context['pending_spin'] is True
    with pytest.raises(RuntimeError, match='event_action_not_allowed'):
        runner.authorize('spin', closed, closed, device.context)


def wheel_frame(observer):
    frame = np.zeros((1280, 720, 3), np.uint8)
    header = Path(observer.__file__).resolve().parents[1] / 'page_assets/event-028.png'
    paste(frame, cv2.imread(str(header)), 20, 12)
    return frame


def test_obtained_animation_skips_without_full_ocr(wheel):
    device, _, observer = wheel
    image = wheel_frame(observer)
    paste(image, observer.template('roulette-obtained'), 127, 328)
    set_frame(device, image)
    state = device.capture()
    assert state['page'] == 'roulette_animation'
    assert state['actions'] == {'skip_spin': {'point': [360, 460]}}
    device.ocr.assert_not_called()


def test_only_positive_skip_text_can_use_the_wheel_center(wheel):
    device, _, observer = wheel
    set_frame(device, wheel_frame(observer))
    device.ocr.return_value = ([['跳过', .99]], None)
    assert set(device.capture()['actions']) == {'skip_spin'}
    assert device.ocr.call_count == 1
    assert device.ocr.call_args.args[0].shape[:2] == (60, 106)
    assert device.ocr.call_args.kwargs == {'use_det': False, 'use_cls': False}
    device.ocr.side_effect = [([['点击！', .99]], None), ([], None)]
    assert 'skip_spin' not in device.capture()['actions']
    assert device.ocr.call_args.args[0].shape[:2] == (1280, 720)


@pytest.mark.parametrize('condition', ['unverified', 'not_pending', 'tutorial'])
def test_other_states_still_take_the_normal_ocr_path(wheel, monkeypatch, condition):
    device, runner, _ = wheel
    if condition == 'unverified':
        device.context['event_verified'] = False
    elif condition == 'not_pending':
        device.context['pending_spin'] = False
    else:
        monkeypatch.setattr(runner, 'pager_identity', lambda image: True)
    monkeypatch.setattr(runner, 'fast_spin_result', Mock(side_effect=AssertionError('not a draw')))
    set_frame(device, np.zeros((1280, 720, 3), np.uint8))
    device.capture()
    assert device.ocr.call_args_list[0].args[0].shape[:2] == (1280, 720)
