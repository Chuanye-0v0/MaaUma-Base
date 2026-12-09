from __future__ import annotations

import json
from pathlib import Path
import sys
import types

import cv2
import numpy as np
import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core import parent_library
from core.uma_library.scanner import (
    UmaDevice,
    UmaLibraryScanner,
    _safe_step,
    is_read_only_action,
    load_uma_catalog,
    match_uma_catalog,
    observe_uma,
    parse_uma_list_tiles,
    scan_uma_box,
)
from desktop import parent_library_api, parent_library_jobs, uma_box_api, uma_box_jobs


def _draw_stars_strip(image: np.ndarray, x: int, y: int, count: int) -> None:
    """Draw a synthetic yellow star strip matching account_inventory.observer._stars geometry."""
    unit_h = 24
    width = round(unit_h * (1.08 + 0.77 * (count - 1)))
    target_area = round((0.53 + 0.48 * (count - 1)) * (unit_h ** 2))
    # Horizontal bar at y+11..y+12 and vertical bar at x..x+1 (non-overlapping area = 2*width + 2*(unit_h-2))
    cv2.rectangle(image, (x, y + 11), (x + width - 1, y + 12), (30, 220, 245), -1)
    cv2.rectangle(image, (x, y), (x + 1, y + unit_h - 1), (30, 220, 245), -1)
    base_area = 2 * width + 2 * (unit_h - 2)
    # Fill strictly above y+11 (rows y+1..y+10, height=10) with no overlap
    band_h = 10
    fill_w = max(1, min(width - 2, (target_area - base_area) // band_h))
    cv2.rectangle(image, (x + 2, y + 1), (x + 2 + fill_w - 1, y + 1 + band_h - 1), (30, 220, 245), -1)


def test_parent_library_multi_account_paths_and_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    local_app = tmp_path / 'localappdata'
    monkeypatch.setenv('LOCALAPPDATA', str(local_app))

    # Fallback to 'default' when accounts.json is absent
    assert parent_library.active_account_id() == 'default'
    assert parent_library.store_path() == local_app / 'MaaUma/parent-library/library.json'

    # Backward compatibility: explicit root + account_id=None ignores active_account_id()
    accounts_file = local_app / 'MaaUmaToolbox/local-store/accounts.json'
    accounts_file.parent.mkdir(parents=True, exist_ok=True)
    accounts_file.write_text(json.dumps({'active_account': 'alt_1'}), encoding='utf-8')
    assert parent_library.active_account_id() == 'alt_1'
    assert parent_library.store_path() == local_app / 'MaaUma/parent-library/accounts/alt_1/library.json'
    assert parent_library.store_path(root=tmp_path / 'explicit') == tmp_path / 'explicit/library.json'
    assert parent_library.store_path(root=tmp_path / 'explicit', account_id='default') == tmp_path / 'explicit/library.json'
    assert parent_library.store_path(root=tmp_path / 'explicit', account_id='sub_2') == tmp_path / 'explicit/accounts/sub_2/library.json'

    # Invalid account_id rejected
    with pytest.raises(ValueError):
        parent_library.store_path(root=tmp_path / 'explicit', account_id='../escape')

    # Save and load isolation between default and alt_1
    lib_default = parent_library.load_library(root=tmp_path / 'explicit', account_id='default')
    lib_alt = parent_library.load_library(root=tmp_path / 'explicit', account_id='alt_1')
    entry_a = {
        'entry_id': 'horse_a',
        'character_name': '特别周',
        'self': {'status': 'complete', 'scope': ['blue'], 'factors': [{'kind': 'blue', 'factor_key': 'blue:speed', 'raw_name': '速度', 'stars': 3}]},
        'parents': [None, None],
    }
    saved_default = parent_library.save_library(
        parent_library.upsert_entry(lib_default, entry_a),
        root=tmp_path / 'explicit',
        expected_revision=0,
        account_id='default',
    )
    assert saved_default['revision'] == 1
    assert len(parent_library.load_library(root=tmp_path / 'explicit', account_id='default')['entries']) == 1
    assert len(parent_library.load_library(root=tmp_path / 'explicit', account_id='alt_1')['entries']) == 0
    assert lib_alt['revision'] == 0


def test_parent_library_api_and_jobs_thread_account_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    local_app = tmp_path / 'localappdata'
    monkeypatch.setenv('LOCALAPPDATA', str(local_app))
    accounts_file = local_app / 'MaaUmaToolbox/local-store/accounts.json'
    accounts_file.parent.mkdir(parents=True, exist_ok=True)
    accounts_file.write_text(json.dumps({'active_account': 'acct_main'}), encoding='utf-8')

    root = tmp_path / 'lib_root'
    lib_payload = parent_library.new_library(name='小号库', library_id='alt-lib')
    lib_payload = parent_library.upsert_entry(
        lib_payload,
        {
            'entry_id': 'e1',
            'character_name': '无声铃鹿',
            'self': {'status': 'complete', 'scope': ['blue'], 'factors': [{'kind': 'blue', 'factor_key': 'blue:speed', 'raw_name': '速度', 'stars': 2}]},
            'parents': [None, None],
        },
    )
    imp = parent_library_api.dispatch(
        {'action': 'parent_library_import', 'library': lib_payload, 'expected_revision': 0, 'account_id': 'acct_alt'},
        root=root,
    )
    assert imp['ok'] is True
    assert imp['results'][0]['version'] == 1

    listed_alt = parent_library_api.dispatch({'action': 'parent_library_list', 'account_id': 'acct_alt'}, root=root)
    assert listed_alt['ok'] is True
    assert len(listed_alt['results'][0]['entries']) == 1

    listed_def = parent_library_api.dispatch({'action': 'parent_library_list', 'account_id': 'default'}, root=root)
    assert listed_def['ok'] is True
    assert len(listed_def['results'][0]['entries']) == 0

    status_alt = parent_library_jobs.scan_status(root, account_id='acct_alt')
    assert status_alt['state'] == 'idle'


def test_uma_scanner_read_only_whitelist() -> None:
    for action in (
        'open_enhance',
        'open_uma',
        'open_uma_list',
        'scroll_uma_top',
        'scroll_uma',
        'uma_0',
        'uma_14',
        'close_detail',
        'back_home',
        'close_uma_help',
        'close_notice',
        'close_story',
        'confirm_date_change',
    ):
        assert is_read_only_action(action) is True

    for forbidden in ('unlock', 'confirm_unlock', 'awaken_upgrade', 'star_unlock', '可解锁!', 'request_upgrade'):
        assert is_read_only_action(forbidden) is False
        with pytest.raises(RuntimeError, match='forbidden_mutating_action'):
            _safe_step(object(), forbidden)


def test_parse_uma_list_tiles_includes_1_2_stars_skips_unlockable_and_boundary() -> None:
    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    # Row 0: 5 tiles (x = 40 + col * 134.25, y = 340):
    # col 0: 1★ owned, 觉醒等级 2
    # col 1: 2★ owned, 觉醒等级 3
    # col 2: 3★ owned, 觉醒等级 5
    # col 3: 3★ with 可解锁! token -> must be skipped
    # col 4: 1★ owned
    stars_per_col = [1, 2, 3, 3, 1]
    for col, stars in enumerate(stars_per_col):
        x = round(40 + col * 134.25)
        y = 340
        cv2.rectangle(image, (x + 8, y - 103), (x + 94, y - 24), (40 + col * 35, 90 + col * 20, 180 - col * 25), -1)
        _draw_stars_strip(image, x, y, stars)

    # Boundary bar at y = 500..530 (green HSV ~ [48, 200, 220])
    cv2.rectangle(image, (300, 500), (660, 530), (30, 220, 80), -1)
    # Tile below boundary at y = 650 -> must be excluded
    _draw_stars_strip(image, 40, 650, 3)

    col3_x = round(40 + 3 * 134.25)
    tokens = [
        {'text': '可解锁!', 'confidence': 0.99, 'bbox': [col3_x - 5, 220, col3_x + 70, 245]},
        {'text': '未解锁优俊少女', 'confidence': 0.99, 'bbox': [30, 500, 240, 530]},
        {'text': '觉醒等级 2', 'confidence': 0.96, 'bbox': [40, 372, 130, 395]},
        {'text': '觉醒等级 3', 'confidence': 0.96, 'bbox': [175, 372, 265, 395]},
        {'text': '觉醒等级 5', 'confidence': 0.96, 'bbox': [310, 372, 400, 395]},
    ]

    parsed = parse_uma_list_tiles(image, tokens)
    assert parsed['locked_boundary_visible'] is True
    assert [c['stars'] for c in parsed['characters']] == [1, 2, 3, 1]
    assert [c['awakening_level'] for c in parsed['characters']] == [2, 3, 5, None]
    assert set(parsed['actions']) == {'uma_0', 'uma_1', 'uma_2', 'uma_3'}


def test_parse_uma_list_tiles_valid_grid_with_boundary_and_unlockable_below() -> None:
    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    # Row 0: 3 owned tiles at cols 0, 1, 2 (1★, 2★, 3★)
    for col, stars in enumerate([1, 2, 3]):
        x = round(40 + col * 134.25)
        y = 340
        cv2.rectangle(image, (x + 8, y - 103), (x + 94, y - 24), (50 + col * 40, 100, 180), -1)
        _draw_stars_strip(image, x, y, stars)

    # Boundary bar at y = 500..530
    cv2.rectangle(image, (300, 500), (660, 530), (30, 220, 80), -1)
    # Below boundary: unlockable 3★ tile at y = 650
    cv2.rectangle(image, (48, 547), (134, 626), (120, 120, 120), -1)
    _draw_stars_strip(image, 40, 650, 3)

    tokens = [
        {'text': '未解锁优俊少女', 'confidence': 0.99, 'bbox': [30, 500, 240, 530]},
        {'text': '可解锁!', 'confidence': 0.99, 'bbox': [35, 545, 110, 570]},
        {'text': '觉醒等级 1', 'confidence': 0.96, 'bbox': [40, 372, 130, 395]},
        {'text': '觉醒等级 3', 'confidence': 0.96, 'bbox': [175, 372, 265, 395]},
        {'text': '觉醒等级 5', 'confidence': 0.96, 'bbox': [310, 372, 400, 395]},
    ]

    parsed = parse_uma_list_tiles(image, tokens)
    assert parsed['locked_boundary_visible'] is True
    assert [c['stars'] for c in parsed['characters']] == [1, 2, 3]
    assert [c['awakening_level'] for c in parsed['characters']] == [1, 3, 5]
    assert set(parsed['actions']) == {'uma_0', 'uma_1', 'uma_2'}


def test_parse_uma_list_tiles_gold_borders_and_dark_unlockable_col0() -> None:
    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    y_star = 227
    # Col 0: dark 可解锁! tile (no golden stars, just text token)
    x0 = round(37 + 0 * 134.25)
    cv2.rectangle(image, (x0 + 4, y_star - 103), (x0 + 100, y_star - 5), (35, 35, 35), -1)
    # Cols 1..4: 5★/4★ tiles with bright gold border touching top of star band
    for col, stars in [(1, 5), (2, 5), (3, 4), (4, 4)]:
        xc = round(37 + col * 134.25)
        cv2.rectangle(image, (xc + 2, y_star - 105), (xc + 102, y_star + 2), (40, 210, 240), 3)
        cv2.rectangle(image, (xc + 8, y_star - 98), (xc + 94, y_star - 24), (80 + col * 30, 120, 190), -1)
        for s in range(stars):
            sx = xc + round(s * 19.5)
            cv2.rectangle(image, (sx + 2, y_star + 3), (sx + 18, y_star + 21), (40, 210, 240), -1)

    tokens = [
        {'text': '可解锁！', 'confidence': 0.99, 'bbox': [53, 108, 122, 132]},
        {'text': '觉醒等级5', 'confidence': 0.98, 'bbox': [round(37 + 1 * 134.25) + 25, y_star - 20, round(37 + 1 * 134.25) + 100, y_star - 2]},
    ]
    parsed = parse_uma_list_tiles(image, tokens)
    assert parsed['list_signature'] is not None
    assert [c['stars'] for c in parsed['characters']] == [5, 5, 4, 4]
    assert parsed['characters'][0]['awakening_level'] == 5


def test_match_uma_catalog_and_scanner_flow() -> None:
    roster_records, jp_umas = load_uma_catalog()
    assert len(roster_records) > 0
    assert len(jp_umas) > 0

    matched = match_uma_catalog({'title': '特别梦想家', 'name': '特别周', 'stars': 3}, roster_records, jp_umas)
    assert matched['status'] == 'matched'
    assert matched['uma_id'] == '100101'
    assert matched['character_id'] == 1001

    class _FakeUmaDevice:
        def __init__(self) -> None:
            self.actions_called: list[str] = []
            self.state = 'home'
            self.page_idx = 0

        def capture(self) -> dict:
            if self.state == 'home':
                return {'page': 'home', 'actions': {'open_enhance': {'point': [80, 1220]}}}
            if self.state == 'enhance_menu':
                return {'page': 'enhance_menu', 'actions': {'open_uma': {'point': [180, 920]}}}
            if self.state == 'uma_menu':
                return {'page': 'uma_menu', 'actions': {'open_uma_list': {'point': [540, 880]}}}
            if self.state == 'uma_unlock_help':
                return {'page': 'uma_unlock_help', 'actions': {'close_uma_help': {'point': [360, 1200]}}}
            if self.state == 'uma_list':
                if self.page_idx == 0:
                    return {
                        'page': 'uma_list',
                        'locked_boundary_visible': False,
                        'list_signature': [[40, 340, 1, 'pk_haru'], [174, 340, 2, 'pk_gold']],
                        'characters': [
                            {'action_id': 'uma_0', 'portrait_key': 'pk_haru', 'stars': 1, 'awakening_level': 2},
                            {'action_id': 'uma_1', 'portrait_key': 'pk_gold', 'stars': 2, 'awakening_level': 3},
                        ],
                        'actions': {'uma_0': {'point': [92, 280]}, 'uma_1': {'point': [226, 280]}, 'scroll_uma': {'swipe': [360, 860, 360, 300, 500]}},
                    }
                return {
                    'page': 'uma_list',
                    'locked_boundary_visible': True,
                    'list_signature': [[40, 340, 2, 'pk_gold'], [174, 340, 3, 'pk_spe']],
                    'characters': [
                        {'action_id': 'uma_0', 'portrait_key': 'pk_gold', 'stars': 2, 'awakening_level': 3},
                        {'action_id': 'uma_1', 'portrait_key': 'pk_spe', 'stars': 3, 'awakening_level': 5},
                    ],
                    'actions': {'uma_0': {'point': [92, 280]}, 'uma_1': {'point': [226, 280]}, 'scroll_uma': {'swipe': [360, 860, 360, 300, 500]}},
                }
            if self.state == 'detail_pk_haru':
                return {'page': 'uma_detail', 'character': {'title': '春乌拉拉', 'name': '春乌拉拉', 'full_name': '[春乌拉拉] 春乌拉拉', 'stars': 1}, 'actions': {'close_detail': {'point': [360, 1180]}}}
            if self.state == 'detail_pk_gold':
                return {'page': 'uma_detail', 'character': {'title': '黄金船', 'name': '黄金船', 'full_name': '[黄金船] 黄金船', 'stars': 2}, 'actions': {'close_detail': {'point': [360, 1180]}}}
            if self.state == 'detail_pk_spe':
                return {'page': 'uma_detail', 'character': {'title': '特别梦想家', 'name': '特别周', 'full_name': '[特别梦想家] 特别周', 'stars': 3}, 'actions': {'close_detail': {'point': [360, 1180]}}}
            return {'page': 'unknown', 'actions': {}}

        def step(self, action_id: str, stop_event=None) -> dict:
            self.actions_called.append(action_id)
            if action_id == 'open_enhance':
                self.state = 'enhance_menu'
            elif action_id == 'open_uma':
                self.state = 'uma_menu'
            elif action_id == 'open_uma_list':
                self.state = 'uma_unlock_help'
            elif action_id == 'close_uma_help':
                self.state = 'uma_list'
            elif action_id == 'scroll_uma':
                self.page_idx += 1
                self.state = 'uma_list'
            elif action_id == 'close_detail':
                self.state = 'uma_list'
            elif action_id.startswith('uma_'):
                obs = self.capture()
                tile = next(c for c in obs['characters'] if c['action_id'] == action_id)
                self.state = f"detail_{tile['portrait_key']}"
            return {'ok': True, 'observation': self.capture()}

    dev = _FakeUmaDevice()
    res = scan_uma_box(dev, roster_records=roster_records, jp_umas=jp_umas)
    assert res['ok'] is True
    assert res['complete'] is True
    assert res['reason'] == 'scan_complete'
    assert res['scanned'] == 3
    assert [u['stars'] for u in res['umas']] == [1, 2, 3]
    assert [u['awakening_level'] for u in res['umas']] == [2, 3, 5]
    assert res['umas'][2]['uma_id'] == '100101'
    # pk_gold on page 2 was skipped without re-tapping
    assert dev.actions_called.count('close_detail') == 3


def test_uma_box_api_and_jobs_status_lock_and_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    local_app = tmp_path / 'localappdata'
    monkeypatch.setenv('LOCALAPPDATA', str(local_app))

    # Idle status check
    res = uma_box_api.dispatch({'action': 'uma_box_scan_status'})
    assert res['ok'] is True
    assert res['results'][0]['scan_status']['state'] == 'idle'
    assert uma_box_jobs._store_base() == local_app / 'UmaSuite' / 'uma-box'

    # Validation errors on start
    bad_ep = uma_box_api.dispatch({'action': 'uma_box_scan_start', 'endpoint': '192.168.1.1:5555', 'adb_path': 'adb.exe'})
    assert bad_ep['ok'] is False

    # Device lock contention raises device_busy
    lock_dir = local_app / 'UmaSuite/device-locks'
    with uma_box_jobs._device_lease(lock_dir, '127.0.0.1:5555'):
        with pytest.raises(RuntimeError, match='device_busy'):
            with uma_box_jobs._device_lease(lock_dir, '127.0.0.1:5555'):
                pass

    # Mock hub.api.dispatch for uma_box_sync
    dispatched_calls: list[dict] = []
    fake_hub = types.ModuleType('hub')
    fake_hub_api = types.ModuleType('hub.api')

    def _fake_dispatch(req, *, storage_root=None):
        dispatched_calls.append({'req': req, 'storage_root': storage_root})
        return {'ok': True, 'result': {'ok': True, 'synced': len(req.get('umas', [])), 'skipped': 0, 'total': len(req.get('umas', []))}}

    fake_hub_api.dispatch = _fake_dispatch
    fake_hub.api = fake_hub_api
    monkeypatch.setitem(sys.modules, 'hub', fake_hub)
    monkeypatch.setitem(sys.modules, 'hub.api', fake_hub_api)

    sync_res = uma_box_api.dispatch({
        'action': 'uma_box_sync',
        'umas': [{'uma_id': '100101', 'stars': 3, 'awakening_level': 5}],
        'account_id': 'acct_1',
    })
    assert sync_res['ok'] is True
    assert sync_res['results'][0]['synced'] == 1
    assert dispatched_calls[0]['req']['action'] == 'uma.box.bulk_sync'
    assert dispatched_calls[0]['req']['account_id'] == 'acct_1'
    assert dispatched_calls[0]['req']['umas'][0]['source'] == 'scan'


def test_portrait_matcher_entities_cn_titles_and_swipe_only_scanner(tmp_path: Path) -> None:
    from core.uma_library.portrait_matcher import UmaPortraitMatcher

    # 1. Portrait matcher match, margin rejection, and remember() persistence
    index_path = tmp_path / 'index.npz'
    tpl_a = np.zeros((32, 32, 3), dtype=np.uint8)
    tpl_a[4:28, 4:28] = (20, 120, 230)
    tpl_a[10:22, 10:22] = (240, 220, 40)
    tpl_b = np.zeros((32, 32, 3), dtype=np.uint8)
    tpl_b[4:28, 4:28] = (210, 40, 60)
    tpl_b[8:24, 8:24] = (40, 220, 180)
    np.savez_compressed(
        index_path,
        schema_version=np.array('uma.portrait_index.v1'),
        ids=np.array(['100101', '100201'], dtype='<U16'),
        templates=np.stack([tpl_a, tpl_b]).astype(np.uint8),
    )
    cache_path = tmp_path / 'cache.npz'
    matcher = UmaPortraitMatcher(index_path=index_path, cache_path=cache_path, use_default_cache=False)

    crop_a = cv2.resize(tpl_a, (95, 95), interpolation=cv2.INTER_LINEAR)
    res_a = matcher.match(crop_a)
    assert res_a['status'] == 'matched'
    assert res_a['uma_id'] == '100101'

    # remember() persists new portrait for subsequent matcher instances
    tpl_c = np.zeros((32, 32, 3), dtype=np.uint8)
    tpl_c[2:30, 10:22] = (180, 240, 90)
    crop_c = cv2.resize(tpl_c, (95, 95), interpolation=cv2.INTER_LINEAR)
    assert matcher.remember('100602', crop_c) is True
    matcher2 = UmaPortraitMatcher(index_path=index_path, cache_path=cache_path, use_default_cache=False)
    assert matcher2.match(crop_c)['uma_id'] == '100602'

    # 2. entities.json CN official title matching ([奇迹的胜利之星] 小栗帽 -> 100602)
    roster_records, jp_umas = load_uma_catalog()
    matched_cn = match_uma_catalog({'title': '奇迹的胜利之星', 'name': '小栗帽', 'stars': 4}, roster_records, jp_umas)
    assert matched_cn['status'] == 'matched'
    assert matched_cn['uma_id'] == '100602'

    # 3. Swipe-only scanner: 0 uma_* detail taps when visual_match succeeds
    class _SwipeOnlyDevice:
        def __init__(self) -> None:
            self.actions_called: list[str] = []

        def capture(self) -> dict:
            return {
                'page': 'uma_list',
                'locked_boundary_visible': True,
                'list_signature': [[37, 227, 5, 'pk1'], [171, 227, 4, 'pk2']],
                'characters': [
                    {
                        'action_id': 'uma_0',
                        'portrait_key': 'pk1',
                        'stars': 5,
                        'awakening_level': 5,
                        'visual_match': {'status': 'matched', 'uma_id': '100701', 'score': 0.92, 'margin': 0.35},
                    },
                    {
                        'action_id': 'uma_1',
                        'portrait_key': 'pk2',
                        'stars': 4,
                        'awakening_level': 3,
                        'visual_match': {'status': 'matched', 'uma_id': '100602', 'score': 0.94, 'margin': 0.40},
                    },
                ],
                'actions': {'uma_0': {'point': [89, 167]}, 'uma_1': {'point': [223, 167]}},
            }

        def step(self, action_id: str, stop_event=None) -> dict:
            self.actions_called.append(action_id)
            raise AssertionError(f'Unexpected tap in swipe-only path: {action_id}')

    dev = _SwipeOnlyDevice()
    scan_res = scan_uma_box(dev, roster_records=roster_records, jp_umas=jp_umas)
    assert scan_res['ok'] is True
    assert scan_res['scanned'] == 2
    assert dev.actions_called == []
    assert [u['uma_id'] for u in scan_res['umas']] == ['100701', '100602']
    assert [u['source'] for u in scan_res['umas']] == ['scan', 'scan']


def test_observe_uma_recovers_from_other_event_title_flicker() -> None:
    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    x0 = round(37 + 0 * 134.25)
    y_star = 227
    cv2.rectangle(image, (x0 + 8, y_star - 98), (x0 + 94, y_star - 24), (90, 140, 210), -1)
    for s in range(3):
        sx = x0 + round(s * 19.5)
        cv2.rectangle(image, (sx + 2, y_star + 3), (sx + 18, y_star + 21), (40, 210, 240), -1)
    ok, encoded = cv2.imencode('.png', image)
    assert ok
    # Missing top-left title token '养成优俊少女一览·解锁', but bottom controls present
    tokens = [
        {'text': '返回', 'confidence': 0.99, 'bbox': [35, 1050, 120, 1100]},
        {'text': '筛选：关', 'confidence': 0.99, 'bbox': [240, 960, 390, 1010]},
        {'text': '★数', 'confidence': 0.99, 'bbox': [410, 960, 500, 1010]},
        {'text': '降序', 'confidence': 0.99, 'bbox': [590, 960, 680, 1010]},
    ]
    obs = observe_uma(encoded.tobytes(), tokens)
    assert obs['page'] == 'uma_list'
    assert len(obs['characters']) == 1
    assert 'scroll_uma' in obs['actions']
