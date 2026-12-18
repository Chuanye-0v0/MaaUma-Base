"""Offline CN OCR/layout replay for the inheritance picker. No device or live account."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
with backend_imports(ROOT / 'pacer/backend'):
    from core.auto_trainer.parent_picker import ParentPicker, _portraits


GREEN = (55, 205, 118)
DEFAULT = ('102601', 10261)
OTHER = ('101501', 13857)


def label(text, x, y):
    return {'text': text, 'confidence': .99, 'bbox': [x-35, y-11, x+35, y+11]}


def target(pair=DEFAULT):
    return {'variant_id': pair[0], 'score': pair[1], 'source': 'own'}


def summary(empty=()):
    frame = np.full((1280, 720, 3), 240, np.uint8)
    items = [label('选择继承优俊少女', 135, 40), label('第1人', 60, 662),
             label('第2人', 400, 662), label('自动选择', 500, 970)]
    for side, cx in [('left', 111), ('right', 453)]:
        if side in empty:
            cv2.rectangle(frame, (cx-17, 795), (cx+17, 805), GREEN, -1)
            cv2.rectangle(frame, (cx-5, 783), (cx+5, 817), GREEN, -1)
        else:
            items.append(label('更改', cx+70, 887))
    return frame, items


def grid(*pairs, chosen=None, borrowed=False):
    frame = np.full((1280, 720, 3), 240, np.uint8)
    items = [label('选择继承优俊少女', 135, 40), label('名人堂优俊少女', 180, 586),
             label('借用', 540, 586), label('评价', 473, 1000), label('确定', 360, 1080)]
    cx = 540 if borrowed else 180
    cv2.rectangle(frame, (cx-150, 560), (cx+150, 610), GREEN, -1)
    for index, (key, points) in enumerate(pairs):
        x, y = 223+index*133, 699
        template = dict(_portraits())[key]
        frame[y-51:y+51, x-51:x+51] = cv2.resize(template, (102, 102))
        items.append(label(f'{points:,}', x, y+73))
        if chosen == index:
            for dx, dy in ((-49, -49), (-49, 49), (49, 49)):
                cv2.circle(frame, (x+dx, y+dy), 11, GREEN, -1)
            cv2.rectangle(frame, (215, 1040), (510, 1110), GREEN, -1)
    return frame, items


def send(picker, screen, action, **kwargs):
    record = picker.analyze(*screen, **kwargs)
    assert record['state'] == record['parent_action'] == action, record
    picker.submitted(action)
    assert picker.pending_action == action
    return record


@pytest.mark.parametrize('empty', [(), ('left',)])
def test_one_parent_selected_by_score_and_portrait(empty):
    p = ParentPicker({'left': target()})
    action = send(p, summary(empty), 'parent_open')
    assert action['center'] == ([111, 800] if empty else [181, 887])
    assert p.analyze(*summary(empty))['state'] == 'wait'
    row = grid(('102601', 11229), DEFAULT)
    assert send(p, row, 'parent_select', scale=2.)['center'] == [712, 1398]
    assert p.analyze(*row)['state'] == 'wait'
    send(p, grid(('102601', 11229), DEFAULT, chosen=1), 'parent_confirm')
    assert not p.complete
    assert p.analyze(*summary()) is None
    assert p.complete and not p.pending_action


def test_both_sides_only_own_and_preserve_order():
    p = ParentPicker({'right': target(OTHER), 'left': target()})
    assert send(p, summary(), 'parent_open')['parent_side'] == 'left'
    send(p, grid(DEFAULT, chosen=0), 'parent_confirm')
    assert send(p, summary(), 'parent_open')['parent_side'] == 'right'
    # The previously active rental tab must be switched back to own.
    assert send(p, grid(OTHER, borrowed=True), 'parent_switch_tab')['center'] == [180, 586]
    send(p, grid(OTHER), 'parent_select')
    send(p, grid(OTHER, chosen=0), 'parent_confirm')
    assert p.analyze(*summary()) is None and p.complete


def test_does_not_pick_by_column_or_score_alone():
    p = ParentPicker({'left': target()})
    send(p, summary(), 'parent_open')
    wrong = (OTHER[0], DEFAULT[1])
    swipe = send(p, grid(wrong), 'parent_scroll')
    assert swipe['gesture'][1] > swipe['gesture'][3]
    assert send(p, grid(wrong, DEFAULT), 'parent_select')['center'] == [356, 699]


def test_duplicate_score_and_costume_stop_on_same_page():
    p = ParentPicker({'left': target()})
    send(p, summary(), 'parent_open')
    assert p.analyze(*grid(DEFAULT, DEFAULT))['reason'] == 'parent_candidate_ambiguous'
    assert not p.complete


def test_no_score_or_fee_authority():
    assert ParentPicker({'left': {'variant_id': DEFAULT[0]}}).analyze(*summary())['reason'] == 'parent_score_missing'
    rental = ParentPicker({'right': {**target(), 'source': 'friend'}})
    assert rental.analyze(*summary())['reason'] == 'parent_rental_requires_user'
    picker = ParentPicker({'right': target()})
    send(picker, summary(), 'parent_open')
    frame, tokens = grid(DEFAULT, chosen=0)
    assert picker.analyze(frame, tokens+[label('是否借用', 350, 530)])['reason'] == 'parent_rental_requires_user'


def test_missing_target_bounded_search():
    p = ParentPicker({'left': target()})
    send(p, summary(), 'parent_open')
    screen = grid(OTHER)
    actions = []
    for _ in range(10):
        item = p.analyze(*screen)
        if item['state'] == 'unknown':
            break
        if 'parent_action' in item:
            actions.append(item['gesture'])
            p.submitted(item['parent_action'])
    assert item['reason'] == 'parent_not_found'
    assert len(actions) == 2 and actions[0][1] > actions[0][3] and actions[1][1] < actions[1][3]


def test_unrelated_screen_and_disabled_plan():
    assert ParentPicker(None).analyze(*summary()) is None
    p = ParentPicker({'left': target()})
    assert p.analyze(summary()[0], [label('选择养成优俊少女', 120, 30)]) is None
    assert p.analyze(*grid(DEFAULT))['reason'] == 'parent_chooser_unbound'
    with pytest.raises(ValueError, match='not_authorized'):
        p.submitted('parent_confirm')


def test_cn_lending_caption_and_partial_score_nudge():
    picker = ParentPicker({'left': target()})
    send(picker, summary(), 'parent_open')
    frame, lines = grid(OTHER)
    frame[552:685] = 240
    cv2.rectangle(frame,(30,638),(350,677),GREEN,-1)
    lines[2] = label('出借', 530, 658)
    lines[1] = label('优俊少女名人堂', 190, 658)
    lines.append(label(f'{DEFAULT[1]:,}', 223, 760))
    adjust = send(picker, (frame, lines), 'parent_scroll')
    assert adjust['gesture'][3] > adjust['gesture'][1]
    assert adjust['partial_score']
    assert send(picker, grid(DEFAULT), 'parent_select')['parent_candidate']['variant_id'] == DEFAULT[0]


def test_favourite_badge_can_cover_the_upper_left_arc():
    picker = ParentPicker({'left': target()})
    send(picker, summary(), 'parent_open')
    send(picker, grid(DEFAULT), 'parent_select')
    frame, lines = grid(DEFAULT, chosen=0)
    x,y = 223,699
    cv2.rectangle(frame,(x-67,y-65),(x-32,y-33),(221,61,173),-1)
    cv2.rectangle(frame,(x-71,y-52),(x-59,y-33),GREEN,-1)
    cv2.rectangle(frame,(x-51,y-66),(x-36,y-57),GREEN,-1)
    send(picker,(frame,lines),'parent_confirm')
