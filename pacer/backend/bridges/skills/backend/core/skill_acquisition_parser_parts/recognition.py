"""Read and rank OCR candidates from skill row crops."""
from __future__ import annotations

import copy
import hashlib
import re
from collections import Counter
from typing import Any
import cv2
import numpy as np

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def _harvest_fixed_text_lines(parser, image, engine, upscale, *, minimum=0.95):
    """Recognize ink-bounded lines in known field crops; uncertain cases fall back."""
    if not image.size or image.shape[0] > 150 or image.shape[1] > 700:
        return None
    if image.ndim == 2:
        mask = image > 127
    else:
        blue, green, red = (image[:, :, i].astype(np.int16) for i in range(3))
        mask = (red > blue + 35) & (red > green + 20) & (red < 220) & (green < 180)
    rows = np.flatnonzero(mask.sum(axis=1) >= 2)
    if not len(rows):
        return None
    groups = np.split(rows, np.where(np.diff(rows) > 4)[0] + 1)
    if not 1 <= len(groups) <= 4 or any((not 8 <= group[-1] - group[0] + 1 <= 42 for group in groups)):
        return None
    harvest = parser.active_harvest_ocr()
    items = []
    for group in groups:
        top, bottom = (max(0, int(group[0]) - 2), min(image.shape[0], int(group[-1]) + 3))
        columns = np.flatnonzero(mask[top:bottom].any(axis=0))
        left, right = (max(0, int(columns[0]) - 2), min(image.shape[1], int(columns[-1]) + 3))
        with parser.harvest_lock(harvest):
            result, _ = engine(image[top:bottom, left:right], use_det=False, use_cls=False)
            if harvest is not None:
                harvest['rapid_calls'] += 1
        if not result or len(result) != 1 or float(result[0][1]) < minimum:
            return None
        text = str(result[0][0]).strip()
        if not text:
            return None
        items.append(dict(text=text, confidence=float(result[0][1]), box=[[left * upscale, top * upscale], [right * upscale, top * upscale], [right * upscale, bottom * upscale], [left * upscale, bottom * upscale]]))
    return items


def _rapidocr_ocr_data(parser, image: np.ndarray, *, upscale: int=2, force_detection: bool=False, full_resolution: bool=False) -> list[dict[str, Any]]:
    harvest = parser.active_harvest_ocr()
    cache_key = (image.shape, str(image.dtype), upscale, force_detection, full_resolution, hashlib.sha256(image.tobytes()).digest()) if harvest is not None else None
    if harvest is not None:
        with parser.harvest_lock(harvest):
            if cache_key in harvest['cache']:
                harvest['cache_hits'] += 1
                return copy.deepcopy(harvest['cache'][cache_key])
            if len(harvest['cache']) >= 2048:
                harvest['cache'].pop(next(iter(harvest['cache'])))
    engine = parser._rapidocr_engine()
    if full_resolution and harvest is not None:
        with parser.harvest_lock(harvest):
            if 'full_resolution_engine' not in harvest:
                from core.ocr_runtime import create_ocr
                harvest['full_resolution_engine'] = create_ocr()
            engine = harvest['full_resolution_engine']
    if harvest is not None and (not force_detection):
        lines = parser._harvest_fixed_text_lines(image, engine, upscale)
        if lines is not None:
            with parser.harvest_lock(harvest):
                harvest['cache'][cache_key] = copy.deepcopy(lines)
            return lines
    prepared = image
    if upscale > 1:
        prepared = cv2.resize(image, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    try:
        with parser.harvest_lock(harvest):
            result, _elapse = engine(prepared, use_det=True, use_cls=False) if harvest is not None and (not full_resolution) else engine(prepared)
            if harvest is not None:
                harvest['rapid_calls'] += 1
    except Exception as exc:
        raise parser.SkillAcquisitionOcrRuntimeError(f'rapidocr_ocr_failed:{exc}') from exc
    items: list[dict[str, Any]] = []
    for entry in result or []:
        text = str(entry[1]).strip()
        if not text:
            continue
        try:
            score = float(entry[2])
        except (TypeError, ValueError):
            score = 0.0
        box = entry[0] if len(entry) > 0 and entry[0] else None
        items.append({'text': text, 'confidence': score, 'box': box})
    if harvest is not None:
        with parser.harvest_lock(harvest):
            harvest['cache'][cache_key] = copy.deepcopy(items)
    return items


def _rapidocr_box_center(box: Any) -> tuple[float, float]:
    if not box:
        return (0.0, 0.0)
    try:
        points = [[float(coord) for coord in point] for point in box]
    except (TypeError, ValueError):
        return (0.0, 0.0)
    if not points:
        return (0.0, 0.0)
    x_values = [point[0] for point in points]
    y_values = [point[1] for point in points]
    return (sum(y_values) / len(y_values), sum(x_values) / len(x_values))


def _rapidocr_join_text(parser, items: list[dict[str, Any]], *, min_confidence: float=0.5, multi_line: bool=False) -> tuple[str, float]:
    kept = [item for item in items if item['confidence'] >= min_confidence]
    if not kept:
        return ('', 0.0)
    if multi_line:
        kept.sort(key=lambda item: (round(parser._rapidocr_box_center(item['box'])[0] / 8.0), parser._rapidocr_box_center(item['box'])[1]))
    else:
        kept.sort(key=lambda item: parser._rapidocr_box_center(item['box'])[1])
    text = ' '.join((item['text'] for item in kept)).strip()
    confidence = sum((item['confidence'] for item in kept)) / len(kept)
    return (text, confidence)


def _rapidocr_numeric_tokens(parser, crop: np.ndarray) -> list[int]:
    """Read a numeric field with RapidOCR and abstain on non-digit text."""
    items = parser._rapidocr_ocr_data(crop, upscale=3)
    if len(items) != 1:
        return []
    item = items[0]
    if item['confidence'] < 0.9 or not re.fullmatch('\\d+', item['text']):
        return []
    return [int(item['text'])]


def _rapidocr_cost_tokens(parser, crop: np.ndarray) -> list[int]:
    """Read the single price token while ignoring an adjacent hint label."""
    value, state, _confidence = parser._rapidocr_cost_evidence(crop)
    return [value] if state == 'accepted' and value is not None else []


def _is_top_discount_hint(item: dict[str, Any], scaled_height: int) -> bool:
    """Recognize an explicit discount label above the price band."""
    if not re.fullmatch('\\d{1,2}%[O0]F[FP]', item.get('text', '').upper()):
        return False
    box = item.get('box')
    if not isinstance(box, list) or len(box) != 4:
        return False
    try:
        y_values = [float(point[1]) for point in box]
    except (IndexError, TypeError, ValueError):
        return False
    return min(y_values) >= 0 and max(y_values) <= scaled_height * 0.25


def _rapidocr_cost_evidence(parser, crop: np.ndarray) -> tuple[int | None, str, float | None]:
    """Keep absent, weak, and conflicting RapidOCR prices distinct."""
    scaled_height = crop.shape[0] * 3
    items = [item for item in parser._rapidocr_ocr_data(crop, upscale=3) if not parser._is_top_discount_hint(item, scaled_height)]
    if not items:
        return (None, 'empty', None)
    if len(items) != 1 or not re.fullmatch('\\d+', items[0]['text']):
        return (None, 'untrusted', None)
    confidence = float(items[0]['confidence'])
    return (int(items[0]['text']), 'accepted' if confidence >= 0.9 else 'weak', confidence)


def _read_description_rapidocr(parser, crop: np.ndarray) -> dict[str, Any]:
    items = parser._rapidocr_ocr_data(crop, upscale=2)
    text, confidence = parser._rapidocr_join_text(items, multi_line=True)
    cleaned = re.sub('\\s+', ' ', text).strip()
    return {'text': cleaned or None, 'confidence': round(min(1.0, confidence), 4), 'raw': text}


def _ocr_data(parser, image: np.ndarray, *, lang: str='chi_sim+eng', psm: int=7, whitelist: str | None=None, runtime: TesseractRuntime | None=None) -> tuple[str, float]:
    runtime = runtime or parser.resolve_tesseract_runtime()
    requested_languages = lang.split('+')
    available_languages = [language for language in requested_languages if language in runtime.available_languages]
    if not available_languages:
        raise parser.SkillAcquisitionOcrRuntimeError(f"ocr_language_missing:{lang}:available={','.join(sorted(runtime.available_languages))}")
    pytesseract = parser._tesseract_module(runtime)
    if pytesseract is None:
        raise parser.SkillAcquisitionOcrRuntimeError('pytesseract_module_missing')
    safe_tessdata_dir = parser._tessdata_cli_path(runtime.tessdata_dir)
    config = f'--tessdata-dir {safe_tessdata_dir} --psm {psm}'
    if whitelist:
        config += f' -c tessedit_char_whitelist={whitelist}'
    try:
        harvest = parser.active_harvest_ocr()
        if harvest is not None:
            data = parser.tesseract_stdin(image, runtime, '+'.join(available_languages), psm, whitelist)
        else:
            data = pytesseract.image_to_data(image, lang='+'.join(available_languages), config=config, output_type=pytesseract.Output.DICT)
    except Exception as exc:
        raise parser.SkillAcquisitionOcrRuntimeError(f'tesseract_ocr_failed:{exc}') from exc
    tokens: list[str] = []
    confidences: list[float] = []
    for token, raw_confidence in zip(data['text'], data['conf']):
        token = token.strip()
        if not token:
            continue
        tokens.append(token)
        try:
            confidence = float(raw_confidence)
        except (TypeError, ValueError):
            continue
        if confidence >= 0:
            confidences.append(confidence / 100.0)
    return (' '.join(tokens).strip(), sum(confidences) / len(confidences) if confidences else 0.0)


def _prepare_text_variants(crop: np.ndarray) -> list[tuple[str, np.ndarray]]:
    enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    variants = [('raw', enlarged)]
    for threshold in (130, 150, 170):
        _value, binary = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
        variants.append((f'binary_{threshold}', cv2.resize(binary, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)))
    return variants


def _read_name(parser, crop: np.ndarray, backend: str, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
    if backend == 'none':
        return {'text': None, 'confidence': 0.0, 'accepted': False, 'candidates': []}
    if backend == 'rapidocr':
        return parser._read_name_rapidocr(crop)
    candidates: list[dict[str, Any]] = []
    for variant_name, variant in parser._prepare_text_variants(crop):
        text, confidence = parser._ocr_data(variant, psm=7, runtime=runtime)
        normalized = parser._normalize_ocr_text(text)
        if normalized:
            candidates.append({'variant': variant_name, 'text': normalized, 'confidence': round(confidence, 4)})
    if not candidates:
        return {'text': None, 'confidence': 0.0, 'accepted': False, 'candidates': []}
    groups = Counter((item['text'] for item in candidates))
    candidates.sort(key=lambda item: (groups[item['text']], item['confidence'], len(item['text'])), reverse=True)
    best = candidates[0]
    support_count = groups[best['text']]
    consensus = support_count / len(candidates)
    confidence = best['confidence'] * (0.65 + 0.35 * consensus)
    contains_cjk = bool(re.search('[\\u3400-\\u9fff]', best['text']))
    latin_length = len(re.sub('[^0-9A-Za-z]', '', best['text']))
    accepted = support_count >= 2 and (contains_cjk or latin_length >= 5) or (best['confidence'] >= 0.9 and contains_cjk and (len(best['text']) >= 2))
    return {'text': best['text'] if accepted else None, 'confidence': round(min(1.0, confidence), 4), 'accepted': accepted, 'candidates': candidates}


def _read_description(parser, crop: np.ndarray, backend: str, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
    if backend == 'none':
        return {'text': None, 'confidence': 0.0, 'raw': ''}
    if backend == 'rapidocr':
        return parser._read_description_rapidocr(crop)
    enlarged = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    text, confidence = parser._ocr_data(enlarged, psm=6, runtime=runtime)
    cleaned = re.sub('\\s*\\n\\s*', ' ', text).strip()
    return {'text': cleaned or None, 'confidence': round(confidence, 4), 'raw': text}


def _read_numeric_tokens(parser, crop: np.ndarray, psm: int=6, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> list[int]:
    if backend == 'rapidocr':
        return parser._rapidocr_numeric_tokens(crop)
    enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    text, _confidence = parser._ocr_data(enlarged, lang='eng', psm=psm, whitelist='0123456789', runtime=runtime)
    return [int(token) for token in re.findall('\\d+', text)]
