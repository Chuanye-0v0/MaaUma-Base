"""Offline regression tests in maauma-unified-dev for Items 5 and 6."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACER_BE = REPO_ROOT / 'pacer' / 'backend'
if str(PACER_BE) not in sys.path:
    sys.path.insert(0, str(PACER_BE))

from core.auto_trainer import ordinary_trainee_selection as ots  # noqa: E402
from core.autonomous_training import plant_support  # noqa: E402


def test_item5_ordinary_trainee_selection_devnull_and_outfit_strip(tmp_path, monkeypatch):
    seen_run = {}

    def _fake_run(cmd, **kwargs):
        seen_run['cmd'] = cmd
        seen_run['kwargs'] = kwargs
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({'selected_variant': 'variant_a', 'signature': 'sig1'}),
        )

    monkeypatch.setattr(ots.subprocess, 'run', _fake_run)
    img_path = tmp_path / 'frame.png'
    img_path.write_bytes(b'png')
    selector = ots.OrdinaryTraineeSelection('variant_b', tmp_path)
    out = selector.observe(img_path, [{'text': '小栗帽', 'bbox': [100, 414, 220, 444]}])
    assert out['selected_variant'] == 'variant_a'
    assert seen_run['kwargs'].get('stdin') == subprocess.DEVNULL

    # When 小栗帽 is at y=414 without a bracketed outfit token in y=375..415, strip OCR must run.
    observed_calls = []
    strip_ocr_calls = []

    def _fake_observe(_source, toks):
        observed_calls.append(toks)
        has_outfit = any('[' in t['text'] for t in toks)
        return {'selected_variant': 'variant_b' if has_outfit else 'variant_a', 'signature': 'sig'}

    monkeypatch.setattr(selector, 'observe', _fake_observe)
    # Force self.observer == self.observe check to hold by patching bound method?
    # Note: analyze checks `self.observer == self.observe`; rebind selector.observer cleanly:
    selector.observer = selector.observe

    import core.auto_trainer.cut_condition_probe as probe
    monkeypatch.setattr(
        probe,
        'ocr_tokens',
        lambda _crop: strip_ocr_calls.append(True) or [{'text': '[星光跃动]', 'bbox': [20, 4, 180, 34]}],
    )
    monkeypatch.setattr(ots, 'button_boxes', lambda _img: {})
    monkeypatch.setattr(ots, 'visible_control', lambda _toks, _boxes, _labels: (500, 1180))

    img = np.zeros((1280, 720, 3), dtype=np.uint8)
    img[382:422, 30:380] = (np.arange(350, dtype=np.uint8) % 200)[None, :, None]  # std >= 5.0
    base_tokens = [
        {'text': '育成优俊少女选择', 'bbox': [200, 30, 500, 70]},
        {'text': '小栗帽', 'bbox': [80, 414, 210, 444]},
    ]
    res1 = selector.analyze(img_path, img, base_tokens)
    assert len(strip_ocr_calls) == 1
    assert res1['state'] == 'continue_trainee'

    # If a bracketed outfit token already exists in y=375..415, strip OCR must be skipped.
    strip_ocr_calls.clear()
    with_outfit = [
        {'text': '育成优俊少女选择', 'bbox': [200, 30, 500, 70]},
        {'text': '[星光跃动]', 'bbox': [80, 390, 210, 412]},
        {'text': '小栗帽', 'bbox': [80, 414, 210, 444]},
    ]
    selector.analyze(img_path, img, with_outfit)
    assert len(strip_ocr_calls) == 0


def test_item6_pacer_plant_support_empty_list_refresh():
    img = np.full((1280, 720, 3), 240, dtype=np.uint8)
    img[975:1040, 620:680] = (30, 150, 240)
    tokens = [
        {'text': '选择好友协助卡', 'confidence': 0.99, 'bbox': [240, 30, 480, 70]},
        {'text': '最后登录时间', 'confidence': 0.99, 'bbox': [370, 1060, 560, 1110]},
        {'text': '无符合筛选条件的协助卡，请刷新或更改筛选条件', 'confidence': 0.99, 'bbox': [80, 420, 640, 470]},
    ]
    observed = {'page': 'unknown', 'actions': {}}
    context = {
        'mode': 'start',
        'support_options': {'borrow_card_id': 'card_x'},
        'support_filters_applied': True,
        'support_refreshes': 0,
    }
    plant_support.enrich(observed, img, tokens, context)
    assert observed['page'] == 'support_friend'
    assert observed['support_list_empty'] is True
    assert 'support_refresh' in observed['actions']
    assert plant_support.choose(observed, context) == 'support_refresh'
