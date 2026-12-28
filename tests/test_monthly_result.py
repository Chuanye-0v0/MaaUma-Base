"""Synthetic post-entry screen fixtures. No recording, device, or OCR model."""
from pathlib import Path

import numpy as np
import pytest

from _backend_isolation import backend_imports


GREEN = (15, 210, 138)
PINK = (113, 34, 245)


@pytest.fixture(scope='module')
def observe():
    with backend_imports(Path(__file__).resolve().parents[1] / 'backend'):
        from core.monthly_match.result import observe_result
        yield observe_result


def token(text, x, y):
    return dict(text=text, bbox=[x, y, x + len(text) * 20, y + 23], confidence=.97)


def screen():
    return np.zeros((1280, 720, 3), dtype=np.uint8)


def race():
    return [token('常规赛事 第1周 泥地', 103, 508), token('阪神泥地1800米（英里）顺', 40, 554)]


@pytest.mark.parametrize('caption', ['查看结果', '查看纪果', ''])
def test_preview_only_the_middle_white_button(observe, caption):
    image = screen()
    image[1135:1210, 155:345] = 245
    image[1135:1210, 370:560] = GREEN
    tokens = [token('常规赛事', 252, 28), token('第2周中距离', 340, 28),
              token('战术', 353, 638), token('返回', 43, 1156), token('前往赛事', 407, 1156)]
    if caption:
        tokens.append(token(caption, 190, 1156))
    assert observe(image, tokens) == dict(page='preview', track='medium',
                                          actions={'view_result': {'point': [250, 1175]}})
    image[1135:1210, 155:345] = 85
    assert observe(image, tokens) is None


@pytest.mark.parametrize('rank', [1, 2, 3, 12])
def test_ranking_independent_of_placement_and_mile_course(observe, rank):
    image = screen()
    image[1140:1215, 217:500] = GREEN
    tokens = race() + [token(f'第{rank}名', 95, 305), token('回放', 614, 458)]
    assert observe(image, tokens) == dict(page='ranking', track='dirt',
                                          actions={'next_ranking': {'point': [358, 1178]}})
    tokens[-1] = token('下一页', 317, 1163)
    assert observe(image, tokens)['page'] == 'ranking'
    image[1140:1215, 217:500] = 0
    assert observe(image, tokens) is None


def test_points_can_promote_without_visible_continue(observe):
    image = screen()
    tokens = [token('对抗赛版', 207, 153), token('积分明细', 304, 899)]
    assert observe(image, tokens) is None
    image[883:1030, 146:571] = 185
    expected = dict(page='points', track=None, actions={'next_points': {'point': [360, 1185]}})
    assert observe(image, tokens) == expected
    image[1148:1223, 217:500] = GREEN
    assert observe(image, [tokens[0], token('排名', 159, 943), token('对战对手及比赛详情', 163, 987),
                           token('继续', 317, 1163)]) == expected


def test_promotion_wait_for_rewards_and_allow_partial_title(observe):
    image = screen()
    tokens = [token('位更新！', 335, 185), token('段位', 315, 334)]
    image[837:875, 110:280] = (110, 194, 32)
    assert observe(image, tokens) is None
    image[583:607, 285:430] = PINK
    assert observe(image, tokens) == dict(page='promotion', track=None,
                                          actions={'next_promotion': {'point': [360, 1130]}})


def test_reward_wait_for_footer_then_right_next_only(observe):
    image = screen()
    tokens = race() + [token('排名表', 605, 459), token('再次参赛', 149, 1196)]
    image[630:654, 20:686] = GREEN
    assert observe(image, tokens) is None
    image[1200:1237, 85:317] = PINK
    assert observe(image, tokens) is None
    image[1200:1237, 399:644] = GREEN
    expected = dict(page='reward', track='dirt', actions={'leave_reward': {'point': [520, 1213]}})
    assert observe(image, tokens) == expected
    image[1200:1237, 85:317] = 100
    assert observe(image, tokens + [token('下一步', 481, 1198)]) == expected


@pytest.mark.parametrize('blocker', ['周末挑战', '最终战', '选择道具', '连接中', '回复竞技值'])
def test_no_navigation_through_blocked_or_unrelated_screens(observe, blocker):
    image = screen()
    image[1140:1215, 217:500] = GREEN
    tokens = race() + [token('下一页', 317, 1163)]
    assert observe(image, tokens + [token(blocker, 310, 30)]) is None
    assert observe(image, tokens[1:]) is None
    assert observe(image, []) is None
    assert observe(image[::2, ::2], tokens) is None
