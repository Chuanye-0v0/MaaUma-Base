"""Offline UAF option selection using a synthetic, structurally valid card graph."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.screen import Page
from core.skill_knowledge import SkillKnowledgeLibrary
from core.support_card_knowledge import SupportCardKnowledgeLibrary
from core.uaf_cn import events, event_routes


FUTURE, DIRECT, UPPER = 'cn:先学', 'cn-db:202801', 'cn:上位'


def option(i, transition, skill=None):
    hints = [dict(operation='hint', skill_id=skill)] if skill else []
    branch = dict(branch_id=str(i), skills=hints, probability=1)
    return dict(index=i, option_id=str(i), texts={}, chain_transition=transition, branches=[branch])


@pytest.fixture
def graph(monkeypatch):
    skills = SkillKnowledgeLibrary(dict(schema_version='uma.cn_larc_skill_library.v1', skills=[
        dict(skill_id=key, db_id=code, name_zh_cn=key, rarity='gold',
             relations={'supersedes':[FUTURE]} if key == UPPER else {})
        for key, code in [(FUTURE,'200331'), (DIRECT,'202801'), (UPPER,'202711')]]))
    def event(sid, options, follow):
        return dict(event_id=sid, story_id=sid, support_card_id='31000', titles={'zh_cn':'样例'},
                    stage=1, chain_id=None, next_event_ids=follow, is_choice=True, options=options)
    first = event('123', [option(1,'continue'), option(2,'end',DIRECT)], ['456'])
    last = event('456', [option(1,'complete',FUTURE)], [])
    library = SupportCardKnowledgeLibrary(dict(schema_version='uma.support_knowledge.v1',
        cards=[dict(card_id='31000')], events=[first,last], chains=[]), skills=skills)
    monkeypatch.setattr(event_routes, 'skill_library', lambda:skills)
    monkeypatch.setattr(event_routes, '_support_library', lambda:library)
    return library


def row(index,*effects):
    return dict(index=index,reference_effects=list(effects),skill_ids=[str(r[2]) for r in effects if r[0]=='sk'])


def pick(monkeypatch, *, turn=54, targets=(FUTURE,DIRECT), ignored=(), deck=(1,2,3,4,5,31000),
         owner=('31000',), hp=100, protect=True, threshold='senior_4_second', forced=None,
         sid='123', options=None, title='分支测试', **changes):
    event=dict(story_id=sid,name=title,support_ids=list(owner),
               options=options or [row(1,['sp','+5']),row(2,['sk','+1',202801],['ee'])])
    prefs=dict(target_skills=targets, ignored_skills=ignored, prioritize_target_routes=protect,
               target_skill_break_chain_from=threshold)
    plan=dict(mode='regular',event_skill_preferences=prefs,event_choices={sid:forced} if forced else {})
    state=dict(turn=turn,locked_deck=[dict(card_id=k) for k in deck],**changes)
    log=Mock(root=Path('this-run'))
    host=SimpleNamespace(assets=BACKEND/'data/uaf',plan=plan,state=state,policy=SimpleNamespace(profile={}),
                         log=log,tap=Mock(),save=Mock())
    page=Page(None,dict(tokens=[dict(text=t,bbox=[145,y-10,450,y+10],confidence=.99)
              for t,y in ((title,260),('上',750),('下',865),('选项效果',945))]))
    monkeypatch.setattr(events,'lookup',lambda *_:event)
    monkeypatch.setattr(events,'button_points',lambda *_:[(360,750),(360,865)])
    monkeypatch.setattr(events,'vitality',lambda *_:(hp,100,0))
    assert events.Events.handle_options(host,page)
    host.tap.assert_called_once()
    return log.event.call_args.kwargs


@pytest.mark.parametrize('settings,expected',[
    ({},1), ({'targets':(DIRECT,FUTURE)},2), ({'targets':(DIRECT,)},2),
    ({'turn':55},2), ({'turn':55,'threshold':'off'},1), ({'threshold':'always'},2),
    ({'protect':False,'targets':(DIRECT,)},1), ({'targets':()},1),
    ({'forced':1,'turn':55},1), ({'title':'追加的自主训练','hp':50},2),
    ({'sid':'809044004','turn':55},1),
])
def test_route_order_break_day_and_special_precedence(graph,monkeypatch,settings,expected):
    choice=pick(monkeypatch,**settings)
    assert choice['chosen']==expected
    if not settings:
        assert choice['skill_route'][0]['retained']==[FUTURE]
        assert '保留目标技能路线' in choice['source']
    if settings.get('forced') or settings.get('targets')==():
        assert 'skill_route' not in choice


@pytest.mark.parametrize('settings',[
    {'deck':()}, {'deck':(1,2,3,4,5,6)}, {'deck':(1,1,2,3,4,31000)},
    {'owner':('5','31000')}, {'check_active_deck':'history'}, {'observed_only':True}, {'checked_deck':False},
])
def test_no_unverified_chain_priority(graph,monkeypatch,settings):
    choice=pick(monkeypatch,targets=(DIRECT,),**settings)
    assert choice['chosen']==1 and '保留目标技能路线' not in choice['source']


def test_only_current_run_receipt_covers_lower(graph,monkeypatch):
    ledger=dict(run_session_id='this-run',owned_skill_ids=[UPPER,'not-in-library'])
    assert pick(monkeypatch,mid_ledger=ledger)['chosen']==2
    ledger['run_session_id']='different-run'
    assert pick(monkeypatch,mid_ledger=ledger)['chosen']==1
    assert pick(monkeypatch,mid_pending=ledger)['chosen']==1


def test_only_guaranteed_direct_hint_can_break_early_chain_late(graph,monkeypatch):
    options=[row(1,['sp','+1']),row(2,['sk','+1',202801],['di'],['no'])]
    assert pick(monkeypatch,turn=55,options=options)['chosen']==1
    graph.events['123']['options'][0]['chain_transition']='outcome_dependent'
    assert pick(monkeypatch)['chosen']==2


def test_usable_heal_and_late_target(graph,monkeypatch):
    options=[row(1,['en','+5']),row(2,['sk','+1',202801])]
    assert pick(monkeypatch,targets=(DIRECT,),hp=90,options=options)['chosen']==1
    assert pick(monkeypatch,targets=(DIRECT,),hp=100,options=options)['chosen']==2
    assert pick(monkeypatch,targets=(DIRECT,),hp=90,options=options,turn=55)['chosen']==2


def test_multibranch_hint_weighting_is_per_skill_and_per_branch(graph,monkeypatch):
    options=[row(1,['sp','+9']),row(2,['sk','+1',202801],['sk','+3',200331],['di'],['no'])]
    result=pick(monkeypatch,targets=(DIRECT,),ignored=(FUTURE,),options=options,protect=False)
    assert result['scores']==[9.,3.] and result['chosen']==1


def test_unavailable_or_duplicate_graph_never_forces_a_route(graph,monkeypatch):
    graph.by_story['123'].append(graph.events['123'])
    assert pick(monkeypatch,targets=(DIRECT,))['chosen']==1
    def missing():
        raise FileNotFoundError()
    monkeypatch.setattr(event_routes,'_support_library',missing)
    assert pick(monkeypatch,targets=(DIRECT,))['chosen']==1


def test_gold_modifier_does_not_reinstate_ignored_skill(graph,monkeypatch):
    opts=[row(1,['sp','+6']),row(2,['sk','+1',200331])]
    normal=pick(monkeypatch,sid='830161003',options=opts,targets=())
    assert normal['scores']==[6.,8.5] and normal['chosen']==2
    ignored=pick(monkeypatch,sid='830161003',options=opts,targets=(),ignored=(FUTURE,))
    assert ignored['scores']==[6.,0.] and ignored['chosen']==1


def test_independent_hint_route_requires_locked_card_and_unbroken_chain(graph):
    event=dict(story_id='123',support_ids=['31000'])
    state=dict(locked_deck=[dict(card_id=k) for k in (1,2,3,4,5,31000)])
    graph.by_skill[FUTURE].append(dict(support_card_id='2',event_id='alt'))
    graph.events['alt']=dict(event_id='alt',chain_id='second',is_choice=False,
                             options=[option(1,'complete',FUTURE)])
    graph.events['early']=dict(options=[option(1,'continue')])
    graph.chains['second']=dict(kind='continuous',card_id='2',event_ids=['early','alt'])
    def alternatives():
        return event_routes._other_card_hints(event,state,{FUTURE,DIRECT})
    assert alternatives()=={FUTURE}
    advice=dict(protect=True,targets=[FUTURE,DIRECT],late=False,alternate=alternatives(),
                rows=[dict(direct=[DIRECT],retained=[DIRECT]),dict(direct=[FUTURE],retained=[FUTURE])])
    assert event_routes.preferred_options(advice,[0,1],['速度+10','体力+10'],60,100)==[0]
    state['observed_only']=True
    assert not alternatives()
    state['observed_only']=False
    graph.events['early']['options'].append(option(2,'end'))
    assert not alternatives()


def test_invalid_or_unaligned_events_keep_ordinary_scoring(graph):
    prefs=dict(target_skills=[DIRECT])
    for event in (None,{},dict(story_id='1',options=[row(2,['sk','+1',202801]),row(1)]),
                  dict(story_id='1',options=[row(1,['sk','+1',999999]),row(2)]),
                  dict(story_id='1',options=[row(1,['sk','+3',202801]),row(2)])):
        assert event_routes.route_advice(event,['启发等级+1','速度+5'],prefs,{},'run') is None
