"""Offline selected-trainee title OCR and identity checks for all opening routes."""
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = ('backend', 'pacer/backend/bridges/skills/backend')


def banner(left, right):
    """Same native title band, with variable positions of the white brackets."""
    image = np.zeros((1280, 720, 3), np.uint8)
    image[390:446, 32:317] = (192, 115, 48)
    for start, edge in ((left, left), (right, right + 3)):
        image[395:413, edge:edge + 2] = 238
        for y in (395, 411):
            image[y:y + 2, start:start + 5] = 238
    for x in range(left + 8, right - 14, 18):
        image[395:410, x:x + 15] = 238
    return image


def row(text, x, y, w, h, score=0.99):
    return [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)], text, score]


def selection(name, title=None):
    rows = [row('选择养成优俊少女', 20, 163, 168, 28),
            row(name, 43, 415, 115, 30), row('继续', 312, 1058, 68, 39)]
    if title:
        rows.insert(1, row(*title))
    return rows


@pytest.mark.parametrize('backend', BACKENDS)
@pytest.mark.parametrize('card,other,left,right', [
    ('100601', '100602', 48, 128),  # Reported four-character title
    ('100602', '100601', 49, 183),
    ('101602', '101601', 46, 90),   # Short title
    ('100302', '100301', 51, 149),
])
def test_reread_uses_visible_title_width_and_keeps_variant_identity(backend, card, other, left, right):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.observer import observe, read_tokens
        from core.autonomous_training.plant_catalog import VARIANTS
        from core.autonomous_training.runner import choose_action
        name, title = (VARIANTS[card][k] for k in ('name', 'outfit'))
        image = banner(left, right)
        calls = []

        def ocr(frame, **opts):
            if opts.get('use_det', True):
                return selection(name, ('【' + title + ']', left - 5, 388, right - left + 16, 29, 0.822)), None
            calls.append(frame.shape)
            # The only new OCR pass should contain the inner text, not the brackets.
            expected = cv2.resize(image[390:416, left + 6:right - 1], None, fx=3, fy=3)
            assert np.array_equal(frame, expected)
            return [[title, 0.997]], None

        tokens = read_tokens(image, ocr)
        assert len(calls) == 1
        assert tokens[0]['source'] == 'selected_outfit_text'
        raw = cv2.imencode('.png', image)[1].tobytes()
        matched = observe(raw, tokens, card, image=image)
        assert matched['selected_variant'] == card
        assert choose_action('plant', matched, dict(required_trainee=name, required_variant=card)) == 'continue_trainee'
        wrong = observe(raw, tokens, other, image=image)
        assert wrong['selected_variant'] is None
        assert choose_action('plant', wrong, dict(required_trainee=name, required_variant=other)) != 'continue_trainee'


@pytest.mark.parametrize('backend', BACKENDS)
def test_confident_header_skips_retry_and_low_read_never_bypasses_name(backend):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.observer import read_tokens
        from core.autonomous_training.trainee import variant_observation
        image = banner(48, 128)

        def already_read(frame, **opts):
            assert opts.get('use_det', True)
            return selection('小栗帽', ('[星光跃动]', 43, 388, 96, 29, 0.98)), None

        assert len(read_tokens(image, already_read)) == 4
        calls = []

        def missing(frame, **opts):
            if opts.get('use_det', True):
                return selection('小栗帽'), None
            calls.append(frame.shape[1])
            return [['星光跃动', 0.89]], None

        tokens = read_tokens(image, missing)
        assert len(calls) == 2 and calls[-1] == 290 * 3
        assert variant_observation(image, tokens, '100601')['selected_variant'] is None
        tokens.insert(0, dict(text='星光跃动', confidence=0.999, bbox=[54, 390, 127, 416]))
        tokens = [t for t in tokens if t['text'] != '小栗帽']
        assert variant_observation(image, tokens, '100601')['selected_variant'] is None


@pytest.mark.parametrize('backend', BACKENDS)
def test_no_bracket_pair_keeps_full_line_fallback(backend):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.observer import read_tokens
        from core.autonomous_training.trainee import variant_observation
        image = np.zeros((1280, 720, 3), np.uint8)

        def ocr(frame, **opts):
            if opts.get('use_det', True):
                return selection('东海帝王'), None
            assert frame.shape[:2] == (90, 870)
            return [['[飞跃地平线]', 0.97]], None

        tokens = read_tokens(image, ocr)
        assert tokens[0]['source'] == 'selected_outfit_title'
        assert variant_observation(image, tokens, '100302')['selected_variant'] == '100302'


@pytest.mark.parametrize('low_token', [True, False])
def test_ordinary_opening_reads_bare_title_when_low_or_filtered(tmp_path, monkeypatch, low_token):
    with backend_imports(ROOT / 'pacer/backend'):
        from core.auto_trainer import ability_ocr_probe as cut_condition_probe, ordinary_trainee_selection as ordinary
        from core.autonomous_training.trainee import variant_observation
        image = banner(48, 128)
        tokens = [dict(text='选择养成优俊少女', confidence=0.99, bbox=[20, 163, 188, 191]),
                  dict(text='无声铃鹿', confidence=0.99, bbox=[43, 415, 140, 445])]
        if low_token:
            tokens.append(dict(text='【无声无瑕]', confidence=0.82, bbox=[43, 388, 139, 417]))

        def line(crop):
            assert crop.shape[1] == 73 * 3
            return '无声无瑕', 0.99

        monkeypatch.setattr(cut_condition_probe, '_default_ocr_reader', lambda: SimpleNamespace(read_line=line))
        monkeypatch.setattr(ordinary, 'button_boxes', lambda _: {})
        monkeypatch.setattr(ordinary, 'visible_control', lambda *_: (360, 1070))
        seen = []

        def observe(self, _, items):
            seen.append(items)
            return variant_observation(image, items, self.variant)

        monkeypatch.setattr(ordinary.OrdinaryTraineeSelection, 'observe', observe)
        picker = ordinary.OrdinaryTraineeSelection('100201', tmp_path)
        assert picker.analyze(tmp_path / 'frame.png', image, tokens)['state'] == 'continue_trainee'

        assert len(seen) == 1 and seen[0][0]['source'] == 'selected_outfit_text'


@pytest.mark.parametrize('backend', BACKENDS)
def test_initial_selection_and_action_use_the_same_roster(backend, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:5555')
    with backend_imports(ROOT / backend):
        from core.autonomous_training import trainee, observer, live, runner
        from core.autonomous_training.plant_catalog import TRAINEES
        image = np.zeros((1280, 720, 3), np.uint8)
        raw = cv2.imencode('.png', image)[1].tobytes()
        monkeypatch.setattr(trainee, 'initial_candidate', lambda _, key: {
            'point': [88, 760], 'trainee_name': TRAINEES[key], 'confidence': 0.99})
        obs = observer.observe(raw, [
            dict(text='选择养成优俊少女', confidence=0.99, bbox=[20, 163, 188, 191])
        ], image=image)
        for key, name in TRAINEES.items():
            context = dict(mode='start', required_trainee=name)
            act = runner.choose_action('plant', obs, context)
            assert act == 'select_' + key
            live.authorize_action(act, obs, context)
            with pytest.raises(RuntimeError, match='required_trainee_not_bound'):
                live.authorize_action(act, obs, dict(context, required_trainee='其他角色'))
        assert obs['actions']['scroll_trainees_up']['point'] == obs['actions']['scroll_trainees']['end']
        assert trainee.same_trainee_list(obs['trainee_list_signature'], trainee.list_signature(image))
        assert not trainee.same_trainee_list([5, 5], [7, 7])
        assert not trainee.same_trainee_list([], [])


@pytest.mark.parametrize('backend', BACKENDS)
def test_start_notice_uses_native_ocr_coordinates(backend):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.observer import read_start_notice_tokens
        image = np.zeros((1280, 720, 3), np.uint8)
        found = read_start_notice_tokens(image, lambda *args, **kw: ([row('确认', 5, 12, 50, 36)], None))
        assert found == [dict(text='确认', confidence=0.99, bbox=[105, 372, 155, 408])]
