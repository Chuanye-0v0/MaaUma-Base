"""Entry TP is opt-in, scoped to the series, and independent of factor rerolls."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports

PACER = Path(__file__).resolve().parents[1]/'pacer/backend'
PREF = dict(tp_items_enabled=True, max_tp_items=1, carrots_enabled=True, max_carrots=10)


@pytest.fixture
def tp():
    with backend_imports(PACER):
        from core.career_runtime import tp as api
        yield api


def test_disabled_and_caps(tp):
    assert tp.freeze(None) == {'tp_items': 0, 'carrots': 0}
    assert tp.freeze(dict(PREF, carrots_enabled=False)) == {'tp_items': 1, 'carrots': 0}
    assert tp.freeze(dict(PREF, max_tp_items=0)) == {'tp_items': 0, 'carrots': 10}
    for bad in [dict(PREF, max_carrots=-1), dict(PREF, tp_items_enabled=1),
                dict(PREF, max_tp_items=True), dict(PREF, max_carrots=3.4), {}]:
        with pytest.raises(tp.Hold):
            tp.freeze(bad)


def test_series_resume(tmp_path, tp):
    def owner():
        return SimpleNamespace(plan=dict(tp_budget=tp.freeze(PREF)), batch=dict(started=3, completed=2),
                               _folder=lambda n: tmp_path/str(n), _receipt=lambda p: True)
    for i, (kind, amount) in enumerate([('tp_items',1),('carrots',10)], 1):
        d=tmp_path/str(i)
        d.mkdir()
        (d/'state.json').write_text(json.dumps(dict(entry_refill=dict(verified=True,kind=kind,amount=amount))))
    assert tp.remaining(owner(), 3) == {'tp_items':0,'carrots':0}
    assert tp.remaining(owner(), 3) == {'tp_items':0,'carrots':0}
    (tmp_path/'2/state.json').write_text('{"entry_refill":{"kind":"carrots","amount":10,"verified":false}}')
    with pytest.raises(tp.Hold):
        tp.remaining(owner(), 3)


def run(tp):
    page=SimpleNamespace(text='训练值不足', has=lambda *_:False, im=1)
    c=SimpleNamespace(plan={}, tp_left=tp.freeze(PREF), allow_start=True, log=Mock(),
                      state=dict(entry_pending=True,checked_deck=True,spent_tp=30), tap=Mock(),
                      page=lambda _:page, ready_to_spend=lambda *_:False)
    c.save=c.state.update
    return c,page


def stage(name, **kw):
    return dict(state=name,center=(525,894),**kw)


@pytest.mark.parametrize('key,cost', [('tp_items',1),('carrots',10)])
def test_only_one_confirm_and_recheck_entry(tp,monkeypatch,key,cost):
    c,page=run(tp)
    if key=='carrots':c.tp_left['tp_items']=0
    action=stage('confirm_tp_refill',resource_kind=key,resource_amount=cost,selected_units=1)
    route=[stage('open_tp_refill'),stage('choose_tp_item' if key=='tp_items' else 'choose_tp_carrots'),
           stage('minimize_tp_refill'),stage('select_one_tp_refill'),action,action,
           stage('close_tp_result',reported_resource_kind=key,reported_resource_delta=cost),stage('close_tp_menu')]
    monkeypatch.setattr(tp,'recognize',Mock(side_effect=route))
    for _ in range(7):
        assert tp.handle(c,page)
    assert c.state['entry_refill']==dict(kind=key,amount=cost,verified=True)
    assert sum(x.args[0]=='confirm_tp_refill' for x in c.tap.call_args_list)==1
    c.ready_to_spend=lambda *_:True
    assert tp.handle(c,page) and not c.state['entry_pending']
    c.state['entry_pending']=True
    c.state['spent_tp']=30
    with pytest.raises(tp.Hold):
        tp.handle(c,page)


def test_never_resubmit_after_tap_error(tp,monkeypatch):
    c,page=run(tp)
    c.state['refill_flow']=dict(kind='tp_items',stage='minimum')
    monkeypatch.setattr(tp,'recognize',Mock(return_value=stage('confirm_tp_refill',resource_kind='tp_items',
                                                               selected_units=1,resource_amount=1)))
    c.tap.side_effect=TimeoutError()
    with pytest.raises(TimeoutError):
        tp.handle(c,page)
    assert not c.state['entry_refill']['verified']
    with pytest.raises(tp.Hold):
        tp.handle(c,page)
    assert c.tap.call_count==1


@pytest.mark.parametrize('price,second',[(11,11),(10,9),(0,0)])
def test_ambiguous_or_expensive(tp,monkeypatch,price,second):
    c,page=run(tp)
    c.state['refill_flow']=dict(kind='carrots',stage='minimum')
    monkeypatch.setattr(tp,'recognize',Mock(side_effect=[
        stage('confirm_tp_refill',resource_kind='carrots',selected_units=1,resource_amount=v)
        for v in (price,second)]))
    with pytest.raises(tp.Hold):
        tp.handle(c,page)
    c.tap.assert_not_called()


def test_refill_needs_actual_entry(tp):
    for key in ['entry_pending','checked_deck','spent_tp']:
        c,p=run(tp)
        c.state[key]=False
        with pytest.raises(tp.Hold):
            tp.handle(c,p)
        c.tap.assert_not_called()
    c,p=run(tp)
    c.tp_left=tp.freeze(None)
    with pytest.raises(tp.Hold):
        tp.handle(c,p)
    c.tap.assert_not_called()

@pytest.mark.parametrize("stock,expected", [(None,False),(3,False),(0,True)])
def test_fallback_needs_proof_of_empty_stock(tp,monkeypatch,stock,expected):
    from core.auto_trainer import cut_tp_refill as reader
    tokens=[dict(text="能量饮料30",bbox=[155,262,265,288])]
    if stock is not None:
        tokens += [dict(text="持有数",bbox=[171,309,245,333]),
                   dict(text=str(stock),bbox=[279,309,300,333])]
    monkeypatch.setattr(reader,"_foreground",lambda *_:dict(tokens=tokens))
    monkeypatch.setattr(reader,"analyze_tp_controls",lambda *a,**kw:stage("choose_tp_carrots"))
    if expected:
        assert tp.recognize(None,None,tp.freeze(PREF),{})["state"]=="choose_tp_carrots"
    else:
        with pytest.raises(tp.Hold):
            tp.recognize(None,None,tp.freeze(PREF),{})


def test_confirmation_must_match_preview_cost(tp):
    action=stage("confirm_tp_refill",resource_kind="carrots",selected_units=1,resource_amount=10,
                 preview_resource_before=100,preview_resource_after=70)
    with pytest.raises(tp.Hold):
        tp.debit_for(action,dict(kind="carrots",stage="one"),tp.freeze(PREF))


def test_tp_modal_does_not_disable_payment_guard(tp):
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt
    c, _=run(tp)
    c.dev=Mock()
    c.eyes=Mock()
    def page(text):
        c.eyes.scan.return_value=dict(tokens=[dict(text=text,confidence=.99,bbox=[12,12,300,80])])
        return PortraitCareer.page(c)
    for title in ('恢复训练值','回复训练值','TP不足','训练值不足'):
        assert page(title).text==title
    with pytest.raises(Halt):
        page('使用道具确认')
    c.state['refill_flow']=dict(stage='selected',kind='tp_items')
    assert page('使用道具确认回复训练值')
    for text in ('确认支付','购买宝石','确认放弃','删除确认','账号在别处登录'):
        with pytest.raises(Halt):
            page('回复训练值'+text)
    c.tp_left={}
    with pytest.raises(tp.Hold) as error:
        page('训练值不足')
    assert type(error.value) is tp.Hold
