"""Build skill rows from image crops and reuse verified scroll overlap."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any
import cv2
import numpy as np

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def _green_ratio(roi: np.ndarray) -> float:
    if roi.size == 0:
        return 0.0
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 90) & (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 100)
    return float(mask.mean())


def _pink_ratio(roi: np.ndarray) -> float:
    if roi.size == 0:
        return 0.0
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = (hsv[:, :, 0] >= 145) & (hsv[:, :, 0] <= 179) & (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 150)
    return float(mask.mean())


def _row_frame(row: np.ndarray, acquired: bool) -> tuple[str, str]:
    if acquired:
        return ('unknown', 'acquired_gradient')
    height = row.shape[0]
    sample = row[min(100, max(0, height - 20)):min(145, height), 270:450]
    if sample.size == 0:
        return ('unknown', 'unknown')
    mean_saturation = float(cv2.cvtColor(sample, cv2.COLOR_BGR2HSV)[:, :, 1].mean())
    if mean_saturation > 50:
        return ('gold', 'gold')
    return ('normal', 'normal')


def _perceptual_fingerprint(image: np.ndarray) -> str:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (128, 64), interpolation=cv2.INTER_AREA)
    binary = resized > float(resized.mean())
    packed = np.packbits(binary.astype(np.uint8)).tobytes()
    return hashlib.sha256(packed).hexdigest()[:24]


def _scaled_bbox(bbox: tuple[int, int, int, int], scale: tuple[float, float]) -> list[int]:
    x1, y1, x2, y2 = bbox
    sx, sy = scale
    return [round(x1 * sx), round(y1 * sy), round(x2 * sx), round(y2 * sy)]


def _write_row_icon(parser, row: np.ndarray, *, output_dir: Path | None, page_index: int, row_index: int) -> str | None:
    if output_dir is None:
        return None
    icon = row[35:min(125, row.shape[0]), 12:98]
    if not icon.size:
        return None
    icon_dir = output_dir / 'icons'
    icon_dir.mkdir(parents=True, exist_ok=True)
    icon_name = f'page_{page_index:02d}_row_{row_index:02d}_icon.png'
    icon_path = icon_dir / icon_name
    if not parser.write_image(str(icon_path), icon):
        raise OSError(f'failed to write icon crop: {icon_path}')
    return str(Path('icons') / icon_name).replace('\\', '/')


def _reuse_shifted_row_entry(parser,
    normalized: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    prev_normalized: np.ndarray | None,
    prev_entries_by_bbox: dict[tuple[int, int, int, int], dict[str, Any]] | None,
    shift: float | None,
    source_page: Path,
    page_index: int,
    row_index: int,
    source_scale: tuple[float, float],
    output_dir: Path | None,
) -> dict[str, Any] | None:
    if prev_normalized is None or not prev_entries_by_bbox or type(shift) not in (int, float):
        return None
    if not 1 <= float(shift) <= parser.MAX_SKILL_OVERLAP_SHIFT:
        return None
    x1, y1, x2, y2 = bbox
    if y1 == parser.LIST_VIEWPORT[1] and (y2 - y1) < parser.ROW_HEIGHT:
        return None
    if (y2 - y1) != parser.ROW_HEIGHT:
        return None
    expected_py1 = y1 + round(float(shift))
    match_bbox: tuple[int, int, int, int] | None = None
    prev_entry: dict[str, Any] | None = None
    best_dist = 4
    for cand_bbox, cand_entry in prev_entries_by_bbox.items():
        px1, py1, px2, py2 = cand_bbox
        if px1 != x1 or px2 != x2 or (py2 - py1) != parser.ROW_HEIGHT:
            continue
        dist = abs(py1 - expected_py1)
        if dist <= 3 and dist < best_dist:
            best_dist = dist
            match_bbox = cand_bbox
            prev_entry = cand_entry
    if match_bbox is None or prev_entry is None:
        return None
    px1, py1, px2, py2 = match_bbox
    curr_row = normalized[y1:y2, x1:x2]
    prev_row = prev_normalized[py1:py2, px1:px2]
    diff = cv2.absdiff(prev_row, curr_row)
    if float(diff.mean()) >= 2.0 or float(np.percentile(diff, 99)) > 12.0:
        return None
    right_diff = diff[:, 465:650]
    if float(right_diff.mean()) >= 1.5 or int(right_diff.max()) > 25:
        return None
    acquired = parser._pink_ratio(curr_row[:, 490:650]) > 0.01
    plus_available = not acquired and parser._green_ratio(curr_row[:, 590:650]) > 0.01
    minus_state = 'not_applicable' if acquired else 'available' if parser._green_ratio(curr_row[:, 465:525]) > 0.01 else 'disabled'
    if (
        acquired != bool(prev_entry.get('acquired'))
        or plus_available != bool(prev_entry.get('plus_available'))
        or minus_state != prev_entry.get('minus_state')
    ):
        return None
    icon_crop_relative = parser._write_row_icon(curr_row, output_dir=output_dir, page_index=page_index, row_index=row_index)
    reused = copy.deepcopy(prev_entry)
    reused['icon_crop'] = icon_crop_relative
    reused['source_pages'] = [str(source_page)]
    reused['row_fingerprint'] = parser._perceptual_fingerprint(curr_row)
    if isinstance(reused.get('source_evidence'), list) and reused['source_evidence']:
        ev = reused['source_evidence'][0]
        ev['source_page'] = str(source_page)
        ev['page_index'] = page_index
        ev['row_index'] = row_index
        ev['row_bbox'] = parser._scaled_bbox(bbox, source_scale)
        ev['normalized_row_bbox'] = list(bbox)
        ev['icon_crop'] = icon_crop_relative
    harvest = parser.active_harvest_ocr()
    if isinstance(harvest, dict):
        with parser.harvest_lock(harvest):
            harvest['shift_row_cache_hits'] = harvest.get('shift_row_cache_hits', 0) + 1
            harvest['cache_hits'] = harvest.get('cache_hits', 0) + 1
    return reused


def _parse_row(parser, normalized: np.ndarray, bbox: tuple[int, int, int, int], *, source_page: Path, page_index: int, row_index: int, source_scale: tuple[float, float], output_dir: Path | None, ocr_backend: str, runtime: TesseractRuntime | None) -> dict[str, Any]:
    x1, y1, x2, y2 = bbox
    row = normalized[y1:y2, x1:x2]
    row_height = row.shape[0]
    top_partial = y1 == parser.LIST_VIEWPORT[1] and row_height < parser.ROW_HEIGHT
    icon_crop_relative = parser._write_row_icon(row, output_dir=output_dir, page_index=page_index, row_index=row_index)
    harvest = parser.active_harvest_ocr()
    row_cache = harvest.get('row_cache') if isinstance(harvest, dict) else None
    row_cache_key = (ocr_backend, top_partial, row.shape, hashlib.sha256(row.tobytes()).digest()) if isinstance(row_cache, dict) else None
    if row_cache_key is not None:
        with parser.harvest_lock(harvest):
            if row_cache_key in row_cache:
                harvest['row_cache_hits'] = harvest.get('row_cache_hits', 0) + 1
                harvest['cache_hits'] += 1
                cached = copy.deepcopy(row_cache[row_cache_key])
                cached['icon_crop'] = icon_crop_relative
                cached['source_pages'] = [str(source_page)]
                evidence_item = cached['source_evidence'][0]
                evidence_item['source_page'] = str(source_page)
                evidence_item['page_index'] = page_index
                evidence_item['row_index'] = row_index
                evidence_item['row_bbox'] = parser._scaled_bbox(bbox, source_scale)
                evidence_item['normalized_row_bbox'] = list(bbox)
                evidence_item['icon_crop'] = icon_crop_relative
                return cached
    name_crop = row[0:min(50, row_height), 100:470]
    description_crop = row[0:row_height, 100:470] if top_partial else row[45:min(132, row_height), 100:470]
    name_result = {'text': None, 'confidence': 0.0, 'accepted': False, 'candidates': []} if top_partial else parser._read_name(name_crop, ocr_backend, runtime)
    description_result = parser._read_description(description_crop, ocr_backend, runtime)
    acquired = parser._pink_ratio(row[:, 490:650]) > 0.01
    plus_available = not acquired and parser._green_ratio(row[:, 590:650]) > 0.01
    cost_evidence = {'value': None, 'source': 'not_applicable', 'confidence': None, 'rapidocr_confidence': None, 'tesseract_confidence': None} if acquired else parser._read_cost_evidence(row, top_partial=top_partial, runtime=runtime, backend=ocr_backend)
    cost = cost_evidence['value']
    hint_level, discount_percent, hint_ocr_raw = parser._read_hint(row, runtime=runtime, backend=ocr_backend)
    rarity, frame = parser._row_frame(row, acquired)
    minus_state = 'not_applicable' if acquired else 'available' if parser._green_ratio(row[:, 465:525]) > 0.01 else 'disabled'
    unknown_reason: list[str] = []
    if ocr_backend == 'none':
        unknown_reason.extend(['name_ocr_unavailable', 'description_ocr_unavailable'])
    else:
        if top_partial:
            unknown_reason.append('name_not_visible_in_top_partial')
        elif name_result['text'] is None:
            unknown_reason.append('name_low_confidence_requires_review' if name_result['candidates'] else 'name_ocr_empty')
        elif name_result['confidence'] < 0.75:
            unknown_reason.append('name_low_confidence_requires_review')
        if description_result['text'] is None:
            unknown_reason.append('description_ocr_empty')
        elif description_result['confidence'] < 0.6:
            unknown_reason.append('description_low_confidence_requires_review')
    if not acquired and cost is None:
        unknown_reason.append('cost_unreadable')
    if rarity == 'unknown':
        unknown_reason.append('rarity_acquired_frame_ambiguous')
    if row_height < parser.ROW_HEIGHT:
        unknown_reason.append('row_partially_visible')
    effective_name_confidence = name_result['confidence'] if name_result['accepted'] else 0.0
    field_confidences = [0.95, effective_name_confidence, description_result['confidence']]
    if acquired or cost is not None:
        field_confidences.append(0.95)
    if hint_level is not None:
        field_confidences.append(0.9)
    confidence = round(sum(field_confidences) / len(field_confidences), 4)
    scaled_bbox = parser._scaled_bbox(bbox, source_scale)
    evidence = {'source_page': str(source_page), 'page_index': page_index, 'row_index': row_index, 'row_bbox': scaled_bbox, 'normalized_row_bbox': list(bbox), 'icon_crop': icon_crop_relative, 'cost_evidence': dict(cost_evidence), 'name_ocr_candidates': name_result['candidates'], 'description_ocr_raw': description_result['raw'], 'hint_ocr_raw': hint_ocr_raw}
    entry = {'name': name_result['text'], 'description': description_result['text'], 'rarity': rarity, 'frame': frame, 'acquired': acquired, 'hint_level': hint_level, 'discount_percent': discount_percent, 'cost': cost, 'cost_evidence': cost_evidence, 'plus_available': plus_available, 'minus_state': minus_state, 'icon_crop': icon_crop_relative, 'source_pages': [str(source_page)], 'source_evidence': [evidence], 'confidence': confidence, 'field_confidence': {'structure': 0.95, 'name': round(effective_name_confidence, 4), 'description': description_result['confidence'], 'cost': cost_evidence['confidence'] if cost_evidence['source'] in {'tesseract_fallback', 'tesseract_crosscheck'} else 0.95 if acquired or cost is not None else 0.0, 'hint': 0.9 if hint_level is not None else None}, 'unknown_reason': unknown_reason, 'row_fingerprint': parser._perceptual_fingerprint(row), 'ocr_raw': {'name_candidates': name_result['candidates'], 'description': description_result['raw'], 'hint': hint_ocr_raw}}
    if row_cache_key is not None:
        with parser.harvest_lock(harvest):
            if len(row_cache) >= 512:
                row_cache.pop(next(iter(row_cache)))
            row_cache[row_cache_key] = copy.deepcopy(entry)
    return entry
