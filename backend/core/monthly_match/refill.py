"""Read Monthly Match rank-eight entry and existing mini-jelly dialogs from one frame."""
import re

import cv2
import numpy as np

from core.racing_carnival import observer_dialogs
from core.strongest_team.observer import clean


def _count(page, region, pattern):
    values = [int(m[1]) for t in page.rows(region) if (m := re.fullmatch(pattern, t['text']))]
    return values[0] if len(values) == 1 else None


def _rp(page, box, x, y, step=31):
    # Timer and fraction often occupy a single token. Require a separate
    # visual count of the filled slots, including for the zero balance.
    fractions = [t['text'] for t in page.rows(box) if '/' in t['text']]
    if len(fractions) != 1:
        return None
    match = re.fullmatch(r'(?:剩余\d{1,2}:[0-5]\d:[0-5]\d)?([0-5])/5', fractions[0])
    if not match:
        return None
    count = int(match[1])
    for i in range(5):
        mid = x + step*i
        b,g,r = np.median(page.image[y-4:y+4, mid-6:mid+6], axis=(0,1))
        if i < count:
            if not (b > 145 and b-r > 80 and g > 90):
                return None
        elif not (45 < min(b,g,r) and max(b,g,r) < 145 and max(b,g,r)-min(b,g,r) < 32):
            return None
    return count


def _price(page, ocr):
    tags = sorted(page.rows((383,831,656,882)), key=lambda t: t['bbox'][0])
    cost = ''.join(t['text'] for t in tags)
    if match := re.fullmatch(r'竞技值消耗:?([01])', cost):
        return int(match[1])
    # Only the cursor-covered suffix can be recovered. Never override a
    # conflicting digit, currency or price with the trailing digit crop.
    if cost not in ('竞技值', '竞技值消耗') or not callable(ocr):
        return None
    crop = cv2.resize(page.image[839:870,560:591], None, fx=3, fy=3)
    try:
        rows, _ = ocr(crop, use_det=False, use_cls=False)
        if rows and len(rows) == 1 and len(rows[0]) == 2:
            digit, score = rows[0]
            if float(score) >= .90 and clean(digit) in ('0', '1'):
                return int(clean(digit))
    except (cv2.error, OSError, RuntimeError, TypeError, ValueError):
        pass
    return None


def green_plus(image, *, center_y=718):
    # Small round plus on the right of the *second* RP gauge. Require the
    # white cross in the measured green circle, never a relative tap.
    if getattr(image, 'shape', None) != (1280,720,3) or not 38 <= center_y <= 1242:
        return {}
    top = center_y - 38
    h,s,v = cv2.split(cv2.cvtColor(image[top:top+76,570:642], cv2.COLOR_BGR2HSV))
    green = (h >= 25) & (h <= 78) & (s > 90) & (v >= 155)
    white = (s < 80) & (v >= 200)
    shapes = cv2.connectedComponentsWithStats(green.astype('uint8'))[2][1:]
    centers = [(int(x+w//2), int(y+height//2)) for x,y,w,height,area in shapes
               if 25 <= w <= 36 and 25 <= height <= 36 and area > w*height*.50]
    if len(centers) != 1:
        return {}
    x,y = centers[0]
    mark = white[y-8:y+8,x-8:x+8]
    if (mark[6:10,:].mean() < .65 or mark[:,6:10].mean() < .60
            or mark.mean() > .61):
        return {}
    return dict(open_refill=dict(point=[570+x,top+y], effect='navigation',
                                 resource_kind='free', basis='monthly_rp_green_plus'))


def _entry(page, ocr, text):
    before = _rp(page, (202,674,396,735), 241, 724)
    after = _rp(page, (402,674,580,735), 433, 724)
    price = _price(page, ocr)
    actions = page.button('cancel_entry', '取消', (30,775,350,890))
    free = '免费' in text or '不消耗' in text
    free_left = _count(page, (50,582,656,795), r'剩余(\d{1,2})次')
    free_proven = (price == 0 and before == after and page.find('免费', (50,582,656,795))
                   and free_left in range(1,6))
    named = page.find(('参赛!', '参赛'), (370,775,680,850))
    if actions and named and page.find('竞技值', (80,670,215,755)):
        if before == after == 0 and price == 1 and not free:
            actions.update(green_plus(page.image))
        elif (before is not None and after is not None and page.enabled(named)
              and (free_proven or (not free and price == 1 and before-after == 1))):
            actions.update(page.green('enter_race', (350,770,705,900), effect='transaction',
                                      resource_kind='rp' if price else 'free', cost=price))
    return dict(page='items', slots_empty=True, rp=before, rp_after=after,
                price=price, actions=actions)


def _stock(page, box):
    tokens = page.rows(box)
    if len(tokens) != 1:
        return None
    value = tokens[0]['text']
    if re.fullmatch(r'[0-9]{1,7}|[1-9]\d{0,2}(?:,\d{3})+', value):
        return int(value.replace(',', ''))
    return None


def _jelly_count(page, shared):
    before = _stock(page, (300,710,465,810))
    after = _stock(page, (505,710,650,810))
    rp_after = _rp(page, (243,592,485,697), 287, 660, 37)
    quantity = shared.get('quantity')
    offered = shared['actions']
    actions = {'cancel_refill': offered['cancel_refill']} if 'cancel_refill' in offered else {}
    # The modal only displays RP after use. A refill must start at zero
    # and give one RP per mini-jelly, with a matching visible inventory delta.
    valid = ('cancel_refill' in actions and quantity is not None and 1 <= quantity <= 5 and quantity == rp_after
             and before is not None and after is not None and before-after == quantity
             and page.find('持有数', (95,731,277,806))
             and page.has('使用后竞技值回复1点', (160,506,570,606)))
    if valid:
        for name, key, allowed in [('plus_refill','increase_refill',quantity < min(5,before)),
                                   ('minus_refill','decrease_refill',quantity > 1)]:
            if allowed and key in offered:
                x,y = offered[key]['point']
                near = page.rows((x-44,y-38,x+44,y+38))
                if (not any(t.get('enabled') is False for t in near)
                        and page.enabled(dict(bbox=[x-15,y-15,x+15,y+15]))):
                    actions[name] = offered[key]
        confirm = offered.get('confirm_refill')
        label = page.find('确定', (365,850,690,989))
        if (confirm and confirm.get('basis') == 'named_page_primary_green' and label
                and page.enabled(label) and confirm.get('stock_before') == before
                and confirm.get('stock_after') == after):
            actions['confirm_refill'] = confirm
    return dict(page='refill_count', item='mini_jelly', stock_before=before, stock_after=after,
                quantity=quantity if valid else None, rp_after=rp_after, actions=actions)


def _jelly_done(page, shared):
    used = _count(page, (140,587,590,659), r'使用([1-5])个迷你胡萝卜果冻')
    gained = _count(page, (202,640,523,699), r'回复([1-5])竞技值')
    before = _stock(page, (285,735,429,795))
    after = _stock(page, (457,735,655,795))
    rp_before = _rp(page, (217,679,412,735), 252, 725)
    rp_after = _rp(page, (421,679,625,735), 444, 725)
    if (used and used == gained == rp_after and rp_before == 0
            and before is not None and after is not None and before-after == used):
        return dict(page='refill_done', item='mini_jelly', quantity=used, rp_before=rp_before,
                    rp_after=rp_after, stock_before=before, stock_after=after,
                    actions=shared['actions'])
    return dict(page='blocked', actions={})


def observe_refill(page, ocr=None):
    """Only recognize the rank-eight dialog or a named RP refill page."""
    entry = (page.find('确认', (230,365,492,466))
             and page.find('段位达到8时,无法使用道具', (96,486,619,582)))
    heading = page.find('回复竞技值', (166,15,554,468))
    if not entry and not heading:
        return None
    text = ''.join(t['text'] for t in page.tokens)
    if re.search('连接中|加载中', text):
        return dict(page='loading', actions={})
    blocked = dict(page='blocked', actions={})
    if (getattr(page.image, 'shape', None) != (1280,720,3) or (entry and heading)
            or re.search('购买|充值|支付|新购|是否消耗|网络错误|重试|最终战|登录|达到上限', text)):
        return blocked
    if entry:
        return blocked if '宝石' in text else _entry(page, ocr, text)

    selector = heading['bbox'][1] < 110
    if '宝石' in text and (not selector or not page.find('宝石', (72,100,432,242))
                          or text.count('宝石') != 1):
        return blocked
    if '迷你胡萝卜果冻' not in text:
        if selector and '宝石' in text:
            return dict(page='refill_select', item='mini_jelly', stock_before=None,
                        actions=page.button('close_refill','关闭',(150,1100,570,1250)))
        return blocked
    cancel = page.button('cancel_refill', '取消', (20,830,352,1002))
    shared = observer_dialogs.refill(
        page, page.image, text, None, cancel,
        lambda name, reason, actions, **kw: dict(page=name, actions=actions, **kw))
    if not shared:
        return blocked
    if selector and shared['page'] == 'carnival_refill_select':
        offered = shared['actions']
        actions = {'close_refill':offered['close_refill_items']} if 'close_refill_items' in offered else {}
        stock = _stock(page, (241,302,463,350))
        if (stock and stock == shared.get('stock_before') and 'select_jelly' in offered
                and page.find('迷你胡萝卜果冻', (115,248,490,316))
                and page.find('持有数', (105,304,247,350))
                and page.find('使用', (490,275,710,363))):
            actions['select_jelly'] = offered['select_jelly']
        return dict(page='refill_select', item='mini_jelly', stock_before=stock, actions=actions)
    if (shared['page'] == 'carnival_refill_qty' and page.find('回复竞技值', (195,266,522,385))
            and page.find('迷你胡萝卜果冻', (189,438,542,532))):
        return _jelly_count(page, shared)
    if shared['page'] == 'carnival_refill_done' and page.find('回复竞技值', (195,365,522,468)):
        return _jelly_done(page, shared)
    return blocked
