"""Public harvest and seed-cycle receipts only. In-memory delivery, no device or credentials."""
from contextlib import nullcontext
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports

ENDPOINT = '127.0.0.1:65535'
KEY = 'white:直线能手'
LIBRARY = dict(version=1, skills=[], factors=[dict(key=KEY, name='直线能手')])


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(Path(__file__).resolve().parents[1] / 'backend'):
        from desktop import mfa_backend, notifications, umaa_seed_cycle
        from core import device_occupancy, harvest_presets

        send = Mock(return_value=dict(ok=True, status='accepted'))
        monkeypatch.setattr(notifications, 'send_event', send)
        monkeypatch.setattr(device_occupancy, 'hold', lambda *_: nullcontext())
        monkeypatch.setattr(mfa_backend, '_public_lock_root', lambda: tmp_path)
        monkeypatch.setattr(harvest_presets, 'catalog', lambda: LIBRARY)
        monkeypatch.setattr(umaa_seed_cycle, 'catalog', lambda: LIBRARY)
        yield SimpleNamespace(daily=mfa_backend, seed=umaa_seed_cycle, send=send)


def options(rolls=2):
    profile = dict(id='test', name='测试', star_weights=[1, 2, 3],
                   weights=[dict(key=KEY, weight=10, min_stars=1)])
    return dict(learn_skills=False, update_team=False, preset=dict(
        version=1, skill_list=None, factor_profile=profile, rerolls=rolls,
        tp_budget=0, jewel_budget=0))


def harvest(rolls=1, stars=2):
    cards = [dict(roll=n, rows=[dict(key=KEY, stars=stars if n == rolls else 1)],
                  score=10*(stars if n == rolls else 1), frame_sha256='a'*64)
             for n in range(rolls+1)]
    return dict(ok=True, reason='harvest_home_verified', last_observation=dict(page='home', endpoint=ENDPOINT),
                factor_selection=dict(done=True, rolls=rolls, free_rolls=rolls, best_roll=rolls,
                                      history=cards, retained=cards[-1]))


def run_daily(api, tmp_path, settings, result):
    backend = api.daily.CurrentAccountBackend(tmp_path, endpoint=ENDPOINT, live_enabled=True,
             executor=lambda *a, **kw: result, device_check=lambda: None)
    return backend.run('harvest', settings, lambda _: None, threading.Event(), execute=True)


@pytest.mark.parametrize('rolls,configured,expected', [(0,0,0), (1,0,1), (0,2,1), (1,2,1)])
def test_daily_confirmed_history_and_configured_zero_rolls(api,tmp_path,rolls,configured,expected):
    result = run_daily(api, tmp_path, options(configured), harvest(rolls))
    assert result['game_task_complete']
    assert api.send.call_count == expected
    if expected:
        sent = api.send.call_args.kwargs
        assert sent['event_id'] == 'career_completed'
        assert Path(result['output_dir']).parent.name in sent['dedupe_key']
        assert '原因子' in sent['content']
        assert ('第 1 次重抽' in sent['content']) == bool(rolls)


@pytest.mark.parametrize('case', ['empty', 'skipped', 'unconfirmed', 'pending', 'wrong_home',
                                  'no_preset', 'unselected_profile', 'no_sources'])
def test_skip_or_unconfigured_harvest_is_silent(api,tmp_path,case):
    settings = options()
    result = harvest(0)
    if case == 'empty':
        result.pop('factor_selection')
    elif case == 'skipped':
        result.update(skipped=True,reason='harvest_empty_home_verified')
    elif case == 'unconfirmed':
        result['factor_selection']['done'] = False
    elif case == 'pending':
        result['factor_selection']['pending'] = dict(resource='free',amount=0)
    elif case == 'wrong_home':
        result['last_observation']['page'] = 'unknown'
    elif case == 'no_preset':
        settings.pop('preset')
    elif case == 'unselected_profile':
        settings['preset']['factor_profile'] = None
    elif case == 'no_sources':
        settings['preset']['reroll_sources'] = dict(free=False,tp=False,jewel=False)
    run_daily(api, tmp_path, settings, result)
    api.send.assert_not_called()


def seed_loop(api,tmp_path, *, hit=False, during_plant=False, rolls=1, resume=False):
    settings = options()
    targets = [dict(key=KEY, min_stars=3)] if hit else []
    cycle = api.seed.validate(dict(cycle=dict(integrated=True,max_cycles=2,targets=targets),
                                   plant={},harvest=settings), library=LIBRARY)
    runner = object.__new__(api.seed.SeedCycle)
    runner.root, runner.endpoint = tmp_path, ENDPOINT
    runner.clock, runner.sleeper = lambda:0,lambda _:None
    def attempt(state,directory,task,child,source,prior,emit,stop):
        number = state['current']['number']
        assert api.send.call_count == number-1
        if task == 'plant' and not during_plant:
            return dict(ok=True,reason='started_home_verified',last_observation=dict(page='home',endpoint=ENDPOINT))
        result = harvest(rolls,3 if hit and number == 2 else 2)
        if during_plant:
            result.update(submitted_training_collected=True,reason='started_home_verified',
                          records=[dict(action_id='close_completed_training',performed=True,endpoint=ENDPOINT)])
        return result
    runner._attempt = attempt
    run = runner._run(cycle,lambda _:None,threading.Event())
    assert run['ok'] and run['completed_cycles']==2
    if resume:
        cycle['cycle']['resume']=True
        cycle['resume_target']=dict(endpoint=ENDPOINT,batch_id=Path(run['output_dir']).name)
        runner._attempt=Mock(side_effect=AssertionError('completed batch was replayed'))
        assert runner._run(cycle,lambda _:None,threading.Event())['completed_cycles']==2
    return run


@pytest.mark.parametrize('during_plant',[True,False])
@pytest.mark.parametrize('hit',[True,False])
def test_seed_pushes_every_saved_round_once_even_for_recovered_collection(api,tmp_path,hit,during_plant):
    saved=[]
    def sent(**kwargs):
        folder = next((tmp_path / '65535').glob('*/state.json'))
        state = json.loads(folder.read_bytes())
        saved.append((state['completed_cycles'],state['history'][-1]['number']))
        return dict(status='accepted')
    api.send.side_effect = sent
    report = seed_loop(api,tmp_path,hit=hit,during_plant=during_plant,resume=True)
    assert report['target_met'] is hit
    assert saved==[(1,1),(2,2)]
    assert [call.kwargs['event_id'] for call in api.send.call_args_list] == ['career_completed']*2
    batch=Path(report['output_dir']).name
    for n,call in enumerate(api.send.call_args_list,1):
        assert call.kwargs['dedupe_key']==f'seed:{batch}:cycle:{n}:factors'
        assert f'{n}/2' in call.kwargs['content']
        assert '原因子' in call.kwargs['content'] and '第 1 次重抽' in call.kwargs['content']


@pytest.mark.parametrize('status', ['muted','accepted','duplicate','failed'])
def test_seed_hit_event_is_preserved_only_if_completion_is_muted(api,tmp_path,status):
    api.send.return_value = dict(status=status)
    seed_loop(api,tmp_path,hit=True,rolls=0)
    assert [call.kwargs['event_id'] for call in api.send.call_args_list] == (
        ['career_completed']*2 + (['seed_factor_hit'] if status=='muted' else []))


def test_failed_transport_never_replays_a_harvest(api,tmp_path):
    api.send.side_effect = RuntimeError('offline failure')
    report = seed_loop(api,tmp_path,hit=True)
    assert report['ok'] and report['target_met'] and api.send.call_count==2
