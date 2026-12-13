"""No browser, real accounts, installed data or network needed."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from hub import accounts, api


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))

    def dispatch(action, **kwargs):
        return api.dispatch(dict(action=action, parent_library_root=str(tmp_path/'parents'), **kwargs),
                            storage_root=tmp_path/'boxes')['result']

    for aid in ('A', 'B'):
        assert dispatch('accounts.create', account_id=aid)['ok']
    return dispatch


def test_delayed_switch_cannot_revert_boxes_or_redirect_legacy_writes(call, monkeypatch):
    saved_a = threading.Event()
    release_a = threading.Event()
    sync = accounts._sync_support_and_uma_boxes

    def delayed(registry, *args, **kwargs):
        if registry['active_account'] == 'A':
            saved_a.set()
            assert release_a.wait(8)
        return sync(registry, *args, **kwargs)

    monkeypatch.setattr(accounts, '_sync_support_and_uma_boxes', delayed)
    first = []
    worker = threading.Thread(target=lambda: first.append(call('accounts.switch', account_id='A')), daemon=True)
    worker.start()
    try:
        assert saved_a.wait(5)
        # The first caller has committed A; the second finishes before A publishes its boxes.
        assert call('accounts.switch', account_id='B')['active_account'] == 'B'
    finally:
        release_a.set()
        worker.join(5)
    assert not worker.is_alive() and first[0]['ok']
    for action in ['accounts.list', 'uma.box.get', 'support.box.get']:
        assert call(action)['active_account'] == 'B'
    assert call('support.box.upsert', card_id='30028')['account_id'] == 'B'
    assert call('support.box.get', account_id='A')['count'] == 0
    assert call('support.box.get', account_id='B')['count'] == 1


@pytest.mark.parametrize('action, params', [
    ('support.box.upsert', dict(card_id='30028')),
    ('support.box.import', dict(data={'cards':[{'card_id':'30028'}]})),
    ('support.box.remove', dict(card_id='30028')),
    ('uma.box.upsert', dict(uma_id='100101', stars=5)),
    ('uma.box.import', dict(data={'umas':[{'uma_id':'100101'}]})),
    ('uma.box.remove', dict(uma_id='100101')),
])
def test_stale_ui_rejected_legacy_explicit_owner_allowed(call, tmp_path, action, params):
    before = {p:p.read_bytes() for p in tmp_path.rglob('*.json')}
    r = call(action, account_id='A', expected_active_account_id='A', **params)
    assert not r['ok'] and r['error'] == 'box_account_changed'
    assert before == {p:p.read_bytes() for p in tmp_path.rglob('*.json')}
    assert call(action, account_id='A', **params)['account_id'] == 'A'


def test_active_registry_beats_stale_file(call,tmp_path):
    p=tmp_path/'boxes/support_card_box.json'
    raw=json.loads(p.read_bytes())
    raw['active_account']='A'
    p.write_text(json.dumps(raw), encoding='utf8')
    assert call('support.box.upsert',card_id='30028')['account_id']=='B'
    assert call('support.box.get',account_id='A')['count']==0


def test_web_bindings_and_import_receipt(call):
    node=shutil.which('node')
    if not node:
        pytest.skip('Node is needed to execute actual web handlers')
    payload=dict(support=call('support.box.import', account_id='B', data={'cards':[{'card_id':'30028'}]}),
                 uma=call('uma.box.import', account_id='B',data={'umas':[{'uma_id':'100101'},{'uma_id':'100102','stars':9}]}))
    result=subprocess.run([node,str(Path(__file__).with_name('box_account_probe.cjs')),str(ROOT/'web/app.js')],
                          input=json.dumps(payload),text=True,capture_output=True,encoding='utf8',timeout=10)
    assert result.returncode==0, result.stderr
    assert 'PASS' in result.stdout
