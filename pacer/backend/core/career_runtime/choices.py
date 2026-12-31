"""Read common option controls and stitch scrolled in-game effect panels."""
from __future__ import annotations
import cv2
import numpy as np
from .screen import Hold
from ..auto_trainer.event_options import (
    detect_event_option_layout, event_option_rows_ready, single_story_event_option_point,
)


def option_layout(image, visible_text=None, *, detector=detect_event_option_layout,
                  single=single_story_event_option_point):
    result=detector(image,visible_text=visible_text)
    if result.get('points'):
        return result
    point=single(image)
    if point is None:
        return {**result,'option_count':0,'ordered_points':[]}
    return {'points':{'top':point},'ordered_points':[point],'option_count':1}


def tutorial_navigation(p):
    """Handle system tutorial choices without looking for reward details."""
    if not p.has('听取|聽取|不需要了|无需说明|跳过说明', 345, 1090, 45, 688):
        return None
    if p.has('取消|购买|支付|使用道具|消耗训练值|重赛确认|指定因子'):
        return None
    title = p.has('新手教[程学學]|新手引导|玩法说明|剧本说明|新手指引', 0, 366)
    accept = p.point(r'^(?:听取|聽取)(?:详细)?[说說]明[!。]?$',
                     345, 1090, 45, 688)
    decline = p.point(r'^(?:(?:暂时|暂)?不(?:听取|聽取)(?:详细)?[说說]明|无需说明|跳过说明)[!。]?$',
                      345, 1090, 45, 688)
    if decline and (title or (accept and abs(decline[1] - accept[1]) > 45)):
        return 'tutorial-decline', decline
    if title and p.has('^了解|^关于|^如何', 320, 1000):
        end = p.point(r'^不需要了[!。]?$', 345, 1090, 45, 688)
        if end:
            return 'tutorial-end', end
    return None


def button_points(p):
    if not event_option_rows_ready(p.im):
        return []
    points = option_layout(p.im).get('ordered_points') or []
    if not p.has('选项效果',790,1185) and not (p.has('事件|^养成$|^训练$',0,315)
             and p.has('记录|跳过|缩短版',1170) and all(350<y<910 for x,y in points)):
        return []
    return [(int(x),int(y)) for x,y in points]


def _bar(p):
    pixels=p.im[378:851,694:699]
    lum=pixels.mean(axis=2)
    idx=np.flatnonzero(((lum>65)&(lum<181)&(np.ptp(pixels,axis=2)<50)).sum(axis=1)>=2)
    if len(idx)>55:
        return int(idx[0]),int(idx[-1])
    return None


def _content(p):
    return p.im[380:845,26:688]


def _offset(old,new):
    """Align the two overlapping views, ignoring the fixed header, rail and footer."""
    prev,current=_content(old),_content(new)
    a,b=_bar(old),_bar(new)
    if a is None or b is None:
        raise Hold('选项效果没有滚动，未选择')
    if b[0]<=a[0]:
        if a[1]>=440 and b[1]>=440:
            still = cv2.matchTemplate(prev[4:-4], current[4:-4], cv2.TM_CCOEFF_NORMED)
            if float(cv2.minMaxLoc(still)[1]) >= 0.92:
                return 0
        raise Hold('选项效果没有滚动，未选择')
    expected=round((b[0]-a[0])*len(prev)/(a[1]-a[0]+1))
    lo=max(1,expected-25)
    hi=min(len(prev)-52,expected+25)
    if hi>=lo:
        crop=current[4:len(prev)-hi-4]
        scores=cv2.matchTemplate(prev[4+lo:len(prev)-4],crop,cv2.TM_CCOEFF_NORMED)
        score,(_,shift)=cv2.minMaxLoc(scores)[1::2]
        if score>=.80:
            return lo+shift
    for lo_w, hi_cap, thresh in ((0, 160, 0.90), (160, 320, 0.92)):
        hi_w = min(len(prev) - 52, hi_cap)
        if hi_w < lo_w or (lo_w > 0 and len(prev) <= 360):
            continue
        crop_w = current[4:len(prev) - hi_w - 4]
        if crop_w.shape[0] < 16:
            continue
        hay_w = prev[4 + lo_w:len(prev) - 4]
        if hay_w.shape[0] < crop_w.shape[0]:
            continue
        scores_w = cv2.matchTemplate(hay_w, crop_w, cv2.TM_CCOEFF_NORMED)
        score_w, (_, shift_w) = cv2.minMaxLoc(scores_w)[1::2]
        if score_w >= thresh:
            return lo_w + shift_w
    if hi<lo:
        raise Hold('选项效果分页缺少重叠')
    raise Hold('无法核对选项效果分页，未选择')


def effects(p, more=()):
    if not p.has('^选项$') or not p.has('^关闭$'):
        return []
    view=[_content(p)]
    labels=[]
    offset=0
    boundary=0
    for prior,new in zip([p,*more],more):
        shift=_offset(prior,new)
        if shift <= 0:
            continue
        start=offset+len(_content(p))-shift//2
        labels.extend((s,y-380+offset) for s,x,y in prior.labels
                      if boundary <= y-380+offset < start and 27<=x<687)
        boundary=start
        view.append(_content(new)[-shift:])
        offset+=shift
    last=more[-1] if more else p
    labels.extend((s,y-380+offset) for s,x,y in last.labels
                  if 380<=y<845 and 27<=x<687 and y-380+offset>=boundary)
    combined=np.vstack(view)
    h,s,v=cv2.split(cv2.cvtColor(combined,cv2.COLOR_BGR2HSV))
    green = ((h>=28)&(h<74)&(s>72)&(v>150))[:,50:670]
    right_green = green[:,430:615]
    header_rows = (green.mean(axis=1)>.48) | ((right_green.mean(axis=1)>.62) & (green.mean(axis=1)>.24))
    idx=np.flatnonzero(header_rows)
    bands=[g for g in np.split(idx,np.where(np.diff(idx)>4)[0]+1) if g.size>7]
    titles=[(int(g[0]),int(g[-1])) for g in bands if len(g)<76]
    result=[]
    for i,(top,bottom) in enumerate(titles):
        end = titles[i+1][0] if i+1<len(titles) else len(combined)
        result.append(' '.join(s for s,y in labels if bottom<y<end))
    return result


def skip_button_state(im):
    """Return 'double', 'single', 'off', or None when bottom skip pill is mid-transition."""
    if im is None or im.shape[:2] != (1280, 720):
        return None
    import cv2
    pill = im[1230:1265, 185:330]
    hsv = cv2.cvtColor(pill, cv2.COLOR_BGR2HSV)
    green = ((hsv[:, :, 0] >= 34) & (hsv[:, :, 0] <= 86) & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 145)).mean()
    a1 = (im[1238:1258, 276:287].min(axis=2) > 205).mean()
    a2 = (im[1238:1258, 296:307].min(axis=2) > 205).mean()
    if green >= 0.35 and a1 >= 0.18:
        return 'double' if a2 >= 0.18 else 'single'
    light = ((pill[:, :, 0] > 205) & (pill[:, :, 1] > 205) & (pill[:, :, 2] > 205)).mean()
    gray_arrow = ((im[1238:1258, 276:307].max(axis=2) < 175) & (im[1238:1258, 276:307].min(axis=2) > 60)).mean()
    lhs_ink = (im[1236:1260, 195:262].max(axis=2) < 175).mean()
    rhs_ink = (im[1236:1260, 276:322].max(axis=2) < 175).mean()
    if green < 0.08 and light >= 0.45 and (gray_arrow >= 0.08 or (lhs_ink >= 0.10 and rhs_ink >= 0.08)):
        return 'off'
    return None
