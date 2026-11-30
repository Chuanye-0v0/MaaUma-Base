"""Safe local skill-prepare diagnostics, without real game inputs or reports."""
from contextlib import contextmanager
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

BASE = Path(__file__).resolve().parents[1] / 'backend'
ENDPOINT = '127.0.0.1:5555'


@contextmanager
def _modules(monkeypatch):
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'config', 'scripts'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    with monkeypatch.context() as scoped:
        scoped.syspath_prepend(str(BASE))
        scoped.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
        try:
            skills = importlib.import_module('core.autonomous_training.skills')
            harvest = importlib.import_module('core.autonomous_training.harvest_skills')
            assert Path(skills.__file__).resolve() == BASE / 'core/autonomous_training/skills.py'
            assert Path(harvest.__file__).resolve() == BASE / 'core/autonomous_training/harvest_skills.py'
            yield skills, harvest
        finally:
            for name in list(sys.modules):
                if relevant(name):
                    sys.modules.pop(name, None)
            sys.modules.update(saved)


@pytest.mark.parametrize('error,expected_code', [
    (ValueError('harvest_style_candidates_invalid'), 'harvest_style_candidates_invalid'),
    (ValueError('prior_owned_skill_ids_invalid'), 'prior_owned_skill_ids_invalid'),
    (ValueError(r'Z:\fixture\personal-token'), 'planner_value_error_unclassified'),
    (OSError('personal-token'), None),
])
def test_planner_failure_persists_and_propagates_only_bounded_error_code(tmp_path, monkeypatch, error, expected_code):
    with _modules(monkeypatch) as (skills, harvest):
        result = skills._planner_failure(tmp_path / 'prepare', error, {}, tmp_path / 'capture_manifest.json')
        assert result['reason'] == 'skill_planner_failed'
        assert result['detail'] == type(error).__name__
        assert result.get('error_code') == expected_code
        assert result['purchase_executed'] is False and result['tap_count'] == 0
        serialized = Path(result['report_path']).read_text(encoding='utf-8')
        assert 'personal-token' not in serialized
        assert json.loads(serialized) == result
        catalog = tmp_path / 'catalog.json'
        catalog.write_text('{}', encoding='utf-8')
        with patch.object(harvest, 'prepare_skills', return_value=result), patch.object(harvest, 'harvest_eligible_skill_ids', return_value=set()):
            outer = harvest.learn_harvest_skills(object(), tmp_path, {'planner_catalog': str(catalog)}, execute=True, expected_endpoint=ENDPOINT)
        assert outer['ok'] is False and outer['reason'] == 'skill_prepare_not_ready'
        assert outer['prepare_failure']['detail'] == type(error).__name__
        assert outer['prepare_failure'].get('error_code') == expected_code
        assert 'personal-token' not in json.dumps(outer, ensure_ascii=False)
