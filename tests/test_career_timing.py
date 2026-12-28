"""Offline Pacer timing contract. No game, network, or processes."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from _backend_isolation import backend_imports


@pytest.fixture
def api(tmp_path,monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend'):
        from core.career_runtime import timing,device
        now=[0.]
        def advance(seconds):
            now[0]+=seconds
        monkeypatch.setattr(timing,'time',SimpleNamespace(perf_counter=lambda:now[0],
            process_time=lambda:now[0]*.25,strftime=lambda _: '2026-12-28 12:00:00'))
        log=device.Log(tmp_path/'round-0002')
        yield SimpleNamespace(t=timing,d=device,log=log,tick=advance,
            read=lambda:json.loads((log.root/'timing.json').read_bytes()))


def test_nested_time_is_exclusive_and_following_action_is_labeled(api):
    t=api.t
    with t.profile(api.log) as run:
        api.tick(1)
        api.log.event('start')
        api.log.event('input',purpose='confirm-race')
        with t.measure('capture.prepare'):
            with t.measure('wait'):
                api.tick(.6)
            api.tick(.1)
            with t.measure('capture.adb'):
                api.tick(.3)
        api.log.event('settled',turn=0)
        @t.timed('strategy.uaf')
        def decide():
            api.tick(.2)
            return 51
        assert decide()==51
        api.log.event('input',purpose='event-398-PRIVATE')
        api.tick(.2)
        api.log.event('finish-start')
        api.log.event('skill-session')
        api.tick(38)
        api.log.event('skill-batch',batch=1)
        assert api.read()['segments'][0]['status']=='running'
        api.log.event('skill-done')
        api.log.event('factor')
        api.tick(12)
        api.log.event('factor-done')
    doc=api.read()
    one=doc['segments'][0]
    assert one['status']=='complete' and one['active_ms']==52400
    assert sum(s['ms'] for s in one['timers'].values())==52400
    assert one['timers']['capture.prepare']['ms']==100
    assert one['timers']['capture.adb']['cpu_ms']==75
    assert one['turns']['1']['ms']==1000 and one['turns']['2']['ms']==400
    assert one['after_input']['confirm-race']['ms']==1000
    assert one['phases']['skills']['ms']==38000 and one['timers']['factors']['ms']==12000
    assert 'PRIVATE' not in str(doc)


def test_resume_excludes_time_away_and_keeps_prior_segment(api):
    t=api.t
    with pytest.raises(api.d.Hold,match='paused'):
        with t.profile(api.log):
            with t.measure('ocr.screen'):
                api.tick(2)
                raise api.d.Hold('paused')
    api.tick(86400)
    with t.profile(api.log,resume=True) as run:
        run.switch('career',34)
        api.tick(3)
    doc=api.read()
    assert doc['active_ms']==5000
    assert [s['status'] for s in doc['segments']]==['paused','complete']
    assert doc['segments'][1]['turns']['35']['ms']==3000
    assert t._active.get() is None


def test_no_extra_frame_or_command_on_fallback(api,monkeypatch,tmp_path):
    d=api.d.Device.__new__(api.d.Device)
    d.adb=tmp_path/'adb.exe'
    d.serial='emulator-1234'
    d.log=api.log
    d.raw=False
    frame=np.full((1280,720,3),42,np.uint8)
    native=Mock(side_effect=[frame,None])
    d._read_native_frame=native
    d.capture_backend='mumu-ipc'
    png=cv2.imencode('.png',frame)[1].tobytes()
    def call(argv,**kw):
        api.tick(.02)
        return SimpleNamespace(returncode=0,stdout=png)
    child=Mock(side_effect=call)
    monkeypatch.setattr(api.d.subprocess,'run',child)
    with api.t.profile(api.log):
        assert d._grab_raw_frame() is frame
        assert np.array_equal(d._grab_raw_frame(),frame)
        d._run('shell','dumpsys','window')
        d._run('shell','input','tap',111,222)
    segment=api.read()['segments'][0]
    assert native.call_count==2 and child.call_count==3
    assert segment['counters']==dict(native_frames=1,adb_frames=1,native_fallbacks=1)
    for part in ('capture.adb','adb.foreground','adb.input'):
        assert segment['timers'][part]['calls']==1 and segment['timers'][part]['ms']==20
    assert 'emulator-1234' not in str(segment)


def test_diagnostics_io_failure_never_masks_the_real_result(api,monkeypatch):
    monkeypatch.setattr(api.t._Run,'write',Mock(side_effect=PermissionError))
    with api.t.profile(api.log):
        api.log.event('skill-session')
    with pytest.raises(api.d.Hold,match='real error'):
        with api.t.profile(api.log):
            raise api.d.Hold('real error')
    assert api.t._active.get() is None


def test_fresh_round_is_independent_and_percentiles_are_per_operation(api):
    for n in (4,20):
        with api.t.profile(api.log):
            for i in range(1,n+1):
                with api.t.measure('ocr.screen'):
                    api.tick(i*.001)
    doc=api.read()
    assert len(doc['segments'])==1
    row=doc['segments'][0]['timers']['ocr.screen']
    assert row['calls']==20 and row['p95_ms']==19 and row['max_ms']==20
