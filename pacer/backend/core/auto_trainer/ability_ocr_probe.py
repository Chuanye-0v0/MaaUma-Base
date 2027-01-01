"""OCR helpers and ability-details anchor locators for ordinary careers."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
from threading import local

import cv2
import numpy as np

from core.auto_trainer.condition_probe import (
    analyze_ability_details_button_anchor,
    analyze_race_day_ability_details_button_anchor,
    _ability_button_circle,
)
from core.auto_trainer.frame_safety import LocalRapidOCRScreenTextReader
from core.coordinates import CoordinateConfig, CoordinateScaler


def compact(text):
    return re.sub(r'\s+', '', str(text))


_DEFAULT_OCR_READERS = local()


def _default_ocr_reader():
    """Reuse an engine in this control flow, never OCR text or another thread."""
    reader = getattr(_DEFAULT_OCR_READERS, 'reader', None)
    if reader is None:
        reader = LocalRapidOCRScreenTextReader()
        _DEFAULT_OCR_READERS.reader = reader
    return reader


def ocr_tokens(image, reader=None):
    reader = reader or _default_ocr_reader().read_regions
    regions = reader(image) if callable(reader) else reader.read_regions(image)
    tokens = []
    for value in regions or []:
        try:
            box, text, confidence = value[:3]
            if float(confidence) < .9:
                continue
            xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
            tokens.append({
                'text': compact(text),
                'bbox': [min(xs), min(ys), max(xs), max(ys)],
                'confidence': float(confidence),
            })
        except (ValueError, TypeError, IndexError):
            continue
    return tokens


def locate_ability_button(png_bytes):
    """Use the existing locator, with semantic ink inside its verified circle."""
    result = analyze_ability_details_button_anchor(png_bytes)
    if not result['abstained']:
        return result
    evidence = result.get('evidence', {})
    if not evidence.get('structure', {}).get('circle_verified') or not evidence.get('roi'):
        return result
    image = cv2.imdecode(np.frombuffer(png_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[1::-1] not in {(720, 1280), (1440, 2560)}:
        return result
    image = cv2.resize(image, (720, 1280))
    x0, y0, x1, y1 = evidence['roi']
    tokens = ocr_tokens(image[y0:y1, x0:x1])
    if ''.join(t['text'] for t in tokens) != '能力详情':
        return result
    return {
        **result,
        'value': 'ability_details',
        'abstained': False,
        'confidence': min(t['confidence'] for t in tokens),
        'evidence': {**evidence, 'acceptance': 'verified_circle_and_exact_ability_labels'},
    }


def locate_race_ability_button(png_bytes):
    """Semantic fallback for the shifted L'Arc race-day ability-details circle."""
    result = analyze_race_day_ability_details_button_anchor(png_bytes, require_primary_action=False)
    if not result['abstained']:
        return result
    image = cv2.imdecode(np.frombuffer(png_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[1::-1] not in {(720, 1280), (1440, 2560)}:
        return result
    image = cv2.resize(image, (720, 1280))
    header = ''.join(token['text'] for token in ocr_tokens(image[:190]))
    exchange_hub = False
    if header.replace(' ', '').startswith('凯旋门代表交流赛'):
        from core.auto_trainer.larc_pages import is_larc_race_day
        text = ''.join(token['text'] for token in ocr_tokens(image))
        exchange_hub = is_larc_race_day(image, {'screen_text': {'normalized_text': text}})
    if not exchange_hub and ('比赛日' not in header or '目标' not in header):
        return result
    coordinates = CoordinateConfig(Path(__file__).resolve().parents[2] / 'config/coordinates.json')
    coordinates.require_verified('race_day_main_menu', 'ability_details')
    x, y = CoordinateScaler(coordinates.reference_size, (720, 1280)).scale_point(
        *coordinates.point('race_day_main_menu', 'ability_details'))
    roi = [x - 35, y - 35, x + 45, y + 40]
    x0, y0, x1, y1 = roi
    crop = image[y0:y1, x0:x1]
    circle = _ability_button_circle(crop)
    if not circle['circle_verified']:
        return result
    tokens = ocr_tokens(crop)
    if ''.join(token['text'] for token in tokens) != '能力详情':
        return result
    return {
        **result,
        'value': 'ability_details',
        'abstained': False,
        'confidence': min(token['confidence'] for token in tokens),
        'evidence': {
            'acceptance': ('verified_exchange_hub_and_ability_circle_labels' if exchange_hub
                           else 'verified_race_day_caption_and_ability_circle_labels'),
            'source_sha256': hashlib.sha256(png_bytes).hexdigest(),
            'roi': roi,
            'point': [x, y],
            'circle': circle,
        },
    }
