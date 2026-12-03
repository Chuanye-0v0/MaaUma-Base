"""Validate reviewed rows and their geometry and identity bindings."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Mapping


def _scope_reviewed_rows(reviewed_rows: Mapping[str, Any], *, active_item_ids: set[str] | frozenset[str] | None) -> dict[str, Any]:
    if active_item_ids is None:
        return dict(reviewed_rows)
    if isinstance(active_item_ids, (set, frozenset)) and (not active_item_ids):
        return {}
    if not isinstance(active_item_ids, (set, frozenset)) or any((not isinstance(item, str) or not item for item in active_item_ids)):
        raise ValueError('active reviewed item scope is invalid')
    scoped: dict[str, Any] = {}
    seen_item_ids: set[str] = set()
    for review_key, raw_review in reviewed_rows.items():
        if not isinstance(raw_review, Mapping):
            raise ValueError(f'reviewed row is invalid: {review_key}')
        item_id = raw_review.get('item_id')
        if item_id not in active_item_ids:
            continue
        if not isinstance(item_id, str) or item_id in seen_item_ids:
            raise ValueError('active reviewed item id is duplicated')
        scoped[str(review_key)] = raw_review
        seen_item_ids.add(item_id)
    if seen_item_ids != set(active_item_ids):
        raise ValueError('active reviewed item missing')
    return scoped


def _review_ocr_backend(capture, review: Mapping[str, Any]) -> str:
    if not isinstance(review, Mapping):
        return 'none'
    if review.get('schema_version') != 'uma.skill_purchase_current_run_review.v1':
        return 'none'
    reviewed_rows = review.get('reviewed_rows')
    if not isinstance(reviewed_rows, Mapping):
        return 'none'
    if any((isinstance(item, Mapping) and capture._semantic_review_enabled(item) for item in reviewed_rows.values())):
        return 'auto'
    return 'none'


def _selection_order_reviews(capture, review: Mapping[str, Any], plan: Mapping[str, Any] | None) -> Mapping[str, Any]:
    """Derive list-only PT expectations; never reorder the confirmation review."""
    if plan is None or 'reverse_scroll_shifts' not in plan:
        return review.get('reviewed_rows', {})
    rows = capture._required_mapping(review, 'reviewed_rows')
    if plan.get('plan_sha256') != review.get('batch_plan_sha256') or plan.get('plan_sha256') != capture._canonical_plan_sha256(plan):
        raise ValueError('selection_plan_binding_mismatch')
    by_id = {row['item_id']: (key, row) for key, row in rows.items()}
    ordered = {}
    total = 0
    for group in capture.skill_selection_groups(plan):
        for item in group['items']:
            key, row = by_id[item['action_id']]
            if row['observed_final_cost'] != item['display_cost'] or row['expected_initial_skill_points'] != plan['initial_skill_points'] or key in ordered:
                raise ValueError('selection_plan_economics_mismatch')
            total += item['display_cost']
            ordered[key] = dict(row, expected_selected_total=total, expected_remaining_skill_points=plan['initial_skill_points'] - total)
    if set(ordered) != set(rows) or total != plan['spent_skill_points']:
        raise ValueError('selection_plan_items_mismatch')
    return ordered


def _validate_review_session_binding(review: Mapping[str, Any], *, plan_id: str, sample_id: str, session_id: str, capture_batch_id: str) -> None:
    if not isinstance(review, Mapping):
        raise ValueError('review is invalid')
    if review.get('schema_version') != 'uma.skill_purchase_current_run_review.v1':
        return
    expected = {'plan_id': plan_id, 'sample_id': sample_id, 'session_id': session_id, 'capture_batch_id': capture_batch_id}
    if any((not isinstance(value, str) or not value or review.get(field) != value for field, value in expected.items())):
        raise ValueError('review binding mismatch')
    reviewed_rows = review.get('reviewed_rows')
    if not isinstance(reviewed_rows, Mapping) or not reviewed_rows:
        raise ValueError('reviewed rows are missing')
    item_ids: set[str] = set()
    source_shas: set[str] = set()
    for row in reviewed_rows.values():
        if not isinstance(row, Mapping) or row.get('current_run_scope_only') is not True:
            raise ValueError('reviewed row scope is invalid')
        item_id = row.get('item_id')
        source_sha = row.get('source_report_sha256')
        if not isinstance(item_id, str) or not item_id or item_id in item_ids or (not isinstance(source_sha, str)) or (not re.fullmatch('[0-9a-f]{64}', source_sha)):
            raise ValueError('reviewed row binding is invalid')
        item_ids.add(item_id)
        source_shas.add(source_sha)
    if len(source_shas) != 1:
        raise ValueError('reviewed row source reports differ')


def _semantic_review_enabled(review: Mapping[str, Any]) -> bool:
    source_sha = review.get('source_report_sha256')
    return review.get('current_run_scope_only') is True and isinstance(review.get('observed_name'), str) and bool(review.get('observed_name')) and isinstance(review.get('observed_final_cost'), int) and (not isinstance(review.get('observed_final_cost'), bool)) and isinstance(review.get('required_description_token'), str) and bool(review.get('required_description_token')) and isinstance(source_sha, str) and bool(re.fullmatch('[0-9a-f]{64}', source_sha))


def _semantic_review_confidence(capture, skill: Mapping[str, Any], review: Mapping[str, Any]) -> float | None:
    return capture._semantic_review_match_confidence(skill, review, allow_partial=False)


def _shift_tolerant_current_run_review_enabled(capture, skill: Mapping[str, Any], review: Mapping[str, Any], *, allow_geometry_mismatch: bool=False) -> bool:
    """Bind one current-run row after a small deterministic scroll shift.

    This is deliberately narrower than fuzzy name matching: exact economics,
    rarity, row order, near-identical geometry, and the meaningful description
    suffix must all agree.
    """
    confidence = review.get('name_resolution_confidence')
    margin = review.get('name_resolution_margin')
    evidence = review.get('name_resolution_evidence')
    source_binding = review.get('source_binding')
    source_evidence = skill.get('source_evidence')
    token = review.get('required_description_token')
    description = skill.get('description')
    binding_source = review.get('name_binding_source')
    multi_evidence = binding_source == 'current_run_multi_evidence'
    direct_parser = binding_source == 'direct_parser_name'
    required_margin = 0.08 if multi_evidence else 0.25
    if binding_source not in {'direct_parser_name', 'strong_identity_binding_fallback', 'unique_high_margin_resolver', 'current_run_multi_evidence'} or review.get('current_run_scope_only') is not True or (not capture._valid_confidence(confidence)) or (float(confidence) < 0.85) or (not capture._valid_confidence(margin)) or (float(margin) < required_margin) or (not isinstance(evidence, Mapping)) or (not capture._valid_confidence(evidence.get('name'))) or (float(evidence['name']) < 0.7) or any((evidence.get(key) != 1.0 for key in (('description', 'rarity', 'icon_color') if direct_parser else ('cost', 'rarity', 'icon_color')))) or (not isinstance(source_binding, Mapping)) or (not isinstance(source_evidence, list)) or (len(source_evidence) != 1) or (not isinstance(source_evidence[0], Mapping)) or (skill.get('cost') != review.get('observed_final_cost')) or (skill.get('rarity') != review.get('rarity_or_icon_type')) or (skill.get('discount_percent') != review.get('discount_percent')) or (skill.get('acquired') is not False) or (skill.get('plus_available') is not True) or (not isinstance(token, str)) or (not isinstance(description, str)):
        return False
    if direct_parser:
        candidates = skill.get('ocr_raw', {}).get('name_candidates')
        observed_name = review.get('observed_name')
        if not isinstance(candidates, list) or not isinstance(observed_name, str) or (not any((isinstance(candidate, Mapping) and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.8) and (capture._name_similarity(candidate.get('text'), observed_name) >= 0.75) for candidate in candidates))):
            return False
    expected_bbox = source_binding.get('row_bbox')
    actual_bbox = source_evidence[0].get('row_bbox')
    if not capture._valid_bbox(expected_bbox) or not capture._valid_bbox(actual_bbox):
        return False
    dx0 = actual_bbox[0] - expected_bbox[0]
    dy0 = actual_bbox[1] - expected_bbox[1]
    dx1 = actual_bbox[2] - expected_bbox[2]
    dy1 = actual_bbox[3] - expected_bbox[3]
    expected_row_index = source_binding.get('row_index')
    actual_row_index = source_evidence[0].get('row_index')
    geometry_matches = not (type(expected_row_index) is not int or type(actual_row_index) is not int or dx0 != 0 or (dx1 != 0) or (dy0 != dy1))
    if geometry_matches:
        row_delta = actual_row_index - expected_row_index
        if direct_parser:
            if row_delta == 0:
                geometry_matches = abs(dy0) <= 32
            else:
                geometry_matches = abs(row_delta) == 1 and 1 <= abs(dy0) <= 80 and ((row_delta > 0) == (dy0 > 0))
        else:
            max_vertical_shift = 64 if multi_evidence else 32
            geometry_matches = row_delta == 0 and abs(dy0) <= max_vertical_shift
    if not geometry_matches and (not allow_geometry_mismatch):
        return False
    if binding_source == 'strong_identity_binding_fallback':
        if '|' not in token:
            return False
        suffix = capture._compact_text(token.rsplit('|', 1)[1])
        return len(suffix) >= 6 and suffix in capture._compact_text(description)
    if multi_evidence:
        contract = review.get('current_run_contract')
        if review.get('name_resolution_evidence_dimensions') not in {4, 5} or not isinstance(contract, Mapping) or contract.get('version') != 'current_run_multi_evidence.v1' or (not isinstance(contract.get('local_db_id'), str)) or (not contract['local_db_id'].isdigit()) or (contract.get('identity_status') != 'exact_local_db_id_join') or (contract.get('metadata_status') != 'external_cross_checked'):
            return False
        if '|' in token:
            suffix = capture._compact_text(token.rsplit('|', 1)[1])
            return len(suffix) >= 6 and suffix in capture._compact_text(description)
        observed_description = review.get('observed_description')
        if not isinstance(observed_description, str):
            return False
        expected = capture._compact_text(observed_description)
        actual = capture._compact_text(description)
        return min(len(expected), len(actual)) >= 10 and SequenceMatcher(None, expected, actual).ratio() >= 0.9
    dimensions = review.get('name_resolution_evidence_dimensions')
    if type(dimensions) is not int or (dimensions < 4 if direct_parser else dimensions not in {4, 5}):
        return False
    observed_description = review.get('observed_description')
    if not isinstance(observed_description, str):
        return False
    expected = capture._compact_text(observed_description)
    actual = capture._compact_text(description)
    suffix_length = min(8, len(expected), len(actual))
    return suffix_length == 8 and expected[-suffix_length:] == actual[-suffix_length:]


def _semantic_review_geometry_alignment_candidates(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Expose complete current rows that fail only immutable source geometry."""
    candidates: list[dict[str, Any]] = []
    skills = manifest.get('skills')
    if not isinstance(skills, list):
        return candidates
    for raw_review in reviewed_rows.values():
        if not isinstance(raw_review, Mapping) or not capture._semantic_review_enabled(raw_review):
            continue
        for skill in skills:
            if not isinstance(skill, Mapping):
                continue
            unknown = skill.get('unknown_reason')
            if unknown != []:
                continue
            if capture._shift_tolerant_current_run_review_enabled(skill, raw_review):
                continue
            if not capture._shift_tolerant_current_run_review_enabled(skill, raw_review, allow_geometry_mismatch=True):
                continue
            source_evidence = skill.get('source_evidence')
            source_binding = raw_review.get('source_binding')
            if not isinstance(source_evidence, list) or len(source_evidence) != 1 or (not isinstance(source_binding, Mapping)):
                continue
            row_bbox = source_evidence[0].get('row_bbox')
            source_row_bbox = source_binding.get('row_bbox')
            if not capture._valid_bbox(row_bbox) or not capture._valid_bbox(source_row_bbox):
                continue
            delta_y = row_bbox[1] - source_row_bbox[1]
            if delta_y == 0 or row_bbox[3] - source_row_bbox[3] != delta_y or row_bbox[0] != source_row_bbox[0] or (row_bbox[2] != source_row_bbox[2]):
                continue
            candidates.append({'item_id': raw_review.get('item_id'), 'reason': 'source_geometry_alignment_needed', 'row_bbox': list(row_bbox), 'source_row_bbox': list(source_row_bbox), 'geometry_delta_y': delta_y})
    return candidates


def _high_margin_resolver_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    margin = review.get('name_resolution_margin')
    dimensions = review.get('name_resolution_evidence_dimensions')
    return review.get('name_binding_source') == 'unique_high_margin_resolver' and capture._valid_confidence(confidence) and (float(confidence) >= 0.82) and capture._valid_confidence(margin) and (float(margin) >= 0.5) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= 3)


def _direct_parser_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    margin = review.get('name_resolution_margin')
    dimensions = review.get('name_resolution_evidence_dimensions')
    evidence = review.get('name_resolution_evidence')
    required = {'name', 'rarity', 'icon_color'}
    corroborated_borderline_name = isinstance(evidence, Mapping) and capture._valid_confidence(evidence.get('name')) and (0.94 <= float(evidence['name']) < 0.95) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= 4) and capture._valid_confidence(evidence.get('cost')) and (float(evidence['cost']) >= 0.95)
    return review.get('name_binding_source') == 'direct_parser_name' and capture._valid_confidence(confidence) and (float(confidence) >= 0.95) and capture._valid_confidence(margin) and (float(margin) >= 0.25) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= len(required)) and isinstance(evidence, Mapping) and all((capture._valid_confidence(evidence.get(key)) and (float(evidence[key]) >= 0.95 or (key == 'name' and corroborated_borderline_name)) for key in required))


def _catalog_alias_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    margin = review.get('name_resolution_margin')
    dimensions = review.get('name_resolution_evidence_dimensions')
    evidence = review.get('name_resolution_evidence')
    required = {'name', 'description', 'cost', 'rarity', 'icon_color'}
    return review.get('name_binding_source') == 'catalog_corroborated_ocr_alias' and capture._valid_confidence(confidence) and (float(confidence) >= 0.95) and capture._valid_confidence(margin) and (float(margin) >= 0.25) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= len(required)) and isinstance(evidence, Mapping) and all((capture._valid_confidence(evidence.get(key)) and float(evidence[key]) >= 0.95 for key in required))


def _current_run_fuzzy_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    margin = review.get('name_resolution_margin')
    dimensions = review.get('name_resolution_evidence_dimensions')
    evidence = review.get('name_resolution_evidence')
    required = {'name', 'cost', 'rarity', 'icon_color'}
    return review.get('name_binding_source') == 'current_run_fuzzy_name_description' and review.get('current_run_scope_only') is True and capture._valid_confidence(confidence) and (float(confidence) >= 0.95) and capture._valid_confidence(margin) and (float(margin) >= 0.25) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= len(required)) and isinstance(evidence, Mapping) and all((capture._valid_confidence(evidence.get(key)) and float(evidence[key]) >= 0.94 for key in required))


def _current_run_multi_evidence_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    dimensions = review.get('name_resolution_evidence_dimensions')
    evidence = review.get('name_resolution_evidence')
    contract = review.get('current_run_contract')
    local_db_id = contract.get('local_db_id') if isinstance(contract, Mapping) else None
    return review.get('name_binding_source') == 'current_run_multi_evidence' and review.get('current_run_scope_only') is True and capture._valid_confidence(confidence) and (float(confidence) >= 0.7) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions in {3, 4, 5}) and isinstance(evidence, Mapping) and (evidence.get('cost') == 1.0) and (evidence.get('rarity') == 1.0) and (evidence.get('icon_color') == 1.0) and isinstance(contract, Mapping) and (contract.get('version') == 'current_run_multi_evidence.v1') and isinstance(local_db_id, str) and local_db_id.isdigit() and (contract.get('identity_status') in {'manual_verified', 'exact_local_db_id_join'}) and (contract.get('metadata_status') in {'manual_verified', 'external_cross_checked'}) and (contract.get('description_anchor_exact') is True or contract.get('name_score_threshold_met') is True)


def _strong_current_run_review_enabled(capture, review: Mapping[str, Any]) -> bool:
    confidence = review.get('name_binding_confidence', review.get('name_resolution_confidence'))
    margin = review.get('name_resolution_margin')
    dimensions = review.get('name_resolution_evidence_dimensions')
    evidence = review.get('name_resolution_evidence')
    source_binding = review.get('source_binding')
    required = {'name', 'description', 'cost', 'rarity', 'icon_color'}
    return review.get('name_binding_source') == 'strong_identity_binding_fallback' and review.get('current_run_scope_only') is True and capture._valid_confidence(confidence) and (float(confidence) >= 0.95) and capture._valid_confidence(margin) and (float(margin) >= 0.25) and isinstance(dimensions, int) and (not isinstance(dimensions, bool)) and (dimensions >= len(required)) and isinstance(evidence, Mapping) and all((capture._valid_confidence(evidence.get(key)) and float(evidence[key]) >= 0.9 for key in required)) and isinstance(review.get('source_row_fingerprint'), str) and bool(review.get('source_row_fingerprint')) and isinstance(source_binding, Mapping) and capture._valid_bbox(source_binding.get('row_bbox'))


def _same_reviewed_row_bbox(skill: Mapping[str, Any], review: Mapping[str, Any]) -> bool:
    source_evidence = skill.get('source_evidence')
    source_binding = review.get('source_binding')
    return isinstance(source_evidence, list) and len(source_evidence) == 1 and isinstance(source_binding, Mapping) and (source_evidence[0].get('row_bbox') == source_binding.get('row_bbox'))


def _strong_current_run_unselected_binding(capture, skill: Mapping[str, Any], review: Mapping[str, Any]) -> bool:
    return capture._strong_current_run_review_enabled(review) and skill.get('row_fingerprint') == review.get('source_row_fingerprint') and capture._same_reviewed_row_bbox(skill, review)


def _name_similarity(left: Any, right: Any) -> float:
    if not isinstance(left, str) or not isinstance(right, str):
        return 0.0
    normalized_left = re.sub('[^0-9A-Za-z\\u4e00-\\u9fff]+', '', left)
    normalized_right = re.sub('[^0-9A-Za-z\\u4e00-\\u9fff]+', '', right)
    if not normalized_left or not normalized_right:
        return 0.0
    return SequenceMatcher(None, normalized_left, normalized_right).ratio()


def _semantic_review_abstentions(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    skills = manifest.get('skills')
    if not isinstance(skills, list):
        return candidates
    for raw_review in reviewed_rows.values():
        if not isinstance(raw_review, Mapping) or not capture._semantic_review_enabled(raw_review):
            continue
        for skill in skills:
            if not isinstance(skill, Mapping):
                continue
            unknown = skill.get('unknown_reason')
            if not isinstance(unknown, list) or 'row_partially_visible' not in unknown:
                continue
            confidence = capture._semantic_review_match_confidence(skill, raw_review, allow_partial=True)
            if confidence is None:
                continue
            source_evidence = skill.get('source_evidence')
            if not isinstance(source_evidence, list) or len(source_evidence) != 1:
                continue
            row_bbox = source_evidence[0].get('row_bbox')
            if not capture._valid_bbox(row_bbox):
                continue
            reason = 'row_partially_visible_bottom' if row_bbox[3] >= 1029 else 'row_partially_visible_other'
            candidates.append({'item_id': raw_review.get('item_id'), 'reason': reason, 'row_bbox': list(row_bbox), 'row_fingerprint': skill.get('row_fingerprint'), 'name_candidate_confidence': confidence, 'observed_final_cost': skill.get('cost'), 'hint_level': skill.get('hint_level'), 'discount_percent': skill.get('discount_percent')})
    return candidates


def _compact_text(value: str) -> str:
    return re.sub('[\\s，,。．.!！?？:：;；]+', '', value)
