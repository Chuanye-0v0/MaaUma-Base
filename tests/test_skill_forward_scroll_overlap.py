"""Shorter held overlap gestures without breaking older capture manifests."""
from __future__ import annotations

import hashlib
import importlib
import subprocess
import time
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def backend(request, monkeypatch):
    """Use the actual Base or bridge module graph (including ADB shim)."""
    package_path = ROOT / request.param
    # All inputs in these tests go through Mock, never through an emulator.
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:1')
    saved_path = list(sys.path)
    def owned(name):
        return (name.split('.')[0] in {'core', 'scripts', 'desktop', 'config'}
                or name.startswith('_main_core_'))
    saved_modules = {name: module for name, module in sys.modules.items() if owned(name)}
    for name in list(saved_modules):
        sys.modules.pop(name, None)
    sys.path.insert(0, str(package_path))
    try:
        yield SimpleNamespace(
            scroll=importlib.import_module('core.skill_scroll'),
            purchase=importlib.import_module('core.autonomous_training.purchase'),
            planner=importlib.import_module('scripts.plan_fresh_skill_acquisition'),
            adb=importlib.import_module('core.adb'),
            public=importlib.import_module('desktop.umaa_public_context'),
        )
    finally:
        for name in list(sys.modules):
            if owned(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path


def test_default_and_legacy_held_gesture(backend):
    s = backend.scroll
    assert s.SKILL_OVERLAP_TRAVEL_PX == 360
    assert s.MAX_SKILL_OVERLAP_TRAVEL_PX == 490
    assert s.MAX_SKILL_OVERLAP_SHIFT == 378
    assert s.SKILL_OVERLAP_SWIPE['start'] == [360, 860]
    assert s.SKILL_OVERLAP_SWIPE['end'] == [360, 500]
    assert s.LEGACY_SKILL_OVERLAP_SWIPE['end'] == [360, 490]
    assert s.skill_overlap_profile_for_points([360, 980], [360, 520]) == s.LEGACY_SKILL_OVERLAP_SWIPE_460
    assert s.skill_overlap_profile_for_points([360, 860], [360, 500]) == s.SKILL_OVERLAP_SWIPE
    assert s.skill_overlap_profile_for_points([360, 980], [360, 490]) == s.LEGACY_SKILL_OVERLAP_SWIPE
    assert s.skill_overlap_profile_for_points([360, 980], [360, 500]) is None
    assert tuple(s.SKILL_OVERLAP_SWIPE[k] for k in ('duration_ms', 'hold_ms', 'start_nudge_px', 'release_settle_ms')) == (120, 240, 12, 60)
    command = s.skill_overlap_shell()
    assert 'motionevent DOWN 360 860' in command
    assert 'motionevent UP 360 500' in command
    assert command.count('sleep 0.020') == 6 and 'sleep 0.240' in command and 'sleep 0.060' in command
    assert 'motionevent UP 360 370' in s.skill_overlap_shell(travel_px=490)
    assert 'motionevent UP 360 820' in s.skill_overlap_shell(travel_px=40)
    assert 'motionevent DOWN 360 500' in s.skill_overlap_shell(reverse=True, travel_px=490)
    assert 'motionevent UP 360 940' in s.skill_overlap_shell(reverse=True, travel_px=490)
    assert 'motionevent UP 360 512' in s.skill_overlap_shell(reverse=True, travel_px=12)
    with pytest.raises(ValueError, match='skill_overlap_gesture_invalid'):
        s.skill_overlap_shell(reverse=True, travel_px=491)
    with pytest.raises(ValueError, match='skill_overlap_gesture_invalid'):
        s.skill_overlap_shell(reverse=False, travel_px=46)


def test_old_and_new_capture_manifests_keep_measured_reverse_shifts(backend, tmp_path):
    page_evidence, expected = [], []
    for index in range(2):
        path = tmp_path / f'page_{index:02d}.png'
        body = f'synthetic-readback-{index}'.encode()
        path.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        page_evidence.append({'path': str(path), 'raw_sha256': sha})
        expected.append({'name': path.name, 'sha256': sha})
    binding = {'captured_at_unix_ms': 100, 'expires_at_unix_ms': 200, 'page_hashes': expected}
    for profile, shift in ((backend.scroll.SKILL_OVERLAP_SWIPE, 375), (backend.scroll.LEGACY_SKILL_OVERLAP_SWIPE, 401)):
        manifest = {'schema_version': 'uma.skill_acquisition_capture.v1', 'captured_page_count': 2,
                    'captured_at_unix_ms': 100, 'expires_at_unix_ms': 200,
                    'swipe_profile': profile, 'page_evidence': page_evidence,
                    'overlap_evidence': [{'page_index': 1, 'verified': True, 'shift': shift}]}
        assert backend.purchase._validate_capture_manifest(manifest, binding) == 'row-overlap-hold'
        assert backend.planner._harvest_reverse_shifts(manifest, None) == [shift]
        with pytest.raises(ValueError, match='capture_manifest_overlap_unverified'):
            backend.purchase._validate_capture_manifest({**manifest, 'overlap_evidence': []}, binding)
        with pytest.raises(ValueError, match='harvest_reverse_overlap_unverified'):
            backend.planner._harvest_reverse_shifts({**manifest, 'overlap_evidence': []}, None)
        with pytest.raises(ValueError, match='capture_manifest_swipe_profile_invalid'):
            backend.purchase._validate_capture_manifest({**manifest, 'swipe_profile': {**profile, 'hold_ms': 0}}, binding)


def test_transport_defaults_use_shared_shorter_gesture(backend):
    endpoint = backend.public.endpoint()
    dev = SimpleNamespace(endpoint=endpoint, command=Mock())
    facade = backend.purchase.ExplicitDeviceTransportFacade(dev, expected_endpoint=endpoint)
    assert facade.swipe_skill_overlap()
    assert 'motionevent UP 360 500' in dev.command.call_args.args[-1]
    assert facade.swipe_skill_overlap(reverse=True, travel_px=490)
    assert 'motionevent UP 360 940' in dev.command.call_args.args[-1]
    adb = SimpleNamespace(address=endpoint, _skill_scroll_endpoint=endpoint, _run=Mock(return_value=(None, True)))
    assert backend.adb.ADB.swipe_skill_overlap(adb)
    assert 'motionevent UP 360 500' in adb._run.call_args.args[-1]
    assert backend.adb.ADB.swipe_skill_overlap(adb, reverse=True, travel_px=490)
    assert 'motionevent UP 360 940' in adb._run.call_args.args[-1]


def test_explicit_nudge_uses_slow_android_swipe_and_checks_failure(backend):
    endpoint=backend.public.endpoint()
    device=SimpleNamespace(endpoint=endpoint,command=Mock(return_value=b''))
    facade=backend.purchase.ExplicitDeviceTransportFacade(device,expected_endpoint=endpoint)
    for reverse,t,y0,y1,ms in [(True,41,560,601,600),(False,140,900,760,840)]:
        assert facade.swipe_skill_nudge(reverse=reverse,travel_px=t)
        device.command.assert_called_with('-s',endpoint,'shell','input','swipe','360',str(y0),'360',str(y1),str(ms))
    device.command.return_value=b'Error: Unknown command'
    assert not facade.swipe_skill_nudge(travel_px=45)
    with pytest.raises(ValueError):
        facade.swipe_skill_nudge(travel_px=221)
    assert device.command.call_count==3


def test_nudge_binds_hashed_review_keys_and_measures_neighbors(backend,tmp_path):
    import numpy as np
    import cv2
    mod=importlib.import_module('scripts.ug_parent_skill_purchase_batch')
    folder=tmp_path/'prepare/capture'
    folder.mkdir(parents=True)
    rng=np.random.default_rng(445)
    def page():
        im=np.full((1280,720,3),255,np.uint8)
        im[475:956,145:464]=rng.integers(0,255,(481,319,3),dtype=np.uint8)
        return im
    def save(i,im):
        path=folder/f'page_{i:02d}.png'
        path.write_bytes(cv2.imencode('.png',im)[1].tobytes())
        return str(path)
    path=save(5,page())
    above,below=page(),page()
    save(3,above)
    save(7,below)
    review={'reviewed_rows':{'a1b2':dict(item_id='x',source_binding={'source_page':path})}}
    a=mod._LiveBatchAdapter(adb=Mock(),session=Mock(),review=review,
        screenshot_dir=tmp_path/'selection/live_capture',checkpoint=tmp_path/'checkpoint.json')
    assert a._active_page_template(('x',)) is not None
    assert a._active_page_template(('a1b2',)) is None
    assert a._active_page_template(('missing',)) is None
    for current,expected in ((above,548),(below,-548)):
        assert a._nearby_page_offset(path,current)==expected
    assert a._nearby_page_offset(path,page()) is None
    a._reverse_shifts=[220]*9
    assert a._nearby_page_offset(path,below)==-440
    assert a._nearby_page_offset(str(tmp_path/'page_05.png'),below) is None


def test_forward_nudges_remeasure_and_stop_on_no_motion_or_pt_change(backend,tmp_path,monkeypatch):
    mod=importlib.import_module('scripts.ug_parent_skill_purchase_batch')
    monkeypatch.setattr(mod.time,'sleep',lambda _:None)
    for offsets,pt,count in [([510,380,220,80,4],223,4),([100,100],223,1),([100],222,0),
                             ([1500,1300,1100,900,700,500,300,100],223,7)]:
        a=mod._LiveBatchAdapter(adb=Mock(),session=Mock(),review={},
            screenshot_dir=tmp_path/'selection/live_capture',checkpoint=tmp_path/'checkpoint.json')
        a._reviewed_page_template=Mock(return_value=object())
        a._capture_raw_frame=Mock(side_effect=[(i,x) for i,x in enumerate(offsets)])
        a._measured_nudge_against=Mock(side_effect=offsets)
        a.session.capture.return_value=dict(fresh=True,page_kind='skill_acquisition',currency_scope='skill_points_only',
                                            dangerous_resource_flags=[],current_skill_points=pt)
        a.adb.swipe_skill_nudge.return_value=True
        assert a.align_reviewed_page(items=[{'action_id':'x'}],expected_points=223)==count
        assert a.adb.swipe_skill_nudge.call_count==count
        assert a._reverse_pending_frame==(len(offsets)-1,offsets[-1])
        a.adb.tap.assert_not_called()


@pytest.mark.parametrize('case',[
    'advanced','delayed','static','backwards','overshoot','unsettled','points','missing_pt',
    'cart','unknown_cart','nudge_only','other_page','other_device','stale','bad_hash','operator_stop','other_exit','acknowledged',
])
def test_forward_scroll_transport_readback(backend, tmp_path, monkeypatch, case):
    import cv2
    import numpy as np
    live = importlib.import_module('core.autonomous_training.live')
    perf = importlib.import_module('core.skill_ocr_performance')
    monkeypatch.setattr(perf, 'active_harvest_ocr', lambda: {})
    dev = object.__new__(live.AutonomousDevice)
    dev.endpoint = backend.public.endpoint()
    dev.output_dir = tmp_path
    dev.context = {'mode': 'harvest', 'harvest_active': True}
    action = 'scroll_skill_overlap'
    stop = SimpleNamespace(is_set=lambda:False, wait=lambda _:case=='operator_stop')
    # Fixed ink on a long synthetic list. Positive travel moves rows up.
    data = np.random.default_rng(29).integers(0, 256, (1200, 320), dtype=np.uint8)
    def encoded(shift):
        image = np.full((1280,720,3),245,dtype=np.uint8)
        image[468:956,145:465] = data[200+shift:688+shift,:,None]
        return cv2.imencode('.png', image)[1].tobytes()
    seq = []
    def sample(shift):
        raw = encoded(shift)
        path = tmp_path/f'{len(seq)}.png'
        path.write_bytes(raw)
        now = int(time.time()*1000)
        obs = dict(page='skills', endpoint=dev.endpoint, skill_list_navigation_verified=True,
                   current_skill_points=3945, skill_list_at_bottom=False, skill_list_at_top=False,
                   skill_cart_disabled=True, frame_sha256=hashlib.sha256(raw).hexdigest(),
                   screenshot_path=str(path), captured_at_unix_ms=now, expires_at_unix_ms=now+30000,
                   captured_monotonic=time.monotonic(),
                   actions={action:dict(gesture='swipe',point=[360,860],end=[360,500])})
        seq.append(obs)
        return obs
    dev._last_scroll_observation = sample(0)
    def read(**kwargs):
        assert kwargs['skill_scroll_only']
        shift = {'static':0, 'backwards':-100, 'overshoot':420, 'nudge_only':12, 'unsettled':80*len(seq),
                 'delayed':0 if len(seq)==1 else 291}.get(case,291)
        obs = sample(shift)
        if case=='points':obs['current_skill_points']-=1
        if case=='missing_pt':obs['current_skill_points']=None
        if case=='cart':obs['skill_cart_disabled']=False
        if case=='unknown_cart':obs.pop('skill_cart_disabled')
        if case=='other_page':obs['page']='skill_confirmation'
        if case=='other_device':obs['endpoint']='other'
        if case=='stale':obs['captured_monotonic']=seq[0]['captured_monotonic']
        if case=='bad_hash':obs['frame_sha256']='0'*64
        return obs
    dev.capture = Mock(side_effect=read)
    dev.command = Mock(return_value=b'')
    if case!='acknowledged':
        dev.command.side_effect = subprocess.CalledProcessError(1 if case=='other_exit' else 255, 'offline')
    if case in ('advanced','delayed','acknowledged'):
        result = dev.step(action, stop)
        assert result['observation']==seq[-1] and result['execution_status']=='executed'
        if case=='acknowledged':
            assert 'scroll_reconciliation' not in result and len(seq)==2
        else:
            proof = result['scroll_reconciliation']
            assert proof['exit_code']==255 and proof['reads']==(3 if case=='delayed' else 2)
            assert proof['verified_frame_sha256']==seq[-1]['frame_sha256']
            assert proof['overlap']['verified'] and abs(proof['overlap']['shift']-291)<=2
    else:
        if case=='other_exit':
            with pytest.raises(subprocess.CalledProcessError):
                dev.step(action,stop)
            dev.capture.assert_not_called()
        else:
            reason = 'operator_stop' if case=='operator_stop' else 'skill_scroll_unverified_after_adb_255'
            with pytest.raises(RuntimeError,match=reason):
                dev.step(action,stop)
        assert dev.last_action_outcome['execution_status']=='uncertain'
        assert dev._last_scroll_observation is None
    dev.command.assert_called_once_with('-s',dev.endpoint,'shell',backend.scroll.skill_overlap_shell())
    assert dev.last_action_outcome['input_attempts']==1
    assert dev.last_action_outcome['acknowledged_inputs']==int(case=='acknowledged')
    assert len(seq)<=4


def _partial_adapter(backend, tmp_path, monkeypatch, shifts, *, profile=None, transport='held', result='ok'):
    import numpy as np
    module = importlib.import_module('scripts.ug_parent_skill_purchase_batch')
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    profile = profile or backend.scroll.SKILL_OVERLAP_SWIPE['name']
    # Same printed rows move across the viewport; footer animation is independent.
    ink = np.random.default_rng(44).integers(0, 256, (950, 320), dtype=np.uint8)
    images = []
    for index, shift in enumerate([0, *shifts]):
        if shift is None:
            images.append(None)
            continue
        im = np.full((1280, 720, 3), 245, dtype=np.uint8)
        im[468:956, 145:465] = ink[100+shift:588+shift,:,None]
        im[963:1029, :] = index * 20
        images.append(im)
    adb = SimpleNamespace(screenshot=Mock(side_effect=images), swipe=Mock(return_value=True),
                          tap=Mock(side_effect=AssertionError("unexpected input")))
    if transport != 'fallback':
        adb.swipe_skill_nudge = Mock(return_value=transport == 'held')

    partial = dict(fresh=True, rows=[], selected_item_ids=[], current_skill_points=2523,
                   target_candidates=[dict(item_id='gold', reason='row_partially_visible_bottom')])
    row = dict(item_id='gold', plus_control={'x':660,'y':603}, observed_final_cost=255)
    full = dict(fresh=result!='stale', rows=[row], current_skill_points=2523, selected_item_ids=[])
    if result=='partial':
        full=partial
    if result=='wrong':
        row['item_id']='other'
    first = full if result=='visible' else partial
    session=SimpleNamespace(capture=Mock(side_effect=[first,full]))
    adapter=module._LiveBatchAdapter(adb=adb, session=session, review={}, screenshot_dir=tmp_path,
                                    checkpoint=tmp_path/'checkpoint.json', swipe_profile=profile)
    return adapter


@pytest.mark.parametrize('shifts',[(110,110), (298,339,339), (290,330,330), (112,116)])
def test_clipped_overlap_uses_held_nudge_and_binds_latest_stable_frame(backend,tmp_path,monkeypatch,shifts):
    adapter=_partial_adapter(backend,tmp_path,monkeypatch,shifts)
    result=adapter.capture_page(('gold',))
    adapter.adb.swipe_skill_nudge.assert_called_once_with(reverse=False,travel_px=140)
    adapter.adb.swipe.assert_not_called()
    assert adapter.alignment_swipe_count==1
    assert adapter.adb.screenshot.call_count==1+len(shifts)
    assert adapter.session.capture.call_count==2  # Intermediate probes have no OCR.
    assert adapter.session.capture.call_args.args[0]==tmp_path/f'batch_{len(shifts)+1:03d}.png'
    assert adapter._reverse_pending_frame is None
    assert result['rows'][0]['plus_control']=={'x':660,'y':603}
    adapter.adb.tap.assert_not_called()


@pytest.mark.parametrize('shifts,transport,result,error',[
    ((0,0),'held','partial','partial target not fully revealed'),
    ((100,141,182,223),'held','ok','skill_reveal_still_moving'),
    ((110,None),'held','ok','adb_screenshot_failed'),
    ((110,110),'held','stale','partial target not fully revealed'),
    ((110,110),'held','wrong','partial target not fully revealed'),
    ((),'failed','ok','skill_nudge_swipe_failed'),
])
def test_clipped_overlap_fails_without_stable_verified_target(backend,tmp_path,monkeypatch,
                                                               shifts,transport,result,error):
    adapter=_partial_adapter(backend,tmp_path,monkeypatch,shifts,transport=transport,result=result)
    with pytest.raises((ValueError,RuntimeError),match=error):
        adapter.capture_page(('gold',))
    adapter.adb.swipe_skill_nudge.assert_called_once_with(reverse=False,travel_px=140)
    adapter.adb.swipe.assert_not_called()
    adapter.adb.tap.assert_not_called()
    assert adapter._reverse_pending_frame is None
    assert adapter.adb.screenshot.call_count==1+len(shifts)
    assert adapter.session.capture.call_count==(2 if result!='ok' else 1)


def test_clipped_legacy_transport_waits_for_stable_rows_without_held_control(backend,tmp_path,monkeypatch):
    adapter=_partial_adapter(backend,tmp_path,monkeypatch,(290,330,330),transport='fallback')
    assert adapter.capture_page(('gold',))['rows']
    adapter.adb.swipe.assert_called_once_with(360,860,360,720,duration_ms=600,scaled=False)
    assert adapter.session.capture.call_args.args[0]==tmp_path/'batch_004.png'
    assert adapter.session.capture.call_count==2


@pytest.mark.parametrize('profile,result,extra',[('full-page','ok',1),('reveal-bottom','ok',1),
                                                  (None,'visible',0)])
def test_unchanged_reveal_profiles_and_visible_rows(backend,tmp_path,monkeypatch,profile,result,extra):
    adapter=_partial_adapter(backend,tmp_path,monkeypatch,(110,),profile=profile,result=result)
    assert adapter.capture_page(('gold',))['rows']
    adapter.adb.swipe_skill_nudge.assert_not_called()
    assert adapter.adb.swipe.call_count==extra
    assert adapter.adb.screenshot.call_count==adapter.session.capture.call_count==1+extra
    adapter.adb.tap.assert_not_called()
