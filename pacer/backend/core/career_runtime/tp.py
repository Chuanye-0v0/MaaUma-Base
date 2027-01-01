"""Budgeted entry TP only. A unit covers at most one ordinary career start."""
import json
import re
from .screen import Hold

LIMITS = {'tp_items': 1000, 'carrots': 9999}
_TP_RESOURCE = re.compile(r'训练值|(?<![A-Z0-9])TP(?![A-Z0-9])')
_TP_FORBIDDEN = re.compile(
    r'竞技值|RP不足|购买|充值|支付|商城|放弃|删除|金币不足|粉丝.{0,4}不足|技能点不足|闹钟'
    r'|出售|借用确认|确认借用|登录|登陆|账号|余额不足'
)
_TP_SHORTAGE_QUESTION = re.compile(r'是否(?:进行)?(?:回复|恢复)')
PROMPT = re.compile(
    r'(?:恢复|回复|补给|补充)(?:训练值|(?<![A-Z0-9])TP(?![A-Z0-9]))'
    r'|(?:训练值|(?<![A-Z0-9])TP(?![A-Z0-9]))[\s|：:]*(?:不足|不够|已?耗尽|还差|缺少|缺乏|用完|用尽)'
    r'|还需\d*(?:点)?(?:训练值|(?<![A-Z0-9])TP(?![A-Z0-9]))'
)


def strip_tp_prompt(text):
    """Strip only matched TP shortage/refill phrases, keeping all other hazard text intact."""
    return PROMPT.sub('', str(text or ''))


def is_tp_prompt(page_or_text, *, tokens=None):
    """Universal structural + semantic check for CN TP shortage / refill modals."""
    if isinstance(page_or_text, str):
        raw_text = page_or_text
        labels = ()
    else:
        raw_text = getattr(page_or_text, 'text', '') or ''
        labels = getattr(page_or_text, 'labels', ()) or ()
    flat = re.sub(r'[\s|]+', '', raw_text).upper()
    if _TP_FORBIDDEN.search(flat):
        return False
    if PROMPT.search(raw_text) or PROMPT.search(flat):
        return True
    positioned = []
    if tokens:
        for t in tokens:
            bbox = t.get('bbox')
            if bbox and len(bbox) == 4:
                positioned.append((str(t.get('text', '')), (bbox[1] + bbox[3]) / 2))
    elif labels:
        positioned = [(str(s), y) for s, _, y in labels]
    if positioned:
        modal_entries = [(s, cy) for s, cy in positioned if 250 <= cy <= 960]
        modal_text = ''.join(re.sub(r'\s+', '', s) for s, _ in modal_entries).upper()
        if (_TP_RESOURCE.search(modal_text)
                and not _TP_FORBIDDEN.search(modal_text)
                and not re.search(r'开始养成|放弃养成|当前数据会被删除', modal_text)):
            if _TP_SHORTAGE_QUESTION.search(modal_text):
                return True
            controls = [re.sub(r'\s+', '', s) for s, cy in positioned if 590 <= cy <= 1040]
            if (any(re.fullmatch(r'回复|恢复', s) for s in controls)
                    and any(re.fullmatch(r'否|取消', s) for s in controls)):
                return True
    elif (_TP_RESOURCE.search(flat)
            and _TP_SHORTAGE_QUESTION.search(flat)
            and not _TP_FORBIDDEN.search(flat)
            and not re.search(r'体力|干劲|耐力|开始养成|放弃养成', flat)):
        return True
    return False


def freeze(value):
    if value is None:
        return dict.fromkeys(LIMITS, 0)
    if not isinstance(value, dict):
        raise Hold('请重新设置开局 TP 补给')
    caps = {}
    for kind, ceiling in LIMITS.items():
        enabled, amount = value.get(kind+'_enabled'), value.get('max_'+kind)
        if type(enabled) is not bool or type(amount) is not int or not 0 <= amount <= ceiling:
            raise Hold('开局 TP 补给开关或预算无效')
        caps[kind] = amount if enabled else 0
    return caps


def remaining(owner, index):
    """Reconstruct debits from verified preceding runs, including after resume."""
    caps = owner.plan.get('tp_budget', dict.fromkeys(LIMITS, 0))
    if (not isinstance(caps, dict) or caps.keys()!=LIMITS.keys()
            or any(type(v) is not int or not 0 <= v <= LIMITS[k] for k,v in caps.items())):
        raise Hold('本轮 TP 补给预算不完整')
    left = caps.copy()
    if not any(left.values()):
        return left
    if index != owner.batch['started'] or index != owner.batch['completed']+1:
        raise Hold('本轮 TP 补给进度不一致')
    for i in range(1,index):
        root = owner._folder(i)
        if not owner._receipt(root):
            raise Hold('上一局结算记录不完整')
        state = json.loads((root/'state.json').read_bytes())
        debit = state.get('entry_refill')
        if debit is None:
            continue
        key, amount = debit.get('kind'), debit.get('amount')
        if (debit.get('verified') is not True or key not in left or type(amount) is not int
                or not 0 < amount <= left[key]):
            raise Hold('本轮补给消费记录不完整')
        left[key] -= amount
    return left


def recognize(frame, reader, left, flow):
    from ..auto_trainer.cut_tp_refill import _foreground, _medicine_titles, analyze_tp_controls
    from ..auto_trainer.cut_restart_route import button_boxes, visible_control
    from ..auto_trainer.cut_condition_probe import ocr_tokens
    foreground = _foreground(frame, reader)
    if not foreground:
        tokens = ocr_tokens(frame, reader)
        text = ''.join(t['text'] for t in tokens)
        if (not flow and is_tp_prompt(text, tokens=tokens)
                and not re.search(r'竞技值|RP不足|支付|购买|充值|宝石|萝卜|道具|消耗(?!\d*(?:点)?(?:训练值|TP))', text)):
            controls = {'回复','恢复'}
            if PROMPT.search(text):
                controls.update(('确定','OK'))
            point = visible_control(tokens,button_boxes(frame),controls)
            if point and point[1] > 590:
                return dict(state='open_tp_refill',center=point)
        return {}
    tokens = foreground['tokens']
    result = analyze_tp_controls(frame,foreground=foreground,remaining=left,
        medicine_enabled=left['tp_items']>0,carrots_enabled=left['carrots']>0,
        selected_resource_kind=None if flow.get('stage')=='submitted' else flow.get('kind'),
        refill_selection=flow,
        unavailable_resources=flow.get('unavailable',()),returning=flow.get('stage')=='paid')
    # The recognizer checks the drink row's Use button. A missing digit on
    # a disabled row is harmless. A clipped row cannot prove unavailability.
    if (result.get('state')=='choose_tp_carrots' and left['tp_items']
            and not flow.get('unavailable') and not _medicine_titles(tokens)):
        raise Hold('未看到 TP 药一行，不会改用萝卜')
    return result


def debit_for(action, flow, left):
    kind, amount = action.get('resource_kind'), action.get('resource_amount')
    if (kind not in left or kind != flow.get('kind') or flow.get('stage') not in ('minimum','one')
            or action.get('selected_units') != 1 or type(amount) is not int or not 0 < amount <= left[kind]
            or (kind=='tp_items' and amount!=1)):
        raise Hold('补给数量或预算核对失败')
    if 'preview_resource_before' in action and action['preview_resource_before']-action['preview_resource_after']!=amount:
        raise Hold('补给前后数量与单次消耗不一致')
    return dict(kind=kind,amount=amount,verified=False)


def may_refill(career):
    """Use one entry decision for both the page guard and the action handler."""
    state = career.state
    if (not getattr(career, 'allow_start', False) or state.get('entered')
            or not state.get('checked_deck') or not any(getattr(career, 'tp_left', {}).values())):
        return False
    from ..auto_trainer.cut_tp_refill import refill_entry_allowed
    pending = state.get('entry_pending')
    price = state.get('spent_tp')
    # review-deck has already verified the support team. A shortage here
    # precedes the final confirmation, so no opening charge exists yet.
    return refill_entry_allowed(
        'starting' if pending else 'setup',
        support_start_verified=not pending and price in (None, 0),
        ordinary_start_verified=bool(pending) and price in (15, 30))


def handle(career, page):
    state = career.state
    flow = state.get('refill_flow') or {}
    if not flow and not is_tp_prompt(page):
        return False
    left = getattr(career,'tp_left',{})
    if not may_refill(career):
        raise Hold('开局 TP 不足，未启用补给或本轮额度已用完')
    debit = state.get('entry_refill')
    from .support import deck_page
    if flow.get('stage')=='paid' and (
            career.ready_to_spend(page,career.plan)
            or (not is_tp_prompt(page) and deck_page(page))):
        if not debit or debit.get('verified') is not True:
            raise Hold('补给结果未确认')
        # Resume normal deck / final-page checks. Keep the verified debit
        # for this round, even after a restart or a second shortage prompt.
        career.save(entry_pending=False,spent_tp=0,refill_flow=None)
        return True
    if debit and not flow:
        raise Hold('本局已补体一次，不重复消耗')
    if page.has('购买|充值|支付|商城|放弃|租借|删除|竞技值不足|RP不足'):
        raise Hold('补给页面包含其他消费或操作，已暂停')
    def read(p):
        return recognize(p.im,lambda im:career.eyes.engine(im,use_cls=False)[0],left,flow)
    a = read(page)
    action = a.get('state')
    if action=='wait' or (not a and flow and not is_tp_prompt(page)):
        if getattr(career,'refill_wait',0)>=5:
            raise Hold('补给结果未确认，不重复使用')
        career.refill_wait=getattr(career,'refill_wait',0)+1
        career.log.wait(.45)
        return True
    career.refill_wait=0
    point = a.get('center')
    if action=='choose_tp_carrots' and left['tp_items'] and not flow.get('unavailable'):
        # Re-read the disabled drink control before entering a premium selection.
        again=read(career.page(.16))
        fresh=again.get('center')
        if (again.get('state')!=action or not point or not fresh
                or any(abs(x-y)>8 for x,y in zip(point,fresh))):
            raise Hold('药品库存或补给页面变化，不会改用萝卜')
        point=fresh
    if not point:
        raise Hold('无法确认补给，或本轮额度不足。请检查 TP 药和萝卜额度')
    phase = flow.get('stage')
    updates = {}
    if action=='close_tp_result' and phase=='submitted' and debit:
        if (a.get('reported_resource_kind')!=debit['kind']
                or a.get('reported_resource_delta')!=debit['amount']):
            career.log.event('tp-result-ocr',reported_kind=a.get('reported_resource_kind'),
                             reported_delta=a.get('reported_resource_delta'),
                             message='补体成功，结果栏识别有偏差，按确认时的用量记账')
        updates['entry_refill']=dict(debit,verified=True)
        flow=dict(flow,stage='paid')
        label='TP 药' if debit['kind']=='tp_items' else '萝卜'
        career.log.event('tp-refill',message=f"本局已使用 {label} × {debit['amount']}，本轮该项剩余额度 {left[debit['kind']]-debit['amount']}")
    elif action=='close_tp_menu' and phase=='paid' and debit and debit.get('verified'):
        pass
    elif debit:
        raise Hold('已有补给提交记录，未重复执行')
    elif action=='open_tp_refill' and not flow:
        flow={'stage':'open'}
    elif action in ('choose_tp_item','choose_tp_carrots') and phase in (None,'open'):
        kind='tp_items' if action=='choose_tp_item' else 'carrots'
        if not left[kind]:
            raise Hold('该项补给没有可用预算')
        flow=dict(flow,kind=kind,stage='selected')
    elif (action=='dismiss_tp_unavailable' and a.get('unavailable_resource_kind')=='tp_items'
          and a.get('reason')=='tp_resource_unavailable' and flow.get('kind')=='tp_items' and left['carrots']):
        flow=dict(stage='open',unavailable=['tp_items'])
    elif action=='minimize_tp_refill' and phase=='selected':
        flow=dict(flow,stage='minimum')
    elif action=='select_one_tp_refill' and phase=='minimum':
        flow=dict(flow,stage='one')
    elif action=='confirm_tp_refill':
        charge=debit_for(a,flow,left)
        check=career.page(.18)
        if check.has('充值|购买|支付|商城|竞技值不足|RP不足'):
            raise Hold('补给确认页面发生变化')
        second=read(check)
        if (second.get('state')!=action or debit_for(second,flow,left)!=charge
                or not second.get('center') or any(abs(x-y)>5 for x,y in zip(point,second['center']))):
            raise Hold('两次补给核对不一致，未消耗')
        point=second['center']
        updates['entry_refill']=charge
        flow=dict(flow,stage='submitted')
    else:
        raise Hold('补给步骤不一致，请人工确认')
    career.log.check()
    career.save(refill_flow=flow,**updates)
    career.tap(action,point,limit=1)
    career.log.wait(.7)
    return True
