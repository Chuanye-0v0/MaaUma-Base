"""Shorter held overlap gestures without breaking older capture manifests."""
from __future__ import annotations

import hashlib
import importlib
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
