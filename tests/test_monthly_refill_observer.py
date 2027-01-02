"""Synthetic 720x1280 monthly RP and mini-jelly dialogs. No game or saved frames."""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def read():
    with backend_imports(Path(__file__).resolve().parents[1]/'backend'):
        from core.monthly_match.refill import observe_refill
        from core.strongest_team.observer import Page
        yield lambda im, tokens, ocr=None: observe_refill(Page(im, tokens), ocr)


def word(text, x, y, w=50):
    return dict(text=text, bbox=[x,y,x+w,y+20], confidence=.99)


def panel():
    return np.full((1280,720,3), 246, np.uint8)


def gauge(im, x, y, count, step=31):
    for i in range(5):
        col = x + step*i
        im[y-6:y+6,col-10:col+10] = (239,169,60) if i < count else (90,76,80)


def entry(before=4, after=3, cost='竞技值消耗1', *, active=True, plus=True):
    im = panel()
    rows = [word('确认',325,396), word('段位达到8时，无法使用道具',208,523,310),
            word('干劲将变为极佳',278,551,170), word('竞技值',131,703,60),
            word(f'剩余1:49:40{before}/5',229,694,151), word(f'{after}/5',528,693,47),
            word('取消',155,820,78), word('参赛！',469,804,80), word(cost,435,841,144)]
    gauge(im,241,724,before)
    gauge(im,433,724,after)
    im[823:835,170:199] = 71
    if active:
        im[800:873,374:654] = (24,217,146)
    if plus:
        cv2.circle(im, (597,717), 15, (24,215,147), -1)
        im[709:725,595:599] = 255
        im[715:719,589:605] = 255
    return im, rows


def test_zero_rp_only_offers_observed_green_plus_and_cancel(read):
    im, rows = entry(0,0,active=False)
    obs = read(im,rows)
    assert obs['page'] == 'items' and obs['rp'] == obs['rp_after'] == 0 and obs['slots_empty']
    assert set(obs['actions']) == {'cancel_entry','open_refill'}
    assert obs['actions']['open_refill']['point'] == [597,717]
    im[708:727,588:607] = (24,215,147)
    assert set(read(im,rows)['actions']) == {'cancel_entry'}
    assert 'enter_race' not in read(*entry(0,0))['actions']


def test_regular_item_panel_only_locates_the_measured_plus(read):
    from core.monthly_match.refill import green_plus
    im,_ = entry(0,0,active=False)
    im[1027:1103] = im[680:756]
    im[680:756] = 246
    assert not green_plus(im)
    action = green_plus(im,center_y=1065)['open_refill']
    assert action['point'] == [597,1064] and action['resource_kind'] == 'free'
    assert not green_plus(im[:100],center_y=1065)


@pytest.mark.parametrize('before', range(1,6))
def test_rank_eight_requires_exact_one_rp_delta(read,before):
    obs = read(*entry(before,before-1))
    assert obs['price'] == 1 and obs['rp'] == before and obs['rp_after'] == before-1
    assert set(obs['actions']) == {'enter_race','cancel_entry'}
    action = obs['actions']['enter_race']
    assert (action['effect'], action['resource_kind'], action['cost']) == ('transaction','rp',1)


@pytest.mark.parametrize('before,after,cost', [(5,5,'竞技值消耗1'),(4,3,'竞技值消耗0'),
                                              (4,2,'竞技值消耗2'),(2,2,'竞技值消耗0'),(0,0,'竞技值消耗0')])
def test_never_guess_cost_or_free_status(read,before,after,cost):
    assert set(read(*entry(before,after,cost))['actions']) == {'cancel_entry'}


def test_cursor_price_crop_does_not_override_other_price(read):
    ocr = Mock(return_value=([['1', .98]], None))
    assert 'enter_race' not in read(*entry(cost='竞技值消耗11'),ocr)['actions']
    ocr.assert_not_called()
    assert 'enter_race' in read(*entry(cost='竞技值'),ocr)['actions']
    ocr.return_value = ([['1', .6]],None)
    assert 'enter_race' not in read(*entry(cost='竞技值'),ocr)['actions']


@pytest.mark.parametrize('rp',[0,4])
def test_free_needs_separate_remaining_count_and_enabled_button(read,rp):
    im,rows = entry(rp,rp,'竞技值 消耗 0')
    rows.append(word('免费',121,609))
    assert 'enter_race' not in read(im,rows)['actions']
    rows.append(word('剩余1次',200,609,83))
    actions = read(im,rows)['actions']
    assert 'open_refill' not in actions and actions['enter_race']['resource_kind'] == 'free'
    rows[-1]['text'] = '剩余0次'
    assert 'enter_race' not in read(im,rows)['actions']
    rows[-1]['text'] = '剩余1次'
    im[798:875,360:680] = 80
    assert 'enter_race' not in read(im,rows)['actions']


def test_gauges_and_tokens_must_agree(read):
    im,rows = entry()
    gauge(im,241,724,3)
    assert 'enter_race' not in read(im,rows)['actions']
    im,rows = entry()
    rows.append(word('2/5',519,690,39))
    assert 'enter_race' not in read(im,rows)['actions']
    rows[1]['text'] = '选择道具'
    assert read(im,rows) is None


def selector(stock='8'):
    im = panel()
    rows = [word('回复竞技值',279,51,162), word('宝石',140,136), word('使用',580,165),
            word('迷你胡萝卜果冻',152,277,170), word('持有数',172,319,65),
            word(stock,270,319), word('使用',582,308,60), word('关闭',320,1172,78)]
    for y in (166,309):
        im[y:y+12,592:612] = 76
    im[1173:1187,339:354] = 79
    return im,rows


def test_only_existing_jelly_row_may_be_selected(read):
    im,rows = selector()
    obs = read(im,rows)
    assert obs['page'] == 'refill_select' and obs['stock_before'] == 8
    assert obs['actions']['select_jelly']['point'] == [612,318]
    rows.pop(6)  # The gem row is still enabled.
    assert set(read(im,rows)['actions']) == {'close_refill'}
    gems_only = read(im, rows[:3] + rows[-1:])
    assert gems_only['stock_before'] is None
    assert set(gems_only['actions']) == {'close_refill'}


@pytest.mark.parametrize('stock',['0','?','1.5','购买'])
def test_empty_or_unknown_stock_never_selects(read,stock):
    actions = read(*selector(stock))['actions']
    assert 'select_jelly' not in actions
    if stock == '0':
        assert 'close_refill' in actions


def count(q, stock=8):
    im = panel()
    rows = [word('回复竞技值',280,315,162), word('迷你胡萝卜果冻',275,487,171),
            word('使用后竞技值回复1点。',259,553,198), word('最小',67,635), word('最大',606,635),
            word(f'{q}/5',413,628,42), word('持有数',153,758,65), word(str(stock),357,758),
            word(str(stock-q),548,757), word('取消',161,908,80), word('确定',479,906,80)]
    gauge(im,287,660,q,37)
    im[918:930,188:211] = 75
    im[887:960,379:660] = (24,217,146)
    for x,label in [(196,'-'),(525,'+')]:
        rows.append(word(label,x-14,637,28))
        im[644:651,x-14:x+14] = 73
        if label == '+':
            im[633:661,x-3:x+3] = 73
    return im,rows


@pytest.mark.parametrize('quantity',range(1,6))
def test_each_partial_refill_uses_the_observed_stock_delta(read,quantity):
    obs = read(*count(quantity))
    assert obs['page'] == 'refill_count' and obs['quantity'] == obs['rp_after'] == quantity
    actions = obs['actions']
    assert ('minus_refill' in actions) == (quantity > 1)
    assert ('plus_refill' in actions) == (quantity < 5)
    confirm = actions['confirm_refill']
    assert confirm['quantity'] == quantity and confirm['stock_before'] == 8 and confirm['stock_after'] == 8-quantity
    assert (confirm['effect'],confirm['resource_kind']) == ('resource','mini_jelly')


def test_partial_inventory_limits_and_recheck(read):
    obs = read(*count(2,stock=2))
    assert set(obs['actions']) == {'minus_refill','cancel_refill','confirm_refill'}
    for stock in (0,1):
        assert set(read(*count(2,stock))['actions']) == {'cancel_refill'}
    im,rows = count(2)
    rows[8]['text'] = '7'
    assert set(read(im,rows)['actions']) == {'cancel_refill'}


def test_disabled_controls_or_disagreeing_gauge_do_not_authorize_use(read):
    im,rows = count(3)
    for t in rows:
        if t['text'] in ('+', '-', '确定'):
            t['enabled'] = False
    assert set(read(im,rows)['actions']) == {'cancel_refill'}
    im,rows = count(3)
    gauge(im,287,660,4,37)
    assert set(read(im,rows)['actions']) == {'cancel_refill'}


@pytest.mark.parametrize('label', ['宝石', '是否消耗', '购买确认', '连接中', '登录冲突', '充值'])
def test_never_offer_actions_on_overlay_or_payment_dialog(read,label):
    im,rows = count(1)
    rows.append(word(label,485,60))
    assert not read(im,rows)['actions']


def test_done_requires_matching_item_quantity_stock_and_rp(read):
    im = panel()
    rows = [word('回复竞技值',280,397,161), word('使用3个迷你胡萝卜果冻',231,623,258),
            word('回复3竞技值',290,653,137), word('0/5',346,692,48), word('3/5',538,688,49),
            word('竞技值',148,704,63), word('持有数',149,746,59), word('8',343,745),
            word('5',535,743), word('关闭',320,821,80)]
    gauge(im,252,725,0)
    gauge(im,444,725,3)
    im[827:838,350:365] = 75
    obs = read(im,rows)
    assert obs['page'] == 'refill_done' and obs['quantity'] == obs['rp_after'] == 3
    assert set(obs['actions']) == {'close_refill_done'}
    rows[8]['text'] = '6'
    assert not read(im,rows)['actions']
