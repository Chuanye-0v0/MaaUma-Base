"""Shared 720 by 1280 CN observation helpers. Coordinates belong to one capture."""
from __future__ import annotations
import math
import re
import unicodedata
import cv2
import numpy as np
from ..auto_trainer.global_home_layout import home_layout_anchors, has_blocking_home_overlay


class Hold(RuntimeError):
    """Stop on an incomplete observation without resending an action."""


class Halt(Hold):
    pass


def norm(text):
    return ''.join(unicodedata.normalize('NFKC', text).split()).upper()


def canonical(image):
    if image is None or not image.size:
        raise ValueError('截图为空')
    if image.shape == (1280, 720, 3):
        return image
    h, w = image.shape[:2]
    if w < 720 or abs(w*1280-h*720) > 1280:
        raise ValueError('UAF 需要竖屏 720×1280 或等比例的高清截图')
    return cv2.resize(image, (720, 1280), interpolation=cv2.INTER_AREA)


def boxed_ocr_rows(frame, rows):
    """Keep OCR order and clip the bounding rectangles to this capture."""
    h, w = frame.shape[:2]
    for row in (() if rows is None else rows):
        try:
            polygon, text, score = row[:3]
            score = float(score)
            points = np.asarray(polygon, dtype=float).reshape(-1, 2)
            if (not isinstance(text, str) or not text.strip() or not 0 <= score <= 1
                    or len(points) < 2 or not np.isfinite(points).all()):
                continue
            x0, y0 = points.min(axis=0)
            x1, y1 = points.max(axis=0)
            left, top = max(0, math.floor(x0)), max(0, math.floor(y0))
            right, bottom = min(w, math.ceil(x1)), min(h, math.ceil(y1))
            if left < right and top < bottom:
                yield text, score, (left, top, right, bottom)
        except (TypeError, ValueError, OverflowError):
            continue


class Page:
    """OCR tokens and their actual locations in a single 720x1280 image."""
    def __init__(self, image, result):
        self.im = image
        self.info = result
        self.labels = []
        for t in result.get('tokens',[]):
            if t['confidence'] >= .56:
                left,top,r,b = t['bbox']
                self.labels.append((norm(t['text']), (left+r)//2,(top+b)//2))
        self.text = '|'.join(v for v,_,_ in self.labels)

    def point(self, pattern, y=0, bottom=1280, x=0, right=720, *, last=False):
        items = reversed(self.labels) if last else self.labels
        return next(((a,b) for s,a,b in items
                     if x <= a < right and y <= b < bottom and re.search(pattern,s)),None)

    def has(self, pattern, *bounds):
        return self.point(pattern,*bounds) is not None

    def green(self, x, y, radius=42):
        return vivid(self.im, (max(x-radius,0),max(0,y-16),min(720,x+radius),min(1280,y+16)),
                     31, 78, sat=79, val=124) > .27


def vivid(im, box, low, high, sat=77, val=115):
    x,y,r,b = box
    h,s,v = cv2.split(cv2.cvtColor(im[y:b,x:r],cv2.COLOR_BGR2HSV))
    return float(((h>=low)&(h<=high)&(s>=sat)&(v>=val)).mean())


def bright_green(im, x, y):
    return vivid(im, (x-57,y-17,x+57,y+17), 29,78, sat=78, val=183) > .32


def home_portal(p):
    if not p.has('^主页$',1200,1280,272,430) or not p.has('^(赛事|强化编成|剧情|招募)$',1200,1280):
        return None
    if p.has(r'消耗|领取确认|是否|支付|训练值回复|回复训练值|购买|放弃'):
        return None
    _,nav,selected = home_layout_anchors(p.im)
    if not (nav and selected) or has_blocking_home_overlay(p.im):
        return None
    return p.point('^(养成|育成)$', 993,1150,394,684)
