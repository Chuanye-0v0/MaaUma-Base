"""Shared 720 by 1280 CN observation helpers. Coordinates belong to one capture."""
from __future__ import annotations
import math
import re
import unicodedata
import cv2
import numpy as np
from ..auto_trainer.global_home_layout import global_home_portal_point, home_layout_anchors, has_blocking_home_overlay


class Hold(RuntimeError):
    """Stop on an incomplete observation without resending an action."""


class Halt(Hold):
    pass


class ConnectionUnavailable(Hold):
    """The selected endpoint is unavailable during a connection probe."""


class WaitRefresh(Exception):
    def __init__(self, message, *, rotation_state=None):
        super().__init__(message)
        self.rotation_state = rotation_state


def norm(text):
    return ''.join(unicodedata.normalize('NFKC', text).split()).upper()


def one_glyph_noise(a, b):
    """Only a reason to re-read. Never use similarity to resolve identity."""
    if len(a) != len(b) or len(a) < 4 or a == b:
        return False
    differences = [(x,y) for x,y in zip(a,b) if x != y]
    if len(differences) != 1:
        return False
    # A number, polarity, distance, direction or season can change the meaning.
    return all('\u3400' <= c <= '\u9fff' and c not in '春夏秋冬左右顺逆长短中内外东西南北不无有是否'
               for c in differences[0])


def read_pair(eyes, image, boxes, minimum=.90):
    """Read two crops from the existing frame and return only exact consensus."""
    read = getattr(eyes, 'read', None)
    if not callable(read) or image is None or len(boxes) != 2 or boxes[0] == boxes[1]:
        return None
    h,w = image.shape[:2]
    if not all(0 <= x < r <= w and 0 <= y < b <= h for x,y,r,b in boxes):
        return None
    try:
        texts = read(image, boxes, minimum)
    except (cv2.error, OSError, ValueError):
        return None
    if not isinstance(texts, (tuple,list)) or len(texts) != 2 or not all(isinstance(t,str) for t in texts):
        return None
    first, second = map(norm, texts)
    return first if first and first == second else None


def reread_label(eyes, page, observed, region, key):
    """Re-read one unambiguous label, never a button or a guessed coordinate."""
    if page.im is None or not observed or not callable(getattr(eyes, 'read', None)):
        return None
    left,top,right,bottom = region
    matches = []
    for token in page.info.get('tokens', ()):
        if token.get('confidence',0) < .56 or key(token['text']) != observed:
            continue
        x,y,r,b = token['bbox']
        if left <= (x+r)//2 < right and top <= (y+b)//2 < bottom:
            matches.append((x,y,r,b))
    if len(matches) != 1:
        return None
    x,y,r,b = matches[0]
    return read_pair(eyes, page.im, [(x-2,y-2,r+2,b+2),(x-5,y-4,r+5,b+4)])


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
    if p.has(r'消耗|领取确认|支付|训练值回复|回复训练值|购买|放弃'):
        return None
    point = p.point('^(养成|育成)$', 993,1150,394,684)
    if p.has('是否'):
        # A lobby character's speech bubble can contain a rhetorical question.
        # Require the visible portal, menu, lower-left dialogue and no dialog controls.
        if (not point or not p.has('^菜单$',0,115,580,720)
                or p.has('确认|取消|确定|关闭|登录|验证码|密码|其他设备|连接中|加载中')
                or any(not (65<=x<=419 and 714<=y<=859) for s,x,y in p.labels if '是否' in s)):
            return None
    if point:
        _,nav,selected = home_layout_anchors(p.im)
        return point if nav and selected and not has_blocking_home_overlay(p.im) else None
    # A badge can merge into the OCR label. Reuse L'Arc's actual green portal
    # location only on a clear lobby, never a modal's button or setup screen.
    if p.has('确认|取消|确定|关闭|登录|验证码|密码|其他设备|连接中|加载中|选择剧本|继续养成|养成中断|开始养成'):
        return None
    return global_home_portal_point(p.im)


def sibling_home_tab_portal(p):
    home_btn = p.point('^主页$', 1200, 1280, 272, 430)
    if not home_btn or not p.has('^(赛事|强化编成|剧情|招募)$', 1200, 1280):
        return None
    if not p.has('^菜单$', 0, 115, 580, 720):
        return None
    if p.has(r'消耗|领取确认|是否|支付|训练值回复|回复训练值|购买|放弃|取消|确定|关闭'):
        return None
    if p.has(r'选择剧本|选择养成|选择继承|契合度|因子一览|协助卡编成|支援卡编成|最终确认|开始养成', 0, 260):
        return None
    if not p.has('^(赛事|强化编成|剧情|招募)$', 70, 220, 0, 260):
        return None
    header, _, selected = home_layout_anchors(p.im)
    if not header or selected or has_blocking_home_overlay(p.im):
        return None
    return home_btn


def continue_career_modal_point(p):
    """Locate ONLY the bright-green '继续' button on CN's '继续养成' resume modal.

    Never returns '删除数据' or '取消', and rejects any spend/delete-confirm dialog.
    """
    if not p.has('^继续养成$|^养成中断$|中断的养成', 230, 470):
        return None
    if p.has(r'删除确认|确认放弃|确定要删除|无法恢复|消耗|购买|支付|宝石|训练值不足|回复训练值'):
        return None
    if not p.has('删除数据|取消', 520, 1040):
        return None
    pos = p.point('^(继续|继续养成)$', 760, 1030, 360, 680)
    if pos and bright_green(p.im, *pos):
        return pos
    cancel = p.point('^取消$', 760, 1030, 50, 355)
    if cancel and bright_green(p.im, 518, cancel[1]):
        return (518, cancel[1])
    return None
