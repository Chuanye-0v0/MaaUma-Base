"""Shared, read-only identity for the game's paged instruction overlays.

Only the footer pager and its Continue/Close control are actionable; pictures
and feature descriptions never become task actions or event identity.
"""
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np


@lru_cache(maxsize=2)
def button_template(name):
    return cv2.imread(str(Path(__file__).parent/'story_event'/'assets'/('help-'+name+'.png')))


def pager_identity(image):
    if image is None or image.shape[:2] != (1280,720):
        return None
    # A tiny, fixed native-resolution region; no full-image OCR is needed.
    pager = cv2.cvtColor(image[1148:1166,240:480], cv2.COLOR_BGR2HSV)
    h,s,v = cv2.split(pager)
    selected = (h >= 30) & (h <= 55) & (s > 150) & (v > 180)
    unselected = (h >= 5) & (h <= 25) & (s > 150) & (v > 80) & (v < 160)
    _,labels,stats,centers = cv2.connectedComponentsWithStats((selected | unselected).astype(np.uint8))
    dots = sorted((center[0],center[1],bool(selected[labels == i].any()))
                  for i,(stat,center) in enumerate(zip(stats,centers))
                  if i and 6 <= stat[2] <= 12 and 6 <= stat[3] <= 12 and 20 <= stat[4] <= 110)
    # Existing two-page profile help keeps its own navigation contract.
    if not ((len(dots) == 1 or 3 <= len(dots) <= 12) and sum(dot[2] for dot in dots) == 1
            and abs((dots[0][0]+dots[-1][0])/2-120) < 3
            and all(abs(dot[1]-8) < 3 for dot in dots)
            and all(14 <= b[0]-a[0] <= 18 for a,b in zip(dots,dots[1:]))):
        return None
    if len(dots) == 1:
        # A single green speck alone must not shadow ordinary business pages.
        # Native single-page guides have a white secondary button at right.
        panel = image[1174:1240, 540:700]
        if (panel.min(axis=2) > 208).mean() < .70 or (panel[18:46, 46:115, 0] < 96).mean() < .08:
            return None
    index = next(i+1 for i,dot in enumerate(dots) if dot[2])
    return dict(page_index=index,page_count=len(dots))


def _help_label(tokens):
    words = sorted((t['bbox'][0], re.sub(r'\s+', '', t['text'])) for t in tokens
                   if t.get('confidence', 0) >= .8 and 530 <= t['bbox'][0] < t['bbox'][2] <= 710
                   and 1166 <= t['bbox'][1] < t['bbox'][3] <= 1254)
    return ''.join(word for _, word in words) == '帮助'


def detect(image, tokens=(), *, footer_top=1166, ocr=None):
    pager = pager_identity(image)
    if pager is None:
        return None
    if pager['page_count'] == 1 and not _help_label(tokens):
        # Some business observers do not retain their OCR. Re-read just the
        # footer, never the illustration or the underlying task's controls.
        if ocr is None:
            return None
        rows, _ = ocr(image[1166:1260], use_cls=False)
        local = [dict(text=text, confidence=float(conf), bbox=[
            min(p[0] for p in box), min(p[1] for p in box)+1166,
            max(p[0] for p in box), max(p[1] for p in box)+1166])
                 for box, text, conf in rows or ()]
        if not _help_label(local):
            return None
        tokens = [*tokens, *local]
    # Reject foreground prompts, not labels drawn inside tutorial illustrations.
    # Text above the pager is the feature explanation, not a spending prompt.
    # In the real LOH guide it explicitly explains "选择是否参赛". Only
    # contradictory text in the actual footer control band blocks Continue.
    footer = ''.join(re.sub(r'\s+','',t['text']) for t in tokens
                     if t.get('confidence',0) >= .8 and t['bbox'][1] >= footer_top)
    if re.search(r'是否|确定要|确认|购买|消耗|支付|充值|付费|密码|验证码|协议|连接|重试',footer):
        return None
    matches = []
    for name,label in [('continue','继续'),('close','关闭')]:
        template = button_template(name)
        if template is None:
            continue
        _,score,_,point = cv2.minMaxLoc(cv2.matchTemplate(image[1160:1250,200:520],template,cv2.TM_CCOEFF_NORMED))
        if score >= .93:
            height,width = template.shape[:2]
            matches.append((label,[200+point[0]+width//2,1160+point[1]+height//2]))
    if len(matches) != 1:
        return None
    label,point = matches[0]
    if pager['page_count'] == 1 and label != '关闭':
        return None
    return dict(kind='tutorial_pager',action_id='dismiss_passive_tutorial',button=label,
                point=point,**pager,
                content_key=f"tutorial:{pager['page_count']}:{pager['page_index']}:{label}")
