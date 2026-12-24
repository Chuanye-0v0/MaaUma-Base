"""Shared career contracts. No device, account, or real skill action."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.career_runtime import flow, support, choices, screen
        from core.career_runtime.portrait import PortraitCareer
        from scripts import larc_autonomy_skills, skill_learning_session
        from scripts.larc_run_route_parts import state
        yield SimpleNamespace(flow=flow, support=support, choices=choices, screen=screen,
                              portrait=PortraitCareer, legacy=larc_autonomy_skills,
                              skills=skill_learning_session, state=state)


def test_never_reuse_frame(api):
    f=api.flow
    assert api.state.NEXT_HANDLER is f.NEXT_HANDLER and api.state.REOBSERVE is f.REOBSERVE
    assert api.state.PageRoute is f.PageRoute
    history=[]
    def first(ctx,i):
        history.append(('a',i))
        return f.REOBSERVE if i==0 else f.NEXT_HANDLER
    def second(ctx,i):
        history.append(('b',i))
        return False
    route=f.PageRoute(lambda ctx,i:i,(first,second),3,lambda ctx:'limit')
    assert route.run(None) is False
    assert history==[('a',0),('a',1),('b',1)]


def test_empty_result_stop_and_limit(api):
    f=api.flow
    no=Mock(side_effect=AssertionError('unexpected action'))
    assert f.PageRoute(lambda ctx,i:i,(lambda *_:None,no),1,no).run(None) is None
    with pytest.raises(api.screen.Halt):
        f.PageRoute(no,(no,),1,no,checkpoint=Mock(side_effect=api.screen.Halt())).run(None)
    assert not no.called
    assert f.PageRoute(lambda ctx,i:i,(lambda *_:f.NEXT_HANDLER,),2,lambda ctx:2).run(None)==2
    with pytest.raises(ValueError):
        f.PageRoute(no,(no,),0,no)


def test_turn_commit_after_confirmation(api,tmp_path):
    s=dict(next_turn=9,actions_completed=4)
    calls=[]
    def write(file,data):
        calls.append(file.name)
        if len(calls)==2:
            raise OSError('interrupted checkpoint')
    args=dict(turn=9,receipt={'kind':'race'},receipt_path=tmp_path/'race.json',
              progress=s, progress_path=tmp_path/'progress.json')
    with pytest.raises(OSError):
        api.flow.save_consumption(**args,write=write)
    assert calls==['race.json','progress.json'] and s['next_turn']==9
    out=api.flow.save_consumption(**args,write=Mock())
    assert out==dict(next_turn=10,actions_completed=5)
    with pytest.raises(ValueError):
        api.flow.save_consumption(**{**args,'progress':out},write=Mock())


def test_no_guess_on_missing_event_buttons(api):
    empty=lambda *a,**kw:dict(points={},option_count=1)
    assert api.choices.option_layout(None,detector=empty,single=lambda _:None)['option_count']==0
    assert api.choices.option_layout(None,detector=empty,single=lambda _:(4,5))['ordered_points']==[(4,5)]


def test_support_is_an_intent_only(api):
    assert api.support.prepare_support(api.support.SupportRequest(),{}) is None
    prep=Mock()
    prep.analyze.return_value={'state':'support_select_friend','support_action':'support_select_friend','center':[55,88]}
    assert api.support.advance_support(prep,None,[])['center']==[55,88]
    assert not prep.submitted.called
    prep.analyze.return_value={'state':'submit-start','support_action':'submit-start','center':[55,88]}
    with pytest.raises(ValueError):
        api.support.advance_support(prep,None,[])


def binding(root):
    return dict(root=root,scenario='uaf',endpoint='127.0.0.1:17491',turn=77,
        skill_list={'id':'race','name':'选中清单','through':1,'avoid':['cn:弧线大师'],
                    'tiers':[{'id':'T0','skills':['cn:放松','cn:弧线大师']},
                             {'id':'T1','skills':['cn:千里之行']}]},
        target={'style':'betweener','distance_type':'long','surface':'turf'})


def test_skill_snapshot_is_frozen(api,tmp_path):
    b=binding(tmp_path/'stage')
    result=api.skills.freeze_terminal_stage(**b)
    assert result['enabled'] and result['list_only'] and result['ladder']['unlisted_policy']=='skip'
    assert [r['skills'] for r in result['ladder']['tiers']]==[['cn:放松']]
    assert result['ladder']['avoid']==['cn:弧线大师']
    assert api.skills.freeze_terminal_stage(**b)==result
    for override in ({'scenario':'larc'},{'endpoint':'127.0.0.1:17492'},{'turn':76},{'skill_list':None}):
        with pytest.raises(ValueError):
            api.skills.freeze_terminal_stage(**{**b,**override})


@pytest.mark.parametrize('scenario',['larc','uaf','next_scenario'])
def test_skip_and_reuse_before_worker(api,tmp_path,scenario,monkeypatch):
    b={**binding(tmp_path/scenario),'scenario':scenario,'skill_list':None,'adb_path':'never'}
    proc=Mock(side_effect=AssertionError('empty list launched a worker'))
    monkeypatch.setattr(api.skills,'run_controlled_process',proc)
    result,code=api.skills.run_listed_terminal(**b)
    assert code==0 and result['status']=='skipped' and result['batches']==[]
    assert api.skills.run_listed_terminal(**b)==(result,0)
    assert proc.call_count==0


def test_no_cross_scenario_resume(api,tmp_path):
    root=tmp_path/'career'
    api.skills.freeze_terminal_stage(**binding(root))
    proc=Mock()
    result,code=api.skills.run_terminal_skills(
        scenario='larc',run_root=root,output_dir=root/'batch',d1_root=None,
        external_skill_db_path=None,adb_port=17491,process_runner=proc)
    assert code==2 and 'scenario_mismatch' in result['stop_reason']
    proc.assert_not_called()


def test_larc_invokes_same_skill_worker(api,tmp_path,monkeypatch):
    assert api.legacy.run_terminal_skills is api.skills.run_terminal_skills
    call=Mock(return_value=('unchanged',2))
    monkeypatch.setattr(api.legacy,'run_terminal_skills',call)
    args=dict(run_root=tmp_path,output_dir=tmp_path/'batch',d1_root=None,
              external_skill_db_path=None,adb_port=17491)
    assert api.legacy.run_larc_terminal_skills(**args)==('unchanged',2)
    assert call.call_args.kwargs['scenario']=='larc'
    assert all(call.call_args.kwargs[k]==v for k,v in args.items())


def test_new_scenario_can_run_and_resume_through_the_portrait_loop(api,tmp_path):
    from core.career_runtime.device import Log
    from core.career_runtime.screen import Page
    from types import SimpleNamespace
    import numpy as np

    history=[]
    def observe(label):
        payload={'tokens':[{'text':label,'confidence':1.,'bbox':[1,1,20,21]}]}
        return Page(np.zeros((1280,720,3),np.uint8),payload)

    class Sample(api.portrait):
        scenario='offline_sample'
        def __init__(self, fresh, serial='127.0.0.1:17491'):
            self.bind({},tmp_path,Log(tmp_path/'run'),SimpleNamespace(serial=serial),
                      SimpleNamespace(snapshot=lambda:{'policy':'mock'}),None,fresh=fresh,initial={})
        def run_label(self):
            return self.scenario
        def page(self):
            return observe(next(self.pages))
        def entry(self,p,allow_start):
            self.save(entered=True)
            history.append('opened')
            return True
        def home_visible(self,p):
            return p.text=='HOME'
        def home(self,p):
            self.mark_action(0,'train')
            history.append('train')
            return True
        def route(self,p):
            return False
        def handle_options(self,p):
            if p.text=='EVENT':
                history.append('option')
                return True
            return False
        def story(self,p):
            raise AssertionError('must not skip an event')
        def terminal(self,p):
            if p.text!='FINISH':
                return False
            self.advance(1)
            self.save(done=True)
            return True

    run=Sample(True)
    run.pages=iter(['start','home'])
    with pytest.raises(api.screen.Hold):
        run.run(max_steps=2)
    with pytest.raises(api.screen.Hold):
        Sample(False,'127.0.0.1:17492')
    resumed=Sample(False)
    with pytest.raises(api.screen.Hold):
        resumed.mark_action(0,'train')
    resumed.pages=iter(['event','finish'])
    resumed.run(max_steps=2)
    assert history==['opened','train','option']
    assert resumed.state['done'] and resumed.state['turn']==1
    assert resumed.log.load('action-00.json')=={'turn':0,'action':'train','observed_next':1}
    with pytest.raises(api.screen.Hold):
        Sample(False)


def test_ambiguous_input_failure_is_never_reissued(api,tmp_path,monkeypatch):
    from core.career_runtime.device import Log,Device
    binary=tmp_path/'adb.exe'
    binary.touch()
    dev=Device(binary,'127.0.0.1:17491',Log(tmp_path/'log'))
    dev.size=(720,1280)
    dev.last_frame=object()
    monkeypatch.setattr(dev,'foreground',lambda:None)
    calls=Mock(side_effect=api.screen.Hold('timeout'))
    monkeypatch.setattr(dev,'_run',calls)
    with pytest.raises(api.screen.Hold):
        dev.tap('train',150,500)
    with pytest.raises(api.screen.Hold):
        dev.tap('train',150,500)
    assert calls.call_count==1


def test_old_resume_state_not_an_unrelated_batch(api,tmp_path):
    root=tmp_path/'case'
    api.skills.freeze_terminal_stage(**binding(root))
    import json
    (root/'session/terminal_skills.json').write_text(json.dumps(dict(
        run_session_id='different',device='127.0.0.1:17491',turn_index=77,status='ready')))
    result,code=api.skills.run_listed_terminal(**binding(root),adb_path='no-connection')
    assert code==2 and 'session_mismatch' in result['stop_reason']
