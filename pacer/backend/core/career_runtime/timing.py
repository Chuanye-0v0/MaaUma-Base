"""Round-local, best-effort performance measurements. No device probes or raw OCR."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import json
import time

_active = ContextVar('portrait_career_timer', default=None)
_SCHEMA = 'maauma.career.timing.v1'
_PHASES = {'start':'career', 'entered':'career', 'finish-start':'finish',
           'skill-session':'skills', 'skill-done':'finish', 'factor':'factors', 'factor-done':'return'}
# Only static operation names. Never record event options, text, paths or arguments.
_OPERATIONS = {
    'open-race','review-race','select-planned','confirm-race','view-race-result',
    'show-rank','rank-next','result-next','goal-continue','train-menu','consult-open',
    'consult-confirm','consult-review','leave-train','rest','rest-confirm','outing-menu',
    'select-ryoka','outing-confirm','open-training','meet-continue','meet-overview'
}


def _label(purpose):
    if purpose in _OPERATIONS:
        return purpose
    return next((s for s in ('execute','preview','event','choose','convert','race','meet','goal')
                 if purpose.startswith(s+'-')), 'other')


def _ms(seconds):
    return round(seconds*1000, 3)


class _Run:
    def __init__(self, log, resume):
        self.log = log
        self.path = log.root/'timing.json'
        self.prior = []
        if resume and self.path.is_file():
            doc = json.loads(self.path.read_bytes())
            if doc.get('schema') == _SCHEMA and isinstance(doc.get('segments'), list):
                self.prior = doc['segments']
        self.started = time.strftime('%Y-%m-%d %H:%M:%S')
        self.phase = 'setup'
        self.turn = None
        self.operation = None
        self.counts = Counter()
        self.totals = Counter()
        self.cpu = Counter()
        self.spans = defaultdict(list)
        self.phases = defaultdict(Counter)
        self.turns = defaultdict(Counter)
        self.actions = defaultdict(Counter)
        self.action_count = Counter()
        self.stack = []
        self.last = self.begin = self.last_write = time.perf_counter()
        self.last_cpu = time.process_time()

    def charge(self):
        now, cpu = time.perf_counter(), time.process_time()
        outer = self.phase if self.phase in ('skills','factors') else 'other'
        name = self.stack[-1] if self.stack else outer
        elapsed = now-self.last
        self.totals[name] += elapsed
        self.cpu[name] += cpu-self.last_cpu
        self.phases[self.phase][name] += elapsed
        if self.turn is not None and self.phase=='career':
            self.turns[self.turn][name] += elapsed
        if self.operation:
            self.actions[self.operation][name] += elapsed
        self.last,self.last_cpu = now,cpu

    def switch(self, phase, turn=None):
        self.charge()
        self.phase,self.turn,self.operation = phase,turn,None

    def note(self, kind, data):
        if kind in _PHASES:
            phase = _PHASES[kind]
            if phase != self.phase:
                self.switch(phase, 0 if phase=='career' else None)
        elif kind=='settled':
            self.switch('career',data['turn']+1)
        elif kind=='adopted-turn':
            self.switch('career',data['turn'])
        elif kind=='input':
            self.charge()
            self.operation = _label(data['purpose'])
            self.action_count[self.operation] += 1
        elif kind=='navigation-frame-recheck':
            self.counts['extra_frames'] += data.get('reads',0)
        elif kind=='skill-batch':
            self.counts['skill_batches'] += 1
        else:
            return
        if self.last-self.last_write>=30 or kind in ('skill-session','skill-done','factor','factor-done'):
            self.write('running')

    def write(self, status):
        self.charge()
        self.last_write = self.last
        stats = {}
        for name,seconds in self.totals.items():
            row = dict(ms=_ms(seconds),cpu_ms=_ms(self.cpu[name]))
            values = sorted(self.spans.get(name, ()))
            if values:
                row.update(calls=len(values),mean_ms=_ms(sum(values)/len(values)),
                           p95_ms=_ms(values[(len(values)*95-1)//100]),max_ms=_ms(values[-1]))
            stats[name]=row

        def breakdown(groups):
            return {str(k):dict(ms=_ms(sum(v.values())),parts_ms={a:_ms(t) for a,t in v.items()})
                    for k,v in groups.items()}

        segment = dict(started=self.started,status=status,active_ms=_ms(self.last-self.begin),
                       counters=dict(self.counts),timers=stats,phases=breakdown(self.phases),
                       turns=breakdown({k+1:v for k,v in self.turns.items()}),
                       after_input=breakdown(self.actions))
        for action,n in self.action_count.items():
            if action in segment['after_input']:
                segment['after_input'][action]['calls']=n
        segments=[*self.prior,segment]
        # Same-directory atomic replace; never retry a busy diagnostics file.
        tmp=self.path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(dict(schema=_SCHEMA,segments=segments,
                            active_ms=round(sum(s['active_ms'] for s in segments),3)),
                            separators=(',',':'),allow_nan=False),encoding='utf-8')
        tmp.replace(self.path)
        return segment

    def summary(self):
        group = lambda key: sum(v for k,v in self.totals.items() if k.startswith(key))
        return (f'本段 {self.last-self.begin:.0f}s · 截图 {group("capture."):.1f}s'
                f'（ADB {self.counts["adb_frames"]} 帧） · 识别 {group("ocr."):.1f}s'
                f' · ADB {group("adb."):.1f}s · 等待 {group("wait"):.1f}s'
                f' · 策略 {group("strategy."):.1f}s · 学技 {group("skills"):.1f}s'
                f' · 因子 {group("factors"):.1f}s · 存盘 {group("io."):.1f}s'
                f' · 其他 {group("other"):.1f}s')


@contextmanager
def profile(log, *, resume=False):
    try:
        run = _Run(log,resume)
    except Exception:
        run = None
    token = _active.set(run)
    status = 'paused'
    try:
        yield run
        status = 'complete'
    finally:
        _active.reset(token)
        if run is not None:
            try:
                run.write(status)
                log.event('timing',message=run.summary())
            except Exception:
                pass  # A locked file must not replace the real stop or completion.


@contextmanager
def measure(name):
    run = _active.get()
    if run is None:
        yield
        return
    run.charge()
    run.stack.append(name)
    before=run.totals[name]
    try:
        yield
    finally:
        run.charge()
        run.stack.pop()
        run.spans[name].append(run.totals[name]-before)


def timed(name):
    def decorate(fn):
        @wraps(fn)
        def call(*args,**kwargs):
            if _active.get() is None:
                return fn(*args,**kwargs)
            with measure(name):
                return fn(*args,**kwargs)
        return call
    return decorate


def mark(kind,data):
    run=_active.get()
    if run is not None:
        try:
            run.note(kind,data)
        except Exception:
            pass


def count(name):
    run=_active.get()
    if run is not None:
        run.counts[name]+=1
