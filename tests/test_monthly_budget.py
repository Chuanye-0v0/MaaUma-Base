"""Offline monthly admission and refill ledger. No device or external calls."""
from threading import Event
from unittest.mock import Mock
import json

import pytest

from test_monthly_runner import ENDPOINT, Playback, api, hub, items, screen


def empty_rp():
    return screen('items','open_refill','cancel_entry',slots_empty=True,price=1,rp=0,rp_after=0)


def stock(n):
    return screen('refill_select','select_jelly','close_refill',item='mini_jelly',stock_before=n)


def amount(n,before,received=False):
    data = dict(item='mini_jelly',quantity=n,rp_after=n,stock_before=before,stock_after=before-n)
    if received:
        return screen('refill_done','close_refill_done',rp_before=0,**data)
    obs=screen('refill_count','plus_refill','minus_refill','confirm_refill',**data)
    obs['actions']['confirm_refill'].update(effect='resource',resource_kind='mini_jelly',**data)
    return obs


def lineup():
    return [screen('details','open_selection',track='dirt'),
            screen('selection','confirm_selected',horse={'name':'示例'},track='dirt'),
            screen('matchup','next_matchup',track='dirt'),
            screen('lineup','continue_lineup',track='dirt')]


@pytest.mark.parametrize('cap,free,rp,regen,expected',[
    (1,5,0,(),0),(3,5,5,(),0),(5,5,0,(),0),(6,5,0,(),1),
    (13,5,5,(),3),(100,5,5,(),90),(100,0,0,(),100),(100,5,5,(20,58,89),87),
])
def test_run_limit_includes_free_natural_and_restored_rp(api,monkeypatch,tmp_path,
                                                        cap,free,rp,regen,expected):
    monkeypatch.setattr(api.r,'choose_selection',lambda *args:'confirm_selected')
    original_free=free
    frames=[hub(free,rp)]
    jellies=150
    for i in range(cap):
        frames+=lineup()
        if free:
            frames.append(items(0,rp))
            free-=1
        else:
            if not rp:
                n=min(5,cap-i)
                frames.extend([empty_rp(),stock(jellies)])
                frames.extend(amount(k,jellies) for k in range(1,n+1))
                # Simulate another sample of the same confirm screen during loading.
                frames.extend([amount(n,jellies),screen('loading'),amount(n,jellies,True),empty_rp()])
                rp=n
                jellies-=n
            frames.append(items(1,rp))
            rp-=1
        if i+1 in regen:
            rp=min(5,rp+1)
        frames.extend([screen('ranking','next_ranking'),screen('reward','leave_reward'),hub(free,rp)])
    frames.append(screen('home'))
    dev=Playback(tmp_path,frames)
    s=api.r.new_state(ENDPOINT,dict(track='dirt',max_races=cap))
    stop=Event()
    monkeypatch.setattr(stop,'wait',lambda _: False)
    result=api.r.Runner(dev,Mock(),stop,s).run()
    assert api.classify(result,ENDPOINT,s['options'])['ok']
    assert result['free_completed']==min(cap,original_free)
    assert result['races_completed']==dev.events.count('enter_race')==cap
    assert result['jelly_used']==expected==150-jellies
    assert dev.events.count('confirm_refill')==dev.events.count('close_refill_done')
    assert dev.events.count('select_jelly')==dev.events.count('open_refill')
    assert dev.events[-1]=='return_home'
    assert not result['pending'] and not result['refill_pending']


def prepared(api,cap=4):
    s=api.r.new_state(ENDPOINT,dict(track='dirt',max_races=cap))
    s.update(phase='lineup',track='dirt',free_at_hub=0,horse={'name':'示例'})
    return s


def test_no_inventory_leave_without_a_race(api,tmp_path):
    s=prepared(api)
    frames=[empty_rp(),stock(0),empty_rp(),screen('lineup','back_monthly'),hub(0,0),screen('home')]
    dev=Playback(tmp_path,frames)
    result=api.r.Runner(dev,Mock(),Event(),s).run()
    assert dev.events==['open_refill','close_refill','cancel_entry','back_monthly','return_home']
    assert result['exhausted'] and result['jelly_used']==result['races_completed']==0
    assert api.classify(result,ENDPOINT,s['options'])['ok']


def test_restore_submitted_refill_and_finish_once(api,tmp_path):
    s=prepared(api,1)
    first=api.r.Runner(Playback(tmp_path,[]),Mock(),Event(),s)
    for key,obs in [('open_refill',empty_rp()),('select_jelly',stock(7)),('confirm_refill',amount(1,7))]:
        assert api.r.choose(obs,s,{})==key
        first.record(key,obs)
    recovered=json.loads((tmp_path/api.r.STATE).read_bytes())
    assert recovered['refill']['stage']=='submitted'
    assert api.r.supplies.valid_pending(recovered)
    frames=[amount(1,7),amount(1,7,True),amount(1,7,True),items(1,1),items(1,1),
            screen('reward','leave_reward'),hub(0,0),screen('home')]
    dev=Playback(tmp_path,frames)
    result=api.r.Runner(dev,Mock(),Event(),recovered).run()
    assert dev.events==['close_refill_done','enter_race','leave_reward','return_home']
    assert result['jelly_used']==result['rp_used']==1 and not result['pending']


def test_natural_rp_during_refill_rechecks_entry_without_spending(api,tmp_path):
    s=prepared(api,1)
    changed=screen('refill_count','cancel_refill',item='mini_jelly',stock_before=20,
                   stock_after=19,rp_after=2,quantity=None)
    dev=Playback(tmp_path,[empty_rp(),stock(20),changed,stock(20),items(1,1),
                           screen('reward','leave_reward'),hub(0,0),screen('home')])
    result=api.r.Runner(dev,Mock(),Event(),s).run()
    assert result['ok'] and result['rp_used']==1 and result['jelly_used']==0
    assert dev.events == ['open_refill','select_jelly','cancel_refill','close_refill',
                          'enter_race','leave_reward','return_home']


def test_exhaust_partial_stock_before_requested_total(api,monkeypatch,tmp_path):
    monkeypatch.setattr(api.r,'choose_selection',lambda *args:'confirm_selected')
    s=prepared(api,3)
    dev=Playback(tmp_path,[empty_rp(),stock(1),amount(1,1),amount(1,1,True),items(1,1),
                           screen('reward','leave_reward'),hub(0,0),*lineup(),empty_rp(),
                           stock(0),empty_rp(),hub(0,0),screen('home')])
    result=api.r.Runner(dev,Mock(),Event(),s).run()
    assert api.classify(result,ENDPOINT,s['options'])['ok'] and result['exhausted']
    assert result['jelly_used']==result['rp_used']==result['races_completed']==1
    assert dev.events.count('confirm_refill')==1


def test_quantity_stock_and_payment_guards(api):
    s=prepared(api,2)
    with pytest.raises(RuntimeError):
        api.r.choose(stock(20),s,{})
    s.update(refill=dict(stage='selected',stock=20))
    assert api.r.choose(amount(1,20),s,{})=='plus_refill'
    assert api.r.choose(amount(5,20),s,{})=='minus_refill'
    assert api.r.choose(amount(2,20),s,{})=='confirm_refill'
    for obs in [dict(amount(2,20),item='jewels'),amount(2,19),dict(amount(2,20),rp_after=4)]:
        with pytest.raises(RuntimeError):
            api.r.choose(obs,s,{})
    paid=amount(2,20)
    paid['actions']['confirm_refill']['resource_kind']='jewels'
    with pytest.raises(RuntimeError):
        api.r.choose(paid,s,{})
    s['refill'].update(stage='submitted',quantity=2)
    with pytest.raises(RuntimeError):
        api.r.choose(amount(3,20,True),s,{})
    with pytest.raises(RuntimeError):
        api.r.choose(items(1,2),s,{})


def test_cannot_open_refill_on_remaining_free_or_exhausted_budget(api):
    s=prepared(api,1)
    s['free_at_hub']=1
    with pytest.raises(RuntimeError):
        api.r.choose(empty_rp(),s,{})
    s.update(free_completed=1,free_at_hub=0)
    with pytest.raises(RuntimeError):
        api.r.choose(empty_rp(),s,{})
    legacy=prepared(api)
    legacy['options']=dict(track='dirt',max_rp=3)
    assert api.r.choose(empty_rp(),legacy,{})=='cancel_entry'


def test_no_second_jelly_on_stale_zero_rp(api):
    s=prepared(api,5)
    s.update(awaiting_rp=5,jelly_used=5)
    assert api.r.choose(empty_rp(),s,{}) is None
    assert api.r.choose(items(1,5),s,{})=='enter_race'


def test_resume_rejects_unrelated_or_oversized_intent(api):
    s=prepared(api,2)
    s.update(refill=dict(stage='submitted',stock=10,quantity=5,frame='a'*64))
    assert not api.r.supplies.valid_pending(s)
    s['refill']['quantity']=2
    assert api.r.supplies.valid_pending(s)
    s['pending']={'reward':False}
    assert not api.r.supplies.valid_pending(s)
