"""Offline public Pacer: a historical slot remains editable, never executable."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / 'pacer' / 'backend'
ENDPOINT = '127.0.0.1:16416'
MISSING = '99.99_unavailable_slot'


@pytest.fixture(params=['career', 'cut'])
def slots(request, tmp_path, monkeypatch):
    with backend_imports(BACKEND):
        from core import career_panel_presets as career, cut_panel_presets as cut
        from core.auto_trainer import larc_strategy_versions as versions
        from core.career_workflow_library import LibraryStore
        from desktop import larc_ai_status
        from scripts.larc_pacer_standalone_host_parts.host import StandaloneHost
        from scripts.larc_panel_setup import prepare_panel_policy

        monkeypatch.setattr(larc_ai_status, 'for_host', lambda *a, **kw: {})
        mode = request.param
        host = StandaloneHost(tmp_path, root=tmp_path, lease=SimpleNamespace(probe=lambda *_: None),
                              immutable_career_settings=True)
        host._connection_endpoint = ENDPOINT
        host._center_enabled = True
        host._view_mode = mode
        host._successful_batch = host._successful_career = host._realtime_luck = None
        host._panel_presets = cut.CutPanelPresets(tmp_path, ENDPOINT, lambda: [])
        host._career_presets = career.CareerPanelPresets(tmp_path, ENDPOINT, host._panel_presets)
        store = host._career_presets if mode == 'career' else host._panel_presets
        valid = store.payload()['slots'][0]['settings']
        old = deepcopy(valid)
        old['larc_policy'] = {'variant': 'baseline', 'revision': MISSING,
                              'attribute_weights': {'stamina': 1.15}, 'after_target_credit': 0.65}
        data = dict(schema_version=career.SCHEMA if mode == 'career' else cut.SCHEMA,
                    selected_id=1, slots={'1': dict(settings=valid, saved=True),
                                          '2': dict(settings=old, saved=True, legacy_note='preserve')})
        store.path.parent.mkdir(parents=True, exist_ok=True)
        store.path.write_text(json.dumps(data), encoding='utf8')
        yield SimpleNamespace(mode=mode, store=store, host=host, data=data, old=old, valid=valid,
                              library=LibraryStore(tmp_path), current=versions.CURRENT_REVISION,
                              prepare=prepare_panel_policy)


def test_list_and_disconnected_snapshot_read_all_slots_without_mutation(slots):
    before = slots.store.path.read_bytes()
    for action in ('list', 'configuration_snapshot'):
        response = slots.host.dispatch(dict(action=action, mode=slots.mode, endpoint=ENDPOINT))
        payload = response[slots.mode + '_presets']
        first, second, third = payload['slots']
        assert payload['selected_id'] == 1 and payload['metadata_warning']
        assert first['settings']['larc_policy']['revision'] == slots.current
        assert second['unavailable_revision'] == MISSING
        assert second['settings']['larc_policy'] == slots.old['larc_policy']
        assert 'unavailable_revision' not in first and 'unavailable_revision' not in third
    assert slots.store.path.read_bytes() == before


def test_legacy_only_first_read_preserves_history_and_resolves_other_slots(slots):
    mode = 'direct_career' if slots.mode == 'career' else 'cut_preserve'
    before = slots.store.path.read_bytes()
    library = slots.library.load(initial_policies={})
    choice = next(m for m in library['modes'] if m['id'] == mode)
    stale = next(p for p in choice['profiles'] if p['id'] == 'legacy-2')
    assert stale['policies']['default'][slots.mode + '_options']['larc_policy'] == slots.old['larc_policy']
    assert slots.library.resolve(mode, 'legacy-1')
    with pytest.raises(ValueError, match='larc_policy_revision_unknown'):
        slots.library.resolve(mode, 'legacy-2')
    assert slots.store.path.read_bytes() == before and not slots.library.path.exists()


def test_selected_old_slot_seed_does_not_taint_unrelated_mode(slots):
    slots.store.select(2)
    before = slots.store.path.read_bytes()
    seed = {'default': {mode + '_options': store.payload()['slots'][1]['settings']
                        for mode, store in [('career', slots.host._career_presets),
                                            ('cut', slots.host._panel_presets)]}}
    original = deepcopy(seed)
    library = slots.library.load(initial_policies=seed)
    selected = 'direct_career' if slots.mode == 'career' else 'cut_preserve'
    other = 'cut_preserve' if slots.mode == 'career' else 'direct_career'
    by_mode = {row['id']: row for row in library['modes']}
    active = next(profile for profile in by_mode[selected]['profiles'] if profile['id'] == 'legacy-2')
    assert active['policies']['default'][slots.mode + '_options']['larc_policy'] == slots.old['larc_policy']
    assert MISSING not in json.dumps(by_mode[other])
    assert seed == original and slots.store.path.read_bytes() == before


def test_select_copy_and_switch_revision_explicitly(slots):
    store = slots.store
    stale = store.select(2)['slots'][1]['settings']
    store.save(1, slots.valid)
    copied = store.save(3, stale)['slots'][2]['settings']
    assert copied['larc_policy'] == slots.old['larc_policy']
    assert json.loads(store.path.read_bytes())['slots']['2'] == slots.data['slots']['2']
    with pytest.raises(ValueError, match='larc_policy_revision_unknown'):
        slots.prepare(copied['larc_policy'], task_mode=slots.mode)
    without_policy = {key: value for key, value in stale.items() if key != 'larc_policy'}
    assert store.save(2, without_policy)['slots'][1]['unavailable_revision'] == MISSING
    replaced = deepcopy(stale)
    replaced['larc_policy']['revision'] = slots.current
    updated = store.save(2, replaced)['slots']
    assert 'unavailable_revision' not in updated[1]
    assert updated[1]['settings']['larc_policy']['revision'] == slots.current
    assert updated[2]['unavailable_revision'] == MISSING
    assert slots.prepare(updated[1]['settings']['larc_policy'], task_mode=slots.mode)


def test_no_new_unknown_revisions_or_invalid_slot_fields(slots):
    before = slots.store.path.read_bytes()
    new = deepcopy(slots.old)
    new['larc_policy']['revision'] = '99.98_never_saved'
    with pytest.raises(ValueError, match='larc_policy_revision_unknown'):
        slots.store.save(1, new)
    invalid = deepcopy(slots.old)
    if slots.mode == 'career':
        invalid['max_actions'] = -1
    else:
        invalid['cut']['support_deck'] = -1
    with pytest.raises(ValueError):
        slots.store.save(2, invalid)
    assert slots.store.path.read_bytes() == before
