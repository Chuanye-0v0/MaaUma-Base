"""Shared row and plan fields for skill purchase verification."""

_ALLOWED_REMAINING_SEMANTICS = {'post_selection', 'current_before_confirmation'}
_MULTI_CONFIRMATION_CAPTURE_ACTION_ID = 'skill_purchase.capture_multi_confirmation'
_REQUIRED_LIVE_ROW_FIELDS = ('page_kind', 'screen_kind', 'row_complete', 'name_resolution_status', 'name_resolution_confidence', 'observed_name', 'observed_final_cost', 'cost_confidence', 'hint_level', 'discount_percent', 'hint_confidence', 'plus_available', 'skill_type', 'rarity_or_icon_type')
_REQUIRED_OCR_CONTRACT_FIELDS = ('page_kind', 'screen_kind', 'row_complete', 'name_resolution_status', 'name_resolution_confidence_min', 'observed_name', 'observed_final_cost', 'cost_confidence_min', 'hint_level', 'discount_percent', 'hint_confidence_min', 'plus_available', 'skill_type', 'rarity_or_icon_type')
