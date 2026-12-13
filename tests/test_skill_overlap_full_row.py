"""A bottom crop and its next-page replacement must not compete on OCR noise."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def parser(request, monkeypatch):
    original = sys.modules.copy()
    for name in tuple(original):
        if name == 'core' or name.startswith('core.'):
            sys.modules.pop(name)
    monkeypatch.syspath_prepend(str(ROOT / request.param))
    try:
        from core import skill_acquisition_parser as api
        yield api
    finally:
        for name in list(sys.modules):
            if name == 'core' or name.startswith('core.'):
                sys.modules.pop(name)
        sys.modules.update({k:v for k,v in original.items() if k == 'core' or k.startswith('core.')})


def rows():
    def make(page, idx, y, end, text):
        box = [30, y, 690, end]
        source = f'page_{page:02}.png'
        ev = dict(page_index=page, row_index=idx, source_page=source,
                  normalized_row_bbox=box, row_bbox=box, description_ocr_raw=text)
        return dict(name='大姐头气质', rarity='gold', frame='gold', cost=204,
                    description=text, hint_level=None, discount_percent=None,
                    acquired=False, plus_available=True, minus_state='disabled',
                    source_pages=[source], source_evidence=[ev], icon_crop=f'{page}.png',
                    confidence=.99 if page == 12 else .9678,
                    field_confidence=dict(name=.9983, cost=.95, structure=.95),
                    unknown_reason=['row_partially_visible'] if page == 12 else [])
    return (make(12, 2, 930, 1029, '试图赶超时速度提升 K英里'),
            make(13, 1, 566, 731, '试图赶超时速度提升 <英里>'))


@pytest.mark.parametrize('reverse', [False, True])
def test_full_row_owns_fields_and_both_sources_survive(parser, reverse):
    cropped, full = rows()
    entries = [full, cropped] if reverse else [cropped, full]
    before = deepcopy(entries)
    merged, = parser.deduplicate_skill_entries(entries)
    assert entries == before
    assert not merged['unknown_reason']
    assert (merged['description'], merged['icon_crop']) == (full['description'], full['icon_crop'])
    assert merged['source_evidence'] == [item['source_evidence'][0] for item in entries]
    observed = parser.build_skill_planner_observation(
        {'current_skill_points':2794, 'skills':[merged]}, name_to_skill_id={'大姐头气质':'cn:大姐头气质'})
    available, = observed['available_skills']
    assert available['display_cost'] == 204


def test_other_names_and_angular_badge_noise(parser):
    partial, full = rows()
    for row in (partial,full):
        row['name'] = '另一项技能'
    partial['description'] = '在弯道上速度略微提升 x短距离'
    full['description'] = '在弯道上速度略微提升〈短距离〉'
    merged, = parser.deduplicate_skill_entries([partial,full])
    assert not merged['unknown_reason'] and merged['description'] == full['description']


@pytest.mark.parametrize('change', [
    {'cost':203}, {'rarity':'normal'}, {'plus_available':False}, {'acquired':True},
    {'hint_level':2}, {'description':'试图赶超时速度下降 K英里'},
    {'description':'试图赶超时速度提升 K中距离'}, {'description':'不同技能效果'},
    {'description':'试图赶超时速度提升 2英里'},
])
def test_actual_conflicts_are_not_repaired_as_badge_noise(parser, change):
    partial, full = rows()
    merged, = parser.deduplicate_skill_entries([{**partial, **change}, full])
    assert 'row_partially_visible' in merged['unknown_reason']


def test_no_promotion_without_corresponding_adjacent_full_row(parser):
    partial, full = rows()
    full['source_evidence'][0]['page_index'] = 14
    for entries in ([partial], [partial, full]):
        merged, = parser.deduplicate_skill_entries(entries)
        assert 'row_partially_visible' in merged['unknown_reason']
    assert len(parser.deduplicate_skill_entries([partial, dict(full, name='要强')])) == 2


def test_two_complete_conflicting_rows_cannot_override_a_clip(parser):
    partial, full = rows()
    conflict = dict(full, description='试图赶超时速度提升 <中距离>')
    merged, = parser.deduplicate_skill_entries([partial, full, conflict])
    assert 'row_partially_visible' in merged['unknown_reason']


def test_noise_in_effect_body_is_not_treated_as_a_tag(parser):
    partial, full = rows()
    partial['description'] = '试图赶超时K速度提升 英里'
    merged, = parser.deduplicate_skill_entries([partial, full])
    assert 'row_partially_visible' in merged['unknown_reason']


def test_unrelated_uncertainty_on_full_row_survives(parser):
    partial, full = rows()
    full['unknown_reason'] = ['description_low_confidence_requires_review']
    merged, = parser.deduplicate_skill_entries([partial, full])
    assert merged['unknown_reason'] == full['unknown_reason']
