"""Regression for a completed row that also has a retained clipped source."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
GOLD = 'cn:热度飙升！'


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def promoter(request):
    """Exercise both public Base and the installed Pacer bridge re-export."""
    module_path = ROOT / request.param / 'core/skill_purchase_plan_promotion.py'
    saved_path = list(sys.path)
    def owned(name):
        return name == 'core' or name.startswith('core.') or name in {
            'test_skill_promoter_alignment', '_main_core_skill_purchase_plan_promotion'}
    saved_modules = {name: module for name, module in sys.modules.items() if owned(name)}
    for name in list(sys.modules):
        if owned(name):
            sys.modules.pop(name, None)
    sys.path.insert(0, str(module_path.parent.parent))
    spec = importlib.util.spec_from_file_location('test_skill_promoter_alignment', module_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        for name in list(sys.modules):
            if owned(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path


def _fixture():
    partial = {'source_page': 'page_19.png', 'page_index': 19, 'row_index': 2,
               'row_bbox': [30, 908, 690, 1029]}
    full = {'source_page': 'page_20.png', 'page_index': 20, 'row_index': 0,
            'row_bbox': [30, 511, 690, 676]}
    sources = [partial, full]
    context = {'target_mode': 'race', 'race_profile': {'distance_type': 'middle', 'style': 'leader'}}
    candidate = {'skill_id': GOLD, 'display_cost': 252, 'cost_basis': 'observed_final',
                 'recognition_confidence': .95, 'observed_hint_level': 3,
                 'observed_discount_percent': 30, 'source_evidence': deepcopy(sources),
                 'identity_binding': {'status': 'auto_confirmed', 'confidence': .95, 'margin': .42,
                                      'evidence_dimensions': 5, 'evidence': {'name': .8571,
                                      'description': 1., 'cost': 1., 'rarity': 1., 'icon_color': 1.}}}
    row = {'name': '热度升', 'description': '在赛事中期进行名次争夺时 速度提升<泥地>',
           'rarity': 'gold', 'cost': 252, 'hint_level': 3, 'discount_percent': 30,
           'acquired': False, 'plus_available': True, 'minus_state': 'disabled',
           'row_fingerprint': 'current-run-gold', 'unknown_reason': [],
           'field_confidence': {'structure': 1., 'cost': .99, 'hint': .98},
           'source_evidence': deepcopy(sources)}
    purchase = {'skill_id': GOLD, 'name': '热度飙升！', 'type': 'speed', 'rarity': 'gold',
                'display_cost': 252, 'final_cost': 252, 'risk_flags': []}
    report = {'build_context_provided': True,
              'inventory_packet': {'build_context': context},
              'verdict': {'parser_verdict': 'PARSER_READY', 'planner_verdict': 'PLANNER_READY',
                          'capture_binding_accepted': True, 'current_skill_points': 2706},
              'planner_observation': {'current_skill_pt': 2706,
                    'pricing_contract': 'display_cost_is_observed_final; do_not_apply_hint_discount_again',
                    'available_skills': [candidate]},
              'parser_manifest': {'current_skill_points': 2706, 'skills': [row]},
              'planner_dry_run': {'executed': True, 'status': 'ok', 'target_mode': 'race',
                    'trigger': 'final_build', 'risk_flags': [], 'purchases': [purchase],
                    'spent_skill_pt': 252, 'remaining_skill_pt': 2454,
                    'resource_checks': {'uses_skill_points_only': True, 'uses_carrots': False,
                                        'uses_clocks': False, 'uses_paid_currency': False}},
              'batch_plan': {'items': [{'action_id': GOLD, 'skill_id': GOLD, **full}]}}
    db = {'skills': [{'name': '热度飙升！', 'rare': 'レア'}]}
    return report, context, db, full


def _promote(promoter, report, context, db):
    return promoter.promote_planner_final_skill_plan(
        report=report, build_context=context, external_skill_db=db,
        source_report_sha256='a' * 64, session_id='sample', capture_batch_id='sample-capture')


def test_review_tracks_planner_full_row_not_first_clipped_source(promoter):
    report, ctx, db, full = _fixture()
    result = _promote(promoter, report, ctx, db)
    purchase = result['plan']['purchases'][0]
    review = result['review']['reviewed_rows'][purchase['source_row_fingerprint']]
    assert purchase['purchase_binding']['source_binding'] == review['source_binding'] == full
    assert purchase['observed_final_cost'] == 252
    assert purchase['hint'] == {'level': 3, 'discount_percent': 30}


@pytest.mark.parametrize(('field', 'wrong'), [('cost', 126), ('rarity', 'normal'), ('discount_percent', 40)])
def test_still_rejects_semantic_row_conflicts(promoter, field, wrong):
    report, ctx, db, _ = _fixture()
    report['parser_manifest']['skills'][0][field] = wrong
    with pytest.raises(ValueError, match=f'parser_row_{field}_mismatch'):
        _promote(promoter, report, ctx, db)


def test_legacy_alternate_evidence_does_not_create_new_stop(promoter):
    report, ctx, db, _ = _fixture()
    report['batch_plan']['items'][0]['row_index'] = 1
    result = _promote(promoter, report, ctx, db)
    purchase = result['plan']['purchases'][0]
    assert purchase['purchase_binding']['source_binding']['page_index'] == 19
    assert purchase['observed_final_cost'] == 252
