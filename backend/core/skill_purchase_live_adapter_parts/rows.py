"""Adapt parsed rows for the reviewed selection order."""
from __future__ import annotations

from typing import Any, Mapping


def _adapt_reviewed_rows(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], source_key: str, *, active_item_ids: set[str] | frozenset[str] | None=None) -> list[dict[str, Any]]:
    reviewed_rows = capture._scope_reviewed_rows(reviewed_rows, active_item_ids=active_item_ids)
    rows: list[dict[str, Any]] = []
    skills = [skill for skill in manifest.get('skills', []) if isinstance(skill, Mapping)]
    used_review_keys: set[str] = set()
    used_skill_indexes: set[int] = set()
    seen_item_ids: set[str] = set()
    for skill_index, skill in enumerate(skills):
        fingerprint = skill.get('row_fingerprint')
        if fingerprint not in reviewed_rows:
            continue
        review = reviewed_rows[fingerprint]
        if not isinstance(review, Mapping):
            raise ValueError(f'reviewed row is invalid: {fingerprint}')
        if capture._semantic_review_enabled(review):
            confidence = capture._semantic_review_confidence(skill, review)
            if confidence is None:
                continue
            review = dict(review)
            review['name_binding_confidence'] = review.get('name_resolution_confidence')
            review['name_resolution_confidence'] = confidence
        item_id = review.get('item_id')
        if not isinstance(item_id, str) or not item_id or item_id in seen_item_ids:
            raise ValueError('reviewed item id is missing or duplicated')
        rows.append(capture._adapt_row(skill, review, source_key))
        used_review_keys.add(str(fingerprint))
        used_skill_indexes.add(skill_index)
        seen_item_ids.add(item_id)
    for review_key, raw_review in reviewed_rows.items():
        if str(review_key) in used_review_keys:
            continue
        if not isinstance(raw_review, Mapping) or not capture._semantic_review_enabled(raw_review):
            continue
        matches: list[tuple[int, Mapping[str, Any], float]] = []
        for skill_index, skill in enumerate(skills):
            if skill_index in used_skill_indexes:
                continue
            confidence = capture._semantic_review_confidence(skill, raw_review)
            if confidence is not None:
                matches.append((skill_index, skill, confidence))
        if len(matches) > 1:
            raise ValueError('current run semantic target is ambiguous')
        if len(matches) == 1:
            skill_index, skill, confidence = matches[0]
            review = dict(raw_review)
            review['name_binding_confidence'] = review.get('name_resolution_confidence')
            review['name_resolution_confidence'] = confidence
            item_id = review.get('item_id')
            if not isinstance(item_id, str) or not item_id or item_id in seen_item_ids:
                raise ValueError('reviewed item id is missing or duplicated')
            rows.append(capture._adapt_row(skill, review, source_key))
            used_review_keys.add(str(review_key))
            used_skill_indexes.add(skill_index)
            seen_item_ids.add(item_id)
    if len(reviewed_rows) > 1 and len(used_review_keys) != len(reviewed_rows):
        raise ValueError('multi review target missing')
    return rows


def _adapt_reviewed_rows_after_selection(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], source_key: str, *, active_item_ids: set[str] | frozenset[str] | None, selection: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Adapt only rows that the same frame still proves are unselected."""
    raw_selected = selection.get('selected_item_ids')
    if raw_selected is None:
        return capture._adapt_reviewed_rows(manifest, reviewed_rows, source_key, active_item_ids=active_item_ids)
    if not isinstance(raw_selected, list) or any((not isinstance(item_id, str) or not item_id for item_id in raw_selected)) or len(set(raw_selected)) != len(raw_selected):
        raise ValueError('selected reviewed item scope is invalid')
    selected = set(raw_selected)
    if active_item_ids is None:
        active = {raw_review.get('item_id') for raw_review in reviewed_rows.values() if isinstance(raw_review, Mapping)}
        if any((not isinstance(item_id, str) or not item_id for item_id in active)):
            raise ValueError('reviewed item id is missing')
    else:
        active = set(active_item_ids)
    if not selected.issubset(active):
        raise ValueError('selected reviewed item is outside active scope')
    remaining = active - selected
    if not remaining:
        return []
    return capture._adapt_reviewed_rows(manifest, reviewed_rows, source_key, active_item_ids=frozenset(remaining))
