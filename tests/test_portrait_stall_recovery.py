"""No real clock, game process, installation or device calls."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import json

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def rt():
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.career_runtime import stalls, screen, portrait, device, modals
        from core.uaf_cn import plan
        from bridges.skills.backend.core import stall_watch
        yield SimpleNamespace(**locals())


def frame(rt, image, *words):
    return rt.screen.Page(image, dict(tokens=[
        dict(text=s, confidence=.99, bbox=[x, y, x+14, y+10]) for s, x, y in words]))


@pytest.fixture
def case(rt, monkeypatch):
    a = rt.portrait.PortraitCareer()
    a.scenario = 'uaf'
    a.plan = {'uaf_restart_on_stall': True}
    a.state = dict(entered=True, turn=23)
    a.prev, a.repeats = 'meet-overview', 3
    a.log = Mock()
    a.save = lambda **updates: a.state.update(updates)
    im = np.zeros((1280,720,3), np.uint8)
    page = frame(rt, im, ('摸底测试',100,100), ('举办',250,300))
    clock = SimpleNamespace(value=0.)
    monkeypatch.setattr(rt.stalls, 'time', SimpleNamespace(monotonic=lambda: clock.value))
    def wait(seconds):
        clock.value += seconds
    a.log.wait.side_effect = wait
    def capture(delay, *, allow_landscape_skip=True):
        assert not allow_landscape_skip
        wait(delay)
        return im
    a.dev = Mock(serial='127.0.0.1:5678', size=(720,1280), last_frame=im)
    a.dev.capture.side_effect = capture
    a.dev.read_adb_frame.return_value = im
    a._stall_watch = w = rt.stalls.PortraitWatch(a)
    w.observe(page)
    restart = Mock()
    monkeypatch.setattr(rt.stalls, 'reconnect', restart)
    return SimpleNamespace(host=a, page=page, clock=clock, w=w, reconnect=restart,
                           error=rt.stalls.NavigationLimit('limit'))


def test_real_entry_points_do_not_click_again(rt, case):
    a = case.host
    with pytest.raises(rt.stalls.NavigationLimit) as exc:
        a.tap('meet-overview', (300,1000),limit=3)
    a._stall_watch.recover(exc.value)
    a.dev.tap.assert_not_called()
    a.dev.restart_game.assert_called_once_with()
    assert case.clock.value == 30
    assert a.dev.read_adb_frame.call_count == 2
    assert a.state['stall_restart']['status']=='resumed'
    case.reconnect.assert_called_once_with(a)
    with pytest.raises(rt.screen.Hold):
        case.w.recover(exc.value)
    a.dev.restart_game.assert_called_once()


def _training_reward(rt, case, monkeypatch, *extra):
    from core.uaf_cn import pilot
    monkeypatch.setattr(pilot,'skip_button_state',lambda im:'double')
    a=case.host
    a.state.update(turn=52,converted_turn=52,pending={'turn':52,'action':'consult:yellow:blue+train:0'})
    a.prev='execute-speed'
    a.movie_skip=lambda page:False
    a.story=lambda page:pilot.Pilot.story(a,page)
    p=frame(rt,case.page.im,('养成',41,26),('高级3月上半月',229,52),
            ('技能点数提升了4',170,990),('秋川理事长的友情槽提升了5',238,1030),
            ('跳过',224,1249),('缩短版',406,1246),('记录',544,1247),*extra)
    return a,p


@pytest.mark.parametrize('enabled',[False,True])
def test_story_result_nudges_then_uses_opt_in_clock_without_replaying_training(rt,case,monkeypatch,enabled):
    a,p=_training_reward(rt,case,monkeypatch)
    a.plan['uaf_restart_on_stall']=enabled
    pending=a.state['pending'].copy()
    if not enabled:a._stall_watch=None
    for _ in range(10):
        if enabled:case.w.observe(p)
        assert a.story(p)
        case.clock.value+=2
    assert [call.args for call in a.dev.tap.call_args_list]==[
        ('story-nudge-3',360,600),('story-nudge-6',360,600)]
    a.dev.restart_game.assert_not_called()
    if enabled:
        case.w.observe(p)
        with pytest.raises(rt.stalls.NavigationLimit) as exc:a.story(p)
        case.w.recover(exc.value)
        assert 30<=a.state['stall_restart']['seconds']<31
        a.dev.restart_game.assert_called_once()
        assert a.dev.read_adb_frame.call_count==2
        case.reconnect.assert_called_once_with(a)
    else:
        with pytest.raises(rt.screen.Hold,match='剧情画面') as exc:a.story(p)
        assert not isinstance(exc.value,rt.stalls.NavigationLimit)
        a.dev.restart_game.assert_not_called()
    assert a.state['pending']==pending and a.dev.tap.call_count==2


@pytest.mark.parametrize('word',['技能','训练','选项效果','确认','支付','使用道具','闹钟','取消'])
def test_reward_text_never_overrides_real_buttons(rt,case,monkeypatch,word):
    a,p=_training_reward(rt,case,monkeypatch,(word,597,1026))
    for _ in range(7):a.story(p)
    a.dev.tap.assert_not_called()
    a.prev='story-nudge-6'
    assert not rt.stalls.eligible(a,p)


def test_story_recovery_only_for_recognized_post_training_results(rt,case,monkeypatch):
    a,p=_training_reward(rt,case,monkeypatch)
    assert not rt.stalls.eligible(a,p)
    a.prev='story-nudge-6'
    assert rt.stalls.eligible(a,p)
    assert not rt.stalls.eligible(a,case.page)
    for bad in (dict(turn=51,action='train:0'),dict(turn=52,action='race:goal'),
                dict(turn=52,action='consult:yellow:blue'),dict(turn=52,action='buy')):
        a.state['pending']=bad
        assert not rt.stalls.eligible(a,p)


def test_submitted_race_frozen_on_list_preserves_receipts(rt,case):
    a=case.host
    a.prev='confirm-race'
    pending={'turn':23,'action':'race:goal'}
    race=dict(turn=23,phase='submitted',goal=True,name=None)
    a.state.update(pending=pending,race=race)
    p=frame(rt,case.page.im,('赛事一览',32,6),('参赛',333,1080))
    case.w.observe(p)
    case.w.recover(case.error)
    assert a.state['pending']==pending and a.state['race']==race
    assert case.clock.value==30
    a.dev.restart_game.assert_called_once()
    a.dev.tap.assert_not_called()


@pytest.mark.parametrize('change',[
    dict(entered=False),dict(entry_pending=True),dict(mid_pending={'phase':'open'}),
    dict(outing_requested=True),dict(refill_flow={'phase':'done'}),
    dict(finishing=True),dict(done=True),dict(conversion={'phase':'confirm'}),
    dict(stall_restart={'status':'requested'}),dict(factor_worker=True),
    dict(pending={'turn':23,'action':'train:0'}),
    dict(pending={'turn':23,'action':'race:goal'},race={'turn':23,'phase':'submitted'}),
    dict(race={'turn':23,'phase':'ranked','retry_phase':'confirm'}),
])
def test_ineligible_state_never_attempts_recovery(case,rt,change):
    a=case.host
    a.state.update(change)
    with pytest.raises(rt.screen.Hold,match='limit'):
        case.w.recover(case.error)
    a.dev.restart_game.assert_not_called()
    a.dev.read_adb_frame.assert_not_called()


@pytest.mark.parametrize('word',['登录','购买','充值','消耗','账号已在其他设备登录','确定','取消','验证码',
                                 '网络错误','是否','重新挑战','使用闹钟','指定因子','支付','确认放弃'])
def test_sensitive_and_manual_pages(case,rt,word):
    assert not rt.stalls.eligible(case.host,frame(rt,case.page.im,(word,200,200)))


def test_moving_and_stale_captures_do_not_restart(case,rt):
    a=case.host
    other=case.page.im.copy()
    other[-1,-1,0]=1
    a.dev.capture.side_effect=None
    a.dev.capture.return_value=other
    with pytest.raises(rt.screen.Hold,match='limit'):
        case.w.recover(case.error)
    a.dev.restart_game.assert_not_called()
    a.dev.read_adb_frame.return_value=other
    with pytest.raises(rt.screen.Hold,match='独立截图'):
        case.w.recover(case.error)
    a.dev.restart_game.assert_not_called()


def test_motion_resets_and_suspension_is_not_elapsed(case,rt):
    w=case.w
    for t in range(1,30):
        case.clock.value=t
        w.observe(case.page)
    other=case.page.im.copy()
    other[1,1]=4
    case.clock.value=30
    w.observe(frame(rt,other,('目标',100,100)))
    assert w.watch.since==30
    case.clock.value=80
    w.observe(case.page)
    assert w.watch.since==80
    for t in range(81,110):
        case.clock.value=t
        w.observe(case.page)
    case.clock.value=110
    with pytest.raises(rt.stalls.NavigationLimit):
        w.observe(case.page)


def test_pause_and_changed_device_preempt_restart(case,rt):
    a=case.host
    a.dev.serial='127.0.0.1:9999'
    with pytest.raises(rt.screen.Halt):
        case.w.recover(case.error)
    a.dev.serial=case.w.watch.endpoint
    a.log.check.side_effect=[None]*5+[rt.screen.Halt('pause')]
    with pytest.raises(rt.screen.Halt,match='pause'):
        case.w.recover(case.error)
    a.dev.restart_game.assert_not_called()


def test_uncertain_adb_response_consumes_restart_once(case,rt):
    a=case.host
    a.dev.restart_game.side_effect=rt.screen.Hold('offline')
    with pytest.raises(rt.screen.Hold,match='offline'):
        case.w.recover(case.error)
    assert a.state['stall_restart']['status']=='requested'
    with pytest.raises(rt.screen.Hold):
        case.w.recover(case.error)
    a.dev.restart_game.assert_called_once()
    case.reconnect.assert_not_called()


def test_device_only_stops_and_starts_game(rt):
    d=Mock()
    d._run.return_value=b'ok'
    rt.device.Device.restart_game(d)
    d.foreground.assert_called_once()
    assert [c.args for c in d._run.call_args_list]==[
        ('shell','am','force-stop','com.bilibili.umamusu'),
        ('shell','am','start','-n','com.bilibili.umamusu/com.uo.sdk.SplashActivity')]
    d.reset_mock()
    d.foreground.side_effect=rt.screen.Halt('wrong foreground')
    with pytest.raises(rt.screen.Halt):rt.device.Device.restart_game(d)
    d._run.assert_not_called()


@pytest.mark.parametrize('word',['选择剧本','选择养成模式','协助卡编成','最终确认','同意协议','登录过期','切换账号'])
def test_reconnect_does_not_enter_setup_or_select_account(rt,word):
    a=Mock(state=dict(entered=True))
    a.page.return_value=frame(rt,np.zeros((1280,720,3),np.uint8),(word,150,100))
    with pytest.raises(rt.screen.Hold):rt.stalls.reconnect(a)
    a.tap.assert_not_called()


def test_resume_existing_only_once(rt):
    im=np.zeros((1280,720,3),np.uint8)
    im[800:850,390:490]=(0,244,0)
    modal=frame(rt,im,('继续养成',220,300),('删除数据',130,816),('继续',420,816))
    ready=frame(rt,im,('进入训练',100,130))
    a=Mock(state=dict(entered=True))
    a.page.side_effect=[modal,modal,ready]
    a.in_career_screen.return_value=True
    rt.stalls.reconnect(a)
    a.tap.assert_called_once_with('continue-career',(427,821),limit=3)
    assert not a._align_resume


def test_plan_switch_is_strict_and_preserves_existing_plan(rt,tmp_path):
    for name, rows in (
        ('roster',[dict(card_id=103202,name='测试',outfit='默认',stat_bonus=[8,0,8,0,14])]),
        ('goals',[dict(card_id=103202,goals=[dict(type='debut',turn=11)])]),
        ('supports',[])):
        (tmp_path/(name+'.json')).write_text(json.dumps(dict(entries=rows)),encoding='utf8')
    key='uaf_restart_on_stall'
    for mode, strategy in [('regular','uaf.n1l.reserve'),('parent','uaf.n1p0.gauge_ue')]:
        req=dict(schema='maauma.uaf.request.v1',mode=mode,character_id='103202',strategy_id=strategy)
        base=rt.plan.compile_request(req,reference=tmp_path)
        assert rt.plan.compile_request({**req,key:False},reference=tmp_path)==base
        assert rt.plan.compile_request({**req,key:True},reference=tmp_path)=={**base,key:True}
        for nonbool in ('true',1,None):
            with pytest.raises(rt.screen.Hold):rt.plan.compile_request({**req,key:nonbool},reference=tmp_path)


def test_daily_observer_has_same_clock_and_resets_on_wait(rt):
    sw=rt.stall_watch
    d=Mock(endpoint='e',loading_stall_seconds=None)
    d.capture.side_effect=[dict(endpoint='e',frame_sha256='f',page=name,captured_monotonic=t)
                           for name,t in [('normal',1),('auth_blocked',30),('normal',59),('normal',60)]]
    with sw.StallWatch('e',SimpleNamespace(is_set=lambda:False))as watch:
        watch.attach(d)
        for _ in range(3):d.capture()
        with pytest.raises(RuntimeError,match='game_stalled'):d.capture()


@pytest.mark.parametrize('on',[False,True])
def test_runner_unwinds_then_reobserves_without_a_fourth_input(rt,monkeypatch,on):
    """The real portrait route receives a static, actionable screen, then a fresh HUD."""
    class Session(rt.portrait.PortraitCareer):
        def run_label(self): return 'offline'
        def _opening(self,p): return rt.portrait.NEXT_HANDLER
        def _finish(self,p):return rt.portrait.NEXT_HANDLER
        def _active_turn(self,p):
            if p.has('育成主页'):
                self.found=True
                return None
            return rt.portrait.NEXT_HANDLER
        def route(self,p):
            self.tap('meet-overview',(259,1203))
            return True
        def handle_options(self,p): return False
        def story(self,p):return False
        def save(self,**changes):self.state.update(changes)
        def in_career_screen(self,p):return bool(p.has('育成主页'))
    c=Session()
    c.plan={'uaf_restart_on_stall':on}
    c.state=dict(entered=True,turn=23,pending=dict(turn=23,action='race:希望锦标赛'),
                 race=dict(phase='ranked',name='希望锦标赛',turn=23))
    c.dev=Mock(serial='127.0.0.1:4321',size=(720,1280))
    im=np.zeros((1280,720,3),np.uint8)
    other=im.copy()
    other[0,0]=200
    c.eyes=Mock()
    c.eyes.scan.side_effect=lambda image: frame(rt,image,('育成主页' if image is other else '摸底测试',100,200)).info
    c.log=Mock()
    c.prev=None
    clock=SimpleNamespace(value=0.)
    monkeypatch.setattr(rt.stalls,'time',SimpleNamespace(monotonic=lambda:clock.value))
    def capture(delay,**kwargs):
        clock.value+=delay
        c.dev.last_frame=other if c.dev.restart_game.called else im
        return c.dev.last_frame
    c.dev.capture.side_effect=capture
    c.dev.read_adb_frame.return_value=im
    if on:
        c.run()
        assert c.found and c.state['stall_restart']['status']=='resumed'
        assert 30<=c.state['stall_restart']['seconds']<31
        assert c.state['pending']['turn']==23
        c.dev.restart_game.assert_called_once()
    else:
        with pytest.raises(rt.screen.Hold,match='同一页面没有推进'):c.run()
        c.dev.restart_game.assert_not_called()
        c.dev.read_adb_frame.assert_not_called()
    assert c.dev.tap.call_count==3


@pytest.mark.parametrize('restored',[52,53,54,'story'])
def test_uaf_story_reconnect_preserves_training_until_next_date(rt,monkeypatch,restored):
    from core.uaf_cn import pilot
    monkeypatch.setattr(pilot,'skip_button_state',lambda im:'double')
    class Session(rt.portrait.PortraitCareer):
        scenario='uaf'
        story=pilot.Pilot.story
        def run_label(self):return 'offline'
        def _opening(self,p):return rt.portrait.NEXT_HANDLER
        def _finish(self,p):return rt.portrait.NEXT_HANDLER
        def home_visible(self,p):return p.has('育成主页')
        def in_career_screen(self,p):return self.home_visible(p)
        def _active_turn(self,p):
            if self.home_visible(p):
                self.found=True
                return None
            return rt.portrait.NEXT_HANDLER
        def movie_skip(self,p):return False
        def route(self,p):return False
        def handle_options(self,p):return False
        def save(self,**changes):self.state.update(changes)

    c=Session()
    c.plan={'uaf_restart_on_stall':True}
    pending=dict(turn=52,action='consult:yellow:blue+train:0')
    c.state=dict(entered=True,turn=52,converted_turn=52,pending=pending.copy())
    c.prev='execute-speed'
    c.dev=Mock(serial='127.0.0.1:4321',size=(720,1280))
    c.log,c.eyes=Mock(),Mock()
    im=np.zeros((1280,720,3),np.uint8)
    home=im.copy()
    home[0,0]=255
    result=frame(rt,im,('技能点数提升了4',142,990),('跳过',222,1240),('记录',545,1240))
    c.eyes.scan.side_effect=lambda image: (frame(rt,image,('育成主页',344,254))
                                          if image is home else result).info
    c.eyes.hud.return_value=dict(turn=restored)
    clock=SimpleNamespace(value=0.,after=0)
    monkeypatch.setattr(rt.stalls,'time',SimpleNamespace(monotonic=lambda:clock.value))
    def wait(seconds):clock.value+=seconds
    def capture(delay,**kwargs):
        wait(delay)
        if c.dev.restart_game.called:clock.after+=1
        c.dev.last_frame=home if clock.after>(1 if restored=='story' else 0) else im
        return c.dev.last_frame
    c.log.wait.side_effect=wait
    c.dev.capture.side_effect=capture
    c.dev.read_adb_frame.return_value=im
    if restored in (52,54):
        with pytest.raises(rt.screen.Hold,match='下一回合'):c.run()
        assert c.state['stall_restart']['status']=='launched'
    else:
        c.run()
        assert c.found and c.state['stall_restart']['status']=='resumed'
    assert c.state['pending']==pending and c.state['turn']==52
    assert c.unchanged_story==0 and c.last_story is None
    c.dev.restart_game.assert_called_once()
    assert 30<=c.state['stall_restart']['seconds']<31
    assert [x.args[0] for x in c.dev.tap.call_args_list]==['story-nudge-3','story-nudge-6']


def test_partial_title_footer_is_a_wait_not_login_or_an_input(rt):
    im = np.zeros((1280,720,3),np.uint8)
    footer=frame(rt,im,('本游戏不支持实名认证18岁以下的用户登录体验',80,1250))
    ready=frame(rt,im,('育成主页',100,100))
    a=Mock(state=dict(entered=True))
    a.page.side_effect=[footer,ready]
    a.in_career_screen.return_value=True
    rt.stalls.reconnect(a)
    assert a.page.call_count==2
    a.tap.assert_not_called()
    a.page.side_effect=[frame(rt,im,('实名认证',210,360))]
    with pytest.raises(rt.screen.Halt):rt.stalls.reconnect(a)
    a.tap.assert_not_called()


def test_after_restart_same_confirmed_race_does_not_submit_again(rt):
    im=np.zeros((1280,720,3),np.uint8)
    pending=dict(turn=69,action='race:goal')
    a=Mock(state=dict(entered=True,turn=69,pending=pending,race=dict(phase='submitted',turn=69)))
    a.page.return_value=frame(rt,im,('赛事一览',35,6),('参赛',300,1080))
    with pytest.raises(rt.screen.Hold,match='未再次参赛'):rt.stalls.reconnect(a)
    assert a.state['pending']==pending
    a.tap.assert_not_called()
