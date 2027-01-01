"""Synthetic terminal worker reports and game frames, with no game or network."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
DEVICE = '127.0.0.1:65535'
IDENTITY = dict(name='北部玄驹', run_styles=dict(领跑='A',跟前='B',居中='C',后追='G'))
NOW = 1798550000000
RUN = '65535-20261229-123456-123'


def write(path, value):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(value),encoding='utf8')


def scan(*words):
    return dict(tokens=[dict(text=v,confidence=.99,bbox=[x-10,y-8,x+10,y+8]) for v,x,y in words])


@pytest.fixture
def probe(tmp_path,monkeypatch):
    with backend_imports(ROOT/'pacer/backend'):
        from core.career_runtime import skills, screen
        from scripts import skill_learning_session as session
        from core.auto_trainer import larc_target_skills as policy
        root = tmp_path/'pacer/runs/uaf-cn'/RUN/'round-0002'
        learn = root/'learn'
        stage = learn/'s'
        batch = stage/'batch_002'
        bad = 'ValueError:fresh_terminal_not_verified'
        hud = scan(('养成结束确认',350,32),('技能',200,1060),('养成结束！',515,1060),('北部玄驹',160,781))
        frames = []
        for k in range(6):
            im = np.full((1280,720,3),100+k,np.uint8)
            raw = cv2.imencode('.png', im)[1].tobytes()
            path = batch/'capture'/f'{NOW*10**6+k:019d}.png'
            frames.append((path,raw,dict(page='finish_ready',endpoint=DEVICE,frame_sha256=sha256(raw).hexdigest(),
                current_skill_points=None,finish_summary=IDENTITY,actions=dict(open_skills={},finish_training={}),
                captured_at_unix_ms=NOW, screenshot_path=str(path))))
        worker = dict(schema_version='larc_d1_skill_batch.v1',ok=False,stage='loading',reason=bad,
                      run_session_id='learn',turn_index=77,turn_id='learn_turn77_terminal_batch_002',
                      run_root=str(learn),output_dir=str(batch),endpoint=DEVICE,input_may_have_occurred=False)
        write(learn/'progress.json', dict(run_session_id='learn',device=DEVICE,scenario_id='uaf',next_turn=77))
        for item in ('cn_skill_resolver_catalog','cn_skill_planner_catalog','skill_database'):
            write(tmp_path/(item+'.json'),{})
        monkeypatch.setattr(policy,'scenario_skill_catalog',lambda *_:tmp_path)
        monkeypatch.setattr(policy,'policy_from_run',lambda *_:{})
        monkeypatch.setattr(policy,'list_only_policy',lambda *a,**kw:dict(enabled=True))
        monkeypatch.setattr(skills,'terminal_identity',lambda *_:IDENTITY)
        monkeypatch.setattr(skills,'time',SimpleNamespace(time=lambda:NOW/1000))
        pending_order=[]
        def process(argv,**kwargs):
            output=Path(argv[argv.index('--output-dir')+1])
            if output.name=='batch_001':
                proof=output/'proof.json'
                write(proof,{})
                write(output/'worker_report.json',dict(worker, ok=True,stage='complete',
                    output_dir=str(output),turn_id='learn_turn77_terminal_batch_001',reason='race_skill_learning_verified',
                    before=dict(current_skill_points=3605),after=dict(current_skill_points=587),
                    finish_identity=IDENTITY,return_proof_path=str(proof)))
                return SimpleNamespace(returncode=0,stdout='',stderr='')
            assert output==batch
            if pending_order:
                (output/'transaction').mkdir(parents=True)
            for path,raw,obs in frames:
                write(path.with_suffix('.json'),obs)
                path.write_bytes(raw)
            write(batch/'worker_report.json',worker)
            return SimpleNamespace(returncode=2,stdout='',stderr='')
        child=Mock(side_effect=process)
        def run(path,**kwargs):
            assert path==learn
            return session.run_terminal_skills(run_root=learn,output_dir=stage,d1_root=tmp_path/'bridge',
                external_skill_db_path=tmp_path/'skill_database.json',adb_port=65535,scenario='uaf',
                process_runner=child,resolve_runtime=lambda:SimpleNamespace(executable='offline'),
                ocr_environment=lambda *a,**kw:{},on_batch=kwargs['on_batch'],on_retry=kwargs.get('on_retry'))
        monkeypatch.setattr(session,'run_listed_terminal',run)
        old = np.zeros((1280,720,3),np.uint8)
        host = SimpleNamespace(plan=dict(name=IDENTITY['name']),scenario='uaf',state=dict(turn=77),
            terminal_list=lambda:{},skill_rules=lambda:{},skill_target=lambda:{},eyes=Mock(),
            dev=SimpleNamespace(serial=DEVICE,adb=None,last_frame=old),log=Mock(root=root))
        host.eyes.scan.return_value=hud
        host.save=host.state.update
        def stop():
            with pytest.raises(screen.Hold) as exc:
                skills.TerminalSkills.run_terminal_session(host,None)
            return str(exc.value)
        yield SimpleNamespace(**locals())


def test_repeated_group_read_miss_shows_reset_and_unchanged_pt(probe,monkeypatch):
    monkeypatch.setattr(probe.policy,'summarize_run_skill_pt',lambda *args,**kw:{})
    def miss(argv,**kwargs):
        out=Path(argv[argv.index('--output-dir')+1])
        write(out/'worker_report.json',dict(probe.worker, stage='learning_pending',
            output_dir=str(out),turn_id=argv[argv.index('--turn-id')+1],finish_identity=IDENTITY,
            before=dict(current_skill_points=3491),after_return_points=3491,
            reason='ValueError:race_skill_confirmation_not_opened:fresh_page_capture_failed',
            selection_result=dict(stop_reason='fresh_page_capture_failed',
                failure_diagnostics=dict(stage='capture',error_detail='multi_review_target_missing')),
            returned_after_unconfirmed_selection=True,purchase_executed=False,confirmation_opened=False))
        return SimpleNamespace(returncode=2,stdout='',stderr='')
    probe.child.side_effect=miss
    probe.stop()
    notices=[c.kwargs for c in probe.host.log.event.call_args_list if c.args[0]=='skill-retry']
    assert len(notices)==2 and probe.child.call_count==3
    assert all(n['code']=='multi_review_target_missing' and '同页技能未全部核实' in n['message']
               and '未扣点' in n['message'] and '3491 Pt' in n['message'] for n in notices)
    assert not probe.host.state.get('skills_done')


def test_second_batch_last_frame_and_one_line_report(probe):
    p=probe
    message=p.stop()
    assert '第 2 批' in message and '未核实剩余技能点' in message
    assert '587' not in message and '3605' not in message and DEVICE not in message
    assert np.all(p.host.dev.last_frame==105)
    assert p.child.call_count==2 and not p.host.state.get('skills_done')
    assert p.host.eyes.scan.call_count==1
    original=(p.stage/'batch_001/worker_report.json').read_bytes()
    pending=(p.learn/'session/terminal_skills.json').read_bytes()
    assert json.loads(pending)['status']=='pending'
    # Re-entry must not replay the first purchase or resubmit the second batch.
    p.stop()
    assert p.child.call_count==2 and (p.stage/'batch_001/worker_report.json').read_bytes()==original
    assert (p.learn/'session/terminal_skills.json').read_bytes()==pending


def test_feedback_preview_uses_failed_batch_and_keeps_image_opt_in(probe,tmp_path,monkeypatch):
    p=probe
    message=p.stop()
    stamp='2026-12-29 12:34:00'
    trace=[dict(kind=call.args[0], **call.kwargs) for call in p.host.log.event.call_args_list]
    trace.append(dict(kind='pause',message=message,at=stamp,frame='000007-hold.jpg'))
    (p.root/'trace.jsonl').write_text(''.join(json.dumps(event)+'\n' for event in trace),encoding='utf8')
    (p.root/'frames').mkdir()
    frame=cv2.imencode('.jpg',p.host.dev.last_frame)[1].tobytes()
    (p.root/'frames/000007-hold.jpg').write_bytes(frame)
    write(p.root/'state.json',dict(scenario='uaf',turn=77,finishing=True))
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as feedback
        monkeypatch.setattr(feedback,'build_opener',Mock(side_effect=AssertionError('offline only')))
        draft=feedback.dispatch(tmp_path,dict(action='prepare_uaf_failure',run_id=RUN,
                                             round=2,paused_at=stamp,app_version='0.8.42'))
        assert not draft['include_screenshot_default'] and draft['network_requests']==0
        assert message in draft['preview_text'] and '失败阶段：终局学技' in draft['preview_text']
        assert all(s not in draft['preview_text'] for s in (DEVICE,RUN,'worker_report','fresh_terminal_not_verified'))
        saved=cv2.imdecode(np.frombuffer(b64decode(draft['image']['data_base64']),np.uint8),1)
        assert np.all(saved==105)
        feedback.build_opener.assert_not_called()


@pytest.mark.parametrize('case',['unknown','loading','other-page','missing-button','wrong-name','old-frame',
    'other-endpoint','other-batch','other-turn','sent','pending-order','invalid-hash','other-file','wrong-size',
    'unknown-ocr','login','invalid-reason','fewer-frames','ocr-error','inconsistent-worker'])
def test_never_attach_previous_or_untrusted_image(probe,case):
    p=probe
    path,raw,obs=p.frames[-1]
    if case in ('unknown','loading','other-page'):obs['page']=case
    elif case=='missing-button':obs['actions'].pop('open_skills')
    elif case=='wrong-name':obs['finish_summary']=dict(IDENTITY,name='私有名字')
    elif case=='old-frame':obs['captured_at_unix_ms']-=1
    elif case=='other-endpoint':obs['endpoint']='127.0.0.1:4000'
    elif case=='other-batch':p.worker['turn_id']='learn_turn77_terminal_batch_001'
    elif case=='other-turn':p.worker['turn_index']=76
    elif case=='sent':p.worker['input_may_have_occurred']=True
    elif case=='inconsistent-worker':p.worker['purchase_executed']=True
    elif case=='pending-order':p.pending_order.append(True)
    elif case=='invalid-hash':obs['frame_sha256']='e'*64
    elif case=='other-file':obs['screenshot_path']=str(p.frames[0][0])
    elif case=='wrong-size':
        raw=cv2.imencode('.png',np.zeros((10,10,3),np.uint8))[1].tobytes()
        obs['frame_sha256']=sha256(raw).hexdigest()
        p.frames[-1]=(path,raw,obs)
    elif case=='unknown-ocr':p.host.eyes.scan.return_value=scan(('技能',200,1060))
    elif case=='login':p.hud['tokens'].extend(scan(('账号登录',300,550))['tokens'])
    elif case=='invalid-reason':p.worker['reason']+=':SECRET'
    elif case=='fewer-frames':p.frames.pop()
    elif case=='ocr-error':p.host.eyes.scan.side_effect=RuntimeError('SECRET')
    message=p.stop()
    assert 'SECRET' not in message and DEVICE not in message and '私有名字' not in message
    assert ('第 2 批' in message) == (case != 'invalid-reason')
    assert p.host.dev.last_frame is None and p.child.call_count==2
    assert not p.host.state.get('skills_done')


@pytest.fixture
def recovery(tmp_path):
    """A scroll interrupted before selection, then the first real purchase."""
    with backend_imports(ROOT/'pacer/backend'):
        from core.uaf_cn import parent_ue, ue_panel
        root=tmp_path.resolve()/'learn'
        progress=dict(run_session_id='learn',device=DEVICE,scenario_id='uaf',next_turn=77)
        write(root/'progress.json',progress)
        def worker(folder):
            return dict(run_session_id='learn',run_root=str(root),output_dir=str(folder),
                        turn_index=77,turn_id='learn_turn77_terminal_'+folder.name,
                        endpoint=DEVICE,finish_identity=IDENTITY)
        original=root/'skills/batch_001'
        first=root/'s2/batch_002'
        second=root/'s2/batch_003'
        failed=original/'worker_report.json'
        earlier=first/'worker_report.json'
        last=second/'worker_report.json'
        (original/'transaction/prepare').mkdir(parents=True)
        write(failed,dict(worker(original),ok=False,stage='learning_pending',
                          before=dict(current_skill_points=3945)))
        write(original/'capture/1-receipt.json',dict(endpoint=DEVICE,action_id='open_skills',performed=True))
        write(original/'capture/2-receipt.json',dict(endpoint=DEVICE,action_id='scroll_skill_overlap'))
        prior=original.parent/'report.json'
        report=first.parent/'report.json'
        state=root/'session/terminal_skills.json'
        journal=dict(schema_version='maauma.terminal-skills.v1',run_session_id='learn',scenario='uaf',
                     turn_index=77,device=DEVICE,ready_to_finish=False,report_path=str(prior),batches=[str(failed)])
        write(prior,journal)
        def debit(folder,key,points,cost):
            proof=folder/'transaction/return/proof.json'
            write(proof,dict(ok=True))
            write(folder/'worker_report.json',dict(worker(folder),ok=True,stage='complete',
                reason='race_skill_learning_verified',return_proof_path=str(proof),
                return_proof_sha256=sha256(proof.read_bytes()).hexdigest(),
                before=dict(current_skill_points=points),remaining_skill_points=points-cost,
                after=dict(current_skill_points=points-cost),selected_skills=[dict(skill_id=key,display_cost=cost)]))
        def publish(number=3,ready=False):
            active=first if number==2 else second
            (active/'transaction/race_preference').mkdir(parents=True,exist_ok=True)
            paths=[str(failed)]
            if number==3 or ready:
                debit(first,'a',3945,3000)
                paths.append(str(earlier))
                write(first/'transaction/race_preference/skill_inventory.packet.json',dict(
                    current_skill_points=3945,owned_skill_ids=['mid'],capture_binding=dict(turn_id=worker(first)['turn_id'])))
            data=dict(journal,report_path=str(report),batches=paths,readonly_prepare_recoveries=[
                dict(prior_worker=str(failed),prior_report=str(prior),purchase_replayed=False)])
            if ready:
                debit(second,'b',945,900)
                paths.append(str(last))
                data.update(ready_to_finish=True,remaining_skill_points=45,final_worker_report_path=str(last))
                write(second/'transaction/race_preference/parent_ue.json',dict(applied=True,after=['b'],estimate=28750,
                    projected=28850,remove=['c'],add=['b'],remaining=45,stats_source='terminal_numeric'))
            write(report,data)
            write(state,dict(run_session_id='learn',device=DEVICE,turn_index=77,status='ready' if ready else 'pending',
                             worker_report_path=str(active/'worker_report.json'),report_path=str(report)))
        def history(folder=second,points=945):
            return parent_ue._history(root,folder/'transaction/race_preference',progress,worker(folder),points)
        publish()
        yield SimpleNamespace(**locals())


def test_readonly_rescan_requires_first_real_purchase(recovery):
    r=recovery
    r.publish(2)
    with pytest.raises(ValueError,match='first_purchase'):
        r.history(r.first,3945)
    with pytest.raises(ValueError,match='wallet_changed'):
        r.history(r.first,3944)
    r.publish()
    assert r.history()==(['a'],['mid'])
    with pytest.raises(ValueError,match='wallet_changed'):
        r.history(points=944)
    assert r.ue_panel.receipt(r.root) is None
    r.publish(ready=True)
    assert r.ue_panel.receipt(r.root)['applied']
    write(r.failed,dict(r.parent_ue._read(r.failed),confirmation_opened=True))
    assert r.ue_panel.receipt(r.root) is None


def test_recovered_first_purchase_never_claims_ue_replacement(recovery):
    r=recovery
    report=r.parent_ue._read(r.report)
    write(r.report,dict(report,ready_to_finish=True,remaining_skill_points=945,final_worker_report_path=str(r.earlier)))
    write(r.state,dict(r.parent_ue._read(r.state),status='ready',worker_report_path=str(r.earlier)))
    info=r.first/'transaction/race_preference/parent_ue.json'
    write(info,dict(applied=False,reason='first_purchase'))
    assert r.ue_panel.receipt(r.root)['reason']=='first_purchase'
    write(info,dict(applied=True,after=['a'],estimate=28750,projected=28850,
                    remove=['c'],add=['a'],remaining=945,stats_source='terminal_numeric'))
    assert r.ue_panel.receipt(r.root) is None


def test_existing_skill_directory_keeps_its_receipt_contract(recovery):
    r=recovery
    r.debit(r.original,'first',3945,3000)
    assert r.history(r.original.parent/'batch_002',945)==(['first'],[])
    write(r.state,dict(report_path=str(r.prior)))
    write(r.prior,dict(ready_to_finish=True,final_worker_report_path=str(r.failed),remaining_skill_points=945))
    write(r.original/'transaction/race_preference/parent_ue.json',dict(applied=False,reason='first_batch'))
    assert r.ue_panel.receipt(r.root)['reason']=='first_batch'


@pytest.mark.parametrize('case',['selection','confirmation','return','purchase','receipt','identity','wallet',
                                 'other-run','other-device','previous-path','sequence','retry-flag','missing-proof',
                                 'invalid-proof','invalid-stage','false-success','other-turn','state','prior-report'])
def test_ambiguous_history_never_unlocks_ue(recovery,case):
    r=recovery
    def update(path,**fields):
        write(path,dict(r.parent_ue._read(path),**fields))
    if case in ('selection','confirmation','return'):(r.original/'transaction'/case).mkdir()
    if case=='purchase':update(r.failed,purchase_executed=True)
    if case=='receipt':update(r.original/'capture/2-receipt.json',action_id='skill_purchase.final_confirm')
    if case=='identity':update(r.failed,finish_identity=dict(name='other'))
    if case=='wallet':update(r.failed,before=dict(current_skill_points=3944))
    if case=='other-run':update(r.failed,run_root=str(r.root.parent/'round-0003/learn'))
    if case=='other-device':update(r.earlier,endpoint='other')
    if case=='previous-path':update(r.report,batches=[str(r.root.parent/'learn2/skills/batch_001/worker_report.json'),str(r.earlier)])
    if case=='sequence':update(r.report,batches=[str(r.earlier),str(r.failed)])
    if case=='retry-flag':update(r.report,readonly_prepare_recoveries=[dict(
        prior_worker=str(r.failed),prior_report=str(r.prior),purchase_replayed=True)])
    if case=='missing-proof':update(r.earlier,return_proof_path=str(r.root/'absent.json'))
    if case=='invalid-proof':update(r.earlier,return_proof_sha256='0'*64)
    if case=='invalid-stage':update(r.earlier,stage='loading')
    if case=='false-success':update(r.earlier,ok=False)
    if case=='other-turn':update(r.state,turn_index=76)
    if case=='state':update(r.state,status='ready')
    if case=='prior-report':update(r.prior,ready_to_finish=True)
    with pytest.raises(ValueError):r.history()
