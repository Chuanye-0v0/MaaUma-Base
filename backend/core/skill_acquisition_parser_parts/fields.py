"""Read point balances, prices, discounts, and page evidence."""
from __future__ import annotations

import re
from typing import Any
import cv2
import numpy as np

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def read_current_skill_points(parser, image: np.ndarray, *, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> int | None:
    normalized, _scale = parser._normalize_image(image)
    crop = normalized[400:440, 520:650]
    if backend == 'rapidocr':
        items = parser._rapidocr_ocr_data(normalized[390:450, 520:670], upscale=3, force_detection=parser.active_harvest_ocr() is not None)
        values = [int(item['text']) for item in items if re.fullmatch('\\d+', item['text'])]
        plausible = [value for value in values if 0 <= value <= 99999]
        if len(items) == 1 and len(plausible) == 1:
            return plausible[0]
        if len(items) > 1 and len(plausible) == len(items):
            try:
                return parser.read_current_skill_points(normalized, runtime=runtime, backend='tesseract')
            except parser.SkillAcquisitionOcrRuntimeError:
                return None
        return None
    enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
    threshold_values: list[int] = []
    for threshold in (170, 190, 200):
        _ignored, binary = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
        text, _confidence = parser._ocr_data(binary, lang='eng', psm=7, whitelist='0123456789', runtime=runtime)
        tokens = [int(token) for token in re.findall('\\d+', text) if 0 <= int(token) <= 99999]
        if len(tokens) == 1 and _confidence >= 0.9:
            threshold_values.append(tokens[0])
    if len(threshold_values) >= 2 and len(set(threshold_values)) == 1:
        return threshold_values[0]
    raw_values = parser._read_numeric_tokens(crop, psm=7, runtime=runtime)
    raw_plausible = [value for value in raw_values if 0 <= value <= 99999]
    if len(threshold_values) == 1 and len(raw_plausible) == 1 and (threshold_values[0] == raw_plausible[0]):
        return threshold_values[0]

    from collections import Counter

    blue_values: list[int] = []
    blue_crop = normalized[395:445, 520:650]
    blue = cv2.resize(blue_crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)[:, :, 0]
    for threshold in (110, 140, 170):
        _ignored, binary = cv2.threshold(blue, threshold, 255, cv2.THRESH_BINARY)
        text, _confidence = parser._ocr_data(binary, lang='eng', psm=7, whitelist='0123456789', runtime=runtime)
        tokens = [int(token) for token in re.findall('\\d+', text) if 0 <= int(token) <= 99999]
        if len(tokens) == 1:
            blue_values.append(tokens[0])
    if len(blue_values) >= 2:
        counts = Counter(blue_values)
        voted_blue, votes = counts.most_common(1)[0]
        if votes >= 2 and sum(c == votes for c in counts.values()) == 1:
            if len(raw_plausible) == 1 and raw_plausible[0] != voted_blue:
                return None
            if len(raw_plausible) == 1 and raw_plausible[0] == voted_blue:
                return voted_blue
            if not raw_plausible and blue_values.count(voted_blue) >= 3 and (
                not threshold_values or voted_blue in threshold_values
            ):
                return voted_blue
    return None


def inspect_skill_acquisition_page(parser, image: np.ndarray, *, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
    """Return structural evidence that a frame is the skill acquisition page."""
    normalized, _scale = parser._normalize_image(image)
    title_region = normalized[0:45, 0:180]
    title_hsv = cv2.cvtColor(title_region, cv2.COLOR_BGR2HSV)
    title_purple = float(np.mean((title_hsv[:, :, 0] >= 115) & (title_hsv[:, :, 0] <= 160) & (title_hsv[:, :, 1] > 40) & (title_hsv[:, :, 2] > 60)))
    title_white = float(np.mean((title_hsv[:, :, 1] < 60) & (title_hsv[:, :, 2] > 175)))
    title_visual_matches = title_purple > 0.35 and title_white > 0.3
    title_text = ''
    title_confidence = 0.0
    title_matches = False
    has_rapidocr = parser.rapidocr_available()
    if has_rapidocr:
        try:
            title_text, title_confidence = parser._rapidocr_join_text(parser._rapidocr_ocr_data(normalized[3:38, 20:135], upscale=3))
            normalized_title = re.sub('\\s+', '', title_text)
            title_matches = '技能' in normalized_title and '获取' in normalized_title
        except parser.SkillAcquisitionOcrRuntimeError:
            title_text = ''
            title_confidence = 0.0
            title_matches = False
    if not title_matches and (not has_rapidocr or not title_visual_matches):
        try:
            title_crop = cv2.resize(normalized[3:38, 20:135], None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            title_text, title_confidence = parser._ocr_data(title_crop, psm=7, runtime=runtime)
            normalized_title = re.sub('\\s+', '', title_text)
            title_matches = '技能' in normalized_title and '获取' in normalized_title
        except parser.SkillAcquisitionOcrRuntimeError:
            if not title_visual_matches:
                raise
    current_points: int | None = None
    if has_rapidocr:
        try:
            current_points = parser.read_current_skill_points(normalized, runtime=runtime, backend='rapidocr')
        except parser.SkillAcquisitionOcrRuntimeError:
            current_points = None
    if current_points is None:
        try:
            current_points = parser.read_current_skill_points(normalized, runtime=runtime, backend='tesseract')
        except parser.SkillAcquisitionOcrRuntimeError:
            if not has_rapidocr:
                raise
            current_points = None
    row_count = len(parser.detect_skill_row_boxes(normalized))
    accepted = (title_matches or title_visual_matches) and current_points is not None and (row_count > 0)
    return {'accepted': accepted, 'title_ocr': title_text, 'title_confidence': round(title_confidence, 4), 'title_matches': title_matches, 'title_visual_matches': title_visual_matches, 'title_visual_evidence': {'purple_ratio': round(title_purple, 4), 'white_ratio': round(title_white, 4)}, 'current_skill_points': current_points, 'detected_usable_rows': row_count}


def _read_cost(parser, row: np.ndarray, *, top_partial: bool=False, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> int | None:
    return parser._read_cost_evidence(row, top_partial=top_partial, runtime=runtime, backend=backend)['value']


def _read_tesseract_cost_evidence(parser, crop: np.ndarray, runtime: TesseractRuntime | None) -> tuple[int | None, float | None, str]:
    try:
        enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        text, confidence = parser._ocr_data(enlarged, lang='eng', psm=6, whitelist='0123456789', runtime=runtime)
    except parser.SkillAcquisitionOcrRuntimeError:
        return (None, None, 'unavailable')
    confidence = round(confidence, 4)
    if not re.fullmatch('\\d+', text) or confidence < 0.9:
        return (None, confidence, 'rejected')
    value = int(text)
    if not 10 <= value <= 999:
        return (None, confidence, 'rejected')
    return (value, confidence, 'accepted')


def _read_cost_evidence(parser, row: np.ndarray, *, top_partial: bool=False, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> dict[str, int | float | str | None]:
    height = row.shape[0]
    start_y = 0 if top_partial else 70
    crop = row[start_y:min(height, 130), 515:595]
    if backend == 'rapidocr':
        rapid_value, rapid_state, rapid_confidence = parser._rapidocr_cost_evidence(crop)
        if rapid_state == 'accepted':
            return {'value': rapid_value, 'source': 'rapidocr', 'confidence': rapid_confidence, 'rapidocr_confidence': rapid_confidence, 'tesseract_confidence': None}
        if rapid_state == 'untrusted':
            return {'value': None, 'source': 'rapidocr_untrusted', 'confidence': None, 'rapidocr_confidence': rapid_confidence, 'tesseract_confidence': None}
        tesseract_value, tesseract_confidence, tesseract_state = parser._read_tesseract_cost_evidence(crop, runtime)
        if tesseract_state == 'unavailable':
            return {'value': None, 'source': 'tesseract_unavailable', 'confidence': None, 'rapidocr_confidence': rapid_confidence, 'tesseract_confidence': None}
        if rapid_state == 'empty' and tesseract_state == 'accepted':
            return {'value': tesseract_value, 'source': 'tesseract_fallback', 'confidence': tesseract_confidence, 'rapidocr_confidence': None, 'tesseract_confidence': tesseract_confidence}
        if rapid_state == 'weak' and tesseract_state == 'accepted' and (rapid_value == tesseract_value):
            return {'value': tesseract_value, 'source': 'tesseract_crosscheck', 'confidence': tesseract_confidence, 'rapidocr_confidence': rapid_confidence, 'tesseract_confidence': tesseract_confidence}
        return {'value': None, 'source': 'tesseract_rejected', 'confidence': tesseract_confidence, 'rapidocr_confidence': rapid_confidence, 'tesseract_confidence': tesseract_confidence}
    values = parser._read_numeric_tokens(crop, psm=6, runtime=runtime, backend=backend)
    plausible = [value for value in values if 10 <= value <= 999]
    return {'value': plausible[-1] if plausible else None, 'source': backend, 'confidence': None, 'rapidocr_confidence': None, 'tesseract_confidence': None}


def parse_hint_ocr_text(raw_text: str) -> tuple[int | None, int | None]:
    """Parse hint level and discount independently from OCR text."""
    compact = re.sub('\\s+', '', raw_text).upper().replace('O', '0').replace('°', '')
    discount_match = re.search('(10|20|30|35|40)%', compact)
    discount = int(discount_match.group(1)) if discount_match else None
    prefix = compact[:discount_match.start()] if discount_match else compact
    level_match = re.search('(?:\\u7b49\\u7ea7|[A-Z]{1,4}R)([1-5])\\D*$', prefix)
    level = int(level_match.group(1)) if level_match else None
    return (level, discount)


def _read_hint(parser, row: np.ndarray, *, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> tuple[int | None, int | None, str]:
    height = row.shape[0]
    if parser.active_harvest_ocr() is not None:
        bubble = row[:min(height, 78), 492:608]
        if bubble.size:
            hsv = cv2.cvtColor(bubble, cv2.COLOR_BGR2HSV)
            orange = (hsv[:, :, 0] >= 5) & (hsv[:, :, 0] <= 25) & (hsv[:, :, 1] > 180) & (hsv[:, :, 2] > 200)
            if not np.any(orange):
                return (None, None, '')
    raw_attempts: list[str] = []
    discount_only: int | None = None
    for crop_height in (60, 78, 50):
        bubble = row[0:min(height, crop_height), 492:608]
        if bubble.size == 0:
            continue
        hsv = cv2.cvtColor(bubble, cv2.COLOR_BGR2HSV)
        white_text = ((hsv[:, :, 1] < 90) & (hsv[:, :, 2] > 190)).astype(np.uint8) * 255
        variants = (white_text, cv2.dilate(white_text, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1))
        for variant in variants:
            if backend == 'rapidocr':
                raw_text, _confidence = parser._rapidocr_join_text(parser._rapidocr_ocr_data(variant, upscale=3), multi_line=True)
                raw_attempts.append(raw_text)
                level, discount = parser.parse_hint_ocr_text(raw_text)
                if level is not None and discount is not None:
                    return (level, discount, ' | '.join(raw_attempts))
                if discount is not None and discount_only is None:
                    discount_only = discount
                continue
            prepared = cv2.resize(255 - variant, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
            raw_text, _confidence = parser._ocr_data(prepared, lang='eng', psm=6, runtime=runtime)
            raw_attempts.append(raw_text)
            level, discount = parser.parse_hint_ocr_text(raw_text)
            if level is not None and discount is not None:
                return (level, discount, ' | '.join(raw_attempts))
            if discount is not None and discount_only is None:
                discount_only = discount
    return (None, discount_only, ' | '.join(raw_attempts))
