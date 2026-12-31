"""Offline checks of saved parent identities and the read-only picker snapshot."""
from copy import deepcopy
import importlib
import json
from pathlib import Path

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
with backend_imports(ROOT / 'pacer/backend'):
    from core.auto_trainer.parent_identity import (
        match_parent, normalize_parent_selection, prepare_parent_target, select_parent,
    )


def factors(blue, red, stars=3):
    return [{'kind': 'blue', 'factor_key': 'blue:' + blue, 'stars': stars},
            {'kind': 'red', 'raw_name': red, 'stars': 2}]


def scanned():
    return {'entry_id': 'mare_14', 'character_name': '醒目飞鹰', 'variant_name': '[黄昏三人组]',
            'trained_on': '2026/12/14',
            'self': {'status': 'partial', 'scope': ['blue', 'red'], 'factors': factors('速度', '短距离')},
            'parents': [{'factors': factors('耐力', '英里')}, {'factors': factors('力量', '泥地')}]}


def test_legacy_inheritance_and_one_side_only():
    assert normalize_parent_selection(None) is None
    assert normalize_parent_selection({}) is None
    plan = normalize_parent_selection({'right': dict(scanned(), source='friend')})
    assert list(plan) == ['right']
    assert plan['right']['source'] == 'friend'
    assert normalize_parent_selection(plan) == plan
    with pytest.raises(ValueError, match='好友'):
        normalize_parent_selection({'left': plan['right']})
    with pytest.raises(ValueError, match='同一匹'):
        normalize_parent_selection({'left': scanned(), 'right': scanned()})


def test_identity_is_not_a_local_id_and_no_evidence_is_exported():
    with pytest.raises(ValueError):
        prepare_parent_target({'entry_id': 'mare_14'})
    raw = scanned()
    raw['portraits'] = {'self': {'screenshot': 'private.png'}}
    raw['self']['factors'][0]['sources'] = [{'screenshot': 'private.png', 'page': 1}]
    evidence = {'identity': {'name': '醒目飞鹰', 'outfit': '黄昏凯旋', 'score': 22014,
                             'raw': ['sensitive']}}
    before = deepcopy(raw)
    target = prepare_parent_target(raw, evidence=evidence)
    assert raw == before
    assert target['variant_id'] == '104602'
    assert target['variant_name'] == '黄昏凯旋'
    assert target['score'] == 22014
    assert not any(k in json.dumps(target) for k in ('private.png', 'sensitive', 'sources', 'portraits'))
    assert match_parent(target, {'entry_id': 'mare_14'}) == 'possible'
    assert match_parent(target, {'name': '醒目飞鹰', 'score': 22014}) == 'possible'
    assert match_parent(target, {'identity': {'name': '醒目飞鹰', 'outfit': '【黄昏凯旋】',
                                              'score': '22,014'}}) == 'match'


def test_same_costume_requires_specific_horse_and_ties_need_review():
    target = prepare_parent_target(dict(scanned(), score=24512))
    a = {'variant_id': 104602, 'score': 23177}
    b = {'variant_id': 104602, 'score': 24512}
    assert select_parent(target, [a, b]) == {'status': 'matched', 'index': 1}
    assert select_parent(target, [b, dict(b, entry_id='other')]) == {'status':'ambiguous','index':None}
    assert select_parent(target, [a]) == {'status':'not_found','index':None}
    assert select_parent(target, [{'variant_id':104602}]) == {'status':'insufficient','index':None}
    assert match_parent(target, {'variant_id':'104601', 'score':24512}) == 'mismatch'


def test_friend_scope_and_actual_stats():
    target = prepare_parent_target({'variant_id': '100602', 'stats':[1299,801,856,735,1202]}, source='friend')
    assert target['variant_name'] == '奇迹的胜利之星'
    assert target['variant_id'] != '100646'  # art-resource ID
    same = {'name': '小栗帽', 'outfit': '奇迹的白星', 'stats':target['stats'], 'source':'friend'}
    assert match_parent(target, same) == 'match'
    assert match_parent(target, dict(same, source='own')) == 'mismatch'
    assert match_parent(target, dict(same, is_followed=False)) == 'mismatch'
    assert match_parent(target, dict(same, stats={'speed':1299})) == 'possible'
    assert match_parent(target, dict(same, stats={'speed':1300})) == 'mismatch'


def test_node_factors_never_merge_lineage():
    raw = scanned()
    target = prepare_parent_target(raw)
    same = {'variant_id':'104602', 'factors':factors('speed', 'short'), 'parents':raw['parents'][::-1]}
    assert match_parent(target,same) == 'match'
    assert match_parent(target,dict(same,parents=[raw['parents'][0],None])) == 'possible'
    assert match_parent(target,dict(same,parents=[None,None],training_date={'raw':'2026-12-14'})) == 'match'
    assert match_parent(target,dict(same,factors=factors('速度','短距离',2))) == 'mismatch'
    assert match_parent(target,dict(same,factors=factors('速度','短距离',None))) == 'possible'
    other = dict(same, parents=[raw['parents'][0], {'factors':factors('智力','泥地')}])
    assert match_parent(target,other) == 'mismatch'


def test_picker_reads_only_the_bound_scan_and_keeps_missing_score_unknown(tmp_path):
    with backend_imports(ROOT / 'backend'):
        store=importlib.import_module('core.parent_library')
        api=importlib.import_module('desktop.parent_library_api')
        entry=scanned()
        for node in entry['parents']:
            node['scope'] = ['blue','red']
        relative=Path('scans') / ('a' * 32) / entry['entry_id']
        entry['self']['factors'][0]['sources']=[{'page':1, 'screenshot':(relative/'page-001.png').as_posix()}]
        for account in ('A','B'):
            initial=store.upsert_entry(store.new_library(library_id='local'), entry)
            store.save_library(initial, root=tmp_path, account_id=account, expected_revision=0)
        path=store.store_path(tmp_path,account_id='A')
        before=path.read_bytes()
        folder=path.parent / relative
        folder.mkdir(parents=True)
        evidence=folder/'scan-evidence.json'
        evidence.write_text(json.dumps({'identity': {'score':23451, 'name':'醒目飞鹰'}}), encoding='utf8')

        def row(account, action='parent_library_picker_snapshot'):
            answer=api.dispatch({'action':action,'account_id':account},root=tmp_path)
            assert answer['ok'], answer
            return answer['results'][0]['snapshot']['entries'][0]

        assert row('A')['score'] == 23451
        assert row('B')['score'] is None
        assert 'score' not in row('A','parent_library_planner_snapshot')
        assert 'page-001.png' not in json.dumps(row('A'))
        evidence.write_text(json.dumps({'identity':{'name':'小栗帽','score':22222}}),encoding='utf8')
        assert row('A')['score'] is None
        evidence.write_text('{',encoding='utf8')
        assert row('A')['score'] is None
        assert path.read_bytes() == before


def test_picker_snapshot_is_one_pass_and_keeps_only_picker_fields(tmp_path, monkeypatch):
    with backend_imports(ROOT / 'backend'):
        store = importlib.import_module('core.parent_library')
        api = importlib.import_module('desktop.parent_library_api')
        entry = scanned()
        entry['nickname'] = 'private label'
        entry['self']['scope'].extend(['green', 'white'])
        entry['self']['factors'].extend([
            {'kind': 'green', 'factor_key': 'green:固有', 'stars': 2},
            {'kind': 'white', 'factor_key': 'white:弯道', 'stars': 1},
        ])
        entry['parents'][0].update(character_id='1006', variant_id='100602', scope=['blue', 'red'])
        entry['parents'][1] = None
        initial = store.new_library(library_id='local')
        initial['entries'] = [dict(entry, entry_id=f'horse_{i}') for i in range(60)]
        saved = store.save_library(initial, root=tmp_path, account_id='A', expected_revision=0)

        def unexpected(*args, **kwargs):
            pytest.fail('picker does not need planner or duplicate comparisons')

        for name in ('planner_snapshot', 'list_entries', '_duplicates', 'assess_entry'):
            monkeypatch.setattr(store, name, unexpected)

        request = {'action': 'parent_library_picker_snapshot', 'account_id': 'A'}
        result = api.dispatch(request, root=tmp_path)['results'][0]
        assert result['account_id'] == 'A'
        snapshot = result['snapshot']
        assert set(snapshot) == {'entries', 'revision'}
        assert snapshot['revision'] == saved['revision']
        assert [row['entry_id'] for row in snapshot['entries']] == [f'horse_{i}' for i in range(60)]
        first = snapshot['entries'][0]
        assert set(first) == {'entry_id', 'character_name', 'variant_name', 'trained_on',
                              'score', 'self', 'parents'}
        assert first['score'] is None
        assert first['parents'][0]['variant_id'] == '100602'
        assert first['parents'][1] is None
        assert [f['kind'] for f in first['self']['factors']] == ['blue', 'red', 'green']
        assert all(set(f) == set(store.FACTOR_FIELDS) for f in first['self']['factors'])
        assert prepare_parent_target(first)['variant_id'] == '104602'
        stale = dict(request, expected_account_id='B')
        assert api.dispatch(stale, root=tmp_path)['code'] == 'parent_library_account_conflict'


@pytest.mark.parametrize('name, scanned_title, title, variant', [
    ('樱花桂冠', '[Saisir le reve]', 'Saisir le rêve', '107601'),
    ('大树快车', '[BubblegumMemories]', 'Bubblegum☆Memories', '101002'),
    ('大拓太阳神', '[Fun★Fun☆嗨翻天]', 'Fun☆Fun☆嗨翻天', '106501'),
])
def test_outfit_ocr_repairs_only_within_character(name, scanned_title, title, variant):
    target = prepare_parent_target(dict(character_name=name, variant_name=scanned_title, score=23145))
    assert (target['variant_name'], target['variant_id']) == (title, variant)
    assert select_parent(target, [dict(variant_id=variant, score='23,145')])['status'] == 'matched'
    assert select_parent(target, [dict(variant_id=variant, score=23146)])['status'] == 'not_found'
    assert select_parent(target, [dict(variant_id=variant)])['status'] == 'insufficient'
    wrong = prepare_parent_target(dict(character_name='小栗帽', variant_name=scanned_title, score=23145))
    assert 'variant_id' not in wrong


def test_unknown_outfit_is_not_the_default_costume_or_an_empty_star():
    target = prepare_parent_target({'character_name':'大树快车','score':23145})
    assert 'variant_id' not in target and 'variant_name' not in target
    choices = [dict(variant_id=vid, score=23145) for vid in ('101001','101002')]
    assert select_parent(target, choices)['status'] == 'ambiguous'
    assert select_parent(target, choices[1:])['status'] == 'matched'
    assert select_parent(target, [dict(variant_id='100602',score=23145)])['status'] == 'not_found'
    assert select_parent(target, [dict(score=23145)])['status'] == 'insufficient'
    assert 'variant_id' not in prepare_parent_target({'character_name':'大树快车','variant_name':'[★]'})


def test_list_needs_score_even_when_all_stats_are_known():
    target = prepare_parent_target(dict(variant_id='101002',stats=[1299,801,856,735,1202]))
    assert match_parent(target,target) == 'match'
    assert select_parent(target,[target])['status'] == 'insufficient'


def test_picker_details_include_three_nodes_in_requested_order_without_changing_the_list(tmp_path):
    with backend_imports(ROOT / 'backend'):
        store = importlib.import_module('core.parent_library')
        api = importlib.import_module('desktop.parent_library_api')
        catalog = tmp_path / 'factors.json'
        catalog.write_text(json.dumps({
            'factors': [
                {'key': 'white:arc', 'name': '凯旋门剧本', 'category': 'scenario', 'is_scenario': True},
                {'key': 'white:corners', 'name': '弯道能手'},
            ],
            'scenario_names': ['海外远征'],
        }), encoding='utf8')
        entry = scanned()
        entry['self']['scope'] = ['blue', 'red', 'white', 'green']
        entry['self']['factors'].extend([
            {'kind': 'white', 'factor_key': 'white:arc', 'raw_name': '凯旋门剧本', 'stars': 3,
             'sources': [{'page': 1, 'screenshot': 'local/hidden.png'}]},
            {'kind': 'green', 'raw_name': '勇往直前', 'stars': 2},
            {'kind': 'white', 'raw_name': '勇往直前', 'stars': 1},
            {'kind': 'white', 'raw_name': '海外远征', 'stars': None},
            {'kind': 'blue', 'factor_key': 'blue:speed', 'raw_name': '速度', 'stars': 3},
        ])
        first, second = entry['parents']
        first['scope'] = second['scope'] = ['blue', 'red', 'white']
        first['factors'].extend([
            {'kind': 'white', 'raw_name': '弯道能手', 'stars': 3},
            {'kind': 'white', 'factor_key': 'white:corners', 'stars': 3},
        ])
        second['factors'].extend([
            {'kind': 'white', 'factor_key': 'white:corners', 'raw_name': '弯道能乎', 'stars': 3},
            {'kind': 'white', 'raw_name': '弯道能乎', 'stars': 1},
            {'kind': 'white', 'stars': 2},
        ])
        doc = store.new_library(library_id='local')
        doc['entries'] = [entry, dict(scanned(), entry_id='empty', parents=[None,None]),
                          dict(entry, entry_id='other')]
        saved = store.save_library(doc, root=tmp_path, account_id='A', expected_revision=0)
        path = store.store_path(tmp_path, account_id='A')
        before = path.read_bytes()
        request = {'action':'parent_library_picker_snapshot', 'account_id':'A'}

        def call(**extra):
            return api.dispatch(dict(request, **extra), root=tmp_path, catalog_path=catalog)

        answer = call(entry_ids=['empty','mare_14'], expected_account_id='A')['results'][0]
        snapshot = answer['snapshot']
        assert answer['account_id'] == 'A' and snapshot['revision'] == saved['revision']
        assert [row['entry_id'] for row in snapshot['entries']] == ['empty','mare_14']
        empty, detail = snapshot['entries']
        assert empty['parents'] == [None, None]
        assert 'hidden.png' not in json.dumps(answer)
        own = detail['self']
        assert 'unknown_factor_stars' in own['missing'] and own['status'] == 'partial'
        assert len(own['factors']) == 6
        assert [(r['display_name'],r['stars']) for r in own['factors'] if r['is_scenario']] == [
            ('凯旋门剧本',3), ('海外远征',None)]
        assert [(r['kind'],r['stars']) for r in own['factors'] if r['display_name']=='勇往直前'] == [
            ('green',2), ('white',1)]
        gp1, gp2 = detail['parents']
        assert [(f['display_name'], f['stars']) for f in gp1['factors'] if f['kind']=='white'] == [
            ('弯道能手',3)]
        assert [(f['display_name'], f['stars']) for f in gp2['factors'] if f['kind']=='white'] == [
            ('弯道能手',None), (None,2)]
        assert 'unknown_factor_stars' in gp2['missing']
        assert call(entry_ids=['missing'])['results'][0]['snapshot']['entries'] == []
        assert call(entry_ids=['empty'], expected_account_id='B')['code'] == 'parent_library_account_conflict'
        assert call(entry_ids=[])['code'] == 'parent_library_invalid_request'
        assert call(entry_ids=['a','b','c'])['code'] == 'parent_library_invalid_request'
        light = call()['results'][0]['snapshot']['entries']
        assert len(light) == 3
        assert all(f['kind'] != 'white' for f in light[0]['self']['factors'])
        assert path.read_bytes() == before


def test_lightweight_picker_target_accepted_in_parent_selection():
    plan = normalize_parent_selection({
        'left': {
            'source': 'own',
            'score': 16645,
            'preferred_slot_index': 3,
            'capture_mode': 'picker_lightweight',
        },
        'right': {
            'source': 'friend',
            'score': 22804,
            'preferred_slot_index': 1,
            'capture_mode': 'picker_lightweight',
            'owner_name': '雪',
        },
    })
    assert plan == {
        'left': {
            'source': 'own',
            'score': 16645,
            'preferred_slot_index': 3,
            'capture_mode': 'picker_lightweight',
        },
        'right': {
            'source': 'friend',
            'score': 22804,
            'preferred_slot_index': 1,
            'capture_mode': 'picker_lightweight',
            'owner_name': '雪',
        },
    }
    with pytest.raises(ValueError):
        prepare_parent_target({'entry_id': 'mare_14'})
    with pytest.raises(ValueError):
        prepare_parent_target({'capture_mode': 'picker_lightweight', 'score': 0})
