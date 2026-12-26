"""Reverse selection navigation feedback, using synthetic list/transport frames."""
from contextlib import contextmanager
import hashlib
import importlib
import os
from pathlib import Path
import sys
from unittest.mock import patch

import cv2
import numpy as np
import pytest


_ROOT = Path(__file__).resolve().parents[1]
_BACKENDS = (_ROOT / 'backend', _ROOT / 'pacer/backend/bridges/skills/backend')


@contextmanager
def _backend_modules(root):
    saved_path = list(sys.path)
    packages = ('core', 'desktop', 'config', 'scripts')
    def scoped(name):
        return any(name == package or name.startswith(package + '.') for package in packages)
    saved = {name: module for name, module in sys.modules.items() if scoped(name)}
    for name in saved:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(root))
    try:
        with patch.dict(os.environ, {'UMA_PUBLIC_ENDPOINT': '127.0.0.1:16448'}):
            yield importlib.import_module('scripts.ug_parent_skill_purchase_batch'), importlib.import_module('core.skill_scroll')
    finally:
        for name in list(sys.modules):
            if scoped(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)
        sys.path[:] = saved_path


def _offset(image):
    # Synthetic camera metadata, used only by the overlap measurement mock.
    return int(image[0, 0, 0]) + 256 * int(image[0, 0, 1])


def _synthetic_measure(before, after):
    shift = _offset(after) - _offset(before)
    return {'verified': 1 <= shift <= 450, 'shift': shift}


class _Transport:
    def __init__(self, shifts):
        self.bottom = round(sum(shifts))
        self.offset = self.bottom
        self.points = 2706
        self.swipes = []
        self.captures = {}
        self.first_gain = 0.82
        self.regular_gain = 0.86
        self.fail_next_capture = False

    def screenshot(self, filename):
        if self.fail_next_capture:
            self.fail_next_capture = False
            return None
        image = np.full((1280, 720, 3), 245, dtype=np.uint8)
        image[0, 0, :2] = [self.offset % 256, self.offset // 256]
        image[0, 1, :2] = [self.points % 256, self.points // 256]
        assert cv2.imwrite(filename, image)
        self.captures[Path(filename)] = (self.offset, self.points)
        return image

    def swipe_skill_overlap(self, *, reverse=False, travel_px=460):
        # First short tail gesture follows the prior gain; regular reverse
        # gestures are faster, so blindly replaying fixed 490 drifts.
        gain = self.first_gain if not self.swipes else self.regular_gain
        self.swipes.append(('overlap', reverse, travel_px))
        distance = round(travel_px * gain)
        self.offset = min(self.bottom, max(0, self.offset + (-distance if reverse else distance)))
        return True

    def swipe_skill_nudge(self, *, reverse, travel_px):
        self.swipes.append(('nudge', reverse, travel_px))
        distance = round(travel_px * 0.86)
        self.offset = min(self.bottom, max(0, self.offset + (-distance if reverse else distance)))
        return True

    def tap(self, x, y, *, scaled):
        self.points -= 126
        return True


class _Session:
    """Assert that every OCR call refers to current, immutable screenshot bytes."""
    def __init__(self, adb):
        self.adb = adb
        self.reads = []

    def capture(self, path, *, active_item_ids, navigation_only=False):
        self.reads.append((path, active_item_ids, navigation_only))
        assert self.adb.captures[path] == (self.adb.offset, self.adb.points), 'stale frame reused across input'
        return dict(fresh=True, page_kind='skill_acquisition', screen_kind='skill_acquisition',
                    currency_scope='skill_points_only', dangerous_resource_flags=[],
                    frame_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    list_at_bottom=self.adb.offset == self.adb.bottom, list_at_top=self.adb.offset == 0,
                    current_skill_points=self.adb.points, rows=[], selected_item_ids=[], parser_manifest={})


def _adapter(mod, scroll, shifts, path):
    adb = _Transport(shifts)
    session = _Session(adb)
    adapter = mod._LiveBatchAdapter(adb=adb, session=session, review={}, screenshot_dir=path,
                                    checkpoint=path/'cp.json', swipe_profile=scroll.SKILL_OVERLAP_SWIPE['name'])
    return adapter, adb, session


@pytest.mark.parametrize('backend', _BACKENDS, ids=('base', 'bridge'))
@pytest.mark.parametrize('ordinary_shift', (397, 375), ids=('legacy490', 'current460'))
def test_reverse_feedback_regular_steps_reuse_the_latest_raw_frame(backend, ordinary_shift, tmp_path):
    with _backend_modules(backend) as (mod, scroll):
        shifts = [ordinary_shift] * 12 + [230]
        adapter, adb, session = _adapter(mod, scroll, shifts, tmp_path)
        with patch.object(mod.time, 'sleep') as sleep, patch.object(scroll, 'measure_skill_overlap', side_effect=_synthetic_measure):
            assert adapter.begin_reverse_selection(shifts, 4)
            adapter.swipe_backward()  # Original bottom-step calibration.
            assert adapter._reverse_page_index == 12
            initial_corrections = adapter.reverse_feedback_swipe_count
            initial_reads, captures = len(session.reads), len(adb.captures)
            max_drift = 0.0
            for _ in range(10):
                adapter.swipe_backward()
                max_drift = max(max_drift, abs(adapter._reverse_drift))
            assert adapter._reverse_page_index == 2
            assert abs(adb.offset - sum(shifts[:2])) <= 24
            assert max_drift <= 24
            assert len(session.reads) == initial_reads  # No added OCR on regular reverse steps.
            assert len(adb.captures) == captures + 10
            before_target = len(adb.captures)
            adapter.capture_page(('gold',))
            assert len(adb.captures) == before_target  # Ordinary selection reads the latest cached PNG.
            assert len(session.reads) == initial_reads + 1
            assert session.reads[-1][1:] == ({'gold'}, False)
            assert all(call.args == (0.08,) for call in sleep.call_args_list)
            assert adapter.reverse_feedback_swipe_count == initial_corrections
            assert any(travel < 490 for _, _, travel in adb.swipes[2:])


@pytest.mark.parametrize('backend', _BACKENDS, ids=('base', 'bridge'))
def test_reverse_missing_measurement_and_external_nudge_refresh_anchor(backend, tmp_path):
    with _backend_modules(backend) as (mod, scroll):
        shifts = [397] * 8 + [230]
        adapter, adb, session = _adapter(mod, scroll, shifts, tmp_path)
        with patch.object(mod.time, 'sleep') as sleep, patch.object(scroll, 'measure_skill_overlap', side_effect=_synthetic_measure) as measure, \
                patch.object(scroll, 'skill_list_frames_match', side_effect=lambda a, b: _offset(a) == _offset(b)):
            assert adapter.begin_reverse_selection(shifts, 4)
            adapter.swipe_backward()
            measure.side_effect = lambda *_: {'verified': False}
            reads = len(session.reads)
            adapter.swipe_backward()  # Both visual reads miss; no new hard stop.
            assert adapter._reverse_drift is None
            assert len(session.reads) == reads
            assert sum(call.args == (0.20,) for call in sleep.call_args_list) == 1
            adapter.capture_page(('gold',))
            assert len(session.reads) == reads + 1
            # Existing target recovery re-anchors from a verified unique row.
            assert adapter.observe_reverse_target_alignment(items=[{'action_id': 'gold', 'row_bbox': [30, 511, 690, 676]}],
                                                            live_rows={'gold': {'row_bbox': [30, 519, 690, 684]}})
            assert adapter._reverse_drift == 8.0
            adapter.nudge_scroll(reverse=True, travel_px=35)
            assert adapter._reverse_anchor_image is None and adapter._reverse_pending_frame is None
            assert adapter._reverse_drift is None
            measure.side_effect = _synthetic_measure
            count = len(adb.captures)
            adapter.swipe_backward()
            assert len(adb.captures) == count + 2  # Fresh pre/post anchor after external nudge.
            assert adapter._reverse_drift is None  # Do not invent an absolute position.
            adapter.capture_page(('gold',))
            adapter.tap_plus({'x': 640, 'y': 540}, 'gold')
            assert adapter._reverse_anchor_image is None and adapter._reverse_pending_frame is None
            count = len(adb.captures)
            adapter.capture_page(('gold',))
            assert len(adb.captures) == count + 1  # The pre-tap PNG cannot authorize post-tap observations.
            assert adapter._last_skill_points == 2580


@pytest.mark.parametrize('backend', _BACKENDS, ids=('base', 'bridge'))
def test_reverse_target_correction_and_physical_top_are_bounded(backend, tmp_path):
    with _backend_modules(backend) as (mod, scroll):
        shifts = [397, 397, 397, 230]
        adapter, adb, session = _adapter(mod, scroll, shifts, tmp_path)
        with patch.object(mod.time, 'sleep'), patch.object(scroll, 'measure_skill_overlap', side_effect=_synthetic_measure), \
                patch.object(scroll, 'skill_list_frames_match', side_effect=lambda a, b: _offset(a) == _offset(b)):
            assert adapter.begin_reverse_selection(shifts, 4)
            adapter.swipe_backward()
            adapter.swipe_backward()
            adapter._reverse_drift = -60.0
            n_swipes = len(adb.swipes)
            before_adjustments = adapter.reverse_feedback_swipe_count
            adapter.capture_page(('gold',))
            assert len(adb.swipes) == n_swipes + 1
            assert adb.swipes[-1][0:2] == ('nudge', True)
            assert abs(adapter._reverse_drift) <= 12
            assert adapter.reverse_feedback_swipe_count == before_adjustments+1
            # Simulate a previous navigation that actually reached the top.
            adapter._reverse_page_index = 1
            adb.offset = 0
            adapter._invalidate_reverse_frame(lost_alignment=True)
            adapter.swipe_backward()
            assert adapter._reverse_page_index == 0
            assert adapter._reverse_drift == 0.0
            assert session.reads[-1][2] is True  # Real stationary top probe, not logical-index inference.
            adapter.capture_page(('gold',))


@pytest.mark.parametrize('backend', _BACKENDS, ids=('base', 'bridge'))
@pytest.mark.parametrize('shifts', ([360, 350], [350]), ids=('overlap-tail', 'single-tail'))
def test_reverse_first_step_uses_current_360px_profile(backend, shifts, tmp_path):
    with _backend_modules(backend) as (mod, scroll):
        adapter, adb, session = _adapter(mod, scroll, shifts, tmp_path)
        adb.first_gain = adb.regular_gain = 0.735
        with patch.object(mod.time, 'sleep'), patch.object(scroll, 'measure_skill_overlap', side_effect=_synthetic_measure):
            assert adapter.begin_reverse_selection(shifts, 4)
            adapter.swipe_backward()
            # The first reverse stroke tracks the current 360 px profile,
            # shortened only when the final forward movement was partial.
            assert adb.swipes[0] == ('overlap', True, 350 if len(shifts) > 1 else 360)
            assert adapter._reverse_page_index == len(shifts) - 1
            assert abs(adb.offset - sum(shifts[:-1])) <= 16


@pytest.mark.parametrize('backend', _BACKENDS, ids=('base', 'bridge'))
def test_reverse_failed_settling_screenshot_cannot_reuse_wrong_capture_index(backend, tmp_path):
    with _backend_modules(backend) as (mod, scroll):
        shifts = [397] * 8 + [230]
        adapter, adb, session = _adapter(mod, scroll, shifts, tmp_path)
        with patch.object(mod.time, 'sleep'), patch.object(scroll, 'measure_skill_overlap', side_effect=_synthetic_measure) as measure:
            assert adapter.begin_reverse_selection(shifts, 4)
            adapter.swipe_backward()
            def missing(*_):
                adb.fail_next_capture = True
                return {'verified': False}
            measure.side_effect = missing
            adapter.swipe_backward()
            failed_index = adapter.capture_index
            assert adapter._reverse_pending_frame is None
            assert adapter._reverse_anchor_image is None
            assert not (tmp_path / f'batch_{failed_index:03d}.png').exists()
            adapter.capture_page(('gold',))
            assert adapter.capture_index == failed_index + 1
            assert session.reads[-1][0] == tmp_path / f'batch_{adapter.capture_index:03d}.png'

