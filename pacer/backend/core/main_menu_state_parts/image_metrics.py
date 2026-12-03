"""Measure colour ratios and compare image templates."""
from __future__ import annotations

import numpy as np


def _crop(image: np.ndarray, roi: tuple[int, int, int, int] | list[int]) -> np.ndarray:
    x1, y1, x2, y2 = roi
    return image[y1:y2, x1:x2]


def _red_ratio(facade, crop: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    red = (
        ((hsv[:, :, 0] < 8) | (hsv[:, :, 0] > 170))
        & (hsv[:, :, 1] > 80)
        & (hsv[:, :, 2] > 130)
    )
    return float(red.mean())


def _white_ratio(facade, crop: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    white = (hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 180)
    return float(white.mean())


def _blue_ratio(facade, crop: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    blue = (
        (hsv[:, :, 0] > 90)
        & (hsv[:, :, 0] < 125)
        & (hsv[:, :, 1] > 50)
        & (hsv[:, :, 2] > 100)
    )
    return float(blue.mean())


def _green_ratio(facade, crop: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] > 35)
        & (hsv[:, :, 0] < 90)
        & (hsv[:, :, 1] > 60)
        & (hsv[:, :, 2] > 100)
    )
    return float(green.mean())


def _saturated_ratio(facade, crop: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2HSV)
    saturated = (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 110)
    return float(saturated.mean())


def _binary_metrics(facade, left: np.ndarray, right: np.ndarray) -> tuple[float, float]:
    if left.shape != right.shape:
        right = facade.cv2.resize(
            right, (left.shape[1], left.shape[0]), interpolation=facade.cv2.INTER_NEAREST
        )
    left_foreground = left > 0
    right_foreground = right > 0
    intersection = int((left_foreground & right_foreground).sum())
    union = int((left_foreground | right_foreground).sum())
    query_area = int(left_foreground.sum())
    score = 1.0 - intersection / max(union, 1)
    coverage = intersection / max(query_area, 1)
    return float(score), float(coverage)


def _normalized_absdiff(facade, left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        right = facade.cv2.resize(
            right, (left.shape[1], left.shape[0]), interpolation=facade.cv2.INTER_AREA
        )
    diff = facade.np.abs(left.astype(facade.np.int16) - right.astype(facade.np.int16))
    return float(diff.mean() / 255.0)
