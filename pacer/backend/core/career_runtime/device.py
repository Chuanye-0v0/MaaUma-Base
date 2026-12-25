"""Single-device transport and resumable per-career evidence for portrait scenarios."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import re
import subprocess
import time

import cv2
import numpy as np

from ..adb_raw_capture import parse_adb_raw_screencap
from .screen import Hold, Halt, canonical


def atomic_write(path,data):
    path=Path(path)
    temp=None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix='.part',delete=False) as fp:
            temp=Path(fp.name)
            fp.write(data)
        for attempt in range(4):
            try:
                os.replace(temp,path)
                return
            except PermissionError:
                if attempt==3:
                    raise
                time.sleep(.05)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def dumps(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)


GAME = 'com.bilibili.umamusu'
_LANDSCAPE_BLOCK = re.compile(
    r'确认支付|购买确认|购买宝石|确定购买|是否购买|购买通行证|确认充值|立即充值|前往充值|宝石充值|请充值|确认放弃|删除确认|'
    r'转移账号|[帐账]号.*(别处|其他设备|异地)|密码登录|登录过期|重新登录|'
    r'确认出售|回复训练值|使用道具确认|训练值不足|借用确认'
)


def _continue_point_landscape(land):
    """Detect the bottom-right white circle with orange double-arrow on 1280x720 MV screens."""
    if land is None or land.shape[:2] != (720, 1280):
        return None
    roi = land[580:720, 1140:1280]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1, 50, param1=80, param2=16,
                               minRadius=25, maxRadius=45)
    candidates = [] if circles is None else [
        c for c in circles[0]
        if 1190 <= 1140 + c[0] <= 1240 and 630 <= 580 + c[1] <= 680
    ]
    if len(candidates) != 1:
        return None
    cx, cy, radius = candidates[0]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    extent = max(1, round(radius) - 5)
    x0, x1 = max(0, round(cx) - extent), min(140, round(cx) + extent)
    y0, y1 = max(0, round(cy) - extent), min(140, round(cy) + extent)
    if float(((hsv[y0:y1, x0:x1, 1] < 60) & (hsv[y0:y1, x0:x1, 2] > 210)).mean()) < .65:
        return None
    orange = ((hsv[:, :, 0] >= 5) & (hsv[:, :, 0] <= 25)
              & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 80)).astype(np.uint8)
    count, _, stats, centers = cv2.connectedComponentsWithStats(orange)
    arrows = [
        (stats[i], centers[i]) for i in range(1, count)
        if 24 <= stats[i, 2] <= 40 and 20 <= stats[i, 3] <= 40
        and stats[i, 4] >= 400
        and (centers[i][0] - cx) ** 2 + (centers[i][1] - cy) ** 2 <= 12 ** 2
    ]
    if len(arrows) != 1:
        return None
    return (round(1140 + float(cx)), round(580 + float(cy)))


def landscape_skip_action(frame, tokens=()):
    """Classify a 16:9 landscape Live/concert/MV frame into a safe skip step.

    Reuses the 1280x720 skip protocol from story_event.observer and passive_skip:
    wake HUD -> bottom-right menu/MV disk -> vertical drawer [跳过] -> [跳过确认] -> [获得歌曲].
    Returns (step_name, (x, y) in 1280x720), ('landscape-wait', None), or (None, None).
    """
    if frame is None or not frame.size:
        return ('landscape-wait', None)
    land = (frame if frame.shape[:2] == (720, 1280)
            else cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA))
    good = [
        dict(t, text=re.sub(r'\s+', '', str(t.get('text', ''))))
        for t in (tokens or ())
        if t.get('confidence', 0) >= 0.85 and len(t.get('bbox') or ()) == 4
    ]
    texts = ''.join(t['text'] for t in good)
    if _LANDSCAPE_BLOCK.search(texts):
        raise Halt('横屏页面触发安全保护，已停止')
    if (any(w in texts for w in ('连接中', '加载中', '正在下载'))
            or float(land.mean()) < 25.0 or float(land.std()) < 12.0):
        return ('landscape-wait', None)

    def find_land(text, box=(0, 0, 1280, 720), partial=False):
        x0, y0, x1, y1 = box
        matches = [
            t for t in good
            if (text in t['text'] if partial else text == t['text'])
            and x0 <= t['bbox'][0] < t['bbox'][2] <= x1
            and y0 <= t['bbox'][1] < t['bbox'][3] <= y1
        ]
        if len(matches) != 1:
            return None
        a, b, c, d = matches[0]['bbox']
        return ((int(a) + int(c)) // 2, (int(b) + int(d)) // 2)

    if (find_land('跳过确认', (420, 40, 860, 260))
            and (find_land('即将跳过', (380, 190, 900, 400), partial=True)
                 or find_land('是否确认执行', (380, 190, 900, 400), partial=True))):
        pt = (find_land('确定', (640, 470, 970, 640))
              or find_land('跳过', (640, 470, 970, 640)))
        if pt:
            return ('landscape-skip-confirm', pt)

    if (find_land('获得歌曲', (420, 40, 860, 260), partial=True)
            or find_land('领取成功', (420, 40, 860, 260), partial=True)):
        pt = find_land('关闭', (420, 450, 860, 665))
        if pt:
            return ('landscape-close-unlock', pt)

    if find_land('播放确认', (420, 40, 860, 260)):
        pt = find_land('取消', (320, 450, 640, 665))
        if pt:
            return ('landscape-cancel-next', pt)

    if (skip_pt := find_land('跳过', (1140, 340, 1280, 475))) and find_land('旋转屏幕', (1140, 450, 1280, 570)):
        return ('landscape-menu-skip', skip_pt)

    has_modal_word = any(w in texts for w in ('确定', '取消', '关闭', '播放', '下载', '重试'))
    if not has_modal_word:
        hsv = cv2.cvtColor(land[:, 1170:1255], cv2.COLOR_BGR2HSV)
        white = ((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 215)).astype(np.uint8)
        n_comp, _, stats, _ = cv2.connectedComponentsWithStats(white)
        comps = [stats[i] for i in range(1, n_comp)]
        # Open vertical white pill drawer on right edge (top slot is [跳过]).
        if any(310 <= s[1] <= 380 and s[2] >= 50 and s[3] >= 220 and s[4] >= 10000 for s in comps):
            return ('landscape-menu-skip', (1212, 395))
        if not any(w in texts for w in ('跳过', '旋转')):
            mv_pt = _continue_point_landscape(land)
            if mv_pt is not None:
                return ('landscape-mv-skip', mv_pt)
            if (find_land('拍摄', (1140, 15, 1275, 130))
                    or any(595 <= s[1] <= 650 and 50 <= s[2] <= 88 and 50 <= s[3] <= 88 and s[4] >= 1800
                           for s in comps)):
                return ('landscape-open-menu', (1212, 656))
            return ('landscape-wake-hud', (200, 180))

    return (None, None)


class Log:
    def __init__(self, path):
        self.root = Path(path).resolve()
        self.shots = self.root/'frames'
        self.shots.mkdir(parents=True, exist_ok=True)
        self.request = self.root/'pause.flag'
        self.sequence = max([int(p.name[:6]) for p in self.shots.glob('??????-*.jpg')
                             if p.name[:6].isdigit()] or [0])
        self.started = time.monotonic()

    def check(self):
        if self.request.exists():
            raise Halt('已按要求暂停')

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while True:
            self.check()
            delay = deadline-time.monotonic()
            if delay <= 0:
                break
            time.sleep(min(.2, delay))

    def event(self, kind, **data):
        item = dict(at=time.strftime('%Y-%m-%d %H:%M:%S'), kind=kind, **data)
        with (self.root/'trace.jsonl').open('a', encoding='utf-8') as fp:
            fp.write(dumps(item)+'\n')
        if data.get('message'):
            print(item['at'][11:],data['message'],flush=True)

    def save(self, name, obj):
        atomic_write(self.root/name, dumps(obj).encode('utf8'))

    def load(self, name):
        return json.loads((self.root/name).read_bytes())

    def shot(self, image, tag):
        self.sequence += 1
        tag = re.sub('[^0-9a-zA-Z_-]', '_', tag)
        path = self.shots / f'{self.sequence:06d}-{tag}.jpg'
        if path.exists():
            raise Hold('留帧序号冲突')
        ok, buf = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 91])
        if not ok:
            raise Hold('留帧失败')
        atomic_write(path,buf.tobytes())
        return path.name


class Device:
    """Only the chosen device. Never resend an input or reset a shared server."""
    def __init__(self, adb, serial, log):
        self.adb = Path(adb).resolve(strict=True)
        if self.adb.name.lower() not in ('adb','adb.exe') or not re.fullmatch(
                r'(?:127\.0\.0\.1:\d{4,5}|emulator-\d{4,5})',serial):
            raise ValueError('需明确指定本地模拟器及 adb.exe')
        self.serial = serial
        self.log = log
        self.raw = True
        self.size = None
        self.last_frame = None
        self.action_count = 0

    @contextmanager
    def owner(self):
        import msvcrt
        # Advisory single writer lock for this pilot, released on process exit.
        key = hashlib.sha256(self.serial.encode()).hexdigest()[:16]
        f = self.log.root.parent / ('.owner-'+key)
        with f.open('a+b') as fp:
            fp.seek(0)
            try:
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise Hold('已有试跑程序占用这台设备') from exc
            try:
                yield
            finally:
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)

    def _run(self, *args, timeout=6):
        self.log.check()
        try:
            res = subprocess.run([str(self.adb),'-s',self.serial,*map(str,args)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise Hold('设备响应异常，停止发送操作') from exc
        if res.returncode:
            raise Hold('设备离线或命令失败，未切换实例')
        return res.stdout

    def foreground(self):
        window = self._run('shell','dumpsys','window').decode(errors='ignore')
        if not re.search(r'mCurrentFocus=Window\{[^\r\n}]*\s'+re.escape(GAME)+r'/',window):
            raise Halt('当前前台并非国服游戏，已停止')
        if re.search(r'mCurrentFocus=[^\r\n]*(?:PayActivity|PaymentActivity)',window,re.I):
            raise Halt('当前页面涉及支付，已停止')

    def ensure_connected(self):
        """At real run start only, bind the explicitly selected local endpoint."""
        try:
            if self._run('get-state',timeout=3).strip()==b'device':
                return
        except Halt:
            raise
        except Hold:
            pass
        if not self.serial.startswith('127.0.0.1:'):
            raise Hold('所选设备不在线')
        self._run('connect',self.serial,timeout=4)
        if self._run('get-state',timeout=3).strip()!=b'device':
            raise Hold('原模拟器未连接，请检查游戏和 ADB 端口')

    def _grab_raw_frame(self):
        self.foreground()
        if self.raw:
            try:
                frame = parse_adb_raw_screencap(self._run('exec-out','screencap'))[0]
            except ValueError:
                self.raw = False
        if not self.raw:
            raw = self._run('exec-out','screencap','-p')
            frame = cv2.imdecode(np.frombuffer(raw, np.uint8),cv2.IMREAD_COLOR)
        if frame is None:
            raise Hold('没有取得截图')
        return frame

    def _landscape_ocr(self, land):
        ocr = getattr(self, '_land_ocr', None)
        if ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            ocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
            self._land_ocr = ocr
        rows, _ = ocr(land)
        tokens = []
        for box, text, conf in (rows or ()):
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            tokens.append(dict(
                text=str(text),
                confidence=float(conf),
                bbox=[int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))],
            ))
        return tokens

    def _skip_landscape(self, frame):
        for _ in range(24):
            wh = (frame.shape[1], frame.shape[0])
            if wh[0] < wh[1]:
                return frame
            land = (frame if frame.shape[:2] == (720, 1280)
                    else cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA))
            tokens = self._landscape_ocr(land)
            step, pt = landscape_skip_action(frame, tokens)
            if step is None:
                self.log.shot(land, 'landscape-unknown')
                raise Hold('横屏页面未识别，已暂停保留现场')
            if pt is not None:
                if self.action_count >= 3500:
                    raise Hold('超出单局动作预算')
                px = round(pt[0] * wh[0] / 1280)
                py = round(pt[1] * wh[1] / 720)
                self.foreground()
                self.log.event('landscape-input', purpose=step, points=[list(pt)])
                self.action_count += 1
                self._run('shell', 'input', 'tap', px, py)
            self.log.wait(0.75)
            frame = self._grab_raw_frame()
        land = (frame if frame.shape[:2] == (720, 1280)
                else cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA))
        self.log.shot(land, 'landscape-timeout')
        raise Hold('横屏演出未能自动返回竖屏，请手动跳过后点继续')

    def capture(self, delay=0.0):
        if delay:
            self.log.wait(delay)
        for attempt in range(3):
            try:
                frame = self._grab_raw_frame()
                wh = (frame.shape[1], frame.shape[0])
                if (wh[0] > wh[1] and abs(wh[0]*720 - wh[1]*1280) <= 1280
                        and (self.size is None or wh == (self.size[1], self.size[0]))):
                    frame = self._skip_landscape(frame)
                    wh = (frame.shape[1], frame.shape[0])
                if self.size and self.size != wh:
                    raise Halt('设备分辨率已经改变，请核对模拟器')
                self.size = wh
                self.last_frame = canonical(frame)
                return self.last_frame
            except Halt:
                raise
            except (Hold, cv2.error) as exc:
                if attempt == 2:
                    raise Hold('同一实例连续三次无法读取画面') from exc
                self.log.wait((.25,.8)[attempt])
        raise Hold('截图失败')

    def _input(self, purpose, points, *, duration=None):
        if not self.size or self.last_frame is None:
            raise Hold('输入前没有当前画面')
        if self.action_count >= 3500:
            raise Hold('超出单局动作预算')
        coords=[]
        for x,y in points:
            if not 0 < x < 720 or not 0 < y < 1280:
                raise ValueError('输入超出游戏画面')
            coords.extend([round(x*self.size[0]/720), round(y*self.size[1]/1280)])
        self.foreground()
        self.log.event('input', purpose=purpose, points=points)
        self.last_frame = None
        self.action_count += 1
        # A lost input response may mean it succeeded. Only screenshots may retry.
        if duration is None:
            self._run('shell','input','tap',*coords)
        else:
            self._run('shell','input','swipe',*coords,int(duration))

    def tap(self, purpose, x, y):
        self._input(purpose,[(int(x),int(y))])

    def swipe(self, purpose, x, y, x2, y2, duration=400):
        self._input(purpose,[(x,y),(x2,y2)],duration=duration)
