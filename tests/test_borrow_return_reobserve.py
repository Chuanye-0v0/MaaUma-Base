"""No controller, no screenshots, no I/O outside the test tmpdir. Injected post-OCR observations."""
import json
import sys
import time
from pathlib import Path
from unittest.mock import Mock
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module',params=['backend','pacer/backend/bridges/skills/backend'])
def live(request):
    root=Path(__file__).resolve().parents[1]
    with backend_imports(root/request.param):
        sys.path.insert(1,str(root/'pacer/backend'))
        with pytest.MonkeyPatch.context() as env:
            env.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:65535')
            env.setenv('UMA_ADB_PORT','65535')
            from core.autonomous_training import live as service
        assert Path(service.__file__).resolve()==root/request.param/'core/autonomous_training/live.py'
        yield service


OPTIONS = dict(support_deck=3,borrow_card_id=30188,borrow_min_level=45,borrow_min_break=3)
TARGET = dict(card_id=30188,level=50,limit_break=4)
FLASH = dict(card_id=None,level=None,limit_break=None)
def view(page,**data):
    return dict(page=page,actions={},**data)

def deck(card=TARGET,*,index=3,full=True,x=365,owned=True):
    row=view('support_deck',support_deck_index=index,owned_support_full=owned,support_full=full,
             borrowed_support=card)
    if full:row['actions']={'continue_support':dict(point=[x,1080])}
    return row

def friends():
    friend=view('support_friend',support_rows=[1])
    friend['actions']={'support_select_friend':dict(point=[576,600],card=dict(TARGET,selectable=True))}
    return friend

def device(live,tmp_path,*sequence,origin=3):
    d=live.AutonomousDevice.__new__(live.AutonomousDevice)
    d.endpoint='127.0.0.1:65535'
    d.context=dict(mode='start',support_options=dict(OPTIONS),support_origin_deck=origin,support_filters_applied=True)
    d.output_dir=tmp_path
    d.command=Mock()
    state=iter(enumerate(sequence,1))
    def capture():
        n,obs=next(state)
        return dict(obs,frame_sha256=f'{n:064x}',captured_monotonic=time.monotonic(),endpoint=d.endpoint)
    d.capture=Mock(side_effect=capture)
    return d

def run(d,action='support_select_friend',stop=None):
    return d.step(action,stop or Mock(is_set=Mock(return_value=False),wait=Mock(return_value=False)))

@pytest.mark.parametrize('initial',[deck(FLASH),deck(FLASH,full=False),deck(dict(TARGET,level=None)),deck(dict(TARGET,limit_break=None))])
def test_return_flash(live,tmp_path,initial):
    d=device(live,tmp_path,friends(),initial,deck())
    receipt=run(d)
    assert d.context.get('support_selected')
    assert d.command.call_count==1
    assert receipt['observation']['borrowed_support']==TARGET
    assert receipt['observation']['frame_sha256']==f'{3:064x}'
    assert json.loads(Path(receipt['receipt_path']).read_text(encoding='utf8'))['observation']==receipt['observation']

def test_before_continue_uses_latest_frame_and_point(live,tmp_path):
    d=device(live,tmp_path,deck(FLASH,x=341),deck(x=381),view('final_confirm'))
    d.context['support_selected']=True
    receipt=run(d,'continue_support')
    assert d.command.call_count==1 and d.command.call_args.args[-2:]==('381','1080')
    assert receipt['source_frame_sha256']==d.context['verified_support']['source_frame_sha256']==f'{2:064x}'

def test_first_clean_frame_needs_no_retry(live,tmp_path):
    d=device(live,tmp_path,friends(),deck())
    run(d)
    assert d.capture.call_count==2
    assert d.command.call_count==1

@pytest.mark.parametrize('bad',[dict(TARGET,card_id=30001),dict(TARGET,level=44),dict(TARGET,limit_break=2)])
def test_definite_mismatch_never_accepted(live,tmp_path,bad):
    d=device(live,tmp_path,friends(),deck(bad),deck())
    with pytest.raises(RuntimeError,match='borrowed_support_unverified'):run(d)
    assert d.capture.call_count==2 and d.command.call_count==1
    assert not d.context.get('verified_support')

def test_still_unknown_is_bounded(live,tmp_path):
    d=device(live,tmp_path,friends(),*[deck(FLASH)]*7)
    with pytest.raises(RuntimeError,match='borrowed_support_unverified'):run(d)
    assert d.capture.call_count==5 and d.command.call_count==1
    assert not d.context.get('verified_support')

@pytest.mark.parametrize('next_page',[view('support_friend',support_rows=[1]),view('other'),deck(index=4),deck(owned=False)])
def test_changed_destination_stops_without_replay(live,tmp_path,next_page):
    d=device(live,tmp_path,friends(),deck(FLASH),next_page,deck())
    with pytest.raises(RuntimeError,match='support_(transition|deck)_unverified'):run(d)
    assert d.capture.call_count==3 and d.command.call_count==1
    assert not d.context.get('verified_support')

def test_unbound_current_group_must_not_change_during_reread(live,tmp_path):
    d=device(live,tmp_path,friends(),deck(FLASH),deck(index=4),origin=None)
    d.context['support_options'].pop('support_deck')
    with pytest.raises(RuntimeError,match='support_deck_unverified'):run(d)
    assert d.command.call_count==1 and not d.context.get('verified_support')

def test_unreadable_initial_index_does_not_add_new_requirement(live,tmp_path):
    d=device(live,tmp_path,friends(),deck(FLASH,index=None),deck(index=None),origin=None)
    d.context['support_options'].pop('support_deck')
    assert run(d)['observation']['borrowed_support']==TARGET
    assert d.command.call_count==1

def test_operator_stop_before_reread(live,tmp_path):
    d=device(live,tmp_path,friends(),deck(FLASH),deck())
    stop=Mock(is_set=Mock(return_value=False),wait=Mock(side_effect=[False,True]))
    with pytest.raises(RuntimeError,match='operator_stop'):run(d,stop=stop)
    assert d.command.call_count==1 and d.capture.call_count==2

def test_fresh_wrong_card_blocks_continue(live,tmp_path):
    d=device(live,tmp_path,deck(FLASH),deck(dict(TARGET,card_id=30001)),deck())
    d.context['support_selected']=True
    with pytest.raises(RuntimeError,match='borrowed_support_unverified'):run(d,'continue_support')
    assert d.capture.call_count==2 and d.command.call_count==0

def test_no_target_auto_selection_unchanged(live,tmp_path):
    d=device(live,tmp_path,friends(),deck(FLASH))
    d.context['support_options']=dict(support_deck=3)
    run(d)
    assert d.capture.call_count==2 and d.command.call_count==1
