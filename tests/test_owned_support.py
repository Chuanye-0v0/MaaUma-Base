"""Offline tests: real catalog references and two game tile crops, simulated layouts."""
import importlib.util
import os
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'pacer/backend/core'
ASSETS = ROOT / 'backend/core/support_library/assets'
TARGET = (30161, 30160, 30153, 30173, 30178)
OLD = (30003, *TARGET[1:])
SLOTS = ((50, 260), (265, 260), (478, 260), (50, 535), (265, 535))


def _module(path):
    name = '_test_owned_support_' + path.stem
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    sys.modules[name] = obj
    spec.loader.exec_module(obj)
    return obj


owned = _module(CORE / 'auto_trainer/owned_support.py')
support = _module(CORE / 'autonomous_training/plant_support.py')
art = _module(CORE / 'support_library/art_matcher.py')


def token(text, x=200, y=32):
    return {'text': text, 'bbox': [float(x), float(y), float(x+104), float(y+27)], 'confidence': .99}


DECK = [token('协助卡编成')]
LIST = [token('选择协助卡')]


@pytest.fixture(scope='module')
def cards():
    # Source checkouts ship the thumbnail index. With release art available,
    # exercise the same tests against the complete production matcher too.
    raw = os.environ.get('MAAUMA_TEST_SUPPORT_CATALOG')
    if raw:
        path = Path(raw)
        support.CATALOG = path
        refs = {i: art.read_image(path.parent / row['image_path']) for i, row in support.catalog().items()}
    else:
        support.CATALOG = ROOT / 'backend/runs/support-card-library/catalog.json'
        refs = {}
        with np.load(ROOT / 'backend/data/support_card_index.npz', allow_pickle=False) as data:
            for key, patch in zip(data['ids'], data['templates']):
                if int(key) not in (*TARGET, 30003, 30007, 30172, 30114):
                    continue
                # Reverse the descriptor placement from support_library.card_matcher
                # for deck fixtures. No detector/matching decisions are stubbed.
                frame = np.full((400, 300, 3), 230, np.uint8)
                frame[96:312, 24:276] = cv2.resize(patch, (252, 216))
                refs[int(key)] = frame
        for key, label in ((30161, 'eagle'), (30160, 'yellow_hat')):
            refs[key] = art.read_image(ASSETS / f'initial_{label}.png')[14:190, 10:142]
    matcher = art.CardArtMatcher(refs)
    support.matcher = lambda: matcher
    return refs


def deck(cards, ids=OLD, n=7):
    image = np.full((1280, 720, 3), 243, np.uint8)
    for cid, (x, y) in zip(ids, SLOTS):
        if cid:
            image[y:y+260, x:x+196] = cv2.resize(cards[cid], (196, 260), interpolation=cv2.INTER_AREA)
    for i in range(1, 11):
        cv2.circle(image, (285+16*(i-1), 985), 5, (30, 215, 125) if i == n else (27, 155, 230), -1)
    return image


def picker(label='eagle', x=296, y=342):
    image = np.full((1280, 720, 3), 238, np.uint8)
    crop = art.read_image(ASSETS / f'initial_{label}.png')
    image[y:y+crop.shape[0], x:x+crop.shape[1]] = crop
    return image


def planner(ids=TARGET):
    return owned.OwnedSupportPlanner(deck=7, card_ids=ids, api=support)


def send(p, result, expected):
    assert result['state'] == result['support_action'] == expected
    p.submitted(result['support_action'])
    assert p.pending and p.pending_action == expected


def test_only_designated_deck_and_no_reorder(cards):
    p = planner()
    assert p.analyze(deck(cards, n=6), DECK) is None
    assert p.analyze(deck(cards), [token('选择好友协助卡')]) is None
    assert p.analyze(deck(cards, TARGET[::-1]), DECK) is None
    assert not p.pending
    assert p.analyze(picker(), LIST)['reason'] == 'support_owned_picker_unbound'
    with pytest.raises(ValueError):
        p.submitted('support_owned_open')


def test_confirmed_deck_does_not_need_title_or_ignore_wrong_group(cards):
    p = planner()
    assert p.analyze_deck(deck(cards, TARGET), []) is None
    assert p.analyze_deck(deck(cards, TARGET, n=2), [])['state'] == 'unknown'
    assert p.analyze_deck(deck(cards, TARGET, n=0), [])['state'] == 'wait'
    assert p.analyze_deck(deck(cards), [])['state'] == 'support_owned_open'


@pytest.mark.parametrize('name,card_id', [('eagle', 30161), ('yellow_hat', 30160)])
@pytest.mark.parametrize('w', [116, 132])
def test_actual_list_art_two_sizes_and_row_offsets(cards, name, card_id, w):
    src = art.read_image(ASSETS / f'initial_{name}.png')[14:190, 10:142]
    page = picker('yellow_hat' if name == 'eagle' else 'eagle')
    left, top, h = 29, 571+w%5, round(4*w/3)
    page[top:top+h, left:left+w] = cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)
    x, y, r, b = owned._find_art(page, support.matcher(), card_id, 90, 1060)
    assert abs(x+r-2*left-w) < 12
    assert abs(y+b-2*top-h) < 12


def test_replace_one_and_verify_after_animation(cards):
    p = planner()
    old = deck(cards)
    new = deck(cards, TARGET)
    action = p.analyze(old, DECK, scale=2)
    assert action['center'] == [296, 780]
    assert action['owned_support_target']['card_id'] == 30161
    send(p, action, 'support_owned_open')
    assert p.analyze(old, DECK)['state'] == 'wait'
    offer = p.analyze(picker(), LIST, scale=2)
    x, y = offer['center']
    assert 2*310 < x < 2*435 and 2*360 < y < 2*520
    send(p, offer, 'support_owned_pick')
    assert p.analyze(picker(), LIST)['state'] == 'wait'
    assert p.analyze(old, DECK)['state'] == 'wait'
    assert p.analyze(new, DECK) is None
    assert not p.pending


def test_two_changes_and_optional_chooser_confirmation(cards):
    p = planner()
    two = (30003, 30114, *TARGET[2:])
    send(p, p.analyze(deck(cards, two), DECK), 'support_owned_open')
    send(p, p.analyze(picker(), LIST), 'support_owned_pick')
    frame = picker()
    frame[1080:1160, 342:620] = (30, 215, 125)
    choice = p.analyze(frame, LIST + [token('确定', 428, 1100)])
    send(p, choice, 'support_owned_confirm')
    assert p.analyze(frame, LIST + [token('确定', 428, 1100)])['state'] == 'wait'
    other = p.analyze(deck(cards, (30161, 30114, *TARGET[2:])), DECK)
    assert other['center'] == [363, 390]
    send(p, other, 'support_owned_open')
    tile = p.analyze(picker('yellow_hat', x=65, y=662), LIST)
    assert tile['owned_support_target']['card_id'] == 30160
    send(p, tile, 'support_owned_pick')
    assert p.analyze(deck(cards, TARGET), DECK) is None


def test_same_character_replaced_at_source(cards):
    p = planner()
    current = (30003, 30007, *TARGET[2:])  # Different El Condor Pasa in slot 2.
    action = p.analyze(deck(cards, current), DECK)
    assert action['owned_support_target']['card_id'] == 30161
    assert action['center'] == [363, 390]


def test_missing_card_scrolls_both_directions_then_names_card(cards):
    p = planner()
    send(p, p.analyze(deck(cards), DECK), 'support_owned_open')
    frame = picker('yellow_hat')
    swipes = []
    for _ in range(12):
        result = p.analyze(frame, LIST)
        if result['state'] == 'wait':
            continue
        if result['state'] == 'unknown':
            break
        send(p, result, 'support_owned_scroll')
        _, y, _, end = result['gesture']
        swipes.append(end < y)
    assert swipes == [True, False]
    assert result['reason'] == 'support_owned_card_not_found'
    assert '神鹰' in result['message'] and '30161' in result['message']
    assert 'center' not in result


def test_never_accept_another_group_or_repeat_tap(cards):
    p = planner()
    send(p, p.analyze(deck(cards), DECK), 'support_owned_open')
    assert p.analyze(deck(cards, TARGET, n=3), DECK)['reason'] == 'support_owned_deck_changed'
    p.reset()
    send(p, p.analyze(deck(cards), DECK), 'support_owned_open')
    send(p, p.analyze(picker(), LIST), 'support_owned_pick')
    for _ in range(6):
        result = p.analyze(picker(), LIST)
        assert 'center' not in result
    assert result['state'] == 'unknown' and result['reason'] == 'support_owned_change_unverified'


def test_empty_slot_and_disabled_tile(cards):
    p = planner()
    empty = deck(cards, (None, *TARGET[1:]))
    send(p, p.analyze(empty, DECK+[token('＋', 95, 362)]), 'support_owned_open')
    unavailable = p.analyze(picker(), LIST+[token('编成中', 333, 401)])
    assert unavailable['reason'] == 'support_owned_card_unavailable'
    assert 'center' not in unavailable


@pytest.mark.parametrize('n, ids', [(0, TARGET), (11, TARGET), (3, TARGET[:-1]), (2, [30160]*5)])
def test_explicit_group_and_five_cards_required(n, ids):
    with pytest.raises(ValueError, match='support_owned_plan_invalid'):
        owned.OwnedSupportPlanner(deck=n, card_ids=ids, api=support)


def test_slot_without_ocr_needs_visible_empty_panel(cards):
    frame=deck(cards,(None,*TARGET[1:]))
    p=planner()
    assert p.analyze(frame,DECK)['state']=='wait'
    cv2.rectangle(frame,(52,262),(243,518),(185,160,160),3)
    assert p.analyze(frame,DECK)['state']=='support_owned_open'
    frame=deck(cards,(None,*TARGET[1:]))
    cv2.line(frame,(130,382),(166,382),(30,192,89),10)
    cv2.line(frame,(148,364),(148,400),(30,192,89),10)
    assert planner().analyze(frame,DECK)['state']=='support_owned_open'


def test_renamed_cn_group_header_below_tp_bar(cards):
    p=planner()
    header=[token('协助卡编成',32,163),token('差马',45,210)]
    send(p,p.analyze(deck(cards),header),'support_owned_open')
    send(p,p.analyze(picker(),LIST),'support_owned_pick')
    assert p.analyze(deck(cards,TARGET),header) is None
    assert not p.pending
