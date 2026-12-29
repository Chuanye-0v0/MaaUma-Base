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
    fake=SimpleNamespace(serial=endpoint,last_frame=None,action_count=0,foreground=Mock(),
                         ensure_connected=Mock(),owner=nullcontext)
    device_type=app.device.Device
    monkeypatch.setattr(app.device,'Device',lambda *args:fake)
    seen=[]
    arrival=SimpleNamespace(home=False,interrupted=False,im=np.zeros((1280,720,3),np.uint8))
    arrival.has=lambda *_:arrival.interrupted
    monkeypatch.setattr(app.screen,'home_portal',lambda page:page.home)
    monkeypatch.setattr('core.career_runtime.finish.home_portal',app.screen.home_portal)

    class Runner(app.PortraitCareer):
        scenario='uaf'
        final_turn=77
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

    def main(mode,*options):
        return app.career_session.main(['--scenario','uaf','--run',root.name,'--serial',endpoint,
                                        '--adb',str(Path(__file__).resolve()),mode,*options])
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


def stopped_finish(app,s,monkeypatch,limit=2):
    s.scenario.compile_request=lambda request:dict(career_batch=dict(max_careers=limit),
        tp_budget=dict(tp_items=3,carrots=0))
    def stop(runner,*,allow_start):
        s.seen.append((runner.log.root.name,runner.tp_left['tp_items']))
        runner.save(entered=True,finishing=True,turn=77,skills_started=True,
                    pending=dict(turn=77,action='race:goal'),
                    entry_refill=dict(kind='tp_items',amount=1,verified=True))
        raise app.screen.Hold('手动收尾测试停点')
    monkeypatch.setattr(s.Runner,'run',stop)
    assert s.main('--start')==2
    s.arrival.home=True
    app.notifications.send_event.reset_mock()
    return ('--manual-finish-round','1','--manual-finish-key',json.loads((s.root/'state.json').read_bytes())['key'])


def test_manual_finish_uses_only_stopped_round_and_resumes_same_budget(app,session,monkeypatch):
    s=session
    flags=stopped_finish(app,s,monkeypatch)
    state0=json.loads((s.root/'state.json').read_bytes())
    assert s.main('--resume',*flags)==2  # the fake runner stops in the second round
    assert s.seen==[(s.root.name,3),('round-0002',2)]
    assert [c.kwargs['event_id'] for c in app.notifications.send_event.call_args_list]==['career_stopped']
    st=json.loads((s.root/'state.json').read_bytes())
    assert st['done'] and not st['pending'] and st['turn']==77
    assert st['manual_finish']['previous_pending']==state0['pending']
    assert not {'factor_submitted','factor_result','skills_done','remaining_pt','exit_training'} & st.keys()
    assert st['entry_refill']==state0['entry_refill']
    first=json.loads((s.root/'complete.json').read_bytes())
    assert first['manual_finish']==st['manual_finish']
    assert first['stop_reason']=='manual_finish_home_verified'
    second=s.root/'round-0002'
    assert json.loads((second/'state.json').read_bytes())['key']==flags[-1]
    app.notifications.send_event.reset_mock()
    assert s.main('--resume',*flags)==2  # same frozen key, stale round
    assert not (second/'complete.json').exists()
    assert s.main('--resume',flags[0],'2',*flags[2:])==0
    assert not app.series.unfinished(s.root)
    batch=json.loads((s.root/'series.json').read_bytes())['career_batch']
    assert batch['completed']==2 and batch['tp_items_used']==2 and batch['carrots_used']==0
    assert not (s.root/'round-0003').exists()
    assert s.main('--resume',flags[0],'2',*flags[2:])==2
    assert len(s.seen)==2
    app.notifications.send_event.assert_not_called()


@pytest.mark.parametrize('blocked',[
    'no_home','continue','moved','stale_key','wrong_endpoint','wrong_plan','running','turn',
    'not_entered','not_finishing','done','discarded','pause','late_pause','late_discard','late_write',
    'key_only','index_only','start','check','uppercase',
])
def test_manual_rejects_wrong_context_without_touching_progress(app,session,monkeypatch,blocked):
    s=session
    flags=list(stopped_finish(app,s,monkeypatch))
    mode='--resume'
    def change(file,**edits):
        path=s.root/file
        old=json.loads(path.read_bytes())
        if file=='series.json':old['career_batch']['runs'][-1].update(edits)
        else:old.update(edits)
        path.write_text(json.dumps(old))
    if blocked=='no_home':s.arrival.home=False
    if blocked=='continue':s.arrival.interrupted=True
    if blocked=='moved':change('series.json',run_root=str(s.root.parent/'other'))
    if blocked=='stale_key':flags[-1]='f'*64
    if blocked=='wrong_endpoint':change('state.json',endpoint='127.0.0.1:10000')
    if blocked=='wrong_plan':change('state.json',owner_plan_key='bad')
    if blocked=='running':change('series.json',status='running')
    if blocked=='turn':change('state.json',turn=76)
    if blocked=='not_entered':change('state.json',entered=False)
    if blocked=='not_finishing':change('state.json',finishing=False)
    if blocked=='done':change('state.json',done=True)
    if blocked=='discarded':(s.root/'discarded.flag').touch()
    if blocked=='pause':(s.root/'pause.flag').touch()
    if blocked.startswith('late_'):
        def changed():
            if blocked=='late_write':change('state.json',turn=76)
            else:(s.root/('pause.flag' if blocked=='late_pause' else 'discarded.flag')).touch()
            return s.arrival
        s.Runner.page.side_effect=changed
    if blocked=='key_only':flags=flags[2:]
    if blocked=='index_only':flags=flags[:2]
    if blocked in ('start','check'):mode='--'+blocked
    if blocked=='uppercase':flags[-1]=flags[-1].upper()
    series=(s.root/'series.json').read_bytes()
    state=(s.root/'state.json').read_bytes()
    assert s.main(mode,*flags)==2
    assert not (s.root/'complete.json').exists()
    assert not (s.root/'round-0002').exists()
    assert series==(s.root/'series.json').read_bytes()
    if blocked!='late_write':
        assert state==(s.root/'state.json').read_bytes()
    assert len(s.seen)==1
    s.Runner.return_from_lobby.assert_not_called()
    app.notifications.send_event.assert_not_called()


@pytest.mark.parametrize('text',['高级11月下半月','出道前','初级','总决赛','继续养成','养成中断','新手操作','技能获取','取消'])
def test_manual_home_requires_no_resume_badge_or_overlay(app,session,text):
    from core.career_runtime.finish import manual_finish_home
    def page(label,y):
        p=app.screen.Page(session.arrival.im,{'tokens':[dict(text=label,confidence=.98,bbox=[440,y-10,650,y+10])]})
        p.home=True
        return p
    assert not manual_finish_home(page(text,985))
    p=page('活动中',1137)
    assert manual_finish_home(p)
    p.im[967:1007,420:672]=(120,40,251)
    assert not manual_finish_home(p)


@pytest.mark.parametrize('cut',['state','receipt','none'])
def test_manual_stop_after_honoured_across_storage_cut(app,session,monkeypatch,cut):
    s=session
    flags=stopped_finish(app,s,monkeypatch)
    (s.root/'stop-after.flag').touch()
    write=app.device.atomic_write
    def fail(path,data):
        if path.name==('complete.json' if cut=='state' else 'series.json'):
            raise OSError('interrupted')
        write(path,data)
    with monkeypatch.context() as patch:
        if cut!='none':patch.setattr(app.device,'atomic_write',fail)
        assert s.main('--resume',*flags)==(0 if cut=='none' else 2)
    if cut!='none':
        assert s.main('--resume')==0
    batch=json.loads((s.root/'series.json').read_bytes())['career_batch']
    assert batch['stopped_after']==batch['completed']==1
    assert batch['runs'][0]['completion']['reason']=='manual_finish_home_verified'
    assert len(s.seen)==1 and not (s.root/'round-0002').exists()
    app.notifications.send_event.assert_not_called()


def test_manual_capture_blocks_landscape_skip(app,session,monkeypatch):
    s=session
    flags=stopped_finish(app,s,monkeypatch)
    dev=s.device_type.__new__(s.device_type)
    dev.size=None
    dev.log=Mock()
    dev._after_navigation=Mock(return_value=np.zeros((720,1280,3),np.uint8))
    dev._skip_landscape=Mock()
    s.fake.capture=dev.capture
    monkeypatch.setattr(s.Runner,'page',app.PortraitCareer.page)
    assert s.main('--resume',*flags)==2
    dev._after_navigation.assert_called_once()
    dev._skip_landscape.assert_not_called()
    assert not (s.root/'complete.json').exists()


def test_ordinary_resume_prompts_for_operator_confirmation_before_factor_worker(app,session):
    from core.career_runtime.finish import FreeFinish
    runner=SimpleNamespace(scenario='uaf',final_turn=77,state=dict(
        turn=77,entered=True,finishing=True,skills_started=True,factor_worker=True))
    session.arrival.home=True
    with pytest.raises(app.screen.Hold,match='已手动收尾'):
        FreeFinish.terminal(runner,session.arrival)
