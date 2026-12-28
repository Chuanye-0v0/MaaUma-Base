"""Regular monthly matches, from a free entry through the post-race hub."""
from copy import deepcopy
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ENDPOINT='127.0.0.1:65535'


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT',ENDPOINT)
    with backend_imports(Path(__file__).parents[1]/'backend'):
        from core.monthly_match import runner,observer,live
        from desktop.mfa_monthly_match import classify
        yield SimpleNamespace(r=runner,view=observer,live=live,classify=classify)


def screen(page,*actions,**data):
    return dict(page=page,actions={key:dict(point=[360,650]) for key in actions},
                endpoint=ENDPOINT,frame_sha256='b'*64,**data)


def hub(free=3,rp=4):
    return screen('hub','track_dirt','return_home',free=free,rp=rp,best='dirt')


def items(price=0,rp=4):
    return screen('items','enter_race',slots_empty=True,price=price,rp=rp,rp_after=rp-price)


def prepared(api,cap=0):
    state=api.r.new_state(ENDPOINT,dict(track='dirt',max_rp=cap))
    state.update(phase='lineup',track='dirt',free_at_hub=3 if not cap else 0,horse=dict(name='示例'))
    return state


class Playback:
    endpoint=ENDPOINT

    def __init__(self,path,frames):
        self.output_dir=path
        self.frames=iter(frames)
        self.events=[]

    def capture(self):
        return next(self.frames)

    def step(self,action,stop,before,authorize):
        authorize(deepcopy(before))
        self.events.append(action)
        if action=='enter_race':
            intent=json.loads((self.output_dir/'monthly-match-state.json').read_bytes())
            assert intent['pending']['price']==before['price']
        return dict(ok=True)


def test_free_then_home_without_duplicate_input(api,tmp_path):
    frames=[items(),items(),screen('loading'),screen('preview','view_result'),
            screen('ranking','next_ranking'),screen('points','next_points'),
            screen('promotion','next_promotion'),screen('reward','leave_reward','rematch'),
            hub(free=0),screen('home')]
    dev=Playback(tmp_path,frames)
    state=prepared(api)
    res=api.r.Runner(dev,Mock(),Event(),state).run()
    assert api.classify(res,ENDPOINT,state['options'])['ok']
    assert res['free_completed']==1 and res['rp_used']==0 and not res['pending']
    assert dev.events==['enter_race','view_result','next_ranking','next_points','next_promotion',
                        'leave_reward','return_home']


def test_paid_resume_stays_with_original_entry(api,tmp_path):
    s=prepared(api,1)
    first=Playback(tmp_path,[items(1)])
    api.r.Runner(first,Mock(),Event(),s).record('enter_race',items(1))
    recovered=json.loads((tmp_path/api.r.STATE).read_bytes())
    dev=Playback(tmp_path,[items(1),screen('points','next_points'),screen('reward','leave_reward'),
                           hub(0,3),screen('home')])
    res=api.r.Runner(dev,Mock(),Event(),recovered).run()
    assert res['ok'] and res['rp_used']==1
    assert dev.events==['next_points','leave_reward','return_home']


@pytest.mark.parametrize('field,value',[('price',2),('price',True),('rp_after',0),('rp_after',None),
                                        ('rp_after',4),('rp',None),('slots_empty',False)])
def test_inconsistent_ledger_or_selected_item_never_enters(api,field,value):
    with pytest.raises(RuntimeError):
        api.r.choose({**items(1),field:value},prepared(api,1),{})


def test_no_rp_by_default_or_while_free(api):
    s=prepared(api)
    assert api.r.choose(hub(0),s,{})=='return_home'
    for cap in (0,1):
        s['options']['max_rp']=cap
        with pytest.raises(RuntimeError,match='rp_not_allowed'):
            api.r.choose(items(1),s,{})
    assert api.r.choose(hub(0,0),s,{})=='return_home'
    assert api.r.choose(hub(None),s,{}) is None


def test_no_unbound_race_or_replay(api):
    s=api.r.new_state(ENDPOINT,dict(track='highest',max_rp=0))
    assert api.r.choose(hub(),s,{})=='track_dirt'
    with pytest.raises(RuntimeError):
        api.r.choose(items(),s,{})
    s['pending']=dict(price=0,reward=False)
    assert api.r.choose(items(),s,{}) is None
    with pytest.raises(RuntimeError,match='unconfirmed'):
        api.r.choose(hub(0),s,{})
    with pytest.raises(RuntimeError,match='protected'):
        api.r.choose(screen('blocked'),s,{})


def word(s,x,y):
    return dict(text=s,confidence=.99,bbox=[x,y,x+80,y+20])


def test_dirt_mile_wins_over_distance_class_and_no_finals(api):
    rows=[word('月度对抗赛',20,14),word('最高段位',308,431),word('泥地',479,482),
          word('段位积分',439,524),word('剩余0:04:204/5',473,6),word('不消耗RP:2/3',468,59),
          word('常规赛事',90,898), word('泥地',100,930),word('阪神泥地1800米（英里）顺',405,890)]
    image=np.zeros((1280,720,3),np.uint8)
    obs=api.view.observe(image,rows)
    assert obs['best']=='dirt' and obs['free']==2 and 'track_dirt' in obs['actions']
    assert 'track_mile' not in obs['actions']
    rows[6]['text']='最终战'
    assert 'track_dirt' not in api.view.observe(image,rows)['actions']


@pytest.mark.parametrize('price',[0,1])
def test_actual_item_boxes_and_price_must_agree(api,price):
    image=np.full((1280,720,3),245,np.uint8)
    rows=[word('选择道具',325,48),word('请选择道具',323,165),word('取消',170,1160),
          word('竞技值消耗'+str(price),429,1187)]
    if price==0:
        rows.extend([word('免费',114,1075),word('剩余3次',234,1081)])
    for origin,n in [(239,4),(431,4-price)]:
        for i in range(5):
            x=origin+31*i
            image[1061:1074,x-8:x+8]=(230,160,21) if i<n else (60,59,55)
    cv2.rectangle(image,(380,1138),(640,1214),(11,211,135),-1)
    data=api.view.observe(image,rows)
    assert json.loads(json.dumps(data))['actions']['enter_race']['cost']==price
    rows[3]['text']='竞技值消耗'+str(1-price)
    assert not api.view.observe(image,rows)['actions']
    rows[3]['text']='竞技值消耗'+str(price)
    image[522:598,267:337]=(9,104,255)
    assert not api.view.observe(image,rows)['actions']


def test_unavailable_event_needs_explicit_evidence_and_home(api,tmp_path):
    s=api.r.new_state(ENDPOINT,dict(track='highest',max_rp=0))
    dev=Playback(tmp_path,[screen('events','return_home',monthly_match_available=False,
                                  monthly_match_availability_basis='named_card_closed'),screen('home')])
    result=api.r.Runner(dev,Mock(),Event(),s).run()
    assert api.classify(result,ENDPOINT,s['options'])['skip_verified']
    assert dev.events==['return_home']
