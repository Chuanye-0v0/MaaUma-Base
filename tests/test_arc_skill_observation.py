"""Offline Arc entry and stale frame protection across a pause/resume."""
import json, hashlib
from types import SimpleNamespace as NS
from pathlib import Path
import pytest
import cv2, numpy as np
from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True)
def _backend():
    global arc, RunControl, bind, guarded_input, Reobserve, ResumeFromCurrentPage, current_page_resume
    global RouteTransitionSession, larc_target_skills
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from scripts import larc_autonomy_arc_skills as arc
        from core.auto_trainer.runtime_control import RunControl, bind, guarded_input, Reobserve, ResumeFromCurrentPage, current_page_resume
        from core.auto_trainer.route_transition_session import RouteTransitionSession
        from core.auto_trainer import larc_target_skills
        yield


ENDPOINT='127.0.0.1:16416'
def race(year=2):
    return dict(status='verified',target_id={2:'larc_arc_participation',3:'larc_final_arc_top5'}[year],period={'value':{'year_index':year,'month':10,'half':'first'}})
def save(p,data):
    p.parent.mkdir(exist_ok=True,parents=True)
    p.write_text(json.dumps(data),encoding='utf8')
@pytest.fixture
def harness(monkeypatch,tmp_path):
    root=tmp_path/'fake-run';(root/'session').mkdir(parents=True)
    route=root/'session'/'transition.json'
    RouteTransitionSession.new(root.name).save(route)
    ctx=NS(root=root,run_id=root.name,port=16416,progress={'next_turn':40,'device':ENDPOINT},route=route,d1_skill_root=root,external_skill_db_path=root/'fake.json')
    ctl=RunControl(changed=lambda state: ctl.request('resume') if state=='paused' else None)
    h=NS(ctl=ctl,ctx=ctx,frames=[2,4],clicks=[],reads=[],calls=[],pauses=0,allow=True,unknown=False,interrupt_worker=False,interrupt_return=False,wrong=False)
    class Device:
        address=ENDPOINT
        def connect(self):return True
        def screenshot(self,path):
            code=h.frames.pop(0)
            image=np.full((1280,720,3),code,dtype=np.uint8)
            Path(path).write_bytes(cv2.imencode('.png',image)[1].tobytes())
            h.reads.append((code,self._control_epoch))
            return image
        @guarded_input
        def tap(self,x,y,scaled=False):
            h.clicks.append((x,y,self._control_epoch));return True
    def analyze(path):
        return NS(source_image_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),visible_text='比赛日')
    def verdict(packet,decision):
        if h.pauses:
            h.pauses-=1
            ctl.request('pause')
        return NS(allowed=h.allow)
    def factory(ctx):
        dev=Device()
        if h.wrong:dev.address='127.0.0.1:16384'
        nav=arc.ArcSkillNavigation(ctx,adb=dev,safety=NS(analyze=analyze),gate=NS(evaluate=verdict),sleep=lambda _:None)
        def return_day(*a,**kw):
            if h.interrupt_return:raise Reobserve()
            return 'safe_return'
        nav.return_race_day=return_day
        return nav
    monkeypatch.setattr(arc,'load_goal_config',lambda _:NS(skill_timing=NS(
        arc_policy={'enabled':True, 'classic_allowlist':['直线巧者']})))
    monkeypatch.setattr(arc,'resolve_configured_running_style',lambda *a,**kw:('front',None))
    monkeypatch.setattr(arc,'is_larc_race_day',lambda *a:True)
    monkeypatch.setattr(arc,'_CALENDAR_REGION_READER',NS(read_line=lambda _:('技能',.99)))
    def fresh(path,source_sha256,visible_text):
        assert source_sha256==hashlib.sha256(Path(path).read_bytes()).hexdigest()
        code=h.reads[-1][0];return race(code) if code in (2,3) else {'status':'unverified'}
    monkeypatch.setattr(arc,'read_larc_race_day_context',fresh,raising=False)
    monkeypatch.setattr(arc,'inspect_skill_acquisition_page',lambda img:{'accepted':img[0,0,0]==4})
    monkeypatch.setattr(larc_target_skills,'summarize_run_skill_pt',lambda *a,**k:{})
    source=root/'old.png'
    source.write_bytes(cv2.imencode('.png',np.ones((1280,720,3),dtype=np.uint8))[1].tobytes())
    def worker(ctx,batch,request):
        h.calls.append(dict(request))
        if h.interrupt_worker:raise Reobserve()
        result=dict(ok=not h.unknown,stage='confirmation_pending' if h.unknown else 'complete',returned=not h.unknown,year=2,turn_index=40,purpose='prerace',run_session_id=root.name,endpoint=ENDPOINT,remaining_skill_points=865,before={'current_skill_points':1000},selected_action_ids=['fake'],purchase_may_have_occurred=True)
        save(batch/'worker_report.json',result);return result
    h.run=lambda:arc.prepare_arc_skills(ctx,race(),source,root/'arc',navigation_factory=factory,worker=worker)
    h.stage=lambda:json.loads((root/'session'/'larc_arc_skills.json').read_text())['stages']['2']
    with bind(ctl,ENDPOINT):
        ctl.request('pause');ctl.checkpoint('home')
        assert ctl.epoch==1
        yield h

def test_resumed_arc(harness):
    h=harness
    result=h.run()
    assert result['ok'] and result['status']=='complete'
    assert h.clicks==[(108,1095,1)] and len(h.calls)==1 and h.reads==[(2,1),(4,1)]
    assert h.run()['status']=='already_complete' and len(h.calls)==1
    assert h.ctx.progress['next_turn']==40

def test_second_pause_rechecks_before_click(harness):
    h=harness;h.frames=[2,2,4];h.pauses=1
    assert h.run()['ok']
    assert h.clicks==[(108,1095,2)] and h.reads==[(2,1),(2,2),(4,2)] and len(h.calls)==1

def test_changed_page_after_pause(harness):
    h=harness;h.frames=[2,3];h.pauses=1
    with pytest.raises(ValueError,match='arc_skill_not_race_day'):h.run()
    assert not h.clicks and not h.calls

def test_reread_once_then_stop(harness):
    h=harness;h.frames=[2,2];h.pauses=2
    assert h.run()['reason']=='arc_skill_reobserve_required'
    assert not h.clicks and not h.calls and h.stage()['status']=='ready'

def test_career_resume_boundary_is_preserved(harness):
    h=harness;h.pauses=1
    with current_page_resume(h.ctl),pytest.raises(ResumeFromCurrentPage):h.run()
    assert not h.clicks and not h.calls and h.stage()['status']=='ready'
    h.frames=[2,4]
    assert h.run()['ok'] and h.clicks==[(108,1095,2)] and len(h.calls)==1

def test_modal_guard_does_not_allow_tap(harness):
    h=harness;h.allow=False
    with pytest.raises(ValueError,match='startup_input_frame_unverified'):h.run()
    assert not h.clicks and not h.calls

def test_wrong_endpoint(harness):
    h=harness;h.wrong=True
    with pytest.raises(ValueError,match='arc_skill_session_mismatch'):h.run()
    assert not h.clicks and not h.calls and not h.reads

def test_unreadable_fade_then_valid(harness):
    h=harness;h.frames=[0,2,4]
    assert h.run()['ok'] and len(h.clicks)==1 and len(h.calls)==1

def test_no_repeat_on_unknown_payment(harness):
    h=harness;h.unknown=True
    assert not h.run()['ok'] and not h.run()['ok']
    assert len(h.calls)==1 and len(h.clicks)==1 and h.stage()['status']=='pending'

def test_no_repeat_if_worker_interrupted(harness):
    h=harness;h.interrupt_worker=True
    assert h.run()['reason']=='arc_skill_reobserve_required'
    assert h.stage()['status']=='pending'
    with pytest.raises(ValueError,match='worker_context_mismatch'):h.run()
    assert len(h.calls)==1 and len(h.clicks)==1

def test_no_repeat_when_only_close_remains(harness):
    h=harness;h.interrupt_return=True
    assert h.run()['reason']=='arc_skill_reobserve_required'
    h.interrupt_return=False
    assert h.run()['ok'] and h.stage()['status']=='complete'
    assert len(h.calls)==1 and len(h.clicks)==1

def test_real_header_binds_observed_sha_and_race(harness,monkeypatch):
    from core.auto_trainer import larc_race_day_context as day
    h=harness
    monkeypatch.setattr(arc,'read_larc_race_day_context',day.read_larc_race_day_context)
    monkeypatch.setattr(day,'is_larc_race_day',lambda image,*a: image[0,0,0]==2)
    def roi(region):
        return ('经典级10月上半月' if region.shape[0]==36 else '参加凯旋门奖',.999)
    monkeypatch.setattr(day,'_CALENDAR_REGION_READER',NS(read_line=roi))
    assert h.run()['ok'] and h.clicks==[(108,1095,1)] and len(h.calls)==1

def test_no_epoch_is_copied_when_capture_fails(harness):
    h=harness;h.frames=[0,0]
    with pytest.raises(ValueError,match='arc_skill_not_race_day'):h.run()
    assert not h.clicks and not h.calls and h.stage()['status']=='ready'
