"""Byte-exact reuse of deterministic OCR text, scoped to one recognizer."""
from collections import OrderedDict

import numpy as np


class RegionTextCache:
    """Never store frames, actions or confidences below the reuse threshold."""

    def __init__(self, *, byte_limit=2*1024*1024, item_limit=96):
        self.byte_limit = byte_limit
        self.item_limit = item_limit
        self._items = OrderedDict()
        self.byte_count = 0

    def clear(self):
        self._items.clear()
        self.byte_count = 0

    def read(self, crops, read_batch):
        results = [None] * len(crops)
        missing = []
        for index, crop in enumerate(crops):
            key = None
            if (isinstance(crop, np.ndarray) and crop.dtype == np.uint8
                    and 0 < crop.nbytes <= min(128*1024, self.byte_limit)):
                # Include dimensions and every pixel, including the last column.
                # Bytes own their storage even when capture buffers are reused in place.
                key = (crop.shape, crop.tobytes())
                hit = self._items.get(key)
                if hit is not None:
                    self._items.move_to_end(key)
                    results[index] = hit
                    continue
            missing.append((index, key))
        if not missing:
            return results
        raw = read_batch([crops[i] for i, _ in missing])
        if len(raw) != len(missing):
            self.clear()
            raise RuntimeError('ocr_region_count_mismatch')
        for (index, key), value in zip(missing, raw):
            results[index] = value
            text, confidence = value
            if key is None or not text or not .90 <= confidence <= 1.0:
                continue
            if key not in self._items:
                self._items[key] = (text, confidence)
                self.byte_count += len(key[1])
            while self._items and (len(self._items) > self.item_limit or self.byte_count > self.byte_limit):
                evicted, _ = self._items.popitem(last=False)
                self.byte_count -= len(evicted[1])
        return results
