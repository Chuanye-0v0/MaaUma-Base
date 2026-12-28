"""Recognition-only OCR for single-line native ROIs. Inputs are uint8 BGR."""

import os
import re
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Protocol

import cv2

from ..career_runtime.timing import timed


class OcrBackend(Protocol):
    def __call__(self, crop) -> tuple[str, float]:
        """Return a single transcript and recognition confidence."""


def _build_recognizer():
    try:
        from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer
        from rapidocr_onnxruntime.main import DEFAULT_CFG_PATH
        from rapidocr_onnxruntime.utils import UpdateParameters, read_yaml, update_model_path

        config = read_yaml(DEFAULT_CFG_PATH)
        config = update_model_path(config)
        config = UpdateParameters()(config, intra_op_num_threads=1, inter_op_num_threads=1)
        return TextRecognizer(config["Rec"])
    except Exception:
        from rapidocr_onnxruntime import RapidOCR

        return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1).text_rec


class RapidOcrBackend:
    allow_prefilter = True

    def __init__(self, max_workers: int | None = None):
        self._max_workers = max_workers or min(8, max(2, (os.cpu_count() or 4) // 2))
        self._lock = threading.Lock()
        self._recognizers: list = []
        self._executor: ThreadPoolExecutor | None = None

    def _get_recognizers(self, count: int):
        with self._lock:
            while len(self._recognizers) < count:
                self._recognizers.append(_build_recognizer())
            if count > 1 and self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=self._max_workers)
            return self._recognizers[:count]

    @timed('ocr.line')
    def __call__(self, crop):
        rec = self._get_recognizers(1)[0]
        scaled = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        lines, _ = rec([scaled])
        return lines[0] if lines else ("", 0.0)

    # Measure the caller's elapsed time once, including parallel workers.
    @timed('ocr.batch')
    def read_batch(self, crops) -> list[tuple[str, float]]:
        if not crops:
            return []
        results: list[tuple[str, float]] = [("", 0.0)] * len(crops)
        valid = []
        for idx, crop in enumerate(crops):
            if crop is None or getattr(crop, "size", 0) == 0:
                continue
            try:
                scaled = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            except (cv2.error, RuntimeError, OSError):
                continue
            valid.append((idx, scaled))
        if not valid:
            return results
        if len(valid) == 1:
            idx, scaled = valid[0]
            lines, _ = self._get_recognizers(1)[0]([scaled])
            results[idx] = lines[0] if lines else ("", 0.0)
            return results
        n_workers = min(self._max_workers, len(valid))
        recs = self._get_recognizers(n_workers)
        chunks = [valid[w::n_workers] for w in range(n_workers)]

        def _run(pair):
            rec, chunk = pair
            out = []
            for idx, img in chunk:
                lines, _ = rec([img])
                out.append((idx, lines[0] if lines else ("", 0.0)))
            return out

        for worker_out in self._executor.map(_run, zip(recs, chunks)):
            for idx, line in worker_out:
                results[idx] = line
        return results


@lru_cache(maxsize=1)
def _default_backend():
    return RapidOcrBackend()


def _normalize_ocr_result(raw) -> str:
    if raw is None:
        return ""
    text, score = (raw, 1.0) if isinstance(raw, str) else raw
    if not 0.65 <= score <= 1 or not isinstance(text, str):
        return ""
    return "".join(unicodedata.normalize("NFKC", text).split())


def read_line(crop, ocr=None):
    try:
        raw = (_default_backend() if ocr is None else ocr)(crop)
    except (cv2.error, RuntimeError, OSError):
        return ""
    return _normalize_ocr_result(raw)


def read_lines_batch(crops, ocr=None) -> list[str]:
    if not crops:
        return []
    backend = _default_backend() if ocr is None else ocr
    if hasattr(backend, "read_batch"):
        try:
            return [_normalize_ocr_result(r) for r in backend.read_batch(crops)]
        except (cv2.error, RuntimeError, OSError):
            pass
    return [read_line(crop, ocr) for crop in crops]


def number(text, pattern, low, high):
    match = re.fullmatch(pattern, text, re.IGNORECASE)
    if match and low <= (value := int(match[1])) <= high:
        return value
    return None


def parse_gain_text(text: str) -> int | None:
    # Sparkles on the cell edge sometimes produce a trailing period.
    return 0 if text == "0" else number(text, r"\+([0-9]{1,3})\.?", 0, 999)


def read_gain_number_dual_crop(narrow, wide, *, ocr=None):
    """Both crops must support the same complete gain. Preserve disputes for review."""
    texts = read_lines_batch((narrow, wide), ocr)
    values = [parse_gain_text(s) for s in texts]
    if None in values:
        return None, f"unread gain (narrow={texts[0]!r}, wide={texts[1]!r})"
    if values[0] != values[1]:
        return None, f"conflicting gain (narrow={values[0]}, wide={values[1]})"
    return values[0], None


class ScreenReader:
    """Bind recognition and its evidence to a single supported frame and profile."""

    def __init__(self, frame, profile, screen, ocr):
        self.boxes = profile.screen(frame, screen)
        self.profile, self.frame, self.ocr = profile, frame, ocr
        self.diagnostics = {}

    def crop(self, box):
        return self.profile.crop(self.frame, box)

    def line(self, key, box):
        text = read_line(self.crop(box), self.ocr)
        self.diagnostics[key] = {"box": box, "text": text}
        return text

    def lines_batch(self, items) -> list[str]:
        if not items:
            return []
        crops = [self.crop(box) for _, box in items]
        texts = read_lines_batch(crops, self.ocr)
        for (key, box), text in zip(items, texts):
            self.diagnostics[key] = {"box": box, "text": text}
        return texts

    def num(self, key, box, pattern, low, high):
        return number(self.line(key, box), pattern, low, high)

    def finish(self, fields):
        def missing(path, value):
            if value is None:
                yield path
            elif isinstance(value, (list, tuple)):
                for i, item in enumerate(value):
                    yield from missing(f"{path}[{i}]", item)
            elif isinstance(value, dict):
                for key, item in value.items():
                    yield from missing(f"{path}.{key}", item)

        unknown = [p for k, v in fields.items() for p in missing(k, v)]
        for path in unknown:
            self.diagnostics.setdefault(path, {})["reason"] = self.diagnostics.get(
                path, {}).get("reason", "insufficient visible evidence")
        return {**fields, "unknown_fields": unknown, "diagnostics": self.diagnostics}
