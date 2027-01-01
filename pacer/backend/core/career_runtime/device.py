"""Single-device transport and resumable per-career evidence for portrait scenarios."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from tempfile import NamedTemporaryFile
import re
import subprocess
import time

import cv2
import numpy as np

from ..adb_raw_capture import parse_adb_raw_screencap
from ..auto_trainer.global_home_layout import has_completion_banner
from .screen import ConnectionUnavailable, Hold, Halt, canonical
from .timing import count, mark, measure, timed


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
    from .tp import is_tp_prompt
    if _LANDSCAPE_BLOCK.search(texts) or is_tp_prompt(texts):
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


def _owner_path(runs_root, serial):
    key = hashlib.sha256(serial.encode()).hexdigest()[:16]
    return runs_root / ('.owner-' + key)


def _owner_busy(run, state):
    port, _, _ = run.name.partition('-')
    serial = state.get('endpoint') or ('127.0.0.1:' + port if port.isdigit() else '')
    if not isinstance(serial, str) or not serial:
        return False
    # Device.owner leaves the file in place. Only a live byte lock is busy.
    path = _owner_path(run.parent, serial)
    try:
        with path.open('r+b') as fp:
            if os.name != 'nt':
                return True
            import msvcrt
            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return False


_ROUND_DIR_RE = re.compile(r'round-[0-9]{4}')
_SKILL_CAPTURE_SUBPATHS = (
    'capture',
    'transaction/prepare/capture',
    'transaction/prepare/planner/parser_output/icons',
    'transaction/selection/live_capture',
    'transaction/return_after_learning/capture',
    'transaction/success_close/capture',
)


def _is_plain_dir(path):
    try:
        return path.is_dir() and not path.is_symlink() and path.resolve() == path
    except (OSError, ValueError, RuntimeError):
        return False


def _round_roots(run):
    rounds = [run]
    try:
        for child in run.iterdir():
            if _ROUND_DIR_RE.fullmatch(child.name) and _is_plain_dir(child):
                rounds.append(child)
    except (OSError, ValueError, RuntimeError):
        pass
    return rounds


def _has_prunable_captures(rounds):
    for r in rounds:
        if _is_plain_dir(r / 'frames') or _is_plain_dir(r / 'f' / 'capture') or _is_plain_dir(r / 'learn' / 'skills'):
            return True
    return False


def _remove_plain_files(directory, pattern):
    for image in directory.glob(pattern):
        try:
            if not image.is_symlink() and image.is_file():
                image.unlink()
        except (OSError, ValueError, RuntimeError):
            continue


def _rmdir_if_empty(directory):
    try:
        if _is_plain_dir(directory) and not any(directory.iterdir()):
            directory.rmdir()
    except (OSError, ValueError, RuntimeError):
        pass


def prune_old_run_frames(runs_root, *, keep_recent=8, keep_unfinished=3, current_dir=None):
    """Best-effort cleanup of UAF frame and settlement capture caches."""
    try:
        root = Path(runs_root).absolute()
        current = Path(current_dir).resolve() if current_dir is not None else None
        cutoff = time.time() - 120
        runs = []
        for run in root.iterdir():
            try:
                if run == current or not _is_plain_dir(run):
                    continue
                state_file = run / 'state.json'
                if state_file.is_symlink() or not state_file.is_file():
                    continue
                rounds = _round_roots(run)
                if not _has_prunable_captures(rounds):
                    continue
                modified = max(r.stat().st_mtime for r in rounds)
                runs.append((modified, run, rounds))
            except (OSError, ValueError, RuntimeError):
                continue
    except (OSError, ValueError, RuntimeError):
        return

    for modified, run, rounds in sorted(runs, key=lambda item: (item[0], item[1]), reverse=True)[keep_recent:]:
        try:
            if modified >= cutoff:
                continue
            top_state = json.loads((run / 'state.json').read_bytes())
            if not isinstance(top_state, dict) or _owner_busy(run, top_state):
                continue
            all_done = top_state.get('done') is True
            malformed = False
            for r in rounds[1:]:
                rs = r / 'state.json'
                if rs.is_symlink():
                    malformed = True
                    break
                if rs.is_file():
                    r_state = json.loads(rs.read_bytes())
                    if not isinstance(r_state, dict) or _owner_busy(r, r_state):
                        malformed = True
                        break
                    if r_state.get('done') is not True:
                        all_done = False
            if malformed:
                continue
            if not all_done and keep_unfinished > 0:
                keep_unfinished -= 1
                continue
            for r in rounds:
                frames = r / 'frames'
                if _is_plain_dir(frames):
                    _remove_plain_files(frames, '*.jpg')
                    _rmdir_if_empty(frames)
                f_cap = r / 'f' / 'capture'
                if _is_plain_dir(f_cap):
                    _remove_plain_files(f_cap, '*.png')
                    _rmdir_if_empty(f_cap)
                    _rmdir_if_empty(r / 'f')
                skills = r / 'learn' / 'skills'
                if _is_plain_dir(skills):
                    for batch in skills.glob('batch_*'):
                        if not _is_plain_dir(batch):
                            continue
                        for sub_rel in _SKILL_CAPTURE_SUBPATHS:
                            sub_dir = batch / sub_rel
                            if _is_plain_dir(sub_dir):
                                _remove_plain_files(sub_dir, '*.png')
                                cur = sub_dir
                                while cur != batch:
                                    _rmdir_if_empty(cur)
                                    cur = cur.parent
        except (OSError, ValueError, RecursionError):
            continue


_ERROR_SHOT_TOKENS = ('hold', 'halt', 'error', 'unknown', 'timeout', 'fail', 'mismatch')


def _is_error_shot_tag(tag: str) -> bool:
    low = str(tag).lower()
    return any(tok in low for tok in _ERROR_SHOT_TOKENS)


def _valid_native_frame(frame, locked_size=None) -> bool:
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size):
        return False
    h, w = int(frame.shape[0]), int(frame.shape[1])
    wh = (w, h)
    portrait_ok = (w >= 720 and abs(w * 1280 - h * 720) <= 1280
                   and (locked_size is None or wh == locked_size))
    landscape_ok = (w >= 1280 and h >= 720 and abs(w * 720 - h * 1280) <= 1280
                    and (locked_size is None or wh == (locked_size[1], locked_size[0])))
    return bool(portrait_ok or landscape_ok)


class Log:
    def __init__(self, path, *, save_routine_frames=None):
        self.root = Path(path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.shots = self.root/'frames'
        self._scratch_dir = None
        if save_routine_frames is None:
            save_routine_frames = (os.environ.get('UMA_SAVE_ALL_FRAMES') == '1')
        self.save_routine_frames = bool(save_routine_frames)
        if self.save_routine_frames:
            try:
                self.shots.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        self.request = self.root/'pause.flag'
        self.sequence = 0
        try:
            if self.shots.is_dir():
                self.sequence = max((int(p.name[:6]) for p in self.shots.glob('??????-*.jpg')
                                     if p.name[:6].isdecimal()), default=0)
        except OSError:
            # The frame cache is optional. _write_jpg also checks each name before writing.
            pass
        self._recent_frames = deque(maxlen=2)
        self.started = time.monotonic()
        if self.root.parent.name == 'uaf-cn':
            prune_old_run_frames(self.root.parent, current_dir=self.root)

    def check(self):
        if self.request.exists():
            raise Halt('已按要求暂停')

    @timed('wait')
    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while True:
            self.check()
            delay = deadline-time.monotonic()
            if delay <= 0:
                break
            time.sleep(min(.2, delay))

    def event(self, kind, **data):
        mark(kind,data)
        item = dict(at=time.strftime('%Y-%m-%d %H:%M:%S'), kind=kind, **data)
        with (self.root/'trace.jsonl').open('a', encoding='utf-8') as fp:
            fp.write(dumps(item)+'\n')
        if data.get('message'):
            print(item['at'][11:],data['message'],flush=True)

    @timed('io.save')
    def save(self, name, obj):
        atomic_write(self.root/name, dumps(obj).encode('utf8'))

    def load(self, name):
        return json.loads((self.root/name).read_bytes())

    def _write_jpg(self, image, clean_tag, quality):
        if image is None or not getattr(image, 'size', 0):
            return None
        try:
            self.shots.mkdir(parents=True, exist_ok=True)
            self.sequence += 1
            path = self.shots / f'{self.sequence:06d}-{clean_tag}.jpg'
            while path.exists():
                self.sequence += 1
                path = self.shots / f'{self.sequence:06d}-{clean_tag}.jpg'
            ok, buf = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if not ok:
                return None
            atomic_write(path, buf.tobytes())
            return path.name
        except (OSError, cv2.error, ValueError, TypeError):
            return None

    def _ensure_writable_scratch_dir(self) -> Path:
        if self._scratch_dir is None or not self._scratch_dir.is_dir():
            self._scratch_dir = Path(tempfile.mkdtemp(prefix='uma-trainee-'))
        return self._scratch_dir

    def stage_trainee_candidate(self, image, *, quality=85) -> Path:
        ok, buf = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise Hold('选人画面编码失败')
        payload = buf.tobytes()
        try:
            self.shots.mkdir(parents=True, exist_ok=True)
            target = self.shots / '_trainee_candidate.jpg'
            atomic_write(target, payload)
            if image is not None:
                self._recent_frames.append(('trainee-candidate', image))
            return target
        except OSError:
            scratch_dir = self._ensure_writable_scratch_dir()
            target = scratch_dir / '_trainee_candidate.jpg'
            atomic_write(target, payload)
            if image is not None:
                self._recent_frames.append(('trainee-candidate', image))
            return target

    def shot(self, image, tag, *, quality=None, force=False):
        clean_tag = re.sub('[^0-9a-zA-Z_-]', '_', str(tag))
        eff_quality = (78 if clean_tag.startswith(('train-', 'home-')) else 91) if quality is None else quality
        is_err = bool(force or _is_error_shot_tag(clean_tag))
        if not self.save_routine_frames and not is_err:
            if clean_tag == 'trainee-candidate':
                target = self.stage_trainee_candidate(image, quality=85 if quality is None else quality)
                return '_trainee_candidate.jpg' if target.parent == self.shots else str(target)
            if image is not None:
                self._recent_frames.append((clean_tag, image))
            return None
        if not self.save_routine_frames and is_err and self._recent_frames:
            try:
                while self._recent_frames:
                    prev_tag, prev_im = self._recent_frames.popleft()
                    if prev_im is not None and prev_im is not image:
                        self._write_jpg(prev_im, f'ctx-{prev_tag}', 85)
            except Exception:
                pass
        return self._write_jpg(image, clean_tag, eff_quality)

    def cleanup_scratch(self):
        try:
            for name in ('_trainee_candidate.jpg', '_trainee_candidate.trainee-tokens.json'):
                p = self.shots / name
                if p.is_file() and not p.is_symlink():
                    p.unlink()
            if self.shots.is_dir() and not any(self.shots.iterdir()):
                self.shots.rmdir()
        except OSError:
            pass
        if self._scratch_dir is not None:
            shutil.rmtree(self._scratch_dir, ignore_errors=True)
            self._scratch_dir = None


# These commands navigate to a different panel. A fast native capture can
# still be the previous render. Never use this for training/purchase receipts.
_PANEL_NAVIGATION=frozenset({
    'train-menu','preview-return','leave-train','detail-back','discipline-details',
    'consult-open','consult-open-retry','consult-review','consult-dismiss',
    'outing-menu','select-ryoka','open-race','review-race','planned-consecutive',
})


def _panel_thumbnail(im):
    return cv2.resize(im,(72,128),interpolation=cv2.INTER_AREA)


_BANNER_READS = 16
_BANNER_INTERVAL = .25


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
        self._native = None
        self._native_probed = False
        self.capture_backend = 'adb'
        self._logged_native_backend = False
        self._before_navigation = None

    def close(self):
        native = getattr(self, '_native', None)
        self._native = None
        if native is not None:
            try:
                native.close()
            except Exception:
                pass

    @contextmanager
    def owner(self):
        import msvcrt
        # Advisory single writer lock for this pilot, released on process exit.
        f = _owner_path(self.log.root.parent, self.serial)
        with f.open('a+b') as fp:
            fp.seek(0)
            try:
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise Hold('已有试跑程序占用这台设备') from exc
            try:
                yield
            finally:
                self.close()
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)

    def _run(self, *args, timeout=6):
        self.log.check()
        # Only connection probes can re-arm a 05:00 wake. Never classify a
        # failed input, foreground guard or operator pause as a lost connection.
        failure = ConnectionUnavailable if args in (
            ('get-state',), ('connect', self.serial), ('shell', 'true')
        ) else Hold
        name = ('adb.input' if args[:2]==('shell','input') else
                'adb.foreground' if args[:2]==('shell','dumpsys') else
                'capture.adb' if args[:2]==('exec-out','screencap') else 'adb.other')
        try:
            with measure(name):
                res = subprocess.run([str(self.adb),'-s',self.serial,*map(str,args)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise failure('设备响应异常，停止发送操作') from exc
        if res.returncode:
            raise failure('设备离线或命令失败，未切换实例')
        return res.stdout

    def _run_readonly(self, *args):
        """Read-only ADB probe/capture: on transient TCP drop, reconnect same serial once."""
        try:
            return self._run(*args)
        except Halt:
            raise
        except Hold:
            if not str(getattr(self, 'serial', '')).startswith('127.0.0.1:'):
                raise
            try:
                self.ensure_connected()
            except Halt:
                raise
            except Hold:
                pass
            log = getattr(self, 'log', None)
            if hasattr(log, 'wait'):
                log.wait(0.2)
            return self._run(*args)

    def foreground(self):
        window = self._run_readonly('shell','dumpsys','window').decode(errors='ignore')
        if not re.search(r'mCurrentFocus=Window\{[^\r\n}]*\s'+re.escape(GAME)+r'/',window):
            raise Halt('当前前台并非国服游戏，已停止')
        if re.search(r'mCurrentFocus=[^\r\n]*(?:PayActivity|PaymentActivity)',window,re.I):
            raise Halt('当前页面涉及支付，已停止')

    def ensure_connected(self):
        """At real run start only, bind the explicitly selected local endpoint."""
        from ..adb import adb_state_ready

        def online():
            # _run raises on nonzero exit, timeout, stop or transport failure.
            state = self._run('get-state', timeout=3)
            return adb_state_ready(state, lambda: self._run('shell', 'true', timeout=3) is not None)

        try:
            if online():
                return
        except Halt:
            raise
        except Hold:
            pass
        if not self.serial.startswith('127.0.0.1:'):
            raise Hold('所选设备不在线')
        self._run('connect',self.serial,timeout=4)
        if not online():
            raise ConnectionUnavailable('原模拟器未连接，请检查游戏和 ADB 端口')

    def _read_native_frame(self):
        adb = getattr(self, 'adb', None)
        serial = getattr(self, 'serial', None)
        if not adb or not serial or os.environ.get('UMA_CAPTURE_TRANSPORT') == 'adb':
            return None
        match = re.fullmatch(r'127\.0\.0\.1:(\d{4,5})', str(serial))
        if not match:
            return None
        if not getattr(self, '_native_probed', False):
            self._native_probed = True
            try:
                from ..portable_capture import PortableNativeCapture
                self._native = PortableNativeCapture(adb, int(match[1]), (720, 1280))
            except Exception:
                self._native = None
        native = getattr(self, '_native', None)
        if native is None:
            return None
        try:
            frame = native.read_image()
        except Exception:
            self.close()
            return None
        if frame is None:
            return None
        if not _valid_native_frame(frame, getattr(self, 'size', None)):
            self.close()
            return None
        self.capture_backend = native.backend
        if not getattr(self, '_logged_native_backend', False) and getattr(self, 'log', None) is not None:
            self._logged_native_backend = True
            if hasattr(self.log, 'event'):
                try:
                    self.log.event(
                        'capture-backend',
                        backend=native.backend,
                        message=f'截图通道 · 已启用原生内存直读 ({native.backend})',
                    )
                except Exception:
                    pass
        return frame

    def _grab_raw_frame(self):
        with measure('capture.native_probe'):
            frame = self._read_native_frame()
        if frame is not None:
            count('native_frames')
            return frame
        if getattr(self,'capture_backend',None) not in (None,'adb'):
            count('native_fallbacks')
        self.capture_backend = 'adb'
        return self.read_adb_frame()

    def read_adb_frame(self):
        """Independent read-only screen, bypassing any native frame cache."""
        if self.raw:
            try:
                frame = parse_adb_raw_screencap(self._run_readonly('exec-out','screencap'))[0]
            except ValueError:
                self.raw = False
        if not self.raw:
            raw = self._run_readonly('exec-out','screencap','-p')
            frame = cv2.imdecode(np.frombuffer(raw, np.uint8),cv2.IMREAD_COLOR)
        if frame is None:
            raise Hold('没有取得截图')
        count('adb_frames')
        return frame

    def restart_game(self):
        """Only the active CN game on this Device. No ADB server or emulator reset."""
        self.foreground()
        self._run('shell', 'am', 'force-stop', GAME, timeout=20)
        self.last_frame = self._before_navigation = None
        reply = self._run('shell', 'am', 'start', '-n', GAME+'/com.uo.sdk.SplashActivity', timeout=20)
        if b'Error' in reply or b'Exception' in reply:
            raise Hold('游戏未能重新启动，请手动打开后继续本轮')

    @timed('ocr.landscape')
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

    def _after_navigation(self):
        previous=getattr(self,'_before_navigation',None)
        self._before_navigation=None
        frame=self._grab_raw_frame()
        if previous is None:
            return frame
        purpose,old=previous
        reads=0
        for pause in (.12,.20):
            if (getattr(self,'capture_backend','adb')=='adb'
                    or frame.shape[1::-1]!=self.size):
                break
            # Ignore a small sparkle, breathing animation, or touch ripple.
            change=cv2.absdiff(old,_panel_thumbnail(frame)).max(axis=2)
            if np.mean(change>30)>.045:
                break
            self.log.wait(pause)
            frame=self._grab_raw_frame()
            reads+=1
        if reads:
            self.log.event('navigation-frame-recheck',purpose=purpose,reads=reads)
        return frame

    def _wait_for_clear_header(self, image):
        """Drop covered frames; never advance the game to clear a toast."""
        self.last_frame = None
        self.banner_epoch = getattr(self, 'banner_epoch', 0) + 1
        self.log.event('header-banner-wait', message='顶部提示遮挡画面，等待提示消失')
        deadline = time.monotonic() + _BANNER_READS * _BANNER_INTERVAL
        for n in range(_BANNER_READS):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.log.wait(min(_BANNER_INTERVAL, remaining))
            frame = self._grab_raw_frame()
            self.log.check()
            if frame.shape[1::-1] != self.size:
                raise Halt('等待顶部提示时画面方向或分辨率改变，未操作')
            image = canonical(frame)
            if not has_completion_banner(image, require_strip=True):
                self.log.event('header-banner-cleared', reads=n + 1)
                return image
        self.log.shot(image, 'header-banner-timeout')
        raise Halt('顶部提示持续遮挡，已暂停，未重复操作')

    @timed('capture.prepare')
    def capture(self, delay=0.0, *, allow_landscape_skip=True):
        if delay:
            self.log.wait(delay)
        for attempt in range(3):
            try:
                frame = self._after_navigation()
                wh = (frame.shape[1], frame.shape[0])
                if (wh[0] > wh[1] and abs(wh[0]*720 - wh[1]*1280) <= 1280
                        and (self.size is None or wh == (self.size[1], self.size[0]))):
                    if not allow_landscape_skip:
                        raise Halt('核对手动收尾时仍在横屏，请先回游戏主页')
                    frame = self._skip_landscape(frame)
                    wh = (frame.shape[1], frame.shape[0])
                if self.size and self.size != wh:
                    raise Halt('设备分辨率已经改变，请核对模拟器')
                self.size = wh
                image = canonical(frame)
                break
            except Halt:
                raise
            except (Hold, cv2.error) as exc:
                if attempt == 2:
                    raise Hold('同一实例连续三次无法读取画面') from exc
                self.log.wait((.25,.8)[attempt])
        # The stall watchdog and manual-finish probe need the raw observation.
        # Keep banner waits outside transport retries so the budget cannot renew.
        if allow_landscape_skip and has_completion_banner(image, require_strip=True):
            image = self._wait_for_clear_header(image)
        self.last_frame = image
        return image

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
        self._before_navigation=None
        if (duration is None and purpose in _PANEL_NAVIGATION
                and getattr(self,'capture_backend','adb')!='adb'):
            self._before_navigation=(purpose,_panel_thumbnail(self.last_frame))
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
