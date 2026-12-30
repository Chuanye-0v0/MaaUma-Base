"""Offline tests: no device construction, external data or network."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True, params=["backend", "pacer/backend/bridges/skills/backend"])
def installed_sources(request):
    global dialog, harvest, live, observe_harvest
    with pytest.MonkeyPatch.context() as env:
        env.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
        with backend_imports(Path(__file__).resolve().parents[1] / request.param):
            from core import skill_purchase_dialog as dialog
            from core import page_identity
            # No unrelated event art or optional installation assets in these synthetic frames.
            env.setattr(page_identity, '_manifest', lambda: [])
            from core.autonomous_training import harvest, live
            from core.autonomous_training.harvest_observer import observe_harvest
            yield
def picture(title, *, name='完美韵律', base='绝妙韵律', selected=True, y=None):
    scenario = title == '剧本技能进化确认'
    top = 412 if scenario else 64
    target = y or (835 if scenario else 1183)
    im = np.full((1280,720,3), 242, np.uint8)
    im[target-39:target+39,376:660] = (5,211,103)
    if title == '觉醒技能进化选择':
        im[385:550,105:688] = (185,88,239)
    if selected:
        cv2.circle(im,(64,468),17,(0,214,80),-1)
    def token(text,x,cy):
        return dict(text=text, confidence=.99, bbox=[x-44,cy-14,x+44,cy+14])
    tokens = [token(title,360,top),token('确定',518,target),token('取消',204,target)]
    if scenario:
        tokens += [token('尚未选择进化剧本技能',330,555),token('确定要完成养成吗',350,590)]
    else:
        prompt = '请选择进化技能' if title.endswith('选择') else '是否确定进化技能'
        tokens += [token(base,220,180),token(name,222,410),token(prompt,350,1073)]
    if title=='觉醒技能进化选择':
        tokens.append(token('技能进化①',104,132))
    page = observe_harvest(cv2.imencode('.png',im)[1].tobytes(),tokens,evolution_policy={'enabled':True})
    assert page['evolution_dialog']['title'] == title
    return dict(page,endpoint='127.0.0.1:65535')


def receipt(action, before, after):
    return dict(action_id=action, performed=True, status='observed', execution_status='executed',
                endpoint=before['endpoint'], source_frame_sha256=before['frame_sha256'],
                action_outcome=dict(action_id=action, execution_status='executed', input_attempts=1,
                    acknowledged_inputs=1, source_page=before['page'],source_frame_sha256=before['frame_sha256']),
                observation=after)


def harness(monkeypatch, sequence):
    from core import factor_goals
    monkeypatch.setattr(factor_goals,'current_targets',lambda:None)
    frames = iter(sequence)
    dev = SimpleNamespace(endpoint='127.0.0.1:65535', context={'completion_submitted':True}, capture=lambda:next(frames))
    stop = SimpleNamespace(wait=Mock(return_value=False),is_set=lambda:False)
    calls = []
    def step(action, signal):
        if action == 'confirm_training_rating':
            raise RuntimeError('test_reached_rating')
        before = dev.capture()
        live.authorize_action(action,before,dev.context)
        calls.append((action,before['actions'][action]['point']))
        return receipt(action,before,dev.capture())
    dev.step = step
    result = harvest.HarvestRunner(dev, Mock(), stop).run(update_team=False,execute=True,learn_skills=False)
    assert '_expected_evolution' not in dev.context
    return result, calls, stop


RATING = dict(page='training_rating',actions={'confirm_training_rating':dict(point=[360,1170])},
              endpoint='127.0.0.1:65535')
CONFIRM = 'confirm_skill_evolution'


@pytest.mark.parametrize('lag', [True,False])
def test_awakening_scenario_opt_out_then_matching_original_pair(monkeypatch, lag):
    a = picture('觉醒技能进化选择')
    b = picture('剧本技能进化选择', name='连胜韵律', selected=False)
    c = picture('剧本技能进化确认')
    d = picture('技能进化确认')
    assert a['evolution_dialog']['pair'] == d['evolution_dialog']['pair']
    assert not live.transition_pending(CONFIRM,c,d)
    result, calls, stop = harness(monkeypatch,[a,a,b,b,b,b,c,c,c if lag else d,d,d,d,RATING])
    assert result['reason'] == 'test_reached_rating'
    assert [x[0] for x in calls] == ['confirm_skill_evolution_selection']*2 + [CONFIRM]*2
    assert [x[1][1] for x in calls] == [1183,1183,835,1183]
    assert result['device_actions'] == 4 and stop.wait.call_count == 4


def test_one_retry_only_on_same_dialog(monkeypatch):
    d = picture('技能进化确认')
    result, calls, stop = harness(monkeypatch,[d]*9)
    assert result['reason'] == 'evolution_confirmation_retry_exhausted'
    assert len(calls) == 2 and calls[0] == calls[1]
    assert result['device_actions'] == 2 and stop.wait.call_count == 4
    result, calls, stop = harness(monkeypatch,[d,d,d,RATING])
    assert result['reason'] == 'test_reached_rating' and len(calls) == 1


@pytest.mark.parametrize('problem', ['base','evolved','absent','changed-on-dispatch','moved','unknown','other-endpoint'])
def test_not_an_unconditional_same_page_transition(monkeypatch, problem):
    a = picture('觉醒技能进化选择')
    if problem == 'absent':a['evolution_dialog'].pop('pair')
    c = picture('剧本技能进化确认')
    d = picture('技能进化确认',name='另一个技能' if problem=='evolved' else '完美韵律',
                base='另一来源' if problem=='base' else '绝妙韵律')
    later, fresh = d,d
    if problem == 'changed-on-dispatch':
        fresh = picture('技能进化确认',name='完全不同')
    if problem == 'moved':
        fresh = picture('技能进化确认', y=1198)
    if problem == 'other-endpoint':
        later = dict(d, endpoint='other')
    if problem == 'unknown':
        later = dict(d, page='unknown',actions={})
    result,calls,_ = harness(monkeypatch,[a,a,c,c,d,later,d,fresh])
    assert not result['ok'] and len(calls)==2 and calls[-1][1][1]==835
    assert result['reason'].startswith(('evolution_confirmation_', 'unexpected_transition:'))


@pytest.mark.parametrize('problem', ['stop','no-ack','unknown','foreign-receipt','no-owner','uncertain','unverified'])
def test_no_extra_tap_on_ambiguous_input(problem):
    d = picture('技能进化确认')
    r = receipt(CONFIRM,d,d)
    dev = SimpleNamespace(context={'completion_submitted':problem!='no-owner'},endpoint='127.0.0.1:65535',capture=lambda:d)
    if problem=='no-ack':r['action_outcome']['acknowledged_inputs']=0
    if problem=='foreign-receipt':r['action_outcome']['source_frame_sha256']='b'*64
    if problem=='uncertain':r['execution_status']='uncertain'
    if problem=='unknown':r['observation']=dict(d,actions={})
    if problem=='unverified':r['observation']=dict(d,evolution_dialog=None)
    with pytest.raises(RuntimeError,match='operator_stop|evolution_confirmation_unverified'):
        harvest._settle_evolution(dev, SimpleNamespace(wait=lambda s:problem=='stop'), {},CONFIRM,d,r,None,set())


def test_short_scroll_thumb_requires_track_and_bound_receipt(monkeypatch):
    image=np.full((1280,720,3),245,np.uint8)
    image[465:705,688:695] = (220,210,211)
    image[465:533,688:695] = (143,121,126)
    assert dialog._success_grid_scrollbar(image)
    for modified in ('no-track','interrupted','outside'):
        other=image.copy()
        if modified=='no-track':other[533:705,688:695]=245
        if modified=='interrupted':other[491:503,688:695]=245
        if modified=='outside':other[465:470,687:688]=(143,121,126)
        assert not dialog._success_grid_scrollbar(other)
    for x in range(30,680,130):
        image[475:600,x:x+125]=(0,175,231)
    monkeypatch.setattr(dialog,'_outlined_enabled_control',lambda im,box:{'x':360,'y':834})
    monkeypatch.setattr(dialog,'resolve_tesseract_runtime',lambda:None)
    def texts(crop, **kwargs):
        title={495:'成功获得技能',325:'已获得技能',180:'关闭'}[crop.shape[1]]
        return [dict(text=title,confidence=.99)]*4
    monkeypatch.setattr(dialog,'_ocr_variants',texts)
    ids=list(map(str,range(27)))
    check=dialog.inspect_skill_multi_purchase_success_dialog
    assert check(image,confirmed_item_ids=ids,verified_selection=True)['accepted']
    assert not check(image,confirmed_item_ids=ids)['accepted']
    monkeypatch.setattr(dialog,'_read_success_dialog_title',lambda *a,**kw:([],False))
    assert not check(image,confirmed_item_ids=ids,verified_selection=True)['accepted']


@pytest.mark.parametrize('reason', ['same','changed-frame','wrong-points','modal','unknown','other-button',
                                    'stopped','latest-changed','expired','incomplete','tampered','issued','danger',
                                    'price','replayed','ambiguous'])
def test_only_reopen_list_footer_after_three_unchanged_frames(tmp_path,monkeypatch,reason):
    import time
    import json
    from threading import Event
    from core.autonomous_training import harvest_skills as service
    from core import skill_purchase_live_adapter as adapter

    now=int(time.time()*1000)
    stop=Event()
    root=tmp_path/'selection'
    (root/'live_capture').mkdir(parents=True)
    image=np.full((1280,720,3),220,np.uint8)
    source=root/'live_capture/batch_001.png'
    source.write_bytes(cv2.imencode('.png',image)[1].tobytes())
    button=dict(x=360,y=1081)
    monkeypatch.setattr(adapter,'_enabled_skill_green_confirm_control',lambda frame:dict(button))
    def save(name, value):
        (root/name).write_text(json.dumps(value),encoding='utf8')
    save('selection_checkpoint.json',dict(schema_version='uma.skill_batch_selection_checkpoint.v1',
        status='page_verified',selected_action_ids=['alpha'],pending_group_ids=[],
        remaining_action_ids=['beta'] if reason=='incomplete' else [],plan_sha256='a'*64,inventory_packet_sha256='b'*64))
    save('selection_ledger.json',dict(schema_version='uma.skill_verified_selection_ledger.v1',session_id='abc',
        captured_at_unix_ms=now-500,selected_action_ids=['alpha'],selected_total=90,remaining_skill_points=10,
        frame_sha256=service._sha256(source),rows=[dict(item_id='alpha',observed_final_cost=90)]))
    selection=dict(mode='live',execute=True,confirmation_opened=True,stop_reason='confirmation_opened',
        selection_ledger_frame_path=str(source),selection_ledger_path=str(root/'selection_ledger.json'),
        plan_sha256='a'*64,inventory_sha256='b'*64)
    parent=dict(schema_version='uma.skill_purchase_plan.v1',mode='live',execution_allowed=False,
        purchases=[dict(item_id='alpha')], confirmation_fixture_capture=dict(allowed=False,final_confirmation_allowed=False),
        execution_promotion=dict(session_id='abc'),expected_remaining_skill_points=10)
    review=dict(session_id='abc',batch_plan_sha256='a'*64,inventory_packet_sha256='b'*64,
        capture_binding=dict(schema_version='uma.skill_capture_binding.v1',capture_sha256='e'*64,
            captured_at_unix_ms=now-1000,expires_at_unix_ms=now-10 if reason=='expired' else now+60000))
    rows=[dict(item_id='alpha',reviewed_row=dict(observed_final_cost=90))]
    endpoint=service._ALLOWED_ENDPOINT
    dev=SimpleNamespace(endpoint=endpoint,context=dict(mode='harvest',harvest_active=True))
    frames=[]
    for i in range(4):
        path=tmp_path/f'frame-{i}.png'
        if reason in ('changed-frame','price') and i==1:
            changed=image.copy()
            if reason=='price':changed[663:701,557:630]=255
            else:changed[502:702,95:391]=0
            path.write_bytes(cv2.imencode('.png',changed)[1].tobytes())
        else:
            path.write_bytes(source.read_bytes())
        frames.append(dict(page='skills',endpoint=endpoint,current_skill_points=10,captured_at_unix_ms=now+i,
            frame_sha256=service._sha256(path),screenshot_path=str(path),skill_list_navigation_verified=True,
            actions={'open_skill_confirmation':dict(point=[360,1081])}))
    if reason=='modal':frames[0]['page']='skill_confirmation'
    if reason=='replayed':frames[2]['captured_at_unix_ms']=frames[1]['captured_at_unix_ms']
    if reason=='other-button':frames[2]['actions']['open_skill_confirmation']['point']=[515,1184]
    if reason=='unknown':frames[1]['page']='unknown'
    if reason=='danger':frames[2]['dangerous_resource_flags']=['charge']
    if reason=='wrong-points':frames[1]['current_skill_points']=9
    if reason=='stopped':stop.set()
    if reason=='latest-changed':frames[3]['current_skill_points']=99
    if reason=='tampered':source.write_bytes(b'changed')
    if reason=='issued':(root/'issued').mkdir()
    taps=[]
    def step(action,signal):
        assert signal is stop and action=='open_skill_confirmation'
        live.authorize_action(action,frames[3],dev.context)
        if reason=='ambiguous':raise RuntimeError('uncertain_input')
        taps.append(action)
        return dict(action_id=action,performed=True,execution_status='executed',endpoint=endpoint)
    dev.step=step
    def reopen():
        return service._reopen_stalled_preview(dev,root,selection,parent,review,rows,frames[:3],stop,endpoint)
    if reason in ('latest-changed','ambiguous'):
        with pytest.raises(RuntimeError,match='skill_preview_target_changed|uncertain_input'):
            reopen()
    else:
        assert reopen() is (reason=='same')
    assert not reopen()
    assert taps==(['open_skill_confirmation'] if reason=='same' else [])
    assert '_reopen_preview' not in dev.context


@pytest.mark.parametrize('opened', [False, True])
def test_preview_reopen_counts_single_extra_navigation_and_never_retries_final(tmp_path,monkeypatch,opened):
    from threading import Event
    from core.autonomous_training import harvest_skills as service
    pages = ['skills']*3 + ['skill_confirmation' if opened else 'skills']
    frames = [dict(page=page, screenshot_path=page, captured_at_unix_ms=10+i) for i,page in enumerate(pages)]
    device=Mock()
    device.capture.side_effect=frames
    reopen=Mock(return_value=True)
    issue=Mock(return_value=dict(child_plan_path='test-child',confirmation_inputs={}))
    final=Mock(return_value=dict(stop_reason='transport_unknown',device_action_count=1))
    monkeypatch.setattr(service, '_read_mapping', lambda path:{})
    monkeypatch.setattr(service, '_expected_rows', lambda *args: ([],None))
    monkeypatch.setattr(service, 'read_image', lambda path, *a: path)
    monkeypatch.setattr(service, 'inspect_verified_selection_confirmation',
                        lambda im: dict(accepted=im=='skill_confirmation'))
    monkeypatch.setattr(service, '_reopen_stalled_preview', reopen)
    monkeypatch.setattr(service, 'issue_final_confirmation_artifacts', issue)
    monkeypatch.setattr(service, 'confirm_final_skill_learning', final)
    monkeypatch.setattr(service.time, 'sleep', lambda s:None)
    selection=dict(selection_ledger_path='ledger',selection_ledger_frame_path='source')
    result=service.complete_harvest_selection(device,tmp_path,tmp_path,selection,
        dict(ok=False,device_action_count=8), 12, 3, Event(),service._ALLOWED_ENDPOINT)
    assert device.capture.call_count==4
    reopen.assert_called_once()
    assert final.call_count==issue.call_count==int(opened)
    assert not result['ok'] and result['device_action_count']==9+int(opened)
    assert result['reason']==('final_confirmation_not_verified' if opened else 'confirmation_modal_unrecognized')


@pytest.mark.parametrize('case', ['same', 'changed', 'wrong-modal', 'stopped', 'tampered', 'already-closed'])
def test_success_close_recheck_binds_original_and_uses_one_action(tmp_path, monkeypatch, case):
    import json
    from threading import Event
    from core.autonomous_training import success_close as close

    def save(name, value):
        path=tmp_path/name
        path.write_text(json.dumps(value),encoding='utf8')
        return path

    child=save('child.json', dict(schema_version='uma.skill_purchase_plan.v1', mode='live',
        execution_allowed=True, multi_skill_live_gate='current_run_confirmation_closed',
        final_authorization=dict(schema_version='uma.skill_final_authorization.v1',
            parent_plan_sha256='a'*64, final_evidence_sha256='b'*64),
        plan_id='proof', purchases=[dict(item_id=s) for s in ('one','two','three')],
        execution_promotion=dict(sample_id='offline',session_id='mock',fresh_capture_id='capture')))
    final=save('final.json',dict(schema_version='uma.autonomous_final_skill_confirmation.v1',
        mode='live',execute=True,stop_reason='batch_final_confirmation_probe_complete',plan_id='proof',
        promotion_plan_path=str(child.resolve()),promotion_plan_sha256=close._sha256_file(child),
        final_confirmation_performed=True,actions=['skill_purchase.final_confirm'],device_action_count=1))
    image=np.zeros((1280,720,3),np.uint8)
    (tmp_path/'capture').mkdir()
    source=tmp_path/'capture'/'before.png'
    source.write_bytes(cv2.imencode('.png',image)[1].tobytes())
    digest=close._sha256_file(source)
    prior=save('prior.json',dict(schema_version='uma.autonomous_skill_success_close.v1',mode='live',
        execute=True,stop_reason='batch_close_success_probe_complete',plan_id='proof',
        child_plan_sha256=close._sha256_file(child),close_success_performed=True,
        actions=['skill_purchase.close_success'],device_action_count=1,pre_frame_path=str(source),
        final_confirmation_report_sha256=close._sha256_file(final),source_frame_sha256=digest,
        pre_frame_sha256=digest,captured_frames=[str(source),'post'],repeated_close=case=='already-closed'))
    if case=='tampered':source.write_bytes(b'changed')
    stop=Event()
    taps=[]
    seen=[]
    def fake_command(*args):
        if args[-2:] == ('screencap','-p'):
            seen.append(1)
            if case=='changed' and len(seen)==3:image[505:610,210:385]=255
            return cv2.imencode('.png',image)[1].tobytes()
        assert args[-4:-2]==('input','tap')
        taps.append(args[-2:])
        return b''
    def inspect(im,**kwargs):
        return dict(accepted=not (case=='wrong-modal' and seen),close_control=dict(x=360,y=834))
    def run(child_plan, **kwargs):
        assert kwargs['expected_action_id']=='skill_purchase.close_success'
        def verify():
            adb=kwargs['adb']
            ok=kwargs['parse_fresh_state'](adb.screenshot()).get('accepted')
            if ok:
                adb.tap(360,834,scaled=False)
                adb.screenshot()
            return SimpleNamespace(actions=('skill_purchase.close_success',) if ok else (),
                stop_reason='batch_close_success_probe_complete' if ok else 'batch_success_dialog_page_mismatch',
                tap_count=int(bool(ok)),observation_flags=[])
        return SimpleNamespace(run=verify)
    monkeypatch.setattr(close,'inspect_skill_multi_purchase_success_dialog',inspect)
    monkeypatch.setattr(close,'SkillPurchaseExecutor',run)
    monkeypatch.setattr(close.time,'sleep',lambda _:stop.set() if case=='stopped' else None)
    device=SimpleNamespace(endpoint=close._public_endpoint(),command=fake_command)
    result=close.close_skill_purchase_success(device=device,child_plan_path=child,final_confirmation_report_path=final,
        expected_final_confirmation_report_sha256=close._sha256_file(final),output_dir=tmp_path/'retry',
        mode='live',execute=True,safety_token=close.SKILL_PURCHASE_SAFETY_TOKEN,
        previous_close_report=prior,stop_event=stop,expected_endpoint=device.endpoint)
    assert result['device_action_count']==len(taps)==int(case=='same')
    if case=='same':
        assert taps==[('360','834')] and len(seen)==4 and result['repeated_close']
        assert result['source_frame_sha256']==result['post_frame_sha256']==digest
