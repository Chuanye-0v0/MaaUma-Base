"""Reconcile observed purchases with the reviewed skill selection."""
from __future__ import annotations

from typing import Any, Mapping


def _derive_unselected_state(capture, manifest: Mapping[str, Any], page_is_skill_acquisition: bool) -> dict[str, Any]:
    current_points = manifest.get('current_skill_points')
    available_rows = [skill for skill in manifest.get('skills', []) if skill.get('acquired') is False]
    all_minus_disabled = available_rows and all((skill.get('minus_state') == 'disabled' for skill in available_rows))
    if page_is_skill_acquisition and isinstance(current_points, int) and all_minus_disabled:
        return {'remaining_points_semantics': 'post_selection', 'remaining_skill_points': current_points, 'selected_item_ids': [], 'selected_total': 0}
    return capture._unavailable_selection_state()


def _unavailable_selection_state() -> dict[str, Any]:
    return {'remaining_points_semantics': 'unavailable', 'remaining_skill_points': None, 'selected_item_ids': None, 'selected_total': None}


def _derive_reviewed_selected_state_from_points(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], *, confirm_enabled: bool=False) -> dict[str, Any]:
    """Accept a transformed selected prefix only from exact reviewed economics."""
    if not confirm_enabled or not isinstance(reviewed_rows, Mapping) or (not reviewed_rows):
        return capture._unavailable_selection_state()
    reviews = list(reviewed_rows.values())
    if not all((isinstance(review, Mapping) and capture._semantic_review_enabled(review) for review in reviews)):
        return capture._unavailable_selection_state()
    current_points = manifest.get('current_skill_points')
    if not isinstance(current_points, int) or isinstance(current_points, bool):
        return capture._unavailable_selection_state()
    initial: int | None = None
    cumulative: int | None = None
    matches: list[tuple[list[str], int]] = []
    selected_ids: list[str] = []
    for review in reviews:
        economics = (review.get('expected_initial_skill_points'), review.get('expected_remaining_skill_points'), review.get('expected_selected_total'), review.get('observed_final_cost'))
        if any((not isinstance(value, int) or isinstance(value, bool) for value in economics)):
            return capture._unavailable_selection_state()
        row_initial, row_remaining, selected_total, observed_cost = economics
        item_id = review.get('item_id')
        if not isinstance(item_id, str) or not item_id or item_id in selected_ids or (observed_cost <= 0):
            return capture._unavailable_selection_state()
        if initial is None:
            initial = row_initial
            cumulative = selected_total - observed_cost
            if cumulative < 0:
                return capture._unavailable_selection_state()
        if row_initial != initial:
            return capture._unavailable_selection_state()
        assert cumulative is not None
        cumulative += observed_cost
        if selected_total != cumulative or initial - cumulative != row_remaining:
            return capture._unavailable_selection_state()
        selected_ids.append(item_id)
        if row_remaining == current_points:
            matches.append((list(selected_ids), selected_total))
    if len(matches) != 1:
        return capture._unavailable_selection_state()
    matched_ids, matched_total = matches[0]
    return {'remaining_points_semantics': 'post_selection', 'remaining_skill_points': current_points, 'selected_item_ids': matched_ids, 'selected_total': matched_total}


def _derive_reviewed_selected_state(capture, manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], *, confirm_enabled: bool=False) -> dict[str, Any]:
    """Derive an exact visible selected prefix without inferring hidden rows."""
    if not isinstance(reviewed_rows, Mapping) or not reviewed_rows:
        return capture._unavailable_selection_state()
    reviews = list(reviewed_rows.values())
    if not all((isinstance(review, Mapping) and capture._semantic_review_enabled(review) for review in reviews)):
        return capture._unavailable_selection_state()
    skills = manifest.get('skills')
    if not isinstance(skills, list):
        return capture._unavailable_selection_state()
    initial: int | None = None
    cumulative: int | None = None
    baseline_selected_total: int | None = None
    remaining: int | None = None
    selected_ids: list[str] = []
    used_skill_indexes: set[int] = set()
    reached_unselected_suffix = False
    for raw_review in reviews:
        review = raw_review
        economics = (review.get('expected_initial_skill_points'), review.get('expected_remaining_skill_points'), review.get('expected_selected_total'), review.get('observed_final_cost'))
        if any((not isinstance(value, int) or isinstance(value, bool) for value in economics)):
            return capture._unavailable_selection_state()
        row_initial, row_remaining, selected_total, observed_cost = economics
        if initial is None:
            initial = row_initial
            baseline_selected_total = selected_total - observed_cost
            if baseline_selected_total < 0:
                return capture._unavailable_selection_state()
            cumulative = baseline_selected_total
        if row_initial != initial:
            return capture._unavailable_selection_state()
        assert cumulative is not None
        cumulative += observed_cost
        if selected_total != cumulative or initial - cumulative != row_remaining:
            return capture._unavailable_selection_state()
        selected_matches = [index for index, skill in enumerate(skills) if index not in used_skill_indexes and isinstance(skill, Mapping) and (capture._selected_review_match(skill, review, allow_position_binding=confirm_enabled) or (confirm_enabled and capture._selected_upgrade_review_match(skill, review)))]
        unselected_matches = [index for index, skill in enumerate(skills) if index not in used_skill_indexes and isinstance(skill, Mapping) and (capture._semantic_review_match_confidence(skill, review, allow_partial=False) is not None)]
        if selected_matches and unselected_matches:
            return capture._unavailable_selection_state()
        if len(selected_matches) == 1:
            if reached_unselected_suffix:
                return capture._unavailable_selection_state()
            used_skill_indexes.add(selected_matches[0])
            item_id = review.get('item_id')
            if not isinstance(item_id, str) or not item_id or item_id in selected_ids:
                return capture._unavailable_selection_state()
            selected_ids.append(item_id)
            remaining = row_remaining
        elif len(unselected_matches) == 1:
            reached_unselected_suffix = True
            used_skill_indexes.add(unselected_matches[0])
        else:
            return capture._unavailable_selection_state()
    if initial is None or baseline_selected_total is None:
        return capture._unavailable_selection_state()
    selected_total = baseline_selected_total + sum((int(reviews[index]['observed_final_cost']) for index in range(len(selected_ids))))
    expected_remaining = initial - selected_total
    if remaining is not None and remaining != expected_remaining:
        return capture._unavailable_selection_state()
    if manifest.get('current_skill_points') != expected_remaining:
        return capture._unavailable_selection_state()
    return {'remaining_points_semantics': 'post_selection', 'remaining_skill_points': expected_remaining, 'selected_item_ids': selected_ids, 'selected_total': selected_total}


def _selected_review_match(capture, skill: Mapping[str, Any], review: Mapping[str, Any], *, allow_position_binding: bool=False) -> bool:
    unknown = skill.get('unknown_reason')
    if not isinstance(unknown, list) or 'row_partially_visible' in unknown:
        return False
    if skill.get('acquired') is not True or skill.get('plus_available') is not False or skill.get('cost') is not None or (skill.get('discount_percent') != review.get('discount_percent')) or (skill.get('hint_level') is not None and review.get('hint_level') is not None and (skill.get('hint_level') != review.get('hint_level'))):
        return False
    source_evidence = skill.get('source_evidence')
    if not isinstance(source_evidence, list) or len(source_evidence) != 1:
        return False
    if not capture._valid_bbox(source_evidence[0].get('row_bbox')):
        return False
    ocr_raw = skill.get('ocr_raw')
    candidates = ocr_raw.get('name_candidates') if isinstance(ocr_raw, Mapping) else None
    if not isinstance(candidates, list):
        return False
    high_margin_resolver = capture._high_margin_resolver_review_enabled(review)
    direct_parser_resolver = capture._direct_parser_review_enabled(review)
    current_run_fuzzy_resolver = capture._current_run_fuzzy_review_enabled(review)
    current_run_multi_evidence_resolver = capture._current_run_multi_evidence_review_enabled(review)
    strong_current_run = capture._strong_current_run_review_enabled(review) and capture._same_reviewed_row_bbox(skill, review)
    exact_name_threshold = 0.8 if high_margin_resolver or direct_parser_resolver else 0.9
    exact_name_match = any((isinstance(candidate, Mapping) and candidate.get('text') == review.get('observed_name') and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= exact_name_threshold) for candidate in candidates))
    if high_margin_resolver and exact_name_match:
        return True
    if direct_parser_resolver and exact_name_match:
        return True
    if current_run_fuzzy_resolver:
        description = skill.get('description')
        token = review.get('required_description_token')
        observed_description = review.get('observed_description')
        allowed_overlay_unknowns = {'name_low_confidence_requires_review', 'rarity_acquired_frame_ambiguous'}
        if isinstance(description, str) and isinstance(observed_description, str) and (capture._compact_text(description) == capture._compact_text(observed_description)) and set(unknown).issubset(allowed_overlay_unknowns):
            return True
        if isinstance(description, str) and isinstance(token, str) and (capture._compact_text(token) in capture._compact_text(description)) and set(unknown).issubset(allowed_overlay_unknowns) and any((isinstance(candidate, Mapping) and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.25) and (capture._name_similarity(candidate.get('text'), review.get('observed_name')) >= 0.75) for candidate in candidates)):
            return True
    if current_run_multi_evidence_resolver:
        description = skill.get('description')
        observed_description = review.get('observed_description')
        contract = review.get('current_run_contract')
        raw_aliases = review.get('observed_name_aliases')
        trusted_aliases = {alias.get('text') for alias in raw_aliases if isinstance(alias, Mapping) and isinstance(alias.get('text'), str) and capture._valid_confidence(alias.get('confidence')) and (float(alias['confidence']) >= 0.25)} if isinstance(raw_aliases, list) else set()
        exact_description = isinstance(contract, Mapping) and contract.get('description_anchor_exact') is True and isinstance(description, str) and isinstance(observed_description, str) and (capture._compact_text(description) == capture._compact_text(observed_description))
        exact_alias = any((isinstance(candidate, Mapping) and candidate.get('text') in trusted_aliases and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.25) for candidate in candidates))
        if exact_description or exact_alias:
            return True
    if strong_current_run:
        raw_aliases = review.get('observed_name_aliases')
        trusted_aliases = {alias.get('text') for alias in raw_aliases if isinstance(alias, Mapping) and isinstance(alias.get('text'), str) and capture._valid_confidence(alias.get('confidence')) and (float(alias['confidence']) >= 0.6)} if isinstance(raw_aliases, list) else set()
        if any((isinstance(candidate, Mapping) and candidate.get('text') in trusted_aliases and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.6) for candidate in candidates)):
            return True
    description = skill.get('description')
    token = review.get('required_description_token')
    if not isinstance(description, str) or not isinstance(token, str) or capture._compact_text(token) not in capture._compact_text(description):
        return False
    if direct_parser_resolver:
        exact_full_description = capture._compact_text(description) == capture._compact_text(token)
        exact_overlay_name = any((isinstance(candidate, Mapping) and candidate.get('text') == review.get('observed_name') and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.55) for candidate in candidates))
        if exact_full_description and exact_overlay_name:
            return True
    allowed_overlay_unknowns = {'name_low_confidence_requires_review', 'rarity_acquired_frame_ambiguous'}
    if direct_parser_resolver and capture._compact_text(description) == capture._compact_text(token) and set(unknown).issubset(allowed_overlay_unknowns):
        return True
    if allow_position_binding and capture._same_reviewed_row_bbox(skill, review) and (capture._catalog_alias_review_enabled(review) or capture._strong_current_run_review_enabled(review)) and set(unknown).issubset(allowed_overlay_unknowns):
        return True
    if high_margin_resolver:
        exact_full_description = capture._compact_text(description) == capture._compact_text(token)
        exact_low_confidence_name = any((isinstance(candidate, Mapping) and candidate.get('text') == review.get('observed_name') and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.6) for candidate in candidates))
        if exact_full_description and exact_low_confidence_name:
            return True
    if exact_name_match:
        return True
    if not capture._semantic_review_enabled(review):
        return False
    unknowns = set(unknown)
    if 'name_low_confidence_requires_review' not in unknowns or not unknowns.issubset(allowed_overlay_unknowns):
        return False
    expected_name = capture._compact_text(str(review['observed_name']))
    if direct_parser_resolver and capture._compact_text(description) == capture._compact_text(token):
        direct_overlay_matches = {capture._compact_text(str(candidate['text'])) for candidate in candidates if isinstance(candidate, Mapping) and isinstance(candidate.get('text'), str) and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.35) and capture._compact_text(str(candidate['text'])).startswith(expected_name) and (len(capture._compact_text(str(candidate['text']))) == len(expected_name) + 1)}
        if len(direct_overlay_matches) == 1:
            return True
    strong_candidate_names = {capture._compact_text(str(candidate['text'])) for candidate in candidates if isinstance(candidate, Mapping) and isinstance(candidate.get('text'), str) and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.6)}
    return len(strong_candidate_names) == 1 and next(iter(strong_candidate_names)).startswith(expected_name) and (len(next(iter(strong_candidate_names))) == len(expected_name) + 1)


def _selected_upgrade_review_match(capture, skill: Mapping[str, Any], review: Mapping[str, Any]) -> bool:
    """Recognize a selected base skill that now displays its next tier.

    Some skill families replace the selected row in place with the next
    purchasable tier.  This path is only called when the page-wide confirm
    control is independently enabled; economics are still checked by the
    caller against the reviewed plan.
    """
    unknown = skill.get('unknown_reason')
    if not isinstance(unknown, list) or 'row_partially_visible' in unknown:
        return False
    observed_cost = review.get('observed_final_cost')
    next_cost = skill.get('cost')
    catalog_alias_review = capture._catalog_alias_review_enabled(review)
    direct_parser_review = capture._direct_parser_review_enabled(review)
    current_run_multi_evidence_review = capture._current_run_multi_evidence_review_enabled(review)
    observed_name = skill.get('name')
    name_matches = observed_name == review.get('observed_name') or (catalog_alias_review and observed_name is None) or (direct_parser_review and observed_name is None) or (current_run_multi_evidence_review and observed_name is None)
    if skill.get('acquired') is not False or skill.get('plus_available') is not True or (not isinstance(observed_cost, int)) or isinstance(observed_cost, bool) or (not isinstance(next_cost, int)) or isinstance(next_cost, bool) or (next_cost <= observed_cost) or (not name_matches) or (skill.get('rarity') != review.get('rarity_or_icon_type')) or (skill.get('discount_percent') != review.get('discount_percent')) or (skill.get('hint_level') is not None and review.get('hint_level') is not None and (skill.get('hint_level') != review.get('hint_level'))):
        return False
    field_confidence = skill.get('field_confidence')
    if not isinstance(field_confidence, Mapping) or not capture._valid_confidence(field_confidence.get('cost')) or float(field_confidence['cost']) < 0.9:
        return False
    description = skill.get('description')
    original_description = review.get('observed_description')
    token = review.get('required_description_token')
    description_token_matches = isinstance(description, str) and isinstance(token, str) and (capture._compact_text(token) in capture._compact_text(description))
    if not isinstance(description, str) or not isinstance(original_description, str) or (not isinstance(token, str)) or (not description_token_matches and (not current_run_multi_evidence_review) and (not direct_parser_review)) or (capture._compact_text(description) == capture._compact_text(original_description)):
        return False
    source_evidence = skill.get('source_evidence')
    if not isinstance(source_evidence, list) or len(source_evidence) != 1:
        return False
    if not capture._valid_bbox(source_evidence[0].get('row_bbox')):
        return False
    ocr_raw = skill.get('ocr_raw')
    candidates = ocr_raw.get('name_candidates') if isinstance(ocr_raw, Mapping) else None
    if not isinstance(candidates, list):
        return False
    if current_run_multi_evidence_review:
        raw_aliases = review.get('observed_name_aliases')
        trusted_aliases = {alias.get('text') for alias in raw_aliases if isinstance(alias, Mapping) and isinstance(alias.get('text'), str) and capture._valid_confidence(alias.get('confidence')) and (float(alias['confidence']) >= 0.45)} if isinstance(raw_aliases, list) else set()
        return any((isinstance(candidate, Mapping) and candidate.get('text') in trusted_aliases and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.45) for candidate in candidates))
    if catalog_alias_review:
        raw_aliases = review.get('observed_name_aliases')
        trusted_aliases = {alias.get('text') for alias in raw_aliases if isinstance(alias, Mapping) and isinstance(alias.get('text'), str) and capture._valid_confidence(alias.get('confidence')) and (float(alias['confidence']) >= 0.45)} if isinstance(raw_aliases, list) else set()
        return any((isinstance(candidate, Mapping) and candidate.get('text') in trusted_aliases and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.45) for candidate in candidates))
    return any((isinstance(candidate, Mapping) and candidate.get('text') == review.get('observed_name') and capture._valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.82) for candidate in candidates))
