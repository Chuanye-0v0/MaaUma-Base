"""Read the current regular race only. Never infer a price from a previous screen."""
import re

import cv2
import numpy as np

from core.event_menu import menu_entries, races_menu_visible
from core.page_identity import PageIdentity
from core.racing_carnival.observer import _shared_navigation
from core.strongest_team.observer import Page, clean
from .options import TRACKS
from .selection import observe_selection
from .refill import green_plus, observe_refill


def _single(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def _track(text):
    if '泥地' in text:
        return 'dirt'  # the surface takes precedence over the course's distance class
    return _single(k for k, label in TRACKS.items() if label in text)


def _green(page, name, box):
    return page.green(name, box, min_height=39)


def _footer(page, ocr, action, label, x):
    tab = page.tab(action, label, (x-65,1190,x+65,1280))
    if tab or not callable(ocr):
        return tab
    # The seasonal badge can merge with the footer in full-screen OCR.
    crop = cv2.resize(page.image[1232:1274,x-36:x+36],None,fx=3,fy=3)
    lines,_ = ocr(crop,use_det=False,use_cls=False)
    if lines and len(lines)==1 and clean(lines[0][0])==label and float(lines[0][1])>=.90:
        return {action:dict(point=[x,1252],label=label,effect='navigation',resource_kind='free')}
    return {}


def _hub(page, ocr=None):
    if not (page.has('月度对抗赛', (0, 0, 210, 66)) and page.has('最高段位', (235, 393, 500, 515))
            and page.has('段位积分', (399, 460, 654, 596))):
        return None
    title = ''.join(t['text'] for t in page.rows((440, 475, 587, 516)))
    best = 'sprint' if title == '无' else _track(title)
    rp = _single(int(m[1]) for t in page.rows((464, 0, 720, 54))
                 if (m := re.search(r'([0-5])/5$', t['text'])))
    counters = page.rows((396, 41, 650, 99))
    free = _single(int(m[1]) for t in counters
                   if (m := re.search(r'(?<!\d)([0-5])/([35])$', t['text']))
                   and int(m[1]) <= int(m[2]))
    # The pink free banner disappears when exhausted. A visible unreadable
    # banner must not be treated as evidence that paid entry is appropriate.
    b,g,r = cv2.split(page.image[56:82, 456:610])
    banner = ((r > 190) & (g < 133) & (b < 170)).mean() > .17
    if free is None and not banner and not any('/' in t['text'] or '不消耗' in t['text'] for t in counters):
        free = 0
    actions = _footer(page,ocr,'return_home','主页',360)
    courses = {}
    for t in page.rows((28, 590, 268, 1045)):
        code = next((k for k,v in TRACKS.items() if t['text'] == v), None)
        if not code:
            continue
        x,y,r,b = t['bbox']
        cy = (y+b)//2
        # Keep the button, class and course on the same row. In particular,
        # a dirt mile must not be selected as the turf mile.
        desc = [a['text'] for a in page.rows((274, cy-92, 711, cy-14))
                if '米' in a['text'] and _track(a['text']) == code]
        if (len(desc) == 1 and page.has('常规赛事', (30, cy-70, 257, cy+5))
                and not page.has('最终战', (26,cy-73,700,cy+30))):
            actions['track_'+code] = dict(point=[(x+r)//2,cy])
            courses[code] = desc[0]
    if courses:
        actions.update(scroll_down=dict(swipe=[425,962,425,682,470]),
                       scroll_up=dict(swipe=[425,684,425,964,470]))
    return dict(page='hub',actions=actions,courses=courses,best=best,rp=rp,free=free)


def _pips(image, x):
    # The item panel has two independent five-slot gauges (before and after).
    flags = []
    for i in range(5):
        mid=x+31*i
        b,g,r=np.median(image[1062:1072,mid-6:mid+6],axis=(0,1))
        if b>145 and b-r>80 and g>90:
            flags.append(1)
        elif max(b,g,r)<145:
            flags.append(0)
        else:
            return None
    return sum(flags) if flags==sorted(flags,reverse=True) else None


def _items(page, ocr):
    if not page.find('选择道具',(200,10,520,105)) or not page.has('选择道具',(190,115,542,231)):
        return None
    im=page.image
    # This layout places the empty item boxes higher than Racing Carnival.
    # Never press admission while an item is selected.
    def empty(x):
        patch=im[522:598,x-36:x+36]
        return bool(patch.min(axis=2).mean()>202 and patch.std()<21)
    slots_empty=empty(301) and empty(419)
    before,after=_pips(im,239),_pips(im,431)
    text=''.join(t['text'] for t in page.rows((370,1145,680,1238)))
    cost=re.search(r'(?:消耗|竞技值.?耗)[:：]?([01])$',text)
    if not cost and ocr is not None:
        # The cursor often hides one character of 消耗. Read the last digit
        # independently; it must still agree with the two RP gauges below.
        rows,_=ocr(cv2.resize(im[1185:1209,558:585],None,fx=3,fy=3),use_det=False,use_cls=False)
        if rows and len(rows[0])==2 and float(rows[0][1])>=.80:
            cost=re.fullmatch(r'([01])',clean(rows[0][0]))
    price=int(cost[1]) if cost else None
    free_label=(page.has('免费',(75,1060,214,1120)) or page.has('不消耗',(60,965,460,1041)))
    free=free_label and any(re.fullmatch(r'剩余[1-5]次',t['text'])
                            for t in page.rows((200,1060,365,1124)))
    action={}
    verified=(price is not None and before is not None and after is not None and before-after==price
              and ((price==0 and free) or (price==1 and not free_label)))
    if slots_empty and page.find('取消',(16,1126,350,1250)):
        if verified:
            action=_green(page,'enter_race',(350,1111,685,1250))
            if action:
                action['enter_race'].update(effect='transaction',resource_kind='rp' if price else 'free',cost=price)
        elif (price==1 and before==after==0 and not free_label
              and page.find('竞技值',(75,1000,222,1088))
              and page.find(('参赛','参赛!'),(380,1120,680,1190))):
            action=green_plus(im,center_y=1065)
            action.update(page.button('cancel_entry','取消',(16,1126,350,1250)))
    return dict(page='items',actions=action,price=price,rp=before,rp_after=after,slots_empty=slots_empty)


def observe(image,tokens,*,raw=None,ocr=None,pending=False):
    """No inputs here. Every business action must be offered by a fresh frame."""
    page=Page(image,tokens)
    text=''.join(t['text'] for t in page.tokens)
    if re.search(r'其他设备.*登录|其他地方登录|账号.*别处登录|登录冲突',text):
        return dict(page='connection_conflict',actions={})
    if re.search(r'确认购买|购买确认|是否消耗|充值|支付|连接错误|重新登录|验证码|最终战参赛确认',text):
        return dict(page='blocked',actions={})
    if page.has('连接中',(476,0,720,140)) or '加载中' in text:
        return dict(page='loading',actions={})
    if refill:=observe_refill(page,ocr):
        return refill
    if '回复竞技值' in text:
        return dict(page='blocked',actions={})
    if hub:=_hub(page,ocr):
        return hub
    if pending:
        from .result import observe_result
        if result:=observe_result(image,tokens):
            return result
    if item:=_items(page,ocr):
        return item
    if page.find('赛事详情',(204,0,517,116)) and page.has('常规赛事',(140,160,605,366)):
        course=''.join(t['text'] for t in page.rows((0,349,690,450)) if '米' in t['text'])
        actions={}
        if (course and page.has('参赛人数',(0,388,448,521))
                and page.find('取消',(10,1100,350,1260)) and not re.search('最终战|周末挑战',text)):
            actions=_green(page,'open_selection',(352,1100,690,1255))
        if actions:
            actions.update(page.button('back_monthly','取消',(10,1100,350,1260)))
        return dict(page='details',actions=actions,track=_track(course))
    if choice:=observe_selection(image,tokens,ocr=ocr):
        choice['actions'].update(page.button('back_monthly','返回',(1,1000,171,1144)))
        return choice
    if page.has('比赛',(179,72,547,181)) and page.find('返回',(1,1000,171,1144)):
        label=''.join(t['text'] for t in page.rows((179,72,547,181)))
        if code:=_track(label):
            hsv=cv2.cvtColor(image[1050:1105,230:485],cv2.COLOR_BGR2HSV)
            green=((hsv[:,:,0]>=25)&(hsv[:,:,0]<49)&(hsv[:,:,1]>118)&(hsv[:,:,2]>172)).mean()
            actions=page.button('back_monthly','返回',(1,1000,171,1144))
            if green>.49:
                actions['next_matchup']=dict(point=[358,1078])
            return dict(page='matchup',track=code,actions=actions)
    regular=''.join(t['text'] for t in page.rows((104,27,692,132)))
    if ('常规赛事' in regular and '第' in regular and '周' in regular and '人气' in text
            and page.find('返回',(2,1090,170,1245))):
        actions=_green(page,'continue_lineup',(175,1090,554,1248))
        actions.update(page.button('back_monthly','返回',(2,1090,170,1245)))
        return dict(page='lineup',track=_track(regular),actions=actions)
    if page.has('赛事活动'):
        entries=menu_entries(image,page.tokens)
        if entries is not None:
            actions=entries['actions']
            for key in ('event_scroll_up','event_scroll_down'):
                if nav:=entries['navigation_actions'].get(key):
                    actions[key]=dict(swipe=[*nav['start'],*nav['end'],nav['duration_ms']])
            return entries
        # The four-tile races screen has its green heading below the RP bar.
        if races_menu_visible(tokens):
            actions=page.button('open_events','赛事活动',(366,832,693,993))
            if actions:
                return dict(page='races',actions=actions)
    # Reuse shared home and race-menu anchors, never tap seasonal banner artwork.
    identity=PageIdentity(image)
    if identity.home(tokens):
        actions=_footer(page,ocr,'open_races','赛事',525)
        if not actions and (tab:=identity.find('赛事',(430,1200,580,1280))):
            x,y,r,b=tab['bbox']
            actions['open_races']=dict(point=[(x+r)//2,(y+b)//2])
        return dict(page='home',actions=actions)
    def finish(name,reason,actions=None,**kw):
        return dict(page=name,actions=actions or {})
    return (_shared_navigation(page,image,{},raw,finish) or dict(page='unknown',actions={}))
