"""UAF turn-local restrictions. No screenshots, device or model needed."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.uaf_cn import training
        yield training


def screen(api, available):
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    for i, x in enumerate(api.SLOT_X):
        value = 245 if i in available else 156
        frame[1038:1107, x-49:x+49] = (value, value-20, value-50)
        frame[1050:1085, x-20:x+20] = (80, 95, 88)
        # Bright badges and linked arrows can also appear on restricted tiles.
        frame[964:997, x-50:x+14] = 255
        frame[1110:1160, x-34:x+34] = 255
    return frame


def preview(slot, **updates):
    colors = ['yellow', 'red', 'red', 'blue', 'yellow']
    row = dict(slot=slot, color=colors[slot], colors=colors, risk=2, level=29,
               gain=[8, 1, 2, 15, 0, 14], level_gain=10, cards=[], selected=True,
               stats=[600]*6, consults=2)
    row.update(updates)
    return row


def pilot(api, frames, slots, rows=None):
    host = api.Training()
    host.dev = Mock()
    host.dev.capture.side_effect = frames
    host.page = lambda delay: SimpleNamespace(im=host.dev.capture(delay))
    host.eyes = Mock()

    def read(im, boxes, *_):
        if len(boxes) == 2:
            return ['训练', '']
        assert len(boxes) == 5
        selected = next(slots)
        return ['决定' if i == selected else '' for i in range(5)]
    host.eyes.read.side_effect = read
    host.eyes.preview.side_effect = rows if rows is not None else lambda im, slot: preview(slot)
    host.log = Mock()
    host.tap = Mock()
    host.save = Mock()
    host.mark_action = Mock()
    host.state = dict(turn=15)
    host.plan = dict(max_risk=28)
    return host


def entry(tabs, index):
    return dict(decision=dict(index=index, action=f'train:{index % 5}'), tabs=tabs,
                board=dict(turn=15, consultation_remaining=2, cards=[], discipline_levels=[[29]*5]*3))


@pytest.mark.parametrize('slot', range(5))
def test_one_available_never_taps_a_dim_peer_and_resets_next_turn(api, slot):
    lock = screen(api, {slot})
    normal = screen(api, range(5))
    h = pilot(api, [lock, lock, lock] + [normal]*5, iter([slot, slot, 0]))
    tabs, current = h.gather(15)
    assert [i for i, t in enumerate(tabs) if not t.get('restricted')] == [slot]
    for i, t in enumerate(tabs):
        if i != slot:
            assert t['risk'] is None and t['gain'] is None and t['color'] == current['colors'][i]
    assert h.dev.capture.call_count == 2
    h.tap.assert_called_once_with('train-menu', (357, 999))
    h.execute_choice(entry(tabs, slot), current)
    assert h.tap.call_count == 2
    h.tap.assert_called_with('execute-'+api.SLOTS[slot], (api.SLOT_X[slot], 1062), limit=1)
    h.state['turn'] += 1
    h.tap.reset_mock()
    normal_tabs, _ = h.gather(16)
    assert not any(t.get('restricted') for t in normal_tabs)
    assert h.tap.call_count == 5 and h.dev.capture.call_count == 8


@pytest.mark.parametrize('visible', [set(), {0, 3}, {0, 1, 3}, {0, 1, 2, 3}, set(range(5))])
def test_ambiguous_brightness_uses_regular_path(api, visible):
    assert not api.restricted_training_slots(screen(api, visible), preview(3))


def test_missing_pixels_or_ocr_are_not_locks(api):
    image = screen(api, {3})
    detect = api.restricted_training_slots
    assert detect(image, preview(3)) == (0, 1, 2, 4)
    for fields in (dict(selected=False), dict(slot=5), dict(risk=None), dict(risk=101),
                   dict(risk=False), dict(color='yellow'), dict(colors=[None]*5)):
        assert not detect(image, {**preview(3), **fields})
    assert not detect(None, preview(3)) and not detect(image[1:], preview(3))
    for v in (0, 157):
        bad = image.copy()
        bad[1040:1106, 50:155] = v
        assert not detect(bad, preview(3))


def test_one_dim_frame_does_not_skip_regular_previews(api):
    normal = screen(api, range(5))
    h = pilot(api, [screen(api, {3})] + [normal]*5, iter([3, 3]))
    tabs, _ = h.gather(15)
    assert not any(t.get('restricted') for t in tabs)
    assert h.tap.call_count == 5 and h.dev.capture.call_count == 6


def test_no_confirmation_across_bad_frame_or_switch(api, monkeypatch):
    monkeypatch.setattr(api, 'visible_uaf_home', lambda page: False)
    dim = screen(api, {3})
    h = pilot(api, [screen(api, {2})] + [dim]*4, iter([2, 3, 3, 3, 3]),
              rows=[preview(2), preview(3), None, preview(3), preview(3)])
    tabs, _ = h.gather(15)
    assert h.dev.capture.call_count == 5 and h.tap.call_count == 1
    assert not tabs[3].get('restricted')


def test_unconfirmed_or_stale_target_cannot_spend_a_consult(api):
    dim = screen(api, {3})
    h = pilot(api, [dim]*2, iter([3, 3]))
    tabs, current = h.gather(15)
    h.tap.reset_mock()
    h.conversion = Mock()
    for index in (0, 15, 45):
        with pytest.raises(api.Hold):
            h.execute_choice(entry(tabs, index), current)
    h.state['turn'] = 16
    with pytest.raises(api.Hold):
        h.execute_choice(entry(tabs, 18), current)
    h.conversion.assert_not_called()
    h.tap.assert_not_called()
    h.mark_action.assert_not_called()


@pytest.mark.parametrize('target', [dict(selected=False), dict(risk=29)])
def test_recheck_before_spending_the_turn(api, target):
    dim = screen(api, {3})
    h = pilot(api, [dim]*3, iter([3, 3]), [preview(3), preview(3), preview(3, **target)])
    tabs, current = h.gather(15)
    h.tap.reset_mock()
    with pytest.raises(api.Hold):
        h.execute_choice(entry(tabs, 3), current)
    h.tap.assert_not_called()
    h.mark_action.assert_not_called()


def test_consult_preserves_linked_peers_and_only_submits_available_slot(api):
    dim = screen(api, {3})
    linked = preview(3, colors=['yellow', 'blue', 'blue', 'blue', 'yellow'])
    h = pilot(api, [dim]*3, iter([3, 3]), [preview(3), preview(3), linked])
    tabs, current = h.gather(15)
    h.tap.reset_mock()
    h.change_once = Mock(return_value=linked)
    h.execute_choice(entry(tabs, 18), current)
    h.change_once.assert_called_once_with(15, current['colors'], linked['colors'], 2, 'red', 'blue')
    h.tap.assert_called_once_with('execute-guts', (488, 1062), limit=1)


def test_selection_changed_during_consult_aborts_before_second_change(api):
    dim = screen(api, {3})
    h = pilot(api, [dim]*2, iter([3, 3]))
    tabs, current = h.gather(15)
    h.tap.reset_mock()
    h.change_once = Mock(return_value=preview(2))
    with pytest.raises(api.Hold):
        h.execute_choice(entry(tabs, 38), current)
    assert h.change_once.call_count == 1
    h.tap.assert_not_called()
    h.mark_action.assert_not_called()


@pytest.mark.parametrize('high,low,expected', [
    ('blue', None, 'blue'),
    (None, 'yellow', 'yellow'),
    ('blue', 'yellow', None),
    ('red', 'blue', None),
    (None, None, None),
])
def test_restricted_header_requires_height_and_color_agreement(api, high, low, expected):
    from core.uaf_cn.vision import _restricted_peer_color

    swatches = {'blue': (245, 112, 23), 'yellow': (0, 225, 255), 'red': (10, 20, 240)}
    im = screen(api, {3})
    for height, tone in ((1024, high), (1040, low)):
        if tone:
            im[height-4:height+5, 134:149] = swatches[tone]
    assert _restricted_peer_color(im, 104, 'blue') == expected


def test_only_four_dark_peers_enable_extra_color_read(api, monkeypatch):
    from core.uaf_cn import vision

    eyes = vision.Vision.__new__(vision.Vision)
    eyes.matcher = None
    eyes.read = lambda frame, boxes, *args: (
        ['训练', '无限颠球', '失败率2%', '2%', '+10', '+10', '10', 'LV29', '决定', '2'][:len(boxes)]
    )
    eyes.gains = Mock()
    monkeypatch.setattr(vision, '_row_values', lambda raw: [0]*6)
    monkeypatch.setattr(vision, 'numeric_stats', lambda frame: [None]*6)
    monkeypatch.setattr(vision, 'vitality', lambda frame: (90, 100, -12))
    swatch = Mock(wraps=vision._restricted_peer_color)
    monkeypatch.setattr(vision, '_restricted_peer_color', swatch)
    for available in (range(5), [3]):
        im = screen(api, available)
        for x in vision.SLOT_X:
            im[1036:1045, x+30:x+45] = (0, 225, 255)
        tab = eyes.preview(im, 3)
        if len(available) == 5:
            swatch.assert_not_called()
            assert tab['colors'] == [None, None, None, 'blue', None]
        else:
            assert swatch.call_count == 4
            assert tab['colors'] == ['yellow', 'yellow', 'yellow', 'blue', 'yellow']
            assert api.restricted_training_slots(im, tab) == (0, 1, 2, 4)
