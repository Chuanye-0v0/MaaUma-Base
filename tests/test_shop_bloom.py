"""Synthetic checks for the post-exchange shard notice. No account or device."""
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def api(monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1] / 'backend'):
        from core import page_identity
        from core.daily_tasks import live, observer, runner
        monkeypatch.setattr(page_identity, '_manifest', lambda: ())
        monkeypatch.setattr(live, '_public_endpoint', lambda: 'offline')
        yield SimpleNamespace(live=live, observe=observer.observe, runner=runner.DailyTasksRunner)


def token(text, box):
    return dict(text=text, bbox=box, confidence=.99)


def test_shop_bloom_only_close(api):
    raw = cv2.imencode('.png', np.full((1280, 720, 3), 235, np.uint8))[1].tobytes()
    title = token('可进行才能开花', [249, 313, 472, 346])
    detail = token('可使用兑换的碎片进行才能开花', [193, 830, 529, 859])
    close = token('关 闭', [320, 900, 400, 938])
    popup = [title, detail, close]
    state = api.observe(raw, popup)
    assert state['page'] == 'shop_bloom'
    assert state['actions'] == {'close_shop_bloom': {'point': [360, 919]}}
    for partial in ([title, close], [detail, close], popup + [token('关闭', [316, 831, 400, 871])],
                    popup + [token('兑换确认', [220, 36, 412, 68])], [title, detail, token('关闭', [101, 890, 178, 951])]):
        assert api.observe(raw, partial)['actions'] == {}
    state['endpoint'] = 'offline'
    ctx = dict(sale_authorized=True, shop_submitted=True, shop_purchase=dict(cost=50, before=250))
    check = api.live.authorize
    assert check('close_shop_bloom', state, state, ctx)['point'] == [360, 919]
    bleed=api.observe(raw,popup+[token('确定',[300,1030,405,1090]),token('取消',[120,1020,188,1080])])
    assert bleed['actions']==state['actions']
    for label in ('支付','购买确认','兑换确认'):
        assert not api.observe(raw,popup+[token(label,[220,36,412,68])])['actions']
    for stale in ({},dict(ctx,shop_verified=True),dict(ctx,shop_submitted=False),dict(ctx,sale_authorized=False)):
        assert check('close_shop_bloom',state,dict(state,actions={}),stale)['point']==[360,919]
    for candidate in [dict(point=[170,905]),dict(point=[360,919],swipe=[1,2,3,4])]:
        with pytest.raises(RuntimeError):
            check('close_shop_bloom',dict(state,actions={'close_shop_bloom':candidate}),state,{})
    with pytest.raises(RuntimeError):
        check('exchange_shop', state, state, ctx)


def test_residual_bloom_only_closes_and_returns_home(api):
    calls=[]
    def step(action,stop,before):
        calls.append(action)
        return dict(source_page=before['page'],observation=dict(page='home'))
    run=api.runner(SimpleNamespace(context={},step=step),lambda _:None,Event())
    run.current=dict(page='shop_bloom')
    run._home()
    assert calls==['close_shop_bloom']


@pytest.mark.parametrize('notices', [
    ['shop_success'], ['shop_success', 'shop_bloom'], ['shop_bloom'], ['shop_bloom', 'shop_success'],
])
def test_exchange_once_and_verify(api, notices):
    actions = []
    ctx = dict(cleanup=True, sale_authorized=True)
    pages = iter(['limited_shop', 'shop_confirm', *notices, 'limited_shop', 'home'])

    def step(action, stop, before):
        actions.append(action)
        if action == 'exchange_shop':
            assert not ctx.get('shop_submitted')
            ctx.update(shop_submitted=True, shop_purchase=dict(cost=50, before=250))
        page = next(pages)
        obs = dict(page=page, actions={'confirm_shop': {}} if action == 'select_all_shop' else {})
        if page == 'limited_shop' and ctx.get('shop_submitted'):
            obs.update(coins=200, shop_exchanged_rows=1)
        return dict(observation=obs, source_page=before['page'])

    run = api.runner(SimpleNamespace(context=ctx, step=step, save_context=lambda: None), lambda _: None, Event())
    run.current = dict(page='limited_shop')
    run._sale()
    assert actions == ['select_all_shop', 'confirm_shop', 'exchange_shop', *['close_'+x for x in notices], 'return_home']
    assert ctx['shop_verified'] and run.current['page'] == 'home'


@pytest.mark.parametrize('balance,rows,valid', [(200, 1, True), (250, 1, False), (200, 0, False)])
def test_pending_bloom_never_repurchases(api, balance, rows, valid):
    ctx = dict(shop_submitted=True, sale_authorized=True, shop_purchase=dict(cost=50, before=250))
    final = dict(page='limited_shop', coins=balance, shop_exchanged_rows=rows)
    actions = []

    def step(action, stop, before):
        actions.append(action)
        return dict(observation=final, source_page=before['page'])

    device = SimpleNamespace(context=ctx, step=step, save_context=lambda: None, capture=lambda: final)
    run = api.runner(device, lambda _: None, SimpleNamespace(is_set=lambda: False, wait=lambda _: False))
    run.current = dict(page='shop_bloom')
    if valid:
        run._verify_shop_result()
    else:
        with pytest.raises(RuntimeError, match='daily_shop_result_unverified'):
            run._verify_shop_result()
    assert bool(ctx.get('shop_verified')) is valid
    assert actions == ['close_shop_bloom']
