"""Offline checks for due checkpoints whose initial menu was still fading in."""
import time
from pathlib import Path
from types import SimpleNamespace
import pytest
from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True)
def _backend():
    global work, collect, ContinuationRuntime, provider, defaults, native_capture_adb
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from scripts import career_workflow_runtime as work, larc_continuation_collect as collect
        from scripts.larc_continuation_runtime import ContinuationRuntime
        from core.auto_trainer import main_menu_state_provider as provider
        from core.auto_trainer.larc_continuation import defaults
        from core import native_capture_adb
        yield


def menu(total=None, turn=34, m=6, y=2, half='second',pt=None,remaining=1,valid=True):
    st={k:None if total is None else total//5 for k in ('speed','stamina','power','guts','wisdom')}
    if total is not None:st['speed']+=total%5
    st['skill_pt']=pt
    return dict(valid_for_training=valid,numeric_state_complete=total is not None and pt is not None,
        larc_period=dict(status='verified',value=dict(year_index=y,month=m,half=half)),
        state_context=dict(turn=turn,turn_index=turn,remaining_turns=remaining,current_stats=st,scenario_state={'scenario':'larc'}))
class Store:
    def __init__(self, point, cond=False):
        self.data={'status':'running','active_node':'gate','branches':[]}
        self.document={}
        self.nodes={'gate':(dict(kind='condition',id='gate',check_at='home',when=point['when']) if cond else dict(kind='cut',id='gate',screening=dict(enabled=True,checkpoints=[point])))}
        for target in ('matched','not_matched','unknown'):
            self.nodes[target]={'id':target,'kind':'hold' if target=='unknown' else 'continue_current'}
        self.edges={('gate',target):target for target in ('matched','not_matched','unknown')}
        self.edges[('matched','next')]='matched';self.edges[('not_matched','next')]='not_matched'
    @property
    def node(self):return self.nodes[self.data['active_node']]
    def choose(self,action,evidence):
        self.data['active_node']=self.edges[self.node['id'],action]
        self.data['branches'].append(dict(outcome=action,evidence=evidence))
    def save(self):pass
@pytest.fixture
def run(tmp_path,monkeypatch):
    ctx=SimpleNamespace(root=tmp_path,port=16416,run_id=tmp_path.name,progress={'next_turn':34,'device':'127.0.0.1:16416'})
    frames=[];captures=[];inputs=[];reads=[];delays=[]
    class Device:
        def screenshot(self,path,*,timeout):
            assert timeout<=3 and Path(path).is_relative_to(tmp_path) and not Path(path).exists()
            captures.append(path)
            if not frames:return None
            Path(path).write_bytes(b'new')
            return object()
        def close(self):pass
    def make(port):
        assert port==16416
        return Device()
    def read(frame,path,*,turn_index,scenario):
        assert Path(frame).read_bytes()==b'new' and Path(frame).with_suffix('.json')==path and turn_index==ctx.progress['next_turn'] and scenario=='larc'
        reads.append(frame);return frames.pop(0)
    monkeypatch.setattr(native_capture_adb,'adb_for_capture',make)
    monkeypatch.setattr(provider,'provide_main_menu_state',read)
    monkeypatch.setattr(collect,'add_event_facts',lambda *a,**kw:None)
    monkeypatch.setattr(work,'apply_policy',lambda *a,**kw:None)
    monkeypatch.setattr(time,'sleep',delays.append)
    def execute(initial,seq,kind='stat_sum',minimum=2750,cond=False,m=6,y=2,when=None):
        ctx.progress['next_turn']=initial['state_context']['turn']
        frames.extend(seq)
        point=dict(id='t',check_at='game_date',game_date={'year':y,'month':m,'half':'second'},when=when or {'all':[{'kind':kind,'op':'gte','value':minimum}]})
        store=Store(point,cond);store.root=ctx.root
        rt=work.WorkflowRuntime(ctx,store)
        result=rt.before_home(str(tmp_path/'initial.png'),initial,tmp_path/'checkpoint')
        return store.data,result
    return SimpleNamespace(execute=execute,captures=captures,frames=frames,reads=reads,delays=delays,ctx=ctx)
@pytest.mark.parametrize('turn,year,month,limit',[(34,2,6,2750),(23,1,12,1750)])
@pytest.mark.parametrize('delta,outcome',[(1,'matched'),(0,'matched'),(-1,'not_matched')])
def test_screening(run,turn,year,month,limit,delta,outcome):
    mk=lambda total:menu(total,turn,month,year)
    data,res=run.execute(mk(None),[mk(limit+delta)],minimum=limit,m=month,y=year)
    result=data['last_result']
    assert result['outcome']==outcome and result['source']==run.captures[0] and len(run.captures)==1
    assert result['conditions'][0]['condition']['value']==limit
    assert res.get('source')==run.captures[0]
@pytest.mark.parametrize('fresh', [menu(3200,turn=35),menu(3200,m=7),menu(3200,half='first'),menu(3200,remaining=0)])
def test_no_cross_turn(run,fresh):
    data,res=run.execute(menu(),[fresh,menu(3500)])
    assert res['stop_reason']=='continuation_hold' and data['last_result']['outcome']=='unknown'
    assert len(run.captures)==1 and 'checkpoint_restart' not in data
@pytest.mark.parametrize('seq',[[],[menu(),menu()],[menu(3000,valid=False),menu()]])
def test_persistent_missing(run,seq):
    data,res=run.execute(menu(),seq)
    assert res['stop_reason']=='continuation_hold' and data['last_result']['outcome']=='unknown'
    assert len(run.captures)==2 and len(set(run.captures))==2 and 'checkpoint_restart' not in data
def test_unrelated_no_wait(run):
    for initial,kind in [(menu(3000),'stat_sum'),(menu(),'remaining_turns'),(menu(pt=350),'skill_pt')]:
        data,res=run.execute(initial,[],kind=kind,minimum=1)
        assert data['last_result']['outcome']=='matched'
    data,res=run.execute(menu(m=5),[])
    assert res['status']=='not_due'
    assert not run.captures and not run.delays
@pytest.mark.parametrize('cond',[False,True])
def test_pt_no_bonus_fields_required(run,cond):
    data,res=run.execute(menu(),[menu(),menu(pt=200)],kind='skill_pt',minimum=200,cond=cond)
    assert data['last_result']['outcome']=='matched' and len(run.captures)==2
def test_no_frame_splicing(run):
    cond={'all':[dict(kind='skill_pt',value=100),dict(kind='stat_sum',value=1000)]}
    data,res=run.execute(menu(),[menu(3000),menu(pt=999)],when=cond)
    assert data['last_result']['outcome']=='unknown' and res['stop_reason']=='continuation_hold'
@pytest.mark.parametrize('score,status',[(2800,'passed'),(2700,'failed'),(None,'unknown')])
def test_old_continuation(run,score,status):
    config=defaults();config['enabled']=True;config['junior']['mode']='observe'
    config['inheritance']['mode']='observe';config['pre_expedition'].update(mode='filter',conditions=[dict(kind='stat_sum_min',minimum=2750)])
    rt=ContinuationRuntime(run.ctx,config)
    run.frames.extend([menu(score),menu(score)])
    result=rt.before_home('old.png',menu(),run.ctx.root/'old')
    assert rt.state['nodes']['pre_expedition']['result']['status']==status
    assert len(run.captures)==(2 if score is None else 1)
    assert result.get('stop_reason')==('continuation_hold' if status!='passed' else None)

@pytest.mark.parametrize('comb,pt,expected',[('any',500,'matched'),('all',10,'not_matched')])
def test_missing_operand_does_not_override_known_branch(run,comb,pt,expected):
    when={comb:[dict(kind='skill_pt',value=100),dict(kind='stat_sum',value=1000)]}
    data,_=run.execute(menu(pt=pt),[menu(),menu()],when=when)
    assert data['last_result']['outcome']==expected

def test_one_attribute_only(run):
    fresh=menu()
    fresh['state_context']['current_stats']['speed']=703
    data,_=run.execute(menu(),[fresh],kind='speed',minimum=702)
    assert data['last_result']['outcome']=='matched' and len(run.captures)==1


def test_old_filter_never_restarts_from_obsolete_partial_stats(run):
    config = defaults()
    config['enabled'] = True
    config['junior']['mode'] = config['inheritance']['mode'] = 'observe'
    config['pre_expedition'].update(mode='filter', combine='all', on_fail='restart', conditions=[
        dict(kind='stat_min', stat='speed', minimum=600),
        dict(kind='stat_min', stat='power', minimum=600),
    ])
    runtime = ContinuationRuntime(run.ctx, config)
    initial = menu()
    initial['state_context']['current_stats']['speed'] = 580
    run.frames.append(menu(3500, m=7))
    result = runtime.before_home('old.png', initial, run.ctx.root/'old')
    entry = runtime.state['nodes']['pre_expedition']
    assert entry['facts']['stat_refresh']['status'] == 'turn_changed'
    assert entry['result']['status'] == 'unknown'
    assert result['stop_reason'] == 'continuation_hold'
    assert not (run.ctx.root/'session/ace_continuation_failure.json').exists()
