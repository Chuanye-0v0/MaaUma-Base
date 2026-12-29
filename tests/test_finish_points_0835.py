"""The next learning batch needs the current balance on the finish screen."""
from pathlib import Path

import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
BACKENDS = [ROOT / 'backend', ROOT / 'pacer/backend/bridges/skills/backend']


@pytest.fixture(params=BACKENDS, ids=['daily', 'pacer'])
def observer(request, monkeypatch):
    with backend_imports(request.param):
        from core.autonomous_training import observer as api
        # Source-only tests have no runtime anchor assets.
        monkeypatch.setattr(api, 'observe_harvest', lambda *args, **kwargs: None)
        monkeypatch.setattr(api, 'observe_formation', lambda *args: None)
        yield api


def run(api, segments, line='技能点数587', number='587', confidence=.99, prior='587'):
    frame = np.zeros((1280, 720, 3), np.uint8)
    calls = []

    def ocr(image, **kwargs):
        shape = image.shape[:2]
        if shape == (1280, 720):
            title = ([(0, 1), (210, 1), (210, 42), (0, 42)], '养成结束确认', .99)
            return [title] + [([(a, 1078), (b, 1078), (b, 1102), (a, 1102)], text, c)
                              for text, a, b, c in segments], None
        if kwargs.get('use_det') is False:
            if shape == (140, 224) and prior:
                return [(prior, .99)], None
            if shape in {(136, 792), (108, 268)}:
                calls.append(shape)
                return [(line if shape == (136, 792) else number, confidence)], None
        return [], None

    result = api.observe(b'test', api.read_tokens(frame, ocr), image=frame)
    assert result['page'] == 'finish_ready'
    return result['current_skill_points'], len(calls)


LABEL = ('技能点数', 128, 209, .99)
NUMBER = ('587', 241, 287, .99)


@pytest.mark.parametrize('segments', [
    [LABEL, NUMBER], [NUMBER], [('技能点数587', 128, 288, .88)], [],
])
def test_same_frame_rescues_unlinked_digits(observer, segments):
    assert run(observer, segments) == (587, 2)


@pytest.mark.parametrize('text', ['0', '42', '587', '3605'])
def test_current_read_does_not_schedule_extra_crops(observer, text):
    assert run(observer, [('技能点数' + text, 128, 287, .99)]) == (int(text), 0)


@pytest.mark.parametrize('change', [
    {'line': '587'}, {'line': '技能点数58?'}, {'number': '87'}, {'confidence': .94},
    {'line': '技能点数588', 'number': '588'}, {'line': '技能点数0587', 'number': '0587'},
])
def test_uncorroborated_read_stays_unknown(observer, change):
    assert run(observer, [LABEL, NUMBER], **change)[0] is None


def test_partial_prefix_is_not_a_balance(observer):
    assert run(observer, [('技能点数5', 128, 253, .99), ('87', 254, 287, .99)])[0] is None
