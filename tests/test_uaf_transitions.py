"""Offline UAF event, animation, receipt and relocation regressions."""
import json
import re
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def api():
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend'):
        from core.career_runtime import mid_skills, series
        from core.career_runtime.device import Log
        from core.career_runtime.screen import Page, Hold
        from core.uaf_cn import events, training
        yield NS(**locals())


def scene(api, *labels):
    return api.Page(None, dict(tokens=[dict(text=s, bbox=[150,y-4,356,y+4],confidence=.99)
                                       for s,y in labels]))


def event_case(api, monkeypatch, tmp_path, known):
    p=scene(api,('我会注意转角处的！',260),('上',710),('下',830),('选项效果',945))
    c=NS(assets=tmp_path/'uaf', plan=dict(uma_id=100101,deck=[dict(card_id=10001)]),
         log=Mock(root=tmp_path/"events"), tap=Mock(), page=Mock(), state={},policy=NS(profile={}))
    c.save=c.state.update
    monkeypatch.setattr(api.events,'lookup',lambda *_: known)
    monkeypatch.setattr(api.events,'vitality',lambda *_:(51,100,None))
    monkeypatch.setattr(api.events,'button_points',lambda _:[(310,710),(310,830)])
    return c,p


@pytest.fixture
def untitled(api,monkeypatch,tmp_path):
    """Real option order from a title-less two-button event, no device or account."""
    from core.uaf_cn import event_identity
    sid='830157003'
    folder=tmp_path/'cn_uaf_end'
    folder.mkdir()
    row=dict(story_id=sid,name='浮上水面',aliases=['水面的另一边'],trainee_ids=[],
             support_ids=['30157'],options=[
        dict(index=1,skill_ids=['202421'],reference_effects=[
             ['st','+20'],['in','+10'],['sk','+2',202421],['bo','+5',1025]]),
        dict(index=2,skill_ids=['200741'],reference_effects=[
             ['st','+10'],['in','+20'],['sk','+2',200741],['bo','+5',1025]])])
    def catalog(rows):
        (folder/'events.json').write_text(json.dumps(dict(entries=rows)),encoding='utf8')
    catalog([row])
    (folder/'supports.json').write_text(json.dumps(dict(entries=[
        dict(card_id='30157',character_id='1025',character_name='曼城茶座')])),encoding='utf8')
    monkeypatch.setattr(event_identity,'skill_library',lambda:{
        202421:dict(name_zh_cn='浑然忘我'),200741:dict(name_zh_cn='冷却')})
    deck=[dict(card_id=30157)]
    c=NS(assets=tmp_path/'uaf',plan=dict(uma_id=102002,deck=deck,event_choices={sid:2}),
         state=dict(locked_deck=deck,turn=24),policy=NS(profile={}),log=Mock(root=tmp_path/'run'),
         tap=Mock(),page=Mock(),save=Mock())
    labels=['你看起来比以前开心了啊！','机会难得，要不要我指导一下你们训练？']
    opts=['曼城茶座的友情槽+5 耐力+20 智力+10 浑然忘我 启发等级+2',
          '曼城茶座的友情槽+5 耐力+10 智力+20 冷却 启发等级+2']
    def page(title='',names=labels):
        return scene(api,(title,260),(names[0],717),(names[1],829),('选项效果',922))
    first=page()
    modal=scene(api,('选项',322),('关闭',919))
    c.page.side_effect=lambda delay:modal if c.tap.call_args.args[0]=='event-effects' else page()
    monkeypatch.setattr(api.events,'button_points',lambda p: [(360,717),(360,829)] if p is not modal else [])
    monkeypatch.setattr(api.events,'effects',lambda *_:list(opts))
    monkeypatch.setattr(api.events,'_bar',lambda *_:None)
    monkeypatch.setattr(api.events,'vitality',lambda *_:(90,100,0))
    return NS(**locals())


@pytest.mark.parametrize('forced',[1,2])
def test_blank_title_binds_ordered_effects_before_scoring(api,untitled,forced):
    f=untitled
    f.c.plan['event_choices'][f.sid]=forced
    assert api.events.Events.handle_options(f.c,f.first)
    args=f.c.log.event.call_args.kwargs
    assert (args['story_id'],args['chosen'],args['source'])==(f.sid,forced,'方案指定')
    assert f.c.tap.call_args.args[1]==(360,717 if forced==1 else 829)
    assert args['scores']==[] and args['title']=='浮上水面'
    f.c.save.assert_not_called()


@pytest.mark.parametrize('title',['浮上水面','水面的另一边'])
def test_same_count_return_rebinds_manual_choice_even_without_skill_text(api,untitled,title):
    f=untitled
    f.opts[:]=['耐力+20','智力+10']
    f.c.page.side_effect=[f.modal,f.page(),f.page(title)]
    assert api.events.Events.handle_options(f.c,f.first)
    assert f.c.log.event.call_args.kwargs['source']=='方案指定'
    assert f.c.tap.call_args.args[1]==(360,829)


@pytest.mark.parametrize('bad',['wrong_owner','skill_substring','extra_reward','level','ambiguous','card'])
def test_untitled_fallback_never_guesses_or_silently_ignores(api,untitled,bad):
    f=untitled
    if bad=='ambiguous':
        f.catalog([f.row,dict(f.row,story_id='111')])
    elif bad=='card':f.c.state['locked_deck']=[dict(card_id=30158)]
    elif bad=='wrong_owner':f.opts[0]=f.opts[0].replace('曼城茶座','其他角色')
    elif bad=='skill_substring':f.opts[1]=f.opts[1].replace('冷却','计划性冷却')
    elif bad=='level':f.opts[1]=f.opts[1].replace('等级+2','等级+3')
    else:f.opts[1]+=' 速度+5'
    assert api.events.Events.handle_options(f.c,f.first)
    assert f.c.log.event.call_args.kwargs['story_id'] is None
    assert f.c.log.event.call_args.kwargs['source']=='游戏内选项效果'
    assert any(r.args[0]=='event-unmatched' for r in f.c.log.event.call_args_list)
    assert any(r.args[1]=='unknown-event-title' for r in f.c.log.shot.call_args_list)


@pytest.mark.parametrize('bad',['moved','different','reverse','title'])
def test_changed_choices_or_contradictory_title_prevent_tap(api,untitled,bad):
    f=untitled
    other=f.page()
    if bad=='moved':other=f.page(names=f.labels[::-1])
    elif bad=='different':other=f.page(names=(f.labels[0],'另一个选项'))
    elif bad=='reverse':f.opts.reverse()
    else:
        f.catalog([f.row,dict(f.row,story_id='111',name='另一事件',aliases=[],options=[])])
        other=f.page('另一事件')
    f.c.page.side_effect=[f.modal,other,other,other]
    with pytest.raises(api.Hold):
        api.events.Events.handle_options(f.c,f.first)
    assert [r.args[0] for r in f.c.tap.call_args_list]==['event-effects','hide-effects']


def test_return_from_effects_same_story_alias_keeps_option_order(api, untitled, monkeypatch):
    f=untitled
    f.c.plan['event_choices']={}
    monkeypatch.setattr(api.events, 'local_effects', lambda *_: [])
    first=f.page(f.row['name'])
    alias=f.page(f.row['aliases'][0])
    f.c.page.side_effect=[f.modal,alias,alias,alias]
    assert api.events.Events.handle_options(f.c, first)
    assert f.c.log.event.call_args.kwargs['story_id']==f.sid
    assert f.c.tap.call_count==3


@pytest.mark.parametrize('settled', [True, False])
def test_effect_return_waits_for_one_unstable_option_without_accepting_a_change(
        api, untitled, settled):
    f=untitled
    first=f.page('某次事件')
    blurred=f.page('某次事件', (f.labels[0], f.labels[1].replace('指导','指异')))
    f.c.page.side_effect=[f.modal]+[blurred]*3+([first] if settled else [blurred]*2)
    if settled:
        assert api.events.Events.handle_options(f.c, first)
        assert f.c.tap.call_count==3
    else:
        with pytest.raises(api.Hold):
            api.events.Events.handle_options(f.c, first)
        assert [r.args[0] for r in f.c.tap.call_args_list]==['event-effects','hide-effects']


@pytest.mark.parametrize("case", ["clean", "recovered", "different", "wrong_read", "duplicate", "reversed"])
def test_both_event_frames_must_agree_before_using_new_button(api, untitled, case):
    f=untitled
    first=f.page('测试对话')
    first.im=np.zeros((1280,720,3),dtype=np.uint8)
    text=f.labels[1]
    variant=text.replace('指导','指异')
    labels=[f.labels[0],text if case=='clean' else variant]
    if case=='reversed':
        labels.reverse()
    after=f.page('测试对话',labels)
    after.im=first.im.copy()
    if case=='duplicate':
        after.info['tokens'].append(dict(text=variant,bbox=[150,810,356,850],confidence=.88))
    f.c.page.side_effect=[f.modal]+[after]*5
    second=variant if case=='different' else text
    f.c.eyes=NS(read=Mock(side_effect=[[text,text],[second,variant if case=='wrong_read' else second]]))
    if case in ('clean','recovered'):
        assert api.events.Events.handle_options(f.c,first)
        assert f.c.tap.call_args.args[1]==(360,829)
        assert len(f.c.tap.call_args_list)==3
    else:
        with pytest.raises(api.Hold):
            api.events.Events.handle_options(f.c,first)
        assert len(f.c.tap.call_args_list)==2
    assert f.c.eyes.read.call_count==dict(clean=0,reversed=0,duplicate=1).get(case,2)
    if case=='recovered':
        assert f.c.eyes.read.call_args_list[0].args[0] is first.im
        assert f.c.eyes.read.call_args_list[1].args[0] is after.im


def test_personal_option_count_must_match_before_applying(api,untitled):
    f=untitled
    f.c.plan.update(personal_event_option_counts={f.sid:3})
    with pytest.raises(api.Hold,match='数量'):
        api.events.Events.handle_options(f.c,f.page('浮上水面'))
    f.c.tap.assert_not_called()


def test_local_effect_text_and_manual_override(api,monkeypatch,tmp_path):
    known=dict(story_id='123',options=[{'effect_text':'体力 -10'},'速度+10'])
    c,p=event_case(api,monkeypatch,tmp_path,known)
    assert api.events.Events.handle_options(c,p)
    assert c.tap.call_args.args[1]==(310,830)
    c.plan['event_choices']={'123':1}
    assert api.events.Events.handle_options(c,p)
    assert c.tap.call_args.args[1]==(310,710)
    c.page.assert_not_called()


def test_local_support_uses_matched_deck_and_all_branches(api,monkeypatch,tmp_path):
    known=dict(story_id='123',support_ids=['10001'],usable_for_action=False,
               options=[dict(index=i,text_ja='label') for i in (1,2)])
    c,p=event_case(api,monkeypatch,tmp_path,known)
    path=tmp_path/'support_knowledge/cn_larc_end/support_library.json'
    path.parent.mkdir(parents=True)
    rows=[dict(index=i,branches=[dict(effects=[dict(kind='energy',op='add',value=v)])])
          for i,v in [(1,-10),(2,10)]]
    path.write_text(json.dumps(dict(events=[dict(story_id='123',support_card_id='10001',
                                               is_choice=True,options=rows)])))
    assert api.events.Events.handle_options(c,p)
    assert c.tap.call_args.args[1]==(310,830)
    c.page.assert_not_called()
    c.plan['deck']=[]
    assert not api.events.local_effects(c.assets,known,c.plan,2)


@pytest.mark.parametrize('known',[None,dict(story_id='3',options=['速度+5',''])])
def test_missing_effects_wait_three_frames(api,monkeypatch,tmp_path,known):
    c,p=event_case(api,monkeypatch,tmp_path,known)
    c.page.side_effect=[scene(api),scene(api),scene(api,('选项',302),('关闭',912)),p]
    monkeypatch.setattr(api.events,'_bar',lambda _:None)
    monkeypatch.setattr(api.events,'effects',lambda *_:['','耐力+15'])
    assert api.events.Events.handle_options(c,p)
    actions = [v.args[0] for v in c.tap.call_args_list]
    assert len(actions) == 3 and actions[:2] == ['event-effects', 'hide-effects']
    assert re.fullmatch(r'event-830-[a-f0-9]{6}', actions[2])
    assert c.tap.call_args.args[1] == (310, 830)
    assert api.events.rank_effect('纯剧情',3,70,[1]*5)==0


def test_event_stays_safe_without_dialog(api,monkeypatch,tmp_path):
    c,p=event_case(api,monkeypatch,tmp_path,None)
    c.page.return_value=scene(api)
    with pytest.raises(api.Hold):
        api.events.Events.handle_options(c,p)
    assert c.page.call_count==8 and c.tap.call_count==1


def test_delayed_hud_and_detail_return(api):
    p=NS(im=np.zeros((1280,720,3),np.uint8))
    c=NS(eyes=Mock(),dev=Mock(),log=Mock(),tap=Mock(),state={'turn':12},page=Mock(return_value=p),
         home_visible=lambda page: page is p)
    hud=dict(turn=12,vital=64,totals=[126,135,140])
    c.eyes.hud.side_effect=[dict(turn=None)]*5+[hud]
    assert api.training.Training.inspect_home(c,p)==(p,hud)
    assert c.page.call_count==5
    c.eyes.detail.return_value=[[3]*5]*3
    c.eyes.read.side_effect=[['','']]*3+[['养成','训练']]
    assert api.training.Training.read_detail(c,hud)==[[3]*5]*3
    assert c.tap.call_count==2 and c.eyes.read.call_count==4


@pytest.mark.parametrize('risk',[9,10])
def test_final_risk_still_applies_with_stat_noise(api,risk):
    row=dict(risk=risk,stats=[1,2,3,4,999],gain=[],color=2,level_gain=1,consults=1)
    c=NS(log=Mock(),tap=Mock(),plan={'max_risk':9},mark_action=Mock(),wait_preview=Mock(return_value=(None,row)))
    entry=dict(decision={'index':0,'action':'train'},board=dict(turn=5,stats=[1,2,3,4,9],cards=[],
               discipline_levels=[[8]*5 for _ in range(3)]),tabs=[row]*5)
    if risk>9:
        with pytest.raises(api.Hold):
            api.training.Training.execute_choice(c,entry,{'slot':0})
        c.tap.assert_not_called()
    else:
        api.training.Training.execute_choice(c,entry,{'slot':0})
        c.tap.assert_called_once()


@pytest.mark.parametrize('balance',[None,18,180])
def test_mid_return_uses_worker_receipt_once(api,tmp_path,balance):
    date=dict(year_index=1,month=9,half='first')
    pending=dict(phase='return',date=date,turn=16,key='run',race_day=False,learned=['007'],selected=1,remaining=180)
    state=dict(mid_pending=pending,key='run',turn=16)
    c=NS(log=Mock(root=tmp_path),state=state,save=state.update,calendar_date=lambda _:date,
         restored_menu=Mock(return_value=dict(skill_pt=balance)))
    worker=Mock()
    assert api.mid_skills.resume(c,None,worker=worker)
    assert not api.mid_skills.resume(c,None,worker=worker)
    assert state['mid_ledger']['owned_skill_ids']==['007']
    worker.assert_not_called()


def test_moved_series_uses_current_folder_and_rejects_wrong_key(api,tmp_path):
    base=tmp_path/'new'/'episode'
    serial='offline'
    log=api.Log(base)
    def open_series(resume):
        return api.series.PortraitSeries(log,serial,{},None,resume=resume)
    owner=open_series(False)
    state=dict(done=True,key='session',owner_plan_key=owner.key,endpoint=serial,final_page='home')
    log.save('state.json',state)
    owner.finish(owner._seal(base,state))
    row=log.load('series.json')
    row['career_batch']['runs'][0]['run_root']='old/path/episode'
    log.save('series.json',row)
    marker=log.load('complete.json')
    marker['output']='old/path/episode/complete.json'
    log.save('complete.json',marker)
    resumed=open_series(True)
    assert resumed.batch['runs'][0]['run_root']==str(base)
    assert resumed._receipt(base)['output']==str(base/'complete.json')
    log.save('complete.json',dict(marker,state_key='other'))
    with pytest.raises(ValueError):
        open_series(True)


def test_structured_trainee_effects_do_not_need_popup(api,monkeypatch,tmp_path):
    known=dict(story_id='501106513',usable_for_action=False,options=[
        dict(index=1,reference_effects=[['po','+20']],text_ja='A'),
        dict(index=2,reference_effects=[['gu','+20']],text_ja='B')])
    c,p=event_case(api,monkeypatch,tmp_path,known)
    c.policy.profile={'weights':[1,1,.5,1.5,1]}
    assert api.events.Events.handle_options(c,p)
    c.page.assert_not_called()
    c.tap.assert_called_once()
    assert c.tap.call_args.args[1]==(310,830)
    event=c.log.event.call_args.kwargs
    assert event['source']=='本地事件库' and event['visible_effects']==[]
    assert event['scores']==[10,30]
    assert event['local_effects']==['力量+20','毅力+20']


def test_unknown_code_or_count_mismatch_falls_back(api,tmp_path):
    event=dict(story_id='123',options=[dict(index=1,reference_effects=[['en','+20']]),
                                      dict(index=2,reference_effects=[['po','+20'],['unknown']])])
    assert api.events.local_effects(tmp_path,event,{},2)==[]
    assert api.events.local_effects(tmp_path,event,{},3)==[]
    event['options'][1]['reference_effects']=[['5s','+2'],['pt','+15']]
    assert api.events.local_effects(tmp_path,event,{},2)==[
        '体力+20','速度+2耐力+2力量+2毅力+2智力+2技能点数+15']
    event['options'][1]['index']=1
    assert api.events.local_effects(tmp_path,event,{},2)==[]


def test_duplicate_title_unresolved_without_deck(api,tmp_path):
    path=tmp_path/'cn_uaf_end/events.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(entries=[
        dict(name='重名事件',trainee_ids=[],support_ids=[str(i)],story_id=str(i),
             options=[dict(index=1),dict(index=2)]) for i in [1,2]])))
    p=scene(api,('重名事件',265))
    plan=dict(uma_id=110601)
    assert api.events.lookup(tmp_path/'uaf',p,plan,2) is None
    plan['deck']=[dict(card_id=1)]
    assert api.events.lookup(tmp_path/'uaf',p,plan,2)['story_id']=='1'


@pytest.mark.parametrize('scale', [1,2])
def test_return_light_effect_does_not_extend_option_hitbox(api,scale):
    from core.auto_trainer.event_options import detect_event_option_layout,event_option_rows_ready
    im=np.full((1280,720,3),64,np.uint8)
    for top in (681,793):
        im[top:top+73,26:694]=246
    # A narrow bright trail after closing the effects panel touches row 2.
    im[864:911,331:347]=250
    im=np.repeat(np.repeat(im,scale,0),scale,1)
    assert event_option_rows_ready(im)
    result=detect_event_option_layout(im)
    assert result['option_count']==2
    assert all(abs(y/scale-want)<=1 for (_,y),want in zip(result['ordered_points'], [717,829]))


def test_after_close_delayed_effect_panel_never_reclicks_or_picks_unrelated(api,monkeypatch,tmp_path):
    c,p=event_case(api,monkeypatch,tmp_path,None)
    modal=scene(api,('选项',322),('关闭',933))
    c.page.side_effect=[modal,modal,scene(api),p]
    monkeypatch.setattr(api.events,'_bar',lambda *_:None)
    monkeypatch.setattr(api.events,'effects',lambda *_:['体力-15','体力+10'])
    monkeypatch.setattr(api.events,'button_points',lambda candidate: [(360,717),(360,829)] if candidate is p else [])
    assert api.events.Events.handle_options(c,p)
    assert c.tap.call_count==3
    assert c.tap.call_args_list[0].args[0]=='event-effects'
    assert c.tap.call_args_list[1].args[0]=='hide-effects'
    assert c.tap.call_args_list[2].args[1]==(360,829)
    c.tap.reset_mock()
    other=scene(api, ('陌生标题',260),('不同甲',717),('不同乙',829),('选项效果',945))
    c.page.side_effect=[modal,other,other,other]
    monkeypatch.setattr(api.events,'button_points',lambda _: [(360,717),(360,829)])
    with pytest.raises(api.Hold,match='标题或选项变化'):
        api.events.Events.handle_options(c,p)
    assert c.tap.call_count==2



@pytest.mark.parametrize("title", ["我会注意转角处的！",""])
def test_relayout_after_slow_close_uses_new_option_centers(api,monkeypatch,tmp_path,title):
    c,p=event_case(api,monkeypatch,tmp_path,None)
    modal=scene(api,("选项",322),("关闭",933))
    fresh=scene(api,(title,260),("上",770),("下",894),("选项效果",992))
    c.page.side_effect=[scene(api)]*5+[modal]*6+[fresh]*3
    monkeypatch.setattr(api.events,"_bar",lambda *_:None)
    monkeypatch.setattr(api.events,"effects",lambda *_:["体力-15","体力+10"])
    monkeypatch.setattr(api.events,"button_points",lambda t: [(360,770),(360,894)] if t is fresh else [(360,710),(360,830)])
    assert api.events.Events.handle_options(c,p)
    # After five still-visible frames the existing close retry fires once.
    # Only the single final choice may target the newly measured centers.
    calls = c.tap.call_args_list
    assert len(calls)==4
    assert [c.args[0] for c in calls[:3]] == ['event-effects','hide-effects','hide-effects']
    assert [c.args[1] for c in calls[1:3]] == [(253,933),(253,933)]
    assert calls[-1].args[0].startswith('event-894-') and calls[-1].args[1]==(360,894)


def test_single_mid_animation_option_with_effects_button_waits_for_full_layout(api, monkeypatch, tmp_path):
    partial = scene(api, ('新年祈福', 260), ('蒙眼贴五官', 605), ('选项效果', 922))
    full = scene(api, ('新年祈福', 260), ('蒙眼贴五官', 605), ('冬泳', 717), ('新春登山', 828), ('选项效果', 922))
    c = NS(assets=tmp_path/'uaf', plan=dict(uma_id=106801, deck=[]),
           log=Mock(root=tmp_path/'events'), tap=Mock(), page=Mock(return_value=full),
           state={}, policy=NS(profile={}))
    c.save = c.state.update
    known_full = dict(story_id='501068102', name='新年祈福', options=['体力+30', '速度+5', '技能点数+35'])
    monkeypatch.setattr(api.events, 'lookup', lambda _a, page, _p, count: known_full if count == 3 else None)
    monkeypatch.setattr(api.events, 'vitality', lambda *_: (50, 100, None))
    monkeypatch.setattr(
        api.events, 'button_points',
        lambda page: [(360, 605), (360, 717), (365, 828)] if page is full else [(360, 605)],
    )
    assert api.events.Events.handle_options(c, partial)
    c.page.assert_called_once_with(.43)
    assert c.tap.call_count == 1
    assert c.tap.call_args.args[1] == (360, 605)


@pytest.mark.parametrize('partial_labels,partial_pts', [
    ([('蒙眼贴五官', 605), ('冬泳', 717)], [(360, 605), (360, 717)]),
    ([('冬泳', 717), ('新春登山', 828)], [(360, 717), (365, 828)]),
])
def test_return_from_effects_accepts_completed_option_layout_for_same_event(
    api, monkeypatch, tmp_path, partial_labels, partial_pts,
):
    partial = scene(api, ('新年祈福', 260), *partial_labels, ('选项效果', 922))
    modal = scene(api, ('选项', 322), ('关闭', 933))
    full = scene(api, ('新年祈福', 260), ('蒙眼贴五官', 605), ('冬泳', 717), ('新春登山', 828), ('选项效果', 922))
    c = NS(assets=tmp_path/'uaf', plan=dict(uma_id=106801, deck=[]),
           log=Mock(root=tmp_path/'events'), tap=Mock(), page=Mock(),
           state={}, policy=NS(profile={}))
    c.save = c.state.update
    c.page.side_effect = [modal, full]
    monkeypatch.setattr(api.events, 'lookup', lambda _a, _p, _pl, count: dict(story_id='9001', name='新年祈福') if count == 3 else dict(story_id='9001', name='新年祈福'))
    monkeypatch.setattr(api.events, 'local_effects', lambda *_: [])
    monkeypatch.setattr(api.events, 'universal_event_effects', lambda *_: ([], ''))
    monkeypatch.setattr(api.events, '_bar', lambda *_: None)
    # Use the actual New Year order and a settled bar. At 90/100 the
    # final Pt option exercises the newly revealed third button.
    monkeypatch.setattr(api.events, 'effects', lambda *_: ['体力+30', '速度+5 耐力+5 力量+5 毅力+5 智力+5', '技能点数+35'])
    monkeypatch.setattr(api.events, 'vitality', lambda *_: (90, 100, 0))
    monkeypatch.setattr(
        api.events, 'button_points',
        lambda page: [(360, 605), (360, 717), (365, 828)] if page is full else (partial_pts if page is partial else []),
    )
    assert api.events.Events.handle_options(c, partial)
    assert [call.args[0] for call in c.tap.call_args_list[:2]] == ['event-effects', 'hide-effects']
    assert c.tap.call_args_list[2].args[1] == (365, 828)
    cached = c.state.get('learned_events') or {}
    assert any(k.endswith(':3') for k in cached)


@pytest.mark.parametrize('returned_labels', [
    [('其他事件', 260), ('甲', 605), ('乙', 717), ('丙', 828)],
    [('新年祈福', 260), ('冬泳', 605), ('蒙眼贴五官', 717), ('新春登山', 828)],
])
def test_return_from_effects_expanded_layout_blocks_unrelated_or_reordered_event(
    api, monkeypatch, tmp_path, returned_labels,
):
    partial = scene(api, ('新年祈福', 260), ('蒙眼贴五官', 605), ('冬泳', 717), ('选项效果', 922))
    modal = scene(api, ('选项', 322), ('关闭', 933))
    other = scene(api, *returned_labels, ('选项效果', 922))
    c = NS(assets=tmp_path/'uaf', plan=dict(uma_id=106801, deck=[]),
           log=Mock(root=tmp_path/'events'), tap=Mock(), page=Mock(),
           state={}, policy=NS(profile={}))
    c.save = c.state.update
    c.page.side_effect = [modal, other, other, other]
    monkeypatch.setattr(api.events, 'lookup', lambda *_: None)
    monkeypatch.setattr(api.events, 'universal_event_effects', lambda *_: ([], ''))
    monkeypatch.setattr(api.events, '_bar', lambda *_: None)
    monkeypatch.setattr(api.events, 'effects', lambda *_: ['体力+5', '体力+5', '体力+40'])
    monkeypatch.setattr(api.events, 'vitality', lambda *_: (50, 100, None))
    monkeypatch.setattr(
        api.events, 'button_points',
        lambda page: [(360, 605), (360, 717), (365, 828)] if page is other else ([(360, 605), (360, 717)] if page is partial else []),
    )
    with pytest.raises(api.Hold, match='标题或选项变化'):
        api.events.Events.handle_options(c, partial)
    assert c.tap.call_count == 2


def test_return_from_effects_expanded_layout_enforces_acupuncture_and_forced(api, monkeypatch, tmp_path):
    partial = scene(api, ('', 260), ('变强', 420), ('变健康', 530), ('选项效果', 922))
    modal = scene(api, ('选项', 322), ('关闭', 933))
    full = scene(
        api, ('安心针灸师', 260),
        ('变强', 420), ('变健康', 530), ('变受欢迎', 640), ('变有干劲', 750), ('不扎了', 860),
        ('选项效果', 922),
    )
    c = NS(assets=tmp_path/'uaf', plan=dict(uma_id=106801, deck=[]),
           log=Mock(root=tmp_path/'events'), tap=Mock(), page=Mock(),
           state={}, policy=NS(profile={}))
    c.save = c.state.update
    c.page.side_effect = [modal, full]
    monkeypatch.setattr(api.events, 'lookup', lambda *_: None)
    monkeypatch.setattr(api.events, 'universal_event_effects', lambda *_: ([], ''))
    monkeypatch.setattr(api.events, '_bar', lambda *_: None)
    monkeypatch.setattr(api.events, 'effects', lambda *_: ['速度+20', '体力+40', '魅力+', '干劲+', '体力+10'])
    monkeypatch.setattr(api.events, 'vitality', lambda *_: (50, 100, None))
    monkeypatch.setattr(
        api.events, 'button_points',
        lambda page: [(360, 420), (360, 530), (360, 640), (360, 750), (360, 860)] if page is full else (
            [(360, 420), (360, 530)] if page is partial else []
        ),
    )
    assert api.events.Events.handle_options(c, partial)
    assert [call.args[0] for call in c.tap.call_args_list[:2]] == ['event-effects', 'hide-effects']
    assert c.tap.call_args_list[2].args[1] == (360, 860)


@pytest.mark.parametrize('case', [
    'second_open', 'both_missed', 'race', 'wrong_turn', 'wrong_totals', 'missing_button',
    'occluded', 'popup', 'only_one_frame', 'partial_sheet', 'pending', 'paused', 'late_sheet',
])
def test_detail_only_reopens_on_two_bound_home_frames(api, case):
    home = np.zeros((1280, 720, 3), np.uint8)
    home[311:343, 148:182] = 245
    if case == 'occluded':
        home[:] = 0
    tray = home.copy()
    unknown = np.zeros_like(home)
    tokens = [('养成', 44, 19), ('训练', 358, 1017), ('技能', 604, 1017), ('比赛', 605, 1158)]
    if case != 'missing_button':
        tokens.append(('项目', 78, 326))
    if case == 'popup':
        tokens.append(('购买', 333, 441))
    scan = {'tokens': [dict(text=t, confidence=.99, bbox=[x-5,y-5,x+5,y+5]) for t,x,y in tokens]}
    expected = dict(turn=49, race_day=False, totals=[20, 25, 30], vital=92)
    fresh = dict(expected)
    if case == 'wrong_turn':
        fresh['turn'] += 1
    if case == 'wrong_totals':
        fresh['totals'] = [20, 25, 31]
    if case == 'race':
        fresh['race_day'] = True
    levels = [[4]*5, [5]*5, [6]*5]
    reads = [home] * 7
    if case == 'only_one_frame':
        reads[5] = unknown
    if case == 'partial_sheet':
        reads[0] = tray
    if case == 'late_sheet':
        reads[6] = tray
    if case == 'second_open':
        reads += [tray, home]
    elif case == 'late_sheet':
        reads += [home]
    else:
        reads += [home] * 7
    pilot = api.training.Training()
    pilot.state = dict(turn=49, pending={'turn':49} if case == 'pending' else None)
    pilot.log = Mock()
    pilot.tap = Mock()
    pilot.eyes = Mock()
    pilot.eyes.hud.return_value = fresh
    pilot.eyes.scan.return_value = scan
    pilot.eyes.detail.side_effect = lambda im, _: (
        ([levels[0], None, None] if case=='partial_sheet' else levels) if im is tray else None)
    pilot.eyes.read.return_value = ['养成', '训练']
    pilot.dev = NS(capture=Mock(side_effect=reads))
    if case == 'paused':
        pilot.log.check.side_effect = api.training.Halt('已按要求暂停')
    if case in ('second_open','late_sheet'):
        assert pilot.read_detail(expected) == levels
    else:
        with pytest.raises(api.Hold) as err:
            pilot.read_detail(expected)
        if case == 'paused':
            assert '已按要求暂停' in str(err.value)
        if case == 'partial_sheet':
            assert '不推测' in str(err.value)
    opened = 2 if case in ('second_open', 'both_missed') else 1
    closed = 1 if case in ('second_open', 'late_sheet') else 0
    assert [a.args[0] for a in pilot.tap.call_args_list] == ['discipline-details']*opened + ['detail-back']*closed
    assert pilot.dev.capture.call_count <= 14


@pytest.mark.parametrize('colors,remaining,reason', [
    (['blue', 'blue', None, 'yellow', 'blue'], 1, '未读全'),
    (['red', 'blue', 'blue', 'yellow', 'blue'], 1, '目标配色不符'),
    (['blue', 'blue', 'blue', 'yellow', 'blue'], 2, '剩余次数不符'),
])
def test_consult_failure_distinguishes_incomplete_color_and_bad_count(api, monkeypatch, colors, remaining, reason):
    pilot = api.training.Training()
    state = dict(turn=48, conversion=dict(turn=48, count=2, cost=1))
    pilot.state = state.copy()
    pilot.tap = Mock()
    pilot.dev = NS(capture=Mock(return_value=object()))
    pilot.eyes = Mock()
    pilot.wait_preview = Mock(return_value=(object(),dict(colors=colors,consults=remaining)))
    monkeypatch.setattr(api.training, 'selected_slot', lambda *args: 0)
    with pytest.raises(api.Hold, match=reason):
        pilot._wait_consult_result(48, ['blue','blue','blue','yellow','blue'], 2)
    assert pilot.state == state
    pilot.tap.assert_not_called()


def test_reward_text_supports_verified_positive_status_and_heal_only(api, tmp_path):
    event = dict(story_id='830142002', options=[
        dict(index=1, reference_effects=[['st','+10'],['po','+10'],['gu','+10'],['se',None,10],['bo','+5',1076]]),
        dict(index=2, reference_effects=[['sp','+15'],['in','+15'],['se',None,9],['bo','+5',1076]]),
        dict(index=3, reference_effects=[['en','+20'],['mo','+1'],['he'],['bo','+5',1076]]),
    ])
    out = api.events.local_effects(tmp_path, event, {}, 3)
    assert len(out) == 3
    assert '练习上手○' in out[0]
    assert '注目株○' in out[1]
    assert '清除负面状态' in out[2]
    bad = dict(story_id='999', options=[
        dict(index=1, reference_effects=[['se', None, 99]]),
        dict(index=2, reference_effects=[['en', '+10']]),
    ])
    assert api.events.local_effects(tmp_path, bad, {}, 2) == []


def test_effects_popup_waits_for_fade_in_without_extra_taps(api, monkeypatch, tmp_path):
    known = None
    c, p = event_case(api, monkeypatch, tmp_path, known)
    c.plan = dict(uma_id=106701, event_choices={})
    fading = scene(api, ('选项', 322), ('关闭', 919))
    settled = scene(api, ('选项', 322), ('关闭', 919))
    c.page.side_effect = [fading, settled, p]
    monkeypatch.setattr(api.events, 'button_points', lambda page: [(360,717),(360,829)] if page is p else [])
    monkeypatch.setattr(api.events, '_bar', lambda *_: None)
    monkeypatch.setattr(api.events, 'vitality', lambda *_: (90, 100, 0))
    monkeypatch.setattr(api.events, 'effects', lambda page, *_: ['耐力+10'] if page is fading else ['耐力+10','力量+10'])
    assert api.events.Events.handle_options(c, p)
    assert [call.args[0] for call in c.tap.call_args_list[:2]] == ['event-effects', 'hide-effects']


def test_consult_waits_for_delayed_popup_and_blurred_training_frame(api, monkeypatch):
    pilot = api.training.Training()
    pilot.state = dict(turn=77, conversion=dict(turn=77, count=2, cost=1))
    pilot.tap = Mock()
    pilot.save = Mock()
    pilot.log = Mock()
    blurred = api.Page(object(), dict(tokens=[
        dict(text='调练', bbox=[10, 18, 100, 26], confidence=.99),
        dict(text='特技弓箭', bbox=[95, 240, 285, 260], confidence=.99),
        dict(text='决定', bbox=[570, 1126, 650, 1142], confidence=.99),
    ]))
    popup = scene(api, ('已更换竞技训练项目', 485))
    clear = scene(api, ('训练', 22))
    popup.im, clear.im = object(), object()
    frames = [blurred, blurred, popup, blurred, blurred, blurred, blurred, clear]
    seen = []
    pilot.dev = NS(capture=lambda wait: (seen.append(wait), frames[min(len(seen)-1, len(frames)-1)].im)[1])
    pilot.eyes = NS(
        scan=lambda im: next(f.info for f in (blurred, popup, clear) if f.im is im),
        read=lambda im, boxes: ['特技弓箭'] if len(boxes) == 1 else ['', '', '', '', '决定'],
    )
    tab = dict(colors=['yellow','blue','yellow','blue','yellow'], consults=1)
    pilot.wait_preview = Mock(return_value=(clear.im, tab))
    monkeypatch.setattr(api.training, 'selected_slot', lambda eyes, im: 4 if im is clear.im else None)
    assert pilot._wait_consult_result(77, tab['colors'], 2) == tab
    assert [c.args[0] for c in pilot.tap.call_args_list] == ['consult-result']
    assert len(seen) >= 8
