"""Offline public task recovery. No ADB process, account or game input."""
import json
from pathlib import Path
from types import SimpleNamespace
from threading import Event
from unittest.mock import Mock
import pytest
from _backend_isolation import backend_imports

TCP = '127.0.0.1:5555'


def save(f, obj):
    f.parent.mkdir(exist_ok=True, parents=True)
    f.write_text(json.dumps(obj), encoding='utf8')


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', TCP)
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path/'locks'))
    monkeypatch.delenv('MAAUMA_SESSION_CATALOG', raising=False)
    save(tmp_path/'maauma-edition.json', {'edition':'community'})
    root = tmp_path/'backend/runs/public-tasks'
    output = root/'1234567890/champions_race'
    with backend_imports(Path(__file__).resolve().parents[1]/'backend'):
        from desktop import mfa_backend as b, maauma_service as svc, umaa_public_context as public
        from desktop.receipts import receipt_text
        from core import device_occupancy as leases
        opts = b.validate_options('champions_race', {'rounds':4})
        marker = dict(task='champions_race', endpoint=TCP, output=str(output), options=opts)
        report = dict(ok=False, game_task_complete=False, kind='champions_race', pending=True,
                      reason='champions_preview_source_unverified')
        book = dict(started=True, kind='champions_race', endpoint=TCP, state='pending',
                    requested_rounds=4, active_round={'number':1}, run=str(output))
        save(root/'active.json', marker)
        save(output/'adapter_result.json', report)
        save(output/'active.json', book)
        save(output/'context.json', book)
        executor = Mock(side_effect=AssertionError('unexpected execution'))
        worker = b.CurrentAccountBackend(root, endpoint=TCP, live_enabled=True, executor=executor, device_check=lambda:None)
        yield SimpleNamespace(app=tmp_path, root=root, output=output, marker=marker, report=report, opts=opts,
            active=root/'active.json', executor=executor, worker=worker, b=b, leases=leases, public=public,
            invoke=lambda task,opts:worker.run(task,opts,lambda e:None,Event(),execute=True),
            show=lambda:svc.dispatch(tmp_path,dict(action='inspect_public_attempt')),
            archive=lambda v,confirmed=True:svc.dispatch(tmp_path,dict(action='archive_public_attempt',token=v.get('token'),confirmed=confirmed)),
            receipt=lambda v:receipt_text(dict(type='finished',message=v)))


@pytest.mark.parametrize('task,opts',[('daily_rewards',{}),('harvest',{'learn_skills':False}),
                                      ('champions_race',{'rounds':1}),('champions_race',{'allow_jewels':True})])
def test_pending_matches_do_not_block_without_an_explanation(ctx,task,opts):
    assert ctx.public.normalize_endpoint('emulator-5554')==TCP
    result=ctx.invoke(task,opts)
    assert result['device_actions']==0 and result['reason']=='mfa_active_attempt_requires_review'
    assert result['occupancy']['pending'] is True
    assert all(s in ctx.receipt(result) for s in ('大赛',TCP,'查看日活占用'))
    assert ctx.active.exists() and not ctx.executor.called


def test_review_is_explicit_preserves_journal_and_frees_next_job(ctx,monkeypatch):
    monkeypatch.delenv('UMA_PUBLIC_ENDPOINT')
    view=ctx.show()
    assert view['can_resume'] and view['can_archive'] and view['reason']==ctx.report['reason']
    assert not ctx.archive(view,False)['can_archive'] and ctx.active.exists()
    assert ctx.archive(view)['status']=='archived'
    assert not ctx.active.exists() and ctx.show()['status']=='idle'
    assert json.loads(next((ctx.root/'reviewed').glob('*.json')).read_bytes())==ctx.marker
    assert (ctx.output/'context.json').read_bytes()==(ctx.output/'active.json').read_bytes()
    assert json.loads((ctx.output/'adapter_result.json').read_bytes())==ctx.report
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT',TCP)
    ctx.executor.side_effect=None
    ctx.executor.return_value=dict(ok=False,reason='fake_task_exit')
    ctx.invoke('daily_rewards',{})
    ctx.executor.assert_called_once()


def test_original_device_lease_prevents_release_even_after_connection_changed(ctx,monkeypatch):
    view=ctx.show()
    with ctx.leases.hold(ctx.public.lock_root(),TCP,'umaa_daily'):
        monkeypatch.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:16416')
        assert ctx.show()['status']=='busy' and ctx.archive(view)['status']=='busy'
        assert ctx.active.exists()
    assert ctx.archive(view)['status']=='archived'


def test_stale_review_cannot_release_changed_result_or_new_task(ctx):
    view=ctx.show()
    save(ctx.output/'adapter_result.json',dict(ctx.report,reason='new_attempt'))
    assert ctx.archive(view)['status']=='changed'
    save(ctx.active,dict(ctx.marker,task='harvest'))
    assert ctx.archive(view)['status']=='changed' and ctx.active.exists()


def test_missing_receipt_needs_manual_review(ctx):
    (ctx.output/'adapter_result.json').unlink()
    (ctx.output/'active.json').unlink()
    assert not ctx.b.release_retryable_attempt(ctx.root,TCP)
    view=ctx.show()
    assert view['pending'] is None and not view['can_resume']
    assert ctx.archive(view)['status']=='archived'


def test_other_device_is_not_an_alias(ctx):
    save(ctx.active,dict(ctx.marker,endpoint='127.0.0.1:16416'))
    assert not ctx.b.release_retryable_attempt(ctx.root,TCP)
    assert ctx.invoke('champions_race',ctx.opts)['device_actions']==0
    assert not ctx.executor.called


@pytest.mark.parametrize('finished',[True,False])
def test_finished_attempt_retires_on_same_device_without_manual_override(ctx,finished):
    save(ctx.active,dict(ctx.marker,endpoint='emulator-5554'))
    save(ctx.output/'adapter_result.json',dict(ctx.report,ok=finished,game_task_complete=finished,pending=False))
    assert ctx.b.release_retryable_attempt(ctx.root,TCP)
    assert not ctx.active.exists()


def test_same_round_can_finish_without_starting_the_remaining_rounds(ctx):
    ctx.executor.side_effect=None
    ctx.executor.return_value=dict(ok=True,complete=False,reason='champions_pending_round_home_verified',
        pending=False,requested_rounds=4,completed_rounds=1,pending_matches=0,resumed_pending_round=True,
        last_observation=dict(page='home',endpoint=TCP))
    result=ctx.invoke('champions_race',ctx.opts)
    assert ctx.executor.call_args.kwargs['resume_champions_race_from']==ctx.output
    assert ctx.executor.call_args.kwargs['output']==ctx.output
    assert result['ok'] and result['game_task_complete'] and not result['complete']
    assert result['completed_rounds']==1 and not ctx.active.exists() and '没有另行报名' in ctx.receipt(result)
    assert next(ctx.output.glob('previous-adapter-*.json')).exists()


def test_failed_retry_keeps_evidence(ctx):
    ctx.executor.side_effect=None
    ctx.executor.return_value=dict(ok=False,reason='unverified',pending=False)
    result=ctx.invoke('champions_race',ctx.opts)
    assert not result['ok'] and result['pending'] and ctx.active.exists()
    assert (ctx.output/'context.json').read_bytes()==(ctx.output/'active.json').read_bytes()
    assert ctx.show()['can_archive']


def test_no_fresh_run_from_account_conflict(ctx):
    save(ctx.output/'adapter_result.json',dict(ctx.report,reason='account_connection_conflict'))
    assert not ctx.show()['can_resume']
    assert ctx.invoke('champions_race',ctx.opts)['device_actions']==0 and not ctx.executor.called


@pytest.mark.parametrize('task,reason', [('activities', 'daily_races_home_verified'),
                                        ('daily_rewards', 'daily_rewards_home_verified')])
def test_daily_runner_receipt_is_scoped_to_its_task_and_original_device(ctx, task, reason):
    output = ctx.root/'1234567890'/task
    save(ctx.active, dict(ctx.marker, task=task, output=str(output)))
    report = dict(kind='daily_activities', ok=True, game_task_complete=True, reason=reason,
                  pending_race=False, pending_exchange=False, last_observation=dict(page='home', endpoint=TCP))
    for change in [dict(pending_race=True), dict(pending_exchange=True), dict(pending=True),
                   dict(reason='daily_rewards_home_verified' if task=='activities' else 'daily_races_home_verified'),
                   dict(last_observation=dict(page='home', endpoint='127.0.0.1:16416')),
                   dict(action_outcome=dict(execution_status='uncertain'))]:
        save(output/'adapter_result.json', dict(report, **change))
        assert not ctx.b.release_retryable_attempt(ctx.root, TCP)
    save(output/'adapter_result.json', report)
    assert ctx.b.release_retryable_attempt(ctx.root, TCP)
    assert (output/'completed-released.json').exists()


def test_stopped_on_races_menu_releases_only_proven_navigation(ctx):
    output = ctx.root/'1234567890/activities'
    marker = dict(ctx.marker, task='activities', output=str(output))
    save(ctx.active, marker)
    obs = dict(page='races', endpoint=TCP)
    report = dict(kind='daily_activities', ok=False, game_task_complete=False, reason='operator_stop',
                  device_actions=1, pending_race=False, pending_exchange=False, last_observation=obs)
    save(output/'adapter_result.json', report)
    assert not ctx.b.release_retryable_attempt(ctx.root, TCP)
    receipt = dict(action_id='open_races', performed=True, endpoint=TCP, source_page='home',
                   source_frame_sha256='old', observation=obs)
    journal = dict(action_id='open_races', source_frame_sha256='old', execution_status='executed',
                   decision='verify_postcondition', observed_page='races')
    save(output/'1-receipt.json', receipt)
    save(output/'recovery/last-action.json', dict(journal, execution_status='uncertain'))
    assert not ctx.b.release_retryable_attempt(ctx.root, TCP)
    save(output/'recovery/last-action.json', journal)
    for change in [dict(performed=False), dict(action_id='exchange'), dict(endpoint='127.0.0.1:16416')]:
        save(output/'1-receipt.json', dict(receipt, **change))
        assert not ctx.b.release_retryable_attempt(ctx.root, TCP)
    save(output/'1-receipt.json', receipt)
    for change in [dict(pending_race=True), dict(pending_exchange=None), dict(device_actions=2),
                   dict(action_outcome=dict(decision='pause_account')), dict(kind='daily_rewards')]:
        save(output/'adapter_result.json', dict(report, **change))
        assert not ctx.b.release_retryable_attempt(ctx.root, TCP)
    save(output/'adapter_result.json', report)
    assert ctx.b.release_retryable_attempt(ctx.root, TCP)
    assert json.loads((output/'retry-released.json').read_bytes()) == marker
    assert json.loads((output/'adapter_result.json').read_bytes()) == report
    assert not ctx.executor.called
