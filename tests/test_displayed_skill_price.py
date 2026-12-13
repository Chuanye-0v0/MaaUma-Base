"""Observed net Pt is authoritative. Catalog prices only corroborate identity."""
import importlib
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['backend','pacer/backend/bridges/skills/backend','pacer/backend'])
def core(request, monkeypatch):
    names = ('core','config','desktop','scripts')
    saved = {k:v for k,v in sys.modules.items() if k.split('.')[0] in names}
    for k in saved:
        sys.modules.pop(k)
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:16384')
    monkeypatch.syspath_prepend(str(ROOT/request.param))
    try:
        resolver = importlib.import_module('core.skill_name_resolver')
        parser = importlib.import_module('core.skill_acquisition_parser')
        yield resolver, parser
    finally:
        for k in tuple(sys.modules):
            if k.split('.')[0] in names:
                sys.modules.pop(k)
        sys.modules.update(saved)


def offer(cost):
    proof = dict(value=cost, source='rapidocr', confidence=.99988)
    return dict(name='紫电一闪', description='直线上速度提升<短距离>', cost=cost,
                hint_level=1, discount_percent=10, rarity='gold', plus_available=True,
                acquired=False, unknown_reason=[], source_pages=['5.png','6.png'],
                source_evidence=[dict(page_index=i,row_index=1,source_page=f'{i}.png',
                                      normalized_row_bbox=[30,566,690,731],row_bbox=[30,566,690,731],
                                      cost_evidence=proof) for i in [5,6]],
                cost_evidence=proof, field_confidence=dict(name=.9996,description=.9862,structure=.95,cost=.95),
                confidence=.97)


def candidate():
    return dict(name='紫电一闪', skill_id='cn:紫电一闪', description='直线上速度提升<短距离>',
                rarity='gold', icon_color='yellow', base_cost=360, relations={},
                upgrade_cost_layers=[(100,30),(110,0),(150,None)])


@pytest.mark.parametrize('budget, cost',[(2098,282),(284,212)])
def test_reliable_price_overrides_inaccurate_chain_math(core, monkeypatch, budget, cost):
    resolver, parser = core
    row = offer(cost)
    cand = candidate()
    monkeypatch.setattr(resolver,'_classify_icon_color',lambda path:'yellow')
    assert resolver._cost_score(row,cand) == 0
    resolved = resolver.resolve_skill_manifest(dict(skills=[row],current_skill_points=budget),[cand])
    current = resolved['skills'][0]
    assert current['skill_id'] == 'cn:紫电一闪'
    top = current['name_resolution']['candidates'][0]
    assert top['hard_conflicts'] == [] and top['evidence'].get('cost') != 1
    observed = parser.build_skill_planner_observation(resolved,name_to_skill_id={'紫电一闪':cand['skill_id']})
    one, = observed['available_skills']
    assert one['display_cost'] == cost and one['cost_basis'] == 'observed_final'
    assert observed['current_skill_pt'] == budget


def test_observed_price_does_not_depend_on_badge_or_price_catalog(core,monkeypatch):
    resolver, parser = core
    monkeypatch.setattr(resolver,'_classify_icon_color',lambda path:'yellow')
    row = dict(offer(199), name='测试速度',hint_level=None,discount_percent=None)
    cand = dict(candidate(), name='测试速度',skill_id='cn:测试速度',base_cost=450)
    resolved=resolver.resolve_skill_manifest(dict(skills=[row],current_skill_points=200),[cand])
    assert resolved['skills'][0]['skill_id']=='cn:测试速度'
    assert resolved['skills'][0]['cost']==199


def test_display_price_does_not_grant_identity_or_permission(core,monkeypatch):
    resolver,parser = core
    monkeypatch.setattr(resolver,'_classify_icon_color',lambda path:'yellow')
    def resolve(row,catalog):
        return resolver.resolve_skill_manifest(dict(skills=[row],current_skill_points=300),catalog)
    for conflict in (dict(rarity='normal'),dict(icon_color='green')):
        assert not resolve(offer(212),[dict(candidate(),**conflict)])['skills'][0].get('skill_id')
    tied=[candidate(),dict(candidate(),skill_id='cn:同名未消歧')]
    assert not resolve(offer(212),tied)['skills'][0].get('skill_id')
    for row in (dict(offer(212),unknown_reason=['row_partially_visible']),
                dict(offer(212),cost=None,cost_evidence=None)):
        observation=parser.build_skill_planner_observation(resolve(row,[candidate()]),
                                                            name_to_skill_id={'紫电一闪':'cn:紫电一闪'})
        assert not observation['available_skills']


def test_conflicting_catalog_cost_alone_is_not_negative_identity_evidence(core):
    resolver, _ = core
    # No icon is retained in some offline receipts. Don't manufacture a
    # positive cost match or require reading the discount to trust net Pt.
    skill = dict(offer(212), hint_level=None, discount_percent=None)
    scored = resolver._score_candidate(skill, candidate(), None)
    assert 'cost' not in scored['hard_conflicts']
    assert 'cost' not in scored['evidence']
    assert scored['evidence']['name'] == scored['evidence']['description'] == 1.0
    assert scored['score'] == 1.0
