"""Regression tests: legacy retired modes stay read-only and cannot execute."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / 'pacer/backend'
if str(PACER) not in sys.path:
    sys.path.insert(0, str(PACER))

from core.auto_trainer.ordinary_career_start import OrdinaryStartConfig, OrdinaryStartRoute, OrdinaryStartSession
from core.career_execution_guard import UNSUPPORTED_MESSAGE, reject_unsupported, require_document, require_mode
from core.panel_history import legacy_archive_records, legacy_archive_snapshot, read_legacy_archive


@pytest.mark.parametrize('mode', ['cut_preserve', 'cut_then_career', 'ss_sieve_cycle', 'ace_career_cycle'])
def test_execution_guard_rejects_retired_modes(mode):
    with pytest.raises(ValueError, match='常规育成或历战种马'):
        require_mode(mode)


def test_execution_guard_rejects_restart_and_gamble_options():
    doc = {
        'id': 'direct_career',
        'template_id': 'direct_career',
        'purpose_id': 'direct_career',
        'run_graph': {'nodes': [
            {'id': 'a', 'kind': 'entry'},
            {'id': 'b', 'kind': 'career', 'policy': 'default'},
            {'id': 'c', 'kind': 'finish'},
        ]},
        'policies': {'default': {'career_options': {
            'cut': {'enabled': True},
        }}},
    }
    with pytest.raises(ValueError):
        require_document(doc)

    gamble_doc = json.loads(json.dumps(doc))
    gamble_doc['policies']['default']['career_options'] = {
        'event_preferences': {'mei_unlock_policy': {'mode': 'gamble_when_low'}},
    }
    with pytest.raises(ValueError, match='黄帽解锁'):
        require_document(gamble_doc)


def test_legacy_archive_is_read_only_and_never_resumable(tmp_path):
    batch = tmp_path / 'runs/cut_20261201_000001'
    batch.mkdir(parents=True)
    payload = {
        'schema_version': 'uma.cut_farming_session.v1',
        'status': 'stopped',
        'config': {'device_port': 16384, 'max_attempts': 10, 'max_tp_items': 1, 'max_carrots': 0},
        'attempts': [{'run_id': 'larc_panel_old', 'run_root': str(batch / 'attempts/larc_panel_old')}],
        'stop': {'reason': 'manual_stop'},
    }
    (batch / 'cut_farming.json').write_text(json.dumps(payload), encoding='utf-8')

    path, data, cfg = read_legacy_archive(batch, root=tmp_path, endpoint='127.0.0.1:16384')
    assert path == batch.resolve()
    snap = legacy_archive_snapshot(path, data, cfg)
    assert snap['can_resume'] is False
    assert snap['read_only_archive'] is True
    assert snap['resume_reason'] == UNSUPPORTED_MESSAGE

    rows = legacy_archive_records(tmp_path, '127.0.0.1:16384')
    assert len(rows) == 1
    assert rows[0]['mode'] == 'legacy_archive'
    assert rows[0]['can_resume'] is False


def test_ordinary_start_route_rejects_abandon_phase(tmp_path):
    cfg = OrdinaryStartConfig.from_dict({
        'character_id': '103102',
        'character_name': '艾尼风神',
        'device_port': 16384,
    })
    session = OrdinaryStartSession(tmp_path / 'prep', cfg)
    route = OrdinaryStartRoute(session)
    with pytest.raises(ValueError, match='ordinary_start_phase_invalid'):
        route(None, tmp_path / 'pages', start_phase='abandon')


def test_check_source_and_build_forbid_retired_cut_paths():
    import importlib.util

    def load(rel, name):
        spec = importlib.util.spec_from_file_location(name, ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    cs = load('scripts/check_source.py', 'check_source_mod')
    bd = load('scripts/build.py', 'build_mod')
    for rel in (
        'pacer/backend/core/auto_trainer/cut_restart_route.py',
        'pacer/backend/core/auto_trainer/cut_farming.py',
        'pacer/backend/core/auto_trainer/ace_graduation.py',
        'pacer/backend/core/auto_trainer/cut_training_failure.py',
        'pacer/backend/core/auto_trainer/cut_condition_probe.py',
        'pacer/backend/core/cut_panel_presets.py',
        'pacer/backend/scripts/larc_umaa_cut.py',
        'pacer/backend/scripts/larc_cut_standalone_host.py',
    ):
        assert rel in cs.FORBIDDEN_PATHS, rel
        assert rel in bd.FORBIDDEN_RELEASE_MEMBERS, rel
        assert not (ROOT / rel).exists(), f'retired file still exists: {rel}'

    entry_names = {label for label, _ in cs.FORBIDDEN_RETIRED_ENTRIES}
    assert {'CutRestartRoute', 'CutFarmingConfig', 'CutFarmingHook',
            'larc_ss_sieve_pre_action', 'choose_abandon', 'confirm_abandon'} <= entry_names
