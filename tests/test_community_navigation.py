"""Offline current-session navigation. Never connect to an emulator."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['backend','pacer/backend/bridges/skills/backend'])
def api(monkeypatch, request):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:65535')
    with backend_imports(ROOT / request.param):
        from core.current_profile import observer, public_navigation, session_landing, live
        from core import location_navigation
        yield SimpleNamespace(observer=observer, nav=public_navigation, landing=session_landing,
                              live=live, routes=location_navigation)


def token(text, bbox=(260,400,460,445)):
    return dict(text=text, confidence=1.0, bbox=list(bbox))


def frame():
    image = np.full((1280,720,3), 50, np.uint8)
    return image, cv2.imencode('.png',image)[1].tobytes()


@pytest.mark.parametrize('label', ['登录记录','请输入密码','切换其他账号','用户协议与隐私政策','验证码'])
def test_manual_screen_offers_no_actions(api,label):
    _,raw = frame()
    seen=api.observer.observe(raw,[token(label),token('关闭',(250,1150,400,1200))])
    assert seen['page']=='auth_blocked' and seen['reason']=='login_required'
    assert seen['actions']=={} and 'tokens' not in seen
    stop = SimpleNamespace(is_set=lambda: False)
    device = Mock()
    with pytest.raises(RuntimeError,match='login_required'):
        api.nav.to_home(device,stop,observed=seen)
    device.step.assert_not_called()


def test_current_profile_only(api):
    _,raw = frame()
    menu=api.observer.observe(raw,[token('菜单',(300,35,393,80)),token('个人资料/',(450,145,538,177)),
                                 token('训练员名片',(448,195,545,218)),token('标题页面',(450,980,540,1020)),
                                 token('关闭',(250,1150,400,1200))])
    assert menu['page']=='menu' and set(menu['actions'])=={'open_profile','close_menu'}
    detail=api.observer.observe(raw,[token('个人资料',(10,14,111,54)),token('训练员账号',(285,322,437,355)),
                                      token('000000000001',(300,387,459,415)),token('主页',(315,1210,410,1240))])
    assert detail['page']=='profile' and detail['trainer_id']=='000000000001'
    assert set(detail['actions'])=={'back_home'}
    stop=SimpleNamespace(is_set=lambda: False)
    assert api.nav.to_profile(Mock(),stop,observed=detail)==detail
    assert not any('title' in key for key in api.live.READ_ONLY_ACTIONS if key!='confirm_title_notice')
    with pytest.raises(ValueError,match='navigation_destination_invalid'):
        api.routes.inventory_routes('recent')


def test_notice_and_daily_sign_in_reward(api):
    image,_=frame()
    assert not api.landing.requires_user([token('登录奖励'),token('宝石已领取')])
    seen=api.landing.observe(image,[token('公告',(262,31,380,74)),token('关闭',(250,1150,400,1200))])
    assert seen['page']=='notice' and set(seen['actions'])=={'close_notice'}
    assert (Path(api.observer.__file__).parent/'assets/title_logo.png').is_file()


def test_conflict_stops_before_navigation(api, monkeypatch):
    _,raw=frame()
    monkeypatch.setattr(api.landing,'conflict_button',lambda *_: {'point':[360,801]})
    denied=api.observer.observe(raw,[token('已在其他设备登录')])
    assert denied['page']=='connection_conflict' and not denied['actions']


def test_scan_uses_current_profile():
    with backend_imports(ROOT/'backend'):
        from core.uma_library import scanner
        from core.current_profile import observer
        assert scanner.observe_inventory is observer.observe
        assert scanner._stars is observer._stars
