"""Bounded read-only wait on a CN network badge in an existing observation."""
import re
import time

_CAPTION = re.compile(r'(?:正在连接中?|连接中|通信中|加载中|正在加载中?)[.．。…⋯·•]*')
_FAILURE = re.compile(r'断开|中断|冲突错误|通信错误|网络错误|连接错误|连接失败|连接中出现错误|其他设备登录|别处登录|返回标题|^重试$')


def connecting(tokens):
    """A caption in the HUD, never a story word or a reconnect prompt."""
    for token in tokens or ():
        text = token.get('text', '')
        if not ('连' in text or '加载' in text or '通信' in text):
            continue
        text = ''.join(text.split())
        if not _CAPTION.fullmatch(text) or token.get('confidence', 0) < .70:
            continue
        box = token.get('bbox') or ()
        if len(box) != 4 or box[0] < 440 or not (box[3] <= 160 or box[1] >= 1120):
            continue
        return not any(_FAILURE.search(''.join(t.get('text', '').split())) for t in tokens)
    return False


def busy_observation(observed):
    if not observed or observed.get('page') in (
        'connection_conflict', 'connection_interrupted', 'disconnected', 'auth_blocked',
        'application_not_responding', 'blocked',
    ):
        return False
    return observed.get('native_busy') is True or connecting(observed.get('tokens'))


class ConnectionWaitExpired(RuntimeError):
    pass


def wait_for_clear(read, busy, *, stop=None, pause=None, seconds=22, max_reads=32, interval=.55):
    """Called only after the first confirmed busy frame. Never retry an action.

    read is strictly an observation. Its caller still checks the result and
    decides what to do next. Bound by time AND reads even with a frozen clock.
    """
    deadline = time.monotonic() + seconds
    for attempt in range(max_reads):
        if stop is not None and stop.is_set():
            raise RuntimeError('operator_stop')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        delay = min(remaining, interval)
        if stop is not None and callable(getattr(stop, 'wait', None)):
            if stop.wait(delay):
                raise RuntimeError('operator_stop')
        elif pause is not None:
            pause(delay)
        else:
            time.sleep(delay)
        if stop is not None and stop.is_set():
            raise RuntimeError('operator_stop')
        if time.monotonic() >= deadline:
            break
        observed = read()
        if stop is not None and stop.is_set():
            raise RuntimeError('operator_stop')
        if not busy(observed):
            return observed, attempt + 1
    raise ConnectionWaitExpired('connection_wait_timeout')
