"""Shared daily-task navigation delivered to the portrait career opener."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,call

import numpy as np
import pytest

from _backend_isolation import backend_imports


def token(text,x,y):
    return dict(text=text,confidence=.98,bbox=[x,y,x+80,y+24])


HOME=token('主页',320,1220)
CLOSE=token('关闭',320,1160)
MENU=[token('菜单',310,34),token('标题页面',475,1021),CLOSE]
PROFILE=[token('个人资料',32,14),token('训练员账号',300,320),HOME]
OUTSIDE=[token('强化编成',30,160),token('协助卡',455,900),HOME]
DETAIL=[token('养成优俊少女详情',245,42),CLOSE]
LIST=[token('养成优俊少女一览解锁',62,26),token('返回',36,1050),HOME]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:65535')
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend',
                         ('core','bridges','scripts','desktop','config')):
        from core.career_runtime import home_entry,flow
        from core.career_runtime.screen import Page,Hold
        from core.uaf_cn.pilot import Pilot
        from core import page_identity
        # Public sources inherit this template pack at assembly. Keep the
        # actual navigator, both daily observers and their OCR decisions.
        monkeypatch.setattr(page_identity,'_manifest',lambda:[])
        frame=np.full((1280,720,3),50,np.uint8)
        pilot=Pilot.__new__(Pilot)
        pilot.dev=SimpleNamespace(serial='127.0.0.1:65535')
        pilot.eyes=SimpleNamespace(engine=None)
        pilot.log=Mock()
        pilot.allow_start=True
        pilot.idle=0
        pilot.plan={'name':'示例','select_variant':False}
        pilot.assets=Path('missing')
        pilot.state=dict(entered=False,actions=[],turn=0)
        pilot.support=None
        pilot.tap=Mock()
        def page(words):
            return Page(frame,dict(tokens=words,fields={}))
        return_api=SimpleNamespace(nav=home_entry,pilot=pilot,frame=frame,flow=flow,Hold=Hold,page=page)
        yield return_api


def route(app,initial,*fresh):
    pilot=app.pilot
    pilot.page=Mock(side_effect=[app.page(w) for w in fresh])
    return pilot.return_from_lobby(app.page(initial))


@pytest.mark.parametrize('words,action',[
    (PROFILE,'back_home'),(OUTSIDE,'back_home'),(MENU,'close_menu'),
    ([token('日常赛事',30,17),HOME],'return_home'),
    ([token('商店',25,19),token('兑换',99,655),HOME],'return_home'),
    ([token('团队赛事',268,835),token('团队编成',267,949),HOME],'return_home'),
])
def test_real_daily_routes_without_touching_game(app,words,action,monkeypatch):
    import core.current_profile.observer as inventory
    old=inventory.observe
    def arrive(raw,tokens):
        if tokens==[HOME]:
            return dict(page='home',actions={})
        return old(raw,tokens)
    monkeypatch.setattr(inventory,'observe',arrive)
    assert route(app,words,words,[HOME])
    assert app.pilot.tap.call_count==1
    assert app.pilot.tap.call_args.args[0]=='setup-'+action
    assert 'trainer_id' not in str(app.pilot.log.event.call_args)


def test_closes_detail_then_goes_home_once_and_reobserves(app,monkeypatch):
    tokens=[HOME]
    monkeypatch.setattr(app.nav,'home_portal',lambda p:(580,1080) if p.info['tokens']==tokens else None)
    pilot=app.pilot
    pilot.page=Mock(side_effect=[app.page(w) for w in [DETAIL,DETAIL,LIST,LIST,tokens]])
    assert pilot._opening(app.page(DETAIL)) is app.flow.REOBSERVE
    assert pilot.tap.call_args_list==[call('setup-close_detail',(360,1172)),call('setup-back_home',(360,1232))]
    assert not pilot.state['entered'] and not pilot.state.get('entry_pending')


@pytest.mark.parametrize('label',[
    '是否购买','登录','选择剧本','选择继承优俊少女','协助卡编成','最终确认',
    '继续养成','养成结束','技能获取','选择因子','回复训练值','确定','取消','外出',
])
def test_underlying_footer_does_not_steal_actions(app,label):
    assert not route(app,OUTSIDE+[token(label,300,1030)])
    app.pilot.tap.assert_not_called()
    app.pilot.page.assert_not_called()


@pytest.mark.parametrize('key',['entered','entry_pending','spent_tp','refill_flow','pending','turn','finishing','done'])
def test_existing_career_and_submission_keep_ownership(app,key):
    app.pilot.state[key]=1
    assert not route(app,OUTSIDE)
    app.pilot.tap.assert_not_called()


def test_changed_before_input_never_uses_stale_home_coordinate(app):
    assert route(app,OUTSIDE,[token('最终确认',312,49)])
    app.pilot.tap.assert_not_called()


def test_unknown_and_orphan_footer_do_not_trigger_home(app):
    assert not route(app,[HOME])
    app.pilot.tap.assert_not_called()


def test_unacknowledged_input_is_not_repeated(app):
    app.pilot.tap.side_effect=app.Hold('lost response')
    with pytest.raises(app.Hold,match='lost response'):
        route(app,PROFILE,PROFILE)
    assert app.pilot.tap.call_count==1


def test_lobby_trained_detail_uses_verified_close_and_never_advances_settlement(app, monkeypatch):
    detail = [token('优俊少女详情',300,50),token('场地适应性',45,405),token('跑法适应性',45,492),
              token('继承',320,535),token('养成信息',535,535),CLOSE]
    monkeypatch.setattr(app.nav,'home_portal',lambda p:(580,1080) if p.info['tokens']==[HOME] else None)
    assert not route(app,detail)  # Disabled Close on a dim transition frame.
    app.frame[1125:1220,210:510] = 250
    assert route(app,detail,detail,[HOME])
    assert app.pilot.tap.call_args_list == [call('setup-close_trained_detail',(360,1172))]
    app.pilot.tap.reset_mock()
    assert not route(app,detail[:-1])
    assert not route(app,detail+[token('自主训练优俊少女',300,205)])
    assert not route(app,detail+[token('选择继承',275,120)])
    app.pilot.tap.assert_not_called()
