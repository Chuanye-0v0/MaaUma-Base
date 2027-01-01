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
    assert tp.freeze(dict(PREF, extension=True)) == tp.freeze(PREF)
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
    from core.career_runtime.portrait import PortraitCareer
    page=SimpleNamespace(text='训练值不足', has=lambda *_:False, im=1)
    c=SimpleNamespace(plan={}, tp_left=tp.freeze(PREF), allow_start=True, log=Mock(),
                      state=dict(entry_pending=True,checked_deck=True,spent_tp=30), tap=Mock(),
                      page=lambda _:page, ready_to_spend=lambda *_:False)
    c.save=c.state.update
    c._read_page=PortraitCareer._read_page.__get__(c)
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

@pytest.mark.parametrize('enabled', [True, False])
def test_drink_button_not_tiny_count_controls_fallback(tp,monkeypatch,enabled):
    from core.auto_trainer import cut_tp_refill as reader, cut_restart_route as route
    from test_tp_refill_rows import menu
    image, foreground, boxes = menu(stock=False)
    monkeypatch.setattr(reader, '_foreground', lambda *_:foreground)
    monkeypatch.setattr(route, 'button_boxes', lambda _:boxes)
    monkeypatch.setattr(reader, '_use_enabled', lambda _,center,boxes: enabled or center[1] < 250)
    answer=tp.recognize(image,None,tp.freeze(PREF),{})
    assert answer['state']==('choose_tp_item' if enabled else 'choose_tp_carrots')


@pytest.mark.parametrize('drift', [1,8,9])
def test_carrot_selection_uses_fresh_center(tp,monkeypatch,drift):
    c,page=run(tp)
    seq=[stage('choose_tp_carrots'),dict(state='choose_tp_carrots',center=(525+drift,894))]
    monkeypatch.setattr(tp,'recognize',Mock(side_effect=seq))
    if drift>8:
        with pytest.raises(tp.Hold):
            tp.handle(c,page)
        c.tap.assert_not_called()
    else:
        assert tp.handle(c,page)
        assert c.tap.call_args.args[1]==(525+drift,894)


@pytest.mark.parametrize('echo',[{},dict(reported_resource_kind='carrots',reported_resource_delta=10)])
def test_disputed_receipt_still_closes_and_charges_original(tp,monkeypatch,echo):
    c,page=run(tp)
    c.state.update(refill_flow=dict(stage='submitted',kind='tp_items'),
                   entry_refill=dict(verified=False,kind='tp_items',amount=1))
    monkeypatch.setattr(tp,'recognize',Mock(return_value=stage('close_tp_result',**echo)))
    assert tp.handle(c,page)
    assert c.tap.call_args.args[0]=='close_tp_result'
    assert c.state['refill_flow']['stage']=='paid'
    assert c.state['entry_refill']==dict(verified=True,kind='tp_items',amount=1)
    assert c.log.event.call_args_list[0].args[0]=='tp-result-ocr'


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


def test_support_start_refill_before_final_confirmation(tp, monkeypatch):
    """CN can ask for a drink on the deck, before there is a price or entry intent."""
    from core.career_runtime.portrait import PortraitCareer
    c, _ = run(tp)
    c.state = {'checked_deck': True, 'entered': False}
    c.tp_left = {'tp_items': 1, 'carrots': 0}
    c.save = c.state.update
    c.eyes = Mock()
    c.dev = Mock()
    def frame(*labels):
        c.eyes.scan.return_value = {'tokens': [
            dict(text=text, confidence=.99, bbox=[10, y-5, 110, y+5])
            for text, y in labels
        ]}
        return PortraitCareer.page(c)
    p = frame(('还需4训练值才可开始养成', 610), ('是否回复训练值？', 670))
    confirm = stage('confirm_tp_refill', resource_kind='tp_items',
                    resource_amount=1, selected_units=1,
                    preview_resource_before=47, preview_resource_after=46)
    actions = [stage('open_tp_refill'), stage('choose_tp_item'), stage('minimize_tp_refill'),
               stage('select_one_tp_refill'), confirm, confirm,
               stage('close_tp_result', reported_resource_kind='tp_items', reported_resource_delta=1)]
    monkeypatch.setattr(tp, 'recognize', Mock(side_effect=actions))
    for _ in range(6):
        assert tp.handle(c,p)
        assert not c.state.get('entry_pending') and not c.state.get('spent_tp')
    deck=frame(('协助卡编成',182), ('开始养成！',1070), ('效果一览',1070))
    assert tp.handle(c,deck)
    assert not tp.handle(c,deck)
    assert not c.state['refill_flow']
    assert c.state['entry_refill']==dict(kind='tp_items',amount=1,verified=True)
    assert [x.args[0] for x in c.tap.call_args_list].count('confirm_tp_refill')==1
    with pytest.raises(tp.Hold):
        tp.handle(c,p)


@pytest.mark.parametrize('scope',['disabled','entered','no_deck','no_start','invalid_price','rp','deletion','pay'])
def test_early_refill_preserves_boundaries(tp, scope):
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt
    c, p=run(tp)
    c.state={'checked_deck':True}
    if scope=='disabled': c.tp_left=tp.freeze(None)
    if scope=='entered': c.state['entered']=True
    if scope=='no_deck': c.state['checked_deck']=False
    if scope=='no_start': c.allow_start=False
    if scope=='invalid_price': c.state.update(entry_pending=True, spent_tp=60)
    if scope=='rp': p.has=lambda *_:True
    if scope in ('deletion','pay'):
        c.eyes=Mock()
        c.dev=Mock()
        label='删除确认' if scope=='deletion' else '确认支付'
        c.eyes.scan.return_value=dict(tokens=[dict(text='是否回复训练值'+label,confidence=.99,bbox=[0,100,400,200])])
        with pytest.raises(Halt):
            PortraitCareer.page(c)
    else:
        with pytest.raises(tp.Hold):
            tp.handle(c,p)
    c.tap.assert_not_called()
