"""Regression tests for transient support_deck frame after start_autonomous."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import time

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = [ROOT / 'backend', ROOT / 'pacer/backend/bridges/skills/backend']


@pytest.fixture(params=BACKENDS, ids=['daily', 'pacer'])
def live_mod(request, monkeypatch):
    with backend_imports(request.param):
        sys.path.insert(1, str(ROOT / 'pacer/backend'))
        monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:16416')
        monkeypatch.setenv('UMA_ADB_PORT', '16416')
        from core.autonomous_training import live
        yield live


@pytest.mark.parametrize('page,expected', [
    ('support_deck', True),
    ('final_confirm', True),
    ('final_autonomous', True),
    ('loading', True),
    ('unknown', True),
    ('autonomous_running', False),
    ('autonomous_start_notice', False),
    ('training_status', False),
    ('home', False),
])
@pytest.mark.parametrize('action', ['start_autonomous', 'confirm_autonomous_start'])
def test_transition_pending_for_start_actions(live_mod, action, page, expected):
    before = {'page': 'final_autonomous' if action == 'start_autonomous' else 'autonomous_start_notice', 'actions': {action: {}}}
    after = {'page': page, 'actions': {}}
    assert live_mod.transition_pending(action, before, after) is expected


def _make_fake_device(live_mod, tmp_path, captures):
    dev = live_mod.AutonomousDevice.__new__(live_mod.AutonomousDevice)
    dev.endpoint = '127.0.0.1:16416'
    dev.output_dir = tmp_path
    dev.context = {'mode': 'start'}
    dev._last_scroll_observation = None
    dev.taps = []
    idx = {'n': 0}

    def fake_capture():
        i = min(idx['n'], len(captures) - 1)
        idx['n'] += 1
        return dict(captures[i])

    def fake_command(*args):
        dev.taps.append(args)
        return b''

    dev.capture = fake_capture
    dev.command = fake_command
    return dev


def _final_autonomous_obs(captured_mono=None):
    now_ms = int(time.time() * 1000)
    return {
        'page': 'final_autonomous',
        'endpoint': '127.0.0.1:16416',
        'frame_sha256': 'a' * 64,
        'autonomous_selected': True,
        'tp_before': 50,
        'tp_after': 20,
        'tp_cost': 30,
        'captured_monotonic': time.monotonic() if captured_mono is None else captured_mono,
        'captured_at_unix_ms': now_ms,
        'expires_at_unix_ms': now_ms + 30 * 60 * 1000,
        'actions': {'start_autonomous': {'point': [360, 1080]}},
    }


def test_step_waits_past_transient_support_deck_and_taps_once(live_mod, tmp_path, monkeypatch):
    transient = {'page': 'support_deck', 'endpoint': '127.0.0.1:16416', 'frame_sha256': 'b' * 64, 'actions': {}}
    running = {'page': 'autonomous_running', 'endpoint': '127.0.0.1:16416', 'frame_sha256': 'c' * 64, 'autonomous_active': True, 'actions': {}}
    dev = _make_fake_device(live_mod, tmp_path, [_final_autonomous_obs(), transient, running])
    stop = threading.Event()
    monkeypatch.setattr(stop, 'wait', lambda _timeout: False)
    receipt = dev.step('start_autonomous', stop)
    assert len(dev.taps) == 1
    assert 'tap' in dev.taps[0]
    assert receipt['performed'] is True
    assert receipt['observation']['page'] == 'autonomous_running'
    saved = json.loads(Path(receipt['receipt_path']).read_text(encoding='utf-8'))
    assert saved['action_id'] == 'start_autonomous'
    assert saved['performed'] is True


def test_step_persistent_support_deck_taps_once_and_returns_support_deck(live_mod, tmp_path, monkeypatch):
    clock = {'t': 100.0}
    persistent = {'page': 'support_deck', 'endpoint': '127.0.0.1:16416', 'frame_sha256': 'd' * 64, 'actions': {}}
    dev = _make_fake_device(live_mod, tmp_path, [_final_autonomous_obs(captured_mono=100.0), persistent, persistent, persistent])

    def fake_monotonic():
        if dev.taps:
            clock['t'] += 10.0
        return clock['t']

    monkeypatch.setattr(live_mod.time, 'monotonic', fake_monotonic)
    stop = threading.Event()
    monkeypatch.setattr(stop, 'wait', lambda _timeout: False)
    receipt = dev.step('start_autonomous', stop)
    assert len(dev.taps) == 1
    assert receipt['performed'] is True
    assert receipt['observation']['page'] == 'support_deck'
