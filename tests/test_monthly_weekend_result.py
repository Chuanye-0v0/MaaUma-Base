"""Regular-race weekend bonuses are overlays, never a second entry."""
from pathlib import Path

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def observe():
    with backend_imports(Path(__file__).resolve().parents[1] / 'backend'):
        from core.monthly_match.result import observe_result
        yield observe_result


def label(text, x, y):
    return dict(text=text, bbox=[x, y, x + len(text)*20, y + 24], confidence=.98)


def overlay(body='progress'):
    image = np.zeros((1280, 720, 3), np.uint8)
    tokens = [label('周末挑战', 245, 32), label('奖励', 304, 101)]
    if body == 'progress':
        tokens.append(label('周末槽提升！+', 213, 529))
    if body == 'gift':
        image[910:980, 250:438] = (20, 43, 200)
    return image, tokens


@pytest.mark.parametrize('body', ['progress', 'gift'])
def test_wait_for_visible_continue_then_advance_only_the_bonus(observe, body):
    image, tokens = overlay(body)
    caption = label('继续', 322, 1172)
    assert observe(image, tokens) is None
    assert observe(image, tokens + [caption]) is None
    image[1150:1220, 220:500] = (20, 190, 130)
    assert observe(image, tokens) is None
    assert observe(image, tokens + [caption]) == dict(
        page='points', track=None, actions={'next_points': {'point': [360, 1185]}})


@pytest.mark.parametrize('blocker', ['周末挑战参赛', '最终战', '选择道具', '回复竞技值',
                                     '是否消耗RP', '确认购买', '连接中', '加载中'])
def test_no_weekend_entry_or_payment_offer(observe, blocker):
    image, tokens = overlay()
    image[1150:1220, 220:500] = (20, 190, 130)
    assert observe(image, tokens + [label('继续', 322, 1172), label(blocker, 280, 788)]) is None


def test_require_reward_title_body_and_center_button(observe):
    image, tokens = overlay('empty')
    image[1150:1220, 220:500] = (20, 190, 130)
    caption = label('继续', 322, 1172)
    assert observe(image, tokens + [caption]) is None
    progress = label('周末槽提升！', 213, 529)
    assert observe(image, [tokens[0], progress, caption]) is None
    assert observe(image, tokens + [progress, label('继续', 515, 1172)]) is None
    assert observe(image, tokens + [progress, label('参赛', 322, 1172)]) is None
