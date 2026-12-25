"""Portable offline regressions for v0.8.16 (3.5th skill chain, UAF exam, 5/6 support)."""
from __future__ import annotations

import copy
import importlib.util
import os
from pathlib import Path
import sys
import types

import cv2
import numpy as np

os.environ.setdefault('UMA_PUBLIC_ENDPOINT', '127.0.0.1:19999')
ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.autonomous_training import harvest, harvest_observer, live, observer, plant_plan, runner
from core import skill_acquisition_parser as parser_mod
from core.skill_purchase_plan_promotion import _planner_dry_run_promotable
from core.skill_scroll import (
    LEGACY_SKILL_OVERLAP_SWIPE,
    LEGACY_SKILL_OVERLAP_SWIPE_460,
    MAX_SKILL_OVERLAP_SHIFT,
    SKILL_LIST_VISIBLE_BOTTOM,
    SKILL_LIST_VISIBLE_TOP,
    SKILL_OVERLAP_SWIPE,
    SKILL_OVERLAP_TRAVEL_PX,
    is_skill_overlap_swipe,
    measure_skill_overlap,
    skill_list_frames_match,
    skill_overlap_shell,
)


def _blank_png_bytes(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode('.png', img)
    assert ok
    return buf.tobytes()


def test_skill_scroll_toolbar_isolation_and_constants():
    assert SKILL_LIST_VISIBLE_TOP == 468
    assert SKILL_LIST_VISIBLE_BOTTOM == 956
    assert SKILL_OVERLAP_TRAVEL_PX == 360
    assert MAX_SKILL_OVERLAP_SHIFT == 378
    assert SKILL_OVERLAP_SWIPE['start'] == [360, 860]
    assert SKILL_OVERLAP_SWIPE['end'] == [360, 500]
    assert is_skill_overlap_swipe(SKILL_OVERLAP_SWIPE)
    assert is_skill_overlap_swipe(LEGACY_SKILL_OVERLAP_SWIPE_460)
    assert is_skill_overlap_swipe(LEGACY_SKILL_OVERLAP_SWIPE)
    assert 'DOWN 360 860' in skill_overlap_shell(reverse=False)
    assert 'UP 360 500' in skill_overlap_shell(reverse=False)
    assert 'DOWN 360 500' in skill_overlap_shell(reverse=True)

    a = np.full((1280, 720, 3), 240, dtype=np.uint8)
    b = a.copy()
    b[956:1029, 30:690] = 25
    assert skill_list_frames_match(a, b) is True
    b[600:610, 100:200] = 10
    assert skill_list_frames_match(a, b) is False

    rng = np.random.default_rng(7)
    canvas = np.full((1400, 720, 3), 245, dtype=np.uint8)
    for y in range(490, 1320, 38):
        cv2.rectangle(canvas, (180, y), (460, y + 14), (25, 25, 25), -1)
        cv2.rectangle(canvas, (180 + int(rng.integers(0, 60)), y + 18), (380, y + 26), (40, 40, 40), -1)
    before = canvas[:1280].copy()
    after = canvas[120:1400].copy()
    for im in (before, after):
        im[956:1029, :] = (230, 230, 230)
        cv2.rectangle(im, (40, 968), (220, 1016), (60, 180, 60), -1)
    res = measure_skill_overlap(before, after)
    assert res['verified'] is True
    assert abs(res['shift'] - 120) <= 2


def test_skill_row_layout_badge_and_lower_gradient_all_copies():
    # Build synthetic 720x1280 skill list with upper gap occluded on left (x<240)
    # and lower gap shaded to ~253.0 light-gray gradient.
    img = np.full((1280, 720, 3), 215, dtype=np.uint8)
    # Card borders
    for y in (590, 608, 771, 789, 952):
        img[y:y + 2, 30:690] = 185
    # Upper gap (592..607): left badge occludes x=30..235, right is pure white 255
    img[592:608, 30:690] = 255
    img[595:606, 30:235] = 120
    # Lower gap (773..788): uniform subtle light-gray gradient 253
    img[773:789, 30:690] = 253

    # Case 1: badge-occluded upper pure-white gap
    expected = [(30, 468, 690, 592), (30, 608, 690, 773), (30, 793, 690, 958)]
    assert parser_mod.detect_skill_row_boxes(img) == expected

    # Case 2: upper gap removed -> lower 253 gradient gap + backward grid reconstruction
    img_grad_only = img.copy()
    img_grad_only[591:609, :] = 210
    boxes_grad = parser_mod.detect_skill_row_boxes(img_grad_only)
    assert len(boxes_grad) == 3
    assert boxes_grad[1] == (30, 608, 690, 773)

    # Verify all 3 public repo parser geometry modules match identically
    facade = types.SimpleNamespace(
        LIST_VIEWPORT=parser_mod.LIST_VIEWPORT,
        ROW_HEIGHT=parser_mod.ROW_HEIGHT,
        ROW_STRIDE=parser_mod.ROW_STRIDE,
        MIN_USABLE_ROW_HEIGHT=parser_mod.MIN_USABLE_ROW_HEIGHT,
        cv2=cv2,
        np=np,
        _normalize_image=parser_mod._normalize_image,
        _contiguous_true_segments=parser_mod._contiguous_true_segments,
    )
    for rel in (
        'backend/core/skill_acquisition_parser_parts/geometry.py',
        'pacer/backend/bridges/skills/backend/core/skill_acquisition_parser_parts/geometry.py',
        'pacer/backend/core/skill_acquisition_parser_parts/rows.py',
    ):
        spec = importlib.util.spec_from_file_location('parser_geom_check', ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod._detect_skill_row_layout(facade, img)['usable_boxes'] == expected
        assert mod._detect_skill_row_layout(facade, img_grad_only)['usable_boxes'] == boxes_grad


def test_dedupe_toolbar_occlusion_and_partial_promotion():
    occluded = {
        'name': '曲率加速',
        'description': '在弯道上速度提升显示说明',
        'rarity': 'normal',
        'cost': None,
        'hint_level': 1,
        'discount_percent': 10,
        'plus_available': True,
        'minus_state': 'none',
        'acquired': False,
        'confidence': 0.72,
        'source_pages': ['p0.png'],
        'source_evidence': [{'page_index': 0, 'normalized_row_bbox': [30, 863, 690, 1028]}],
        'unknown_reason': ['cost_unreadable', 'description_low_confidence_requires_review'],
    }
    clean = {
        'name': '曲率加速',
        'description': '在弯道上速度提升',
        'rarity': 'normal',
        'cost': 117,
        'hint_level': 1,
        'discount_percent': 10,
        'plus_available': True,
        'minus_state': 'none',
        'acquired': False,
        'confidence': 0.99,
        'source_pages': ['p1.png'],
        'source_evidence': [{'page_index': 1, 'normalized_row_bbox': [30, 565, 690, 730]}],
        'unknown_reason': [],
    }
    merged = parser_mod.deduplicate_skill_entries([occluded, clean])
    assert len(merged) == 1
    assert merged[0]['cost'] == 117
    assert merged[0]['unknown_reason'] == []

    # Genuine cost conflict must stay blocked
    conflict = copy.deepcopy(clean)
    conflict.update(cost=130, source_pages=['p2.png'], unknown_reason=['cost_unreadable'])
    merged_conflict = parser_mod.deduplicate_skill_entries([clean, conflict])
    assert 'cost_unreadable' in merged_conflict[0]['unknown_reason']

    assert _planner_dry_run_promotable({'executed': True, 'status': 'ok'}) is True
    assert _planner_dry_run_promotable({'executed': True, 'status': 'partial', 'purchases': [{'skill_id': 's1'}], 'risk_flags': []}) is True
    assert _planner_dry_run_promotable({'executed': True, 'status': 'partial', 'purchases': [], 'risk_flags': []}) is False
    assert _planner_dry_run_promotable({'executed': True, 'status': 'partial', 'purchases': [{'skill_id': 's1'}], 'risk_flags': ['bad']}) is False


def test_exam_list_bottom_scroll_up_and_plant_plan_options():
    opts = plant_plan.validate({'exam_course': '短距离', 'allow_ungraded_exam': True})
    assert opts['exam_course'] == '短距离课程'
    assert opts['allow_ungraded_exam'] is True

    actions = {
        'course_1': {'point': [600, 240]},
        'course_2': {'point': [600, 320]},
        'course_5': {'point': [600, 800]},
        'scroll_exams': {'gesture': 'swipe', 'point': [360, 900], 'end': [360, 360]},
        'scroll_exams_up': {'gesture': 'swipe', 'point': [360, 360], 'end': [360, 900]},
        'close_exams': {'point': [360, 1180]},
    }
    rows_bot = [
        {'course_id': '2', 'course_name': '英里课程', 'status': '可', 'locked': False, 'action_id': 'course_2'},
        {'course_id': '5', 'course_name': '泥地课程', 'status': '可', 'locked': False, 'action_id': 'course_5', 'selected': True},
        {'course_id': '6', 'course_name': '特殊课程', 'status': '未挑战', 'locked': True},
    ]
    obs_bot = {'page': 'exam_list', 'course_rows': rows_bot, 'actions': actions, 'all_courses_seen': True}
    ctx_exp = {'plant_options': opts}
    assert runner.choose_action('start', obs_bot, ctx_exp) == 'scroll_exams_up'

    rows_top = [{'course_id': '1', 'course_name': '短距离课程', 'status': '无成绩', 'locked': False, 'action_id': 'course_1'}]
    obs_top = {'page': 'exam_list', 'course_rows': rows_top, 'actions': actions, 'all_courses_seen': False}
    assert runner.choose_action('start', obs_top, ctx_exp) == 'course_1'

    ctx_auto = {'plant_options': plant_plan.validate({'exam_course': '', 'allow_ungraded_exam': True})}
    assert runner.choose_action('start', obs_bot, ctx_auto) == 'scroll_exams_up'
    obs_top_unchallenged = {
        'page': 'exam_list',
        'course_rows': [{'course_id': '1', 'course_name': '短距离课程', 'status': '未挑战', 'locked': False, 'action_id': 'course_1'}],
        'actions': actions,
        'all_courses_seen': False,
    }
    assert runner.choose_action('start', obs_top_unchallenged, ctx_auto) == 'course_1'


def test_exam_complete_notice_and_exam_tutorial_sparkle_fallback(monkeypatch):
    class _DummyPageIdentity:
        def __init__(self, _image):
            pass

        def find(self, *_a, **_kw):
            return None

        def home(self, *_a, **_kw):
            return False

    monkeypatch.setattr(harvest_observer, 'PageIdentity', _DummyPageIdentity)
    monkeypatch.setattr(observer, 'PageIdentity', _DummyPageIdentity)
    img = np.full((1280, 720, 3), 240, dtype=np.uint8)
    raw = _blank_png_bytes(img)
    tokens_notice = [
        {'text': '完成养成', 'confidence': 0.99, 'bbox': [260, 360, 460, 410]},
        {'text': '是否跳转至活动首页？', 'confidence': 0.99, 'bbox': [160, 560, 560, 610]},
        {'text': '取消', 'confidence': 0.99, 'bbox': [140, 810, 260, 860]},
    ]
    obs_notice = harvest_observer.observe_harvest(raw, tokens_notice)
    assert obs_notice is not None and obs_notice['page'] == 'exam_complete_notice'
    assert 'cancel_exam_complete_notice' in obs_notice['actions']
    assert 'exam_complete_notice' in harvest.NEXT_PAGES['close_completed_training']
    assert 'cancel_exam_complete_notice' in live.SETTLEMENT_FAST_WAIT

    # exam_tutorial with green footer button but occluded '继续' text
    tut_img = np.full((1280, 720, 3), 230, dtype=np.uint8)
    tut_img[1175:1235, 260:460] = (50, 210, 70)  # bright green BGR button
    tut_tokens = [
        {'text': '上一页', 'confidence': 0.99, 'bbox': [40, 1170, 140, 1220]},
        {'text': '参加养成考试赚取考试币', 'confidence': 0.99, 'bbox': [120, 950, 600, 1000]},
    ]
    obs_tut = observer.observe(_blank_png_bytes(tut_img), tut_tokens)
    assert obs_tut['page'] == 'exam_tutorial'
    assert obs_tut['actions']['continue_exam_tutorial']['point'] == [360, 1208]
