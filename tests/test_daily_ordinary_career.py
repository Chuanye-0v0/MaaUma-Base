"""A daily action may leave an ordinary career, never delete, resume or count it."""
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
EP = '127.0.0.1:65535'


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def api(request, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', EP)
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core import page_identity
        from core.autonomous_training import harvest, live, observer, runner
        monkeypatch.setattr(page_identity, '_manifest', lambda: [])
        yield SimpleNamespace(harvest=harvest, live=live, observer=observer, runner=runner)


def token(name,x,y):
    return dict(text=name,bbox=[x-42,y-12,x+42,y+12],confidence=.99)


def popup(api, *extra, remove=None, enabled=True, turn='剩余2回合', turn_conf=.99):
    image = np.zeros((1280,720,3),np.uint8)
    if enabled:
        image[877:958,54:345] = 245
    image[877:958,376:665] = (33,210,88)
    labels = [token('继续养成',360,330), token('删除数据',620,395), token('养成目标',80,560),
              token('取消',201,919), token('继续',518,919), *extra]
    if turn:
        labels.append(dict(token(turn,615,663), confidence=turn_conf))
    return dict(api.observer.observe(cv2.imencode('.png',image)[1].tobytes(),
                                    [t for t in labels if t['text'] != remove]), endpoint=EP)


def test_only_ordinary_cancel_is_exposed(api):
    page = popup(api)
    assert page['page'] == 'ordinary_career'
    assert page['actions'] == {'cancel_ordinary_career': {'point': [201,919]}}
    for key in ('继续养成','养成目标','删除数据','继续','取消'):
        assert 'cancel_ordinary_career' not in popup(api,remove=key)['actions']
    for text in ('自主训练养成','前往养成','是否删除数据','删除确认'):
        assert 'cancel_ordinary_career' not in popup(api,token(text,360,625))['actions']
    assert 'cancel_ordinary_career' not in popup(api,enabled=False)['actions']


@pytest.mark.parametrize('turn,confidence', [
    ('正在举办', .99), ('比赛日', .99), ('结束', .99), (None, .99), ('剩余2回合', .87),
])
def test_ordinary_race_or_finale_needs_no_turn_count(api, turn, confidence):
    page = popup(api, turn=turn, turn_conf=confidence)
    assert page['page'] == 'ordinary_career'
    assert page['actions'] == {'cancel_ordinary_career': {'point': [201, 919]}}


def test_ordinary_excludes_timers_and_conflicting_modals(api):
    for text in ('还有1:02:03', '0:00:00', '剩余时间', '自主训练中', '前往养成',
                 '是否删除数据', '删除确认', '是否要删除养成数据', '确认删除'):
        page = popup(api, token(text, 360, 625))
        assert page['page'] != 'ordinary_career', text
        assert 'cancel_ordinary_career' not in page['actions'], text
    for text in ('还有1：02：03', '自主训练养成', '是否删除数据'):
        page = popup(api, dict(token(text, 360, 625), confidence=.87), turn=None)
        assert 'cancel_ordinary_career' not in page['actions'], text
    page = popup(api, token('1:02:03', 360, 625), token('2:03:04', 360, 725))
    assert 'cancel_ordinary_career' not in page['actions']
    status = popup(api, token('自主训练养成', 360, 490), token('剩余时间', 360, 520),
                   token('还有1:02:03', 360, 625), turn=None)
    assert status['page'] == 'training_status' and status['remaining_seconds'] == 3723
    assert 'cancel_ordinary_career' not in status['actions']
    error = popup(api, token('没有响应', 360, 625), token('关闭应用', 360, 660), token('等待', 360, 690))
    assert error['page'] == 'application_not_responding' and not error['actions']
    disconnected = popup(api, token('连接已断开', 360, 410), token('由于长时间内未进行操作，', 360, 595),
                         token('或与服务器的连接发生中断，', 360, 640), token('即将返回游戏标题页面', 360, 675))
    assert disconnected['page'] == 'connection_interrupted' and not disconnected['actions']


class Replay:
    def __init__(self, api, path, start, target='home'):
        self.api, self.output_dir, self.current = api, path, start
        self.context = {}
        self.endpoint = EP
        self.target = target
        self.calls = []

    def capture(self):
        return self.current

    def step(self, action, stop):
        self.api.live.authorize_action(action, self.current, self.context)
        self.calls.append(action)
        if action=='open_training':
            self.current = popup(self.api)
        else:
            assert action=='cancel_ordinary_career'
            self.current = dict(page=self.target,actions={},endpoint=EP)
        return dict(action_id=action,performed=True,endpoint=EP,observation=self.current)


@pytest.mark.parametrize('task',['plant','harvest'])
@pytest.mark.parametrize('direct',[True,False])
def test_ordinary_save_cancelled_and_skipped(api,tmp_path,task,direct):
    home = dict(page='home',actions={'open_training': {'point':[545,1090]}},endpoint=EP)
    d = Replay(api,tmp_path,popup(api) if direct else home)
    if task=='plant':
        result = api.runner.AutonomousRunner(d,lambda x:None,Event()).run('start')
    else:
        result = api.harvest.HarvestRunner(d,lambda x:None,Event()).run(execute=True,learn_skills=False)
    assert result.get('reason')=='ordinary_career_in_progress',result.get('reason')
    assert d.calls == ([] if direct else ['open_training']) + ['cancel_ordinary_career']
    assert api.runner.ordinary_skip_verified(result,EP)
    assert not result['game_task_complete'] and not result['settlement_verified']
    assert not api.runner.ordinary_skip_verified(dict(result,records=[]),EP)
    assert not api.runner.ordinary_skip_verified(dict(result,start_submitted=True),EP)
    assert not api.runner.ordinary_skip_verified(result,'127.0.0.1:1234')


def test_no_skip_if_home_not_verified_or_owner_changed(api,tmp_path):
    d = Replay(api,tmp_path,popup(api),target='connection_conflict')
    r = api.harvest.HarvestRunner(d,lambda x:None,Event()).run(execute=True,learn_skills=False)
    assert not r['ok'] and not api.runner.ordinary_skip_verified(r,EP)
    assert d.calls == ['cancel_ordinary_career']
    for override in ({'pending':True}, {'start_submitted':True}, {'mode':'other'}):
        with pytest.raises(RuntimeError):
            api.live.authorize_action('cancel_ordinary_career',popup(api),dict({'mode':'harvest'},**override))
    with pytest.raises(RuntimeError):
        api.live.authorize_action('cancel_ordinary_career',
            dict(popup(api),actions={'cancel_ordinary_career':{'point':[518,919]}}),{'mode':'start'})


def test_skip_reaches_adapter_without_counting_a_harvest(api,tmp_path):
    from desktop import mfa_backend
    d = Replay(api,tmp_path,popup(api))
    raw = api.harvest.HarvestRunner(d,lambda x:None,Event()).run(execute=True,learn_skills=False)
    backend = mfa_backend.CurrentAccountBackend(tmp_path, endpoint=EP, live_enabled=True,
              executor=lambda *a, **k: raw, device_check=lambda: None)
    result = backend._run('harvest', dict(learn_skills=False, update_team=False), lambda _:None, Event(), execute=True)
    assert result.get('ok') and result['skip_verified'] and result['skipped'], result.get('reason')
    assert result['ordinary_career_preserved'] and not result['game_task_complete']
    assert result['skip_reason']==result['reason']=='ordinary_career_in_progress'
    assert not (tmp_path/'active.json').exists()


def test_seed_cannot_turn_ordinary_save_into_a_new_start(tmp_path,monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT',EP)
    with backend_imports(ROOT/'backend'):
        from desktop import umaa_seed_cycle as seed
        current = dict(ok=True, skipped=True, skip_verified=True, ordinary_career_preserved=True,
                       game_task_complete=False, reason='ordinary_career_in_progress',
                       skip_reason='ordinary_career_in_progress', last_observation=dict(endpoint=EP,page='home'),
                       records=[dict(action_id='cancel_ordinary_career',performed=True)])
        engine = object.__new__(seed.SeedCycle)
        engine.root, engine.endpoint, engine.clock = tmp_path,EP,lambda:0
        calls = []

        def attempt(state,directory,task,options,source,prior,emit,stop):
            calls.append(task)
            return current

        engine._attempt = attempt
        options = dict(cycle=seed.settings(dict(max_cycles=3,integrated=True,adopt_existing=True),
                                           {'factors':[]}),plant={},harvest={'preset':{}})
        report = engine._run(options,lambda _:None,Event())
        assert calls == ['plant']
        assert report['reason']=='ordinary_career_in_progress' and report['skipped'] and report['ok']
        assert not report['game_task_complete'] and not report['stop_queue']
        assert report['completed_cycles']==report['tp_spent']==report['jewel_spent']==0
        assert json.loads((Path(report['output_dir'])/'state.json').read_bytes())['status']=='ended'


def test_real_step_checks_fresh_button_and_never_taps_continue(api,tmp_path):
    import time
    from unittest.mock import Mock
    current = popup(api)
    current.update(captured_monotonic=time.monotonic(),captured_at_unix_ms=int(time.time()*1000))
    home = dict(page='home', actions={}, endpoint=EP, frame_sha256='9'*64)
    device = api.live.AutonomousDevice.__new__(api.live.AutonomousDevice)
    device.context = dict(mode='harvest',harvest_active=True)
    device.endpoint, device.output_dir = EP,tmp_path
    device.command = Mock(return_value=b'')
    device.capture = Mock(side_effect=[current,home])
    stop = SimpleNamespace(is_set=lambda:False, wait=lambda _:False)
    reply = device.step('cancel_ordinary_career',stop)
    assert reply['performed'] is True and reply['observation']['page']=='home'
    device.command.assert_called_once_with('-s',EP,'shell','input','tap','201','919')
