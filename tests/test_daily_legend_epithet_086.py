"""Regression tests for T-20261218-004: epithet row on details page and retryable details stop."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
ENDPOINT = '127.0.0.1:5555'


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def selected_backend(request, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(REPO / request.param):
        yield


def _blank_portrait() -> bytes:
    ok, buf = cv2.imencode('.png', np.full((1280, 720, 3), 240, dtype=np.uint8))
    assert ok
    return buf.tobytes()


def _hishi_akebono_tokens(
    *,
    info_bottom: int = 521,
    epithet_y: int = 546,
    opponent: str = '菱曙',
    opponent_bbox: list[int] | None = None,
) -> list[dict]:
    return [
        {'text': '赛事详情', 'confidence': 0.99, 'bbox': [296, 50, 425, 83]},
        {'text': '特殊', 'confidence': 0.99, 'bbox': [43, 109, 102, 141]},
        {'text': '传奇赛事', 'confidence': 0.99, 'bbox': [320, 159, 403, 185]},
        {'text': '短途者锦标赛', 'confidence': 0.99, 'bbox': [219, 230, 498, 273]},
        {'text': '困难', 'confidence': 0.99, 'bbox': [324, 280, 399, 320]},
        {'text': '中山草地1200米（短距离）顺·外', 'confidence': 0.99, 'bbox': [45, 398, 438, 426]},
        {'text': '参赛人数16人', 'confidence': 0.99, 'bbox': [53, 441, 213, 467]},
        {'text': '传奇优俊少女信息', 'confidence': 0.99, 'bbox': [37, 499, 182, info_bottom]},
        {'text': 'B+', 'confidence': 0.99, 'bbox': [86, 529, 130, 560]},
        {'text': '超大型优俊少女', 'confidence': 0.99, 'bbox': [203, epithet_y, 351, epithet_y + 24]},
        {'text': opponent, 'confidence': 0.99, 'bbox': opponent_bbox or [160, 581, 211, 607]},
        {'text': '主要奖励', 'confidence': 0.99, 'bbox': [35, 662, 112, 686]},
        {'text': '取消', 'confidence': 0.99, 'bbox': [163, 1166, 241, 1201]},
        {'text': '参赛！', 'confidence': 0.99, 'bbox': [472, 1166, 551, 1201]},
    ]


def test_hishi_akebono_details_ignores_epithet_and_binds_opponent(selected_backend, tmp_path):
    from core.daily_legend.catalog import opponent
    from core.daily_legend.live import DailyLegendDevice
    from core.legend_race.observer import observe
    from core.observation_timing import action_kind

    raw = _blank_portrait()
    tokens = _hishi_akebono_tokens()
    obs = observe(raw, tokens, navigation=True, daily=True)
    assert obs['page'] == 'details'
    assert obs.get('event') == {'course': '短途者锦标赛', 'opponent': '菱曙'}
    assert 'open_selection' in obs['actions']
    assert 'cancel_details' in obs['actions']
    assert observe(raw, tokens, navigation=False, daily=True)['actions'] == {}
    assert action_kind({'page': 'details'}, 'cancel_details') == 'navigation'
    assert action_kind({'page': 'legend'}, 'back_to_opponents') == 'navigation'

    non_catalog_tokens = _hishi_akebono_tokens(
        opponent='新限时传奇角色',
        opponent_bbox=[160, 581, 270, 607],
    )
    obs_limited = observe(raw, non_catalog_tokens, navigation=True, daily=False)
    assert obs_limited['page'] == 'details'
    assert obs_limited.get('event') == {'course': '短途者锦标赛', 'opponent': '新限时传奇角色'}

    def _device(number):
        device = DailyLegendDevice.__new__(DailyLegendDevice)
        device.endpoint = ENDPOINT
        device.output_dir = tmp_path / f'opp_{number}'
        device.output_dir.mkdir()
        device.target = opponent(number)
        device.target_verified = True
        device.event = obs['event']
        device.horse = None
        return device

    obs_with_endpoint = {**obs, 'endpoint': ENDPOINT}
    device_match = _device(42)
    assert device_match.authorize('open_selection', obs_with_endpoint, obs_with_endpoint) == obs['actions']['open_selection']

    device_mismatch = _device(19)
    with pytest.raises(RuntimeError, match='^daily_legend_opponent_not_verified$'):
        device_mismatch.authorize('open_selection', obs_with_endpoint, obs_with_endpoint)


def test_daily_details_catalog_fallback_handles_vertical_bbox_jitter_safely(selected_backend):
    from core.legend_race.observer import observe

    raw = _blank_portrait()
    obs_shifted_heading = observe(raw, _hishi_akebono_tokens(info_bottom=536), navigation=True, daily=True)
    assert obs_shifted_heading.get('event') == {'course': '短途者锦标赛', 'opponent': '菱曙'}

    obs_shifted_epithet = observe(raw, _hishi_akebono_tokens(epithet_y=570), navigation=True, daily=True)
    assert obs_shifted_epithet.get('event') == {'course': '短途者锦标赛', 'opponent': '菱曙'}

    ambiguous_tokens = _hishi_akebono_tokens() + [
        {'text': '富士奇石', 'confidence': 0.99, 'bbox': [160, 610, 258, 636]},
    ]
    obs_ambiguous = observe(raw, ambiguous_tokens, navigation=True, daily=True)
    assert obs_ambiguous['page'] == 'details'
    assert 'event' not in obs_ambiguous


def test_daily_legend_details_stop_without_submission_is_retryable(selected_backend, tmp_path):
    from desktop import mfa_backend

    receipt = {
        'action_id': 'open_details',
        'source_frame_sha256': 'a' * 64,
        'observation': {'endpoint': ENDPOINT},
    }
    (tmp_path / '1000-receipt.json').write_text(json.dumps(receipt), encoding='utf8')
    result = {
        'ok': False,
        'pending': False,
        'completed_races': 0,
        'races': [],
        'device_actions': 1,
        'last_observation': {'endpoint': ENDPOINT, 'page': 'details'},
    }
    assert mfa_backend.retryable_failure('daily_legend', result, tmp_path, ENDPOINT) is True

    # A retry from details first closes that modal, then reselects the rival.
    # A second stop before entry is still non-consuming.
    for tick, action in enumerate(('cancel_details', 'back_to_opponents', 'choose_opponent', 'open_details'), 1001):
        payload = {**receipt, 'action_id': action}
        (tmp_path / f'{tick}-receipt.json').write_text(json.dumps(payload), encoding='utf8')
    result['device_actions'] = 5
    assert mfa_backend.retryable_failure('daily_legend', result, tmp_path, ENDPOINT) is True

    (tmp_path / 'confirm_selected-submitted.json').write_text(
        json.dumps({'action_id': 'confirm_selected'}),
        encoding='utf8',
    )
    assert mfa_backend.retryable_failure('daily_legend', result, tmp_path, ENDPOINT) is False


def test_daily_legend_details_retry_receipt_and_runner_restart_handoff(selected_backend, tmp_path, monkeypatch):
    import hashlib
    import time
    from types import SimpleNamespace
    from core.daily_legend.catalog import opponent
    from core.daily_legend.live import DailyLegendDevice
    from core.daily_legend.runner import DailyLegendRunner
    from core.legend_race.observer import observe

    raw = _blank_portrait()
    details_obs = {**observe(raw, _hishi_akebono_tokens(), navigation=True, daily=True), 'endpoint': ENDPOINT}
    assert details_obs['page'] == 'details'
    assert 'cancel_details' in details_obs['actions']

    if (REPO / 'backend/desktop/receipts.py').is_file():
        import sys
        backend_dir = str(REPO / 'backend')
        if sys.path[0] == backend_dir:
            from desktop.receipts import receipt_text
            msg = receipt_text({
                'type': 'finished',
                'message': {
                    'ok': False,
                    'pending': False,
                    'completed_races': 0,
                    'races': [],
                    'device_actions': 1,
                    'retry_allowed': True,
                    'last_observation': details_obs,
                },
            })
            assert '可以直接点击开始重试' in msg

    class _ReachedSelection(BaseException):
        pass

    def _make_frame(page, actions, **extra):
        payload = {
            'page': page,
            'endpoint': ENDPOINT,
            'actions': {k: {'point': list(v)} for k, v in actions.items()},
            'captured_monotonic': time.monotonic(),
            **extra,
        }
        return payload

    legend_frame = _make_frame(
        'legend',
        {'back_to_opponents': (75, 1075), 'open_details': (360, 700)},
        tickets=1,
    )
    list_frame = _make_frame(
        'daily_legend_list',
        {'choose_opponent': (360, 700)},
        tickets=1,
        listing={
            'target': opponent(42),
            'found': {'number': 42, 'column': 2, 'art_y': 640},
            'action': {'point': [360, 700]},
        },
    )

    class _ScriptedDevice(DailyLegendDevice):
        def __init__(self, out_dir, number, sequence):
            self.endpoint = ENDPOINT
            self.output_dir = out_dir
            self.output_dir.mkdir(parents=True, exist_ok=True)
            self.target = opponent(number)
            self.target_verified = False
            self.horse = None
            self.event = None
            self.ocr = lambda *_: ([], None)
            self._seq = iter(sequence)
            self.taps = []
            self._counter = 0

        def capture(self, *, navigation=True):
            obs = dict(next(self._seq))
            self._counter += 1
            obs['captured_monotonic'] = time.monotonic()
            obs['frame_sha256'] = hashlib.sha256(f'frame-{self._counter}'.encode()).hexdigest()
            path = self.output_dir / f'{1000 + self._counter}.png'
            path.write_bytes(b'png')
            obs['screenshot_path'] = str(path)
            path.with_suffix('.json').write_text(json.dumps(obs, ensure_ascii=False), encoding='utf8')
            return obs

        def command(self, *args):
            self.taps.append(args)
            if len(self.taps) >= 5:
                raise _ReachedSelection()
            return b''

    stop = SimpleNamespace(is_set=lambda: False, wait=lambda _: False)
    monkeypatch.setattr(time, 'monotonic', lambda: 100.0)

    wrong_obs = {**observe(raw, _hishi_akebono_tokens(opponent='富士奇石'), navigation=True, daily=True), 'endpoint': ENDPOINT}
    seq = [
        wrong_obs,                  # _prepare_run initial capture on unverified details
        wrong_obs, legend_frame,    # cancel_details before/after
        legend_frame, list_frame,   # back_to_opponents before/after
        list_frame,                 # _wait_list_ready stability read
        list_frame, legend_frame,   # choose_opponent before/after
        legend_frame, details_obs,  # open_details before/after
        details_obs,                # LegendSelectionRunner._run initial capture
        details_obs,                # open_selection before -> raises _ReachedSelection on command()
    ]
    dev = _ScriptedDevice(tmp_path / 'restart' / 'run', 42, seq)
    runner = DailyLegendRunner(dev, lambda _: None, stop)
    with pytest.raises(_ReachedSelection):
        runner.run()

    receipts = [
        json.loads(p.read_text(encoding='utf8'))['action_id']
        for p in sorted((tmp_path / 'restart' / 'run').rglob('*-receipt.json'))
    ]
    assert receipts == ['cancel_details', 'back_to_opponents', 'choose_opponent', 'open_details']
    assert dev.target_verified is True
    assert runner.remaining == 1
    assert runner.event == {'course': '短途者锦标赛', 'opponent': '菱曙'}

    wrong_seq = [
        list_frame,               # _prepare_run initial capture
        list_frame,               # _wait_list_ready stability read
        list_frame, legend_frame, # choose_opponent before/after
        legend_frame, wrong_obs,  # open_details before/after -> wrong opponent on post-selection details
    ]
    wrong_dev = _ScriptedDevice(tmp_path / 'wrong' / 'run', 42, wrong_seq)
    wrong_res = DailyLegendRunner(wrong_dev, lambda _: None, stop).run()
    assert wrong_res['ok'] is False
    assert wrong_res['reason'] == 'daily_legend_wrong_opponent'
    wrong_receipts = [
        json.loads(p.read_text(encoding='utf8'))['action_id']
        for p in sorted((tmp_path / 'wrong' / 'run').rglob('*-receipt.json'))
    ]
    assert wrong_receipts == ['choose_opponent', 'open_details']
