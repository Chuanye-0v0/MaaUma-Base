"""Tests for hub.accounts, hub.uma_box, hub.api routing, and knowledge.py sync."""
from __future__ import annotations

import json
from pathlib import Path
import sys

KNOWLEDGE_TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(KNOWLEDGE_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(KNOWLEDGE_TOOLS_DIR))

from hub import api, accounts, knowledge, uma_box


def _sample_card_id() -> str:
    c = knowledge.catalog()
    return next(iter(sorted(c.cards.keys())))


def test_capabilities_includes_accounts_and_uma_box():
    resp = api.dispatch({'action': 'knowledge.capabilities'})
    assert resp['ok'] is True
    modules = resp['result']['modules']
    assert modules['accounts']['available'] is True
    assert modules['uma_box']['available'] is True


def test_accounts_autoseed_from_support_box(tmp_path):
    storage_root = tmp_path / 'local-store'
    storage_root.mkdir(parents=True)
    card_id = _sample_card_id()
    seed_box = {
        'schema_version': 'uma.support_box.v2',
        'active_account': 'alt_jp',
        'accounts': {
            'default': {'id': 'default', 'label': '默认账号', 'cards': {}},
            'alt_jp': {'id': 'alt_jp', 'label': '日服小号', 'cards': {card_id: {'card_id': card_id, 'limit_breaks': 4, 'level': 50}}},
        },
        'cards': {card_id: {'card_id': card_id, 'limit_breaks': 4, 'level': 50}},
    }
    (storage_root / 'support_card_box.json').write_text(json.dumps(seed_box, ensure_ascii=False), encoding='utf-8')

    res = api.dispatch({'action': 'accounts.list', 'parent_library_root': str(tmp_path / 'parent-lib')}, storage_root=storage_root)
    assert res['ok'] is True
    result = res['result']
    assert result['active_account'] == 'alt_jp'
    by_id = {a['id']: a for a in result['accounts']}
    assert set(by_id.keys()) == {'default', 'alt_jp'}
    assert by_id['alt_jp']['label'] == '日服小号'
    assert by_id['alt_jp']['support_count'] == 1
    assert by_id['alt_jp']['uma_count'] == 0
    assert by_id['alt_jp']['parent_count'] == 0
    assert (storage_root / 'accounts.json').is_file()


def test_accounts_crud_and_sync_across_stores(tmp_path):
    storage_root = tmp_path / 'local-store'
    parent_root = tmp_path / 'parent-lib'

    # Create account
    created = api.dispatch(
        {'action': 'accounts.create', 'label': 'Main CN', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert created['ok'] is True
    r = created['result']
    assert r['account']['id'] == 'Main_CN'
    assert r['account']['label'] == 'Main CN'
    assert r['active_account'] == 'Main_CN'

    # Verify support_card_box.json and uma_box.json are synced
    s_box = json.loads((storage_root / 'support_card_box.json').read_text('utf-8'))
    u_box = json.loads((storage_root / 'uma_box.json').read_text('utf-8'))
    assert s_box['active_account'] == 'Main_CN'
    assert u_box['active_account'] == 'Main_CN'
    assert 'Main_CN' in s_box['accounts']
    assert 'Main_CN' in u_box['accounts']

    # Rename account
    renamed = api.dispatch(
        {'action': 'accounts.rename', 'account_id': 'Main_CN', 'label': '国服大号', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert renamed['ok'] is True
    assert renamed['result']['account']['label'] == '国服大号'
    s_box = json.loads((storage_root / 'support_card_box.json').read_text('utf-8'))
    u_box = json.loads((storage_root / 'uma_box.json').read_text('utf-8'))
    assert s_box['accounts']['Main_CN']['label'] == '国服大号'
    assert u_box['accounts']['Main_CN']['label'] == '国服大号'

    # Switch back to default
    switched = api.dispatch(
        {'action': 'accounts.switch', 'account_id': 'default', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert switched['ok'] is True
    assert switched['result']['active_account'] == 'default'

    # Cannot delete default
    del_default = api.dispatch({'action': 'accounts.delete', 'account_id': 'default'}, storage_root=storage_root)
    assert del_default['ok'] is False

    # Switch to Main_CN then delete it -> active reverts to default
    api.dispatch({'action': 'accounts.switch', 'account_id': 'Main_CN'}, storage_root=storage_root)
    deleted = api.dispatch(
        {'action': 'accounts.delete', 'account_id': 'Main_CN', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert deleted['ok'] is True
    assert deleted['result']['active_account'] == 'default'
    s_box = json.loads((storage_root / 'support_card_box.json').read_text('utf-8'))
    u_box = json.loads((storage_root / 'uma_box.json').read_text('utf-8'))
    assert 'Main_CN' not in s_box['accounts']
    assert 'Main_CN' not in u_box['accounts']


def test_accounts_bundle_export_and_import(tmp_path):
    storage_root = tmp_path / 'local-store'
    parent_root = tmp_path / 'parent-lib'
    card_id = _sample_card_id()

    # Export default when parent_library is missing -> empty uma.parent_library.v1
    empty_exp = api.dispatch(
        {'action': 'accounts.bundle.export', 'account_id': 'default', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert empty_exp['ok'] is True
    bundle0 = empty_exp['result']['bundle']
    assert bundle0['schema_version'] == 'uma.account_bundle.v1'
    assert bundle0['parent_library']['schema_version'] == 'uma.parent_library.v1'
    assert bundle0['parent_library']['entries'] == []

    # Populate default support_box, uma_box, and parent_library
    api.dispatch({'action': 'support.box.upsert', 'card_id': card_id, 'limit_breaks': 3, 'level': 45}, storage_root=storage_root)
    api.dispatch({'action': 'uma.box.upsert', 'uma_id': '100101', 'stars': 4, 'awakening': 5}, storage_root=storage_root)
    parent_root.mkdir(parents=True, exist_ok=True)
    (parent_root / 'library.json').write_text(
        json.dumps({
            'schema_version': 'uma.parent_library.v1',
            'library_id': 'default',
            'name': '默认账号',
            'revision': 2,
            'entries': [{'entry_id': 'p1', 'name': '特别周'}],
        }, ensure_ascii=False),
        encoding='utf-8',
    )

    exp = api.dispatch(
        {'action': 'accounts.bundle.export', 'account_id': 'default', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert exp['ok'] is True
    bundle = exp['result']['bundle']
    assert card_id in bundle['support_box']['cards']
    assert '100101' in bundle['uma_box']['umas']
    assert len(bundle['parent_library']['entries']) == 1

    # Import into a new account via target_account_id
    imp = api.dispatch(
        {
            'action': 'accounts.bundle.import',
            'bundle': bundle,
            'target_account_id': 'imported_alt',
            'label': '导入小号',
            'create_if_missing': True,
            'parent_library_root': str(parent_root),
        },
        storage_root=storage_root,
    )
    assert imp['ok'] is True
    imp_res = imp['result']
    assert imp_res['active_account'] == 'imported_alt'
    assert imp_res['account'] == {'id': 'imported_alt', 'label': '导入小号'}
    assert imp_res['imported'] == {'support_cards': 1, 'umas': 1, 'parent_entries': 1}

    # Verify non-default parent library path written
    alt_parent_file = parent_root / 'accounts' / 'imported_alt' / 'library.json'
    assert alt_parent_file.is_file()
    alt_parent = json.loads(alt_parent_file.read_text('utf-8'))
    assert len(alt_parent['entries']) == 1

    # Verify accounts.list counts
    listed = api.dispatch(
        {'action': 'accounts.list', 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    by_id = {a['id']: a for a in listed['result']['accounts']}
    assert by_id['imported_alt']['support_count'] == 1
    assert by_id['imported_alt']['uma_count'] == 1
    assert by_id['imported_alt']['parent_count'] == 1

    # Invalid bundle schema rejected
    bad_imp = api.dispatch(
        {'action': 'accounts.bundle.import', 'bundle': {'schema_version': 'wrong.v0'}, 'parent_library_root': str(parent_root)},
        storage_root=storage_root,
    )
    assert bad_imp['ok'] is False


def test_uma_box_operations(tmp_path):
    storage_root = tmp_path / 'local-store'

    # Initial get
    g0 = api.dispatch({'action': 'uma.box.get'}, storage_root=storage_root)
    assert g0['ok'] is True
    assert g0['result']['count'] == 0
    assert g0['result']['active_account'] == 'default'

    # Upsert by uma_id
    u1 = api.dispatch(
        {'action': 'uma.box.upsert', 'uma_id': '100101', 'stars': 5, 'awakening': 5, 'source': 'manual'},
        storage_root=storage_root,
    )
    assert u1['ok'] is True
    assert u1['result']['count'] == 1
    assert u1['result']['uma']['name'] == '特别周'
    assert u1['result']['uma']['title'] == '特别追梦者'
    assert u1['result']['uma']['stars'] == 5

    # Upsert by full_name
    u2 = api.dispatch(
        {'action': 'uma.box.upsert', 'full_name': '[无声铃鹿] 无声铃鹿', 'name': '无声铃鹿', 'stars': 3, 'awakening': 4},
        storage_root=storage_root,
    )
    assert u2['ok'] is True
    assert u2['result']['count'] == 2

    # Export and import (replace)
    exp = api.dispatch({'action': 'uma.box.export'}, storage_root=storage_root)
    assert exp['ok'] is True
    assert exp['result']['schema_version'] == 'uma.uma_box.export.v1'
    assert len(exp['result']['umas']) == 2

    # Remove one
    rem = api.dispatch({'action': 'uma.box.remove', 'uma_id': '100101'}, storage_root=storage_root)
    assert rem['ok'] is True
    assert rem['result']['removed'] is True
    assert rem['result']['count'] == 1

    # Bulk sync (one valid, one unknown)
    bulk = api.dispatch(
        {
            'action': 'uma.box.bulk_sync',
            'umas': [
                {'uma_id': '100101', 'stars': 4, 'awakening': 3},
                {'name': '不存在的马娘XYZ', 'stars': 3},
            ],
        },
        storage_root=storage_root,
    )
    assert bulk['ok'] is True
    assert bulk['result']['synced'] == 1
    assert bulk['result']['skipped'] == 1
    assert bulk['result']['total'] == 2

    # Clear
    clr = api.dispatch({'action': 'uma.box.clear'}, storage_root=storage_root)
    assert clr['ok'] is True
    assert clr['result']['cleared'] == 2
    assert clr['result']['count'] == 0

    # Import back with replace
    imp = api.dispatch({'action': 'uma.box.import', 'data': exp['result'], 'mode': 'replace'}, storage_root=storage_root)
    assert imp['ok'] is True
    assert imp['result']['imported'] == 2
    assert imp['result']['total'] == 2


def test_knowledge_support_box_account_actions_sync_with_accounts_and_uma_box(tmp_path):
    storage_root = tmp_path / 'local-store'

    sw = api.dispatch(
        {'action': 'support.box.accounts.switch', 'account_id': 'tw_acc', 'label': '繁中服'},
        storage_root=storage_root,
    )
    assert sw['ok'] is True

    acc_list = api.dispatch({'action': 'accounts.list'}, storage_root=storage_root)
    assert acc_list['result']['active_account'] == 'tw_acc'
    assert any(a['id'] == 'tw_acc' and a['label'] == '繁中服' for a in acc_list['result']['accounts'])

    uma_get = api.dispatch({'action': 'uma.box.get'}, storage_root=storage_root)
    assert uma_get['result']['active_account'] == 'tw_acc'
    assert any(a['id'] == 'tw_acc' for a in uma_get['result']['accounts'])

    dl = api.dispatch({'action': 'support.box.accounts.delete', 'account_id': 'tw_acc'}, storage_root=storage_root)
    assert dl['ok'] is True

    acc_list2 = api.dispatch({'action': 'accounts.list'}, storage_root=storage_root)
    assert acc_list2['result']['active_account'] == 'default'
    assert all(a['id'] != 'tw_acc' for a in acc_list2['result']['accounts'])
    uma_get2 = api.dispatch({'action': 'uma.box.get'}, storage_root=storage_root)
    assert all(a['id'] != 'tw_acc' for a in uma_get2['result']['accounts'])
