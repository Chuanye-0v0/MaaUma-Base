"""Public synthetic regression for an explicitly disabled skill-learning task."""
import hashlib
import importlib
import os
from pathlib import Path
import sys
import time

import pytest


@pytest.fixture
def backend_modules(monkeypatch):
    root = Path(__file__).resolve().parents[1] / 'backend'
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:5555')
    try:
        yield (importlib.import_module('core.autonomous_training.harvest'),
               importlib.import_module('core.autonomous_training.live'))
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def _source(tmp_path):
    frame = tmp_path / 'frame.bin'
    frame.write_bytes(b'synthetic frame receipt')
    now = int(time.time() * 1000)
    return {'page': 'skills', 'endpoint': '127.0.0.1:5555',
            'skill_list_navigation_verified': True, 'current_skill_points': 800,
            'actions': {'return_harvest_skills': {'point': [80, 1180]}},
            'screenshot_path': str(frame), 'frame_sha256': hashlib.sha256(frame.read_bytes()).hexdigest(),
            'captured_at_unix_ms': now - 1, 'expires_at_unix_ms': now + 60000}


def _context():
    return {'mode': 'harvest', 'harvest_active': True, 'harvest_learn_skills': False}


def test_disabled_skill_learning_skips_list_and_allows_verified_free_return(backend_modules, tmp_path):
    harvest, live = backend_modules
    context = _context()
    ready = {'page': 'finish_ready', 'actions': {'open_skills': {}, 'finish_training': {}}, 'current_skill_points': 800}
    assert harvest.choose_harvest_action(ready, context) == 'finish_without_skills'
    source = _source(tmp_path)
    assert harvest.choose_harvest_action(source, context) == 'return_harvest_skills'
    live.authorize_action('return_harvest_skills', source, context)
    context['harvest_disabled_skill_return'] = {'submitted': True, 'source_current_skill_points': 800}
    assert harvest.choose_harvest_action(ready, context) == 'finish_without_skills'
    with pytest.raises(RuntimeError, match='skip_skills_return_points_changed'):
        harvest.choose_harvest_action({**ready, 'current_skill_points': 700}, context)


def test_disabled_return_does_not_override_pending_purchase_or_wrong_page(backend_modules, tmp_path):
    _, live = backend_modules
    source = _source(tmp_path)
    for changed in ({'harvest_skill_attempted': True}, {'finish_submitted': True},
                    {'harvest_disabled_skill_return': {'submitted': True}}):
        with pytest.raises(RuntimeError):
            live.authorize_action('return_harvest_skills', source, {**_context(), **changed})
    pending = {**source, 'actions': {**source['actions'], 'open_skill_confirmation': {'point': [350, 1100]}}}
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', pending, _context())
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', {**source, 'endpoint': '127.0.0.1:5557'}, _context())
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', {**source, 'expires_at_unix_ms': 0}, _context())
