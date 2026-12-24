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

    def capture(self, delay=0.0):
        if delay:
            self.log.wait(delay)
        for attempt in range(3):
            try:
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
