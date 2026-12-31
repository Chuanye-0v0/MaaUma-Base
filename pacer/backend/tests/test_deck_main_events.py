"""Tests for UAF support-card backfill and deck_main_events in larc_event_catalog."""
from pathlib import Path
import sys

import pytest

PACER_BACKEND = Path(__file__).resolve().parents[1]
if str(PACER_BACKEND) not in sys.path:
    sys.path.insert(0, str(PACER_BACKEND))


def _has_uaf_end_data() -> bool:
    root = PACER_BACKEND / 'data' / 'cn_uaf_end'
    return (root / 'supports.json').is_file() and (root / 'events.json').is_file()


def _with_app_data_if_needed(monkeypatch):
    """Allow pure-source git worktrees to locate cn_uaf_end data from local personal app."""
    if _has_uaf_end_data():
        return True
    fallback = Path(r'E:\uma\.worktrees\account-cycle-card-desktop-e\apps\maauma-two-emulator-0.5.0\pacer\backend')
    if not (fallback / 'data' / 'cn_uaf_end' / 'events.json').is_file():
        return False
    import core.auto_trainer.larc_event_catalog as cat
    real_loader = cat._load_uaf_end_support_bundle.__wrapped__

    def patched_loader():
        import json
        root = fallback / 'data' / 'cn_uaf_end'
        supports_raw = json.loads((root / 'supports.json').read_bytes()).get('entries', [])
        events_raw = json.loads((root / 'events.json').read_bytes()).get('entries', [])
        skills_map = {}
        for sk in json.loads((root / 'skills.json').read_bytes()).get('entries', []):
            sid = str(sk.get('skill_id') or '')
            sname = sk.get('name') or sk.get('name_tw') or sk.get('name_ja') or ''
            if sid and sname:
                skills_map[sid] = sname
        supports_map = {str(s['card_id']): s for s in supports_raw if s.get('card_id')}
        return supports_map, events_raw, skills_map

    cat._load_uaf_end_support_bundle.cache_clear()
    cat.event_catalog.cache_clear()
    monkeypatch.setattr(cat, '_load_uaf_end_support_bundle', patched_loader)
    from core.skill_knowledge import SkillKnowledgeLibrary
    from core.support_card_knowledge import SupportCardKnowledgeLibrary
    import json
    skill_path = fallback / 'data' / 'skills' / 'cn_larc_end' / 'cn_skill_master.json'
    sup_path = fallback / 'data' / 'support_knowledge' / 'cn_larc_end' / 'support_library.json'
    skills = SkillKnowledgeLibrary(json.loads(skill_path.read_text(encoding='utf-8')))
    lib = SupportCardKnowledgeLibrary(json.loads(sup_path.read_text(encoding='utf-8')), skills=skills)
    monkeypatch.setattr(cat, 'default_library', lambda: lib)
    monkeypatch.setattr(cat, 'load_reviewed_events', lambda: [])
    return True


def test_deck_main_events_and_backfill(monkeypatch):
    import core.auto_trainer.larc_event_catalog as cat
    if not _with_app_data_if_needed(monkeypatch):
        pytest.skip('cn_uaf_end data files not available')

    res = cat.deck_main_events(['30161', '30016', '30141', '30187', '30188'])
    by_id = {c['card_id']: c for c in res['cards']}
    assert set(by_id) == {'30161', '30016', '30141', '30187', '30188'}

    # 30016 (Super Creek) has no branching continuous chain events
    assert by_id['30016']['events'] == []

    # 30161 (El Condor Pasa) includes stage 1 & 3, excludes 801... random events
    sids_30161 = {str(e['story_id']) for e in by_id['30161']['events']}
    assert {'830161001', '830161003'} <= sids_30161
    assert not any(s.startswith('801') for s in sids_30161)

    # 30187 (Orfevre) backfilled from cn_uaf_end
    evs_30187 = {str(e['story_id']): e for e in by_id['30187']['events']}
    assert {'830187001', '830187002'} <= set(evs_30187)
    assert not any(s.startswith('801') for s in evs_30187)
    for opt in evs_30187['830187001']['options']:
        assert opt['effects'] and opt['effects'] != '收益资料未整理'

    # 30188 (Ryoka Tsurugi friend card) backfilled with 809044001/004/007
    evs_30188 = {str(e['story_id']): e for e in by_id['30188']['events']}
    assert {'809044001', '809044004', '809044007'} <= set(evs_30188)
    assert '解锁外出' in evs_30188['809044004']['options'][0]['effects']

    # search_events finds backfilled cards too
    assert cat.search_events('黄金巨匠')['total'] > 0
    assert cat.search_events('都留岐凉花')['total'] > 0

    cat.event_catalog.cache_clear()
