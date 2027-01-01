"""Deduplicate rows and assemble review packs and planner observations."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable
import cv2
import numpy as np

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def _dedupe_key(entry: dict[str, Any]) -> tuple[str, str]:
    name = entry.get('name')
    if name:
        normalized_name = re.sub('[^0-9A-Za-z\\u3400-\\u9fff]+', '', str(name)).lower()
        if normalized_name:
            return ('name', normalized_name)
    return ('fingerprint', str(entry.get('row_fingerprint', '')))


def _semantic_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub('\\s+', '', value)
    return text or None


def _continuation_entries_match(parser, previous_entry: dict[str, Any], current_entry: dict[str, Any]) -> bool:
    """Require explicit identity before joining two visible fragments."""
    previous_name = parser._semantic_text(previous_entry.get('name'))
    current_name = parser._semantic_text(current_entry.get('name'))
    previous_description = parser._semantic_text(previous_entry.get('description'))
    current_description = parser._semantic_text(current_entry.get('description'))
    return previous_name is not None and current_name is not None and (previous_description is not None) and (current_description is not None) and (previous_name == current_name) and (previous_description == current_description)


def _entry_has_complete_row(parser, entry: dict[str, Any]) -> bool:
    for evidence in entry.get('source_evidence', []):
        bbox = evidence.get('normalized_row_bbox')
        if not evidence.get('fragment_only') and isinstance(bbox, list) and (len(bbox) == 4) and all((type(value) is int for value in bbox)) and (bbox[3] - bbox[1] >= parser.ROW_HEIGHT):
            return True
    return False


def _entry_field_value(parser, entry: dict[str, Any], field: str) -> Any:
    value = entry.get(field)
    if field in {'name', 'description'}:
        return parser._semantic_text(value)
    return value


def _bottom_clip_followed_by_full_row(parser, partial: dict[str, Any], complete: dict[str, Any]) -> bool:
    """Recognize a bottom-clipped row reobserved in full on the next page."""
    name = parser._semantic_text(partial.get('name'))
    if not name or name != parser._semantic_text(complete.get('name')):
        return False
    if parser._entry_has_complete_row(partial):
        return False
    if _rarity_conflict(partial, complete):
        return False
    for left in partial.get('source_evidence', []):
        box = left.get('normalized_row_bbox')
        page = left.get('page_index')
        if (left.get('fragment_only') or type(page) is not int
                or not isinstance(box, list) or len(box) != 4
                or not all(type(v) is int for v in box)
                or box[3] != parser.LIST_VIEWPORT[3]
                or not 0 < box[3] - box[1] < parser.ROW_HEIGHT):
            continue
        for right in complete.get('source_evidence', []):
            full = right.get('normalized_row_bbox')
            if (right.get('fragment_only') or right.get('page_index') != page + 1
                    or not isinstance(full, list) or len(full) != 4
                    or not all(type(v) is int for v in full)
                    or full[3] - full[1] != parser.ROW_HEIGHT):
                continue
            if (box[0] == full[0] and box[2] == full[2]
                    and 0 < box[1] - full[1] <= parser.MAX_SKILL_OVERLAP_SHIFT):
                return True
    return False


def _description_key(text: str) -> str:
    return re.sub(r'[^0-9A-Za-z\u3400-\u9fff]+', '', text).lower()


def _clipped_description_matches(visible: str, full: str) -> bool:
    """Compare the visible prefix, locating tag boundaries in the complete row."""
    expected = _description_key(full)
    if not visible:
        return False
    if expected.startswith(visible):
        return True
    # OCR can read the opening angle of a distance/style tag as a Latin glyph.
    # Ignore one such glyph only at a known delimiter, never edit the skill
    # name, the body of the effect, numeric requirements or the tag itself.
    for mark in re.finditer(r'[<＜〈《]', full):
        pos = len(_description_key(full[:mark.start()]))
        if (0 < pos < len(visible) - 1 and 'a' <= visible[pos] <= 'z'
                and expected.startswith(visible[:pos] + visible[pos + 1:])):
            return True
    return False


_BOTTOM_TOOLBAR_ARTIFACTS = ('显示说明', '默认', '升序', '降序')
_TRANSIENT_OCCLUSION_REASONS = ('row_partially_visible', 'cost_unreadable', 'description_ocr_empty', 'description_low_confidence_requires_review')


def _strip_toolbar_artifacts(text: str | None) -> str | None:
    if not isinstance(text, str):
        return text
    cleaned = re.sub(r'(?:显示说明|默认|升序|降序)', '', text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned or None


def _toolbar_occluded_description_matches(occ_key: str, full_text: str) -> bool:
    if not occ_key:
        return False
    if _clipped_description_matches(occ_key, full_text):
        return True
    full_key = _description_key(full_text)
    if len(occ_key) < 4 or not full_key:
        return False
    prev = [0] * (len(full_key) + 1)
    for ch in occ_key:
        cur = [0]
        for j, fch in enumerate(full_key, 1):
            cur.append(prev[j - 1] + 1 if ch == fch else max(cur[j - 1], prev[j]))
        prev = cur
    return (prev[-1] / len(occ_key)) >= 0.72


def _entry_overlaps_bottom_toolbar(entry: dict[str, Any]) -> bool:
    from core.skill_scroll import SKILL_LIST_VISIBLE_BOTTOM
    for evidence in entry.get('source_evidence', []):
        bbox = evidence.get('normalized_row_bbox') or evidence.get('row_bbox')
        if isinstance(bbox, list) and len(bbox) == 4 and all((type(value) is int for value in bbox)) and (bbox[3] > SKILL_LIST_VISIBLE_BOTTOM):
            return True
    return False


def _occluded_agrees_with_clean(parser, occluded: dict[str, Any], clean: dict[str, Any]) -> bool:
    if not parser._entry_has_complete_row(occluded):
        # A fragment lacks independent evidence for the hidden text and
        # controls. The more permissive toolbar comparison is for whole rows.
        return parser._partial_agrees_with_complete(occluded, clean)
    occluded_by_toolbar = _entry_overlaps_bottom_toolbar(occluded) and not _entry_overlaps_bottom_toolbar(clean)
    if not occluded_by_toolbar:
        return parser._partial_agrees_with_complete(occluded, clean)
    if _rarity_conflict(occluded, clean):
        return False
    for field in ('name', 'description', 'cost', 'hint_level', 'discount_percent'):
        occ_val = parser._entry_field_value(occluded, field)
        clean_val = parser._entry_field_value(clean, field)
        if field == 'description' and isinstance(occ_val, str) and isinstance(clean_val, str):
            occ_clean = _strip_toolbar_artifacts(occ_val) or occ_val
            occ_key = _description_key(occ_clean)
            matched = (
                _toolbar_occluded_description_matches(occ_key, clean_val)
                if occluded_by_toolbar
                else _clipped_description_matches(occ_key, clean_val)
            )
            if occ_key and matched:
                continue
            if occ_key and occ_key != _description_key(clean_val):
                return False
            continue
        if occ_val is not None and occ_val != clean_val:
            return False
    if occluded.get('acquired') != clean.get('acquired'):
        return False
    if occluded.get('minus_state') != clean.get('minus_state'):
        return False
    if occluded.get('plus_available') != clean.get('plus_available'):
        if not (
            occluded_by_toolbar
            and occluded.get('acquired') is False
            and clean.get('acquired') is False
            and occluded.get('plus_available') is False
            and clean.get('plus_available') is True
        ):
            return False
    return True


def _rarity_conflict(left, right):
    a, b = left.get('rarity'), right.get('rarity')
    return a not in (None, 'unknown') and b not in (None, 'unknown') and a != b


def _partial_agrees_with_complete(parser, partial: dict[str, Any], complete: dict[str, Any]) -> bool:
    if _rarity_conflict(partial, complete):
        return False
    clipped = not parser._entry_has_complete_row(partial)
    if (clipped and _entry_overlaps_bottom_toolbar(partial)
            and not parser._bottom_clip_followed_by_full_row(partial, complete)):
        return False
    partial_is_clipped_or_occluded = clipped or _entry_overlaps_bottom_toolbar(partial)
    for field in ('name', 'description', 'cost', 'hint_level', 'discount_percent'):
        partial_value = parser._entry_field_value(partial, field)
        complete_value = parser._entry_field_value(complete, field)
        if field == 'description' and isinstance(partial_value, str) and isinstance(complete_value, str):
            partial_clean = _strip_toolbar_artifacts(partial_value) or partial_value
            partial_value = _description_key(partial_clean)
            if partial_is_clipped_or_occluded and _clipped_description_matches(partial_value, complete_value):
                continue
            complete_value = _description_key(complete_value)
        if partial_value is not None and partial_value != complete_value:
            return False
    return all((partial.get(field) == complete.get(field) for field in ('plus_available', 'minus_state', 'acquired')))


def _complete_entries_agree(parser, entries: list[dict[str, Any]]) -> bool:
    canonical = entries[0]
    return all((parser._partial_agrees_with_complete(entry, canonical) and parser._partial_agrees_with_complete(canonical, entry) for entry in entries[1:]))


def _footer_row_matches(parser, old, new, boxes, images, shift):
    """Compare only the unobscured pixels at the measured scroll offset.

    A floating toolbar can cover the discount even when the title and the
    first line of the hint are visible. Never combine values across pages.
    """
    from core.skill_scroll import SKILL_LIST_VISIBLE_BOTTOM
    prev, full = boxes
    if (type(shift) not in (int, float) or not 1 <= shift <= parser.MAX_SKILL_OVERLAP_SHIFT
            or prev[3] != parser.LIST_VIEWPORT[3] or 'row_partially_visible' not in old['unknown_reason']
            or prev[1] + 44 <= SKILL_LIST_VISIBLE_BOTTOM
            or abs(prev[1] - full[1] - shift) > 10):
        return False
    y = prev[1] + 2
    end = SKILL_LIST_VISIBLE_BOTTOM
    if end - y < 16:
        return False
    dy = round(shift)

    def matches(x1, x2):
        crops = [cv2.cvtColor(img[y-offset:end-offset, x1:x2], cv2.COLOR_BGR2GRAY)
                 for img, offset in zip(images, (0, dy))]
        return (min(crop.std() for crop in crops) > 12
                and cv2.matchTemplate(crops[1], crops[0], cv2.TM_CCOEFF_NORMED)[0, 0] >= .95)

    if not matches(140, 382):
        return False
    if old.get('discount_percent') == new.get('discount_percent'):
        return True
    # A clean conflicting discount is not removable. Require positive evidence
    # that the toolbar actually covered this lower row, not just similar text.
    return (type(new.get('hint_level')) is int and type(new.get('discount_percent')) is int
            and prev[1] + 28 >= end and matches(522, 650)
            and any(label in old.get('description', '') for label in ('默认', '升序', '显示说明')))


def _prefer_clear_reobservations(parser, entries, paths, shifts=None):
    """Use a fully verified row on the next page when the footer obscured its price.

    No values are spliced between observations. Require an exact name and
    tier, matching title pixels, consistent controls and independent price
    evidence. Retain conflicting visible prices, hints or complete rows.
    """
    if len(paths)<2:
        return entries
    groups = {}
    for i,row in enumerate(entries):
        groups.setdefault(_dedupe_key(row),[]).append(i)
    omitted=set()
    for pair in groups.values():
        if len(pair)!=2:
            continue
        i,j=pair
        old,new=entries[i],entries[j]
        reasons=set(old.get('unknown_reason') or [])
        if ('cost_unreadable' not in reasons or reasons-{'cost_unreadable','row_partially_visible'}
                or old.get('cost') is not None or new.get('unknown_reason')!=[]
                or type(new.get('cost')) is not int or new['cost']<=0
                or not new.get('name') or new.get('rarity') in (None,'unknown')
                or new.get('acquired') is not False or new.get('plus_available') is not True
                or new.get('minus_state')!='disabled'
                or any(old.get(k)!=new.get(k) for k in ('name','rarity','frame','acquired','plus_available',
                                                          'minus_state','hint_level'))):
            continue
        desc=''.join((old.get('description') or '').split())
        if (not desc or not new.get('description') or
                (_description_key(desc)!=_description_key(new['description']) and
                 not ('row_partially_visible' in reasons and any(k in desc for k in ('默认','显示说明','升序'))))):
            continue
        if (min((row.get('field_confidence') or {}).get('name') or 0 for row in (old,new))<.90
                or any(((new.get('field_confidence') or {}).get(k) or 0)<.90
                       for k in ('cost','structure','description'))):
            continue
        a,b=(r.get('source_evidence') or [] for r in (old,new))
        if len(a)!=1 or len(b)!=1 or a[0].get('fragment_only') or b[0].get('fragment_only'):
            continue
        left,right=a[0],b[0]
        p=left.get('page_index')
        if (type(p) is not int or not 0<=p<len(paths)-1 or right.get('page_index')!=p+1
                or left.get('source_page')!=str(paths[p]) or right.get('source_page')!=str(paths[p+1])):
            continue
        boxes=[x.get('normalized_row_bbox') for x in (left,right)]
        if not all(isinstance(r,list) and len(r)==4 and all(type(v) is int for v in r) for r in boxes):
            continue
        prev,full=boxes
        if (prev[::2]!=full[::2] or not 956<prev[3]<=parser.LIST_VIEWPORT[3]
                or not 75<=prev[3]-prev[1]<=parser.ROW_HEIGHT
                or full[3]-full[1]!=parser.ROW_HEIGHT or full[1]<480 or full[3]>940
                or not 0<prev[1]-full[1]<=parser.MAX_SKILL_OVERLAP_SHIFT):
            continue
        # Read the two declared capture paths, never a path supplied by OCR.
        images=[parser._normalize_image(parser._read_image(paths[k]))[0] for k in (p,p+1)]
        if any(img.shape[:2]!=(1280,720) for img in images):
            continue
        if _footer_row_matches(parser, old, new, boxes, images, (shifts or {}).get(p+1)):
            omitted.add(i)
            continue
        if old.get('discount_percent') != new.get('discount_percent'):
            continue
        title=cv2.cvtColor(images[0][prev[1]+8:prev[1]+44,140:382],cv2.COLOR_BGR2GRAY)
        area=cv2.cvtColor(images[1][full[1]-6:full[1]+58,138:384],cv2.COLOR_BGR2GRAY)
        if title.std()>12 and cv2.matchTemplate(area,title,cv2.TM_CCOEFF_NORMED).max()>=.95:
            omitted.add(i)
    return [row for i,row in enumerate(entries) if i not in omitted]


def deduplicate_skill_entries(parser, entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate rows while retaining every source evidence item."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    order: list[tuple[str, str]] = []
    for raw_entry in entries:
        entry = copy.deepcopy(raw_entry)
        key = parser._dedupe_key(entry)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(entry)
    merged: list[dict[str, Any]] = []
    for key in order:
        group = grouped[key]
        complete_entries = [entry for entry in group if parser._entry_has_complete_row(entry)]
        partial_entries = [entry for entry in group if not parser._entry_has_complete_row(entry)]
        clean_complete = [entry for entry in complete_entries if not _entry_overlaps_bottom_toolbar(entry)
                          and type(entry.get('cost')) is int and entry['cost']>0
                          and not (set(entry.get('unknown_reason',())) & set(_TRANSIENT_OCCLUSION_REASONS))]
        other_entries = [entry for entry in group if entry not in clean_complete]
        clean_corroborates_all = (
            bool(clean_complete)
            and bool(other_entries)
            and parser._complete_entries_agree(clean_complete)
            and all(_occluded_agrees_with_clean(parser, entry, clean_complete[0]) for entry in other_entries)
        )
        complete_corroborates_partials = bool(complete_entries) and bool(partial_entries) and parser._complete_entries_agree(complete_entries) and all((any((parser._partial_agrees_with_complete(partial, complete) for complete in complete_entries)) for partial in partial_entries))
        if clean_corroborates_all:
            representative_pool = clean_complete
        elif complete_corroborates_partials:
            representative_pool = complete_entries
        else:
            representative_pool = group
        representative = max(representative_pool, key=lambda item: float(item.get('confidence', 0.0) or 0.0))
        combined = copy.deepcopy(representative)
        combined['source_pages'] = list(dict.fromkeys((page for entry in group for page in entry.get('source_pages', []))))
        combined['source_evidence'] = [evidence for entry in group for evidence in entry.get('source_evidence', [])]
        reasons = list(dict.fromkeys((reason for entry in group for reason in entry.get('unknown_reason', []))))
        if clean_corroborates_all:
            clean_reasons = {r for entry in clean_complete for r in entry.get('unknown_reason', [])}
            drop_reasons = {r for r in _TRANSIENT_OCCLUSION_REASONS if r not in clean_reasons}
            if not (type(representative.get('cost')) is int and representative['cost'] > 0):
                drop_reasons.discard('cost_unreadable')
            reasons = [reason for reason in reasons if reason not in drop_reasons]
        elif complete_corroborates_partials:
            reasons = [reason for reason in reasons if reason != 'row_partially_visible']
            if type(representative.get('cost')) is int and representative['cost'] > 0 and all(('cost_unreadable' not in entry.get('unknown_reason', []) for entry in complete_entries)):
                reasons = [reason for reason in reasons if reason != 'cost_unreadable']
        combined['unknown_reason'] = reasons
        merged.append(combined)
    return merged


def _has_current_run_multi_evidence_binding(skill: dict[str, Any], resolution: Any) -> bool:
    if not isinstance(resolution, dict):
        return False
    candidates = resolution.get('candidates')
    if not isinstance(candidates, list) or not candidates:
        return False
    top = candidates[0]
    if not isinstance(top, dict) or top.get('skill_id') != skill.get('skill_id'):
        return False
    evidence = top.get('evidence')
    contract = top.get('current_run_contract')
    if not isinstance(evidence, dict) or not isinstance(contract, dict):
        return False
    return resolution.get('status') == 'auto_confirmed' and resolution.get('binding_policy') == 'current_run_multi_evidence' and (float(resolution.get('confidence', 0.0) or 0.0) >= 0.7) and (int(resolution.get('evidence_dimensions', 0) or 0) >= 3) and (not resolution.get('unknown_reason')) and (not top.get('hard_conflicts')) and (evidence.get('cost') == 1.0) and (evidence.get('rarity') == 1.0) and (evidence.get('icon_color') == 1.0) and (contract.get('version') == 'current_run_multi_evidence.v1') and isinstance(contract.get('local_db_id'), str) and contract['local_db_id'].isdigit() and (contract.get('identity_status') in {'manual_verified', 'exact_local_db_id_join'}) and (contract.get('metadata_status') in {'manual_verified', 'external_cross_checked'}) and (contract.get('description_anchor_exact') is True or contract.get('name_score_threshold_met') is True) and ('row_partially_visible' not in set(skill.get('unknown_reason') or []))


def build_skill_planner_observation(parser, manifest: dict[str, Any], *, name_to_skill_id: dict[str, str], min_confidence: float=0.75) -> dict[str, Any]:
    """Convert reviewed recognition output into planner-safe observations.

    Exact, externally supplied name mappings are mandatory.  This adapter does
    not fuzzy-match OCR text and never creates a purchase request.
    """
    available_skills: list[dict[str, Any]] = []
    owned_skills: list[str] = []
    observed_hint_levels: dict[str, int] = {}
    skipped: list[dict[str, Any]] = []
    for skill in manifest.get('skills', []):
        name = skill.get('name')
        evidence = skill.get('source_evidence', [])
        if not name:
            skipped.append({'name': None, 'reason': 'name_unknown', 'source_evidence': evidence})
            continue
        resolution = skill.get('name_resolution')
        if (skill.get('acquired') is True and skill.get('skill_id')
                and isinstance(resolution, dict) and resolution.get('status') == 'auto_confirmed'):
            skill_id = str(skill['skill_id'])
        else:
            skill_id = name_to_skill_id.get(str(name))
        if not skill_id:
            skipped.append({'name': name, 'reason': 'skill_id_unmapped', 'source_evidence': evidence})
            continue
        field_confidence = dict(skill.get('field_confidence', {}))
        name_confidence = float(field_confidence.get('name', 0.0) or 0.0)
        strong_resolution = isinstance(resolution, dict) and resolution.get('status') == 'auto_confirmed' and (float(resolution.get('confidence', 0.0) or 0.0) >= min_confidence) and (float(resolution.get('margin', 0.0) or 0.0) >= 0.1) and (int(resolution.get('evidence_dimensions', 0) or 0) >= 3)
        current_run_resolution = parser._has_current_run_multi_evidence_binding(skill, resolution)
        acquired_twin_resolution = (
            skill.get('acquired') is True
            and isinstance(resolution, dict)
            and resolution.get('status') == 'auto_confirmed'
            and resolution.get('binding_policy') == 'acquired_unique_twin'
            and float(resolution.get('confidence', 0.0) or 0.0) >= min_confidence
        )
        trusted_resolution = strong_resolution or current_run_resolution or acquired_twin_resolution
        if not trusted_resolution and name_confidence < min_confidence:
            skipped.append({'name': name, 'skill_id': skill_id, 'reason': 'name_confidence_low', 'source_evidence': evidence})
            continue
        if 'row_partially_visible' in skill.get('unknown_reason', []):
            skipped.append({'name': name, 'skill_id': skill_id, 'reason': 'partial_row_not_planner_safe', 'source_evidence': evidence})
            continue
        if trusted_resolution:
            structure_confidence = float(field_confidence.get('structure', 1.0) or 0.0)
            cost_confidence = float(field_confidence.get('cost', 0.0) or 0.0)
            confidence = min(structure_confidence, cost_confidence)
            if not current_run_resolution:
                confidence = min(float(resolution['confidence']), confidence)
        else:
            confidence = float(skill.get('confidence', 0.0))
        if confidence < min_confidence:
            skipped.append({'name': name, 'skill_id': skill_id, 'reason': 'recognition_confidence_low', 'source_evidence': evidence})
            continue
        if skill.get('acquired'):
            if skill_id not in owned_skills:
                owned_skills.append(skill_id)
            continue
        cost = skill.get('cost')
        if cost is None:
            skipped.append({'name': name, 'skill_id': skill_id, 'reason': 'display_cost_unknown', 'source_evidence': evidence})
            continue
        hint_level = skill.get('hint_level')
        available_skills.append({'skill_id': skill_id, 'display_cost': int(cost), 'recognition_confidence': confidence, 'cost_basis': 'observed_final', 'observed_hint_level': hint_level, 'observed_discount_percent': skill.get('discount_percent'), 'source_evidence': evidence, **({'identity_binding': {'status': resolution['status'], 'confidence': float(resolution['confidence']), 'margin': float(resolution['margin']), 'evidence_dimensions': int(resolution['evidence_dimensions']), 'binding_policy': resolution.get('binding_policy'), **({'evidence': dict(resolution['candidates'][0]['evidence'])} if isinstance(resolution.get('candidates'), list) and resolution['candidates'] and isinstance(resolution['candidates'][0], dict) and isinstance(resolution['candidates'][0].get('evidence'), dict) else {}), **({'current_run_contract': dict(resolution['candidates'][0]['current_run_contract'])} if current_run_resolution else {})}} if trusted_resolution else {})})
        if hint_level is not None:
            observed_hint_levels[skill_id] = int(hint_level)
    return {'schema_version': 'uma.skill_planner_observation.v1', 'current_skill_pt': manifest.get('current_skill_points'), 'owned_skills': owned_skills, 'available_skills': available_skills, 'hint_levels': {}, 'observed_hint_levels': observed_hint_levels, 'pricing_contract': 'display_cost_is_observed_final; do_not_apply_hint_discount_again', 'skipped': skipped, 'purchase_execution_allowed': False}


def _write_review_pack(manifest: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    todo = {'schema_version': 'uma.skill_acquisition_truth_todo.v1', 'source_manifest': 'manifest.json', 'instructions': 'Confirm or correct OCR fields. Do not infer unknown skills without visual evidence.', 'items': [{'item_id': f'skill_{index:03d}', 'review_status': 'todo', 'predicted': {key: skill.get(key) for key in ('name', 'description', 'rarity', 'acquired', 'hint_level', 'discount_percent', 'cost')}, 'confirmed': None, 'source_evidence': skill.get('source_evidence', []), 'unknown_reason': skill.get('unknown_reason', [])} for index, skill in enumerate(manifest['skills'])]}
    (output_dir / 'truth.todo.json').write_text(json.dumps(todo, ensure_ascii=False, indent=2), encoding='utf-8')


def parse_single_skill_page(parser,
    path: Path,
    *,
    page_index: int,
    output_dir: Path | None,
    ocr_backend: str,
    runtime: TesseractRuntime | None,
    prev_normalized: np.ndarray | None = None,
    prev_entry_by_bbox: dict[tuple[int, int, int, int], dict[str, Any]] | None = None,
    prev_shift: float | None = None,
    prev_pt_crop: np.ndarray | None = None,
    prev_points: int | None = None,
) -> dict[str, Any]:
    source = parser._read_image(path)
    normalized, source_scale = parser._normalize_image(source)
    pt_crop = normalized[390:455, 510:690].copy()
    if (
        prev_points is not None
        and prev_pt_crop is not None
        and pt_crop.shape == prev_pt_crop.shape
        and int(cv2.absdiff(pt_crop, prev_pt_crop).max()) <= 10
    ):
        current_points = prev_points
    else:
        current_points = parser.read_current_skill_points(normalized, runtime=runtime, backend=ocr_backend)
    warning = f'current_skill_points_unreadable:{path}' if current_points is None else None
    layout = parser._detect_skill_row_layout(normalized)
    row_boxes = layout['usable_boxes']
    page_entries: list[dict[str, Any]] = []
    for row_index, bbox in enumerate(row_boxes):
        reused = parser._reuse_shifted_row_entry(
            normalized,
            bbox,
            prev_normalized=prev_normalized,
            prev_entries_by_bbox=prev_entry_by_bbox,
            shift=prev_shift,
            source_page=path,
            page_index=page_index,
            row_index=row_index,
            source_scale=source_scale,
            output_dir=output_dir,
        )
        if reused is not None:
            page_entries.append(reused)
        else:
            page_entries.append(parser._parse_row(
                normalized,
                bbox,
                source_page=path,
                page_index=page_index,
                row_index=row_index,
                source_scale=source_scale,
                output_dir=output_dir,
                ocr_backend=ocr_backend,
                runtime=runtime,
            ))
    entry_by_bbox = {tuple(entry['source_evidence'][0]['normalized_row_bbox']): entry for entry in page_entries}
    continuation_page = {
        'path': path,
        'page_index': page_index,
        'scale': source_scale,
        'top_fragment': layout['top_fragment'],
        'bottom_fragment': layout['bottom_fragment'],
        'top_entry': entry_by_bbox.get(tuple(layout['top_fragment'])) if layout['top_fragment'] else None,
        'bottom_entry': entry_by_bbox.get(tuple(layout['bottom_fragment'])) if layout['bottom_fragment'] else None,
    }
    page_result = {
        'source_page': str(path),
        'width': int(source.shape[1]),
        'height': int(source.shape[0]),
        'current_skill_points': current_points,
        'detected_usable_rows': len(page_entries),
        'row_bboxes': [parser._scaled_bbox(box, source_scale) for box in row_boxes],
        'continuation_fragments': {
            key: parser._scaled_bbox(layout[key], source_scale) if layout[key] else None
            for key in ('top_fragment', 'bottom_fragment')
        },
    }
    return {
        'page_entries': page_entries,
        'entry_by_bbox': entry_by_bbox,
        'continuation_page': continuation_page,
        'page_result': page_result,
        'current_points': current_points,
        'warning': warning,
        'normalized': normalized,
        'pt_crop': pt_crop,
    }


def parse_skill_acquisition_pages(parser, page_paths: Iterable[str | Path], *, output_dir: str | Path | None=None, ocr_backend: str='auto', assume_continuous_scroll: bool=False, tessdata_dir: str | Path | None=None, overlap_evidence: list[dict[str, Any]] | None=None) -> dict[str, Any]:
    """Parse and deduplicate one or more skill-acquisition screenshots."""
    effective_backend, rapidocr_available = parser.resolve_ocr_backend(ocr_backend)
    paths = [Path(path) for path in page_paths]
    if not paths:
        raise ValueError('at least one skill acquisition page is required')
    runtime = None if effective_backend == 'rapidocr' else parser.resolve_tesseract_runtime(tessdata_dir=tessdata_dir)
    destination = Path(output_dir) if output_dir is not None else None
    if destination is not None:
        destination.mkdir(parents=True, exist_ok=True)
    shift_by_page_index: dict[int, float] = {}
    for item in overlap_evidence or ():
        if (
            isinstance(item, dict)
            and item.get('verified') is True
            and type(item.get('page_index')) is int
            and type(item.get('shift')) in (int, float)
        ):
            shift_by_page_index[item['page_index']] = float(item['shift'])
    harvest = parser.active_harvest_ocr()
    dest_key = str(destination.resolve()) if destination is not None else None
    page_results: list[dict[str, Any]] = []
    all_entries: list[dict[str, Any]] = []
    point_values: list[int] = []
    warnings: list[str] = []
    continuation_pages: list[dict[str, Any]] = []
    prev_normalized: np.ndarray | None = None
    prev_entry_by_bbox: dict[tuple[int, int, int, int], dict[str, Any]] | None = None
    prev_pt_crop: np.ndarray | None = None
    prev_points: int | None = None
    for page_index, path in enumerate(paths):
        parsed_page = None
        if isinstance(harvest, dict) and harvest.get('preparsed_pages'):
            raw_sha = hashlib.sha256(path.read_bytes()).hexdigest()
            cache_key = (str(path.resolve()), page_index, raw_sha, dest_key, effective_backend)
            with parser.harvest_lock(harvest):
                cached_page = harvest['preparsed_pages'].get(cache_key)
                if cached_page is not None:
                    parsed_page = copy.deepcopy(cached_page)
        if parsed_page is None:
            if prev_normalized is None and page_index > 0 and prev_entry_by_bbox is not None and (page_index in shift_by_page_index):
                prev_src = parser._read_image(paths[page_index - 1])
                prev_normalized, _ = parser._normalize_image(prev_src)
            parsed_page = parser.parse_single_skill_page(
                path,
                page_index=page_index,
                output_dir=destination,
                ocr_backend=effective_backend,
                runtime=runtime,
                prev_normalized=prev_normalized,
                prev_entry_by_bbox=prev_entry_by_bbox,
                prev_shift=shift_by_page_index.get(page_index),
                prev_pt_crop=prev_pt_crop,
                prev_points=prev_points,
            )
            prev_normalized = parsed_page['normalized']
        else:
            prev_normalized = None
        current_points = parsed_page['current_points']
        if current_points is not None:
            point_values.append(current_points)
        elif parsed_page.get('warning'):
            warnings.append(parsed_page['warning'])
        all_entries.extend(parsed_page['page_entries'])
        continuation_pages.append(parsed_page['continuation_page'])
        page_results.append(parsed_page['page_result'])
        prev_entry_by_bbox = parsed_page['entry_by_bbox']
        prev_pt_crop = parsed_page.get('pt_crop')
        prev_points = current_points
    if assume_continuous_scroll:
        for previous, current in zip(continuation_pages, continuation_pages[1:]):
            previous_fragment = previous['bottom_fragment']
            current_fragment = current['top_fragment']
            if previous_fragment is None or current_fragment is None:
                continue
            previous_entry = previous['bottom_entry']
            current_entry = current['top_entry']
            fragment_evidence = {'source_page': str(current['path']), 'page_index': current['page_index'], 'row_index': None, 'row_bbox': parser._scaled_bbox(current_fragment, current['scale']), 'normalized_row_bbox': list(current_fragment), 'icon_crop': None, 'fragment_only': True, 'continuation_position': 'top'}
            if previous_entry is not None and current_entry is not None and parser._continuation_entries_match(previous_entry, current_entry):
                previous_entry['source_pages'] = list(dict.fromkeys(previous_entry['source_pages'] + [str(current['path'])]))
                previous_entry['source_evidence'].append(fragment_evidence)
    point_counts = Counter(point_values)
    current_skill_points = point_counts.most_common(1)[0][0] if point_counts else None
    if len(point_counts) > 1:
        warnings.append('current_skill_points_inconsistent_across_pages')
    skills = parser.deduplicate_skill_entries(_prefer_clear_reobservations(parser,all_entries,paths,shift_by_page_index))
    manifest = {'schema_version': parser.SCHEMA_VERSION, 'parser_mode': 'offline_review_only', 'ocr_backend': effective_backend, 'requested_ocr_backend': ocr_backend, 'ocr_runtime': {'executable': str(runtime.executable) if runtime is not None else None, 'tessdata_dir': str(runtime.tessdata_dir) if runtime is not None else None, 'available_languages': sorted(runtime.available_languages) if runtime is not None else [], 'missing_requested_languages': [language for language in ('chi_sim', 'eng') if runtime is None or language not in runtime.available_languages], 'tesseract': None if runtime is None else {'executable': str(runtime.executable), 'tessdata_dir': str(runtime.tessdata_dir)}, 'rapidocr': {'available': rapidocr_available, 'used_for_names': effective_backend == 'rapidocr'}}, 'assume_continuous_scroll': assume_continuous_scroll, 'current_skill_points': current_skill_points, 'pages': page_results, 'skills': skills, 'warnings': warnings, 'planner_interface': {'available_skills_source': 'skills', 'adapter': 'build_skill_planner_observation', 'requires_manual_name_to_skill_id_mapping': True, 'purchase_execution_allowed': False}}
    if destination is not None:
        parser._write_review_pack(manifest, destination)
    return manifest
