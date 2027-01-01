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
    from core.auto_trainer import tp_refill as reader, setup_ui_controls as controls
    from test_tp_refill_rows import menu
    image, foreground, boxes = menu(stock=False)
    monkeypatch.setattr(reader, '_foreground', lambda *_:foreground)
    monkeypatch.setattr(controls, 'button_boxes', lambda _:boxes)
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


def _make_page_with_labels(entries):
    from core.career_runtime.screen import Page
    tokens = [
        dict(text=text, confidence=.99, bbox=[x0, y - 16, x1, y + 16])
        for text, x0, x1, y in entries
    ]
    return Page(None, {'tokens': tokens})


@pytest.mark.parametrize('shortage', ['1', '15', '30'])
def test_split_cn_tp_shortage_modal_budgeted_and_disabled(tp, monkeypatch, shortage):
    from core.career_runtime.portrait import PortraitCareer
    from core.auto_trainer import tp_refill as reader, setup_ui_controls as controls
    from core.auto_trainer import ability_ocr_probe as probe
    entries = [
        ('确认', 320, 400, 390),
        ('养成所需', 180, 310, 560),
        ('训练值', 320, 420, 560),
        ('还差', 430, 500, 560),
        (shortage, 510, 550, 560),
        ('是否进行回复?', 240, 480, 630),
        ('否', 140, 220, 820),
        ('回复', 480, 560, 820),
    ]
    page_obj = _make_page_with_labels(entries)
    assert tp.is_tp_prompt(page_obj)

    c, _ = run(tp)
    c.state = {'checked_deck': True, 'entered': False}
    c.tp_left = {'tp_items': 1, 'carrots': 0}
    c.save = c.state.update
    c.eyes = Mock()
    c.dev = Mock()
    c.eyes.scan.return_value = page_obj.info
    # Budgeted: passes _read_page and recognize() returns open_tp_refill pointing at 回复.
    checked = PortraitCareer.page(c)
    assert tp.is_tp_prompt(checked)
    monkeypatch.setattr(reader, '_foreground', lambda *_: None)
    monkeypatch.setattr(probe, 'ocr_tokens', lambda *_: page_obj.info['tokens'])
    monkeypatch.setattr(controls, 'button_boxes', lambda _: [(430, 790, 180, 60)])
    monkeypatch.setattr(controls, 'visible_control', lambda *_: (520, 820))
    recognized = tp.recognize(None, None, c.tp_left, {})
    assert recognized == {'state': 'open_tp_refill', 'center': (520, 820)}

    monkeypatch.setattr(tp, 'recognize', Mock(return_value=recognized))
    assert tp.handle(c, checked)
    assert c.tap.call_args.args == ('open_tp_refill', (520, 820))

    # Disabled: raises Hold immediately with explicit TP message (not unrecognized page).
    c.tp_left = tp.freeze(None)
    with pytest.raises(tp.Hold) as err:
        PortraitCareer.page(c)
    assert type(err.value) is tp.Hold
    assert 'TP' in str(err.value)


def test_tp_prompt_resilient_to_ocr_typo_and_button_structure(tp):
    typo_page = _make_page_with_labels([
        ('确认', 320, 400, 390),
        ('养成所需', 180, 310, 560),
        ('训练值', 320, 420, 560),
        ('还美', 430, 500, 560),
        ('1', 510, 550, 560),
        ('是否进行回复?', 240, 480, 630),
        ('否', 140, 220, 820),
        ('回复', 480, 560, 820),
    ])
    assert tp.is_tp_prompt(typo_page)

    button_only_page = _make_page_with_labels([
        ('确认', 320, 400, 390),
        ('养成需要30训练值', 200, 520, 570),
        ('否', 140, 220, 820),
        ('回复', 480, 560, 820),
    ])
    assert tp.is_tp_prompt(button_only_page)

    missing_shortage = _make_page_with_labels([
        ('确认', 320, 400, 390),
        ('训练值缺少12', 240, 480, 570),
        ('否', 140, 220, 820),
        ('确定', 480, 560, 820),
    ])
    assert tp.is_tp_prompt(missing_shortage)


def test_tp_prompt_no_false_positives_and_keeps_hazard_guards(tp):
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt

    final_confirm = _make_page_with_labels([
        ('最终确认', 280, 440, 60),
        ('消耗30训练值开始养成', 180, 540, 1020),
        ('取消', 120, 260, 1180),
        ('开始养成!', 440, 600, 1180),
    ])
    assert not tp.is_tp_prompt(final_confirm)

    abandon = _make_page_with_labels([
        ('放弃', 300, 420, 380),
        ('放弃养成后', 220, 500, 560),
        ('已消耗的训练值不会返还', 180, 540, 620),
        ('取消', 120, 260, 840),
        ('放弃', 440, 600, 840),
    ])
    assert not tp.is_tp_prompt(abandon)

    hud_and_stamina_event = _make_page_with_labels([
        ('TP 70/100', 240, 400, 40),
        ('体力回复+20', 180, 420, 700),
    ])
    assert not tp.is_tp_prompt(hud_and_stamina_event)

    c, _ = run(tp)
    c.state = {'checked_deck': True, 'entered': False}
    c.dev = Mock()
    c.eyes = Mock()
    for hazard in ('确认支付', '删除确认'):
        danger_page = _make_page_with_labels([
            ('确认', 320, 400, 390),
            ('养成所需训练值还差1', 180, 540, 560),
            (hazard, 240, 480, 640),
            ('否', 140, 220, 820),
            ('回复', 480, 560, 820),
        ])
        c.eyes.scan.return_value = danger_page.info
        c.tp_left = {'tp_items': 1, 'carrots': 0}
        with pytest.raises(Halt):
            PortraitCareer.page(c)
        c.tp_left = tp.freeze(None)
        with pytest.raises(Halt):
            PortraitCareer.page(c)


@pytest.mark.parametrize("text", ["确认出售", "确认借用", "登录过期", "余额不足", "支付确认", "删除确认"])
def test_shortage_does_not_absorb_other_dialogs(tp,text):
    raw=f"训练值|{text}|还差1|是否进行回复?|取消|回复"
    assert text in tp.strip_tp_prompt(raw)
    assert not tp.is_tp_prompt(raw)
    assert not tp.is_tp_prompt("TP|余额不足")


def test_opening_unrecognized_message_includes_modal_snippet(tp):
    from core.career_runtime.portrait import PortraitCareer

    modal_page = _make_page_with_labels([
        ('确认', 320, 400, 390),
        ('某新活动说明', 220, 500, 560),
        ('取消', 140, 220, 820),
        ('确定', 480, 560, 820),
    ])
    assert PortraitCareer._opening_unrecognized_message(modal_page) == (
        '开局页面未识别，请检查当前页面（当前弹窗：某新活动说明）'
    )

    plain_page = _make_page_with_labels([
        ('背景画面', 100, 240, 200),
        ('按钮', 400, 500, 1100),
    ])
    assert PortraitCareer._opening_unrecognized_message(plain_page) == '开局页面未识别，请检查当前页面'
