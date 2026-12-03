"""Compatibility contracts captured from the public, Pacer and skill-worker modules at 4cc8bf6."""
from __future__ import annotations

from hashlib import sha256
import importlib
import importlib.util
import inspect
from pathlib import Path
import subprocess
import sys

import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PUBLIC = REPO / "backend"
PACER = REPO / "pacer/backend"
BRIDGE = PACER / "bridges/skills/backend"
ROOTS = {"public": PUBLIC, "pacer": PACER, "bridge": BRIDGE}
SKILLS = ("skill_acquisition_parser", "skill_purchase_executor", "skill_purchase_live_adapter")

SKILL_EXPORTS = {
    "core.skill_acquisition_parser": (
        "LIST_VIEWPORT SCHEMA_VERSION SUPPORTED_OCR_BACKENDS SkillAcquisitionOcrRuntimeError "
        "TesseractRuntime build_skill_planner_observation deduplicate_skill_entries "
        "detect_skill_row_boxes inspect_skill_acquisition_page parse_hint_ocr_text "
        "parse_skill_acquisition_pages rapidocr_available read_current_skill_points "
        "resolve_ocr_backend resolve_tesseract_runtime "
    ).split(),
    "core.skill_purchase_executor": (
        "ConfirmationDialogVerifier DialogVerification MissingConfirmationDialogVerifier "
        "SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN SKILL_PURCHASE_SAFETY_TOKEN "
        "SkillPurchaseExecutionResult SkillPurchaseExecutor SkillPurchaseGateResult "
        "validate_skill_purchase_gate validate_multi_confirmation_capture_gate "
    ).split(),
    "core.skill_purchase_live_adapter": (
        "SkillPurchaseLiveCaptureSession "
    ).split(),
}

# Each row records the binding, descriptor kind and the full inspect.signature.
# Bridge signatures extend the public signatures. Each binding list is specific to its runtime.
CONTRACTS = {
    ('public', 'desktop.maauma_components'): (
        'BadZipFile HTTPError IncompleteRead LAST_RESULT MANIFEST MAX_ARCHIVE MUTABLE PUBLIC_DOWNLOAD_HOST Path Request STATE TRANSACTION ZipFile _STAGED_ARCHIVE_MANIFESTS _logger annotations build_opener contextmanager datetime errno hashlib json logging observed_phase os re service shutil stat subprocess sys time timezone traceback transport_failure updates urlsplit uuid',
        r"""
_error function (code)
_utc_now function ()
_stage_logger function (stage)
_write_last_result function (root, payload)
_is_transient_lock_error function (exc)
_clear_readonly function (path)
_try_in_place_verified_overwrite function (src, dst_path, *, log=None)
_replace_with_retry function (src, dst, *, attempts=8, log=None)
_terminate_installation_pacer_processes function (root, log=None)
_digest function (path, *, progress=None, verification_step='archive_integrity')
state function (root)
preserved function (path)
_archive_inventory function (archive)
_metadata function (row)
inspect_component function (archive_path, entry, *, trace_id, verify, progress=None)
_inspect_component function (archive_path, entry, *, trace_id, verify, progress=None)
_entry_url function (root, entry)
_public_download_url function (entry, product)
_anonymous_download function (url)
download function (root, entry, target, *, product, public=False, progress=None, item_id=None)
_select_component function (catalog, base_version)
_base_entry function (catalog)
_live_suite_helpers function (root)
_stage_size function (stage, deadline)
_download_owner_exited function (pid)
_unprepared_download_reason function (root, stage, names, *, own_call=False)
_discard_failed_preparation function (root, stage)
_legacy_download_version function (stage, names)
_CacheMaintenanceBusy class  (builtin constructor)
_cache_maintenance_lock function (root)
_cleanup_failure function (error, phase)
cleanup_staged_updates function (root, *, dry_run=False, max_seconds=4.0)
prepare function (root, *, mode='pacer', progress=None)
_ticket function (root, path)
_assert_idle function (root)
last_update_result function (root)
retryable_ticket function (root)
record_apply_result function (root, request, response)
pending_rollback_ticket function (root)
_restore function (root, stage, journal, *, attempted_count=None, error=None, log=None)
apply_prepared function (root, ticket_path, *, parent_pid=None)
rollback function (root, ticket_path, *, parent_pid=None)
launch_install function (root, ticket_path, *, parent_pid=None)
""",
    ),
    ('public', 'core.skill_acquisition_parser'): (
        'Any Counter Iterable LIST_VIEWPORT MAX_SKILL_OVERLAP_SHIFT MIN_USABLE_ROW_HEIGHT Path REFERENCE_HEIGHT REFERENCE_WIDTH ROW_HEIGHT ROW_STRIDE SCHEMA_VERSION SUPPORTED_OCR_BACKENDS _RAPIDOCR_ENGINE __all__ active_harvest_ocr annotations copy cv2 dataclass harvest_lock hashlib json np os re read_image shutil sys tesseract_stdin write_image',
        r"""
SkillAcquisitionOcrRuntimeError class  (builtin constructor)
TesseractRuntime class (executable: 'Path', tessdata_dir: 'Path', available_languages: 'frozenset[str]') -> None
_tessdata_candidates function (executable: 'Path') -> 'list[Path]'
_trained_languages function (directory: 'Path') -> 'frozenset[str]'
_tessdata_cli_path function (directory: 'Path') -> 'str'
resolve_tesseract_runtime function (*, tessdata_dir: 'str | Path | None' = None) -> 'TesseractRuntime'
_read_image function (path: 'Path') -> 'np.ndarray'
_normalize_image function (image: 'np.ndarray') -> 'tuple[np.ndarray, tuple[float, float]]'
_contiguous_true_segments function (mask: 'np.ndarray', min_length: 'int') -> 'list[tuple[int, int]]'
detect_skill_row_boxes function (image: 'np.ndarray') -> 'list[tuple[int, int, int, int]]'
_detect_skill_row_layout function (image: 'np.ndarray') -> 'dict[str, Any]'
_tesseract_module function (runtime: 'TesseractRuntime')
rapidocr_available function () -> 'bool'
resolve_ocr_backend function (requested: 'str') -> 'tuple[str, bool]'
_rapidocr_engine function ()
_harvest_fixed_text_lines function (image, engine, upscale, *, minimum=0.95)
_rapidocr_ocr_data function (image: 'np.ndarray', *, upscale: 'int' = 2, force_detection: 'bool' = False, full_resolution: 'bool' = False) -> 'list[dict[str, Any]]'
_rapidocr_box_center function (box: 'Any') -> 'tuple[float, float]'
_rapidocr_join_text function (items: 'list[dict[str, Any]]', *, min_confidence: 'float' = 0.5, multi_line: 'bool' = False) -> 'tuple[str, float]'
_rapidocr_numeric_tokens function (crop: 'np.ndarray') -> 'list[int]'
_rapidocr_cost_tokens function (crop: 'np.ndarray') -> 'list[int]'
_is_top_discount_hint function (item: 'dict[str, Any]', scaled_height: 'int') -> 'bool'
_rapidocr_cost_evidence function (crop: 'np.ndarray') -> 'tuple[int | None, str, float | None]'
_read_name_rapidocr function (crop: 'np.ndarray') -> 'dict[str, Any]'
_read_description_rapidocr function (crop: 'np.ndarray') -> 'dict[str, Any]'
_ocr_data function (image: 'np.ndarray', *, lang: 'str' = 'chi_sim+eng', psm: 'int' = 7, whitelist: 'str | None' = None, runtime: 'TesseractRuntime | None' = None) -> 'tuple[str, float]'
_prepare_text_variants function (crop: 'np.ndarray') -> 'list[tuple[str, np.ndarray]]'
_normalize_ocr_text function (text: 'str') -> 'str'
_read_name function (crop: 'np.ndarray', backend: 'str', runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
_read_description function (crop: 'np.ndarray', backend: 'str', runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
_read_numeric_tokens function (crop: 'np.ndarray', psm: 'int' = 6, runtime: 'TesseractRuntime | None' = None, backend: 'str' = 'tesseract') -> 'list[int]'
read_current_skill_points function (image: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None, backend: 'str' = 'tesseract') -> 'int | None'
inspect_skill_acquisition_page function (image: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None) -> 'dict[str, Any]'
_read_cost function (row: 'np.ndarray', *, top_partial: 'bool' = False, runtime: 'TesseractRuntime | None' = None, backend: 'str' = 'tesseract') -> 'int | None'
_read_tesseract_cost_evidence function (crop: 'np.ndarray', runtime: 'TesseractRuntime | None') -> 'tuple[int | None, float | None, str]'
_read_cost_evidence function (row: 'np.ndarray', *, top_partial: 'bool' = False, runtime: 'TesseractRuntime | None' = None, backend: 'str' = 'tesseract') -> 'dict[str, int | float | str | None]'
parse_hint_ocr_text function (raw_text: 'str') -> 'tuple[int | None, int | None]'
_read_hint function (row: 'np.ndarray', *, runtime: 'TesseractRuntime | None' = None, backend: 'str' = 'tesseract') -> 'tuple[int | None, int | None, str]'
_green_ratio function (roi: 'np.ndarray') -> 'float'
_pink_ratio function (roi: 'np.ndarray') -> 'float'
_row_frame function (row: 'np.ndarray', acquired: 'bool') -> 'tuple[str, str]'
_perceptual_fingerprint function (image: 'np.ndarray') -> 'str'
_scaled_bbox function (bbox: 'tuple[int, int, int, int]', scale: 'tuple[float, float]') -> 'list[int]'
_write_row_icon function (row: 'np.ndarray', *, output_dir: 'Path | None', page_index: 'int', row_index: 'int') -> 'str | None'
_reuse_shifted_row_entry function (normalized: 'np.ndarray', bbox: 'tuple[int, int, int, int]', *, prev_normalized: 'np.ndarray | None', prev_entries_by_bbox: 'dict[tuple[int, int, int, int], dict[str, Any]] | None', shift: 'float | None', source_page: 'Path', page_index: 'int', row_index: 'int', source_scale: 'tuple[float, float]', output_dir: 'Path | None') -> 'dict[str, Any] | None'
_parse_row function (normalized: 'np.ndarray', bbox: 'tuple[int, int, int, int]', *, source_page: 'Path', page_index: 'int', row_index: 'int', source_scale: 'tuple[float, float]', output_dir: 'Path | None', ocr_backend: 'str', runtime: 'TesseractRuntime | None') -> 'dict[str, Any]'
_dedupe_key function (entry: 'dict[str, Any]') -> 'tuple[str, str]'
_semantic_text function (value: 'Any') -> 'str | None'
_continuation_entries_match function (previous_entry: 'dict[str, Any]', current_entry: 'dict[str, Any]') -> 'bool'
_entry_has_complete_row function (entry: 'dict[str, Any]') -> 'bool'
_entry_field_value function (entry: 'dict[str, Any]', field: 'str') -> 'Any'
_bottom_clip_followed_by_full_row function (partial: 'dict[str, Any]', complete: 'dict[str, Any]') -> 'bool'
_partial_agrees_with_complete function (partial: 'dict[str, Any]', complete: 'dict[str, Any]') -> 'bool'
_complete_entries_agree function (entries: 'list[dict[str, Any]]') -> 'bool'
deduplicate_skill_entries function (entries: 'Iterable[dict[str, Any]]') -> 'list[dict[str, Any]]'
_has_current_run_multi_evidence_binding function (skill: 'dict[str, Any]', resolution: 'Any') -> 'bool'
build_skill_planner_observation function (manifest: 'dict[str, Any]', *, name_to_skill_id: 'dict[str, str]', min_confidence: 'float' = 0.75) -> 'dict[str, Any]'
_write_review_pack function (manifest: 'dict[str, Any]', output_dir: 'Path') -> 'None'
parse_single_skill_page function (path: 'Path', *, page_index: 'int', output_dir: 'Path | None', ocr_backend: 'str', runtime: 'TesseractRuntime | None', prev_normalized: 'np.ndarray | None' = None, prev_entry_by_bbox: 'dict[tuple[int, int, int, int], dict[str, Any]] | None' = None, prev_shift: 'float | None' = None, prev_pt_crop: 'np.ndarray | None' = None, prev_points: 'int | None' = None) -> 'dict[str, Any]'
parse_skill_acquisition_pages function (page_paths: 'Iterable[str | Path]', *, output_dir: 'str | Path | None' = None, ocr_backend: 'str' = 'auto', assume_continuous_scroll: 'bool' = False, tessdata_dir: 'str | Path | None' = None, overlap_evidence: 'list[dict[str, Any]] | None' = None) -> 'dict[str, Any]'
""",
    ),
    ('public', 'core.skill_purchase_executor'): (
        'Any Callable Mapping Protocol SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN SKILL_PURCHASE_SAFETY_TOKEN _ALLOWED_EXECUTION_STAGES _ALLOWED_REMAINING_SEMANTICS _CLOSE_SUCCESS_ACTION_ID _FINAL_CONFIRMATION_ACTION_ID _MULTI_CAPTURE_SELECT_ACTION_ID _MULTI_CONFIRMATION_CAPTURE_ACTION_ID _OPEN_CONFIRMATION_ACTION_ID _REQUIRED_LIVE_ROW_FIELDS _REQUIRED_OCR_CONTRACT_FIELDS _RETURN_AFTER_PURCHASE_ACTION_ID _SELECT_PLUS_ACTION_ID __all__ annotations dataclass field hashlib json name_similarity re',
        r"""
SkillPurchaseGateResult class (allowed: 'bool', reason: 'str') -> None
DialogVerification class (verified: 'bool', reason: 'str') -> None
ConfirmationDialogVerifier class (*args, **kwargs)
ConfirmationDialogVerifier.verify method (self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
MissingConfirmationDialogVerifier class ()
MissingConfirmationDialogVerifier.verify method (self, dialog_state: 'Mapping[str, Any]', plan: 'Mapping[str, Any]') -> 'DialogVerification'
SkillPurchaseExecutionResult class (stop_reason: 'str', actions: 'tuple[str, ...]' = <factory>) -> None
SkillPurchaseExecutionResult.tap_count property (self) -> 'int'
validate_skill_purchase_gate function (mode: 'str', execute: 'bool', safety_token: 'str | None') -> 'SkillPurchaseGateResult'
validate_multi_confirmation_capture_gate function (mode: 'str', execute: 'bool', safety_token: 'str | None') -> 'SkillPurchaseGateResult'
SkillPurchaseExecutor class (plan: 'Mapping[str, Any]', *, adb: 'Any', parse_fresh_state: 'Callable[[Any], Mapping[str, Any]]', dialog_verifier: 'ConfirmationDialogVerifier | None' = None, mode: 'str' = 'dry_run', execute: 'bool' = False, safety_token: 'str | None' = None, stage: 'str' = 'full', expected_action_id: 'str | None' = None) -> 'None'
SkillPurchaseExecutor.__init__ method (self, plan: 'Mapping[str, Any]', *, adb: 'Any', parse_fresh_state: 'Callable[[Any], Mapping[str, Any]]', dialog_verifier: 'ConfirmationDialogVerifier | None' = None, mode: 'str' = 'dry_run', execute: 'bool' = False, safety_token: 'str | None' = None, stage: 'str' = 'full', expected_action_id: 'str | None' = None) -> 'None'
SkillPurchaseExecutor.run method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_select_plus_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_open_confirmation_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_multi_confirmation_capture_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_final_confirmation_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_close_success_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_batch_close_success_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._run_return_after_purchase_probe method (self) -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_select_plus_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_open_confirmation_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_multi_confirmation_capture_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_final_confirmation_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_batch_final_confirmation_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_batch_close_success_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_close_success_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor.preview_return_after_purchase_state method (self, state: 'Mapping[str, Any]') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._validate_final_dialog_state method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_success_dialog_state method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_batch_success_dialog_state method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_direct_success_state method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_plan method (self) -> 'str | None'
SkillPurchaseExecutor._validate_batch_final_confirmation_plan method (self) -> 'str | None'
SkillPurchaseExecutor._validate_capture_only_plan method (self) -> 'str | None'
SkillPurchaseExecutor._validate_plan_structure method (self) -> 'str | None'
SkillPurchaseExecutor._validate_plan_economics method (self, purchases: 'list[Mapping[str, Any]]', input_data: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_ocr_contract method (self, purchase: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._fresh_state method (self, *, expect_ui_change: 'bool' = False) -> 'tuple[Mapping[str, Any] | None, str | None]'
SkillPurchaseExecutor._validate_initial_state method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_fresh_binding method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_frame_evidence method (self, state: 'Mapping[str, Any]', *, expect_ui_change: 'bool') -> 'str | None'
SkillPurchaseExecutor._planned_row method (self, state: 'Mapping[str, Any]', purchase: 'Mapping[str, Any]') -> 'tuple[Mapping[str, Any] | None, str | None]'
SkillPurchaseExecutor._validate_selection_after_purchase method (self, state: 'Mapping[str, Any]', purchase: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
SkillPurchaseExecutor._validate_green_confirm_preconditions method (self, state: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
SkillPurchaseExecutor._validate_selection_state method (self, state: 'Mapping[str, Any]', expected_ids: 'list[str]', expected_total: 'Any', expected_remaining: 'Any', *, purchase_id: 'str' = 'initial') -> 'str | None'
SkillPurchaseExecutor._validate_skill_acquisition_page staticmethod (state: 'Mapping[str, Any]', *, phase: 'str') -> 'str | None'
SkillPurchaseExecutor._validate_live_state_safety staticmethod (state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._tap_control method (self, control: 'Mapping[str, Any]', action: 'str') -> 'None'
SkillPurchaseExecutor._stop method (self, reason: 'str') -> 'SkillPurchaseExecutionResult'
SkillPurchaseExecutor._at_least staticmethod (value: 'Any', minimum: 'Any') -> 'bool'
SkillPurchaseExecutor._is_int staticmethod (value: 'Any') -> 'bool'
SkillPurchaseExecutor._is_confidence staticmethod (value: 'Any') -> 'bool'
SkillPurchaseExecutor._is_hint_level classmethod (cls, value: 'Any') -> 'bool'
SkillPurchaseExecutor._is_discount_percent classmethod (cls, value: 'Any') -> 'bool'
SkillPurchaseExecutor._valid_control staticmethod (control: 'Any') -> 'bool'
SkillPurchaseExecutor._valid_bbox staticmethod (value: 'Any') -> 'bool'
SkillPurchaseExecutor._bboxes_overlap staticmethod (left: 'list[int]', right: 'list[int]') -> 'bool'
SkillPurchaseExecutor._canonical_sha staticmethod (value: 'Any') -> 'str'
""",
    ),
    ('public', 'core.skill_purchase_live_adapter'): (
        'Any Mapping Path Perception SequenceMatcher __all__ _canonical_plan_sha256 _normalize_image _ocr_data _outlined_enabled_control _rapid_confirmation_candidates annotations copy cv2 hashlib inspect_skill_acquisition_page inspect_skill_batch_purchase_confirmation_dialog inspect_skill_multi_page_purchase_confirmation_dialog inspect_skill_multi_purchase_success_dialog inspect_skill_purchase_confirmation_dialog inspect_skill_purchase_success_dialog json np parse_skill_acquisition_pages re read_current_skill_points read_image skill_selection_groups',
        r"""
_points_mismatch_recheck function (image, evidence, parsed_points)
SkillPurchaseLiveCaptureSession class (*, review: 'Mapping[str, Any]', root: 'Path', plan_id: 'str', sample_id: 'str', session_id: 'str', capture_batch_id: 'str', selection_plan: 'Mapping[str, Any] | None' = None) -> 'None'
SkillPurchaseLiveCaptureSession.__init__ method (self, *, review: 'Mapping[str, Any]', root: 'Path', plan_id: 'str', sample_id: 'str', session_id: 'str', capture_batch_id: 'str', selection_plan: 'Mapping[str, Any] | None' = None) -> 'None'
SkillPurchaseLiveCaptureSession.bind_verified_purchase_item_ids method (self, item_ids: 'list[str]') -> 'None'
SkillPurchaseLiveCaptureSession.capture method (self, image_path: 'str | Path', *, caller_claims: 'Mapping[str, Any] | None' = None, active_item_ids: 'set[str] | frozenset[str] | None' = None, post_purchase_return: 'bool' = False, navigation_only: 'bool' = False) -> 'dict[str, Any]'
_skill_page_content_signature function (manifest: 'Mapping[str, Any]') -> 'str'
_derive_reviewed_acquired_terminal_state function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]', *, verified_purchase_item_ids: 'tuple[str, ...] | None') -> 'dict[str, Any] | None'
_verified_purchase_targets_absent function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]') -> 'bool'
_skill_acquisition_back_control function (image: 'np.ndarray') -> 'dict[str, int] | None'
_adapt_reviewed_rows function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]', source_key: 'str', *, active_item_ids: 'set[str] | frozenset[str] | None' = None) -> 'list[dict[str, Any]]'
_adapt_reviewed_rows_after_selection function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]', source_key: 'str', *, active_item_ids: 'set[str] | frozenset[str] | None', selection: 'Mapping[str, Any]') -> 'list[dict[str, Any]]'
_scope_reviewed_rows function (reviewed_rows: 'Mapping[str, Any]', *, active_item_ids: 'set[str] | frozenset[str] | None') -> 'dict[str, Any]'
_review_ocr_backend function (review: 'Mapping[str, Any]') -> 'str'
_selection_order_reviews function (review: 'Mapping[str, Any]', plan: 'Mapping[str, Any] | None') -> 'Mapping[str, Any]'
_validate_review_session_binding function (review: 'Mapping[str, Any]', *, plan_id: 'str', sample_id: 'str', session_id: 'str', capture_batch_id: 'str') -> 'None'
_semantic_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_semantic_review_confidence function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]') -> 'float | None'
_shift_tolerant_current_run_review_enabled function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]', *, allow_geometry_mismatch: 'bool' = False) -> 'bool'
_semantic_review_geometry_alignment_candidates function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]') -> 'list[dict[str, Any]]'
_semantic_review_match_confidence function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]', *, allow_partial: 'bool') -> 'float | None'
_high_margin_resolver_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_direct_parser_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_catalog_alias_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_current_run_fuzzy_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_current_run_multi_evidence_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_strong_current_run_review_enabled function (review: 'Mapping[str, Any]') -> 'bool'
_same_reviewed_row_bbox function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]') -> 'bool'
_strong_current_run_unselected_binding function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]') -> 'bool'
_name_similarity function (left: 'Any', right: 'Any') -> 'float'
_semantic_review_abstentions function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]') -> 'list[dict[str, Any]]'
_compact_text function (value: 'str') -> 'str'
_derive_unselected_state function (manifest: 'Mapping[str, Any]', page_is_skill_acquisition: 'bool') -> 'dict[str, Any]'
_unavailable_selection_state function () -> 'dict[str, Any]'
_derive_reviewed_selected_state_from_points function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]', *, confirm_enabled: 'bool' = False) -> 'dict[str, Any]'
_derive_reviewed_selected_state function (manifest: 'Mapping[str, Any]', reviewed_rows: 'Mapping[str, Any]', *, confirm_enabled: 'bool' = False) -> 'dict[str, Any]'
_selected_review_match function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]', *, allow_position_binding: 'bool' = False) -> 'bool'
_selected_upgrade_review_match function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]') -> 'bool'
_enabled_skill_green_confirm_control function (image: 'Any') -> 'dict[str, int] | None'
_adapt_row function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]', source_key: 'str') -> 'dict[str, Any]'
_required function (mapping: 'Mapping[str, Any]', key: 'str') -> 'Any'
_required_mapping function (mapping: 'Mapping[str, Any]', key: 'str') -> 'Mapping[str, Any]'
_valid_confidence function (value: 'Any') -> 'bool'
_reviewed_hint_confidence function (skill: 'Mapping[str, Any]', review: 'Mapping[str, Any]') -> 'float'
_valid_bbox function (value: 'Any') -> 'bool'
_repo_relative function (path: 'Path', root: 'Path') -> 'str'
_primary_checkout_root function (root: 'Path') -> 'Path | None'
""",
    ),
    ('pacer', 'core.support_identity_matcher'): (
        'Any DEFAULT_MANIFEST_PATH DEFAULT_TODO_MANIFEST_PATH Path REQUIRED_SUPPORT_CARD_FIELDS ROOT SUPPORT_CARD_FIELD_ALIASES SUPPORT_DECK_SCHEMA_VERSION annotations cv2 dataclass json logger logging np',
        r"""
SupportIdentityMatch class (slot: 'int | None' = None, character_id: 'str' = 'unknown', character_name: 'str' = 'unknown', card_id: 'str | None' = None, display_name: 'str' = '', card_type: 'str' = 'unknown', support_bonus_summary: 'dict[str, Any] | list[Any] | str | None' = None, event_hooks: 'list[str] | None' = None, skill_hint_tags: 'list[str] | None' = None, template_path: 'str | None' = None, confidence: 'float' = 0.0, source: 'str' = 'support_identity_matcher', reason: 'str' = 'identity_unavailable', matched_template_path: 'str | None' = None, identity_candidates: 'list[dict[str, Any]] | None' = None, evidence_sources: 'list[dict[str, Any]] | None' = None, data_links: 'dict[str, Any] | None' = None, event_skill_notes: 'str' = '', manual_status: 'str' = 'unknown', entity_kind: 'str' = 'unknown_portrait') -> None
SupportIdentityMatch.status property (self) -> 'str'
SupportIdentityMatch.matched_card_id property (self) -> 'str | None'
SupportIdentityMatch.identity_state property (self) -> 'str'
SupportIdentityMatch._unknown_reason_for staticmethod (*, status: 'str', identity_state: 'str', reason: 'str') -> 'str'
SupportIdentityMatch.to_dict method (self) -> 'dict[str, Any]'
SupportIdentityMatch._normalized_data_links method (self) -> 'dict[str, list[str]]'
_SupportDeckCard class (slot: 'int | None', card_id: 'str', character_id: 'str', character_name: 'str', display_name: 'str', card_type: 'str', support_bonus_summary: 'dict[str, Any] | list[Any] | str', event_hooks: 'list[str]', skill_hint_tags: 'list[str]', template_path: 'Path | None', template_paths: 'list[Path]', evidence_sources: 'list[dict[str, Any]]', data_links: 'dict[str, list[str]]', notes: 'str', event_skill_notes: 'str', manual_status: 'str', entity_kind: 'str') -> None
_PreparedTemplate class (card: '_SupportDeckCard', template_path: 'Path', gray: 'np.ndarray', edges: 'np.ndarray', hist: 'np.ndarray', dhash: 'np.ndarray') -> None
SupportIdentityMatcher class (manifest_path: 'str | Path | None' = None, *, min_match_score: 'float' = 0.78, template_size: 'int' = 64)
SupportIdentityMatcher.__init__ method (self, manifest_path: 'str | Path | None' = None, *, min_match_score: 'float' = 0.78, template_size: 'int' = 64)
SupportIdentityMatcher.match_slot method (self, *, image: 'np.ndarray', bbox: 'list[int]', slot_index: 'int', slot_payload: 'dict[str, Any] | None' = None) -> 'SupportIdentityMatch'
SupportIdentityMatcher.compare_avatar_images method (self, left: 'np.ndarray', right: 'np.ndarray') -> 'float'
SupportIdentityMatcher.find_scaled_template_matches method (self, image: 'np.ndarray', *, minimum_score: 'float' = 0.82, search_bbox: 'list[int] | None' = None) -> 'list[dict[str, Any]]'
SupportIdentityMatcher._match_from_prepared_template method (self, template: '_PreparedTemplate', score: 'float') -> 'SupportIdentityMatch'
SupportIdentityMatcher.find_exact_template_matches method (self, image: 'np.ndarray', *, minimum_score: 'float' = 0.98, search_bbox: 'list[int] | None' = None) -> 'list[dict[str, Any]]'
SupportIdentityMatcher._spatial_nms_template_matches staticmethod (matches: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
SupportIdentityMatcher._template_match_boxes_overlap staticmethod (left: 'list[int]', right: 'list[int]') -> 'bool'
SupportIdentityMatcher.manifest_status method (self) -> 'dict[str, Any]'
SupportIdentityMatcher._resolve_manifest_path staticmethod (manifest_path: 'str | Path | None') -> 'Path | None'
SupportIdentityMatcher._load_manifest method (self) -> 'None'
SupportIdentityMatcher._load_template method (self, card: '_SupportDeckCard', template_path: 'Path') -> '_PreparedTemplate | None'
SupportIdentityMatcher._prepare_avatar method (self, image: 'np.ndarray') -> 'tuple[np.ndarray, np.ndarray, np.ndarray] | None'
SupportIdentityMatcher._compute_dhash staticmethod (gray: 'np.ndarray', mask: 'np.ndarray') -> 'np.ndarray'
SupportIdentityMatcher._score_template method (self, *, candidate_gray: 'np.ndarray', candidate_hist: 'np.ndarray', candidate_hash: 'np.ndarray', template: '_PreparedTemplate') -> 'float'
SupportIdentityMatcher._candidate_payload staticmethod (*, template: '_PreparedTemplate', score: 'float', reason: 'str') -> 'dict[str, Any]'
SupportIdentityMatcher._build_evidence_sources method (self, *, card: '_SupportDeckCard', template: '_PreparedTemplate', confidence: 'float') -> 'list[dict[str, Any]]'
SupportIdentityMatcher._crop_bbox staticmethod (image: 'np.ndarray', bbox: 'list[int]') -> 'np.ndarray | None'
SupportIdentityMatcher._prepare_translated_avatar_crops method (self, image: 'np.ndarray', bbox: 'list[int]') -> 'list[tuple[np.ndarray, np.ndarray, np.ndarray]]'
SupportIdentityMatcher._resolve_template_paths staticmethod (base_dir: 'Path', entry: 'dict[str, Any]') -> 'list[Path]'
SupportIdentityMatcher._normalize_string_list staticmethod (value: 'Any') -> 'list[str]'
SupportIdentityMatcher._normalize_evidence_sources staticmethod (value: 'Any') -> 'list[dict[str, Any]]'
SupportIdentityMatcher._dedupe_evidence_sources staticmethod (sources: 'list[dict[str, Any]]') -> 'list[dict[str, Any]]'
SupportIdentityMatcher._normalize_data_links staticmethod (value: 'Any') -> 'dict[str, list[str]]'
SupportIdentityMatcher._normalize_support_bonus_summary staticmethod (value: 'Any') -> 'dict[str, Any] | list[Any] | str'
SupportIdentityMatcher._normalize_optional_int staticmethod (value: 'Any') -> 'int | None'
SupportIdentityMatcher._normalize_manual_status staticmethod (entry: 'dict[str, Any]', card_id: 'str', display_name: 'str', card_type: 'str') -> 'str'
SupportIdentityMatcher._first_present staticmethod (entry: 'dict[str, Any]', canonical_field: 'str') -> 'Any'
SupportIdentityMatcher._display_name_or_unknown_label staticmethod (*, card_id: 'str', display_name: 'str') -> 'str'
validate_support_deck_manifest_payload function (payload: 'dict[str, Any]', *, manifest_dir: 'str | Path | None' = None) -> 'dict[str, Any]'
""",
    ),
    ('pacer', 'core.career_workflow_library_v2'): (
        'ACE_CYCLE_MODE BUILTIN_MODES BUILTIN_MODE_IDS BUILTIN_MODE_NAMES CAREER_MODE_ONLY_KEYS CAREER_PHASE_ONLY_KEYS CUT_INNER_MODE_ONLY_KEYS CUT_INNER_SHARED_KEYS DOC_RESERVED_KEYS LEGACY_WORKFLOW LIBRARY_V1 LIBRARY_V2 LibraryStore MODE_SHORT_SUFFIX Path RECIPE_TOP_KEYS SCHEMA_V2 SETUP_KEYS SS_SIEVE_MODE V1_BACKUP _MIGRATION_PRIORITY _read_json_obj _resolve_v1_profile _strategy_versions annotations datetime deepcopy deepmerge json normalize_ace_cycle normalize_document normalize_library_v1 normalize_ss_sieve os re shutil tempfile uuid workflow_templates',
        r"""
builtin_templates function () -> 'dict[str, dict]'
default_mode_settings function () -> 'dict[str, dict]'
_graph_signature function (document: 'dict') -> 'tuple | None'
same_builtin_topology function (document: 'dict', mode_id: 'str') -> 'bool'
_strip_phase_horizon function (larc_policy, phase: 'str')
_clean_setup_from_dict function (src: 'dict | None') -> 'dict'
_coerce_int_opt function (val)
_clean_cycle_budget function (raw_cut: 'dict | None', defaults_budget: 'dict') -> 'dict'
_extract_career_phase_recipe function (career_opts: 'dict') -> 'dict'
_extract_cut_phase_recipe_and_params function (cut_opts: 'dict') -> 'tuple[dict, dict, dict | None]'
extract_from_v1_document function (mode_id: 'str', document: 'dict') -> 'tuple[dict, dict]'
_compile_career_options function (recipe: 'dict', setting: 'dict', overrides: 'dict | None' = None) -> 'dict'
_compile_cut_options function (recipe: 'dict', setting: 'dict') -> 'dict'
compile_v2_document function (build: 'dict', mode_id: 'str') -> 'dict'
recipe_fingerprint function (recipe: 'dict') -> 'str'
is_empty_skeleton_recipe function (recipe: 'dict') -> 'bool'
_slug_build_id function (raw_id: 'str', used: 'set[str]', index: 'int') -> 'str'
migrate_v1_to_v2 function (v1_library: 'dict') -> 'dict'
normalize_library_v2 function (value: 'dict') -> 'dict'
_atomic_write_bytes function (path: 'Path', raw: 'bytes') -> 'None'
_atomic_json function (path: 'Path', value: 'object') -> 'None'
_v1_selection function (custom_modes: 'list[dict]', mode_id: 'str', profile_id: 'str | None') -> 'tuple[dict, dict]'
_sanitize_unregistered_revisions function (value: 'dict') -> 'tuple[dict, list[str]]'
BuildLibraryStore class (root)
BuildLibraryStore.__init__ method (self, root)
BuildLibraryStore._has_any_v1_source method (self) -> 'bool'
BuildLibraryStore._initial_v2 method (self, initial_policies=None) -> 'dict'
BuildLibraryStore.load method (self, initial_policies=None) -> 'dict'
BuildLibraryStore._current_disk_revision method (self) -> 'int'
BuildLibraryStore.save method (self, library: 'dict', *, backup_reason: 'str | None' = None) -> 'dict'
BuildLibraryStore.resolve method (self, mode_id=None, build_id=None, profile_id=None, *, library=None, initial_policies=None) -> 'dict'
BuildLibraryStore.payload method (self, mode_id=None, build_id=None, profile_id=None, *, initial_policies=None) -> 'dict'
create_build_from_preset function (preset_build: 'dict', *, name: 'str | None' = None, existing_names: 'set[str] | None' = None, preserve_support_deck: 'int | str | None' = None) -> 'dict'
append_build_preset_to_store function (store: 'BuildLibraryStore', preset_build: 'dict', *, name: 'str | None' = None, select: 'bool' = True, preserve_current_deck: 'bool' = False) -> 'tuple[dict, dict]'
""",
    ),
    ('bridge', 'core.skill_acquisition_parser'): (
        'Any Counter Iterable LIST_VIEWPORT MAX_SKILL_OVERLAP_SHIFT MIN_USABLE_ROW_HEIGHT Path REFERENCE_HEIGHT REFERENCE_WIDTH ROW_HEIGHT ROW_STRIDE SCHEMA_VERSION SUPPORTED_OCR_BACKENDS _RAPIDOCR_ENGINE _TESSERACT_RUNTIME_HEALTH __all__ active_harvest_ocr annotations copy cv2 dataclass harvest_lock hashlib json np os re read_image shutil sys tesseract_stdin write_image',
        r"""
_probe_tesseract_binary function (path: 'Path') -> 'bool'
_strip_evolution_badge_noise function (text: 'str') -> 'str'
""",
    ),
    ('bridge', 'core.skill_purchase_executor'): (
        'Any Callable Mapping Protocol SKILL_MULTI_CONFIRMATION_CAPTURE_TOKEN SKILL_PURCHASE_SAFETY_TOKEN _ALLOWED_EXECUTION_STAGES _ALLOWED_REMAINING_SEMANTICS _CLOSE_SUCCESS_ACTION_ID _EXPECTED_PROBE_ACTION _FINAL_CONFIRMATION_ACTION_ID _FRESH_OBSERVATION_READ_FAILURES _MULTI_CAPTURE_SELECT_ACTION_ID _MULTI_CONFIRMATION_CAPTURE_ACTION_ID _OPEN_CONFIRMATION_ACTION_ID _REQUIRED_LIVE_ROW_FIELDS _REQUIRED_OCR_CONTRACT_FIELDS _RETURN_AFTER_PURCHASE_ACTION_ID _SELECT_PLUS_ACTION_ID __all__ annotations dataclass field hashlib json re',
        r"""
SkillPurchaseExecutionResult class (stop_reason: 'str', actions: 'tuple[str, ...]' = <factory>, observation_flags: 'tuple[str, ...]' = <factory>) -> None
read_skill_observation function (adb: 'Any', reader: 'Callable[[Any], Mapping[str, Any]]') -> 'tuple[Any, Mapping[str, Any] | None, str | None]'
parser_observation_abstained function (state: 'Mapping[str, Any]', *, accepted_points: 'tuple[int, ...]') -> 'bool'
SkillPurchaseExecutor._validate_preview_frame method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._validate_observed_success method (self, state: 'Mapping[str, Any]') -> 'str | None'
SkillPurchaseExecutor._planned_item_ids method (self) -> 'list[str]'
SkillPurchaseExecutor._read_green_confirmation method (self, selected_ids: 'list[str]', *, state: 'Mapping[str, Any] | None' = None) -> 'tuple[Mapping[str, Any] | None, str | None]'
SkillPurchaseExecutor._green_confirmation_error method (self, state: 'Mapping[str, Any]', selected_ids: 'list[str]') -> 'str | None'
SkillPurchaseExecutor._read_post_input_frame method (self) -> 'bool'
SkillPurchaseExecutor._fresh_state method (self, *, expect_ui_change: 'bool' = False, check: 'Callable[[Mapping[str, Any]], str | None] | None' = None, max_reads: 'int' = 2) -> 'tuple[Mapping[str, Any] | None, str | None]'
SkillPurchaseExecutor._read_fresh_state method (self, *, expect_ui_change: 'bool') -> 'tuple[Mapping[str, Any] | None, str | None]'
SkillPurchaseExecutor._stage_observation_balances method (self) -> 'tuple[int, ...]'
""",
    ),
    ('bridge', 'core.skill_purchase_live_adapter'): (
        'Any Mapping Path Perception SequenceMatcher __all__ _canonical_plan_sha256 _normalize_image _ocr_data _outlined_enabled_control _rapid_confirmation_candidates annotations copy cv2 hashlib inspect_skill_acquisition_page inspect_skill_batch_purchase_confirmation_dialog inspect_skill_multi_page_purchase_confirmation_dialog inspect_skill_multi_purchase_success_dialog inspect_skill_purchase_confirmation_dialog inspect_skill_purchase_success_dialog json np parse_skill_acquisition_pages re read_current_skill_points read_image skill_selection_groups',
        r"""

""",
    ),
}


def _contract(runtime, name):
    bindings = set(CONTRACTS[runtime, name][0].split())
    signatures = {}
    runtimes = ("public", "bridge") if runtime == "bridge" else (runtime,)
    for owner in runtimes:
        _, text = CONTRACTS[owner, name]
        signatures.update(line.split(" ", 1) for line in text.splitlines() if line)
    return bindings, signatures


@pytest.mark.parametrize("runtime,name", CONTRACTS)
def test_facade_bindings_and_signatures(runtime, name):
    with backend_imports(ROOTS[runtime]):
        module = importlib.import_module(name)
        if name in SKILL_EXPORTS:
            assert module.__all__ == SKILL_EXPORTS[name]
        names, signatures = _contract(runtime, name)
        assert not (names - vars(module).keys()), sorted(names - vars(module).keys())
        for symbol, expected in signatures.items():
            owner, dot, attribute = symbol.partition(".")
            value = getattr(module, owner)
            if dot:
                value = inspect.getattr_static(value, attribute)
                if isinstance(value, (classmethod, staticmethod)):
                    kind, value = type(value).__name__, value.__func__
                elif isinstance(value, property):
                    kind, value = "property", value.fget
                else:
                    kind = "method"
            else:
                kind = "class" if inspect.isclass(value) else "function"
            try:
                signature = str(inspect.signature(value))
            except ValueError:
                signature = " (builtin constructor)"
            assert f"{kind} {signature}" == expected, (runtime, name, symbol)


@pytest.mark.parametrize("name", SKILLS)
def test_skill_parts_match_byte_for_byte(name):
    directory = Path("core") / (name + "_parts")

    def hashes(root):
        return {p.relative_to(root): sha256(p.read_bytes()).hexdigest()
                for p in (root / directory).rglob("*.py")}

    public = hashes(PUBLIC)
    assert public and public == hashes(BRIDGE)


@pytest.mark.parametrize("qualified", [False, True], ids=["worker", "package"])
def test_standalone_bridge_imports(qualified, tmp_path):
    # Both forms start without the checkout, PYTHONPATH or pytest on sys.path.
    script = """
import importlib
from pathlib import Path
import sys

bridge = Path(sys.argv[1])
qualified = sys.argv[2] == "True"
sys.path.insert(0, str(bridge.parent if qualified else bridge))
prefix = "backend.core." if qualified else "core."
adapter = importlib.import_module(prefix + "skill_purchase_live_adapter")
parser = importlib.import_module(prefix + "skill_acquisition_parser")
executor = importlib.import_module(prefix + "skill_purchase_executor")
assert adapter.read_current_skill_points is parser.read_current_skill_points
assert importlib.import_module("core.skill_purchase_dialog").DialogVerification is executor.DialogVerification
assert executor.SkillPurchaseExecutor({}, adb=None, parse_fresh_state=None).run().stop_reason == "execution_gate_rejected"
assert parser._normalize_ocr_text("达成进化条件 热度飙升！") == "热度飙升"
for module in (parser, executor, adapter):
    assert Path(module.__file__).parent == bridge / "core"
    assert module is importlib.import_module("core." + module.__name__.split(".")[-1])
for name, module in sys.modules.items():
    if name.startswith(("core.skill_acquisition_parser_parts.", "core.skill_purchase_executor_parts.",
                        "core.skill_purchase_live_adapter_parts.")):
        assert Path(module.__file__).resolve().is_relative_to(bridge), (name, module.__file__)
"""
    subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", script, str(BRIDGE), str(qualified)],
                   cwd=tmp_path, check=True)


def test_staged_installer_can_import_components_without_checkout(tmp_path, monkeypatch):
    with backend_imports(PUBLIC):
        module = importlib.import_module("desktop.maauma_components")
        stage = tmp_path / "updates/suite-staged" / ("a" * 32)
        stage.mkdir(parents=True)
        (tmp_path / "runtime").mkdir()
        ticket = stage / "ticket.json"
        module.updates.write_json(ticket, {"schema_version": "maauma.prepared_suite.v1"})
        monkeypatch.setattr(module, "_assert_idle", lambda root: None)
        result = module.launch_install(tmp_path, ticket, parent_pid=123)
        helper = Path(result["helper_working_directory"]) / "backend"
    script = """
from pathlib import Path
import sys
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from desktop import maauma_components
assert callable(maauma_components.apply_prepared)
for name, module in sys.modules.items():
    if name.startswith("desktop.maauma_components"):
        assert Path(module.__file__).is_relative_to(root)
"""
    subprocess.run([sys.executable, "-IB", "-c", script, str(helper)], cwd=tmp_path, check=True)


@pytest.mark.parametrize("runtime", ["public", "bridge"])
def test_skill_observations_and_purchase_gates(runtime, monkeypatch):
    with backend_imports(ROOTS[runtime]):
        parser = importlib.import_module("core.skill_acquisition_parser")
        executor = importlib.import_module("core.skill_purchase_executor")
        adapter = importlib.import_module("core.skill_purchase_live_adapter")

        assert parser.parse_hint_ocr_text("等级3 30%") == (3, 30)
        assert adapter.read_current_skill_points is parser.read_current_skill_points
        observation = parser.build_skill_planner_observation({"skills": []}, name_to_skill_id={})
        assert observation["purchase_execution_allowed"] is False
        assert observation["available_skills"] == []
        result = executor.SkillPurchaseExecutor({}, adb=None, parse_fresh_state=None).run()
        assert isinstance(result, executor.SkillPurchaseExecutionResult)
        assert (result.stop_reason, result.tap_count) == ("execution_gate_rejected", 0)

        # Only the standalone worker recognized the lower return control at 4cc8bf6.
        control = {"x": 50, "y": 1230}
        monkeypatch.setattr(adapter, "_outlined_enabled_control",
                            lambda image, box: control if box[1] == 1180 else None)
        monkeypatch.setattr(adapter, "_rapid_confirmation_candidates",
                            lambda image: [{"text": "返回", "confidence": 0.95}])
        frame = adapter.np.zeros((1280, 720, 3), dtype=adapter.np.uint8)
        assert adapter._skill_acquisition_back_control(frame) == (control if runtime == "bridge" else None)


def test_filename_loaded_capture_keeps_its_review_binding(monkeypatch):
    with backend_imports(BRIDGE):
        spec = importlib.util.spec_from_file_location("detached_skill_capture", BRIDGE / "core/skill_purchase_live_adapter.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    review = {"schema_version": "uma.skill_purchase_current_run_review.v1", "reviewed_rows": {"row": {}}}
    assert module._review_ocr_backend(review) == "none"
    monkeypatch.setattr(module, "_semantic_review_enabled", lambda row: True)
    assert module._review_ocr_backend(review) == "auto"
