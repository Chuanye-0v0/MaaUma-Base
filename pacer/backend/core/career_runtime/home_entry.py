"""Reuse daily-task return routes with the current career controller and fresh frames."""
from __future__ import annotations

import cv2

from .screen import Hold, Page, home_portal, sibling_home_tab_portal
from .timing import measure


# Share only reversible lobby controls. Other settlement actions belong to harvest.
_LOBBY_MODALS = ('profile_help','profile_support_help','daily_legend_help','trained_detail')


def _location(image, tokens, endpoint, ocr):
    """Project only the observed route control. No profile data or other actions."""
    def location(name, action=None, point=None):
        controls = {action: {'point': tuple(point)}} if action and point else {}
        return dict(page=name, endpoint=endpoint, actions=controls)

    if image is None or image.shape[:2] != (1280,720):
        return location('unknown')
    page = Page(image, {'tokens':tokens})
    if page.has('连接中|正在加载|加载中'):
        return location('loading')
    # The menu's footer can remain visible underneath a purchase or a setup
    # screen. Neither the hidden tab nor a settlement action belongs to us.
    if (page.has('选择养成模式|选择剧本|选择育成剧本|选择养成优俊少女|选择育成优俊少女|'
                 '选择继承|契合度|支援卡编成|协助卡编成|选择好友协助卡|最终确认|'
                 '继续养成|养成中断|养成结束|育成结束|选择因子|技能获取|选项效果')
            or page.has('^训练$|^休息$|^外出$|^商量$|^跳过$|^缩短版$',920)
            or page.has('^确认$|是否|确认购买|购买确认|兑换确认|支付|充值|使用道具确认|回复训练值|'
                        '回复竞技值|删除确认|放弃确认|登录|验证码|密码|其他设备|网络连接错误')):
        return location('handoff')
    if home_portal(page):
        return location('home')

    from core.current_profile import observer
    from core.location_navigation import DAILY_HOME_ROUTES, HOME_ROUTES, MODAL_ROUTES
    from core.event_menu import races_menu_visible
    if not (page.has('主页|关闭|取消|继续|返回|上一页',730) or races_menu_visible(tokens)):
        return location('unknown')
    if ocr is not None:
        with measure('ocr.home_tab'):
            tokens = observer.with_home_label(image, tokens, ocr)
    raw = cv2.imencode('.png', image, [cv2.IMWRITE_PNG_COMPRESSION,1])[1].tobytes()
    observed = observer.observe(raw, tokens)
    name = observed['page']
    if name in ('home','loading'):
        return location(name)
    if observed.get('task_owner') or name.startswith('training_'):
        return location('handoff')
    action = HOME_ROUTES.get(name)
    if name == 'trained_detail' and (not page.has('^优俊少女详情$',20,110,220,500)
                                     or page.has('自主训练优俊少女',160,260,250,620)):
        return location('handoff')
    if name in _LOBBY_MODALS:
        action = MODAL_ROUTES[name]
    if name == 'unknown':
        from core.daily_tasks.observer import observe as observe_daily
        observed = observe_daily(raw, tokens)
        name = observed['page']
        action = DAILY_HOME_ROUTES.get(name)
        if action:
            name = 'daily:' + name
        elif name == 'unknown':
            # Retain Pacer's proven top-level tabs not covered by inventory.
            point = sibling_home_tab_portal(page)
            if point:
                return location('sibling_tab','back_home',point)
    if not action:
        return location('unknown' if name=='unknown' else 'handoff')
    if action in ('return_home','back_home') and page.has('^取消$|^确定$|^关闭$',650):
        return location('handoff')
    return location(name,action,observed.get('actions',{}).get(action,{}).get('point'))


def return_to_home(image, tokens, *, capture, tap, wait, checkpoint, endpoint, report=None, ocr=None):
    """Use the daily navigator. A true result tells the caller to reacquire its page."""
    from core.location_navigation import (DAILY_HOME_ROUTES, HOME_ROUTES, MODAL_ROUTES,
                                          NavigationFailure, navigate_location)
    routes = {k:v for k,v in HOME_ROUTES.items() if not k.startswith('training_')}
    routes.update({'daily:'+k:v for k,v in DAILY_HOME_ROUTES.items()})
    routes.update({k:MODAL_ROUTES[k] for k in _LOBBY_MODALS})
    routes['sibling_tab']='back_home'
    first = _location(image,tokens,endpoint,ocr)
    if routes.get(first['page']) not in first['actions']:
        return False

    class Entry:
        current = first

        def is_set(self):
            checkpoint()
            return False

        def wait(self, seconds):
            wait(seconds)
            return False

        def capture(self):
            checkpoint()
            frame, rows = capture()
            self.current = _location(frame,rows,endpoint,ocr)
            return self.current

        def step(self, action, stop):
            previous = self.current['page']
            fresh = self.capture()
            control = fresh['actions'].get(action)
            if fresh['page'] != previous or not control:
                return dict(ok=False, reason='action_page_mismatch', tap_count=0,
                            execution_status='not_executed', observation=fresh)
            checkpoint()
            tap(action,control['point'])
            if report:
                report(previous,action)
            wait(.4)
            return dict(ok=True, tap_count=1, source_page=previous, observation=self.capture())

    navigator = Entry()
    try:
        navigate_location(navigator,navigator,routes,
                          lambda seen: seen['page'] in ('home','handoff'),
                          observed=first,readiness_pages=set(routes))
    except NavigationFailure as exc:
        raise Hold('开局返回主页时页面未推进，请检查当前画面') from exc
    return True
