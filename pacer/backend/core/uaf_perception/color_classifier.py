"""Classify a U.A.F. swatch in a native uint8 BGR crop."""

from typing import NamedTuple

import cv2
import numpy as np


COLORS = ("blue", "red", "yellow")
MIN_COVERAGE = 0.50
MIN_MARGIN = 0.18


class ColorReading(NamedTuple):
    color: str
    confidence: float
    margin: float


def classify_color(patch) -> ColorReading:
    """Return label, winning pixel fraction, and lead over the runner-up.

    Confidence is zero on abstention. The margin is measured over *all* pixels
    so a few colored letters on an otherwise neutral badge cannot win.
    """
    if not (isinstance(patch, np.ndarray) and patch.dtype == np.uint8
            and patch.ndim == 3 and patch.shape[2] == 3 and patch.size >= 3 * 6):
        return ColorReading("unknown", 0.0, 0.0)
    hue, sat, value = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV))
    _, a, b = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2Lab))
    vivid = (sat >= 75) & (value >= 85)
    # OpenCV hue is circular in [0, 179]. Leave orange unassigned between
    # red and yellow. Lab chroma provides a second check on all three bands.
    masks = (
        (hue >= 94) & (hue <= 131) & (b <= 114),
        ((hue <= 8) | (hue >= 172)) & (a >= 150),
        (hue >= 21) & (hue <= 36) & (b >= 151),
    )
    shares = [float(np.mean(vivid & mask)) for mask in masks]
    first, second, _ = sorted(range(len(shares)), key=shares.__getitem__, reverse=True)
    score = shares[first]
    margin = score - shares[second]
    if score < MIN_COVERAGE or margin < MIN_MARGIN:
        return ColorReading("unknown", 0.0, margin)
    return ColorReading(COLORS[first], score, margin)
