"""Read-only selector replays for the ordinary, daily and bridged setup paths."""
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = ('backend', 'pacer/backend/bridges/skills/backend')
POINTS = [[x, y] for y in (725, 865) for x in (88, 221, 355, 489, 622)]
TOKENS = [{'text': '选择养成优俊少女'}, {'text': '继续'}]


def grid(page, score=None, selected=False, *, decoys=False):
    cards = [dict(point=p, confidence=.95, variant_key='100602') for p in POINTS]
    if score is not None:
        for i, item in enumerate(cards):
            item['portrait_score'] = score if i == 9 else .68 if decoys and i < 2 else .21
    return dict(signature=[50 + page * 5] * 24, candidates=cards,
                selected_variant='100602' if selected else None)


@pytest.mark.parametrize('backend', BACKENDS)
def test_face_only_crop_scoring_and_identity(backend, monkeypatch):
    with backend_imports(ROOT / backend):
        from core.autonomous_training import trainee
        # The same face can have different star and scenario strips.
        art = np.zeros((240, 240, 3), np.uint8)
        cv2.circle(art, (120, 88), 43, (50, 90, 220), -1)
        cv2.rectangle(art, (10, 150), (215, 230), (70, 220, 60), -1)
        for h, w in ((280, 256), (256, 256), (219, 200)):
            raw = np.zeros((h, w, 4), np.uint8)
            x, top, bottom = round(w * 10 / 256), round(h * 36 / 280), round(h * 272 / 280)
            raw[top:bottom, x:w-x, :3] = cv2.resize(art, (w - 2*x, bottom-top))
            raw[top:bottom, x:w-x, 3] = 255
            assert trainee._normalize_portrait_card(raw).shape == (240, 240, 3)
        monkeypatch.setattr(trainee, '_read_image', lambda p, *args: art if p.name == '100602.png' else None)
        face = cv2.resize(art[26:146, 38:202], None, fx=.51, fy=.51)
        image = np.zeros((1280, 720, 3), np.uint8)
        image[695:695 + face.shape[0], 47:47 + face.shape[1]] = face
        assert trainee.portrait_scores(image, '100602', [[88, 725]])[0] > .99
        # Portrait evidence never authorizes Continue, even with the right name.
        name = dict(text='小栗帽', confidence=.99, bbox=[40, 418, 300, 443])
        title = dict(text='[奇迹的胜利之星]', confidence=.89, bbox=[40, 390, 320, 412])
        assert trainee.variant_observation(image, [title, name], '100602')['selected_variant'] is None
        title['confidence'] = .90
        assert trainee.variant_observation(image, [title, name], '100602')['selected_variant'] == '100602'


@pytest.mark.parametrize('backend', BACKENDS)
def test_outfit_cannot_supply_its_own_trainee_alias(backend):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.trainee import variant_observation
        image = np.zeros((1280, 720, 3), np.uint8)
        title = dict(text='[乌菈菈一等奖♪]', confidence=.99, bbox=[40, 390, 320, 412])
        name = dict(text='乌拉拉', confidence=.99, bbox=[40, 418, 300, 443])
        merged = dict(text=title['text'] + '春乌菈菈', confidence=.99, bbox=[40, 390, 320, 443])

        def selected(*tokens):
            return variant_observation(image, tokens, '105201')['selected_variant']

        assert selected(title) is None
        assert selected(title, title) is None
        assert selected(title, dict(name, confidence=.89)) is None
        assert selected(title, name) == '105201'
        assert selected(merged) == '105201'


@pytest.mark.parametrize('backend', BACKENDS)
def test_fast_hint_order_and_same_page_dedupe(backend):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.trainee import fast_portrait_keys
        actions = {i: dict(point=p, portrait_score=s)
                   for i, (p, s) in enumerate(zip(POINTS, (.58, .71, .66, .41)))}
        assert fast_portrait_keys(actions, actions) == [1, 2]
        assert fast_portrait_keys(actions, actions, inspected_points=[(223, 729)]) == [2]
        assert fast_portrait_keys(actions, actions, inspected_keys=[1, 2]) == []
        assert fast_portrait_keys(actions, [3]) == []


@pytest.mark.parametrize('backend', BACKENDS)
@pytest.mark.parametrize('score', [.91, .55, None])
def test_daily_scan_reaches_last_card(backend, score):
    with backend_imports(ROOT / backend):
        from core.autonomous_training.runner import AutonomousRunner

        class Device:
            page = 0
            selected = False
            context = dict(required_variant='100602', required_trainee='小栗帽')
            inspected = []

            def capture(self):
                view = grid(self.page, (score if self.page == 11 else .21) if score else None, self.selected)
                actions = {f'inspect_trainee_{i}': c for i, c in enumerate(view['candidates'])}
                actions.update(scroll_trainees={}, scroll_trainees_up={}, continue_trainee={})
                return dict(page='trainee', actions=actions, trainee_list_signature=view['signature'],
                            selected_variant=view['selected_variant'])

            def step(self, action, stop):
                if action == 'continue_trainee':
                    assert self.selected
                    stop.set()
                elif action.startswith('inspect_trainee_'):
                    self.inspected.append((self.page, action))
                    self.selected = self.page == 11 and action == 'inspect_trainee_9'
                else:
                    assert action in ('scroll_trainees', 'scroll_trainees_up')
                    self.page = min(11, max(0, self.page + (1 if action == 'scroll_trainees' else -1)))
                return dict(observation=self.capture(), performed=True)

        device = Device()
        AutonomousRunner(device, lambda _: None, Event()).run('start')
        assert device.context.get('verified_variant') == '100602'
        assert len(device.inspected) == (1 if score == .91 else 120)


@pytest.mark.parametrize('pages,score,decoys', [(12, .91, False), (12, .55, False), (12, None, False),
                                                (16, .55, True), (17, .55, False), (12, .0, False)])
def test_ordinary_selector_reserves_the_whole_fallback_pass(tmp_path, monkeypatch, pages, score, decoys):
    with backend_imports(ROOT / 'pacer/backend'):
        from core.auto_trainer import ordinary_trainee_selection as selection
        monkeypatch.setattr(selection, 'button_boxes', lambda _: {})
        monkeypatch.setattr(selection, 'visible_control', lambda *_: (360, 1085))
        page, selected = 0, False
        inspected = []

        def observe(*_):
            hint = score if page == pages - 1 or score is None else .21
            return grid(page, hint, selected, decoys=decoys)

        picker = selection.OrdinaryTraineeSelection('100602', tmp_path, observer=observe)
        for _ in range(512):
            decision = picker.analyze(None, None, TOKENS)
            if decision['state'] in ('continue_trainee', 'unknown'):
                break
            picker.submitted(decision)
            if decision['state'] == 'scroll_trainees':
                page = min(pages - 1, max(0, page + (-1 if picker.reverse else 1)))
            else:
                inspected.append((page, decision['candidate_point']))
                selected = score != .0 and page == pages - 1 and decision['candidate_point'] == POINTS[9]
        if score == .0:
            assert decision['reason'] == 'ordinary_trainee_not_found_after_bounded_scan'
            assert len(inspected) == pages * 10
        else:
            assert decision['state'] == 'continue_trainee'
            assert inspected[-1] == (pages - 1, POINTS[9])
            if score == .91:
                assert len(inspected) == 1
            elif score is None:
                assert len(inspected) == pages * 10


def test_restart_dispatches_identical_grid_to_bounded_selector(tmp_path, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:65535')
    with backend_imports(ROOT / 'pacer/backend'):
        from core.auto_trainer import ordinary_career_start as route
        from core.auto_trainer.ordinary_trainee_selection import OrdinaryTraineeSelection
        session = SimpleNamespace(config=SimpleNamespace(support_deck=0, borrow_card_id=0, setup_reference_dir=None),
                                  data=dict(status='running'), remaining_resources=lambda: {}, save=lambda: None)
        picker = OrdinaryTraineeSelection('100602', tmp_path, observer=lambda *_: grid(0, .21))
        frames = Mock()
        frames.connect.return_value = frames.tap.return_value = frames.swipe.return_value = True

        def capture(path):
            Path(path).write_bytes(b'static-grid')
            return np.zeros((1, 1, 3), np.uint8)

        frames.screenshot.side_effect = capture
        monkeypatch.setattr(route, 'ExecutionFrames', lambda _: frames)
        monkeypatch.setattr(route, 'target_from_profile', lambda _: None)
        monkeypatch.setattr(route, 'input_guard', lambda _: nullcontext())
        owner = route.OrdinaryStartRoute(session, adb_factory=lambda _: None, sleep=lambda _: None,
                                      perceptor=lambda *a, **kwargs: picker.analyze(None, None, TOKENS),
                                      on_submitted=picker.submitted)
        outcome = owner(SimpleNamespace(), tmp_path / 'route', start_phase='setup')
        assert outcome['reason'] == 'ordinary_trainee_not_found_after_bounded_scan'
        assert frames.swipe.call_count == 3 and frames.tap.call_count == 10
