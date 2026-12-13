"""Offline controller simulations. No game, process or real lease."""
from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module', autouse=True)
def isolated():
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend'):
        yield


def write(file, value):
    file.parent.mkdir(exist_ok=True, parents=True)
    file.write_text(json.dumps(value), encoding='utf8')


def action(reason):
    tap = dict(coordinate_name='race_confirm.primary', x=300, y=900, scaled=False)
    receipt = dict(tap, source_sha256='a'*64, source_path='example.png', outcome='confirmed')
    return dict(result=dict(performed=True, tap_performed=True, input_may_have_occurred=True,
        decision=dict(reason=reason, action='tap', tap=tap, evidence=dict(image='example.png')),
        frame_safety=dict(source_image_sha256='a'*64), input_receipts=[receipt]))


@pytest.fixture(params=('ss_sieve_cycle','ace_career_cycle'))
def case(request, tmp_path, monkeypatch):
    from scripts import career_sieve_cycle as sieve, cut_farming as cut, larc_autonomous_run as career
    from scripts import larc_umaa_cut, larc_live_takeover
    from core.auto_trainer import cut_race_freeze_recovery as freeze
    root=tmp_path/'attempts/larc_panel_fixture'
    endpoint='127.0.0.1:16448'
    timeout='race_transition_no_progress_timeout'
    attempt=dict(run_root=str(root), run_id=root.name, status='running')
    write(root/'progress.json',dict(run_session_id=root.name,device=endpoint,next_turn=41))
    data=dict(ss_sieve_cycle=dict(phase='growing', mode=request.param), attempts=[attempt],
              status='running', pending_action=None)
    def stop(status,**kwargs):
        data.update(status=status, stop=kwargs)
    def resume():
        data['status']='running'
        return root
    config=NS(strategy='baseline', device_port=16448, validation_mode=True)
    session=NS(data=data, root=tmp_path, config=config, resume_attempt=resume,
               save=Mock(), stop=stop, finish_attempt=Mock())
    store=object.__new__(sieve.WorkflowState)
    store.data={'segments':[], 'actions_consumed':0}
    store.save=Mock()
    monkeypatch.setattr(sieve,'load_for_run',lambda _:store)
    monkeypatch.setattr(sieve,'bind',lambda *a:nullcontext())
    monkeypatch.setattr(sieve,'current_page_resume',lambda *a:nullcontext())
    monkeypatch.setattr(sieve.SieveCycle,'_publish_state',lambda *a:{})
    monkeypatch.setattr(sieve.SieveCycle,'_args',lambda self,root:NS(
        execute=True, max_actions=11, confirm_token=career.CONFIRM_TOKEN))
    monkeypatch.setattr(freeze,'portable_root',lambda:tmp_path)
    monkeypatch.setattr(freeze,'device_ports',lambda:{16448})
    monkeypatch.setattr(freeze,'screenshot_output_allowed',lambda path:path==root)
    stop_event=dict(turn_index=41,run_session_id=root.name,owner='race',reason=timeout,
                    wait={'expired_by':['idle']})
    wait=dict(result=dict(decision=dict(action='wait'), performed=True))
    check=dict(run_session_id=root.name,device=endpoint,turn_index=41,steps=[
        action('confirm_race_entry'),action('race_result_continue'),wait],
        current_input_receipts=[],status='stopped',stop_reason=timeout,
        technical_wait_stops=[stop_event])
    checkpoint=root/'session/larc_race_checkpoint.json'
    write(checkpoint,check)
    source=dict(status='stopped',run_session_id=root.name,device=endpoint,stop_reason=timeout,
                output=str(root/'segment'),consumed_turns_this_run=3)
    end=dict(source,stop_reason='batch_limit_reached',status='batch_limit_reached',
             consumed_turns_this_run=1,output=str(root/'next'))
    runner=Mock(side_effect=[(source,2),(end,0)])
    fake=Mock()
    fake.connect.return_value=True
    fake.screenshot.return_value=np.full((1280,720,3),255,np.uint8)
    fake._run.return_value=(NS(returncode=0),True)
    def restored(ctx,folder,**kw):
        assert ctx.root==root and kw['require_existing_career'] is True
        assert kw['allow_bilibili_sdk_terms'] is False
        file=folder/'view.png'
        file.parent.mkdir(parents=True)
        file.write_bytes(b'fixture')
        return dict(ok=True,current_source=str(file))
    reconnect=Mock(side_effect=restored)
    recovery=freeze.CutRaceFreezeRecovery(session,adb_factory=lambda:fake,resume=reconnect,sleep=lambda _:None)
    hook=Mock(side_effect=recovery)
    engine=cut.CutFarmingController(session,control=NS(stopping=False,finish=Mock()),
        career_runner=runner,probe=Mock(),restart=Mock(),race_recovery=hook)
    return NS(**locals())


def test_race_confirmed_white_screen_reuses_owner_once(case):
    c=case
    before=c.checkpoint.read_bytes()
    result=c.engine.run(execute=True,resume=True)
    assert result['reason']=='batch_limit_reached',result
    assert c.runner.call_count==2 and c.hook.call_count==1 and c.reconnect.call_count==1
    assert c.fake.screenshot.call_count==3 and c.fake._run.call_count==2
    assert [call.args[2] for call in c.fake._run.call_args_list]==['force-stop','start']
    next_args=c.runner.call_args_list[-1].args[0]
    assert not c.larc_live_takeover.enabled(next_args) and not next_args._continuation_user_continue
    assert next_args.max_actions==8
    assert c.checkpoint.read_bytes()==before and not c.engine.restart.called
    assert len(c.data['attempts'])==1
    c.data['status']='running'
    assert c.recovery(c.root,c.source,career_run_index=0)['reason']=='race_turn_recovery_already_attempted'
    assert c.fake._run.call_count==2


@pytest.mark.parametrize('problem',['missing_entry','no_result','empty_receipts','uncertain','pending',
                                    'no_idle','clock','skill','changed_turn','busy','tp','not_white','exception',
                                    'wrong_receipt','resource','input_unknown','connecting','restart_failure'])
def test_no_restart_when_not_verified(case,problem):
    c=case
    if problem=='missing_entry':c.check['steps'].pop(0)
    if problem=='no_result':c.check['steps'].pop(1)
    if problem=='empty_receipts':c.check['steps'][1]['result']['input_receipts']=[]
    if problem=='uncertain':c.check['steps'].insert(2,dict(result=dict(input_may_have_occurred=True)))
    if problem=='pending':c.check['current_input_receipts']=[{'outcome':'pending'}]
    if problem=='no_idle':c.stop_event['wait']['expired_by']=['total']
    if problem=='clock':c.check['career_clock_budget']={'input_outcome_pending':True}
    if problem=='skill':write(c.root/'session/larc_arc_skills.json',dict(stages={'senior':{'pending_worker':'unresolved'}}))
    if problem=='changed_turn':c.check['turn_index']=42
    if problem=='busy':write(c.root/'session/larc_autonomous_pending.json',dict(kind='training'))
    if problem=='tp':c.data['tp_refill_pending']=True
    if problem=='not_white':c.fake.screenshot.return_value.fill(0)
    if problem=='exception':c.hook.side_effect=OSError('unavailable')
    if problem=='wrong_receipt':c.check['steps'][1]['result']['input_receipts'][0]['source_sha256']='b'*64
    if problem=='resource':write(c.root/'session/larc_adaptation_first.json',dict(stage='submission_pending'))
    if problem=='input_unknown':c.check['steps'][1]['result']['input_receipts'][0]['outcome']='unknown'
    if problem=='connecting':
        white=c.fake.screenshot.return_value
        c.fake.screenshot.side_effect=[white,white,np.zeros_like(white)]
    if problem=='restart_failure':c.fake._run.return_value=(NS(returncode=1),False)
    write(c.checkpoint,c.check)
    c.engine.run(execute=True,resume=True)
    assert c.runner.call_count<=1 and c.hook.call_count<=1
    assert c.fake._run.call_count == int(problem=='restart_failure')
    assert not c.reconnect.called and not c.engine.restart.called
    ok,msg=c.larc_umaa_cut.resume_status(c.session.root,c.data,c.config)
    assert not ok and '弃养' not in msg


@pytest.mark.parametrize('persistent',[False,True])
def test_storage_failure_no_replay_or_double_count(case,persistent):
    c=case
    c.runner.side_effect=[(c.end,0)]
    write(Path(c.end['output'])/'summary.json',c.end)
    c.store.save.side_effect=[PermissionError(),PermissionError() if persistent else None]
    result=c.engine.run(execute=True,resume=True)
    if persistent:
        assert result['reason']=='workflow_segment_save_failed' and c.sieve.sieve_resumable(c.data)
        assert 'ss_sieve_outcome' not in c.attempt and 'pending_segment_save' in c.attempt
        c.store.data={'segments':[], 'actions_consumed':0}
        c.store.save.side_effect=None
        result=c.engine.run(execute=True,resume=True)
    assert result['reason']=='batch_limit_reached'
    assert c.runner.call_count==1 and c.store.data['actions_consumed']==1
    assert len(c.store.data['segments'])==1 and 'pending_segment_save' not in c.attempt
    assert not c.hook.called and not c.fake._run.called


def test_damaged_pending_summary_never_replays_runner(case):
    c=case
    c.attempt['pending_segment_save']=dict(output=c.end['output'],stop_reason=c.end['stop_reason'],code=0)
    write(Path(c.end['output'])/'summary.json',dict(c.end,run_session_id='other'))
    result=c.engine.run(execute=True,resume=True)
    assert result['reason']=='workflow_segment_source_unverified'
    assert not c.runner.called and not c.store.save.called


def test_recovery_wait_reason_is_not_a_new_entry(case):
    c=case
    c.check['steps'][-1]['result'].update(input_may_have_occurred=True)
    write(c.checkpoint,c.check)
    c.engine.run(execute=True,resume=True)
    assert not c.fake.connect.called and c.runner.call_count==1 and c.hook.call_count==1


@pytest.mark.parametrize('tail', ['clean','tap_performed','input_may_have_occurred','tap_outcome',
                                  'input_receipts','other_reason','no_wait'])
def test_inner_read_only_timeout_may_follow_wait_but_never_hide_an_input(case,tail):
    c=case
    c.check['steps'][1]=action('view_race_result')
    marker=dict(performed=False,reason='no_progress_timeout',
                decision=dict(action='stop',reason='no_progress_timeout'))
    if tail=='other_reason':
        marker['decision']['reason']='resource_prompt'
    elif tail=='no_wait':
        c.check['steps'].pop()
    elif tail!='clean':
        marker[tail]=[{'outcome':'pending'}] if tail=='input_receipts' else True
    c.check['steps'].append(dict(result=marker))
    write(c.checkpoint,c.check)
    c.engine.run(execute=True,resume=True)
    assert c.fake._run.call_count==(2 if tail=='clean' else 0)
    assert c.runner.call_count==(2 if tail=='clean' else 1)
