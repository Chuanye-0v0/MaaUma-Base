"""Offline, parser-backed capture session for skill-purchase evidence.

This adapter owns frame identity and captures only facts that can be derived
from the PNG and existing parser. It deliberately reports selection evidence
as unavailable until a real selected-state fixture/parser exists.
"""
from __future__ import annotations

if __package__ == "backend.core":
    from .skill_acquisition_parser_parts.worker_imports import load_worker_module

    load_worker_module(__name__, __file__)
else:
    import copy
    import hashlib
    import json
    import re
    from difflib import SequenceMatcher
    from pathlib import Path
    from typing import Any, Mapping
    import cv2
    import numpy as np
    from core.image_io import read_image
    from core.perception import Perception
    from core.skill_batch_purchase import _canonical_plan_sha256, skill_selection_groups
    from core.skill_acquisition_parser import _normalize_image, _ocr_data, read_current_skill_points, inspect_skill_acquisition_page, parse_skill_acquisition_pages
    from core.skill_purchase_dialog import inspect_skill_batch_purchase_confirmation_dialog, inspect_skill_multi_purchase_success_dialog, inspect_skill_multi_page_purchase_confirmation_dialog, inspect_skill_purchase_confirmation_dialog, inspect_skill_purchase_success_dialog, _outlined_enabled_control, _rapid_confirmation_candidates
    from core.skill_purchase_live_adapter_parts import evidence as _evidence, reviews as _reviews, rows as _rows, selection as _selection
    from core.skill_purchase_live_adapter_parts.reviews import (
        _compact_text,
        _name_similarity,
        _same_reviewed_row_bbox,
        _scope_reviewed_rows,
        _semantic_review_enabled,
        _validate_review_session_binding,
    )
    from core.skill_purchase_live_adapter_parts.selection import _unavailable_selection_state
    from core.skill_purchase_live_adapter_parts.evidence import (
        _primary_checkout_root,
        _required,
        _valid_bbox,
        _valid_confidence,
    )
    from core.skill_acquisition_parser_parts.worker_imports import ModuleBindings as _ModuleBindings

    _capture = _ModuleBindings(globals())


    def _points_mismatch_recheck(image, evidence, parsed_points):
        """Resolve threshold OCR errors only with an independent raw-crop reading."""
        if evidence.get('accepted') is not True or type(parsed_points) is not int or evidence.get('current_skill_points') == parsed_points:
            return evidence
        normalized, _ = _normalize_image(image)
        for scale in (3, 5):
            crop = cv2.resize(normalized[400:440, 520:650], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            text, confidence = _ocr_data(crop, lang='eng', psm=6, whitelist='0123456789')
            if confidence >= 0.7 and re.fullmatch('\\d+', text.strip()) and (int(text.strip()) == parsed_points):
                return {**evidence, 'current_skill_points': parsed_points, 'points_recheck': {'text': text, 'confidence': confidence, 'psm': 6, 'scale': scale}}
        return evidence

    class SkillPurchaseLiveCaptureSession:
        """Bind real skill-page PNGs to one promoted execution capture batch."""

        def __init__(self, *, review: Mapping[str, Any], root: Path, plan_id: str, sample_id: str, session_id: str, capture_batch_id: str, selection_plan: Mapping[str, Any] | None=None) -> None:
            _validate_review_session_binding(review, plan_id=plan_id, sample_id=sample_id, session_id=session_id, capture_batch_id=capture_batch_id)
            self.review = review
            self._selection_reviews = _selection_order_reviews(review, selection_plan)
            self.root = root
            self.plan_id = plan_id
            self.sample_id = sample_id
            self.session_id = session_id
            self.capture_batch_id = capture_batch_id
            self._sequence = 0
            self._seen_sha256: set[str] = set()
            self._confirmed_item_ids: tuple[str, ...] | None = None
            self._verified_purchase_item_ids: tuple[str, ...] | None = None

        def bind_verified_purchase_item_ids(self, item_ids: list[str]) -> None:
            """Resume after an independently verified exact success closure."""
            reviewed_rows = _required_mapping(self.review, 'reviewed_rows')
            reviews = sorted((review for review in reviewed_rows.values() if isinstance(review, Mapping)), key=lambda review: review.get('expected_selected_total', -1))
            expected = tuple((review.get('item_id') for review in reviews))
            supplied = tuple(item_ids)
            if not reviews or any((not _semantic_review_enabled(review) for review in reviews)) or any((not isinstance(item_id, str) or not item_id for item_id in supplied)) or (supplied != expected):
                raise ValueError('verified purchase item ids mismatch')
            if self._verified_purchase_item_ids not in (None, supplied):
                raise ValueError('verified purchase item ids already bound')
            self._verified_purchase_item_ids = supplied

        def capture(self, image_path: str | Path, *, caller_claims: Mapping[str, Any] | None=None, active_item_ids: set[str] | frozenset[str] | None=None, post_purchase_return: bool=False, navigation_only: bool=False) -> dict[str, Any]:
            """Parse a new PNG; caller-supplied runtime state is never accepted."""
            if caller_claims:
                raise ValueError('caller metadata is forbidden')
            path = Path(image_path)
            if not path.is_file():
                raise ValueError(f'image_path is not a file: {path}')
            frame_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            if not navigation_only and frame_sha256 in self._seen_sha256:
                raise ValueError('frame SHA already seen')
            image = read_image(str(path))
            if image is None:
                raise ValueError(f'image cannot be decoded: {path}')
            if navigation_only:
                if active_item_ids != set() or post_purchase_return:
                    raise ValueError('navigation_capture_cannot_authorize_selection')
                evidence = inspect_skill_acquisition_page(image)
                evidence = _points_mismatch_recheck(image, evidence, read_current_skill_points(image, backend='rapidocr'))
                scrollbar = cv2.cvtColor(image[480:1026, 697:704], cv2.COLOR_BGR2GRAY).mean(axis=1)
                thumb_rows = np.flatnonzero(scrollbar < 180)
                groups = np.split(thumb_rows, np.where(np.diff(thumb_rows) > 1)[0] + 1) if len(thumb_rows) else []
                groups = [group for group in groups if len(group) >= 20]
                self._sequence += 1
                # A read-only navigation sample has not authorized an action.
                return dict(fresh=True, frame_sha256=frame_sha256, page_kind='skill_acquisition' if evidence.get('accepted') else 'unknown', screen_kind='skill_acquisition' if evidence.get('accepted') else 'unknown', currency_scope='skill_points_only', dangerous_resource_flags=[], current_skill_points=evidence.get('current_skill_points'), list_at_top=bool(groups[0][0] <= 10) if len(groups) == 1 else None, list_at_bottom=bool(groups[0][-1] >= len(scrollbar) - 18) if len(groups) == 1 else None, rows=[], selected_item_ids=[], parser_manifest={'content_signature_sha256': hashlib.sha256(image[468:1029, 30:704].tobytes()).hexdigest()})
            reviewed_rows = _required_mapping(self.review, 'reviewed_rows')
            scoped_reviewed_rows = _scope_reviewed_rows(reviewed_rows, active_item_ids=active_item_ids)
            dialog_state = inspect_skill_batch_purchase_confirmation_dialog(image, reviewed_rows=scoped_reviewed_rows) if len(scoped_reviewed_rows) > 1 else inspect_skill_purchase_confirmation_dialog(image, reviewed_rows=scoped_reviewed_rows)
            if len(scoped_reviewed_rows) == 3:
                reviews = sorted(scoped_reviewed_rows.values(), key=lambda row: row.get('expected_selected_total', -1))
                expected_rows = [dict(item_id=row.get('item_id'), name=row.get('observed_name'), description=row.get('observed_description'), kind='planned') for row in reviews]
                dialog_state = inspect_skill_multi_page_purchase_confirmation_dialog([image], expected_rows=expected_rows)
            if dialog_state.get('accepted') is True:
                self._confirmed_item_ids = tuple(dialog_state['confirmed_item_ids'])
                self._sequence += 1
                self._seen_sha256.add(frame_sha256)
                return {'fresh': True, 'plan_id': self.plan_id, 'sample_id': self.sample_id, 'session_id': self.session_id, 'capture_batch_id': self.capture_batch_id, 'frame_capture_id': f'{self.capture_batch_id}:{self._sequence}:{frame_sha256[:16]}', 'frame_sequence': self._sequence, 'frame_sha256': frame_sha256, **dialog_state}
            ordered_review_item_ids = [str(review['item_id']) for review in sorted(scoped_reviewed_rows.values(), key=lambda review: review.get('expected_selected_total', -1)) if isinstance(review, Mapping) and isinstance(review.get('item_id'), str) and review.get('item_id')]
            success_state = inspect_skill_multi_purchase_success_dialog(image, confirmed_item_ids=ordered_review_item_ids) if len(scoped_reviewed_rows) > 1 else inspect_skill_purchase_success_dialog(image, reviewed_rows=scoped_reviewed_rows)
            if success_state.get('accepted') is True:
                success_item_ids = tuple(success_state['confirmed_item_ids'])
                if len(scoped_reviewed_rows) > 1 and self._confirmed_item_ids is not None and (success_item_ids != self._confirmed_item_ids):
                    success_state = {**success_state, 'accepted': False, 'page_kind': 'unknown', 'screen_kind': 'unknown', 'confirmed_item_ids': [], 'close_control': None}
                else:
                    if len(scoped_reviewed_rows) > 1:
                        success_state = {**success_state, 'planned_item_ids': ordered_review_item_ids, 'auto_included_item_ids': []}
                    self._verified_purchase_item_ids = success_item_ids
            if success_state.get('accepted') is True:
                self._sequence += 1
                self._seen_sha256.add(frame_sha256)
                return {'fresh': True, 'plan_id': self.plan_id, 'sample_id': self.sample_id, 'session_id': self.session_id, 'capture_batch_id': self.capture_batch_id, 'frame_capture_id': f'{self.capture_batch_id}:{self._sequence}:{frame_sha256[:16]}', 'frame_sequence': self._sequence, 'frame_sha256': frame_sha256, **success_state}
            page_evidence = inspect_skill_acquisition_page(image)
            manifest = parse_skill_acquisition_pages([path], ocr_backend=_review_ocr_backend(self.review))
            page_evidence = _points_mismatch_recheck(image, page_evidence, manifest.get('current_skill_points'))
            source_key = _repo_relative(path, self.root)
            self._sequence += 1
            self._seen_sha256.add(frame_sha256)
            page_is_skill_acquisition = page_evidence.get('accepted') is True and page_evidence.get('current_skill_points') == manifest.get('current_skill_points')
            green_confirm_candidate = _enabled_skill_green_confirm_control(image) if page_is_skill_acquisition else None
            terminal_state = _derive_reviewed_acquired_terminal_state(manifest, scoped_reviewed_rows, verified_purchase_item_ids=self._verified_purchase_item_ids) if page_is_skill_acquisition else None
            selection_reviews = _scope_reviewed_rows(self._selection_reviews, active_item_ids=active_item_ids)
            selection = terminal_state if terminal_state is not None else _derive_reviewed_selected_state(manifest, selection_reviews, confirm_enabled=green_confirm_candidate is not None) if page_is_skill_acquisition else _unavailable_selection_state()
            if terminal_state is None and selection.get('remaining_points_semantics') == 'unavailable' and page_is_skill_acquisition and (green_confirm_candidate is not None):
                selection = _derive_reviewed_selected_state_from_points(manifest, selection_reviews, confirm_enabled=True)
            verified_return_targets_absent = post_purchase_return is True and self._verified_purchase_item_ids is not None and (terminal_state is None) and _verified_purchase_targets_absent(manifest, scoped_reviewed_rows)
            geometry_alignment_candidates: list[dict[str, Any]] = []
            if terminal_state is not None or verified_return_targets_absent:
                rows = []
            elif not page_is_skill_acquisition:
                rows = []
            else:
                try:
                    rows = _adapt_reviewed_rows_after_selection(manifest, reviewed_rows, source_key, active_item_ids=active_item_ids, selection=selection)
                except ValueError as error:
                    if str(error) != 'multi review target missing':
                        raise
                    geometry_alignment_candidates = _semantic_review_geometry_alignment_candidates(manifest, scoped_reviewed_rows)
                    if not geometry_alignment_candidates:
                        raise
                    rows = []
                if not rows and (not geometry_alignment_candidates):
                    geometry_alignment_candidates = _semantic_review_geometry_alignment_candidates(manifest, scoped_reviewed_rows)
            target_candidates = [] if terminal_state is not None or verified_return_targets_absent else _semantic_review_abstentions(manifest, scoped_reviewed_rows) + geometry_alignment_candidates if page_is_skill_acquisition else []
            if terminal_state is None and selection['remaining_points_semantics'] == 'unavailable':
                selection = _derive_unselected_state(manifest, page_is_skill_acquisition)
            green_confirm_control = green_confirm_candidate if terminal_state is None and selection['selected_item_ids'] else None
            post_purchase_back_control = _skill_acquisition_back_control(image) if page_is_skill_acquisition else None
            return {'fresh': True, 'page_kind': 'skill_acquisition' if page_is_skill_acquisition else 'unknown', 'screen_kind': 'skill_acquisition' if page_is_skill_acquisition else 'unknown', 'plan_id': self.plan_id, 'sample_id': self.sample_id, 'session_id': self.session_id, 'capture_batch_id': self.capture_batch_id, 'frame_capture_id': f'{self.capture_batch_id}:{self._sequence}:{frame_sha256[:16]}', 'frame_sequence': self._sequence, 'frame_sha256': frame_sha256, 'current_skill_points': manifest.get('current_skill_points'), 'current_skill_points_confidence': 1.0 if page_is_skill_acquisition else 0.0, 'currency_scope': 'skill_points_only' if page_is_skill_acquisition else 'unknown', 'observed_currency': 'skill_points' if page_is_skill_acquisition else 'unknown', 'dangerous_resource_flags': [], 'remaining_points_semantics': selection['remaining_points_semantics'], 'remaining_skill_points': selection['remaining_skill_points'], 'selected_item_ids': selection['selected_item_ids'], 'selected_total': selection['selected_total'], 'purchase_terminal_state': 'acquired' if terminal_state is not None else 'unavailable', 'acquired_item_ids': terminal_state['acquired_item_ids'] if terminal_state is not None else [], 'green_confirm_control': green_confirm_control, 'selection_confirm_candidate': green_confirm_candidate, 'post_purchase_back_control': post_purchase_back_control, 'verified_return_targets_absent': verified_return_targets_absent if post_purchase_return is True else None, 'rows': rows, 'target_candidates': target_candidates, 'parser_manifest': {'schema_version': manifest.get('schema_version'), 'source_page': source_key, 'skill_count': len(manifest.get('skills', [])), 'content_signature_sha256': _skill_page_content_signature(manifest), 'page_detector': page_evidence}}

    def _skill_page_content_signature(manifest: Mapping[str, Any]) -> str:
        skills = manifest.get('skills')
        if not isinstance(skills, list):
            skills = []
        rows: list[dict[str, Any]] = []
        for raw_skill in skills:
            if not isinstance(raw_skill, Mapping):
                continue
            source_evidence = raw_skill.get('source_evidence')
            row_bbox = None
            fragment_only = False
            if isinstance(source_evidence, list) and source_evidence:
                last = source_evidence[-1]
                if isinstance(last, Mapping):
                    row_bbox = last.get('row_bbox')
                    fragment_only = last.get('fragment_only') is True
            rows.append({'row_fingerprint': raw_skill.get('row_fingerprint'), 'row_bbox': row_bbox, 'fragment_only': fragment_only, 'cost': raw_skill.get('cost'), 'acquired': raw_skill.get('acquired'), 'hint_level': raw_skill.get('hint_level'), 'discount_percent': raw_skill.get('discount_percent'), 'description': raw_skill.get('description')})
        payload = {'current_skill_points': manifest.get('current_skill_points'), 'rows': rows}
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
        return hashlib.sha256(encoded).hexdigest()

    def _derive_reviewed_acquired_terminal_state(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], *, verified_purchase_item_ids: tuple[str, ...] | None) -> dict[str, Any] | None:
        if verified_purchase_item_ids is None:
            return None
        reviews = sorted((review for review in reviewed_rows.values() if isinstance(review, Mapping)), key=lambda review: review.get('expected_selected_total', -1))
        item_ids = tuple((review.get('item_id') for review in reviews))
        if not reviews or any((not _semantic_review_enabled(review) for review in reviews)) or item_ids != verified_purchase_item_ids:
            return None
        final_remaining = reviews[-1].get('expected_remaining_skill_points')
        if not isinstance(final_remaining, int) or isinstance(final_remaining, bool) or manifest.get('current_skill_points') != final_remaining:
            return None
        skills = [skill for skill in manifest.get('skills', []) if isinstance(skill, Mapping) and skill.get('acquired') is True and (skill.get('plus_available') is False) and (skill.get('cost') is None)]
        used_skill_indexes: set[int] = set()
        acquired_item_ids: list[str] = []
        for review in reviews:
            token = _compact_text(review['required_description_token'])
            matches = [skill_index for skill_index, skill in enumerate(skills) if skill_index not in used_skill_indexes and isinstance(skill.get('description'), str) and (token in _compact_text(skill['description']))]
            if len(matches) != 1:
                return None
            used_skill_indexes.add(matches[0])
            acquired_item_ids.append(str(review['item_id']))
        return {'remaining_points_semantics': 'post_purchase', 'remaining_skill_points': final_remaining, 'selected_item_ids': [], 'selected_total': 0, 'acquired_item_ids': acquired_item_ids}

    def _verified_purchase_targets_absent(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any]) -> bool:
        """Return only when no current row can still prove an unpurchased target."""
        skills = manifest.get('skills')
        if not isinstance(skills, list):
            return False
        reviews = [review for review in reviewed_rows.values() if isinstance(review, Mapping) and _semantic_review_enabled(review)]
        return bool(reviews) and (not _semantic_review_abstentions(manifest, reviewed_rows)) and (not any((_semantic_review_confidence(skill, review) is not None for skill in skills if isinstance(skill, Mapping) for review in reviews)))

    def _skill_acquisition_back_control(image: np.ndarray) -> dict[str, int] | None:
        """Return one outlined, enabled, exactly labelled back control.

        Page/Pt and submitted-purchase authority are owned by capture()/executor.
        This observer does not authorize returning from an unfinished purchase.
        """
        height, width = image.shape[:2]
        if width > height:
            return None
        for box, lbl in (
            ((10, 1128, 145, 1224), (32, 1150, 123, 1198)),
            ((10, 1180, 155, 1275), (32, 1200, 130, 1255)),
        ):
            control = _outlined_enabled_control(image, (round(width * box[0] / 720), round(height * box[1] / 1280), round(width * box[2] / 720), round(height * box[3] / 1280)))
            if control is None:
                continue
            label = image[round(height * lbl[1] / 1280):round(height * lbl[3] / 1280), round(width * lbl[0] / 720):round(width * lbl[2] / 720)]
            candidates = _rapid_confirmation_candidates(label)
            if any((candidate.get('text') == '返回' and isinstance(candidate.get('confidence'), (int, float)) and (candidate['confidence'] >= 0.9) for candidate in candidates)):
                return control
        return None

    def _adapt_reviewed_rows(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], source_key: str, *, active_item_ids: set[str] | frozenset[str] | None=None) -> list[dict[str, Any]]:
        return _rows._adapt_reviewed_rows(
            _capture, manifest, reviewed_rows, source_key, active_item_ids=active_item_ids,
        )

    def _adapt_reviewed_rows_after_selection(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], source_key: str, *, active_item_ids: set[str] | frozenset[str] | None, selection: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Adapt only rows that the same frame still proves are unselected."""
        return _rows._adapt_reviewed_rows_after_selection(
            _capture, manifest, reviewed_rows, source_key, active_item_ids=active_item_ids,
            selection=selection,
        )

    def _review_ocr_backend(review: Mapping[str, Any]) -> str:
        return _reviews._review_ocr_backend(_capture, review)

    def _selection_order_reviews(review: Mapping[str, Any], plan: Mapping[str, Any] | None) -> Mapping[str, Any]:
        """Derive list-only PT expectations; never reorder the confirmation review."""
        return _reviews._selection_order_reviews(_capture, review, plan)

    def _semantic_review_confidence(skill: Mapping[str, Any], review: Mapping[str, Any]) -> float | None:
        return _reviews._semantic_review_confidence(_capture, skill, review)

    def _shift_tolerant_current_run_review_enabled(skill: Mapping[str, Any], review: Mapping[str, Any], *, allow_geometry_mismatch: bool=False) -> bool:
        """Bind one current-run row after a small deterministic scroll shift.

        This is deliberately narrower than fuzzy name matching: exact economics,
        rarity, row order, near-identical geometry, and the meaningful description
        suffix must all agree.
        """
        return _reviews._shift_tolerant_current_run_review_enabled(
            _capture, skill, review, allow_geometry_mismatch=allow_geometry_mismatch,
        )

    def _semantic_review_geometry_alignment_candidates(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Expose complete current rows that fail only immutable source geometry."""
        return _reviews._semantic_review_geometry_alignment_candidates(_capture, manifest, reviewed_rows)

    def _semantic_review_match_confidence(skill: Mapping[str, Any], review: Mapping[str, Any], *, allow_partial: bool) -> float | None:
        if not _semantic_review_enabled(review):
            return None
        unknown = skill.get('unknown_reason')
        if not isinstance(unknown, list):
            return None
        if not allow_partial and 'row_partially_visible' in unknown:
            return None
        exact_fields = [('cost', 'observed_final_cost'), ('rarity', 'rarity_or_icon_type')]
        if any((skill.get(skill_key) != review.get(review_key) for skill_key, review_key in exact_fields)):
            return None
        observed_discount = skill.get('discount_percent')
        reviewed_discount = review.get('discount_percent')
        discount_flickered = observed_discount is None and reviewed_discount is not None
        if not discount_flickered and observed_discount != reviewed_discount:
            return None
        high_margin_resolver = _high_margin_resolver_review_enabled(review)
        catalog_alias_resolver = _catalog_alias_review_enabled(review)
        direct_parser_resolver = _direct_parser_review_enabled(review)
        current_run_fuzzy_resolver = _current_run_fuzzy_review_enabled(review)
        current_run_multi_evidence_resolver = _current_run_multi_evidence_review_enabled(review)
        strong_current_run_resolver = _strong_current_run_unselected_binding(skill, review)
        shift_tolerant_current_run_resolver = _shift_tolerant_current_run_review_enabled(skill, review)
        resolver_bound = high_margin_resolver or catalog_alias_resolver or direct_parser_resolver or current_run_fuzzy_resolver or current_run_multi_evidence_resolver or strong_current_run_resolver or shift_tolerant_current_run_resolver
        canonical_name = review.get('observed_name')
        if not resolver_bound:
            if not isinstance(skill.get('name'), str) or not isinstance(canonical_name, str) or _compact_text(skill.get('name')) != _compact_text(canonical_name):
                return None
        if not allow_partial and skill.get('hint_level') is not None and (review.get('hint_level') is not None) and (skill.get('hint_level') != review.get('hint_level')):
            return None
        if skill.get('acquired') is not False or skill.get('plus_available') is not True:
            return None
        field_confidence = skill.get('field_confidence')
        if not isinstance(field_confidence, Mapping) or not _valid_confidence(field_confidence.get('cost')):
            return None
        if float(field_confidence['cost']) < 0.9:
            return None
        description = skill.get('description')
        token = review['required_description_token']
        description_matches = isinstance(description, str) and _compact_text(token) in _compact_text(description)
        if shift_tolerant_current_run_resolver:
            description_matches = True
        if not description_matches and (not (high_margin_resolver or direct_parser_resolver)):
            return None
        ocr_raw = skill.get('ocr_raw')
        if not isinstance(ocr_raw, Mapping):
            return None
        name_candidates = ocr_raw.get('name_candidates')
        if not isinstance(name_candidates, list):
            return None
        if discount_flickered:
            strong_name = any(
                isinstance(c, Mapping) and isinstance(canonical_name, str)
                and _valid_confidence(c.get('confidence')) and float(c['confidence']) >= 0.85
                and (_compact_text(c.get('text')) == _compact_text(canonical_name) or _name_similarity(c.get('text'), canonical_name) >= 0.85)
                for c in name_candidates
                if isinstance(c.get('text'), str)
            )
            if not strong_name:
                return None
        if resolver_bound:
            allowed_unknowns = {'name_low_confidence_requires_review', 'description_low_confidence_requires_review'}
            if allow_partial:
                allowed_unknowns.add('row_partially_visible')
            if any((reason not in allowed_unknowns for reason in unknown)):
                return None
            if shift_tolerant_current_run_resolver:
                return min(float(review['name_resolution_confidence']), float(field_confidence['cost']))
            raw_aliases = review.get('observed_name_aliases')
            if not isinstance(raw_aliases, list):
                return None
            if not raw_aliases and (not direct_parser_resolver) and (not current_run_multi_evidence_resolver):
                return None
            current_run_contract = review.get('current_run_contract')
            exact_multi_evidence_description = current_run_multi_evidence_resolver and isinstance(current_run_contract, Mapping) and (current_run_contract.get('description_anchor_exact') is True) and isinstance(review.get('observed_description'), str) and isinstance(description, str) and (_compact_text(description) == _compact_text(review['observed_description']))
            if exact_multi_evidence_description:
                return min(float(review['name_resolution_confidence']), float(field_confidence['cost']))
            direct_description_bound = direct_parser_resolver and description_matches and isinstance(review.get('name_resolution_evidence_dimensions'), int) and (review['name_resolution_evidence_dimensions'] >= 4) and isinstance(review.get('name_resolution_evidence'), Mapping) and _valid_confidence(review['name_resolution_evidence'].get('cost')) and (float(review['name_resolution_evidence']['cost']) >= 0.95)
            direct_high_margin_name_bound = direct_parser_resolver and _valid_confidence(review.get('name_resolution_margin')) and (float(review['name_resolution_margin']) >= 0.5)
            minimum_alias_confidence = (0.25 if direct_description_bound else 0.6 if direct_high_margin_name_bound else 0.9) if direct_parser_resolver else 0.25 if current_run_fuzzy_resolver or current_run_multi_evidence_resolver else 0.45 if catalog_alias_resolver else 0.6
            trusted_aliases = {_compact_text(alias.get('text')) for alias in raw_aliases if isinstance(alias, Mapping) and isinstance(alias.get('text'), str) and alias.get('text') and _valid_confidence(alias.get('confidence')) and (float(alias['confidence']) >= minimum_alias_confidence)}
            canonical_compact = _compact_text(canonical_name) if isinstance(canonical_name, str) else ''
            confidences = [
                float(candidate['confidence']) for candidate in name_candidates
                if isinstance(candidate, Mapping) and isinstance(candidate.get('text'), str)
                and _valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= minimum_alias_confidence)
                and (
                    (description_matches and _compact_text(candidate.get('text')) in trusted_aliases)
                    or (
                        isinstance(canonical_name, str) and (
                            (_compact_text(candidate.get('text')) == canonical_compact and float(candidate['confidence']) >= 0.8)
                            or (description_matches and _name_similarity(candidate.get('text'), canonical_name) >= 0.75)
                            or (direct_high_margin_name_bound and _name_similarity(candidate.get('text'), canonical_name) >= 0.75)
                        )
                    )
                )
            ]
            if confidences:
                return max(confidences)
            # Fallback for evolvable/punctuation-stripped current-run rows with matching cost + rarity + description + >=0.65 name
            desc_sim_ok = description_matches or (
                isinstance(description, str) and isinstance(review.get('observed_description'), str)
                and _name_similarity(_compact_text(description), _compact_text(review['observed_description'])) >= 0.70
            )
            if desc_sim_ok and isinstance(canonical_name, str):
                fallback_confs = [
                    float(c['confidence']) for c in name_candidates
                    if isinstance(c, Mapping) and isinstance(c.get('text'), str)
                    and _valid_confidence(c.get('confidence')) and float(c['confidence']) >= 0.65
                    and (_compact_text(c.get('text')) == canonical_compact or _name_similarity(c.get('text'), canonical_name) >= 0.80)
                ]
                if fallback_confs:
                    return max(fallback_confs)
            return None
        canonical_compact = _compact_text(canonical_name) if isinstance(canonical_name, str) else ''
        confidences = [
            float(candidate['confidence']) for candidate in name_candidates
            if isinstance(candidate, Mapping) and isinstance(candidate.get('text'), str)
            and _compact_text(candidate.get('text')) == canonical_compact
            and _valid_confidence(candidate.get('confidence')) and (float(candidate['confidence']) >= 0.9)
        ]
        return max(confidences) if confidences else None

    def _high_margin_resolver_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._high_margin_resolver_review_enabled(_capture, review)

    def _direct_parser_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._direct_parser_review_enabled(_capture, review)

    def _catalog_alias_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._catalog_alias_review_enabled(_capture, review)

    def _current_run_fuzzy_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._current_run_fuzzy_review_enabled(_capture, review)

    def _current_run_multi_evidence_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._current_run_multi_evidence_review_enabled(_capture, review)

    def _strong_current_run_review_enabled(review: Mapping[str, Any]) -> bool:
        return _reviews._strong_current_run_review_enabled(_capture, review)

    def _strong_current_run_unselected_binding(skill: Mapping[str, Any], review: Mapping[str, Any]) -> bool:
        return _reviews._strong_current_run_unselected_binding(_capture, skill, review)

    def _semantic_review_abstentions(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any]) -> list[dict[str, Any]]:
        return _reviews._semantic_review_abstentions(_capture, manifest, reviewed_rows)

    def _derive_unselected_state(manifest: Mapping[str, Any], page_is_skill_acquisition: bool) -> dict[str, Any]:
        return _selection._derive_unselected_state(_capture, manifest, page_is_skill_acquisition)

    def _derive_reviewed_selected_state_from_points(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], *, confirm_enabled: bool=False) -> dict[str, Any]:
        """Accept a transformed selected prefix only from exact reviewed economics."""
        return _selection._derive_reviewed_selected_state_from_points(
            _capture, manifest, reviewed_rows, confirm_enabled=confirm_enabled,
        )

    def _derive_reviewed_selected_state(manifest: Mapping[str, Any], reviewed_rows: Mapping[str, Any], *, confirm_enabled: bool=False) -> dict[str, Any]:
        """Derive an exact visible selected prefix without inferring hidden rows."""
        return _selection._derive_reviewed_selected_state(
            _capture, manifest, reviewed_rows, confirm_enabled=confirm_enabled,
        )

    def _selected_review_match(skill: Mapping[str, Any], review: Mapping[str, Any], *, allow_position_binding: bool=False) -> bool:
        return _selection._selected_review_match(
            _capture, skill, review, allow_position_binding=allow_position_binding,
        )

    def _selected_upgrade_review_match(skill: Mapping[str, Any], review: Mapping[str, Any]) -> bool:
        """Recognize a selected base skill that now displays its next tier.

        Some skill families replace the selected row in place with the next
        purchasable tier.  This path is only called when the page-wide confirm
        control is independently enabled; economics are still checked by the
        caller against the reviewed plan.
        """
        return _selection._selected_upgrade_review_match(_capture, skill, review)

    def _enabled_skill_green_confirm_control(image: Any) -> dict[str, int] | None:
        """Return the enabled skill-page footer confirm control for canonical 720p."""
        if not isinstance(image, np.ndarray) or image.shape != (1280, 720, 3):
            return None
        candidates = []
        for button in Perception().detect_green_buttons(image):
            x, y, width, height = button.bbox
            center_x, center_y = button.center
            if button.kind == 'primary_green' and button.score >= 0.85 and (180 <= x <= 260) and (1015 <= y <= 1070) and (230 <= width <= 340) and (55 <= height <= 95) and (330 <= center_x <= 390) and (1050 <= center_y <= 1110):
                candidates.append(button)
        if len(candidates) != 1:
            return None
        button = candidates[0]
        x, y, width, height = button.bbox
        roi = image[y:y + height, x:x + width]
        if roi.size == 0:
            return None
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        bright_green = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 145)
        if float(np.mean(bright_green)) < 0.55 or float(np.median(hsv[:, :, 2])) < 180:
            return None
        return {'x': int(button.center[0]), 'y': int(button.center[1])}

    def _adapt_row(skill: Mapping[str, Any], review: Mapping[str, Any], source_key: str) -> dict[str, Any]:
        return _evidence._adapt_row(_capture, skill, review, source_key)

    def _required_mapping(mapping: Mapping[str, Any], key: str) -> Mapping[str, Any]:
        return _evidence._required_mapping(_capture, mapping, key)

    def _reviewed_hint_confidence(skill: Mapping[str, Any], review: Mapping[str, Any]) -> float:
        return _evidence._reviewed_hint_confidence(_capture, skill, review)

    def _repo_relative(path: Path, root: Path) -> str:
        return _evidence._repo_relative(_capture, path, root)

    __all__ = ['SkillPurchaseLiveCaptureSession']
