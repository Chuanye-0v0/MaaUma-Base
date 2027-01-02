from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.uaf_perception.region_text_cache import RegionTextCache
from core.uaf_cn.vision import Vision


def test_in_place_edit_and_separate_contexts():
    img = np.full((720, 1280, 3), 250, np.uint8)
    boxes = [(i*11, 0, i*11+9, 5) for i in range(6)]
    calls = []

    def recognize(crops):
        calls.append(len(crops))
        return [(str(r[-1, -1, -1]), .99) for r in crops]

    vision = Vision.__new__(Vision)
    vision._region_text = RegionTextCache()
    vision.ocr = SimpleNamespace(read_batch=recognize)
    assert vision.read(img, boxes, reuse=True) == ['250'] * 6
    assert vision.read(img, boxes, reuse=True) == ['250'] * 6
    img[4, 30, 2] = 67
    assert vision.read(img, boxes, reuse=True)[2] == '67'
    # Ordinary calls still reread. Clearing on session replacement invalidates all.
    vision.read(img, boxes)
    vision._region_text = RegionTextCache()
    vision.read(img, boxes, reuse=True)
    assert calls == [6, 1, 6, 6]


def test_weak_or_empty_text_and_noncontiguous_pixels():
    c = RegionTextCache()
    img = np.zeros((24, 30, 3), np.uint8)
    reads = []
    def recognize(crops):
        reads.append(len(crops))
        return [('?', .81), ('', 1.0)]
    for _ in range(2):
        assert c.read([img[:, :3], img[:, 15:24]], recognize) == [('?', .81), ('', 1.0)]
    assert reads == [2, 2]
    assert c.byte_count == 0


def test_limit_shape_and_reset():
    c = RegionTextCache(byte_limit=36, item_limit=2)
    reads = []
    def recognize(crops):
        reads.append(len(crops))
        return [(str(a.shape), 1.0) for a in crops]
    a = np.zeros((2, 3, 3), np.uint8)
    b = a.reshape((3, 2, 3))
    assert c.read([a], recognize) != c.read([b], recognize)
    assert c.byte_count == 36
    c.read([a.copy()], recognize)
    c.read([a+1], recognize)
    c.read([b], recognize)
    c.read([np.zeros((10, 10, 3), np.uint8)], recognize)
    assert reads == [1,1,1,1,1]
    assert c.byte_count == 36
    c.clear()
    assert not c.byte_count
