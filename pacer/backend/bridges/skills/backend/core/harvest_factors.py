"""Local factor recognition, weighted choice and bounded reroll policy.

The first result is free. Additional costs come only from fresh recognized
controls, never from a hardcoded monthly-card cost schedule. This module does
not touch devices; the existing harvest executor owns every dispatched input.
"""
from __future__ import annotations
import math
import re
from functools import lru_cache
from types import MappingProxyType
import cv2
import numpy as np
FACTOR_NAVIGATION = frozenset({'open_factor_choices','continue_factor_choices',
                                'return_to_factor_rolls','enter_factor_picker',
                                'factor_card_older','factor_card_newer'})
FACTOR_ACTIONS = FACTOR_NAVIGATION | {'factor_reroll', 'confirm_factor_reroll', 'cancel_factor_reroll', 'select_original_factors', 'select_new_factors'}

def normalize(text):
    return re.sub('[\\s○〇◎！!。，,、]', '', str(text))

def score_factors(rows, profile):
    from .factor_goals import scoring_rules
    rules = {r['key']: r for r in scoring_rules(profile)}
    stars = profile['star_weights']
    parts = []
    for row in rows:
        count = row.get('stars')
        rule = rules.get(row.get('key'))
        if rule is None or type(count) is not int or (not 1 <= count <= 3) or (count < rule['min_stars']):
            continue
        contribution = rule['scores'][count - 1] if 'scores' in rule else rule['weight'] * stars[count - 1]
        if not math.isfinite(contribution):
            raise ValueError('factor_score_invalid')
        parts.append(dict(key=row['key'], stars=count, score=contribution))
    # A different row order must not break a tie between the same white skills.
    return dict(score=math.fsum(p['score'] for p in parts), contributions=parts)

def prefer_new(original, new, profile, targets=None):
    """Equal scores keep the already-retained result; no unnecessary change."""
    from core.factor_goals import factor_rank
    def rank(rows):
        return factor_rank(rows, score_factors(rows, profile)['score'], profile, targets)
    return rank(new) > rank(original)

def factor_signature(rows):
    return sorted(((r['key'], r['stars']) for r in rows))

def _stars(image, cy):
    crop = image[max(0, cy - 20):min(image.shape[0], cy + 21), 520:646]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    # Green inheritance rows can have a hue of 42 across the entire strip.
    # Keep gold stars distinct from that background.
    high=34 if _row_kind(image,cy)=='green' else 42
    mask = cv2.inRange(hsv, np.array([12, 105, 160]), np.array([high, 255, 255]))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    blobs = [s for s in stats[1:] if 70 <= s[cv2.CC_STAT_AREA] <= 900 and 8 <= s[cv2.CC_STAT_WIDTH] <= 34 and (8 <= s[cv2.CC_STAT_HEIGHT] <= 40)]
    return len(blobs) if 1 <= len(blobs) <= 3 else None

def _row_kind(image, cy):
    h, s, v = cv2.cvtColor(image[max(0, cy - 3):cy + 4, 350:430], cv2.COLOR_BGR2HSV).reshape(-1, 3).mean(axis=0)
    if s > 70 and 85 < h < 120:
        return 'blue'
    if s > 50 and 135 < h < 179:
        return 'pink'
    if s > 70 and 30 < h < 85:
        return 'green'
    return 'white'

@lru_cache(maxsize=4)
def _index_labels(items):
    """Cache only catalog data. Per-run weights and OCR observations stay local."""
    by_name = {}
    for name,key in items:
        by_name.setdefault(normalize(name), []).append(key)
    return MappingProxyType({name: tuple(keys) for name, keys in by_name.items()})


def catalog_labels(library):
    return _index_labels(tuple((r['name'],r['key']) for r in library['factors']))


def read_factors(image, tokens, library, profile=None):
    """Names from row OCR, filled stars from pixels; no fuzzy identity guessing."""
    by_name = catalog_labels(library)
    requirements = (profile or {}).get('requirements', {})
    white = requirements.get('white', {})
    white_custom = {normalize(rule['key'][7:]): rule['key'] for group in white.get('groups', [])
                    for rule in group if rule['key'].startswith('custom:')}
    weighted_custom = {}
    for rule in (profile or {}).get('weights', []):
        if rule['key'].startswith('custom:') and rule['key'] not in white_custom.values():
            weighted_custom.setdefault(normalize(rule['key'][7:]), []).append(rule['key'])

    def lookup(text, kind):
        if kind == 'white' and text in white_custom:
            return [white_custom[text]]
        known = by_name.get(text, ())
        custom = [k for k in known if k.startswith('custom:')] + weighted_custom.get(text, [])
        return custom or [k for k in known if k.startswith(kind + ':')]

    rows = []
    unknown = []
    for token in tokens:
        box = token.get('bbox', [])
        if len(box) != 4 or not 45 <= box[0] < 480 or (not 145 <= box[1] < 900) or (box[2] > 510):
            continue
        cy = int((box[1] + box[3]) / 2)
        count = _stars(image, cy)
        if count is None:
            continue
        name = normalize(token.get('text', ''))
        name = re.sub(r'^(?:指定因子|指定)+|(?:指定因子|指定)+$', '', name)
        if not name:
            continue
        if token.get('confidence', 0) < 0.85:
            unknown.append(dict(name=name, stars=count, y=cy, reason='factor_name_low_confidence'))
            continue
        kind = _row_kind(image, cy)
        matches = lookup(name, kind)
        if len(set(matches)) != 1:
            stripped = re.sub(r'^[O0QoD°•·\-_]+', '', name)
            if stripped and stripped != name:
                matches = lookup(stripped, kind)
        if kind == 'green' and len(set(matches)) != 1:
            matches = ['green:' + name]
        if len(set(matches)) != 1 and kind == 'white' and len(name) >= 2 and re.search(r'[\u4e00-\u9fff]', name):
            matches = ['white:' + name]
        if len(set(matches)) != 1:
            unknown.append(dict(name=name, stars=count, y=cy))
            continue
        rows.append(dict(key=matches[0], name=name, stars=count, y=cy, confidence=token['confidence']))
    last = max((r['y'] for r in rows), default=900)
    tail = image[min(900, last + 45):915, 80:635]
    complete = bool(rows) and tail.size > 0 and (tail.shape[0] >= 45) and (float(np.mean(np.min(tail, axis=2) > 225)) > 0.85) and (not unknown) and (len({r['key'] for r in rows}) == len(rows))
    return dict(rows=rows, unknown=unknown, complete=complete)

def observe_factor_controls(image, tokens, observed, context, library, *, ocr=None):
    """Enrich only owned result/modal pages; unconfigured harvest stays unchanged."""
    preset = context.get('harvest_preset') or {}
    profile = preset.get('factor_profile')
    if not profile or context.get('mode') != 'harvest' or (not context.get('harvest_active')):
        return observed
    good = [t for t in tokens if t.get('confidence', 0) >= 0.95 and len(t.get('bbox', [])) == 4]

    def one(names, roi):
        found = [t for t in good if normalize(t.get('text', '')) in {normalize(n) for n in names} and roi[0] <= t['bbox'][0] and (roi[1] <= t['bbox'][1]) and (t['bbox'][2] <= roi[2]) and (t['bbox'][3] <= roi[3])]
        return found[0] if len(found) == 1 else None

    def add(action, token):
        if token is None:
            return
        from core.autonomous_training.harvest_observer import _control_enabled
        b = token['bbox']
        patch = image[max(0, b[1] - 5):min(image.shape[0], b[3] + 5), max(0, b[0] - 10):min(image.shape[1], b[2] + 10)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV) if patch.size else None
        white = float(np.mean((hsv[:, :, 1] < 35) & (hsv[:, :, 2] > 220))) if hsv is not None else 0
        if action == 'factor_reroll':
            from core.factor_pages import reroll_card_enabled
            if not reroll_card_enabled(image,b):
                return
        elif not (_control_enabled(image, token) or white > 0.58):
            return
        observed['actions'][action] = dict(point=[int((b[0] + b[2]) / 2), int((b[1] + b[3]) / 2)])
    modal = one(['重新获得因子确认', '重新获取因子确认'], (110, 150, 610, 450))
    if modal is not None:
        observed.pop('factor_sheet_kind',None)
        observed.update(page='factor_reroll_confirm', actions={})
        add('confirm_factor_reroll', one(['确定', '确认', '重新获得因子', '重新获取因子'], (390, 750, 650, 1240)))
        add('cancel_factor_reroll', one(['取消'], (60, 750, 340, 1240)))
    elif observed.get('page') != 'factor_result':
        return observed
    if observed.get('factor_sheet_kind') in ('picker_notice','extra_roll_notice'):
        return observed
    if observed.get('page') == 'factor_result':
        from .factor_pages import factor_tokens,mark_view
        enriched=factor_tokens(image,tokens,ocr,library)
        observed['factor_observation'] = read_factors(image,enriched,library,profile)
        mark_view(image,observed['factor_observation'],profile,goals=bool(context.get('factor_goal')))
        if observed.get('factor_sheet_kind') == 'picker':
            return observed  # Carousel titles are not legacy comparison buttons.
        add('factor_reroll', one(['重新获得因子', '重新获取因子'], (40, 1080, 360, 1240)))
        # The first page has no picker title. Multi-roll counters/pass labels
        # identify this format before the first draw, even on a short sheet.
        if 'factor_reroll' in observed['actions'] and 'confirm_factors' in observed['actions']:
            observed['factor_multi_offer'] = any(
                re.search(r'还可重新(?:获得|获取)[1-9][0-9]*次|重新(?:获得|获取)因子通行证生效中|额外重新(?:获得|获取)[1-9][0-9]*次',
                          normalize(t['text']))
                for t in tokens if t.get('confidence',0)>=.8 and len(t.get('bbox',()))==4
                and t['bbox'][0]<360 and 1080<=t['bbox'][1]<=1245)
        for action, names in [('select_original_factors', ['原来的因子', '原因子']), ('select_new_factors', ['新获得的因子', '新因子'])]:
            add(action, one(names, (50, 80, 670, 240)))
    from core.factor_pages import visible_cost,price_lines
    roi=(40,400,680,1150) if modal is not None else (40,1120,360,1245)
    cost=visible_cost(tokens,roi)
    if cost is None and modal is None and 'factor_reroll' in observed['actions']:
        from .factor_pages import verified_zero_cost
        if verified_zero_cost(image, tokens, ocr):
            cost=dict(resource='free',amount=0)
    if modal is not None:
        from .factor_pages import free_reroll_balance
        pending_free=(context.get('factor_selection') or {}).get('pending')=={'resource':'free','amount':0}
        if free_reroll_balance(image,tokens,ocr,pending_free=pending_free):
            cost=dict(resource='free',amount=0)
        lines=price_lines(tokens,roi)
        # Identical balances on an active pass mean free. Only a clearly
        # labelled TP preview may authorize a positive balance delta.
        holder=next((line for line in lines if '持有' in line), '')
        amounts=[int(n) for n in re.findall(r'[0-9]+',holder)]
        label=''.join(lines)
        if len(amounts)==2:
            delta=amounts[0]-amounts[1]
            jewels=bool(re.search('宝石|萝卜|钻石',label))
            if not jewels and delta==0 and '通行证生效中' in label and cost is None:
                cost=dict(resource='free',amount=0)
            elif not jewels and delta==30 and re.search('训练值|体力|TP',label) and cost is None:
                cost=dict(resource='tp',amount=30)
            if cost and cost['amount']!=delta:cost=None
    observed['factor_reroll_cost']=cost
    return observed

def _affordable(cost, preset, state):
    from core.harvest_presets import MAX_PAID_ROLLS
    if not isinstance(cost, dict) or set(cost) != {'resource', 'amount'}:
        return False
    resource, amount = (cost['resource'], cost['amount'])
    if resource not in ('free', 'tp', 'jewel'):
        return False
    if 'reroll_sources' in preset:
        sources = preset['reroll_sources']
        if not isinstance(sources, dict) or sources.get(resource) is not True:
            return False
        # A TP opt-in covers exactly one confirmed 30 TP purchase per
        # career. Never infer the price, convert to jewels or refill TP.
        if resource == 'tp' and (amount != 30 or state.get('tp_spent', 0) != 0):
            return False
        if resource == 'jewel' and preset.get('jewel_budget', 0) > 100:
            return False
    if resource == 'free':
        return type(amount) is int and amount == 0
    # An extra event draw cannot grant a fifth paid input. Historical
    # checkpoints without a free receipt count prior rolls as paid.
    rolls = state.get('rolls', 0)
    free_rolls = state.get('free_rolls', 0)
    if type(free_rolls) is not int or not 0 <= free_rolls <= rolls or rolls - free_rolls >= MAX_PAID_ROLLS:
        return False
    if type(amount) is not int or amount <= 0:
        return False
    return state.get(resource + '_spent', 0) + amount <= preset.get(resource + '_budget', 0)

def _visible_choice_matches(state,observed):
    """Use the selected card number AND its upper rows. No confirmation by score alone."""
    idx=observed.get('factor_card')
    if type(idx) is not int or idx!=state.get('best_roll',0):
        return False
    expected=(state.get('retained') or {}).get('rows') or []
    actual=(observed.get('factor_observation') or {}).get('rows') or []
    if not expected or len(actual)<min(3,len(expected)):
        return False
    return factor_signature(actual[:3])==factor_signature(expected[:3])



def defer_to_picker(observed, context, *, before_scroll=False):
    # A legacy comparison discards a group at every draw. Only a carousel
    # keeps every card until the end. Explicit stop goals still need early reads.
    from .factor_goals import allows_factor_reroll
    from .harvest_presets import effective_rerolls
    preset = context.get('harvest_preset') or {}
    profile = preset.get('factor_profile') or {}
    state = context.get('factor_selection') or {}
    controls = observed.get('actions', {})
    has_targets = context.get('factor_goal') or profile.get('requirements')
    if (has_targets and not state.get('defer_scoring')
            and (before_scroll or (observed.get('factor_observation') or {}).get('complete'))):
        return False
    if (context.get('visible_settlement') or context.get('picker_entry')
            or not allows_factor_reroll(profile) or not effective_rerolls(preset)
            or {'select_original_factors','select_new_factors'}.intersection(controls)):
        return False
    if observed.get('factor_sheet_kind') in ('rerolled','last_reroll'):
        return bool(state.get('rolls') and 'open_factor_choices' in controls)
    return bool(not state.get('rolls') and observed.get('factor_multi_offer')
                and 'factor_reroll' in controls and 'confirm_factors' in controls
                and _affordable(observed.get('factor_reroll_cost'),preset,state))


def _ready_for_picker(state):
    return (state.get('defer_scoring') and state.get('multi_result') and state.get('rolls')
            and state.get('limit_reason') and not state.get('pending')
            and not state.get('needs_comparison') and not state.get('confirmation_submitted'))


def _picker_end(observed, state):
    # The receipt count is a lower bound when a player also drew manually.
    # The card count never increases the spending budget.
    last = (state.get('picker_scan') or {}).get('last')
    if last is not None:
        return last
    return max(state.get('rolls',0), observed.get('factor_last_card',0)) or None


def _has_winner(state):
    return (not state.get('defer_scoring') and not state.get('picker_scan') and state.get('multi_result') and state.get('done') and state.get('retained')
            and not state.get('pending') and not state.get('needs_comparison'))


def _same_target_with_glare(state, observed):
    """Allow a lost star or incomplete rows, never a conflicting card identity."""
    expected = (state.get('retained') or {}).get('rows', [])[:3]
    actual = (observed.get('factor_observation') or {}).get('rows', [])[:3]
    stars = {r['key']: r['stars'] for r in expected}
    # The title is authoritative during a partial read. A consistently
    # different full set must not silently be confirmed as the old result.
    if not actual:
        return True  # Only after three independent reads of this exact title.
    shared = [r for r in actual if r['key'] in stars]
    return bool(shared and (len(shared) >= 2 or all(abs(stars[r['key']]-r['stars']) <= 1 for r in shared))
                and (len(shared) == len(expected) or len(actual) < len(expected)
                     or not (observed.get('factor_observation') or {}).get('complete')))


def prepare_picker(device, observed, stop=None, *, dispatch=False):
    """Only re-read this sheet. No arrows, confirmation, or reroll are sent."""
    if observed.get('factor_sheet_kind') != 'picker' and not (
            dispatch and observed.get('page') in ('loading','unknown')):
        return observed
    state = device.context.get('factor_selection') or {}
    if state.get('pending') or state.get('confirmation_submitted'):
        return observed
    from .factor_pages import whole_list
    import time
    target = state.get('best_roll', 0) if _has_winner(state) else None
    stable = 0
    last_edge = None
    for attempt in range(6):
        if attempt:
            if stop is None:
                time.sleep(.22)
            elif stop.wait(.22):
                raise RuntimeError('operator_stop')
            observed = device.capture()
        if observed.get('endpoint') != device.endpoint:
            raise RuntimeError('factor_source_device_changed')
        if observed.get('page') != 'factor_result' or observed.get('factor_sheet_kind') != 'picker':
            if observed.get('page') in ('loading', 'unknown'):
                stable = 0
                last_edge = None
                continue
            return observed
        active = observed.get('factor_card')
        actions = observed.get('actions', {})
        if type(active) is not int or active < 0 or 'confirm_factors' not in actions:
            stable = 0
            last_edge = None
            continue
        if active > state.get('picker_last',state.get('rolls',0)):
            target = None
        if target is not None:
            if active != target:
                stable = 0
                direction = 'factor_card_older' if active > target else 'factor_card_newer'
                if direction in actions:
                    return observed
                continue
            if _visible_choice_matches(state, observed):
                return observed
            stable += 1
            if stable >= 3 and _same_target_with_glare(state, observed):
                return dict(observed, rechecked_picker_card=active)
            continue
        if dispatch:
            return observed
        # Scan only in an active, configured settlement. Ordinary carousel
        # navigation never needs another vertically scrolled factor list.
        if not (device.context.get('harvest_preset') or {}).get('factor_profile'):
            return observed
        scan = state.get('picker_scan') or {}
        last = _picker_end(observed, state)
        if last is not None and not scan.get('cards') and active < last:
            if 'factor_card_newer' in actions:
                return observed
            continue
        if active and 'factor_card_older' not in actions:
            continue
        if last is None and 'factor_card_newer' not in actions:
            if active == 0:
                continue
            if last_edge != active:
                last_edge = active
                continue
        elif last is None:
            return observed
        packet = observed.get('factor_observation') or {}
        if not packet.get('complete') and packet.get('rail'):
            observed = whole_list(device, observed, picker=True)
            if observed.get('factor_card') != active or observed.get('factor_sheet_kind') != 'picker':
                continue
            packet = observed.get('factor_observation') or {}
        if packet.get('complete') and packet.get('rows'):
            return observed
    return observed


def _scan_picker(observed, context):
    """Find the newest edge, scan back to the original, then return to the winner."""
    from core.factor_goals import factor_rank
    from core.autonomous_training.harvest_direct_settlement import completion_is_bound
    profile = (context.get('harvest_preset') or {}).get('factor_profile')
    state = context.get('factor_selection') or {}
    if (not profile or context.get('mode') != 'harvest' or not context.get('harvest_active')
            or not completion_is_bound(context, observed.get('endpoint'))
            or context.get('factors_requested') or context.get('factor_choice_submitted')
            or state.get('pending') or state.get('confirmation_submitted')):
        raise RuntimeError('factor_choices_unbound')
    if not state:
        state = context['factor_selection'] = _new_selection()
    scan = state.setdefault('picker_scan', {'cards':{}})
    state['done'] = False  # No final selection until every card has been read.
    if observed.get('factor_sheet_kind') == 'picker_notice':
        return 'continue_factor_choices'
    active = observed.get('factor_card')
    if type(active) is not int or active < 0:
        raise RuntimeError('factor_card_not_identified_after_retry')
    if not scan.get('cards') and active == 0 and 'factor_card_newer' not in observed.get('actions', {}):
        raise RuntimeError('factor_picker_arrow_not_visible')
    last = _picker_end(observed, state)
    if not scan['cards'] and ((last is not None and active < last)
                             or (last is None and 'factor_card_newer' in observed.get('actions', {}))):
        scan.update(cursor=active, action='factor_card_newer')
        return 'factor_card_newer'
    last = scan.setdefault('last', active if last is None else last)
    if active > last or (active < last and str(active+1) not in scan['cards']):
        raise RuntimeError('factor_picker_card_skipped')
    parsed = observed.get('factor_observation') or {}
    if not parsed.get('complete') or not parsed.get('rows'):
        raise RuntimeError('factor_picker_list_incomplete_after_retry')
    rows = parsed['rows']
    score = score_factors(rows, profile)
    rank = factor_rank(rows, score['score'], profile, context.get('factor_goal'))
    scan['cards'][str(active)] = dict(rows=rows, rank=list(rank), **score,
        frame_sha256=observed.get('frame_sha256'), screenshot_path=observed.get('screenshot_path'))
    if active:
        scan.update(cursor=active, action='factor_card_older')
        return 'factor_card_older'
    cards = scan['cards']
    best = max(range(last+1), key=lambda n:cards[str(n)]['rank'])
    keep = cards[str(best)]
    state.update(multi_result=True, done=True, needs_comparison=False, best_roll=best,
                 picker_last=last, picker_scores=[cards[str(n)]['score'] for n in range(last+1)],
                 retained=keep, target_met=bool(any(keep['rank'][:2])), limit_reason='picker_scored')
    state['history'] = [dict(roll=n, **cards[str(n)]) for n in range(last+1)]
    state.pop('defer_scoring', None)
    state.pop('picker_scan')
    return _picker_action(observed, state)


def _picker_action(observed,state):
    kind=observed.get('factor_sheet_kind')
    scan = state.get('picker_scan')
    if scan and not state.get('pending') and not state.get('confirmation_submitted'):
        if kind == 'picker_notice':
            return 'continue_factor_choices'
        if (kind == 'picker' and type(observed.get('factor_card')) is int
                and observed['factor_card'] == scan.get('cursor')
                and scan.get('action') in ('factor_card_newer','factor_card_older')):
            return scan['action']
        raise RuntimeError('factor_navigation_changed')
    if kind in ('rerolled','last_reroll') and _ready_for_picker(state):
        return 'open_factor_choices'
    if not _has_winner(state):
        raise RuntimeError('factor_choices_unbound')
    if kind in ('rerolled','last_reroll'):
        return 'open_factor_choices'
    if kind=='picker_notice':
        return 'continue_factor_choices'
    active=observed.get('factor_card')
    best=state.get('best_roll',0)
    last=state.get('picker_last',state.get('rolls',0))
    if (kind!='picker' or type(active) is not int or type(best) is not int
            or not 0<=active<=last or not 0<=best<=last):
        raise RuntimeError('factor_card_not_identified')
    if active!=best:
        return 'factor_card_older' if active>best else 'factor_card_newer'
    if not _visible_choice_matches(state,observed) and not (
            observed.get('rechecked_picker_card') == best and _same_target_with_glare(state, observed)):
        raise RuntimeError('factor_card_result_mismatch')
    return None  # The normal confirm_factors -> confirm_factor_choice route owns the final input.


def _extra_roll_action(context):
    from core.harvest_presets import effective_rerolls
    state = context.get('factor_selection') or {}
    if not (_has_winner(state) or _ready_for_picker(state)) or state.get('confirmation_submitted'):
        raise RuntimeError('factor_choices_unbound')
    preset = context.get('harvest_preset') or {}
    # Returning is free. Only the next result and cost confirmation can
    # authorize a draw. Never bounce on a price we cannot use or read.
    if (state.get('limit_reason') == 'reroll_unavailable_or_budget'
            and state.get('rechecked_extra_roll') != state['rolls']
            and state['rolls'] < effective_rerolls(preset)
            and _affordable(dict(resource='free',amount=0), preset, state)):
        return 'return_to_factor_rolls'
    return 'enter_factor_picker'


def next_factor_action(observed, context):
    kind=observed.get('factor_sheet_kind')
    state=context.get('factor_selection') or {}
    if kind not in ('picker','picker_notice') and ('picker_scan' in state or 'picker_last' in state):
        raise RuntimeError('factor_picker_scope_only')
    if kind == 'extra_roll_notice':
        return _extra_roll_action(context)
    if kind in ('picker','picker_notice'):
        active=observed.get('factor_card')
        if (not _has_winner(state) or type(active) is int and
                active > state.get('picker_last',state.get('rolls',0))):
            return _scan_picker(observed,context)
        return _picker_action(observed,state)
    if observed.get('page') == 'factor_result' and not state.get('pending'):
        # A draw receipt owns the budget, while the final cards own the scores.
        if defer_to_picker(observed,context):
            state = context.setdefault('factor_selection', _new_selection())
            state['defer_scoring'] = True
            if state['rolls']:
                state.update(multi_result=True, needs_comparison=False)
            if not state.get('done'):
                action = _draw_action(observed, context['harvest_preset'], state)
                if action:
                    return action
            if state['rolls']:
                return _picker_action(observed,state)
        elif state.get('defer_scoring') and state.get('rolls'):
            raise RuntimeError('factor_result_not_yet_identified')
    if kind in ('rerolled','last_reroll'):
        if not (state.get('rolls') and state.get('retained')):
            raise RuntimeError('factor_choices_unbound')
        if state.get('needs_comparison'):
            state['multi_result']=True
            state['needs_comparison']=False
            packet=observed.get('factor_observation') or {}
            if packet.get('complete') and packet.get('rows'):
                from core.factor_goals import factor_rank
                profile=context['harvest_preset']['factor_profile']
                current=packet['rows']
                value=score_factors(current,profile)['score']
                prior=state['retained']
                goals=context.get('factor_goal')
                if factor_rank(current,value,profile,goals)>factor_rank(prior['rows'],prior['score'],profile,goals):
                    state['retained']=dict(rows=current,score=value,screenshot_path=observed.get('screenshot_path'),
                                           frame_sha256=observed.get('frame_sha256'))
                    state['best_roll']=state['rolls']
            else:
                state.update(done=True,limit_reason='incomplete_new_list')
        elif not state.get('multi_result'):
            raise RuntimeError('factor_choices_unbound')
    action=_next_factor_action(observed,context)
    if action is None and kind in ('rerolled','last_reroll') and state.get('done'):
        return _picker_action(observed,state)
    return action


def _new_selection():
    return dict(rolls=0, tp_spent=0, jewel_spent=0, history=[], done=False)


def _next_factor_action(observed, context):
    """Retain the best proven list. Unknown costs/layouts stop paid rerolls only."""
    from core.factor_goals import allows_factor_reroll, factor_rank
    from core.harvest_presets import effective_rerolls
    preset = context.get('harvest_preset') or {}
    profile = preset.get('factor_profile')
    if not profile:
        return None
    state = context.setdefault('factor_selection', _new_selection())
    if state.get('done'):
        return None
    if state.get('pending'):
        if state.get('confirmation_submitted'):
            raise RuntimeError('factor_reroll_already_submitted')
        if observed.get('page') != 'factor_reroll_confirm':
            raise RuntimeError('factor_reroll_submission_pending')
        fresh = observed.get('factor_reroll_cost')
        if (not allows_factor_reroll(profile) or state['rolls'] >= effective_rerolls(preset)
                or fresh != state['pending'] or not _affordable(fresh, preset, state)):
            return 'cancel_factor_reroll'
        return 'confirm_factor_reroll'
    if observed.get('page') != 'factor_result':
        return None
    parsed = observed.get('factor_observation') or {}
    rows = parsed.get('rows', [])
    if not parsed.get('complete'):
        # A partial score is never a reason to replace a proven original or
        # spend more. Choose the existing result when the tab is available.
        if state.get('needs_comparison') and 'select_original_factors' in observed.get('actions',{}):
            state.update(needs_comparison=False,await_selection=True,keep_partial=True,
                         comparison_decision=dict(action='select_original_factors',
                             original_score=(state.get('retained') or {}).get('score'),
                             new_score=None,reason='incomplete_new_list'))
            return 'select_original_factors'
        state.pop('await_selection',None)
        state.pop('needs_comparison',None)
        state.update(done=True,limit_reason='factor_list_not_fully_recognized')
        state['unrecognized_factor_evidence'] = {k: observed.get(k) for k in ('screenshot_path', 'frame_sha256', 'factor_observation')}
        return None
    result = score_factors(rows, profile)
    score = result['score']
    original = state.get('retained')
    goals = context.get('factor_goal')
    # Record the new group while it is still on screen. Once the older
    # two-choice UI returns to the winner, the rejected rows are gone.
    if state.get('needs_comparison') and (not state['history'] or state['history'][-1]['roll'] != state['rolls']):
        state['history'].append(dict(roll=state['rolls'], **result, rows=rows,
            screenshot_path=observed.get('screenshot_path'), frame_sha256=observed.get('frame_sha256')))
    if state.get('needs_comparison'):
        if not {'select_original_factors', 'select_new_factors'} <= set(observed['actions']):
            if 'select_original_factors' in observed['actions']:
                state.update(needs_comparison=False,await_selection=True,keep_partial=True,
                             comparison_decision=dict(action='select_original_factors',
                                                      original_score=original.get('score'),
                                                      new_score=None,reason='incomplete_controls'))
                return 'select_original_factors'
            state.update(needs_comparison=False,done=True,limit_reason='comparison_unavailable')
            return None
        old_rank = factor_rank(original['rows'], original['score'], profile, goals)
        new_rank = factor_rank(rows, score, profile, goals)
        use_new = new_rank > old_rank
        selected = 'select_new_factors' if use_new else 'select_original_factors'
        reason = ('cycle_target' if old_rank[0] != new_rank[0] else
                  'profile_requirements' if old_rank[1] != new_rank[1] else
                  'score' if old_rank[2] != new_rank[2] else 'tie')
        state['comparison_decision'] = dict(action=selected, original_score=original['score'], new_score=score,
                                             reason=reason, original_rank=list(old_rank), new_rank=list(new_rank))
        if selected == 'select_new_factors':
            state['best_roll'] = state['rolls']
            state['retained'] = dict(rows=rows, score=score, screenshot_path=observed.get('screenshot_path'), frame_sha256=observed.get('frame_sha256'))
        state['needs_comparison'] = False
        state['await_selection'] = True
        return selected
    if state.get('await_selection'):
        state.pop('await_selection')
        if state.pop('keep_partial',False) or factor_signature(rows) != factor_signature(state['retained']['rows']):
            state.update(done=True,limit_reason='comparison_kept_without_another_roll')
            return None
    if original is None:
        state['retained'] = dict(rows=rows, score=score, screenshot_path=observed.get('screenshot_path'), frame_sha256=observed.get('frame_sha256'))
    if not state['history'] or state['history'][-1]['roll'] != state['rolls']:
        state['history'].append(dict(roll=state['rolls'], **result, rows=rows, screenshot_path=observed.get('screenshot_path'), frame_sha256=observed.get('frame_sha256')))
    retained = state['retained']
    cycle_hit, profile_hit, _ = factor_rank(retained['rows'], retained['score'], profile, goals)
    if cycle_hit or profile_hit:
        state.update(done=True, target_met=True, limit_reason='target_factors_met',
                     goal_source='cycle' if cycle_hit else 'profile')
        return None
    return _draw_action(observed, preset, state)


def _draw_action(observed, preset, state):
    from core.factor_goals import allows_factor_reroll
    from core.harvest_presets import effective_rerolls
    if not allows_factor_reroll(preset.get('factor_profile')):
        state.update(done=True, limit_reason='no_reroll_profile_or_rules')
        return None
    if 'reroll_sources' in preset and not any(preset['reroll_sources'].values()):
        state.update(done=True, limit_reason='reroll_sources_disabled')
        return None
    if state['rolls'] >= effective_rerolls(preset):
        state.update(done=True, limit_reason='configured_reroll_limit')
        return None
    cost = observed.get('factor_reroll_cost')
    if 'factor_reroll' not in observed['actions'] or not _affordable(cost, preset, state):
        state.update(done=True, limit_reason='reroll_unavailable_or_budget')
        return None
    return 'factor_reroll'

def authorize_factor_action(action, observed, context):
    from core.harvest_presets import effective_rerolls
    from desktop.umaa_public_context import endpoint as _public_endpoint
    from core.factor_goals import allows_factor_reroll
    from core.autonomous_training.harvest_direct_settlement import completion_is_bound
    if context.get('mode') != 'harvest' or not context.get('harvest_active') or (not completion_is_bound(context, observed.get('endpoint'))) or context.get('factor_choice_submitted') or (observed.get('endpoint') != _public_endpoint()) or (action not in observed.get('actions', {})):
        raise RuntimeError('factor_action_owner_unverified')
    state = context.get('factor_selection') or {}
    preset = context.get('harvest_preset') or {}
    if action in FACTOR_NAVIGATION:
        expected = (_extra_roll_action(context) if observed.get('factor_sheet_kind') == 'extra_roll_notice'
                    else _picker_action(observed,state))
        if expected != action:
            raise RuntimeError('factor_navigation_changed')
        return
    if 'picker_scan' in state or 'picker_last' in state or context.get('picker_entry'):
        raise RuntimeError('factor_picker_scope_only')
    if action in {'factor_reroll', 'confirm_factor_reroll'} and not allows_factor_reroll(preset.get('factor_profile')):
        raise RuntimeError('factor_reroll_not_requested')
    if action == 'factor_reroll':
        if 'expected_reroll_cost' in context:
            packet=observed.get('factor_observation') or {}
            current=packet.get('visible_signature') or [(r['key'],r['stars']) for r in packet.get('rows',[])]
            expected=context.get('expected_reroll_rows') or []
            if state.get('defer_scoring'):
                # Authorization depends on the same live offer and price, not
                # on transient white rows. Never turn a picker into a purchase.
                same_source = (defer_to_picker(observed, context)
                               and observed.get('factor_sheet_kind') == ('rerolled' if state['rolls'] else None))
            else:
                same_source = current and [tuple(v) for v in current]==[tuple(v) for v in expected]
            if not same_source or observed.get('factor_reroll_cost')!=context['expected_reroll_cost']:
                raise RuntimeError('factor_source_or_price_changed')
        if state.get('done') or state.get('pending') or state.get('rolls', 0) >= effective_rerolls(preset) or (not _affordable(observed.get('factor_reroll_cost'), preset, state)):
            raise RuntimeError('factor_reroll_budget_unverified')
    elif action == 'confirm_factor_reroll':
        if (observed.get('page') != 'factor_reroll_confirm' or not state.get('pending')
                or state.get('rolls', 0) >= effective_rerolls(preset) or state.get('confirmation_submitted')
                or observed.get('factor_reroll_cost') != state['pending']
                or not _affordable(observed.get('factor_reroll_cost'), preset, state)):
            raise RuntimeError('factor_reroll_cost_changed')
    elif action.startswith('select_'):
        if state.get('comparison_decision', {}).get('action') != action:
            raise RuntimeError('factor_choice_not_decided')

def mark_factor_dispatch(action, observed, context):
    """Commit intent before input; failures never manufacture a reusable budget."""
    state = context['factor_selection']
    if action == 'factor_reroll':
        state['pending'] = dict(observed['factor_reroll_cost'])
    elif action == 'confirm_factor_reroll':
        if state.get('confirmation_submitted'):
            raise RuntimeError('factor_reroll_already_submitted')
        state['confirmation_submitted'] = True

def record_factor_receipt(action, receipt, context):
    if receipt.get('performed') is not True or receipt.get('action_id') != action:
        raise RuntimeError('factor_input_outcome_unknown')
    state = context['factor_selection']
    if action == 'return_to_factor_rolls':
        state.update(done=False, rechecked_extra_roll=state['rolls'])
        state.pop('limit_reason', None)
    elif action == 'cancel_factor_reroll':
        state.pop('pending', None)
        state.update(done=True, limit_reason='reroll_cost_not_authorized')
    elif action == 'confirm_factor_reroll' or (action == 'factor_reroll'
            and state.get('pending', {}).get('resource') == 'free'
            and receipt.get('observation', {}).get('page') == 'factor_result'):
        cost = state.pop('pending')
        state.pop('confirmation_submitted', None)
        if cost['resource'] == 'free':
            state['free_rolls'] = state.get('free_rolls', 0) + 1
        else:
            state[cost['resource'] + '_spent'] += cost['amount']
        state['rolls'] += 1
        state['needs_comparison'] = True
