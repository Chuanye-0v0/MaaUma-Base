"""Source-only boundary and synthetic saved-record recognition regressions."""
import ast
import hashlib
import io
import json
from pathlib import Path
import re
import runpy
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

REPO = Path(__file__).resolve().parents[1]
BRIDGE = REPO / 'pacer/backend/bridges/skills/backend'

# Public v0.7.7 source eec5297 and its shipped Base contain exactly these
# precomputed scanner assets. Never admit arbitrary NPZ files or user caches.
PUBLIC_INDEXES = {
    'backend/data/support_card_index.npz': (
        '87dc889708f6881752dbb1bf02d4293d64813acd3fedbd35e4ce1dcba123100c',
        'uma.support_card_index.v1', 354, 36),
    'backend/data/uma_portrait_index.npz': (
        'bb03e18c0d21fe3396ebc7beeb198927f2f3460dbabd7d85fa5eba103de071ac',
        'uma.portrait_index.v1', 224, 32),
}


def _check_public_index(path, relative):
    assert relative in PUBLIC_INDEXES, 'unapproved scanner index: ' + relative
    digest, schema, count, edge = PUBLIC_INDEXES[relative]
    assert not path.is_symlink()
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest, 'scanner index changed: ' + relative
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        support = schema == 'uma.support_card_index.v1'
        fields = {'schema_version', 'ids', 'templates'}
        if support:
            fields.update(('rarities', 'types'))
        assert set(data.files) == fields
        assert data['schema_version'].item() == schema
        assert data['templates'].shape == (count, edge, edge, 3)
        assert data['templates'].dtype == np.uint8
        ids = data['ids'].tolist()
        assert len(ids) == len(set(ids)) == count
        if support:
            catalog = REPO / 'knowledge-tools/data/knowledge/support-library.json'
            cards = json.loads(catalog.read_text(encoding='utf-8-sig'))['cards']
            public = {(c['card_id'], c['rarity'], c['type']) for c in cards}
            assert set(zip(ids, data['rarities'], data['types'], strict=True)) <= public
        else:
            # Use only the builder's offline ID collector, never fetch images.
            builder = runpy.run_path(str(REPO / 'backend/scripts/build_uma_portrait_index.py'))
            assert set(ids) <= set(builder['collect_costume_ids']())


def test_scanner_indexes_reject_user_cache_and_modified_payload(tmp_path):
    cache = tmp_path / 'portrait-cache.npz'
    cache.write_bytes((REPO / 'backend/data/uma_portrait_index.npz').read_bytes())
    with pytest.raises(AssertionError, match='unapproved scanner index'):
        _check_public_index(cache, 'backend/data/portrait-cache.npz')
    cache.write_bytes(cache.read_bytes() + b'unreviewed')
    with pytest.raises(AssertionError, match='scanner index changed'):
        _check_public_index(cache, 'backend/data/uma_portrait_index.npz')


def test_backend_and_agent_have_no_private_engine_or_user_payload():
    with backend_imports(REPO / 'backend', ('core',)):
        from core.current_profile import session_landing as observer
        assert Path(observer.__file__).resolve().is_relative_to(REPO / 'backend')
    secret = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{20,}\b')
    allowed_catalog_jsons = {
        'backend/core/page_assets/anchors.json',
        'backend/core/autonomous_training/plant_roster.json',
        'backend/runs/support-card-library/catalog.json',
    }
    for folder in [REPO / 'backend', REPO / 'agent']:
        for path in folder.rglob('*'):
            if not path.is_file() or '__pycache__' in path.parts:
                continue
            relative = path.relative_to(REPO).as_posix()
            assert not path.name.casefold().startswith('saved_name_'), 'bundled saved-record template: ' + relative
            is_allowed_source = path.suffix == '.py'
            is_allowed_json = path.suffix == '.json' and (
                relative.startswith('backend/config/')
                or relative.startswith('backend/data/')
                or relative in allowed_catalog_jsons
            )
            is_allowed_asset = bool(re.fullmatch(r'backend/core/(?:page_assets|[^/]+/assets)/[^/]+\.png', relative))
            if path.suffix == '.npz':
                _check_public_index(path, relative)
                is_allowed_asset = True
            assert is_allowed_source or is_allowed_json or is_allowed_asset, \
                'non-source/user payload: ' + relative
            assert path.name.casefold() not in {'private-service-auth.json', 'distribution-receipt.json',
                'mfa-accounts.json', 'control_token.json', 'credentials.json'}
            assert '/core/auto_trainer/' not in '/' + relative
            assert not re.search(r'/(?:larc_panel|larc_cut|larc_umaa)[^/]*\.py$', relative)
            if path.suffix != '.png' and relative not in PUBLIC_INDEXES:
                assert not secret.search(path.read_text(encoding='utf-8-sig')), 'credential literal: ' + relative
    # Launching a single account cannot select or fill a stored login.
    landing = Path(observer.__file__).read_text(encoding='utf8')
    for action in ('select_record', 'fill_username', 'fill_password', 'submit_login'):
        assert action not in landing
    for folder in (REPO / 'backend', BRIDGE):
        assert not list((folder / 'core/current_profile/assets').glob('saved_name_*.png'))
