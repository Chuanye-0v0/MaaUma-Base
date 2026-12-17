"""Reading a stationary roster must not reuse the selected horse or an input."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True, params=["backend", "pacer/backend/bridges/skills/backend"])
def selected_backend(request):
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        yield


def roster():
    from core.legend_selection.observer import observe
    image = np.full((1280, 720, 3), 245, np.uint8)
    tokens = []
    def word(value, rect):
        tokens.append(dict(text=value, bbox=rect, confidence=1.0))
    word('选择参赛优俊少女', [15, 10, 189, 43])
    word('评价', [415, 980, 475, 1007])
    word('降序', [605, 980, 679, 1006])
    word('筛选：关', [270, 980, 356, 1006])
    word('泥地', [480, 201, 529, 225])
    word('长距离', [475, 249, 534, 272])
    word('先前角色', [31, 502, 168, 530])
    for i, x in enumerate((92, 228)):
        image[685:760, x-36:x+36] = (65, 80, 200)
        word(str(21000-i), [x-32, 788, x+32, 810])
    observed = observe(cv2.imencode('.png', image)[1].tobytes(), tokens)
    assert observed['page'] == 'selection' and observed['grid_complete']
    return image, observed


def test_name_grade_and_selection_are_read_again(monkeypatch):
    from core.legend_selection import observer
    image, previous = roster()
    ocr = Mock(side_effect=[([('艾尼风神', .99)], None), ([('A', .99)], None), ([('S', .99)], None)])
    device = SimpleNamespace(ocr=ocr)
    previous['selected'] = 0
    observer.remember_roster(device, image, previous)
    fresh = image.copy()
    fresh[498:532, 31:202] = (31, 12, 122)
    monkeypatch.setattr(observer, '_selection_brackets', lambda frame, x, y: x == 228)
    raw = cv2.imencode('.png', fresh)[1].tobytes()
    current = observer.reuse_roster(device, fresh, lambda tokens: observer.observe(raw, tokens))
    assert current['selection_read'] == 'reused_grid'
    assert (current['name'], current['surface'], current['distance'], current['selected']) == ('艾尼风神', 'A', 'S', 1)
    assert current['frame_sha256'] != previous['frame_sha256']
    assert all(call.args[0].shape[:2] != (1280, 720) for call in ocr.call_args_list)


@pytest.mark.parametrize('area', ['score', 'sort', 'overlay', 'scroll', 'page'])
def test_changed_grid_or_page_goes_to_full_reader(area):
    from core.legend_selection import observer
    image, previous = roster()
    device = SimpleNamespace(ocr=Mock())
    observer.remember_roster(device, image, previous)
    fresh = image.copy()
    if area == 'score':
        fresh[792:806, 102:113] = (38, 75, 151)
    elif area == 'sort':
        fresh[975:1008, 600:680] = 70
    elif area == 'overlay':
        fresh[620:681, 80:640] = 65
    elif area == 'scroll':
        fresh[645:950, 697:707] = 100
    else:
        observer.remember_roster(device, fresh, {'page': 'details'})
    assert observer.reuse_roster(device, fresh, Mock()) is None
    device.ocr.assert_not_called()


def test_unreadable_name_uses_full_reader():
    from core.legend_selection import observer
    image, previous = roster()
    device = SimpleNamespace(ocr=Mock(return_value=([], None)))
    observer.remember_roster(device, image, previous)
    assert observer.reuse_roster(device, image.copy(), Mock()) is None
