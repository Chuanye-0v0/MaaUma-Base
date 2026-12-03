"""Validate plan economics, OCR evidence, frames, and selection state."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping
from .contracts import (
    _ALLOWED_REMAINING_SEMANTICS,
    _MULTI_CONFIRMATION_CAPTURE_ACTION_ID,
    _REQUIRED_OCR_CONTRACT_FIELDS,
)


class _SharedChecks:
    def _validate_plan(self) -> str | None:
        if self.plan.get('mode') != 'live' or self.plan.get('execution_allowed') is not True:
            return 'plan_execution_not_allowed'
        return self._validate_plan_structure()

    def _validate_capture_only_plan(self) -> str | None:
        purchases = self.plan.get('purchases')
        capture = self.plan.get('confirmation_fixture_capture')
        input_data = self.plan.get('input')
        binding_shas = [purchase.get('purchase_binding_sha256') for purchase in purchases] if isinstance(purchases, list) and all((isinstance(purchase, Mapping) for purchase in purchases)) else None
        if self.plan.get('mode') != 'live' or self.plan.get('execution_allowed') is not False or (not isinstance(purchases, list)) or (len(purchases) != 2) or (not isinstance(capture, Mapping)) or (capture.get('allowed') is not True) or (capture.get('gate_reason') != 'same_frame_two_skill_capture_ready') or (capture.get('stage') != 'multi_confirmation_capture_probe') or (capture.get('action_id') != _MULTI_CONFIRMATION_CAPTURE_ACTION_ID) or (capture.get('required_purchase_count') != len(purchases)) or (capture.get('visibility_scope') != 'single_fresh_frame_only') or (capture.get('terminal_state') != 'confirmation_dialog_screenshot_before_final_confirm') or (capture.get('final_confirmation_allowed') is not False) or (capture.get('terminal_handoff_required') is not True) or (not isinstance(input_data, Mapping)) or (capture.get('source_report_sha256') != input_data.get('source_report_sha256')) or (capture.get('purchase_binding_sha256') != binding_shas) or (not all((isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) for value in binding_shas or []))):
            return 'capture_only_contract_invalid'
        assert isinstance(purchases, list)
        assert isinstance(input_data, Mapping)
        expected_source_sha = input_data.get('source_report_sha256')
        source_frames: set[tuple[str, int]] = set()
        source_bboxes: list[list[int]] = []
        for purchase in purchases:
            binding = purchase.get('purchase_binding')
            expected_ocr = purchase.get('must_satisfy_ocr')
            source_binding = binding.get('source_binding') if isinstance(binding, Mapping) else None
            bbox = source_binding.get('row_bbox') if isinstance(source_binding, Mapping) else None
            if purchase.get('name_binding_source') != 'direct_parser_name' or purchase.get('source_report_sha256') != expected_source_sha or (not isinstance(binding, Mapping)) or (not isinstance(expected_ocr, Mapping)) or (self._canonical_sha(binding) != purchase.get('purchase_binding_sha256')) or (binding.get('item_id') != purchase.get('item_id')) or (binding.get('catalog_name') != purchase.get('name')) or (binding.get('observed_name') != expected_ocr.get('observed_name')) or (binding.get('name_binding_source') != 'direct_parser_name') or (binding.get('source_row_fingerprint') != purchase.get('source_row_fingerprint')) or (binding.get('source_report_sha256') != expected_source_sha) or (binding.get('skill_type') != purchase.get('type')) or (binding.get('rarity') != purchase.get('rarity')) or (binding.get('observed_final_cost') != purchase.get('observed_final_cost')) or (binding.get('expected_selected_total_after') != purchase.get('expected_selected_total_after')) or (binding.get('expected_skill_points_after') != purchase.get('expected_skill_points_after')) or (not isinstance(binding.get('description_sha256'), str)) or (not re.fullmatch('[0-9a-f]{64}', binding['description_sha256'])) or (not isinstance(source_binding, Mapping)) or (not isinstance(source_binding.get('source_page'), str)) or (not source_binding['source_page']) or (not self._is_int(source_binding.get('page_index'))) or (not self._valid_bbox(bbox)):
                return 'capture_only_contract_invalid'
            source_frames.add((source_binding['source_page'], source_binding['page_index']))
            source_bboxes.append(list(bbox))
        if len(source_frames) != 1 or any((self._bboxes_overlap(left, right) for index, left in enumerate(source_bboxes) for right in source_bboxes[index + 1:])):
            return 'capture_only_contract_invalid'
        return self._validate_plan_structure()

    def _validate_plan_economics(self, purchases: list[Mapping[str, Any]], input_data: Mapping[str, Any]) -> str | None:
        initial_points = input_data.get('current_skill_points')
        if not self._is_int(initial_points):
            return 'plan_economics_inconsistent'
        cumulative_cost = 0
        for purchase in purchases:
            cost = purchase.get('observed_final_cost')
            if not self._is_int(cost):
                return 'plan_economics_inconsistent'
            cumulative_cost += cost
            if purchase.get('expected_selected_total_after') != cumulative_cost:
                return 'plan_economics_inconsistent'
            if purchase.get('expected_skill_points_after') != initial_points - cumulative_cost:
                return 'plan_economics_inconsistent'
        if self.plan.get('spent_skill_points') != cumulative_cost:
            return 'plan_economics_inconsistent'
        if self.plan.get('expected_remaining_skill_points') != initial_points - cumulative_cost:
            return 'plan_economics_inconsistent'
        return None

    def _validate_ocr_contract(self, purchase: Mapping[str, Any]) -> str | None:
        item_id = purchase.get('item_id')
        expected = purchase.get('must_satisfy_ocr')
        if not isinstance(expected, Mapping):
            return f'planned_ocr_contract_missing:{item_id}:must_satisfy_ocr'
        for field in _REQUIRED_OCR_CONTRACT_FIELDS:
            if field not in expected:
                return f'planned_ocr_contract_missing:{item_id}:{field}'
        if expected['page_kind'] != 'skill_acquisition':
            return f'planned_ocr_contract_invalid:{item_id}:page_kind'
        if expected['screen_kind'] != 'skill_acquisition':
            return f'planned_ocr_contract_invalid:{item_id}:screen_kind'
        if expected['row_complete'] is not True:
            return f'planned_ocr_contract_invalid:{item_id}:row_complete'
        if expected['name_resolution_status'] != 'auto_confirmed':
            return f'planned_ocr_contract_invalid:{item_id}:name_resolution_status'
        if expected['plus_available'] is not True:
            return f'planned_ocr_contract_invalid:{item_id}:plus_available'
        if not isinstance(expected['observed_name'], str) or not expected['observed_name']:
            return f'planned_ocr_contract_invalid:{item_id}:observed_name'
        if not self._is_int(expected['observed_final_cost']):
            return f'planned_ocr_contract_invalid:{item_id}:observed_final_cost'
        if expected['observed_final_cost'] != purchase.get('observed_final_cost'):
            return f'planned_ocr_economics_mismatch:{item_id}:observed_final_cost'
        for purchase_field, expected_field in (('type', 'skill_type'), ('rarity', 'rarity_or_icon_type')):
            value = purchase.get(purchase_field)
            if not isinstance(value, str) or not value:
                return f'planned_row_identity_missing:{item_id}:{purchase_field}'
            if expected[expected_field] != value:
                return f'planned_row_identity_mismatch:{item_id}:{expected_field}'
        for field in ('name_resolution_confidence_min', 'cost_confidence_min', 'hint_confidence_min'):
            if not self._is_confidence(expected[field]):
                return f'planned_ocr_contract_invalid:{item_id}:{field}'
        hint = purchase.get('hint')
        if not isinstance(hint, Mapping):
            return f'planned_hint_declaration_missing:{item_id}'
        for field in ('level', 'discount_percent'):
            if field not in hint:
                return f'planned_hint_declaration_missing:{item_id}:{field}'
        if not self._is_hint_level(hint['level']):
            return f'planned_hint_declaration_invalid:{item_id}:level'
        if not self._is_discount_percent(hint['discount_percent']):
            return f'planned_hint_declaration_invalid:{item_id}:discount_percent'
        if expected['hint_level'] != hint['level']:
            return f'planned_hint_binding_mismatch:{item_id}:level'
        if expected['discount_percent'] != hint['discount_percent']:
            return f'planned_hint_binding_mismatch:{item_id}:discount_percent'
        return None

    def _validate_initial_state(self, state: Mapping[str, Any]) -> str | None:
        binding_error = self._validate_fresh_binding(state)
        if binding_error:
            return binding_error
        page_error = self._validate_skill_acquisition_page(state, phase='fresh')
        if page_error:
            return page_error
        preflight = self.plan['preflight_must_satisfy_ocr']
        if state.get('page_kind') != preflight.get('page_kind'):
            return 'fresh_page_kind_mismatch'
        if state.get('current_skill_points') != preflight.get('current_skill_points'):
            return 'fresh_current_skill_points_mismatch'
        if not self._at_least(state.get('current_skill_points_confidence'), preflight.get('current_skill_points_confidence_min')):
            return 'fresh_current_skill_points_confidence_low'
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return safety_error
        return self._validate_selection_state(state, [], 0, self.plan['input']['current_skill_points'])

    def _validate_fresh_binding(self, state: Mapping[str, Any]) -> str | None:
        promotion = self.plan['execution_promotion']
        if state.get('fresh') is not True:
            return 'fresh_capture_required'
        if state.get('plan_id') != self.plan.get('plan_id'):
            return 'fresh_plan_id_mismatch'
        if state.get('sample_id') != promotion.get('sample_id'):
            return 'fresh_sample_id_mismatch'
        if state.get('session_id') != promotion.get('session_id'):
            return 'fresh_session_mismatch'
        if state.get('capture_batch_id') != promotion.get('fresh_capture_id'):
            return 'fresh_capture_batch_mismatch'
        return None

    def _validate_frame_evidence(self, state: Mapping[str, Any], *, expect_ui_change: bool) -> str | None:
        frame_capture_id = state.get('frame_capture_id')
        if not isinstance(frame_capture_id, str) or not frame_capture_id:
            return 'frame_capture_id_missing'
        if frame_capture_id in self._seen_frame_capture_ids:
            return 'frame_capture_id_replayed'
        frame_sequence = state.get('frame_sequence')
        if not self._is_int(frame_sequence):
            return 'frame_sequence_invalid'
        if self._last_frame_sequence is not None and frame_sequence <= self._last_frame_sequence:
            return 'frame_sequence_not_monotonic'
        frame_sha256 = state.get('frame_sha256')
        if not isinstance(frame_sha256, str) or not re.fullmatch('[0-9a-f]{64}', frame_sha256):
            return 'frame_sha256_invalid'
        if frame_sha256 in self._seen_frame_sha256:
            return 'frame_sha256_replayed'
        self._seen_frame_capture_ids.add(frame_capture_id)
        self._seen_frame_sha256.add(frame_sha256)
        self._last_frame_sequence = frame_sequence
        self._last_frame_sha256 = frame_sha256
        return None

    def _validate_selection_after_purchase(self, state: Mapping[str, Any], purchase: Mapping[str, Any], selected_ids: list[str]) -> str | None:
        binding_error = self._validate_fresh_binding(state)
        if binding_error:
            return binding_error
        page_error = self._validate_skill_acquisition_page(state, phase='selection')
        if page_error:
            return page_error
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return safety_error
        expected_total = purchase.get('expected_selected_total_after')
        expected_remaining = purchase.get('expected_skill_points_after')
        return self._validate_selection_state(state, selected_ids, expected_total, expected_remaining, purchase_id=str(purchase.get('item_id')))

    def _validate_green_confirm_preconditions(self, state: Mapping[str, Any], selected_ids: list[str]) -> str | None:
        binding_error = self._validate_fresh_binding(state)
        if binding_error:
            return binding_error
        page_error = self._validate_skill_acquisition_page(state, phase='green_confirm')
        if page_error:
            return page_error
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return safety_error
        purchases = self.plan['purchases']
        last = purchases[-1]
        return self._validate_selection_state(state, selected_ids, last.get('expected_selected_total_after'), last.get('expected_skill_points_after'), purchase_id='all_planned_rows')

    def _validate_selection_state(self, state: Mapping[str, Any], expected_ids: list[str], expected_total: Any, expected_remaining: Any, *, purchase_id: str='initial') -> str | None:
        selected = state.get('selected_item_ids')
        if not isinstance(selected, list) or not all((isinstance(item, str) for item in selected)):
            return 'selected_items_unreadable'
        planned_ids = {str(item['item_id']) for item in self.plan['purchases']}
        if any((item not in planned_ids for item in selected)):
            return 'unexpected_selected_items'
        if selected != expected_ids:
            return f'planned_selection_mismatch:{purchase_id}'
        if state.get('selected_total') != expected_total:
            return f'selected_total_mismatch:{purchase_id}'
        semantics = state.get('remaining_points_semantics')
        if semantics not in _ALLOWED_REMAINING_SEMANTICS:
            return 'remaining_points_semantics_ambiguous'
        if self._remaining_semantics is None:
            self._remaining_semantics = str(semantics)
        elif semantics != self._remaining_semantics:
            return 'remaining_points_semantics_changed'
        required_remaining = expected_remaining if semantics == 'post_selection' else self.plan['input']['current_skill_points']
        if state.get('remaining_skill_points') != required_remaining:
            return f'remaining_skill_points_mismatch:{purchase_id}'
        return None

    @staticmethod
    def _validate_skill_acquisition_page(state: Mapping[str, Any], *, phase: str) -> str | None:
        if 'page_kind' not in state:
            return f'{phase}_page_kind_missing'
        if 'screen_kind' not in state:
            return f'{phase}_screen_kind_missing'
        page_kind = state['page_kind']
        screen_kind = state['screen_kind']
        if page_kind != screen_kind:
            return f'{phase}_page_screen_kind_conflict'
        if page_kind != 'skill_acquisition':
            return f'{phase}_page_kind_mismatch'
        return None

    @staticmethod
    def _validate_live_state_safety(state: Mapping[str, Any]) -> str | None:
        if state.get('currency_scope') != 'skill_points_only':
            return 'fresh_currency_scope_mismatch'
        if state.get('observed_currency') != 'skill_points':
            return 'fresh_observed_currency_mismatch'
        flags = state.get('dangerous_resource_flags')
        if not isinstance(flags, list):
            return 'dangerous_resource_flags_unreadable'
        if flags:
            return 'dangerous_resource_signal_detected'
        return None

    def _tap_control(self, control: Mapping[str, Any], action: str) -> None:
        self.adb.tap(control['x'], control['y'], scaled=False)
        self._actions.append(action)

    @staticmethod
    def _at_least(value: Any, minimum: Any) -> bool:
        try:
            return float(value) >= float(minimum)
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _is_int(value: Any) -> bool:
        return isinstance(value, int) and (not isinstance(value, bool))

    @staticmethod
    def _is_confidence(value: Any) -> bool:
        return isinstance(value, (int, float)) and (not isinstance(value, bool)) and (0.0 <= float(value) <= 1.0)

    @classmethod
    def _is_hint_level(cls, value: Any) -> bool:
        return value is None or (cls._is_int(value) and 0 <= value <= 5)

    @classmethod
    def _is_discount_percent(cls, value: Any) -> bool:
        return value is None or (cls._is_int(value) and 0 <= value <= 100)

    @staticmethod
    def _valid_control(control: Any) -> bool:
        return isinstance(control, Mapping) and isinstance(control.get('x'), int) and (not isinstance(control.get('x'), bool)) and isinstance(control.get('y'), int) and (not isinstance(control.get('y'), bool))

    @staticmethod
    def _valid_bbox(value: Any) -> bool:
        return isinstance(value, list) and len(value) == 4 and all((isinstance(item, int) and (not isinstance(item, bool)) for item in value)) and (value[2] > value[0]) and (value[3] > value[1])

    @staticmethod
    def _bboxes_overlap(left: list[int], right: list[int]) -> bool:
        return min(left[2], right[2]) > max(left[0], right[0]) and min(left[3], right[3]) > max(left[1], right[1])

    @staticmethod
    def _canonical_sha(value: Any) -> str:
        payload = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
        return hashlib.sha256(payload).hexdigest()
