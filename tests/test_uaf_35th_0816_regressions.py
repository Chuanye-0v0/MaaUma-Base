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
import pytest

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
    from core import page_identity
    monkeypatch.setattr(page_identity, '_manifest', lambda: [])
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


def test_seen_exam_ids_is_json_serializable():
    import json
    actions = {
        'course_1': {'point': [600, 240]},
        'scroll_exams': {'gesture': 'swipe', 'point': [360, 900], 'end': [360, 360]},
        'scroll_exams_up': {'gesture': 'swipe', 'point': [360, 360], 'end': [360, 900]},
        'close_exams': {'point': [360, 1180]},
    }
    rows = [{'course_id': '1', 'course_name': '短距离课程', 'status': '可', 'locked': False, 'action_id': 'course_1'}]
    obs = {'page': 'exam_list', 'course_rows': rows, 'actions': actions, 'all_courses_seen': False}
    ctx = {'plant_options': plant_plan.validate({'exam_course': '中距离课程', 'allow_ungraded_exam': True})}
    assert runner.choose_action('start', obs, ctx) == 'scroll_exams'
    assert isinstance(ctx['seen_exam_ids'], list)
    assert json.loads(json.dumps(ctx))['seen_exam_ids'] == ['1']


def test_scenario_skill_evolution_checkbox_policies(monkeypatch):
    class _DummyPageIdentity:
        def __init__(self, _image):
            pass

        def find(self, *_a, **_kw):
            return None

        def home(self, *_a, **_kw):
            return False

    monkeypatch.setattr(harvest_observer, 'PageIdentity', _DummyPageIdentity)
    from core import page_identity
    monkeypatch.setattr(page_identity, '_manifest', lambda: [])
    img = np.full((1280, 720, 3), 240, dtype=np.uint8)
    # Draw a pink evolution card header in card_roi (y=120..1010, x=100..690)
    # and green confirm button at bottom right.
    img[240:420, 100:660] = (180, 140, 240)
    img[1150:1220, 385:645] = (45, 200, 70)
    raw = _blank_png_bytes(img)
    tokens_unselected = [
        {'text': '剧本技能进化选择', 'confidence': 0.99, 'bbox': [210, 40, 510, 95]},
        {'text': '全神贯注', 'confidence': 0.99, 'bbox': [110, 260, 260, 300]},
        {'text': '尽我所能！', 'confidence': 0.99, 'bbox': [110, 340, 280, 380]},
        {'text': '还可选择 1 个', 'confidence': 0.99, 'bbox': [240, 1030, 460, 1075]},
        {'text': '请选择进化技能', 'confidence': 0.99, 'bbox': [250, 1085, 470, 1130]},
        {'text': '确定', 'confidence': 0.99, 'bbox': [470, 1160, 560, 1205]},
    ]
    # branch_1 / branch_2 selects the unchecked checkbox
    obs_auto = harvest_observer.observe_harvest(raw, tokens_unselected, evolution_policy={'enabled': True, 'default_branch': 'original'})
    assert obs_auto is not None and obs_auto['page'] == 'skill_evolution_select'
    assert 'select_skill_evolution' in obs_auto['actions']

    # skip policy skips without selecting checkbox
    obs_skip = harvest_observer.observe_harvest(raw, tokens_unselected, evolution_policy={'enabled': False, 'default_branch': 'skip'})
    assert obs_skip is not None and obs_skip['page'] == 'skill_evolution_select'
    assert 'select_skill_evolution' not in obs_skip['actions']
    assert 'confirm_skill_evolution_selection' in obs_skip['actions']

    # When already checked (0 remaining), confirms directly
    img_checked = img.copy()
    tokens_ready = [
        {'text': '剧本技能进化选择', 'confidence': 0.99, 'bbox': [210, 40, 510, 95]},
        {'text': '还可选择 0 个', 'confidence': 0.99, 'bbox': [240, 1030, 460, 1075]},
        {'text': '请选择进化技能', 'confidence': 0.99, 'bbox': [250, 1085, 470, 1130]},
        {'text': '确定', 'confidence': 0.99, 'bbox': [470, 1160, 560, 1205]},
    ]
    obs_ready = harvest_observer.observe_harvest(_blank_png_bytes(img_checked), tokens_ready, evolution_policy={'enabled': True, 'default_branch': 'original'})
    assert obs_ready is not None and 'confirm_skill_evolution_selection' in obs_ready['actions']


def test_success_dialog_title_rapidocr_fallback(monkeypatch):
    from core import skill_purchase_dialog as dlg

    banner = np.full((70, 400, 3), 240, dtype=np.uint8)
    monkeypatch.setattr(dlg, '_ocr_variants', lambda _img, *, runtime: [{'text': '成功获得技能', 'confidence': 0.94, 'variant': 'raw_psm6'}])
    monkeypatch.setattr(dlg, '_rapid_confirmation_candidates', lambda _img: [{'text': '成功获得技能', 'confidence': 0.99, 'variant': 'rapid'}])
    combined, title_ok = dlg._read_success_dialog_title(banner, runtime=None)
    assert title_ok is True
    assert len(combined) == 2


def test_daily_optimizations_interface_backend_seed_cycle_and_harvest():
    import json
    from desktop import mfa_backend, receipts, umaa_seed_cycle

    iface = json.loads((ROOT / 'interface.json').read_text(encoding='utf8'))
    opts = iface['option']

    assert '考试课程' in opts
    uaf_case = next(c for c in opts['育成剧本']['cases'] if c['name'] == 'UAF')
    assert '考试课程' in uaf_case.get('option', [])
    assert len(opts['考试课程']['cases']) == 8

    assert '结算技能进化' in opts
    evo_modes = [c['pipeline_override']['UmaHarvest']['custom_action_param']['skill_evolution'] for c in opts['结算技能进化']['cases']]
    assert evo_modes == ['branch_1', 'branch_2', 'skip']

    assert any(t['name'] == '免费招募' and t['entry'] == 'UmaFreeGacha' for t in iface['task'])
    assert '免费招募范围' in opts

    assert '大赛门票策略' in opts
    ticket_cases = opts['大赛门票策略']['cases']
    assert ticket_cases[0]['pipeline_override']['UmaChampionsRace']['custom_action_param']['allow_jewels'] is False
    for c in opts['大赛参赛场数']['cases']:
        assert 'allow_jewels' not in c['pipeline_override']['UmaChampionsRace']['custom_action_param']

    assert mfa_backend.validate_options('harvest', {'skill_evolution': 'skip'})['skill_evolution'] == 'skip'
    assert mfa_backend.validate_options('plant', {'scenario': 'uaf', 'exam_course': '中距离课程'})['exam_course'] == '中距离课程'
    assert mfa_backend.validate_options('free_gacha', {'scope': 'auto'}) == {'scope': 'auto'}
    assert mfa_backend.validate_options('champions_race', {'rounds': 4})['allow_jewels'] is False
    assert mfa_backend.validate_options('limited_legend', {})['skip_when_unavailable'] is True

    sc = umaa_seed_cycle.validate({
        'cycle': {'max_cycles': 2, 'integrated': True, 'targets': []},
        'plant': {'scenario': 'uaf', 'exam_course': '泥地课程'},
        'harvest': {'skill_evolution': 'branch_2'},
    }, library={'factors': [], 'skills': []})
    assert sc['harvest']['skill_evolution'] == 'branch_2'
    assert sc['plant']['exam_course'] == '泥地课程'

    # finish_ready low-Pt fast skip (<60 Pt)
    obs_low = {
        'page': 'finish_ready',
        'current_skill_points': 45,
        'skill_available_badge': True,
        'actions': {'open_skills': {'point': [200, 1100]}, 'finish_without_skills': {'point': [520, 1100]}},
    }
    ctx_fast = {'learn_skills': True, 'harvest_low_pt_fast_skip': True}
    assert harvest.choose_harvest_action(obs_low, ctx_fast) == 'finish_without_skills'
    ctx_refine = {'learn_skills': True, 'harvest_low_pt_fast_skip': True, 'harvest_refine_skills': True, 'harvest_skill_recheck_min_pt': 0}
    assert harvest.choose_harvest_action(obs_low, ctx_refine) == 'open_skills'

    # receipts formatting
    assert '免费招募' in receipts.receipt_text({'type': 'finished', 'message': {'kind': 'free_gacha', 'ok': True, 'total_drawn': 10, 'pulls_completed': 1}})
    assert '已自动跳过' in receipts.receipt_text({'type': 'finished', 'message': {'kind': 'limited_legend', 'ok': True, 'skipped': True, 'skip_reason': 'event_unavailable'}})
    assert '活动未开放已跳过' in receipts.receipt_text({'type': 'finished', 'message': {'kind': 'strongest_team', 'ok': True, 'skip_verified': True}})


def test_0818_d1_hotfixes_portable_synthetic(tmp_path, monkeypatch):
    import hashlib
    import json
    from core.daily_legend.live import daily_observation, display_template

    class _DummyPageIdentity:
        def __init__(self, _image):
            pass

        def find(self, *_args, **_kwargs):
            return None

    monkeypatch.setattr(harvest_observer, 'PageIdentity', _DummyPageIdentity)
    from core import page_identity
    monkeypatch.setattr(page_identity, '_manifest', lambda: [])

    # 1. skill_list_frames_match tolerates small right-side 40%OFF sparkle, rejects left-side change
    a = np.full((1280, 720, 3), 240, dtype=np.uint8)
    b = a.copy()
    b[600:612, 600:612] = 20  # 144px / (486*660=320760) << 1%, right side x_rel > 450
    assert skill_list_frames_match(a, b) is True
    c = a.copy()
    c[600:612, 120:132] = 20  # left icon/text region
    assert skill_list_frames_match(a, c) is False

    # 2. harvest_observer: skill_evolution_confirm green-button visual fallback
    evo_img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    evo_img[1140:1228, 390:640] = (50, 210, 80)  # bright green BGR
    evo_toks = [
        {'text': '技能进化确认', 'confidence': 0.99, 'bbox': [240, 200, 480, 240]},
        {'text': '是否确定进化技能', 'confidence': 0.99, 'bbox': [180, 600, 540, 640]},
        {'text': '取消', 'confidence': 0.99, 'bbox': [150, 1160, 240, 1200]},
    ]
    obs_evo = harvest_observer.observe_harvest(_blank_png_bytes(evo_img), evo_toks)
    assert obs_evo is not None and obs_evo['page'] == 'skill_evolution_confirm'
    assert obs_evo['actions']['confirm_skill_evolution'] == {'point': [515, 1184], 'visual_fallback': True}

    # 3. harvest_observer: 考试解锁 -> settlement_navigation -> advance_settlement
    unlock_toks = [
        {'text': '考试解锁', 'confidence': 0.99, 'bbox': [250, 380, 470, 430]},
        {'text': '已解锁新的考试项目', 'confidence': 0.99, 'bbox': [180, 720, 540, 760]},
        {'text': '关闭', 'confidence': 0.99, 'bbox': [310, 810, 410, 860]},
    ]
    unlock_img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    unlock_img[800:870, 280:440] = (248, 248, 248)
    obs_unlock = harvest_observer.observe_harvest(_blank_png_bytes(unlock_img), unlock_toks, allow_navigation=True)
    assert obs_unlock is not None and obs_unlock['page'] == 'settlement_navigation'
    assert 'advance_settlement' in obs_unlock['actions']

    # 4. harvest_observer: 0pt misread as 'Opt' -> current_skill_points == 0
    fin_img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    fin_toks = [
        {'text': '养成结束确认', 'confidence': 0.99, 'bbox': [240, 290, 480, 340]},
        {'text': '确定要结束养成吗', 'confidence': 0.99, 'bbox': [200, 410, 520, 450]},
        {'text': '剩余技能点数', 'confidence': 0.99, 'bbox': [140, 480, 320, 520]},
        {'text': 'Opt', 'confidence': 0.989, 'bbox': [470, 480, 560, 520]},
        {'text': '完成', 'confidence': 0.99, 'bbox': [480, 760, 580, 800]},
    ]
    obs_fin = harvest_observer.observe_harvest(_blank_png_bytes(fin_img), fin_toks)
    assert obs_fin is not None and obs_fin['page'] == 'finish_confirm'
    assert obs_fin['current_skill_points'] == 0
    assert 'complete_training' in obs_fin['actions']

    # 5. harvest_observer: scenario evolution enabled=False overrides stale overrides
    scen_img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    scen_img[332:492, 118:672] = (205, 165, 252)
    cv2.rectangle(scen_img, (42, 310), (88, 356), (120, 120, 120), 2)
    scen_img[1148:1214, 400:638] = (35, 215, 110)
    scen_toks = [
        {'text': '剧本技能进化选择', 'bbox': [235, 50, 488, 82], 'confidence': 0.99},
        {'text': '全神贯注', 'bbox': [247, 146, 344, 174], 'confidence': 0.99},
        {'text': '尽我所能！', 'bbox': [246, 352, 358, 381], 'confidence': 0.99},
        {'text': '还可选择1个', 'bbox': [210, 1052, 372, 1078], 'confidence': 0.99},
        {'text': '请选择进化技能', 'bbox': [276, 1097, 446, 1123], 'confidence': 0.99},
        {'text': '确定', 'bbox': [477, 1163, 559, 1201], 'confidence': 1.0},
    ]
    obs_scen = harvest_observer.observe_harvest(
        _blank_png_bytes(scen_img), scen_toks,
        evolution_policy={'enabled': False, 'overrides': {'全神贯注': 'scenario'}},
    )
    assert obs_scen is not None and 'select_skill_evolution' not in obs_scen['actions']
    assert 'confirm_skill_evolution_selection' in obs_scen['actions']

    # 6. live.authorize_action: low-Pt fast skip + 自由课程 unlimited re-farm
    h1, h2, h3 = '1' * 64, '2' * 64, '3' * 64
    intent_path = tmp_path / 'finish_intent.json'
    intent = {
        'schema_version': 'uma.autonomous_finish_entry_intent.v1',
        'status': 'dispatch_intent',
        'action_id': 'finish_training',
        'skip_skills': True,
        'discard_remaining_skill_points_accepted': True,
        'finish_chain_kind': 'skip_skills',
        'skip_skills_observation_sha256': h1,
        'finish_ready_observation_sha256': h2,
        'finish_ready_frame_sha256': h3,
        'accepted_remaining_skill_points': 45,
        'plan_id': 'p',
        'session_id': 's',
    }
    intent_path.write_text(json.dumps(intent), encoding='utf-8')
    sub = {**intent, 'intent_path': str(intent_path), 'intent_sha256': hashlib.sha256(intent_path.read_bytes()).hexdigest()}
    live.authorize_action(
        'finish_training',
        {'page': 'finish_ready', 'endpoint': os.environ['UMA_PUBLIC_ENDPOINT'], 'current_skill_points': 45, 'actions': {'finish_training': {'point': [500, 1100]}}},
        {'mode': 'harvest', 'harvest_active': True, 'harvest_learn_skills': True, 'harvest_low_pt_fast_skip': True, 'finish_submission': sub},
    )
    live.authorize_action(
        'course_7',
        {'page': 'exam_list', 'all_courses_seen': True, 'course_rows': [{'course_id': '7', 'course_name': '自由课程', 'status': None, 'locked': False, 'action_id': 'course_7'}], 'actions': {'course_7': {'point': [600, 900]}}},
        {'mode': 'start', 'plant_options': plant_plan.validate({})},
    )
    live.authorize_action(
        'close_exam_detail',
        {'page': 'exam_detail', 'course_name': '自由课程', 'selected_course_status': None, 'exam_selection_applied': True, 'actions': {'close_exam_detail': {'point': [360, 1180]}}},
        {'mode': 'start', 'plant_options': plant_plan.validate({})},
    )

    # 7. daily_legend: rank_overlay recognized even when 点击 blinks out & 1名 conf=0.59
    from core.daily_legend import live as daily_live

    tpl = display_template('rank-suffix')
    if tpl is None:
        tpl = np.full((126, 89), 90, dtype=np.uint8)
        cv2.rectangle(tpl, (18, 20), (72, 106), 245, 8)
        cv2.line(tpl, (18, 56), (72, 20), 245, 6)
        monkeypatch.setattr(daily_live, 'display_template', lambda name: tpl if name == 'rank-suffix' else None)
    rank_img = np.full((1280, 720, 3), 40, dtype=np.uint8)
    rank_img[740:875, 310:410] = 240
    rank_img[740:875, 355:365] = 20  # high std > 30 and bright mean > 0.15
    th, tw = tpl.shape
    rank_img[746:746 + th, 435:435 + tw] = cv2.cvtColor(tpl, cv2.COLOR_GRAY2BGR)
    # No 第 / 点击 OCR shortcut. The same image must fail if the suffix is unavailable.
    rank_toks = [{'text': '1名', 'confidence': 0.59, 'bbox': [271, 716, 529, 900]}]
    assert daily_live._rank_suffix_score(cv2.cvtColor(rank_img, cv2.COLOR_BGR2GRAY)) >= 0.75
    with monkeypatch.context() as no_template:
        no_template.setattr(daily_live, '_rank_suffix_score', lambda _: 0.0)
        assert daily_observation(_blank_png_bytes(rank_img), rank_img, rank_toks, 1)['page'] != 'rank_overlay'
    obs_rank = daily_observation(_blank_png_bytes(rank_img), rank_img, rank_toks, 1)
    assert obs_rank['page'] == 'rank_overlay'
    assert 'dismiss_rank' in obs_rank['actions']

    plain_img = np.full((1280, 720, 3), 240, dtype=np.uint8)
    obs_plain = daily_observation(_blank_png_bytes(plain_img), plain_img, [], 1)
    assert obs_plain['page'] != 'rank_overlay'


def _exam_page(page, action, **fields):
    return dict(page=page, endpoint=os.environ['UMA_PUBLIC_ENDPOINT'],
                actions={action: {'point': [360, 835]}}, **fields)


def _exam_trace(pages, requested=''):
    """Run real action choice, transition checks and fresh authorization without a device."""
    import threading

    class Replay:
        def __init__(self):
            self.context = {'mode': 'start', 'verified_scenario': 'uaf',
                            'plant_options': plant_plan.validate({'scenario': 'uaf', 'exam_course': requested})}
            self.actions = []

        def capture(self):
            return pages[len(self.actions)]

        def step(self, action, _stop):
            live.authorize_action(action, self.capture(), self.context)
            self.actions.append(action)
            if len(self.actions) == len(pages):
                raise RuntimeError('offline_end')
            return dict(action_id=action, performed=True, execution_status='executed', observation=self.capture())

    dev = Replay()
    result = runner.AutonomousRunner(dev, lambda _event: None, threading.Event()).run('start')
    return dev.actions, result['reason'], dev.context


@pytest.mark.parametrize('y', [775, 810])
def test_exam_unlock_is_bound_to_current_route(tmp_path, monkeypatch, y):
    from core import page_identity
    monkeypatch.setattr(page_identity, '_manifest', lambda: [])
    img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    tokens = [
        {'text': '考试解锁', 'confidence': .99, 'bbox': [250, 380, 470, 430]},
        {'text': '已解锁新的考试项目', 'confidence': .99, 'bbox': [180, 690, 540, 733]},
        {'text': '关闭', 'confidence': .99, 'bbox': [310, y, 410, y + 40]},
    ]
    dev = live.AutonomousDevice.__new__(live.AutonomousDevice)
    dev.output_dir = tmp_path
    dev.endpoint = os.environ['UMA_PUBLIC_ENDPOINT']
    dev.ocr = None
    png = _blank_png_bytes(img)
    dev.command = lambda *_args: png
    monkeypatch.setattr(observer, 'read_tokens', lambda *_args: tokens)
    dev.context = {'mode': 'start'}
    notice = dev.capture()
    assert notice['page'] == 'exam_unlock_notice'
    assert notice['actions'] == {'continue_exam_unlock': {'point': [360, y + 20]}}
    for page, prior in [('exam_tutorial', 'continue_exam_tutorial'), ('exam_event_notice', 'open_exam_event_home')]:
        actions, reason, _ = _exam_trace([_exam_page(page, prior), notice])
        assert (actions, reason) == ([prior, 'continue_exam_unlock'], 'offline_end')
    dev.context = {'mode': 'harvest', 'harvest_active': True, 'completion_submitted': True,
                   'factor_choice_submitted': True}
    settled = dev.capture()
    assert settled['page'] == 'settlement_navigation'
    assert settled['actions'] == {'advance_settlement': {'point': [360, y + 20]}}
    assert settled['page'] in harvest.NEXT_PAGES['confirm_factor_choice']
    action = harvest.choose_harvest_action(settled, dev.context)
    assert action == 'advance_settlement'
    live.authorize_action(action, settled, dev.context)
    for key, value in [('completion_submitted', False), ('factor_choice_submitted', False),
                       ('formation_requested', True)]:
        with pytest.raises(RuntimeError):
            live.authorize_action(action, settled, {**dev.context, key: value})


@pytest.mark.parametrize('actual,status', [('自由课程', None), ('自由课程', '优'), ('英里课程', '未挑战'),
                                            ('短距离课程', '无成绩'), ('', '未挑战')])
def test_explicit_exam_cannot_be_replaced_after_list_tap(actual, status):
    row = dict(course_id='3', course_name='中距离课程', locked=False, status='未挑战', action_id='course_3')
    listing = _exam_page('exam_list', 'course_3', course_rows=[row])
    applied = _exam_page('exam_detail', 'close_exam_detail', course_name=actual,
                         exam_selection_applied=True, selected_course_status=status)
    pending = _exam_page('exam_detail', 'confirm_exam', course_name=actual, exam_selection_applied=False)
    mode = _exam_page('exam_mode', 'confirm_mode', course_name=actual)
    for detail in (applied, pending):
        actions, reason, ctx = _exam_trace([listing, detail, _exam_page('exam_list', 'close_exams'), mode], '中距离')
        assert actions == ['course_3']
        assert reason == 'selected_course_mismatch'
        assert not ctx.get('exam_selected')
        with pytest.raises(RuntimeError):
            live.authorize_action(next(iter(detail['actions'])), detail, ctx)
    # Revalidation after OCR/animation changes, even if a stale selection was cached.
    with pytest.raises(RuntimeError):
        live.authorize_action('course_3', {**listing, 'course_rows': [{**row, 'course_name': actual,
                              'status': status}], 'all_courses_seen': True}, ctx)
    stale = {**ctx, 'exam_selected': True, 'selected_course_name': actual}
    with pytest.raises(RuntimeError):
        live.authorize_action('confirm_mode', mode, stale)
    with pytest.raises(RuntimeError):
        runner.choose_action('start', mode, stale)


@pytest.mark.parametrize('target,actual,status', [('自由', '自由课程', None), ('中距离', '中距离课程', '优'),
                                                   ('', '自由课程', None), ('', '中距离课程', '无成绩')])
def test_allowed_course_retains_name_through_confirmation(target, actual, status):
    number = '7' if actual == '自由课程' else '3'
    action = 'course_' + number
    row = dict(course_id=number, course_name=actual, action_id=action, locked=False, status=status)
    listing = _exam_page('exam_list', action, course_rows=[row], all_courses_seen=True)
    details = _exam_page('exam_detail', 'close_exam_detail', course_name=actual,
                         exam_selection_applied=True, selected_course_status=status)
    mode = _exam_page('exam_mode', 'confirm_mode', course_name=actual)
    actions, reason, ctx = _exam_trace([listing, details, _exam_page('exam_list', 'close_exams'), mode], target)
    assert (actions, reason) == ([action, 'close_exam_detail', 'close_exams', 'confirm_mode'], 'offline_end')
    assert ctx['selected_course_name'] == actual


def test_auto_free_course_does_not_win_over_unfinished_or_unknown_course():
    auto = {'mode': 'start', 'plant_options': plant_plan.validate({})}
    free = dict(course_id='7', course_name='自由课程', status='未挑战', locked=False, action_id='course_7')
    other = dict(course_id='3', course_name='中距离课程', status='未挑战', locked=False, action_id='course_3')
    listing = _exam_page('exam_list', 'course_7', all_courses_seen=True, course_rows=[free, other])
    listing['actions']['course_3'] = {'point': [460, 600]}
    assert runner.choose_action('start', listing, auto) == 'course_3'
    for status in ('未挑战', '无成绩', None):
        other['status'] = status
        with pytest.raises(RuntimeError):
            live.authorize_action('course_7', listing, auto)
    other['status'] = '良'
    with pytest.raises(RuntimeError):
        live.authorize_action('course_7', {**listing, 'all_courses_seen': False}, auto)
    live.authorize_action('course_7', listing, auto)


@pytest.mark.parametrize('action', ['confirm_exam', 'confirm_mode'])
def test_automatic_free_course_must_have_been_selected_from_list(action):
    page = 'exam_mode' if action == 'confirm_mode' else 'exam_detail'
    obs = _exam_page(page, action, course_name='自由课程', exam_selection_applied=False)
    ctx = {'mode': 'start', 'plant_options': plant_plan.validate({}), 'exam_selected': action == 'confirm_mode'}
    with pytest.raises(RuntimeError, match='free_course_not_verified'):
        live.authorize_action(action, obs, ctx)
    live.authorize_action(action, obs, {**ctx, 'pending_exam_course': '自由课程'})
    live.authorize_action(action, obs, {**ctx, 'plant_options': plant_plan.validate({'exam_course': '自由'})})


def test_exam_clicked_course_must_match_automatic_detail_even_if_badge_is_acceptable():
    row = dict(course_id='3', course_name='中距离课程', action_id='course_3', locked=False, status='未挑战')
    listing = _exam_page('exam_list', 'course_3', course_rows=[row])
    pending = _exam_page('exam_detail', 'confirm_exam', course_name='英里课程', exam_selection_applied=False)
    actions, reason, context = _exam_trace([listing, pending])
    assert (actions, reason) == (['course_3'], 'selected_course_mismatch')
    assert not context.get('exam_selected')
