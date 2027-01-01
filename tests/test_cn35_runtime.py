"""CN anniversary offline contracts. No account sessions or device transport."""
from types import SimpleNamespace
from threading import Event
from pathlib import Path
import json
import numpy as np
import cv2
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(autouse=True,scope='module')
def _daily_backend():
    # Several backends have a core package. Select the public one for these tests only.
    global harvest, harvest_observer, plant_plan, GuildDailyRunner
    with backend_imports(Path(__file__).resolve().parents[1]/'backend'):
        from core.autonomous_training import harvest, harvest_observer, plant_plan
        from core.guild_daily.runner import GuildDailyRunner
        yield

EP='127.0.0.1:17491'
IMG=np.full((1280,720,3),245,np.uint8)
RAW=cv2.imencode('.png',IMG)[1].tobytes()


def tok(s,x,y,width=75):
    return dict(text=s,bbox=[x-width//2,y-10,x+width//2,y+10],confidence=.99)


def observe(*tokens):
    return harvest_observer.observe_harvest(RAW,list(tokens)) or {}


@pytest.mark.parametrize('price',['0','777pt','3888Pt','36PT'])
def test_only_right_free_finish(price):
    head=[tok('养成结束确认',361,331),tok('确定要结束养成吗？',353,429),tok('剩余技能点数',314,496),
          tok(price,458,496),tok('100',306,613),tok('指定因子后结束',188,785),tok('取消',360,920)]
    r=observe(*head,tok('完成',528,784))
    assert r['page']=='finish_confirm' and r['current_skill_points']==int(price.lower().removesuffix('pt'))
    assert set(r['actions'])=={'complete_training'} and r['actions']['complete_training']['point']==[528,784]
    harvest_observer.verify_free_completion(r)
    for pt in ([198,780],[518,905],None):
        with pytest.raises(RuntimeError,match='free_finish_control'):
            harvest_observer.verify_free_completion(dict(r,actions={'complete_training':{'point':pt}}))
    for wrong in [tok('完成',204,783),tok('指定因子后完成',531,777),tok('完成',523,902)]:
        assert not observe(*head,wrong)['actions']
    assert not observe(*head,tok('完成',528,784),tok('完成',534,786))['actions']
    assert not observe(*head,tok('完成',528,784),tok('8888pt',475,510))['actions']


def test_old_finish_uses_old_right_button(monkeypatch):
    monkeypatch.setattr(harvest_observer,'_control_enabled',lambda *_:True)
    h=[tok('养成结束确认',360,336),tok('即将完成养成',333,623),tok('剩余技能点数',300,745),
       tok('30pt',463,744),tok('完成',500,918)]
    assert observe(*h)['actions']['complete_training']['point']==[500,918]
    assert not observe(*h,tok('指定因子后结束',170,770))['actions']


@pytest.mark.parametrize('heading,body',[
    ('比赛预约成功','已载入我的参赛计划'),('参加的赛事设定完成','已读取我的参赛计划')])
def test_plan_text(heading,body):
    r=dict(page='unknown',actions={})
    plant_plan.enrich(r,IMG,[tok(heading,365,392),tok(body,370,598),tok('关闭',366,844)],{'plant_options':{}})
    assert r['page']=='plan_loaded' and set(r['actions'])=={'plan_dismiss_loaded'}



def _read_prompt(count=24):
    # Native OCR boxes transcribed from a Chinese read-confirmation dialog.
    tokens = [tok('“我的参赛计划”读取确认',365,413,375),
              tok('确定要读取“我的参赛计划”吗？',355,730,353),
              tok('取消',201,835,81),tok('确定',518,835,81),tok('预约数',182,642,59)]
    if count is not None:
        tokens.append(tok(str(count),262,642,45))
    return tokens


def test_unrequested_plan_prompt_is_cancelled_only_during_setup(monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', EP)
    from core.autonomous_training import live, runner
    ctx = dict(mode='start', plant_options=plant_plan.validate({}))
    item = dict(page='unknown', actions={})
    plant_plan.enrich(item, IMG, _read_prompt(), ctx)
    assert item['page'] == 'plan_read_confirm'
    act = runner.choose_action('start', item, ctx)
    assert act == 'plan_cancel_read'
    assert item['actions'][act]['point'] == [201,835]
    assert not ctx.get('plan_restart')
    live.authorize_action(act, item, ctx)
    for before in ('continue_support','select_autonomous','continue_autonomous_tutorial','plan_edit'):
        assert item['page'] in runner.NEXT_PAGES[before]
    assert 'final_autonomous' in runner.NEXT_PAGES[act]
    assert live.transition_pending(act, item, item)
    with pytest.raises(RuntimeError):
        live.authorize_action('plan_confirm_read', item, ctx)
    for settings in (dict(mode='harvest'), dict(start_submitted=True)):
        with pytest.raises(RuntimeError):
            live.authorize_action(act, item, dict(ctx, **settings))
    # Closing an unsolicited prompt may leave the game's calendar underneath.
    calendar = dict(page='plan_calendar', actions={'plan_close_calendar': {}})
    plant_plan.after_action(act, calendar, ctx)
    assert runner.choose_action('start', calendar, ctx) == 'plan_close_calendar'
    final = dict(page='final_autonomous', scenario_id='arc', actions={'plan_cancel_final': {}})
    assert runner.choose_action('start', final, ctx) == 'plan_cancel_final'
    assert not ctx.get('verified_scenario') and not ctx.get('start_submitted')

    # An in-flight support choice remains bound across the same prompt.
    from core.autonomous_training import plant_support
    ctx = dict(mode='start', plant_options=plant_plan.validate({}), verified_scenario='arc',
               support_options={'deck_index': 2})
    plant_support.after_action('continue_support', {'support_deck_index':2}, item, ctx)
    assert ctx['verified_support']['deck'] == 2
    plant_plan.after_action(act, calendar, ctx)
    assert runner.choose_action('start', calendar, ctx) == 'plan_close_calendar'
    assert plant_plan.choose(final, ctx) is None and not ctx.get('plan_restart')


@pytest.mark.parametrize('cached', [False, True])
def test_explicit_plan_read_requires_bound_slot_and_matching_count(cached, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', EP)
    from core.autonomous_training import live, runner
    options = plant_plan.validate(dict(plan_source='local' if cached else 'account',
                                        save_slot=4, plan_slot=2))
    slot = 4 if cached else 2
    ctx = dict(mode='start', plant_options=options, plan_cached=cached,
               verified_scenario='arc', plan_phase='loading_slot')
    select = 'plan_enable_'+str(slot)
    before = dict(page='plan_slots', plan_slots=[dict(number=slot,count=24)],
                  actions={select:dict(slot=slot,count=24)})
    def prompt(n):
        obs = dict(page='unknown', actions={})
        plant_plan.enrich(obs, IMG, _read_prompt(n), ctx)
        return obs
    item = prompt(24)
    assert runner.choose_action('start', before, ctx) == select
    assert 'plan_read_confirm' in runner.NEXT_PAGES[select]
    with pytest.raises(RuntimeError):
        live.authorize_action('plan_confirm_read', item, ctx)
    plant_plan.after_action(select, item, ctx, before=before)
    act = runner.choose_action('start', item, ctx)
    assert act == 'plan_confirm_read' and item['actions'][act]['point'] == [518,835]
    live.authorize_action(act, item, ctx)
    for count in (None, 0, 23):
        with pytest.raises(RuntimeError):
            live.authorize_action(act, prompt(count), ctx)
    with pytest.raises(RuntimeError):
        live.authorize_action(act, item, dict(ctx, plan_read_request=(slot+1,24)))
    assert 'plan_loaded' in runner.NEXT_PAGES[act]
    plant_plan.after_action(act, dict(page='plan_loaded'), ctx)
    assert ctx['plan_phase']=='slot_done'
    with pytest.raises(RuntimeError):
        live.authorize_action(act, item, ctx)


def test_plan_prompt_does_not_match_unrelated_confirmation_or_overwrite():
    ctx = dict(mode='start',plant_options=plant_plan.validate({}))
    for bad in ('确定要覆盖“我的参赛计划”吗？','确定要读取其他数据吗？','确定要购买吗？'):
        tokens = _read_prompt()
        tokens[1]['text'] = bad
        obs = dict(page='unknown',actions={})
        plant_plan.enrich(obs,IMG,tokens,ctx)
        assert obs['page']=='unknown' and not obs['actions']


def obsolete():
    return [tok('养成数据删除确认',360,394),tok('养成功能维护前的养成数据无法继续使用，',360,549),
            tok('请删除该养成数据。',360,605),tok('取消',200,860),tok('删除数据',520,860)]


def test_only_maintenance_expiration():
    z=obsolete()
    r=observe(*z)
    assert r['page']=='maintenance_expired' and list(r['actions'])==['delete_expired_training']
    for sample in [z[:1]+z[2:],z[1:],z[:-1]+[tok('删除数据',200,832)],z+[tok('支付',523,650)],
                   z+[z[-1]],z[:-2]+[z[-1]], z[:1]+[tok('确认删除当前养成',350,519)]+z[2:]]:
        assert not observe(*sample).get('actions')
    r.update(endpoint=EP)
    ctx=dict(mode='harvest',harvest_active=True)
    action=harvest.choose_harvest_action(r,ctx)
    for diff in [dict(mode='start'),dict(formation_only=True),dict(pending=True),dict(start_submitted=True)]:
        with pytest.raises(RuntimeError):
            harvest.authorize_harvest_action(action,r,dict(ctx,**diff))
    harvest.authorize_harvest_action(action,r,ctx)
    harvest.mark_harvest_dispatch(action,r,ctx,'receipt')
    with pytest.raises(RuntimeError):harvest.authorize_harvest_action(action,r,ctx)
    notice=observe(tok('删除完成',355,397),tok('已删除该养成数据',350,605),tok('关闭',361,854))
    notice.update(endpoint=EP)
    with pytest.raises(RuntimeError):harvest.choose_harvest_action(notice,dict(mode='harvest',harvest_active=True))
    assert harvest.choose_harvest_action(notice,ctx)=='close_expired_training'
    assert harvest.choose_harvest_action(dict(page='home',actions={},endpoint=EP),ctx) is None


def test_expired_through_runner(tmp_path):
    class D:
        endpoint=EP
        context={}
        output_dir=tmp_path
        actions=[]
        sample=observe(*obsolete())
        def capture(self): return dict(self.sample,endpoint=EP)
        def step(self,x,stop):
            self.actions.append(x)
            if x=='delete_expired_training':
                self.sample=observe(tok('删除完成',356,406),tok('已删除该养成数据',367,570),tok('关闭',350,859))
            else:
                self.sample=dict(page='home',actions={})
            return dict(action_id=x,performed=True,execution_status='executed',observation=self.capture())
    device=D()
    result=harvest.HarvestRunner(device,lambda x:None,Event()).run(execute=True,learn_skills=False)
    assert device.actions==['delete_expired_training','close_expired_training'],result.get('reason')
    assert result['ok'] and result['skipped'] and not result['pending']
    assert result['skip_reason']=='maintenance_expired_save_cleared'


@pytest.mark.parametrize('same,unresolved,expected',[(True,False,2),(False,False,40),(True,True,0)])
def test_donation_end(tmp_path,same,unresolved,expected):
    class Device:
        endpoint=EP
        output_dir=tmp_path
        n=0
        page='guild_requests'
        def capture(self):
            if self.page=='guild_requests':
                return dict(page=self.page,endpoint=EP,actions={'close':{},'scroll_requests':{}},
                   list_top=True,list_bottom=False,view_kind='donation_list',unresolved_requests=unresolved,
                   donation_exhausted=False,requests=[dict(key='s' if same else str(self.n),donated=True)],
                   frame_sha256='a'*64)
            return dict(page=self.page,endpoint=EP,guild_locked=False,actions={'return_home':{},'open_guild':{}},frame_sha256='b'*64)
        def step(self,a,stop,expected):
            if a=='scroll_requests':self.n+=1
            elif a=='close':self.page='guild_hub'
            elif a=='return_home':self.page='home'
            else:raise AssertionError(a)
            return dict(performed=True,action_id=a,endpoint=EP,observation=self.capture())
    d=Device()
    engine=GuildDailyRunner(d,lambda x:None,Event(),options={'donate':True,'request_item':None})
    engine.book.state.update(entered=True,claims_checked=True)
    result=engine.run()
    assert d.n==expected, result.get('reason')
    if unresolved: assert not result['ok'] and result['reason']=='guild_donation_identity_unverified'
    else:
        assert result['ok'] and d.page=='home',result.get('reason')
        assert bool(result.get('donation_scan_truncated'))==bool(not same)
        assert bool(result.get('donation_list_stationary'))==same
        if same:assert engine.book.state['donation_status']=='visible_requests_checked'


def test_closed_registration_only_after_same_endpoint_home(tmp_path):
    from core.champions_registration.runner import ChampionsRegistrationRunner
    class D:
        endpoint=EP
        division='advanced'
        event=None
        horse=None
        context={}
        def __init__(self,endpoint,verified):
            self.output_dir=tmp_path / ('verified' if verified else 'unknown') / endpoint[-1]
            self.out=endpoint
            self.verified=verified
            self.actions=[]
        def capture(self):
            if self.actions:
                return dict(page='home',endpoint=self.out,actions={})
            return dict(page='events',endpoint=EP,champions_available=False,
                champions_availability_basis='named_card_closed' if self.verified else None,
                actions={'return_from_closed_registration':{}})
        def step(self,action,stop,expected):
            assert action=='return_from_closed_registration'
            self.actions.append(action)
            return dict(action_id=action,observation=self.capture())
    for endpoint,verified in [(EP,True),(EP,False),(EP[:-1]+'9',True)]:
        d=D(endpoint,verified)
        result=ChampionsRegistrationRunner(d,lambda _:None,Event()).run()
        if verified and endpoint==EP:
            assert result['ok'] and result['skipped'] and result['skip_verified'],result
            assert not result['pending'] and not result['game_task_complete']
            assert d.actions==['return_from_closed_registration']
        else:
            assert not result['ok'] and not result.get('skip_verified')
            if not verified: assert d.actions==[]


def test_story_skip_requires_closed_sweep_and_no_pending():
    from core.story_event.cycle import no_reward_activity_verified as verify
    scan=dict(complete=True,slot_count=1,unrecognized_slots=[],slots={'0':'excluded:period_closed'})
    home=dict(page='home',endpoint=EP,banner_excluded='period_closed',carousel=dict(slot_count=1,selected_slot=0))
    receipt=dict(ok=True,skipped=True,reason='event_no_reward_activity_home_verified',
        activity_cycle_version=1,events={},entry_pending=False,pending=False,
        carousel_scan=scan,last_observation=home)
    assert verify(receipt,EP)
    for diff in [dict(entry_pending=True),dict(pending_spin=True),dict(events={'active':{}}),
                 dict(action_outcome={'execution_status':'uncertain'}),dict(last_observation=dict(home,page='lobby')),
                 dict(carousel_scan=dict(scan,slots={})),dict(carousel_scan=dict(scan,unrecognized_slots=[0]))]:
        assert not verify(dict(receipt,**diff),EP)
    assert not verify(receipt,EP+'8')


@pytest.mark.parametrize('title',['U.A.F. Ready GO!', 'Ｕ．Ａ．Ｆ．','运动员闪耀时刻','“U.A.F.”开幕！'])
def test_uaf_seed_interface_and_final_recheck(title):
    root=Path(__file__).resolve().parents[1]
    interface=root/'interface.json'
    if not interface.exists():interface=root/'integrations/mfa/interface.json'
    option=json.loads(interface.read_bytes())['option']['育成剧本']
    assert option['default_case']=='凯旋门'
    assert [c['name'] for c in option['cases']]==['凯旋门','URA','青春杯','巅峰杯','偶像杯','女神杯','UAF']
    entry=option['cases'][-1]['pipeline_override']['UmaPlant']['custom_action_param']
    assert entry=={'scenario':'uaf'}
    context={'plant_options':plant_plan.validate(entry)}
    scene=dict(page='scenario',actions={})
    plant_plan.enrich(scene,IMG,[tok(title,360,855),tok('继续',358,1075)],context)
    assert plant_plan.choose(scene,context)=='continue_scenario'
    assert plant_plan.choose(scene,{'plant_options':plant_plan.validate({'scenario':'arc'})})=='scenario_next'
    final=dict(page='final_autonomous',actions={})
    plant_plan.enrich(final,IMG,[tok(title,323,150)],context)
    assert final['scenario_id']=='uaf' and plant_plan.choose(final,context) is None
    plant_plan.enrich(final,IMG,[tok(title,323,150),tok('凯旋门',512,146)],context)
    assert final['scenario_id'] is None
    with pytest.raises(RuntimeError,match='final_scenario_not_verified'):plant_plan.choose(final,context)
    # A setup that temporarily opens the calendar in another scenario must come back.
    context['plant_options'].update(plan_source='local',save_slot=2)
    assert plant_plan.effective_scenario(context)=='climax'
    context['plan_prepared']=True
    assert plant_plan.effective_scenario(context)=='uaf'
    assert plant_plan.scenario_on_screen([tok('UAF',360,1205)],final=True) is None
    assert plant_plan.scenario_on_screen([tok('UAF',360,802)|{'confidence':.72}]) is None

@pytest.mark.parametrize('y',[180,390,648,659])
def test_upper_deletion_link_never_blocks_training_status(y):
    # tok creates a box starting ten pixels above its center.
    top=tok('删除数据',572,y)
    assert harvest_observer._strict_expired_actions([top]) is None
    assert harvest_observer._strict_expired_actions([top,tok('养成功能维护前',340,490)])==dict(page='maintenance_unverified',actions={})
    assert harvest_observer._strict_expired_actions([top,tok('养成数据删除确认',341,421)])==dict(page='maintenance_unverified',actions={})


def test_bottom_delete_is_still_guarded_but_not_authorized_alone():
    for y in (660,841):
        assert harvest_observer._strict_expired_actions([tok('删除数据',520,y)])==dict(page='maintenance_unverified',actions={})
    assert observe(*obsolete())['actions']=={'delete_expired_training':{'point':[520,860]}}


def test_training_status_with_delete_link_reaches_harvest(monkeypatch):
    from core.autonomous_training.observer import observe
    from core import page_identity

    # Synthetic frame, OCR tokens only. Production anchor assets are packaged separately.
    monkeypatch.setattr(page_identity, '_manifest', lambda: ())

    card = [tok('自主训练养成', 355, 340), tok('剩余时间', 310, 578),
            tok('00:00:00', 415, 578), tok('前往养成', 517, 858), tok('取消', 202, 858)]
    # Use the full page dispatcher. A partial maintenance match used to win
    # before the normal status card could expose its harvest action.
    status = observe(RAW, card + [tok('删除数据', 581, 380)], image=IMG)
    assert status['page'] == 'training_status' and status['remaining_seconds'] == 0
    assert set(status['actions']) == {'forward_harvest', 'cancel_training_status'}
    assert status['actions']['forward_harvest']['point'] == [517, 858]
    partial = observe(RAW, card + [tok('删除数据', 514, 660)], image=IMG)
    assert partial['page'] == 'maintenance_unverified' and not partial['actions']
