"""Current-account monthly routing and resumption with no device, OCR or network."""
import json
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


TASK = 'monthly_match'
ENDPOINT = '127.0.0.1:65535'
DEFAULT = dict(track='highest', max_rp=0)
CUSTOM = dict(track='dirt', max_rp=2)


def finished(**changes):
    return {**dict(kind=TASK, ok=True, status='done', pending=False, reason='monthly_match_home_verified',
                   last_observation=dict(page='home', endpoint=ENDPOINT), free_completed=0, rp_used=0),
            **changes}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path/'locks'))
    monkeypatch.delenv('MAAUMA_SESSION_CATALOG', raising=False)
    root = tmp_path/'backend/runs/public-tasks'
    with backend_imports(Path(__file__).resolve().parents[1]/'backend'):
        from desktop import mfa_backend, mfa_attempt_review, umaa_public_context, receipts
        from desktop.mfa_monthly_match import STATE_FILE
        runner = Mock(return_value=finished())
        monkeypatch.setitem(sys.modules, 'core.monthly_match.runner', SimpleNamespace(run=runner))
        worker = mfa_backend.CurrentAccountBackend(root, endpoint=ENDPOINT, adb_path='mock-adb',
                                                   live_enabled=True, device_check=Mock())
        stop = Event()
        emit = Mock()
        yield SimpleNamespace(
            backend=mfa_backend, public=umaa_public_context, runner=runner, stop=stop, emit=emit,
            root=root, active=root/'active.json', state_file=STATE_FILE, worker=worker,
            run=lambda options, live=True:worker.run(TASK, options, emit, stop, execute=live),
            review=lambda:mfa_attempt_review.review(tmp_path, dict(action='inspect_public_attempt')),
            receipt=lambda result:receipts.receipt_text(dict(type='finished', message=result)))


def test_public_registration_and_preview(ctx):
    ctx.public.check_task(TASK)
    assert ctx.public.TASKS.count(TASK) == 1 and TASK in ctx.backend.TASK_OPTIONS
    preview = ctx.run({}, False)
    assert preview['dry_run'] and preview['device_actions'] == 0 and preview['options'] == DEFAULT
    assert not preview['game_task_complete'] and not ctx.active.exists()
    for track in ('highest', 'sprint', 'mile', 'medium', 'long', 'dirt'):
        options = dict(track=track, max_rp=5)
        assert ctx.run(options, False)['options'] == options
    ctx.worker.device_check.assert_not_called()
    ctx.runner.assert_not_called()


def test_public_dropdown_values_roundtrip_as_integer_budgets(ctx):
    repo = Path(__file__).resolve().parents[1]
    interface = json.loads((repo/'interface.json').read_bytes())
    node = 'UmaMonthlyMatch'
    task, = [task for task in interface['task'] if task['entry'] == node]
    assert task['default_check'] is False
    pipeline = json.loads((repo/'resource/pipeline/public-tasks.json').read_bytes())[node]
    assert pipeline['custom_action'] == node + 'BackendLive'
    assert pipeline['custom_action_param'] == dict(track='highest',max_races=0)
    tracks, budgets = (interface['option'][key] for key in task['option'])

    def params(group, key):
        values = {case['name']:case['pipeline_override'][node]['custom_action_param'][key]
                  for case in group['cases']}
        assert values[group['default_case']] == DEFAULT[key]
        return list(values.values())

    tracks = params(tracks, 'track')
    assert set(tracks) == {'highest', 'sprint', 'mile', 'medium', 'long', 'dirt'}
    import re
    assert budgets['type'] == 'input'
    field, = budgets['inputs']
    assert field['name']=='max_races' and field['default']=='0' and field['pipeline_type']=='int'
    assert budgets['pipeline_override'][node]['custom_action_param']=={'max_races':'{max_races}'}
    assert all(re.fullmatch(field['verify'],str(n)) for n in range(101))
    assert not any(re.fullmatch(field['verify'],v) for v in ('101','-1','1.0','abc'))
    for track in tracks:
        for budget in range(6):
            payload = json.loads(json.dumps(dict(track=track, max_rp=budget)))
            assert ctx.run(payload, False)['options'] == payload
        for n in (0,1,5,6,17,100):
            payload = dict(track=track, max_races=n)
            assert ctx.run(payload, False)['options'] == (payload if n else dict(track=track,max_rp=0))
    ctx.runner.assert_not_called()


@pytest.mark.parametrize('options', [
    None, [], {'track': 'all'}, {'track': False}, {'max_rp': -1}, {'max_rp': 6}, {'max_rp': True},
    {'max_rp': 1.0}, {'max_rp': '1'}, {'allow_existing_jelly': True}, {'refill': True},
    {'max_races':101}, {'max_races':-1}, {'max_races':True}, {'max_races':1.5}, {'max_races':'5'},
    {'max_races':10,'max_rp':3},
])
def test_bad_options_fail_before_device_check(ctx, options):
    result = ctx.run(options)
    assert result['reason'] == 'task_options_invalid' and result['device_actions'] == 0
    ctx.worker.device_check.assert_not_called()
    ctx.runner.assert_not_called()
    assert not ctx.active.exists()


@pytest.mark.parametrize('options,report,summary', [
    ({}, finished(), '免费赛 0 场'),
    (CUSTOM, finished(free_completed=3, rp_used=2), '消耗 RP 2 点'),
    (dict(track='dirt',max_races=100), finished(free_completed=5,rp_used=95,jelly_used=90), '果冻 90 个'),
    ({}, finished(status='skipped', skip_reason='event_unavailable'), '活动未开放'),
])
def test_terminal_receipt_is_bound_to_task_and_endpoint(ctx, options, report, summary):
    ctx.runner.return_value = report
    result = ctx.run(options)
    assert result['ok'] and not result['pending'] and not ctx.active.exists()
    assert result['game_task_complete'] is (report['status'] == 'done')
    assert result['skip_verified'] is (report['status'] == 'skipped')
    output = Path(result['output_dir'])
    ctx.runner.assert_called_once_with(options or DEFAULT, endpoint=ENDPOINT, adb_path='mock-adb',
                                       output=output, emit=ctx.emit, stop=ctx.stop, resume_from=None)
    assert summary in ctx.receipt(result)
    assert json.loads((output/'adapter_result.json').read_bytes())['ok']


@pytest.mark.parametrize('changes', [
    dict(kind='jjc'), dict(status='other'), dict(reason='other'), dict(pending=True), dict(account_conflict=True),
    dict(action_outcome={'execution_status': 'uncertain'}), dict(free_completed=-1), dict(rp_used=1),
    dict(rp_used=False), dict(last_observation={'page': 'home', 'endpoint': '127.0.0.1:65534'}),
    dict(last_observation={'page': 'races', 'endpoint': ENDPOINT}), dict(status='skipped'),
    dict(status='skipped', skip_reason='event_unavailable', free_completed=1),
])
def test_incomplete_or_over_budget_never_releases_the_attempt(ctx, changes):
    ctx.runner.return_value = finished(**changes)
    result = ctx.run({})
    assert not result['ok'] and not result['game_task_complete'] and not result['skip_verified']
    assert not result['retry_allowed'] and not result['queue_continue'] and ctx.active.is_file()
    assert not ctx.backend.release_retryable_attempt(ctx.root, ENDPOINT)
    ctx.runner.assert_called_once()


def interrupt(ctx, **changes):
    ctx.runner.return_value = dict(kind=TASK, ok=False, pending=True, reason='monthly_interrupted', **changes)
    first = ctx.run(CUSTOM)
    assert not first['ok'] and ctx.active.exists()
    output = Path(first['output_dir'])
    state = dict(endpoint=ENDPOINT, options=CUSTOM, free_completed=2, rp_used=1, pending={'cost':'rp'})
    (output/ctx.state_file).write_text(json.dumps(state), encoding='utf8')
    return output


def test_resume_same_directory_and_budget_only(ctx):
    output = interrupt(ctx)
    review = ctx.review()
    assert review['can_resume'] and '月度对抗赛' in review['hint']
    for options in ({}, dict(CUSTOM, max_rp=3), dict(CUSTOM, track='long')):
        result = ctx.run(options)
        assert result['reason'] == 'mfa_active_attempt_requires_review'
        assert '月度对抗赛' in ctx.receipt(result) and '重启大赛' not in ctx.receipt(result)
    ctx.runner.assert_called_once()
    ctx.runner.return_value = finished(free_completed=2, rp_used=2)
    result = ctx.run(CUSTOM)
    assert result['game_task_complete'] and not ctx.active.exists()
    assert ctx.runner.call_count == 2
    assert ctx.runner.call_args.kwargs['resume_from'] == ctx.runner.call_args.kwargs['output'] == output
    assert len(list(output.glob('previous-adapter-*.json'))) == 1


def test_operator_stop_disallows_skip_and_replay(ctx):
    def stopped(*args, **kwargs):
        kwargs['stop'].set()
        return finished(status='skipped', skip_reason='event_unavailable')

    ctx.runner.side_effect = stopped
    result = ctx.run({})
    assert result['reason'] == 'operator_stop' and not result['ok'] and not result['skip_verified']
    assert ctx.active.exists() and '已自动跳过' not in ctx.receipt(result)
    ctx.runner.assert_called_once()


@pytest.mark.parametrize('issue', ['missing', 'broken', 'bad_receipt', 'endpoint', 'budget', 'overrun', 'conflict'])
def test_bad_journal_or_account_conflict_does_not_restart(ctx, issue):
    output = interrupt(ctx, account_conflict=issue == 'conflict')
    path = output/ctx.state_file
    state = json.loads(path.read_bytes())
    if issue == 'missing':
        path.unlink()
    elif issue == 'broken':
        path.write_bytes(b'{')
    elif issue == 'bad_receipt':
        (output/'adapter_result.json').write_bytes(b'{')
    elif issue != 'conflict':
        state.update({'endpoint':dict(endpoint='127.0.0.1:65534'), 'budget':dict(options=DEFAULT),
                      'overrun':dict(rp_used=3)}[issue])
        path.write_text(json.dumps(state), encoding='utf8')
    assert not ctx.review()['can_resume']
    result = ctx.run(CUSTOM)
    assert result['device_actions'] == 0 and result['pending'] and ctx.active.exists()
    ctx.runner.assert_called_once()
