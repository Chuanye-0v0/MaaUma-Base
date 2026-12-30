"""Detached playback on both public backends. No saved race or runnable controller."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = '127.0.0.1:16384'


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def api(request, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(ROOT / request.param):
        from core import race_resume
        from core.daily_legend.runner import DailyLegendRunner
        from core.daily_tasks.runner import DailyTasksRunner
        from core.daily_tasks.live import authorize
        from core.jjc.runner import JjcRunner
        yield SimpleNamespace(prompt=race_resume.resume_prompt, identity=race_resume.resume_identity,
                              legend=DailyLegendRunner, activities=DailyTasksRunner, arena=JjcRunner,
                              authorize=authorize)


def frame(page, *actions, **fields):
    return dict(page=page, endpoint=ENDPOINT, frame_sha256='offline',
                actions={a: {'point': [350, 845]} for a in actions}, **fields)


def prompt(api, course='菊花奖困难', green=True, partial=False):
    image = np.zeros((1280, 720, 3), np.uint8)
    if green:
        image[796:873, 377:659] = (0, 200, 120)
    def token(text, x, y):
        return dict(text=text, confidence=.99, bbox=[x-20, y-10, x+20, y+10])
    tokens = [token('继续比赛', 360, 411), token(course, 120, 490), token('删除数据', 600, 494),
              token('取消', 202, 835), token('继续', 518, 836), token('回放', 311, 630),
              token('20,001', 440, 679)]
    if not partial:
        tokens.append(token('参赛中的优俊少女', 109, 545))
    return dict(api.prompt(image, tokens), endpoint=ENDPOINT, frame_sha256='modal')


def stop():
    return Mock(is_set=Mock(return_value=False), wait=Mock(return_value=False))


def test_modal_identity_is_live_and_right_green_only(api):
    current = prompt(api)
    assert current['actions'] == {'resume_race': {'point': [518, 836]}}
    for blocked in (prompt(api, green=False), prompt(api, partial=True)):
        assert blocked['page'] == 'race_resume' and not blocked['actions'] and not api.identity(blocked)
    daily = prompt(api, '月光奖简单')
    daily['course'] = '月光奖'
    ctx = dict(stage='existing_race', existing_race=api.identity(daily), pending=True,
               course='月光奖', difficulty='简单', horse=dict(name='回放', score=20001))
    api.authorize('resume_race', daily, daily, ctx)
    with pytest.raises(RuntimeError):
        api.authorize('resume_race', dict(daily, resume_horse_score=1), daily, ctx)
    with pytest.raises(RuntimeError):
        api.authorize('resume_race', dict(daily, endpoint='127.0.0.1:65535'), daily, ctx)


@pytest.mark.parametrize('via_home', [False, True])
def test_existing_legend_does_not_consume_list_tickets(api, tmp_path, via_home):
    pending = dict(prompt(api), event={'course': '菊花奖'})
    initial = frame('home', 'open_races') if via_home else pending
    selection = frame('daily_legend_list', 'choose_opponent', tickets=2, listing={'found': True})
    device = SimpleNamespace(output_dir=tmp_path/'replay', endpoint=ENDPOINT, target_verified=False,
                             horse=None, event=None, capture=Mock(return_value=initial),
                             target=dict(name='回放对手', label='回放对手', number=1))
    actions = []
    def step(action, _stop, _expected):
        actions.append(action)
        result = {'open_races': pending, 'resume_race': frame('defeat', 'continue_defeat'),
                  'continue_defeat': frame('rewards', 'continue_rewards'), 'continue_rewards': selection,
                  'choose_opponent': frame('legend', tickets=2)}[action]
        device.capture.return_value = result
        return {'observation': result}
    device.step = step
    runner = api.legend(device, Mock(), stop())
    runner._acquire()
    runner._wait_list_ready = Mock()
    runner._prepare_run()
    assert runner.initial_tickets == runner.remaining == 2 and runner.races == []
    assert runner.recovered_existing_races == 1 and not runner.pending
    assert actions[-4:] == ['resume_race', 'continue_defeat', 'continue_rewards', 'choose_opponent']


def test_existing_daily_returns_to_first_observed_balance(api):
    current = dict(prompt(api, '月光奖简单'), course='月光奖')
    dev = SimpleNamespace(endpoint=ENDPOINT, context={}, save_context=Mock())
    runner = api.activities(dev, Mock(), stop())
    runner.current = current
    calls = []
    def step(action, _stop, expected):
        calls.append(action)
        if action == 'resume_race':
            api.authorize(action, current, expected, dev.context)
            return dict(observation=frame('race_rewards', 'next_rewards'))
        assert action == 'next_rewards' and 'race_cost' not in dev.context
        dev.context['result_seen'] = True
        return dict(observation=frame('daily_races', tickets=3))
    dev.step = step
    runner._race_list()
    assert calls == ['resume_race', 'next_rewards']
    assert runner.current['tickets'] == 3 and runner.completed == 0 and not dev.context['pending']


@pytest.mark.parametrize('gap', [1, 2, 3])
def test_arena_next_fade_never_repeats_input(api, gap):
    blank = frame('unknown')
    arena = frame('arena', rp=0)
    dev = SimpleNamespace(endpoint=ENDPOINT, context={},
        capture=Mock(side_effect=[frame('summary', 'next'), *([blank]*(gap-1)), arena]),
        step=Mock(return_value=dict(observation=blank)))
    result = api.arena(dev, Mock(), stop()).run()
    assert result['ok'] == (gap <= 2)
    assert dev.step.call_count == 1 and dev.step.call_args.args[0] == 'next'


@pytest.mark.parametrize('zero', [False, True])
def test_rank_reobserves_only_known_zero_input(api, tmp_path, zero):
    rank = frame('rank_overlay', 'dismiss_rank')
    error = RuntimeError('stale_frame')
    error.action_outcome = dict(action_id='dismiss_rank', observed_page='rank_overlay',
        execution_status='not_executed' if zero else 'uncertain', input_attempts=0 if zero else 1,
        acknowledged_inputs=0)
    device = SimpleNamespace(endpoint=ENDPOINT, output_dir=tmp_path/'run', target_verified=True,
        target={'name':'回放对手'}, horse={'name':'回放'}, event={'course':'菊花奖'},
        step=Mock(side_effect=[error, dict(observation=frame('victory'))]), capture=Mock(return_value=rank))
    runner = api.legend(device, Mock(), stop())
    runner._acquire()
    runner.pending, runner.current, runner.event = True, rank, device.event
    if zero:
        runner._act('dismiss_rank')
        assert device.step.call_count == 2
    else:
        with pytest.raises(RuntimeError, match='stale_frame'):
            runner._act('dismiss_rank')
        assert device.step.call_count == 1
