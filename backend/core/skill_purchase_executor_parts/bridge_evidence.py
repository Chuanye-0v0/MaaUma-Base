"""Preview and verify skill purchase evidence for the bridge runtime."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping
from .contracts import _REQUIRED_LIVE_ROW_FIELDS


@dataclass(frozen=True)
class SkillPurchaseExecutionResult:
    stop_reason: str
    actions: tuple[str, ...] = field(default_factory=tuple)
    observation_flags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def tap_count(self) -> int:
        return len(self.actions)


class _BridgeEvidence:
    def preview_select_plus_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate one already parsed fresh state without device authority."""
        if self.stage != 'select_plus_probe':
            return self._stop('preview_requires_select_plus_probe_stage')
        plan_error = self._validate_plan()
        if plan_error:
            return self._stop(plan_error)
        purchases = self.plan['purchases']
        if len(purchases) != 1:
            return self._stop('select_plus_probe_requires_one_purchase')
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        initial_error = self._validate_initial_state(state)
        if initial_error:
            return self._stop(initial_error)
        _row, row_error = self._planned_row(state, purchases[0])
        if row_error:
            return self._stop(row_error)
        return self._stop('select_plus_ready')

    def preview_open_confirmation_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate a parsed already-selected state without device authority."""
        if self.stage != 'open_confirmation_probe':
            return self._stop('preview_requires_open_confirmation_probe_stage')
        plan_error = self._validate_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        confirm_error = self._green_confirmation_error(state, self._planned_item_ids())
        if confirm_error:
            return self._stop(confirm_error)
        return self._stop('open_confirmation_ready')

    def preview_multi_confirmation_capture_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate a same-frame capture-only start state without a device."""
        if self.stage != 'multi_confirmation_capture_probe':
            return self._stop('preview_requires_multi_confirmation_capture_probe_stage')
        plan_error = self._validate_capture_only_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        initial_error = self._validate_initial_state(state)
        if initial_error:
            return self._stop(initial_error)
        initial_controls: set[tuple[int, int]] = set()
        for purchase in self.plan['purchases']:
            row, row_error = self._planned_row(state, purchase)
            if row_error:
                return self._stop(row_error)
            assert row is not None
            control = row['plus_control']
            control_key = (control['x'], control['y'])
            if control_key in initial_controls:
                return self._stop('capture_plus_controls_not_unique')
            initial_controls.add(control_key)
        return self._stop('multi_confirmation_capture_ready')

    def preview_final_confirmation_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate one same-frame dialog state without device authority."""
        if self.stage != 'final_confirmation_probe':
            return self._stop('preview_requires_final_confirmation_probe_stage')
        plan_error = self._validate_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        dialog_error = self._validate_final_dialog_state(state)
        if dialog_error:
            return self._stop(dialog_error)
        return self._stop('final_confirmation_ready')

    def preview_batch_final_confirmation_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate a closed multi-page dialog without device authority."""
        if self.stage != 'batch_final_confirmation_probe':
            return self._stop('preview_requires_batch_final_confirmation_probe_stage')
        plan_error = self._validate_batch_final_confirmation_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        dialog_error = self._validate_final_dialog_state(state)
        if dialog_error:
            return self._stop(dialog_error)
        return self._stop('batch_final_confirmation_ready')

    def preview_batch_close_success_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate an exact multi-skill success modal without device authority."""
        if self.stage != 'batch_close_success_probe':
            return self._stop('preview_requires_batch_close_success_probe_stage')
        plan_error = self._validate_batch_final_confirmation_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        success_error = self._validate_observed_success(state)
        if success_error:
            return self._stop(success_error)
        return self._stop('batch_close_success_ready')

    def preview_close_success_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate the post-purchase success modal without device authority."""
        if self.stage != 'close_success_probe':
            return self._stop('preview_requires_close_success_probe_stage')
        plan_error = self._validate_plan()
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        success_error = self._validate_observed_success(state)
        if success_error:
            return self._stop(success_error)
        return self._stop('close_success_ready')

    def preview_return_after_purchase_state(self, state: Mapping[str, Any]) -> SkillPurchaseExecutionResult:
        """Validate a direct post-confirm skill page without device authority."""
        if self.stage != 'return_after_purchase_probe':
            return self._stop('preview_requires_return_after_purchase_stage')
        plan_error = (self._validate_plan() if self.stage == 'return_after_purchase_probe'
                      else self._validate_batch_final_confirmation_plan())
        if plan_error:
            return self._stop(plan_error)
        frame_error = self._validate_preview_frame(state)
        if frame_error:
            return self._stop(frame_error)
        success_error = self._validate_direct_success_state(state)
        if success_error:
            return self._stop(success_error)
        return self._stop('return_after_purchase_ready')

    def _validate_preview_frame(self, state: Mapping[str, Any]) -> str | None:
        # Offline previews have no capture authority.
        if not isinstance(state, Mapping):
            return 'fresh_state_invalid'
        return (self._validate_fresh_binding(state)
                or self._validate_frame_evidence(state, expect_ui_change=False))

    def _validate_final_dialog_state(self, state: Mapping[str, Any]) -> str | None:
        if state.get('page_kind') != 'confirmation_dialog' or state.get('screen_kind') != 'confirmation_dialog':
            return 'dialog_page_kind_mismatch'
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return f'dialog_{safety_error}'
        result = self.dialog_verifier.verify(state, self.plan)
        if not result.verified:
            return result.reason
        expected_ids = self._planned_item_ids()
        confirmed = state.get('confirmed_item_ids')
        if self.stage == 'final_confirmation_probe' and len(expected_ids) > 1 and confirmed != expected_ids:
            return 'skill_dialog_identity_mismatch'
        if 'confirmed_item_ids' in state:
            auto = state.get('auto_included_item_ids', [])
            if (not isinstance(confirmed, list) or not isinstance(auto, list)
                    or state.get('planned_item_ids', expected_ids) != expected_ids
                    or len(confirmed) != len(expected_ids) + len(auto)
                    or not all(isinstance(item, str) for item in confirmed)
                    or len(set(confirmed)) != len(confirmed)
                    or any(item not in confirmed for item in expected_ids + auto)
                    or state.get('observed_row_count', len(confirmed)) != len(confirmed)):
                return 'skill_dialog_identity_mismatch'
        count_varies = len(expected_ids) != 1 if self.stage == 'final_confirmation_probe' else len(expected_ids) < 2
        if count_varies and state.get('selected_total') is None:
            return 'selected_total_unreadable:all_planned_rows'
        if ('selected_total' in state and (not self._is_int(state['selected_total'])
                or state['selected_total'] != self.plan['spent_skill_points'])):
            return 'selected_total_mismatch:all_planned_rows'
        if (len(expected_ids) == 1 and 'observed_final_cost' in state
                and state['observed_final_cost'] != self.plan['purchases'][0]['observed_final_cost']):
            return 'selected_total_mismatch:all_planned_rows'
        if not self._valid_control(state.get('final_confirm_control')):
            return 'final_confirm_control_invalid'
        return None

    def _validate_observed_success(self, state: Mapping[str, Any]) -> str | None:
        if len(self.plan['purchases']) == 1:
            return self._validate_success_dialog_state(state)
        if self.stage == 'close_success_probe' and state.get('auto_included_item_ids') != []:
            return 'batch_success_dialog_identity_mismatch'
        return self._validate_batch_success_dialog_state(state)

    def _validate_success_dialog_state(self, state: Mapping[str, Any]) -> str | None:
        if state.get('page_kind') != 'skill_purchase_success' or state.get('screen_kind') != 'skill_purchase_success' or state.get('accepted') is not True or (state.get('dialog_title') != '成功获得技能') or (state.get('status_text') != '已获得技能'):
            return 'success_dialog_page_mismatch'
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return f'success_dialog_{safety_error}'
        expected_ids = [self.plan['purchases'][0]['item_id']]
        if state.get('confirmed_item_ids') != expected_ids or state.get('icon_count', len(expected_ids)) != len(expected_ids):
            return 'success_dialog_identity_mismatch'
        if not self._valid_control(state.get('close_control')):
            return 'success_dialog_close_control_invalid'
        return None

    def _validate_batch_success_dialog_state(self, state: Mapping[str, Any]) -> str | None:
        if state.get('page_kind') != 'skill_purchase_success' or state.get('screen_kind') != 'skill_purchase_success' or state.get('accepted') is not True or (state.get('dialog_title') != '成功获得技能') or (state.get('status_text') != '已获得技能'):
            return 'batch_success_dialog_page_mismatch'
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return f'batch_success_dialog_{safety_error}'
        planned = [str(purchase.get('item_id')) for purchase in self.plan['purchases']]
        confirmed = state.get('confirmed_item_ids')
        auto = state.get('auto_included_item_ids')
        if state.get('planned_item_ids') != planned or not isinstance(confirmed, list) or (not isinstance(auto, list)) or (len(confirmed) != len(planned) + len(auto)) or (len(set(confirmed)) != len(confirmed)) or any((item_id not in confirmed for item_id in planned + auto)) or (state.get('icon_count') != len(confirmed) and (not (self.plan.get('final_authorization', {}).get('confirmation_policy') == 'verified_selection' and state.get('count_source') == 'verified_selection_receipt' and (state.get('icon_count') is None) and (state.get('visible_icon_count') == 5) and (len(confirmed) > 10)))):
            return 'batch_success_dialog_identity_mismatch'
        if not self._valid_control(state.get('close_control')):
            return 'batch_success_dialog_close_control_invalid'
        return None

    def _validate_direct_success_state(self, state: Mapping[str, Any]) -> str | None:
        if state.get('page_kind') != 'skill_acquisition' or state.get('screen_kind') != 'skill_acquisition' or state.get('final_confirmation_evidence_verified') is not True or (state.get('success_evidence_verified') is not True):
            return 'direct_success_page_mismatch'
        safety_error = self._validate_live_state_safety(state)
        if safety_error:
            return f'direct_success_{safety_error}'
        expected_remaining = self.plan.get('expected_remaining_skill_points')
        report_sha = state.get('final_confirmation_report_sha256')
        success_report_sha = state.get('success_report_sha256')
        if state.get('current_skill_points') != expected_remaining or not isinstance(report_sha, str) or re.fullmatch('[0-9a-f]{64}', report_sha) is None or (not isinstance(success_report_sha, str)) or (re.fullmatch('[0-9a-f]{64}', success_report_sha) is None):
            return 'direct_success_purchase_binding_mismatch'
        if (self.stage == 'return_after_purchase_probe' and len(self.plan['purchases']) > 1
                and self._planned_item_ids() not in (state.get('final_confirmed_planned_item_ids'), state.get('acquired_item_ids'))):
            return 'direct_success_purchase_binding_mismatch'
        if not self._valid_control(state.get('post_purchase_back_control')):
            return 'direct_success_back_control_invalid'
        return None

    def _validate_batch_final_confirmation_plan(self) -> str | None:
        if self.plan.get('mode') != 'live':
            return 'plan_execution_not_allowed'
        execution_allowed = self.plan.get('execution_allowed')
        if execution_allowed is True:
            return self._validate_plan_structure()
        if (execution_allowed is not False
                or self.plan.get('multi_skill_live_gate') != 'real_multi_skill_confirmation_and_success_fixture_missing'
                or not isinstance(self.plan.get('purchases'), list) or len(self.plan['purchases']) < 2):
            return 'batch_final_confirmation_plan_not_promotable'
        return self._validate_plan_structure()

    def _validate_plan_structure(self) -> str | None:
        policy = self.plan.get('policy')
        if not isinstance(policy, Mapping):
            return 'plan_policy_missing'
        if policy.get('currency_scope') != 'skill_points_only':
            return 'currency_scope_not_skill_points_only'
        if policy.get('allow_fallback_skill') is not False:
            return 'fallback_skill_policy_not_disabled'
        if policy.get('allow_partial_confirmation') is not False:
            return 'partial_confirmation_policy_not_disabled'
        if policy.get('dangerous_resource_flags') != []:
            return 'dangerous_resource_policy_present'
        purchases = self.plan.get('purchases')
        preflight = self.plan.get('preflight_must_satisfy_ocr')
        input_data = self.plan.get('input')
        promotion = self.plan.get('execution_promotion')
        if not isinstance(purchases, list) or not purchases:
            return 'planned_purchases_missing'
        if not all((isinstance(item, Mapping) for item in purchases)):
            return 'planned_purchase_invalid'
        item_ids = [item.get('item_id') for item in purchases]
        if not all(isinstance(item, str) and item for item in item_ids) or len(set(item_ids)) != len(item_ids):
            return 'planned_purchase_invalid'
        if not isinstance(preflight, Mapping) or not isinstance(input_data, Mapping):
            return 'plan_preflight_missing'
        if not isinstance(promotion, Mapping) or promotion.get('promoted_by') != 'U1':
            return 'u1_promotion_missing'
        if promotion.get('plan_id') != self.plan.get('plan_id'):
            return 'promotion_plan_id_mismatch'
        if promotion.get('sample_id') != input_data.get('sample_id'):
            return 'promotion_sample_id_mismatch'
        if not promotion.get('session_id') or not promotion.get('fresh_capture_id'):
            return 'promotion_fresh_binding_missing'
        if promotion.get('current_skill_points') != input_data.get('current_skill_points'):
            return 'promotion_current_skill_points_mismatch'
        if promotion.get('planned_selection_count') != len(purchases):
            return 'promotion_planned_count_mismatch'
        if preflight.get('planned_selection_count') != len(purchases):
            return 'preflight_planned_count_mismatch'
        if preflight.get('current_skill_points') != input_data.get('current_skill_points'):
            return 'preflight_current_skill_points_mismatch'
        economics_error = self._validate_plan_economics(purchases, input_data)
        if economics_error:
            return economics_error
        for purchase in purchases:
            ocr_error = self._validate_ocr_contract(purchase)
            if ocr_error:
                return ocr_error
        if ((len(purchases) > 1 and self.stage in {'open_confirmation_probe', 'final_confirmation_probe',
                'close_success_probe', 'return_after_purchase_probe'})
                or (len(purchases) == 1 and self.stage.startswith('batch_'))):
            self._observation_flags.add('stage_purchase_count_varies')
        return None

    def _planned_item_ids(self) -> list[str]:
        return [purchase['item_id'] for purchase in self.plan['purchases']]

    def _read_green_confirmation(
        self, selected_ids: list[str], *, state: Mapping[str, Any] | None = None,
    ) -> tuple[Mapping[str, Any] | None, str | None]:
        def check(current):
            return self._green_confirmation_error(current, selected_ids)

        if state is not None:
            error = check(state)
            if error != "green_confirm_control_invalid":
                return state, error
            self._observation_flags.add("green_confirm_control_reread")
            return self._fresh_state(check=check, max_reads=1)
        return self._fresh_state(check=check, max_reads=2)

    def _green_confirmation_error(self, state: Mapping[str, Any], selected_ids: list[str]) -> str | None:
        error = self._validate_green_confirm_preconditions(state, selected_ids)
        if error is not None:
            return error
        if not self._valid_control(state.get("green_confirm_control")):
            return "green_confirm_control_invalid"
        return None

    def _read_post_input_frame(self) -> bool:
        for attempt in range(2):
            try:
                if self.adb.screenshot() is not None:
                    return True
            except Exception:
                pass
            if attempt == 0:
                self._observation_flags.add("post_confirmation_frame_reread")
        return False

    def _planned_row(self, state: Mapping[str, Any], purchase: Mapping[str, Any]) -> tuple[Mapping[str, Any] | None, str | None]:
        expected = purchase.get('must_satisfy_ocr')
        if not isinstance(expected, Mapping):
            return (None, f"planned_row_ocr_missing:{purchase.get('item_id')}")
        item_id = str(purchase.get('item_id'))
        if state.get('screen_kind') != 'skill_acquisition':
            return (None, f'planned_row_safety_violation:{item_id}:screen_kind')
        rows = state.get('rows')
        if not isinstance(rows, list):
            return (None, 'fresh_rows_missing')
        expected_name = expected.get('observed_name')
        same_name = [row for row in rows if isinstance(row, Mapping) and row.get('observed_name') == expected_name]
        if not same_name:
            return (None, f"planned_row_missing:{purchase.get('item_id')}")
        if len(same_name) != 1:
            return (None, f"planned_row_name_not_unique:{purchase.get('item_id')}")
        row = same_name[0]
        for field in _REQUIRED_LIVE_ROW_FIELDS:
            if field not in row:
                return (None, f'planned_row_ocr_missing:{item_id}:{field}')
        if state.get('page_kind') != expected['page_kind']:
            return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:page_kind")
        if state.get('screen_kind') != expected['screen_kind']:
            return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:screen_kind")
        for field in ('page_kind', 'screen_kind'):
            if row[field] != state[field] or row[field] != expected[field]:
                return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{field}")
        if row.get('item_id') != purchase.get('item_id'):
            return (None, f"planned_row_item_id_mismatch:{purchase.get('item_id')}")
        for field, required_value in (('row_complete', True), ('name_resolution_status', 'auto_confirmed'), ('plus_available', True)):
            if row[field] != required_value:
                return (None, f'planned_row_safety_violation:{item_id}:{field}')
        for field in ('name_resolution_confidence', 'cost_confidence', 'hint_confidence'):
            if not self._is_confidence(row[field]):
                return (None, f'planned_row_ocr_invalid:{item_id}:{field}')
        if not self._is_hint_level(row['hint_level']):
            return (None, f'planned_row_ocr_invalid:{item_id}:hint_level')
        if not self._is_discount_percent(row['discount_percent']):
            return (None, f'planned_row_ocr_invalid:{item_id}:discount_percent')
        exact_fields = ('row_complete', 'name_resolution_status', 'observed_name', 'observed_final_cost', 'plus_available', 'discount_percent', 'skill_type', 'rarity_or_icon_type')
        for field in exact_fields:
            if row[field] != expected[field]:
                return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{field}")
        if row['hint_level'] is not None and expected['hint_level'] is not None and (row['hint_level'] != expected['hint_level']):
            return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:hint_level")
        minimum_fields = (('name_resolution_confidence', 'name_resolution_confidence_min'), ('cost_confidence', 'cost_confidence_min'), ('hint_confidence', 'hint_confidence_min'))
        for actual, minimum in minimum_fields:
            if not self._at_least(row[actual], expected[minimum]):
                return (None, f"planned_row_ocr_mismatch:{purchase.get('item_id')}:{actual}")
        if not self._valid_control(row.get('plus_control')):
            return (None, f"planned_plus_control_invalid:{purchase.get('item_id')}")
        return (row, None)
