"""Screenshot decoding and file I/O, including non-ASCII Windows directories."""
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import cv2
import numpy as np


_capture = ContextVar('uma_capture_pixels', default=None)


def share_capture_pixels(capture):
    """Scope one decoded BGR to this capture, including its popup observers."""
    @wraps(capture)
    def wrapped(*args, **kwargs):
        token = _capture.set(())
        try:
            return capture(*args, **kwargs)
        finally:
            _capture.reset(token)
    return wrapped


def decode_screenshot(raw, *, fresh=False):
    """Observers share pixels only for the same PNG object. Keep raw bytes for receipts."""
    cached = _capture.get()
    if not fresh and cached and cached[0] is raw:
        return cached[1]
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if cached is not None and isinstance(raw, bytes) and image is not None:
        _capture.set((raw, image))
    return image


def read_image(path, flags=cv2.IMREAD_COLOR):
    """Return decoded pixels or None, as file-based OpenCV callers expect."""
    try:
        raw = Path(path).read_bytes()
        return cv2.imdecode(np.frombuffer(raw, np.uint8), flags) if raw else None
    except (OSError, cv2.error):
        return None

def write_image(path, image, params=None):
    """Encode before opening the path; retain the existing boolean result."""
    try:
        target = Path(path)
        ok, encoded = cv2.imencode(target.suffix, image, params or [])
        if not ok:
            return False
        target.write_bytes(encoded.tobytes())
        return True
    except (OSError, cv2.error):
        return False
