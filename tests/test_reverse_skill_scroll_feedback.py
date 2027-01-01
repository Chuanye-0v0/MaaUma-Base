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



@pytest.mark.parametrize('backend', _BACKENDS)
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('case', ['split', 'normal', 'unreadable', 'price', 'discount', 'drift',
                                  'ambiguous', 'post_tap', 'settling', 'unknown_error'])
def test_multi_review_recovery_never_repeats_a_selected_page(backend,reverse,case):
    """A previous 112-Pt group is verified. The next two rows no longer fit together."""
    from copy import deepcopy
    with _backend_modules(backend), patch("time.sleep"):
        from core.skill_batch_purchase import build_skill_inventory_packet, build_skill_batch_plan
        from core.skill_batch_purchase_executor import SkillBatchPurchaseExecutor
        ids=['cn:技能甲','cn:技能乙','cn:技能丙']
        prices=dict(zip(ids,(112,50,192)))
        pages=[dict(name=f"page_{i:02}.png",sha256=hashlib.sha256(str(i).encode()).hexdigest()) for i in range(2)]
        rows=[]
        for i,aid in enumerate(ids):
            page=int(reverse) if i==0 else int(not reverse)
            y=550+160*max(0,i-1)
            rows.append(dict(skill_id=aid,display_cost=prices[aid],recognition_confidence=.98,
                cost_basis='observed_final',observed_discount_percent=0,
                identity_binding=dict(status='auto_confirmed',confidence=.98,margin=.65,evidence_dimensions=4),
                source_evidence=[dict(source_page=pages[page]['name'],page_index=page,row_index=max(0,i-1),
                                      row_bbox=[30,y,690,y+152],fragment_only=False)]))
        inv=build_skill_inventory_packet(
            capture_binding=dict(schema_version='uma.skill_capture_binding.v1',turn_id='t',
                capture_sha256='a'*64,captured_at_unix_ms=1000,expires_at_unix_ms=301000,page_hashes=pages),
            planner_observation=dict(schema_version='uma.skill_planner_observation.v1',
                current_skill_pt=2642,available_skills=rows),
            planner_plan=dict(purchases=[],resource_checks=dict(uses_skill_points_only=True,
                uses_carrots=False,uses_clocks=False,uses_paid_currency=False)),
            build_context=dict(target_mode='race'))
        plan=build_skill_batch_plan(inventory=inv,selected_action_ids=ids,decision_source='local_auto',
                                    reverse_scroll_shifts=[360] if reverse else None)
        frozen=deepcopy(plan)
        taps,frames,confirmed,verified=[],[],[],[]
        class Cart:
            def begin_reverse_selection(self,*_):return True
            def rewind_to_top(self,*_):return True
            def swipe_forward(self):pass
            def swipe_backward(self):pass
            def persist_checkpoint(self,cp):
                if cp['status']=='page_verified':verified.append(cp['selected_action_ids'])
            def capture_page(self,active):
                frames.append(active)
                picked=[x for x in active if x in taps]
                if len(active)>1 and case!='normal':
                    if case=='unknown_error':
                        raise ValueError('other failure')
                    if case not in ('post_tap','settling') or (picked and (case=='post_tap' or len(frames)==4)):
                        raise ValueError('multi review target missing')
                fail=active==(ids[2],) and not picked
                spent=sum(prices[x] for x in taps)
                pt=2642-spent-int(fail and case=='drift')
                seen=[dict(item_id=aid,row_index=0,observed_final_cost=prices[aid]+int(fail and case=='price'),
                    observed_discount_percent=int(fail and case=='discount'),selected=False,plus_available=True,
                    plus_control=dict(x=600,y=710)) for aid in active if aid not in taps]
                if fail and case=='unreadable':seen=[]
                if fail and case=='ambiguous':seen=seen*2
                return dict(page_kind='skill_acquisition',screen_kind='skill_acquisition',fresh=True,
                    frame_sha256=f"{len(frames):064x}",currency_scope='skill_points_only',dangerous_resource_flags=[],
                    current_skill_points=pt,selected_item_ids=picked,rows=seen,selected_total=spent,
                    remaining_skill_points=pt,remaining_points_semantics='post_selection',
                    green_confirm_control=dict(x=360,y=1180))
            def recapture_page(self,active):
                assert len(active)==2 and len(taps)==3
                return self.capture_page(active)
            def tap_plus(self,ctrl,aid):
                assert aid not in taps
                taps.append(aid)
            def open_confirmation(self,ctrl):confirmed.append(tuple(taps))
        executor=SkillBatchPurchaseExecutor(inventory=inv,plan=plan,adapter=Cart(),mode='live',execute=True,
            safety_token='UG_PARENT_SKILL_BATCH_PURCHASE',expected_inventory_sha256=inv['packet_sha256'],
            expected_plan_sha256=plan['plan_sha256'],now_unix_ms=2000)
        result=executor.run_selection()
        assert frozen==plan and taps.count(ids[0])==1
        if case in ('split','normal','settling'):
            assert result.confirmation_opened and taps==ids and confirmed==[tuple(ids)],result
            assert verified==[ids[:1],ids]
            assert len(frames)=={'split':7,'normal':4,'settling':5}[case]
        else:
            assert not confirmed and not result.confirmation_opened and verified==[ids[:1]]
            if case=='post_tap':assert len(taps)==3 and len(frames)==5
            elif case=='unknown_error':assert taps==ids[:1]
            else:assert taps==ids[:2]


@pytest.mark.parametrize('backend', _BACKENDS)
@pytest.mark.parametrize('case', [
    'shifted', 'still_missing', 'price_changed', 'pt_changed', 'normal',
    'partial', 'partial_unmeasurable', 'ambiguous', 'pre_pt_changed',
])
def test_reverse_group_recovery_and_current_page_diagnostics(backend, case, tmp_path):
    """A delayed debit on page 1 must never become page 0's reported balance."""
    with _backend_modules(backend) as (mod, scroll), patch('time.sleep'):
        from core.skill_batch_purchase import build_skill_inventory_packet, build_skill_batch_plan
        from core.skill_batch_purchase_executor import SkillBatchPurchaseExecutor

        folder = tmp_path / 'prepare' / 'capture'
        folder.mkdir(parents=True)
        ids = ['cn:回避失速优俊少女', 'cn:技能乙', 'cn:技能甲']
        costs = [135, 225, 360]
        ink = np.random.default_rng(81).integers(0, 256, (1280, 720, 3), dtype=np.uint8)
        pages, rows = [], []
        for i, name in enumerate(ids):
            path = folder / f'page_{i:02}.png'
            path.write_bytes(cv2.imencode('.png', np.roll(ink, 360*i, axis=0))[1].tobytes())
            pages.append(dict(name=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            rows.append(dict(skill_id=name, display_cost=costs[i], recognition_confidence=.98,
                             cost_basis='observed_final', observed_discount_percent=0,
                             identity_binding=dict(status='auto_confirmed', confidence=.98,
                                                   margin=.65, evidence_dimensions=4),
                             source_evidence=[dict(source_page=str(path), page_index=i, row_index=1,
                                                   row_bbox=[30,680,690,845], fragment_only=False)]))
        inv = build_skill_inventory_packet(
            capture_binding=dict(schema_version='uma.skill_capture_binding.v1', turn_id='t',
                                 capture_sha256='a'*64, captured_at_unix_ms=1000,
                                 expires_at_unix_ms=301000, page_hashes=pages),
            planner_observation=dict(schema_version='uma.skill_planner_observation.v1',
                                     current_skill_pt=3573, available_skills=rows),
            planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True,
                              uses_carrots=False, uses_clocks=False, uses_paid_currency=False)),
            build_context=dict(target_mode='parent'))
        plan = build_skill_batch_plan(inventory=inv, selected_action_ids=ids, decision_source='local_auto',
                                      reverse_scroll_shifts=[360,360])
        taps, gestures = [], []

        class Cart(mod._LiveBatchAdapter):
            page, dy, balance, delayed = 2, 0, 3573, False
            def begin_reverse_selection(self, shifts, limit):
                self._reverse_shifts = shifts
                return True
            def swipe_backward(self):
                self.page -= 1
                self.dy = 360 if self.page == 0 and case != 'normal' else 0
            def _capture_raw_frame(self):
                self.capture_index += 1
                if self.page == 0 and case == 'partial_unmeasurable' and gestures:
                    return self.capture_index, np.zeros_like(ink)
                return self.capture_index, np.roll(ink, self.dy + self.page*360, axis=0)
            def capture(self, path, *, active_item_ids, navigation_only=False):
                i = self.page
                name = ids[i]
                chosen = name in taps
                pts = self.balance + (225 if self.delayed else 0)
                self.delayed = False
                y = 680 + self.dy
                visible = 468 <= y and y+165 <= 956 and not (i == 0 and case == 'still_missing')
                if i == 0 and case.startswith('partial') and not visible:
                    raise ValueError('partial target not fully revealed')
                cost = costs[i] + int(i == 0 and case == 'price_changed')
                if i == 0 and (case == 'pre_pt_changed' or (case == 'pt_changed' and gestures)):
                    pts -= 1
                row = dict(item_id=name, observed_final_cost=cost, discount_percent=0,
                           plus_available=not chosen, plus_control={'x':650,'y':y+82},
                           source_evidence=[dict(row_index=1, row_bbox=[30,y,690,y+165])])
                live = [row, row] if i == 0 and case == 'ambiguous' else ([row] if visible else [])
                return dict(fresh=True, frame_sha256=f'{path:064x}', page_kind='skill_acquisition',
                            screen_kind='skill_acquisition', currency_scope='skill_points_only',
                            dangerous_resource_flags=[], current_skill_points=pts,
                            selected_item_ids=[name] if chosen else [], rows=live,
                            selected_total=3573-pts, remaining_skill_points=pts,
                            remaining_points_semantics='post_selection', green_confirm_control={'x':360,'y':1180})
            def tap_plus(self, control, aid):
                taps.append(aid)
                self.delayed = self.page == 1
                self.balance -= costs[self.page]
            def swipe_skill_nudge(self, *, reverse, travel_px):
                gestures.append((reverse,travel_px))
                self.dy += round(travel_px*.82)*(1 if reverse else -1)
                return True
            def persist_checkpoint(self, cp): pass
            def open_confirmation(self, ctrl):
                assert self.balance == 2853 and taps == ids[::-1]

        adapter = Cart(adb=None, session=None, review={}, screenshot_dir=tmp_path/'selection'/'live_capture',
                       checkpoint=tmp_path/'cp.json', swipe_profile=scroll.SKILL_OVERLAP_SWIPE['name'])
        adapter.adb = adapter.session = adapter
        result = SkillBatchPurchaseExecutor(
            inventory=inv, plan=plan, adapter=adapter, mode='live', execute=True,
            safety_token='UG_PARENT_SKILL_BATCH_PURCHASE', expected_inventory_sha256=inv['packet_sha256'],
            expected_plan_sha256=plan['plan_sha256'], now_unix_ms=2000).run_selection()
        assert len(gestures) <= 4
        if case in ('normal','shifted','partial'):
            assert result.confirmation_opened and taps == ids[::-1], result
            assert result.failure_diagnostics is None
            assert not gestures if case=='normal' else gestures[0][0] is False
        else:
            assert not result.confirmation_opened and taps == ids[:0:-1]
            diag = result.failure_diagnostics
            if case in ('pt_changed', 'pre_pt_changed'):
                assert result.stop_reason == 'current_skill_points_drift'
                assert diag['stage'] == 'page_base_check'
                assert (diag['expected_pt'],diag['observed_pt']) == (2988,2987)
            elif case == 'partial_unmeasurable':
                assert len(gestures) == 1
                assert result.stop_reason == 'fresh_page_capture_failed'
                assert diag == {'stage': 'capture', 'error_detail': 'partial_target_not_fully_revealed'}
            else:
                expected = 'price' if case=='price_changed' else 'identity'
                assert result.stop_reason == f'planned_row_{expected}_mismatch:{ids[0]}'
                assert diag['stage'] == 'pre_tap_row_check'
                if expected == 'identity':
                    assert diag['error_detail'] == ('target_row_ambiguous' if case=='ambiguous' else 'target_row_missing')
                assert 'observed_pt' not in diag and 'expected_pt' not in diag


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

