"""Role-specific routing. No desktop process, emulator, service or live inputs."""
import json
from pathlib import Path
import sys

import pytest
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from core.uaf_cn.assets import load_strategy, resolve_strategy_spec
from core.uaf_cn.plan import compile_request
from core.uaf_cn.policy import Policy


def example(tmp_path,role,sid):
    for key,items in [('roster',[dict(card_id=103202,name='测试',outfit='默认',stat_bonus=[8,0,8,0,14])]),
                      ('goals',[dict(card_id=103202,goals=[dict(type='debut',turn=11)])]),
                      ('supports',[])]:
        (tmp_path/(key+'.json')).write_text(json.dumps({'entries':items}),encoding='utf8')
    return dict(schema="maauma.uaf.request.v1",mode=role,strategy_id=sid,
                character_id="103202",races=[],finish="skip",
                race_retry=dict(enabled=True,max_clock_uses=1,rules={'debut':'clock','goal':'free'}))


@pytest.mark.parametrize("role,sid,version,variant,default",[
    ('parent','uaf.r5.gauge_ue','R5','GaugeUE',28),
    ('parent','uaf.r5.gauge_ue_1link','R5-L','GaugeUE',28),
    ('parent','uaf.r6.gauge_ue','R6','GaugeUE',28),
    ('parent','uaf.r61.gauge_ue','R6.1','GaugeUE',28),
    ('parent','uaf.r65.gauge_ue','R6.5','GaugeUE',28),
    ('regular','uaf.r5.reserve','R5','Reserve',28),
    ('parent','uaf.r3.gauge_ue','R3','GaugeUE',28),
    ('regular','uaf.r3.reserve','R3','Reserve',28),
    ('parent','uaf.w2.parent','W2-Parent',None,9),
    ('regular','uaf.w2.regular','W2',None,28),
])
def test_real_catalog_contract_and_new_request(tmp_path,role,sid,version,variant,default):
    req=example(tmp_path,role,sid)
    plan=compile_request(req,reference=tmp_path)
    engine,entry,digest=load_strategy(role,sid)
    assert plan['strategy_id']==sid and plan['strategy']==entry['name']==version
    if variant: assert plan['variant']==entry['variant']==variant
    assert plan['max_risk']==default
    assert plan['race_retry']['rules']['g1']=='off'
    req['race_retry']['rules']['debut']='off'
    assert plan['race_retry']['rules']['debut']=='clock'
    strict=compile_request(dict(req,max_risk=10,dynamic_risk=False),reference=tmp_path)
    assert strict['max_risk']==10
    if version in ('R5','R5-L','R6','R6.1','R6.5'):
        expected = {
            'R6': 'UAF-R6-Parent-Lab-20261227',
            'R6.1': 'UAF-R6.1-Parent-Lab-20261227',
            'R6.5': 'UAF-R6.5-Parent-Lab-20261228',
        }.get(version, 'UAF-'+version+'-20261226')
        assert engine.VERSION==plan['strategy_version']==entry['version']==expected
        assert digest==entry['tree_sha256'] and strict['dynamic_risk'] is False
        assert engine.__name__.split('.')[-1]==entry['module']
        for k,v in [('strategy','R3'),('variant','Vote'),('strategy_version','wrong')]:
            with pytest.raises(ValueError):
                Policy(tmp_path,dict(plan,**{k:v}))
    else:
        assert 'strategy_version' not in plan and 'dynamic_risk' not in plan
    wrong='regular' if role=='parent' else 'parent'
    with pytest.raises(ValueError):resolve_strategy_spec(wrong,sid)
    with pytest.raises(ValueError):load_strategy(wrong,sid)


@pytest.mark.parametrize('sid,registry', [
    ('uaf.r5.gauge_ue', 'LOCAL_R5_STRATEGIES'),
    ('uaf.r6.gauge_ue', 'LOCAL_R6_STRATEGIES'),
    ('uaf.r61.gauge_ue', 'LOCAL_R6_STRATEGIES'),
    ('uaf.r65.gauge_ue', 'LOCAL_R6_STRATEGIES'),
])
def test_invalid_snapshot_never_falls_back_to_another_strategy(monkeypatch,sid,registry):
    from core.uaf_cn import assets
    monkeypatch.setitem(getattr(assets,registry)[sid], "tree_sha256", "0" * 64)
    with pytest.raises(ValueError, match="版本混用"):
        load_strategy("parent", sid)
    assert load_strategy("parent", "uaf.r3.gauge_ue")[1]["name"] == "R3"


@pytest.mark.parametrize('sid,module,version', [
    ('uaf.r6.gauge_ue', 'uaf_r6_parent', 'UAF-R6-Parent-Lab-20261227'),
    ('uaf.r61.gauge_ue', 'uaf_r61_parent', 'UAF-R6.1-Parent-Lab-20261227'),
    ('uaf.r65.gauge_ue', 'uaf_r65_parent', 'UAF-R6.5-Parent-Lab-20261228'),
])
def test_r6_parent_uses_current_legal_menu_and_reports_actual_version(tmp_path, sid, module, version):
    from shutil import copyfile
    from core.uaf_cn.assets import DATA

    reference = tmp_path / 'cn_uaf_end'
    reference.mkdir()
    assets = tmp_path / 'uaf'
    assets.mkdir()
    for filename in ('training.json', 'cardDB.json'):
        copyfile(DATA / filename, assets / filename)
    request = example(reference, 'parent', sid)
    plan = compile_request(request, reference=reference)
    policy = Policy(assets, plan)
    colors = ['blue', 'red', 'yellow', 'blue', 'red']
    trainings = [dict(color=color, selected_level=1, level_gain=4, failure_rate=0,
                      gains=[12 if j == i else 0 for j in range(5)] + [4])
                 for i, color in enumerate(colors)]
    cards = [dict(card_id=cid, limit_break=4, trainings=[i % 5], hint=False)
             for i, cid in enumerate([30028, 30016, 30154, 30005, 30141, 30188])]
    board = dict(turn=0, uma_id=plan['uma_id'], goal_turns=plan['goals'], cards=cards,
                 stats=[120]*5, skill_pt=100, vital=95, max_vital=100, mood=3,
                 bad_skin=False, race_streak=0, last_action=None, trainings=trainings,
                 ryoka_unlocked=False, ryoka_outings_completed=0, estimated_fields={},
                 heat_remaining=[0]*3, discipline_levels=[[1]*5 for _ in range(3)],
                 consultation_remaining=3, legal_controls=dict(
                     train=[True]*5, consultation=True, rest=True, outing=False,
                     race=False, infirmary=False))
    menu = policy.current_menu(board, ())
    decision = policy.decide(board)
    pick = decision['index']
    assert 0 <= pick <= 50 and menu['mask'][pick] and pick in decision['legal']
    assert decision['action'] == menu['actions'][pick] == decision['scores']['action']
    assert decision['strategy_id'] == sid
    assert decision['strategy_module'] == module
    assert decision['strategy_version'] == policy.snapshot()['strategy_version'] == version
    assert decision['variant'] == 'GaugeUE' and decision['scores']['role'] == 'parent'
    assert decision['risk_limit'] == 28 and decision['dynamic_risk'] is True
    assert decision['sha256'] == policy.digest
    with pytest.raises(ValueError, match='已排赛日'):
        policy.decide(dict(board, turn=11))
    strict = Policy(assets, dict(plan, max_risk=10, dynamic_risk=False))
    high_risk = [dict(item, failure_rate=11) for item in trainings]
    fallback = strict.decide(dict(board, trainings=high_risk))
    assert fallback['index'] == 50 and fallback['action'] == 'rest'
    assert fallback['risk_limit'] == 10 and fallback['dynamic_risk'] is False


def test_uaf_follow_terminal_freezes_only_active_tiers_and_exclusions(tmp_path,monkeypatch):
    from core.uaf_cn import event_routes
    from core.career_runtime.screen import Hold

    class Skills:
        def get(self,key):
            if key in ('cn:专注力','cn:抢先','cn:弯道恢复○','cn-db:202801'):
                return {'skill_id':key}
            if key=='抢占先机':
                return {'skill_id':'cn-db:202801'}
            raise ValueError('skill_identity_unknown')

    monkeypatch.setattr(event_routes,'skill_library',Skills)
    req=example(tmp_path,'parent','uaf.w2.parent')
    req['event_choices']={'809001004':2}
    binding=dict(id='e',name='测试',through=2,
                 tiers=[dict(skills=['cn:专注力','cn:抢先']),dict(skills=['cn:专注力','抢占先机']),
                        dict(skills=['cn:弯道恢复○'])],avoid=['cn:抢先'])
    req.update(finish='list',skill_list=binding)
    plan=compile_request(req,reference=tmp_path)
    assert plan['max_risk']==9
    assert plan['event_choices']==req['event_choices']
    assert plan['event_skill_preferences']==dict(mode='auto',target_skills=['cn:专注力','cn-db:202801'],
        ignored_skills=['cn:抢先'],prioritize_target_routes=True,target_skill_break_chain_from='senior_4_second')
    # Event hints must never widen purchase or enable a disabled list.
    assert plan['skill_list']['through']==2 and plan['skill_list']['avoid']==['cn:抢先']
    assert 'event_skill_preferences' not in compile_request(dict(req,finish='manual'),reference=tmp_path)
    req['event_skill_preferences']=dict(mode='auto',prioritize_target_routes=False,
                                        target_skill_break_chain_from='off',target_skills=['cn:弯道恢复○'])
    auto=compile_request(req,reference=tmp_path)['event_skill_preferences']
    assert auto['target_skills']==plan['event_skill_preferences']['target_skills']
    assert not auto['prioritize_target_routes'] and auto['target_skill_break_chain_from']=='off'
    for mode in ('list','custom'):
        req['event_skill_preferences']=dict(mode=mode,target_skills=[],ignored_skills=[])
        assert 'event_skill_preferences' not in compile_request(req,reference=tmp_path)
        req['event_skill_preferences'].update(target_skills=['cn:弯道恢复○'],ignored_skills=['cn:专注力'])
        other=compile_request(req,reference=tmp_path)
        assert other['event_skill_preferences']['target_skills']==['cn:弯道恢复○']
        assert other['event_skill_preferences']['ignored_skills']==['cn:专注力']
        assert other['skill_list']==plan['skill_list']
    binding['tiers'][0]['skills'].clear()
    assert plan['event_skill_preferences']['target_skills'][0]=='cn:专注力'
    for invalid in (None,[],dict(mode='invalid'),dict(mode='list',ignored_skills='bad'),
                    dict(mode='auto',prioritize_target_routes=1),dict(mode='auto',unknown=1),
                    dict(mode='custom',target_skills=['cn:不存在']),
                    dict(mode='custom',target_skills=['抢占先机'],ignored_skills=['cn-db:202801']),
                    dict(mode='custom',target_skills=['cn:抢先'],target_skill_break_chain_from='senior_13_first')):
        with pytest.raises(Hold):
            compile_request(dict(req,event_skill_preferences=invalid),reference=tmp_path)


def test_uaf_skill_validation_does_not_change_arc_catalog(monkeypatch):
    from core.auto_trainer import larc_event_library as arc
    from core.uaf_cn import event_routes
    from types import SimpleNamespace
    def resolve(k):
        if k=='cn-db:202801':return dict(skill_id=k)
        raise ValueError('skill_identity_unknown')
    def missing(k):
        raise ValueError('skill_identity_unknown')
    monkeypatch.setattr(event_routes,'skill_library',lambda:SimpleNamespace(get=resolve))
    monkeypatch.setattr(arc,'default_library',lambda:SimpleNamespace(skills=SimpleNamespace(get=missing)))
    saved=dict(target_skills=['cn-db:202801'],manual_choices={'809001004':1})
    assert arc.normalize_preferences(saved,scenario_id='uaf')['target_skills']==['cn-db:202801']
    with pytest.raises(ValueError):
        arc.normalize_preferences(saved)


def test_r65_respects_terminal_ue_opt_in_and_locked_strategy(tmp_path):
    request = example(tmp_path, 'parent', 'uaf.r65.gauge_ue')
    request.update(finish='list', skill_list=dict(id='example', name='测试', skill_ids=['1001']))
    assert not compile_request(request, reference=tmp_path).get('uaf_parent_ue_finish')
    request['uaf_parent_ue_finish'] = True
    plan = compile_request(request, reference=tmp_path)
    assert plan['uaf_parent_ue_finish'] is True
    assert not compile_request(dict(request, spend_down=False), reference=tmp_path).get('uaf_parent_ue_finish')
    assert not compile_request(dict(request, finish='skip'), reference=tmp_path).get('uaf_parent_ue_finish')
    assert load_strategy('parent', plan['strategy_id'])[2] == (
        '7f7361c937a4e33de5183adb3047970edb4309165d31c3d0af1c5fe753ffafc7')


_SKY='umaassistant:5233e628df42a299'
_BASE_SKY='umaassistant:3d3d233f6cac8434'
_STORY='501020715'


@pytest.fixture
def personal_choice(tmp_path):
    reference=tmp_path/'cn_uaf_end'
    reference.mkdir()
    request=example(reference,'regular','uaf.n1l.reserve')
    request.update(character_id='102002',event_choices={'830161003':2,'830157003':2,'830173001':1,'830173002':1},
                   personal_event_choices={_SKY:2})
    outfits={'102001':'あおぐもサミング','102002':'ソワレ・ド・シャトン'}
    cards=[dict(card_id=cid,character_id='1020',name='青云天空',name_ja='セイウンスカイ',
                outfit=outfit,outfit_ja=outfit,stat_bonus=[10,0,0,0,20]) for cid,outfit in outfits.items()]
    for name,rows in [('roster',cards),('goals',[dict(card_id=k,goals=[dict(type='debut',turn=11)]) for k in outfits])]:
        (reference/(name+'.json')).write_text(json.dumps(dict(entries=rows)),encoding='utf8')
    folder=tmp_path/'event_knowledge'
    folder.mkdir()
    personal=folder/'umaassistant_personal_v1.json'
    base=dict(source_id=_SKY,owner_type='character',owner_name_ja='セイウンスカイ（ソワレ．ド．シャトン）',
              titles=dict(ja='追加の自主トレ',zh_cn='追加的自主训练'),options=[dict(index=1),dict(index=2)],
              cn_title_alignment=dict(candidate_story_ids=['501001715',_STORY,'501020733','501020744']))
    sources=[base,dict(base,source_id=_BASE_SKY,owner_name_ja='セイウンスカイ（あおぐもサミング）')]
    actual=dict(story_id=_STORY,name='追加的自主训练',character_ids=['1020'],trainee_ids=[],support_ids=[],options=[])
    rows=[actual,dict(actual,story_id='501001715',character_ids=['1001']),
          dict(actual,story_id='501020733',trainee_ids=['102001']),
          dict(actual,story_id='501020744',support_ids=['10104'])]
    def run():
        personal.write_text(json.dumps(dict(events=sources)),encoding='utf8')
        (reference/'events.json').write_text(json.dumps(dict(entries=rows)),encoding='utf8')
        return compile_request(request,reference)
    return request,sources,rows,run


@pytest.mark.parametrize('case', ['verified', 'one_story', 'duplicate_story', 'other_outfit', 'other_name',
                                  'wrong_title', 'wrong_count', 'support_story', 'ambiguous_id'])
def test_outfit_name_change_needs_multiple_independent_stories(personal_choice,case):
    request,sources,rows,run=personal_choice
    owner='セイウンスカイ（旧版衣装名）'
    if case=='other_name':
        owner='別のウマ娘（旧版衣装名）'
    sources[0]['owner_name_ja']=owner
    for n in range(1 if case=='one_story' else 2):
        story=str(521100000+n)
        title='限定イベント'+str(n)
        src=dict(owner_name_ja=owner,owner_type='character',titles=dict(ja=title),
                 options=[dict(index=1)],cn_title_alignment=dict(candidate_story_ids=[story]))
        row=dict(story_id=story,source='cn',character_ids=['1020'],trainee_ids=['102002'],
                 name_ja=title,options=[dict(index=1)])
        if n==1:
            if case=='duplicate_story':src=sources[-1]
            if case=='other_outfit':row['trainee_ids']=['102001']
            if case=='wrong_title':row['name_ja']='別の物語'
            if case=='wrong_count':row['options'].append(dict(index=2))
            if case=='support_story':row['support_ids']=['30157']
            if case=='ambiguous_id':src['cn_title_alignment']['candidate_story_ids'].append('500000001')
        rows.append(row)
        sources.append(src)
    result=run()
    if case=='verified':
        assert result['event_choices'][_STORY]==2
        request['character_id']='102001'
        assert _STORY not in run()['event_choices']
    else:
        assert _STORY not in result['event_choices']
        assert result['event_choice_warnings']


@pytest.mark.parametrize('case',['verified','foreign','wrong_title','reverse','other_family','multiple','cn','disabled'])
def test_regional_fallback_is_only_for_verified_training_order(personal_choice,tmp_path,case):
    from core.uaf_cn import events
    from core.career_runtime.screen import Page
    request,sources,rows,run=personal_choice
    folder=tmp_path/'cn_uaf_end'
    roster=json.loads((folder/'roster.json').read_bytes())
    roster['entries'][1]['source']='cn' if case=='cn' else 'tw'
    (folder/'roster.json').write_text(json.dumps(roster),encoding='utf8')
    sources[0]['cn_title_alignment']['candidate_story_ids']=['501001715']
    # An unrelated support with the same title is a deliberately ambiguous
    # sample in the original fixture, not part of a clean regional match.
    rows[3]['name']='独立的支援事件'
    sources[0]['options']=[dict(index=1,effect_text='体力-5 直前のトレーニング ステータス+5 NPCの絆ゲージ+5'),
                           dict(index=2,effect_text='体力+5')]
    rows[0].update(source='tw',name='額外的自主訓練',name_ja='追加の自主トレ',aliases=[])
    if case=='foreign':rows[0]['character_ids']=['1001']
    if case=='wrong_title':rows[0]['name']='別のイベント'
    if case=='other_family':sources[0]['titles']['ja']='別のイベント'
    if case=='reverse':
        for i,item in enumerate(reversed(sources[0]['options'])):item['index']=i+1
        sources[0]['options'].reverse()
    if case=='multiple':rows.append(dict(rows[0],story_id='501020999'))
    if case=='disabled':request['personal_event_choices']={}
    result=run()
    if case!='verified':
        assert _STORY not in result['event_choices']
        return
    assert result['event_choices'][_STORY]==2
    assert result['personal_event_option_counts']=={_STORY:2}
    for title in ('追加的自主训练','额外的自主训练','額外的自主訓練'):
        page=Page(None,dict(tokens=[dict(text=title,confidence=.99,bbox=[150,250,520,270])]))
        # Only the selected character may bind this family's regional title.
        row=events.lookup(tmp_path/'uaf',page,result,2)
        assert row and row['story_id']==_STORY


def test_personal_choice_binds_only_own_story_after_title_join(personal_choice):
    request,sources,rows,run=personal_choice
    expected=dict(request['event_choices'])
    request['personal_event_choices'][_BASE_SKY]=1
    selected=run()
    assert selected['event_choices']=={**expected,_STORY:2}
    assert selected['personal_event_option_counts']=={_STORY:2}
    assert request['event_choices']==expected and 'event_choice_warnings' not in selected
    request['personal_event_choices']={_SKY:2}
    request['character_id']='102001'
    other=run()
    assert other['event_choices']==expected and 'personal_event_option_counts' not in other
    assert 'event_choice_warnings' not in other


@pytest.mark.parametrize('bad',['ambiguous','title','foreign','count','candidate','unknown','owner','index','unknown_owner'])
def test_personal_choice_unresolved_preserves_support_choices(personal_choice,bad):
    request,sources,rows,run=personal_choice
    if bad=='ambiguous':rows[2]['trainee_ids']=['102002']
    if bad=='title':rows[0]['name']='另一个事件'
    if bad=='foreign':rows[0]['character_ids']=['1001']
    if bad=='count':rows[0]['options']=[dict(index=i) for i in (1,2,3)]
    if bad=='candidate':sources[0]['cn_title_alignment']['candidate_story_ids']=[]
    if bad=='unknown':sources.pop(0)
    if bad=='owner':sources[0]['owner_type']='sapoka'
    if bad=='index':request['personal_event_choices'][_SKY]=3
    if bad=='unknown_owner':sources[0]['owner_name_ja']='セイウンスカイ（不明）'
    plan=run()
    assert plan['event_choices']==request['event_choices']
    assert plan['event_choice_warnings'] and 'personal_event_option_counts' not in plan


def test_personal_conflict_never_overwrites_numeric(personal_choice):
    from core.uaf_cn.device import Hold
    request,sources,rows,run=personal_choice
    request['event_choices'][_STORY]=1
    with pytest.raises(Hold,match='冲突'):
        run()
    request['event_choices'][_STORY]=2
    assert run()['event_choices'][_STORY]==2


def test_unsupported_count_without_catalog_does_not_change_legacy_request(tmp_path):
    from core.uaf_cn.device import Hold
    request=example(tmp_path,'parent','uaf.w2.parent')
    baseline=compile_request(request,tmp_path)
    assert compile_request(dict(request,personal_event_choices={},unsupported_event_choice_count=0),tmp_path)==baseline
    warned=compile_request(dict(request,unsupported_event_choice_count=3),tmp_path)
    assert len(warned['event_choice_warnings'])==1 and '3' in warned.pop('event_choice_warnings')[0]
    assert warned==baseline
    unavailable=compile_request(dict(request,personal_event_choices={_SKY:2}),tmp_path)
    assert '无法读取' in unavailable.pop('event_choice_warnings')[0] and unavailable==baseline
    for fields in [dict(unsupported_event_choice_count=-1),dict(unsupported_event_choice_count=True),
                   dict(personal_event_choices={_SKY:True}),dict(personal_event_choices={'secret':1})]:
        with pytest.raises(Hold,match='角色事件'):
            compile_request(dict(request,**fields),tmp_path)
