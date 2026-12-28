"""Offline UAF lifecycle regressions. No controller, session or live game required."""
from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def app():
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend',
                         ('core','bridges','scripts','desktop','config')):
        from core import cut_portable_lease
        from core.career_runtime import device, screen, series
        from core.career_runtime.portrait import PortraitCareer
        from core.uaf_cn.pilot import Pilot
        from desktop import notifications
        from scripts import career_session
        yield SimpleNamespace(**locals())


def token(text, y):
    return dict(text=text, confidence=.99, bbox=[278,y-10,442,y+10])


def story(app, *overlay, enabled=False):
    frame=np.zeros((1280,720,3),np.uint8)
    if enabled:
        frame[780:880,200:520]=(30,230,100)
    pilot=app.Pilot.__new__(app.Pilot)
    pilot.state=dict(entered=True,turn=30)
    pilot.plan={}
    pilot.dev=SimpleNamespace(capture=lambda _:frame)
    pilot.eyes=SimpleNamespace(scan=lambda _:dict(tokens=[
        token('训练员',950),token('跳过',1240),*(token(*row) for row in overlay)]))
    pilot.log=Mock()
    pilot.tap=Mock()
    pilot.run_label=lambda:'offline'
    return pilot


@pytest.mark.parametrize('enabled',[True,False])
@pytest.mark.parametrize('body',[
    '已在其他设备登录，即将返回标题界面',
    '已在其他终端登录，即将返回标题界面',
    '已在别处登录',
])
def test_conflict_precedes_story_and_never_taps(app,enabled,body):
    pilot=story(app,('连接冲突错误',410),(body,620),('返回标题页面',830),enabled=enabled)
    with pytest.raises(app.screen.Halt):
        pilot.run(max_steps=4)
    pilot.tap.assert_not_called()


def test_partial_conflict_without_account_prefix_or_header(app):
    pilot=story(app,('已在其他',610),('设备登录',630))
    with pytest.raises(app.screen.Halt):
        pilot.run(max_steps=4)
    pilot.tap.assert_not_called()


@pytest.mark.parametrize('overlay',[
    [('网络连接错误',420),('重试',830)],
    [('网络错误',420),('重试',830)],
    [('通信错误',420)],
    [('网络连接',410),('错误',420)],
    [('连接已断开',420)],
    [('连接冲突错误',410),('即将返回标题界面，请在网络环境稳定后重试',620),('返回标题页面',830)],
])
def test_network_modal_over_story_preserves_recoverable_hold(app,overlay):
    pilot=story(app,*overlay,enabled=True)
    with pytest.raises(app.screen.Hold,match='网络连接异常') as exc:
        pilot.run(max_steps=4)
    assert type(exc.value) is app.screen.Hold
    pilot.tap.assert_not_called()


@pytest.mark.parametrize('text',[
    '遇到网络连接错误也不要慌。','这次通信错误只是剧情演出','今天也有登录奖励',
    '给身体充值一下！','网络错误','正在连接中','请勿在其他设备登录你的游戏。',
])
def test_ordinary_story_dialogue_is_not_a_modal(app,text):
    assert story(app,(text,1000)).page()


@pytest.mark.parametrize('progress',[
    {'entered':True}, {'entry_pending':True}, {'checked_deck':True},
    {'refill_flow':{'stage':'submitted'}}, {'batch_home_verified':True},
])
def test_existing_round_keeps_ownership(app,progress):
    runner=Mock(state=progress)
    app.career_session._verify_next_round_home(runner,2)
    runner.page.assert_not_called()


@pytest.fixture
def session(app,tmp_path,monkeypatch):
    # Exercise the actual CLI, series, controller binding and persistence.
    # Replace all live boundaries, including notification delivery.
    backend=tmp_path/'pacer'
    endpoint='127.0.0.1:17999'
    root=backend/'runs/uaf-cn/17999-20261228-012345-111'
    root.mkdir(parents=True)
    (root/'request.json').write_text(json.dumps(dict(endpoint=endpoint)))
    monkeypatch.setattr(app.career_session,'PACER',backend)
    for key in ('UMA_ADB_PORT','UMA_PUBLIC_ENDPOINT','UMA_CUT_PORTABLE_ROOT','UMA_CUT_CAPTURE_BACKEND'):
        monkeypatch.setenv(key,'')
    monkeypatch.setattr(app.notifications,'send_event',Mock())
    monkeypatch.setattr(app.cut_portable_lease,'hold',lambda *args:nullcontext())
    fake=SimpleNamespace(serial=endpoint,last_frame=None,action_count=0,
                         ensure_connected=Mock(),owner=nullcontext)
    monkeypatch.setattr(app.device,'Device',lambda *args:fake)
    seen=[]
    arrival=SimpleNamespace(home=False,interrupted=False)
    arrival.has=lambda *_:arrival.interrupted
    monkeypatch.setattr(app.screen,'home_portal',lambda page:page.home)

    class Runner(app.PortraitCareer):
        scenario='uaf'
        page=Mock(return_value=arrival)
        return_from_lobby=Mock(return_value=False)

        def run(self,*,allow_start):
            assert allow_start
            seen.append((self.log.root.name,self.retry_unconfirmed))
            if len(seen)==2:
                self.save(skills_started=True,entered=True)
                raise app.screen.Hold('等待继续')
            self.save(done=True,owner_plan_key=self.owner_plan_key,final_page='home',endpoint=endpoint)

    def build(plan,log,device,*,fresh):
        runner=Runner()
        runner.bind(plan,root,log,device,SimpleNamespace(snapshot=lambda:{}),None,
                    fresh=fresh,initial={})
        return runner

    scenario=SimpleNamespace(build=build,preflight=lambda plan:{},
                             compile_request=lambda request:dict(career_batch=dict(max_careers=2)))
    monkeypatch.setattr(app.career_session,'import_module',lambda _:scenario)

    def main(mode):
        return app.career_session.main(['--scenario','uaf','--run',root.name,'--serial',endpoint,
                                        '--adb',str(Path(__file__).resolve()),mode])
    return SimpleNamespace(**locals())


@pytest.mark.parametrize('case,expected',[
    ('manual','manual_takeover'),('technical','career_stopped'),('operator',None),('silent',None)])
def test_cli_only_notifies_after_a_recorded_pause(app,session,monkeypatch,case,expected):
    from core.career_runtime.notices import ManualHandoff
    def run(runner,*,allow_start):
        if case=='manual':
            runner.plan['pause_turns']=[0]
            runner.advance(0)
        if case=='silent':
            raise ManualHandoff('checkpoint',point='checkpoint',turn=0,notify=False)
        if case=='operator':
            (session.root/'pause.flag').write_text('user')
            runner.log.check()
        raise app.screen.Hold('技术停点')
    monkeypatch.setattr(session.Runner,'run',run)
    sent=[]
    def fail(**kw):
        assert '"kind":"pause"' in (session.root/'trace.jsonl').read_text('utf8').splitlines()[-1]
        sent.append(kw['event_id'])
        raise OSError('mock offline')
    app.notifications.send_event.side_effect=fail
    assert session.main('--start')==2
    assert sent==([expected] if expected else [])
    assert json.loads((session.root/'series.json').read_bytes())['career_batch']['completed']==0
    assert not (session.root/'round-0002').exists()


def test_resume_after_unverified_round_still_requires_clean_home(app,session):
    s=session
    assert s.main('--start')==2
    assert s.seen==[(s.root.name,False)]  # first run allows mid-career takeover
    state=s.root/'round-0002/state.json'
    assert state.is_file() and not json.loads(state.read_bytes()).get('batch_home_verified')
    assert s.main('--resume')==2
    s.arrival.home=True
    s.arrival.interrupted=True
    assert s.main('--resume')==2
    assert len(s.seen)==1
    s.arrival.interrupted=False
    assert s.main('--resume')==2
    assert json.loads(state.read_bytes())['batch_home_verified'] is True
    assert s.seen[-1]==('round-0002',False)
    s.arrival.home=False
    assert s.main('--resume')==0
    assert s.seen[-1]==('round-0002',True)
    assert s.Runner.page.call_count==4
    assert not app.series.unfinished(s.root)


def test_archive_occurs_only_after_successful_series_creation(app,session,monkeypatch):
    old=session.root.parent/'17999-20261228-001122-222'
    old.mkdir()
    (old/'state.json').write_text('{"done":false}')
    with monkeypatch.context() as patch:
        patch.setattr(session.scenario,'preflight',Mock(side_effect=ValueError('预检失败')))
        assert session.main('--start')==2
        assert app.series.unfinished(old)
    with monkeypatch.context() as patch:
        patch.setattr(app.series.PortraitSeries,'_save',Mock(side_effect=OSError('写入失败')))
        assert session.main('--start')==2
        assert app.series.unfinished(old)
    assert (old/'state.json').exists()
    assert session.main('--start')==2  # second round hasn't reached home
    assert (session.root/'series.json').is_file()
    assert not app.series.unfinished(old)
    assert (old/'state.json').exists()
