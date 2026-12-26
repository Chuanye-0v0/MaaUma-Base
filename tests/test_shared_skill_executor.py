"""Current-account D1 and standalone paths. All live methods are local doubles."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
D1 = ROOT / 'backend'
DATA = ROOT / 'pacer/backend/bridges/skills/backend/data'
ADDRESS = '127.0.0.1:16448'
GOLD, LOWER, WHITE = 'cn:弧线大师', 'cn:弯道能手○', 'cn:直线能手'


def snapshot(skill_list):
    return dict(version=1, skill_list=skill_list, factor_profile=None, rerolls=0, tp_budget=0, jewel_budget=0)


def selection(*tiers, avoid=(), through=1):
    return dict(id='demo', name='测试', through=through, avoid=list(avoid),
                tiers=[dict(id='P' + str(9 - n), label='组' + str(n + 1), skills=list(skills))
                       for n, skills in enumerate(tiers)])


@pytest.fixture
def api(monkeypatch, tmp_path):
    with backend_imports(D1):
        monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ADDRESS)
        monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path / 'local'))
        monkeypatch.setenv('UMA_ADB_PORT', '16448')
        monkeypatch.setenv('UMA_ADB_PATH', '')
        monkeypatch.setenv('PATH', os.environ['PATH'])
        monkeypatch.setenv('TESSDATA_PREFIX', '')
        from core import shared_skill_list, harvest_presets
        from core.autonomous_training import harvest, harvest_skills
        from core.skill_planner.catalog import SkillCatalog
        from desktop import skill_once, mfa_backend, umaa_seed_cycle
        from scripts import plan_fresh_skill_acquisition
        catalog_path = DATA / 'skills/cn-20260916/cn_skill_planner_catalog.json'
        catalog = SkillCatalog.load(catalog_path)
        data = harvest_presets.catalog(DATA / 'harvest/catalog.json')
        monkeypatch.setattr(harvest_presets, 'catalog', lambda: data)
        monkeypatch.setattr(umaa_seed_cycle, 'catalog', lambda: data)
        yield NS(lists=shared_skill_list, presets=harvest_presets, planner=plan_fresh_skill_acquisition,
                 catalog=catalog, library=data, catalog_path=catalog_path, harvest=harvest,
                 skills=harvest_skills, once=skill_once, mfa=mfa_backend, seed=umaa_seed_cycle)


def test_selection_cutoff_exclusions_and_snapshot(api):
    raw = selection([GOLD, LOWER, GOLD], [GOLD, WHITE], ['cn:弯道恢复○'], through=2, avoid=[LOWER])
    original = deepcopy(raw)
    bound = api.lists.resolve_skill_list(raw)
    assert bound['skill_ids'] == [GOLD, WHITE]
    assert [r['skills'] for r in bound['tiers']] == [[GOLD], [WHITE]]
    assert raw == original
    snap = dict(snapshot(raw), rerolls=2, tp_budget=70, jewel_budget=77)
    daily = api.mfa.validate_options('harvest', dict(learn_skills=True, preset=snap))
    seed = api.seed.validate(dict(cycle=dict(max_cycles=1, integrated=True, adopt_existing=False, resume=False),
                                  plant={}, harvest=daily), library=api.library)
    raw['tiers'][0]['skills'].clear()
    assert api.lists.resolve_skill_list(daily['preset']['skill_list']) == bound
    assert api.lists.resolve_skill_list(seed['harvest']['preset']['skill_list']) == bound
    assert seed['harvest']['preset']['factor_profile']['id'] == 'seed-goals'
    for key in ('rerolls', 'tp_budget', 'jewel_budget'):
        assert daily['preset'][key] == seed['harvest']['preset'][key] == snap[key]


def test_legacy_flat_list_still_roundtrips(api):
    raw = dict(id='flat', name='旧技能', skill_ids=[WHITE, GOLD])
    assert api.presets.validate_snapshot(snapshot(raw)) == snapshot(raw)
    assert api.lists.resolve_skill_list(raw)['skill_ids'] == [WHITE, GOLD]
    assert api.lists.resolve_skill_list(None)['skill_ids'] == []


@pytest.mark.parametrize('cutoff', [0, -1, True, 3, '2'])
def test_bad_cutoff_does_not_extend_purchase_scope(api, cutoff):
    with pytest.raises(ValueError, match='through_invalid'):
        api.presets.validate_snapshot(snapshot(selection([GOLD], [WHITE], through=cutoff)))


def _build(skill_list, standalone=False):
    return dict(turn_id='test', target_mode='race',
                race_profile=dict(distance_type='harvest_unbound', style='any' if standalone else 'leader'),
                policy=dict(harvest_only=True), single_skill_learning=standalone, harvest_skill_list=skill_list)


def _plan(api, skill_list, prices, *, balance, owned=(), standalone=False, spend_down=False):
    build = _build(skill_list, standalone)
    build['policy']['spend_down']=spend_down
    build['harvest_planner_allowed_skill_ids'] = sorted(api.skills.harvest_eligible_skill_ids(api.catalog_path, build))
    candidates = [dict(skill_id=key, display_cost=pt, cost_basis='observed_final', recognition_confidence=.99,
                       identity_binding=dict(status='auto_confirmed', confidence=.99, margin=.9, evidence_dimensions=4),
                       source_evidence=[dict(page_index=0, source_page='skills', row_index=i, fragment_only=False)])
                  for i, (key, pt) in enumerate(prices.items())]
    available, diagnostic = api.planner._planner_available_skills(
        dict(owned_skills=list(owned), available_skills=candidates), build, api.catalog)
    data = {**build, 'source_capture_sha256': 'f' * 64, 'owned_skills': list(owned), 'available_skills': available,
            'trigger': 'final_build', 'current_skill_pt': balance, 'schema_version': 'uma.skill_purchase_context.v1',
            'policy': api.planner._planner_policy_from_build_context(build)}
    plan = api.planner._plan_harvest_styles(data, build, api.catalog)
    return [row.skill_id for row in plan.purchases], diagnostic, plan.remaining_skill_pt


@pytest.mark.parametrize('standalone', [False, True])
def test_verified_inventory_only_named_clicks_order_and_game_price(api, standalone):
    prices = {LOWER: 85, GOLD: 311, WHITE: 95, 'cn:跟前弯道○': 80}
    scope = selection([GOLD], [WHITE], through=2)
    picked, diag, remaining = _plan(api, scope, prices, balance=400, standalone=standalone)
    assert picked == [GOLD] and remaining == 89
    assert set(diag['planner_candidate_ids']) == {GOLD, WHITE}
    assert _plan(api, scope, prices, balance=210, standalone=standalone)[0] == [WHITE]
    assert _plan(api, selection([GOLD]), prices, balance=210, standalone=standalone)[0] == []
    assert _plan(api, selection([LOWER]), prices, balance=900, standalone=standalone)[0] == [LOWER]
    assert _plan(api, selection([GOLD], avoid=[LOWER]), prices, balance=900, standalone=standalone)[0] == []
    assert _plan(api, selection([GOLD], avoid=[LOWER]), prices, owned=[LOWER],
                 balance=900, standalone=standalone)[0] == [GOLD]


def test_empty_or_irrelevant_unresolved_row_does_not_force_filler(api):
    _, diag, remaining = _plan(api, selection([WHITE]), {GOLD: 170}, balance=500)
    report = dict(planner_candidate_filter=diag, parser_manifest=dict(skills=[
        dict(name='弧线大师', acquired=False, plus_available=True, cost=170)]))
    assert not api.skills._has_affordable_unresolved_skill(report, remaining)
    report['parser_manifest']['skills'][0]['name'] = '直线能手'
    assert api.skills._has_affordable_unresolved_skill(report, remaining)


@pytest.mark.parametrize('listed,enabled,reason', [
    (None, True, 'skill_list_empty'),
    (selection([], [WHITE]), True, 'skill_list_empty'),
    (selection([GOLD], avoid=[GOLD]), True, 'skill_list_empty'),
    (selection([GOLD]), False, None),
])
def test_harvest_skips_before_opening_page(api, tmp_path, listed, enabled, reason):
    observed = dict(endpoint=ADDRESS, page='finish_ready', actions={'open_skills': {}, 'finish_training': {}},
                    current_skill_points=2800)
    device = NS(endpoint=ADDRESS, output_dir=tmp_path, context={}, capture=Mock(return_value=observed),
                step=Mock(side_effect=AssertionError('must not open skill page')))
    runner = api.harvest.HarvestRunner(device, Mock(), threading.Event(), preset=snapshot(listed))
    runner._finish_without_skills = Mock(side_effect=RuntimeError('test_finished'))
    result = runner.run(execute=True, learn_skills=enabled, update_team=False)
    assert result.get('skill_learning_skipped_reason') == reason
    assert device.context['harvest_learn_skills'] is False
    runner._finish_without_skills.assert_called_once()
    device.step.assert_not_called()


def test_last_purchase_gate_rejects_extra_skill(api, monkeypatch, tmp_path):
    context = dict(_build(selection([GOLD])), planner_catalog=str(api.catalog_path))
    plan = dict(selected_action_ids=[LOWER], items=[dict(action_id=LOWER, skill_id=LOWER)],
                expected_remaining_skill_points=100)
    (tmp_path / 'plan.json').write_text(json.dumps(plan), encoding='utf8')
    (tmp_path / 'items.json').write_text('{}', encoding='utf8')
    monkeypatch.setattr(api.skills, 'prepare_skills', Mock(return_value=dict(
        status='ready', batch_plan_path=str(tmp_path / 'plan.json'), inventory_path=str(tmp_path / 'items.json'))))
    monkeypatch.setattr(api.skills, 'validate_skill_batch_plan', lambda *_: (True, 'ok'))
    monkeypatch.setattr(api.skills, 'select_and_open_purchase_confirmation', Mock(side_effect=AssertionError('no taps')))
    report = api.skills.learn_harvest_skills(object(), tmp_path, context, execute=True)
    assert report['reason'] == 'harvest_plan_policy_violation'
    api.skills.select_and_open_purchase_confirmation.assert_not_called()


def _request(tmp_path, **kwargs):
    return {'action': 'learn_once', 'confirm': True,
            'connection': {'endpoint': ADDRESS, 'adb_path': str(tmp_path / 'fake-adb')},
            'skill_list': selection([GOLD], [LOWER]), **kwargs}


def test_no_confirmation_or_no_target_never_binds_device(api, tmp_path, monkeypatch):
    bind = Mock(side_effect=AssertionError('device not needed'))
    monkeypatch.setattr(api.once, 'bind', bind)
    assert api.once.request(_request(tmp_path, confirm=False))['ok'] is False
    result = api.once.request(_request(tmp_path, skill_list=selection([], [GOLD])))
    assert result['results'][0]['reason'] == 'skill_list_empty'
    bind.assert_not_called()


@pytest.mark.parametrize('entry', ['finish_ready', 'skills', 'home', 'selection_pending'])
def test_single_reuses_one_batch_never_submits_finish(api, tmp_path, monkeypatch, entry):
    base = tmp_path / 'backend'
    (base / 'data').mkdir(parents=True)
    (base / 'data/skill_database.json').touch()
    (tmp_path / 'fake-adb').touch()
    monkeypatch.setattr(api.once, 'backend_root', lambda: base)
    observed = dict(page=entry, endpoint=ADDRESS, actions={'open_skills': {}}, current_skill_points=400,
                    skill_cart_disabled=True)
    if entry == 'selection_pending':
        observed.update(page='skills', skill_cart_disabled=False, actions={'open_skill_confirmation': {}})
    after = {**observed, 'page': 'skills', 'actions': {}}
    device = NS(endpoint=ADDRESS, context={}, capture=Mock(return_value=observed),
                step=Mock(return_value=dict(action_id='open_skills', performed=True, observation=after)))
    monkeypatch.setattr(api.once, '_device', Mock(return_value=device))
    learn = Mock(return_value=dict(ok=True, reason='harvest_skill_learning_verified',
                                   learned_count=1, remaining_skill_points=89))
    monkeypatch.setattr(api.skills, 'learn_harvest_skills', learn)
    result = api.once.request(_request(tmp_path))
    if entry in ('home', 'selection_pending'):
        assert result['ok'] is False
        assert result['reason'] in ('skill_once_page_required', 'skill_once_cart_not_empty')
        learn.assert_not_called()
    else:
        assert result['ok'] and result['results'][0]['learned_count'] == 1
        learn.assert_called_once()
        assert learn.call_args.args[2]['single_skill_learning'] is True
        assert learn.call_args.args[2]['harvest_skill_list']['through'] == 1
        assert learn.call_args.kwargs['execute'] is True
    if entry == 'finish_ready':
        assert [c.args[0] for c in device.step.call_args_list] == ['open_skills']
    else:
        device.step.assert_not_called()


def test_shared_device_lease_blocks_before_connection(api, tmp_path, monkeypatch):
    from core.device_occupancy import DeviceBusy
    import core.device_occupancy as lease
    (tmp_path / 'fake-adb').touch()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data/skill_database.json').touch()
    monkeypatch.setattr(api.once, 'backend_root', lambda: tmp_path)
    monkeypatch.setattr(lease, 'hold', Mock(side_effect=DeviceBusy()))
    monkeypatch.setattr(api.once, '_device', Mock(side_effect=AssertionError('must not connect')))
    result = api.once.request(_request(tmp_path))
    assert not result['ok'] and result['reason'] == 'device_busy'
    api.once._device.assert_not_called()


@pytest.mark.parametrize('listed', [None, selection([], [WHITE]), selection([GOLD], avoid=[GOLD])])
@pytest.mark.parametrize('receipt', ['new', 'skip_reason_only', 'legacy_enabled', 'legacy_disabled'])
def test_resume_matches_requested_switch_not_empty_list_skip(api, tmp_path, monkeypatch, listed, receipt):
    from core.autonomous_training import live
    from desktop import mfa_plant_resume
    source = tmp_path / 'account/tasks/1/harvest'
    source.mkdir(parents=True)
    dest = tmp_path / 'resume'
    dest.mkdir()
    observed = dict(page='finish_ready', endpoint=ADDRESS, current_skill_points=800,
                    actions={'open_skills': {}, 'finish_training': {}})
    device = NS(endpoint=ADDRESS, context={}, output_dir=source, capture=Mock(return_value=observed),
                connect=Mock(), step=Mock(side_effect=AssertionError('must not open skills')))
    requested = receipt != 'legacy_disabled'
    options = dict(learn_skills=requested, update_team=False, preset=snapshot(listed) if listed else None)
    # Pause immediately before the normal, no-purchase finish entry.
    finish = Mock(side_effect=RuntimeError('operator_stop'))
    monkeypatch.setattr(api.harvest.HarvestRunner, '_finish_without_skills', finish)
    prior = api.harvest.HarvestRunner(device, Mock(), threading.Event(), preset=options['preset']).run(
        execute=True, learn_skills=requested, update_team=False)
    context = device.context
    assert context['harvest_learn_skills'] is False
    prior.update(current_account_only=True, prior_submission=str(source))
    context.update(prior_submission=str(source), request_id='fixture', start_submitted=True)
    if receipt == 'new':
        assert context['harvest_learn_skills_requested'] is True
        prior.pop('skill_learning_skipped_reason')
    else:
        context.pop('harvest_learn_skills_requested', None)
    if receipt == 'legacy_enabled':
        context['harvest_learn_skills'] = True
        prior.pop('skill_learning_skipped_reason')
    for name, data in [('context', context), ('adapter_result', prior), ('submitted-recovery-result', prior)]:
        (source / (name + '.json')).write_text(json.dumps(data), encoding='utf-8')
    resume = NS(endpoint=ADDRESS, context={}, capture=Mock(return_value=observed), connect=Mock(), step=device.step)
    monkeypatch.setattr(live, 'AutonomousDevice', Mock(return_value=resume))

    def resume_daily(saved):
        return api.mfa._execute_current('harvest', saved, endpoint=ADDRESS, adb_path='',
                                        output=dest, skill_database=None, emit=Mock(),
                                        stop=threading.Event(), resume_harvest_from=source)

    paused = resume_daily(options)
    assert paused['reason'] == 'operator_stop'
    assert resume.context['harvest_learn_skills'] is False
    assert finish.call_count == 2
    resume.step.assert_not_called()
    plant = NS(endpoint=ADDRESS, context={'request_id': 'fixture'})
    mfa_plant_resume._restore_continuation(plant, source, source, options)
    assert plant.context['harvest_learn_skills'] is context['harvest_learn_skills']
    changes = [dict(learn_skills=not requested), dict(update_team=True)]
    if receipt in ('new', 'skip_reason_only'):
        changes.append(dict(preset=snapshot(selection([WHITE]))))
    for fields in changes:
        changed = {**options, **fields}
        with pytest.raises(RuntimeError, match='harvest_resume_owner_unverified'):
            resume_daily(changed)
        with pytest.raises(RuntimeError, match='plant_continuation_options_changed'):
            mfa_plant_resume._restore_continuation(plant, source, source, changed)


def test_skill_once_fresh_worker_binds_before_importing_device(tmp_path):
    # Start with no device environment in a separate interpreter. Load the
    # production entrypoint and modules, replacing the actual device only.
    (tmp_path / 'fake-adb').touch()
    (tmp_path / 'backend/data').mkdir(parents=True)
    (tmp_path / 'backend/data/skill_database.json').touch()
    probe = """
import builtins, os, pathlib, runpy, sys
sys.path.insert(0, sys.argv[1])
from desktop import umaa_public_context as ctx
ctx.backend_root = lambda: pathlib.Path.cwd() / 'backend'
imports = set()
original = builtins.__import__
class OfflineDevice:
    def __init__(self, address, *args):
        self.endpoint, self.context = address, {}
    def connect(self): pass
    def capture(self):
        return dict(endpoint=self.endpoint, page='home')
def watch(name, *args, **kwargs):
    if name in ('core.device_occupancy', 'core.autonomous_training.live', 'core.autonomous_training.harvest_skills'):
        assert ctx.endpoint() == '127.0.0.1:16448'
        assert os.environ['UMA_ADB_PORT'] == '16448'
        assert pathlib.Path(os.environ['UMA_ADB_PATH']).name == 'fake-adb'
        imports.add(name)
    module = original(name, *args, **kwargs)
    if name == 'core.harvest_presets':
        module.catalog = lambda: {'skills': [{'id':'cn:弧线大师'}, {'id':'cn:弯道能手○'}], 'factors': []}
    if name == 'core.autonomous_training.live':
        module.AutonomousDevice = OfflineDevice
    return module
builtins.__import__ = watch
runpy.run_module('desktop.skill_once', run_name='__main__')
assert len(imports) == 3, imports
"""
    env = {k: v for k, v in os.environ.items() if k not in {'UMA_PUBLIC_ENDPOINT', 'UMA_ADB_PORT', 'UMA_ADB_PATH'}}
    env['UMA_PUBLIC_LOCK_ROOT'] = str(tmp_path / 'locks')
    raw = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c', probe, str(D1)], env=env, cwd=tmp_path,
                         input=json.dumps(_request(tmp_path)), capture_output=True, encoding='utf-8', timeout=20)
    assert raw.returncode == 0, (raw.stdout, raw.stderr)
    assert json.loads(raw.stdout)['reason'] == 'skill_once_page_required'


@pytest.mark.parametrize('standalone',[False,True])
def test_spend_down_only_after_list_and_no_banned_or_empty(api,standalone):
    costs={WHITE:110,GOLD:210}
    ordinary=selection([WHITE])
    assert _plan(api,ordinary,costs,balance=330,standalone=standalone)[0]==[WHITE]
    picked,_,remaining=_plan(api,ordinary,costs,balance=330,standalone=standalone,spend_down=True)
    assert set(picked)=={WHITE,GOLD} and remaining==10
    assert _plan(api,ordinary,costs,balance=210,standalone=standalone,spend_down=True)[0]==[WHITE]
    assert _plan(api,selection([WHITE],avoid=[GOLD]),costs,balance=330,standalone=standalone,spend_down=True)[0]==[WHITE]
    assert _plan(api,selection([WHITE],avoid=[LOWER]),costs,balance=330,standalone=standalone,spend_down=True)[0]==[WHITE]
    assert api.presets.spend_down_targets(None,api.catalog)==[]
    assert api.presets.spend_down_targets(selection([WHITE],avoid=[WHITE]),api.catalog)==[]
    assert api.presets.listed_targets(dict(skill_ids=[WHITE]),api.catalog)==[WHITE]
    for enabled in (True,False):
        profile=dict(snapshot(ordinary),spend_down=enabled)
        validated=api.mfa.validate_options('harvest',dict(learn_skills=True,preset=profile))
        assert validated['preset']['spend_down'] is enabled
