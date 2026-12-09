"""Tests for the read-only support card library scanner, catalog matching, toolbox sync, and API."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO / 'backend'
TOOLS_ROOT = REPO / 'knowledge-tools'
for path in (BACKEND_ROOT, TOOLS_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from core.support_library.card_inventory import (  # noqa: E402
    load_support_catalog_cards,
    match_catalog_card,
    read_card,
)
from core.support_library.scanner import (  # noqa: E402
    _safe_step,
    is_read_only_action,
    scan_support_library,
)
from desktop import support_box_api  # noqa: E402
from desktop.support_box_jobs import sync_scanned_cards_to_toolbox  # noqa: E402
from hub import api as hub_api  # noqa: E402


def _blank_card_image():
    return np.zeros((1280, 720, 3), dtype=np.uint8)


def _tok(text, bbox, confidence=0.98):
    return {'text': text, 'bbox': bbox, 'confidence': confidence}


def test_read_card_extracts_level_and_preserves_fields():
    image = _blank_card_image()
    tokens = [
        _tok('超稀有', [50, 225, 95, 255]),
        _tok('[特雷森学园] 特别周', [30, 560, 300, 600]),
        _tok('Lv.45', [350, 180, 440, 210]),
        _tok('等级1', [490, 750, 560, 780]),
    ]
    info = read_card(image, tokens)
    assert info['full_name'] == '[特雷森学园] 特别周'
    assert info['rarity'] == 'SSR'
    assert info['level'] == 45
    assert info['variant_known'] is True

    # Falls back to x > 300 when y < 660 has no level token, and ignores > 50
    info_right = read_card(image, [_tok('等级99', [100, 200, 180, 230]), _tok('等级 30', [340, 670, 420, 700])])
    assert info_right['level'] == 30


def test_match_catalog_card_exact_ambiguous_and_unmatched():
    catalog = [
        {'card_id': '10001', 'name_zh_cn': '[特雷森学园]特别周', 'name_ja': '[トレセン学園]スペシャルウィーク', 'rarity': 'R', 'type': 'guts', 'aliases': ['普周']},
        {'card_id': '20001', 'name_zh_cn': '[日本第一的舞台]特别周', 'name_ja': '', 'rarity': 'SSR', 'type': 'speed', 'aliases': ['活动周']},
        {'card_id': '30001', 'name_zh_cn': '[重复卡]重名', 'name_ja': '', 'rarity': 'SR', 'type': 'speed', 'aliases': []},
        {'card_id': '30002', 'name_zh_cn': '【重复卡】 重名', 'name_ja': '', 'rarity': 'SR', 'type': 'speed', 'aliases': []},
    ]
    exact = match_catalog_card({'full_name': '【特雷森学园】 特别周', 'rarity': 'R', 'support_type': '根'}, catalog)
    assert exact['status'] == 'matched'
    assert exact['card_id'] == '10001'

    alias_hit = match_catalog_card({'full_name': '普周', 'rarity': 'R'}, catalog)
    assert alias_hit['status'] == 'matched'
    assert alias_hit['card_id'] == '10001'

    ambiguous = match_catalog_card({'full_name': '[重复卡]重名', 'rarity': 'SR', 'support_type': '速'}, catalog)
    assert ambiguous['status'] == 'ambiguous'
    assert ambiguous['card_id'] is None
    assert ambiguous['candidates'] == ['30001', '30002']

    unmatched = match_catalog_card({'full_name': '不存在的卡', 'rarity': 'SSR'}, catalog)
    assert unmatched['status'] == 'unmatched'
    assert unmatched['card_id'] is None

    real_catalog = load_support_catalog_cards()
    assert len(real_catalog) > 0


def test_read_only_action_allowlist_forbids_mutating_actions():
    for allowed in ('open_enhance', 'open_support', 'open_upgrade', 'open_breakthrough', 'close_help', 'open_sort', 'sort_rarity', 'confirm_sort', 'scroll_library', 'scroll_library_top', 'back', 'card_0', 'card_14'):
        assert is_read_only_action(allowed) is True

    class DummyDevice:
        def step(self, action_id, stop_event=None):
            raise AssertionError(f'should not execute {action_id}')

    for forbidden in ('request_breakthrough', 'confirm_breakthrough', 'request_upgrade', 'confirm_upgrade', 'max_breakthrough', 'max_upgrade', 'card_x'):
        assert is_read_only_action(forbidden) is False
        with pytest.raises(RuntimeError, match='forbidden_mutating_action'):
            _safe_step(DummyDevice(), forbidden)


class _FakeSupportDevice:
    def __init__(self, script):
        self.script = script
        self.index = 0
        self.steps = []

    def capture(self):
        return self.script['initial'][min(self.index, len(self.script['initial']) - 1)]

    def step(self, action_id, stop_event=None):
        self.steps.append(action_id)
        if action_id in self.script['nav']:
            obs = self.script['nav'][action_id]
            return {'ok': obs.get('page') != 'disconnected', 'observation': obs}
        if action_id == 'scroll_library':
            scrolls = self.script['scroll_obs']
            obs = scrolls.pop(0) if scrolls else self.script['end_obs']
            return {'ok': True, 'observation': obs}
        if action_id in self.script['slots']:
            obs = self.script['slots'][action_id]
            return {'ok': True, 'observation': obs}
        return {'ok': False, 'reason': 'action_not_allowed', 'observation': self.capture()}


def test_scan_support_library_navigates_dedups_and_stops_at_end():
    catalog = [
        {'card_id': '10001', 'name_zh_cn': '[特雷森学园]特别周', 'name_ja': '', 'rarity': 'R', 'type': 'guts', 'aliases': []},
        {'card_id': '20001', 'name_zh_cn': '[日本第一的舞台]特别周', 'name_ja': '', 'rarity': 'SSR', 'type': 'speed', 'aliases': []},
    ]
    page1 = {
        'page': 'upgrade_list',
        'list_signature': [[1, 2]],
        'card_key': 'key_a',
        'card_name': '[特雷森学园]特别周',
        'actions': {'card_0': {}, 'card_1': {}, 'card_2': {}, 'scroll_library': {}},
    }
    page2 = {
        'page': 'upgrade_list',
        'list_signature': [[3, 4]],
        'card_key': 'key_b',
        'card_name': '[日本第一的舞台]特别周',
        'actions': {'card_0': {}, 'card_1': {}, 'scroll_library': {}},
    }
    card_a = {
        'page': 'upgrade_list',
        'list_signature': [[1, 2]],
        'card_key': 'key_a',
        'card_name': '[特雷森学园]特别周',
        'inventory_card': {'full_name': '[特雷森学园]特别周', 'short_name': '根特别周', 'rarity': 'R', 'support_type': '根', 'breakthrough_stage': 2, 'level': 30},
    }
    card_b = {
        'page': 'upgrade_list',
        'list_signature': [[1, 2]],
        'card_key': 'key_b',
        'card_name': '[日本第一的舞台]特别周',
        'inventory_card': {'full_name': '[日本第一的舞台]特别周', 'short_name': '速特别周', 'rarity': 'SSR', 'support_type': '速', 'breakthrough_stage': 4, 'level': 50},
    }
    device = _FakeSupportDevice({
        'initial': [{'page': 'home'}],
        'nav': {
            'open_enhance': {'page': 'enhance_menu'},
            'open_support': {'page': 'support_menu'},
            'open_upgrade': {'page': 'upgrade_help'},
            'close_help': page1,
        },
        'slots': {
            'card_0': card_a,
            'card_1': card_b,
            'card_2': card_b,  # unchanged identity after slot 1 -> skipped empty cell
        },
        'scroll_obs': [page2, page2, page2],
        'end_obs': page2,
    })

    emitted = []
    result = scan_support_library(device, catalog_cards=catalog, emit=emitted.append)
    assert result['ok'] is True
    assert result['complete'] is True
    assert result['reason'] == 'scan_complete'
    assert result['scanned'] == 2
    assert [c['card_id'] for c in result['cards']] == ['10001', '20001']
    assert result['cards'][0]['level'] == 30
    assert result['cards'][1]['limit_breaks'] == 4
    assert len(emitted) == 2
    assert all(is_read_only_action(step) for step in device.steps)


def test_scan_support_library_respects_limit_stop_and_disconnected():
    catalog = [{'card_id': '10001', 'name_zh_cn': '[特雷森学园]特别周', 'name_ja': '', 'rarity': 'R', 'type': 'guts', 'aliases': []}]
    page1 = {
        'page': 'upgrade_list',
        'list_signature': [[1]],
        'card_key': 'key_a',
        'card_name': '[特雷森学园]特别周',
        'actions': {'card_0': {}, 'card_1': {}, 'scroll_library': {}},
    }
    card_a = {
        'page': 'upgrade_list',
        'card_key': 'key_a',
        'card_name': '[特雷森学园]特别周',
        'inventory_card': {'full_name': '[特雷森学园]特别周', 'rarity': 'R', 'support_type': '根', 'breakthrough_stage': 1, 'level': 20},
    }
    device = _FakeSupportDevice({
        'initial': [page1],
        'nav': {},
        'slots': {'card_0': card_a, 'card_1': card_a},
        'scroll_obs': [],
        'end_obs': page1,
    })
    limited = scan_support_library(device, limit=1, catalog_cards=catalog)
    assert limited['ok'] is True
    assert limited['complete'] is False
    assert limited['reason'] == 'scan_limit'
    assert limited['scanned'] == 1

    stopped = scan_support_library(device, stop=lambda: True, catalog_cards=catalog)
    assert stopped['ok'] is True
    assert stopped['reason'] == 'operator_stop'

    disconnected = _FakeSupportDevice({'initial': [{'page': 'disconnected'}], 'nav': {}, 'slots': {}, 'scroll_obs': [], 'end_obs': {}})
    disc_res = scan_support_library(disconnected, catalog_cards=catalog)
    assert disc_res['ok'] is False
    assert disc_res['reason'] == 'device_disconnected'


def test_sync_scanned_cards_to_toolbox_preserves_unknown_and_guards_corrupt(tmp_path):
    # Seed existing card with known limit_breaks=3 and level=45
    seed = hub_api.dispatch(
        {'action': 'support.box.upsert', 'card_id': '10001', 'limit_breaks': 3, 'level': 45},
        storage_root=tmp_path,
    )
    assert seed['ok'] is True

    # Scan with None for 10001 preserves 3 / 45; concrete values update; unmatched skipped
    sync_res = sync_scanned_cards_to_toolbox(
        [
            {'card_id': '10001', 'limit_breaks': None, 'level': None},
            {'card_id': '10002', 'limit_breaks': 4, 'level': 50},
            {'card_id': None, 'full_name': '未知卡'},
        ],
        toolbox_storage_root=tmp_path,
    )
    assert sync_res['ok'] is True
    assert sync_res['synced'] == 2
    assert sync_res['skipped'] == 1

    box = hub_api.dispatch({'action': 'support.box.get'}, storage_root=tmp_path)
    assert box['ok'] is True
    cards = box['result']['cards']
    assert cards['10001']['limit_breaks'] == 3
    assert cards['10001']['level'] == 45
    assert cards['10002']['limit_breaks'] == 4
    assert cards['10002']['level'] == 50

    # Corrupt file must abort without overwriting
    corrupt_path = tmp_path / 'support_card_box.json'
    corrupt_path.write_text('{not-json', encoding='utf-8')
    corrupt_res = sync_scanned_cards_to_toolbox(
        [{'card_id': '10001', 'limit_breaks': 1, 'level': 10}],
        toolbox_storage_root=tmp_path,
    )
    assert corrupt_res['ok'] is False
    assert corrupt_res['error'] == 'support_box_corrupt'
    assert corrupt_path.read_text(encoding='utf-8') == '{not-json'


def test_support_box_api_dispatch(tmp_path):
    status = support_box_api.dispatch({'action': 'support_box_scan_status'}, root=tmp_path)
    assert status['ok'] is True
    assert status['results'][0]['scan_status']['state'] == 'idle'

    bad_fields = support_box_api.dispatch({'action': 'support_box_scan_status', 'extra': 1}, root=tmp_path)
    assert bad_fields['ok'] is False
    assert bad_fields['code'] == 'support_box_invalid_request'

    synced = support_box_api.dispatch({
        'action': 'support_box_sync',
        'cards': [{'card_id': '10001', 'limit_breaks': 2, 'level': 35}],
        'toolbox_storage_root': str(tmp_path),
    })
    assert synced['ok'] is True
    assert synced['results'][0]['synced'] == 1
    saved = json.loads((tmp_path / 'support_card_box.json').read_text(encoding='utf-8'))
    assert saved['cards']['10001']['limit_breaks'] == 2
    assert saved['cards']['10001']['level'] == 35
