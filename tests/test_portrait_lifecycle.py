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
        from core import portable_lease as cut_portable_lease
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
    [('通信错误',420)],
    [('网络连接',410),('错误',420)],
    [('连接已断开',420)],
])
def test_network_modal_over_story_preserves_recoverable_hold(app,overlay):
    pilot=story(app,*overlay,enabled=True)
    with pytest.raises(app.screen.Hold,match='网络连接异常') as exc:
        pilot.run(max_steps=4)
    assert type(exc.value) is app.screen.Hold
    pilot.tap.assert_not_called()


def test_safe_network_disconnect_auto_recovers_with_retry_cap(app):
    # 1. Idle/server disconnect with 返回标题页面 -> auto-taps return title and arms reload state machine
    p1 = story(
        app,
        ('连接已断开', 410),
        ('由于长时间内未进行操作，或与服务器的连接发生中断，即将返回游戏标题页面', 620),
        ('返回标题页面', 830),
        enabled=True,
    )
    page1 = p1.page()
    from core.career_runtime.modals import recover_network_disconnect
    assert recover_network_disconnect(p1, page1) is True
    assert p1._rollover_reads == 60
    assert p1._network_recoveries == 1
    assert p1.tap.call_args.args[0] == 'network-return-title'

    # 2. Network error with 重试 -> auto-taps retry up to 3 times, then pauses with Hold on 4th
    p2 = story(app, ('网络连接错误', 420), ('重试', 830), enabled=True)
    for expected in (1, 2, 3):
        pg = p2.page()
        assert recover_network_disconnect(p2, pg) is True
        assert p2._network_recoveries == expected
    assert p2.tap.call_count == 3
    with pytest.raises(app.screen.Hold, match='网络连接异常'):
        p2.page()

    # 3. 连接冲突错误 with 网络环境稳定 and 返回标题页面 (no other device text) -> safe return title
    p3 = story(
        app,
        ('连接冲突错误', 410),
        ('即将返回标题界面，请在网络环境稳定后重试', 620),
        ('返回标题页面', 830),
        enabled=True,
    )
    assert recover_network_disconnect(p3, p3.page()) is True
    assert p3.tap.call_args.args[0] == 'network-return-title'


def test_expiry_notice_dismissed_without_rollover_and_entry_disconnect_reset(app):
    from core.career_runtime.modals import dismiss_date_change

    # 1. 兑换积分到期通知 closed via left 关闭 even when _rollover_reads == 0
    frame = np.full((1280, 720, 3), 240, np.uint8)
    pilot = app.Pilot.__new__(app.Pilot)
    pilot.state = dict(entered=False, turn=0)
    pilot.plan = {}
    pilot.dev = SimpleNamespace(capture=lambda _: frame)
    pilot.eyes = SimpleNamespace(scan=lambda _: dict(tokens=[
        dict(text='兑换积分到期通知', bbox=[180, 360, 540, 420], confidence=0.99),
        dict(text='关闭', bbox=[140, 810, 260, 860], confidence=0.99),
        dict(text='前往招募', bbox=[450, 810, 610, 860], confidence=0.99),
    ]))
    pilot.log = Mock()
    pilot.tap = Mock()
    assert dismiss_date_change(pilot, pilot.page()) is True
    assert pilot.tap.call_args.args[0] == 'rollover-close-expiry'
    assert pilot.tap.call_args.args[1][0] < 300  # must tap left 关闭, never right 前往招募

    # 2. entry_pending + entry_disconnected on ordinary 主页 resets cleanly; without flag still holds
    home_pilot = app.Pilot.__new__(app.Pilot)
    home_pilot.state = dict(entered=False, entry_pending=True, entry_disconnected=True, spent_tp=15, turn=0)
    home_pilot.plan = {}
    home_pilot.dev = SimpleNamespace(capture=lambda _: frame)
    home_pilot.eyes = SimpleNamespace(scan=lambda _: dict(tokens=[
        dict(text='主页', bbox=[320, 1210, 400, 1255], confidence=0.99),
    ]))
    home_pilot.log = Mock()
    home_pilot.tap = Mock()
    home_pilot.save = lambda **kw: home_pilot.state.update(kw)
    assert home_pilot.entry(home_pilot.page(), allow_start=True) is True
    assert home_pilot.state['entry_pending'] is False
    assert home_pilot.state['entry_disconnected'] is False
    assert home_pilot.state['spent_tp'] is None

    home_pilot.state.update(entry_pending=True, entry_disconnected=False)
    with pytest.raises(app.screen.Hold, match='本次开局已经提交'):
        home_pilot.entry(home_pilot.page(), allow_start=True)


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
    home_portal=app.screen.home_portal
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


@pytest.mark.parametrize('case',['home','resume_badge','pause_capture','pause_scan'])
def test_manual_finish_real_page_checks_batch_pause_in_later_round(app,session,monkeypatch,case):
    s=session
    flags=stopped_finish(app,s,monkeypatch)
    assert s.main('--resume',*flags)==2  # arrive at the second stopped final turn
    current=s.root/'round-0002'
    flags=(flags[0],'2',flags[2],json.loads((current/'state.json').read_bytes())['key'])
    original={f:f.read_bytes() for f in (s.root/'series.json',current/'state.json')}
    # Restore actual page and home checks. Only the capture and OCR are synthetic.
    monkeypatch.setattr(s.Runner,'page',app.PortraitCareer.page)
    monkeypatch.setattr('core.career_runtime.finish.home_portal',s.home_portal)
    frame=s.arrival.im
    frame[::2]=120
    frame[1152:]=255
    frame[1152:,255:465]=(235,124,25)
    tokens=[token('主页',1235),token('赛事',1235),dict(token('养成',1080),bbox=[450,1050,630,1110])]
    if case=='resume_badge':
        tokens.append(token('继续养成',985))

    def capture(wait,*,allow_landscape_skip):
        assert not allow_landscape_skip
        if case=='pause_capture':(s.root/'pause.flag').touch()
        return frame

    def scan(image):
        if case=='pause_scan':(s.root/'pause.flag').touch()
        return dict(tokens=tokens)

    eyes=SimpleNamespace(scan=Mock(side_effect=scan))
    def build(*args,**kwargs):
        runner=s.build(*args,**kwargs)
        runner.eyes=eyes
        runner.save(observed_only=True)  # legacy normalization must stay in memory
        return runner
    monkeypatch.setattr(s.scenario,'build',build)
    s.fake.foreground.reset_mock()
    s.fake.capture=Mock(side_effect=capture)
    assert s.main('--resume',*flags)==(0 if case=='home' else 2)
    s.fake.capture.assert_called_once()
    assert eyes.scan.call_count==(0 if case=='pause_capture' else 1)
    assert s.fake.action_count==0 and len(s.seen)==2
    if case=='home':
        receipt=json.loads((current/'complete.json').read_bytes())
        assert receipt['stop_reason']=='manual_finish_home_verified' and receipt['manual_finish']['round']==2
        assert 'observed_only' not in json.loads((current/'state.json').read_bytes())
        batch=json.loads((s.root/'series.json').read_bytes())['career_batch']
        assert batch['completed']==2 and batch['tp_items_used']==2 and batch['carrots_used']==0
        assert s.main('--resume',*flags)==2
        s.fake.capture.assert_called_once()
    else:
        assert s.fake.foreground.call_count==1
        assert not (current/'complete.json').exists()
        assert all(f.read_bytes()==before for f,before in original.items())
        last=json.loads((s.root/'trace.jsonl').read_text('utf8').splitlines()[-1])
        assert last['kind']=='pause'
        assert ('已按要求暂停' if case.startswith('pause_') else '未确认干净的游戏主页') in last['message']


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


def _settlement_runner(app):
    runner=app.Pilot.__new__(app.Pilot)
    runner.state=dict(entered=True,turn=77,finishing=True,skills_done=True,
                      factor_submitted=True,actions=[],pending=dict(turn=77,action='race:goal'))
    runner.plan={}
    runner.log=Mock(root=Path('mock-logs'))
    runner.owner_plan_key='bound'
    runner.dev=SimpleNamespace(serial='offline',capture=Mock())
    runner.eyes=SimpleNamespace(scan=Mock())
    runner.tap=Mock()
    runner.idle=0
    runner.unchanged_story=0
    runner.prev=None
    runner.run_label=lambda:'offline'
    runner.save=lambda **updates:runner.state.update(updates)
    return runner


def _lobby_frame():
    im=np.full((1280,720,3),170,dtype=np.uint8)
    im[::2]=120
    im[1152:]=255
    im[1152:,255:465]=(235,124,25)
    return im


def _lobby_words(*overlays):
    return dict(tokens=[token('主页',1235),token('赛事',1235),
                        dict(token('养成',1080),bbox=[450,1050,630,1110]),
                        *(token(*row) for row in overlays)])


@pytest.mark.parametrize('offer,action',[('活动首页','dismiss-event-offer'),('团队编成','close-team-offer')])
def test_return_window_brief_home_settles_pending_once(app,offer,action):
    runner=_settlement_runner(app)
    page=app.screen.Page(_lobby_frame(),dict(tokens=[token('完成养成',330),token(offer,540),
                         dict(token('取消',835),bbox=[105,797,298,872])]))
    assert runner.terminal(page)
    assert runner.state['returning_home'] and runner.state['pending']
    runner.tap.assert_called_once_with(action,(201,834))
    runner.tap.reset_mock()
    home=_lobby_frame()
    runner.dev.capture.side_effect=[home,AssertionError('must not require a second home frame')]
    runner.eyes.scan.return_value=_lobby_words()
    runner.run(max_steps=2)
    runner.tap.assert_not_called()
    assert runner.dev.capture.call_args.args[0]<=.15
    assert runner.dev.capture.call_args.kwargs=={'allow_landscape_skip':False}
    runner.eyes.scan.assert_called_once_with(home)
    assert runner.state['done'] and runner.state['final_page']=='home'
    assert runner.state['turn']==78 and runner.state['pending'] is None
    assert len(runner.state['actions'])==1
    assert [x.args[0] for x in runner.log.event.call_args_list].count('complete')==1


def test_return_window_observes_during_loading_without_extra_ocr(app,monkeypatch):
    runner=_settlement_runner(app)
    runner.state['returning_home']=True
    clock=[0.]
    home=_lobby_frame()
    loading=np.zeros_like(home)
    monkeypatch.setattr('core.career_runtime.portrait.time',SimpleNamespace(monotonic=lambda:clock[0]))
    def capture(delay,*,allow_landscape_skip):
        assert not allow_landscape_skip
        clock[0]+=delay
        return home if .28<clock[0]<.44 else loading
    runner.dev.capture.side_effect=capture
    runner.eyes.scan.return_value=_lobby_words()
    runner._wait('加载',25,.6)
    runner.run(max_steps=2)
    runner.eyes.scan.assert_called_once_with(home)
    assert runner.state['done'] and runner.dev.capture.call_count==2
    runner.tap.assert_not_called()


@pytest.mark.parametrize('case',['footer_only','resume','date','badge','payment','pause','blank','overlay'])
def test_return_window_no_false_completion(app,case):
    runner=_settlement_runner(app)
    runner.state['returning_home']=True
    home=_lobby_frame()
    terms={'resume':[('继续养成',965)],'payment':[('购买确认',470)],
           'overlay':[('确定',1050)]}
    words=_lobby_words(*terms.get(case,[]))
    if case=='footer_only':words['tokens'].pop()
    if case=='date':words['tokens'].append(dict(token('初级12月',995),bbox=[420,980,620,1010]))
    if case=='badge':home[972:998,436:658]=(70,20,249)
    if case=='blank':home[:]=0
    runner.dev.capture.return_value=home
    runner.eyes.scan.return_value=words
    if case=='pause':
        runner.log.check.side_effect=app.screen.Hold('operator')
    if case in ('payment','pause'):
        with pytest.raises(app.screen.Hold):
            runner._observe_route()
        if case=='pause':runner.eyes.scan.assert_not_called()
    else:
        page=runner._observe_route()
        assert not runner.terminal(page)
        assert runner.eyes.scan.call_count==1 and runner.dev.capture.call_count<=6
    runner.tap.assert_not_called()
    assert not runner.state.get('done') and runner.state['pending']


@pytest.mark.parametrize('sheet',[True,False])
def test_return_window_gallery_stops_without_closing_or_starting(app,sheet):
    from core.career_runtime.notices import ManualHandoff
    runner=_settlement_runner(app)
    runner.state['returning_home']=True
    tokens=([token('优俊少女详情',68),token('养成信息',560),token('关闭',1183)] if sheet else
            [token('名人堂优俊少女一览',31),token('统一收藏',57),token('主页',1240)])
    page=app.screen.Page(_lobby_frame(),dict(tokens=tokens))
    with pytest.raises(ManualHandoff,match='游戏主页') as info:
        runner.terminal(page)
    assert not info.value.notify
    assert not runner.state.get('done') and runner.state['pending']
    runner.state={}
    runner.page=Mock(return_value=page)
    runner.return_from_lobby=Mock()
    with pytest.raises(ManualHandoff,match='游戏主页'):
        app.career_session._verify_next_round_home(runner,2)
    runner.return_from_lobby.assert_not_called()
    runner.tap.assert_not_called()


def test_return_window_initial_summary_and_regular_captures_unchanged(app):
    runner=_settlement_runner(app)
    runner.dev.capture.return_value=_lobby_frame()
    runner.eyes.scan.return_value=dict(tokens=[token('优俊少女详情',68),token('养成信息',550),token('关闭',1183)])
    assert runner.terminal(runner._observe_route())
    runner.dev.capture.assert_called_once_with(.35)
    runner.tap.assert_called_once_with('close-summary',(360,1183))
    runner._wait('transition',10,.45)
    runner.log.wait.assert_called_once_with(.45)


def test_return_window_cli_keeps_round_without_failure_report(app,session,monkeypatch):
    from core.career_runtime.finish import guard_gallery
    def show_gallery(runner,*,allow_start):
        session.fake.last_frame=_lobby_frame()
        page=app.screen.Page(session.fake.last_frame,
                             dict(tokens=[token('名人堂优俊少女一览',28),token('特殊转队',1080)]))
        guard_gallery(page,returning=True)
    monkeypatch.setattr(session.Runner,'run',show_gallery)
    assert session.main('--start')==2
    series=json.loads((session.root/'series.json').read_bytes())['career_batch']
    assert series['completed']==0 and series['started']==1
    assert series['runs'][0]['status']=='stopped'
    assert not (session.root/'round-0002').exists()
    assert not (session.root/'complete.json').exists()
    last=json.loads((session.root/'trace.jsonl').read_text(encoding='utf8').splitlines()[-1])
    assert last['kind']=='waiting-home' and '继续本轮' in last['message'] and 'frame' not in last
    app.notifications.send_event.assert_not_called()


def test_mid_run_manual_turn_advance_requires_two_consecutive_frames(app):
    from core.career_runtime.portrait import _ReobserveTurn
    runner = _settlement_runner(app)
    runner.state.update(
        turn=14, pending=None, actions=[{'turn': 13, 'action': 'rest'}],
        tracked_grid=[[5] * 5] * 3, bonds={'30161': 80},
        mid_pending=False, finishing=False, entry_pending=False,
    )
    saved_updates = []
    runner.save = lambda **kw: (runner.state.update(kw), saved_updates.append(kw))
    runner.log = Mock()

    # 1. Single-frame forward OCR glitch: raises _ReobserveTurn and does NOT realign
    with pytest.raises(_ReobserveTurn):
        runner._settle_turn(16)
    assert runner.state['turn'] == 14
    assert runner.state['tracked_grid'] == [[5] * 5] * 3

    # Returns to old turn on next frame -> clears seen marker
    runner._settle_turn(14)
    assert runner._unplanned_turn_seen is None

    # 2. Two consecutive frames showing turn=16 -> realigns cleanly & clears caches
    with pytest.raises(_ReobserveTurn):
        runner._settle_turn(16)
    runner._settle_turn(16)
    assert runner.state['turn'] == 16
    assert runner.state['tracked_grid'] is None
    assert runner.state['bonds'] == {}
    assert runner.state['manual_intervals'][-1]['from_turn'] == 14
    assert runner.state['manual_intervals'][-1]['to_turn'] == 16

    # 3. Backward turn still raises Hold immediately
    with pytest.raises(app.screen.Hold, match='育成日期不连续'):
        runner._settle_turn(12)


def test_centered_race_result_next_button_without_concert(app):
    runner = _settlement_runner(app)
    runner.state.update(race={'turn': 30, 'phase': 'result'}, pending=None)
    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    # Bright green centered '下一页' button at x=360, y=1215
    im[1198:1240, 271:447] = (50, 210, 80)
    page = app.screen.Page(im, {'tokens': [
        token('排名表', 60),
        token('粉丝数', 400),
        token('下一页', 1215),
    ]})
    tapped = []
    runner._advance_display = lambda name, pt: tapped.append((name, pt))
    assert runner.race_screen(page) is True
    assert tapped == [('result-next', (360, 1215))]
