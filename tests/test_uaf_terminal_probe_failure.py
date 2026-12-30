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
                ocr_environment=lambda *a,**kw:{},on_batch=kwargs['on_batch'])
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
